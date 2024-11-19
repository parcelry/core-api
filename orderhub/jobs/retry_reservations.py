"""Retry stock reservation for pending and on-hold orders.

`pending` orders are the ones inventory could not be reached for; `on_hold`
ones were short on stock.
"""

import logging
from datetime import timedelta

from sqlalchemy import select

from orderhub.config import get_settings
from orderhub.db import session_scope
from orderhub.models import Order, utcnow
from orderhub.models.orders import STATUS_ON_HOLD, STATUS_PENDING
from orderhub.services import orders as order_service

log = logging.getLogger(__name__)

BATCH_SIZE = 200


def run() -> dict:
    settings = get_settings()
    now = utcnow()
    # leave orders alone while the API request that created them may still be reserving
    min_age = now - timedelta(seconds=settings.reservation_retry_min_age_seconds)

    with session_scope() as db:
        rows = db.execute(
            select(Order.id, Order.status, Order.created_at)
            .where(Order.status.in_([STATUS_PENDING, STATUS_ON_HOLD]), Order.created_at <= min_age)
            .order_by(Order.created_at)
            .limit(BATCH_SIZE)
        ).all()

    stats = {"checked": len(rows), "confirmed": 0, "expired": 0, "unavailable": 0}
    for order_id, status, created_at in rows:
        try:
            with session_scope() as db:
                outcome = order_service.attempt_reservation(db, order_id)
            if outcome == order_service.RESERVED:
                stats["confirmed"] += 1
            elif outcome == order_service.UNAVAILABLE:
                stats["unavailable"] += 1
        except Exception:  # noqa: BLE001
            log.exception("reservation retry failed", extra={"order_id": str(order_id)})
    if stats["checked"]:
        log.info("reservation retry run", extra=stats)
    return stats
