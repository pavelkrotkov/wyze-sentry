from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from sentry import cloud, notify, worker
from sentry.state import Store
from sentry.wyze import Client, Event


def test_sound():
    # A shared account can mix cameras where sounds matter with cameras
    # that should only alert on visual motion.
    event = Client()._event(
        {"event_ts": 1, "event_id": "1", "device_mac": "a", "event_value": 2}
    )
    assert event.sound
    assert (
        worker.classify({"IGNORE_SOUND": ["Unknown camera"]}, None, event)[0] == "sound"
    )
    assert worker.classify({}, None, event)[0] == "thumbnail"


@pytest.mark.parametrize("restart", [False, True, None])
def test_worker_photo(monkeypatch, restart):
    store = Store(":memory:", 0)
    cfg = {"TZ": "UTC", "OUTDOOR": [], "SENSITIVE": []}
    client = Mock()
    client.media.return_value = nullcontext("clip")
    client.events.return_value = [Event("1", "one", 1, "url")]
    w = worker.Worker(cfg, client, store)
    monkeypatch.setattr(worker, "now", lambda: 10)
    monkeypatch.setattr(worker.vision, "analyze", lambda *_: ("car_review", 0.95, 0.5))
    monkeypatch.setattr(cloud, "review", Mock(return_value=3.5))
    monkeypatch.setattr(cloud, "screenshot", Mock(return_value=b"person"))
    monkeypatch.setattr(notify, "telegram", Mock())
    # Exercise a working cache, a new worker with no cache, and an
    # unavailable JPEG on both the first decode and the recovery attempt.
    if restart is None:
        cloud.screenshot.side_effect = OSError()
    w.poll()
    w.step()
    if restart:
        w = worker.Worker(cfg, client, store)
    w.step()
    cloud.review.assert_called_once()
    cloud.screenshot.assert_called_with("clip", 3.5)
    check_delivery(restart)
    assert store.due(10) is None
    store.close()


def test_local_frame(monkeypatch):
    client = Mock()
    client.media.return_value = nullcontext("clip")
    monkeypatch.setattr(worker.vision, "analyze", lambda *_: ("v5", 0.88, 1.5))
    monkeypatch.setattr(cloud, "screenshot", lambda _, second: str(second).encode())
    assert worker.classify(
        {"SENSITIVE": []}, client, Event("a", "camera", 1, "url")
    ) == ("person", 1.5, b"1.5")


def check_delivery(restart):
    if restart is None:
        assert "Photo unavailable" in notify.telegram.call_args.args[1]
        assert notify.telegram.call_args.args[-1] is None
    else:
        assert cloud.screenshot.call_count == 1 + restart
        assert notify.telegram.call_args.args[-1] == b"person"
