"""The project lifecycle (the Danger Zone): archive, visibility, transfer and delete, and who may."""

from __future__ import annotations

import settings_fixtures
from settings_fixtures import _png, _project, _tool

api = settings_fixtures.api


# ------------------------------------------------------------------ danger zone
def test_archive_makes_a_project_read_only(api):
    name = _project(api, "SettingsArchive")
    me = api.as_("setowner")
    api.put(
        f"/projects/{name}/images/{name}1.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 5, 5]}]},
        headers=me,
    )
    archived = api.post(f"/projects/{name}/archive", headers=me)
    assert archived.status_code == 200 and archived.json()["archived"] is True
    assert next(p for p in api.get("/projects", headers=me).json() if p["name"] == name)["archived"] is True

    # Reads and exports still work ...
    assert api.get(f"/projects/{name}/images/{name}0.png/annotations", headers=me).status_code == 200
    exported = api.post(
        f"/projects/{name}/exports",
        json={"format": "YOLO", "split_choices": ["train"], "split_ratios": {"train": 100}},
        headers=me,
    )
    assert exported.status_code == 200
    # ... every write is refused, with a reason.
    writes = [
        api.post(f"/projects/{name}/classes", json={"classes": ["tram"]}, headers=me),
        api.put(
            f"/projects/{name}/images/{name}0.png/annotations",
            json={"annotations": [{"label": "car", "bbox": [1, 1, 5, 5]}]},
            headers=me,
        ),
        api.patch(f"/projects/{name}/settings", json={"description": "no"}, headers=me),
        api.post(f"/projects/{name}/images", files=[("files", ("z.png", _png(9), "image/png"))], headers=me),
    ]
    for refused in writes:
        assert refused.status_code == 409 and refused.json()["error"] == "archived", refused.text
        assert "unarchive" in refused.json()["detail"]
    tool = api.post(
        "/agent/tools/add_classes", json={"arguments": {"project": name, "classes": ["tram"]}}, headers=me
    ).json()
    assert tool["isError"] and "archived" in tool["content"][0]["text"]

    assert api.post(f"/projects/{name}/unarchive", headers=me).json()["archived"] is False
    assert api.post(f"/projects/{name}/classes", json={"classes": ["tram"]}, headers=me).status_code == 200


def test_only_an_owner_runs_the_danger_zone(api):
    name = _project(api, "SettingsShared", org=api.org)
    editor = api.as_("seteditor")
    assert (
        api.patch(f"/projects/{name}/settings", json={"description": "ok"}, headers=editor).status_code == 200
    )
    for refused in (
        api.post(f"/projects/{name}/archive", headers=editor),
        api.put(f"/projects/{name}/visibility", json={"visibility": "private"}, headers=editor),
        api.post(f"/projects/{name}/transfer", json={"user": "seteditor"}, headers=editor),
        api.delete(f"/projects/{name}", headers=editor),
    ):
        assert refused.status_code == 403, refused.text
    outsider = api.as_("setother")
    assert api.delete(f"/projects/{name}", headers=outsider).status_code == 404
    assert api.post(f"/projects/{name}/archive", headers=outsider).status_code == 404
    assert api.get(f"/projects/{name}/settings", headers=api.as_("setowner")).status_code == 200


def test_private_visibility_hides_a_project_from_other_members(api):
    name = _project(api, "SettingsPrivate", org=api.org)
    owner, editor = api.as_("setowner"), api.as_("seteditor")
    names = lambda who: {p["name"] for p in api.get("/projects", headers=who).json()}  # noqa: E731
    assert name in names(editor)

    made = api.put(f"/projects/{name}/visibility", json={"visibility": "private"}, headers=owner).json()
    assert made["visibility"] == "private"
    assert name not in names(editor) and name in names(owner)
    assert api.get(f"/projects/{name}/settings", headers=editor).status_code == 404
    assert api.get(f"/projects/{name}/images/{name}0.png", headers=editor).status_code == 404

    api.put(f"/projects/{name}/visibility", json={"visibility": "organisation"}, headers=owner)
    assert name in names(editor)
    assert (
        api.put(f"/projects/{name}/visibility", json={"visibility": "public"}, headers=owner).status_code
        == 422
    )


