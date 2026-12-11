"""Authenticated endpoint for what-if matching threshold simulations."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import ProcessingJob, User, WorkspaceMembership
from app.services.matching import MatchingConfig
from app.services.simulator import run_what_if_simulation

router = APIRouter(prefix="/simulator", tags=["what-if simulator"])


class SimulationRequest(BaseModel):
    job_ids: list[UUID] = Field(min_length=1, max_length=10)
    match_threshold: float = Field(default=0.65, ge=0.1, le=1.0)
    duplicate_threshold: float = Field(default=0.85, ge=0.2, le=1.0)
    area_tolerance_pct: float = Field(default=15.0, ge=0.0, le=100.0)
    min_iou_for_match: float = Field(default=0.0, ge=0.0, le=1.0)
    max_centroid_distance_m: float = Field(default=500.0, ge=10.0, le=10000.0)
    id_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    source_ref_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    area_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    iou_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    distance_weight: float = Field(default=0.10, ge=0.0, le=1.0)


@router.post("/run")
def simulate_matching(
    payload: SimulationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_ids = db.scalars(
        select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    ).all()
    if not workspace_ids:
        raise HTTPException(status_code=404, detail="Workspace not found")

    jobs = db.scalars(
        select(ProcessingJob).where(
            ProcessingJob.id.in_(payload.job_ids),
            ProcessingJob.workspace_id.in_(workspace_ids),
        )
    ).all()
    if len(jobs) != len(set(payload.job_ids)):
        raise HTTPException(status_code=404, detail="One or more processing jobs were not found")

    config = MatchingConfig(
        id_weight=payload.id_weight,
        source_ref_weight=payload.source_ref_weight,
        area_weight=payload.area_weight,
        iou_weight=payload.iou_weight,
        distance_weight=payload.distance_weight,
        match_threshold=payload.match_threshold,
        duplicate_threshold=payload.duplicate_threshold,
        max_centroid_distance_m=payload.max_centroid_distance_m,
        area_tolerance_pct=payload.area_tolerance_pct,
        min_iou_for_match=payload.min_iou_for_match,
    )
    try:
        return run_what_if_simulation(
            db,
            job_ids=payload.job_ids,
            workspace_id=jobs[0].workspace_id,
            simulated_config=config,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
