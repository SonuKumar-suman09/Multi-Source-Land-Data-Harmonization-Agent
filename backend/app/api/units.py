"""API endpoints for India-wide configurable land-area unit conversion rules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_roles
from app.models.entities import AreaConversionRule, User, UserRole
from app.services.area_units import load_rules_from_db, normalize_area_to_acre, seed_default_area_rules

router = APIRouter(prefix="/units", tags=["area unit standardization"])


class AreaConvertRequest(BaseModel):
    value: float = Field(gt=0)
    unit: str = Field(min_length=1, max_length=60)
    state_code: str | None = Field(default=None, max_length=40)
    district_code: str | None = Field(default=None, max_length=80)
    as_of_date: date | None = None


class AreaRuleCreateRequest(BaseModel):
    unit_id: str = Field(min_length=1, max_length=64)
    unit_name: str = Field(min_length=1, max_length=100)
    state_code: str | None = Field(default=None, max_length=40)
    district_code: str | None = Field(default=None, max_length=80)
    region: str | None = Field(default=None, max_length=160)
    conversion_to_acre: Decimal = Field(gt=0)
    effective_from: date | None = None
    effective_to: date | None = None
    source_authority: str = Field(min_length=1, max_length=255)
    source_document: str = Field(min_length=1, max_length=500)
    verification_status: str = Field(default="verified", max_length=40)
    rule_version: str = Field(default="1.0", max_length=40)


@router.get("/rules")
def list_conversion_rules(
    unit_id: str | None = Query(default=None),
    state_code: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    seed_default_area_rules(db)
    query = select(AreaConversionRule).where(AreaConversionRule.is_active.is_(True))
    if unit_id:
        query = query.where(AreaConversionRule.unit_id == unit_id.lower().strip())
    if state_code:
        query = query.where(AreaConversionRule.state_code == state_code.upper().strip())
    rows = db.scalars(query.order_by(AreaConversionRule.unit_id, AreaConversionRule.state_code.nullsfirst())).all()
    return [
        {
            "id": str(r.id),
            "unit_id": r.unit_id,
            "unit_name": r.unit_name,
            "state_code": r.state_code,
            "district_code": r.district_code,
            "region": r.region,
            "conversion_to_acre": float(r.conversion_to_acre),
            "effective_from": r.effective_from.isoformat() if r.effective_from else None,
            "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "source_authority": r.source_authority,
            "source_document": r.source_document,
            "verification_status": r.verification_status,
            "rule_version": r.rule_version,
        }
        for r in rows
    ]


@router.post("/convert")
def convert_area(
    payload: AreaConvertRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    seed_default_area_rules(db)
    rules = load_rules_from_db(db)
    res = normalize_area_to_acre(
        payload.value,
        payload.unit,
        state_code=payload.state_code,
        district_code=payload.district_code,
        as_of_date=payload.as_of_date,
        rules=rules,
    )
    return {
        "original_value": float(res.original_value) if res.original_value is not None else None,
        "original_unit": res.original_unit,
        "canonical_unit_id": res.canonical_unit_id,
        "normalized_acres": float(res.normalized_acres) if res.normalized_acres is not None else None,
        "reverse_value": float(res.reverse_value) if res.reverse_value is not None else None,
        "reverse_accurate": res.reverse_accurate,
        "state_code": res.state_code,
        "district_code": res.district_code,
        "region": res.region,
        "conversion_rule_id": res.conversion_rule_id,
        "rule_version": res.rule_version,
        "source_authority": res.source_authority,
        "source_document": res.source_document,
        "verification_status": res.verification_status,
        "precedence_level": res.precedence_level,
        "status": res.status,
        "reason": res.reason,
    }


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_conversion_rule(
    payload: AreaRuleCreateRequest,
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.ANALYST)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rule = AreaConversionRule(
        unit_id=payload.unit_id.lower().strip(),
        unit_name=payload.unit_name.strip(),
        state_code=payload.state_code.upper().strip() if payload.state_code else None,
        district_code=payload.district_code.upper().strip() if payload.district_code else None,
        region=payload.region.strip() if payload.region else None,
        conversion_to_acre=payload.conversion_to_acre,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        source_authority=payload.source_authority.strip(),
        source_document=payload.source_document.strip(),
        verification_status=payload.verification_status.strip(),
        rule_version=payload.rule_version.strip(),
        is_active=True,
    )
    db.add(rule)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A conversion rule with this unit, jurisdiction, and version already exists") from exc
    return {"id": str(rule.id), "unit_id": rule.unit_id, "rule_version": rule.rule_version}
