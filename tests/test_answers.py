"""An item's answers over HTTP: every kind of field, every kind of timeline item, and each refusal by its code."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection

import visiofirm
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.schemas.labels import ItemMetaPatch
from visiofirm.services.responses import metadata, storing

FIELDS: list[dict[str, object]] = [
    {"key": "sky", "type": "select", "options": ["sun", "rain"]},
    {"key": "side", "type": "choice", "options": ["left", "right"]},
    {"key": "tags", "type": "multi", "options": ["wet", "dark"]},
    {"key": "clear", "type": "bool"},
    {"key": "seen", "type": "boolean"},
    {"key": "speed", "type": "number", "min": 0, "max": 90.5},
    {"key": "people", "type": "count"},
    {"key": "stars", "type": "rating"},
    {"key": "code", "type": "text", "pattern": "[A-Z]{2}[0-9]"},
    {"key": "day", "type": "date"},
    {"key": "at", "type": "datetime"},
]
ANSWERS: dict[str, object] = {
    "sky": "rain",
    "side": "left",
    "tags": ["wet", "dark"],
    "clear": True,
    "seen": False,
    "speed": 12.5,
    "people": 3,
    "stars": 4,
    "code": "AB1",
    "day": "2026-02-28",
    "at": "2026-02-28T10:00:00+01:00",
}
REFUSED: dict[str, tuple[object, str]] = {
    "sky": ("snow", "must be one of sun, rain"),
    "side": (1, "must be one of left, right"),
    "tags": (["wet", "cold"], "unknown choice(s): cold"),
    "clear": ("yes", "must be true or false"),
    "seen": (1, "must be true or false"),
    "speed": (91, "must be at most 90.5"),
    "people": (1.5, "must be a whole number"),
    "stars": (6, "must be between 1 and 5"),
    "code": ("ab1", "must match [A-Z]{2}[0-9]"),
    "day": ("28.02.2026", "must be a date as YYYY-MM-DD"),
    "at": ("noon", "not a valid date-time: Invalid isoformat string: 'noon'"),
}
EMPTY: dict[str, object] = {
    "sky": "",
    "side": "",
    "tags": [],
    "clear": None,
    "seen": None,
    "speed": None,
    "people": None,
    "stars": None,
    "code": "",
    "day": "",
    "at": "",
}


def _signed_in(client: TestClient, name: str) -> dict[str, str]:
    username = f"{name}{uuid.uuid4().hex[:6]}"
    create_user(name.title(), "Answers", username, f"{username}@test.local", "pw-long-enough", "acme")
    return {"Authorization": f"Bearer {generate_api_key(get_user_by_username(username).id)}"}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    with TestClient(visiofirm.create_app()) as made:
        made.headers.update(_signed_in(made, "ada"))
        made.base_url = f"{made.base_url}/api/v1"
        yield made


def _project(client: TestClient, **body: object) -> tuple[str, ProjectRepository]:
    name = f"Answers{uuid.uuid4().hex[:8]}"
    made = client.post("/projects", json={"name": name, **body})
    assert made.status_code == 201, made.text
    return f"/projects/{name}", ProjectRepository.open(project_root(name))


def _change(client: TestClient, at: str, **parts: object) -> None:
    document = client.get(f"{at}/schema").json() | parts
    done = client.put(f"{at}/schema", json={"document": document, "confirm": True})
    assert done.status_code == 200, done.text


@pytest.fixture
def pictures(client: TestClient) -> tuple[str, list[int]]:
    """A project with a field of each type, and two images' answers."""
    at, repo = _project(client, setup_type="Bounding Box", classes=["car"])
    _change(client, at, fields=FIELDS)
    repo.images.add([(str(repo.images.path(name)), 64, 48) for name in ("a.png", "b.png")])
    return at, [record.image_id for record in repo.images.all()]


def _validated(client: TestClient, at: str, item: int, **body: object) -> list[dict[str, object]]:
    answer = client.post(f"{at}/items/{item}/response:validate", json=body)
    assert answer.status_code == 200, answer.text
    assert answer.json()["valid"] is not any(i["severity"] == "blocking" for i in answer.json()["issues"])
    return answer.json()["issues"]


def _codes(issues: list[dict[str, object]]) -> list[tuple[object, ...]]:
    return [(issue["code"], issue["field"], issue["task"], issue["label"]) for issue in issues]


