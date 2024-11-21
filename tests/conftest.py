import os
import subprocess
import time
import uuid

import pytest

PG_CONTAINER = "pcl-core-test-pg"
PG_PORT = 15632

_external_db = os.environ.get("TEST_DATABASE_URL")
os.environ["DATABASE_URL"] = _external_db or f"postgresql://orderhub:orderhub@127.0.0.1:{PG_PORT}/orderhub_test"
os.environ["JWT_SECRET"] = "test-jwt-secret-not-for-production-use"
os.environ["SERVICE_AUTH_SECRET"] = "test-service-secret-not-for-production"
os.environ["INTERNAL_API_TOKEN"] = "test-internal-token"
os.environ["INVENTORY_URL"] = "http://inventory.invalid"
os.environ["SHIPPING_URL"] = "http://shipping.invalid"
os.environ["AMQP_URL"] = "amqp://guest:guest@127.0.0.1:1/%2F"
os.environ["LOG_LEVEL"] = "WARNING"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from orderhub.auth.passwords import hash_password  # noqa: E402
from orderhub.db import get_engine, new_session  # noqa: E402
from orderhub.main import app  # noqa: E402
from orderhub.models import Customer, Product, User  # noqa: E402
from orderhub.services import clients  # noqa: E402

from .fakes import FakeInventory, FakeShipping  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD = "correct-horse-battery"

TABLES = (
    "idempotency_keys, order_events, order_lines, orders, outbox, processed_events, "
    "api_keys, products, users, customers"
)


def _start_postgres() -> bool:
    running = subprocess.run(
        ["docker", "ps", "-q", "-f", f"name=^{PG_CONTAINER}$"], capture_output=True, text=True, check=True
    ).stdout.strip()
    if running:
        return False
    subprocess.run(["docker", "rm", "-f", PG_CONTAINER], capture_output=True, check=False)
    subprocess.run(
        [
            "docker", "run", "-d", "--name", PG_CONTAINER,
            "-e", "POSTGRES_USER=orderhub",
            "-e", "POSTGRES_PASSWORD=orderhub",
            "-e", "POSTGRES_DB=orderhub_test",
            "-p", f"127.0.0.1:{PG_PORT}:5432",
            "postgres:16-alpine",
        ],
        capture_output=True,
        check=True,
    )
    return True


def _wait_for_database(timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@pytest.fixture(scope="session", autouse=True)
def database():
    started = False if _external_db else _start_postgres()
    _wait_for_database()
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    config = Config(os.path.join(ROOT, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    yield
    engine.dispose()
    if started:
        subprocess.run(["docker", "rm", "-f", "-v", PG_CONTAINER], capture_output=True, check=False)


@pytest.fixture(autouse=True)
def clean_tables(database):
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        conn.execute(text("ALTER SEQUENCE order_number_seq RESTART WITH 1000"))
    yield


@pytest.fixture
def db():
    session = new_session()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def inventory(monkeypatch) -> FakeInventory:
    fake = FakeInventory()
    monkeypatch.setattr(clients, "get_inventory_client", lambda: fake)
    return fake


@pytest.fixture
def shipping(monkeypatch) -> FakeShipping:
    fake = FakeShipping()
    monkeypatch.setattr(clients, "get_shipping_client", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def _fake_services(inventory, shipping):
    """No test talks to real services."""


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


class Factory:
    def __init__(self, client: TestClient) -> None:
        self.client = client

    def customer(self, name: str = "Acme Outdoor", **kwargs) -> Customer:
        with new_session() as session:
            customer = Customer(
                name=name,
                slug=kwargs.pop("slug", f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}"),
                contact_email=kwargs.pop("contact_email", "ops@acme-outdoor.example"),
                **kwargs,
            )
            session.add(customer)
            session.commit()
            return customer

    def user(self, role: str = "staff", customer: Customer | None = None, email: str | None = None) -> User:
        with new_session() as session:
            user = User(
                email=email or f"{role}-{uuid.uuid4().hex[:8]}@parcelry.example",
                password_hash=_PASSWORD_HASH,
                role=role,
                customer_id=customer.id if customer else None,
            )
            session.add(user)
            session.commit()
            return user

    def login(self, user: User, password: str = PASSWORD) -> dict:
        response = self.client.post("/v1/auth/login", json={"email": user.email, "password": password})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def headers(self, role: str = "staff", customer: Customer | None = None) -> dict:
        return self.login(self.user(role, customer))

    def product(self, customer: Customer, sku: str = "TENT-2P", **kwargs) -> Product:
        values = {"name": f"Product {sku}", "unit_price_cents": 12900, "currency": "EUR", "weight_grams": 2400}
        values.update(kwargs)
        with new_session() as session:
            product = Product(customer_id=customer.id, sku=sku, **values)
            session.add(product)
            session.commit()
            return product


_PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture
def factory(client) -> Factory:
    return Factory(client)


@pytest.fixture
def customer(factory) -> Customer:
    return factory.customer()


@pytest.fixture
def staff(factory) -> dict:
    return factory.headers("staff")


@pytest.fixture
def merchant(factory, customer) -> dict:
    return factory.headers("merchant_admin", customer)


SHIP_TO = {
    "name": "Jamie Rivera",
    "company": None,
    "line1": "Keizersgracht 12",
    "line2": None,
    "city": "Amsterdam",
    "region": "NH",
    "postal_code": "1015 CR",
    "country": "NL",
    "phone": None,
    "email": "jamie.rivera@customer.example",
}


@pytest.fixture
def order_body() -> dict:
    return {"lines": [{"sku": "TENT-2P", "quantity": 2}], "ship_to": dict(SHIP_TO), "external_ref": "WEB-1001"}
