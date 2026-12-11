"""Authenticated reconciliation, conflict resolution, and provenance inspection endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.entities import (
    AuditLog,
    HarmonizedLandRecord,
    ParcelMatchCandidate,
    ProcessingJob,
    RawLandRecord,
    RecordProvenance,
    RecordStatus,
    UploadedFile,
    User,
    ValidationResult,
    WorkspaceMembership,
)
from app.services.conflict_resolution import explain_match_candidate

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


class MatchDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected", "correction_requested"]
    notes: str | None = Field(default=None, max_length=1000)
    evidence_attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=10)


class ExplainRequest(BaseModel):
    use_llm: bool = False


def _job_for_user(db: Session, job_id: UUID, user_id: UUID) -> ProcessingJob:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id, ProcessingJob.workspace_id.in_(workspace_ids)))
    if job is None:
        raise HTTPException(status_code=404, detail="Processing job not found")
    return job


def _serialize_record(
    rec: HarmonizedLandRecord,
    prov: RecordProvenance | None,
    raw: RawLandRecord | None,
    uploaded: UploadedFile | None,
) -> dict[str, Any]:
    return {
        "id": str(rec.id),
        "plot_id": rec.plot_id,
        "owner_name": rec.owner_name,
        "area_acres": float(rec.area_acres) if rec.area_acres is not None else None,
        "original_area_value": float(rec.original_area_value) if rec.original_area_value is not None else None,
        "original_area_unit": rec.original_area_unit,
        "conversion_rule_id": rec.conversion_rule_id,
        "conversion_metadata": rec.conversion_metadata or {},
        "state_code": rec.state_code,
        "district_code": rec.district_code,
        "tehsil": rec.tehsil,
        "village": rec.village,
        "land_use": rec.land_use,
        "recorded_at": rec.recorded_at.isoformat() if rec.recorded_at else None,
        "source_crs": rec.source_crs,
        "status": rec.status.value,
        "quality_score": float(rec.quality_score) if rec.quality_score is not None else None,
        "source_file": uploaded.original_filename if uploaded else None,
        "file_sha256": uploaded.sha256 if uploaded else None,
        "row_number": raw.row_number if raw else None,
        "original_data": raw.original_data if raw else {},
        "transformation_history": prov.transformation_history if prov else [],
    }


@router.get("/jobs/{job_id}")
def get_reconciliation_view(
    job_id: UUID,
    classification: str | None = Query(default=None),
    review_status: str | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = _job_for_user(db, job_id, user.id)
    records = db.scalars(
        select(HarmonizedLandRecord).where(HarmonizedLandRecord.job_id == job.id).order_by(HarmonizedLandRecord.plot_id.asc().nullslast())
    ).all()
    rec_ids = [r.id for r in records]
    provs = db.scalars(select(RecordProvenance).where(RecordProvenance.harmonized_record_id.in_(rec_ids))).all() if rec_ids else []
    prov_by_rec = {p.harmonized_record_id: p for p in provs}
    raw_ids = [p.raw_record_id for p in provs]
    raws = db.scalars(select(RawLandRecord).where(RawLandRecord.id.in_(raw_ids))).all() if raw_ids else []
    raw_by_id = {r.id: r for r in raws}
    file_ids = list({r.uploaded_file_id for r in raws})
    files = db.scalars(select(UploadedFile).where(UploadedFile.id.in_(file_ids))).all() if file_ids else []
    file_by_id = {f.id: f for f in files}

    rec_map = {
        r.id: _serialize_record(
            r,
            prov_by_rec.get(r.id),
            raw_by_id.get(prov_by_rec[r.id].raw_record_id) if r.id in prov_by_rec else None,
            file_by_id.get(raw_by_id[prov_by_rec[r.id].raw_record_id].uploaded_file_id)
            if r.id in prov_by_rec and prov_by_rec[r.id].raw_record_id in raw_by_id
            else None,
        )
        for r in records
    }

    all_candidates = db.scalars(
        select(ParcelMatchCandidate)
        .where(ParcelMatchCandidate.job_id == job.id)
        .order_by(ParcelMatchCandidate.confidence_score.desc())
    ).all()

    matched_ids: set[UUID] = set()
    for c in all_candidates:
        matched_ids.add(c.record_a_id)
        matched_ids.add(c.record_b_id)

    term = search.strip().lower() if search and search.strip() else None
    filtered_candidates = []
    for c in all_candidates:
        if float(c.confidence_score) < min_confidence:
            continue
        if classification and classification != "all" and c.match_classification != classification:
            continue
        if review_status and review_status != "all" and c.review_status != review_status:
            continue
        ra = rec_map.get(c.record_a_id, {})
        rb = rec_map.get(c.record_b_id, {})
        if term:
            haystack = " ".join(
                str(x or "") for x in (ra.get("plot_id"), ra.get("owner_name"), rb.get("plot_id"), rb.get("owner_name"), ra.get("source_file"), rb.get("source_file"))
            ).lower()
            if term not in haystack:
                continue
        filtered_candidates.append({
            "id": str(c.id),
            "confidence_score": float(c.confidence_score),
            "match_classification": c.match_classification,
            "signals": c.signals,
            "field_differences": c.field_differences,
            "conflict_reasons": c.conflict_reasons or [],
            "recommended_action": c.recommended_action,
            "evidence_attachments": c.evidence_attachments or [],
            "review_status": c.review_status,
            "reviewed_by": str(c.reviewed_by) if c.reviewed_by else None,
            "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None,
            "review_notes": c.review_notes,
            "ai_explanation": c.ai_explanation,
            "record_a": ra,
            "record_b": rb,
        })

    unmatched = [
        rec_map[r.id]
        for r in records
        if r.id not in matched_ids
        and (not term or term in f"{r.plot_id or ''} {r.owner_name or ''}".lower())
    ]

    return {
        "job_id": str(job.id),
        "summary": {
            "total_records": len(records),
            "matched_records": len(matched_ids),
            "unmatched_records": len(records) - len(matched_ids),
            "total_candidates": len(all_candidates),
            "conflict_count": sum(1 for c in all_candidates if c.match_classification == "conflict_match"),
            "duplicate_candidates": sum(1 for c in all_candidates if c.match_classification == "duplicate_candidate"),
            "pending_reviews": sum(1 for c in all_candidates if c.review_status == "pending"),
            "approved_reviews": sum(1 for c in all_candidates if c.review_status == "approved"),
            "rejected_reviews": sum(1 for c in all_candidates if c.review_status == "rejected"),
            "correction_requested_reviews": sum(1 for c in all_candidates if c.review_status == "correction_requested"),
        },
        "candidates": filtered_candidates,
        "unmatched_records": unmatched,
    }


@router.post("/candidates/{candidate_id}/decision")
def decide_match_candidate(
    candidate_id: UUID,
    payload: MatchDecisionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    candidate = db.scalar(
        select(ParcelMatchCandidate).where(
            ParcelMatchCandidate.id == candidate_id,
            ParcelMatchCandidate.workspace_id.in_(workspace_ids),
        )
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="Match candidate not found")

    now = datetime.now(UTC)
    candidate.review_status = payload.decision
    candidate.reviewed_by = user.id
    candidate.reviewed_at = now
    candidate.review_notes = payload.notes
    if payload.evidence_attachments:
        candidate.evidence_attachments = [*(candidate.evidence_attachments or []), *payload.evidence_attachments]

    for rec_id in (candidate.record_a_id, candidate.record_b_id):
        prov = db.scalar(select(RecordProvenance).where(RecordProvenance.harmonized_record_id == rec_id))
        if prov:
            history = list(prov.transformation_history or [])
            history.append({
                "operation": "human_reconciliation_decision",
                "candidate_id": str(candidate.id),
                "decision": payload.decision,
                "notes": payload.notes,
                "decided_by": user.email,
                "timestamp": now.isoformat(),
            })
            prov.transformation_history = history

        rec = db.get(HarmonizedLandRecord, rec_id)
        if rec and payload.decision == "correction_requested":
            rec.status = RecordStatus.NEEDS_REVIEW
        elif rec and payload.decision == "approved" and rec.status == RecordStatus.CONFLICT:
            # Only mark valid if no other pending conflict candidates reference this record
            other_pending = db.scalar(
                select(ParcelMatchCandidate.id).where(
                    ParcelMatchCandidate.job_id == candidate.job_id,
                    ParcelMatchCandidate.id != candidate.id,
                    ParcelMatchCandidate.match_classification == "conflict_match",
                    ParcelMatchCandidate.review_status == "pending",
                    (ParcelMatchCandidate.record_a_id == rec_id) | (ParcelMatchCandidate.record_b_id == rec_id),
                ).limit(1)
            )
            if other_pending is None:
                rec.status = RecordStatus.VALID

    db.add(
        AuditLog(
            workspace_id=candidate.workspace_id,
            actor_id=user.id,
            action=f"reconciliation.{payload.decision}",
            object_type="parcel_match_candidate",
            object_id=candidate.id,
            details={"job_id": str(candidate.job_id), "decision": payload.decision, "notes": payload.notes},
        )
    )
    db.commit()
    return {
        "id": str(candidate.id),
        "review_status": candidate.review_status,
        "reviewed_at": now.isoformat(),
        "review_notes": candidate.review_notes,
    }


@router.post("/candidates/{candidate_id}/explain")
def explain_candidate(
    candidate_id: UUID,
    payload: ExplainRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    candidate = db.scalar(
        select(ParcelMatchCandidate).where(
            ParcelMatchCandidate.id == candidate_id,
            ParcelMatchCandidate.workspace_id.in_(workspace_ids),
        )
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="Match candidate not found")
    return explain_match_candidate(
        db,
        candidate_id=candidate.id,
        workspace_id=candidate.workspace_id,
        user_id=user.id,
        use_llm=payload.use_llm,
    )


@router.get("/records/{record_id}/provenance")
def get_record_provenance(
    record_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workspace_ids = select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)
    rec = db.scalar(
        select(HarmonizedLandRecord).where(
            HarmonizedLandRecord.id == record_id,
            HarmonizedLandRecord.workspace_id.in_(workspace_ids),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Harmonized record not found")

    prov = db.scalar(select(RecordProvenance).where(RecordProvenance.harmonized_record_id == rec.id))
    raw = db.get(RawLandRecord, prov.raw_record_id) if prov else None
    uploaded = db.get(UploadedFile, raw.uploaded_file_id) if raw else None
    findings = db.scalars(select(ValidationResult).where(ValidationResult.harmonized_record_id == rec.id)).all()
    decisions = db.scalars(
        select(ParcelMatchCandidate).where(
            (ParcelMatchCandidate.record_a_id == rec.id) | (ParcelMatchCandidate.record_b_id == rec.id)
        )
    ).all()

    return {
        "record_id": str(rec.id),
        "job_id": str(rec.job_id),
        "source_file": {
            "id": str(uploaded.id),
            "filename": uploaded.original_filename,
            "sha256": uploaded.sha256,
            "format": uploaded.detected_format,
            "size_bytes": uploaded.size_bytes,
            "uploaded_at": uploaded.created_at.isoformat(),
        } if uploaded else None,
        "raw_record": {
            "id": str(raw.id),
            "row_number": raw.row_number,
            "source_key": raw.source_key,
            "original_data": raw.original_data,
            "created_at": raw.created_at.isoformat(),
        } if raw else None,
        "harmonized_record": {
            "plot_id": rec.plot_id,
            "owner_name": rec.owner_name,
            "area_acres": float(rec.area_acres) if rec.area_acres is not None else None,
            "original_area_value": float(rec.original_area_value) if rec.original_area_value is not None else None,
            "original_area_unit": rec.original_area_unit,
            "conversion_rule_id": rec.conversion_rule_id,
            "conversion_metadata": rec.conversion_metadata or {},
            "state_code": rec.state_code,
            "district_code": rec.district_code,
            "tehsil": rec.tehsil,
            "village": rec.village,
            "land_use": rec.land_use,
            "recorded_at": rec.recorded_at.isoformat() if rec.recorded_at else None,
            "source_crs": rec.source_crs,
            "status": rec.status.value,
            "quality_score": float(rec.quality_score) if rec.quality_score is not None else None,
        },
        "transformation_history": prov.transformation_history if prov else [],
        "validation_results": [
            {
                "id": str(f.id),
                "code": f.code,
                "severity": f.severity.value,
                "message": f.message,
                "suggested_action": f.suggested_action,
                "evidence": f.evidence,
                "created_at": f.created_at.isoformat(),
            }
            for f in findings
        ],
        "review_decisions": [
            {
                "candidate_id": str(d.id),
                "classification": d.match_classification,
                "confidence_score": float(d.confidence_score),
                "review_status": d.review_status,
                "review_notes": d.review_notes,
                "reviewed_at": d.reviewed_at.isoformat() if d.reviewed_at else None,
            }
            for d in decisions
        ],
    }