# ---------------------------------------------------------------------- fields
def test_every_type_of_field_is_stored_and_read_back(
    client: TestClient, pictures: tuple[str, list[int]]
) -> None:
    at, [item, _other] = pictures
    saved = client.put(f"{at}/items/{item}/response", json={"values": ANSWERS})
    assert saved.status_code == 200, saved.text
    read = client.get(f"{at}/items/{item}/response")
    assert read.json() == saved.json()
    assert read.json()["values"] == read.json()["fields"] == ANSWERS
    assert read.json()["validation"] == [] and read.json()["origin"] == "human"
    assert read.headers["ETag"] == saved.headers["ETag"] == read.json()["etag"]


@pytest.mark.parametrize("key", list(REFUSED))
def test_a_value_that_does_not_fit_its_field_is_refused_with_the_reason(
    client: TestClient, pictures: tuple[str, list[int]], key: str
) -> None:
    at, [item, _other] = pictures
    value, reason = REFUSED[key]
    issue = {
        "severity": "blocking",
        "code": "invalid_value",
        "message": f"{key}: {reason}",
        "field": key,
        "task": None,
        "label": None,
    }
    assert _validated(client, at, item, values={key: value}) == [issue]
    refused = client.put(f"{at}/items/{item}/response", params={"draft": True}, json={"values": {key: value}})
    assert refused.status_code == 400
    assert refused.json()["detail"] == f"Response validation failed on {key}: {key}: {reason}"
    assert refused.json()["context"]["issues"] == [issue]
    assert client.get(f"{at}/items/{item}/response").json()["values"] == {}


def test_an_emptied_field_of_any_type_is_not_stored(
    client: TestClient, pictures: tuple[str, list[int]]
) -> None:
    at, [item, _other] = pictures
    client.put(f"{at}/items/{item}/response", json={"values": ANSWERS})
    emptied = client.put(f"{at}/items/{item}/response", json={"values": EMPTY})
    assert emptied.status_code == 200, emptied.text
    assert emptied.json()["values"] == {}


def test_an_unknown_field_is_refused(client: TestClient, pictures: tuple[str, list[int]]) -> None:
    at, [item, _other] = pictures
    assert _validated(client, at, item, values={"mood": "good"}) == [
        {
            "severity": "blocking",
            "code": "unknown_field",
            "message": "Unknown item field 'mood'",
            "field": "mood",
            "task": None,
            "label": None,
        }
    ]


def test_defaults_fill_what_is_shown_and_left_empty(client: TestClient) -> None:
    """The default first, then the metadata; neither where it does not fit, nor in a field that is hidden."""
    at, repo = _project(client, setup_type="Bounding Box", classes=["car"])
    fields = [
        {"key": "sky", "type": "select", "options": ["sun", "rain"], "default": "sun"},
        {"key": "drops", "type": "count", "default": 7, "show_if": {"field": "sky", "equals": "rain"}},
        {"key": "site", "type": "text", "default_from": "meta.site"},
        {"key": "floor", "type": "count", "default_from": "meta.floor"},
        {"key": "wall", "type": "count", "default_from": "meta.wall", "required": True},
        {"key": "roof", "type": "text", "required": True, "show_if": {"field": "sky", "in": ["rain"]}},
    ]
    _change(client, at, fields=fields)
    repo.images.add([(str(repo.images.path("a.png")), 64, 48)])
    [item] = [record.image_id for record in repo.images.all()]
    client.patch(f"{at}/items/{item}/meta", json={"meta": {"site": "north", "floor": "two"}})
    path = f"{at}/items/{item}/response"
    assert _codes(_validated(client, at, item)) == [("required", "wall", None, None)]
    draft = client.put(path, params={"draft": True}, json={"values": {}}).json()
    assert draft["values"] == {"sky": "sun", "site": "north"}
    assert [(issue["code"], issue["severity"]) for issue in draft["validation"]] == [("required", "warning")]
    rainy = client.put(path, params={"draft": True}, json={"values": {"sky": "rain", "wall": 1}}).json()
    assert rainy["values"] == {"sky": "rain", "drops": 7, "site": "north", "wall": 1}
    assert _codes(rainy["validation"]) == [("required", "roof", None, None)]


