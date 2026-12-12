"""Add land_use, parcel_match_candidates, and quality_snapshots tables.

Revision ID: 0005_reconciliation_and_quality
Revises: 0004_revoked_tokens
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_reconciliation_and_quality"
down_revision = "0004_revoked_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    hlr_cols = {c["name"] for c in insp.get_columns("harmonized_land_records")}
    if "land_use" not in hlr_cols:
        op.add_column("harmonized_land_records", sa.Column("land_use", sa.String(length=100), nullable=True))

    if not insp.has_table("parcel_match_candidates"):
        op.create_table(
            "parcel_match_candidates",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("record_a_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("harmonized_land_records.id", ondelete="CASCADE"), nullable=False),
            sa.Column("record_b_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("harmonized_land_records.id", ondelete="CASCADE"), nullable=False),
            sa.Column("confidence_score", sa.Numeric(5, 4), nullable=False),
            sa.Column("match_classification", sa.String(length=40), nullable=False),
            sa.Column("signals", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("field_differences", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("review_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("ai_explanation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("job_id", "record_a_id", "record_b_id", name="uq_parcel_match_candidate_pair"),
            sa.CheckConstraint("record_a_id < record_b_id", name="ck_parcel_match_pair_order"),
            sa.CheckConstraint("confidence_score >= 0 AND confidence_score <= 1", name="ck_parcel_match_confidence_range"),
        )
        op.create_index("ix_parcel_match_candidates_job", "parcel_match_candidates", ["job_id"])

    if not insp.has_table("quality_snapshots"):
        op.create_table(
            "quality_snapshots",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("phase", sa.String(length=40), nullable=False),
            sa.Column("schema_completeness", sa.Numeric(5, 2), nullable=False),
            sa.Column("attribute_consistency", sa.Numeric(5, 2), nullable=False),
            sa.Column("duplicate_rate", sa.Numeric(5, 2), nullable=False),
            sa.Column("geometry_validity", sa.Numeric(5, 2), nullable=False),
            sa.Column("area_consistency", sa.Numeric(5, 2), nullable=False),
            sa.Column("crs_validity", sa.Numeric(5, 2), nullable=False),
            sa.Column("overall_score", sa.Numeric(5, 2), nullable=False),
            sa.Column("formula_details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("job_id", "phase", name="uq_quality_snapshot_job_phase"),
        )
        op.create_index("ix_quality_snapshots_job", "quality_snapshots", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_quality_snapshots_job", table_name="quality_snapshots")
    op.drop_table("quality_snapshots")
    op.drop_index("ix_parcel_match_candidates_job", table_name="parcel_match_candidates")
    op.drop_table("parcel_match_candidates")
    op.drop_column("harmonized_land_records", "land_use")
