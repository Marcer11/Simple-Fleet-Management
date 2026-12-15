"""Tankování: automatické dohledání pumpy v Timeline (od kdy se dohledává).

Revision ID: 0034_station_lookup
Revises: 0033_data_check_dismissals
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "0034_station_lookup"
down_revision = "0033_data_check_dismissals"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("fuel_records") as batch:
        batch.add_column(sa.Column("station_lookup_since", sa.DateTime, nullable=True))


def downgrade():
    with op.batch_alter_table("fuel_records") as batch:
        batch.drop_column("station_lookup_since")
