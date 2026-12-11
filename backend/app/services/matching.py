"""Deterministic multi-signal parcel matching engine with RapidFuzz and jurisdiction signals."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from pyproj import Geod
from rapidfuzz import fuzz
from shapely import STRtree
from shapely.geometry.base import BaseGeometry

WGS84_GEOD = Geod(ellps="WGS84")


@dataclass(frozen=True)
class MatchingConfig:
    id_weight: float = 0.35
    source_ref_weight: float = 0.15
    area_weight: float = 0.15
    iou_weight: float = 0.25
    distance_weight: float = 0.10
    jurisdiction_weight: float = 0.10
    owner_weight: float = 0.10
    match_threshold: float = 0.65
    duplicate_threshold: float = 0.85
    owner_similarity_threshold: float = 0.80
    max_centroid_distance_m: float = 500.0
    area_tolerance_pct: float = 15.0
    min_iou_for_match: float = 0.0


@dataclass(frozen=True)
class ParcelInput:
    id: UUID
    plot_id: str | None
    owner_name: str | None
    area_acres: float | None
    land_use: str | None
    source_ref: str | None
    source_file_id: UUID | None
    geometry: BaseGeometry | None
    village: str | None = None
    tehsil: str | None = None
    district: str | None = None
    source_file: str | None = None
    row_number: int | None = None


@dataclass(frozen=True)
class MatchCandidateResult:
    record_a_id: UUID
    record_b_id: UUID
    confidence_score: float
    classification: str
    signals: dict[str, Any]
    field_differences: dict[str, Any]
    conflict_reasons: list[str] = field(default_factory=list)
    recommended_action: str = ""


@dataclass(frozen=True)
class MatchingSummary:
    candidates: list[MatchCandidateResult]
    matched_record_ids: set[UUID]
    unmatched_record_ids: set[UUID]
    conflict_count: int
    duplicate_count: int


def normalize_plot_id(value: str | None) -> str:
    """Normalize parcel identifiers by removing punctuation/whitespace and leading zeros in numeric parts."""
    if not value:
        return ""
    cleaned = re.sub(r"[^A-Z0-9]", "", value.upper())
    match = re.fullmatch(r"([A-Z]*)0*(\d+)", cleaned)
    if match:
        return f"{match.group(1)}{match.group(2)}"
    return cleaned


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.strip().casefold())


def compute_pair_signals(
    a: ParcelInput,
    b: ParcelInput,
    config: MatchingConfig = MatchingConfig(),
) -> tuple[float, dict[str, Any], dict[str, Any], list[str], str]:
    """Compute deterministic similarity signals, confidence score, field differences, conflict reasons, and action."""
    active_weights = 0.0
    weighted_sum = 0.0
    matching_fields: list[str] = []

    norm_a = normalize_plot_id(a.plot_id)
    norm_b = normalize_plot_id(b.plot_id)
    if norm_a and norm_b:
        id_score = 1.0 if norm_a == norm_b else SequenceMatcher(None, norm_a, norm_b).ratio()
        weighted_sum += config.id_weight * id_score
        active_weights += config.id_weight
        if id_score >= 0.85:
            matching_fields.append("plot_id")
    else:
        id_score = None

    ref_a = _normalize_text(a.source_ref)
    ref_b = _normalize_text(b.source_ref)
    if ref_a and ref_b:
        ref_score = 1.0 if ref_a == ref_b else 0.0
        weighted_sum += config.source_ref_weight * ref_score
        active_weights += config.source_ref_weight
        if ref_score == 1.0:
            matching_fields.append("source_ref")
    else:
        ref_score = None

    jur_pairs = [
        ("village", _normalize_text(a.village), _normalize_text(b.village)),
        ("tehsil", _normalize_text(a.tehsil), _normalize_text(b.tehsil)),
        ("district", _normalize_text(a.district), _normalize_text(b.district)),
    ]
    jur_scores: list[float] = []
    jurisdiction_mismatch = False
    for fname, va, vb in jur_pairs:
        if va and vb:
            if va == vb:
                jur_scores.append(1.0)
                matching_fields.append(fname)
            else:
                jur_scores.append(0.0)
                jurisdiction_mismatch = True
    jurisdiction_score = round(sum(jur_scores) / len(jur_scores), 4) if jur_scores else None
    if jurisdiction_score is not None:
        weighted_sum += config.jurisdiction_weight * jurisdiction_score
        active_weights += config.jurisdiction_weight

    owner_a = _normalize_text(a.owner_name)
    owner_b = _normalize_text(b.owner_name)
    if owner_a and owner_b:
        owner_sim = round(fuzz.token_sort_ratio(owner_a, owner_b) / 100.0, 4)
        weighted_sum += config.owner_weight * owner_sim
        active_weights += config.owner_weight
        if owner_sim >= config.owner_similarity_threshold:
            matching_fields.append("owner_name_fuzzy")
        owner_conflict = owner_sim < config.owner_similarity_threshold
    else:
        owner_sim = None
        owner_conflict = False

    area_diff_pct: float | None = None
    if a.area_acres and b.area_acres and a.area_acres > 0 and b.area_acres > 0:
        max_area = max(a.area_acres, b.area_acres)
        area_diff_pct = round(abs(a.area_acres - b.area_acres) / max_area * 100.0, 2)
        area_sim = max(0.0, 1.0 - abs(a.area_acres - b.area_acres) / max_area)
        weighted_sum += config.area_weight * area_sim
        active_weights += config.area_weight
        if area_diff_pct <= config.area_tolerance_pct:
            matching_fields.append("area_acres")
    else:
        area_sim = None

    iou_score: float | None = None
    centroid_distance_m: float | None = None
    distance_score: float | None = None

    if (
        a.geometry is not None
        and b.geometry is not None
        and a.geometry.is_valid
        and b.geometry.is_valid
        and not a.geometry.is_empty
        and not b.geometry.is_empty
    ):
        ca = a.geometry.centroid
        cb = b.geometry.centroid
        try:
            _, _, dist_m = WGS84_GEOD.inv(ca.x, ca.y, cb.x, cb.y)
            centroid_distance_m = round(abs(float(dist_m)), 2)
            distance_score = math.exp(-centroid_distance_m / max(config.max_centroid_distance_m, 1.0))
            weighted_sum += config.distance_weight * distance_score
            active_weights += config.distance_weight
        except Exception:
            centroid_distance_m = None
            distance_score = None

        if a.geometry.geom_type in {"Polygon", "MultiPolygon"} and b.geometry.geom_type in {"Polygon", "MultiPolygon"}:
            union_area = a.geometry.union(b.geometry).area
            if union_area > 0:
                iou_score = round(a.geometry.intersection(b.geometry).area / union_area, 4)
                weighted_sum += config.iou_weight * iou_score
                active_weights += config.iou_weight
                if iou_score >= 0.5:
                    matching_fields.append("geometry")

    confidence = round(weighted_sum / active_weights, 4) if active_weights > 0 else 0.0

    use_a = _normalize_text(a.land_use)
    use_b = _normalize_text(b.land_use)
    land_use_conflict = bool(use_a and use_b and use_a != use_b)
    area_conflict = bool(area_diff_pct is not None and area_diff_pct > config.area_tolerance_pct)

    differences: dict[str, Any] = {}
    conflict_reasons: list[str] = []
    if _normalize_text(a.plot_id) != _normalize_text(b.plot_id):
        differences["plot_id"] = {"a": a.plot_id, "b": b.plot_id}
    if owner_conflict or (bool(owner_a) != bool(owner_b)):
        differences["owner_name"] = {"a": a.owner_name, "b": b.owner_name, "similarity": owner_sim, "conflict": owner_conflict}
        if owner_conflict:
            conflict_reasons.append(f"Owner name mismatch (RapidFuzz similarity {owner_sim:.0%} < {config.owner_similarity_threshold:.0%})")
    if area_conflict or (a.area_acres != b.area_acres and (a.area_acres is not None or b.area_acres is not None)):
        differences["area_acres"] = {"a": a.area_acres, "b": b.area_acres, "diff_pct": area_diff_pct, "conflict": area_conflict}
        if area_conflict:
            conflict_reasons.append(f"Area discrepancy of {area_diff_pct}% exceeds {config.area_tolerance_pct}% tolerance")
    if land_use_conflict or (bool(use_a) != bool(use_b)):
        differences["land_use"] = {"a": a.land_use, "b": b.land_use, "conflict": land_use_conflict}
        if land_use_conflict:
            conflict_reasons.append(f"Land-use category conflict ('{a.land_use}' vs '{b.land_use}')")
    if jurisdiction_mismatch:
        differences["jurisdiction"] = {
            "a": {"village": a.village, "tehsil": a.tehsil, "district": a.district},
            "b": {"village": b.village, "tehsil": b.tehsil, "district": b.district},
            "conflict": True,
        }
        conflict_reasons.append("Village/tehsil/district metadata differs across sources")

    if conflict_reasons:
        recommended_action = "Inspect original source rows and supporting documents; human approval required before merging."
    elif id_score == 1.0:
        recommended_action = "Confirm cross-source match or duplicate status; preserve both original source records."
    else:
        recommended_action = "Review spatial and attribute similarity before linking records."

    signals = {
        "normalized_id_score": round(id_score, 4) if id_score is not None else None,
        "source_ref_score": round(ref_score, 4) if ref_score is not None else None,
        "owner_similarity": owner_sim,
        "owner_similarity_is_not_ownership_proof": True,
        "jurisdiction_score": jurisdiction_score,
        "area_similarity": round(area_sim, 4) if area_sim is not None else None,
        "geometric_iou": iou_score,
        "centroid_distance_m": centroid_distance_m,
        "distance_score": round(distance_score, 4) if distance_score is not None else None,
        "area_diff_pct": area_diff_pct,
        "matching_fields": matching_fields,
        "source_references": {
            "record_a": {"file": a.source_file, "row": a.row_number},
            "record_b": {"file": b.source_file, "row": b.row_number},
        },
        "has_conflict": bool(conflict_reasons),
        "weights_used": {
            "id": config.id_weight,
            "source_ref": config.source_ref_weight,
            "area": config.area_weight,
            "iou": config.iou_weight,
            "distance": config.distance_weight,
            "jurisdiction": config.jurisdiction_weight,
            "owner": config.owner_weight,
        },
    }
    return confidence, signals, differences, conflict_reasons, recommended_action


def match_parcels(
    records: list[ParcelInput],
    config: MatchingConfig = MatchingConfig(),
) -> MatchingSummary:
    """Evaluate candidate parcel pairs deterministically using STRtree spatial + ID blocking."""
    candidates: list[MatchCandidateResult] = []
    matched_ids: set[UUID] = set()
    conflict_count = 0
    duplicate_count = 0

    pair_indices: set[tuple[int, int]] = set()
    id_buckets: dict[str, list[int]] = {}
    ref_buckets: dict[str, list[int]] = {}
    geom_indices: list[int] = []
    geoms: list[BaseGeometry] = []

    for idx, rec in enumerate(records):
        norm_id = normalize_plot_id(rec.plot_id)
        if norm_id:
            id_buckets.setdefault(norm_id, []).append(idx)
        norm_ref = _normalize_text(rec.source_ref)
        if norm_ref:
            ref_buckets.setdefault(norm_ref, []).append(idx)
        if rec.geometry is not None and rec.geometry.is_valid and not rec.geometry.is_empty:
            geom_indices.append(idx)
            geoms.append(rec.geometry)

    for bucket in (*id_buckets.values(), *ref_buckets.values()):
        if len(bucket) > 1:
            for a_pos in range(len(bucket)):
                for b_pos in range(a_pos + 1, len(bucket)):
                    i, j = bucket[a_pos], bucket[b_pos]
                    pair_indices.add((i, j) if i < j else (j, i))

    if geoms:
        tree = STRtree(geoms)
        # Convert max_centroid_distance_m to approximate degrees (~111km/deg) for spatial blocking
        deg_tol = max(config.max_centroid_distance_m / 90_000.0, 0.002)
        for tree_pos, geom in enumerate(geoms):
            i = geom_indices[tree_pos]
            for hit_pos in tree.query(geom.buffer(deg_tol)):
                j = geom_indices[int(hit_pos)]
                if i < j:
                    pair_indices.add((i, j))
                elif j < i:
                    pair_indices.add((j, i))

    for i, j in sorted(pair_indices):
        first = records[i]
        second = records[j]
        norm_a = normalize_plot_id(first.plot_id)
        norm_b = normalize_plot_id(second.plot_id)
        same_norm_id = bool(norm_a and norm_b and norm_a == norm_b)

        confidence, signals, differences, conflict_reasons, recommended_action = compute_pair_signals(first, second, config)
        iou_val = signals.get("geometric_iou")
        if config.min_iou_for_match > 0 and iou_val is not None and iou_val < config.min_iou_for_match and not same_norm_id:
            continue
        if confidence < config.match_threshold and not same_norm_id:
            continue

        a_rec, b_rec = (first, second) if str(first.id) < str(second.id) else (second, first)
        has_conflict = bool(signals["has_conflict"])
        same_file = bool(a_rec.source_file_id and b_rec.source_file_id and a_rec.source_file_id == b_rec.source_file_id)

        if has_conflict:
            classification = "conflict_match"
            conflict_count += 1
        elif same_file and confidence >= config.duplicate_threshold:
            classification = "duplicate_candidate"
            duplicate_count += 1
        elif confidence >= config.duplicate_threshold:
            classification = "exact_match"
        else:
            classification = "probable_match"

        if same_norm_id and not same_file and not has_conflict:
            duplicate_count += 1

        matched_ids.add(a_rec.id)
        matched_ids.add(b_rec.id)
        candidates.append(
            MatchCandidateResult(
                record_a_id=a_rec.id,
                record_b_id=b_rec.id,
                confidence_score=confidence,
                classification=classification,
                signals=signals,
                field_differences=differences,
                conflict_reasons=conflict_reasons,
                recommended_action=recommended_action,
            )
        )

    all_ids = {rec.id for rec in records}
    unmatched_ids = all_ids - matched_ids
    return MatchingSummary(
        candidates=candidates,
        matched_record_ids=matched_ids,
        unmatched_record_ids=unmatched_ids,
        conflict_count=conflict_count,
        duplicate_count=duplicate_count,
    )
