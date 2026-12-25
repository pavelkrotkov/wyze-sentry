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
    post.return_value.json.return_value = {"result": {"type": "group", "id": 42}}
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


def test_review(monkeypatch):
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(cloud, "frames", lambda *_: [b"frame"])
    parts = [{"type": "output_text", "text": "YES."}]
    data = {"status": "completed", "output": [{"content": parts}]}
    post.return_value.json.return_value = data
    assert cloud.review("fake", "unused", 0.5)
    assert post.call_args.kwargs["json"]["store"] is False
    data["status"] = "incomplete"
    with pytest.raises(ValueError):
        cloud.answer(data)
