"""Handlers for events coming back from the shipping service."""

import logging
import uuid

from sqlalchemy.orm import Session

from orderhub.models import Order, ProcessedEvent

log = logging.getLogger(__name__)

QUEUE = "core.events"
BINDINGS = ["shipment.created", "shipment.shipped", "shipment.delivered"]

STATUS_FOR = {
    "shipment.created": "fulfilling",
    "shipment.shipped": "shipped",
    "shipment.delivered": "delivered",
}


def handle(db: Session, event) -> None:
    if db.get(ProcessedEvent, event.id) is not None:
        return
    db.add(ProcessedEvent(event_id=event.id, event_type=event.type))
    order = db.get(Order, uuid.UUID(event.data["order_id"]))
    if order is None:
        log.warning("%s for unknown order %s", event.type, event.data.get("order_id"))
    elif order.status != "cancelled":
        order.status = STATUS_FOR[event.type]
        if event.data.get("tracking_number"):
            order.carrier = event.data.get("carrier")
            order.tracking_number = event.data["tracking_number"]
    db.commit()
