"""Minimal interval scheduler for the worker's periodic jobs."""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class Job:
    name: str
    interval: float
    func: Callable[[], object]
    next_run: float = field(default=0.0)


class Scheduler:
    def __init__(self, stop: threading.Event) -> None:
        self._stop = stop
        self._jobs: list[Job] = []

    def every(self, seconds: float, name: str, func: Callable[[], object], delay: float = 0.0) -> None:
        self._jobs.append(Job(name=name, interval=seconds, func=func, next_run=time.monotonic() + delay))

    def run_pending(self) -> None:
        now = time.monotonic()
        for job in self._jobs:
            if self._stop.is_set():
                return
            if now < job.next_run:
                continue
            started = time.monotonic()
            try:
                job.func()
            except Exception:  # noqa: BLE001 - a failing job must not kill the loop
                log.exception("job failed", extra={"job": job.name})
            finally:
                job.next_run = time.monotonic() + job.interval
                elapsed = time.monotonic() - started
                if elapsed > job.interval:
                    log.warning(
                        "job ran longer than its interval",
                        extra={"job": job.name, "seconds": round(elapsed, 1)},
                    )

    def run_forever(self) -> None:
        log.info("scheduler started", extra={"jobs": [job.name for job in self._jobs]})
        while not self._stop.is_set():
            self.run_pending()
            self._stop.wait(1.0)
        log.info("scheduler stopped")
