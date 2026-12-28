"""Regression tests for early exits, frame sampling and review routing."""

from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from sentry import detectors, sampling, vision


@pytest.fixture
def video(monkeypatch):
    capture = Mock()
    capture.get.return_value = 10.0
    capture.retrieve.return_value = True, np.zeros((360, 640, 3), np.uint8)
    monkeypatch.setattr(vision.cv, "VideoCapture", lambda path, backend: capture)
    for name in ("nano", "ssd", "small"):
        monkeypatch.setattr(detectors, name, Mock(return_value=(0, 0)))
    return capture


@pytest.mark.parametrize(
    "scores, expected",
    [
        ((0.5, 0.8), ("v5", 0.5, 0.5)),
        ((0.01, 0.15), ("car_review", 0.15, 0.5)),
        ((0.15, 0.12), ("review", 0.15, "")),
        ((0.12, 0.14), ("skip", 0.14, "")),
    ],
)
def test_routes(video, scores, expected):
    detectors.nano.return_value = scores
    assert vision.analyze("clip", 0.15, Path()) == expected
    video.release.assert_called_once()
    if expected[2]:
        # Stop immediately, before the rest of the video is decoded.
        assert video.grab.call_count == 6
        detectors.ssd.assert_not_called()


def test_full_pass(video):
    detectors.small.side_effect = [(0, 0), (0, 0), (0.8, 0)]
    assert vision.analyze("clip", 0.2, Path()) == ("crop", 0.8, 9.5)
    assert video.retrieve.call_count == 9
    assert detectors.nano.call_count == 5
    assert detectors.ssd.call_count == 7
    assert [c.args[2] for c in detectors.small.call_args_list] == [192, 192, 320]
    assert detectors.small.call_args.args[1].shape == (320, 320, 3)


def test_motion_crop_at_edge():
    frame = np.zeros((360, 640, 3), np.uint8)
    before = sampling._gray(frame)
    frame[-16:, -16:] = 255
    crop = sampling._crop(frame, before)
    np.testing.assert_array_equal(crop, frame[-320:, -320:])


def test_bad_scores(video):
    detectors.nano.return_value = (float("nan"), 0.9)
    with pytest.raises(ValueError, match="score"):
        vision.analyze("clip", 0.2, Path())
    video.release.assert_called_once()


def test_bad_clip(video):
    video.grab.return_value = False
    with pytest.raises(ValueError, match="Too few"):
        vision.analyze("clip", 0.2, Path())
    video.release.assert_called_once()


@pytest.mark.parametrize("second", [(0.5, 0), (0, 0.5)])
def test_confirmed_first_frame(video, second):
    detectors.nano.side_effect = [(0.7, 0), second]
    # The attachment must show the person, even if the next hit is a car.
    assert vision.analyze("clip", 0.15, Path()) == ("v5", 0.7, 0.5)
    assert video.grab.call_count == 16
    video.release.assert_called_once()
    detectors.ssd.assert_not_called()


def test_repeated_timestamp_needs_review(video):
    # A second model sees the same frame. Another frame is below 0.50.
    detectors.nano.side_effect = [(0.9, 0), (0, 0.49)] + [(0, 0)] * 3
    detectors.small.side_effect = [(0.8, 0), (0, 0), (0, 0)]
    assert vision.analyze("clip", 0.15, Path()) == ("review", 0.9, 0.5)
    video.release.assert_called_once()


def test_late_confirmation(video):
    detectors.nano.side_effect = [(0, 0)] * 4 + [(0.78, 0)]
    detectors.small.side_effect = [(0, 0), (0, 0), (0.5, 0)]
    assert vision.analyze("clip", 0.5, Path()) == ("late", 0.78, 11.5)
