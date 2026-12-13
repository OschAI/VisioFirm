"""Every extension point a plugin relies on is called by the core."""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path

import pytest
from PIL import Image


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def site():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Hook", "Tester", "hookuser", "hook@test.local", "pw", "hooks")
    key = generate_api_key(get_user_by_username("hookuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.key = key
        yield c


def test_login_page_lists_plugin_sign_in_providers(site, monkeypatch):
    from visiofirm.plugins import LoginProvider, registry

    assert "sso-providers" not in site.get("/auth/login").text
    monkeypatch.setattr(
        registry, "login_providers", [lambda: [LoginProvider("acme", "Acme SSO", "/sso/acme")]]
    )
    page = site.get("/auth/login").text
    assert 'href="/sso/acme"' in page and "Sign in with Acme SSO" in page


def test_sidebar_shows_plugin_items_whose_feature_is_on(site, monkeypatch):
    from visiofirm.plugins import NavItem, registry

    site.post("/auth/login", data={"identifier": "hookuser", "password": "pw"})
    monkeypatch.setattr(
        registry,
        "nav_items",
        [NavItem("Audit log", "/extra/audit", feature="audit_log"), NavItem("Help", "/help")],
    )
    page = site.get("/dashboard").text
    assert 'href="/help"' in page and 'href="/extra/audit"' not in page  # feature off
    monkeypatch.setattr(registry, "feature_check", lambda feature: True)
    assert 'href="/extra/audit"' in site.get("/dashboard").text


def test_media_writes_and_deletes_reach_the_storage_backend(site, monkeypatch):
    from visiofirm.plugins import registry

    class Recorder:
        def __init__(self):
            self.uploaded, self.deleted, self.fetched = [], [], []

        def upload(self, path):
            self.uploaded.append(path)

        def delete(self, path):
            self.deleted.append(path)

        def fetch(self, path):
            self.fetched.append(path)

    backend = Recorder()
    monkeypatch.setattr(registry, "storage", backend)
    headers = {"Authorization": f"Bearer {site.key}"}
    created = site.post(
        "/api/v1/projects",
        json={"name": "Stored", "setup_type": "Bounding Box", "classes": ["a"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    up = site.post(
        "/api/v1/projects/Stored/images", files=[("files", ("s.png", _png(), "image/png"))], headers=headers
    )
    assert up.json()["added"] == 1
    assert len(backend.uploaded) == 1 and backend.uploaded[0].endswith("s.png")
    gone = site.request(
        "DELETE", "/api/v1/projects/Stored/images", json={"images": ["s.png"]}, headers=headers
    )
    assert gone.json()["deleted"] == 1
    assert backend.deleted == backend.uploaded


@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="needs the inference extra")
def test_pre_annotation_fetches_images_from_the_storage_backend(site, monkeypatch, tmp_path):
    """The batch opened the local path directly, so with object storage every image was skipped."""
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.plugins import registry
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services import preannotate
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.utils import VFPreAnnotator

    headers = {"Authorization": f"Bearer {site.key}"}
    site.post(
        "/api/v1/projects",
        json={"name": "Fetched", "setup_type": "Bounding Box", "classes": ["a"]},
        headers=headers,
    )
    site.post(
        "/api/v1/projects/Fetched/images", files=[("files", ("f.png", _png(), "image/png"))], headers=headers
    )
    repo = ProjectRepository.open(project_root("Fetched"))
    image = Path(repo.images()[0].path)
    kept = tmp_path / image.name
    image.replace(kept)  # evicted from the local cache; the bucket still has it

    class Bucket:
        def fetch(self, path):
            kept.replace(path)

        def upload(self, path): ...
        def delete(self, path): ...

    class Processor:
        def __init__(self, **kwargs):
            self.policy = type("Policy", (), {"release": lambda self: None})()

        def process_image(self, image, **kwargs):
            return {"boxes": [[1, 1, 9, 9]], "labels": ["a"], "scores": [0.9]}

    monkeypatch.setattr(registry, "storage", Bucket())
    monkeypatch.setattr(VFPreAnnotator, "ImageProcessor", Processor)
    result = preannotate.run_preannotation(
        repo, PreannotateRequest(mode="zero-shot", model="tiny"), JobHandle(Job(id="t", kind="t", key="t"))
    )
    assert result["processed"] == 1 and result["predictions"] == 1


def test_depth_and_similarity_fetch_images_from_the_storage_backend(site, monkeypatch, tmp_path):
    """Both read the local path directly, so an evicted image was 'missing'."""
    import numpy as np

    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.plugins import registry
    from visiofirm.services import depth, similarity

    headers = {"Authorization": f"Bearer {site.key}"}
    site.post(
        "/api/v1/projects",
        json={"name": "Evicted", "setup_type": "Bounding Box", "classes": ["a"]},
        headers=headers,
    )
    site.post(
        "/api/v1/projects/Evicted/images", files=[("files", ("e.png", _png(), "image/png"))], headers=headers
    )
    repo = ProjectRepository.open(project_root("Evicted"))
    image = Path(repo.images()[0].path)
    kept = tmp_path / image.name
    image.replace(kept)

    class Bucket:
        def fetch(self, path):
            if not Path(path).exists():
                Path(path).write_bytes(kept.read_bytes())

        def upload(self, path): ...
        def delete(self, path): ...

    class Embedder:
        def images(self, pictures):
            return np.ones((len(pictures), 4), dtype=np.float32)

    monkeypatch.setattr(registry, "storage", Bucket())
    assert depth._read_image(str(image)).shape == (24, 32, 3)
    image.unlink()
    monkeypatch.setattr(similarity, "embedder", Embedder)
    assert similarity.embed_project(repo) == 1


def test_one_unreadable_image_does_not_stop_the_similarity_index(site, monkeypatch):
    import numpy as np

    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services import similarity

    headers = {"Authorization": f"Bearer {site.key}"}
    site.post(
        "/api/v1/projects",
        json={"name": "Broken", "setup_type": "Bounding Box", "classes": ["a"]},
        headers=headers,
    )
    site.post(
        "/api/v1/projects/Broken/images",
        files=[("files", (f"b{i}.png", _png(), "image/png")) for i in range(3)],
        headers=headers,
    )
    repo = ProjectRepository.open(project_root("Broken"))
    Path(repo.images()[0].path).write_bytes(b"truncated")

    class Embedder:
        def images(self, pictures):
            return np.ones((len(pictures), 4), dtype=np.float32)

    monkeypatch.setattr(similarity, "embedder", Embedder)
    assert similarity.embed_project(repo, batch=2) == 2


def test_account_checks_can_lock_an_account_out(site, monkeypatch):
    from visiofirm.errors import AuthenticationFailed
    from visiofirm.plugins import registry

    headers = {"Authorization": f"Bearer {site.key}"}
    assert site.get("/api/v1/projects", headers=headers).status_code == 200

    def deprovisioned(user, actor):
        raise AuthenticationFailed("This account is deactivated")

    monkeypatch.setattr(registry, "account_checks", [deprovisioned])
    refused = site.get("/api/v1/projects", headers=headers)
    assert refused.status_code == 401 and "deactivated" in refused.text


def test_account_checks_see_the_real_client_address(site, monkeypatch):
    """A client-sent X-Forwarded-For was taken as the caller's address, so an IP allow-list let anyone in."""
    from visiofirm.plugins import registry

    seen = []
    monkeypatch.setattr(registry, "account_checks", [lambda user, actor: seen.append(actor.ip)])
    headers = {"Authorization": f"Bearer {site.key}", "X-Forwarded-For": "10.0.0.1"}
    assert site.get("/api/v1/projects", headers=headers).status_code == 200
    assert seen == ["testclient"]


def test_login_returns_to_a_local_next_url_only(site):
    from visiofirm.routes.auth import safe_next

    assert safe_next("/oauth/authorize?client_id=x") == "/oauth/authorize?client_id=x"
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "", None):
        assert safe_next(bad) is None
    page = site.get("/auth/login", params={"next": "/settings/assistant"}).text
    assert 'name="next" value="/settings/assistant"' in page
    done = site.post(
        "/auth/login",
        data={"identifier": "hookuser", "password": "pw", "next": "/settings/assistant"},
        follow_redirects=False,
    )
    assert done.headers["location"] == "/settings/assistant"
    evil = site.post(
        "/auth/login",
        data={"identifier": "hookuser", "password": "pw", "next": "//evil.example"},
        follow_redirects=False,
    )
    assert evil.headers["location"].startswith("/dashboard")
