"""The templates of the two editors, every part of a page included."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from visiofirm import shortcuts

TEMPLATES = Path(__file__).resolve().parents[1] / "visiofirm" / "templates"
IMAGE_EDITOR = (
    "image_annotation.html",
    *(f"image_annotation/{path.name}" for path in sorted((TEMPLATES / "image_annotation").glob("*.html"))),
)
EDITORS = {
    "image": IMAGE_EDITOR,
    "video": ("video_annotation.html",),
    "keyboard tools": ("_keyboard_tools.html",),
}


def _page(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("editor", EDITORS)
def test_every_action_an_editor_names_is_in_the_registry(editor: str) -> None:
    named = set(re.findall(r'data-action="([^"]+)"', "".join(map(_page, EDITORS[editor]))))
    assert named and named <= {action.id for action in shortcuts.ACTIONS}


@pytest.mark.parametrize("page", [page for pages in EDITORS.values() for page in pages])
def test_an_editor_closes_every_block_it_opens(page: str) -> None:
    """One closing tag too many and the browser still shows a page, with its canvas 0 pixels wide."""
    html = _page(page)
    assert len(re.findall(r"<div\b", html)) == html.count("</div>")
