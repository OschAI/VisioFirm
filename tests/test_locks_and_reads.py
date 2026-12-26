"""What each write reads under its locks, and the order in which it takes them.

Each of these fails when the one guard it is about is taken out; ``between`` puts the other write in the gap.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import pytest
from conftest import ensure_organisation
from fastapi import Response
from in_between import Write, between, race, refusals, tried
from sqlalchemy import insert, select

from visiofirm.api.v1 import annotations as routes
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.tables import agent_session, prediction_decision, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import PreconditionFailed
from visiofirm.schemas.annotations import AnnotationPatch
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.services import runs
from visiofirm.services.annotating import class_changes, proposals, saving, single, undoing
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.etags import etag
from visiofirm.services.versions import restoring

ROUNDS = 12


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Three images, each with a car a person drew and a bus a model proposes."""
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in range(3)])
    for image_id in _ids(made):
        made.annotations.replace(image_id, [_box("car")], user_id=None, mark_reviewed=False)
        made.predictions.put({image_id: [_box("bus", 0.5)]})
    return made


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Locks{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car", "bus", "van"])
    return made


def _box(label: str, confidence: float | None = None, run_id: str | None = None) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=confidence, run_id=run_id)


def _ids(repo: ProjectRepository) -> list[int]:
    return sorted(record.image_id for record in repo.images.all())


def _labels(repo: ProjectRepository, image_id: int, *, predictions: bool = False) -> list[str]:
    return [a.label for a in repo.annotations.of_image(image_id, predictions=predictions)]


# --------------------------------------------------------------------- read under the lock
def test_one_of_two_batches_with_the_same_tag_wins(repo: ProjectRepository) -> None:
    def batch(label: str, tag: str) -> Write:
        sent = {
            "annotations": {"i0.png": [{"label": label, "bbox": [1, 1, 5, 5]}]},
            "if_match": {"i0.png": tag},
            "mark_reviewed": False,
        }
        body = AnnotationBatch.model_validate(sent)
        return tried(lambda: save_batch(repo, body))

    first = _ids(repo)[0]
    for start in (lambda a, b: between(a, "FROM annotation WHERE", b), race):
        tag = etag(repo, first)
        results = list(start(batch("bus", tag), batch("van", tag)))
        [stale] = refusals(results)
        assert isinstance(stale, PreconditionFailed)
        assert _labels(repo, first) == ["bus" if results[0] is not stale else "van"]


def test_what_is_logged_is_what_was_accepted(repo: ProjectRepository) -> None:
    """The proposals are found, their images held, and the proposals found again."""
    first = _ids(repo)[0]

    def again() -> None:
        repo.predictions.put({first: [_box("van", 0.7), _box("van", 0.8)]}, replace=True)

    between(
        lambda: proposals.accept(repo, AnnotationScope(image_ids=[first])), "FROM annotation WHERE", again
    )
    accepted = sorted(set(_labels(repo, first)) - {"car"})
    with connection() as conn:
        decided = select(prediction_decision.c.label).where(
            prediction_decision.c.project_id == repo.project_id
        )
        assert sorted(set(conn.execute(decided).scalars())) == accepted


