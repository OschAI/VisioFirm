"""Whom a username or an address means, how short a new password may be, and signing in from another site."""

from __future__ import annotations

from urllib.parse import unquote

import httpx
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from visiofirm.accounts.passwords import hash_password
from visiofirm.accounts.user import User, create_user, generate_api_key, get_user_by_username
from visiofirm.cli import main, setup
from visiofirm.db.engine import transaction
from visiofirm.db.tables import sign_in_attempt
from visiofirm.db.users import Account, get_account_store

ADDRESS = "jane@names.test"
JANES, ODDS, SHORT = "janes own password", "another password", "seven77"
WRONG = "Invalid username/email or password"


@pytest.fixture(scope="module")
def app(cache_dir):
    import visiofirm

    made = visiofirm.create_app()
    with TestClient(made):
        create_user("Odd", "Name", ADDRESS, "odd@names.test", ODDS)  # made before the rule
        create_user("Jane", "Doe", "namesjane", ADDRESS, JANES)
        create_user("Bob", "Owner", "namesbob", "bob@names.test", JANES)
        yield made


@pytest.fixture(autouse=True)
def afresh(app) -> None:
    with transaction() as conn:
        conn.execute(delete(sign_in_attempt))


@pytest.fixture
def browser(app) -> TestClient:
    return TestClient(app, follow_redirects=False)


def _account(username: str) -> Account:
    found = get_user_by_username(username)
    assert found is not None
    return found


def _signed_in(app, username: str) -> TestClient:
    """A client with the account's API key."""
    key = generate_api_key(_account(username).id)
    return TestClient(app, headers={"Authorization": f"Bearer {key}"})


def _said(answer: httpx.Response) -> str:
    return unquote(answer.headers["location"])


def _sign_in(browser: TestClient, name: str, password: str, **headers: str) -> str | None:
    """Who the browser is signed in as afterwards."""
    form = {"identifier": name, "password": password}
    browser.post("/auth/login", data=form, headers=headers)
    answer = browser.get("/api/v1/me")
    return answer.json()["username"] if answer.status_code == 200 else None


def _register(browser: TestClient, username: str, email: str, password: str = JANES) -> str:
    form = {"username": username, "email": email, "password": password}
    return _said(browser.post("/auth/register", data=form))


# ------------------------------------------------------------- whom a name means
def test_an_address_signs_its_owner_in(browser) -> None:
    assert _sign_in(browser, ADDRESS, JANES) == "namesjane"


def test_whoever_carries_it_as_a_username_still_signs_in(browser) -> None:
    assert _sign_in(browser, ADDRESS, ODDS) == ADDRESS


@pytest.mark.parametrize("own", [ODDS, JANES])
def test_signing_in_does_not_forget_the_guesses_at_the_other_account(app, own) -> None:
    """Else each of the two could guess at the other for ever, with their own password in between."""
    for _ in range(5):
        TestClient(app).post("/auth/login", data={"identifier": ADDRESS, "password": "a guess"})
    form = {"identifier": ADDRESS, "password": own}
    assert "signed in" in _said(TestClient(app, follow_redirects=False).post("/auth/login", data=form))
    TestClient(app).post("/auth/login", data=form | {"password": "a guess"})
    late = TestClient(app, follow_redirects=False).post("/auth/login", data=form)
    assert "Too many wrong attempts" in _said(late)


def test_an_address_gives_its_owner_a_role_and_nobody_else(app) -> None:
    owner = _signed_in(app, "namesbob")
    org = owner.post("/api/v1/orgs", json={"name": "Names Lab"}).json()["slug"]
    members = f"/api/v1/orgs/{org}/members"
    assert owner.put(members, json={"username": ADDRESS, "role": "editor"}).json()["username"] == "namesjane"
    assert owner.delete(f"{members}/{ADDRESS}").status_code == 204
    assert [m["username"] for m in owner.get(members).json()] == ["namesbob"]


def test_a_username_set_as_an_address_takes_nothing_from_its_holder(app) -> None:
    """An address is not checked: "namesbob" as one must not receive what is meant for the account namesbob."""
    create_user("E", "Vil", "namesevil", "evil@names.test", ODDS)
    get_account_store().update_user(_account("namesevil").id, email="namesbob")
    owner = _signed_in(app, "namesjane")
    org = owner.post("/api/v1/orgs", json={"name": "Janes Lab"}).json()["slug"]
    added = owner.put(f"/api/v1/orgs/{org}/members", json={"username": "namesbob", "role": "editor"})
    assert added.json()["username"] == "namesbob"


def test_the_command_line_means_the_owner_too(app, capsys) -> None:
    assert main(["users", "sign-out", ADDRESS]) == 0
    assert "'namesjane'" in capsys.readouterr().out


# ----------------------------------------------------------------- new usernames
def test_a_username_may_be_an_address_only_when_it_is_ones_own(browser) -> None:
    assert "your own" in _register(browser, "free@names.test", "mallory@names.test")
    assert get_user_by_username("free@names.test") is None
    assert "/dashboard/" in _register(browser, "own@names.test", "Own@names.test")


def test_an_address_that_is_somebodys_username_is_taken(app, browser) -> None:
    """A directory may give the username ann@corp.test to a person whose mail goes elsewhere."""
    get_account_store().create_user(
        first_name="Ann",
        last_name="",
        username="ann@names.test",
        email="ann.lee@names.test",
        password_hash=hash_password(JANES),
    )
    assert "already exists" in _register(browser, "namesmallory", "ann@names.test")
    assert _sign_in(browser, "namesbob", JANES) == "namesbob"
    assert "already exists" in _said(browser.post("/auth/profile", data={"email": "ann@names.test"}))
    assert _account("namesbob").email == "bob@names.test"
    # One's own username is no obstacle.
    own = TestClient(app, follow_redirects=False)
    assert _sign_in(own, "ann@names.test", JANES) == "ann@names.test"
    assert "Profile updated" in _said(own.post("/auth/profile", data={"email": "ann@names.test"}))


