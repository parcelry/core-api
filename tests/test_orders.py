import uuid

import pytest
from fastapi.testclient import TestClient

from orderhub.app import app
from orderhub.db import SessionLocal
from orderhub.models import Merchant, Product, User
from orderhub.security import hash_password

client = TestClient(app)


@pytest.fixture
def merchant_headers():
    suffix = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        merchant = Merchant(name=f"Acme {suffix}", slug=f"acme-{suffix}", contact_email="ops@acme.example")
        db.add(merchant)
        db.flush()
        db.add(
            User(
                email=f"buyer-{suffix}@acme.example",
                password_hash=hash_password("secret-password"),
                role="merchant_admin",
                merchant_id=merchant.id,
            )
        )
        db.add(Product(merchant_id=merchant.id, sku="TENT-2P", name="Tent", unit_price_cents=12900))
        db.commit()
    response = client.post(
        "/api/auth/login", json={"email": f"buyer-{suffix}@acme.example", "password": "secret-password"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_login_rejects_bad_password():
    response = client.post("/api/auth/login", json={"email": "nobody@acme.example", "password": "x"})
    assert response.status_code == 401


def test_create_and_get_order(merchant_headers):
    body = {
        "lines": [{"sku": "TENT-2P", "quantity": 2}],
        "ship_to": {"name": "Jamie Rivera", "line1": "Keizersgracht 12", "city": "Amsterdam", "country": "NL"},
    }
    created = client.post("/api/orders", json=body, headers=merchant_headers)
    assert created.status_code == 201
    order = created.json()
    assert order["status"] == "on_hold"
    assert order["total_cents"] == 25800
    fetched = client.get(f"/api/orders/{order['id']}", headers=merchant_headers)
    assert fetched.json()["order_number"] == order["order_number"]


def test_unknown_sku_is_rejected(merchant_headers):
    body = {"lines": [{"sku": "NOPE", "quantity": 1}], "ship_to": {"name": "x"}}
    assert client.post("/api/orders", json=body, headers=merchant_headers).status_code == 422
