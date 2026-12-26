"""A person's LLM endpoints over the API, beyond what tests/assistant goes through."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def clients():
    """Two people, each signed in with a token."""
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    app = visiofirm.create_app()
    signed_in = []
    for name in ("endpointowner", "endpointother"):
        create_user("End", "Point", name, f"{name}@test.local", "pw", "acme")
        key = generate_api_key(get_user_by_username(name).id)
        signed_in.append(
            TestClient(app, base_url="http://testserver/api/v1", headers={"Authorization": f"Bearer {key}"})
        )
    return signed_in


def test_a_change_of_nothing_leaves_the_endpoint_as_it_is(clients):
    owner, other = clients
    body = {"name": "Mine", "base_url": "https://8.8.8.8/v1", "model": "some-model"}
    made = owner.post("/agent/providers", json=body)
    assert made.status_code == 201, made.text
    address = f"/agent/providers/{made.json()['id']}"
    unchanged = owner.patch(address, json={})
    assert unchanged.status_code == 200 and unchanged.json() == made.json()
    assert other.patch(address, json={}).status_code == 404
