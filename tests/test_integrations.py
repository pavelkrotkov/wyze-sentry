from unittest.mock import Mock

import pytest
import requests

from sentry import cloud, notify
from sentry.__main__ import main


def test_private_before_send(monkeypatch):
    config = {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_CHAT_ID": "42"}
    monkeypatch.setattr("sentry.__main__.load", lambda: config)
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    post.return_value.json.return_value = {
        "ok": True,
        "result": {"type": "group", "id": 42},
    }
    with pytest.raises(ValueError):
        main(["--test"])
    assert post.call_count == 1
    assert post.call_args.args[0].endswith("/getChat")


def test_text_receipt(monkeypatch):
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    chat = {"id": 42, "type": "private"}
    post.return_value.json.return_value = {
        "ok": True,
        "result": {"chat": chat, "message_id": 7},
    }
    assert (
        notify.telegram(
            {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_CHAT_ID": "42"}, "test"
        )
        == 7
    )
    assert post.call_args.kwargs["json"]["protect_content"]
    assert not post.call_args.kwargs["allow_redirects"]


def test_selection(monkeypatch):
    frames = [b"early", b"person", b"late"]
    monkeypatch.setattr(cloud, "frames", lambda *_: frames)
    monkeypatch.setattr(
        cloud.subscription, "review", lambda pics: pics.index(b"person")
    )
    # The optional trigger at 0.15s shifts all later frame indices.
    assert cloud.review("unused", 0.15) == 0.5
    assert cloud.review("unused", 0.5) == 1.5
    monkeypatch.setattr(cloud.subscription, "review", lambda *_: None)
    assert cloud.review("unused", "") is None
