"""SQLAlchemy is imported in the layers that .importlinter names, also where only a type checker looks."""

from __future__ import annotations

import ast
from configparser import ConfigParser
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).parents[1]


def _imports_it(source: Path) -> bool:
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        names = [one.name for one in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        if any(name.split(".")[0] == "sqlalchemy" for name in names):
            return True
    return False


def test_no_other_module_imports_sqlalchemy_for_its_types_either() -> None:
    contracts = ConfigParser()
    contracts.read(ROOT / ".importlinter")
    [contract] = [one for one in contracts.values() if one.get("forbidden_modules") == "sqlalchemy"]
    allowed = [
        line.split(" -> ")[0].strip() for line in contract["ignored_imports"].splitlines() if "->" in line
    ]
    found = [
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        for path in (ROOT / "visiofirm").rglob("*.py")
        if _imports_it(path)
    ]
    assert found and not [name for name in found if not any(fnmatch(name, one) for one in allowed)]
