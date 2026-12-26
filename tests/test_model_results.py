"""The models, the interpolation and the 3D fitting answer what they answered when ``golden/model_results.json`` was written.

After a change that is meant to differ: ``VF_UPDATE_GOLDEN=1 pytest tests/test_model_results.py``, and read the diff.
Trackers are held to where the object is instead, in ``test_tracker_results.py``: their last pixels differ by machine.
A case whose weights are not on the machine is skipped; its numbers stay in the file.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("cv2")

from model_results import CASES

GOLDEN = Path(__file__).parent / "golden" / "model_results.json"
# What the last digits of a processor may change: pixels, a score, metres; and a share of the large ones.
LEAST = {"score": 0.005, "bounds": 0.5, "points": 0.5, "area": 10.0, "grid": 0.02, "camera": 0.5}
SHARE = {"area": 0.01, "grid": 0.005, "camera": 0.005}


def differences(
    now: object, then: object, where: str, least: float = 0.02, share: float = 0.0
) -> Iterator[str]:
    """Each place where the two are further apart than a library may take them."""
    if isinstance(then, dict) and isinstance(now, dict) and now.keys() == then.keys():
        for key in then:
            yield from differences(
                now[key], then[key], f"{where}/{key}", LEAST.get(key, least), SHARE.get(key, share)
            )
    elif isinstance(then, list) and isinstance(now, list) and len(now) == len(then):
        for index, (a, b) in enumerate(zip(now, then, strict=True)):
            yield from differences(a, b, f"{where}/{index}", least, share)
    elif isinstance(then, int | float) and isinstance(now, int | float):
        if abs(now - then) > max(least, share * abs(then)):
            yield f"{where}: {now}, was {then}"
    elif now != then:
        yield f"{where}: {now}, was {then}"


@pytest.mark.parametrize(
    ("now", "then"),
    [
        ({"bounds": [2.9, 0, 640, 480]}, {"bounds": [0, 0, 640, 480]}),
        ({"bounds": [0, 0, 640.9, 480]}, {"bounds": [0, 0, 640, 480]}),
        ({"score": 0.949}, {"score": 0.9}),
        ({"grid": [[10.29]]}, {"grid": [[10.0]]}),
        ({"label": "car"}, {"label": "bus"}),
        ([1, 2], [1]),
    ],
)
def test_a_small_step_away_is_noticed(now: object, then: object) -> None:
    assert list(differences(now, then, "case"))
    assert not list(differences(then, then, "case"))


@pytest.mark.slow
@pytest.mark.parametrize("name", CASES)
def test_the_answer_is_the_same(name: str, cache_dir: Path) -> None:
    here, case = CASES[name]
    if not here:
        pytest.skip("its model is not on this machine")
    now = json.loads(json.dumps(case(cache_dir)))
    golden = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
    if os.environ.get("VF_UPDATE_GOLDEN"):
        kept = golden | {name: now}
        lines = (f"{json.dumps(key)}: {json.dumps(kept[key])}" for key in sorted(kept))
        GOLDEN.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
        return
    assert not list(differences(now, golden[name], name))
