"""An open page does nothing for somebody else who signed in since; and stands alone in its window."""

from __future__ import annotations

import os
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.assets import DIST, Manifest, PackageFiles
from visiofirm.db.users import get_account_store
from visiofirm.version import __version__


@pytest.fixture(scope="module")
def browser(cache_dir):
    """A browser in which `ppsecond` is signed in, with the ids of both people."""
    import visiofirm

    init_db()
    for name in ("ppfirst", "ppsecond"):
        create_user("Page", "Person", name, f"{name}@test.local", "pw", "acme")
    with TestClient(visiofirm.create_app(), follow_redirects=False) as client:
        signed = client.post("/auth/login", data={"identifier": "ppsecond", "password": "pw"})
        client.cookies.set("access_token", signed.cookies["access_token"])
        ids = {name: str(get_user_by_username(name).id) for name in ("ppfirst", "ppsecond")}
        yield client, ids


HEADER = "X-VisioFirm-Page-User"
PROJECT = {"name": "PagePerson", "setup_type": "Bounding Box", "classes": ["car"]}


def test_a_page_of_somebody_else_is_refused_before_anything(browser) -> None:
    client, ids = browser
    first = {HEADER: ids["ppfirst"]}
    for method, path, sent in [
        ("POST", "/api/v1/projects", {"json": PROJECT}),
        ("PATCH", "/api/v1/me/preferences", {"json": {"offer_tour": False}}),
        ("POST", "/api/v1/uploads", {"files": {"files": ("a.png", b"x", "image/png")}}),
        ("GET", "/api/v1/me", {}),
        ("GET", "/api/v1/projects/Nothing/images", {}),
    ]:
        refused = client.request(method, path, headers=first, **sent)
        assert (refused.status_code, refused.json()["error"]) == (401, "another_account"), path
    assert client.get("/api/v1/projects").json() == []


def test_every_answer_names_the_version_and_so_does_the_page(browser) -> None:
    client, ids = browser
    for path, status in [("/dashboard/", 200), ("/api/v1/me", 200), ("/api/v1/projects/Nothing", 404)]:
        answer = client.get(path)
        assert (answer.status_code, answer.headers["X-VisioFirm-Version"]) == (status, __version__), path
    refused = client.get("/api/v1/me", headers={HEADER: ids["ppfirst"]})
    assert (refused.status_code, refused.headers["X-VisioFirm-Version"]) == (401, __version__)
    assert (
        f'<html lang="en" data-version="{__version__}" data-theme="light">' in client.get("/dashboard/").text
    )


def test_a_form_names_the_person_in_its_address(browser) -> None:
    client, ids = browser
    form = {"first_name": "Stolen", "last_name": "Name", "email": "stolen@test.local", "company": "Theirs"}
    refused = client.post(f"/auth/profile?page_user={ids['ppfirst']}", data=form)
    assert refused.status_code == 401
    assert get_account_store().by_id(int(ids["ppsecond"])).first_name == "Page"
    assert client.post(f"/auth/profile?page_user={ids['ppsecond']}", data=form).status_code == 303
    assert get_account_store().by_id(int(ids["ppsecond"])).first_name == "Stolen"


def test_the_persons_own_page_and_a_token_pass(browser) -> None:
    client, ids = browser
    assert client.get("/api/v1/me", headers={HEADER: ids["ppsecond"]}).json()["username"] == "ppsecond"
    assert client.get("/api/v1/me").status_code == 200
    key = generate_api_key(int(ids["ppfirst"]))
    with_token = {HEADER: ids["ppsecond"], "Authorization": f"Bearer {key}"}
    assert client.get("/api/v1/me", headers=with_token).json()["username"] == "ppfirst"


def test_a_page_says_who_it_is_for(browser) -> None:
    client, ids = browser
    page = client.get("/dashboard/")
    assert f'data-user-id="{ids["ppsecond"]}"' in page.text


def test_a_wrong_password_is_no_ended_session(browser) -> None:
    client, _ = browser
    sent = {"current_password": "not it", "new_password": "another one 1"}
    refused = client.post("/api/v1/me/password", json=sent)
    assert (refused.status_code, refused.json()["error"]) == (401, "wrong_credential")


def test_its_name_in_the_address_is_no_filter(browser) -> None:
    """Requests that change things refuse a parameter they do not know; this one is every request's."""
    client, ids = browser
    named = f"page_user={ids['ppsecond']}"
    assert client.delete(f"/api/v1/projects/Nothing?{named}").status_code == 404
    batch = client.post(
        f"/api/v1/projects/Nothing/annotations/batch?{named}", json={"annotations": {"a.png": []}}
    )
    assert batch.status_code == 404
    twice = client.delete(f"/api/v1/projects/Nothing?{named}&page_user={ids['ppfirst']}")
    assert (twice.status_code, twice.json()["error"]) == (401, "another_account")


def test_it_is_asked_before_any_other_check_and_costs_no_query(browser) -> None:
    client, ids = browser
    asked: list[str] = []

    def note(conn: object, cursor: object, statement: str, *_: object) -> None:
        asked.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        for method, path in [
            ("DELETE", "/api/v1/projects/Nothing/"),
            ("DELETE", "/api/v1/projects/Nothing?unknown=1"),
            ("DELETE", "/api/v1/projects/Nothing/comments/99999999999999999999999"),
            ("GET", "/auth/logout"),
        ]:
            refused = client.request(method, path, headers={HEADER: ids["ppfirst"]}, json={"images": ["a"]})
            assert (refused.status_code, refused.json()["error"]) == (401, "another_account"), path
        assert client.get("/static/css/admin.css", headers={HEADER: ids["ppsecond"]}).status_code == 200
        assert client.get("/static/css/admin.css").status_code == 200
    finally:
        event.remove(Engine, "before_cursor_execute", note)
    assert not asked


def test_no_proxy_keeps_a_persons_page(browser) -> None:
    client, _ = browser
    for path in ("/dashboard/", "/settings/account", "/auth/login", "/auth/signed-in"):
        page = client.get(path)
        assert page.status_code == 200, path
        assert "private" in page.headers.get("cache-control", ""), path


def test_a_page_stands_alone_in_its_window(browser) -> None:
    client, _ = browser
    for path in ("/auth/login", "/dashboard/"):
        headers = client.get(path).headers
        assert headers["cross-origin-opener-policy"] == "same-origin"
        assert headers["x-frame-options"] == "SAMEORIGIN"
        assert headers["content-security-policy"] == "frame-ancestors 'self'"
    assert "x-frame-options" not in client.get("/api/v1/me").headers


def test_files_built_again_are_served_without_a_restart(tmp_path) -> None:
    dist = tmp_path / "dist"
    shutil.copytree(DIST, dist)
    manifest, files = Manifest(dist), PackageFiles(dist)
    old = manifest.style("base").split("/")[-1].split('"')[0]
    new = "base-AAAAAAAA.css"
    listed = dist / "manifest.json"
    text = listed.read_text("utf-8")
    listed.write_text("{", "utf-8")  # a build being written: the pages go on with the last one
    assert old in manifest.style("base")
    (dist / old).rename(dist / new)
    listed.write_text(text.replace(old, new), "utf-8")
    os.utime(listed, ns=(1, 1))
    assert new in manifest.style("base")
    assert files._is_own(new) and not files._is_own(old)
