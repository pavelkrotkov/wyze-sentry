from contextlib import nullcontext
from unittest.mock import Mock

import pytest
import requests

from sentry import cloud, notify, worker
from sentry.policy import route, threshold
from sentry.state import RETENTION, Store
from sentry.wyze import Event


@pytest.mark.parametrize(
    "stage,score,expected",
    [
        ("v5", 0.7, "person"),
        ("late", 0.699, "review"),
        ("small", 0.99, "person"),
        ("car_review", 0.95, "review"),
        ("ssd", 0.90, "review"),
        ("crop", 0.95, "review"),
        ("skip", 0.1, "skip"),
    ],
)
def test_route(stage, score, expected):
    assert route(stage, score) == expected
    assert threshold({"SENSITIVE": ["example"]}, "example ") == 0.15


def test_delayed_upload(monkeypatch):
    store = Store(":memory:", 0)
    client = Mock()
    w = worker.Worker(
        {"SENSITIVE": [], "OUTDOOR": [], "OPENAI_API_KEY": "fake"}, client, store
    )
    client.events.return_value = [Event("1", "one", 1, None)]
    monkeypatch.setattr(worker, "now", lambda: 25000)
    w.poll()
    assert store.pending(25000) is None
    client.events.return_value = [Event("1", "one", 1, "clip")]
    client.media.return_value = nullcontext("mem")
    monkeypatch.setattr(worker.vision, "analyze", lambda *_: ("car_review", 0.99, 0.5))
    monkeypatch.setattr(cloud, "review", Mock(side_effect=TimeoutError()))
    w.poll()
    w.step()
    # Cloud outage is distinct from a negative response.
    assert store.pending(25000) is None
    assert store.pending(40000).id == "1"
    assert store.due(40000) is None
    store.close()


@pytest.mark.parametrize(
    "failure,status",
    [
        (requests.ConnectTimeout, "queued"),
        (requests.ReadTimeout, "uncertain"),
        (notify.Rejected, "queued"),
    ],
)
def test_delivery(monkeypatch, caplog, failure, status):
    store = Store(":memory:", 0)
    store.ingest([Event("1", "one", 1, "clip")], 1)
    store.resolve(store.pending(1), "person", 1)
    monkeypatch.setattr(notify, "telegram", Mock(side_effect=failure("private-token")))
    worker.deliver(store, {"TZ": "UTC"}, store.due(2))
    assert store.db.execute("SELECT status FROM alerts").fetchone() == (status,)
    assert "private-token" not in caplog.text
    store.close()


def test_group_expiry():
    store = Store(":memory:", 0)
    store.ingest([Event("1", "one", 1, "x"), Event("2", "two", 2, "y")], 2)
    for _ in range(2):
        store.resolve(store.pending(2), "person", 2, "outside")
    store.ingest([], RETENTION + 2)
    # Don't recycle an alert ID while it still has members.
    assert store.db.execute("SELECT count(*) FROM alerts").fetchone() == (1,)
    store.close()
