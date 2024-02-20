"""Publishes domain events to RabbitMQ (topic exchange `parcelry.events`)."""

import logging
import os

from parcelry_common.events import Publisher

log = logging.getLogger(__name__)

AMQP_URL = os.environ.get("AMQP_URL", "amqp://guest:guest@localhost:5672/%2F")

_publisher: Publisher | None = None


def publish(event: str, payload: dict) -> bool:
    global _publisher
    if _publisher is None:
        _publisher = Publisher(AMQP_URL)
    try:
        _publisher.publish(event, payload)
    except Exception:
        # the order is already committed at this point; ops replays from the DB if needed
        log.exception("could not publish %s", event)
        _publisher = None
        return False
    return True
