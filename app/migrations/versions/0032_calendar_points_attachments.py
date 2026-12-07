"""Kalendář (tajná adresa), bodové konto (zápisy a pravidla uživatele) a přílohy.

Revision ID: 0032_calendar_points_attachments
Revises: 0031_trailers
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0032_calendar_points_attachments"
down_revision = "0031_trailers"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("calendar_token", sa.String(64), nullable=True))
        batch.add_column(sa.Column("points_max", sa.Integer, nullable=True))
        batch.add_column(sa.Column("points_deduct_months", sa.Integer, nullable=True))
        batch.add_column(sa.Column("points_deduct_amount", sa.Integer, nullable=True))
        batch.add_column(sa.Column("points_training", sa.Integer, nullable=True))
        batch.create_index("ix_users_calendar_token", ["calendar_token"], unique=True)

    op.create_table(
        "point_entries",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("record_date", sa.Date, nullable=False),
        sa.Column("offense_date", sa.Date, nullable=True),
        sa.Column("points", sa.Integer, nullable=False),
        sa.Column("description", sa.String(200), nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("expense_id", sa.Integer, sa.ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_point_entries_user_id", "point_entries", ["user_id"])
    op.create_index("ix_point_entries_expense_id", "point_entries", ["expense_id"])

    op.create_table(
        "attachments",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("parent_type", sa.String(20), nullable=False),
        sa.Column("parent_id", sa.Integer, nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("uploaded_by_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("description", sa.String(200), nullable=True),
        sa.Column("stored_name", sa.String(80), nullable=False),
        sa.Column("content_type", sa.String(50), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("has_thumb", sa.Boolean, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("stored_name", name="uq_attachments_stored_name"),
    )
    op.create_index("ix_attachments_parent", "attachments", ["parent_type", "parent_id"])
    op.create_index("ix_attachments_vehicle_id", "attachments", ["vehicle_id"])
    op.create_index("ix_attachments_owner_id", "attachments", ["owner_id"])


def downgrade():
    op.drop_index("ix_attachments_owner_id", "attachments")
    op.drop_index("ix_attachments_vehicle_id", "attachments")
    op.drop_index("ix_attachments_parent", "attachments")
    op.drop_table("attachments")
    op.drop_index("ix_point_entries_expense_id", "point_entries")
    op.drop_index("ix_point_entries_user_id", "point_entries")
    op.drop_table("point_entries")
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_calendar_token")
        batch.drop_column("points_training")
        batch.drop_column("points_deduct_amount")
        batch.drop_column("points_deduct_months")
        batch.drop_column("points_max")
        batch.drop_column("calendar_token")
