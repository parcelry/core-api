"""Handlers for events consumed from the `core.events` queue.

Each handler runs inside the consumer's transaction and must be safe to run
against an order in any status: events from shipping and inventory travel
through different queues and can overtake each other.
"""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from orderhub.events import outbox
from orderhub.models import Order
from orderhub.models.orders import (
    STATUS_CANCELLED,
    STATUS_CONFIRMED,
    STATUS_DELIVERED,
    STATUS_FULFILLING,
    STATUS_ON_HOLD,
    STATUS_SHIPPED,
)
from orderhub.services import state
from orderhub.services.orders import add_timeline, lock_order
from orderhub.services.serializers import order_cancelled_data

VOID_CANCEL_REASON = "shipment_voided"

log = logging.getLogger(__name__)

Handler = Callable[[Session, dict], None]


def _load_order(db: Session, data: dict, event_type: str) -> Order | None:
    raw = data.get("order_id")
    try:
        order_id = uuid.UUID(str(raw))
    except (ValueError, TypeError):
        log.warning("event without a usable order_id", extra={"event_type": event_type, "order_id": raw})
        return None
    order = lock_order(db, order_id)
    if order is None:
        log.warning("event for unknown order", extra={"event_type": event_type, "order_id": str(order_id)})
    return order


def _advance(order: Order, target: str) -> bool:
    if state.can_advance(order.status, target):
        order.status = target
        return True
    return False


def _reinstate(db: Session, order: Order, target: str, data: dict) -> bool:
    """Undo a cancellation that shipping could not carry out: the parcel is with the carrier."""
    if not state.can_reinstate(order.status, target):
        return False
    cancel_reason = order.cancel_reason
    order.status = target
    order.cancel_reason = None
    timeline = {"previous_status": STATUS_CANCELLED, "status": target, "cancel_reason": cancel_reason}
    if data.get("shipment_id") is not None:
        timeline["shipment_id"] = data["shipment_id"]
    add_timeline(
        db,
        order,
        "order.reinstated",
        f"Cancellation could not be completed: the shipment was already with the carrier, order is {target}",
        timeline,
    )
    db.flush()  # keeps this entry ahead of the shipment entry that follows
    return True


def _fill_tracking(order: Order, data: dict) -> None:
    if order.status == STATUS_CANCELLED:
        return
    if data.get("carrier") and not order.carrier:
        order.carrier = data["carrier"]
    if data.get("tracking_number") and not order.tracking_number:
        order.tracking_number = data["tracking_number"]


def _timeline_data(data: dict, *keys: str, applied: bool) -> dict:
    out = {key: data.get(key) for key in keys if data.get(key) is not None}
    if not applied:
        out["status_unchanged"] = True
    return out


def on_shipment_created(db: Session, data: dict) -> None:
    order = _load_order(db, data, "shipment.created")
    if order is None:
        return
    applied = _advance(order, STATUS_FULFILLING)
    if order.status == STATUS_FULFILLING and data.get("carrier") and data.get("tracking_number"):
        # a replacement label after a void carries the tracking number that counts
        order.carrier = data["carrier"]
        order.tracking_number = data["tracking_number"]
    else:
        _fill_tracking(order, data)
    carrier = data.get("carrier") or "carrier"
    add_timeline(
        db,
        order,
        "shipment.created",
        f"Label purchased with {carrier} ({data.get('tracking_number') or 'no tracking number'})",
        _timeline_data(
            data, "shipment_id", "carrier", "service", "tracking_number", "warehouse_code", applied=applied
        ),
    )


def on_shipment_shipped(db: Session, data: dict) -> None:
    order = _load_order(db, data, "shipment.shipped")
    if order is None:
        return
    applied = _advance(order, STATUS_SHIPPED) or _reinstate(db, order, STATUS_SHIPPED, data)
    _fill_tracking(order, data)
    add_timeline(
        db,
        order,
        "shipment.shipped",
        f"Shipment handed to {data.get('carrier') or 'the carrier'}",
        _timeline_data(
            data, "shipment_id", "carrier", "tracking_number", "tracking_url", "shipped_at", applied=applied
        ),
    )


def on_shipment_delivered(db: Session, data: dict) -> None:
    order = _load_order(db, data, "shipment.delivered")
    if order is None:
        return
    applied = _advance(order, STATUS_DELIVERED) or _reinstate(db, order, STATUS_DELIVERED, data)
    _fill_tracking(order, data)
    add_timeline(
        db,
        order,
        "shipment.delivered",
        "Shipment delivered",
        _timeline_data(data, "shipment_id", "tracking_number", "delivered_at", applied=applied),
    )


def on_shipment_voided(db: Session, data: dict) -> None:
    order = _load_order(db, data, "shipment.voided")
    if order is None:
        return
    previous = order.status
    if previous == STATUS_FULFILLING:
        order.carrier = None
        order.tracking_number = None
    add_timeline(
        db,
        order,
        "shipment.voided",
        f"Shipment label voided: {data.get('reason') or 'no reason given'}",
        _timeline_data(data, "shipment_id", "reason", applied=True),
    )
    if previous not in (STATUS_CONFIRMED, STATUS_FULFILLING):
        # Already cancelled (shipping voids in response to order.cancelled), or the parcel is on its way.
        return
    # There is one shipment per order and no re-ship, so the order ends here.
    # Inventory returns the stock when it consumes shipment.voided.
    db.flush()  # keeps the void entry ahead of the cancellation entry
    order.status = STATUS_CANCELLED
    order.cancel_reason = VOID_CANCEL_REASON
    add_timeline(
        db,
        order,
        "order.cancelled",
        "Order cancelled: shipment label voided",
        {"reason": VOID_CANCEL_REASON, "from": previous},
    )
    outbox.enqueue(db, "order.cancelled", order_cancelled_data(order, order.reservation_id, VOID_CANCEL_REASON))


def on_shipment_exception(db: Session, data: dict) -> None:
    order = _load_order(db, data, "shipment.exception")
    if order is None:
        return
    add_timeline(
        db,
        order,
        "shipment.exception",
        f"Shipment problem: {data.get('message') or data.get('code') or 'unknown'}",
        _timeline_data(data, "shipment_id", "code", "message", applied=True),
    )


def on_reservation_expired(db: Session, data: dict) -> None:
    order = _load_order(db, data, "reservation.expired")
    if order is None:
        return
    reservation_id = str(data.get("reservation_id") or "")
    if order.status != STATUS_CONFIRMED or (order.reservation_id and order.reservation_id != reservation_id):
        # Already picked up by shipping (or cancelled, or re-reserved): nothing to undo.
        log.info(
            "ignoring reservation.expired",
            extra={"order_id": str(order.id), "status": order.status, "reservation_id": reservation_id},
        )
        return
    # Stock is free again; park the order so the retry job reserves it afresh.
    order.status = STATUS_ON_HOLD
    order.reservation_id = None
    order.warehouse_code = None
    add_timeline(
        db,
        order,
        "reservation.expired",
        "Stock reservation expired before shipment, order put on hold",
        {"reservation_id": reservation_id},
    )


HANDLERS: dict[str, Handler] = {
    "shipment.created": on_shipment_created,
    "shipment.shipped": on_shipment_shipped,
    "shipment.delivered": on_shipment_delivered,
    "shipment.voided": on_shipment_voided,
    "shipment.exception": on_shipment_exception,
    "reservation.expired": on_reservation_expired,
}

BINDING_KEYS = tuple(HANDLERS)
