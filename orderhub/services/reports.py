import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orderhub.models import Order, utcnow
from orderhub.models.orders import ORDER_STATUSES

DAYS = 14


def summary(db: Session, customer_id: uuid.UUID | None) -> dict:
    by_status_stmt = select(Order.status, func.count()).group_by(Order.status)
    if customer_id is not None:
        by_status_stmt = by_status_stmt.where(Order.customer_id == customer_id)
    counts = dict(db.execute(by_status_stmt).all())
    by_status = {status: counts.get(status, 0) for status in ORDER_STATUSES}

    today = utcnow().date()
    first_day = today - timedelta(days=DAYS - 1)
    day = func.date(func.timezone("UTC", Order.created_at))
    per_day_stmt = select(day, func.count()).where(day >= first_day).group_by(day)
    if customer_id is not None:
        per_day_stmt = per_day_stmt.where(Order.customer_id == customer_id)
    per_day = {row[0]: row[1] for row in db.execute(per_day_stmt).all()}
    orders_per_day = [
        {"date": (first_day + timedelta(days=offset)).isoformat(), "count": per_day.get(first_day + timedelta(days=offset), 0)}
        for offset in range(DAYS)
    ]
    return {
        "total_orders": sum(by_status.values()),
        "by_status": by_status,
        "orders_per_day": orders_per_day,
    }
