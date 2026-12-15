"""Tankování: Google Place ID a poloha pumpy (výběr pumpy v okolí, párování s Timeline).

Revision ID: 0035_station_place
Revises: 0034_station_lookup
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "0035_station_place"
down_revision = "0034_station_lookup"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("fuel_records") as batch:
        batch.add_column(sa.Column("station_place_id", sa.String(255), nullable=True))
        batch.add_column(sa.Column("station_lat", sa.DECIMAL(9, 6), nullable=True))
        batch.add_column(sa.Column("station_lng", sa.DECIMAL(9, 6), nullable=True))
        batch.create_index("ix_fuel_records_station_place_id", ["station_place_id"])


def downgrade():
    with op.batch_alter_table("fuel_records") as batch:
        batch.drop_index("ix_fuel_records_station_place_id")
        batch.drop_column("station_lng")
        batch.drop_column("station_lat")
        batch.drop_column("station_place_id")
