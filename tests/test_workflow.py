"""The team workflow: stages, assignment, the queue, soft claims and skips."""

from __future__ import annotations

from datetime import UTC, timedelta

import pytest
import workflow_fixtures
from fastapi.testclient import TestClient
from workflow_fixtures import _assign, _images, _next, _ok, _save

api = workflow_fixtures.api
project = workflow_fixtures.project

pytestmark = pytest.mark.slow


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
    assert (queue["remaining"], queue["assigned"]) == (1, 1)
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
