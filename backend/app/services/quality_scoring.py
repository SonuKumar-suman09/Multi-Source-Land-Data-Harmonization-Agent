"""Transparent, formula-documented data quality scoring before and after harmonization."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely.geometry import shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    DuplicateRecord,
    HarmonizedLandRecord,
    QualitySnapshot,
    RawLandRecord,
    RecordStatus,
    UploadedFile,
    ValidationResult,
)

QUALITY_FORMULAS = {
    "schema_completeness": "100 * (populated canonical fields across records) / (total records * 5 expected fields: plot_id, owner_name, area_acres, recorded_at, geometry)",
    "attribute_consistency": "100 * (records without attribute/unit/land-use/date findings) / total records",
    "duplicate_rate": "100 - (100 * unique records involved in duplicate pairs / total records)",
    "geometry_validity": "100 * (records with non-null valid EPSG:4326 geometry) / total records",
    "area_consistency": "100 * (records with positive area and no area discrepancy/conflict) / total records",
    "crs_validity": "100 * (records with valid, recognized CRS) / total records",
    "overall_score": "0.20*schema_completeness + 0.20*attribute_consistency + 0.15*duplicate_rate + 0.20*geometry_validity + 0.15*area_consistency + 0.10*crs_validity",
}


@dataclass(frozen=True)
class QualityMetricsResult:
    phase: str
    schema_completeness: float
    attribute_consistency: float
    duplicate_rate: float
    geometry_validity: float
    area_consistency: float
    crs_validity: float
    overall_score: float
    formula_details: dict[str, Any]


def _weighted_overall(
    schema: float, attr: float, dup: float, geom: float, area: float, crs: float
) -> float:
    return round(
        0.20 * schema + 0.20 * attr + 0.15 * dup + 0.20 * geom + 0.15 * area + 0.10 * crs,
        2,
    )


def compute_before_harmonization_metrics(
    raw_records: list[RawLandRecord],
    files_by_id: dict[UUID, UploadedFile],
) -> QualityMetricsResult:
    """Compute baseline quality metrics directly from raw uploaded rows before harmonization."""
    total = len(raw_records)
    if total == 0:
        return QualityMetricsResult("before_harmonization", 0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 0.0, {"total_records": 0, "formulas": QUALITY_FORMULAS})

    populated_cells = 0
    expected_cells = total * 5
    attr_ok = 0
    geom_ok = 0
    area_ok = 0
    crs_ok = 0
    seen_ids: dict[str, int] = {}

    for raw in raw_records:
        data = raw.original_data or {}
        uploaded = files_by_id.get(raw.uploaded_file_id)
        declared_crs = data.get("declared_crs") or (uploaded.metadata_json or {}).get("source_crs")

        # Heuristic check of raw keys before canonical mapping
        lower_map = {str(k).lower(): v for k, v in data.items()}
        plot_val = next((v for k, v in lower_map.items() if any(t in k for t in ("plot", "khasra", "parcel", "survey"))), None)
        owner_val = next((v for k, v in lower_map.items() if any(t in k for t in ("owner", "holder", "proprietor"))), None)
        area_val = next((v for k, v in lower_map.items() if any(t in k for t in ("area", "size"))), None)
        date_val = next((v for k, v in lower_map.items() if any(t in k for t in ("date", "recorded", "surveyed"))), None)
        geom_val = lower_map.get("geometry") or lower_map.get("geom")

        for val in (plot_val, owner_val, area_val, date_val, geom_val):
            if val is not None and str(val).strip() != "":
                populated_cells += 1

        if plot_val and str(plot_val).strip():
            key = str(plot_val).strip().casefold()
            seen_ids[key] = seen_ids.get(key, 0) + 1

        if owner_val and str(owner_val).strip() and not raw.parse_error:
            attr_ok += 1

        # Area check (must be numeric and in acres or explicitly labeled)
        try:
            if area_val is not None and float(str(area_val).replace(",", "").strip()) > 0:
                area_ok += 1
        except (ValueError, TypeError):
            pass

        # CRS check
        is_4326 = False
        if declared_crs:
            try:
                crs_obj = CRS.from_user_input(str(declared_crs))
                is_4326 = crs_obj.equals(CRS.from_epsg(4326))
                crs_ok += 1
            except CRSError:
                pass
        elif geom_val:
            # Undeclared CRS
            pass

        # Geometry check in raw state
        if isinstance(geom_val, dict):
            try:
                shp = shape(geom_val)
                b = shp.bounds
                if shp.is_valid and not shp.is_empty and (is_4326 or (-180 <= b[0] <= 180 and -90 <= b[1] <= 90)):
                    geom_ok += 1
            except Exception:
                pass

    dup_records = sum(count for count in seen_ids.values() if count > 1)
    schema_score = round(100.0 * populated_cells / expected_cells, 2)
    attr_score = round(100.0 * attr_ok / total, 2)
    dup_score = round(max(0.0, 100.0 - 100.0 * dup_records / total), 2)
    geom_score = round(100.0 * geom_ok / total, 2)
    area_score = round(100.0 * area_ok / total, 2)
    crs_score = round(100.0 * crs_ok / total, 2)
    overall = _weighted_overall(schema_score, attr_score, dup_score, geom_score, area_score, crs_score)

    return QualityMetricsResult(
        phase="before_harmonization",
        schema_completeness=schema_score,
        attribute_consistency=attr_score,
        duplicate_rate=dup_score,
        geometry_validity=geom_score,
        area_consistency=area_score,
        crs_validity=crs_score,
        overall_score=overall,
        formula_details={
            "total_records": total,
            "populated_cells": populated_cells,
            "expected_cells": expected_cells,
            "duplicate_records": dup_records,
            "valid_geometries": geom_ok,
            "consistent_areas": area_ok,
            "valid_crs": crs_ok,
            "formulas": QUALITY_FORMULAS,
        },
    )


def compute_after_harmonization_metrics(
    records: list[HarmonizedLandRecord],
    findings: list[ValidationResult],
    duplicates: list[DuplicateRecord],
    valid_geometry_ids: set[UUID] | None = None,
) -> QualityMetricsResult:
    """Compute post-harmonization quality metrics from persisted records and validation findings."""
    total = len(records)
    if total == 0:
        return QualityMetricsResult("after_harmonization", 0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 0.0, {"total_records": 0, "formulas": QUALITY_FORMULAS})

    findings_by_rec: dict[UUID, set[str]] = {}
    for f in findings:
        if f.harmonized_record_id:
            findings_by_rec.setdefault(f.harmonized_record_id, set()).add(f.code)

    dup_ids: set[UUID] = set()
    for d in duplicates:
        dup_ids.add(d.record_a_id)
        dup_ids.add(d.record_b_id)

    populated_cells = 0
    expected_cells = total * 5
    attr_ok = 0
    geom_ok = 0
    area_ok = 0
    crs_ok = 0

    for rec in records:
        codes = findings_by_rec.get(rec.id, set())
        for val in (rec.plot_id, rec.owner_name, rec.area_acres, rec.recorded_at, rec.geometry):
            if val is not None and str(val).strip() != "":
                populated_cells += 1

        if not ({"owner_missing", "qa_owner_present", "date_review_required", "schema_mapping_ambiguous"} & codes):
            attr_ok += 1

        has_valid_geom = (rec.id in valid_geometry_ids) if valid_geometry_ids is not None else (
            rec.geometry is not None and "qa_geometry_invalid" not in codes and "geometry_invalid_or_missing" not in codes
        )
        if has_valid_geom:
            geom_ok += 1

        if rec.area_acres is not None and rec.area_acres > 0 and not ({"area_invalid_or_unknown_unit", "qa_area_positive", "duplicate_plot_conflict"} & codes):
            area_ok += 1

        if rec.source_crs:
            try:
                CRS.from_user_input(rec.source_crs)
                crs_ok += 1
            except CRSError:
                pass

    schema_score = round(100.0 * populated_cells / expected_cells, 2)
    attr_score = round(100.0 * attr_ok / total, 2)
    dup_score = round(max(0.0, 100.0 - 100.0 * len(dup_ids) / total), 2)
    geom_score = round(100.0 * geom_ok / total, 2)
    area_score = round(100.0 * area_ok / total, 2)
    crs_score = round(100.0 * crs_ok / total, 2)
    overall = _weighted_overall(schema_score, attr_score, dup_score, geom_score, area_score, crs_score)

    return QualityMetricsResult(
        phase="after_harmonization",
        schema_completeness=schema_score,
        attribute_consistency=attr_score,
        duplicate_rate=dup_score,
        geometry_validity=geom_score,
        area_consistency=area_score,
        crs_validity=crs_score,
        overall_score=overall,
        formula_details={
            "total_records": total,
            "populated_cells": populated_cells,
            "expected_cells": expected_cells,
            "duplicate_records": len(dup_ids),
            "duplicate_pct": round(100.0 * len(dup_ids) / total, 2),
            "valid_geometries": geom_ok,
            "consistent_areas": area_ok,
            "valid_crs": crs_ok,
            "formulas": QUALITY_FORMULAS,
        },
    )


def persist_quality_snapshots(db: Session, *, job_id: UUID) -> dict[str, QualityMetricsResult]:
    """Compute and upsert before/after QualitySnapshot rows for a job."""
    raw_records = db.scalars(select(RawLandRecord).where(RawLandRecord.job_id == job_id)).all()
    files = db.scalars(select(UploadedFile).where(UploadedFile.job_id == job_id)).all()
    files_by_id = {f.id: f for f in files}
    records = db.scalars(select(HarmonizedLandRecord).where(HarmonizedLandRecord.job_id == job_id)).all()
    findings = db.scalars(select(ValidationResult).where(ValidationResult.job_id == job_id)).all()
    duplicates = db.scalars(select(DuplicateRecord).where(DuplicateRecord.job_id == job_id)).all()

    before = compute_before_harmonization_metrics(raw_records, files_by_id)
    after = compute_after_harmonization_metrics(records, findings, duplicates)

    for metric in (before, after):
        existing = db.scalar(
            select(QualitySnapshot).where(
                QualitySnapshot.job_id == job_id,
                QualitySnapshot.phase == metric.phase,
            )
        )
        if existing is None:
            existing = QualitySnapshot(
                job_id=job_id,
                phase=metric.phase,
                schema_completeness=Decimal(str(metric.schema_completeness)),
                attribute_consistency=Decimal(str(metric.attribute_consistency)),
                duplicate_rate=Decimal(str(metric.duplicate_rate)),
                geometry_validity=Decimal(str(metric.geometry_validity)),
                area_consistency=Decimal(str(metric.area_consistency)),
                crs_validity=Decimal(str(metric.crs_validity)),
                overall_score=Decimal(str(metric.overall_score)),
                formula_details=metric.formula_details,
            )
            db.add(existing)
        else:
            existing.schema_completeness = Decimal(str(metric.schema_completeness))
            existing.attribute_consistency = Decimal(str(metric.attribute_consistency))
            existing.duplicate_rate = Decimal(str(metric.duplicate_rate))
            existing.geometry_validity = Decimal(str(metric.geometry_validity))
            existing.area_consistency = Decimal(str(metric.area_consistency))
            existing.crs_validity = Decimal(str(metric.crs_validity))
            existing.overall_score = Decimal(str(metric.overall_score))
            existing.formula_details = metric.formula_details

    db.flush()
    return {"before_harmonization": before, "after_harmonization": after}
