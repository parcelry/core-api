import os
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Merchant, Order
from orderhub.views.orders import order_to_dict

INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")


def require_internal(x_internal_token: str = Header("")) -> None:
    if not INTERNAL_API_TOKEN or x_internal_token != INTERNAL_API_TOKEN:
        raise HTTPException(401, "invalid internal token")


router = APIRouter(prefix="/internal", dependencies=[Depends(require_internal)])


@router.get("/orders/{order_id}")
def get_order(order_id: uuid.UUID, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "order not found")
    merchant = db.get(Merchant, order.merchant_id)
    body = order_to_dict(order)
    body["customer"] = {"id": str(merchant.id), "name": merchant.name, "contact_email": merchant.contact_email}
    return body


@router.get("/customers/{merchant_id}")
def get_merchant(merchant_id: uuid.UUID, db: Session = Depends(get_db)):
    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(404, "customer not found")
    return {
        "id": str(merchant.id),
        "name": merchant.name,
        "slug": merchant.slug,
        "contact_email": merchant.contact_email,
        "status": merchant.status,
    }
