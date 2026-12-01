import itertools
import uuid

import pytest
from sqlalchemy import func, select

from orderhub.events.consumer import handle_event
from orderhub.models import Order, OrderEvent, OutboxEvent, ProcessedEvent
from orderhub.models.orders import ORDER_STATUSES
from orderhub.services import state


def test_can_advance_only_moves_forward():
    forward = ["pending", "confirmed", "fulfilling", "shipped", "delivered"]
    for earlier, later in itertools.combinations(forward, 2):
        assert state.can_advance(earlier, later)
        assert not state.can_advance(later, earlier)
    for status in ORDER_STATUSES:
        assert not state.can_advance(status, status)
        assert not state.can_advance("cancelled", status)
        assert not state.can_advance(status, "cancelled")
    assert state.can_advance("on_hold", "confirmed")
    assert not state.can_advance("pending", "on_hold")


@pytest.fixture
def order(client, merchant, customer, factory, order_body):
    factory.product(customer)
    response = client.post("/v1/orders", json=order_body, headers=merchant)
    assert response.json()["status"] == "confirmed"
    return response.json()


def _shipment(order, **extra):
    return {"shipment_id": "5d0f7a9e-58a5-4b0f-9d4e-3f6f0c7b2a11", "order_id": order["id"], "customer_id": order["customer_id"], **extra}


def _created(order):
    return _shipment(
        order, reservation_id=order["reservation_id"], warehouse_code="AMS1", carrier="northwind", service="ground",
        tracking_number="NW123456789", cost_cents=695, currency="EUR",
    )


def _shipped(order):
    return _shipment(
        order, carrier="northwind", service="ground", tracking_number="NW123456789",
        tracking_url="https://track.northwind.example/NW123456789", shipped_at="2026-11-20T09:15:00Z",
    )


def _delivered(order):
    return _shipment(order, tracking_number="NW123456789", delivered_at="2026-11-22T13:02:00Z")


def _emit(event_type, data):
    assert handle_event(str(uuid.uuid4()), event_type, data) is True


def _get(client, headers, order):
    return client.get(f"/v1/orders/{order['id']}", headers=headers).json()


def _timeline(client, headers, order):
    return client.get(f"/v1/orders/{order['id']}/events", headers=headers).json()["items"]


def test_happy_path(client, merchant, order):
    _emit("shipment.created", _created(order))
    current = _get(client, merchant, order)
    assert (current["status"], current["carrier"], current["tracking_number"]) == (
        "fulfilling", "northwind", "NW123456789",
    )
    _emit("shipment.shipped", _shipped(order))
    assert _get(client, merchant, order)["status"] == "shipped"
    _emit("shipment.delivered", _delivered(order))
    assert _get(client, merchant, order)["status"] == "delivered"

    timeline = _timeline(client, merchant, order)
    assert [e["type"] for e in timeline] == [
        "order.created", "order.confirmed", "shipment.created", "shipment.shipped", "shipment.delivered",
    ]
    assert all(set(e) == {"id", "type", "message", "created_at", "data"} for e in timeline)
    assert timeline[3]["data"]["tracking_url"] == "https://track.northwind.example/NW123456789"


def test_shipped_before_created(client, merchant, order):
    _emit("shipment.shipped", _shipped(order))
    current = _get(client, merchant, order)
    assert current["status"] == "shipped"
    assert current["tracking_number"] == "NW123456789"

    _emit("shipment.created", _created(order))
    current = _get(client, merchant, order)
    assert current["status"] == "shipped"
    assert current["carrier"] == "northwind"
    late = _timeline(client, merchant, order)[-1]
    assert late["type"] == "shipment.created"
    assert late["data"]["status_unchanged"] is True


def test_delivered_before_shipped(client, merchant, order):
    _emit("shipment.created", _created(order))
    _emit("shipment.delivered", _delivered(order))
    assert _get(client, merchant, order)["status"] == "delivered"
    _emit("shipment.shipped", _shipped(order))
    assert _get(client, merchant, order)["status"] == "delivered"
    assert [e["type"] for e in _timeline(client, merchant, order)][-2:] == ["shipment.delivered", "shipment.shipped"]


