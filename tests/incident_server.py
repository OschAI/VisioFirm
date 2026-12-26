"""A live server with an administrator and members, and a way to make it fail as a bug does."""

from __future__ import annotations

import httpx
import pytest
from live_server import serving

SECRET_TOKEN = "vfp_abcdefghijklmnopqrstuvwxyz"


LEAKY = f"disk exploded for bob@example.com token={SECRET_TOKEN} on street_042.jpg"


@pytest.fixture(scope="module")
def install():
    """An administrator and a member, on a live server, so the SDK and the CLI are tested over HTTP."""
    import visiofirm
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys, ids = {}, {}
    for name in ("triager", "reporter", "flooder"):
        create_user("In", "Cident", name, f"{name}@incidents.test", "pw-long-enough", "acme")
        ids[name] = get_user_by_username(name).id
        keys[name] = generate_api_key(ids[name])
    before = admins()
    set_admins([*before, ids["triager"]])
    with serving(visiofirm.create_app(), log_level="critical") as url:
        yield {"url": url, "keys": keys, "ids": ids}
    set_admins(before)


def api_of(install, user: str = "triager") -> httpx.Client:
    return httpx.Client(
        base_url=f"{install['url']}/api/v1",
        headers={"Authorization": f"Bearer {install['keys'][user]}"},
        timeout=60,
        limits=httpx.Limits(max_keepalive_connections=0),  # a 500 makes uvicorn close the connection
    )


@pytest.fixture
def crash(monkeypatch):
    """Make GET /admin/storage fail the way a bug does."""
    from visiofirm.services import administration

    def broken(*_args, **_kwargs):
        raise RuntimeError(LEAKY)

    monkeypatch.setattr(administration, "storage", broken)
