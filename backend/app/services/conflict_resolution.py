"""AI-assisted conflict explanation and rule-grounded review recommendations."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.telemetry import langfuse_callback_handler
from app.models.entities import (
    AgentExecution,
    AuditLog,
    HarmonizedLandRecord,
    ParcelMatchCandidate,
    RawLandRecord,
    RecordProvenance,
    UploadedFile,
    ValidationResult,
)
from app.rag.retrieval import retrieve_rules

logger = logging.getLogger(__name__)

GOVERNANCE_NOTICE = (
    "Advisory review assistance only. This system never automatically declares legal ownership "
    "or makes final legal decisions. Human approval is required before accepting any reconciliation decision."
)


class StructuredConflictAdvice(BaseModel):
    summary: str = Field(description="Concise summary of differences across sources")
    explanation: str = Field(description="Detailed explanation of why this match or conflict was flagged")
    recommended_actions: list[str] = Field(description="Actionable human review steps grounded in evidence")


def _record_context(db: Session, record: HarmonizedLandRecord) -> dict[str, Any]:
    prov = db.scalar(select(RecordProvenance).where(RecordProvenance.harmonized_record_id == record.id))
    raw = db.get(RawLandRecord, prov.raw_record_id) if prov else None
    uploaded = db.get(UploadedFile, raw.uploaded_file_id) if raw else None
    findings = db.scalars(
        select(ValidationResult).where(ValidationResult.harmonized_record_id == record.id)
    ).all()
    return {
        "record_id": str(record.id),
        "plot_id": record.plot_id,
        "owner_name": record.owner_name,
        "area_acres": float(record.area_acres) if record.area_acres is not None else None,
        "land_use": record.land_use,
        "recorded_at": record.recorded_at.isoformat() if record.recorded_at else None,
        "source_crs": record.source_crs,
        "source_file": uploaded.original_filename if uploaded else None,
        "row_number": raw.row_number if raw else None,
        "findings": [{"code": f.code, "severity": f.severity.value, "message": f.message} for f in findings],
    }


def _deterministic_explanation(
    candidate: ParcelMatchCandidate,
    ctx_a: dict[str, Any],
    ctx_b: dict[str, Any],
    rules: list[dict[str, Any]],
) -> dict[str, Any]:
    diffs = candidate.field_differences or {}
    signals = candidate.signals or {}
    reasons: list[str] = []
    actions: list[str] = []

    if diffs.get("owner_name", {}).get("conflict"):
        reasons.append(
            f"Owner names differ between {ctx_a.get('source_file') or 'Source A'} ('{ctx_a.get('owner_name')}') "
            f"and {ctx_b.get('source_file') or 'Source B'} ('{ctx_b.get('owner_name')}')."
        )
        actions.append("Verify recorded holder against original title/deed registers before approving a merged record.")

    area_diff = diffs.get("area_acres", {})
    if area_diff.get("conflict"):
        reasons.append(
            f"Area differs by {area_diff.get('diff_pct')}% "
            f"({area_diff.get('a')} acres vs {area_diff.get('b')} acres)."
        )
        actions.append("Inspect original area units and compare reported area against polygon geometry.")

    if diffs.get("land_use", {}).get("conflict"):
        reasons.append(
            f"Land-use classifications conflict ('{ctx_a.get('land_use')}' vs '{ctx_b.get('land_use')}')."
        )
        actions.append("Confirm current zoning and planning classification with department records.")

    iou = signals.get("geometric_iou")
    dist_m = signals.get("centroid_distance_m")
    if iou is not None or dist_m is not None:
        reasons.append(
            f"Spatial evidence: geometric IoU = {iou if iou is not None else 'N/A'}, "
            f"centroid distance = {dist_m if dist_m is not None else 'N/A'} m."
        )

    if not reasons:
        reasons.append(
            f"Records classified as '{candidate.match_classification}' with deterministic confidence "
            f"{float(candidate.confidence_score):.2%}."
        )
    if not actions:
        actions.append("Confirm whether these records represent the same physical parcel or separate adjacent parcels.")

    if rules:
        actions.append(f"Consult indexed policy '{rules[0]['title']}' ({rules[0]['document_rule_key']}).")

    summary = f"{candidate.match_classification.replace('_', ' ').title()} ({float(candidate.confidence_score):.1%} confidence): " + " ".join(reasons[:2])
    return {
        "mode": "deterministic_evidence",
        "summary": summary,
        "explanation": " ".join(reasons),
        "recommended_actions": actions,
        "supporting_evidence": {
            "confidence_score": float(candidate.confidence_score),
            "signals": signals,
            "field_differences": diffs,
            "record_a": ctx_a,
            "record_b": ctx_b,
        },
        "cited_rules": [
            {
                "rule_key": r["document_rule_key"],
                "title": r["title"],
                "source_reference": r["source_reference"],
                "similarity": r["similarity"],
                "excerpt": r["content"][:260],
            }
            for r in rules
        ],
        "governance_notice": GOVERNANCE_NOTICE,
        "human_approval_required": True,
        "generated_at": datetime.now(UTC).isoformat(),
    }


def explain_match_candidate(
    db: Session,
    *,
    candidate_id: UUID,
    workspace_id: UUID,
    user_id: UUID | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Generate an evidence-backed conflict explanation grounded in indexed land rules."""
    candidate = db.scalar(
        select(ParcelMatchCandidate).where(
            ParcelMatchCandidate.id == candidate_id,
            ParcelMatchCandidate.workspace_id == workspace_id,
        )
    )
    if candidate is None:
        raise LookupError("Match candidate not found")

    rec_a = db.get(HarmonizedLandRecord, candidate.record_a_id)
    rec_b = db.get(HarmonizedLandRecord, candidate.record_b_id)
    if rec_a is None or rec_b is None:
        raise LookupError("Associated harmonized records not found")

    ctx_a = _record_context(db, rec_a)
    ctx_b = _record_context(db, rec_b)

    query = (
        f"Land record conflict resolution rules for {candidate.match_classification}: "
        f"plot {rec_a.plot_id}, owner discrepancy, area discrepancy, land use conflict, parcel overlap"
    )
    rules = retrieve_rules(db, workspace_id=workspace_id, query=query, limit=4)
    result = _deterministic_explanation(candidate, ctx_a, ctx_b, rules)

    gemini_key = settings.gemini_api_key.get_secret_value().strip() if settings.gemini_api_key else ""
    if use_llm and gemini_key:
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI

            llm = ChatGoogleGenerativeAI(model=settings.gemini_chat_model, google_api_key=gemini_key, temperature=0)
            structured = llm.with_structured_output(StructuredConflictAdvice, method="json_schema")
            prompt = (
                "You are a geospatial data reconciliation assistant. Explain the detected land record conflict "
                "using ONLY the provided evidence and cited rules. Never declare legal ownership or make final legal decisions. "
                "Always state that human approval is required.\n"
                f"Evidence: {result['supporting_evidence']}\n"
                f"Cited Rules: {result['cited_rules']}"
            )
            cb = langfuse_callback_handler()
            cfg = {"callbacks": [cb]} if cb is not None else {}
            advice = structured.invoke(prompt, config=cfg)
            result["mode"] = f"gemini:{settings.gemini_chat_model}"
            result["summary"] = advice.summary
            result["explanation"] = advice.explanation
            result["recommended_actions"] = advice.recommended_actions
        except Exception:
            logger.exception("Gemini conflict explanation failed; falling back to deterministic explanation")

    candidate.ai_explanation = result
    if user_id is not None:
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=user_id,
                action="reconciliation.ai_explained",
                object_type="parcel_match_candidate",
                object_id=candidate.id,
                details={"mode": result["mode"], "classification": candidate.match_classification},
            )
        )
    db.commit()
    return result


