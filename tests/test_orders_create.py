from sqlalchemy import select

from orderhub.models import Order, OutboxEvent

from .conftest import SHIP_TO


def _outbox(db, order_id):
    rows = db.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))
    return [row for row in rows if row.payload.get("order_id") == order_id]


def _timeline(client, headers, order_id):
    return [e["type"] for e in client.get(f"/v1/orders/{order_id}/events", headers=headers).json()["items"]]


def test_order_is_confirmed_when_stock_is_reserved(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer, "TENT-2P", name="Two person tent", unit_price_cents=12900)
    response = client.post("/v1/orders", json=order_body, headers=merchant)
    assert response.status_code == 201, response.text
    order = response.json()

    assert order["status"] == "confirmed"
    assert order["order_number"] == "PO-001000"
    assert order["customer_id"] == order["merchant_id"] == str(customer.id)
    assert order["lines"] == [
        {"sku": "TENT-2P", "name": "Two person tent", "quantity": 2, "unit_price_cents": 12900, "line_total_cents": 25800}
    ]
    assert order["subtotal_cents"] == order["total_cents"] == 25800
    assert order["currency"] == "EUR"
    assert order["ship_to"] == SHIP_TO
    assert order["service_level"] == "standard"
    assert order["warehouse_code"] == "AMS1"
    assert order["reservation_id"] == inventory.reservations[order["id"]]["reservation_id"]
    assert order["carrier"] is None and order["tracking_number"] is None
    assert order["external_ref"] == "WEB-1001"

    [call] = inventory.reserve_calls
    assert call == {
        "order_id": order["id"],
        "customer_id": str(customer.id),
        "lines": [{"sku": "TENT-2P", "quantity": 2}],
    }

    created, confirmed = _outbox(db, order["id"])
    assert created.event_type == "order.created"
    assert set(created.payload) == {
        "order_id", "order_number", "customer_id", "status", "lines", "total_cents", "currency", "ship_to",
        "service_level", "created_at",
    }
    assert created.payload["lines"] == [{"sku": "TENT-2P", "quantity": 2, "unit_price_cents": 12900}]
    assert confirmed.event_type == "order.confirmed"
    assert confirmed.payload == {
        "order_id": order["id"],
        "order_number": "PO-001000",
        "customer_id": str(customer.id),
        "reservation_id": order["reservation_id"],
        "warehouse_code": "AMS1",
        "lines": [{"sku": "TENT-2P", "quantity": 2, "unit_price_cents": 12900}],
        "total_cents": 25800,
        "currency": "EUR",
        "ship_to": SHIP_TO,
        "service_level": "standard",
    }
    assert _timeline(client, merchant, order["id"]) == ["order.created", "order.confirmed"]


def test_order_numbers_are_sequential(client, merchant, customer, factory, order_body):
    factory.product(customer)
    numbers = [client.post("/v1/orders", json=order_body, headers=merchant).json()["order_number"] for _ in range(3)]
    assert numbers == ["PO-001000", "PO-001001", "PO-001002"]


