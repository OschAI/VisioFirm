"""A change of annotations, what it decided and its line in the log are stored together, or none of them is.

A statement is made to fail in the middle, as a full disk or a lost connection would. What was there is still there.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import ensure_organisation
from fake_models import FakeReader, detect_with, read_with, seen
from PIL import Image
from sqlalchemy import Connection, event, func, insert, select

from visiofirm.core.fields import AttributeDef
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.tables import annotation_save, annotation_set, prediction_decision, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import AllLeftOut
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.schemas import PreannotateRequest
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.tracks import TrackUpdate
from visiofirm.services import annotation_sets, class_schema, runs, video_tracks
from visiofirm.services.annotating import many, proposals, single
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.preannotate.running import run_preannotation
from visiofirm.services.tracking.running import store

STORED = "INSERT INTO annotation "
LOGGED = "INSERT INTO annotation_save"
DECIDED = "INSERT INTO prediction_decision"


class Broken(Exception):
    pass


@contextmanager
def _breaking(statement: str) -> Iterator[None]:
    """Any statement that begins so fails."""
    failed: list[str] = []

    def stop(_conn: Connection, _cursor: object, asked: str, *_rest: object) -> None:
        if asked.startswith(statement):
            failed.append(asked)
            raise Broken(statement)

    event.listen(get_engine(), "before_cursor_execute", stop)
    try:
        yield
    finally:
        event.remove(get_engine(), "before_cursor_execute", stop)
    assert failed, f"nothing ran {statement!r}"


def _project(tmp_path: Path, kind: SetupType = SetupType.BOUNDING_BOX) -> ProjectRepository:
    folder = tmp_path / f"Whole{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car", "bus"])
    return made


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """One picture with a car a person drew, and a bus a run proposes."""
    made = _project(tmp_path)
    made.images_dir.mkdir(parents=True, exist_ok=True)
    picture = made.images_dir / "i0.png"
    Image.new("RGB", (64, 48), "white").save(picture)
    made.images.add([(str(picture), 64, 48)])
    _propose(made)
    return made


def _propose(repo: ProjectRepository) -> None:
    run = runs.create_run(repo, kind="detect", model="old")
    image_id = repo.images.all()[0].image_id
    repo.annotations.replace(image_id, [_box("car")], user_id=None)
    repo.predictions.put({image_id: [_box("bus", 0.5)]}, run_id=run.id)


def _box(label: str, confidence: float | None = None) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=confidence)


def _state(repo: ProjectRepository) -> list[object]:
    """The rows, the review mark, the counts of the run that wrote them, the decisions and the log."""
    [image] = repo.images.all()
    rows = repo.annotations.rows(image.image_id)
    counted = [get_run(repo.project_scope, str(row["run_id"])).by_class for row in rows if row["run_id"]]
    of_project = prediction_decision.c.project_id == repo.project_id
    with connection() as conn:
        decided = conn.execute(select(func.count()).where(of_project)).scalar_one()
        logged = select(func.count()).where(annotation_save.c.image_id == image.image_id)
        saves = conn.execute(logged).scalar_one()
    return [rows, counted, repo.images.is_reviewed(image.image_id), decided, saves]


# --------------------------------------------------------- the change, its decisions, the log
def _one(repo: ProjectRepository, *, predictions: bool) -> int:
    [found] = repo.annotations.of_image(repo.images.all()[0].image_id, predictions=predictions)
    assert found.annotation_id is not None
    return found.annotation_id


EVERYTHING = AnnotationScope()
CHANGES: list[tuple[str, str, Callable[[ProjectRepository], object]]] = [
    ("accept", DECIDED, lambda repo: proposals.accept(repo, EVERYTHING)),
    ("accept", LOGGED, lambda repo: proposals.accept(repo, EVERYTHING)),
    ("trust", LOGGED, lambda repo: proposals.trust(repo, user_id=None, min_confidence=0.1)),
    ("discard", DECIDED, lambda repo: proposals.discard(repo, EVERYTHING)),
    ("delete_many", DECIDED, lambda repo: many.delete_many(repo, EVERYTHING)),
    ("delete_many", LOGGED, lambda repo: many.delete_many(repo, EVERYTHING)),
    ("relabel_many", LOGGED, lambda repo: many.relabel_many(repo, "bus", EVERYTHING)),
    ("clear", LOGGED, lambda repo: many.clear(repo, AnnotationScope())),
    (
        "patch",
        LOGGED,
        lambda repo: single.patch_annotation(repo, _one(repo, predictions=False), {"label": "bus"}),
    ),
    ("delete", LOGGED, lambda repo: single.delete_annotation(repo, _one(repo, predictions=False))),
    ("delete", DECIDED, lambda repo: single.delete_annotation(repo, _one(repo, predictions=True))),
]


@pytest.mark.parametrize(
    ("name", "statement", "change"), CHANGES, ids=[f"{n}-{s[12:]}" for n, s, _ in CHANGES]
)
def test_a_change_is_stored_with_its_decisions_and_its_log(
    repo: ProjectRepository, name: str, statement: str, change: Callable[[ProjectRepository], object]
) -> None:
    before = _state(repo)
    with _breaking(statement), pytest.raises(Broken):
        change(repo)
    assert _state(repo) == before
    change(repo)
    assert _state(repo) != before


def _owner() -> int:
    with connection() as conn:
        return conn.execute(select(users.c.id).order_by(users.c.id).limit(1)).scalar_one()


def test_a_persons_set_is_stored_with_its_log(repo: ProjectRepository) -> None:
    image_id, owner = repo.images.all()[0].image_id, _owner()
    with _breaking(LOGGED), pytest.raises(Broken):
        annotation_sets.create_set(repo, image_id, owner, "blank")
    assert repo.sets.of_image(image_id) == []

    made = annotation_sets.create_set(repo, image_id, owner, "blank")
    with _breaking(LOGGED), pytest.raises(Broken):
        annotation_sets.save_set(repo, made.id, owner, [_box("car")], submit=True)
    assert repo.sets.objects(made.id) == []
    assert repo.sets.get(made.id).status == "draft"
    with _breaking("UPDATE image SET"), pytest.raises(Broken):
        annotation_sets.delete_set(repo, made.id, owner)
    assert repo.sets.get(made.id).set_id == made.id


def test_the_stage_of_an_image_follows_its_set_or_neither_is_stored(repo: ProjectRepository) -> None:
    image_id, owner = repo.images.all()[0].image_id, _owner()
    with transaction() as conn:
        begun = insert(annotation_set).values(image_id=image_id, owner_id=owner, status="draft")
        set_id = conn.execute(begun.returning(annotation_set.c.id)).scalar_one()
    with _breaking("UPDATE image SET stage"), pytest.raises(Broken):
        annotation_sets.save_set(repo, set_id, owner, [_box("car")], submit=True)
    assert repo.sets.get(set_id).status == "draft"


# ------------------------------------------------------------ proposals replaced by a new run's
class _Reader(FakeReader):
    def read(self, image: Image.Image, *, languages: object, granularity: str) -> list[TextBox]:
        return [TextBox("NEW", 0.9, (1.0, 2.0, 30.0, 10.0), ())]


def _handle() -> JobHandle:
    return JobHandle(Job(id="t", kind="preannotate", key="t"))


def _stored(repo: ProjectRepository, _tmp_path: Path) -> object:
    run = runs.create_run(repo, kind="detect", model="new")
    image_id = repo.images.all()[0].image_id
    return proposals.store_predictions(
        repo, {image_id: [_box("car", 0.9)]}, origin="model:new", run_id=run.id
    )


def _detected(repo: ProjectRepository, _tmp_path: Path) -> object:
    return run_preannotation(repo, PreannotateRequest(mode="zero-shot", images=["i0.png"]), _handle())


def _imported(repo: ProjectRepository, tmp_path: Path) -> object:
    source = tmp_path / "in"
    source.mkdir(exist_ok=True)
    value = {"x": 10, "y": 10, "width": 20, "height": 20, "rectanglelabels": ["car"]}
    region = {"type": "rectanglelabels", "from_name": "label", "to_name": "image", "value": value}
    task = {"data": {"image": "i0.png"}, "predictions": [{"score": 0.9, "result": [region]}]}
    (source / "found.json").write_text(json.dumps([task]), encoding="utf-8")
    return import_annotations(repo, source)


@pytest.mark.parametrize("replace", [_stored, _detected, _imported])
def test_old_proposals_stay_until_the_new_are_stored(
    repo: ProjectRepository,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    replace: Callable[[ProjectRepository, Path], object],
) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    before = _state(repo)
    with _breaking(STORED):
        try:
            replace(repo, tmp_path)
        except (Broken, AllLeftOut):
            pass  # a pre-annotation run leaves the image out instead, its only one
    assert _state(repo) == before
    replace(repo, tmp_path)
    [proposed] = repo.annotations.of_image(repo.images.all()[0].image_id, predictions=True)
    assert proposed.label == "car"


def test_old_text_stays_until_the_new_is_stored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _project(tmp_path, SetupType.OCR)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    picture = repo.images_dir / "i0.png"
    Image.new("RGB", (64, 48), "white").save(picture)
    repo.images.add([(str(picture), 64, 48)])
    read_with(monkeypatch, _Reader())
    request = PreannotateRequest(mode="ocr", engine="rapidocr", images=["i0.png"])
    run_preannotation(repo, request, _handle())
    before = _state(repo)
    assert before[0]
    with _breaking(STORED), pytest.raises(AllLeftOut):
        run_preannotation(repo, request, _handle())
    assert _state(repo) == before


def test_a_track_and_the_values_on_its_frames_take_a_class_together(tmp_path: Path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    pose = AttributeDef(key="pose", type="text", scope="frame")
    class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=[pose]))
    video_id = repo.videos.add(VideoRecord(0, str(tmp_path / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    track = repo.tracks.create(video_id, "car").track_id
    image_id = repo.videos.frame_image_id(video_id, 0)
    seen = replace(_box("car"), track_id=track, attributes='{"pose":"parked"}')
    repo.annotations.replace(image_id, [seen], user_id=None)

    def stored() -> tuple[str, str, str | None]:
        [drawn] = repo.annotations.of_image(image_id)
        return repo.tracks.get(track).label, drawn.label, drawn.attributes

    with pytest.raises(Broken), _breaking("UPDATE annotation SET updated_at"):
        video_tracks.update_track(repo, track, TrackUpdate(label="bus"))
    assert stored() == ("car", "car", '{"pose":"parked"}')
    video_tracks.update_track(repo, track, TrackUpdate(label="bus"))
    assert stored() == ("bus", "bus", None)


def test_an_old_track_stays_until_the_new_is_stored(tmp_path: Path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    video_id = repo.videos.add(VideoRecord(0, str(tmp_path / "a.mp4"), "a.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None

    def track(x: float) -> int:
        found = {
            n: [Annotation("car", AnnotationKind.RECT, box=BBox(x, 1, 5, 5), confidence=0.9)]
            for n in range(3)
        }
        return store(repo, video_id, found, "model:cv2", (0, 4), {"car"})

    assert track(1) == 3
    before = repo.annotations.matching()
    with _breaking(STORED), pytest.raises(Broken):
        track(9)
    assert repo.annotations.matching() == before
    assert track(9) == 3
