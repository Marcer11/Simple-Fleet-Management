"""Kontrola dat: hlášení označená jako „není chyba“.

Revision ID: 0033_data_check_dismissals
Revises: 0032_calendar_points_attachments
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "0033_data_check_dismissals"
down_revision = "0032_calendar_points_attachments"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "data_check_dismissals",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_key", sa.String(255), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("vehicle_id", "issue_key", name="uq_data_check_dismissal"),
    )


def downgrade():
    op.drop_table("data_check_dismissals")
