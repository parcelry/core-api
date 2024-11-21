import time

import jwt

from orderhub.models import ApiKey, User

from .conftest import PASSWORD


def test_login_returns_token_with_contract_claims(client, factory, customer):
    user = factory.user("merchant_admin", customer)
    response = client.post("/v1/auth/login", json={"email": user.email.upper(), "password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 8 * 3600

    claims = jwt.decode(
        body["access_token"], "test-jwt-secret-not-for-production-use", algorithms=["HS256"], issuer="parcelry-core"
    )
    assert claims["sub"] == str(user.id)
    assert claims["email"] == user.email
    assert claims["customer_id"] == str(customer.id)
    assert claims["role"] == "merchant_admin"
    assert claims["iss"] == "parcelry-core"
    assert claims["exp"] - claims["iat"] == 8 * 3600


def test_staff_token_has_null_customer(client, factory):
    user = factory.user("staff")
    token = factory.login(user)["Authorization"].split()[1]
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["customer_id"] is None
    assert claims["role"] == "staff"


def test_login_rejects_wrong_password_and_unknown_user(client, factory):
    user = factory.user("staff")
    for payload in (
        {"email": user.email, "password": "wrong-password"},
        {"email": "nobody@parcelry.example", "password": PASSWORD},
    ):
        response = client.post("/v1/auth/login", json=payload)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_credentials"


def test_me(client, factory, customer):
    headers = factory.headers("merchant_user", customer)
    body = client.get("/v1/auth/me", headers=headers).json()
    assert body["role"] == "merchant_user"
    assert body["customer_id"] == str(customer.id)
    assert body["auth_method"] == "jwt"


def test_requests_without_credentials_are_rejected(client):
    response = client.get("/v1/orders")
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "unauthorized", "message": "authentication required"}}


def test_token_with_wrong_signature_or_issuer_is_rejected(client, factory):
    user = factory.user("staff")
    now = int(time.time())
    claims = {
        "sub": str(user.id), "email": user.email, "customer_id": None, "role": "staff",
        "iat": now, "exp": now + 600, "iss": "parcelry-core",
    }
    forged = jwt.encode(claims, "some-other-secret-that-is-long-enough", algorithm="HS256")
    assert client.get("/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    wrong_issuer = jwt.encode(
        {**claims, "iss": "someone-else"}, "test-jwt-secret-not-for-production-use", algorithm="HS256"
    )
    assert client.get("/v1/auth/me", headers={"Authorization": f"Bearer {wrong_issuer}"}).status_code == 401


def test_expired_token_is_rejected(client, factory):
    user = factory.user("staff")
    now = int(time.time())
    expired = jwt.encode(
        {
            "sub": str(user.id), "email": user.email, "customer_id": None, "role": "staff",
            "iat": now - 7200, "exp": now - 3600, "iss": "parcelry-core",
        },
        "test-jwt-secret-not-for-production-use",
        algorithm="HS256",
    )
    assert client.get("/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_deactivated_user_loses_access(client, factory, db):
    user = factory.user("staff")
    headers = factory.login(user)
    db.get(User, user.id).active = False
    db.commit()
    assert client.get("/v1/auth/me", headers=headers).status_code == 401
    assert client.post("/v1/auth/login", json={"email": user.email, "password": PASSWORD}).status_code == 401


def test_api_key_lifecycle(client, merchant, customer, db):
    created = client.post("/v1/api-keys", json={"name": "erp"}, headers=merchant)
    assert created.status_code == 201
    key = created.json()["key"]
    assert key.startswith("pcl_") and len(key) == 44
    int(key[4:], 16)

    stored = db.get(ApiKey, created.json()["id"])
    assert stored.key_hash != key and len(stored.key_hash) == 64

    listed = client.get("/v1/api-keys", headers=merchant).json()
    assert listed["total"] == 1
    assert "key" not in listed["items"][0]

    me = client.get("/v1/auth/me", headers={"X-Api-Key": key}).json()
    assert me == {
        "id": None, "email": None, "role": "merchant_admin", "customer_id": str(customer.id), "auth_method": "api_key",
    }

    assert client.delete(f"/v1/api-keys/{created.json()['id']}", headers=merchant).status_code == 204
    assert client.get("/v1/auth/me", headers={"X-Api-Key": key}).status_code == 401
    assert client.get("/v1/api-keys", headers=merchant).json()["total"] == 0


def test_unknown_api_key_is_rejected(client):
    assert client.get("/v1/orders", headers={"X-Api-Key": "pcl_" + "0" * 40}).status_code == 401
    assert client.get("/v1/orders", headers={"X-Api-Key": "not-a-key"}).status_code == 401


def test_staff_must_name_customer_for_api_key(client, staff, customer):
    assert client.post("/v1/api-keys", json={"name": "x"}, headers=staff).status_code == 422
    response = client.post("/v1/api-keys", json={"name": "x", "customer_id": str(customer.id)}, headers=staff)
    assert response.status_code == 201
