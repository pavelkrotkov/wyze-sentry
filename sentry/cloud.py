"""Match the decision to a full frame in the original clip."""

import subprocess

import cv2 as cv

from . import subscription


def _options(path):
    # Pass only the anonymous clip descriptor, never the parent's credentials.
    return {
        "pass_fds": (int(path.rsplit("/", 1)[1]),),
        "env": {},
        "timeout": 30,
        "stderr": subprocess.DEVNULL,
    }


def _fps(path):
    # Use the same frame clock as local inference, including for variable-rate clips.
    video = cv.VideoCapture(path, cv.CAP_FFMPEG)
    try:
        fps = video.get(cv.CAP_PROP_FPS)
    finally:
        video.release()
    if not 2 <= fps <= 120:
        raise ValueError("Invalid frame rate")
    return fps


def _extract(path, times, scale):
    fps = _fps(path)
    indices = sorted({round(t * fps) for t in times})
    selection = "+".join(f"eq(n,{i})" for i in indices)
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "2",
            "-f",
            "mov",
            "-protocol_whitelist",
            "file",
            "-i",
            path,
            "-vf",
            f"select='{selection}'{scale}",
            "-frames:v",
            str(len(indices)),
            "-fps_mode",
            "passthrough",
            "-q:v",
            "3",
            "-f",
            "mjpeg",
            "pipe:1",
        ],
        **_options(path),
    )
    # Short clips may end before the last sample.
    pics = [part + b"\xff\xd9" for part in raw.split(b"\xff\xd9")[:-1]]
    if not 1 <= len(pics) <= len(indices):
        raise ValueError("Unexpected frame count")
    return pics


def _times(hit):
    return sorted({i + 0.5 for i in range(12)} | ({hit} if hit else set()))


def frames(path, hit):
    return _extract(path, _times(hit), ",scale=640:360:flags=area")


def review(path, hit):
    index = subscription.review(frames(path, hit))
    return _times(hit)[index] if index is not None else None


def screenshot(path, second):
    # Re-decode the selected original, preserving its aspect ratio.
    return _extract(path, [second], ",scale='min(1920,iw)':-2:flags=area")[0]
