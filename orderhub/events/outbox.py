"""Transactional outbox: events are written in the same transaction as the
state change and published to RabbitMQ by the worker."""

import uuid

from sqlalchemy.orm import Session

from orderhub.logging_config import current_correlation_id
from orderhub.models import OutboxEvent


def enqueue(db: Session, event_type: str, data: dict, correlation_id: str | None = None) -> OutboxEvent:
    row = OutboxEvent(
        id=uuid.uuid4(),
        event_type=event_type,
        payload=data,
        correlation_id=correlation_id or current_correlation_id(),
    )
    db.add(row)
    return row
