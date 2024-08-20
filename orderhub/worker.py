"""Background worker: outbox publisher, event consumer and on-hold retry.

    python -m orderhub.worker
"""

import logging
import os
import signal
import threading
import time

from parcelry_common import logging as common_logging
from parcelry_common.events import Consumer, Publisher

from orderhub import consumers, outbox
from orderhub.db import SessionLocal
from orderhub.models import Order
from orderhub.views.orders import try_reserve

log = logging.getLogger("orderhub.worker")

AMQP_URL = os.environ.get("AMQP_URL", "amqp://guest:guest@localhost:5672/%2F")
RETRY_EVERY = 30

_running = True


def _stop(signum, frame):
    global _running
    _running = False


def retry_on_hold() -> None:
    with SessionLocal() as db:
        for order in db.query(Order).filter(Order.status.in_(["pending", "on_hold"])).limit(200):
            try_reserve(db, order)
        db.commit()


def _on_event(event) -> None:
    with SessionLocal() as db:
        consumers.handle(db, event)


def main() -> None:
    common_logging.setup(os.environ.get("LOG_LEVEL", "INFO"))
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    publisher = Publisher(AMQP_URL)
    consumer = Consumer(AMQP_URL, consumers.QUEUE, consumers.BINDINGS, _on_event)
    threading.Thread(target=consumer.run_forever, name="consumer", daemon=True).start()
    last_retry = 0.0
    log.info("worker started")
    while _running:
        try:
            with SessionLocal() as db:
                outbox.publish_pending(db, publisher)
            if time.monotonic() - last_retry > RETRY_EVERY:
                retry_on_hold()
                last_retry = time.monotonic()
        except Exception:
            log.exception("worker iteration failed")
            time.sleep(5)
        time.sleep(1)
    consumer.stop()
    publisher.close()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
