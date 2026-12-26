"""The blocking SDK is the asynchronous one without ``await``: ``tools/sync_sdk.py`` writes it, and nobody else."""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
from types import ModuleType

import pytest

from tools import sync_sdk
from visiofirm.sdk import _async, pages


def test_the_blocking_client_is_the_one_its_source_makes():
    """``sdk/_sync`` is written from ``sdk/_async`` by tools/sync_sdk.py."""

    def shape(source: str) -> tuple[list[str], str]:
        body = ast.parse(source).body
        imports = [n for n in body if isinstance(n, ast.Import | ast.ImportFrom)]
        names = sorted(f"{getattr(n, 'module', '')}.{a.name}" for n in imports for a in n.names)
        rest = ast.Module([n for n in body if n not in imports], [])
        return names, ast.dump(rest)

    made = sync_sdk.twins()
    assert set(sync_sdk.TARGET.rglob("*.py")) == made.keys(), "run python tools/sync_sdk.py"
    for target, text in made.items():
        assert shape(target.read_text(encoding="utf-8")) == shape(text), (
            f"{target} is out of date: change its twin in sdk/_async, then run python tools/sync_sdk.py"
        )


def _surface(cls: type) -> dict[str, str]:
    """A class's public methods and properties, each with its signature as both clients spell it."""
    found = {}
    for name, member in inspect.getmembers(cls):
        if name.startswith("_") or not (callable(member) or isinstance(member, property)):
            continue
        signature = "" if isinstance(member, property) else str(inspect.signature(member))
        found[name.removeprefix("a") if name == "aclose" else name] = signature.replace("Async", "")
    return found


def _twin_modules() -> list[tuple[ModuleType, ModuleType]]:
    """Each module of the async source beside the blocking one, and the pages, which are written by hand."""
    names = [m.name for m in pkgutil.walk_packages(_async.__path__, f"{_async.__name__}.")]
    modules = [
        (importlib.import_module(n), importlib.import_module(n.replace("_async", "_sync"))) for n in names
    ]
    return [*modules, (pages, pages)]


@pytest.mark.parametrize(
    ("awaited", "blocking"),
    [
        pytest.param(cls, getattr(blocking, name.removeprefix("Async")), id=name.removeprefix("Async"))
        for module, blocking in _twin_modules()
        for name, cls in vars(module).items()
        if inspect.isclass(cls) and cls.__module__ == module.__name__ and name.startswith("Async")
    ],
)
def test_the_blocking_and_async_clients_have_the_same_methods_and_arguments(awaited, blocking):
    ours, theirs = _surface(awaited), _surface(blocking)
    # A blocking page has a length; an awaited one is asked to count.
    ours.pop("count", None) if blocking is pages.Page else None
    assert ours == theirs
