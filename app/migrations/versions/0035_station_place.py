"""Tankování: Google Place ID a poloha pumpy (výběr pumpy v okolí, párování s Timeline), klíče Google u uživatele.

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
        batch.add_column(sa.Column("station_place_checked_at", sa.DateTime, nullable=True))
        batch.create_index("ix_fuel_records_station_place_id", ["station_place_id"])
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("google_places_api_key", sa.String(100), nullable=True))
        batch.add_column(sa.Column("google_maps_key", sa.String(100), nullable=True))


def downgrade():
    with op.batch_alter_table("users") as batch:
        batch.drop_column("google_maps_key")
        batch.drop_column("google_places_api_key")
    with op.batch_alter_table("fuel_records") as batch:
        batch.drop_column("station_place_checked_at")
        batch.drop_index("ix_fuel_records_station_place_id")
        batch.drop_column("station_lng")
        batch.drop_column("station_lat")
        batch.drop_column("station_place_id")
