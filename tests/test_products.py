from sqlalchemy import select

from orderhub.models import OutboxEvent

PRODUCT = {
    "sku": "STOVE-1",
    "name": "Trail Stove",
    "description": "Single burner gas stove",
    "unit_price_cents": 4500,
    "weight_grams": 380,
    "length_mm": 120,
    "width_mm": 90,
    "height_mm": 80,
}


def _events(db, event_type):
    return list(db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == event_type)))


def test_create_product_emits_product_created(client, merchant, customer, db):
    response = client.post("/v1/products", json=PRODUCT, headers=merchant)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id", "customer_id", "sku", "name", "description", "unit_price_cents", "currency", "weight_grams",
        "length_mm", "width_mm", "height_mm", "active",
    }
    assert body["currency"] == "EUR" and body["active"] is True

    [event] = _events(db, "product.created")
    assert event.payload == {
        "product_id": body["id"],
        "customer_id": str(customer.id),
        "sku": "STOVE-1",
        "name": "Trail Stove",
        "weight_grams": 380,
        "length_mm": 120,
        "width_mm": 90,
        "height_mm": 80,
        "active": True,
    }
    assert event.published_at is None


def test_duplicate_sku_is_rejected_per_customer(client, merchant, factory, db):
    assert client.post("/v1/products", json=PRODUCT, headers=merchant).status_code == 201
    duplicate = client.post("/v1/products", json=PRODUCT, headers=merchant)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "sku_taken"
    assert len(_events(db, "product.created")) == 1

    other = factory.headers("merchant_admin", factory.customer("Borealis Bikes"))
    assert client.post("/v1/products", json=PRODUCT, headers=other).status_code == 201


def test_staff_must_pass_customer_id(client, staff, customer):
    assert client.post("/v1/products", json=PRODUCT, headers=staff).status_code == 422
    response = client.post("/v1/products", json={**PRODUCT, "customer_id": str(customer.id)}, headers=staff)
    assert response.status_code == 201
    assert response.json()["customer_id"] == str(customer.id)


def test_patch_emits_product_updated_only_on_change(client, merchant, db):
    product = client.post("/v1/products", json=PRODUCT, headers=merchant).json()
    unchanged = client.patch(f"/v1/products/{product['id']}", json={"name": "Trail Stove"}, headers=merchant)
    assert unchanged.status_code == 200
    assert _events(db, "product.updated") == []

    patched = client.patch(
        f"/v1/products/{product['id']}", json={"weight_grams": 400, "active": False}, headers=merchant
    )
    assert patched.json()["weight_grams"] == 400
    [event] = _events(db, "product.updated")
    assert event.payload["weight_grams"] == 400
    assert event.payload["active"] is False


def test_list_filters(client, merchant, factory, customer):
    factory.product(customer, "TENT-2P", name="Two person tent")
    factory.product(customer, "TENT-4P", name="Family tent", active=False)
    factory.product(customer, "MAT-1", name="Sleeping mat")
    assert client.get("/v1/products?q=tent", headers=merchant).json()["total"] == 2
    assert client.get("/v1/products?active=true", headers=merchant).json()["total"] == 2
    page = client.get("/v1/products?limit=1&offset=1", headers=merchant).json()
    assert page["total"] == 3 and [p["sku"] for p in page["items"]] == ["TENT-2P"]
