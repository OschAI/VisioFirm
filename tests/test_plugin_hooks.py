"""Every extension point a plugin relies on is called by the core."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fake_models import detect_with, seen
from PIL import Image


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def site():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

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


def test_an_entry_for_administrators_is_shown_to_them_only(monkeypatch):
    from visiofirm.plugins import NavItem, nav_items_for, registry

    shared, theirs = NavItem("Help", "/help"), NavItem("Licence", "/licence", admin_only=True)
    monkeypatch.setattr(registry, "nav_items", [shared, theirs])
    assert nav_items_for(lambda: True) == [shared, theirs]
    assert nav_items_for(lambda: False) == [shared]


def test_plugins_named_in_the_environment_are_loaded(monkeypatch, tmp_path):
    from visiofirm import plugins

    (tmp_path / "named_plugin.py").write_text(
        "def register(registry): registry.nav_items.append('default')\n"
        "def other(registry): registry.nav_items.append('other')\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setattr(plugins, "entry_points", lambda group: [])
    for named, loaded in {
        "named_plugin": ["default"],
        "named_plugin:other": ["other"],
        "absent:register, named_plugin:absent": [],
    }.items():
        monkeypatch.setattr(plugins, "registry", plugins.Registry())
        monkeypatch.setenv("VISIOFIRM_PLUGINS", named)
        plugins._register_all()
        assert plugins.registry.nav_items == loaded


def test_media_writes_and_deletes_reach_the_storage_backend(site, monkeypatch):
    from visiofirm.plugins import registry

    class Recorder:
        def __init__(self):
            self.uploaded, self.deleted, self.fetched = [], [], []

        def upload(self, path):
            self.uploaded.append(path)

        def delete_many(self, paths):
            self.deleted.extend(paths)
            return {}

        def fetch_to(self, path, target):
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


def test_pre_annotation_fetches_images_from_the_storage_backend(site, monkeypatch, tmp_path):
    """The batch opened the local path directly, so with object storage every image was skipped."""
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.plugins import registry
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate.running import run_preannotation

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
    image = Path(repo.images.all()[0].path)
    kept = tmp_path / image.name
    image.replace(kept)  # evicted from the local cache; the bucket still has it

    class Bucket:
        def fetch_to(self, path, target):
            kept.replace(target)

        def upload(self, path): ...
        def delete_many(self, paths):
            return {}

    monkeypatch.setattr(registry, "storage", Bucket())
    detect_with(monkeypatch, seen("a", 0.9))
    result = run_preannotation(
        repo, PreannotateRequest(mode="zero-shot", model="tiny"), JobHandle(Job(id="t", kind="t", key="t"))
    )
    assert result["processed"] == 1 and result["predictions"] == 1


def test_depth_and_similarity_fetch_images_from_the_storage_backend(site, monkeypatch, tmp_path):
    """Both read the local path directly, so an evicted image was 'missing'."""
    import numpy as np

    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.plugins import registry
    from visiofirm.services import similarity
    from visiofirm.services.depth import maps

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
    image = Path(repo.images.all()[0].path)
    kept = tmp_path / image.name
    image.replace(kept)

    class Bucket:
        def fetch_to(self, path, target):
            Path(target).write_bytes(kept.read_bytes())

        def upload(self, path): ...
        def delete_many(self, paths):
            return {}

    class Embedder:
        def images(self, pictures):
            return np.ones((len(pictures), 4), dtype=np.float32)

    monkeypatch.setattr(registry, "storage", Bucket())
    assert maps.read_image(str(image)).shape == (24, 32, 3)
    assert not image.exists()
    monkeypatch.setattr(similarity, "embedder", Embedder)
    assert similarity.embed_project(repo).embedded == 1


def test_one_unreadable_image_does_not_stop_the_similarity_index(site, monkeypatch):
    import numpy as np

    from visiofirm.accounts.access import project_root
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
    Path(repo.images.all()[0].path).write_bytes(b"truncated")

    class Embedder:
        def images(self, pictures):
            return np.ones((len(pictures), 4), dtype=np.float32)

    monkeypatch.setattr(similarity, "embedder", Embedder)
    done = similarity.embed_project(repo, batch=2)
    assert done.report() == {"embedded": 2, "unreadable": 1, "unreadable_images": ["b0.png"]}


def test_an_unreadable_image_is_skipped_with_ultralytics_loaded(site, monkeypatch):
    """It replaces Pillow's open: for a file that is no picture it wants a package for HEIF."""
    import numpy as np

    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services import similarity

    headers = {"Authorization": f"Bearer {site.key}"}
    body = {"name": "Patched", "setup_type": "Bounding Box", "classes": ["a"]}
    site.post("/api/v1/projects", json=body, headers=headers)
    files = [("files", (f"p{i}.png", _png(), "image/png")) for i in range(2)]
    site.post("/api/v1/projects/Patched/images", files=files, headers=headers)
    repo = ProjectRepository.open(project_root("Patched"))
    Path(repo.images.all()[0].path).write_bytes(b"no picture")
    plain = Image.open

    def patched(source, *args, **kwargs):
        try:
            return plain(source, *args, **kwargs)
        except Image.UnidentifiedImageError:
            raise ModuleNotFoundError("No module named 'pi_heif'") from None

    class Embedder:
        def images(self, pictures):
            return np.ones((len(pictures), 4), dtype=np.float32)

    monkeypatch.setattr(Image, "open", patched)
    monkeypatch.setattr(similarity, "embedder", Embedder)
    assert similarity.embed_project(repo).unreadable == ["p0.png"]
    assert site.get("/api/v1/projects/Patched/images/p0.png/thumbnail", headers=headers).status_code == 404


