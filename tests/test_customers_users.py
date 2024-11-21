from .conftest import PASSWORD


def test_create_and_update_customer(client, staff):
    created = client.post(
        "/v1/customers",
        json={"name": "Fjord Supply Co", "contact_email": "ops@fjord-supply.example"},
        headers=staff,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["slug"] == "fjord-supply-co"
    assert body["status"] == "active"
    assert body["shipping_prefs"] == {"preferred_carrier": None, "default_service_level": "standard"}
    assert set(body) == {"id", "name", "slug", "contact_email", "status", "shipping_prefs", "created_at"}

    patched = client.patch(
        f"/v1/customers/{body['id']}",
        json={"shipping_prefs": {"preferred_carrier": "velo", "default_service_level": "express"}},
        headers=staff,
    )
    assert patched.status_code == 200
    assert patched.json()["shipping_prefs"] == {"preferred_carrier": "velo", "default_service_level": "express"}

    duplicate = client.post(
        "/v1/customers",
        json={"name": "Fjord Supply Co", "contact_email": "other@fjord-supply.example"},
        headers=staff,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "slug_taken"


def test_list_customers_paginates(client, staff, factory):
    for index in range(3):
        factory.customer(f"Customer {index}")
    page = client.get("/v1/customers?limit=2&offset=1", headers=staff).json()
    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert client.get("/v1/customers?limit=5000", headers=staff).status_code == 200


def test_validation_errors_use_the_error_envelope(client, staff):
    response = client.post("/v1/customers", json={"name": ""}, headers=staff)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["message"]


def test_unknown_route_uses_the_error_envelope(client):
    response = client.get("/v1/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_staff_creates_merchant_user_who_can_log_in(client, staff, customer):
    payload = {
        "email": "Buyer@Acme-Outdoor.example", "password": PASSWORD, "role": "merchant_user",
        "customer_id": str(customer.id),
    }
    created = client.post("/v1/users", json=payload, headers=staff)
    assert created.status_code == 201
    assert created.json()["email"] == "buyer@acme-outdoor.example"
    assert "password" not in created.json() and "password_hash" not in created.json()

    login = client.post("/v1/auth/login", json={"email": "buyer@acme-outdoor.example", "password": PASSWORD})
    assert login.status_code == 200
    assert client.post("/v1/users", json=payload, headers=staff).status_code == 409


def test_user_role_and_customer_must_agree(client, staff, customer):
    base = {"email": "someone@parcelry.example", "password": PASSWORD}
    assert client.post("/v1/users", json={**base, "role": "merchant_admin"}, headers=staff).status_code == 422
    response = client.post(
        "/v1/users", json={**base, "role": "staff", "customer_id": str(customer.id)}, headers=staff
    )
    assert response.status_code == 422


def test_merchant_admin_manages_only_own_users(client, factory, customer, merchant):
    other = factory.customer("Borealis Bikes")
    outsider = factory.user("merchant_user", other)

    created = client.post(
        "/v1/users",
        json={"email": "picker@acme-outdoor.example", "password": PASSWORD, "role": "merchant_user"},
        headers=merchant,
    )
    assert created.status_code == 201
    assert created.json()["customer_id"] == str(customer.id)

    staff_attempt = client.post(
        "/v1/users",
        json={"email": "root@acme-outdoor.example", "password": PASSWORD, "role": "staff"},
        headers=merchant,
    )
    assert staff_attempt.status_code == 403

    listed = client.get("/v1/users", headers=merchant).json()
    assert all(u["customer_id"] == str(customer.id) for u in listed["items"])
    assert listed["total"] == 2

    assert client.patch(f"/v1/users/{outsider.id}", json={"active": False}, headers=merchant).status_code == 404
    deactivated = client.patch(f"/v1/users/{created.json()['id']}", json={"active": False}, headers=merchant)
    assert deactivated.json()["active"] is False
