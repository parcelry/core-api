import logging
from datetime import timedelta

from sqlalchemy import delete

from orderhub.config import get_settings
from orderhub.db import session_scope
from orderhub.models import IdempotencyKey, OutboxEvent, ProcessedEvent, utcnow

log = logging.getLogger(__name__)

PROCESSED_EVENTS_RETENTION_DAYS = 30


def purge_outbox() -> int:
    """Delete outbox rows published more than OUTBOX_RETENTION_DAYS ago."""
    cutoff = utcnow() - timedelta(days=get_settings().outbox_retention_days)
    with session_scope() as db:
        result = db.execute(
            delete(OutboxEvent).where(OutboxEvent.published_at.is_not(None), OutboxEvent.published_at < cutoff)
        )
    if result.rowcount:
        log.info("purged outbox rows", extra={"deleted": result.rowcount})
    return result.rowcount


def purge_idempotency_keys() -> int:
    with session_scope() as db:
        result = db.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at < utcnow()))
    if result.rowcount:
        log.info("purged idempotency keys", extra={"deleted": result.rowcount})
    return result.rowcount


def purge_processed_events() -> int:
    cutoff = utcnow() - timedelta(days=PROCESSED_EVENTS_RETENTION_DAYS)
    with session_scope() as db:
        result = db.execute(delete(ProcessedEvent).where(ProcessedEvent.processed_at < cutoff))
    if result.rowcount:
        log.info("purged processed events", extra={"deleted": result.rowcount})
    return result.rowcount


def run() -> None:
    purge_outbox()
    purge_idempotency_keys()
    purge_processed_events()
