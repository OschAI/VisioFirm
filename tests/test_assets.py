"""The bundled front end: every page names files that are there, and browsers keep them the right way."""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from visiofirm.assets import DIST, STATIC, BrokenBuild, Manifest
from visiofirm.observability.browser_stack import restore, script_frames

TEMPLATES = STATIC.parent / "templates"
FOR_GOOD = "public, max-age=31536000, immutable"


@pytest.fixture(scope="module")
def client() -> TestClient:
    import visiofirm

    return TestClient(visiofirm.create_app())


def _entries() -> dict[str, dict[str, dict[str, object]]]:
    return json.loads((DIST / "manifest.json").read_text("utf-8"))


def _hashed(name: str) -> str:
    return f"/static/dist/{_entries()['scripts'][name]['file']}"


def test_every_script_and_style_a_template_names_is_built() -> None:
    manifest = Manifest(DIST)
    named = [
        (path.name, kind, name)
        for path in TEMPLATES.rglob("*.html")
        for kind, name in re.findall(r"\{\{\s*(script|style)\(([^)]*)\)", path.read_text("utf-8"))
    ]
    assert len(named) > 20
    for template, kind, name in named:
        assert re.fullmatch(r"'\w+'", name), (
            f"{template}: {kind}({name}) is not a plain name, which this test reads"
        )
        assert name.strip("'") in (manifest.scripts if kind == "script" else manifest.styles), (
            f"{template}: {name}"
        )


def test_every_file_of_the_manifest_is_there() -> None:
    entries = _entries()
    files = {str(entry["file"]) for part in entries.values() for entry in part.values()}
    chunks = {chunk for entry in entries["scripts"].values() for chunk in entry["chunks"]}  # type: ignore[attr-defined]
    assert [name for name in sorted(files | chunks) if not (DIST / name).is_file()] == []


def test_an_entry_that_is_not_built_is_named_with_those_that_are() -> None:
    manifest = Manifest(DIST)
    for tag in (manifest.script, manifest.style):
        with pytest.raises(LookupError, match=r"'no-such-page'.*(imageEditor, |settings, )"):
            tag("no-such-page")


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        '{"scripts": {"ma',
        "[]",
        "{}",
        '{"scripts": {"main": {"file": "main-A.js", "chunks": []}}}',
        '{"scripts": {"main": {"file": "main-A.js"}}, "styles": {}}',
        '{"scripts": {"main": {"file": "gone-A.js", "chunks": []}}, "styles": {}}',
        '{"scripts": {"main": {"file": "main-A.js", "chunks": ["gone-A.js"]}}, "styles": {}}',
        '{"scripts": {}, "styles": {"base": {"file": "gone-A.css"}}}',
    ],
)
def test_a_broken_build_stops_the_start_and_says_what_to_do(tmp_path: Path, text: str | None) -> None:
    (tmp_path / "main-A.js").write_text("")
    if text is not None:
        (tmp_path / "manifest.json").write_text(text)
    with pytest.raises(BrokenBuild, match="npm run build") as broken:
        Manifest(tmp_path)
    assert str(tmp_path) in str(broken.value)


def test_no_template_reaches_a_script_past_the_manifest() -> None:
    for path in TEMPLATES.rglob("*.html"):
        assert not re.search(r"/static/(?:js|ts|dist)/\w|\bimport\b[^\n]*from", path.read_text("utf-8")), (
            path.name
        )


