"""Frame recovery must survive restarts without retaining media or signed links."""

import sqlite3
from contextlib import closing

from sentry.state import DELAYS, GROUP_WINDOW, RETENTION, Job, Store
from sentry.wyze import Event


def test_upgrade(tmp_path):
    path = tmp_path / "legacy"
    # Simulate a pending text alert queued by the previous release.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE events (
                id TEXT PRIMARY KEY, camera TEXT, ts INTEGER, alert INTEGER,
                status TEXT DEFAULT 'pending', due INTEGER DEFAULT 0, retries INTEGER DEFAULT 0);
            INSERT INTO events (id,camera,ts,alert,status) VALUES ('a','one',0,1,'person');
            CREATE TABLE alerts (
                id INTEGER PRIMARY KEY, scope TEXT, ts INTEGER, due INTEGER,
                status TEXT DEFAULT 'queued', retries INTEGER DEFAULT 0);
            INSERT INTO alerts (id,ts,due) VALUES (1,0,0);
        """)
    with closing(Store(path, 1)) as store:
        alert = store.due(1)
        assert alert.cameras == ("one",)
        assert store.preview(alert) is None
        store.sent(alert, 1)
    with closing(Store(path, 2)) as store:
        assert store.due(2) is None
        store.ingest([Event("b", "two", 2, "private-url")], 2)
        job = store.pending(2)
        store.resolve(job, "person", 2, second=0.15)
        assert store.preview(store.due(2)) == (job, 0.15)
        assert "private-url" not in "\n".join(store.db.iterdump())


def grouped(path):
    jobs = [Job("b", "two", 2), Job("c", "three", 1), Job("a", "one", 1)]
    with closing(Store(path, 0)) as store:
        store.ingest([Event(*job, "clip") for job in jobs], 2)
        # The earlier events arrive later. ID breaks the tie.
        ids = {
            store.resolve(job, "person", 2, "outside", second)
            for job, second in zip(jobs, [1.5, 2.5, 0.5], strict=True)
        }
        assert store.resolve(jobs[2], "person", 2, "outside", 3.5) is None
    return jobs[2], ids


def test_group_selection(tmp_path):
    path = tmp_path / "queue"
    first, ids = grouped(path)
    now = 2 + GROUP_WINDOW
    with closing(Store(path, now)) as store:
        alert = store.due(now)
        assert ids == {alert.id}
        assert store.preview(alert) == (first, 0.5)
        assert store.retry(alert, now)
    now += DELAYS[0]
    with closing(Store(path, now)) as store:
        alert = store.due(now)
        assert store.preview(alert) == (first, 0.5)
        store.sent(alert, now)
        store.ingest([], now + RETENTION)
        assert store.preview(alert) is None


def test_restart_while_fetching(tmp_path):
    path = tmp_path / "interrupted"
    job, _ = grouped(path)
    now = 2 + GROUP_WINDOW
    with closing(Store(path, now)) as store:
        alert = store.due(now, claim=False)
        assert store.preview(alert) == (job, 0.5)
    # A crash before the Telegram request must not lose an unsent alert.
    with closing(Store(path, now)) as store:
        assert store.due(now, claim=False) == alert
        assert store.claim(alert, now)
        assert not store.claim(alert, now)
        assert store.due(now) is None
