from contextlib import closing

import pytest

from sentry.state import DELAYS, GROUP_WINDOW, MAX_AGE, OVERLAP, RETENTION, Job, Store
from sentry.wyze import Event


def ingest(store, jobs, end):
    store.ingest((Event(*j, "clip") for j in jobs), end)


def test_expiry():
    with closing(Store(":memory:", 0)) as store:
        job = Job("a", "one", 0)
        ingest(store, [job, job], 1)
        assert store.pending(1) == job
        # Stale work stops immediately, even if polling is still offline.
        assert store.pending(MAX_AGE + 1) is None
        assert store.start(MAX_AGE + 1) == 1
        # Metadata survives the alert deadline but expires after seven days.
        ingest(store, [], RETENTION + 1)
        assert not store.db.execute("SELECT * FROM events").fetchall()


def test_poll_atomicity():
    # Simulate failing on page two before committing the first page.
    def incomplete():
        yield Job("e", "one", 101)
        raise TimeoutError

    with closing(Store(":memory:", 100)) as store:
        with pytest.raises(TimeoutError):
            ingest(store, incomplete(), 200_000)
        assert store.start(200_000) == 100
        assert store.pending(200_000) is None
        ingest(store, [Job("old", "one", 99)], 200_000)
        assert store.start(200_000) == 200_000 - OVERLAP
        assert store.pending(200_000) is None


def test_outdoor_window():
    with closing(Store(":memory:", 0)) as store:
        # Earlier event arrives last. The three timestamps span 31 seconds.
        jobs = [Job("1", "a", 1000), Job("2", "b", 31000), Job("3", "c", 0)]
        ingest(store, jobs, 31000)
        for job in jobs:
            store.resolve(job, "person", 31000, "outside")
        now = 31000 + GROUP_WINDOW
        assert store.due(now - 1) is None
        assert store.due(now).cameras == ("c",)
        assert store.due(now).cameras == ("a", "b")
        assert store.due(now) is None


def test_persistence(tmp_path):
    path = tmp_path / "store"
    jobs = [Job(str(i), "one", i) for i in range(3)]
    with closing(Store(path, 0)) as store:
        ingest(store, jobs, 3)
        for job in jobs[:2]:
            store.resolve(job, "person", 3)
        assert store.due(3).ts == 0  # process dies before the receipt is recorded
    with closing(Store(path, 4)) as store:
        # Poll overlap replays both verdicts and the unfinished job.
        ingest(store, jobs, 4)
        assert store.pending(4) == jobs[2]
        store.resolve(jobs[2], "skip", 4)
        alert = store.due(4)
        assert alert.ts == 1
        store.sent(alert, 4)
        assert store.due(4) is None
        assert store.pending(4) is None


def test_retries():
    with closing(Store(":memory:", 0)) as store:
        job = Job("a", "one", 0)
        ingest(store, [job], 0)
        assert store.retry(job, 0)
        assert store.pending(1) is None
        now = DELAYS[0]
        store.resolve(store.pending(now), "person", now)
        # Notification retries have a separate budget from clip retrieval.
        for delay in DELAYS:
            assert store.retry(store.due(now), now)
            now += delay
            assert store.due(now - 1) is None
        assert not store.retry(store.due(now), now)
        assert store.due(now + 1000) is None


def test_uncertain_and_stale_are_terminal():
    with closing(Store(":memory:", 0)) as store:
        jobs = [Job("1", "one", 1), Job("2", "two", 2)]
        ingest(store, jobs, 2)
        for job in jobs:
            store.resolve(job, "person", 2)
        store.uncertain(store.due(2), 2)
        # The second alert expired while offline. Neither may be sent now.
        assert store.due(MAX_AGE + 3) is None
        assert store.db.execute("SELECT status FROM alerts ORDER BY id").fetchall() == [
            ("uncertain",),
            ("stale",),
        ]
