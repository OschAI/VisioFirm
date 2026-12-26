"""A token limited to some projects is told of those alone, whichever tool it calls."""

from __future__ import annotations

import threading

import pytest

from tests.assistant.people import new_project

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_a_limited_token_is_told_of_its_own_projects_alone(people, org, monkeypatch) -> None:
    """Everything that lists across projects: projects, jobs, conversations, tokens, organisations."""
    monkeypatch.setattr("visiofirm.services.depth.maps.estimate_for_image", lambda repo, path, **how: None)
    owner = people["owner"]
    seen, hidden = (
        new_project(owner, org, name, "3D Bounding Box", images=1) for name in ("IfSeen", "IfHidden")
    )
    other = owner.call("create_org", name="Hidden Lab")["slug"]
    owner.call("create_project", name="IfFar", setup_type="Bounding Box", classes=["a"], org=other)
    narrow = owner.with_token(projects=[seen])
    owner.with_token(projects=[hidden])  # its project is named in the list of tokens

    jobs = {
        name: owner.call("estimate_depth", project=name, all_images=True)["job_id"] for name in (seen, hidden)
    }
    chats = {
        name: owner.client.post("/agent/sessions", json={"project": name}).json()["id"]
        for name in (seen, hidden, None)
    }
    assert [p["project"] for p in narrow.call("list_projects")["projects"]] == [seen]
    assert [p["name"] for p in narrow.client.get("/projects").json()] == [seen]
    assert narrow.call("wait_job", job_id=jobs[seen], timeout=20)["state"] == "completed"
    assert narrow.client.get(f"/jobs/{jobs[seen]}").status_code == 200
    for tool in ("wait_job", "cancel_job"):
        assert hidden not in narrow.refused(tool, job_id=jobs[hidden])
    for send in (narrow.client.get, narrow.client.delete):
        assert send(f"/jobs/{jobs[hidden]}").status_code == 404
    assert {s["id"] for s in narrow.client.get("/agent/sessions").json()} == {chats[seen]}
    for path in (f"/agent/sessions/{chats[hidden]}", f"/agent/sessions/{chats[hidden]}/messages"):
        assert narrow.client.get(path).status_code == 404
    assert {tuple(t["projects"] or ()) for t in narrow.client.get("/me/tokens").json()} == {(seen,)}

    assert [o["slug"] for o in narrow.call("list_orgs")["orgs"]] == [org]
    assert [o["slug"] for o in narrow.client.get("/orgs").json()] == [org]
    for slug in (org, other):  # people's addresses are not the project's
        assert "@" not in narrow.refused("list_orgs", org=slug)
        assert narrow.client.get(f"/orgs/{slug}/members").status_code in (403, 404)
    assert narrow.client.get(f"/orgs/{other}/logo").json()["detail"] == "Workspace not found"
    # A token without the limit still sees them.
    wide = owner.with_token()
    assert {seen, hidden, "IfFar"} <= {p["project"] for p in wide.call("list_projects")["projects"]}


def test_a_limited_token_lists_only_its_projects_running_jobs(people, org, monkeypatch) -> None:
    gate = threading.Event()
    monkeypatch.setattr(
        "visiofirm.services.depth.maps.estimate_for_image", lambda repo, path, **how: gate.wait(20)
    )
    owner = people["owner"]
    names = [new_project(owner, org, name, "3D Bounding Box", images=1) for name in ("IfRunA", "IfRunB")]
    narrow = owner.with_token(projects=names[:1])
    try:
        jobs = [owner.call("estimate_depth", project=name, all_images=True)["job_id"] for name in names]
        assert set(jobs) <= {j["id"] for j in owner.call("list_jobs")["jobs"]}
        assert [j["id"] for j in narrow.call("list_jobs")["jobs"]] == jobs[:1]
        assert [j["id"] for j in narrow.client.get("/jobs").json()] == jobs[:1]
    finally:
        gate.set()


def test_an_administrators_limited_token_does_not_administer(people, org) -> None:
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import get_user_by_username

    owner = people["owner"]
    before = admins()
    set_admins([*before, get_user_by_username("walkowner").id])
    try:
        narrow = owner.with_token(projects=["IfSeen"])
        for path in ("/admin/projects", "/admin/orgs", "/admin/incidents", "/admin/audit"):
            assert narrow.client.get(path).status_code == 403
            assert owner.with_token().client.get(path).status_code == 200
        narrow.refused("admin_projects")
        narrow.refused("list_incidents")
    finally:
        set_admins(before)


def test_a_token_of_some_projects_cannot_manage_their_organisation(people, org) -> None:
    """Such a token with the admin scope could otherwise let in someone who sees every project."""
    owner = people["owner"]
    name = new_project(owner, org, "IfNarrow", images=0)
    narrow = owner.with_token(scopes=("read", "write", "admin"), projects=[name])
    client = narrow.client
    assert narrow.call("get_project", project=name)["classes"] == ["car", "bus"]
    assert client.put(f"/orgs/{org}/members", json={"username": "walkoutsider"}).status_code == 403
    assert client.post("/orgs", json={"name": "Escape"}).status_code == 403
    assert "limited to some projects" in narrow.refused("create_org", name="Escape")
    for tool, arguments in (
        ("set_member", {"member": "walkoutsider", "role": "owner"}),
        ("invite_member", {"email": "x@walk.test"}),
        ("create_webhook", {"url": "http://127.0.0.1:9/x"}),
    ):
        narrow.refused(tool, org=org, **arguments, confirm=True)
