import uuid

import pytest
from fastapi.testclient import TestClient

from orderhub.app import app
from orderhub.db import SessionLocal
from orderhub.models import Customer, Product, User
from orderhub.security import hash_password

client = TestClient(app)


@pytest.fixture
def customer_headers():
    suffix = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        customer = Customer(name=f"Acme {suffix}", slug=f"acme-{suffix}", contact_email="ops@acme.example")
        db.add(customer)
        db.flush()
        db.add(
            User(
                email=f"buyer-{suffix}@acme.example",
                password_hash=hash_password("secret-password"),
                role="customer_admin",
                customer_id=customer.id,
            )
        )
        db.add(Product(customer_id=customer.id, sku="TENT-2P", name="Tent", unit_price_cents=12900))
        db.commit()
    response = client.post(
        "/api/auth/login", json={"email": f"buyer-{suffix}@acme.example", "password": "secret-password"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_login_rejects_bad_password():
    response = client.post("/api/auth/login", json={"email": "nobody@acme.example", "password": "x"})
    assert response.status_code == 401


def test_create_and_get_order(customer_headers):
    body = {
        "lines": [{"sku": "TENT-2P", "quantity": 2}],
        "ship_to": {"name": "Jamie Rivera", "line1": "Keizersgracht 12", "city": "Amsterdam", "country": "NL"},
    }
    created = client.post("/api/orders", json=body, headers=customer_headers)
    assert created.status_code == 201
    order = created.json()
    assert order["status"] == "on_hold"
    assert order["total_cents"] == 25800
    fetched = client.get(f"/api/orders/{order['id']}", headers=customer_headers)
    assert fetched.json()["order_number"] == order["order_number"]


def test_unknown_sku_is_rejected(customer_headers):
    body = {"lines": [{"sku": "NOPE", "quantity": 1}], "ship_to": {"name": "x"}}
    assert client.post("/api/orders", json=body, headers=customer_headers).status_code == 422
