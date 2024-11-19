"""Nightly CSV export of the previous day's orders.

Writes one file per customer into EXPORT_DIR; the files were picked up by
the SFTP sync on the reporting host.

    python -m orderhub.jobs.legacy_csv_export [YYYY-MM-DD]
"""

import csv
import logging
import os
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import select

from orderhub.db import session_scope
from orderhub.models import Customer, Order

log = logging.getLogger(__name__)

EXPORT_DIR = os.environ.get("EXPORT_DIR", "/var/lib/orderhub/exports")

COLUMNS = [
    "order_number",
    "external_ref",
    "status",
    "created_at",
    "sku",
    "quantity",
    "unit_price_cents",
    "line_total_cents",
    "currency",
    "ship_to_name",
    "ship_to_country",
    "tracking_number",
]


def export_day(day: date, export_dir: str = EXPORT_DIR) -> list[Path]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    end = start + timedelta(days=1)
    written: list[Path] = []
    with session_scope() as db:
        for customer in db.scalars(select(Customer).where(Customer.status == "active")):
            orders = list(
                db.scalars(
                    select(Order)
                    .where(Order.customer_id == customer.id, Order.created_at >= start, Order.created_at < end)
                    .order_by(Order.created_at)
                )
            )
            if not orders:
                continue
            target = Path(export_dir) / customer.slug / f"orders-{day.isoformat()}.csv"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("w", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(COLUMNS)
                for order in orders:
                    for line in order.lines:
                        writer.writerow(
                            [
                                order.order_number,
                                order.external_ref or "",
                                order.status,
                                order.created_at.isoformat(),
                                line.sku,
                                line.quantity,
                                line.unit_price_cents,
                                line.line_total_cents,
                                order.currency,
                                order.ship_to.get("name", ""),
                                order.ship_to.get("country", ""),
                                order.tracking_number or "",
                            ]
                        )
            written.append(target)
    log.info("csv export finished", extra={"day": day.isoformat(), "files": len(written)})
    return written


def main(argv: list[str]) -> int:
    day = date.fromisoformat(argv[1]) if len(argv) > 1 else datetime.now(UTC).date() - timedelta(days=1)
    for path in export_day(day):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
