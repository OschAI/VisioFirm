"""Literal paths must be declared before the catch-alls that would shadow them.

FastAPI matches in declaration order, so ``/projects/{name}`` registered first
swallows ``/projects/suggest-name`` and that endpoint becomes unreachable --
visible only as a puzzling 404. This already happened once, when
``/annotation/{project_name}`` hid ``check_tracking_status``.
"""

from __future__ import annotations

import pytest

import visiofirm

# (literal path, the catch-all that would swallow it)
SHADOWING_PAIRS = [
    ("/api/v1/projects/suggest-name", "/api/v1/projects/{name}"),
    ("/projects/{name}/settings", "/projects/{filename}"),
]


@pytest.fixture(scope="module")
def declared_paths() -> list[str]:
    """OpenAPI preserves registration order, which is also match order."""
    return list(visiofirm.create_app().openapi()["paths"])


@pytest.mark.parametrize("literal,catch_all", SHADOWING_PAIRS)
def test_literal_precedes_catch_all(declared_paths: list[str], literal: str, catch_all: str) -> None:
    assert literal in declared_paths, f"{literal} is not registered at all"
    assert catch_all in declared_paths, f"{catch_all} is not registered at all"
    assert declared_paths.index(literal) < declared_paths.index(catch_all), (
        f"{literal} is declared after {catch_all} and is therefore unreachable"
    )


def test_no_duplicate_path_and_method(declared_paths: list[str]) -> None:
    """A second registration of the same path+method is dead code."""
    spec = visiofirm.create_app().openapi()
    seen, duplicates = set(), []
    for path, operations in spec["paths"].items():
        for method in operations:
            if (method, path) in seen:
                duplicates.append(f"{method.upper()} {path}")
            seen.add((method, path))
    assert not duplicates, f"duplicate routes: {duplicates}"
