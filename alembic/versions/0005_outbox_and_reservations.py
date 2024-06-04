"""outbox, processed events, reservation columns; drop stock tables

Stock moved to the inventory service. Orders now carry the reservation
handed back by inventory instead of joining stock_levels.

Revision ID: 0005
Revises: 0004
Create Date: 2024-06-04 11:12:44
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "outbox",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text),
    )
    op.create_index(
        "ix_outbox_unpublished", "outbox", ["created_at"], postgresql_where=sa.text("published_at IS NULL")
    )
    op.create_table(
        "processed_events",
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.add_column("orders", sa.Column("reservation_id", sa.String(64)))
    op.add_column("orders", sa.Column("warehouse_code", sa.String(16)))
    op.add_column("orders", sa.Column("reservation_attempts", sa.Integer, nullable=False, server_default="0"))
    op.add_column("orders", sa.Column("last_reservation_attempt_at", sa.DateTime(timezone=True)))
    op.drop_table("stock_levels")


def downgrade() -> None:
    op.create_table(
        "stock_levels",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("merchant_id", UUID, sa.ForeignKey("merchants.id"), nullable=False),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("warehouse_code", sa.String(16), nullable=False),
        sa.Column("on_hand", sa.Integer, nullable=False, server_default="0"),
        sa.Column("reserved", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("merchant_id", "sku", "warehouse_code", name="uq_stock_levels"),
    )
    for column in ("last_reservation_attempt_at", "reservation_attempts", "warehouse_code", "reservation_id"):
        op.drop_column("orders", column)
    op.drop_table("processed_events")
    op.drop_table("outbox")
