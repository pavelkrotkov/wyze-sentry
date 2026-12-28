import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

PRIVATE = Path(".private")
MODELS = PRIVATE / "models"


def load():
    path = PRIVATE / "config.json"
    _check_owner(path)
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
        "input_format;mov|protocol_whitelist;file"
    )
    return _read(path)


def _check_owner(path):
    for item in [PRIVATE, path]:
        if item.stat().st_mode & 0o077 or item.stat().st_uid != os.getuid():
            raise PermissionError("Private settings require owner-only access")


def _read(path):
    config = json.loads(path.read_text())
    ZoneInfo(config["TZ"])
    config.setdefault("IGNORE_SOUND", [])
    for name in ("SENSITIVE", "OUTDOOR", "IGNORE_SOUND"):
        if not isinstance(config[name], list):
            raise TypeError(name)
    for key in (
        "WYZE_EMAIL",
        "WYZE_PASSWORD",
        "WYZE_KEY_ID",
        "WYZE_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        if not config[key]:
            raise ValueError(key)
        if key.startswith("WYZE_"):
            os.environ[key] = config[key]
    return config
