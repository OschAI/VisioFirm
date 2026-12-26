"""What the documentation imports from this package is there, in this checkout."""

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = [ROOT / "README.md", *(p for p in ROOT.glob("docs/**/*.md") if "superpowers" not in p.parts)]
# The Python reference is on the website, which is another repository: a page for each of these modules.
REFERENCE = [
    ("visiofirm.client", "Client"),
    ("visiofirm.auth_client", "login"),
    ("visiofirm.auth_client", "logout"),
    ("visiofirm.auth_client", "get_current_user_id"),
    ("visiofirm.projects", "VFProjects"),
    ("visiofirm.projects", "ensure_unique_project_name"),
    ("visiofirm.projects", "extract_archive"),
    ("visiofirm.projects", "generate_unique_project_name"),
    ("visiofirm.projects", "process_local_data_path"),
    ("visiofirm.exporter", "VFExporter"),
    ("visiofirm.preannotator", "VFPreAnnotator"),
    ("visiofirm.blindtrust", "VFBlindTrust"),
    ("visiofirm.imagedownloader", "VFImageDownloader"),
    ("visiofirm.imageremover", "VFImageRemover"),
    ("visiofirm.imageremover", "match_image_by_name"),
    ("visiofirm.imageplot", "VFImagePlot"),
]


def _in_pages() -> Iterator[tuple[str, str]]:
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for block in re.findall(r"^( *)```(?:python|py)\b[^\n]*\n(.*?)^\1```", text, re.M | re.S):
            for line in re.findall(r"^ *(from visiofirm\S* import (?:\([^)]*\)|[^\n]*))", block[1], re.M):
                [statement] = ast.parse(line).body
                assert isinstance(statement, ast.ImportFrom) and statement.module
                yield from ((statement.module, name.name) for name in statement.names)


# Named like a module and none: files, and the group of a plugin's entry points.
NO_MODULES = {f"visiofirm.{name}" for name in ("env", "jsonl", "parquet", "mcpb", "annotation_types")}


def _dotted() -> set[str]:
    """Every ``visiofirm.x.y`` of the pages, and of what the changelog's tables of moved names lead to."""
    rows = re.findall(r"^ *\| .* \| (.*) \|$", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    texts = [*(page.read_text(encoding="utf-8") for page in PAGES), *rows]
    return {
        name for text in texts for name in re.findall(r"(?<![\w./@-])visiofirm(?:\.\w+)+", text)
    } - NO_MODULES


FOUND = sorted({*REFERENCE, *_in_pages()})


def test_the_pages_are_read() -> None:
    assert ("visiofirm", "Client") in FOUND and len(FOUND) > len(REFERENCE) + 10


@pytest.mark.parametrize(("module", "name"), FOUND)
def test_a_documented_import_works(module: str, name: str) -> None:
    found = importlib.import_module(module)
    assert ROOT in Path(str(found.__file__)).parents, "another checkout's file was found"
    if not hasattr(found, name):
        importlib.import_module(f"{module}.{name}")


@pytest.mark.parametrize("name", sorted(_dotted()))
def test_a_dotted_name_leads_somewhere(name: str) -> None:
    found: object = importlib.import_module("visiofirm")
    path = "visiofirm"
    for part in name.split(".")[1:]:
        path = f"{path}.{part}"
        if not hasattr(found, part):
            try:
                importlib.import_module(path)
            except ModuleNotFoundError as exc:
                if str(exc.name).startswith("visiofirm"):
                    raise
                pytest.skip(f"needs {exc.name}")
        found = getattr(found, part)
