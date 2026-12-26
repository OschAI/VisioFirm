"""What each bulk action writes, says and refuses, one act on many images."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm import events
from visiofirm.core.actor import Actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import BulkRequest
from visiofirm.schemas.labels import ItemResponseSave, SchemaUpdate
from visiofirm.services import bulk
from visiofirm.services.annotating import proposals
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import answers, storing

NAMES = ["a.png", "b.png", "c.png"]
FIELDS: list[dict[str, object]] = [
    {"key": "place", "type": "choice", "options": ["in", "out"]},
    {"key": "kinds", "type": "multi", "options": ["wet", "dark", "far"], "group": "Tags"},
    {"key": "stars", "type": "rating"},
]


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return _project(tmp_path, FIELDS)


def _project(root: Path, fields: list[dict[str, object]]) -> ProjectRepository:
    name = f"act-{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        root / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car", "bus"])
    made.images.add([(str(made.images.path(file)), 64, 48) for file in NAMES])
    document = read_schema(made).model_dump(mode="json") | {"fields": fields}
    apply_schema(made, SchemaUpdate.model_validate({"document": document, "confirm": True}))
    return made


@pytest.fixture
def heard() -> Iterator[list[events.Event]]:
    found: list[events.Event] = []
    events.subscribe("images.*", found.append)
    yield found
    events.unsubscribe(found.append)


def _run(repo: ProjectRepository, **body: object) -> dict[str, object]:
    actor = Actor(user_id=1, kind="human", channel="web")
    handle = JobHandle(Job(id="j", kind="bulk", key="k"))
    return bulk.run_bulk(repo, BulkRequest.model_validate(body), user_id=1, actor=actor, handle=handle)


def _tags(repo: ProjectRepository, key: str = "kinds") -> list[object]:
    return [answers.get_response(repo, r.image_id).values.get(key) for r in repo.images.all()]


def test_tags_are_added_set_and_removed(repo: ProjectRepository, heard: list[events.Event]) -> None:
    first = repo.images.all()[0].image_id
    storing.save_response(repo, first, ItemResponseSave(values={"kinds": ["wet"], "stars": 2}))
    given = {"action": "tag", "images": NAMES[:2]}
    assert _run(repo, **given, mode="add", value="dark") == {"updated": 2, "field": "kinds"}
    assert _tags(repo) == [["wet", "dark"], ["dark"], None]
    assert answers.get_response(repo, first).values["stars"] == 2
    _run(repo, **given, mode="remove", value=["dark"])
    assert _tags(repo) == [["wet"], None, None]
    _run(repo, action="tag", mode="set", value=["far", "wet"])
    assert _tags(repo) == [["far", "wet"]] * 3
    _run(repo, action="tag", mode="remove")
    assert _tags(repo) == [None] * 3
    assert [event.action for event in heard] == ["images.tagged"] * 4
    assert heard[0].details == {"count": 2, "field": "kinds", "value": "dark", "mode": "add"}


def test_a_field_with_one_choice_is_set_and_emptied(repo: ProjectRepository) -> None:
    _run(repo, action="tag", field="place", value="in")
    _run(repo, action="tag", images=["b.png"], field="place", value="out", mode="add")
    _run(repo, action="tag", field="place", value="in", mode="remove")
    assert _tags(repo, "place") == [None, "out", None]


def test_a_tagged_image_keeps_the_tag_its_answer_is_fetched_with(repo: ProjectRepository) -> None:
    """The stored tag is the one that reading the answer tells, so a save after it is not refused."""
    _run(repo, action="tag", value="wet")
    item = repo.images.all()[0].image_id
    read = answers.get_response(repo, item)
    saved = storing.save_response(repo, item, ItemResponseSave(values={}), if_match=read.etag)
    assert saved.values == {} and (read.origin, read.schema_version) == ("human", 3)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"field": "mood", "value": "x"}, "Unknown item field"),
        ({"field": "stars", "value": 1}, "Tags are choice or multi item fields"),
        ({"value": []}, "tag needs a value"),
    ],
)
def test_a_tag_that_no_field_takes_is_refused(
    repo: ProjectRepository, body: dict[str, object], reason: str
) -> None:
    with pytest.raises(ValidationFailed, match=reason):
        _run(repo, action="tag", **body)


def test_a_value_its_field_does_not_take_is_refused(repo: ProjectRepository) -> None:
    with pytest.raises(ValidationFailed, match="kinds: unknown choice"):
        _run(repo, action="tag", value="cold")
    assert _tags(repo) == [None] * 3


def test_a_field_called_tags_is_the_tags(tmp_path: Path) -> None:
    named = _project(tmp_path, [{"key": "tags", "type": "multi", "options": ["wet"]}])
    assert _run(named, action="tag", value="wet")["field"] == "tags"
    without = _project(tmp_path, FIELDS[2:])
    with pytest.raises(ValidationFailed, match="no tag fields"):
        _run(without, action="tag", value="wet")


def test_status_split_and_flags(repo: ProjectRepository, heard: list[events.Event]) -> None:
    chosen = {"images": NAMES[1:]}
    assert _run(repo, action="status", stage="in_review", **chosen) == {"updated": 2, "stage": "in_review"}
    assert _run(repo, action="split", split=" val ", **chosen) == {"updated": 2, "split": "val"}
    assert sorted(repo.images.splits().values()) == ["val", "val"]
    assert _run(repo, action="split", split="") == {"updated": 3, "split": None}
    assert repo.images.splits() == {}
    assert _run(repo, action="flag", reason=" dark ", **chosen) == {"flagged": 2}
    assert [(flag["reason"], flag["origin"], flag["created_by"]) for flag in repo.flags.all()] == [
        ("dark", "human", 1)
    ] * 2
    assert [(event.action, event.details) for event in heard] == [
        ("images.status", {"count": 2, "stage": "in_review"}),
        ("images.split", {"count": 2, "split": "val"}),
        ("images.split", {"count": 3, "split": None}),
        ("images.flagged", {"count": 2, "reason": "dark"}),
    ]
    with pytest.raises(ValidationFailed, match="A split name is"):
        _run(repo, action="split", split="a b")


def test_predictions_are_accepted_and_discarded(repo: ProjectRepository) -> None:
    for image, sure in zip(repo.images.all(), (0.9, 0.8, 0.2), strict=True):
        guess = Annotation(
            label="car", kind=AnnotationKind.RECT, box=BBox.from_sequence([1, 1, 5, 5]), confidence=sure
        )
        proposals.put_predictions(repo, image.image_id, [guess])
    accepted = _run(repo, action="accept_predictions", images=NAMES[1:], min_confidence=0.5)
    assert accepted == {"accepted": 1}
    assert _run(repo, action="discard_predictions", classes=["bus"]) == {"deleted": 0}
    assert _run(repo, action="discard_predictions") == {"deleted": 2}


def test_an_accept_takes_the_sure_ones_unless_it_says_otherwise(repo: ProjectRepository) -> None:
    """As over the API, where 0.5 is what is meant without a number; a discard takes every one."""
    image = repo.images.all()[0].image_id
    guesses = [
        Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(at, 1, 5, 5), confidence=sure)
        for at, sure in ((1, 0.9), (11, 0.5), (21, 0.3), (31, 0.1))
    ]
    proposals.put_predictions(repo, image, guesses)
    assert _run(repo, action="accept_predictions") == {"accepted": 2}
    assert _run(repo, action="accept_predictions", min_confidence=0.2) == {"accepted": 1}
    assert _run(repo, action="discard_predictions") == {"deleted": 1}


def test_images_there_are_not_and_nothing_to_export(repo: ProjectRepository) -> None:
    with pytest.raises(NotFound) as refused:
        _run(repo, action="status", stage="done", images=["a.png", "z.png"])
    assert refused.value.context == {"images": ["z.png"], "missing": 1}
    with pytest.raises(ValidationFailed, match="No images match the selection"):
        _run(repo, action="export", format="COCO", images=[])


def test_the_same_from_what_a_worker_is_sent(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk, "project_root", lambda name: repo.root)
    payload = {"project": repo.folder, "request": {"action": "flag"}, "user_id": 1, "actor_kind": "agent"}
    handle = JobHandle(Job(id="j", kind="bulk", key="k"))
    assert bulk.run_bulk_payload(handle, payload | {"session_id": "s1"}) == {"flagged": 3}
    assert {flag["origin"] for flag in repo.flags.all()} == {"agent:s1"}
