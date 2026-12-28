"""Bounded, anonymous Linux clip storage for OpenCV."""

import os
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import requests

MEDIA_HOSTS = {"prod-sight-safe-auth.wyze.com", "c-t-usw2.s3.us-west-2.amazonaws.com"}


STORAGE = {
    "c6usw2.blob.core.windows.net",
    "c12usw2.blob.core.windows.net",
    "cpl-t-usw2.s3.us-west-2.amazonaws.com",
    "c-t-usw2.s3.us-west-2.amazonaws.com",
}


def _download(url, output, redirected=False):
    # Signed URLs authorize only this request. Follow one verified storage hop using a fresh request.
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in (
        STORAGE if redirected else MEDIA_HOSTS
    ):
        raise ValueError("Untrusted clip URL")
    with requests.get(
        url,
        headers={"User-Agent": "okhttp/4.9.3"},
        stream=True,
        timeout=15,
        allow_redirects=False,
    ) as response:
        if not redirected and response.is_redirect:
            return _download(response.headers["Location"], output, True)
        if response.status_code != 200:
            raise RuntimeError(f"Clip unavailable (HTTP {response.status_code})")
        _copy(response, output)


def _copy(response, output):
    deadline = time.monotonic() + 45
    for chunk in response.iter_content(65536):
        if time.monotonic() > deadline:
            raise TimeoutError("Clip download timed out")
        if output.tell() + len(chunk) > 32 * 1024**2:
            raise ValueError("Oversized clip")
        output.write(chunk)
    if not output.tell():
        raise ValueError("Empty clip")
    output.flush()


@contextmanager
def media(url):
    with os.fdopen(os.memfd_create("clip"), "wb") as output:
        try:
            _download(url, output)
        except requests.RequestException:
            raise RuntimeError("Clip download failed") from None
        yield f"/proc/self/fd/{output.fileno()}"
