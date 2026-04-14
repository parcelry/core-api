"""Background worker.

    python -m orderhub.worker

Runs three things side by side, each in its own thread:

* the outbox publisher (outbox table -> `parcelry.events`)
* the consumer of the `core.events` queue
* periodic jobs (reservation retry, cleanup)

SIGTERM/SIGINT stop all of them; in-flight work is finished first.
"""

import logging
import signal
import sys
import threading
import time
from pathlib import Path

from parcelry_common.events import Consumer, Publisher

from orderhub import __version__
from orderhub.config import get_settings
from orderhub.db import get_engine
from orderhub.events import consumer as event_consumer
from orderhub.events import handlers
from orderhub.events import publisher as outbox_publisher
from orderhub.jobs import cleanup, retry_reservations
from orderhub.jobs.scheduler import Scheduler
from orderhub.logging_config import configure_logging

log = logging.getLogger("orderhub.worker")

WORKER_NAME = "core-worker"
MAX_BACKOFF_SECONDS = 30.0
SHUTDOWN_TIMEOUT_SECONDS = 25.0


class OutboxThread(threading.Thread):
    def __init__(self, stop: threading.Event) -> None:
        super().__init__(name="outbox", daemon=True)
        self._stop_event = stop
        self._publisher: Publisher | None = None

    def _close(self) -> None:
        if self._publisher is not None:
            try:
                self._publisher.close()
            except Exception:  # noqa: BLE001
                pass
            self._publisher = None

    def run(self) -> None:
        settings = get_settings()
        backoff = 1.0
        log.info("outbox publisher started", extra={"poll_seconds": settings.outbox_poll_seconds})
        while not self._stop_event.is_set():
            try:
                if self._publisher is None:
                    self._publisher = Publisher(settings.amqp_url)
                published = outbox_publisher.publish_pending(self._publisher)
                backoff = 1.0
                if published < settings.outbox_batch_size:
                    self._stop_event.wait(settings.outbox_poll_seconds)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "outbox publish failed, retrying",
                    extra={"error": f"{type(exc).__name__}: {exc}", "retry_in": backoff},
                )
                self._close()
                self._stop_event.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
        self._close()
        log.info("outbox publisher stopped")


class ConsumerThread(threading.Thread):
    def __init__(self, stop: threading.Event) -> None:
        super().__init__(name="consumer", daemon=True)
        settings = get_settings()
        self._stop_event = stop
        self._consumer = Consumer(
            settings.amqp_url,
            queue=event_consumer.QUEUE,
            bindings=handlers.BINDING_KEYS,
            handler=event_consumer.on_envelope,
            max_attempts=settings.consumer_max_deliveries,
        )

    def shutdown(self) -> None:
        self._consumer.stop()

    def run(self) -> None:
        log.info(
            "consumer started", extra={"queue": event_consumer.QUEUE, "bindings": list(handlers.BINDING_KEYS)}
        )
        # run_forever reconnects on its own and returns once stop() was called
        self._consumer.run_forever()
        log.info("consumer stopped")


class SchedulerThread(threading.Thread):
    def __init__(self, stop: threading.Event) -> None:
        super().__init__(name="scheduler", daemon=True)
        settings = get_settings()
        self._heartbeat = Path(settings.worker_heartbeat_file) if settings.worker_heartbeat_file else None
        self.scheduler = Scheduler(stop)
        self.scheduler.every(settings.reservation_retry_seconds, "retry_reservations", retry_reservations.run, delay=5)
        self.scheduler.every(settings.cleanup_interval_seconds, "cleanup", cleanup.run, delay=60)
        if self._heartbeat is not None:
            self.scheduler.every(10, "heartbeat", self._touch)

    def _touch(self) -> None:
        try:
            self._heartbeat.touch()
        except OSError:
            log.debug("could not write heartbeat file", extra={"path": str(self._heartbeat)})

    def run(self) -> None:
        self.scheduler.run_forever()


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, WORKER_NAME)
    log.info("worker starting", extra={"version": __version__})

    stop = threading.Event()

    def _signal(signum, _frame) -> None:
        log.info("shutdown requested", extra={"signal": signal.Signals(signum).name})
        stop.set()

    signal.signal(signal.SIGTERM, _signal)
    signal.signal(signal.SIGINT, _signal)

    consumer = ConsumerThread(stop)
    threads: list[threading.Thread] = [OutboxThread(stop), consumer, SchedulerThread(stop)]
    for thread in threads:
        thread.start()

    exit_code = 0
    while not stop.is_set():
        stop.wait(1.0)
        dead = [thread.name for thread in threads if not thread.is_alive()]
        if dead and not stop.is_set():
            log.error("worker thread died, shutting down", extra={"threads": dead})
            exit_code = 1
            stop.set()

    consumer.shutdown()
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT_SECONDS
    for thread in threads:
        thread.join(timeout=max(0.1, deadline - time.monotonic()))
    stuck = [thread.name for thread in threads if thread.is_alive()]
    if stuck:
        log.warning("threads did not stop in time", extra={"threads": stuck})
        exit_code = 1
    get_engine().dispose()
    log.info("worker stopped")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
