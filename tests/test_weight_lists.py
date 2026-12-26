"""Which list each weight that Ultralytics publishes is offered in: golden/yolo_weights.txt says it, name by name."""

from __future__ import annotations

from pathlib import Path

import pytest

from visiofirm.inference import weights

GOLDEN = Path(__file__).parent / "golden" / "yolo_weights.txt"
TASKS = ("detect", "segment", "obb", "classify", "pose", "semantic", "open_vocabulary")
# Every name of Ultralytics 8.4.253, and the tasks it is offered for; "-" for none.
OFFERED = dict(line.split(maxsplit=1) for line in GOLDEN.read_text(encoding="utf-8").splitlines())


@pytest.fixture(autouse=True)
def published(monkeypatch):
    monkeypatch.setattr(weights, "known_models", lambda: set(OFFERED))


def test_every_published_weight_is_offered_for_its_own_task() -> None:
    lists = {task: weights.catalogue(task) for task in TASKS}
    offered = {name: " ".join(task for task in TASKS if name in lists[task]) or "-" for name in OFFERED}
    assert offered == OFFERED


def test_a_head_that_is_not_known_yet_is_offered_nowhere(monkeypatch) -> None:
    monkeypatch.setattr(weights, "known_models", lambda: {"yolo27n.pt", "yolo27n-something.pt"})
    assert {name for task in TASKS for name in weights.catalogue(task)} == {"yolo27n.pt"}


@pytest.mark.parametrize("task", TASKS[:-1])
def test_a_plain_weight_of_the_newest_family_comes_first(task: str) -> None:
    assert weights.catalogue(task)[0].startswith("yolo26n")
