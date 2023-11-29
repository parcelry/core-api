import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Order, Shipment, User
from orderhub.security import current_user

router = APIRouter(prefix="/shipments")


def _shipment(s: Shipment) -> dict:
    return {
        "id": str(s.id),
        "order_id": str(s.order_id),
        "carrier": s.carrier,
        "tracking_number": s.tracking_number,
        "status": s.status,
        "created_at": s.created_at.isoformat(),
    }


@router.get("")
def list_shipments(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Shipment).join(Order, Order.id == Shipment.order_id).order_by(Shipment.created_at.desc())
    if user.role != "staff":
        stmt = stmt.where(Order.merchant_id == user.merchant_id)
    return [_shipment(s) for s in db.scalars(stmt)]


@router.get("/{shipment_id}/label", response_class=PlainTextResponse)
def label(shipment_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    shipment = db.get(Shipment, shipment_id)
    if shipment is None or not shipment.label_zpl:
        raise HTTPException(404, "label not found")
    order = db.get(Order, shipment.order_id)
    if user.role != "staff" and order.merchant_id != user.merchant_id:
        raise HTTPException(404, "label not found")
    return shipment.label_zpl
