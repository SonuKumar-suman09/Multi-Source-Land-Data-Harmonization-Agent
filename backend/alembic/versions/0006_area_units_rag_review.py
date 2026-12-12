"""Add India-wide area conversion rules, jurisdiction fields, and review attachments.

Revision ID: 0006_area_units_rag_review
Revises: 0005_reconciliation_and_quality
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_area_units_rag_review"
down_revision = "0005_reconciliation_and_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    hlr_cols = {c["name"] for c in insp.get_columns("harmonized_land_records")}
    for col_name, col in (
        ("original_area_value", sa.Column("original_area_value", sa.Numeric(18, 6), nullable=True)),
        ("original_area_unit", sa.Column("original_area_unit", sa.String(length=60), nullable=True)),
        ("conversion_rule_id", sa.Column("conversion_rule_id", sa.String(length=100), nullable=True)),
        ("conversion_metadata", sa.Column("conversion_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb"))),
        ("state_code", sa.Column("state_code", sa.String(length=40), nullable=True)),
        ("district_code", sa.Column("district_code", sa.String(length=80), nullable=True)),
        ("tehsil", sa.Column("tehsil", sa.String(length=120), nullable=True)),
        ("village", sa.Column("village", sa.String(length=120), nullable=True)),
    ):
        if col_name not in hlr_cols:
            op.add_column("harmonized_land_records", col)

    pmc_cols = {c["name"] for c in insp.get_columns("parcel_match_candidates")}
    for col_name, col in (
        ("evidence_attachments", sa.Column("evidence_attachments", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb"))),
        ("conflict_reasons", sa.Column("conflict_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb"))),
        ("recommended_action", sa.Column("recommended_action", sa.Text(), nullable=True)),
    ):
        if col_name not in pmc_cols:
            op.add_column("parcel_match_candidates", col)

    if not insp.has_table("area_conversion_rules"):
        op.create_table(
            "area_conversion_rules",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("unit_id", sa.String(length=64), nullable=False),
            sa.Column("unit_name", sa.String(length=100), nullable=False),
            sa.Column("state_code", sa.String(length=40), nullable=True),
            sa.Column("district_code", sa.String(length=80), nullable=True),
            sa.Column("region", sa.String(length=160), nullable=True),
            sa.Column("conversion_to_acre", sa.Numeric(18, 10), nullable=False),
            sa.Column("effective_from", sa.Date(), nullable=True),
            sa.Column("effective_to", sa.Date(), nullable=True),
            sa.Column("source_authority", sa.String(length=255), nullable=False),
            sa.Column("source_document", sa.String(length=500), nullable=False),
            sa.Column("verification_status", sa.String(length=40), nullable=False, server_default="verified"),
            sa.Column("rule_version", sa.String(length=40), nullable=False, server_default="1.0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("unit_id", "state_code", "district_code", "rule_version", name="uq_area_rule_scope_version"),
        )
        op.create_index("ix_area_conversion_rules_lookup", "area_conversion_rules", ["unit_id", "state_code", "district_code"])


def downgrade() -> None:
    op.drop_index("ix_area_conversion_rules_lookup", table_name="area_conversion_rules")
    op.drop_table("area_conversion_rules")
    op.drop_column("parcel_match_candidates", "recommended_action")
    op.drop_column("parcel_match_candidates", "conflict_reasons")
    op.drop_column("parcel_match_candidates", "evidence_attachments")
    op.drop_column("harmonized_land_records", "village")
    op.drop_column("harmonized_land_records", "tehsil")
    op.drop_column("harmonized_land_records", "district_code")
    op.drop_column("harmonized_land_records", "state_code")
    op.drop_column("harmonized_land_records", "conversion_metadata")
    op.drop_column("harmonized_land_records", "conversion_rule_id")
    op.drop_column("harmonized_land_records", "original_area_unit")
    op.drop_column("harmonized_land_records", "original_area_value")
