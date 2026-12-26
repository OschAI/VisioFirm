"""What deletes, relabels or accepts many objects does it to what was named: a filter that cannot be applied is
refused, and never falls away."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from conftest import ensure_organisation
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

import visiofirm
from visiofirm.agent import tools
from visiofirm.config import get_settings
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, run_prediction, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.bulk import BulkRequest
from visiofirm.schemas.classes import TaskCreate
from visiofirm.sdk import Client, Project
from visiofirm.services import annotation_tasks, runs
from visiofirm.services.annotating import many


def _project(kind: SetupType = SetupType.BOUNDING_BOX, images: int = 2) -> ProjectRepository:
    folder = get_settings().projects_dir / f"Narrow{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    if kind is not SetupType.MULTI_TASK:
        made.classes.add(["car", "bus"])
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in range(images)])
    return made


@pytest.fixture
def repo() -> ProjectRepository:
    """Two images, each with a car a person drew and a bus a model proposes."""
    made = _project()
    for image_id in _ids(made):
        made.annotations.replace(image_id, [_box("car")], user_id=None)
        made.predictions.put({image_id: [_box("bus", 0.5)]})
    return made


@pytest.fixture
def video() -> ProjectRepository:
    made = _project(SetupType.VIDEO_DETECTION, images=0)
    for name in ("one", "two"):
        path = str(made.root / f"{name}.mp4")
        video_id = made.videos.add(VideoRecord(0, path, f"{name}.mp4", 1.0, 5.0, 5, 64, 48))
        assert video_id is not None
        for frame in range(4):
            image_id = made.videos.frame_image_id(video_id, frame)
            made.annotations.replace(image_id, [_box("car")], user_id=None)
    return made


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    from visiofirm.accounts.user import generate_api_key

    ensure_organisation()
    with connection() as conn:
        owner = conn.execute(users.select().order_by(users.c.id).limit(1)).mappings().one()
    with TestClient(visiofirm.create_app()) as found:
        found.headers["Authorization"] = f"Bearer {generate_api_key(owner['id'])}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


def _box(label: str, confidence: float | None = None, task_id: int | None = None) -> Annotation:
    box = BBox(1, 1, 5, 5)
    return Annotation(label, AnnotationKind.RECT, box=box, confidence=confidence, task_id=task_id)


def _ids(repo: ProjectRepository) -> list[int]:
    return [record.image_id for record in repo.images.all()]


def _left(repo: ProjectRepository) -> int:
    return len(repo.annotations.matching())


# --------------------------------------------------------------- DELETE /annotations
@pytest.mark.parametrize(
    "asked",
    [
        {"start_frame": 1, "end_frame": 2},
        {"start_frame": 1},
        {"end_frame": 2},
        {"video_id": 0, "start_frame": 1},
        {"video_id": 0, "end_frame": 2},
        {"video_id": 0, "image": "i0.png"},
        {"image": ""},
    ],
    ids=str,
)
@pytest.mark.parametrize("dry_run", [True, False])
def test_an_incomplete_deletion_is_refused(
    client: TestClient, video: ProjectRepository, asked: dict[str, int | str], dry_run: bool
) -> None:
    if asked.get("video_id") == 0:
        asked = asked | {"video_id": video.videos.all()[0].video_id}
    answer = client.delete(f"/projects/{video.folder}/annotations", params={**asked, "dry_run": dry_run})
    expected = 404 if "image" in asked else 422
    assert answer.status_code == expected, answer.text
    assert _left(video) == 8


# What a neighbouring route takes, what is misspelt, and what would be cut to the last of two.
@pytest.mark.parametrize(
    "asked",
    ["class=car", "images=i0.png", "image_id=1", "origin=x", "run_id=x", "ref=mybranch", "dryrun=true"]
    + ["image=i0.png&image=i1.png", "task=a&task=b"],
)
def test_a_deletion_with_an_unknown_filter_is_refused(
    client: TestClient, repo: ProjectRepository, asked: str
) -> None:
    answer = client.delete(f"/projects/{repo.folder}/annotations?{asked}")
    assert (answer.status_code, answer.json()["error"]) == (422, "incomplete_scope"), answer.text
    assert f"'{asked.partition('=')[0]}'" in answer.json()["detail"]
    assert _left(repo) == 4


@pytest.mark.parametrize("asked", ["video_id=3", "images=i0.png", "classes=car", "min_confidence=0.8"])
def test_a_discard_with_an_unknown_filter_is_refused(
    client: TestClient, repo: ProjectRepository, asked: str
) -> None:
    answer = client.delete(f"/projects/{repo.folder}/predictions?{asked}")
    assert (answer.status_code, answer.json()["error"]) == (422, "incomplete_scope"), answer.text
    assert _left(repo) == 4


def test_a_filter_that_may_be_repeated_is_taken_whole(client: TestClient, repo: ProjectRepository) -> None:
    asked = "image=i0.png&image=i1.png&class=bus&class=car&dry_run=true"
    answer = client.delete(f"/projects/{repo.folder}/predictions?{asked}")
    assert answer.json()["would_delete"] == 2


def test_whatever_replaces_or_deletes_refuses_an_unknown_parameter(
    client: TestClient, repo: ProjectRepository
) -> None:
    """Left out, it would write main instead of a branch, every task instead of one, or for good and not on trial."""
    at, nothing = f"/projects/{repo.folder}", {"annotations": []}
    asked = [
        client.put(f"{at}/images/i0.png/annotations?branch=b", json=nothing),
        client.put(f"{at}/images/i0.png/predictions?tsk=box", json={"predictions": []}),
        client.post(f"{at}/annotations/batch?tsk=box", json={"annotations": {"i0.png": []}}),
        client.post(f"{at}/annotations/delete?tsk=box", json={}),
        client.post(f"{at}/predictions/accept?class=car", json={}),
        client.delete(f"{at}/classes/car?delete_annotations=true&dryrun=true"),
    ]
    assert [answer.json()["error"] for answer in asked] == ["incomplete_scope"] * len(asked)
    assert _left(repo) == 4


def test_whole_deletions_still_work(client: TestClient, video: ProjectRepository) -> None:
    at, (first, second) = f"/projects/{video.folder}/annotations", video.videos.all()
    some = {"video_id": first.video_id, "start_frame": 1, "end_frame": 2}
    assert client.delete(at, params={"video_id": 987654321}).json()["deleted"] == 0
    assert client.delete(at, params=some).json()["deleted"] == 2
    assert client.delete(at, params={"video_id": second.video_id}).json()["deleted"] == 4
    assert client.delete(at).json()["deleted"] == 2


def test_no_way_in_can_name_frames_without_their_video() -> None:
    with pytest.raises(ValidationFailed, match="video"):
        AnnotationScope(frame_range=(1, 2))
    with pytest.raises(ValidationFailed, match="exceeds"):
        AnnotationScope(video_id=1, frame_range=(2, 1))


# ------------------------------------------------------------------------ other ways in
def test_the_sdk_drops_no_filter() -> None:
    project = Project(Client("http://unused", api_key="k"), "Any")
    for narrowed in ({"origin": "agent:*"}, {"run_id": "r1"}):
        with pytest.raises(ValidationFailed, match=r"1\.4"):
            project.delete_annotations(predictions=True, **narrowed)


@pytest.mark.parametrize(
    "asked",
    [
        {"start_frame": 1, "end_frame": 2, "classes": ["car"]},
        {"end_frame": 2, "classes": ["car"]},
        {"video": 1, "classes": ["car"]},
        {"video_id": 0, "start_frame": 1},
        {"video_id": 0, "end_frame": 2},
        {"video_id": 0, "start_frame": 1, "end_frame": None},
    ],
    ids=str,
)
def test_an_agents_deletion_drops_no_filter(video: ProjectRepository, asked: dict[str, object]) -> None:
    if asked.get("video_id") == 0:
        asked = asked | {"video_id": video.videos.all()[0].video_id}
    with connection() as conn:
        owner = conn.execute(users.select().order_by(users.c.id).limit(1)).mappings().one()
    user = SimpleNamespace(id=owner["id"], username=owner["username"])
    ctx = tools.ToolContext(user=user)  # type: ignore[arg-type]
    answer = tools.call(ctx, "delete_annotations", {"project": video.folder, "confirm": True, **asked})
    assert answer.is_error and "Bad arguments" not in (answer.text or ""), answer
    assert _left(video) == 8


@pytest.mark.parametrize(
    "also", [{"filter": {"key": "class", "op": "eq", "value": "car"}}, {"queue": "review"}]
)
def test_a_bulk_action_takes_names_or_a_filter(also: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="images"):
        BulkRequest.model_validate({"action": "discard_predictions", "images": ["i0.png"], **also})


def test_an_origin_is_matched_as_written(repo: ProjectRepository) -> None:
    image_id = _ids(repo)[0]
    repo.predictions.put({image_id: [_box("car", 0.5)]}, origin="model:yolo_v8")
    repo.predictions.put({image_id: [_box("van", 0.5)]}, origin="model:yolo-v8")
    assert repo.predictions.discard(AnnotationScope(origin="model:yolo_v8")) == 1
    assert repo.predictions.discard(AnnotationScope(origin="model:%")) == 0
    assert repo.predictions.discard(AnnotationScope(origin="model:yolo*")) == 1


# ------------------------------------------------------------------- another project's, another task's
def test_predictions_are_not_added_to_another_projects_image(repo: ProjectRepository) -> None:
    other = _project()
    run = runs.create_run(repo, kind="detect", model="m")
    with pytest.raises(NotFound):
        repo.predictions.put({_ids(other)[0]: [_box("car", 0.5)]}, run_id=run.id)
    assert _left(other) == 0
    with connection() as conn:
        kept = run_prediction.select().where(run_prediction.c.run_id == run.id)
        assert conn.execute(kept).first() is None
    assert runs.list_runs(repo)[0].prediction_count == 0


def test_changes_by_id_stay_in_the_project(repo: ProjectRepository) -> None:
    other = _project()
    [theirs] = [a.annotation_id for a in repo.annotations.matching(kind="annotations")][:1]
    assert other.annotations.delete_many([theirs]) == 0
    assert other.annotations.relabel([theirs], "bus") == 0
    assert other.annotations.set_attributes([(theirs, '{"a":1}')]) == 0
    assert repo.annotations.get(theirs).label == "car"
    assert repo.annotations.get(theirs).attributes is None


def test_changes_by_id_stay_in_the_bound_task() -> None:
    project = _project(SetupType.MULTI_TASK)
    for key in ("one", "two"):
        annotation_tasks.add_task(project, TaskCreate(key=key, type="box", classes=["car", "bus"]))
    one, two = project.for_task("one"), project.for_task("two")
    image_id = _ids(project)[0]
    for bound in (one, two):
        bound.annotations.replace(image_id, [_box("car")], user_id=None)
        bound.predictions.put({image_id: [_box("car", 0.5)]})
    ids = [a.annotation_id for a in two.annotations.matching()]
    assert one.annotations.relabel(ids, "bus") == 0
    assert one.annotations.set_attributes([(i, '{"a":1}') for i in ids]) == 0
    assert one.annotations.delete_many(ids) == 0
    one.predictions.put({image_id: []}, replace=True)
    assert one.predictions.matching() == []
    assert {(a.label, a.attributes) for a in two.annotations.matching()} == {("car", None)}
    assert len(two.annotations.matching()) == 2


def test_a_save_names_only_runs_of_the_project(repo: ProjectRepository) -> None:
    theirs = runs.create_run(_project(), kind="detect", model="m").id
    for run_id in (theirs, "nosuchrun"):
        proposed = Annotation("bus", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=0.4, run_id=run_id)
        with pytest.raises(NotFound, match="run"):
            repo.predictions.put({_ids(repo)[0]: [proposed]})
        with pytest.raises(NotFound, match="run"):
            repo.annotations.replace(
                _ids(repo)[0], [proposed], user_id=None, mark_reviewed=False, keep_predictions=True
            )
    assert _left(repo) == 4


def test_clearing_stays_in_the_project(repo: ProjectRepository) -> None:
    assert many.clear(_project(), AnnotationScope(image_ids=[_ids(repo)[0]])) == 0
    assert _left(repo) == 4


def test_clearing_marks_the_images_it_changes(repo: ProjectRepository) -> None:
    def changed() -> list[object]:
        with connection() as conn:
            mine = image.c.project_id == repo.project_id
            found = select(image.c.updated_at).where(mine).order_by(image.c.id)
            return list(conn.execute(found).scalars())

    before = changed()
    many.clear(repo, AnnotationScope(image_ids=[_ids(repo)[0]]))
    after = changed()
    assert after[0] != before[0] and after[1] == before[1]