def test_a_private_project_stays_visible_to_the_member_who_made_it(api):
    name = _project(api, "SettingsMine", org=api.org, user="seteditor")
    api.put(f"/projects/{name}/visibility", json={"visibility": "private"}, headers=api.as_("setowner"))
    assert api.get(f"/projects/{name}/settings", headers=api.as_("seteditor")).status_code == 200


def test_transfer_to_an_organisation_and_to_a_person(api):
    name = _project(api, "SettingsMove")
    owner = api.as_("setowner")
    moved = api.post(f"/projects/{name}/transfer", json={"org": api.org}, headers=owner).json()
    assert moved["org"] == api.org
    assert api.get(f"/projects/{name}/settings", headers=api.as_("seteditor")).json()["role"] == "editor"

    # To a person: their personal workspace, and the giver loses access.
    moved = api.post(f"/projects/{name}/transfer", json={"user": "setother"}, headers=owner).json()
    assert moved["org_name"].startswith("setother")
    assert api.get(f"/projects/{name}/settings", headers=owner).status_code == 404
    assert api.get(f"/projects/{name}/settings", headers=api.as_("setother")).json()["role"] == "owner"

    other = api.as_("setother")
    for body, status in (
        ({"org": api.org}, 404),  # not a member of it
        ({"user": "nobody-here"}, 404),
        ({"user": "setother"}, 400),  # already theirs
        ({}, 422),
        ({"org": api.org, "user": "setowner"}, 422),
    ):
        assert api.post(f"/projects/{name}/transfer", json=body, headers=other).status_code == status, body


def test_transfer_needs_ownership_of_the_target_organisation(api):
    lab = api.post("/orgs", json={"name": "Editors Only"}, headers=api.as_("setother")).json()["slug"]
    api.put(
        f"/orgs/{lab}/members", json={"username": "setowner", "role": "editor"}, headers=api.as_("setother")
    )
    name = _project(api, "SettingsTarget")
    refused = api.post(f"/projects/{name}/transfer", json={"org": lab}, headers=api.as_("setowner"))
    assert refused.status_code == 403


def test_delete_works_on_an_archived_project_and_needs_the_owner(api, cache_dir):
    name = _project(api, "SettingsGone")
    owner = api.as_("setowner")
    api.post(f"/projects/{name}/archive", headers=owner)
    assert api.delete(f"/projects/{name}", headers=api.as_("seteditor")).status_code == 404
    assert api.delete(f"/projects/{name}", headers=owner).status_code == 204
    assert api.get(f"/projects/{name}/settings", headers=owner).status_code == 404
    assert not (cache_dir / "projects" / name).exists()


def test_a_read_only_token_cannot_run_the_danger_zone(api):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    name = _project(api, "SettingsToken")
    raw, _ = tokens.create(get_user_by_username("setowner").id, "read", scopes=["read"])
    reader = {"Authorization": f"Bearer {raw}"}
    assert api.get(f"/projects/{name}/settings", headers=reader).status_code == 200
    assert api.post(f"/projects/{name}/archive", headers=reader).status_code == 403
    assert api.delete(f"/projects/{name}", headers=reader).status_code == 403