@pytest.mark.parametrize(
    "sequence",
    list(itertools.permutations(["shipment.created", "shipment.shipped", "shipment.delivered"])),
)
def test_any_arrival_order_ends_delivered_and_never_regresses(client, merchant, order, sequence):
    payloads = {"shipment.created": _created, "shipment.shipped": _shipped, "shipment.delivered": _delivered}
    rank = {"confirmed": 1, "fulfilling": 2, "shipped": 3, "delivered": 4}
    seen = [rank["confirmed"]]
    for event_type in sequence:
        _emit(event_type, payloads[event_type](order))
        seen.append(rank[_get(client, merchant, order)["status"]])
    assert seen == sorted(seen)
    final = _get(client, merchant, order)
    assert final["status"] == "delivered"
    assert final["tracking_number"] == "NW123456789"


def test_shipment_created_does_not_resurrect_a_cancelled_order(client, merchant, order):
    assert client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant).status_code == 200
    _emit("shipment.created", _created(order))
    current = _get(client, merchant, order)
    assert current["status"] == "cancelled"
    assert current["tracking_number"] is None
    late = _timeline(client, merchant, order)[-1]
    assert late["type"] == "shipment.created"
    assert late["data"]["status_unchanged"] is True


def test_duplicate_event_is_processed_once(client, merchant, order, db):
    event_id = str(uuid.uuid4())
    assert handle_event(event_id, "shipment.created", _created(order)) is True
    assert handle_event(event_id, "shipment.created", _created(order)) is False
    count = db.scalar(
        select(func.count()).select_from(OrderEvent).where(OrderEvent.type == "shipment.created")
    )
    assert count == 1
    assert db.get(ProcessedEvent, event_id).event_type == "shipment.created"


def test_failed_handler_leaves_no_trace(order, db, monkeypatch):
    from orderhub.events import handlers

    def boom(session, data):
        handlers.on_shipment_created(session, data)
        raise RuntimeError("boom")

    monkeypatch.setitem(handlers.HANDLERS, "shipment.created", boom)
    event_id = str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        handle_event(event_id, "shipment.created", _created(order))
    assert db.get(ProcessedEvent, event_id) is None
    assert db.get(Order, order["id"]).status == "confirmed"


def test_unknown_order_and_unknown_type_are_acknowledged(db):
    data = {"shipment_id": str(uuid.uuid4()), "order_id": str(uuid.uuid4())}
    assert handle_event(str(uuid.uuid4()), "shipment.shipped", data) is True
    assert handle_event(str(uuid.uuid4()), "stock.low", {"sku": "X"}) is True
    assert handle_event(str(uuid.uuid4()), "shipment.shipped", {"order_id": "not-a-uuid"}) is True


def test_exception_only_touches_the_timeline(client, merchant, order):
    _emit("shipment.created", _created(order))
    _emit("shipment.exception", _shipment(order, code="address_invalid", message="Address not found"))
    current = _get(client, merchant, order)
    assert (current["status"], current["tracking_number"]) == ("fulfilling", "NW123456789")
    assert _timeline(client, merchant, order)[-1]["type"] == "shipment.exception"


def test_reservation_expired_puts_confirmed_order_back_on_hold(client, merchant, order):
    _emit("reservation.expired", {"reservation_id": order["reservation_id"], "order_id": order["id"]})
    current = _get(client, merchant, order)
    assert current["status"] == "on_hold"
    assert current["reservation_id"] is None and current["warehouse_code"] is None


def test_reservation_expired_is_ignored_once_fulfilment_started(client, merchant, order):
    _emit("shipment.created", _created(order))
    _emit("reservation.expired", {"reservation_id": order["reservation_id"], "order_id": order["id"]})
    current = _get(client, merchant, order)
    assert current["status"] == "fulfilling"
    assert current["reservation_id"] == order["reservation_id"]


def test_reservation_expired_for_a_stale_reservation_is_ignored(client, merchant, order):
    _emit("reservation.expired", {"reservation_id": str(uuid.uuid4()), "order_id": order["id"]})
    assert _get(client, merchant, order)["status"] == "confirmed"


VOIDED_TYPES = ["shipment.voided", "order.cancelled"]


