import pytest

from .test_products import PRODUCT, _events
from .test_quote import _body as quote_body

SUSPENDED = {"error": {"code": "customer_suspended", "message": "customer account is suspended"}}


def _set_status(client, staff, customer, status):
    response = client.patch(f"/v1/customers/{customer.id}", json={"status": status}, headers=staff)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == status


def _calls(client, headers, order_body):
    return {
        "me": lambda: client.get("/v1/auth/me", headers=headers),
        "list orders": lambda: client.get("/v1/orders", headers=headers),
        "create product": lambda: client.post("/v1/products", json=PRODUCT, headers=headers),
        "create api key": lambda: client.post("/v1/api-keys", json={"name": "erp"}, headers=headers),
        "quote": lambda: client.post("/v1/orders/quote", json=quote_body(), headers=headers),
        "create order": lambda: client.post("/v1/orders", json=order_body, headers=headers),
    }


@pytest.mark.parametrize("role", ["merchant_admin", "merchant_user"])
def test_token_issued_before_suspension_is_refused(client, factory, staff, customer, db, order_body, role):
    headers = factory.headers(role, customer)
    assert client.get("/v1/auth/me", headers=headers).status_code == 200

    _set_status(client, staff, customer, "suspended")

    for name, call in _calls(client, headers, order_body).items():
        response = call()
        assert response.status_code == 403, name
        assert response.json() == SUSPENDED, name
    assert _events(db, "product.created") == []
    assert client.get("/v1/api-keys", headers=staff, params={"customer_id": str(customer.id)}).json()["total"] == 0


def test_reactivation_restores_the_same_token(client, factory, staff, merchant, customer, order_body):
    factory.product(customer, "TENT-2P")
    factory.product(customer, "MAT-1")
    _set_status(client, staff, customer, "suspended")
    assert client.get("/v1/auth/me", headers=merchant).status_code == 403

    _set_status(client, staff, customer, "active")

    expected = {"me": 200, "list orders": 200, "create product": 201, "create api key": 201, "quote": 200,
                "create order": 201}
    for name, call in _calls(client, merchant, order_body).items():
        response = call()
        assert response.status_code == expected[name], f"{name}: {response.text}"


def test_suspension_does_not_affect_staff_or_other_customers(client, factory, staff, customer):
    other = factory.customer("Borealis Bikes")
    other_headers = factory.headers("merchant_admin", other)
    _set_status(client, staff, customer, "suspended")

    assert client.get("/v1/auth/me", headers=staff).status_code == 200
    assert client.get("/v1/orders", headers=staff).status_code == 200
    assert client.get(f"/v1/customers/{customer.id}", headers=staff).json()["status"] == "suspended"
    assert client.get("/v1/auth/me", headers=other_headers).status_code == 200
    assert client.get("/v1/orders", headers=other_headers).status_code == 200


def test_staff_order_for_suspended_customer_is_a_conflict(client, factory, staff, customer, order_body):
    factory.product(customer, "TENT-2P")
    _set_status(client, staff, customer, "suspended")

    response = client.post("/v1/orders", json={**order_body, "customer_id": str(customer.id)}, headers=staff)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "customer_suspended"


def test_suspended_customer_cannot_log_in(client, factory, staff, customer):
    user = factory.user("merchant_admin", customer)
    _set_status(client, staff, customer, "suspended")

    response = client.post("/v1/auth/login", json={"email": user.email, "password": "correct-horse-battery"})
    assert response.status_code == 403
    assert response.json() == SUSPENDED


def test_api_key_of_suspended_customer_is_unauthorized(client, staff, merchant, customer):
    key = client.post("/v1/api-keys", json={"name": "erp"}, headers=merchant).json()["key"]
    assert client.get("/v1/auth/me", headers={"X-Api-Key": key}).status_code == 200

    _set_status(client, staff, customer, "suspended")
    response = client.get("/v1/orders", headers={"X-Api-Key": key})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"

    _set_status(client, staff, customer, "active")
    assert client.get("/v1/auth/me", headers={"X-Api-Key": key}).status_code == 200
