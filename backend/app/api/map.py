"""Workspace-scoped GeoJSON features for the parcel map."""

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import (
    HarmonizedLandRecord,
    RawLandRecord,
    RecordProvenance,
    RecordStatus,
    UploadedFile,
    User,
    ValidationResult,
    WorkspaceMembership,
)
from app.schemas.map import ParcelFeatureCollection

router = APIRouter(prefix="/map", tags=["GIS map"])


@router.get("/parcels")
def get_parcel_features(
    status: RecordStatus | None = None,
    job_id: UUID | None = None,
    source_file: str | None = Query(default=None, max_length=255),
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
            HarmonizedLandRecord.land_use,
            HarmonizedLandRecord.source_crs,
            HarmonizedLandRecord.recorded_at,
            HarmonizedLandRecord.status,
            HarmonizedLandRecord.quality_score,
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

    features = []
    for row in db.execute(query):
        features.append(
            {
                "type": "Feature",
                "id": str(row.id),
                "geometry": json.loads(row.geometry_json),
                "properties": {
                    "id": str(row.id),
                    "job_id": str(row.job_id),
                    "plot_id": row.plot_id,
                    "owner_name": row.owner_name,
                    "area_acres": float(row.area_acres) if row.area_acres is not None else None,
                    "land_use": row.land_use,
                    "source_crs": row.source_crs,
                    "source_file": row.source_file,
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
    """Return GeoJSON polygons representing spatial intersections between overlapping parcels."""
    workspace_ids = db.scalars(
        select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    ).all()
    if not workspace_ids:
        return {"type": "FeatureCollection", "features": [], "count": 0}

    sql = """
        SELECT a.id AS first_id, b.id AS second_id,
               a.plot_id AS first_plot, b.plot_id AS second_plot,
               ST_Area(ST_CollectionExtract(ST_Intersection(a.geometry, b.geometry), 3)::geography) AS overlap_sqm,
               ST_AsGeoJSON(ST_CollectionExtract(ST_Intersection(a.geometry, b.geometry), 3), 6) AS overlap_json
        FROM harmonized_land_records AS a
        JOIN harmonized_land_records AS b ON a.id < b.id
        WHERE a.workspace_id = ANY(:ws_ids) AND b.workspace_id = ANY(:ws_ids)
          AND (:job_id IS NULL OR (a.job_id = :job_id AND b.job_id = :job_id))
          AND a.geometry IS NOT NULL AND b.geometry IS NOT NULL
          AND a.plot_id IS DISTINCT FROM b.plot_id
          AND GeometryType(a.geometry) IN ('POLYGON', 'MULTIPOLYGON')
          AND GeometryType(b.geometry) IN ('POLYGON', 'MULTIPOLYGON')
          AND ST_IsValid(a.geometry) AND ST_IsValid(b.geometry)
          AND ST_Intersects(a.geometry, b.geometry)
          AND ST_Area(ST_CollectionExtract(ST_Intersection(a.geometry, b.geometry), 3)::geography) > 1.0
        LIMIT 500
    """
    rows = db.execute(
        text(sql),
        {"ws_ids": list(workspace_ids), "job_id": job_id},
    ).mappings().all()

    features = []
    for row in rows:
        if not row["overlap_json"]:
            continue
        features.append({
            "type": "Feature",
            "id": f"{row['first_id']}-{row['second_id']}",
            "geometry": json.loads(row["overlap_json"]),
            "properties": {
                "first_id": str(row["first_id"]),
                "second_id": str(row["second_id"]),
                "first_plot": row["first_plot"],
                "second_plot": row["second_plot"],
                "overlap_sqm": round(float(row["overlap_sqm"]), 2),
            },
        })
    return {"type": "FeatureCollection", "features": features, "count": len(features)}
