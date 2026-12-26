"""VISIOFIRM_PUBLIC_URL: the address in every link the server hands out, whatever a request came to."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import visiofirm
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
from visiofirm.config import Settings, get_settings
from visiofirm.db.schema import migrate

PUBLIC = "https://label.example.com"


@pytest.fixture
def owner():
    migrate()
    if get_user_by_username("linker") is None:
        create_user("Link", "Er", "linker", "linker@test.local", "pw-long-enough", "links")
    client = TestClient(visiofirm.create_app(), base_url="http://10.0.0.9:8000")
    client.headers["Authorization"] = f"Bearer {generate_api_key(get_user_by_username('linker').id)}"
    return client


def _links(owner: TestClient) -> tuple[str, str]:
    slug = owner.post("/api/v1/orgs", json={"name": f"Links {uuid4().hex[:8]}"}).json()["slug"]
    made = owner.post(f"/api/v1/orgs/{slug}/invitations", json={"role": "editor"})
    assert made.status_code == 201, made.text
    return made.json()["link"], owner.get("/api/v1/agent/mcp").json()["server_url"]


def test_links_have_the_public_address(owner, monkeypatch):
    invitation, mcp = _links(owner)
    assert invitation.startswith("http://10.0.0.9:8000/") and mcp == "http://10.0.0.9:8000"
    monkeypatch.setattr(get_settings(), "public_url", PUBLIC)
    invitation, mcp = _links(owner)
    assert invitation.startswith(f"{PUBLIC}/") and mcp == PUBLIC
    assert owner.get(invitation.removeprefix(PUBLIC)).status_code == 200


def test_passkeys_belong_to_the_public_address(owner, monkeypatch):
    from starlette.requests import Request

    from visiofirm.accounts.passkeys import _relying_party

    scope = {"type": "http", "method": "GET", "path": "/", "query_string": b"", "scheme": "http"}
    request = Request(scope | {"headers": [(b"host", b"inside:8000")], "server": ("inside", 8000)})
    assert _relying_party(request) == ("inside", "http://inside:8000")
    monkeypatch.setattr(get_settings(), "public_url", PUBLIC)
    assert _relying_party(request) == ("label.example.com", PUBLIC)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("", None),
        (f" {PUBLIC}/ ", PUBLIC),
        ("http://Box:8000", "http://box:8000"),
        (f"{PUBLIC}:443", PUBLIC),
        ("http://box:80/", "http://box"),
        ("http://box:443", "http://box:443"),
        ("https://Bücher.example", "https://xn--bcher-kva.example"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        ("http://192.168.1.20:8000", "http://192.168.1.20:8000"),
    ],
)
def test_an_address_is_kept_without_its_slash(monkeypatch, given, kept):
    monkeypatch.setenv("VISIOFIRM_PUBLIC_URL", given)
    assert Settings().public_url == kept


@pytest.mark.parametrize(
    "wrong",
    [
        "label.example.com",
        "ftp://a.test",
        f"{PUBLIC}/app",
        "https://me:pw@a.test",
        "https://",
        "https://a.test:0",
        "https://a.test:99999",
        "https://a.test:x",
        "https://a b.test",
        "https://a..test",
        "https://-a.test",
        "http://1.2.3.999",
        f"https://{'a' * 64}.test",
    ],
)
def test_anything_but_an_address_is_refused(monkeypatch, wrong):
    monkeypatch.setenv("VISIOFIRM_PUBLIC_URL", wrong)
    with pytest.raises(ValidationError, match="address"):
        Settings()