def test_a_frame_saved_beside_the_deletion_of_its_class(tmp_path: Path) -> None:
    clip = _project(tmp_path, SetupType.VIDEO_DETECTION)
    video_id = clip.videos.add(VideoRecord(0, str(tmp_path / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    clip.videos.frame_image_id(video_id, 1)
    _, removed = between(
        lambda: saving.save_frame(clip, video_id, 1, [_box("car")], user_id=None),
        "FROM project_class",
        tried(lambda: class_changes.delete_class(clip, "car", delete_annotations=True)),
    )
    assert removed == 1
    assert clip.annotations.matching() == []


def test_an_agents_undo_brings_back_what_was_there_when_it_wrote(repo: ProjectRepository) -> None:
    first, session = _ids(repo)[0], _session()
    with acting_as(Actor(user_id=_owner(), kind="agent", session_id=session)):
        between(
            lambda: saving.save_annotations(repo, first, [_box("bus")], mark_reviewed=False),
            "INSERT INTO agent_message",
            lambda: saving.save_annotations(repo, first, [_box("van")], mark_reviewed=False),
        )
    assert _labels(repo, first) == ["van"]
    undoing.undo_session(repo, session)
    assert _labels(repo, first) == ["van"]


def test_the_tag_of_a_change_is_not_that_of_the_next(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _ids(repo)[0]
    drawn = repo.annotations.of_image(first, predictions=False)[0].annotation_id
    assert drawn is not None
    change = single.patch_annotation

    with ThreadPoolExecutor(1) as other:

        def then_another(*args: object, **more: object) -> Annotation:
            changed = change(*args, **more)
            later.append(other.submit(saving.save_annotations, repo, first, [_box("van")]))
            wait(later, timeout=1)
            return changed

        later: list = []
        monkeypatch.setattr(single, "patch_annotation", then_another)
        response = Response()
        routes.patch_annotation(
            repo.folder, drawn, AnnotationPatch(label="bus"), None, repo, response, if_match=None
        )
        later[0].result(timeout=30)
    assert response.headers["ETag"] != etag(repo, first)


def test_a_page_has_the_tag_of_what_it_shows(repo: ProjectRepository) -> None:
    first = _ids(repo)[0]
    before, response = etag(repo, first), Response()
    page, _ = between(
        lambda: routes.get_annotations(repo.folder, "i0.png", None, repo, response, ref=None),
        "FROM annotation WHERE",
        lambda: saving.save_annotations(repo, first, [_box("van")]),
    )
    assert (page.etag, [a.label for a in page.annotations]) == (before, ["car"])


# -------------------------------------------------------------------------- one order
def _hold(repo: ProjectRepository, images: list[int]) -> None:
    with repo.project_scope.holding(images):
        pass


def _hold_all(repo: ProjectRepository, _images: list[int]) -> None:
    with repo.project_scope.changing_objects():
        pass


def _hold_versions(repo: ProjectRepository, images: list[int]) -> None:
    with atomic():
        restoring.hold(repo, images)


@pytest.mark.parametrize("take", [_hold, _hold_all, _hold_versions])
def test_images_are_held_in_the_order_of_their_ids(
    repo: ProjectRepository, take: Callable[[ProjectRepository, list[int]], None]
) -> None:
    """Whoever has the lowest is waited for before any other is taken."""
    images = _ids(repo)

    def one_by_one() -> None:
        with atomic(), connection() as conn:
            for image_id in images:
                repo.project_scope.hold_images(conn, [image_id])

    others = tried(lambda: take(repo, images[::-1]))
    assert not refusals(list(between(tried(one_by_one), "FROM image WHERE", others)))


def test_runs_change_their_counts_in_the_order_of_their_ids(repo: ProjectRepository) -> None:
    low, high = sorted(runs.create_run(repo, kind="detect", model=name).id for name in ("a", "b"))
    first, second, _ = _ids(repo)

    def store(image_id: int, *named: str) -> Write:
        return tried(lambda: repo.predictions.put({image_id: [_box("car", 0.5, run) for run in named]}))

    assert not refusals(
        list(between(store(first, low, high), "UPDATE prediction_run", store(second, high, low)))
    )
    assert not refusals(
        list(between(store(first, high, low), "UPDATE prediction_run", store(second, low, high)))
    )
    assert get_run(repo.project_scope, low).prediction_count == 4


def _owner() -> int:
    with connection() as conn:
        return conn.execute(select(users.c.id).order_by(users.c.id).limit(1)).scalar_one()


def _session() -> str:
    session = uuid.uuid4().hex[:16]
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=session, user_id=_owner(), channel="mcp"))
    return session


def test_calls_of_one_agent_session_that_share_a_run(repo: ProjectRepository) -> None:
    """The session's journal is held before the run, also when the journal has the image already."""
    known, *others = _ids(repo)

    def calls() -> list[Write]:
        who = Actor(user_id=_owner(), kind="agent", session_id=_session())
        run = runs.create_run(repo, kind="detect", model="m").id

        def call(image_id: int) -> Write:
            def write() -> object:
                with acting_as(who):
                    return proposals.put_predictions(repo, image_id, [_box("car", 0.5)], run_id=run)

            return tried(write)

        with acting_as(who):
            saving.save_annotations(repo, known, [_box("car")], mark_reviewed=False)
        return [call(image_id) for image_id in (known, *others)]

    first, second, _ = calls()
    assert not refusals(list(between(first, "UPDATE prediction_run", second)))
    first, second, _ = calls()
    assert not refusals(list(between(second, "INSERT INTO agent_message", first)))
    for _ in range(ROUNDS):
        first, second, _ = calls()
        assert not refusals(race(first, second))
