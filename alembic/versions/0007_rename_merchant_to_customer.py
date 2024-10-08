"""rename merchants -> customers, merchant_id -> customer_id

Revision ID: 0007
Revises: 0006
Create Date: 2024-10-08 10:03:15
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = ("users", "products", "orders", "api_keys", "idempotency_keys")

RENAMES = (
    ("ix_users_merchant_id", "ix_users_customer_id"),
    ("ix_products_merchant_id", "ix_products_customer_id"),
    ("ix_orders_merchant_id", "ix_orders_customer_id"),
    ("ix_api_keys_merchant_id", "ix_api_keys_customer_id"),
)


def upgrade() -> None:
    op.rename_table("merchants", "customers")
    for table in TABLES:
        op.alter_column(table, "merchant_id", new_column_name="customer_id")
    for old, new in RENAMES:
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")
    op.execute("ALTER TABLE products RENAME CONSTRAINT uq_products_merchant_sku TO uq_products_customer_sku")
    op.execute(
        "ALTER TABLE idempotency_keys RENAME CONSTRAINT uq_idempotency_merchant_key TO uq_idempotency_customer_key"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE idempotency_keys RENAME CONSTRAINT uq_idempotency_customer_key TO uq_idempotency_merchant_key"
    )
    op.execute("ALTER TABLE products RENAME CONSTRAINT uq_products_customer_sku TO uq_products_merchant_sku")
    for old, new in RENAMES:
        op.execute(f"ALTER INDEX {new} RENAME TO {old}")
    for table in TABLES:
        op.alter_column(table, "customer_id", new_column_name="merchant_id")
    op.rename_table("customers", "merchants")
