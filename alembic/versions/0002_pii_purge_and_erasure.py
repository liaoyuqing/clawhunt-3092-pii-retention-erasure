"""add the two privacy tables: purge audit log and erasure requests

Revision ID: 0002_pii_tables
Revises: 0001_site_baseline
Create Date: 2026-12-11
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_pii_tables"
down_revision = "0001_site_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_pii_purge_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("subject_type", sa.String(16), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("subject_no", sa.String(32), nullable=False),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("erasure_request_id", sa.Uuid(), nullable=True),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "subject_type in ('application', 'appointment')", name="ck_site_pii_purge_log_subject_type"
        ),
    )
    op.create_index("ix_site_pii_purge_log_subject", "site_pii_purge_log", ["subject_type", "subject_id"])
    op.create_index("ix_site_pii_purge_log_purged_at", "site_pii_purge_log", ["purged_at"])

    op.create_table(
        "site_privacy_erasure_request",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("request_no", sa.String(32), nullable=False, unique=True),
        sa.Column("mobile_masked", sa.String(32), nullable=False),
        sa.Column("mobile_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("subject_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("member_scope", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("sms_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('pending', 'done', 'rejected')", name="ck_site_privacy_erasure_status"
        ),
    )
    op.create_index("ix_site_privacy_erasure_status", "site_privacy_erasure_request", ["status"])
    op.create_index("ix_site_privacy_erasure_mobile_hash", "site_privacy_erasure_request", ["mobile_hash"])


def downgrade() -> None:
    op.drop_index("ix_site_privacy_erasure_mobile_hash", table_name="site_privacy_erasure_request")
    op.drop_index("ix_site_privacy_erasure_status", table_name="site_privacy_erasure_request")
    op.drop_table("site_privacy_erasure_request")
    op.drop_index("ix_site_pii_purge_log_purged_at", table_name="site_pii_purge_log")
    op.drop_index("ix_site_pii_purge_log_subject", table_name="site_pii_purge_log")
    op.drop_table("site_pii_purge_log")
