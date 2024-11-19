"""Outbox publisher: moves committed outbox rows onto the event exchange."""

import logging

from sqlalchemy import select

from orderhub.config import get_settings
from orderhub.db import session_scope
from orderhub.models import OutboxEvent, utcnow

log = logging.getLogger(__name__)


class PublishError(Exception):
    pass


def publish_pending(publisher, batch_size: int | None = None) -> int:
    """Publish unpublished rows, oldest first."""
    limit = batch_size or get_settings().outbox_batch_size
    published = 0
    failure: Exception | None = None
    with session_scope() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.attempts += 1
            try:
                publisher.publish(row.event_type, row.payload)
            except Exception as exc:  # noqa: BLE001
                row.last_error = f"{type(exc).__name__}: {exc}"[:500]
                failure = exc
                continue
            row.published_at = utcnow()
            row.last_error = None
            published += 1
    if published:
        log.info("published outbox events", extra={"count": published})
    if failure is not None:
        raise PublishError(str(failure)) from failure
    return published
