import pytest
from sqlalchemy import select

from orderhub.models import Order, OutboxEvent

from .fakes import ServiceDown


def _create(client, headers, body):
    response = client.post("/v1/orders", json=body, headers=headers)
    assert response.status_code == 201
    return response.json()


def _cancel_events(db):
    return list(db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == "order.cancelled")))


def test_cancel_confirmed_order_releases_reservation(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    order = _create(client, merchant, order_body)
    response = client.post(f"/v1/orders/{order['id']}/cancel", json={"reason": "customer changed mind"}, headers=merchant)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert inventory.released == [order["reservation_id"]]

    [event] = _cancel_events(db)
    assert event.payload == {
        "order_id": order["id"],
        "order_number": order["order_number"],
        "customer_id": str(customer.id),
        "reservation_id": order["reservation_id"],
        "reason": "customer changed mind",
    }
    timeline = client.get(f"/v1/orders/{order['id']}/events", headers=merchant).json()["items"]
    assert timeline[-1]["type"] == "order.cancelled"
    assert timeline[-1]["data"]["reason"] == "customer changed mind"


def test_cancel_without_body_and_without_reservation(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    inventory.mode = "insufficient"
    order = _create(client, merchant, order_body)
    response = client.post(f"/v1/orders/{order['id']}/cancel", headers=merchant)
    assert response.status_code == 200
    assert inventory.released == []
    [event] = _cancel_events(db)
    assert event.payload["reservation_id"] is None
    assert event.payload["reason"] == "cancelled_by_user"


def test_cancel_succeeds_when_release_fails(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    order = _create(client, merchant, order_body)
    inventory.release_error = ServiceDown("inventory unreachable")
    response = client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert len(_cancel_events(db)) == 1


@pytest.mark.parametrize("status", ["pending", "on_hold", "confirmed", "fulfilling"])
def test_cancellable_statuses(client, merchant, customer, factory, db, order_body, status):
    factory.product(customer)
    order = _create(client, merchant, order_body)
    db.get(Order, order["id"]).status = status
    db.commit()
    assert client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant).status_code == 200


@pytest.mark.parametrize("status", ["shipped", "delivered", "cancelled"])
def test_not_cancellable_statuses(client, merchant, customer, factory, inventory, db, order_body, status):
    factory.product(customer)
    order = _create(client, merchant, order_body)
    db.get(Order, order["id"]).status = status
    db.commit()
    response = client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=merchant)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_cancellable"
    assert _cancel_events(db) == []
    assert inventory.released == []
