import os
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Customer, Order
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
    customer = db.get(Customer, order.customer_id)
    body = order_to_dict(order)
    body["customer"] = {
        "id": str(customer.id),
        "name": customer.name,
        "contact_email": customer.contact_email,
        "shipping_prefs": {
            "preferred_carrier": customer.preferred_carrier,
            "default_service_level": customer.default_service_level,
        },
    }
    return body


@router.get("/customers/{customer_id}")
def get_customer(customer_id: uuid.UUID, db: Session = Depends(get_db)):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "customer not found")
    return {
        "id": str(customer.id),
        "name": customer.name,
        "slug": customer.slug,
        "contact_email": customer.contact_email,
        "status": customer.status,
    }
