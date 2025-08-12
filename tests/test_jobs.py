import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from orderhub.jobs import retry_reservations
from orderhub.jobs.scheduler import Scheduler
from orderhub.models import Order, OutboxEvent, utcnow


def _age(db, order_id, **delta):
    order = db.get(Order, order_id)
    order.created_at = utcnow() - timedelta(**delta)
    db.commit()


@pytest.fixture
def place(client, merchant, customer, factory, order_body):
    factory.product(customer)

    def _place():
        return client.post("/v1/orders", json=order_body, headers=merchant).json()

    return _place


def test_pending_order_is_confirmed_once_inventory_is_back(place, inventory, db, client, merchant):
    inventory.mode = "down"
    order = place()
    assert order["status"] == "pending"
    _age(db, order["id"], minutes=2)

    assert retry_reservations.run()["unavailable"] == 1
    assert db.get(Order, order["id"]).status == "pending"
    db.rollback()

    inventory.mode = "ok"
    stats = retry_reservations.run()
    assert stats["confirmed"] == 1
    current = client.get(f"/v1/orders/{order['id']}", headers=merchant).json()
    assert current["status"] == "confirmed"
    assert current["warehouse_code"] == "AMS1"
    types = [row.event_type for row in db.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))]
    assert types == ["order.created", "order.confirmed"]


def test_on_hold_order_is_confirmed_when_stock_arrives(place, inventory, db, client, merchant):
    inventory.mode = "insufficient"
    order = place()
    _age(db, order["id"], minutes=5)
    retry_reservations.run()
    retry_reservations.run()
    timeline = client.get(f"/v1/orders/{order['id']}/events", headers=merchant).json()["items"]
    assert [e["type"] for e in timeline] == ["order.created", "order.on_hold"]

    inventory.mode = "ok"
    retry_reservations.run()
    assert client.get(f"/v1/orders/{order['id']}", headers=merchant).json()["status"] == "confirmed"


def test_fresh_orders_are_left_to_the_request_that_created_them(place, inventory):
    inventory.mode = "down"
    place()
    calls = len(inventory.reserve_calls)
    assert retry_reservations.run()["checked"] == 0
    assert len(inventory.reserve_calls) == calls


def test_on_hold_order_is_cancelled_after_max_hours(place, inventory, db):
    inventory.mode = "insufficient"
    stale = place()
    recent = place()
    _age(db, stale["id"], hours=73)
    _age(db, recent["id"], hours=71)

    stats = retry_reservations.run()
    assert stats["expired"] == 1
    db.expire_all()
    assert db.get(Order, stale["id"]).status == "cancelled"
    assert db.get(Order, stale["id"]).cancel_reason == "on_hold_timeout"
    assert db.get(Order, recent["id"]).status == "on_hold"
    [event] = db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == "order.cancelled"))
    assert event.payload["order_id"] == stale["id"]
    assert event.payload["reason"] == "on_hold_timeout"
    assert event.payload["reservation_id"] is None


def test_cancelled_during_reservation_releases_the_stock(place, inventory, db):
    inventory.mode = "down"
    order = place()
    _age(db, order["id"], minutes=2)
    inventory.mode = "ok"

    original = inventory.reserve

    def reserve_and_cancel(**kwargs):
        result = original(**kwargs)
        row = db.get(Order, order["id"])
        row.status = "cancelled"
        db.commit()
        return result

    inventory.reserve = reserve_and_cancel
    retry_reservations.run()
    db.expire_all()
    assert db.get(Order, order["id"]).status == "cancelled"
    assert inventory.released == [inventory.reservations[order["id"]]["reservation_id"]]


def test_scheduler_survives_failing_jobs():
    stop = threading.Event()
    scheduler = Scheduler(stop)
    calls = []

    def bad():
        calls.append("bad")
        raise RuntimeError("nope")

    scheduler.every(3600, "bad", bad)
    scheduler.every(3600, "good", lambda: calls.append("good"))
    scheduler.every(3600, "later", lambda: calls.append("later"), delay=3600)
    scheduler.run_pending()
    scheduler.run_pending()
    assert calls == ["bad", "good"]
