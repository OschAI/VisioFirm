"""What may be stored of an object: a class its task has, a score that is one, a shape with an area and its box."""

from __future__ import annotations

import json
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from fake_models import FakeReader, detect_with, read_with, seen
from PIL import Image
from sqlalchemy import select, update

from visiofirm.annotypes import export_formats
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.columns.definitions import add_column
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, Mask, Polygon, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.inference.semantic import ClassMap
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas import PreannotateRequest
from visiofirm.schemas.annotations import AnnotationIn, AnnotationOut
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.services import annotation_sets
from visiofirm.services.annotating import class_changes, parsing, proposals, saving, single
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.preannotate.running import run_preannotation
from visiofirm.services.versions import branches, committing, snapshots

LEVEL = (2.0, 20.0, 12.0, 20.0, 40.0, 20.0)
SLANTED = (2.0, 2.0, 12.0, 12.0, 30.0, 30.0)
Sent = list[dict[str, object]]


def _project(tmp_path: Path, kind: SetupType = SetupType.BOUNDING_BOX) -> tuple[ProjectRepository, int]:
    """A project with the classes car and bus, and one picture."""
    folder = tmp_path / f"Stored{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    repo.classes.add(["car", "bus"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    picture = repo.images_dir / "i0.png"
    Image.new("RGB", (64, 48), "white").save(picture)
    repo.images.add([(str(picture), 64, 48)])
    return repo, repo.images.all()[0].image_id


def _sent(label: str, **more: object) -> AnnotationIn:
    return AnnotationIn.model_validate({"label": label, "bbox": [1, 2, 10, 10], **more})


def _box(label: str, confidence: float | None = None) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(1, 2, 10, 10), confidence=confidence)


def _labels(repo: ProjectRepository, image_id: int) -> list[str]:
    return [a.label for a in repo.annotations.of_image(image_id)]


def _owner() -> int:
    with connection() as conn:
        return conn.execute(select(users.c.id).order_by(users.c.id).limit(1)).scalar_one()


# ----------------------------------------------------------------------------- names of classes
def test_spaces_around_a_class_go_unless_it_is_stored_with_them(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path)
    repo.classes.add_used([" van"])
    parsed = parsing.parse(repo, [_sent(" car "), _sent(" van"), _sent("bus")])
    saving.save_annotations(repo, image_id, parsed)
    assert sorted(_labels(repo, image_id)) == [" van", "bus", "car"]

    drawn = next(a for a in repo.annotations.of_image(image_id) if a.label == "bus")
    assert drawn.annotation_id is not None
    assert single.patch_annotation(repo, drawn.annotation_id, {"label": " car"}).label == "car"
    assert "van" not in repo.classes.names()


# ----------------------------------------------------------------------------- unknown classes
def _save(repo: ProjectRepository, image_id: int, label: str) -> object:
    return saving.save_annotations(repo, image_id, parsing.parse(repo, [_sent(label)]))


def _batch(repo: ProjectRepository, _image_id: int, label: str) -> object:
    body = AnnotationBatch.model_validate(
        {"annotations": {"i0.png": [{"label": label, "bbox": [1, 2, 9, 9]}]}}
    )
    return save_batch(repo, body)


def _patch(repo: ProjectRepository, image_id: int, label: str) -> object:
    repo.annotations.replace(image_id, [_box("car")], user_id=None)
    [drawn] = repo.annotations.of_image(image_id)
    assert drawn.annotation_id is not None
    return single.patch_annotation(repo, drawn.annotation_id, {"label": label})


def _set(repo: ProjectRepository, image_id: int, label: str) -> object:
    [own] = repo.sets.of_image(image_id) or [repo.sets.create(image_id, _owner(), [])]
    return annotation_sets.save_set(repo, own.set_id, _owner(), [_box(label)], submit=False)


