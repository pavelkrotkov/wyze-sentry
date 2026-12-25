"""Sparse, early-exit inference on a single Wyze event."""

from contextlib import closing
from pathlib import Path

import cv2 as cv

from . import detectors
from .sampling import samples


def _passes(path, models):
    # Yield the cheap first pass during decoding so hits avoid later reads.
    frames = {}
    video = cv.VideoCapture(path, cv.CAP_FFMPEG)
    try:
        for t, frame in samples(video):
            frames[t] = frame
            if t in (0.5, 1.5, 2.5, 7.5):
                yield "v5", t, detectors.nano(models, frame)
    finally:
        video.release()
    if 0.5 not in frames:
        raise ValueError("Too few frames")
    yield from _fallbacks(frames, models)


def _fallbacks(frames, models):
    # The 9.5s sample is already cropped and reserved for YOLO26.
    for t, frame in frames.items():
        if t != 9.5:
            yield "ssd", t, detectors.ssd(models, frame)
    if 11.5 in frames:
        yield "late", 11.5, detectors.nano(models, frames[11.5])
    for t in (0.5, 1.5):
        if t in frames:
            yield "small", t, detectors.small(models, frames[t], 192)
    if 9.5 in frames:
        yield "crop", 9.5, detectors.small(models, frames[9.5], 320)


def analyze(
    path: str, threshold: float, models: Path
) -> tuple[str, float, float | str]:
    """Only high-confidence people bypass review. Cars always require review."""
    if not 0 < threshold <= 0.5:
        raise ValueError("Invalid review threshold")
    cv.setNumThreads(2)
    peak = 0.0
    # Closing the generator on an early hit also releases the decoder.
    with closing(_passes(path, models)) as passes:
        for stage, second, scores in passes:
            person, car = map(float, scores)
            if not (0 <= person <= 1 and 0 <= car <= 1):
                raise ValueError("Invalid detection score")
            # A simultaneous high-confidence person takes priority over a car.
            if person >= 0.5:
                return stage, person, second
            if car >= threshold:
                return "car_review", car, second
            peak = max(peak, person, car)
    return ("review" if peak >= threshold else "skip"), peak, ""
