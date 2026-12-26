"""Boxes in the videos of a real 1.6.1 install stay on the pictures they were drawn on.

``tests/v161/videos.zip`` was made by running 1.6.1 (see ``tests/v161/generate_videos.py``).
"""

from __future__ import annotations

import json
import zipfile
from bisect import bisect_right
from pathlib import Path

import pytest
from alembic import command
from numbered_clips import FRAMES, RATE, TIMES
from v161.unpacked import HEAD_OF_THE_BETA, HERE, ask, database_of, unpack

from visiofirm.db.engine import create
from visiofirm.db.schema import _config

with zipfile.ZipFile(HERE / "videos.zip") as _install:
    EXPECTED = json.loads(_install.read("expected.json"))
SHOWN = {"steady.mp4": [n / RATE for n in range(FRAMES)], "varying.mp4": TIMES}


@pytest.fixture(scope="module", params=["1.6.1", "beta"])
def answers(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """What this version makes of it, upgraded from 1.6.1 at once or by way of the beta."""
    cache: Path = unpack("videos.zip", tmp_path_factory.mktemp("videos"))
    with database_of(cache) as url:
        if request.param == "beta":
            beta, config = create(url), _config()
            config.attributes["connection"] = beta
            command.upgrade(config, HEAD_OF_THE_BETA)
            beta.dispose()
        return ask("look_at_videos.py", cache, url, EXPECTED["key"])


@pytest.mark.parametrize("measured", [False, True])
@pytest.mark.parametrize("video", ["steady.mp4", "varying.mp4"])
def test_every_box_is_on_the_picture_it_was_drawn_on(answers: dict, video: str, measured: bool) -> None:
    drawn_on = EXPECTED["drawn_on"][video]
    pictures = list(drawn_on.values())
    assert (pictures == list(range(FRAMES))) == (video == "steady.mp4")
    look = answers["looks"][measured]

    # On the page, which goes to the time it is given.
    frames = look["listed"][video]
    assert [bisect_right(SHOWN[video], frame["seek_to"]) - 1 for frame in frames] == pictures
    # In an export, for a tracker and for an agent.
    drawn = {
        str(picture): picture for picture in pictures
    }  # an export names a picture by its place in the file
    every = {str(picture): picture for picture in range(FRAMES)}
    assert look["exported"][video] == {
        "COCO_SEG_VIDEO": drawn,
        "MASK_SEQUENCE": drawn,
        "MASK_VIDEO": every,
    }
    assert look["read"][video] == {"tracked": pictures[13:], "seen": pictures}


def test_the_upgrade_measures_nothing_and_the_first_export_does(answers: dict) -> None:
    before, after, again = answers["kept"]
    assert before == {"steady.mp4": [[], None], "varying.mp4": [[], None]}
    assert after == again == {"steady.mp4": [[], []], "varying.mp4": [[], pytest.approx(TIMES, abs=1e-6)]}
