"""Celery tasks. Beat schedule lives here as well."""

import os
from datetime import UTC, datetime, timedelta

from celery import Celery
from celery.schedules import crontab

from orderhub.db import SessionLocal
from orderhub.jobs import csv_export

celery = Celery("orderhub", broker=os.environ.get("AMQP_URL", "amqp://guest:guest@localhost:5672//"))

celery.conf.beat_schedule = {
    "nightly-csv-export": {"task": "orderhub.tasks.csv_export", "schedule": crontab(hour=1, minute=30)},
    "retry-on-hold": {"task": "orderhub.tasks.retry_on_hold", "schedule": 60.0},
}


@celery.task
def csv_export() -> int:
    day = datetime.now(UTC).date() - timedelta(days=1)
    return len(csv_export.export_day(day))


@celery.task
def retry_on_hold() -> int:
    from orderhub.models import Order
    from orderhub.views.orders import try_reserve

    confirmed = 0
    with SessionLocal() as db:
        for order in db.query(Order).filter(Order.status == "on_hold").limit(200):
            if try_reserve(db, order):
                confirmed += 1
        db.commit()
    return confirmed
