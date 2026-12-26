"""Every module of the database layer, and of the two below it that it reads, can be the first one a program imports."""

from __future__ import annotations

import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

import visiofirm
from visiofirm.db.repository import ProjectRepository

ROOT = Path(visiofirm.__file__).parent
PACKAGES = [ROOT / name for name in ("annotypes", "db", "schema")]

# In one process, as starting Python for each would take a minute: each import finds no module of ours.
_IMPORT_EACH = """
import importlib, sys
for name in sys.argv[1:]:
    for loaded in [m for m in sys.modules if m.partition(".")[0] == "visiofirm"]:
        del sys.modules[loaded]
    try:
        importlib.import_module(name)
    except ImportError as error:
        print(f"{name}: {error}")
"""


def test_each_module_can_be_the_first_import() -> None:
    names = [
        ".".join(("visiofirm", *path.relative_to(ROOT).with_suffix("").parts))
        for package in PACKAGES
        for path in sorted(package.rglob("*.py"))
        if "migrations" not in path.parts and path.name != "__init__.py"
    ]
    assert {"visiofirm.db.repository", "visiofirm.annotypes.agreement", "visiofirm.schema.hotkeys"} <= {
        *names
    }
    env = {**os.environ, "PYTHONPATH": str(ROOT.parent)}
    ran = subprocess.run(
        [sys.executable, "-c", _IMPORT_EACH, *names], capture_output=True, text=True, env=env, timeout=120
    )
    assert (ran.returncode, ran.stdout) == (0, ""), ran.stdout + ran.stderr


def test_the_changelog_names_what_there_is(tmp_path: Path) -> None:
    """Its table of where a ``ProjectRepository``'s methods went: each new one is there."""
    text = (ROOT.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    rows = re.findall(r"^  \| (`repo\..+?) \| (`repo\..+) \|$", text, re.MULTILINE)
    assert len(rows) > 50
    repo, missing = ProjectRepository(0, tmp_path), []
    for _old, new in rows:
        feature = ""
        for named, method in re.findall(r"`(?:repo\.(\w+)\.)?(\w+)\(", new):
            feature = named or feature
            if feature and not inspect.isroutine(getattr(getattr(repo, feature), method, None)):
                missing.append(f"repo.{feature}.{method}")
    assert missing == []
