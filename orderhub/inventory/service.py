"""Stock bookkeeping. One row per (merchant, sku, warehouse)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.models import StockLevel

WAREHOUSES = ("AMS1", "LEJ1")


class InsufficientStock(Exception):
    def __init__(self, sku: str, requested: int, available: int) -> None:
        super().__init__(f"not enough stock for {sku}: requested {requested}, available {available}")
        self.sku = sku
        self.requested = requested
        self.available = available


def receive(db: Session, merchant_id: uuid.UUID, sku: str, warehouse_code: str, quantity: int) -> StockLevel:
    level = db.scalar(
        select(StockLevel).where(
            StockLevel.merchant_id == merchant_id, StockLevel.sku == sku, StockLevel.warehouse_code == warehouse_code
        )
    )
    if level is None:
        level = StockLevel(merchant_id=merchant_id, sku=sku, warehouse_code=warehouse_code, on_hand=0, reserved=0)
        db.add(level)
    level.on_hand += quantity
    return level


def reserve(db: Session, merchant_id: uuid.UUID, lines: list[tuple[str, int]]) -> str:
    """Reserve all lines from the first warehouse that can cover them. Returns the warehouse code."""
    shortage: InsufficientStock | None = None
    for warehouse_code in WAREHOUSES:
        levels = {
            level.sku: level
            for level in db.scalars(
                select(StockLevel)
                .where(StockLevel.merchant_id == merchant_id, StockLevel.warehouse_code == warehouse_code)
                .with_for_update()
            )
        }
        for sku, quantity in lines:
            available = levels[sku].available if sku in levels else 0
            if available < quantity:
                shortage = InsufficientStock(sku, quantity, available)
                break
        else:
            for sku, quantity in lines:
                levels[sku].reserved += quantity
            return warehouse_code
    assert shortage is not None
    raise shortage


def release(db: Session, merchant_id: uuid.UUID, warehouse_code: str, lines: list[tuple[str, int]]) -> None:
    for sku, quantity in lines:
        level = db.scalar(
            select(StockLevel).where(
                StockLevel.merchant_id == merchant_id, StockLevel.sku == sku, StockLevel.warehouse_code == warehouse_code
            )
        )
        if level is not None:
            level.reserved = max(0, level.reserved - quantity)
