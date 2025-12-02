"""Outbox publisher: moves committed outbox rows onto the event exchange."""

import logging
from datetime import UTC, datetime

from parcelry_common.events import Envelope
from sqlalchemy import select

from orderhub.config import SERVICE_NAME, get_settings
from orderhub.db import session_scope
from orderhub.models import OutboxEvent, utcnow

log = logging.getLogger(__name__)


class PublishError(Exception):
    pass


def _occurred_at(moment: datetime) -> str:
    moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def build_envelope(row: OutboxEvent) -> Envelope:
    # The outbox row id is the event id, so a re-publish after a crash carries
    # the same id and consumers can drop it.
    return Envelope(
        id=str(row.id),
        type=row.event_type,
        data=row.payload,
        occurred_at=_occurred_at(row.created_at),
        source=SERVICE_NAME,
        correlation_id=row.correlation_id,
    )


def publish_pending(publisher, batch_size: int | None = None) -> int:
    """Publish unpublished rows oldest first. Stops at the first failure so
    events of one order never overtake each other."""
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
                publisher.publish(build_envelope(row))
            except Exception as exc:  # noqa: BLE001
                row.last_error = f"{type(exc).__name__}: {exc}"[:500]
                failure = exc
                break
            row.published_at = utcnow()
            row.last_error = None
            published += 1
    if published:
        log.info("published outbox events", extra={"count": published})
    if failure is not None:
        raise PublishError(str(failure)) from failure
    return published
