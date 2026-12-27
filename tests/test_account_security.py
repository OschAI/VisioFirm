"""How accounts sign in: argon2id, sessions, two-step codes, passkeys, fine-grained tokens.

Everything runs through real HTTP requests on the app, as a browser and as a
script would make them. Passkeys are exercised with a small software
authenticator that signs exactly what a security key or phone would.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct

import bcrypt
import cbor2
import pyotp
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@pytest.fixture(scope="module")
def app():
    import visiofirm
    from visiofirm.accounts.user import init_db

    init_db()
    app = visiofirm.create_app()
    # Started, as a served app is: project creation hands scene files to its jobs.
    with TestClient(app):
        yield app


def _account(username: str) -> int:
    from visiofirm.accounts.user import create_user, get_user_by_username

    create_user("Sec", "User", username, f"{username}@test.local", PASSWORD, "acme")
    return get_user_by_username(username).id


def _browser(app, username: str, password: str = PASSWORD) -> TestClient:
    client = TestClient(app)
    client.post("/auth/login", data={"identifier": username, "password": password}, follow_redirects=False)
    return client


def _api_key(user_id: int) -> str:
    from visiofirm.accounts.user import generate_api_key

    return generate_api_key(user_id)


def test_bcrypt_hashes_become_argon2id_at_sign_in(app):
    from visiofirm.accounts.user import get_user_by_id
    from visiofirm.db.users import get_account_store

    user_id = _account("legacyhash")
    get_account_store().set_password_hash(
        user_id, bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode()
    )
    assert get_user_by_id(user_id).password_hash.startswith("$2b$")

    browser = _browser(app, "legacyhash")
    assert browser.get("/api/v1/me").status_code == 200
    assert get_user_by_id(user_id).password_hash.startswith("$argon2id$")
    assert _browser(app, "legacyhash").get("/api/v1/me").status_code == 200  # and still signs in


def test_api_keys_are_stored_as_hashes(app):
    from visiofirm.accounts.user import get_user_by_id

    user_id = _account("hashedkey")
    key = _api_key(user_id)
    assert get_user_by_id(user_id).api_key != key
    me = TestClient(app).get("/api/v1/me", headers={"Authorization": f"Bearer {key}"})
    assert me.status_code == 200 and me.json()["has_api_key"] is True and "api_key" not in me.json()


def test_sessions_can_be_listed_and_signed_out(app):
    _account("sessions")
    laptop, phone = _browser(app, "sessions"), _browser(app, "sessions")
    listed = laptop.get("/api/v1/me/sessions").json()
    assert len(listed) == 2 and sum(s["current"] for s in listed) == 1

    phone_id = next(s["id"] for s in phone.get("/api/v1/me/sessions").json() if s["current"])
    assert laptop.delete(f"/api/v1/me/sessions/{phone_id}").status_code == 204
    assert phone.get("/api/v1/me").status_code == 401  # the phone is signed out

    tablet = _browser(app, "sessions")
    assert laptop.post("/api/v1/me/sessions/revoke-others").json() == {"revoked": 1}
    assert tablet.get("/api/v1/me").status_code == 401
    assert laptop.get("/api/v1/me").status_code == 200

    laptop.get("/auth/logout", follow_redirects=False)
    assert laptop.get("/api/v1/me").status_code == 401


def test_a_password_change_signs_out_every_other_browser(app):
    from visiofirm.accounts.passwords import verify_password

    user_id = _account("pwchange")
    here, elsewhere = _browser(app, "pwchange"), _browser(app, "pwchange")
    wrong = here.post(
        "/api/v1/me/password", json={"current_password": "nope", "new_password": "a new secret"}
    )
    assert wrong.status_code == 401
    changed = here.post(
        "/api/v1/me/password", json={"current_password": PASSWORD, "new_password": "a new secret"}
    )
    assert changed.status_code == 204
    assert here.get("/api/v1/me").status_code == 200 and elsewhere.get("/api/v1/me").status_code == 401
    from visiofirm.accounts.user import get_user_by_id

    assert verify_password("a new secret", get_user_by_id(user_id).password_hash)


def test_two_step_sign_in(app):
    user_id = _account("totp")
    browser = _browser(app, "totp")
    enrolment = browser.post("/api/v1/me/2fa/enrol").json()
    assert enrolment["uri"].startswith("otpauth://totp/") and "<svg" in enrolment["qr_svg"]
    totp = pyotp.TOTP(enrolment["secret"])

    assert browser.post("/api/v1/me/2fa/confirm", json={"code": "000000"}).status_code == 400
    spent = totp.now()
    codes = browser.post("/api/v1/me/2fa/confirm", json={"code": spent}).json()["codes"]
    assert len(codes) == 10 and browser.get("/api/v1/me/2fa").json() == {
        "enabled": True,
        "recovery_codes_left": 10,
    }

    # A right password alone no longer signs in: it leads to the second step.
    second = TestClient(app)
    step = second.post(
        "/auth/login", data={"identifier": "totp", "password": PASSWORD}, follow_redirects=False
    )
    assert step.headers["location"] == "/auth/2fa" and "access_token" not in second.cookies
    assert second.get("/api/v1/me").status_code == 401
    assert second.get("/auth/2fa").status_code == 200
    wrong = second.post("/auth/2fa", data={"code": "123456"}, follow_redirects=False)
    assert "flash=error" in wrong.headers["location"]

    # The step the confirmation used is spent, so the same code is refused once it was accepted.
    from visiofirm.accounts import twofactor

    assert twofactor.verify(user_id, spent) is False

    # A recovery code works once.
    done = second.post("/auth/2fa", data={"code": codes[0]}, follow_redirects=False)
    assert done.status_code == 303 and second.get("/api/v1/me").status_code == 200
    third = TestClient(app)
    third.post("/auth/login", data={"identifier": "totp", "password": PASSWORD}, follow_redirects=False)
    reused = third.post("/auth/2fa", data={"code": codes[0]}, follow_redirects=False)
    assert "flash=error" in reused.headers["location"]
    assert browser.get("/api/v1/me/2fa").json()["recovery_codes_left"] == 9

    # Turning it off needs the password, and a token cannot do it at all.
    key = _api_key(user_id)
    as_token = TestClient(app).post(
        "/api/v1/me/2fa/disable", json={"password": PASSWORD}, headers={"Authorization": f"Bearer {key}"}
    )
    assert as_token.status_code == 401
    assert browser.post("/api/v1/me/2fa/disable", json={"password": "nope"}).status_code == 401
    assert browser.post("/api/v1/me/2fa/disable", json={"password": PASSWORD}).json()["enabled"] is False


def test_the_public_password_form_cannot_skip_the_second_step(app):
    _account("noskip")
    browser = _browser(app, "noskip")
    totp = pyotp.TOTP(browser.post("/api/v1/me/2fa/enrol").json()["secret"])
    browser.post("/api/v1/me/2fa/confirm", json={"code": totp.now()})
    form = {
        "identifier": "noskip",
        "current_password": PASSWORD,
        "password": "new pw 1234",
        "password_confirm": "new pw 1234",
    }
    refused = TestClient(app).post("/auth/reset_password", data=form, follow_redirects=False)
    assert "flash=error" in refused.headers["location"]
    old = TestClient(app).post(
        "/auth/login", data={"identifier": "noskip", "password": PASSWORD}, follow_redirects=False
    )
    assert old.headers["location"] == "/auth/2fa"  # the password did not change
    assert browser.get("/api/v1/me").status_code == 200  # and the owner is still signed in


class SoftAuthenticator:
    """Signs WebAuthn ceremonies as a platform authenticator with user verification would."""

    def __init__(self, origin: str = "http://testserver") -> None:
        self.origin = origin
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = b"soft-authenticator-credential-01"
        self.count = 0
        self.user_handle = b""

    def _client_data(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin}).encode()

    def create(self, options: dict) -> str:
        numbers = self.key.public_key().public_numbers()
        cose = cbor2.dumps(
            {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        )
        auth_data = (
            hashlib.sha256(options["rp"]["id"].encode()).digest()
            + bytes([0x45])  # user present, user verified, attested credential data
            + struct.pack(">I", 0)
            + bytes(16)  # AAGUID
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + cose
        )
        self.user_handle = _unb64(options["user"]["id"])
        return json.dumps(
            {
                "id": _b64(self.credential_id),
                "rawId": _b64(self.credential_id),
                "type": "public-key",
                "response": {
                    "clientDataJSON": _b64(self._client_data("webauthn.create", options["challenge"])),
                    "attestationObject": _b64(
                        cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
                    ),
                    "transports": ["internal"],
                },
                "clientExtensionResults": {},
            }
        )

    def get(self, options: dict) -> str:
        self.count += 1
        auth_data = (
            hashlib.sha256(options["rpId"].encode()).digest() + bytes([0x05]) + struct.pack(">I", self.count)
        )
        client_data = self._client_data("webauthn.get", options["challenge"])
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return json.dumps(
            {
                "id": _b64(self.credential_id),
                "rawId": _b64(self.credential_id),
                "type": "public-key",
                "response": {
                    "clientDataJSON": _b64(client_data),
                    "authenticatorData": _b64(auth_data),
                    "signature": _b64(signature),
                    "userHandle": _b64(self.user_handle),
                },
                "clientExtensionResults": {},
            }
        )


def test_passkeys_sign_in_without_a_password(app):
    from visiofirm.accounts.user import get_user_by_username

    _account("passkey")
    browser = _browser(app, "passkey")
    device = SoftAuthenticator()

    options = browser.post("/api/v1/me/passkeys/options").json()
    assert options["authenticatorSelection"]["residentKey"] == "required"
    added = browser.post("/api/v1/me/passkeys", json={"credential": device.create(options), "name": "Laptop"})
    assert added.status_code == 201, added.text
    passkey_id = added.json()["id"]
    assert browser.patch(f"/api/v1/me/passkeys/{passkey_id}", json={"name": "Work laptop"}).status_code == 204
    assert [p["name"] for p in browser.get("/api/v1/me/passkeys").json()] == ["Work laptop"]

    # A fresh browser signs in with the passkey alone.
    fresh = TestClient(app)
    answer = device.get(fresh.post("/auth/passkey/options").json())
    signed = fresh.post("/auth/passkey", json={"credential": answer})
    assert signed.status_code == 200, signed.text
    assert signed.json() == {"redirect": "/dashboard"}
    assert fresh.get("/api/v1/me").json()["username"] == "passkey"
    assert any(s["method"] == "passkey" for s in fresh.get("/api/v1/me/sessions").json())

    # A signed answer is good for its own challenge only: replaying it is refused,
    # and so is the same browser posting it twice.
    replay = TestClient(app)
    replay.post("/auth/passkey/options")
    assert replay.post("/auth/passkey", json={"credential": answer}).status_code == 401
    assert fresh.post("/auth/passkey", json={"credential": answer}).status_code == 400

    # Another site's signature (a phishing origin) is refused.
    phished = SoftAuthenticator(origin="https://visiofirm.example.evil")
    phished.key, phished.credential_id, phished.count = device.key, device.credential_id, device.count
    other = TestClient(app)
    refused = other.post(
        "/auth/passkey", json={"credential": phished.get(other.post("/auth/passkey/options").json())}
    )
    assert refused.status_code == 401 and other.get("/api/v1/me").status_code == 401

    # A token, however broad, cannot remove a passkey: that needs the browser.
    token = browser.post("/api/v1/me/tokens", json={"name": "full"}).json()["token"]
    for credential in (token, _api_key(get_user_by_username("passkey").id)):
        scripted = TestClient(app, headers={"Authorization": f"Bearer {credential}"})
        assert scripted.delete(f"/api/v1/me/passkeys/{passkey_id}").status_code == 401
    assert len(browser.get("/api/v1/me/passkeys").json()) == 1

    assert browser.delete(f"/api/v1/me/passkeys/{passkey_id}").status_code == 204
    gone = TestClient(app)
    assert (
        gone.post(
            "/auth/passkey", json={"credential": device.get(gone.post("/auth/passkey/options").json())}
        ).status_code
        == 401
    )


def test_fine_grained_tokens(app):
    user_id = _account("tokens")
    owner = TestClient(app, headers={"Authorization": f"Bearer {_api_key(user_id)}"})
    for name in ("Token Open", "TokenHidden"):
        assert (
            owner.post(
                "/api/v1/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["a"]}
            ).status_code
            == 201
        )

    browser = _browser(app, "tokens")
    made = browser.post(
        "/api/v1/me/tokens", json={"name": "read one project", "scopes": ["read"], "projects": ["Token Open"]}
    ).json()
    assert (
        made["token"].startswith("vfp_") and made["expires_at"] is not None
    )  # 90 days unless asked otherwise
    narrow = TestClient(app, headers={"Authorization": f"Bearer {made['token']}"})
    assert narrow.get("/api/v1/projects/Token Open").status_code == 200
    assert narrow.get("/api/v1/projects/TokenHidden").status_code in (403, 404)
    assert narrow.post("/api/v1/projects/Token Open/classes", json={"classes": ["b"]}).status_code == 403
    assert narrow.post("/api/v1/me/tokens", json={"name": "escalate"}).status_code == 401
    # Read-only means read-only everywhere, not only inside an existing project.
    created = narrow.post(
        "/api/v1/projects", json={"name": "Token New", "setup_type": "Bounding Box", "classes": ["a"]}
    )
    assert created.status_code == 403 and "read-only" in created.json()["detail"]
    assert narrow.post("/api/v1/orgs", json={"name": "Token Org"}).status_code == 403
    assert "Token New" not in [p["name"] for p in owner.get("/api/v1/projects").json()]
    assert "Token Org" not in [o["name"] for o in owner.get("/api/v1/orgs").json()]
    # A project-limited token sees only its projects, and cannot add new ones even with write.
    assert [p["name"] for p in narrow.get("/api/v1/projects").json()] == ["Token Open"]
    writer = browser.post(
        "/api/v1/me/tokens", json={"name": "write one", "scopes": ["write"], "projects": ["Token Open"]}
    ).json()["token"]
    added = TestClient(app, headers={"Authorization": f"Bearer {writer}"}).post(
        "/api/v1/projects", json={"name": "Token Extra", "setup_type": "Bounding Box", "classes": ["a"]}
    )
    assert added.status_code == 403

    listed = browser.get("/api/v1/me/tokens").json()
    assert next(t for t in listed if t["id"] == made["id"])["last_used_at"] is not None
    assert "token" not in next(t for t in listed if t["id"] == made["id"])
    assert browser.post("/api/v1/me/tokens", json={"name": "bad", "scopes": ["root"]}).status_code == 422


def test_an_account_api_key_never_reads_as_a_command_line_option():
    """A bare token_urlsafe starts with "-" one time in 64, and
    ``visiofirm login --token <key>`` then took it for an option."""
    from visiofirm.accounts.user import create_user, get_user_by_api_key, get_user_by_username
    from visiofirm.db.users import get_account_store

    assert create_user("Key", "Prefix", "keyprefix", "keyprefix@example.com", "a long enough password 1!")
    user_id = get_user_by_username("keyprefix").id
    keys = [get_account_store().rotate_api_key(user_id) for _ in range(3)]
    assert all(key.startswith("vfk_") for key in keys)
    assert get_user_by_api_key(keys[-1]) is not None


def test_a_page_that_cannot_be_opened_says_so_as_a_page(app):
    """A browser used to show the API's JSON; a script, and a page's own requests, still get it."""
    _account("lostway")
    client = TestClient(app)
    client.post("/auth/login", data={"identifier": "lostway", "password": PASSWORD})
    for path in ("/annotation/Nothing", "/no/such/address"):
        shown = client.get(path, headers={"Accept": "text/html"})
        assert (shown.status_code, shown.headers["content-type"]) == (404, "text/html; charset=utf-8")
        assert "Nothing is here" in shown.text and 'href="/dashboard/"' in shown.text
        assert client.get(path).json()["error"] == "not_found"
    assert (
        client.get("/api/v1/projects/Nothing", headers={"Accept": "text/html"}).json()["error"] == "not_found"
    )


def test_a_page_without_a_session_leads_to_signing_in_and_back(app):
    """Opened without a session, a page used to answer a browser with the API's JSON."""
    _account("backagain")
    stranger = TestClient(app, headers={"Accept": "text/html"})
    sent = stranger.get("/settings/preferences?a=1&b=2", follow_redirects=False)
    assert sent.status_code == 303
    assert sent.headers["location"] == "/auth/login?next=/settings/preferences%3Fa%3D1%26b%3D2"
    form = {"identifier": "backagain", "next": "/settings/preferences?a=1&b=2"}
    wrong = stranger.post("/auth/login", data={**form, "password": "wrong"}, follow_redirects=False)
    assert "/auth/login?next=/settings/preferences%3Fa%3D1%26b%3D2&flash=error" in wrong.headers["location"]
    right = stranger.post("/auth/login", data={**form, "password": PASSWORD}, follow_redirects=False)
    assert right.headers["location"] == "/settings/preferences?a=1&b=2"

    # A script, a form and the API are told as before.
    assert TestClient(app).get("/settings/preferences", follow_redirects=False).status_code == 401
    assert TestClient(app, headers={"Accept": "text/html"}).get("/api/v1/me").status_code == 401
    assert "signed in" in stranger.get("/auth/signed-in").text
