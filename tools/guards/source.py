"""Count, per file: Any, dynamic attributes, inline exemptions, and lines over the limit."""

from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

MAX_LINES = 500
PATHS = ("visiofirm/*.py", "tools/*.py", "tests/*.py", "setup.py", "run.py", "docs/generate_api_reference.py")
METHODS = {"__getattr__", "__getattribute__", "__setattr__", "__delattr__"}
FUNCTIONS = {"getattr", "setattr", "hasattr", "delattr", "vars", "attrgetter", "methodcaller"}
LOADERS = {"exec", "eval", "import_module", "__import__"}
DYNAMIC = METHODS | FUNCTIONS | LOADERS | {"__dict__", "getattr_static", "no_type_check"}
# What switches off mypy, ruff or coverage from inside a file.
INLINE = re.compile(r"#\s*(?:type:\s*ignore|noqa|(?:mypy|ruff|flake8|fmt|yapf|isort|pragma):)", re.IGNORECASE)


def tracked(root: Path, paths: tuple[str, ...]) -> list[str]:
    """What git tracks, and new files before they are added."""
    command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", *paths]
    names = subprocess.run(command, cwd=root, check=True, capture_output=True, encoding="utf-8").stdout
    return sorted(name for name in set(names.split("\0")) if name and (root / name).exists())


def python_files(root: Path, exempt: list[str]) -> list[str]:
    return [name for name in tracked(root, PATHS) if not name.startswith(tuple(exempt))]


def rules(path: str) -> set[str]:
    return {"lines"} if path.startswith("tests/") else {"any", "dynamic", "inline", "lines"}


def long(source: str) -> int:
    """How many lines a file has, or 0 up to the limit."""
    lines = source.count("\n") + (not source.endswith("\n"))
    return lines if lines > MAX_LINES else 0


def count(source: str) -> dict[str, int]:
    """How often a file breaks each rule. ``lines`` is 0 up to the limit."""
    words = _words(ast.parse(source))
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    comments = [token.string for token in tokens if token.type == tokenize.COMMENT]
    return {
        "any": words.count("Any"),
        "dynamic": sum(word in DYNAMIC for word in words),
        "inline": sum(len(INLINE.findall(comment)) for comment in comments),
        "lines": long(source),
    }


def _words(tree: ast.Module) -> list[str]:
    """The names a file uses, those in quoted types too; Any under its own name."""
    imported = [name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for name in node.names]
    any_names = {"Any"} | {name.asname for name in imported if name.name == "Any" and name.asname}
    words = [name.name for name in imported]
    # torch's model.eval(): the builtin needs an argument.
    models = {node.func for node in ast.walk(tree) if isinstance(node, ast.Call) and not node.args}
    for node in [*ast.walk(tree), *(part for quoted in _quoted_types(tree) for part in ast.walk(quoted))]:
        if isinstance(node, ast.Name):
            words.append("Any" if node.id in any_names else node.id)
        elif isinstance(node, ast.Attribute) and not (node.attr == "eval" and node in models):
            words.append(node.attr)
        elif isinstance(node, ast.ClassDef):  # a module's own __getattr__ is allowed
            words += [
                item.name for item in node.body if isinstance(item, ast.FunctionDef) and item.name in METHODS
            ]
    return words


def _quoted_types(tree: ast.Module) -> Iterator[ast.AST]:
    for node in ast.walk(tree):
        types = [part for field, part in ast.iter_fields(node) if field in {"annotation", "returns"}]
        if isinstance(node, ast.Call) and node.args and _name(node.func) == "cast":
            types.append(node.args[0])
        elif isinstance(node, ast.AnnAssign) and _name(node.annotation) == "TypeAlias":
            types.append(node.value)
        elif isinstance(node, ast.Assign):  # a type alias without the word
            types += [part for part in ast.walk(node.value) if isinstance(part, ast.Subscript)]
        for string in {text for part in types if isinstance(part, ast.AST) for text in _strings(part)}:
            with suppress(SyntaxError):
                yield ast.parse(string, mode="eval")


def _strings(node: ast.AST) -> Iterator[str]:
    """The quoted parts of a type; the values of a Literal are not types."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif not (isinstance(node, ast.Subscript) and _name(node.value) == "Literal"):
        for child in ast.iter_child_nodes(node):
            yield from _strings(child)


def _name(node: ast.AST) -> str:
    """``cast`` for both ``cast`` and ``typing.cast``."""
    return ast.unparse(node).rpartition(".")[2]
