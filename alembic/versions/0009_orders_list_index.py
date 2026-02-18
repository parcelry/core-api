"""index for the order list and the reservation retry scan

Revision ID: 0009
Revises: 0008
Create Date: 2026-02-18 11:40:55
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_orders_customer_created", "orders", ["customer_id", sa.text("created_at DESC")])
    op.create_index(
        "ix_orders_awaiting_stock",
        "orders",
        ["created_at"],
        postgresql_where=sa.text("status IN ('pending', 'on_hold')"),
    )


def downgrade() -> None:
    op.drop_index("ix_orders_awaiting_stock", table_name="orders")
    op.drop_index("ix_orders_customer_created", table_name="orders")
