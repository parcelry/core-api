"""Publishes domain events to RabbitMQ (topic exchange `parcelry.events`)."""

import json
import logging
import os
import time

import pika

log = logging.getLogger(__name__)

EXCHANGE = "parcelry.events"
AMQP_URL = os.environ.get("AMQP_URL", "amqp://guest:guest@localhost:5672/%2F")


def publish(event: str, payload: dict) -> bool:
    body = json.dumps({"event": event, "timestamp": time.time(), "payload": payload})
    try:
        connection = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
        channel = connection.channel()
        channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
        channel.basic_publish(
            EXCHANGE,
            event,
            body,
            pika.BasicProperties(content_type="application/json", delivery_mode=2),
        )
        connection.close()
    except pika.exceptions.AMQPError:
        # the order is already committed at this point; ops replays from the DB if needed
        log.exception("could not publish %s", event)
        return False
    return True
