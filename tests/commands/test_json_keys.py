"""What ``--json`` prints has the names it had: scripts read them."""

from __future__ import annotations

import argparse
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest
from fake_models import read_with
from PIL import Image

from tests.commands.conftest import Run
from tests.commands.walk import FAULT, keys, walk
from tests.formats.golden import compare
from visiofirm import Client
from visiofirm.cli.command_line import build_parser
from visiofirm.inference import depth
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.services import similarity
from visiofirm.services.preannotate import running

GOLDEN = Path(__file__).parent / "golden"
# These tell of all there is, so what is deep in them depends on the tests before and on the machine.
OF_THE_INSTALL = {"admin", "incidents", "templates"}


class _Reader:
    name = "rapidocr"

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        return [TextBox("60606", 0.95, (2.0, 2.0, 40.0, 12.0), (2.0, 2.0, 42.0, 2.0, 42.0, 14.0, 2.0, 14.0))]

    def close(self) -> None: ...


class _Embedder:
    def images(self, pictures: Sequence[object]) -> np.ndarray:
        return np.eye(4, dtype=np.float32)[: len(pictures)]


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stands in for the models, which are large."""
    read_with(monkeypatch, _Reader())
    monkeypatch.setattr(similarity, "embedder", _Embedder)
    far = depth.DepthMap(np.full((60, 80), 4.0, dtype=np.float32), depth.DEFAULT_MODEL)
    found = {"processed": 3, "predictions": 6}
    monkeypatch.setattr(running, "run_preannotation", lambda repo, request, handle: found)
    monkeypatch.setattr(depth, "estimate", lambda colours, **how: far)


def _with_json(parser: argparse.ArgumentParser) -> Iterator[str]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, command in action.choices.items():
                if any("--json" in option.option_strings for option in command._actions):
                    yield name


def test_every_answer_has_the_keys_it_had(run: Run, sdk: Client, models: None, tmp_path: Path) -> None:
    record_exception("server", RuntimeError(FAULT), culprit="a test", where=Where())
    steps = [*walk(run, sdk, tmp_path)]
    assert {*_with_json(build_parser())} == {name.split()[0] for name, _ in steps}
    lines: list[str] = []
    for name, answer in steps:
        deep = 12 if name.split()[0] not in OF_THE_INSTALL else 1 if isinstance(answer, list) else 2
        lines += [f"==== {name} --json", *(f"  {line}" for line in keys(answer, deep)), ""]
    compare("json_keys", "\n".join(lines), root=GOLDEN)
