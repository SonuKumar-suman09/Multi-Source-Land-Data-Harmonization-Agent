"""Tests for India-wide land-area unit standardization, RapidFuzz matching, and RAG citations."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
from shapely.geometry import Polygon

from app.main import app
from app.rag.indexing import _extract_section_citation
from app.rag.retrieval import _staleness_warning
from app.services.area_units import (
    ConversionRuleSpec,
    DEFAULT_CONVERSION_RULES,
    normalize_area_to_acre,
)
from app.services.matching import MatchingConfig, ParcelInput, compute_pair_signals

client = TestClient(app)


def test_acre_and_hectare_conversions_and_reverse_accuracy() -> None:
    res_ha = normalize_area_to_acre(10, "Hectare")
    assert res_ha.status == "VALID"
    assert res_ha.normalized_acres == Decimal("24.710538")
    assert res_ha.reverse_accurate is True
    assert res_ha.precedence_level == "national"

    res_ac = normalize_area_to_acre(2.5, "Acre")
    assert res_ac.status == "VALID"
    assert res_ac.normalized_acres == Decimal("2.500000")
    assert res_ac.reverse_accurate is True


def test_punjab_kanal_and_marla_to_acre() -> None:
    kanal = normalize_area_to_acre(5, "Kanal", state_code="PB")
    assert kanal.status == "VALID"
    assert kanal.normalized_acres == Decimal("0.625000")
    assert kanal.conversion_rule_id == "kanal:PB:ALL:v1.0"
    assert kanal.reverse_accurate is True

    marla = normalize_area_to_acre(160, "Marla", state_code="PB")
    assert marla.status == "VALID"
    assert marla.normalized_acres == Decimal("1.000000")


def test_regional_bigha_and_unknown_or_missing_jurisdiction() -> None:
    # UP Pucca Bigha vs West Bengal Bigha must differ!
    up_bigha = normalize_area_to_acre(1, "Bigha", state_code="UP")
    wb_bigha = normalize_area_to_acre(1, "Bigha", state_code="WB")
    assert up_bigha.status == "VALID"
    assert wb_bigha.status == "VALID"
    assert up_bigha.normalized_acres != wb_bigha.normalized_acres

    # Missing state for Bigha MUST return NEEDS_REVIEW and never silently assume a factor
    missing_state = normalize_area_to_acre(10, "Bigha")
    assert missing_state.status == "NEEDS_REVIEW"
    assert missing_state.normalized_acres is None
    assert missing_state.original_value == Decimal("10")
    assert missing_state.original_unit == "Bigha"

    # Unknown state for Bigha (e.g., MH has no verified Bigha rule)
    unknown_state = normalize_area_to_acre(4, "Bigha", state_code="MH")
    assert unknown_state.status == "NEEDS_REVIEW"
    assert unknown_state.normalized_acres is None

    # District precedence overrides state precedence
    custom_rules = [
        *DEFAULT_CONVERSION_RULES,
        ConversionRuleSpec("bigha", "Bigha (Kachcha)", "UP", "AGRA", "Agra District", Decimal("0.2000000000"), None, None, "District Gazette", "Agra Revenue Manual", "verified", "1.0"),
    ]
    agra = normalize_area_to_acre(5, "Bigha", state_code="UP", district_code="AGRA", rules=custom_rules)
    assert agra.status == "VALID"
    assert agra.precedence_level == "district"
    assert agra.normalized_acres == Decimal("1.000000")


def test_conflicting_rules_and_historical_versions() -> None:
    conflicting_rules = [
        ConversionRuleSpec("bigha", "Bigha A", "MP", None, "MP", Decimal("0.5000000000"), None, None, "Auth A", "Doc A", "verified", "1.0"),
        ConversionRuleSpec("bigha", "Bigha B", "MP", None, "MP", Decimal("0.6250000000"), None, None, "Auth B", "Doc B", "verified", "1.1"),
    ]
    conflict_res = normalize_area_to_acre(2, "Bigha", state_code="MP", rules=conflicting_rules)
    assert conflict_res.status == "NEEDS_REVIEW"
    assert conflict_res.verification_status == "conflicting"
    assert conflict_res.normalized_acres is None

    historical_rules = [
        ConversionRuleSpec("bigha", "Bigha Old", "GJ", None, "Gujarat", Decimal("0.4000000000"), date(1990, 1, 1), date(2010, 12, 31), "GJ Revenue", "1990 Act", "verified", "1.0"),
        ConversionRuleSpec("bigha", "Bigha New", "GJ", None, "Gujarat", Decimal("0.5900000000"), date(2011, 1, 1), None, "GJ Revenue", "2011 Revision", "verified", "2.0"),
    ]
    res_old = normalize_area_to_acre(10, "Bigha", state_code="GJ", as_of_date=date(2005, 6, 1), rules=historical_rules)
    res_new = normalize_area_to_acre(10, "Bigha", state_code="GJ", as_of_date=date(2024, 6, 1), rules=historical_rules)
    assert res_old.normalized_acres == Decimal("4.000000")
    assert res_new.normalized_acres == Decimal("5.900000")


def test_rapidfuzz_and_jurisdiction_matching() -> None:
    poly = Polygon([(77.2, 28.6), (77.202, 28.6), (77.202, 28.602), (77.2, 28.602), (77.2, 28.6)])
    a = ParcelInput(uuid4(), "KH-101", "Ramesh Kumar Sharma", 2.0, "Agricultural", "R1", uuid4(), poly, village="Rampur", tehsil="Sadar", district="Meerut", source_file="rev.csv", row_number=1)
    b = ParcelInput(uuid4(), "KH-101", "Sharma Ramesh K.", 2.0, "Agricultural", "S1", uuid4(), poly, village="Rampur", tehsil="Sadar", district="Meerut", source_file="srv.geojson", row_number=4)
    conf, signals, diffs, reasons, action = compute_pair_signals(a, b, MatchingConfig(owner_similarity_threshold=0.75))
    assert signals["owner_similarity"] >= 0.75
    assert signals["owner_similarity_is_not_ownership_proof"] is True
    assert signals["jurisdiction_score"] == 1.0
    assert "village" in signals["matching_fields"]
    assert signals["source_references"]["record_a"] == {"file": "rev.csv", "row": 1}
    assert reasons == []
    assert action


def test_rag_citations_and_staleness_warnings() -> None:
    assert _extract_section_citation("## Section 4.2 Area Rules\nAll Bigha values...", 1) == "Section 4.2 Area Rules"
    is_stale, msg = _staleness_warning({"superseded": True, "superseded_by_version": "2.0"})
    assert is_stale is True and "2.0" in msg
    is_exp, msg2 = _staleness_warning({"effective_to": "2020-01-01"})
    assert is_exp is True and "2020-01-01" in msg2


def test_units_endpoints_require_auth() -> None:
    assert client.get("/api/v1/units/rules").status_code == 401
    assert client.post("/api/v1/units/convert", json={"value": 5, "unit": "Kanal", "state_code": "PB"}).status_code == 401
