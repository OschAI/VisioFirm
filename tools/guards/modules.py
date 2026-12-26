"""Compare what mypy finds with the modules excused in pyproject.toml and their counts in tools/guards.toml."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path

from tools.guards.lists import ROOT, compare, lists

OVERRIDES = {"module", "ignore_errors", "ignore_missing_imports"}
# The errors counted per module are those of our own types alone, every library being Any:
# they are the same with any Python, any version of a library, and with or without ultralytics.
OWN_TYPES = [
    "--no-site-packages",
    "--ignore-missing-imports",
    "--allow-any-unimported",
    "--allow-subclassing-any",
    "--allow-untyped-decorators",
    "--no-warn-return-any",
    "--no-warn-unused-ignores",
    f"--cache-dir={os.devnull}",
]
Errors = dict[str, list[str]]


def mypy_overrides() -> list[dict[str, object]]:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    overrides: list[dict[str, object]] = tomllib.loads(text)["tool"]["mypy"]["overrides"]
    return overrides


def override_problems(overrides: Iterable[Mapping[str, object]]) -> list[str]:
    """A module is strict or on the list: an override may not switch off a part of mypy."""
    return [
        f"pyproject.toml: a mypy override may not set {key}, for {part['module']}"
        for part in overrides
        for key in sorted(part.keys() - OVERRIDES)
    ]


def listed_modules(overrides: Iterable[Mapping[str, object]], exempt: list[str]) -> set[str]:
    """The excused modules less the exempt files, the only ones a wildcard may excuse."""
    excused = [part["module"] for part in overrides if part.get("ignore_errors")]
    names = {name for part in excused for name in (part if isinstance(part, list) else [str(part)])}
    return names - {path.removesuffix(".py").strip("/").replace("/", ".") + ".*" for path in exempt}


def new_errors(found: Errors, own: Errors, listed: set[str], counts: Mapping[str, int]) -> list[str]:
    """The errors of a module not listed, then what changed in the listed ones.

    ``found`` is what mypy says with the libraries' types, ``own`` without them, both per file.
    """
    modules = {file.removesuffix(".py").removesuffix("/__init__").replace("/", "."): file for file in found}
    problems = [line for module, file in modules.items() if module not in listed for line in found[file]]
    problems += [
        f"{name}: passes mypy, remove it from pyproject.toml" for name in sorted(listed - set(modules))
    ]
    now = {file: own.get(file, []) for module, file in modules.items() if module in listed}
    grown = [line for file, lines in now.items() if len(lines) > counts.get(file, 0) for line in lines]
    totals = {file: {"mypy": len(lines)} for file, lines in now.items()}
    limits = {file: {"mypy": count} for file, count in counts.items()}
    return problems + grown + compare(totals, limits, "tools/guards.toml")


def mypy_problems() -> list[str]:
    today = lists()
    counts = {file: rules["mypy"] for file, rules in today["files"].items() if "mypy" in rules}
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder, "pyproject.toml")
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        config.write_text(text.replace("ignore_errors = true", "ignore_errors = false"), encoding="utf-8")
        found, own = (_errors(config, today["exempt"], options) for options in ([], OWN_TYPES))
    return new_errors(found, own, listed_modules(mypy_overrides(), today["exempt"]), counts)


def _errors(config: Path, exempt: list[str], options: list[str]) -> Errors:
    """What mypy finds with nothing excused, per file."""
    command = [
        sys.executable,
        "-m",
        "mypy",
        f"--config-file={config}",
        "--output=json",
        *options,
        "visiofirm",
    ]
    run = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8")
    if run.returncode > 1:
        sys.exit(f"mypy itself failed:\n{run.stdout}{run.stderr}")
    errors: Errors = {}
    for error in map(json.loads, run.stdout.splitlines()):
        file = Path(error["file"]).as_posix()
        if not file.startswith(tuple(exempt)):
            line = f"{file}:{error['line']}: {error['message']}  [{error['code']}]"
            errors.setdefault(file, []).append(line)
    return errors
