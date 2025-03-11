"""Consumer for the `core.events` queue."""

import logging

from sqlalchemy.dialects.postgresql import insert

from orderhub.db import session_scope
from orderhub.events import handlers
from orderhub.models import ProcessedEvent

log = logging.getLogger(__name__)

QUEUE = "core.events"


def handle_event(event_id: str, event_type: str, data: dict) -> bool:
    """Apply one event exactly once. Returns False when it was seen before.

    The processed_events row and the handler's changes share a transaction:
    either both are committed or the event is redelivered.
    """
    with session_scope() as db:
        inserted = db.execute(
            insert(ProcessedEvent)
            .values(event_id=event_id, event_type=event_type)
            .on_conflict_do_nothing(index_elements=[ProcessedEvent.event_id])
            .returning(ProcessedEvent.event_id)
        ).first()
        if inserted is None:
            log.info("duplicate event skipped", extra={"event_id": event_id, "event_type": event_type})
            return False
        handler = handlers.HANDLERS.get(event_type)
        if handler is None:
            log.debug("no handler for event", extra={"event_id": event_id, "event_type": event_type})
            return True
        handler(db, data or {})
    log.info("event processed", extra={"event_id": event_id, "event_type": event_type})
    return True


def on_envelope(envelope) -> None:
    handle_event(str(envelope.id), envelope.type, envelope.data)
