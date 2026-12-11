"""Authenticated endpoint for canonical land-record quality checks."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import (
    DuplicateRecord,
    HarmonizedLandRecord,
    ParcelMatchCandidate,
    ProcessingJob,
    QualitySnapshot,
    RawLandRecord,
    RecordStatus,
    User,
    ValidationResult,
    WorkspaceMembership,
)
from app.schemas.quality import QualityReportResponse
from app.services.quality_assurance import run_quality_assurance
from app.services.quality_scoring import QUALITY_FORMULAS, persist_quality_snapshots

router = APIRouter(prefix="/quality", tags=["data quality"])


@router.get("/jobs/{job_id}/metrics")
def get_job_quality_metrics(
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id, ProcessingJob.workspace_id.in_(workspace_ids)))
    if job is None:
        raise HTTPException(status_code=404, detail="Processing job not found")

    snapshots = db.scalars(select(QualitySnapshot).where(QualitySnapshot.job_id == job.id)).all()
    if not snapshots:
        persist_quality_snapshots(db, job_id=job.id)
        db.commit()
        snapshots = db.scalars(select(QualitySnapshot).where(QualitySnapshot.job_id == job.id)).all()

    by_phase = {
        snap.phase: {
            "schema_completeness": float(snap.schema_completeness),
            "attribute_consistency": float(snap.attribute_consistency),
            "duplicate_rate": float(snap.duplicate_rate),
            "geometry_validity": float(snap.geometry_validity),
            "area_consistency": float(snap.area_consistency),
            "crs_validity": float(snap.crs_validity),
            "overall_score": float(snap.overall_score),
            "formula_details": snap.formula_details,
        }
        for snap in snapshots
    }
    raw_count = db.scalar(select(func.count()).select_from(RawLandRecord).where(RawLandRecord.job_id == job.id)) or 0
    records = db.scalars(select(HarmonizedLandRecord).where(HarmonizedLandRecord.job_id == job.id)).all()
    harmonized_count = len(records)
    expected_cells = harmonized_count * 5
    missing_cells = sum(
        1 for r in records for val in (r.plot_id, r.owner_name, r.area_acres, r.recorded_at, r.geometry)
        if val is None or str(val).strip() == ""
    )
    missing_field_pct = round(100.0 * missing_cells / expected_cells, 2) if expected_cells else 0.0
    duplicate_count = db.scalar(select(func.count()).select_from(DuplicateRecord).where(DuplicateRecord.job_id == job.id)) or 0
    conflict_count = db.scalar(
        select(func.count()).select_from(ParcelMatchCandidate).where(
            ParcelMatchCandidate.job_id == job.id,
            ParcelMatchCandidate.match_classification == "conflict_match",
        )
    ) or 0
    invalid_geom_count = sum(1 for r in records if r.geometry is None or r.status == RecordStatus.INVALID)
    dist_rows = db.execute(
        select(ValidationResult.code, ValidationResult.severity, func.count())
        .where(ValidationResult.job_id == job.id)
        .group_by(ValidationResult.code, ValidationResult.severity)
        .order_by(func.count().desc())
    ).all()
    duration_ms = (
        round((job.finished_at - job.started_at).total_seconds() * 1000, 2)
        if job.started_at and job.finished_at and job.finished_at >= job.started_at
        else None
    )

    return {
        "job_id": str(job.id),
        "before_harmonization": by_phase.get("before_harmonization"),
        "after_harmonization": by_phase.get("after_harmonization"),
        "formulas": QUALITY_FORMULAS,
        "analytics": {
            "records_ingested": int(raw_count),
            "records_harmonized": int(harmonized_count),
            "missing_field_pct": missing_field_pct,
            "duplicate_candidate_count": int(duplicate_count),
            "conflict_count": int(conflict_count),
            "invalid_geometry_count": int(invalid_geom_count),
            "processing_duration_ms": duration_ms,
            "validation_rule_failure_distribution": [
                {"code": code, "severity": sev.value, "count": int(cnt)} for code, sev, cnt in dist_rows
            ],
            "score_disclaimer": (
                "Quality metrics measure deterministic completeness, consistency, and validation compliance. "
                "They do not represent a probability of legal correctness or ownership."
            ),
        },
    }


@router.post("/jobs/{job_id}/run", response_model=QualityReportResponse)
def run_job_quality_assurance(
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QualityReportResponse:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id, ProcessingJob.workspace_id.in_(workspace_ids)))
    if job is None:
        raise HTTPException(status_code=404, detail="Processing job not found")
    try:
        result = run_quality_assurance(db, job_id=job.id, workspace_id=job.workspace_id, user_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return QualityReportResponse(**result)
