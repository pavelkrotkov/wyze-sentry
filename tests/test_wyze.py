import os
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
import requests

from sentry import wyze
from sentry.wyze_media import _download

URL = "https://prod-sight-safe-auth.wyze.com/clip?signed=secret"


def item(key, ts):
    return {
        "event_id": key,
        "event_ts": ts,
        "device_mac": "cam",
        "file_list": [{"type": 1, "url": "photo"}],
    }


def test_inclusive_pagination(monkeypatch):
    # Two cameras may trigger at the same millisecond spanning two pages.
    monkeypatch.setattr(wyze, "PAGE_SIZE", 3)
    client = wyze.Client()
    newest = item(4, 3)
    newest["file_list"].append({"type": 2, "url": URL})
    client._call = Mock(
        side_effect=[
            {"device_list": [{"mac": "cam", "nickname": "Front"}]},
            {"event_list": [newest, item(3, 2), item(2, 2)]},
            {"event_list": [item(3, 2), item(2, 2), item(1, 1)]},
            {"event_list": [item(1, 1)]},
        ]
    )
    events = list(client.events(1, 3))
    assert [e.id for e in events] == ["4", "3", "2", "1"]
    assert events[0] == wyze.Event("4", "Front", 3, URL)
    assert events[1].url is None
    assert "secret" not in repr(events)
    # The final page exercises the one-millisecond URL refresh window.
    assert client._call.call_args.kwargs["begin_time"] == 0
    assert client._call.call_args.kwargs["end_time"] == 2


def test_stalled_page(monkeypatch):
    client = wyze.Client()
    client.token = "token"
    client.names = {"cam": "Front"}
    monkeypatch.setattr(client, "_page", lambda *_: [item(1, 10)] * wyze.PAGE_SIZE)
    with pytest.raises(RuntimeError, match="stalled"):
        list(client.events(0, 10))


def test_reauth(monkeypatch):
    for key in ("EMAIL", "PASSWORD", "API_KEY", "KEY_ID"):
        monkeypatch.setenv("WYZE_" + key, "example")
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    post.return_value.status_code = 200
    # Simulate an expired token between login and device lookup.
    post.return_value.json.side_effect = [
        {"access_token": "a"},
        {"code": 2001},
        {"access_token": "b"},
        {"code": 1, "data": {"device_list": []}},
        {"code": 1, "data": {"event_list": []}},
    ]
    client = wyze.Client()
    with pytest.raises(RuntimeError):
        list(client.events(1, 2))
    assert not list(client.events(1, 2))
    assert post.call_args.kwargs["json"]["access_token"] == "b"
    assert post.call_args_list[0].kwargs["json"]["password"] != "example"
    assert not post.call_args_list[0].kwargs["allow_redirects"]


@pytest.mark.parametrize(
    "url", [URL.replace("https", "http"), URL.replace(".com/", ".com@invalid/")]
)
def test_reject_untrusted_media(url, monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda *_a, **_k: pytest.fail("unexpected download")
    )
    with pytest.raises(ValueError):
        _download(url, None)


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="requires Linux")
def test_clip_cleanup(monkeypatch):
    get = MagicMock()
    monkeypatch.setattr(requests, "get", get)
    response = get.return_value.__enter__.return_value
    response.status_code = 200
    response.is_redirect = False
    response.iter_content.return_value = [b"clip"]
    # Even a failed inference must release the last file descriptor.
    with pytest.raises(RuntimeError, match="consumer"), wyze.Client.media(URL) as path:
        assert Path(path).read_bytes() == b"clip"
        raise RuntimeError("consumer error")
    assert not Path(path).exists()
    assert not get.call_args.kwargs["allow_redirects"]


def test_redirects(monkeypatch):
    get = MagicMock()
    monkeypatch.setattr(requests, "get", get)
    response = get.return_value.__enter__.return_value
    response.is_redirect = True
    response.headers = {"Location": "https://unrelated.example/test"}
    with pytest.raises(ValueError):
        _download(URL, None)
    assert get.call_count == 1
    response.headers = {"Location": "https://c6usw2.blob.core.windows.net/test"}
    response.status_code = 301
    # Even an allowlisted host cannot redirect again.
    with pytest.raises(RuntimeError):
        _download(URL, None)
    assert get.call_count == 3
