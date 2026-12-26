"""What a plugin decides, and who did what, holds for a browser's pages and pictures as for the API."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import visiofirm
from tests.webhooking import png
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import User, create_user, get_user_by_username, init_db
from visiofirm.core.actor import Actor
from visiofirm.db.engine import connection
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import audit_event
from visiofirm.domain import SetupType
from visiofirm.errors import AuthenticationFailed
from visiofirm.plugins import Refused, registry

PICTURE = "/projects/Pictures/images/a.png"
PASSWORD = "pw-long-enough"


def _signed_in(app, name: str) -> TestClient:
    create_user(name.title(), "Browser", name, f"{name}@browser.test", PASSWORD, "acme")
    client = TestClient(app, follow_redirects=False)
    client.post("/auth/login", data={"identifier": name, "password": PASSWORD})
    return client


@pytest.fixture(scope="module")
def browsers() -> Iterator[dict[str, TestClient]]:
    """Two people: the first has a project with a picture, the second has nothing to do with it."""
    init_db()
    app = visiofirm.create_app()
    with TestClient(app):
        found = {name: _signed_in(app, name) for name in ("pagesowner", "pagesother")}
        owner = get_user_by_username("pagesowner")
        assert owner is not None
        org = get_organisation_store().personal_organisation(owner.id, owner.username)
        repo = ProjectRepository.create(
            project_root("Pictures"), name="Pictures", setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id
        )
        repo.images_dir.mkdir()
        (repo.images_dir / "a.png").write_bytes(png())
        repo.images.add([(str(repo.images_dir / "a.png"), 32, 32)])
        yield found


def test_a_plugin_rules_over_the_pictures_of_a_project_too(browsers, monkeypatch):
    """The page was refused and the files were served: only membership was asked for them."""
    owner, other = browsers["pagesowner"], browsers["pagesother"]
    assert owner.get(PICTURE).status_code == 200
    assert other.get(PICTURE).status_code == 404
    rules: list[object] = []
    monkeypatch.setattr(registry, "project_authorizers", rules)
    rules[:] = [lambda folder, user_id, write, action: False]
    refused = owner.get(PICTURE)
    assert (refused.status_code, refused.json()["detail"]) == (404, "File not found")
    rules[:] = [lambda folder, user_id, write, action: True]
    assert other.get(PICTURE).status_code == 200


BUTTONS = {
    "media": {"import-images-btn", "delete-images-btn"},
    "export": {"export-btn", "download-btn"},
    "review": {"ai-blind-trust"},
}


@pytest.mark.parametrize("refused", [None, *BUTTONS])
def test_a_page_offers_only_what_a_plugin_allows(browsers, monkeypatch, refused):
    owner = browsers["pagesowner"]
    rule = [lambda folder, user_id, write, action: False if refused and action == refused else None]
    monkeypatch.setattr(registry, "project_authorizers", rule)
    page = owner.get("/annotation/Pictures").text
    shown = {name for buttons in BUTTONS.values() for name in buttons if f'id="{name}"' in page}
    assert shown == set().union(*(buttons for action, buttons in BUTTONS.items() if action != refused))
    assert f'"canImport": {"false" if refused == "media" else "true"}' in page
    assert f'"canExport": {"false" if refused == "export" else "true"}' in page
    assert '"canAdminister": true' in page
    assert ('data-action="import"' in owner.get("/dashboard/").text) == (refused != "media")


def test_the_settings_are_only_looked_at_where_a_plugin_refuses_to_change_them(browsers, monkeypatch):
    owner = browsers["pagesowner"]
    monkeypatch.setattr(
        registry, "project_authorizers", [lambda *asked: False if asked[3] == "settings" else None]
    )
    assert '<fieldset class="vf-settings-fields" disabled>' in owner.get("/projects/Pictures/settings").text
    refused = owner.patch("/api/v1/projects/Pictures/settings", json={"description": "Mine"})
    assert refused.status_code == 403, refused.text


def test_who_may_not_administer_still_changes_the_other_settings(browsers, monkeypatch):
    """The guide, the tasks and the classes there are were open to them, and the server refused each."""
    owner = browsers["pagesowner"]
    refused = [lambda *asked: Refused("It takes an owner") if asked[3] == "admin" else None]
    monkeypatch.setattr(registry, "project_authorizers", refused)
    page = owner.get("/projects/Pictures/settings").text
    general, _, rest = page.partition('id="general"')
    tasks, _, classes = rest.partition('id="classes"')
    assert not general.rstrip().endswith("disabled>") and 'class="vf-settings-fields" >' in general
    assert (
        re.search(r'name="labeling_guide"[^>]* disabled', tasks)
        and "disabled>" in tasks.partition('id="tasks"')[0]
    )
    assert "It takes an owner" in tasks
    assert re.search(r'disabled>\s*<ol id="class-list"', classes)


@pytest.mark.parametrize("review", ["off", "all", "sample"])
def test_the_bulk_panel_is_told_what_takes_a_reviewer(browsers, monkeypatch, review):
    """It offered to assign, accept, reject on many and finish, and the server refused each."""
    owner = browsers["pagesowner"]
    answer = owner.patch("/api/v1/projects/Pictures/settings", json={"workflow": {"review": review}})
    assert answer.status_code == 200, answer.text
    page = owner.get("/annotation/Pictures").text
    assert '"canDecide": true' in page and '"canFinish": true' in page
    refused = [lambda *asked: False if asked[3] == "review" else None]
    monkeypatch.setattr(registry, "project_authorizers", refused)
    page = owner.get("/annotation/Pictures").text
    assert '"canDecide": false' in page and '"canWrite": true' in page
    assert f'"canFinish": {str(review == "off").lower()}' in page


def test_a_video_offers_to_accept_only_to_who_may(browsers, monkeypatch):
    owner = browsers["pagesowner"]
    org = get_organisation_store().personal_organisation(get_user_by_username("pagesowner").id, "pagesowner")
    root = project_root("Rights Clips")
    ProjectRepository.create(root, name=root.name, setup_type=SetupType.VIDEO_DETECTION, org_id=org.org_id)
    assert 'id="accept-btn"' in owner.get("/annotation/Rights Clips").text
    refused = [lambda *asked: False if asked[3] == "review" else None]
    monkeypatch.setattr(registry, "project_authorizers", refused)
    assert 'id="accept-btn"' not in owner.get("/annotation/Rights Clips").text


def _add_form(page: str) -> str:
    """What the form that adds classes stands in."""
    return page.partition('id="class-add"')[0].rpartition("<fieldset")[2]


def test_who_may_annotate_can_add_classes_on_the_settings_page(browsers, monkeypatch):
    """It was closed to them, and the server let them add."""
    owner = browsers["pagesowner"]
    refused = [lambda *asked: Refused("It takes more") if asked[3] in ("admin", "settings") else None]
    monkeypatch.setattr(registry, "project_authorizers", refused)
    page = owner.get("/projects/Pictures/settings").text
    assert "disabled" not in _add_form(page) and "You can add classes, but not change these." in page
    assert re.search(r'disabled>\s*<ol id="class-list"', page)
    assert page.count("<fieldset") == page.count("</fieldset>")
    assert page.partition('id="layout"')[0].rstrip().endswith('disabled>\n        <section class="vf-card"')
    refused[:] = [lambda *asked: Refused("Only to look at") if asked[2] else None]
    assert "disabled" in _add_form(owner.get("/projects/Pictures/settings").text)


PAGES = {"viewer": Role.VIEWER, "editor": Role.EDITOR}


@pytest.mark.parametrize("role", PAGES)
@pytest.mark.parametrize("says", [True, "refused", None])
def test_a_page_goes_by_what_the_server_will_allow(browsers, monkeypatch, role, says):
    """It went by the role in the organisation, whatever role a plugin gave them on the project."""
    client = browsers["pagesother"]
    ids = {name: get_user_by_username(name).id for name in ("pagesowner", "pagesother")}
    store = get_organisation_store()
    org = store.create_organisation(f"Pages {role} {says}", owner_id=ids["pagesowner"])
    store.add_member(org.org_id, ids["pagesother"], PAGES[role])
    root = project_root(f"Pages-{role}-{says}")
    ProjectRepository.create(root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id)

    def rule(folder: str, user_id: int, write: bool, action: str | None) -> object:
        if says == "refused":
            return Refused("You are a viewer here") if write else None
        return says

    monkeypatch.setattr(registry, "project_authorizers", [rule])
    may = says is True or (says is None and role == "editor")
    page = client.get(f"/annotation/{root.name}").text
    for offered in ("canWrite", "canImport", "canAdminister", "canConfigure"):
        assert f'"{offered}": {str(may).lower()}' in page, offered
    assert ('id="import-images-btn"' in page) == may and ('id="bulk-btn"' in page) == may
    assert ("You are a viewer here" in page) == (says == "refused")
    card = (
        client.get("/dashboard/")
        .text.partition(f"{root.name}/settings")[2]
        .partition("</a>\n                    </div>")[0]
    )
    card = card.partition('role="menuitem" href=')[0]
    assert ('data-action="import"' in card) == may and ('data-action="classes"' in card) == may
    settings = client.get(f"/projects/{root.name}/settings").text
    assert ('<fieldset class="vf-settings-fields" disabled>' in settings) != may
    assert (f'data-writable="{str(may).lower()}"') in client.get(f"/projects/{root.name}/runs").text


@pytest.mark.parametrize(
    "path", [PICTURE, "/settings/account", "/dashboard/", "/api/v1/me/sessions/revoke-others"]
)
def test_a_plugin_can_lock_an_account_out_of_the_browser(browsers, monkeypatch, path):
    """Its check ran for the API only: a deactivated account kept its pages, its files and its sign-in."""
    seen: list[Actor] = []

    def deactivated(user: User, actor: Actor) -> None:
        seen.append(actor)
        raise AuthenticationFailed("This account is deactivated")

    monkeypatch.setattr(registry, "account_checks", [deactivated])
    client = browsers["pagesowner"]
    answer = client.post(path) if path.startswith("/api/") else client.get(path)
    assert answer.status_code in (302, 303, 401), answer.text
    assert "/auth/login" in answer.headers.get("location", "/auth/login")
    assert [(who.channel, who.ip) for who in seen] == [("web", "testclient")]


def test_the_audit_trail_names_who_accepted_an_invitation(browsers):
    """It said that nobody did, from nowhere."""
    owner, other = browsers["pagesowner"], browsers["pagesother"]
    slug = owner.post("/api/v1/orgs", json={"name": "Pages Lab"}).json()["slug"]
    link = owner.post(f"/api/v1/orgs/{slug}/invitations", json={"role": "viewer"}).json()["link"]
    assert "workspace=" in other.post(link.partition("testserver")[2]).headers["location"]
    wanted = select(audit_event.c.user_id, audit_event.c.ip, audit_event.c.channel)
    with connection() as conn:
        accepted = wanted.where(audit_event.c.action == "invitation.accepted")
        last = conn.execute(accepted.order_by(audit_event.c.id.desc())).first()
    joined = get_user_by_username("pagesother")
    assert joined is not None
    assert last is not None
    assert tuple(last) == (joined.id, "testclient", "web")
