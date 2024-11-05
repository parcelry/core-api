"""customer shipping preferences, product dimensions

Revision ID: 0008
Revises: 0007
Create Date: 2024-11-05 15:22:08
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("preferred_carrier", sa.String(40)))
    op.add_column(
        "customers",
        sa.Column("default_service_level", sa.String(20), nullable=False, server_default="standard"),
    )
    op.add_column("products", sa.Column("length_mm", sa.Integer))
    op.add_column("products", sa.Column("width_mm", sa.Integer))
    op.add_column("products", sa.Column("height_mm", sa.Integer))


def downgrade() -> None:
    for column in ("height_mm", "width_mm", "length_mm"):
        op.drop_column("products", column)
    op.drop_column("customers", "default_service_level")
    op.drop_column("customers", "preferred_carrier")
