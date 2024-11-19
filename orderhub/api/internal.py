import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from orderhub.auth.service import require_service
from orderhub.db import get_db
from orderhub.errors import not_found
from orderhub.models import Customer, Order
from orderhub.services.serializers import customer_to_dict, order_to_dict

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(require_service)])


@router.get("/orders/{order_id}")
def get_order(order_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    order = db.get(Order, order_id)
    if order is None:
        raise not_found("order")
    customer = db.get(Customer, order.customer_id)
    body = order_to_dict(order)
    body["customer"] = {
        "id": str(customer.id),
        "name": customer.name,
        "contact_email": customer.contact_email,
        "shipping_prefs": customer.shipping_prefs,
    }
    return body


@router.get("/customers/{customer_id}")
def get_customer(customer_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise not_found("customer")
    return customer_to_dict(customer)
