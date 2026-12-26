"""An import of annotations that is cut off, and what is deleted while it reads.

It stores some images at a time, each time whole or not at all, and can be started again.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import ensure_organisation
from PIL import Image
from sqlalchemy import Connection, delete, event, func, select

from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation, frame, image, prediction_run, project, video, video_track
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, StorageFull
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.imports import project as importing
from visiofirm.services.imports import store
from visiofirm.services.imports.project import import_annotations

VIDEO_XML = """<annotations><meta><task><name>c.mp4</name></task></meta>
<track id="0" label="car"><box frame="0" xtl="1" ytl="1" xbr="9" ybr="9" outside="0"/></track>
<track id="1" label="car"><box frame="1" xtl="2" ytl="2" xbr="8" ybr="8" outside="0"/></track>
</annotations>"""


@contextmanager
def _full_disk_at(statement: str, nth: int) -> Iterator[None]:
    """The ``nth`` statement that begins so fails."""
    seen: list[str] = []

    def stop(_conn: Connection, _cursor: object, asked: str, *_rest: object) -> None:
        if asked.startswith(statement):
            seen.append(asked)
            if len(seen) == nth:
                raise StorageFull("The disk is full")

    event.listen(get_engine(), "before_cursor_execute", stop)
    try:
        yield
    finally:
        event.remove(get_engine(), "before_cursor_execute", stop)
    assert len(seen) >= nth, f"{statement!r} ran {len(seen)} times"


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Cut{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car"])
    return made


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Three pictures, the first with a car that a person drew."""
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    made.images_dir.mkdir(parents=True, exist_ok=True)
    for number in range(3):
        picture = made.images_dir / f"i{number}.png"
        Image.new("RGB", (64, 48), "white").save(picture)
        made.images.add([(str(picture), 64, 48)])
    first = made.images.all()[0].image_id
    made.annotations.replace(
        first, [Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5))], user_id=None
    )
    return made


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "video.xml").write_text(VIDEO_XML, encoding="utf-8")
    coco = {
        "images": [{"id": n, "file_name": f"i{n}.png"} for n in range(3)],
        "categories": [{"id": 1, "name": "car"}],
        "annotations": [{"id": n, "image_id": n, "category_id": 1, "bbox": [n, 2, 20, 20]} for n in range(3)],
    }
    (folder / "coco.json").write_text(json.dumps(coco), encoding="utf-8")
    return folder


def _count(*tables: object) -> list[int]:
    with connection() as conn:
        return [conn.execute(select(func.count()).select_from(table)).scalar_one() for table in tables]


def _state(repo: ProjectRepository) -> object:
    ids = [record.image_id for record in repo.images.all()]
    return [
        [repo.annotations.rows(image_id) for image_id in ids],
        [repo.images.is_reviewed(image_id) for image_id in ids],
        _count(annotation, prediction_run, video_track, frame),
    ]


