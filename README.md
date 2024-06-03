# orderhub

Order management backend for Parcelry.

Merchants push orders through the API, we reserve stock, buy a shipping
label and send the confirmation mail.

## Running locally

```
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DB_HOST=localhost DB_USER=orderhub DB_PASSWORD=orderhub DB_NAME=orderhub
alembic upgrade head
uvicorn orderhub.app:app --reload --port 8080
```

The API is then on http://localhost:8080, interactive docs on `/docs`.

### Scheduled jobs

Periodic jobs (on-hold retry, nightly CSV export) are run by
Celery beat. Start a beat process next to the worker:

```
celery -A orderhub.tasks beat -l info
```

The worker publishes outbox events:

```
python -m orderhub.worker
```

## Tests

```
pytest
```
