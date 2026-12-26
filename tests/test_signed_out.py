"""What an unauthenticated browser gets.

Every other browser test signs in first, which is how a regression here went
unnoticed: the root page stopped redirecting and started returning a 401 JSON
body, so the first thing a new user saw after `visiofirm` was an error.

The pages choose between a redirect and content, so a missing cookie is an
answer rather than a failure -- but the API still has to refuse.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def anonymous(cache_dir):
    import visiofirm
    from visiofirm.accounts.user import create_user, init_db

    init_db()
    create_user("Signed", "Out", "signedout", "signedout@test.local", "pw", "acme")
    with TestClient(visiofirm.create_app(), follow_redirects=False) as client:
        yield client


@pytest.mark.parametrize("path", ["/", "/dashboard/", "/projects/new"])
def test_pages_redirect_to_the_login_form(anonymous, path: str) -> None:
    response = anonymous.get(path)
    assert response.status_code in (302, 303, 307)
    assert "/auth/login" in response.headers["location"]


def test_the_login_form_itself_is_reachable(anonymous) -> None:
    assert anonymous.get("/auth/login").status_code == 200
    assert anonymous.get("/auth/register").status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/projects",
        "/api/v1/me",
        "/api/v1/projects/Anything/images",
    ],
)
def test_the_api_refuses_rather_than_redirecting(anonymous, path: str) -> None:
    """A redirect would turn an API call into an HTML login page."""
    response = anonymous.get(path)
    assert response.status_code == 401
    assert response.json()["error"] == "unauthenticated"


def test_health_needs_no_credentials(anonymous) -> None:
    assert anonymous.get("/api/v1/health").status_code == 200


def test_project_media_is_refused(anonymous) -> None:
    assert anonymous.get("/projects/Anything/images/secret.png").status_code == 401


def test_signing_in_reaches_the_dashboard(anonymous) -> None:
    token = anonymous.post("/auth/login", data={"identifier": "signedout", "password": "pw"})
    anonymous.cookies.set("access_token", token.cookies.get("access_token"))
    try:
        root = anonymous.get("/")
        assert root.status_code == 303 and root.headers["location"] == "/dashboard"
        assert anonymous.get("/dashboard/").status_code == 200
    finally:
        anonymous.cookies.clear()


def test_the_new_project_page_greys_out_scenes_without_their_extra(anonymous, monkeypatch) -> None:
    from visiofirm.services.scenes import support

    token = anonymous.post("/auth/login", data={"identifier": "signedout", "password": "pw"})
    anonymous.cookies.set("access_token", token.cookies.get("access_token"))
    try:
        assert 'href="/projects/new"' in anonymous.get("/dashboard/").text
        monkeypatch.setattr(support, "REQUIRED_MODULES", ("visiofirm_no_such_module",))
        page = anonymous.get("/projects/new")
        assert page.status_code == 200
        assert "data-scenes-missing=" in page.text and "visiofirm[scenes]" in page.text
    finally:
        anonymous.cookies.clear()