def test_a_bundled_file_is_kept_for_good_and_travels_compressed(client: TestClient) -> None:
    url = _hashed("imageEditor")
    plain = (DIST / Path(url).name).read_bytes()
    with client.stream("GET", url, headers={"Accept-Encoding": "gzip"}) as answer:
        sent = b"".join(answer.iter_raw())
    assert answer.headers["cache-control"] == FOR_GOOD
    assert answer.headers["content-encoding"] == "gzip" and answer.headers["vary"] == "Accept-Encoding"
    assert answer.headers["content-type"].startswith(("text/javascript", "application/javascript"))
    assert int(answer.headers["content-length"]) == len(sent) < len(plain) / 2
    assert gzip.decompress(sent) == plain

    whole = client.get(url, headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in whole.headers and whole.content == plain
    assert whole.headers["vary"] == "Accept-Encoding"
    part = client.get(url, headers={"Accept-Encoding": "gzip", "Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == plain[:10]


@pytest.mark.parametrize(
    "url", ["/static/css/assistant.css", "/static/img/brand/favicon.svg", "/static/dist/manifest.json"]
)
def test_a_file_whose_name_stays_is_checked_before_it_is_used_again(client: TestClient, url: str) -> None:
    for encoding in ("gzip", "identity"):
        first = client.get(url, headers={"Accept-Encoding": encoding})
        assert first.status_code == 200 and first.headers["cache-control"] == "no-cache"
        again = client.get(url, headers={"Accept-Encoding": encoding, "If-None-Match": first.headers["etag"]})
        assert again.status_code == 304 and not again.content
        assert again.headers["vary"] == "Accept-Encoding"


@pytest.mark.parametrize("asked", ["gzip;q=0", "br, gzip; q=0.0", "identity, x-gzip2", ""])
def test_a_client_that_refuses_gzip_gets_the_file_as_it_is(client: TestClient, asked: str) -> None:
    answer = client.get(_hashed("imageEditor"), headers={"Accept-Encoding": asked})
    assert answer.status_code == 200 and "content-encoding" not in answer.headers


@pytest.mark.parametrize("asked", ["br;q=1.0, gzip;q=0.5", "GZIP", "deflate,gzip"])
def test_a_client_that_takes_gzip_gets_it(client: TestClient, asked: str) -> None:
    assert (
        client.get(_hashed("imageEditor"), headers={"Accept-Encoding": asked}).headers["content-encoding"]
        == "gzip"
    )


def test_other_spellings_of_a_path_keep_nothing_more(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the disk ignores case, each spelling finds the file: anyone could fill the memory with them."""
    made = []
    compress = gzip.compress
    monkeypatch.setattr(gzip, "compress", lambda *args, **kwargs: made.append(1) or compress(*args, **kwargs))
    for url in (_hashed("login"), "/static/css/admin.css"):
        folder, name = url.rsplit("/", 1)
        for spelling in (name, name.upper(), name.capitalize(), name.swapcase(), name.title(), name):
            client.get(f"{folder}/{spelling}", headers={"Accept-Encoding": "gzip"})
    assert len(made) <= 2


def test_pictures_are_sent_as_they_are_and_a_missing_file_is_not_kept(client: TestClient) -> None:
    picture = client.get("/static/img/brand/vf-180.png", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in picture.headers and picture.headers["cache-control"] == "no-cache"
    gone = client.get("/static/dist/main-AAAAAAAA.js")
    assert gone.status_code == 404 and "immutable" not in gone.headers.get("cache-control", "")


def test_a_place_in_a_bundled_file_is_led_back_to_its_source() -> None:
    script = Path(_hashed("imageEditor")).name
    line, text = next(
        (number, text)
        for number, text in enumerate((DIST / script).read_text("utf-8").splitlines(), start=1)
        if "function requestDraw(" in text
    )
    column = text.index("function requestDraw(") + 1
    source = (STATIC / "ts" / "editor" / "state" / "redraw.ts").read_text("utf-8").splitlines()
    wanted = next(
        n for n, row in enumerate(source, start=1) if row.startswith("export function requestDraw(")
    )
    place = f"http://h:8000/static/dist/{script}:{line}:{column}"

    chrome = restore(
        f"TypeError: x\n    at requestDraw (http://h:8000/no/other.js:1:1)\n    at requestDraw2 ({place})"
    )
    assert f"/static/ts/editor/state/redraw.ts:{wanted}:" in chrome and "h:8000" not in chrome
    assert script_frames(chrome) == ["editor/state/redraw.ts:requestDraw"]
    assert script_frames(restore(f"requestDraw@{place}\n@https://cdn.example/lib.js:1:1")) == [
        "editor/state/redraw.ts:requestDraw"
    ]


def test_a_place_in_a_library_is_led_back_to_its_package() -> None:
    script = next(DIST.glob("pointCloudView-*.js"))
    lines = script.read_text("utf-8").splitlines()
    line, column = next(
        (number, text.index("OrbitControls=class") + 1)
        for number, text in enumerate(lines, start=1)
        if "OrbitControls=class" in text
    )
    trace = restore(f"at update (http://h:8000/static/dist/{script.name}:{line}:{column})")
    assert "(/node_modules/three/examples/jsm/controls/OrbitControls.js:" in trace
    assert script_frames(trace) == []


def test_a_page_from_before_an_upgrade_still_names_the_bundled_file() -> None:
    """Its files are gone: the name without the hash keeps its errors in one incident."""
    old = restore("TypeError: x\n    at drawBox (http://h:8000/static/dist/main-AAAAAAAA.js:12:3)")
    assert "/static/dist/main-AAAAAAAA.js:12:3" in old
    assert script_frames(old) == ["main.js:drawBox"]


def test_files_of_one_name_in_two_folders_are_told_apart() -> None:
    stack = "TypeError: x\n    at drag (/static/ts/video/keypoints.ts:12:7)\n    at drag (/static/ts/editor/tools/keypoints.ts:9:1)"
    assert script_frames(stack) == ["video/keypoints.ts:drag", "editor/tools/keypoints.ts:drag"]
