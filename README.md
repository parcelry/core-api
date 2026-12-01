# core-api

Parcelry's core backend: customers, users, API keys, the product catalogue and
orders. The Python package is called `orderhub`.

Inventory, shipping and notifications run as separate services. core-api talks
to inventory and shipping over HTTP (`/internal/*`) and to everything else
through events on RabbitMQ.

## Layout

```
orderhub/
  api/        HTTP routes (/v1, /internal, health)
  auth/       passwords, user tokens, API keys, service-to-service auth
  models/     SQLAlchemy models
  services/   order logic, quotes, reports, clients for other services
  events/     outbox, publisher, consumer, event handlers
  jobs/       periodic jobs
  worker.py   background worker entry point
  bootstrap.py
alembic/      database migrations
tests/
```

## Running locally

You need Python 3.12, Postgres 16 and RabbitMQ.

```
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env

alembic upgrade head
python -m orderhub.bootstrap
uvicorn orderhub.main:app --reload --port 8080
```

The API is then on http://localhost:8080, interactive docs on `/docs`.

The worker publishes outbox events and consumes the `core.events` queue:

```
python -m orderhub.worker
```

### Scheduled jobs

Periodic jobs (on-hold retry, outbox cleanup, nightly CSV export) are run by
Celery beat. Start a beat process next to the worker:

```
celery -A orderhub.tasks beat -l info
```

## Configuration

| Variable | Description |
|---|---|
| `DATABASE_URL` | `postgresql://user:pass@host:5432/db` |
| `AMQP_URL` | RabbitMQ connection URL |
| `JWT_SECRET` | signing key for user tokens |
| `SERVICE_AUTH_SECRET` | signing key for service-to-service tokens |
| `INTERNAL_API_TOKEN` | static token still accepted on `/internal/*` |
| `INVENTORY_URL` | base URL of the inventory service |
| `SHIPPING_URL` | base URL of the shipping service |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | staff admin created by `python -m orderhub.bootstrap` |
| `ON_HOLD_MAX_HOURS` | cancel on-hold orders after this long (default 72) |
| `LOG_LEVEL` | default `INFO` |

## Tests

```
pytest
```

The tests need a Postgres 16. Point `TEST_DATABASE_URL` at one, or leave it
unset and the suite starts a throwaway container (`pcl-core-test-pg`, port
15632) with Docker.

```
ruff check .
```

## Orders in short

`POST /v1/orders` stores the order as `pending` and asks inventory for a
reservation straight away:

- reserved: the order becomes `confirmed` and `order.confirmed` is emitted
- not enough stock: `on_hold`, retried every 30 seconds
- inventory not reachable: stays `pending`, retried by the same job

Shipping picks up `order.confirmed`, buys a label and reports back with
`shipment.*` events, which move the order to `fulfilling`, `shipped` and
`delivered`. Every step is recorded in the order timeline
(`GET /v1/orders/{id}/events`).

`cancelled` is final, with one exception. If the carrier already has the
parcel when an order is cancelled, shipping cannot void the label; the
`shipment.shipped` or `shipment.delivered` that follows puts the order back
to `shipped` or `delivered` and adds an `order.reinstated` timeline entry.

`shipment.voided` for a `confirmed` or `fulfilling` order cancels it with
reason `shipment_voided` and emits `order.cancelled`. For an order that is
already cancelled, shipped or delivered it only adds a timeline entry.

Events are written to the `outbox` table in the same transaction as the
change they describe; the worker publishes them to the `parcelry.events`
exchange.

## Releasing

Tag `vX.Y.Z` on `main`. CI builds `ghcr.io/parcelry/core-api:X.Y.Z`; every
push to `main` also publishes `:main` and `:sha-<short sha>`.