@pytest.mark.parametrize("save", [_save, _batch, _patch, _set])
def test_a_person_is_told_of_a_class_that_is_not_there(tmp_path: Path, save) -> None:
    repo, image_id = _project(tmp_path)
    with pytest.raises(ValidationFailed, match="'lorry' is not a class of this task"):
        save(repo, image_id, "lorry")
    assert "lorry" not in _labels(repo, image_id)
    save(repo, image_id, "bus")


def test_what_a_model_named_stays_and_keeps_nobody_from_saving(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path)
    proposals.put_predictions(repo, image_id, [_box("lorry", 0.7)])
    saving.save_annotations(
        repo, image_id, [_box("car"), _box("lorry", 0.7)], mark_reviewed=False, keep_predictions=True
    )
    saving.save_annotations(repo, image_id, [_box("car"), _box("lorry")])
    assert sorted(_labels(repo, image_id)) == ["car", "lorry"]


def test_a_class_that_the_image_carries_may_go_into_a_persons_set_and_back(tmp_path: Path) -> None:
    """A set begun blank takes a proposal of a class the task lacks, and the reviewer the set it was put in."""
    repo, image_id = _project(tmp_path)
    proposals.put_predictions(repo, image_id, [_box("lorry", 0.7)])
    own = annotation_sets.create_set(repo, image_id, _owner(), "blank").id
    annotation_sets.save_set(repo, own, _owner(), [_box("lorry")], submit=True)
    proposals.discard(repo, AnnotationScope())
    annotation_sets.save_set(repo, own, _owner(), [_box("lorry")], submit=True)
    saving.save_annotations(repo, image_id, repo.sets.objects(own))
    assert _labels(repo, image_id) == ["lorry"]
    for save in (_save, _set):
        with pytest.raises(ValidationFailed, match="'van' is not a class"):
            save(repo, image_id, "van")


def test_text_needs_no_class(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path, SetupType.OCR)
    saving.save_annotations(repo, image_id, parsing.parse(repo, [_sent("", text="60606")]))
    assert _labels(repo, image_id) == ["text"]


def test_a_class_deleted_during_the_save_is_refused(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path)
    parsed = parsing.parse(repo, [_sent("bus")])
    repo.classes.delete("bus")
    with pytest.raises(ValidationFailed, match="'bus'"):
        saving.save_annotations(repo, image_id, parsed)


def test_a_save_and_the_deletion_of_its_class_never_leave_an_object_without_one(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path)
    for turn in range(12):
        name = f"class{turn}"
        repo.classes.add([name])
        ready = threading.Barrier(2)

        def save(label: str = name, start: threading.Barrier = ready) -> None:
            start.wait(timeout=10)
            try:
                saving.save_annotations(repo, image_id, [_box(label)])
            except ValidationFailed:
                pass

        def remove(label: str = name, start: threading.Barrier = ready) -> None:
            start.wait(timeout=10)
            class_changes.delete_class(repo, label, delete_annotations=True)

        with ThreadPoolExecutor(2) as pool:
            for done in [pool.submit(save), pool.submit(remove)]:
                done.result(timeout=60)
        assert name not in _labels(repo, image_id)


# ----------------------------------------------------------------------------- scores
@pytest.mark.parametrize("score", [float("nan"), float("inf"), -0.1, 7.0])
def test_a_score_that_is_none_is_never_stored(tmp_path: Path, score: float) -> None:
    repo, image_id = _project(tmp_path)
    with pytest.raises(ValidationFailed, match="score"):
        repo.predictions.put({image_id: [_box("car", score)]})
    with pytest.raises(ValidationFailed, match="score"):
        repo.annotations.replace(image_id, [_box("car", score)], user_id=None, keep_predictions=True)
    assert _labels(repo, image_id) == []


class _Semantic:
    def close(self) -> None: ...

    def predict(self, _image: Image.Image) -> ClassMap:
        classes = np.zeros((48, 64), dtype=np.int32)
        classes[:, 32:] = 1
        return ClassMap(classes, {0: "car", 1: "bus"}, {0: float("nan"), 1: 0.5})


class _Reader(FakeReader):
    def read(self, _image: Image.Image, **_options: object) -> list[TextBox]:
        return [TextBox(str(s), s, (1.0, 2.0, 30.0, 10.0), ()) for s in (float("nan"), 0.5)]


