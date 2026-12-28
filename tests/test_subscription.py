import json
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from sentry import subscription as sub


@pytest.mark.parametrize(
    "frame,evidence",
    [(True, "x"), (3, "a b c d"), (1, ""), (0, "unexpected"), (-1, "x"), (1, "yes")],
)
def test_invalid(frame, evidence):
    with pytest.raises(ValueError):
        sub.selected({"frame": frame, "evidence": evidence}, 2)


def test_selection():
    assert sub.selected({"frame": 0, "evidence": ""}, 3) is None
    assert sub.selected({"frame": 1, "evidence": "a person walking left"}, 3) == 0
    with pytest.raises(ValueError):
        sub.parse('{"type":"turn.failed"}')


def test_login(monkeypatch):
    # A negative status line contains the same substring as a positive one.
    fake = Mock(return_value=Mock(stdout="Not logged in using ChatGPT", stderr=""))
    monkeypatch.setattr(sub.subprocess, "run", fake)
    with pytest.raises(RuntimeError):
        sub.preflight()
    fake.return_value.stderr = "  Logged in using ChatGPT  "
    fake.return_value.stdout = ""
    sub.preflight()


@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="Linux only")
def test_protected_command(monkeypatch):
    # Keep credentials away from the CLI even if the calling process
    # has keys for other integrations. Check lifetime of both descriptors.
    paths = []

    def run(cmd, **kw):
        if "login" in cmd:
            return Mock(stdout="", stderr="Logged in using ChatGPT\n")
        paths.extend(Path(cmd[i + 1]) for i, k in enumerate(cmd) if k == "-i")
        assert [p.read_bytes() for p in paths] == [b"one", b"two"]
        assert not set(kw["env"]).intersection(
            ["OPENAI_API_KEY", "CODEX_API_KEY", "WYZE_PASSWORD"]
        )
        assert (
            "--ephemeral" in cmd
            and "read-only" in cmd
            and 'forced_login_method="chatgpt"' in cmd
        )
        answer = json.dumps({"frame": 2, "evidence": "a person at left"})
        message = {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": answer},
        }
        return Mock(
            stdout=json.dumps(message)
            + '\n{"type":"turn.completed","usage":{"output_tokens":15}}'
        )

    monkeypatch.setattr(sub.subprocess, "run", run)
    assert sub.review([b"one", b"two"]) == 1
    assert not any(p.exists() for p in paths)
