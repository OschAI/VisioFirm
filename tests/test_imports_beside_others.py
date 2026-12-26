"""An import is stored some images at a time: what others change in between holds for the rest of it."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between as in_between
from in_between import refusals, tried
from sqlalchemy import delete, select

from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import prediction_run
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, StorageFull
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.schemas.labels import ColumnCreate
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services import columns
from visiofirm.services.annotating import saving
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.imports import store
from visiofirm.services.imports.project import import_annotations

CLASSES = ["car", "bus", "tram"]
Between = Callable[[Callable[[], object]], None]


@pytest.fixture
def between(monkeypatch: pytest.MonkeyPatch) -> Between:
    """Have something happen once, after the first image of an import, each of which is stored by itself."""
    for limit in ("FIRST", "LEAST", "MOST"):
        monkeypatch.setattr(store, limit, 1)

    def happens(what: Callable[[], object]) -> None:
        waiting = [what]
        monkeypatch.setattr(store, "let_others_write", lambda: waiting.pop()() if waiting else None)

    return happens


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Beside{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(CLASSES)
    return made


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    for name in CLASSES:
        made.classes.set_schema(name, attributes=[AttributeDef(key="side", type="text")], skeleton=None)
    made.images.add([(str(made.images_dir / f"i{number}.png"), 64, 48) for number in range(3)])
    return made


@pytest.fixture
def boxes(tmp_path: Path) -> Path:
    """Three pictures with a car, a bus and a tram each, of which the last has a tram alone."""
    folder = tmp_path / "in"
    folder.mkdir()
    drawn = [(image, name) for image in range(3) for name in range(3) if image < 2 or name == 2]
    coco = {
        "images": [{"id": n, "file_name": f"i{n}.png"} for n in range(3)],
        "categories": [{"id": n, "name": name} for n, name in enumerate(CLASSES)],
        "annotations": [
            {"image_id": n, "category_id": c, "bbox": [c, 2, 9, 9], "attributes": {"side": "left"}}
            for n, c in drawn
        ],
    }
    (folder / "coco.json").write_text(json.dumps(coco), encoding="utf-8")
    return folder


def _labels(repo: ProjectRepository) -> list[set[str]]:
    return [{a.label for a in repo.annotations.of_image(record.image_id)} for record in repo.images.all()]


def test_a_class_renamed_meanwhile_has_its_new_name_everywhere(repo, boxes: Path, between: Between) -> None:
    between(lambda: repo.classes.rename("car", "auto"))
    rejected: list[RejectedFile] = []
    assert import_annotations(repo, boxes, rejected=rejected) == 3
    assert _labels(repo) == [{"auto", "bus", "tram"}, {"auto", "bus", "tram"}, {"tram"}]
    assert rejected == []


def test_two_classes_that_change_their_names_are_not_mixed(repo, boxes: Path, between: Between) -> None:
    def swap() -> None:
        for old, new in (("car", "x"), ("bus", "car"), ("x", "bus")):
            repo.classes.rename(old, new)

    between(swap)
    import_annotations(repo, boxes)
    for record in repo.images.all()[:2]:
        placed = {a.label: a.box.x for a in repo.annotations.of_image(record.image_id) if a.box}
        assert placed == {"bus": 0, "car": 1, "tram": 2}


@pytest.mark.parametrize("how", ["deleted", "merged"])
def test_a_picture_keeps_its_old_work_when_a_class_of_the_new_goes(
    how, repo, boxes, between: Between
) -> None:
    second = repo.images.all()[1].image_id
    old = Annotation(kind=AnnotationKind.RECT, label="bus", box=BBox(30, 30, 5, 5))
    repo.annotations.replace(second, [old], user_id=1)

    def happens() -> None:
        if how == "merged":
            repo.classes.merge(["car"], "bus")
        else:
            repo.classes.delete("car", delete_annotations=True)

    between(happens)
    rejected: list[RejectedFile] = []
    assert import_annotations(repo, boxes, rejected=rejected) == 2
    [kept] = repo.annotations.of_image(second)
    assert (kept.label, kept.box) == ("bus", old.box)
    assert _labels(repo)[2] == {"tram"}
    assert [(said.filename, said.reason) for said in rejected] == [
        ("i1.png", "kept as it was: 1 object of 'car', which was deleted or merged during the import")
    ]


def test_values_follow_the_attributes_as_they_are_by_now(repo, boxes: Path, between: Between) -> None:
    side = AttributeDef(key="side", type="select", options=["left", "right"])
    repo.classes.set_schema("car", attributes=[side], skeleton=None)
    colour = AttributeDef(key="colour", type="text", default="red")
    between(lambda: repo.classes.set_schema("car", attributes=[colour], skeleton=None))
    import_annotations(repo, boxes)
    second = repo.annotations.of_image(repo.images.all()[1].image_id)
    [car] = [a for a in second if a.label == "car"]
    assert json.loads(car.attributes or "{}") == {"colour": "red"}


def test_a_task_archived_meanwhile_gets_no_more(repo, boxes: Path, between: Between) -> None:
    repo.tasks.add("other", "box", "Other")
    [task, _] = repo.tasks.all()
    between(lambda: repo.tasks.archive(task.key))
    rejected: list[RejectedFile] = []
    assert import_annotations(repo.for_task(task), boxes, rejected=rejected) == 1
    assert rejected[0].filename == "i1.png and 1 more"
    assert "archived" in rejected[0].reason


def test_an_import_whose_run_is_deleted_has_another(repo, boxes: Path, between: Between) -> None:
    def forget() -> None:
        with transaction() as conn:
            conn.execute(delete(prediction_run).where(prediction_run.c.project_id == repo.project_id))

    between(forget)
    assert import_annotations(repo, boxes) == 3
    with connection() as conn:
        counted = select(prediction_run.c.image_count).where(prediction_run.c.project_id == repo.project_id)
        assert conn.execute(counted).scalars().all() == [2]


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    made.videos.add(VideoRecord(0, str(tmp_path / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    return made


@pytest.fixture
def tracks(tmp_path: Path) -> Path:
    """A car on three frames and a bus on the last two."""
    box = '<box frame="{}" xtl="1" ytl="1" xbr="9" ybr="9" outside="0"/>'
    car, bus = ("".join(map(box.format, frames)) for frames in ((0, 1, 2), (1, 2)))
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "c.xml").write_text(
        "<annotations><meta><task><name>c.mp4</name></task></meta>"
        f'<track id="0" label="car">{car}</track><track id="1" label="bus">{bus}</track></annotations>',
        encoding="utf-8",
    )
    return folder


def _tracks(repo: ProjectRepository) -> list[tuple[str, int]]:
    [video] = repo.videos.all()
    held = repo.tracks.of_video(video.video_id)
    return [(track.label, len(repo.tracks.frame_rows(track.track_id))) for track in held]


def test_a_video_import_started_again_leaves_no_empty_tracks(clip, tracks: Path, between: Between) -> None:
    def cut() -> None:
        raise StorageFull("The disk is full")

    between(cut)
    with pytest.raises(StorageFull):
        import_annotations(clip, tracks)
    assert _tracks(clip) == [("car", 1)]
    between(lambda: None)
    for _ in range(2):
        assert import_annotations(clip, tracks) == 3
        assert _tracks(clip) == [("car", 3), ("bus", 2)]


@pytest.mark.parametrize("maker", [7, None], ids=["person", "nobody"])
def test_a_persons_track_stays_when_their_account_is_gone(maker, clip, tracks: Path) -> None:
    """The track names nobody any more then, but its objects do."""
    [video] = clip.videos.all()
    track = clip.tracks.create(video.video_id, "tram", created_by=None)
    box = Annotation(kind=AnnotationKind.RECT, label="tram", box=BBox(1, 1, 5, 5), track_id=track.track_id)
    clip.annotations.replace(clip.videos.frame_image_id(video.video_id, 0), [box], user_id=maker)
    import_annotations(clip, tracks)
    assert (("tram", 0) in _tracks(clip)) is (maker is not None)


def test_a_persons_track_stays_without_objects(clip, tracks: Path) -> None:
    [video] = clip.videos.all()
    import_annotations(clip, tracks)
    clip.tracks.create(video.video_id, "tram", created_by=None)
    import_annotations(clip, tracks)
    assert sorted(_tracks(clip)) == [("bus", 2), ("car", 3), ("tram", 0)]


@pytest.mark.parametrize("change", ["rename", "delete"])
def test_a_class_of_tracks_changed_meanwhile(change: str, clip, tracks: Path, between: Between) -> None:
    def happens() -> None:
        if change == "rename":
            clip.classes.rename("bus", "coach")
        else:
            clip.classes.delete("bus")

    between(happens)
    rejected: list[RejectedFile] = []
    import_annotations(clip, tracks, rejected=rejected)
    if change == "rename":
        assert _tracks(clip) == [("car", 3), ("coach", 2)]
        assert rejected == []
    else:
        assert _tracks(clip) == [("car", 1)]
        assert [(said.filename, said.reason) for said in rejected] == [
            (
                "c.mp4, frame 1 and 1 more",
                "kept as they were: 2 objects of 'bus', which was deleted or merged during the import",
            )
        ]


def test_frames_whose_objects_are_all_on_tracks_of_before_are_kept_with_a_reason(
    clip, tracks: Path, between: Between
) -> None:
    """The car has its track from the first frame on, so that no object of the next is without a place."""
    file = tracks / "c.xml"
    drawn = file.read_text(encoding="utf-8")
    file.write_text(drawn[: drawn.index('<track id="1"')] + "</annotations>", encoding="utf-8")
    clip.tasks.add("other", "box", "Other")
    [task, _] = clip.tasks.all()
    between(lambda: clip.tasks.archive(task.key))
    rejected: list[RejectedFile] = []
    assert import_annotations(clip.for_task(task), tracks, rejected=rejected) == 1
    assert [(said.filename, said.reason) for said in rejected] == [
        (
            "c.mp4, frame 1 and 1 more",
            "kept as they were: their task was archived or deleted during the import",
        )
    ]


# --------------------------------------------------------- nobody has to give way
@pytest.mark.parametrize(
    "read", ["FROM image WHERE image.project_id", "INSERT INTO annotation ", "FROM prediction_run"]
)
def test_an_import_and_somebody_who_works_on_its_pictures_wait_in_one_order(read: str, repo, boxes) -> None:
    drawn = [{"label": "bus", "bbox": [1, 1, 5, 5]}]
    sent = AnnotationBatch.model_validate({"annotations": {f"i{n}.png": drawn for n in (2, 1, 0)}})
    theirs = ProjectRepository.open(repo.root)

    for second in (
        lambda: save_batch(theirs, sent),
        lambda: import_annotations(theirs, boxes),
    ):
        results = in_between(tried(lambda: import_annotations(repo, boxes)), read, tried(second))
        assert not refusals(list(results))


@pytest.mark.parametrize("read", ["FROM video_track WHERE video_track.id IN", "INSERT INTO video_track"])
def test_an_import_and_somebody_who_saves_a_frame_of_its_track(read: str, clip, tracks, between) -> None:
    """The save has the track, and then the video, whose columns follow; the import makes tracks, on the video."""
    between(lambda: None)  # a frame at a time
    source = {"type": "count", "task": clip.tasks.current().key}
    column = {"name": "Objects", "key": "n", "source": source}
    columns.create_column(clip, ColumnCreate.model_validate(column))
    import_annotations(clip, tracks)
    [video] = clip.videos.all()
    last = clip.videos.frame_image_id(video.video_id, 2)
    theirs = ProjectRepository.open(clip.root)
    objects = theirs.annotations.of_image(last)
    results = in_between(
        tried(lambda: import_annotations(clip, tracks)),
        read,
        tried(lambda: saving.save_annotations(theirs, last, objects, mark_reviewed=False)),
    )
    # A save that comes last may name the track that the import took away; neither gives way to the other.
    assert not [refused for refused in refusals(list(results)) if not isinstance(refused, NotFound)]
