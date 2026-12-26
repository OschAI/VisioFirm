"""The installed OpenCV must be the contrib build.

docTR and ``ultralytics`` declare a hard dependency on ``opencv-python``, RapidOCR on
``opencv-python-headless``.  Those wheels and ``opencv-contrib-python-headless`` unpack into the *same* ``cv2``
directory, so whichever pip installs last wins -- and the non-contrib build has
no tracking module.  Object tracking then fails at runtime with
``AttributeError: module 'cv2' has no attribute 'TrackerCSRT_create'``, far from
the cause.

Install order is therefore load-bearing: the contrib build goes last.  The
Dockerfile does that explicitly; this test fails loudly if an environment ends
up the other way round.
"""

from __future__ import annotations

import pytest

cv2 = pytest.importorskip("cv2", reason="inference extra not installed")

TRACKERS = ("TrackerCSRT_create", "TrackerKCF_create", "TrackerMIL_create")
LEGACY_TRACKERS = (
    "TrackerBoosting_create",
    "TrackerMedianFlow_create",
    "TrackerTLD_create",
    "TrackerMOSSE_create",
)


@pytest.mark.parametrize("name", TRACKERS)
def test_contrib_trackers_are_available(name: str) -> None:
    assert hasattr(cv2, name), (
        f"cv2.{name} missing -- the non-contrib opencv-python build is shadowing "
        "opencv-contrib-python-headless; `visiofirm doctor` has the command that brings it back"
    )


@pytest.mark.parametrize("name", LEGACY_TRACKERS)
def test_legacy_trackers_are_available(name: str) -> None:
    assert hasattr(cv2, "legacy") and hasattr(cv2.legacy, name)


def test_a_tracker_actually_initialises() -> None:
    """hasattr is not enough: the symbol can exist and still fail to run."""
    import numpy as np

    frame = np.zeros((120, 160, 3), np.uint8)
    frame[40:80, 50:100] = 255
    tracker = cv2.TrackerCSRT_create()
    tracker.init(frame, (50, 40, 50, 40))
    found, _ = tracker.update(frame)
    assert found


def test_video_round_trip() -> None:
    import tempfile
    from pathlib import Path

    import numpy as np

    path = Path(tempfile.mkdtemp()) / "probe.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for _ in range(5):
        writer.write(np.zeros((120, 160, 3), np.uint8))
    writer.release()

    capture = cv2.VideoCapture(str(path))
    try:
        assert capture.isOpened()
        assert int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)) == 160
    finally:
        capture.release()
