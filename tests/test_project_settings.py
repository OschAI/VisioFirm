"""Personal preferences, project settings and the project lifecycle (the Danger Zone).

In-process through the REST API and the agent tool endpoints, with three
accounts: an owner, an editor in the owner's shared organisation, and an
outsider.
"""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("setowner", "seteditor", "setother"):
        create_user("Set", "Tings", name, f"{name}@test.local", "pw", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = str(client.base_url) + "/api/v1"

        def as_(user: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {keys[user]}"}

        client.as_ = as_
        org = client.post("/orgs", json={"name": "Settings Lab"}, headers=as_("setowner")).json()["slug"]
        client.put(
            f"/orgs/{org}/members", json={"username": "seteditor", "role": "editor"}, headers=as_("setowner")
        )
        client.org = org
        yield client


def _project(api, name: str, *, org: str | None = None, user: str = "setowner") -> str:
    body = {"name": name, "setup_type": "Bounding Box", "classes": ["car", "van", "bus"], "org": org}
    made = api.post("/projects", json=body, headers=api.as_(user))
    assert made.status_code == 201, made.text
    files = [("files", (f"{name}{i}.png", _png(i), "image/png")) for i in range(2)]
    api.post(f"/projects/{name}/images", files=files, headers=api.as_(user))
    return name


# ------------------------------------------------------------------ preferences
def test_preferences_default_round_trip_and_reset(api):
    me = api.as_("setowner")
    defaults = api.get("/me/preferences", headers=me).json()
    assert defaults["annotation_opacity"] == 1.0 and defaults["prediction_outline"] == "dashed"

    changed = api.patch(
        "/me/preferences", json={"prediction_opacity": 0.5, "show_labels": True}, headers=me
    ).json()
    assert changed["prediction_opacity"] == 0.5 and changed["show_labels"] is True
    assert changed["annotation_thickness"] == defaults["annotation_thickness"]  # untouched
    assert api.get("/me/preferences", headers=me).json() == changed
    # Each account has its own.
    assert api.get("/me/preferences", headers=api.as_("seteditor")).json() == defaults

    assert api.delete("/me/preferences", headers=me).json() == defaults
    assert api.get("/me/preferences", headers=me).json() == defaults


def test_only_changed_preferences_are_stored():
    from sqlalchemy import select

    from visiofirm import preferences
    from visiofirm.db.engine import connection
    from visiofirm.db.tables import users
    from visiofirm.models.user import get_user_by_username

    user_id = get_user_by_username("setowner").id
    preferences.update_preferences(user_id, {"crosshair": True})
    with connection() as conn:
        stored = conn.execute(select(users.c.preferences).where(users.c.id == user_id)).scalar_one()
    assert stored == '{"crosshair": true}'
    preferences.reset(user_id)


@pytest.mark.parametrize(
    "bad",
    [
        {"annotation_opacity": 0},
        {"annotation_opacity": 1.5},
        {"annotation_thickness": 9},
        {"label_font_size": 3},
        {"prediction_outline": "wavy"},
        {"thumbnail_size": "huge"},
        {"no_such_setting": True},
    ],
)
def test_preferences_are_validated(api, bad):
    me = api.as_("setowner")
    before = api.get("/me/preferences", headers=me).json()
    refused = api.patch("/me/preferences", json=bad, headers=me)
    assert refused.status_code == 400 and refused.json()["error"] == "invalid_request"
    assert api.get("/me/preferences", headers=me).json() == before


def test_preferences_survive_a_setting_that_no_longer_exists():
    from sqlalchemy import update

    from visiofirm import preferences
    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import users
    from visiofirm.models.user import get_user_by_username

    user_id = get_user_by_username("setother").id
    with transaction() as conn:
        conn.execute(
            update(users).where(users.c.id == user_id).values(preferences='{"retired": 1, "crosshair": true}')
        )
    assert preferences.load(user_id).crosshair is True


# ------------------------------------------------------------- project settings
def test_settings_read_and_update(api):
    name = _project(api, "SettingsGeneral")
    me = api.as_("setowner")
    found = api.get(f"/projects/{name}/settings", headers=me).json()
    assert found["project"] == name and found["classes"] == ["car", "van", "bus"]
    assert found["visibility"] == "organisation" and found["archived"] is False and found["personal"] is True
    assert found["preannotation"] == {"box_threshold": 0.2, "review_threshold": 0.4, "reveal": "always"}

    style = {"defaults": {"stroke_width": 3}, "classes": {"car": {"stroke_color": "#ff0000"}}}
    changed = api.patch(
        f"/projects/{name}/settings",
        json={
            "name": "Street cars",
            "description": "Dashcam frames",
            "labeling_guide": "car: anything with four wheels",
            "annotation_style": style,
            "preannotation": {"box_threshold": 0.35, "review_threshold": 0.6},
        },
        headers=me,
    ).json()
    assert changed["name"] == "Street cars" and changed["project"] == name  # the folder stays
    assert changed["description"] == "Dashcam frames"
    assert changed["labeling_guide"].startswith("car:")
    assert changed["annotation_style"]["classes"]["car"]["stroke_color"] == "#ff0000"
    assert changed["preannotation"] == {"box_threshold": 0.35, "review_threshold": 0.6, "reveal": "always"}
    # A partial change leaves the rest alone.
    again = api.patch(f"/projects/{name}/settings", json={"description": "x"}, headers=me).json()
    assert again["name"] == "Street cars" and again["preannotation"]["box_threshold"] == 0.35

    assert api.patch(f"/projects/{name}/settings", json={"name": "  "}, headers=me).status_code == 400
    assert api.patch(f"/projects/{name}/settings", json={"colour": "red"}, headers=me).status_code == 422
    assert (
        api.patch(
            f"/projects/{name}/settings", json={"preannotation": {"box_threshold": 2}}, headers=me
        ).status_code
        == 422
    )
    # The outsider cannot even see it.
    assert api.get(f"/projects/{name}/settings", headers=api.as_("setother")).status_code == 404


def test_class_order_and_styles_follow_renames(api):
    name = _project(api, "SettingsClasses")
    me = api.as_("setowner")
    style = {"classes": {"van": {"stroke_color": "#00ff00"}, "bus": {"stroke_color": "#0000ff"}}}
    api.patch(f"/projects/{name}/settings", json={"annotation_style": style}, headers=me)

    assert api.put(
        f"/projects/{name}/classes", json={"classes": ["bus", "car", "van"]}, headers=me
    ).json() == [
        "bus",
        "car",
        "van",
    ]
    assert api.get(f"/projects/{name}/classes", headers=me).json() == ["bus", "car", "van"]
    for wrong in (["bus", "car"], ["bus", "car", "van", "van"], ["bus", "car", "lorry"]):
        assert api.put(f"/projects/{name}/classes", json={"classes": wrong}, headers=me).status_code == 400

    api.post(f"/projects/{name}/classes/van/rename", json={"new_name": "minivan"}, headers=me)
    styles = api.get(f"/projects/{name}/settings", headers=me).json()["annotation_style"]["classes"]
    assert styles["minivan"]["stroke_color"] == "#00ff00" and "van" not in styles
    api.delete(f"/projects/{name}/classes/bus", headers=me)
    styles = api.get(f"/projects/{name}/settings", headers=me).json()["annotation_style"]["classes"]
    assert "bus" not in styles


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
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    name = _project(api, "SettingsToken")
    raw, _ = tokens.create(get_user_by_username("setowner").id, "read", scopes=["read"])
    reader = {"Authorization": f"Bearer {raw}"}
    assert api.get(f"/projects/{name}/settings", headers=reader).status_code == 200
    assert api.post(f"/projects/{name}/archive", headers=reader).status_code == 403
    assert api.delete(f"/projects/{name}", headers=reader).status_code == 403


def test_an_annotate_token_cannot_review_or_administer(api):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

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
def _tool(api, who: str, tool: str, **arguments):
    return api.post(f"/agent/tools/{tool}", json={"arguments": arguments}, headers=api.as_(who)).json()


def test_preference_and_settings_tools(api):
    out = _tool(api, "setother", "set_preferences", show_labels=True, label_font_size=16)
    assert not out["isError"] and out["structuredContent"]["label_font_size"] == 16
    assert _tool(api, "setother", "get_preferences")["structuredContent"]["show_labels"] is True
    assert _tool(api, "setother", "set_preferences", label_font_size=99)["isError"]
    _tool(api, "setother", "set_preferences", show_labels=False, label_font_size=12)

    name = _project(api, "SettingsTools")
    found = _tool(api, "setowner", "get_project_settings", project=name)["structuredContent"]
    assert found["classes"] == ["car", "van", "bus"]
    changed = _tool(
        api,
        "setowner",
        "update_project_settings",
        project=name,
        description="from an agent",
        preannotation={"box_threshold": 0.3, "review_threshold": 0.5},
    )["structuredContent"]
    assert changed["description"] == "from an agent" and changed["preannotation"]["box_threshold"] == 0.3
    assert _tool(api, "setowner", "update_project_settings", project=name, colour="red")["isError"]
    order = _tool(api, "setowner", "reorder_classes", project=name, classes=["van", "bus", "car"])
    assert order["structuredContent"]["classes"] == ["van", "bus", "car"]


def test_lifecycle_tools_are_destructive_and_dry_run_first(api):
    from visiofirm.agent import tools
    from visiofirm.models.user import User, get_user_by_username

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


# ------------------------------------------------------------------------ pages
@pytest.fixture(scope="module")
def browser(api):
    """A cookie session for the owner, beside the API clients."""
    from fastapi.testclient import TestClient

    import visiofirm

    with TestClient(visiofirm.create_app()) as client:
        client.post("/auth/login", data={"identifier": "setowner", "password": "pw"})
        yield client


def test_settings_pages_and_the_old_profile_address(browser):
    assert browser.get("/settings", follow_redirects=False).headers["location"] == "/settings/preferences"
    moved = browser.get("/auth/profile", follow_redirects=False)
    assert moved.status_code == 301 and moved.headers["location"] == "/settings/account"
    for section in ("preferences", "account", "organisations", "security", "assistant"):
        page = browser.get(f"/settings/{section}")
        assert page.status_code == 200 and 'aria-current="page"' in page.text, section
    # Not an install administrator: the first account on this install is.
    assert browser.get("/settings/admin").status_code == 403
    assert 'href="/settings/admin"' not in browser.get("/settings/account").text


def test_every_page_carries_the_preferences_and_the_side_menu(api, browser):
    _project(api, "SettingsMenu")
    api.patch("/me/preferences", json={"crosshair": True}, headers=api.as_("setowner"))
    page = browser.get("/dashboard/").text
    assert '"crosshair": true' in page
    assert "setowner@test.local" in page and 'href="/annotation/SettingsMenu"' in page
    assert 'href="/projects/SettingsMenu/settings"' in page  # the card's gear
    api.delete("/me/preferences", headers=api.as_("setowner"))


def test_project_settings_page(api, browser):
    _project(api, "SettingsPage")
    page = browser.get("/projects/SettingsPage/settings")
    assert page.status_code == 200 and "Danger zone" in page.text and '"project": "SettingsPage"' in page.text
    assert browser.get("/projects/NoSuchProject/settings").status_code == 404
    annotate = browser.get("/annotation/SettingsPage").text
    assert 'href="/projects/SettingsPage/settings"' in annotate and 'id="display-popover"' in annotate


def test_the_dashboard_hides_archived_projects_behind_a_tab(api, browser):
    _project(api, "SettingsShelved")
    api.post("/projects/SettingsShelved/archive", headers=api.as_("setowner"))
    assert 'data-project="SettingsShelved"' not in browser.get("/dashboard/").text
    shelved = browser.get("/dashboard/", params={"archived": 1}).text
    assert 'data-project="SettingsShelved"' in shelved and "project-archived" in shelved
    assert "vf-archived-strip" in browser.get("/annotation/SettingsShelved").text