def test_a_field_that_a_default_shows_is_asked_for_wherever_it_is(client: TestClient) -> None:
    at, repo = _project(client, setup_type="Bounding Box", classes=["car"])
    shown = {"show_if": {"field": "sky", "equals": "rain"}}
    fields = [
        {"key": "drops", "type": "count", "default": 7, **shown},
        {"key": "roof", "type": "text", "required": True, **shown},
        {"key": "sky", "type": "select", "options": ["sun", "rain"], "default": "rain"},
    ]
    _change(client, at, fields=fields)
    repo.images.add([(str(repo.images.path("a.png")), 64, 48)])
    [item] = [record.image_id for record in repo.images.all()]
    assert _codes(_validated(client, at, item)) == [("required", "roof", None, None)]
    saved = client.put(f"{at}/items/{item}/response", json={"values": {"roof": "tin"}}).json()
    assert saved["values"] == {"sky": "rain", "drops": 7, "roof": "tin"}


def test_a_default_is_of_the_metadata_there_is_when_it_is_stored(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    at, repo = _project(client, setup_type="Bounding Box", classes=["car"])
    _change(client, at, fields=[{"key": "site", "type": "text", "default_from": "meta.site"}])
    repo.images.add([(str(repo.images.path("a.png")), 64, 48)])
    [item] = [record.image_id for record in repo.images.all()]
    client.patch(f"{at}/items/{item}/meta", json={"meta": {"site": "north"}})
    changing = storing.changing_items

    def after_another(items: list[tuple[ItemKind, int]]) -> AbstractContextManager[Connection]:
        metadata.patch_meta(repo, item, ItemMetaPatch(meta={"site": "south"}))
        return changing(items)

    monkeypatch.setattr(storing, "changing_items", after_another)
    saved = client.put(f"{at}/items/{item}/response", json={"values": {}}).json()
    assert saved["values"] == {"site": "south"} and saved["meta"] == {"site": "south"}


def test_what_a_response_says_of_itself(client: TestClient, pictures: tuple[str, list[int]]) -> None:
    at, [item, _other] = pictures
    path = f"{at}/items/{item}/response"
    first = client.get(path).json()
    assert (first["schema_version"], first["current_schema_version"], first["updated_at"]) == (2, 2, None)
    told = {"values": {"stars": 2}, "origin": "import", "confidence": 0.5, "schema_version": 1}
    saved = client.put(path, json=told, headers={"If-Match": first["etag"]}).json()
    assert (saved["origin"], saved["confidence"], saved["run_id"]) == ("import", 0.5, None)
    assert (saved["schema_version"], saved["current_schema_version"]) == (1, 2)
    again = client.put(path, json={"stars": 3}, headers={"If-Match": saved["etag"]}).json()
    assert again["values"] == {"stars": 3} and again["schema_version"] == 2 and again["updated_at"]
    newer = client.put(path, json={"values": {}, "schema_version": 3})
    assert newer.status_code == 400 and newer.json()["context"] == {"schema_version": 3}
    stale = client.put(path, json={"values": {}}, headers={"If-Match": saved["etag"]})
    assert stale.status_code == 412 and stale.json()["context"]["current_etag"] == again["etag"]


# ---------------------------------------------------------------- whose answer
def test_a_set_has_answers_of_its_own_which_only_its_annotator_writes(
    client: TestClient, pictures: tuple[str, list[int]]
) -> None:
    at, [item, other] = pictures
    name = at.rpartition("/")[2]
    made = client.post("/orgs", json={"name": f"Team {uuid.uuid4().hex[:6]}"}).json()
    client.put(f"/projects/{name}/organisation", json={"org": made["slug"]})
    mine = client.post(f"{at}/images/a.png/sets", json={"start": "blank"}).json()["id"]
    path = f"{at}/items/{item}/response"
    assert client.put(path, params={"set": mine}, json={"values": {"stars": 1}}).status_code == 200
    assert client.get(path, params={"set": mine}).json()["values"] == {"stars": 1}
    assert client.get(path).json()["values"] == {}
    elsewhere = f"{at}/items/{other}/response"
    for refused in (
        client.get(elsewhere, params={"set": mine}),
        client.put(elsewhere, params={"set": mine}, json={"values": {}}),
        client.get(path, params={"set": mine + 1000}),
    ):
        assert refused.status_code == 404, refused.text


# -------------------------------------------------------------------- timeline
TASKS: list[dict[str, object]] = [
    {"key": "drop", "type": "event", "classes": [{"name": "soft"}, {"name": "both"}]},
    {
        "key": "pick",
        "type": "event",
        "classes": [
            {
                "name": "case",
                "attributes": [
                    {"key": "size", "type": "select", "options": ["S", "M"], "default": "S"},
                    {"key": "by", "type": "text", "required": True},
                    {
                        "key": "note",
                        "type": "text",
                        "required": True,
                        "show_if": {"field": "size", "equals": "M"},
                    },
                ],
            },
            {"name": "both"},
        ],
    },
    {"key": "hidden", "type": "segment", "classes": [{"name": "hand"}]},
]


@pytest.fixture
def clip(client: TestClient) -> tuple[str, int, ProjectRepository]:
    at, repo = _project(client, setup_type="Video Detection", classes=["car"])
    [boxes] = client.get(f"{at}/schema").json()["tasks"]
    picks = {"key": "picks", "type": "count", "derive": {"task": "pick", "mode": "must_match"}}
    _change(client, at, tasks=[boxes, *TASKS], fields=[picks])
    video = VideoRecord(0, str(repo.videos_dir / "a.mp4"), "a.mp4", 4.0, 25.0, 100, 64, 48)
    return at, repo.videos.add(video), repo


def test_events_and_segments_are_stored_and_read_back(
    client: TestClient, clip: tuple[str, int, ProjectRepository]
) -> None:
    at, item, _repo = clip
    sent = {
        "values": {"picks": 1},
        "events": [
            {"label": "case", "frame": 50, "values": {"by": "ada"}, "origin": "import"},
            {"label": "both", "task": "drop", "start": 10},
        ],
        "segments": [{"label": "hand", "frame": 25, "end": 75}],
    }
    saved = client.put(f"{at}/items/{item}/response", json=sent)
    assert saved.status_code == 200, saved.text
    read = client.get(f"{at}/items/{item}/response").json()
    assert read == saved.json() and read["validation"] == []
    kept = ("task", "kind", "label", "frame", "end_frame", "seconds", "end_seconds", "values", "origin")
    assert [tuple(event[key] for key in kept) for event in read["events"]] == [
        ("drop", "event", "both", 10, None, 0.4, None, {}, "human"),
        ("pick", "event", "case", 50, None, 2.0, None, {"size": "S", "by": "ada"}, "import"),
    ]
    assert [tuple(segment[key] for key in kept) for segment in read["segments"]] == [
        ("hidden", "segment", "hand", 25, 75, 1.0, 3.0, {}, "human")
    ]


EVENT_FAULTS: dict[str, tuple[dict[str, object], tuple[object, ...], str]] = {
    "the class of two tasks": (
        {"label": "both", "frame": 1},
        ("missing_task", None, None, "both"),
        "Name the event task for 'both'",
    ),
    "a task there is not": (
        {"label": "case", "task": "lift", "frame": 1},
        ("unknown_task", None, "lift", "case"),
        "Unknown task 'lift'",
    ),
    "a task of segments": (
        {"label": "hand", "task": "hidden", "frame": 1},
        ("wrong_task_type", None, "hidden", "hand"),
        "Task 'hidden' is a segment task, not event",
    ),
    "a class of another task": (
        {"label": "soft", "task": "pick", "frame": 1},
        ("unknown_label", None, "pick", "soft"),
        "Task 'pick' has no class 'soft'",
    ),
    "a value its class has not": (
        {"label": "case", "frame": 1, "values": {"by": "ada", "mood": 1}},
        ("unknown_attribute", "mood", "pick", "case"),
        "Unknown attribute 'mood'",
    ),
    "a value that does not fit": (
        {"label": "case", "frame": 1, "values": {"by": "ada", "size": "L"}},
        ("invalid_value", "size", "pick", "case"),
        "size: must be one of S, M",
    ),
    "a required value left empty": (
        {"label": "case", "frame": 1, "values": {"by": "", "size": None}},
        ("required", "by", "pick", "case"),
        "by is required",
    ),
    "one that another value shows": (
        {"label": "case", "frame": 1, "values": {"by": "ada", "size": "M"}},
        ("required", "note", "pick", "case"),
        "note is required",
    ),
}


@pytest.mark.parametrize("fault", list(EVENT_FAULTS))
def test_an_event_is_refused_with_its_task_class_and_reason(
    client: TestClient, clip: tuple[str, int, ProjectRepository], fault: str
) -> None:
    at, item, _repo = clip
    event, code, message = EVENT_FAULTS[fault]
    [issue] = _validated(client, at, item, events=[event])
    assert _codes([issue]) == [code] and issue["message"] == message and issue["severity"] == "blocking"


@pytest.mark.parametrize("end", [None, 5, 3])
def test_a_segment_ends_after_it_starts(
    client: TestClient, clip: tuple[str, int, ProjectRepository], end: int | None
) -> None:
    at, item, _repo = clip
    issues = _validated(client, at, item, segments=[{"label": "hand", "frame": 5, "end_frame": end}])
    assert _codes(issues) == [("invalid_span", None, "hidden", "hand")]


def test_a_class_nobody_has_goes_to_the_only_task_there_is(
    client: TestClient, clip: tuple[str, int, ProjectRepository]
) -> None:
    at, item, _repo = clip
    issues = _validated(client, at, item, segments=[{"label": "foot", "frame": 5, "end_frame": 9}])
    assert _codes(issues) == [("unknown_label", None, "hidden", "foot")]


def test_a_count_is_that_of_its_events(client: TestClient, clip: tuple[str, int, ProjectRepository]) -> None:
    at, item, _repo = clip
    [issue] = _validated(client, at, item, values={"picks": 2}, events=[{"label": "soft", "frame": 1}])
    assert _codes([issue]) == [("count_mismatch", "picks", "pick", None)]
    assert issue["message"] == "picks is 2 but the event task 'pick' has 0 event(s)"


def test_an_archived_task_keeps_its_events_out_of_sight(
    client: TestClient, clip: tuple[str, int, ProjectRepository]
) -> None:
    at, item, repo = clip
    path = f"{at}/items/{item}/response"
    events = [{"label": "soft", "frame": 1}, {"label": "case", "frame": 2, "values": {"by": "ada"}}]
    assert client.put(path, json={"events": events}).status_code == 200
    repo.tasks.archive("drop")
    assert [event["label"] for event in client.get(path).json()["events"]] == ["case"]
    assert client.put(path, json={"events": []}).json()["events"] == []
    repo.tasks.archive("drop", archived=False)
    assert [event["label"] for event in client.get(path).json()["events"]] == ["soft"]


def test_only_a_video_has_a_timeline_and_it_has_one_answer(
    client: TestClient, pictures: tuple[str, list[int]], clip: tuple[str, int, ProjectRepository]
) -> None:
    at, [item, _other] = pictures
    issues = _validated(client, at, item, events=[{"label": "case", "frame": 1}])
    assert _codes(issues) == [("timeline_on_image", None, None, None)]
    at, video, _repo = clip
    refused = client.get(f"{at}/items/{video}/response", params={"set": 1})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Video responses have one answer per video (set=final)"


# ----------------------------------------------------------------- predictions
def test_the_runs_of_a_timelines_predictions_are_counted(
    client: TestClient, clip: tuple[str, int, ProjectRepository]
) -> None:
    at, item, _repo = clip
    path = f"{at}/items/{item}/response"

    def guess(label: str, frame: int) -> dict[str, object]:
        return {"label": label, "task": "drop", "frame": frame, "confidence": 0.5}

    def counted() -> dict[str, tuple[int, int, dict[str, int]]]:
        runs = client.get(f"{at}/runs").json()
        return {run["id"]: (run["image_count"], run["prediction_count"], run["by_class"]) for run in runs}

    first = client.put(path, json={"events": [guess("soft", 1), guess("both", 2)], "origin": "model:x"})
    run = first.json()["run_id"]
    assert {event["run_id"] for event in first.json()["events"]} == {run}
    assert counted() == {run: (1, 2, {"both": 1, "soft": 1})}
    client.put(path, json={"events": [guess("soft", 1)], "run_id": run})
    assert counted() == {run: (1, 1, {"soft": 1})}
    client.put(path, json={"events": [{"label": "soft", "frame": 1}]})
    assert counted() == {run: (0, 0, {})}
