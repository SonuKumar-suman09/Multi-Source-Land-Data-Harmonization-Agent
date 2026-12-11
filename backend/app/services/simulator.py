"""What-if scenario simulator for comparing matching thresholds across datasets."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import UUID

from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    HarmonizedLandRecord,
    ParcelMatchCandidate,
    RawLandRecord,
    RecordProvenance,
    RecordStatus,
    ValidationResult,
)
from app.services.matching import MatchingConfig, ParcelInput, match_parcels


def run_what_if_simulation(
    db: Session,
    *,
    job_ids: list[UUID],
    workspace_id: UUID,
    simulated_config: MatchingConfig,
) -> dict[str, Any]:
    """Compare baseline persisted matching results against a simulated threshold configuration."""
    records = db.scalars(
        select(HarmonizedLandRecord).where(
            HarmonizedLandRecord.job_id.in_(job_ids),
            HarmonizedLandRecord.workspace_id == workspace_id,
        )
    ).all()
    if not records:
        raise ValueError("Selected job(s) have no harmonized records to simulate")

    rec_ids = [r.id for r in records]
    provs = db.scalars(select(RecordProvenance).where(RecordProvenance.harmonized_record_id.in_(rec_ids))).all()
    prov_by_rec = {p.harmonized_record_id: p for p in provs}
    raw_ids = [p.raw_record_id for p in provs]
    raws = db.scalars(select(RawLandRecord).where(RawLandRecord.id.in_(raw_ids))).all() if raw_ids else []
    raw_by_id = {r.id: r for r in raws}
    findings = db.scalars(select(ValidationResult).where(ValidationResult.harmonized_record_id.in_(rec_ids))).all()

    parcel_inputs: list[ParcelInput] = []
    invalid_geometries = 0
    for rec in records:
        geom = None
        if rec.geometry is not None:
            try:
                geom = to_shape(rec.geometry)
                if not geom.is_valid or geom.is_empty:
                    invalid_geometries += 1
                    geom = None
            except Exception:
                invalid_geometries += 1
                geom = None
        else:
            invalid_geometries += 1

        prov = prov_by_rec.get(rec.id)
        raw = raw_by_id.get(prov.raw_record_id) if prov else None
        source_ref = (rec.normalized_attributes or {}).get("source_ref") or (raw.source_key if raw else None)
        parcel_inputs.append(
            ParcelInput(
                id=rec.id,
                plot_id=rec.plot_id,
                owner_name=rec.owner_name,
                area_acres=float(rec.area_acres) if rec.area_acres is not None else None,
                land_use=rec.land_use,
                source_ref=source_ref,
                source_file_id=raw.uploaded_file_id if raw else None,
                geometry=geom,
            )
        )

    baseline_config = MatchingConfig()
    baseline = match_parcels(parcel_inputs, baseline_config)
    simulated = match_parcels(parcel_inputs, simulated_config)

    # Compute real quality score impact from conflict/duplicate changes
    base_avg_quality = round(sum(float(r.quality_score or 0) for r in records) / len(records), 2)
    conflict_diff = simulated.conflict_count - baseline.conflict_count
    # Each unresolved conflict penalizes the two involved records by ~12.5 points on average
    simulated_quality = round(max(0.0, min(100.0, base_avg_quality - (conflict_diff * 12.5 / max(len(records), 1)))), 2)

    baseline_metrics = {
        "total_records": len(records),
        "matched_records": len(baseline.matched_record_ids),
        "unmatched_records": len(baseline.unmatched_record_ids),
        "duplicate_candidates": baseline.duplicate_count,
        "invalid_geometries": invalid_geometries,
        "unresolved_conflicts": baseline.conflict_count,
        "quality_score": base_avg_quality,
        "total_candidates": len(baseline.candidates),
    }
    simulated_metrics = {
        "total_records": len(records),
        "matched_records": len(simulated.matched_record_ids),
        "unmatched_records": len(simulated.unmatched_record_ids),
        "duplicate_candidates": simulated.duplicate_count,
        "invalid_geometries": invalid_geometries,
        "unresolved_conflicts": simulated.conflict_count,
        "quality_score": simulated_quality,
        "total_candidates": len(simulated.candidates),
    }

    deltas = {
        key: round(simulated_metrics[key] - baseline_metrics[key], 2)
        for key in (
            "matched_records",
            "unmatched_records",
            "duplicate_candidates",
            "unresolved_conflicts",
            "quality_score",
        )
    }

    return {
        "job_ids": [str(j) for j in job_ids],
        "baseline_config": asdict(baseline_config),
        "simulated_config": asdict(simulated_config),
        "baseline": baseline_metrics,
        "simulated": simulated_metrics,
        "deltas": deltas,
        "sample_candidates": [
            {
                "record_a_id": str(c.record_a_id),
                "record_b_id": str(c.record_b_id),
                "confidence_score": c.confidence_score,
                "classification": c.classification,
                "signals": c.signals,
            }
            for c in sorted(simulated.candidates, key=lambda x: x.confidence_score, reverse=True)[:25]
        ],
    }
