"""Single consumer. Only short-lived links from the latest poll live in RAM."""

import logging
import time

from requests import ConnectTimeout

from . import cloud, notify, vision
from .config import MODELS
from .policy import route, threshold

logger = logging.getLogger(__name__)


def now():
    return time.time_ns() // 1_000_000


def classify(config, client, job, url):
    with client.media(url) as path:
        stage, score, hit = vision.analyze(path, threshold(config, job.camera), MODELS)
        action = route(stage, score)
        if action != "review":
            return action
        logger.info("Cloud review requested")
        return (
            "person"
            if cloud.review(config["OPENAI_API_KEY"], path, hit)
            else "negative"
        )


def retry(store, item, error):
    again = store.retry(item, now())
    logger.warning(
        "%s %s (%s)",
        type(item).__name__,
        "retry" if again else "exhausted",
        type(error).__name__,
    )


def deliver(store, config, alert):
    try:
        notify.telegram(config, notify.message(alert, config["TZ"]))
    except (ConnectTimeout, notify.Rejected) as error:
        retry(store, alert, error)
    except Exception as error:  # noqa: BLE001 - redact provider errors at boundary
        # The server may already have accepted the message.
        store.uncertain(alert, now())
        logger.error("Delivery uncertain (%s)", type(error).__name__)
    else:
        store.sent(alert, now())
        logger.info("Delivered")


class Worker:
    def __init__(self, config, client, store):
        self.config = config
        self.client = client
        self.store = store
        self.links = {}

    def poll(self):
        end = now()
        events = list(self.client.events(self.store.start(end), end))
        self.store.ingest(events, end)
        self.polled = end
        self.links = {e.id: e.url for e in events}
        return len(events)

    def link(self, job):
        # Pending jobs may outlive a poll or a process. Refresh by exact event.
        if job.id in self.links and (
            self.links[job.id] or self.polled >= job.ts + 90_000
        ):
            return self.links.pop(job.id)
        return next(e.url for e in self.client.events(job.ts, job.ts) if e.id == job.id)

    def process(self, job):
        try:
            url = self.link(job)
            verdict = (
                classify(self.config, self.client, job, url) if url else "thumbnail"
            )
        except Exception as error:  # noqa: BLE001 - redact provider errors at boundary
            retry(self.store, job, error)
            return
        group = "outdoor" if job.camera.strip() in self.config["OUTDOOR"] else None
        self.store.resolve(job, verdict, now(), group)
        logger.info("Result %s", verdict)

    def step(self):
        if alert := self.store.due(now()):
            deliver(self.store, self.config, alert)
        elif job := self.store.pending(now()):
            self.process(job)
        else:
            time.sleep(1)