@pytest.mark.parametrize(
    ("kind", "stored", "scores"),
    [
        (SetupType.BOUNDING_BOX, 2, [0.5, 1.0]),
        (SetupType.SEMANTIC_SEGMENTATION, 1, [0.5]),
        (SetupType.OCR, 1, [0.5]),
    ],
)
def test_a_run_leaves_out_and_counts_what_has_no_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: SetupType, stored: int, scores: list[float]
) -> None:
    scores_told = (np.nan, 0.5, 7.0, 1.0000001)
    detect_with(monkeypatch, *(seen("car", score, (n, 1, n + 9, 9)) for n, score in enumerate(scores_told)))
    monkeypatch.setattr("visiofirm.inference.semantic.load_semantic", lambda *_a, **_k: _Semantic())
    read_with(monkeypatch, _Reader())
    repo, image_id = _project(tmp_path, kind)
    request = PreannotateRequest(
        mode="ocr" if kind is SetupType.OCR else "zero-shot",
        model="segformer-b0-ade" if kind is SetupType.SEMANTIC_SEGMENTATION else "tiny",
    )
    result = run_preannotation(repo, request, JobHandle(Job(id="t", kind="preannotate", key="t")))
    assert (result["predictions"], result["skipped"], result["left_out"]) == (
        stored,
        0,
        4 - stored if stored == 2 else 1,
    )
    assert sorted(a.confidence or 0 for a in repo.annotations.of_image(image_id)) == scores


# ----------------------------------------------------------------------------- shapes
def test_the_box_of_a_mask_is_worked_out(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path, SetupType.SEMANTIC_SEGMENTATION)
    pixels = np.zeros((48, 64), dtype=bool)
    pixels[5:9, 10:30] = True
    runs = [10 * 48 + 5, *[4, 44] * 19, 4, 48 * 64 - (29 * 48 + 9)]
    sent = AnnotationIn.model_validate(
        {"label": "car", "mask": {"size": [48, 64], "counts": runs}, "confidence": 0.5}
    )
    proposals.put_predictions(repo, image_id, parsing.parse(repo, [sent]))
    [stored] = repo.annotations.of_image(image_id)
    assert AnnotationOut.from_domain(stored).bbox == [10, 5, 20, 4]


@pytest.mark.parametrize("seed", range(20))
def test_the_box_of_any_mask_is_that_of_its_pixels(seed: int) -> None:
    from visiofirm.services.semantic import encode

    pixels = np.random.default_rng(seed).random((7, 9)) < 0.05 * (seed % 5)
    box = encode(pixels).bbox
    rows, columns = np.nonzero(pixels)
    if not len(rows):
        assert box is None
    else:
        assert box is not None
        assert box.xyxy == (columns.min(), rows.min(), columns.max() + 1, rows.max() + 1)
    assert Mask(2, 2, (4,)).bbox is None


@pytest.mark.parametrize("kind", [SetupType.SEGMENTATION, SetupType.OCR])
@pytest.mark.parametrize("points", [LEVEL, SLANTED, (5.0, 5.0) * 3])
def test_a_polygon_without_area_is_refused(
    tmp_path: Path, kind: SetupType, points: tuple[float, ...]
) -> None:
    repo, image_id = _project(tmp_path, kind)
    sent = {"label": "car", "segmentation": list(points)}
    for save in FLAT_SAVES:
        with pytest.raises(ValidationFailed, match=r"'car' at \(\d, \d+\) has no area"):
            save(repo, image_id, [sent])
    crossed = {"label": "car", "segmentation": [0, 0, 10, 10, 10, 0, 0, 10]}
    for save in FLAT_SAVES:
        save(repo, image_id, [crossed])


def _batched(repo: ProjectRepository, _image_id: int, sent: Sent) -> None:
    save_batch(repo, AnnotationBatch.model_validate({"annotations": {"i0.png": sent}}))


