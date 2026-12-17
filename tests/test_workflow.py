"""The team workflow: stages, assignment, the queue, soft claims, skips, review and issues."""

from __future__ import annotations

import io
from datetime import UTC, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

pytestmark = pytest.mark.slow

BOX = {"label": "car", "x": 4, "y": 4, "width": 20, "height": 20}
PEOPLE = ("wflead", "wfann", "wfmate", "wfview")


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (40, 48, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in PEOPLE:
        create_user(name.title(), "Team", name, f"{name}@wf.local", "pw", "acme")
        keys[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        org = client.post("orgs", json={"name": "Workflow Lab"}, headers=keys["wflead"]).json()["slug"]
        for name, role in (("wfann", "editor"), ("wfmate", "editor"), ("wfview", "viewer")):
            client.put(f"orgs/{org}/members", json={"username": name, "role": role}, headers=keys["wflead"])
        yield client, keys, org


@pytest.fixture
def project(api, request):
    """A fresh project of four images for each test, with its workflow settings."""
    client, keys, org = api
    name = f"Flow{request.node.name.split('test_')[-1][:40]}"
    made = client.post(
        "projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": org},
        headers=keys["wflead"],
    )
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    client.post(
        f"projects/{name}/images",
        files=[("files", (f"i{i}.png", _png(i), "image/png")) for i in range(4)],
        headers=keys["wflead"],
    )

    def configure(**workflow: object) -> None:
        changed = client.patch(
            f"projects/{name}/settings", json={"workflow": workflow}, headers=keys["wflead"]
        )
        assert changed.status_code == 200, changed.text

    return name, configure


def _ok(response, code: int = 200) -> dict:
    assert response.status_code == code, response.text
    return response.json() if code != 204 else {}


def _next(client, name, headers, kind="annotate") -> str | None:
    found = _ok(client.post(f"projects/{name}/queue/next", params={"kind": kind}, headers=headers))
    return found["image"]["image"] if found["image"] else None


def _images(client, name, headers, **params) -> dict[str, dict]:
    listed = _ok(client.get(f"projects/{name}/images", params=params, headers=headers))
    return {image["filename"]: image for image in listed}


def _save(client, name, filename, headers, *, draft=False):
    body = {"annotations": [BOX], "draft": draft}
    return _ok(client.put(f"projects/{name}/images/{filename}/annotations", json=body, headers=headers))


def _assign(client, name, headers, images, to, **extra):
    return client.post(
        f"projects/{name}/assignments", json={"images": images, "to": to, **extra}, headers=headers
    )


def test_an_image_moves_from_new_to_done(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    ann = keys["wfann"]
    assert {i["stage"] for i in _images(client, name, ann).values()} == {"new"}
    _save(client, name, "i0.png", ann, draft=True)
    assert _images(client, name, ann)["i0.png"]["stage"] == "in_progress"
    _save(client, name, "i0.png", ann)
    image = _images(client, name, ann)["i0.png"]
    assert (image["stage"], image["reviewed"]) == ("done", True)
    assert list(_images(client, name, ann, stage="done")) == ["i0.png"]


def test_assigned_images_come_first_and_stay_with_their_assignee(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    made = _ok(_assign(client, name, lead, ["i2.png"], ["wfann"]))
    assert made == {"images": 1, "tasks": 1}
    assert [a["name"] for a in _images(client, name, lead)["i2.png"]["assignees"]] == ["Wfann Team"]
    assert _next(client, name, ann) == "i2.png"
    # Someone else's image is not in your queue, and the grid's "My queue" agrees.
    assert "i2.png" not in _images(client, name, mate, queue="annotate")
    queue = _ok(client.get(f"projects/{name}/queue", headers=ann))
    assert (queue["remaining"], queue["assigned"]) == (4, 1)
    # Back to the pool: anyone may take it, once wfann has closed it.
    assert _ok(_assign(client, name, lead, ["i2.png"], []))["tasks"] == 0
    assert "i2.png" not in _images(client, name, mate, queue="annotate")
    assert client.post(f"projects/{name}/images/i2.png/release", headers=ann).status_code == 204
    assert "i2.png" in _images(client, name, mate, queue="annotate")


def test_split_evenly_shares_the_images(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    lead = keys["wflead"]
    files = [f"i{i}.png" for i in range(4)]
    assert _ok(_assign(client, name, lead, files, ["wfann", "wfmate"], split=True))["tasks"] == 4
    owners = [i["assignees"][0]["name"] for i in _images(client, name, lead).values()]
    assert sorted(owners) == ["Wfann Team"] * 2 + ["Wfmate Team"] * 2


def test_only_reviewers_assign_and_only_editors_take_work(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    assert _assign(client, name, keys["wfview"], ["i0.png"], ["wfann"]).status_code in (403, 404)
    assert _assign(client, name, keys["wflead"], ["i0.png"], ["wfview"]).status_code == 400
    assert _assign(client, name, keys["wflead"], ["i0.png"], ["nobody"]).status_code == 400
    assert _assign(client, name, keys["wflead"], ["nope.png"], ["wfann"]).status_code == 404


def test_a_claim_shows_and_holds_the_image_back_but_never_blocks_a_save(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    ann, mate = keys["wfann"], keys["wfmate"]
    task = _ok(client.post(f"projects/{name}/images/i0.png/claim", headers=ann))
    assert [c["name"] for c in task["claims"]] == ["Wfann Team"]
    assert [c["name"] for c in _images(client, name, mate)["i0.png"]["claims"]] == ["Wfann Team"]
    assert _next(client, name, mate) == "i1.png"
    _save(client, name, "i0.png", mate)  # soft: someone else's claim refuses nothing
    # The work is done, so the claims on it go, and looking at a done image claims nothing.
    assert _images(client, name, mate)["i0.png"]["claims"] == []
    assert _ok(client.post(f"projects/{name}/images/i0.png/claim", headers=ann))["claims"] == []

    # A claim lapses ten minutes after its last heartbeat.
    from sqlalchemy import update

    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import _now, image_claim

    _ok(client.post(f"projects/{name}/images/i2.png/claim", headers=ann))
    with transaction() as conn:
        conn.execute(update(image_claim).values(claimed_at=_now() - timedelta(minutes=11)))
    assert _images(client, name, mate)["i2.png"]["claims"] == []
    _ok(client.post(f"projects/{name}/images/i1.png/claim", headers=mate))
    _ok(client.post(f"projects/{name}/images/i1.png/release", headers=mate), 204)
    assert _images(client, name, ann)["i1.png"]["claims"] == []


def test_skip_routing(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    ann, mate = keys["wfann"], keys["wfmate"]

    def skip(filename, headers, reason=""):
        return client.post(
            f"projects/{name}/images/{filename}/skip", json={"reason": reason}, headers=headers
        )

    _ok(skip("i0.png", ann))  # requeue: back at the end of your queue
    order = [_next(client, name, ann)]
    assert order == ["i1.png"]
    for filename in ("i1.png", "i2.png", "i3.png"):
        _save(client, name, filename, ann)
    assert _next(client, name, ann) == "i0.png"

    configure(skip="others", skip_comment=True)
    assert skip("i0.png", ann).status_code == 400
    _ok(skip("i0.png", ann, "too blurry"))
    assert _next(client, name, ann) is None
    assert _next(client, name, mate) == "i0.png"
    found = _ok(client.get(f"projects/{name}/images/i0.png/comments", headers=ann))
    assert found[-1]["body"] == "Skipped: too blurry"

    configure(skip="ignore")
    assert _next(client, name, mate) is None
    # Given to someone, a skipped image is theirs again.
    _ok(_assign(client, name, keys["wflead"], ["i0.png"], ["wfmate"]))
    assert _next(client, name, mate) == "i0.png"


def test_review_reject_rework_and_accept(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all")
    _save(client, name, "i0.png", ann)
    image = _images(client, name, ann)["i0.png"]
    assert (image["stage"], image["reviewed"]) == ("submitted", False)

    # Nobody reviews their own work, by default.
    assert _next(client, name, ann, "review") is None
    refused = client.post(f"projects/{name}/images/i0.png/review", json={"decision": "accept"}, headers=ann)
    assert refused.status_code == 403
    assert _next(client, name, lead, "review") == "i0.png"
    assert _images(client, name, lead)["i0.png"]["stage"] == "in_review"
    _ok(client.post(f"projects/{name}/images/i0.png/release", headers=lead), 204)
    assert _images(client, name, lead)["i0.png"]["stage"] == "submitted"

    review = f"projects/{name}/images/i0.png/review"
    assert client.post(review, json={"decision": "reject"}, headers=lead).status_code == 400
    task = _ok(
        client.post(
            review,
            json={"decision": "reject", "comment": "Box too loose", "category": "inaccurate_shape"},
            headers=lead,
        )
    )
    assert task["stage"] == "rework"
    issues = _ok(client.get(f"projects/{name}/comments", params={"kind": "issue"}, headers=ann))
    assert [(i["body"], i["category"]) for i in issues] == [("Box too loose", "inaccurate_shape")]
    assert _images(client, name, ann)["i0.png"]["open_issues"] == 1
    # Rework goes back to whoever submitted it.
    assert _next(client, name, ann) == "i0.png"
    assert "i0.png" not in _images(client, name, mate, queue="annotate")

    _save(client, name, "i0.png", ann)
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    # A reviewer's approval of the annotation accepts it.
    _save(client, name, "i0.png", lead)
    image = _images(client, name, lead)["i0.png"]
    assert (image["stage"], image["reviewed"], image["annotator"]) == ("done", True, "W.T")


def test_reject_to_others_and_to_a_named_person(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all", reject="others")
    _save(client, name, "i0.png", ann)
    reject = {"decision": "reject", "comment": "Missed a dog", "category": "missing_object"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    assert "i0.png" not in _images(client, name, ann, queue="annotate")
    assert _next(client, name, mate) == "i0.png"
    _save(client, name, "i0.png", mate)
    named = {**reject, "assignee": "wfann"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=named, headers=lead))
    assert _next(client, name, ann) == "i0.png"
    accepted = client.post(f"projects/{name}/images/i0.png/review", json={"decision": "accept"}, headers=lead)
    assert accepted.status_code == 409  # in rework: nothing to accept


def test_sampling_reviews_a_share(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    configure(review="sample", review_sample=50)
    for i in range(4):
        _save(client, name, f"i{i}.png", keys["wfann"])
    stages = [i["stage"] for i in _images(client, name, keys["wfann"]).values()]
    assert set(stages) <= {"submitted", "done"} and len(stages) == 4


def test_task_limit(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    ann = keys["wfann"]
    configure(task_limit=1)
    _save(client, name, "i0.png", ann)
    found = _ok(client.post(f"projects/{name}/queue/next", headers=ann))
    assert found["image"] is None
    assert (found["queue"]["submitted"], found["queue"]["limit_reached"]) == (1, True)


def test_overlap_each_person_passes_then_a_reviewer_merges(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(overlap=2)
    # Both get the same image: a claim is one person's on their own pass.
    assert _next(client, name, ann) == "i0.png"
    assert _next(client, name, mate) == "i0.png"
    for headers in (ann, mate):
        set_id = _ok(client.post(f"projects/{name}/images/i0.png/sets", json={}, headers=headers), 201)["id"]
        body = {"annotations": [BOX], "submit": True}
        _ok(client.put(f"projects/{name}/sets/{set_id}/annotations", json=body, headers=headers))
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    assert _next(client, name, lead) == "i1.png"  # two passes are in: not handed out again

    reject = {"decision": "reject", "comment": "Disagree on the car"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    sets = _ok(client.get(f"projects/{name}/images/i0.png/sets", headers=lead))["sets"]
    assert {s["status"] for s in sets} == {"draft"}
    assert _next(client, name, ann) == "i0.png"

    refused = client.patch(f"projects/{name}/settings", json={"workflow": {"overlap": 0}}, headers=lead)
    assert refused.status_code == 422


def test_one_head_per_place_with_overlap(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(overlap=2)
    _ok(_assign(client, name, lead, ["i0.png"], ["wfann"]))
    assert _next(client, name, ann) == "i0.png"
    # wfann has it open and was given it: one person, not two.
    assert _next(client, name, mate) == "i0.png"
    assert _next(client, name, lead) == "i1.png"


def test_a_pass_waits_for_a_reviewer_to_merge_it(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann = keys["wflead"], keys["wfann"]

    def submit_pass(filename: str) -> None:
        set_id = _ok(client.post(f"projects/{name}/images/{filename}/sets", json={}, headers=ann), 201)["id"]
        body = {"annotations": [BOX], "submit": True}
        _ok(client.put(f"projects/{name}/sets/{set_id}/annotations", json=body, headers=ann))

    submit_pass("i0.png")
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    assert _next(client, name, ann) == "i1.png"

    # With several passes, approving the final annotation is a reviewer's merge:
    # not one of the passes, nor, under review, the work of someone who made one.
    configure(overlap=2, review="all")
    submit_pass("i2.png")
    _save(client, name, "i2.png", ann)
    image = _images(client, name, ann)["i2.png"]
    assert (image["stage"], image["reviewed"]) == ("in_progress", False)
    _save(client, name, "i2.png", lead)
    assert _images(client, name, lead)["i2.png"]["stage"] == "done"


def test_only_a_reviewer_approves_what_waits_for_one(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann = keys["wflead"], keys["wfann"]
    configure(review="all", reject="none")
    _save(client, name, "i0.png", ann)
    _save(client, name, "i0.png", ann)  # approving it again does not review it
    image = _images(client, name, ann)["i0.png"]
    assert (image["stage"], image["reviewed"]) == ("submitted", False)
    # Rejected with nobody to rework it, the reviewer's fix is the acceptance.
    reject = {"decision": "reject", "comment": "Fix the box"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    _save(client, name, "i0.png", lead)
    assert _images(client, name, lead)["i0.png"]["stage"] == "done"


def test_tasks_close_with_the_image_and_skips_keep_their_place(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all")
    # Given to two people, the image is finished by whoever submits it first.
    _ok(_assign(client, name, lead, ["i0.png"], ["wfann", "wfmate"]))
    _save(client, name, "i0.png", ann)
    assert _images(client, name, lead)["i0.png"]["assignees"] == []
    # A reviewer who skips gives the image back to the other reviewers.
    assert _next(client, name, lead, "review") == "i0.png"
    _ok(client.post(f"projects/{name}/images/i0.png/skip", json={"kind": "review"}, headers=lead))
    assert _images(client, name, lead)["i0.png"]["stage"] == "submitted"
    # Rework skipped goes behind the rest of the queue.
    reject = {"decision": "reject", "comment": "Too loose"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    assert _next(client, name, ann) == "i0.png"
    _ok(client.post(f"projects/{name}/images/i0.png/skip", json={}, headers=ann))
    assert _next(client, name, ann) == "i1.png"
    # Splitting among nobody returns the images to the pool.
    assert _ok(_assign(client, name, lead, ["i1.png"], [], split=True, kind="review"))["tasks"] == 0
    del mate


def test_only_people_who_see_the_project_take_its_work(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    lead = keys["wflead"]
    _ok(client.put(f"projects/{name}/visibility", json={"visibility": "private"}, headers=lead))
    assert _assign(client, name, lead, ["i0.png"], ["wfann"]).status_code == 400
    _ok(_assign(client, name, lead, ["i0.png"], ["wflead"]))


def test_issues_open_threads_and_count_with_flags(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    ann = keys["wfann"]
    comments = f"projects/{name}/images/i1.png/comments"
    issue = _ok(
        client.post(comments, json={"body": "Wrong class", "kind": "issue", "x": 5, "y": 6}, headers=ann), 201
    )
    assert (issue["kind"], issue["category"], issue["x"]) == ("issue", "other", 5)
    reply = client.post(comments, json={"body": "no", "kind": "issue", "parent_id": issue["id"]}, headers=ann)
    assert reply.status_code == 400
    _ok(client.post(comments, json={"body": "just a note"}, headers=ann), 201)
    _ok(client.post(f"projects/{name}/images/i1.png/flags", json={"reason": "unsure"}, headers=ann), 201)
    image = _images(client, name, ann)["i1.png"]
    assert (image["open_issues"], image["open_comments"], image["open_flags"]) == (2, 2, 1)
    _ok(client.patch(f"projects/{name}/comments/{issue['id']}", json={"resolved": True}, headers=ann))
    assert _images(client, name, ann)["i1.png"]["open_issues"] == 1


def test_workflow_events(api, project) -> None:
    from visiofirm import events

    client, keys, _ = api
    name, configure = project
    seen: list[str] = []

    def record(event: events.Event) -> None:
        seen.append(event.action)

    events.subscribe("image.*", record)
    events.subscribe("issue.*", record)
    try:
        configure(review="all")
        _ok(_assign(client, name, keys["wflead"], ["i0.png"], ["wfann"]))
        _save(client, name, "i0.png", keys["wfann"])
        body = {"decision": "reject", "comment": "Again"}
        _ok(client.post(f"projects/{name}/images/i0.png/review", json=body, headers=keys["wflead"]))
    finally:
        events.unsubscribe(record)
    assert seen == ["image.assigned", "image.submitted", "issue.created", "image.rejected"]


def test_the_agent_tools_work_a_queue(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    configure(review="all")

    def call(who: str, tool: str, **arguments: object) -> dict:
        out = _ok(
            client.post(
                f"agent/tools/{tool}", json={"arguments": {"project": name, **arguments}}, headers=keys[who]
            )
        )
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    assert call("wflead", "assign_images", images=["i1.png"], to=["wfann"]) == {"images": 1, "tasks": 1}
    assert call("wfann", "next_task", peek=True)["queue"]["assigned"] == 1
    task = call("wfann", "next_task")["image"]
    assert (task["image"], task["editing"], task["assignees"]) == ("i1.png", ["Wfann Team"], ["Wfann Team"])
    assert call("wfann", "claim_image", image="i1.png", release=True)["released"] is True
    assert call("wfann", "claim_image", image="i1.png")["editing"] == ["Wfann Team"]
    assert call("wfann", "skip_image", image="i0.png", reason="not sure")["stage"] == "new"
    _save(client, name, "i1.png", keys["wfann"])
    rejected = call("wflead", "review_image", image="i1.png", decision="reject", comment="Too loose")
    assert rejected["stage"] == "rework"
    issues = call("wfann", "list_comments", issues=True)["comments"]
    assert [(c["kind"], c["category"]) for c in issues] == [("issue", "other")]
    call("wfann", "add_comment", image="i2.png", body="Cut off", issue="missing_object", x=3, y=4)
    assert len(call("wfann", "list_comments", issues=True)["comments"]) == 2


def test_the_editor_and_settings_pages_show_the_workflow(api, project) -> None:
    import json
    import re

    import visiofirm

    name, _configure = project

    def editor(person: str) -> tuple[str, dict, TestClient]:
        browser = TestClient(visiofirm.create_app())
        browser.post("/auth/login", data={"identifier": person, "password": "pw"})
        page = browser.get(f"/annotation/{name}").text
        config = re.search(r'<script id="app-config" type="application/json">(.*?)</script>', page, re.S)
        return page, json.loads(config.group(1)), browser

    # A viewer looks; the workflow is for those who change the project.
    page, config, _ = editor("wfview")
    assert config["workflow"] is False and 'id="next-task-btn"' not in page
    page, config, browser = editor("wflead")
    assert config["workflow"] is True and config["canReview"] is True
    assert set(config["team"]) == {"wflead", "wfann", "wfmate"}
    assert 'data-queue="annotate"' in page and 'data-queue="review"' in page and 'id="assign-btn"' in page
    assert 'id="workflow-form"' in browser.get(f"/projects/{name}/settings").text


def test_the_migration_keeps_every_row_on_sqlite(tmp_path):
    """0013 adds columns in place: rebuilding ``image`` with foreign keys on would cascade."""
    from datetime import datetime

    from alembic import command
    from sqlalchemy import func, select

    from visiofirm.db import tables as t
    from visiofirm.db.engine import create
    from visiofirm.db.schema import _config

    engine = create(f"sqlite:///{tmp_path / 'upgrade.db'}")
    config = _config()
    config.attributes["connection"] = engine
    command.upgrade(config, "0013_team_workflow")
    now = datetime.now(UTC)
    with engine.begin() as conn:
        org = conn.execute(t.organisation.insert().values(name="Kept", slug="kept")).inserted_primary_key[0]
        user = conn.execute(
            t.users.insert().values(
                username="keeper", email="k@k.local", password_hash="x", first_name="K", last_name="P"
            )
        ).inserted_primary_key[0]
        project = conn.execute(
            t.project.insert().values(folder="kept", name="Kept", org_id=org, setup_type="Bounding Box")
        ).inserted_primary_key[0]
        image = conn.execute(
            t.image.insert().values(project_id=project, path="a.png", width=8, height=8)
        ).inserted_primary_key[0]
        conn.execute(t.annotation.insert().values(image_id=image, kind="rect", label="car", created_at=now))
        conn.execute(t.image_comment.insert().values(image_id=image, author_id=user, body="kept"))

    def counts() -> list[int]:
        with engine.connect() as conn:
            return [
                conn.scalar(select(func.count()).select_from(table))
                for table in (t.image, t.annotation, t.image_comment)
            ]

    assert counts() == [1, 1, 1]
    command.downgrade(config, "0012_incidents")
    assert counts() == [1, 1, 1]
    command.upgrade(config, "head")
    assert counts() == [1, 1, 1]
    with engine.connect() as conn:
        # The backfill: a person's annotation means the image was done.
        assert conn.scalar(select(t.image.c.stage)) == "done"
        assert conn.scalar(select(t.image_comment.c.kind)) == "comment"
    engine.dispose()
