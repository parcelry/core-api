"""shipments moved to the shipping service

Carrier and tracking number are copied onto the order so the order API
keeps returning them; the shipments table goes away.

Revision ID: 0006
Revises: 0005
Create Date: 2024-08-20 13:47:29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("carrier", sa.String(40)))
    op.add_column("orders", sa.Column("tracking_number", sa.String(80)))
    op.add_column("orders", sa.Column("service_level", sa.String(20), nullable=False, server_default="standard"))
    op.add_column("orders", sa.Column("cancel_reason", sa.String(200)))
    op.execute(
        """
        UPDATE orders o
           SET carrier = s.carrier, tracking_number = s.tracking_number
          FROM shipments s
         WHERE s.order_id = o.id AND s.status <> 'voided'
        """
    )
    op.drop_table("shipments")


def downgrade() -> None:
    op.create_table(
        "shipments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("carrier", sa.String(40)),
        sa.Column("tracking_number", sa.String(80)),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("label_zpl", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    for column in ("cancel_reason", "service_level", "tracking_number", "carrier"):
        op.drop_column("orders", column)