def _voided(order, reason="wrong_service"):
    return {"shipment_id": _shipment(order)["shipment_id"], "order_id": order["id"], "reason": reason}


def _cancel(client, headers, order, reason="customer changed mind"):
    response = client.post(f"/v1/orders/{order['id']}/cancel", json={"reason": reason}, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def _cancel_events(db):
    return list(db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == "order.cancelled")))


def _types(client, headers, order):
    return [e["type"] for e in _timeline(client, headers, order)]


def test_shipped_after_cancel_reinstates_the_order(client, merchant, order, db):
    _emit("shipment.created", _created(order))
    _cancel(client, merchant, order)

    _emit("shipment.shipped", _shipped(order))

    current = _get(client, merchant, order)
    assert (current["status"], current["carrier"], current["tracking_number"]) == (
        "shipped", "northwind", "NW123456789",
    )
    assert db.get(Order, order["id"]).cancel_reason is None
    timeline = _timeline(client, merchant, order)
    assert [e["type"] for e in timeline][-3:] == ["order.cancelled", "order.reinstated", "shipment.shipped"]
    assert "status_unchanged" not in timeline[-1]["data"]
    reinstated = timeline[-2]
    assert "already with the carrier" in reinstated["message"]
    assert reinstated["data"] == {
        "previous_status": "cancelled",
        "status": "shipped",
        "cancel_reason": "customer changed mind",
        "shipment_id": _shipment(order)["shipment_id"],
    }

    _emit("shipment.delivered", _delivered(order))
    assert _get(client, merchant, order)["status"] == "delivered"
    assert _types(client, merchant, order).count("order.reinstated") == 1
    assert len(_cancel_events(db)) == 1


def test_delivered_after_cancel_reinstates_the_order(client, merchant, order):
    _emit("shipment.created", _created(order))
    _cancel(client, merchant, order)

    _emit("shipment.delivered", _delivered(order))

    current = _get(client, merchant, order)
    assert (current["status"], current["carrier"], current["tracking_number"]) == (
        "delivered", "northwind", "NW123456789",
    )
    reinstated, delivered = _timeline(client, merchant, order)[-2:]
    assert (reinstated["type"], delivered["type"]) == ("order.reinstated", "shipment.delivered")
    assert reinstated["data"]["previous_status"] == "cancelled"
    assert reinstated["data"]["status"] == "delivered"

    # the shipped event that was overtaken does not move the order back
    _emit("shipment.shipped", _shipped(order))
    assert _get(client, merchant, order)["status"] == "delivered"
    assert _types(client, merchant, order).count("order.reinstated") == 1


def test_reinstatement_fills_tracking_when_the_label_event_was_never_applied(client, merchant, order):
    _cancel(client, merchant, order)
    _emit("shipment.created", _created(order))
    assert _get(client, merchant, order)["tracking_number"] is None

    _emit("shipment.shipped", _shipped(order))
    current = _get(client, merchant, order)
    assert (current["status"], current["carrier"], current["tracking_number"]) == (
        "shipped", "northwind", "NW123456789",
    )


@pytest.mark.parametrize("event_type, payload", [("shipment.shipped", _shipped), ("shipment.delivered", _delivered)])
def test_redelivered_event_reinstates_once(client, merchant, order, event_type, payload):
    _emit("shipment.created", _created(order))
    _cancel(client, merchant, order)
    _emit(event_type, payload(order))
    status = _get(client, merchant, order)["status"]

    _emit(event_type, payload(order))

    assert _get(client, merchant, order)["status"] == status
    timeline = _timeline(client, merchant, order)
    assert [e["type"] for e in timeline].count("order.reinstated") == 1
    assert timeline[-1]["type"] == event_type
    assert timeline[-1]["data"]["status_unchanged"] is True


def test_reinstated_order_cannot_be_cancelled_again(client, merchant, order):
    _emit("shipment.created", _created(order))
    _cancel(client, merchant, order)
    _emit("shipment.shipped", _shipped(order))

    response = client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_cancellable"


