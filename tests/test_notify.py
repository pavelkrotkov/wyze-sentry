from unittest.mock import Mock

import pytest
import requests

from sentry import notify

CONFIG = {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_CHAT_ID": "42"}
PHOTO = b"\xff\xd8synthetic\xff\xd9"


@pytest.fixture
def post(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests, "post", send)
    send.return_value.status_code = 200
    send.return_value.json.return_value = {
        "ok": True,
        "result": {
            "chat": {"id": 42, "type": "private"},
            "message_id": 7,
            "photo": [{"file_id": "example"}],
        },
    }
    return send


def test_photo(post):
    assert notify.telegram(CONFIG, "test", PHOTO) == 7
    post.assert_called_once()
    assert post.call_args.args[0].endswith("/sendPhoto")
    kwargs = post.call_args.kwargs
    assert kwargs["files"] == {"photo": ("event.jpg", PHOTO, "image/jpeg")}
    assert kwargs["data"] == {
        "chat_id": 42,
        "caption": "test",
        "protect_content": "true",
    }
    assert not kwargs["allow_redirects"]


def test_recipient_preflight(post):
    # Reject group IDs before the request can include an image.
    with pytest.raises(ValueError):
        notify.telegram({**CONFIG, "TELEGRAM_CHAT_ID": "-42"}, "test", PHOTO)
    post.assert_not_called()
    post.return_value.json.return_value["result"] = {"id": 42, "type": "private"}
    assert notify.telegram(CONFIG) == 42
    assert post.call_args.args[0].endswith("/getChat")


@pytest.mark.parametrize(
    "change",
    [
        {"photo": []},
        {"photo": [{}]},
        {"chat": {"type": "private", "id": 43}},
        {"chat": {"type": "group", "id": 42}},
    ],
)
def test_ambiguous_photo(post, change):
    post.return_value.json.return_value["result"].update(change)
    with pytest.raises(ValueError):
        notify.telegram(CONFIG, "test", PHOTO)
    post.assert_called_once()


def test_refusal(post):
    post.return_value.status_code = 429
    post.return_value.json.return_value = {"ok": False}
    with pytest.raises(notify.Rejected):
        notify.telegram(CONFIG, "test", PHOTO)
