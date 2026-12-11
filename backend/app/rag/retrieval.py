"""Workspace-scoped semantic retrieval from PostgreSQL pgvector with citations & staleness checks."""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import LandDataRule
from app.rag.embeddings import get_embeddings


def _staleness_warning(meta: dict[str, Any]) -> tuple[bool, str | None]:
    if meta.get("superseded"):
        by_ver = meta.get("superseded_by_version")
        return True, f"Superseded by version {by_ver}" if by_ver else "Superseded by a newer version"
    eff_to = meta.get("effective_to")
    if eff_to:
        try:
            if date.fromisoformat(str(eff_to)) < date.today():
                return True, f"Document effective period ended on {eff_to}"
        except ValueError:
            pass
    return False, None


def retrieve_rules(
    db: Session,
    *,
    workspace_id: UUID,
    query: str,
    limit: int = 5,
    jurisdiction: str | None = None,
) -> list[dict[str, Any]]:
    vector = get_embeddings().embed_query(query)
    if len(vector) != settings.embedding_dimensions:
        raise ValueError("Embedding provider returned a query vector with the wrong dimensions")
    distance = LandDataRule.embedding.cosine_distance(vector).label("distance")
    stmt = (
        select(LandDataRule, distance)
        .where(
            LandDataRule.active.is_(True),
            LandDataRule.embedding.is_not(None),
            or_(LandDataRule.workspace_id == workspace_id, LandDataRule.workspace_id.is_(None)),
        )
        .order_by(distance)
        .limit(max(1, min(limit * 2 if jurisdiction else limit, 30)))
    )
    rows = db.execute(stmt).all()

    results: list[dict[str, Any]] = []
    jur_norm = jurisdiction.strip().casefold() if jurisdiction and jurisdiction.strip() else None
    for rule, distance_value in rows:
        meta = rule.metadata_json or {}
        if jur_norm and meta.get("jurisdiction") and jur_norm not in str(meta["jurisdiction"]).casefold():
            continue
        is_stale, stale_warning = _staleness_warning(meta)
        section_citation = meta.get("section_citation") or f"Chunk {meta.get('chunk_index', 1)}"
        results.append({
            "id": rule.id,
            "rule_key": rule.rule_key,
            "document_rule_key": meta.get("document_rule_key", rule.rule_key),
            "title": rule.title,
            "content": rule.content,
            "source_reference": rule.source_reference,
            "version": rule.version,
            "similarity": round(1.0 - float(distance_value), 6),
            "jurisdiction": meta.get("jurisdiction"),
            "issuing_authority": meta.get("issuing_authority"),
            "publication_date": meta.get("publication_date"),
            "effective_from": meta.get("effective_from"),
            "effective_to": meta.get("effective_to"),
            "section_citation": section_citation,
            "is_stale": is_stale,
            "stale_warning": stale_warning,
            "metadata": meta,
        })
        if len(results) >= max(1, min(limit, 20)):
            break
    return results