def analyze_job_conflicts(db: Session, *, job_id: UUID, workspace_id: UUID) -> dict[str, Any]:
    """LangGraph workflow helper: generate deterministic rule-grounded explanations for conflict candidates."""
    candidates = db.scalars(
        select(ParcelMatchCandidate).where(
            ParcelMatchCandidate.job_id == job_id,
            ParcelMatchCandidate.workspace_id == workspace_id,
            ParcelMatchCandidate.match_classification == "conflict_match",
        )
    ).all()
    explained = 0
    for cand in candidates:
        if cand.ai_explanation is None:
            rec_a = db.get(HarmonizedLandRecord, cand.record_a_id)
            rec_b = db.get(HarmonizedLandRecord, cand.record_b_id)
            if rec_a and rec_b:
                ctx_a = _record_context(db, rec_a)
                ctx_b = _record_context(db, rec_b)
                rules = retrieve_rules(
                    db,
                    workspace_id=workspace_id,
                    query="Land record conflict resolution rules for owner, area, and land use discrepancies",
                    limit=3,
                )
                cand.ai_explanation = _deterministic_explanation(cand, ctx_a, ctx_b, rules)
                explained += 1
    db.add(
        AgentExecution(
            job_id=job_id,
            agent_name="conflict_resolution",
            status="completed",
            attempt=1,
            input_summary={"conflict_candidates": len(candidates)},
            output_summary={"explained_conflicts": explained},
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
    )
    db.commit()
    return {"conflict_candidates": len(candidates), "explained_conflicts": explained}
