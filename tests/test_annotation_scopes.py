"""What a bulk change and a clearing take, and what they leave."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import select
from sqlalchemy.exc import ArgumentError

from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import run_prediction
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.services import runs
from visiofirm.services.annotating import many, proposals
from visiofirm.services.imports.project import import_annotations

DRAWN = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(4, 6, 20, 14))
GUESS = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(8, 6, 20, 14), confidence=0.4)


def _project(root: Path, preset: SetupType) -> ProjectRepository:
    folder = root / f"Scopes{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder, name=folder.name, setup_type=preset, org_id=ensure_organisation())
    repo.classes.add(["car"])
    return repo


@pytest.fixture
def images(tmp_path: Path) -> tuple[ProjectRepository, list[int]]:
    """Two reviewed images with an object and a proposal each."""
    repo = _project(tmp_path, SetupType.BOUNDING_BOX)
    repo.images.add([(str(repo.images_dir / name), 64, 48) for name in ("a.png", "b.png")])
    ids = [record.image_id for record in repo.images.all()]
    for image_id in ids:
        _fill(repo, image_id)
    return repo, ids


def _fill(repo: ProjectRepository, image_id: int) -> None:
    repo.annotations.replace(image_id, [DRAWN], user_id=None, mark_reviewed=True)
    repo.predictions.put({image_id: [GUESS]})


def _left(repo: ProjectRepository, image_id: int) -> tuple[int, int, bool]:
    """Objects, proposals, and whether it is reviewed."""
    read = repo.annotations.of_image
    counts = len(read(image_id, predictions=False)), len(read(image_id, predictions=True))
    return *counts, repo.images.is_reviewed(image_id)


def test_a_deletion_takes_the_kind_asked_for_and_leaves_the_approval(images) -> None:
    repo, (first, second) = images
    assert many.clear(repo, AnnotationScope(image_ids=[first]), kind="predictions") == 1
    assert (_left(repo, first), _left(repo, second)) == ((1, 0, True), (1, 1, True))
    assert many.clear(repo, AnnotationScope(image_ids=[first])) == 1
    assert (_left(repo, first), _left(repo, second)) == ((0, 0, True), (1, 1, True))
    assert many.clear(repo, AnnotationScope(), kind="annotations") == 1
    assert _left(repo, second) == (0, 1, True)


def test_clearing_a_video_leaves_the_other_videos_and_frames(tmp_path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    videos = []
    for name in ("one.mp4", "two.mp4"):
        path = str(repo.videos_dir / name)
        videos.append(repo.videos.add(VideoRecord(0, path, name, 1.0, 10.0, 10, 64, 48)))
        repo.videos.register_frames(videos[-1], target_fps=10.0)
    frames = [(video, number) for video in videos for number in (2, 4)]
    ids = {at: repo.videos.frame_image_id(*at) for at in frames}
    for image_id in ids.values():
        _fill(repo, image_id)

    def full() -> list[tuple[int, int]]:
        states = {at: _left(repo, image_id) for at, image_id in ids.items()}
        assert set(states.values()) <= {(1, 1, True), (0, 0, True)}
        return [at for at, state in states.items() if state == (1, 1, True)]

    one, two = videos
    assert many.clear(repo, AnnotationScope(video_id=one, frame_range=(3, 4))) == 2
    assert full() == [(one, 2), (two, 2), (two, 4)]
    assert many.clear(repo, AnnotationScope(video_id=one)) == 2
    assert full() == [(two, 2), (two, 4)]

    # And a bulk change of one video's proposals.
    _fill(repo, ids[one, 2])
    assert repo.predictions.discard(AnnotationScope(video_id=two)) == 2
    assert _left(repo, ids[one, 2]) == (1, 1, True)


@pytest.mark.parametrize("act", [proposals.accept, proposals.discard])
def test_a_lost_threshold_takes_no_proposal(images, act) -> None:
    repo, ids = images
    with pytest.raises(ArgumentError):
        act(repo, AnnotationScope(min_confidence=None))
    assert act(repo, AnnotationScope(min_confidence=0.5)) in ({"accepted": 0}, {"deleted": 0})
    assert [_left(repo, image_id) for image_id in ids] == [(1, 1, True)] * 2


def test_an_import_keeps_its_own_predictions_beside_the_work_it_brings(images, tmp_path) -> None:
    repo, (first, _second) = images

    def region(x: float) -> dict[str, object]:  # in percent of the image
        value = {"x": x, "y": 25, "width": 25, "height": 25, "rotation": 0, "rectanglelabels": ["car"]}
        size = {"original_width": 64, "original_height": 48}
        return {"type": "rectanglelabels", "from_name": "label", "to_name": "image", "value": value, **size}

    drawn, guessed = {"result": [region(0)]}, {"score": 0.7, "result": [region(50)]}
    document = [{"data": {"image": "a.png"}, "annotations": [drawn], "predictions": [guessed]}]
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "tasks.json").write_text(json.dumps(document), encoding="utf-8")
    assert import_annotations(repo, folder) == 1
    assert _left(repo, first)[:2] == (1, 1)

    (run,) = runs.list_runs(repo)
    with connection() as conn:
        kept = conn.execute(
            select(run_prediction.c.image_id, run_prediction.c.x, run_prediction.c.confidence).where(
                run_prediction.c.run_id == run.id
            )
        ).all()
    assert [tuple(row) for row in kept] == [(first, 32.0, 0.7)]
