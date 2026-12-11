"""Configurable India-wide land-area unit standardization engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import AreaConversionRule

JURISDICTION_REQUIRED_UNITS = {"bigha", "biswa", "katha"}

UNIT_ALIASES: dict[str, str] = {
    "acre": "acre", "acres": "acre", "ac": "acre",
    "hectare": "hectare", "hectares": "hectare", "ha": "hectare",
    "sqm": "sq_meter", "sqmeter": "sq_meter", "sqmeters": "sq_meter", "squaremeter": "sq_meter", "squaremeters": "sq_meter", "m2": "sq_meter",
    "sqyd": "sq_yard", "sqyard": "sq_yard", "sqyards": "sq_yard", "squareyard": "sq_yard", "squareyards": "sq_yard", "gaj": "sq_yard",
    "sqft": "sq_feet", "sqfeet": "sq_feet", "squarefeet": "sq_feet", "squarefoot": "sq_feet", "ft2": "sq_feet",
    "sqkm": "sq_kilometer", "sqkilometer": "sq_kilometer", "squarekilometer": "sq_kilometer", "squarekilometers": "sq_kilometer", "km2": "sq_kilometer",
    "bigha": "bigha", "bighas": "bigha",
    "biswa": "biswa", "biswas": "biswa",
    "katha": "katha", "kattha": "katha", "cottah": "katha",
    "kanal": "kanal", "kanals": "kanal",
    "marla": "marla", "marlas": "marla",
    "guntha": "guntha", "gunta": "guntha", "gunthas": "guntha",
    "cent": "cent", "cents": "cent",
    "decimal": "decimal", "decimals": "decimal", "dismil": "decimal", "dismils": "decimal",
    "ground": "ground", "grounds": "ground",
}


@dataclass(frozen=True)
class ConversionRuleSpec:
    unit_id: str
    unit_name: str
    state_code: str | None
    district_code: str | None
    region: str | None
    conversion_to_acre: Decimal
    effective_from: date | None
    effective_to: date | None
    source_authority: str
    source_document: str
    verification_status: str
    rule_version: str


@dataclass(frozen=True)
class AreaNormalizationResult:
    original_value: Decimal | None
    original_unit: str | None
    canonical_unit_id: str | None
    normalized_acres: Decimal | None
    reverse_value: Decimal | None
    reverse_accurate: bool
    state_code: str | None
    district_code: str | None
    region: str | None
    conversion_rule_id: str | None
    rule_version: str | None
    source_authority: str | None
    source_document: str | None
    verification_status: str
    precedence_level: str | None
    status: str  # "VALID" | "NEEDS_REVIEW"
    reason: str | None


# Seed reference rules (clearly distinguished by source_authority & verification_status).
DEFAULT_CONVERSION_RULES: list[ConversionRuleSpec] = [
    # National / Metric / Imperial standard conversions
    ConversionRuleSpec("acre", "Acre", None, None, "National Standard", Decimal("1.0000000000"), None, None, "Survey of India / SI", "Standard Acre Definition", "verified", "1.0"),
    ConversionRuleSpec("hectare", "Hectare", None, None, "National Standard", Decimal("2.4710538147"), None, None, "Survey of India / SI", "1 Hectare = 10,000 sq m = 2.4710538147 Acres", "verified", "1.0"),
    ConversionRuleSpec("sq_meter", "Square Meter", None, None, "National Standard", Decimal("0.0002471054"), None, None, "Survey of India / SI", "1 sq m = 0.0002471054 Acres", "verified", "1.0"),
    ConversionRuleSpec("sq_yard", "Square Yard", None, None, "National Standard", Decimal("0.0002066116"), None, None, "Survey of India", "1 Acre = 4,840 sq yards", "verified", "1.0"),
    ConversionRuleSpec("sq_feet", "Square Feet", None, None, "National Standard", Decimal("0.0000229568"), None, None, "Survey of India", "1 Acre = 43,560 sq feet", "verified", "1.0"),
    ConversionRuleSpec("sq_kilometer", "Square Kilometer", None, None, "National Standard", Decimal("247.1053814672"), None, None, "Survey of India / SI", "1 sq km = 100 Hectares", "verified", "1.0"),
    ConversionRuleSpec("decimal", "Decimal / Dismil", None, None, "National Standard", Decimal("0.0100000000"), None, None, "Indian Land Records Standard", "1 Acre = 100 Decimal (Dismil)", "verified", "1.0"),
    # State-level standard units
    ConversionRuleSpec("kanal", "Kanal", "PB", None, "Punjab", Decimal("0.1250000000"), None, None, "Punjab Revenue Department (Reference)", "Punjab Land Revenue Manual: 1 Acre = 8 Kanal", "verified", "1.0"),
    ConversionRuleSpec("kanal", "Kanal", "HR", None, "Haryana", Decimal("0.1250000000"), None, None, "Haryana Revenue Department (Reference)", "Haryana Land Records Convention: 1 Acre = 8 Kanal", "verified", "1.0"),
    ConversionRuleSpec("marla", "Marla", "PB", None, "Punjab", Decimal("0.0062500000"), None, None, "Punjab Revenue Department (Reference)", "Punjab Land Revenue Manual: 1 Acre = 160 Marla", "verified", "1.0"),
    ConversionRuleSpec("marla", "Marla", "HR", None, "Haryana", Decimal("0.0062500000"), None, None, "Haryana Revenue Department (Reference)", "Haryana Land Records Convention: 1 Acre = 160 Marla", "verified", "1.0"),
    ConversionRuleSpec("guntha", "Guntha", "MH", None, "Maharashtra", Decimal("0.0250000000"), None, None, "Maharashtra Revenue Department (Reference)", "1 Acre = 40 Guntha", "verified", "1.0"),
    ConversionRuleSpec("guntha", "Guntha", "KA", None, "Karnataka", Decimal("0.0250000000"), None, None, "Karnataka Revenue Department (Reference)", "1 Acre = 40 Guntha", "verified", "1.0"),
    ConversionRuleSpec("cent", "Cent", "KL", None, "Kerala", Decimal("0.0100000000"), None, None, "Kerala Revenue Department (Reference)", "1 Acre = 100 Cent", "verified", "1.0"),
    ConversionRuleSpec("cent", "Cent", "TN", None, "Tamil Nadu", Decimal("0.0100000000"), None, None, "Tamil Nadu Revenue Department (Reference)", "1 Acre = 100 Cent", "verified", "1.0"),
    ConversionRuleSpec("ground", "Ground", "TN", None, "Tamil Nadu", Decimal("0.0550964187"), None, None, "Tamil Nadu Revenue Department (Reference)", "1 Ground = 2,400 sq ft", "verified", "1.0"),
    # Jurisdiction-specific Bigha, Biswa, and Katha rules (never national!)
    ConversionRuleSpec("bigha", "Bigha (Pucca)", "UP", None, "Uttar Pradesh", Decimal("0.6198347107"), None, None, "UP Board of Revenue (Reference)", "1 Pucca Bigha = 3,025 sq yd (5/8 Acre approx)", "verified", "1.0"),
    ConversionRuleSpec("biswa", "Biswa (Pucca)", "UP", None, "Uttar Pradesh", Decimal("0.0309917355"), None, None, "UP Board of Revenue (Reference)", "1 Pucca Bigha = 20 Biswa", "verified", "1.0"),
    ConversionRuleSpec("bigha", "Bigha (Pucca)", "RJ", None, "Rajasthan", Decimal("0.6250000000"), None, None, "Rajasthan Revenue Board (Reference)", "1 Pucca Bigha = 27,225 sq ft = 0.625 Acre", "verified", "1.0"),
    ConversionRuleSpec("bigha", "Bigha", "WB", None, "West Bengal", Decimal("0.3305785124"), None, None, "West Bengal Land Reforms (Reference)", "1 Bigha = 14,400 sq ft = 20 Katha", "verified", "1.0"),
    ConversionRuleSpec("katha", "Katha", "WB", None, "West Bengal", Decimal("0.0165289256"), None, None, "West Bengal Land Reforms (Reference)", "1 Katha = 720 sq ft", "verified", "1.0"),
    ConversionRuleSpec("bigha", "Bigha", "AS", None, "Assam", Decimal("0.3305785124"), None, None, "Assam Land Revenue (Reference)", "1 Bigha = 14,400 sq ft", "verified", "1.0"),
    ConversionRuleSpec("bigha", "Bigha", "BR", None, "Bihar", Decimal("0.6250000000"), None, None, "Bihar Revenue & Land Reforms (Reference)", "1 Standard Bigha = 27,220 sq ft (approx 0.625 Acre)", "verified", "1.0"),
]


def canonicalize_unit(raw_unit: str | None) -> str | None:
    if not raw_unit:
        return None
    cleaned = re.sub(r"[^a-z0-9]", "", raw_unit.lower())
    if cleaned in UNIT_ALIASES:
        return UNIT_ALIASES[cleaned]
    for alias, unit_id in UNIT_ALIASES.items():
        if alias in cleaned:
            return unit_id
    return None


def _norm_code(val: str | None) -> str | None:
    if not val or not str(val).strip():
        return None
    return str(val).strip().upper()


def _rule_matches_date(rule: ConversionRuleSpec, as_of_date: date | None) -> bool:
    if as_of_date is None:
        return True
    if rule.effective_from and as_of_date < rule.effective_from:
        return False
    if rule.effective_to and as_of_date > rule.effective_to:
        return False
    return True


def seed_default_area_rules(db: Session) -> int:
    """Ensure default reference conversion rules exist in area_conversion_rules."""
    existing = db.scalars(select(AreaConversionRule.id).limit(1)).first()
    if existing is not None:
        return 0
    for spec in DEFAULT_CONVERSION_RULES:
        db.add(
            AreaConversionRule(
                unit_id=spec.unit_id,
                unit_name=spec.unit_name,
                state_code=spec.state_code,
                district_code=spec.district_code,
                region=spec.region,
                conversion_to_acre=spec.conversion_to_acre,
                effective_from=spec.effective_from,
                effective_to=spec.effective_to,
                source_authority=spec.source_authority,
                source_document=spec.source_document,
                verification_status=spec.verification_status,
                rule_version=spec.rule_version,
                is_active=True,
            )
        )
    db.commit()
    return len(DEFAULT_CONVERSION_RULES)


def load_rules_from_db(db: Session) -> list[ConversionRuleSpec]:
    rows = db.scalars(select(AreaConversionRule).where(AreaConversionRule.is_active.is_(True))).all()
    if not rows:
        return list(DEFAULT_CONVERSION_RULES)
    return [
        ConversionRuleSpec(
            unit_id=r.unit_id,
            unit_name=r.unit_name,
            state_code=_norm_code(r.state_code),
            district_code=_norm_code(r.district_code),
            region=r.region,
            conversion_to_acre=Decimal(str(r.conversion_to_acre)),
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            source_authority=r.source_authority,
            source_document=r.source_document,
            verification_status=r.verification_status,
            rule_version=r.rule_version,
        )
        for r in rows
    ]


def normalize_area_to_acre(
    value: Any,
    raw_unit: str | None,
    *,
    state_code: str | None = None,
    district_code: str | None = None,
    as_of_date: date | None = None,
    rules: list[ConversionRuleSpec] | None = None,
) -> AreaNormalizationResult:
    """Normalize an area measurement into Acre using jurisdiction-aware precedence rules."""
    st = _norm_code(state_code)
    dist = _norm_code(district_code)

    if value is None or str(value).strip() == "":
        return AreaNormalizationResult(None, raw_unit, None, None, None, False, st, dist, None, None, None, None, None, "unverified", None, "NEEDS_REVIEW", "Area value is missing")

    try:
        orig_val = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return AreaNormalizationResult(None, raw_unit, None, None, None, False, st, dist, None, None, None, None, None, "unverified", None, "NEEDS_REVIEW", "Area value is not numeric")

    if not orig_val.is_finite() or orig_val <= 0:
        return AreaNormalizationResult(orig_val, raw_unit, None, None, None, False, st, dist, None, None, None, None, None, "unverified", None, "NEEDS_REVIEW", "Area must be a positive finite number")

    unit_id = canonicalize_unit(raw_unit)
    if unit_id is None:
        return AreaNormalizationResult(orig_val, raw_unit, None, None, None, False, st, dist, None, None, None, None, None, "unverified", None, "NEEDS_REVIEW", f"Unknown or missing area unit '{raw_unit}'; review required")

    catalog = rules if rules is not None else DEFAULT_CONVERSION_RULES
    candidates = [
        r for r in catalog
        if r.unit_id == unit_id and r.verification_status == "verified" and _rule_matches_date(r, as_of_date)
    ]

    # Special rule for Bigha, Biswa, Katha: never allow national/state-less conversion
    if unit_id in JURISDICTION_REQUIRED_UNITS and not st:
        return AreaNormalizationResult(
            orig_val, raw_unit, unit_id, None, None, False, st, dist, None, None, None, None, None,
            "unverified", None, "NEEDS_REVIEW",
            f"Unit '{unit_id}' varies by state/district across India and cannot be converted without a verified state/district jurisdiction.",
        )

    # Precedence: 1. District -> 2. State -> 3. National (only if not in JURISDICTION_REQUIRED_UNITS)
    matched: list[ConversionRuleSpec] = []
    precedence = None

    if st and dist:
        matched = [r for r in candidates if _norm_code(r.state_code) == st and _norm_code(r.district_code) == dist]
        if matched:
            precedence = "district"

    if not matched and st:
        matched = [r for r in candidates if _norm_code(r.state_code) == st and not r.district_code]
        if matched:
            precedence = "state"

    if not matched and unit_id not in JURISDICTION_REQUIRED_UNITS:
        matched = [r for r in candidates if not r.state_code and not r.district_code]
        if matched:
            precedence = "national"

    if not matched:
        return AreaNormalizationResult(
            orig_val, raw_unit, unit_id, None, None, False, st, dist, None, None, None, None, None,
            "unverified", None, "NEEDS_REVIEW",
            f"No verified conversion rule found for unit '{unit_id}' in jurisdiction state={st or 'N/A'}, district={dist or 'N/A'}.",
        )

    # Detect conflicting active verified rules for the exact same precedence scope
    distinct_factors = {r.conversion_to_acre for r in matched}
    if len(distinct_factors) > 1:
        return AreaNormalizationResult(
            orig_val, raw_unit, unit_id, None, None, False, st, dist, None, None, None, None, None,
            "conflicting", precedence, "NEEDS_REVIEW",
            f"Multiple conflicting conversion rules exist for '{unit_id}' in {st}/{dist or '*'}; manual review required.",
        )

    # Pick latest version if multiple versions share the same factor
    chosen = sorted(matched, key=lambda r: r.rule_version, reverse=True)[0]
    normalized_acres = (orig_val * chosen.conversion_to_acre).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    reverse_val = (normalized_acres / chosen.conversion_to_acre).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    rel_err = abs(reverse_val - orig_val) / orig_val if orig_val > 0 else Decimal("0")
    reverse_ok = rel_err <= Decimal("0.001")  # within 0.1%

    rule_id = f"{chosen.unit_id}:{chosen.state_code or 'IN'}:{chosen.district_code or 'ALL'}:v{chosen.rule_version}"
    return AreaNormalizationResult(
        original_value=orig_val,
        original_unit=raw_unit or chosen.unit_name,
        canonical_unit_id=unit_id,
        normalized_acres=normalized_acres,
        reverse_value=reverse_val,
        reverse_accurate=reverse_ok,
        state_code=st,
        district_code=dist,
        region=chosen.region,
        conversion_rule_id=rule_id,
        rule_version=chosen.rule_version,
        source_authority=chosen.source_authority,
        source_document=chosen.source_document,
        verification_status=chosen.verification_status,
        precedence_level=precedence,
        status="VALID" if reverse_ok else "NEEDS_REVIEW",
        reason=None if reverse_ok else "Reverse conversion precision check exceeded tolerance",
    )
