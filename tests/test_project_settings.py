"""Personal preferences and project settings, through the REST API, the agent tools and the pages."""

from __future__ import annotations

import pytest
import settings_fixtures
from settings_fixtures import _project, _tool

api = settings_fixtures.api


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


def test_only_changed_preferences_are_stored(api):
    from sqlalchemy import select

    from visiofirm import preferences
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.db.engine import connection
    from visiofirm.db.tables import users

    user_id = get_user_by_username("setowner").id
    preferences.update_preferences(user_id, {"crosshair": True, "offer_tour": False})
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
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import users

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


# ------------------------------------------------------------------ agent tools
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
    # Not an install administrator: the first account on this install is, at the latest `setfirst`.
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
    assert "vf-read-only-strip" in browser.get("/annotation/SettingsShelved").text