def test_ultralytics_may_not_install_packages_into_the_server():
    """Its switch is read when it is first imported. A script that only uses the SDK keeps its own."""
    code = """if True:
        import os, visiofirm, visiofirm.sdk
        from visiofirm.inference import registry
        print(os.environ["YOLO_AUTOINSTALL"])
        visiofirm.create_app()
        print(os.environ["YOLO_AUTOINSTALL"])
    """
    environment = {**os.environ, "YOLO_AUTOINSTALL": "true"}
    done = subprocess.run([sys.executable, "-c", code], env=environment, capture_output=True, text=True)
    assert done.stdout.split() == ["true", "false"], done.stderr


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


def test_a_plugin_that_refuses_access_can_say_why(site, monkeypatch):
    """Every refusal read "Your project role does not allow this", whatever the plugin's rule was."""
    from visiofirm.accounts.access import may_work_on
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
    from visiofirm.errors import AuthorizationFailed
    from visiofirm.plugins import Refused, registry
    from visiofirm.sdk import Client

    me = get_user_by_username("hookuser").id
    create_user("Hook", "Stranger", "hookstranger", "stranger@test.local", "pw", "elsewhere")
    stranger = {"Authorization": f"Bearer {generate_api_key(get_user_by_username('hookstranger').id)}"}
    headers = {"Authorization": f"Bearer {site.key}"}
    body = {"name": "Ruled", "setup_type": "Bounding Box", "classes": ["a"]}
    assert site.post("/api/v1/projects", json=body, headers=headers).status_code == 201
    url, change = "/api/v1/projects/Ruled/classes", {"classes": ["a", "b"]}
    verdicts: list[object] = []
    rules = [lambda *asked, place=place: verdicts[place] if asked[2] else None for place in range(3)]
    monkeypatch.setattr(registry, "project_authorizers", rules)
    reason = "main is protected: work on a branch"

    for verdicts[:], told in (
        ([False, None, None], "Your project role does not allow this"),
        ([Refused(reason), None, None], reason),
        ([False, True, Refused(reason)], reason),  # any refusal wins, and the one that explains is shown
    ):
        refused = site.post(url, json=change, headers=headers)
        assert (refused.status_code, refused.json()["detail"]) == (403, told), refused.text
        assert not may_work_on("Ruled", me, "annotate")
    verdicts[:] = [Refused(reason), None, None]
    hidden = site.post(url, json=change, headers=stranger)
    assert hidden.status_code == 404 and reason not in hidden.text

    sdk = Client("http://testserver", api_key=site.key)
    monkeypatch.setattr(sdk, "_http", site)
    site.headers.update(headers)
    try:
        with pytest.raises(AuthorizationFailed, match=reason):
            sdk.project("Ruled").add_classes(["b"])
    finally:
        del site.headers["Authorization"]
    verdicts[:] = [None, None, None]
    assert may_work_on("Ruled", me, "annotate")


def test_a_plugin_adds_its_panel_to_a_projects_settings(site, monkeypatch):
    from markupsafe import Markup

    from visiofirm.plugins import SettingsPanel, registry

    body = {"name": "Panels", "setup_type": "Bounding Box", "classes": ["car"]}
    headers = {"Authorization": f"Bearer {site.key}"}
    folder = site.post("/api/v1/projects", json=body, headers=headers).json()["name"]
    panel = SettingsPanel(
        "quiz", "Quiz & rules", Markup("<p id='mine'>{}</p>").format(folder), script="/ee/quiz.js"
    )
    plain = SettingsPanel("plain", "Plain", "<b>text</b>")
    monkeypatch.setattr(
        registry,
        "settings_panels",
        [lambda project, user_id: panel if project == folder else None, lambda *_: plain],
    )
    site.post("/auth/login", data={"identifier": "hookuser", "password": "pw"})
    page = site.get(f"/projects/{folder}/settings").text
    assert 'href="#plugin-quiz"' in page and 'id="plugin-quiz"' in page and "Quiz &amp; rules" in page
    assert f"<p id='mine'>{folder}</p>" in page
    assert '<script type="module" src="/ee/quiz.js"></script>' in page
    assert "&lt;b&gt;text&lt;/b&gt;" in page  # only what is marked as HTML is taken for it


def test_a_panel_that_fails_leaves_the_rest_of_the_page(site, monkeypatch):
    from visiofirm.observability.incidents import reading
    from visiofirm.plugins import SettingsPanel, registry

    def broken(folder: str, user_id: int) -> SettingsPanel:
        raise RuntimeError("the quiz is gone")

    body = {"name": "Broken panel", "setup_type": "Bounding Box", "classes": ["car"]}
    headers = {"Authorization": f"Bearer {site.key}"}
    folder = site.post("/api/v1/projects", json=body, headers=headers).json()["name"]
    whole = SettingsPanel("whole", "Whole", "still here")
    monkeypatch.setattr(registry, "settings_panels", [broken, lambda *_: whole])
    site.post("/auth/login", data={"identifier": "hookuser", "password": "pw"})
    shown = site.get(f"/projects/{folder}/settings")
    assert shown.status_code == 200 and "still here" in shown.text and 'id="danger"' in shown.text
    assert "A plugin&#39;s card could not be shown" in shown.text and "the quiz is gone" not in shown.text
    [found] = [one for one in reading.list_incidents() if one.message == "the quiz is gone"]
    assert found.id in shown.text
