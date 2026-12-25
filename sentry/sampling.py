"""Sample event frames in one sequential pass."""

import cv2 as cv
import numpy as np

_TIMES = (0.15, 0.5, 1.5, 2.5, 4.5, 7.5, 9.5, 11.5)


def _gray(frame):
    thumb = cv.resize(frame, (240, 135), interpolation=cv.INTER_AREA)
    return cv.cvtColor(thumb, cv.COLOR_BGR2GRAY)


def _crop(frame, before):
    """Center a 320px crop on the median changed pixel or the image center."""
    y, x = np.where(cv.absdiff(_gray(frame), before) > 22)
    h, w = frame.shape[:2]
    cx = np.median(x) * w / 240 if x.size else w // 2
    cy = np.median(y) * h / 135 if y.size else h // 2
    left = max(0, min(int(cx) - 160, w - 320))
    top = max(0, min(int(cy) - 160, h - 320))
    return frame[top : top + 320, left : left + 320]


def _targets(video):
    # Reject invalid fps before deriving the frame budget from media metadata.
    fps = video.get(cv.CAP_PROP_FPS)
    if not video.isOpened() or not 2 <= fps <= 120:
        raise ValueError("Unreadable clip or unexpected frame rate")
    targets = {round(t * fps): t for t in _TIMES}
    previous = round(9.5 * fps) - round(0.25 * fps)
    return targets, previous


def _decode(video):
    targets, previous = _targets(video)
    for i in range(max(targets) + 1):
        if not video.grab():
            break
        if i not in targets and i != previous:
            continue
        ok, frame = video.retrieve()
        if not ok:
            raise ValueError("Failed to decode sample")
        yield i, previous, targets.get(i), frame


def samples(video):
    # Retain only a tiny grayscale reference for the late motion crop.
    for i, previous, t, frame in _decode(video):
        if i == previous:
            before = _gray(frame)
        if t is not None:
            yield t, _crop(frame, before) if t == 9.5 else frame
