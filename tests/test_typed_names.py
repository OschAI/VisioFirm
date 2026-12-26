"""What an editor and a type checker see of VisioFirm: every public name has its types, and they hold."""

from __future__ import annotations

import inspect
import os
import re
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

import visiofirm

# Its types come with its rework.
UNTYPED = {"VFBlindTrust"}
SCRIPT = """
from typing import assert_type

from visiofirm import AsyncClient, Box, Client, Project, VFProjects
from visiofirm.db.repository import ProjectRepository
from visiofirm.sdk import AsyncImage, AsyncProject, Image, Page

client = Client("http://localhost:8000", api_key="vfp_1")
cars = client.project("Cars")
assert_type(cars, Project)
assert_type(cars.images(where={"status": "done"}), Page[Image])
assert_type(cars.images().first(), Image | None)
assert_type(cars.images()[:3], list[Image])
assert_type(cars.webhooks.events(), list[str])
assert_type(cars.export("coco"), bytes)
cars.export("coco", to="cars.zip").stat()
assert_type(cars.preannotate(model="tiny").wait().progress, float)
assert_type(cars.analytics().model_dump_json(), str)
assert_type(cars.analytics(format="csv"), str)
own: dict[str, str] = {"attr.occluded": "true"}
cars.images(where=own)
cars.items(where={"col.pedestrians__gte": 2, "col.site": ["a", "b"]})
cars.sample(3, where={"col.pedestrians__gte": 2})
cars.image_counts({"attr.occluded": "true"})
cars.image_position("a.jpg", {"attr.occluded": "true"})
frame = cars.video_annotations(1).get(3)
assert_type(frame.predictions[0].label if frame else "", str)
with cars.batch() as batch:
    batch.annotate("a.jpg", Box("car", 1, 2, 3, 4))


async def awaited() -> None:
    async with AsyncClient("http://localhost:8000") as vf:
        project = await vf.project("Cars")
        assert_type(project, AsyncProject)
        async for image in project.images():
            assert_type(image, AsyncImage)


assert_type(VFProjects.get_project("Cars"), ProjectRepository | None)
assert_type(VFProjects.get_project("Cars", strict=True), ProjectRepository)
"""


def _functions() -> Iterator[tuple[str, object]]:
    """The public functions of ``visiofirm``, and the methods of its public classes."""
    for name in sorted({*visiofirm.__all__} - UNTYPED):
        found = getattr(visiofirm, name)
        if inspect.isfunction(found):
            yield name, found
        elif inspect.isclass(found):
            for method, member in vars(found).items():
                function = member.__func__ if isinstance(member, classmethod | staticmethod) else member
                if inspect.isfunction(function) and (not method.startswith("_") or method == "__init__"):
                    yield f"{name}.{method}", function


def test_every_public_function_says_what_it_takes_and_gives():
    missing = []
    for name, function in _functions():
        signature = inspect.signature(function)
        given = [p.name for p in list(signature.parameters.values()) if p.annotation is p.empty]
        missing += [f"{name}({argument})" for argument in given if argument not in ("self", "cls")]
        if signature.return_annotation is signature.empty:
            missing.append(f"{name} ->")
    assert not missing


# What the examples of the guide leave to the reader.
READERS = """
import logging
from pathlib import Path

from PIL.Image import Image as Picture

from visiofirm import AsyncClient, Client

KEY = password = a_members_key = etag = "..."
run_id = "r1"
log = logging.getLogger()
vf = Client(KEY)
project = cars = vf.project("Cars")
job = project.preannotate()
XYWH = tuple[float, float, float, float]
detections: dict[str, list[tuple[str, XYWH, float]]] = {}
def my_detector(picture: Picture) -> list[tuple[XYWH, float]]: return []
"""


def _examples(guide: str) -> str:
    """The guide's examples, each a function on the line it has there. The one of 1.6 is left out."""
    parts = [READERS]
    for found in re.finditer(r"^```python\n(.*?)^```", guide, re.MULTILINE | re.DOTALL):
        if "Before, in 1.6" not in guide[: found.start()].splitlines()[-2]:
            line = guide[: found.start()].count("\n") + 2
            parts.append(f"async def line_{line}() -> None:\n" + textwrap.indent(found[1], "    "))
    assert len(parts) > 40
    return "\n\n".join(parts)


def _refused(tmp_path: Path, script: str) -> list[str]:
    """What ``mypy --strict`` has against a script of someone who uses the installed package."""
    package = Path(visiofirm.__file__).parent
    (tmp_path / "script.py").write_text(script, encoding="utf-8")
    options = ["--strict", "--no-error-summary", f"--cache-dir={tmp_path / 'cache'}"]
    checked = subprocess.run(
        [sys.executable, "-m", "mypy", *options, "script.py"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(package.parent)},
        capture_output=True,
        encoding="utf-8",
    )
    assert checked.returncode in (0, 1), checked.stderr
    lines = script.splitlines()
    said = [line for line in checked.stdout.splitlines() if line.startswith("script.py:")]
    return [f"{line}\n    {lines[int(line.split(':')[1]) - 1].strip()}" for line in said]


@pytest.mark.slow
def test_a_script_checked_strictly_has_the_types_the_sdk_says(tmp_path):
    """With ``py.typed`` beside the code, as an installed copy has it: without it everything is ``Any``.
    The examples of the guide are checked with it: a documented filter was a type error."""
    package = Path(visiofirm.__file__).parent
    assert (package / "py.typed").is_file()
    assert '"py.typed"' in (package.parent / "setup.py").read_text(encoding="utf-8")
    guide = (package.parent / "docs/guides/python-sdk.md").read_text(encoding="utf-8")
    assert _refused(tmp_path, SCRIPT + _examples(guide)) == []
