import pytest
from sqlalchemy import text

from orderhub.config import Settings
from orderhub.db import get_engine

BASE = {"jwt_secret": "x" * 32, "service_auth_secret": "y" * 32, "_env_file": None}


def test_healthz_and_readyz(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ok"


def test_request_id_is_echoed_or_generated(client):
    assert client.get("/healthz", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"] == "abc-123"
    assert len(client.get("/healthz").headers["x-request-id"]) == 36


def test_database_url_is_normalised_for_psycopg3():
    settings = Settings(database_url="postgresql://u:p@db:5432/core", **BASE)
    assert settings.sqlalchemy_url == "postgresql+psycopg://u:p@db:5432/core"
    settings = Settings(database_url="postgres://u:p@db/core", **BASE)
    assert settings.sqlalchemy_url == "postgresql+psycopg://u:p@db/core"


def test_piecewise_database_settings(monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("DB_HOST", "pg.internal")
    monkeypatch.setenv("DB_PORT", "6432")
    monkeypatch.setenv("DB_NAME", "orderhub_prod")
    monkeypatch.setenv("DB_USER", "svc")
    monkeypatch.setenv("DB_PASSWORD", "p@ss/word")
    settings = Settings(**BASE)
    assert settings.sqlalchemy_url == "postgresql+psycopg://svc:p%40ss/word@pg.internal:6432/orderhub_prod"

    monkeypatch.delenv("DB_HOST")
    with pytest.raises(ValueError):
        Settings(**BASE)


def test_migrations_built_the_current_schema():
    with get_engine().connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        columns = {
            row[0]
            for row in conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'orders'")
            )
        }
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
            )
        }
    assert version == "0009"
    assert "customer_id" in columns and "merchant_id" not in columns
    assert {"customers", "outbox", "processed_events", "order_events", "idempotency_keys"} <= tables
    assert not {"merchants", "stock_levels", "shipments"} & tables


def test_models_match_the_migrated_schema():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from orderhub.models import Base

    with get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    relevant = [d for d in diff if d[0] not in ("remove_index", "add_index")]
    assert relevant == []
