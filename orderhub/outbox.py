"""Transactional outbox.

Events are written in the same transaction as the change they describe and
pushed to RabbitMQ by the worker, so a broker outage no longer loses them.
"""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.models import OutboxEvent

log = logging.getLogger(__name__)


def enqueue(db: Session, event_type: str, payload: dict) -> None:
    db.add(OutboxEvent(id=uuid.uuid4(), event_type=event_type, payload=payload))


def publish_pending(db: Session, publisher, limit: int = 100) -> int:
    rows = db.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.published_at.is_(None))
        .order_by(OutboxEvent.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for row in rows:
        publisher.publish(row.event_type, row.payload)
        row.published_at = datetime.now(timezone.utc)
        row.attempts += 1
    db.commit()
    if rows:
        log.info("published %d outbox events", len(rows))
    return len(rows)
