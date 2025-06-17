from .conftest import SHIP_TO


def _body(**extra):
    return {
        "lines": [{"sku": "TENT-2P", "quantity": 2}, {"sku": "MAT-1", "quantity": 1}],
        "ship_to": dict(SHIP_TO),
        **extra,
    }


def _products(factory, customer):
    factory.product(customer, "TENT-2P", unit_price_cents=12900, weight_grams=2400)
    factory.product(customer, "MAT-1", unit_price_cents=3000, weight_grams=600)


def test_quote(client, merchant, customer, factory, inventory, shipping):
    _products(factory, customer)
    inventory.stock = {"TENT-2P": 5}
    response = client.post("/v1/orders/quote", json=_body(service_level="express"), headers=merchant)
    assert response.status_code == 200
    assert response.json() == {
        "subtotal_cents": 28800,
        "shipping_cents": 695,
        "total_cents": 29495,
        "currency": "EUR",
        "availability": [
            {"sku": "TENT-2P", "requested": 2, "available": 5},
            {"sku": "MAT-1", "requested": 1, "available": 0},
        ],
        "carrier": "northwind",
        "service": "ground",
    }
    [call] = shipping.quote_calls
    assert call["customer_id"] == str(customer.id)
    assert call["service_level"] == "express"
    assert call["weight_grams"] == 5400
    assert call["ship_to"]["country"] == "NL"
    assert inventory.reserve_calls == []


def test_quote_degrades_when_shipping_is_down(client, merchant, customer, factory, inventory, shipping):
    _products(factory, customer)
    inventory.stock = {"TENT-2P": 5, "MAT-1": 9}
    shipping.down = True
    response = client.post("/v1/orders/quote", json=_body(), headers=merchant)
    assert response.status_code == 200
    body = response.json()
    assert body["shipping_cents"] is None
    assert body["carrier"] is None and body["service"] is None
    assert body["subtotal_cents"] == body["total_cents"] == 28800
    assert [a["available"] for a in body["availability"]] == [5, 9]


def test_quote_survives_inventory_outage(client, merchant, customer, factory, inventory):
    _products(factory, customer)
    inventory.mode = "down"
    body = client.post("/v1/orders/quote", json=_body(), headers=merchant).json()
    assert body["shipping_cents"] == 695
    assert body["availability"] == [
        {"sku": "TENT-2P", "requested": 2, "available": None},
        {"sku": "MAT-1", "requested": 1, "available": None},
    ]


def test_quote_rejects_unknown_sku(client, merchant, customer, factory):
    factory.product(customer, "TENT-2P")
    response = client.post("/v1/orders/quote", json=_body(), headers=merchant)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_sku"


def test_staff_quote_needs_customer(client, staff, customer, factory):
    _products(factory, customer)
    assert client.post("/v1/orders/quote", json=_body(), headers=staff).status_code == 422
    ok = client.post("/v1/orders/quote", json=_body(customer_id=str(customer.id)), headers=staff)
    assert ok.status_code == 200
