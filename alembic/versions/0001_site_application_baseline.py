"""baseline site application, appointment and attachment tables

Revision ID: 0001_site_baseline
Revises:
Create Date: 2026-12-11
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_site_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_application",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("application_no", sa.String(32), nullable=False, unique=True),
        sa.Column("contact_name", sa.String(64), nullable=True),
        sa.Column("mobile", sa.String(32), nullable=True),
        sa.Column("mobile_hash", sa.String(64), nullable=True),
        sa.Column("wechat_id", sa.String(64), nullable=True),
        sa.Column("industry_direction", sa.String(64), nullable=True),
        sa.Column("source", sa.String(32), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lead_sync_status", sa.String(16), nullable=False, server_default="not_synced"),
        sa.Column("synced_to_lead_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_site_application_sync_due", "site_application", ["lead_sync_status", "synced_to_lead_at"])
    op.create_index("ix_site_application_submitted", "site_application", ["submitted_at"])
    op.create_index("ix_site_application_mobile_hash", "site_application", ["mobile_hash"])

    op.create_table(
        "site_appointment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("appointment_no", sa.String(32), nullable=False, unique=True),
        sa.Column("visitor_name", sa.String(64), nullable=True),
        sa.Column("mobile", sa.String(32), nullable=True),
        sa.Column("mobile_hash", sa.String(64), nullable=True),
        sa.Column("wechat_id", sa.String(64), nullable=True),
        sa.Column("industry_direction", sa.String(64), nullable=True),
        sa.Column("source", sa.String(32), nullable=True),
        sa.Column("visit_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_site_appointment_visit", "site_appointment", ["visit_at"])

    op.create_table(
        "site_attachment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("site_application.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("object_key", sa.String(255), nullable=False, unique=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_site_attachment_application", "site_attachment", ["application_id"])


def downgrade() -> None:
    op.drop_index("ix_site_attachment_application", table_name="site_attachment")
    op.drop_table("site_attachment")
    op.drop_index("ix_site_appointment_visit", table_name="site_appointment")
    op.drop_table("site_appointment")
    op.drop_index("ix_site_application_mobile_hash", table_name="site_application")
    op.drop_index("ix_site_application_submitted", table_name="site_application")
    op.drop_index("ix_site_application_sync_due", table_name="site_application")
    op.drop_table("site_application")