def _add(username: str, email: str, password: str) -> int:
    said = ["--username", username, "--email", email, "--password", password]
    return main(["users", "add", *said])


def test_the_command_line_makes_no_such_username_either(app, capsys) -> None:
    assert _add("cli@names.test", "other@names.test", JANES) == 2
    assert "your own" in capsys.readouterr().err
    assert get_user_by_username("cli@names.test") is None


# --------------------------------------------------------- how short a password may be
def test_every_way_to_set_a_password_refuses_a_short_one(browser, capsys) -> None:
    refusal = "at least 8 characters"
    assert refusal in _register(browser, "namesbrief", "brief@names.test", SHORT)
    assert _add("namesbrief", "brief@names.test", SHORT) == 2 and refusal in capsys.readouterr().err
    assert get_user_by_username("namesbrief") is None
    assert main(["users", "passwd", "namesjane", "--password", SHORT]) == 2
    assert refusal in capsys.readouterr().err
    form = {
        "identifier": "namesjane",
        "current_password": JANES,
        "password": SHORT,
        "password_confirm": SHORT,
    }
    assert refusal in _said(browser.post("/auth/reset_password", data=form))
    assert _sign_in(browser, "namesjane", JANES) == "namesjane"  # it is what it was
    change = {"current_password": JANES, "new_password": SHORT}
    assert browser.post("/api/v1/me/password", json=change).status_code == 422
    assert _add("namesbrief", "brief@names.test", f"{SHORT}7") == 0


def test_the_setup_wizard_asks_again(app, monkeypatch, capsys) -> None:
    answers = {"Username": iter(["wizard@names.test", "nameswizard", "nameswizard"])}
    passwords = iter([JANES, SHORT, JANES])
    monkeypatch.setattr(type(get_account_store()), "users", lambda self: [])
    monkeypatch.setattr(setup.console, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(
        setup.console,
        "ask",
        lambda said, default="": next(answers[said]) if said in answers else "wizard@else.test",
    )
    monkeypatch.setattr(setup.console, "secret", lambda *a: next(passwords))
    setup._offer_first_account()
    told = capsys.readouterr().err
    assert "your own" in told and "at least 8 characters" in told
    assert _account("nameswizard").email == "wizard@else.test"


def test_a_short_password_from_before_goes_on_working(app, browser) -> None:
    create_user("Old", "Timer", "namesold", "old@names.test", "pw")
    assert _sign_in(browser, "namesold", "pw") == "namesold"


def test_the_pages_ask_for_the_length_that_the_server_wants(browser, monkeypatch) -> None:
    from visiofirm.templating import TEMPLATES

    monkeypatch.setitem(TEMPLATES.env.globals, "least_password", 11)
    assert _sign_in(browser, "namesjane", JANES) == "namesjane"
    for path in ("/auth/register", "/auth/reset_password", "/settings/security"):
        page = browser.get(path)
        assert 'minlength="11"' in page.text and 'minlength="8"' not in page.text


# ------------------------------------------------------------ from another site
def test_a_form_of_another_site_signs_nobody_in(browser) -> None:
    """It could sign a visitor in to an account of its own, and have them work in it unawares."""
    crossing = {"sec-fetch-site": "cross-site", "origin": "https://evil.test"}
    assert _sign_in(browser, "namesjane", JANES, **crossing) is None
    told = browser.post("/auth/login", data={"identifier": "namesjane", "password": JANES}, headers=crossing)
    assert "another site" in _said(told) and "set-cookie" not in told.headers


@pytest.mark.parametrize("site", ["same-origin", "same-site", "none", None])
def test_every_other_sign_in_goes_on(browser, site) -> None:
    """Behind a proxy that keeps the host to itself, Origin never fits: it is not what decides."""
    said = {"origin": "https://label.acme.test"} | ({"sec-fetch-site": site} if site else {})
    assert _sign_in(browser, "namesjane", JANES, **said) == "namesjane"


def test_the_second_step_needs_a_cookie_that_no_other_site_sends(app) -> None:
    """vf_2fa is SameSite=Lax and vf_webauthn Strict: a form or script elsewhere comes without them."""
    from visiofirm.accounts import twofactor

    if get_user_by_username("namestepper") is None:
        create_user("Two", "Steps", "namestepper", "stepper@names.test", JANES)
    account = _account("namestepper")
    twofactor.confirm(
        account.id, pyotp.TOTP(twofactor.begin(account.id, User.of(account).email).secret).now()
    )
    browser = TestClient(app, follow_redirects=False)
    first = browser.post("/auth/login", data={"identifier": "namestepper", "password": JANES})
    assert first.headers["location"] == "/auth/2fa" and "samesite=lax" in first.headers["set-cookie"].lower()
    options = browser.post("/auth/passkey/options")
    assert "samesite=strict" in options.headers["set-cookie"].lower()
    elsewhere = TestClient(app, follow_redirects=False)
    assert "sign in again" in _said(elsewhere.post("/auth/2fa", data={"code": "123456"}))
    assert elsewhere.post("/auth/passkey", json={"credential": "{}"}).status_code >= 400