def test_order_goes_on_hold_when_stock_is_short(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    inventory.mode = "insufficient"
    order = client.post("/v1/orders", json=order_body, headers=merchant).json()
    assert order["status"] == "on_hold"
    assert order["reservation_id"] is None
    assert [row.event_type for row in _outbox(db, order["id"])] == ["order.created"]
    assert _timeline(client, merchant, order["id"]) == ["order.created", "order.on_hold"]


def test_order_stays_pending_when_inventory_is_down(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer)
    inventory.mode = "down"
    response = client.post("/v1/orders", json=order_body, headers=merchant)
    assert response.status_code == 201
    order = response.json()
    assert order["status"] == "pending"
    assert [row.event_type for row in _outbox(db, order["id"])] == ["order.created"]
    assert db.get(Order, order["id"]).reservation_attempts == 1


def test_unknown_and_inactive_skus_are_rejected(client, merchant, customer, factory, inventory, db, order_body):
    factory.product(customer, "TENT-2P")
    factory.product(customer, "OLD-1", active=False)
    for sku in ("NOPE-1", "OLD-1"):
        body = {**order_body, "lines": [{"sku": "TENT-2P", "quantity": 1}, {"sku": sku, "quantity": 1}]}
        response = client.post("/v1/orders", json=body, headers=merchant)
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "unknown_sku"
        assert error["details"] == [{"sku": sku}]
    assert inventory.reserve_calls == []
    assert db.scalars(select(Order)).all() == []


def test_sku_of_another_customer_is_unknown(client, merchant, factory, order_body):
    factory.product(factory.customer("Borealis Bikes"), "TENT-2P")
    response = client.post("/v1/orders", json=order_body, headers=merchant)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_sku"


def test_prices_are_snapshotted(client, merchant, customer, factory, order_body):
    product = factory.product(customer, "TENT-2P", unit_price_cents=10000)
    order = client.post("/v1/orders", json=order_body, headers=merchant).json()
    client.patch(f"/v1/products/{product.id}", json={"unit_price_cents": 99999, "name": "Renamed"}, headers=merchant)
    again = client.get(f"/v1/orders/{order['id']}", headers=merchant).json()
    assert again["lines"][0]["unit_price_cents"] == 10000
    assert again["lines"][0]["name"] == "Product TENT-2P"
    assert again["total_cents"] == 20000


def test_repeated_skus_are_merged(client, merchant, customer, factory, inventory, order_body):
    factory.product(customer, "TENT-2P")
    factory.product(customer, "MAT-1", unit_price_cents=3000)
    lines = [{"sku": "TENT-2P", "quantity": 1}, {"sku": "MAT-1", "quantity": 2}, {"sku": "TENT-2P", "quantity": 3}]
    order = client.post("/v1/orders", json={**order_body, "lines": lines}, headers=merchant).json()
    assert [(line["sku"], line["quantity"]) for line in order["lines"]] == [("TENT-2P", 4), ("MAT-1", 2)]
    assert inventory.reserve_calls[0]["lines"] == [{"sku": "TENT-2P", "quantity": 4}, {"sku": "MAT-1", "quantity": 2}]


def test_staff_creates_order_for_a_customer(client, staff, customer, factory, order_body):
    factory.product(customer)
    assert client.post("/v1/orders", json=order_body, headers=staff).status_code == 422
    response = client.post("/v1/orders", json={**order_body, "customer_id": str(customer.id)}, headers=staff)
    assert response.status_code == 201
    assert response.json()["customer_id"] == str(customer.id)


def test_service_level_defaults_to_customer_preference(client, factory, order_body):
    customer = factory.customer("Express Co", default_service_level="express")
    headers = factory.headers("merchant_admin", customer)
    factory.product(customer)
    assert client.post("/v1/orders", json=order_body, headers=headers).json()["service_level"] == "express"
    explicit = client.post("/v1/orders", json={**order_body, "service_level": "standard"}, headers=headers)
    assert explicit.json()["service_level"] == "standard"


def test_invalid_bodies(client, merchant, customer, factory, order_body):
    factory.product(customer)
    for patch in ({"lines": []}, {"lines": [{"sku": "TENT-2P", "quantity": 0}]}, {"service_level": "overnight"}):
        response = client.post("/v1/orders", json={**order_body, **patch}, headers=merchant)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
    body = dict(order_body)
    body["ship_to"] = {"name": "No Address"}
    assert client.post("/v1/orders", json=body, headers=merchant).status_code == 422


def test_list_filters_and_search(client, merchant, customer, factory, inventory, order_body):
    factory.product(customer)
    first = client.post("/v1/orders", json={**order_body, "external_ref": "WEB-1"}, headers=merchant).json()
    inventory.mode = "insufficient"
    second = client.post("/v1/orders", json={**order_body, "external_ref": "ERP-77"}, headers=merchant).json()

    listed = client.get("/v1/orders", headers=merchant).json()
    assert listed["total"] == 2
    assert [o["id"] for o in listed["items"]] == [second["id"], first["id"]]

    assert [o["id"] for o in client.get("/v1/orders?status=on_hold", headers=merchant).json()["items"]] == [second["id"]]
    assert client.get("/v1/orders?status=confirmed,on_hold", headers=merchant).json()["total"] == 2
    assert [o["id"] for o in client.get("/v1/orders?q=erp-7", headers=merchant).json()["items"]] == [second["id"]]
    assert [o["id"] for o in client.get("/v1/orders?q=PO-001000", headers=merchant).json()["items"]] == [first["id"]]
    assert client.get("/v1/orders?status=bogus", headers=merchant).status_code == 422
    page = client.get("/v1/orders?limit=1&offset=1", headers=merchant).json()
    assert page["total"] == 2 and [o["id"] for o in page["items"]] == [first["id"]]


def test_expand_shipments(client, merchant, customer, factory, shipping, order_body):
    factory.product(customer)
    order = client.post("/v1/orders", json=order_body, headers=merchant).json()
    assert "shipments" not in client.get(f"/v1/orders/{order['id']}", headers=merchant).json()

    shipping.shipments.append({"id": "shp-1", "orderId": order["id"], "status": "label_created"})
    expanded = client.get(f"/v1/orders/{order['id']}?expand=shipments", headers=merchant).json()
    assert expanded["shipments"] == [{"id": "shp-1", "orderId": order["id"], "status": "label_created"}]
    assert "shipments_error" not in expanded

    shipping.down = True
    degraded = client.get(f"/v1/orders/{order['id']}?expand=shipments", headers=merchant)
    assert degraded.status_code == 200
    assert degraded.json()["shipments"] == []
    assert degraded.json()["shipments_error"]


def test_unversioned_order_routes_still_work(client, merchant, customer, factory, order_body):
    factory.product(customer)
    created = client.post("/api/orders", json=order_body, headers=merchant)
    assert created.status_code == 201
    assert created.json()["status"] == "confirmed"
    listed = client.get("/api/orders", headers=merchant).json()
    assert listed["total"] == 1
    assert listed["items"][0]["merchant_id"] == str(customer.id)


def test_api_key_can_place_orders(client, merchant, customer, factory, order_body):
    factory.product(customer)
    key = client.post("/v1/api-keys", json={"name": "erp"}, headers=merchant).json()["key"]
    response = client.post("/v1/orders", json=order_body, headers={"X-Api-Key": key})
    assert response.status_code == 201
    assert response.json()["customer_id"] == str(customer.id)
