"""Authenticated endpoints for synthetic land dataset generation and direct ingestion."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import User, WorkspaceMembership
from app.services.ingestion import DuplicateUpload, IngestionError, UploadPayload, ingest_files
from app.services.synthetic_generator import (
    ALL_ISSUE_TYPES,
    ComplexityLevel,
    DepartmentType,
    ExportFormat,
    SYNTHETIC_NOTICE,
    generate_synthetic_dataset,
)

router = APIRouter(prefix="/generator", tags=["synthetic dataset generator"])


class GeneratorRequest(BaseModel):
    department: DepartmentType = "revenue"
    record_count: int = Field(default=25, ge=1, le=2000)
    export_format: ExportFormat = "geojson"
    error_percentage: float = Field(default=20.0, ge=0.0, le=100.0)
    complexity: ComplexityLevel = "standard"
    issues: list[str] | None = None
    seed: int | None = Field(default=42, ge=0, le=1_000_000_000)


class MultiDepartmentIngestRequest(BaseModel):
    departments: list[DepartmentType] = Field(default_factory=lambda: ["revenue", "survey"], min_length=1, max_length=4)
    record_count: int = Field(default=20, ge=1, le=1000)
    export_format: ExportFormat = "geojson"
    error_percentage: float = Field(default=25.0, ge=0.0, le=100.0)
    complexity: ComplexityLevel = "standard"
    issues: list[str] | None = None
    seed: int | None = Field(default=42, ge=0, le=1_000_000_000)
    source_name: str = Field(default="Synthetic Multi-Department Batch", min_length=1, max_length=200)


class GeneratorPreviewResponse(BaseModel):
    department: DepartmentType
    export_format: ExportFormat
    filename: str
    record_count: int
    size_bytes: int
    columns: list[str]
    injected_issues: dict[str, int]
    available_issues: list[str]
    preview_rows: list[dict[str, Any]]
    notice: str


def _workspace_id(db: Session, user_id: UUID) -> UUID:
    membership = db.scalars(
        select(WorkspaceMembership)
        .where(WorkspaceMembership.user_id == user_id)
        .order_by(WorkspaceMembership.created_at)
    ).first()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return membership.workspace_id


@router.post("/preview", response_model=GeneratorPreviewResponse)
def preview_synthetic_dataset(
    payload: GeneratorRequest,
    user: User = Depends(get_current_user),
) -> GeneratorPreviewResponse:
    generated = generate_synthetic_dataset(
        department=payload.department,
        record_count=payload.record_count,
        export_format=payload.export_format,
        error_percentage=payload.error_percentage,
        complexity=payload.complexity,
        issues=payload.issues,
        seed=payload.seed,
    )
    return GeneratorPreviewResponse(
        department=generated.department,
        export_format=generated.export_format,
        filename=generated.filename,
        record_count=generated.record_count,
        size_bytes=len(generated.content),
        columns=generated.columns,
        injected_issues=generated.injected_issues,
        available_issues=ALL_ISSUE_TYPES,
        preview_rows=generated.preview_rows,
        notice=generated.notice,
    )


@router.post("/download")
def download_synthetic_dataset(
    payload: GeneratorRequest,
    user: User = Depends(get_current_user),
) -> Response:
    generated = generate_synthetic_dataset(
        department=payload.department,
        record_count=payload.record_count,
        export_format=payload.export_format,
        error_percentage=payload.error_percentage,
        complexity=payload.complexity,
        issues=payload.issues,
        seed=payload.seed,
    )
    return Response(
        content=generated.content,
        media_type=generated.media_type,
        headers={"Content-Disposition": f'attachment; filename="{generated.filename}"'},
    )


@router.post("/ingest", status_code=status.HTTP_201_CREATED)
def generate_and_ingest(
    payload: MultiDepartmentIngestRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_id = _workspace_id(db, user.id)
    upload_payloads: list[UploadPayload] = []
    summaries: list[dict[str, Any]] = []

    for idx, dept in enumerate(payload.departments):
        dept_seed = (payload.seed + idx * 17) if payload.seed is not None else None
        generated = generate_synthetic_dataset(
            department=dept,
            record_count=payload.record_count,
            export_format=payload.export_format,
            error_percentage=payload.error_percentage,
            complexity=payload.complexity,
            issues=payload.issues,
            seed=dept_seed,
        )
        upload_payloads.append(
            UploadPayload(
                filename=generated.filename,
                media_type=generated.media_type,
                content=generated.content,
            )
        )
        summaries.append({
            "department": dept,
            "filename": generated.filename,
            "record_count": generated.record_count,
            "injected_issues": generated.injected_issues,
        })

    try:
        result = ingest_files(
            db,
            workspace_id=workspace_id,
            user_id=user.id,
            source_name=payload.source_name,
            jurisdiction="Synthetic Demo Jurisdiction",
            default_crs="EPSG:4326",
            files=upload_payloads,
        )
    except DuplicateUpload as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Identical synthetic dataset already exists in this workspace. Change the seed or record count to generate a new batch.",
        ) from exc
    except IngestionError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return {
        "job_id": str(result.job_id),
        "workspace_id": str(result.workspace_id),
        "source_id": str(result.source_id),
        "status": result.status,
        "total_records": result.total_records,
        "files": [
            {
                "id": str(f.id),
                "filename": f.filename,
                "detected_format": f.detected_format,
                "row_count": f.row_count,
                "columns": f.columns,
            }
            for f in result.files
        ],
        "generated_summaries": summaries,
        "notice": SYNTHETIC_NOTICE,
    }