def test_an_annotate_token_cannot_review_or_administer(api):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    owner_id = get_user_by_username("setowner").id
    name = _project(api, "SettingsScopes")
    raw, _ = tokens.create(owner_id, "annotate", scopes=["read", "write"])
    annotator = {"Authorization": f"Bearer {raw}"}
    assert (
        api.put(
            f"/projects/{name}/images/{name}0.png/annotations",
            json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}]},
            headers=annotator,
        ).status_code
        == 200
    )
    accept = {"dry_run": True}
    assert api.post(f"/projects/{name}/predictions/accept", json=accept, headers=annotator).status_code == 403
    assert (
        api.put(
            f"/projects/{name}/classes", json={"classes": ["van", "car", "bus"]}, headers=annotator
        ).status_code
        == 403
    )
    assert api.post(f"/projects/{name}/archive", headers=annotator).status_code == 403
    assert api.delete(f"/projects/{name}", headers=annotator).status_code == 403
    members = {"username": "setother", "role": "viewer"}
    assert api.put(f"/orgs/{api.org}/members", json=members, headers=annotator).status_code == 403

    reviewer, _ = tokens.create(owner_id, "review", scopes=["read", "write", "review"])
    by_reviewer = {"Authorization": f"Bearer {reviewer}"}
    assert (
        api.post(f"/projects/{name}/predictions/accept", json=accept, headers=by_reviewer).status_code == 200
    )
    assert api.post(f"/projects/{name}/archive", headers=by_reviewer).status_code == 403

    full, _ = tokens.create(owner_id, "everything")
    for everything in ({"Authorization": f"Bearer {full}"}, api.as_("setowner")):
        assert (
            api.post(f"/projects/{name}/predictions/accept", json=accept, headers=everything).status_code
            == 200
        )
        assert api.post(f"/projects/{name}/archive", headers=everything).status_code == 200
        assert api.post(f"/projects/{name}/unarchive", headers=everything).status_code == 200
    assert api.delete(f"/projects/{name}", headers={"Authorization": f"Bearer {full}"}).status_code == 204


# ------------------------------------------------------------------ agent tools
def test_lifecycle_tools_are_destructive_and_dry_run_first(api):
    from visiofirm.accounts.user import User, get_user_by_username
    from visiofirm.agent import tools

    lifecycle = {"archive_project", "set_project_visibility", "transfer_project", "delete_project"}
    described = {t["name"]: t for t in api.get("/agent/tools", headers=api.as_("setowner")).json()}
    ctx = tools.ToolContext(user=User.of(get_user_by_username("setowner")))
    for name in lifecycle:
        assert (
            described[name]["destructive"] is True
            and "confirm" in described[name]["input_schema"]["properties"]
        )
        # The chat asks the person before running any of them.
        assert tools.policy_for(ctx, tools.find(name)) == "approve"
    # Credentials are never reachable by an agent.
    assert not {"create_token", "rotate_api_key", "change_password"} & described.keys()

    name = _project(api, "SettingsAgent", org=api.org)
    dry = _tool(api, "setowner", "archive_project", project=name)["structuredContent"]
    assert dry["dry_run"] is True and dry["would_archive"] is True
    assert (
        _tool(api, "setowner", "get_project_settings", project=name)["structuredContent"]["archived"] is False
    )
    assert _tool(api, "setowner", "archive_project", project=name, confirm=True)["structuredContent"][
        "archived"
    ]
    assert _tool(api, "setowner", "archive_project", project=name, archived=False, confirm=True)[
        "structuredContent"
    ] == {"project": name, "archived": False}

    dry = _tool(api, "setowner", "set_project_visibility", project=name, visibility="private")
    assert dry["structuredContent"]["dry_run"] and dry["structuredContent"]["would_be"] == "private"
    _tool(api, "setowner", "set_project_visibility", project=name, visibility="private", confirm=True)
    assert (
        _tool(api, "setowner", "get_project_settings", project=name)["structuredContent"]["visibility"]
        == "private"
    )

    # A non-owner is refused even with confirm.
    _tool(api, "setowner", "set_project_visibility", project=name, visibility="organisation", confirm=True)
    refused = _tool(api, "seteditor", "delete_project", project=name, confirm=True)
    assert refused["isError"] and "owner" in refused["content"][0]["text"]

    dry = _tool(api, "setowner", "transfer_project", project=name, user="setother")["structuredContent"]
    assert dry["dry_run"] and dry["would_go_to"] == {"user": "setother"}
    assert _tool(api, "setowner", "transfer_project", project=name, org="x", user="y")["isError"]

    dry = _tool(api, "setowner", "delete_project", project=name)["structuredContent"]
    assert dry["dry_run"] and dry["would_delete_images"] == 2
    assert _tool(api, "setowner", "delete_project", project=name, confirm=True)["structuredContent"][
        "deleted"
    ]
    assert api.get(f"/projects/{name}/settings", headers=api.as_("setowner")).status_code == 404
