import itertools
import uuid

import pytest
from sqlalchemy import func, select

from orderhub.events.consumer import handle_event
from orderhub.models import Order, OrderEvent, ProcessedEvent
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


def test_events_do_not_resurrect_a_cancelled_order(client, merchant, order):
    assert client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant).status_code == 200
    for event_type, payload in (
        ("shipment.created", _created(order)),
        ("shipment.shipped", _shipped(order)),
        ("shipment.delivered", _delivered(order)),
    ):
        _emit(event_type, payload)
    current = _get(client, merchant, order)
    assert current["status"] == "cancelled"
    assert current["tracking_number"] is None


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


def test_voided_and_exception_only_touch_the_timeline(client, merchant, order):
    _emit("shipment.created", _created(order))
    _emit("shipment.exception", _shipment(order, code="address_invalid", message="Address not found"))
    assert _get(client, merchant, order)["status"] == "fulfilling"
    _emit("shipment.voided", {"shipment_id": "x", "order_id": order["id"], "reason": "wrong_service"})
    current = _get(client, merchant, order)
    assert current["status"] == "fulfilling"
    assert current["tracking_number"] is None and current["carrier"] is None
    assert [e["type"] for e in _timeline(client, merchant, order)][-2:] == ["shipment.exception", "shipment.voided"]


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