@pytest.mark.parametrize(
    ("statement", "nth"),
    [
        ("INSERT INTO prediction_run ", 1),
        ("DELETE FROM annotation ", 2),
        ("INSERT INTO annotation ", 2),
        ("INSERT INTO annotation ", 3),
        ("INSERT INTO annotation_save", 1),
        ("UPDATE image SET stage", 1),
    ],
)
def test_an_import_cut_off_stores_nothing(
    repo: ProjectRepository, source: Path, statement: str, nth: int
) -> None:
    before = _state(repo)
    with _full_disk_at(statement, nth), pytest.raises(StorageFull):
        import_annotations(repo, source)
    assert _state(repo) == before
    assert import_annotations(repo, source) == 3


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    made.videos.add(VideoRecord(0, str(tmp_path / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    return made


@pytest.mark.parametrize(
    ("statement", "nth"), [("INSERT INTO video_track ", 2), ("INSERT INTO annotation ", 2)]
)
def test_tracks_cut_off_leave_no_track_and_no_frame(
    clip: ProjectRepository, source: Path, statement: str, nth: int
) -> None:
    before = _state(clip)
    with _full_disk_at(statement, nth), pytest.raises(StorageFull):
        import_annotations(clip, source)
    assert _state(clip) == before
    assert import_annotations(clip, source) == 2


@pytest.fixture
def one_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    for limit in ("FIRST", "LEAST", "MOST"):
        monkeypatch.setattr(store, limit, 1)


@pytest.mark.usefixtures("one_at_once")
@pytest.mark.parametrize(
    "statement", ["DELETE FROM annotation ", "INSERT INTO annotation ", "UPDATE image SET stage"]
)
def test_an_import_cut_off_later_has_stored_whole_pictures(
    repo: ProjectRepository, source: Path, statement: str
) -> None:
    before = _state(repo)[0]
    with _full_disk_at(statement, 2), pytest.raises(StorageFull):
        import_annotations(repo, source)
    first, *others = _state(repo)[0]
    assert [row["x"] for row in first] == [0]
    assert others == before[1:]
    assert _stages(repo) == ["done", "new", "new"]
    assert _run_counts(repo) == (1, 1)

    assert import_annotations(repo, source) == 3
    assert [[row["x"] for row in rows] for rows in _state(repo)[0]] == [[0], [1], [2]]
    assert _stages(repo) == ["done"] * 3


def _stages(repo: ProjectRepository) -> list[str]:
    with connection() as conn:
        chosen = select(image.c.stage).where(image.c.project_id == repo.project_id).order_by(image.c.id)
        return list(conn.execute(chosen).scalars())


@pytest.mark.usefixtures("one_at_once")
def test_tracks_cut_off_later_have_their_objects(clip: ProjectRepository, source: Path) -> None:
    with _full_disk_at("INSERT INTO annotation ", 2), pytest.raises(StorageFull):
        import_annotations(clip, source)
    [record] = clip.videos.all()
    assert [len(clip.annotations.of_image(f.image_id)) for f in clip.videos.frames(record.video_id)] == [1]
    assert len(clip.tracks.of_video(record.video_id)) == 1
    assert import_annotations(clip, source) == 2


@pytest.mark.usefixtures("one_at_once")
def test_others_can_write_while_an_import_is_stored(
    repo: ProjectRepository, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    last = repo.images.all()[-1].image_id
    seen: list[int] = []

    def somebody_saves() -> None:
        drawn = [Annotation("car", AnnotationKind.RECT, box=BBox(9, 9, 5, 5))]
        repo.annotations.replace(last, drawn, user_id=None)
        seen.append(_run_counts(repo)[0])

    def turn() -> None:
        thread = threading.Thread(target=somebody_saves)
        thread.start()
        thread.join()

    monkeypatch.setattr(store, "let_others_write", turn)
    assert import_annotations(repo, source) == 3
    assert seen == [1, 2]
    assert _run_counts(repo) == (3, 3)


def _while_reading(monkeypatch: pytest.MonkeyPatch, name: str, happens: Callable[[], None]) -> None:
    """``happens`` once everything is read and before it is stored."""
    store = getattr(importing, name)

    def later(*args: object) -> object:
        happens()
        return store(*args)

    monkeypatch.setattr(importing, name, later)


def _delete(table: object, wanted: object) -> None:
    with transaction() as conn:
        conn.execute(delete(table).where(wanted))


def test_a_picture_deleted_meanwhile_is_left_out(
    repo: ProjectRepository, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = repo.images.all()[1].image_id
    _while_reading(monkeypatch, "store_objects", lambda: _delete(image, image.c.id == gone))
    assert import_annotations(repo, source) == 2
    assert [len(repo.annotations.of_image(r.image_id)) for r in repo.images.all()] == [1, 1]
    assert _run_counts(repo) == (2, 2)


def _run_counts(repo: ProjectRepository) -> tuple[int, int]:
    columns = (prediction_run.c.image_count, prediction_run.c.prediction_count)
    with connection() as conn:
        found = conn.execute(select(*columns).where(prediction_run.c.project_id == repo.project_id)).one()
    return found[0], found[1]


def test_an_import_into_a_project_deleted_meanwhile_is_refused(
    repo: ProjectRepository, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    others = _count(annotation, prediction_run)
    _while_reading(monkeypatch, "store_objects", lambda: _delete(project, project.c.id == repo.project_id))
    with pytest.raises(NotFound, match="Project not found"):
        import_annotations(repo, source)
    assert _count(annotation, prediction_run) == [others[0] - 1, others[1]]


def test_a_video_deleted_meanwhile_is_named(
    clip: ProjectRepository, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [record] = clip.videos.all()
    _while_reading(monkeypatch, "store_tracks", lambda: _delete(video, video.c.id == record.video_id))
    rejected: list[RejectedFile] = []
    assert import_annotations(clip, source, rejected=rejected) == 0
    assert [(r.filename, r.reason) for r in rejected] == [
        ("coco.json", "annotations of videos are imported from CVAT XML only"),
        ("video.xml", "the video was deleted while the file was read"),
    ]
