"""Where another package's OpenCV took the place of VisioFirm's: what is said, and what goes on working."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest

from visiofirm import cli
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.meta import tracking_methods
from visiofirm.errors import ValidationFailed
from visiofirm.inference import opencv_build
from visiofirm.inference.tracking import opencv
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.services import server_info

GONE = ["csrt", "medianflow", "kcf", "mosse", "boosting", "tld"]


@pytest.fixture
def replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    """The trackers of ``opencv-python``: MIL alone."""
    monkeypatch.setattr(opencv, "OPENCV_TRACKERS", {"mil": opencv.OPENCV_TRACKERS["mil"]})


def _installer(monkeypatch: pytest.MonkeyPatch, *, pip: bool) -> None:
    monkeypatch.setattr(opencv_build.importlib.util, "find_spec", lambda name: object() if pip else None)


def test_the_command_is_for_the_installer_there_is(monkeypatch: pytest.MonkeyPatch) -> None:
    _installer(monkeypatch, pip=True)
    build = "opencv-contrib-python-headless"
    assert opencv_build.repair_command() == f"pip install --force-reinstall --no-deps {build}"
    named = f'"/my env/python" -m pip install --force-reinstall --no-deps {build}'
    assert opencv_build.repair_command("/my env/python") == named
    _installer(monkeypatch, pip=False)
    assert opencv_build.repair_command() == f"uv pip install --reinstall --no-deps {build}"
    named = f"uv pip install --python /env/python --reinstall --no-deps {build}"
    assert opencv_build.repair_command("/env/python") == named


def test_the_api_says_which_are_missing_and_why(replaced: None) -> None:
    found = server_info.tracking_options()
    assert (found.opencv_trackers, found.opencv_missing) == (["mil"], GONE)
    assert found.opencv_hint == opencv_build.repair_command()
    told = tracking_methods(None, Arguments({})).data
    assert told["opencv_missing"] == GONE and told["opencv_hint"] == found.opencv_hint


def test_nothing_is_said_where_all_are_there() -> None:
    found = server_info.tracking_options()
    assert (found.opencv_missing, found.opencv_hint) == ([], None)
    assert "opencv_missing" not in tracking_methods(None, Arguments({})).data


def test_without_a_name_the_best_there_is_tracks(replaced: None) -> None:
    assert TrackSettings().origin == "tracker:mil"
    with pytest.raises(ValidationFailed) as refused:
        opencv.opencv_tracker("csrt")
    assert refused.value.context["hint"] == opencv_build.repair_command()


def test_csrt_is_the_best_of_a_full_build() -> None:
    assert TrackSettings().origin == "tracker:csrt"
    with pytest.raises(ValidationFailed) as refused:
        opencv.opencv_tracker("nope")
    assert "hint" not in refused.value.context


def test_doctor_names_the_command(replaced: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["doctor"]) == 0
    said = capsys.readouterr().out
    assert "the video trackers csrt, medianflow, kcf, mosse, boosting, tld are missing" in said
    assert f"Bring them back with: {opencv_build.repair_here()}" in said


def test_doctor_is_silent_about_a_full_build(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["doctor"]) == 0
    assert "Another package replaced" not in capsys.readouterr().out


def test_an_opencv_that_does_not_load_is_told_with_the_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """As ``opencv-python`` on a Linux without a desktop, where no command starts."""

    class Unloadable(ModuleType):
        def __getattr__(self, name: str) -> object:
            raise ImportError(
                "libxcb.so.1: cannot open shared object file", name="cv2", path=str(Path("cv2"))
            )

    monkeypatch.setitem(sys.modules, "visiofirm.cli", Unloadable("visiofirm.cli"))
    assert cli.main(["doctor"]) == 1
    said = capsys.readouterr().err
    assert "libxcb.so.1" in said and opencv_build.repair_here() in said
