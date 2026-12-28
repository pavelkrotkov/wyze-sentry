"""Single consumer. Only short-lived links from the latest poll live in RAM."""

import logging
import time

from requests import ConnectTimeout

from . import cloud, notify, vision
from .config import MODELS
from .policy import route, threshold
from .preview import Photos, render

logger = logging.getLogger(__name__)


def now():
    return time.time_ns() // 1_000_000


def classify(config, client, event):
    # Only a camera explicitly opted into filtering may lose sound events.
    if event.sound and event.camera.strip() in config.get("IGNORE_SOUND", []):
        return "sound", None, None
    if not event.url:
        return "thumbnail", None, None
    with client.media(event.url) as path:
        stage, score, hit = vision.analyze(
            path, threshold(config, event.camera), MODELS
        )
        action = route(stage, score)
        if action == "skip":
            return "skip", None, None
        if action == "review":
            logger.info("Terra review requested")
            hit = cloud.review(path, hit)
            if hit is None:
                return "negative", None, None
        return "person", hit, render(path, hit)


def retry(store, item, error):
    again = store.retry(item, now())
    logger.warning(
        "%s %s (%s)",
        type(item).__name__,
        "retry" if again else "exhausted",
        type(error).__name__,
    )


def deliver(store, config, alert, photo=None, source=None):
    try:
        caption = notify.message(alert, config["TZ"], source if photo else None)
        notify.telegram(config, caption, photo)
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
        self.events = {}
        self.polled = 0
        self.photos = Photos(client)

    def poll(self):
        end = now()
        events = list(self.client.events(self.store.start(end), end))
        self.store.ingest(events, end)
        self.polled = end
        self.events = {e.id: e for e in events}
        return len(events)

    def event(self, job):
        # Pending jobs may outlive a poll or a process. Refresh by exact event.
        if job.id in self.events and (
            self.events[job.id].url or self.polled >= job.ts + 90_000
        ):
            return self.events.pop(job.id)
        return next(e for e in self.client.events(job.ts, job.ts) if e.id == job.id)

    def process(self, job):
        try:
            verdict, second, photo = classify(self.config, self.client, self.event(job))
        except Exception as error:  # noqa: BLE001 - redact provider errors at boundary
            retry(self.store, job, error)
            return
        group = "outdoor" if job.camera.strip() in self.config["OUTDOOR"] else None
        alert_id = self.store.resolve(job, verdict, now(), group, second)
        # SQLite owns the verdict and frame offset. Cache only after commit.
        if alert_id is not None and photo is not None:
            self.photos.remember(alert_id, job, photo)
        logger.info("Result %s", verdict)

    def step(self):
        self.photos.expire(now())
        if alert := self.store.due(now(), claim=False):
            preview = self.photos.take(alert, self.store.preview(alert))
            # Recheck the original deadline after any blocking recovery.
            if self.store.claim(alert, now()):
                deliver(self.store, self.config, alert, *preview)
        elif job := self.store.pending(now()):
            self.process(job)
        else:
            time.sleep(1)
