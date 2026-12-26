"""A server without an account, and being signed in by registering: what a person sees, and what an attacker tries."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from visiofirm import config
from visiofirm.accounts import administrators, invitations, sessions
from visiofirm.accounts.user import get_user_by_username
from visiofirm.db import engine, migrate
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.plugins import LoginProvider, registry

PASSWORD = "pw-long-enough"


@pytest.fixture(scope="module")
def app(cache_dir):
    import visiofirm

    made = visiofirm.create_app()
    with TestClient(made):
        yield made


@pytest.fixture
def no_accounts(app, tmp_path: Path, monkeypatch) -> Iterator[None]:
    """The server on a database of its own, that nobody has an account in."""
    shared = engine.address()
    name = f"{shared.database}_first"
    server = sa.create_engine(shared, isolation_level="AUTOCOMMIT")
    postgresql = shared.get_backend_name() == "postgresql"
    if postgresql:
        with server.connect() as conn:
            conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    own = shared.set(database=name if postgresql else str(tmp_path / "empty.db"))
    with monkeypatch.context() as patch:
        patch.setattr(
            config.get_settings(), "database_url_override", own.render_as_string(hide_password=False)
        )
        migrate()
        yield
    if postgresql:
        with server.connect() as conn:
            conn.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
    server.dispose()


@pytest.fixture
def first(app) -> str:
    """Somebody who has an account."""
    if get_user_by_username("first") is None:
        _register(TestClient(app, follow_redirects=False), "first")
    return "first"


@pytest.fixture
def visitor(app) -> TestClient:
    """A browser that has never been here."""
    return TestClient(app, follow_redirects=False)


def _register(browser: TestClient, name: str, headers: dict[str, str] | None = None, **more: str):
    form = {"username": name, "email": f"{name}@first.test", "password": PASSWORD} | more
    return browser.post("/auth/register", data=form, headers=headers)


def _who(browser: TestClient) -> str | None:
    answer = browser.get("/api/v1/me")
    return answer.json()["username"] if answer.status_code == 200 else None


def test_a_server_without_accounts_opens_on_making_one(no_accounts, visitor) -> None:
    assert visitor.get("/auth/login").headers["location"] == "/auth/register"
    page = visitor.get("/", follow_redirects=True)
    assert page.url.path == "/auth/register" and "Create an account" in page.text
    for asked in ("username", "email", "password"):
        assert f'name="{asked}"' in page.text
    for later in ("first_name", "last_name", "company"):
        assert f'name="{later}"' not in page.text


def test_a_plugins_way_to_sign_in_is_still_offered_there(no_accounts, visitor, monkeypatch) -> None:
    monkeypatch.setattr(registry, "login_providers", [lambda: [LoginProvider("oidc", "Acme", "/auth/sso")]])
    page = visitor.get("/auth/login")
    assert page.status_code == 200 and "Sign in with Acme" in page.text


def test_the_first_person_is_signed_in_and_administers_the_server(no_accounts, visitor) -> None:
    administrators.set_signup_policy("closed")  # the first account may be made all the same
    try:
        made = _register(visitor, "first")
        assert made.status_code == 303 and made.headers["location"].startswith("/dashboard/?")
        assert _who(visitor) == "first"
        # The second to come finds the door as closed as the policy says.
        late = TestClient(visitor.app, follow_redirects=False)
        assert late.get("/auth/login").status_code == 200
        assert "closed" in _register(late, "late").headers["location"]
        assert _who(late) is None and get_user_by_username("late") is None
    finally:
        administrators.set_signup_policy("open")
    account = get_user_by_username("first")
    assert account is not None and account.first_name == "first"  # until they say more in the settings
    assert administrators.is_admin(account.id)


def test_whoever_comes_later_administers_nothing(first, visitor) -> None:
    _register(visitor, "second")
    assert _who(visitor) == "second"
    assert visitor.get("/api/v1/admin/overview").status_code == 403


@pytest.mark.parametrize("taken", [{}, {"username": "other"}, {"email": "other@first.test"}])
def test_registering_as_somebody_else_signs_in_as_nobody(first, visitor, taken) -> None:
    """The name, the address or both are taken: also with the right password this is no way to sign in."""
    refused = _register(visitor, "first", **taken)
    assert "already exists" in unquote(refused.headers["location"])
    assert "set-cookie" not in refused.headers and _who(visitor) is None


@pytest.mark.parametrize("origin", ["https://evil.test", "http://testserver:81", "null"])
def test_a_page_of_another_site_signs_nobody_in(visitor, origin: str) -> None:
    """Its form could make an account whose password it knows, and have the visitor work in it unawares."""
    name = f"planted{len(origin)}"
    made = _register(visitor, name, {"origin": origin})
    assert made.headers["location"].startswith("/auth/login?") and "set-cookie" not in made.headers
    assert _who(visitor) is None


@pytest.mark.parametrize("public", [None, "https://label.acme.test"])
def test_a_form_of_this_site_signs_in(visitor, monkeypatch, public) -> None:
    from visiofirm.config import get_settings

    monkeypatch.setattr(get_settings(), "public_url", public)
    name = "behindproxy" if public else "direct"
    _register(visitor, name, {"origin": public or "http://testserver"})
    assert _who(visitor) == name


def test_registering_leads_nowhere_else(visitor) -> None:
    made = _register(visitor, "steered", next="https://evil.test/")
    assert made.headers["location"].startswith("/dashboard/?")


def test_an_invited_person_starts_in_the_workspace(first, visitor) -> None:
    owner = get_user_by_username(first)
    assert owner is not None
    org = get_organisation_store().create_organisation("First Lab", owner_id=owner.id)
    token, _ = invitations.create(org, Role.VIEWER, created_by=owner.id, email="guest@first.test")
    wrong = _register(visitor, "intruder", invite=token)
    assert "another email" in unquote(wrong.headers["location"]) and "set-cookie" not in wrong.headers

    joined = _register(visitor, "guest", invite=token)
    assert "First Lab" in unquote(joined.headers["location"])
    guest = get_user_by_username("guest")
    assert guest is not None and get_organisation_store().role_in(org.org_id, guest.id) is Role.VIEWER
    assert "you are a viewer" in visitor.get("/dashboard/").text


def test_two_step_sign_in_is_still_asked_for_where_it_is_the_rule(visitor) -> None:
    administrators.set_signup_policy("open", require_two_factor=True)
    try:
        _register(visitor, "onestep")
        assert visitor.get("/api/v1/projects").json()["error"] == "two_factor_required"
        assert visitor.get("/dashboard/").headers["location"].startswith("/settings/security")
    finally:
        administrators.set_signup_policy("open", require_two_factor=False)


def test_the_session_is_one_like_any_other(visitor) -> None:
    """It is in the person's list and ends when they sign out, on the server too."""
    _register(visitor, "leaver")
    leaver = get_user_by_username("leaver")
    assert leaver is not None
    assert [session.method for session in sessions.of_user(leaver.id)] == ["password"]
    cookie = visitor.cookies[sessions.COOKIE]
    visitor.get("/auth/logout")
    assert sessions.of_user(leaver.id) == []
    visitor.cookies.set(sessions.COOKIE, cookie)
    assert _who(visitor) is None
