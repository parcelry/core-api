from datetime import timedelta

import pytest
from sqlalchemy import select

from orderhub.events import publisher as outbox_publisher
from orderhub.jobs import cleanup
from orderhub.models import OutboxEvent, utcnow


class RecordingPublisher:
    def __init__(self, fail_on: str | None = None) -> None:
        self.envelopes = []
        self.fail_on = fail_on

    def publish(self, envelope) -> None:
        if self.fail_on and envelope.type == self.fail_on:
            raise ConnectionError("broker went away")
        self.envelopes.append(envelope)


@pytest.fixture
def order(client, merchant, customer, factory, order_body):
    factory.product(customer)
    return client.post("/v1/orders", json=order_body, headers=merchant).json()


def test_publishes_pending_rows_in_order_with_the_contract_envelope(order, db):
    publisher = RecordingPublisher()
    assert outbox_publisher.publish_pending(publisher) == 2
    assert [e.type for e in publisher.envelopes] == ["order.created", "order.confirmed"]

    rows = {str(row.id): row for row in db.scalars(select(OutboxEvent))}
    assert all(row.published_at is not None for row in rows.values())

    envelope = publisher.envelopes[1]
    assert str(envelope.id) in rows
    assert envelope.source == "core-api"
    assert envelope.data["order_id"] == order["id"]

    import json

    wire = json.loads(envelope.to_json())
    assert {"id", "type", "version", "occurred_at", "source", "correlation_id", "data"} <= set(wire)
    assert wire["version"] == 2
    assert wire["type"] == "order.confirmed"
    assert wire["occurred_at"].endswith("Z")
    # keys still read by services on parcelry-common 1.x
    assert wire["event"] == "order.confirmed"
    assert wire["payload"] == wire["data"]
    assert isinstance(wire["timestamp"], float)

    assert outbox_publisher.publish_pending(publisher) == 0
    assert len(publisher.envelopes) == 2


def test_request_id_becomes_the_correlation_id(client, merchant, customer, factory, db, order_body):
    factory.product(customer)
    request_id = "0b6b3c1e-8f0a-4a57-9a50-0d3c6f1d2e4f"
    client.post("/v1/orders", json=order_body, headers={**merchant, "X-Request-ID": request_id})
    assert {row.correlation_id for row in db.scalars(select(OutboxEvent))} == {request_id}
    client.post("/v1/orders", json=order_body, headers={**merchant, "X-Request-ID": "not-a-uuid"})
    assert {row.correlation_id for row in db.scalars(select(OutboxEvent))} == {request_id, None}


def test_failed_publish_keeps_the_row_and_preserves_order(order, db):
    failing = RecordingPublisher(fail_on="order.created")
    with pytest.raises(outbox_publisher.PublishError):
        outbox_publisher.publish_pending(failing)
    assert failing.envelopes == []
    rows = list(db.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at)))
    assert [row.published_at for row in rows] == [None, None]
    assert rows[0].attempts == 1 and "broker went away" in rows[0].last_error

    working = RecordingPublisher()
    assert outbox_publisher.publish_pending(working) == 2
    assert [e.type for e in working.envelopes] == ["order.created", "order.confirmed"]


def test_event_id_is_stable_across_retries(order, db):
    first = RecordingPublisher(fail_on="order.confirmed")
    with pytest.raises(outbox_publisher.PublishError):
        outbox_publisher.publish_pending(first)
    second = RecordingPublisher()
    outbox_publisher.publish_pending(second)
    confirmed = db.scalar(select(OutboxEvent).where(OutboxEvent.event_type == "order.confirmed"))
    assert [str(e.id) for e in second.envelopes] == [str(confirmed.id)]


def test_cleanup_deletes_only_old_published_rows(order, db):
    created, confirmed = db.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at)).all()
    created.published_at = utcnow() - timedelta(days=8)
    confirmed.created_at = utcnow() - timedelta(days=30)  # old but never published
    db.commit()
    assert cleanup.purge_outbox() == 1
    assert [row.event_type for row in db.scalars(select(OutboxEvent))] == ["order.confirmed"]
