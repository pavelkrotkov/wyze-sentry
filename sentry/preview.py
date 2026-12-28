"""Short-lived photo cache. The durable queue holds only a frame timestamp."""

import logging

from . import cloud
from .state import MAX_AGE

logger = logging.getLogger(__name__)


def render(path, second):
    # Keep an affirmative verdict even when the high-resolution decode fails.
    try:
        return cloud.screenshot(path, second)
    except Exception as error:  # noqa: BLE001 - retry from the durable frame offset
        logger.warning("Photo extraction failed (%s)", type(error).__name__)
        return None


class Photos:
    def __init__(self, client):
        self.client = client
        self.cache = {}

    def remember(self, ident, job, jpeg):
        # Grouped alerts use the first timestamp, even for late arrivals.
        if ident in self.cache:
            old, _ = self.cache[ident]
            if (old.ts, old.id) <= (job.ts, job.id):
                return
        self.cache[ident] = (job, jpeg)
        if len(self.cache) > 16:
            del self.cache[next(iter(self.cache))]

    def expire(self, now):
        for ident, (job, _) in list(self.cache.items()):
            if now - job.ts > MAX_AGE:
                del self.cache[ident]

    def take(self, alert, reference):
        cached = self.cache.pop(alert.id, None)
        if reference is None:
            return None, None
        job, second = reference
        if cached and cached[0] == job:
            return cached[1], job.camera
        # A retry, restart or eviction can require fresh media authorization.
        try:
            events = self.client.events(job.ts, job.ts)
            url = next(e.url for e in events if e.id == job.id and e.url)
            with self.client.media(url) as path:
                return cloud.screenshot(path, second), job.camera
        except Exception as error:  # noqa: BLE001 - keep signed URLs private
            logger.warning("Photo unavailable (%s)", type(error).__name__)
            return None, None
