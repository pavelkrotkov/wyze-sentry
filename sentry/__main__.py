"""Run from the repository root under a systemd user service."""

import fcntl
import logging
import os
import signal
import sys
import time
from contextlib import closing
from threading import Event

from . import subscription
from .config import PRIVATE, load
from .notify import telegram
from .state import Store
from .worker import Worker, now
from .wyze import Client

logger = logging.getLogger(__name__)


def run(worker):
    # Keep draining durable work even during a Wyze outage.
    # Back off the poll independently of job retries.
    deadline = failures = 0
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    while not stop.is_set():
        if time.monotonic() >= deadline:
            try:
                worker.poll()
                failures = 0
            except Exception as error:  # noqa: BLE001 - redact provider errors at boundary
                failures = min(failures + 1, 4)
                logger.warning("Poll failed (%s)", type(error).__name__)
            deadline = time.monotonic() + min(300, 20 * 2**failures)
        if not stop.is_set():
            worker.step()


def main(args):
    os.umask(0o077)
    config = load()
    # Verify the recipient before any message leaves this process.
    telegram(config)
    if args == ["--test"]:
        telegram(config, "Wyze Sentry · Delivery test. No camera event.")
        logger.info("Delivery confirmed by Telegram")
        return
    if args:
        raise ValueError("Unexpected arguments")
    try:
        subscription.preflight()
    except Exception as error:  # noqa: BLE001 - local detections can still run
        logger.warning("Terra unavailable (%s)", type(error).__name__)
    # A second opener would claim the first worker's pending deliveries.
    with (PRIVATE / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(Store(PRIVATE / "events.sqlite", now())) as store:
            logger.info("Monitoring started")
            run(Worker(config, Client(), store))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        main(sys.argv[1:])
    except Exception as error:  # noqa: BLE001 - redact provider errors at boundary
        # Never stringify exceptions containing authenticated request URLs.
        logger.error("Worker stopped (%s)", type(error).__name__)
        sys.exit(1)