def _on_a_branch(repo: ProjectRepository, image_id: int, sent: Sent) -> None:
    name = f"b{uuid.uuid4().hex[:6]}"
    committing.commit(repo, "before", allow_empty=True)
    branches.create_branch(repo, name)
    branches.write_branch(repo, name, image_id, _parsed(repo, sent))


def _in_a_set(repo: ProjectRepository, image_id: int, sent: Sent) -> None:
    [own] = repo.sets.of_image(image_id) or [repo.sets.create(image_id, _owner(), [])]
    annotation_sets.save_set(repo, own.set_id, _owner(), _parsed(repo, sent), submit=False)


def _parsed(repo: ProjectRepository, sent: Sent) -> list[Annotation]:
    return parsing.parse(repo, [AnnotationIn.model_validate(item) for item in sent])


# Predictions first: the others then replace what it proposes, or leave it.
FLAT_SAVES = [
    lambda repo, image_id, sent: proposals.put_predictions(repo, image_id, _parsed(repo, sent)),
    lambda repo, image_id, sent: saving.save_annotations(repo, image_id, _parsed(repo, sent)),
    _batched,
    _in_a_set,
    _on_a_branch,
]


@pytest.mark.parametrize("kind", [SetupType.SEGMENTATION, SetupType.OCR])
@pytest.mark.parametrize("points", [LEVEL, SLANTED])
def test_a_flat_polygon_that_is_there_keeps_nobody_from_saving(
    tmp_path: Path, kind: SetupType, points: tuple[float, ...]
) -> None:
    """As an import before 2.0 stored it: the page goes back as it came. A new one, or this one moved, does not."""
    repo, image_id = _project(tmp_path, kind)
    flat = Annotation("car", AnnotationKind.POLYGON, polygon=Polygon(points), text="x")
    whole = Annotation("bus", AnnotationKind.POLYGON, polygon=Polygon((1, 1, 9, 1, 9, 9)), text="y")
    repo.annotations.replace(image_id, [flat, whole], user_id=None)
    page = [
        AnnotationOut.from_domain(a).model_dump(mode="json", include={"label", "segmentation", "text"})
        for a in repo.annotations.of_image(image_id)
    ]
    for save in FLAT_SAVES:
        save(repo, image_id, page)
    [drawn] = [a for a in repo.annotations.of_image(image_id, predictions=False) if a.label == "car"]
    assert drawn.annotation_id is not None
    assert single.patch_annotation(repo, drawn.annotation_id, {"label": "bus"}).label == "bus"

    moved = [x + 1 for x in points]
    with pytest.raises(ValidationFailed, match="has no area"):
        single.patch_annotation(repo, drawn.annotation_id, {"segmentation": moved})
    for save in FLAT_SAVES:
        with pytest.raises(ValidationFailed, match="has no area"):
            save(repo, image_id, [*page, {"label": "car", "segmentation": moved}])


def test_a_flat_polygon_gone_meanwhile_does_not_come_back(tmp_path: Path) -> None:
    """What is there is read while the image is held."""
    repo, image_id = _project(tmp_path, SetupType.SEGMENTATION)
    flat = Annotation("car", AnnotationKind.POLYGON, polygon=Polygon(LEVEL))
    repo.annotations.replace(image_id, [flat], user_id=None)
    parsed = _parsed(repo, [{"label": "car", "segmentation": list(LEVEL)}])
    repo.annotations.replace(image_id, [], user_id=None)
    with pytest.raises(ValidationFailed, match="has no area"):
        saving.save_annotations(repo, image_id, parsed)


def test_an_object_without_a_class_from_before_2_stays(tmp_path: Path) -> None:
    """1.6 took a blank class: the image can be saved with it, and gets no other one."""
    repo, image_id = _project(tmp_path)
    blank = {"label": " ", "bbox": [1, 2, 10, 10]}
    for save in FLAT_SAVES:
        with pytest.raises(ValidationFailed, match="needs a name"):
            save(repo, image_id, [blank])
    for stored in ("", " "):
        repo.annotations.replace(image_id, [_box(stored)], user_id=None)
        for save in FLAT_SAVES:
            save(repo, image_id, [blank, {**blank, "label": "car"}])


