"""No page loads anything from another host: it works offline, and tells nobody who visits."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PACKAGE = Path(__file__).resolve().parents[1] / "visiofirm"
STATIC = PACKAGE / "static"
VENDOR = STATIC / "vendor"
REMOTE = r"(?:https?:)?//"
# What a tag loads by itself: a link a person follows may go anywhere.
LOADS = re.compile(
    rf"""<(?:script|img|iframe|source|video|audio|embed)\b[^>]*\bsrc\s*=\s*["']?{REMOTE}|"""
    rf"""<link\b[^>]*\bhref\s*=\s*["']?{REMOTE}""",
    re.IGNORECASE,
)
STYLES = re.compile(rf"""(?:url\(\s*["']?|@import\s+["']){REMOTE}""", re.IGNORECASE)
SCRIPTS = re.compile(rf"""(?:\bfrom|\bimport|\bimport\(|\bfetch\()\s*["'`]{REMOTE}""")


def _remote(files: list[Path], pattern: re.Pattern[str]) -> list[str]:
    assert files
    return [
        f"{path}: {found.group()}" for path in files for found in pattern.finditer(path.read_text("utf-8"))
    ]


def test_no_source_loads_from_another_host() -> None:
    templates = list((PACKAGE / "templates").rglob("*.html"))
    styles = list(STATIC.rglob("*.css"))
    scripts = list((STATIC / "ts").rglob("*.ts"))
    assert _remote(templates, LOADS) + _remote(templates + styles, STYLES) + _remote(scripts, SCRIPTS) == []


def test_every_file_a_vendored_style_prefers_is_shipped() -> None:
    """Each font's first source is there; the older formats after it are for browsers that lack ES modules."""
    for style in VENDOR.rglob("*.css"):
        for source in re.findall(r"src:\s*url\(([^)]+)\)", style.read_text("utf-8")):
            assert (style.parent / source.strip("\"'")).is_file(), f"{style}: {source}"


def test_vendored_files_carry_their_licence() -> None:
    folders = [folder for folder in VENDOR.iterdir() if folder.is_dir()]
    assert {folder.name for folder in folders} == {
        "fontawesome",
        "inter",
        "swagger-ui",
    }
    assert all((folder / "LICENSE").stat().st_size > 1000 for folder in folders)


def test_the_list_of_licences_has_every_library_we_ship() -> None:
    """``tools/build.mjs`` writes it; those from npm are in the bundles only, and have no other place for theirs."""
    listed = (STATIC / "dist" / "LICENSES.txt").read_text("utf-8")
    versions = json.loads((PACKAGE.parent / "package.json").read_text("utf-8"))["devDependencies"]
    for name in ("three", "driver.js", "plotly.js-cartesian-dist-min"):
        assert f"\n{name} {versions[name]}\n" in listed, name
    for folder in VENDOR.iterdir():
        if folder.is_dir():
            assert (folder / "LICENSE").read_text("utf-8").strip() in listed, folder.name
    assert "MoGe" in listed


@pytest.fixture(scope="module")
def client() -> TestClient:
    import visiofirm

    return TestClient(visiofirm.create_app())


def test_the_api_reference_is_served_from_the_package(client: TestClient) -> None:
    page = client.get("/api/v1/docs")
    assert page.status_code == 200
    assert not LOADS.search(page.text)
    assert '"validatorUrl": null' in page.text, "the validator badge sends the schema's address out"
    for asset in re.findall(r'(?:href|src)="(/static/[^"]+)"', page.text):
        assert client.get(asset).status_code == 200, asset
    old = client.get("/api/v1/redoc", follow_redirects=False)
    assert old.headers["location"] == "/api/v1/docs"
