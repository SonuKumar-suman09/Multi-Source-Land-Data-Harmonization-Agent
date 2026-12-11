"""Workspace-scoped GeoJSON features, spatial overlaps, and parcel intelligence for the GIS map."""

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import (
    AuditLog,
    HarmonizedLandRecord,
    ParcelMatchCandidate,
    RawLandRecord,
    RecordProvenance,
    RecordStatus,
    UploadedFile,
    User,
    ValidationResult,
    WorkspaceMembership,
)
from app.schemas.map import ParcelFeatureCollection
from app.services.matching import normalize_plot_id

router = APIRouter(prefix="/map", tags=["GIS map"])


def _classify_department(source_file: str | None, normalized_attrs: dict[str, Any] | None) -> str:
    text_blob = f"{source_file or ''} {(normalized_attrs or {}).get('source_values', {}).get('department', '')}".lower()
    for dept in ("revenue", "survey", "planning", "legacy"):
        if dept in text_blob:
            return dept
    return "other"


@router.get("/parcels")
def get_parcel_features(
    status: RecordStatus | None = None,
    job_id: UUID | None = None,
    source_file: str | None = Query(default=None, max_length=255),
    department: str | None = Query(default=None, max_length=40),
    search: str | None = Query(default=None, max_length=120),
    min_lon: float | None = Query(default=None, ge=-180, le=180),
    min_lat: float | None = Query(default=None, ge=-90, le=90),
    max_lon: float | None = Query(default=None, ge=-180, le=180),
    max_lat: float | None = Query(default=None, ge=-90, le=90),
    limit: int = Query(default=2000, ge=1, le=10000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ParcelFeatureCollection:
    """Return valid stored geometries as a filtered GeoJSON FeatureCollection."""
    bbox_values = (min_lon, min_lat, max_lon, max_lat)
    if any(value is not None for value in bbox_values):
        if any(value is None for value in bbox_values):
            raise HTTPException(status_code=422, detail="Provide all four map bounds")
        if min_lon >= max_lon or min_lat >= max_lat:
            raise HTTPException(status_code=422, detail="Map bounds must have positive width and height")

    workspace_ids = select(WorkspaceMembership.workspace_id).where(
        WorkspaceMembership.user_id == user.id
    )
    query = (
        select(
            HarmonizedLandRecord.id,
            HarmonizedLandRecord.job_id,
            HarmonizedLandRecord.plot_id,
            HarmonizedLandRecord.owner_name,
            HarmonizedLandRecord.area_acres,
            HarmonizedLandRecord.original_area_value,
            HarmonizedLandRecord.original_area_unit,
            HarmonizedLandRecord.land_use,
            HarmonizedLandRecord.source_crs,
            HarmonizedLandRecord.recorded_at,
            HarmonizedLandRecord.status,
            HarmonizedLandRecord.quality_score,
            HarmonizedLandRecord.normalized_attributes,
            RawLandRecord.row_number.label("row_number"),
            UploadedFile.original_filename.label("source_file"),
            func.ST_AsGeoJSON(HarmonizedLandRecord.geometry, 6).label("geometry_json"),
        )
        .outerjoin(RecordProvenance, RecordProvenance.harmonized_record_id == HarmonizedLandRecord.id)
        .outerjoin(RawLandRecord, RawLandRecord.id == RecordProvenance.raw_record_id)
        .outerjoin(UploadedFile, UploadedFile.id == RawLandRecord.uploaded_file_id)
        .where(
            HarmonizedLandRecord.workspace_id.in_(workspace_ids),
            HarmonizedLandRecord.geometry.is_not(None),
            func.ST_IsValid(HarmonizedLandRecord.geometry),
        )
        .order_by(HarmonizedLandRecord.plot_id.asc().nullslast(), HarmonizedLandRecord.id)
        .limit(limit)
    )
    if status is not None:
        query = query.where(HarmonizedLandRecord.status == status)
    if job_id is not None:
        query = query.where(HarmonizedLandRecord.job_id == job_id)
    if source_file and source_file.strip():
        query = query.where(UploadedFile.original_filename == source_file.strip())
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.where(
            HarmonizedLandRecord.plot_id.ilike(term)
            | HarmonizedLandRecord.owner_name.ilike(term)
        )
    if all(value is not None for value in bbox_values):
        query = query.where(
            func.ST_Intersects(
                HarmonizedLandRecord.geometry,
                func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326),
            )
        )

    overlap_ids = set(
        db.scalars(
            select(ValidationResult.harmonized_record_id).where(
                ValidationResult.code == "qa_spatial_overlap",
                ValidationResult.harmonized_record_id.is_not(None),
            )
        ).all()
    )

    dept_filter = department.strip().lower() if department and department.strip() else None
    features = []
    for row in db.execute(query):
        dept = _classify_department(row.source_file, row.normalized_attributes)
        if dept_filter and dept != dept_filter:
            continue
        features.append(
            {
                "type": "Feature",
                "id": str(row.id),
                "geometry": json.loads(row.geometry_json),
                "properties": {
                    "id": str(row.id),
                    "job_id": str(row.job_id),
                    "plot_id": row.plot_id,
                    "normalized_plot_id": normalize_plot_id(row.plot_id) or None,
                    "owner_name": row.owner_name,
                    "area_acres": float(row.area_acres) if row.area_acres is not None else None,
                    "original_area_value": float(row.original_area_value) if row.original_area_value is not None else None,
                    "original_area_unit": row.original_area_unit,
                    "land_use": row.land_use,
                    "source_crs": row.source_crs,
                    "source_file": row.source_file,
                    "department": dept,
                    "row_number": row.row_number,
                    "recorded_at": row.recorded_at.isoformat() if row.recorded_at else None,
                    "status": row.status.value,
                    "quality_score": float(row.quality_score) if row.quality_score is not None else None,
                    "geometry_valid": True,
                    "has_overlap": row.id in overlap_ids,
                },
            }
        )

    return ParcelFeatureCollection(features=features, count=len(features))


@router.get("/overlaps")
def get_parcel_overlaps(
    job_id: UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return actual polygon overlaps (>1 sqm, 2D intersection), excluding shared boundary touches."""
    workspace_ids = db.scalars(
        select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    ).all()
    if not workspace_ids:
        return {"type": "FeatureCollection", "features": [], "count": 0}

    job_filter = "AND a.job_id = :job_id AND b.job_id = :job_id" if job_id is not None else ""
    sql = f"""
        WITH pairs AS (
            SELECT a.id AS first_id, b.id AS second_id,
                   a.plot_id AS first_plot, b.plot_id AS second_plot,
                   ST_Area(a.geometry::geography) AS area_a_sqm,
                   ST_Area(b.geometry::geography) AS area_b_sqm,
                   ST_CollectionExtract(ST_Intersection(a.geometry, b.geometry), 3) AS inter_geom
            FROM harmonized_land_records AS a
            JOIN harmonized_land_records AS b ON a.id < b.id
            WHERE a.workspace_id = ANY(:ws_ids) AND b.workspace_id = ANY(:ws_ids)
              {job_filter}
              AND a.geometry IS NOT NULL AND b.geometry IS NOT NULL
              AND a.plot_id IS DISTINCT FROM b.plot_id
              AND GeometryType(a.geometry) IN ('POLYGON', 'MULTIPOLYGON')
              AND GeometryType(b.geometry) IN ('POLYGON', 'MULTIPOLYGON')
              AND ST_IsValid(a.geometry) AND ST_IsValid(b.geometry)
              AND ST_Intersects(a.geometry, b.geometry)
              AND NOT ST_Touches(a.geometry, b.geometry)
        )
        SELECT first_id, second_id, first_plot, second_plot,
               area_a_sqm, area_b_sqm,
               ST_Area(inter_geom::geography) AS overlap_sqm,
               ST_Distance(
                   ST_Centroid((SELECT geometry FROM harmonized_land_records WHERE id = first_id))::geography,
                   ST_Centroid((SELECT geometry FROM harmonized_land_records WHERE id = second_id))::geography
               ) AS centroid_distance_m,
               ST_AsGeoJSON(inter_geom, 6) AS overlap_json
        FROM pairs
        WHERE NOT ST_IsEmpty(inter_geom)
          AND ST_Dimension(inter_geom) = 2
          AND ST_Area(inter_geom::geography) > 1.0
        LIMIT 500
    """
    params: dict[str, Any] = {"ws_ids": list(workspace_ids)}
    if job_id is not None:
        params["job_id"] = job_id
    rows = db.execute(text(sql), params).mappings().all()

    features = []
    for row in rows:
        if not row["overlap_json"]:
            continue
        ov_sqm = float(row["overlap_sqm"])
        area_a = float(row["area_a_sqm"] or 0.0)
        area_b = float(row["area_b_sqm"] or 0.0)
        features.append({
            "type": "Feature",
            "id": f"{row['first_id']}-{row['second_id']}",
            "geometry": json.loads(row["overlap_json"]),
            "properties": {
                "first_id": str(row["first_id"]),
                "second_id": str(row["second_id"]),
                "first_plot": row["first_plot"],
                "second_plot": row["second_plot"],
                "overlap_sqm": round(ov_sqm, 2),
                "area_a_sqm": round(area_a, 2),
                "area_b_sqm": round(area_b, 2),
                "overlap_pct_a": round(min(100.0, ov_sqm / area_a * 100.0), 2) if area_a > 0 else None,
                "overlap_pct_b": round(min(100.0, ov_sqm / area_b * 100.0), 2) if area_b > 0 else None,
                "centroid_distance_m": round(float(row["centroid_distance_m"]), 2) if row["centroid_distance_m"] is not None else None,
            },
        })
    return {"type": "FeatureCollection", "features": features, "count": len(features)}


@router.get("/parcels/{record_id}/intelligence")
def get_parcel_intelligence(
    record_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full parcel intelligence, matching candidates, geometry diffs, validation findings, and lineage."""
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    rec = db.scalar(
        select(HarmonizedLandRecord).where(
            HarmonizedLandRecord.id == record_id,
            HarmonizedLandRecord.workspace_id.in_(workspace_ids),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Harmonized parcel record not found")

    prov = db.scalar(select(RecordProvenance).where(RecordProvenance.harmonized_record_id == rec.id))
    raw = db.get(RawLandRecord, prov.raw_record_id) if prov else None
    uploaded = db.get(UploadedFile, raw.uploaded_file_id) if raw else None
    findings = db.scalars(select(ValidationResult).where(ValidationResult.harmonized_record_id == rec.id)).all()

    geom_row = db.execute(
        text(
            "SELECT ST_IsValid(geometry) AS is_valid, "
            "ST_AsGeoJSON(geometry, 6) AS geojson, "
            "ST_Area(geometry::geography) AS geom_area_sqm "
            "FROM harmonized_land_records WHERE id = :rec_id"
        ),
        {"rec_id": rec.id},
    ).mappings().first() if rec.geometry is not None else None

    candidates = db.scalars(
        select(ParcelMatchCandidate)
        .where((ParcelMatchCandidate.record_a_id == rec.id) | (ParcelMatchCandidate.record_b_id == rec.id))
        .order_by(ParcelMatchCandidate.confidence_score.desc())
    ).all()

    partner_ids = [c.record_b_id if c.record_a_id == rec.id else c.record_a_id for c in candidates]
    partners = {p.id: p for p in db.scalars(select(HarmonizedLandRecord).where(HarmonizedLandRecord.id.in_(partner_ids))).all()} if partner_ids else {}
    partner_provs = {p.harmonized_record_id: p for p in db.scalars(select(RecordProvenance).where(RecordProvenance.harmonized_record_id.in_(partner_ids))).all()} if partner_ids else {}
    partner_raw_ids = [p.raw_record_id for p in partner_provs.values()]
    partner_raws = {r.id: r for r in db.scalars(select(RawLandRecord).where(RawLandRecord.id.in_(partner_raw_ids))).all()} if partner_raw_ids else {}
    partner_file_ids = list({r.uploaded_file_id for r in partner_raws.values()})
    partner_files = {f.id: f for f in db.scalars(select(UploadedFile).where(UploadedFile.id.in_(partner_file_ids))).all()} if partner_file_ids else {}

    serialized_candidates = []
    for c in candidates:
        partner_id = c.record_b_id if c.record_a_id == rec.id else c.record_a_id
        partner = partners.get(partner_id)
        p_prov = partner_provs.get(partner_id)
        p_raw = partner_raws.get(p_prov.raw_record_id) if p_prov else None
        p_file = partner_files.get(p_raw.uploaded_file_id) if p_raw else None
        serialized_candidates.append({
            "candidate_id": str(c.id),
            "confidence_score": float(c.confidence_score),
            "match_classification": c.match_classification,
            "review_status": c.review_status,
            "review_notes": c.review_notes,
            "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None,
            "signals": c.signals,
            "field_differences": c.field_differences,
            "conflict_reasons": c.conflict_reasons or [],
            "recommended_action": c.recommended_action,
            "partner": {
                "id": str(partner.id),
                "plot_id": partner.plot_id,
                "normalized_plot_id": normalize_plot_id(partner.plot_id) or None,
                "owner_name": partner.owner_name,
                "area_acres": float(partner.area_acres) if partner.area_acres is not None else None,
                "original_area_value": float(partner.original_area_value) if partner.original_area_value is not None else None,
                "original_area_unit": partner.original_area_unit,
                "land_use": partner.land_use,
                "source_crs": partner.source_crs,
                "source_file": p_file.original_filename if p_file else None,
                "department": _classify_department(p_file.original_filename if p_file else None, partner.normalized_attributes),
                "row_number": p_raw.row_number if p_raw else None,
                "original_data": p_raw.original_data if p_raw else {},
            } if partner else None,
        })

    top_cand = serialized_candidates[0] if serialized_candidates else None
    area_discrepancy_pct = top_cand["signals"].get("area_diff_pct") if top_cand else None

    cand_ids = [c.id for c in candidates]
    audit_rows = db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, AuditLog.actor_id == User.id)
        .where(
            AuditLog.workspace_id == rec.workspace_id,
            ((AuditLog.object_id == rec.job_id) | (AuditLog.object_id.in_(cand_ids) if cand_ids else False)),
        )
        .order_by(AuditLog.created_at.desc())
        .limit(25)
    ).all()

    return {
        "record": {
            "id": str(rec.id),
            "job_id": str(rec.job_id),
            "original_source_id": raw.source_key if raw else rec.plot_id,
            "plot_id": rec.plot_id,
            "normalized_plot_id": normalize_plot_id(rec.plot_id) or None,
            "source_file": uploaded.original_filename if uploaded else None,
            "file_sha256": uploaded.sha256 if uploaded else None,
            "department": _classify_department(uploaded.original_filename if uploaded else None, rec.normalized_attributes),
            "row_number": raw.row_number if raw else None,
            "owner_name": rec.owner_name,
            "area_acres": float(rec.area_acres) if rec.area_acres is not None else None,
            "original_area_value": float(rec.original_area_value) if rec.original_area_value is not None else None,
            "original_area_unit": rec.original_area_unit,
            "conversion_rule_id": rec.conversion_rule_id,
            "conversion_metadata": rec.conversion_metadata or {},
            "land_use": rec.land_use,
            "state_code": rec.state_code,
            "district_code": rec.district_code,
            "source_crs": rec.source_crs,
            "status": rec.status.value,
            "quality_score": float(rec.quality_score) if rec.quality_score is not None else None,
            "geometry_valid": bool(geom_row["is_valid"]) if geom_row else False,
            "geometry_area_acres": round(float(geom_row["geom_area_sqm"]) / 4046.8564224, 4) if geom_row and geom_row["geom_area_sqm"] else None,
            "harmonized_geometry": json.loads(geom_row["geojson"]) if geom_row and geom_row["geojson"] else None,
            "original_geometry": (raw.original_data or {}).get("geometry") if raw else None,
            "original_data": raw.original_data if raw else {},
        },
        "matching_confidence": top_cand["confidence_score"] if top_cand else None,
        "area_discrepancy_pct": area_discrepancy_pct,
        "matching_candidates": serialized_candidates,
        "validation_errors": [
            {
                "id": str(f.id),
                "code": f.code,
                "severity": f.severity.value,
                "message": f.message,
                "suggested_action": f.suggested_action,
                "evidence": f.evidence,
            }
            for f in findings
        ],
        "transformation_history": prov.transformation_history if prov else [],
        "audit_events": [
            {
                "id": str(a.id),
                "action": a.action,
                "actor_email": actor_email or "System",
                "created_at": a.created_at.isoformat(),
                "details": a.details or {},
            }
            for a, actor_email in audit_rows
        ],
        "synthetic_notice": "SYNTHETIC DEMO PARCELS — NOT OFFICIAL GOVERNMENT LAND RECORDS",
    }
