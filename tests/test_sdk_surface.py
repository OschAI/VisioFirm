"""What scripts are written against: every public class of the SDK, blocking and awaited, with its
methods, their arguments and defaults, and their descriptions, as ``tests/golden/sdk_*.txt`` has them.

After a change that is meant to differ, run ``VF_UPDATE_GOLDEN=1 pytest tests/test_sdk_surface.py`` and
read the diff: a line that goes or changes breaks somebody's script.
"""

from __future__ import annotations

import inspect
import os
import re
import typing
from collections.abc import Iterator
from pathlib import Path

import pytest
import typing_extensions

import visiofirm.client
import visiofirm.sdk
import visiofirm.sdk.schema
from visiofirm.sdk import AsyncClient, AsyncProject, Client, Project
from visiofirm.version import __version__

GOLDEN = Path(__file__).parent / "golden"
SPECIAL = {
    *("__init__", "__call__", "__repr__", "__eq__", "__bool__", "__contains__", "__getitem__", "__len__"),
    *("__iter__", "__enter__", "__exit__", "__aiter__", "__aenter__", "__aexit__"),
}


def _classes(client: Client | AsyncClient, project: Project | AsyncProject) -> dict[str, type]:
    """The classes ``visiofirm.sdk`` exports, and those a client and a project hand out."""
    awaited = isinstance(client, AsyncClient)
    found = {
        name: cls
        for name in visiofirm.sdk.__all__
        if inspect.isclass(cls := getattr(visiofirm.sdk, name)) and name.startswith("Async") == awaited
    }
    parts = (client.me, client.me.shortcuts, client.admin, client.assistant)
    of_project = (project.tasks, project.fields, project.columns, project.webhooks)
    return found | {type(part).__name__: type(part) for part in (*parts, *of_project)}


def _signature(function: object) -> str:
    """As written, whichever way the module imports the types it names."""
    said = re.sub(r"<visiofirm\S+ object at 0x\w+>", "UNSET", str(inspect.signature(function)))
    return re.sub(r"\b(?:_http|schemas)\.", "", said).replace(__version__, "VERSION")


def _described(name: str, member: object) -> Iterator[str]:
    """One member: how it is called, and what its documentation says."""
    if isinstance(member, property):
        kind, function = "property ", member.fget
    elif isinstance(member, classmethod | staticmethod):
        kind, function = f"{type(member).__name__} ", member.__func__
    elif inspect.isfunction(member):
        kind, function = "", member
    else:
        value = sorted(member) if isinstance(member, frozenset) else member
        yield f"  {name} = {value!r}"
        return
    if inspect.iscoroutinefunction(function):
        kind += "async "
    for variant in typing.get_overloads(function):
        yield f"  overload {kind}{name}{_signature(variant)}"
    yield f"  {kind}{name}{_signature(function)}"
    yield from (f"      {line}".rstrip() for line in inspect.cleandoc(member.__doc__ or "").splitlines())


def _members(cls: type) -> dict[str, object]:
    """What the SDK defines on a class, wherever in its bases; a schema's fields are the API's."""
    return {
        name: member
        for base in reversed(cls.__mro__)
        if base.__module__.startswith("visiofirm.sdk")
        for name, member in [*vars(base).items()]
        if name in SPECIAL
        or not (name.startswith(("_", "model_")) or name in getattr(base, "__annotations__", {}))
    }


def _surface(classes: dict[str, type]) -> str:
    lines: list[str] = []
    for name, cls in sorted(classes.items()):
        lines.append(f"class {name}")
        if cls.__module__.startswith("visiofirm.sdk"):
            lines += [f"    {line}".rstrip() for line in inspect.cleandoc(cls.__doc__ or "").splitlines()]
        if typing_extensions.is_typeddict(cls):
            lines += [f"  {key}: {kind.__forward_arg__}" for key, kind in cls.__annotations__.items()]
        for member, value in sorted(_members(cls).items()):
            lines += _described(member, value)
        lines.append("")
    return "\n".join(lines)


def _exports() -> str:
    modules = (visiofirm.client, visiofirm.sdk, visiofirm.sdk.schema)
    return "".join(f"from {m.__name__} import {name}\n" for m in modules for name in sorted(m.__all__))


@pytest.mark.parametrize("kind", ["blocking", "async", "names"])
def test_the_sdk_is_the_one_scripts_are_written_against(kind):
    if kind == "names":
        found = _exports()
    elif kind == "blocking":
        with Client("http://vf.test") as client:
            found = _surface(_classes(client, Project(client, "Cars")))
    else:
        awaited = AsyncClient("http://vf.test")
        found = _surface(_classes(awaited, AsyncProject(awaited, "Cars")))
    golden = GOLDEN / f"sdk_{kind}.txt"
    if os.environ.get("VF_UPDATE_GOLDEN"):
        golden.write_text(found, encoding="utf-8")
    assert found == golden.read_text(encoding="utf-8")
