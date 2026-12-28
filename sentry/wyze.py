"""Read Wyze cloud events. Keep session credentials and signed URLs in memory."""

import hashlib
import os
import time
import uuid
from dataclasses import dataclass, field

import requests

from .wyze_media import media

PAGE_SIZE = 20


@dataclass(frozen=True)
class Event:
    id: str
    camera: str
    ts: int
    # A signed URL grants access to the clip, so exclude it from logs.
    url: str | None = field(repr=False)
    sound: bool = False


def _now():
    return time.time_ns() // 1_000_000


def _login():
    # Required by Wyze's login protocol. Never persist this password equivalent.
    password = os.environ["WYZE_PASSWORD"]
    for _ in range(3):
        password = hashlib.md5(password.encode(), usedforsecurity=False).hexdigest()
    headers = {
        "User-Agent": "wyze-sdk-2.3.19",
        "keyid": os.environ["WYZE_KEY_ID"],
        "apikey": os.environ["WYZE_API_KEY"],
    }
    response = requests.post(
        "https://auth-prod.api.wyze.com/api/user/login",
        headers=headers,
        json={
            "email": os.environ["WYZE_EMAIL"],
            "password": password,
            "nonce": str(_now()),
        },
        timeout=15,
        allow_redirects=False,
    )
    if response.status_code != 200 or not (
        token := response.json().get("access_token")
    ):
        raise RuntimeError("Wyze login failed")
    return token


class Client:
    media = staticmethod(media)

    def __init__(self):
        self.phone_id = str(uuid.uuid4())
        self.token = None
        self.names = {}

    def _call(self, endpoint, sv, **params):
        if not self.token:
            self.token = _login()
        # The app and endpoint identifiers are public protocol constants,
        # distinct from the private developer credentials used at login.
        response = requests.post(
            f"https://api.wyzecam.com/app/v2/{endpoint}",
            json=dict(
                access_token=self.token,
                app_name="com.hualai",
                app_ver="com.hualai___2.19.14",
                app_version="2.19.14",
                phone_id=self.phone_id,
                phone_system_type="1",
                sc="a626948714654991afd3c0dbd7cdb901",
                ts=_now(),
                sv=sv,
                **params,
            ),
            timeout=15,
            allow_redirects=False,
        )
        if response.status_code == 401:
            self.token = None
        response.raise_for_status()
        result = response.json()
        if str(result["code"]) != "1":
            self.token = None  # Reauthenticate on the next poll.
            raise RuntimeError("Wyze API rejected request")
        return result["data"]

    def _page(self, start, end):
        return self._call(
            "device/get_event_list",
            "bdcb412e230049c0be0916e75022d3f3",
            device_mac_list=[],
            event_value_list=[],
            event_tag_list=[],
            event_type="1",
            begin_time=start - 1,
            end_time=end + 1,
            order_by=2,
            count=PAGE_SIZE,
        )["event_list"]

    def _event(self, item):
        camera = self.names.get(item["device_mac"]) or "Unknown camera"
        # Type 1 is a thumbnail. Preserve events without playable video.
        files = item.get("file_list") or []
        url = next(
            (f["url"] for f in files if str(f["type"]) == "2" and f.get("url")), None
        )
        return Event(
            str(item["event_id"]),
            camera,
            int(item["event_ts"]),
            url,
            str(item.get("event_value")) == "2",
        )

    def events(self, start_ms, end_ms):
        """Include both endpoints so an individual signed URL can be refreshed."""
        # Refresh camera names at login, including after token expiry.
        if not self.names or not self.token:
            devices = self._call(
                "home_page/get_object_list", "c417b62d72ee44bf933054bdca183e77"
            )
            self.names = {d["mac"]: d.get("nickname") for d in devices["device_list"]}
        seen = set()
        for item in self._items(start_ms, end_ms):
            event = self._event(item)
            if start_ms <= event.ts <= end_ms and event.id not in seen:
                seen.add(event.id)
                yield event

    def _items(self, start_ms, end_ms):
        # Wyze takes exclusive time bounds and returns newest events first.
        while start_ms <= end_ms:
            page = self._page(start_ms, end_ms)
            yield from page
            if len(page) < PAGE_SIZE:
                return
            # Re-read the boundary to avoid losing simultaneous camera events.
            oldest = min(int(item["event_ts"]) for item in page)
            # A full page in one millisecond cannot be paged safely.
            # Fail the poll so the caller does not checkpoint a partial result.
            if oldest >= end_ms:
                raise RuntimeError("Wyze pagination stalled")
            end_ms = oldest
