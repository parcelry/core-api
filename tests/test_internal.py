import time

import jwt
import pytest

SECRET = "test-service-secret-not-for-production"


def service_token(issuer="shipping", audience="core-api", secret=SECRET, ttl=120, scope="internal"):
    now = int(time.time())
    claims = {"iss": issuer, "aud": audience, "iat": now, "exp": now + ttl}
    if scope is not None:
        claims["scope"] = scope
    return jwt.encode(claims, secret, algorithm="HS256")


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def order(client, factory, order_body):
    customer = factory.customer("Acme Outdoor", preferred_carrier="velo", default_service_level="express")
    headers = factory.headers("merchant_admin", customer)
    factory.product(customer)
    return client.post("/v1/orders", json=order_body, headers=headers).json()


def test_order_with_customer_via_service_jwt(client, order):
    response = client.get(f"/internal/orders/{order['id']}", headers=bearer(service_token()))
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == order["id"]
    assert body["ship_to"] == order["ship_to"]
    assert body["lines"] == order["lines"]
    customer = body["customer"]
    assert set(customer) == {"id", "name", "contact_email", "shipping_prefs"}
    assert customer["id"] == order["customer_id"]
    assert customer["shipping_prefs"] == {"preferred_carrier": "velo", "default_service_level": "express"}


def test_customer_via_service_jwt(client, order):
    response = client.get(f"/internal/customers/{order['customer_id']}", headers=bearer(service_token("notifications")))
    assert response.status_code == 200
    assert set(response.json()) == {"id", "name", "slug", "contact_email", "status", "shipping_prefs", "created_at"}
    assert response.json()["contact_email"] == "ops@acme-outdoor.example"


def test_legacy_static_token_is_still_accepted(client, order):
    response = client.get(f"/internal/customers/{order['customer_id']}", headers={"X-Internal-Token": "test-internal-token"})
    assert response.status_code == 200
    response = client.get(f"/internal/orders/{order['id']}", headers={"X-Internal-Token": "test-internal-token"})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Internal-Token": "wrong"},
        {"X-Internal-Token": ""},
        bearer("garbage"),
        bearer(service_token(audience="inventory")),
        bearer(service_token(secret="another-secret-that-is-long-enough-000")),
        bearer(service_token(ttl=-30)),
        bearer(service_token(scope=None)),
        bearer(service_token(scope="public")),
    ],
    ids=["none", "bad-static", "empty-static", "garbage", "wrong-aud", "wrong-secret", "expired", "no-scope", "bad-scope"],
)
def test_internal_endpoints_reject(client, order, headers):
    response = client.get(f"/internal/orders/{order['id']}", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_invalid_jwt_does_not_fall_back_to_static_token(client, order):
    headers = {**bearer("garbage"), "X-Internal-Token": "test-internal-token"}
    assert client.get(f"/internal/orders/{order['id']}", headers=headers).status_code == 401


def test_user_token_is_not_a_service_token(client, order, staff):
    assert client.get(f"/internal/orders/{order['id']}", headers=staff).status_code == 401


def test_static_token_disabled_when_not_configured(client, order, monkeypatch):
    from orderhub.config import get_settings

    monkeypatch.setattr(get_settings(), "internal_api_token", "")
    response = client.get(f"/internal/orders/{order['id']}", headers={"X-Internal-Token": ""})
    assert response.status_code == 401
    assert client.get(f"/internal/orders/{order['id']}", headers=bearer(service_token())).status_code == 200


def test_not_found(client):
    missing = "8c2f4a52-3b7e-4d0e-9a53-1f1c2a6f7d10"
    for path in (f"/internal/orders/{missing}", f"/internal/customers/{missing}"):
        response = client.get(path, headers=bearer(service_token()))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
