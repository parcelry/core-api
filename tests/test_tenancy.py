import pytest


@pytest.fixture
def other(factory):
    customer = factory.customer("Borealis Bikes")
    return customer, factory.headers("merchant_admin", customer)


def _order(client, headers, body):
    response = client.post("/v1/orders", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_merchants_only_see_their_own_orders(client, factory, customer, merchant, other, staff, order_body):
    other_customer, other_headers = other
    factory.product(customer)
    factory.product(other_customer)
    mine = _order(client, merchant, order_body)
    theirs = _order(client, other_headers, order_body)

    listed = client.get("/v1/orders", headers=merchant).json()
    assert [o["id"] for o in listed["items"]] == [mine["id"]]
    assert listed["total"] == 1

    for path in ("", "/events"):
        assert client.get(f"/v1/orders/{theirs['id']}{path}", headers=merchant).status_code == 404
    assert client.post(f"/v1/orders/{theirs['id']}/cancel", json={}, headers=merchant).status_code == 404

    everything = client.get("/v1/orders", headers=staff).json()
    assert everything["total"] == 2
    filtered = client.get(f"/v1/orders?customer_id={other_customer.id}", headers=staff).json()
    assert [o["id"] for o in filtered["items"]] == [theirs["id"]]


def test_merchant_cannot_ask_for_another_customer(client, merchant, other):
    other_customer, _ = other
    response = client.get(f"/v1/orders?customer_id={other_customer.id}", headers=merchant)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_merchant_cannot_create_order_for_another_customer(client, factory, merchant, other, order_body):
    other_customer, _ = other
    factory.product(other_customer)
    response = client.post("/v1/orders", json={**order_body, "customer_id": str(other_customer.id)}, headers=merchant)
    assert response.status_code == 403


def test_products_are_tenant_scoped(client, factory, customer, merchant, other):
    other_customer, other_headers = other
    factory.product(customer, "TENT-2P")
    foreign = factory.product(other_customer, "BIKE-01")

    items = client.get("/v1/products", headers=merchant).json()["items"]
    assert [p["sku"] for p in items] == ["TENT-2P"]
    assert client.get(f"/v1/products/{foreign.id}", headers=merchant).status_code == 404
    assert client.patch(f"/v1/products/{foreign.id}", json={"name": "x"}, headers=merchant).status_code == 404
    assert client.get(f"/v1/products/{foreign.id}", headers=other_headers).status_code == 200


def test_customer_endpoints_are_staff_only(client, merchant, staff, customer):
    assert client.get("/v1/customers", headers=merchant).status_code == 403
    payload = {"name": "New Co", "contact_email": "hello@newco.example"}
    assert client.post("/v1/customers", json=payload, headers=merchant).status_code == 403
    assert client.patch(f"/v1/customers/{customer.id}", json={"name": "x"}, headers=merchant).status_code == 403
    assert client.get("/v1/customers", headers=staff).status_code == 200


def test_merchant_user_cannot_manage_users_keys_or_products(client, factory, customer):
    headers = factory.headers("merchant_user", customer)
    assert client.get("/v1/users", headers=headers).status_code == 403
    assert client.post("/v1/api-keys", json={"name": "x"}, headers=headers).status_code == 403
    product = {"sku": "NEW-1", "name": "New", "unit_price_cents": 100}
    assert client.post("/v1/products", json=product, headers=headers).status_code == 403
    assert client.get("/v1/products", headers=headers).status_code == 200


def test_reports_are_scoped(client, factory, customer, merchant, other, staff, order_body):
    other_customer, other_headers = other
    factory.product(customer)
    factory.product(other_customer)
    _order(client, merchant, order_body)
    _order(client, other_headers, order_body)
    _order(client, other_headers, order_body)

    mine = client.get("/v1/reports/summary", headers=merchant).json()
    assert mine["total_orders"] == 1
    assert mine["by_status"]["confirmed"] == 1
    assert len(mine["orders_per_day"]) == 14
    assert mine["orders_per_day"][-1]["count"] == 1

    assert client.get("/v1/reports/summary", headers=staff).json()["total_orders"] == 3
    scoped = client.get(f"/v1/reports/summary?customer_id={other_customer.id}", headers=staff).json()
    assert scoped["total_orders"] == 2
    assert client.get(f"/v1/reports/summary?customer_id={other_customer.id}", headers=merchant).status_code == 403
