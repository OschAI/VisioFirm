"""Projects whose display name is not their folder name.

"Highway Traffic" lives in `Highway_Traffic`, and every media URL is built
from the folder. Building one from the display name served a 404 for every
thumbnail -- invisible until a project name contained a space, which no test
project ever did.
"""

from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

pytestmark = pytest.mark.slow

AWKWARD = "Highway Traffic 2024"


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def project(cache_dir):
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Space", "Name", "spacey", "spacey@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("spacey").id)

    with TestClient(visiofirm.create_app(), follow_redirects=False) as client:
        api = client.base_url.join("/api/v1/")
        headers = {"Authorization": f"Bearer {key}"}
        created = client.post(
            api.join("projects"),
            json={"name": AWKWARD, "setup_type": "Bounding Box", "classes": ["car"]},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        client.post(
            api.join(f"projects/{AWKWARD}/images"),
            files=[("files", ("road 01.png", _png(1), "image/png"))],
            headers=headers,
        )
        token = client.post("/auth/login", data={"identifier": "spacey", "password": "pw"})
        client.cookies.set("access_token", token.cookies.get("access_token"))
        yield client, headers, api


def test_the_folder_is_sanitised_but_the_name_is_kept(project, cache_dir) -> None:
    from visiofirm.config import get_settings

    assert (get_settings().projects_dir / "Highway_Traffic_2024").is_dir()
    client, headers, api = project
    assert client.get(api.join(f"projects/{AWKWARD}"), headers=headers).json()["name"] == AWKWARD


def test_every_media_url_resolves(project) -> None:
    """The URLs the UI is handed must be fetchable, not merely well-formed."""
    client, headers, api = project
    for image in client.get(api.join(f"projects/{AWKWARD}/images"), headers=headers).json():
        assert client.get(image["url"]).status_code == 200, image["url"]


def test_the_image_browser_serves_working_thumbnails(project) -> None:
    """The browser draws its grid from /images/page: every thumbnail and image URL must load."""
    client, headers, api = project
    assert client.get(f"/annotation/{AWKWARD}").status_code == 200
    items = client.get(api.join(f"projects/{AWKWARD}/images/page"), headers=headers).json()["items"]
    assert items, "the browser would show no images at all"
    for item in items:
        assert client.get(item["thumbnail"], headers=headers).status_code == 200, item["thumbnail"]
        assert client.get(item["url"]).status_code == 200, item["url"]


def test_the_dashboard_card_thumbnails_resolve(project) -> None:
    import re

    client, _, _ = project
    page = client.get("/dashboard/", follow_redirects=True)
    assert page.status_code == 200
    urls = set(re.findall(r'src="(/(?:api/v1/)?projects/[^"]+)"', page.text))
    assert urls, "the card shows no thumbnails"
    for url in urls:
        assert client.get(url).status_code == 200, url


@pytest.mark.parametrize("setup_type", ["Bounding Box", "Video Detection"])
def test_the_pages_say_the_name_and_address_the_folder(project, setup_type: str) -> None:
    client, headers, api = project
    name = f"Street Scenes {setup_type}"
    asked = {"name": name, "setup_type": setup_type, "classes": ["car"]}
    assert client.post(api.join("projects"), json=asked, headers=headers).status_code == 201
    folder = name.replace(" ", "_")
    editor = client.get(f"/annotation/{folder}").text
    assert f"<title>{name}" in editor
    assert f'<h1 class="vf-sr-only">{name}' in editor
    for page in (editor, *(client.get(f"/projects/{folder}/{at}").text for at in ("settings", "analytics"))):
        assert f'data-project="{folder}" data-title="{name}"' in page
    assert f'data-project="{folder}" data-title="{name}"' in client.get("/dashboard/").text
