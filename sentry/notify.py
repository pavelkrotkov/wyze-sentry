"""Text and in-memory JPEGs for a single preconfigured private Telegram chat."""

from datetime import datetime
from zoneinfo import ZoneInfo

import requests


class Rejected(Exception):
    """Explicit Telegram refusal. Ambiguous sends must never be retried blindly."""


def message(alert, zone, source=None):
    local = datetime.fromtimestamp(alert.ts / 1000, ZoneInfo(zone))
    names = ", ".join(" ".join(name.split()) for name in alert.cameras)
    if not source:
        names += "\nPhoto unavailable"
    elif len(alert.cameras) > 1:
        names += "\nPhoto · " + " ".join(source.split())
    return f"Person detected · {local:%H:%M:%S %Z}\n{names}"


def _payload(ident, text, photo):
    data = {"chat_id": ident}
    if photo is not None:
        if not isinstance(photo, bytes) or not photo:
            raise ValueError("Expected JPEG bytes")
        # Telegram accepts a file upload and caption in one request. Avoid
        # duplicate notifications and keep the media out of URLs and files.
        data.update(caption=(text or "")[:1024], protect_content="true")
        files = {"photo": ("event.jpg", photo, "image/jpeg")}
        return "sendPhoto", {"data": data, "files": files}
    if text:
        data.update(
            text=text, link_preview_options={"is_disabled": True}, protect_content=True
        )
        return "sendMessage", {"json": data}
    return "getChat", {"json": data}


def telegram(config, text=None, photo=None):
    ident = int(config["TELEGRAM_CHAT_ID"])
    if ident <= 0:
        raise ValueError("Private chat required")
    method, payload = _payload(ident, text, photo)
    token = config["TELEGRAM_BOT_TOKEN"]
    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        **payload,
        timeout=(5, 15),
        allow_redirects=False,
    )
    return _receipt(response, ident, method)


def _receipt(response, ident, method):
    # Only an explicit refusal makes a retry safe.
    body = response.json()
    if body.get("ok") is False and 400 <= response.status_code < 500:
        raise Rejected()
    response.raise_for_status()
    if body.get("ok") is not True:
        raise ValueError("Invalid receipt")
    result = body["result"]
    chat = result if method == "getChat" else result["chat"]
    if chat["type"] != "private" or chat["id"] != ident:
        raise ValueError("Unexpected recipient")
    return _confirmation(result, method, ident)


def _confirmation(result, method, ident):
    if method == "getChat":
        return ident
    # Telegram returns photo sizes. Never accept a text-only receipt for a photo.
    sizes = result.get("photo")
    if method == "sendPhoto" and not (
        isinstance(sizes, list) and sizes and sizes[0].get("file_id")
    ):
        raise ValueError("Missing photo receipt")
    return result["message_id"]
