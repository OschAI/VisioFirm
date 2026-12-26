"""What the class balance counts, by hand."""

from __future__ import annotations

from pathlib import Path

from conftest import ensure_organisation
from in_between import between

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType, VideoRecord
from visiofirm.services.class_balance import class_balance, suggestions
from visiofirm.services.media import deletion
from visiofirm.services.uncertainty import list_uncertain


def _box(label: str, side: float = 10, confidence: float | None = None) -> Annotation:
    return Annotation(
        label=label, kind=AnnotationKind.RECT, box=BBox(0, 0, side, side), confidence=confidence
    )


def _outline(label: str, side: float) -> Annotation:
    points = Polygon.from_flat([0, 0, side, 0, side, side, 0, side])
    return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=points)


def _project(tmp_path: Path, name: str, setup: SetupType) -> ProjectRepository:
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=setup, org_id=ensure_organisation()
    )
    repo.classes.add(["car", "bus"])
    return repo


def _images(repo: ProjectRepository, *names: str) -> list[int]:
    repo.images.add([(repo.images.path(name), 640, 480) for name in names])
    return [repo.images.named(name).image_id for name in names]


def test_of_images(tmp_path: Path) -> None:
    repo = _project(tmp_path, "TallyShapes", SetupType.SEGMENTATION)
    a, b, _ = _images(repo, "a.png", "b.png", "c.png")
    repo.annotations.replace(
        a, [_outline("car", 10), _outline("car", 50), _outline("van", 200)], user_id=None
    )
    repo.annotations.replace(b, [_outline("car", 100)], user_id=None)
    found = class_balance(repo)
    assert (found.total_images, found.labelled_images, found.unlabelled_images) == (3, 2, 1)
    assert (found.instances, found.objects_per_image, found.max_objects_per_image) == (4, 2.0, 3)
    assert found.imbalance_ratio == 3.0
    assert [(row.label, row.instances, row.images, row.under_represented) for row in found.classes] == [
        ("car", 3, 2, False),
        ("van", 1, 1, True),
        ("bus", 0, 0, True),
    ]
    car, van, bus = found.classes
    assert car.sizes is not None and (car.sizes.small, car.sizes.medium, car.sizes.large) == (1, 1, 1)
    assert (car.example_image, van.share, bus.sizes) == ("a.png", 0.25, None)


def test_of_a_video(tmp_path: Path) -> None:
    """A car on frames 0, 1 and 3 is two runs; the bus is only proposed."""
    repo = _project(tmp_path, "TallyClip", SetupType.VIDEO_DETECTION)
    repo.videos.add(VideoRecord(None, str(repo.videos_dir / "clip.mp4"), "clip.mp4", 1.0, 5.0, 5, 64, 48))
    (video,) = repo.videos.all()
    ids = [repo.videos.frame_image_id(video.video_id, number) for number in range(5)]
    for at in (0, 1, 3):
        repo.annotations.replace(ids[at], [_box("car")], user_id=None)
    repo.predictions.put({ids[4]: [_box("bus", confidence=0.5)]})
    found = class_balance(repo)
    assert (found.unit, found.total_images, found.labelled_images) == ("frame", 5, 4)
    assert [(row.label, row.frames, row.tracks, row.predictions) for row in found.classes] == [
        ("car", 3, 2, 0),
        ("bus", 1, 1, 1),
    ]
    assert found.classes[0].example_image == "clip.mp4"


def test_an_image_deleted_meanwhile_does_not_stop_the_count(tmp_path: Path) -> None:
    repo = _project(tmp_path, "TallyGone", SetupType.BOUNDING_BOX)
    (only,) = _images(repo, "a.png")
    repo.annotations.replace(only, [_box("car")], user_id=None)
    found, _ = between(
        lambda: class_balance(repo),
        "min(annotation.image_id)",
        lambda: deletion.delete_images(repo, [only]),
    )
    assert (found.total_images, found.classes[0].example_image) == (1, "a.png")


def test_the_least_certain_images(tmp_path: Path) -> None:
    repo = _project(tmp_path, "TallyUnsure", SetupType.BOUNDING_BOX)
    a, b, _ = _images(repo, "a.png", "b.png", "c.png")
    repo.predictions.put({a: [_box("car", confidence=0.9), _box("bus", confidence=0.7)]})
    repo.predictions.put({b: [_box("car", confidence=0.4)]})
    found = list_uncertain(repo).items
    assert [(one.filename, one.predictions, one.max_confidence, one.margin) for one in found] == [
        ("c.png", 0, None, None),
        ("b.png", 1, 0.4, 0.4),
        ("a.png", 2, 0.9, 0.2),
    ]
    assert [one.filename for one in list_uncertain(repo, order="margin").items] == ["c.png", "a.png", "b.png"]
    assert [one.above_threshold for one in found] == [False, False, True]
    unsure = list_uncertain(repo, order="no_predictions_above", limit=1, offset=1).items
    assert [one.filename for one in unsure] == ["b.png"]
    just = list_uncertain(repo, order="no_predictions_above", threshold=0.4).items
    assert [one.filename for one in just] == ["c.png", "b.png"]


def test_advice_speaks_of_one_and_of_several(tmp_path: Path) -> None:
    repo = _project(tmp_path, "Advice", SetupType.BOUNDING_BOX)
    nothing = class_balance(repo)
    one = nothing.model_copy(update={"unlabelled_images": 1, "predictions": 1})
    assert suggestions(one)[-2:] == [
        "1 image has no annotations: pre-annotate it, then review.",
        "1 suggestion is waiting for review.",
    ]
    several = nothing.model_copy(update={"unlabelled_images": 2, "predictions": 3})
    assert suggestions(several)[-1] == "3 suggestions are waiting for review."
