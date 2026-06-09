import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from orderhub.jobs import cleanup
from orderhub.models import IdempotencyKey, Order, OutboxEvent, utcnow


def test_same_key_returns_the_original_order(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    headers = {**merchant, "Idempotency-Key": "checkout-7f3a"}
    first = client.post("/v1/orders", json=order_body, headers=headers)
    second = client.post("/v1/orders", json={**order_body, "external_ref": "different"}, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["external_ref"] == "WEB-1001"
    assert len(db.scalars(select(Order)).all()) == 1
    assert len(inventory.reserve_calls) == 1
    assert len(db.scalars(select(OutboxEvent)).all()) == 2


def test_different_keys_create_different_orders(client, merchant, customer, factory, order_body):
    factory.product(customer)
    first = client.post("/v1/orders", json=order_body, headers={**merchant, "Idempotency-Key": "a"})
    second = client.post("/v1/orders", json=order_body, headers={**merchant, "Idempotency-Key": "b"})
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]


def test_keys_are_scoped_per_customer(client, merchant, customer, factory, order_body):
    other = factory.customer("Borealis Bikes")
    other_headers = factory.headers("merchant_admin", other)
    factory.product(customer)
    factory.product(other)
    first = client.post("/v1/orders", json=order_body, headers={**merchant, "Idempotency-Key": "same"})
    second = client.post("/v1/orders", json=order_body, headers={**other_headers, "Idempotency-Key": "same"})
    assert first.status_code == second.status_code == 201
    assert second.json()["customer_id"] == str(other.id)


def test_failed_request_does_not_burn_the_key(client, merchant, customer, factory, order_body):
    headers = {**merchant, "Idempotency-Key": "retry-me"}
    assert client.post("/v1/orders", json=order_body, headers=headers).status_code == 422
    factory.product(customer)
    assert client.post("/v1/orders", json=order_body, headers=headers).status_code == 201


def test_expired_keys_are_ignored_and_purged(client, merchant, customer, factory, db, order_body):
    factory.product(customer)
    headers = {**merchant, "Idempotency-Key": "old-key"}
    first = client.post("/v1/orders", json=order_body, headers=headers).json()

    key = db.scalar(select(IdempotencyKey))
    key.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()

    again = client.post("/v1/orders", json=order_body, headers=headers)
    assert again.status_code == 201
    assert again.json()["id"] != first["id"]

    for row in db.scalars(select(IdempotencyKey)):
        row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert cleanup.purge_idempotency_keys() == 1
    assert db.scalars(select(IdempotencyKey)).all() == []


def test_blank_key_is_rejected(client, merchant, customer, factory, order_body):
    factory.product(customer)
    response = client.post("/v1/orders", json=order_body, headers={**merchant, "Idempotency-Key": "  "})
    assert response.status_code == 422


@pytest.mark.skip(reason="flaky on CI runners, see CORE-1187")
def test_concurrent_requests_with_the_same_key(client, merchant, customer, factory, db, order_body):
    factory.product(customer)
    headers = {**merchant, "Idempotency-Key": "double-click"}
    results = []

    def post():
        results.append(client.post("/v1/orders", json=order_body, headers=headers))

    threads = [threading.Thread(target=post) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
    assert len({r.json()["id"] for r in results}) == 1
    assert len(db.scalars(select(Order)).all()) == 1