@pytest.mark.parametrize(("score", "shown"), [(7.0, 1.0), (-0.5, 0.0), (0.4, 0.4)])
def test_a_score_stored_before_2_is_shown_as_one(tmp_path: Path, score: float, shown: float) -> None:
    repo, image_id = _project(tmp_path)
    repo.predictions.put({image_id: [_box("car", 0.5)]})
    with transaction() as conn:
        conn.execute(update(annotation).where(annotation.c.image_id == image_id).values(confidence=score))
    [proposed] = repo.annotations.of_image(image_id)
    assert AnnotationOut.from_domain(proposed).confidence == shown


@pytest.mark.parametrize("kind", [SetupType.SEGMENTATION, SetupType.OCR])
@pytest.mark.parametrize("points", [LEVEL, SLANTED])
def test_a_stored_polygon_without_area_fails_no_list_and_no_export(
    tmp_path: Path, kind: SetupType, points: tuple[float, ...]
) -> None:
    repo, image_id = _project(tmp_path, kind)
    flat = Annotation("car", AnnotationKind.POLYGON, polygon=Polygon(points), text="x")
    whole = Annotation(
        "bus", AnnotationKind.POLYGON, polygon=Polygon((1.0, 1.0, 9.0, 1.0, 9.0, 9.0)), text="y"
    )
    repo.annotations.replace(image_id, [flat, whole], user_id=None)
    committing.commit(repo, "with it")

    assert all(a.bounds is not None for a in repo.annotations.of_image(image_id))
    formats = [*export_formats(repo.tasks.current().type, "image"), "VISIOFIRM_JSONL"]
    assert len(formats) > 5
    for name in formats:
        path = VFExporter(project=repo, path=str(tmp_path), format=name).export()
        with zipfile.ZipFile(path) as archive:
            assert archive.namelist(), name


# ----------------------------------------------------------------------------- columns of a version
def test_a_versions_export_has_no_column_that_counts_todays_labels(tmp_path: Path) -> None:
    repo, image_id = _project(tmp_path)
    task = repo.tasks.current().key
    columns = {
        "cars": {"type": "count", "task": task},
        "best": {"type": "prediction", "task": task},
        "agreed": {"type": "agreement", "task": task},
        "site": {"type": "meta", "meta": "site"},
    }
    with transaction() as conn:
        for position, (key, source) in enumerate(columns.items()):
            made = {
                "key": key,
                "name": key,
                "source": source,
                "position": position,
                "format": "number" if key != "site" else "text",
            }
            add_column(conn, repo.project_scope, ColumnDoc.model_validate(made))
    repo.annotations.replace(image_id, [_box("car")], user_id=None)
    sha = committing.commit(repo, "one car").sha
    repo.annotations.replace(image_id, [_box("car"), _box("bus")], user_id=None)

    def record(source) -> dict:
        path = VFExporter(project=source, path=str(tmp_path), format="VISIOFIRM_JSONL").export()
        with zipfile.ZipFile(path) as archive:
            return json.loads(archive.read("visiofirm.jsonl"))

    assert record(repo)["columns"]["cars"]["num"] == 2
    of_version = record(snapshots.snapshot(repo, sha))
    assert (len(of_version["objects"]), list(of_version["columns"])) == (1, ["site"])


def test_a_frame_is_saved_with_the_classes_there_are(tmp_path: Path) -> None:
    repo, _ = _project(tmp_path, SetupType.VIDEO_DETECTION)
    video_id = repo.videos.add(VideoRecord(0, str(tmp_path / "a.mp4"), "a.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    with pytest.raises(ValidationFailed, match="'lorry' is not a class"):
        saving.save_frame(repo, video_id, 1, [_box("lorry")], user_id=_owner())
    saved, _ = saving.save_frame(repo, video_id, 1, [_box("car")], user_id=_owner())
    assert saved == 1
