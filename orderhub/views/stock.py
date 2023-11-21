import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.inventory import service
from orderhub.models import StockLevel, User
from orderhub.security import current_user, require_staff

router = APIRouter(prefix="/stock")


class ReceiptIn(BaseModel):
    merchant_id: uuid.UUID
    warehouse_code: str
    sku: str
    quantity: int


@router.get("")
def list_stock(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(StockLevel).order_by(StockLevel.sku, StockLevel.warehouse_code)
    if user.role != "staff":
        stmt = stmt.where(StockLevel.merchant_id == user.merchant_id)
    return [
        {
            "merchant_id": str(level.merchant_id),
            "sku": level.sku,
            "warehouse_code": level.warehouse_code,
            "on_hand": level.on_hand,
            "reserved": level.reserved,
            "available": level.available,
        }
        for level in db.scalars(stmt)
    ]


@router.post("/receipts", status_code=201)
def receive_stock(body: ReceiptIn, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    level = service.receive(db, body.merchant_id, body.sku, body.warehouse_code, body.quantity)
    db.commit()
    return {"sku": level.sku, "warehouse_code": level.warehouse_code, "on_hand": level.on_hand}
