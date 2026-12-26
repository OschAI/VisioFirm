"""A browser somebody has signed in on is not made to wait by anybody else's guesses."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_sign_in_attempts import PASSWORD, _from, _later, _request, _sign_in, afresh, app

from visiofirm.accounts import attempts, browsers, sessions
from visiofirm.accounts.user import UserUpdate, get_user_by_username, update_user
from visiofirm.db.engine import get_engine
from visiofirm.errors import TooManyAttempts

__all__ = ["afresh", "app"]
HOME = "203.0.113.50"


def _with(app: FastAPI, cookie: str, address: str = HOME) -> TestClient:
    browser = _from(app, address)
    browser.cookies.set(browsers.COOKIE, cookie)
    return browser


def _known(app: FastAPI, name: str = "patient") -> str:
    """The cookie of a browser that ``name`` signed in on, and out of again."""
    browser = _from(app, HOME)
    assert "You are signed in" in _sign_in(browser, name)
    browser.get("/auth/logout")
    assert sessions.COOKIE not in browser.cookies
    return browser.cookies[browsers.COOKIE]


def test_someone_at_the_same_address_cannot_keep_the_owner_out(app, monkeypatch):
    """Whoever asks again just as a wait ends took every try: the owner got in none of twelve times."""
    now = datetime.now(UTC)
    monkeypatch.setattr(
        attempts, "datetime", SimpleNamespace(now=lambda _zone: now)
    )  # a wait ends by _later only
    cookie = _known(app)
    for _ in range(12):
        for _ in range(8):
            _sign_in(_from(app, HOME), "patient", "nope")
        assert "Too many" in _sign_in(_from(app, HOME), "patient")
        assert "You are signed in" in _sign_in(_with(app, cookie), "patient")
        _later(10)


def test_a_known_browser_has_a_limit_of_its_own(app):
    browser = _with(app, _known(app))
    for _ in range(attempts.HERE.free + 1):
        assert "Too many" not in _sign_in(browser, "patient", "nope")
    assert "Too many" in _sign_in(browser, "patient")
    # On any other account it is a stranger, and it does not count for the others.
    assert "You are signed in" in _sign_in(_from(app, HOME), "patient")
    for _ in range(attempts.HERE.free + 1):
        _sign_in(_with(app, _known(app)), "other", "nope")
    assert "Too many" in _sign_in(_from(app, HOME), "other")


def test_the_cookie_signs_nobody_in_and_says_nothing(app):
    cookie = _known(app)
    assert _with(app, cookie).get("/api/v1/me").status_code == 401
    browser, signature = cookie.split(".")
    assert len(bytes.fromhex(signature)) == 32 and len(base64.urlsafe_b64decode(browser + "==")) == 16
    assert _known(app) != cookie
    header = _from(app, HOME).post("/auth/login", data={"identifier": "patient", "password": PASSWORD})
    line = next(each for each in header.headers.get_list("set-cookie") if each.startswith(browsers.COOKIE))
    assert "HttpOnly" in line and "samesite=lax" in line.lower() and "Max-Age=34560000" in line


@pytest.mark.parametrize("forged", ["", ".", "a.b", "a.\u00e9", "x" * 5000])
def test_a_made_up_cookie_is_a_strangers(app, forged):
    request = _request(cookie=f"{browsers.COOKIE}={forged}".encode().decode("latin-1"))
    assert browsers.recognised(request, get_user_by_username("patient").id) is None
    stolen = _request(cookie=f"{browsers.COOKIE}={_known(app)}")
    assert browsers.recognised(stolen, get_user_by_username("other").id) is None
    assert browsers.recognised(stolen, None) is None


def test_it_ends_with_the_password_and_with_signing_out_everywhere(app):
    user_id = get_user_by_username("patient").id

    def known(cookie: str) -> bool:
        return browsers.recognised(_request(cookie=f"{browsers.COOKIE}={cookie}"), user_id) is not None

    cookie = _known(app)
    assert known(cookie)
    sessions.revoke_all(user_id)
    assert not known(cookie)
    cookie = _known(app)
    update_user(user_id, UserUpdate(password="another password"))
    assert not known(cookie)
    update_user(user_id, UserUpdate(password=PASSWORD))


def test_the_browser_that_asks_for_it_stays_known(app):
    here, elsewhere = _from(app, HOME), _known(app)
    user_id = get_user_by_username("patient").id
    assert "You are signed in" in _sign_in(here, "patient")
    change = {"current_password": PASSWORD, "new_password": "another password"}
    back = {"current_password": "another password", "new_password": PASSWORD}
    for path, body in (("password", change), ("password", back), ("sessions/revoke-others", None)):
        assert here.post(f"/api/v1/me/{path}", json=body).status_code in (200, 204)
        cookie = here.cookies[browsers.COOKIE]
        assert browsers.recognised(_request(cookie=f"{browsers.COOKIE}={cookie}"), user_id)
        assert not browsers.recognised(_request(cookie=f"{browsers.COOKIE}={elsewhere}"), user_id)


def test_a_name_nobody_has_costs_the_same_work(app):
    """The answers are the same, and so is what the server does for them."""
    cookie = _known(app)
    asked: list[str] = []

    def note(_conn, _cursor, statement, *_: object) -> None:
        asked.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        for browser in (_from(app, HOME), _with(app, cookie)):
            seen = []
            for name in ("other", "other@tries.test", "nobody-at-all"):
                asked.clear()
                seen.append((_sign_in(browser, name, "nope"), list(asked)))
            assert seen[0] == seen[1] == seen[2]
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)


def test_a_known_browser_is_known_at_the_second_step_and_to_a_plugin(app):
    cookie, user_id = _known(app), get_user_by_username("patient").id
    for kind in ("code", "ldap"):
        for _ in range(attempts.HERE.free + 1):
            attempts.begin(_request(HOME), kind, "patient").wrong()
        with pytest.raises(TooManyAttempts):
            attempts.begin(_request(HOME), kind, "patient", user_id=user_id)
        known = _request(HOME, cookie=f"{browsers.COOKIE}={cookie}")
        attempts.begin(known, kind, "patient", user_id=user_id).wrong()


def test_signing_the_others_out_gives_no_new_tries(app, monkeypatch):
    """It asks for no password, and gave a new count each time: whoever found an open browser guessed on."""
    now = datetime.now(UTC)
    monkeypatch.setattr(attempts, "datetime", SimpleNamespace(now=lambda _zone: now))  # nothing is forgotten
    browser = _from(app, HOME)
    assert "You are signed in" in _sign_in(browser, "patient")

    def guess(on: TestClient) -> int:
        on.post("/api/v1/me/sessions/revoke-others")
        return on.post("/api/v1/me/2fa/disable", json={"password": "nope"}).status_code

    assert [guess(browser) for _ in range(30)].count(401) == attempts.HERE.free + 1
    stolen = _from(app, "203.0.113.51")
    stolen.cookies.set(sessions.COOKIE, browser.cookies[sessions.COOKIE])
    assert [guess(stolen) for _ in range(30)].count(401) == attempts.HERE.free + 1
    assert browsers.COOKIE not in stolen.cookies
