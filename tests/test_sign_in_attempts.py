"""How often a password or a second-step code may be tried, and what the answers give away."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import unquote

import pyotp
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

import visiofirm
from visiofirm.accounts import attempts, twofactor
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.db import audit
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.tables import sign_in_attempt, user_session, user_totp
from visiofirm.errors import TooManyAttempts

PASSWORD = "correct horse battery"
WRONG = "Invalid username/email or password"


@pytest.fixture(scope="module")
def app() -> FastAPI:
    init_db()
    found = visiofirm.create_app()
    with TestClient(found):
        for name in ("patient", "other", "coded"):
            create_user("Try", "Again", name, f"{name}@tries.test", PASSWORD, "acme")
        yield found


@pytest.fixture(autouse=True)
def afresh(app) -> None:
    with transaction() as conn:
        conn.execute(delete(sign_in_attempt))
        conn.execute(delete(user_session))


def _from(app: FastAPI, address: str) -> TestClient:
    return TestClient(app, client=(address, 50000), follow_redirects=False)


def _sign_in(browser: TestClient, name: str, password: str = PASSWORD, **headers: str) -> str:
    """Where the login page sends the browser: its message, or the page that opens."""
    form = {"identifier": name, "password": password}
    return unquote(browser.post("/auth/login", data=form, headers=headers).headers["location"])


def _later(seconds: float) -> None:
    """As if every count had been made that much earlier."""
    with transaction() as conn:
        for key, last_at in conn.execute(select(sign_in_attempt.c.key, sign_in_attempt.c.last_at)).all():
            moved = update(sign_in_attempt).where(sign_in_attempt.c.key == key)
            conn.execute(moved.values(last_at=last_at - timedelta(seconds=seconds)))


def _request(address: str = "203.0.113.5", **headers: str) -> Request:
    raw = [(key.replace("_", "-").encode(), value.encode()) for key, value in headers.items()]
    return Request({"type": "http", "client": (address, 1), "headers": raw})


def test_wrong_passwords_make_the_next_try_wait_longer_and_longer(app):
    browser = _from(app, "203.0.113.1")
    for _ in range(6):
        assert WRONG in _sign_in(browser, "patient", "nope")
    assert "try again in 2 seconds" in _sign_in(browser, "patient")  # the right one waits as well
    _later(2)
    assert WRONG in _sign_in(browser, "patient", "nope")
    assert "try again in 4 seconds" in _sign_in(browser, "patient")
    _later(4)
    assert "You are signed in" in _sign_in(browser, "patient")
    assert WRONG in _sign_in(browser, "patient", "nope")  # and the count starts afresh


def test_the_wait_ends_by_itself_and_never_grows_past_its_limit():
    for rule in (attempts.HERE, attempts.ACCOUNT, attempts.ADDRESS):
        assert not rule.wait(rule.free) and rule.wait(rule.free + 1) == timedelta(seconds=2)
        assert rule.wait(10**9) == rule.longest <= timedelta(minutes=15)
        assert rule.left(rule.free, rule.forget * rule.free) == 0


def test_the_answers_do_not_tell_whether_an_account_exists(app):
    answers = []
    for address, name in (("203.0.113.2", "patient"), ("203.0.113.3", "nobody-at-all")):
        browser = _from(app, address)
        answers.append([_sign_in(browser, name, "nope") for _ in range(8)])
    assert answers[0] == answers[1] and "Too many" in answers[0][-1]


def test_an_unknown_name_takes_as_long_as_a_known_one(app, monkeypatch):
    from visiofirm.routes import auth

    checked: list[str] = []
    monkeypatch.setattr(auth, "verify_password", lambda password, hashed: checked.append(hashed) or False)
    _sign_in(_from(app, "203.0.113.4"), "nobody-at-all", "nope")
    assert len(checked) == 1 and checked[0].startswith("$argon2id$")


def test_tries_made_at_once_are_all_counted(app):
    def guess(number: int) -> bool:
        try:
            attempts.begin(_request(), "password", "patient")
        except TooManyAttempts:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(guess, range(24))) == attempts.HERE.free + 1


def test_the_second_step_is_limited_too(app):
    user_id = get_user_by_username("coded").id
    owner = _from(app, "198.51.100.2")
    _sign_in(owner, "coded")
    totp = pyotp.TOTP(owner.post("/api/v1/me/2fa/enrol").json()["secret"])
    owner.post("/api/v1/me/2fa/confirm", json={"code": totp.now()})
    thief = _from(app, "203.0.113.7")
    assert _sign_in(thief, "coded") == "/auth/2fa"

    def code(browser: TestClient, value: str) -> str:
        return unquote(browser.post("/auth/2fa", data={"code": value}).headers["location"])

    for _ in range(6):
        assert "That code is not right" in code(thief, "000000")
    assert "Too many" in code(thief, "000000") and _sign_in(thief, "coded") == "/auth/2fa"
    assert "Too many" in code(thief, "000000")  # the right password does not start it afresh
    assert _sign_in(owner, "coded") == "/auth/2fa"
    with transaction() as conn:
        conn.execute(update(user_totp).where(user_totp.c.user_id == user_id).values(last_step=0))
    assert "You are signed in" in code(owner, totp.now())


def test_the_other_doors_that_ask_for_the_password_are_limited(app):
    browser = _from(app, "203.0.113.8")
    assert "You are signed in" in _sign_in(browser, "other")
    for _ in range(6):
        refused = browser.post("/api/v1/me/2fa/disable", json={"password": "nope"})
        assert refused.status_code == 401
    refused = browser.post("/api/v1/me/2fa/disable", json={"password": PASSWORD})
    assert refused.status_code == 429 and refused.json()["error"] == "too_many_attempts"
    assert refused.headers["Retry-After"] == str(refused.json()["context"]["retry_after"])
    form = {
        "identifier": "other",
        "current_password": PASSWORD,
        "password": "a new password",
        "password_confirm": "a new password",
    }
    assert "Too many" in unquote(browser.post("/auth/reset_password", data=form).headers["location"])


def test_the_audit_trail_shows_who_is_being_guessed(app):
    before = datetime.now(UTC)
    browser = _from(app, "203.0.113.9")
    for name in ("patient", "secret-typed-as-a-name"):
        for _ in range(8):
            _sign_in(browser, name, "nope")
    known, unknown = reversed(audit.entries(since=before, search="user.sign_in_limited"))
    assert (known.target, unknown.target) == ("patient", None)
    assert known.details["limit"] == "account from this address" and known.channel == "web"
    with connection() as conn:
        assert "secret-typed" not in str(conn.execute(select(sign_in_attempt)).all())


def test_a_try_whose_outcome_is_unknown_is_not_counted(app):
    for _ in range(20):
        attempts.begin(_request(), "ldap", "patient").cancel()
    attempts.begin(_request(), "ldap", "patient")


def test_an_ipv6_customer_is_one_address():
    assert attempts._network("2001:db8::1") == attempts._network("2001:db8::ffff:2") == "2001:db8::/64"


def test_an_address_that_tries_many_accounts_has_to_wait(app):
    for number in range(attempts.ADDRESS.free + 1):
        attempts.begin(_request("203.0.113.6"), "password", f"guess-{number}").wrong()
    assert "Too many" in _sign_in(_from(app, "203.0.113.6"), "other")


def test_an_account_of_ones_own_does_not_switch_the_address_limit_off(app, monkeypatch):
    """A right password gives back the one try that was counted for it, and no other."""
    now = datetime.now(UTC)
    monkeypatch.setattr(attempts, "datetime", SimpleNamespace(now=lambda _zone: now))  # nothing is forgotten
    for number in range(attempts.ADDRESS.free):
        attempts.begin(_request(), "password", f"guess-{number}").wrong()
        attempts.begin(_request(), "password", "mine").right()
    attempts.begin(_request(), "password", "one-more").wrong()
    with pytest.raises(TooManyAttempts):
        attempts.begin(_request(), "password", "mine")


def test_a_proxy_that_is_not_trusted_is_counted_as_many_people(caplog):
    assert attempts._address(_request("172.18.0.2", x_forwarded_for="198.51.100.7")) == ("172.18.0.2", True)
    assert "FORWARDED_ALLOW_IPS" in caplog.text
    assert attempts._address(_request("172.18.0.2")) == ("172.18.0.2", False)
    # uvicorn followed the header, or a visitor made it up.
    trusted = _request("10.0.0.5", x_forwarded_for="10.0.0.5, 172.18.0.2")
    assert attempts._address(trusted) == ("10.0.0.5", False)
    assert attempts._address(_request("8.8.8.8", x_forwarded_for="1.2.3.4")) == ("8.8.8.8", False)


def test_an_invented_header_does_not_leave_the_address_uncounted(app):
    let_through = 0
    with pytest.raises(TooManyAttempts):
        for number in range(attempts.ADDRESS.free * attempts.SHARED_BY + 1):
            invented = _request("192.168.1.9", x_forwarded_for=f"198.51.100.{number % 250}")
            attempts.begin(invented, "password", f"guess-{number}").wrong()
            let_through += 1
        attempts.begin(_request("192.168.1.9", x_real_ip="1.1.1.1"), "password", "one-more")
    assert let_through > attempts.ADDRESS.free


def test_a_name_is_the_same_however_it_is_typed(app):
    for number in range(attempts.HERE.free + 1):
        attempts.begin(_request(), "password", ("patient", " Patient", "PATIENT ")[number % 3]).wrong()
    with pytest.raises(TooManyAttempts):
        attempts.begin(_request(), "password", "pAtient")


def _keys() -> set[str]:
    with connection() as conn:
        return set(conn.execute(select(sign_in_attempt.c.key)).scalars())


def test_a_try_that_comes_too_soon_leaves_nothing_behind(app):
    """Refused tries still wrote a row for every name and address they came with."""
    for number in range(attempts.ADDRESS.free + 1):
        attempts.begin(_request(), "password", f"guess-{number}").wrong()
    before = _keys()
    with pytest.raises(TooManyAttempts):
        attempts.begin(_request(), "password", "yet-another")
    assert _keys() == before


def test_counts_that_have_forgotten_everything_are_dropped(app, monkeypatch):
    attempts.begin(_request(), "password", "long-ago").wrong()
    old = _keys()
    _later(attempts.KEPT.total_seconds() + 60)
    attempts.begin(_request("203.0.113.30"), "password", "today").wrong()
    assert old < _keys()  # not at every try
    monkeypatch.setattr(attempts, "_pruned_at", attempts.time.monotonic() - attempts.PRUNE_EVERY - 1)
    attempts.begin(_request("203.0.113.30"), "password", "today").wrong()
    assert _keys() and not old & _keys()


def test_the_start_of_the_server_drops_them_too(app):
    attempts.begin(_request(), "password", "long-ago").wrong()
    _later(attempts.KEPT.total_seconds() + 60)
    with TestClient(FastAPI(lifespan=app.router.lifespan_context)):
        assert _keys() == set()


def test_one_code_used_twice_at_once_signs_in_once(app, monkeypatch):
    user_id = get_user_by_username("other").id
    twofactor.disable(user_id)
    totp = pyotp.TOTP(twofactor.begin(user_id, "other").secret)
    twofactor.confirm(user_id, totp.now())
    codes = update(user_totp).where(user_totp.c.user_id == user_id)
    with transaction() as conn:
        conn.execute(codes.values(last_step=0))
    find = twofactor._matching_step

    def taken_in_between(secret: str | None, code: str) -> int | None:
        step = find(secret, code)
        with transaction() as conn:  # part of the check's own transaction, as SQLite has one writer
            conn.execute(codes.values(last_step=step))
        return step

    monkeypatch.setattr(twofactor, "_matching_step", taken_in_between)
    with atomic():
        assert not twofactor.verify(user_id, totp.now())
    twofactor.disable(user_id)
