"""Only text to a single preconfigured private Telegram chat."""

from datetime import datetime
from zoneinfo import ZoneInfo

import requests


class Rejected(Exception):
    """Explicit Telegram refusal. Ambiguous sends must never be retried blindly."""


def message(alert, zone):
    local = datetime.fromtimestamp(alert.ts / 1000, ZoneInfo(zone))
    names = ", ".join(" ".join(name.split()) for name in alert.cameras)
    return f"Person detected · {local:%H:%M:%S %Z}\n{names}"


def telegram(config, text=None):
    ident = int(config["TELEGRAM_CHAT_ID"])
    if ident <= 0:
        raise ValueError("Private chat required")
    payload = {"chat_id": ident}
    method = "getChat"
    if text:
        payload.update(
            text=text, link_preview_options={"is_disabled": True}, protect_content=True
        )
        method = "sendMessage"
    token = config["TELEGRAM_BOT_TOKEN"]
    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        json=payload,
        timeout=(5, 15),
        allow_redirects=False,
    )
    return _receipt(response, ident, text)


def _receipt(response, ident, text):
    # Only an explicit refusal makes a retry safe.
    body = response.json()
    if body.get("ok") is False and 400 <= response.status_code < 500:
        raise Rejected()
    response.raise_for_status()
    result = body["result"]
    chat = result["chat"] if text else result
    if chat["type"] != "private" or chat["id"] != ident:
        raise ValueError("Unexpected recipient")
    return result["message_id"] if text else ident
