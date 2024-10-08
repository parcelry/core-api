import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from orderhub import clients, outbox
from orderhub.db import get_db
from orderhub.models import IdempotencyKey, Order, OrderEvent, OrderLine, Product, User
from orderhub.security import current_user

log = logging.getLogger(__name__)

router = APIRouter(prefix="/orders")


class LineIn(BaseModel):
    sku: str
    quantity: int


class OrderIn(BaseModel):
    customer_id: uuid.UUID | None = None
    external_ref: str | None = None
    lines: list[LineIn]
    ship_to: dict
    notes: str | None = None


def order_to_dict(order: Order) -> dict:
    return {
        "id": str(order.id),
        "order_number": order.order_number,
        "customer_id": str(order.customer_id),
        # old clients still read merchant_id
        "merchant_id": str(order.customer_id),
        "external_ref": order.external_ref,
        "status": order.status,
        "lines": [
            {
                "sku": line.sku,
                "name": line.name,
                "quantity": line.quantity,
                "unit_price_cents": line.unit_price_cents,
                "line_total_cents": line.line_total_cents,
            }
            for line in order.lines
        ],
        "subtotal_cents": order.subtotal_cents,
        "total_cents": order.total_cents,
        "currency": order.currency,
        "ship_to": order.ship_to,
        "reservation_id": order.reservation_id,
        "warehouse_code": order.warehouse_code,
        "carrier": order.carrier,
        "tracking_number": order.tracking_number,
        "notes": order.notes,
        "created_at": order.created_at.isoformat(),
    }


def _next_order_number(db: Session) -> str:
    seq = db.execute(text("SELECT nextval('order_number_seq')")).scalar_one()
    return f"PO-{seq:06d}"


def try_reserve(db: Session, order: Order) -> bool:
    lines = [{"sku": line.sku, "quantity": line.quantity} for line in order.lines]
    order.reservation_attempts += 1
    order.last_reservation_attempt_at = datetime.now(timezone.utc)
    try:
        reservation = clients.reserve(str(order.id), str(order.customer_id), lines)
    except clients.InsufficientStock:
        order.status = "on_hold"
        return False
    except Exception:
        # inventory is down; the order stays pending and the worker retries
        log.exception("reservation failed for %s", order.order_number)
        return False
    order.status = "confirmed"
    order.reservation_id = reservation["reservation_id"]
    order.warehouse_code = reservation["warehouse_code"]
    outbox.enqueue(
        db,
        "order.confirmed",
        {
            "order_id": str(order.id),
            "order_number": order.order_number,
            "customer_id": str(order.customer_id),
            "reservation_id": order.reservation_id,
            "warehouse_code": order.warehouse_code,
            "lines": lines,
            "ship_to": order.ship_to,
        },
    )
    return True


@router.post("", status_code=201)
def create_order(
    body: OrderIn,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    customer_id = body.customer_id if user.role == "staff" else user.customer_id
    if customer_id is None:
        raise HTTPException(422, "customer_id is required")
    if idempotency_key:
        seen = db.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.customer_id == customer_id, IdempotencyKey.key == idempotency_key
            )
        )
        if seen is not None:
            response.status_code = 200
            return order_to_dict(db.get(Order, seen.order_id))
    lines = []
    for index, line in enumerate(body.lines):
        product = db.scalar(
            select(Product).where(Product.customer_id == customer_id, Product.sku == line.sku, Product.active)
        )
        if product is None:
            raise HTTPException(422, f"unknown SKU {line.sku}")
        lines.append(
            OrderLine(
                position=index,
                sku=product.sku,
                name=product.name,
                quantity=line.quantity,
                unit_price_cents=product.unit_price_cents,
                line_total_cents=product.unit_price_cents * line.quantity,
            )
        )
    subtotal = sum(line.line_total_cents for line in lines)
    order = Order(
        order_number=_next_order_number(db),
        customer_id=customer_id,
        external_ref=body.external_ref,
        subtotal_cents=subtotal,
        total_cents=subtotal,
        currency="EUR",
        ship_to=body.ship_to,
        notes=body.notes,
        lines=lines,
    )
    db.add(order)
    db.flush()
    db.add(OrderEvent(order_id=order.id, type="order.created", message=f"Order created by {user.email}"))
    if idempotency_key:
        db.add(
            IdempotencyKey(
                customer_id=customer_id,
                key=idempotency_key,
                order_id=order.id,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
        )
    try_reserve(db, order)
    outbox.enqueue(db, "order.created", {"order_id": str(order.id), "order_number": order.order_number})
    db.commit()
    return order_to_dict(order)


@router.get("")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Order).order_by(Order.created_at.desc())
    if user.role != "staff":
        stmt = stmt.where(Order.customer_id == user.customer_id)
    return [order_to_dict(o) for o in db.scalars(stmt)]


@router.get("/{order_id}/events")
def order_events(order_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None or (user.role != "staff" and order.customer_id != user.customer_id):
        raise HTTPException(404, "order not found")
    events_ = db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.created_at))
    return [{"type": e.type, "message": e.message, "created_at": e.created_at.isoformat()} for e in events_]


@router.get("/{order_id}")
def get_order(order_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None or (user.role != "staff" and order.customer_id != user.customer_id):
        raise HTTPException(404, "order not found")
    return order_to_dict(order)
