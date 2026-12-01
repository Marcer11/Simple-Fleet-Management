"""Přívěsy: typ přívěsu a počet náprav; km u přezutí, nasazení a kontroly dezénu nepovinné (přívěs nemá tachometr).

Revision ID: 0031_trailers
Revises: 0030_tire_retirements
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0031_trailers"
down_revision = "0030_tire_retirements"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("vehicles") as batch:
        batch.add_column(sa.Column("trailer_type", sa.String(20), nullable=True))
        batch.add_column(sa.Column("axles", sa.Integer, nullable=True))
    with op.batch_alter_table("tire_swaps") as batch:
        batch.alter_column("odometer", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("tire_mounts") as batch:
        batch.alter_column("mounted_km", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("tire_tread_checks") as batch:
        batch.alter_column("odometer", existing_type=sa.Integer(), nullable=True)


def downgrade():
    op.execute("UPDATE tire_tread_checks SET odometer = 0 WHERE odometer IS NULL")
    op.execute("UPDATE tire_mounts SET mounted_km = 0 WHERE mounted_km IS NULL")
    op.execute("UPDATE tire_swaps SET odometer = 0 WHERE odometer IS NULL")
    with op.batch_alter_table("tire_tread_checks") as batch:
        batch.alter_column("odometer", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("tire_mounts") as batch:
        batch.alter_column("mounted_km", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("tire_swaps") as batch:
        batch.alter_column("odometer", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("vehicles") as batch:
        batch.drop_column("axles")
        batch.drop_column("trailer_type")