def test_other_events_never_revive_a_cancelled_order(client, merchant, order):
    _cancel(client, merchant, order)
    _emit("shipment.created", _created(order))
    _emit("shipment.exception", _shipment(order, code="address_invalid", message="Address not found"))
    _emit("shipment.voided", _voided(order))
    _emit("reservation.expired", {"reservation_id": order["reservation_id"], "order_id": order["id"]})
    assert _get(client, merchant, order)["status"] == "cancelled"
    assert "order.reinstated" not in _types(client, merchant, order)


def test_void_while_fulfilling_cancels_the_order(client, merchant, customer, order, inventory, db):
    _emit("shipment.created", _created(order))

    _emit("shipment.voided", _voided(order))

    current = _get(client, merchant, order)
    assert current["status"] == "cancelled"
    assert current["carrier"] is None and current["tracking_number"] is None
    assert current["reservation_id"] == order["reservation_id"]
    assert db.get(Order, order["id"]).cancel_reason == "shipment_voided"

    timeline = _timeline(client, merchant, order)
    assert [e["type"] for e in timeline][-2:] == VOIDED_TYPES
    assert timeline[-2]["data"] == {"shipment_id": _shipment(order)["shipment_id"], "reason": "wrong_service"}
    assert timeline[-1]["data"] == {"reason": "shipment_voided", "from": "fulfilling"}

    [event] = _cancel_events(db)
    assert event.payload == {
        "order_id": order["id"],
        "order_number": order["order_number"],
        "customer_id": str(customer.id),
        "reservation_id": order["reservation_id"],
        "reason": "shipment_voided",
    }
    # inventory puts the stock back when it sees shipment.voided
    assert inventory.released == []


def test_void_while_confirmed_cancels_the_order(client, merchant, order, db):
    # shipment.created is still in flight when the void arrives
    _emit("shipment.voided", _voided(order))

    assert _get(client, merchant, order)["status"] == "cancelled"
    assert _timeline(client, merchant, order)[-1]["data"] == {"reason": "shipment_voided", "from": "confirmed"}
    assert len(_cancel_events(db)) == 1

    _emit("shipment.created", _created(order))
    assert _get(client, merchant, order)["status"] == "cancelled"


def test_redelivered_void_does_not_cancel_twice(client, merchant, order, db):
    _emit("shipment.created", _created(order))
    _emit("shipment.voided", _voided(order))
    _emit("shipment.voided", _voided(order))

    assert _get(client, merchant, order)["status"] == "cancelled"
    assert db.get(Order, order["id"]).cancel_reason == "shipment_voided"
    assert _types(client, merchant, order)[-3:] == [*VOIDED_TYPES, "shipment.voided"]
    assert len(_cancel_events(db)) == 1


def test_void_after_user_cancel_is_timeline_only(client, merchant, order, db):
    _emit("shipment.created", _created(order))
    _cancel(client, merchant, order)

    _emit("shipment.voided", _voided(order, reason="order_cancelled"))

    assert _get(client, merchant, order)["status"] == "cancelled"
    assert db.get(Order, order["id"]).cancel_reason == "customer changed mind"
    assert _types(client, merchant, order)[-2:] == ["order.cancelled", "shipment.voided"]
    [event] = _cancel_events(db)
    assert event.payload["reason"] == "customer changed mind"


@pytest.mark.parametrize("last_event, payload, status", [
    ("shipment.shipped", _shipped, "shipped"),
    ("shipment.delivered", _delivered, "delivered"),
])
def test_void_after_pickup_is_timeline_only(client, merchant, order, db, last_event, payload, status):
    _emit("shipment.created", _created(order))
    _emit(last_event, payload(order))

    _emit("shipment.voided", _voided(order))

    current = _get(client, merchant, order)
    assert (current["status"], current["tracking_number"]) == (status, "NW123456789")
    assert _types(client, merchant, order)[-1] == "shipment.voided"
    assert _cancel_events(db) == []


def test_void_while_awaiting_stock_is_timeline_only(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    inventory.mode = "down"
    created = client.post("/v1/orders", json=order_body, headers=merchant).json()
    assert created["status"] == "pending"

    _emit("shipment.voided", _voided(created))

    assert _get(client, merchant, created)["status"] == created["status"]
    assert _cancel_events(db) == []
