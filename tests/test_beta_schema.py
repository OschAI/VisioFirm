"""The stored versions of a label schema that the 2.0.0 beta made are the same after the upgrade.

``tests/beta/install.zip`` was made by running the beta (see ``tests/beta/generate.py``).
"""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from v161.unpacked import HEAD_OF_THE_BETA, ask, database_of, unpack

BETA = Path(__file__).resolve().parent / "beta"
with zipfile.ZipFile(BETA / "install.zip") as _install:
    EXPECTED = json.loads(_install.read("expected.json"))


@pytest.fixture(scope="module")
def answers(tmp_path_factory: pytest.TempPathFactory) -> dict:
    cache = unpack(BETA / "install.zip", tmp_path_factory.mktemp("beta"))
    with database_of(cache, HEAD_OF_THE_BETA) as url:
        return ask(BETA / "observe_beta.py", cache, url, EXPECTED["key"])


@pytest.mark.parametrize("part", ["schema", "versions", "documents", "tasks", "export"])
def test_it_is_as_the_beta_answered(answers: dict, part: str) -> None:
    expected = EXPECTED[part]
    if part == "export":
        for document in expected.values():
            document["licenses"] = []  # it named one, CC BY 4.0, that nobody had chosen
    assert _with_moments(answers[part]) == _with_moments(expected)


def _with_moments(answer: object) -> object:
    """Its times as times: recorded on SQLite they have no zone, and mean UTC."""
    if isinstance(answer, list):
        return [_with_moments(one) for one in answer]
    if isinstance(answer, dict):
        return {key: _moment(value) if key == "created_at" else value for key, value in answer.items()}
    return answer


def _moment(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=UTC)
