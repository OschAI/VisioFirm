"""CVAT holds a shape of a track until the next one: a track that ends, or is away, says so in its file."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from conftest import ensure_organisation
from numbered_clips import FRAMES, steady

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.exporter import VFExporter
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.media.probing import read_video

STEP = 5


def _project(root: Path, *, sampled: bool) -> tuple[ProjectRepository, int]:
    folder = root / f"Ends{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    clip = root / "clip.mp4"
    read = read_video(clip if clip.exists() else steady(clip))
    assert read is not None
    video_id = repo.videos.add(*read)
    assert video_id is not None
    repo.videos.register_frames(video_id, target_fps=read[0].fps / STEP if sampled else read[0].fps)
    return repo, video_id


def _draw(repo: ProjectRepository, video_id: int, frames: list[int]) -> None:
    track = repo.tracks.create(video_id, "car").track_id
    for number in frames:
        drawn = Annotation("car", AnnotationKind.RECT, box=BBox(number, 5, 20, 20), track_id=track)
        repo.annotations.replace(
            repo.videos.frame_image_id(video_id, number), [drawn], user_id=None, mark_reviewed=False
        )


def _written(repo: ProjectRepository, folder: Path) -> list[tuple[int, str]]:
    """Each shape of the only track by its frame, and whether the track is gone there."""
    folder.mkdir()
    with zipfile.ZipFile(VFExporter(project=repo, path=str(folder), format="CVAT_XML").export()) as archive:
        archive.extractall(folder)
    [file] = folder.glob("annotations/*.xml")
    [track] = ET.parse(file).getroot().iterfind("track")
    return [(int(box.get("frame", "")), box.get("outside", "")) for box in track.iterfind("box")]


@pytest.mark.parametrize(
    ("sampled", "drawn", "gone"),
    [
        (False, [2, 3], [4]),  # it ends
        (False, [2, 3, 7, 8], [4, 9]),  # and is away for a while
        (False, [FRAMES - 2, FRAMES - 1], []),  # the video ends with it
        (True, [0, STEP, 2 * STEP], [3 * STEP]),  # frames that nobody was asked for are no gap
        (True, [0, 2 * STEP], [STEP, 3 * STEP]),
    ],
)
def test_a_track_says_where_it_is_not_and_gains_no_box_from_it(
    tmp_path: Path, sampled: bool, drawn: list[int], gone: list[int]
) -> None:
    repo, video_id = _project(tmp_path, sampled=sampled)
    _draw(repo, video_id, drawn)
    shapes = _written(repo, tmp_path / "out")
    assert shapes == sorted([*((n, "0") for n in drawn), *((n, "1") for n in gone)])

    again, copy_id = _project(tmp_path, sampled=sampled)
    import_annotations(again, tmp_path / "out")
    assert sorted(number for number, held in again.videos.annotations(copy_id).items() if held) == drawn


def test_a_skeleton_with_every_joint_outside_is_not_there(tmp_path: Path) -> None:
    """As CVAT writes the end of its track: the skeleton itself says nothing."""
    from visiofirm.services.imports.cvat import _is_outside

    joint = '<points label="a" outside="{}" occluded="0" keyframe="1" points="1,2"/>'
    ends = ET.fromstring(f'<skeleton frame="4">{joint.format(1)}{joint.format(1)}</skeleton>')
    stays = ET.fromstring(f'<skeleton frame="4">{joint.format(1)}{joint.format(0)}</skeleton>')
    assert _is_outside(ends) and not _is_outside(stays)
