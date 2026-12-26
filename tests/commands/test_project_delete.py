"""``visiofirm projects delete`` removes the project of that name, and nothing else on the disk."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from sqlalchemy import update

from tests.commands.conftest import Run, pictures
from visiofirm import Client
from visiofirm.cli import console
from visiofirm.config import get_settings
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.tables import project
from visiofirm.services.project_removal import Removal


@pytest.fixture
def cars(sdk: Client, tmp_path: Path) -> str:
    name = f"Cars{time.time_ns()}"
    photos = pictures(tmp_path / "photos")
    sdk.create_project(name, setup_type="Bounding Box", classes=["cat"], files=[photos])
    return name


@pytest.fixture
def gone(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """What would have been removed: nothing is, whatever the command makes of a name."""
    removed: list[object] = []
    monkeypatch.setattr(Removal, "carry_out", lambda one: removed.extend((one.repo.folder, one.place)))
    return removed


@pytest.mark.parametrize(
    "given",
    ["/photos/{}", "./{}", "{}/", "../projects/{}", "../{}", " {}", "{} ", "{}/.", "x{}", ".", "..", "/", ""],
)
def test_only_the_exact_name_is_taken(run: Run, cars: str, gone: list[object], given: str) -> None:
    ended = run("projects", "delete", given.format(cars), "--yes")
    assert ended.code == 2 and len(ended.err.splitlines()) == 1 and ended.out == ""
    assert gone == []


def test_the_name_removes_the_project_and_its_own_folder(run: Run, cars: str, gone: list[object]) -> None:
    assert run("projects", "delete", cars, "--yes").code == 0
    assert gone == [cars, get_settings().projects_dir.resolve() / cars]


@pytest.mark.parametrize(("answer", "goes"), [("n\n", False), ("\n", False), ("y\n", True)])
def test_the_person_is_asked_with_what_goes(
    run: Run, cars: str, gone: list[object], monkeypatch: pytest.MonkeyPatch, answer: str, goes: bool
) -> None:
    monkeypatch.setattr(console, "interactive", lambda: True)
    ended = run("projects", "delete", cars, stdin=answer)
    asked = ended.out + ended.err
    assert ended.code == 0 and bool(gone) is goes
    assert (
        f"'{cars}'" in asked
        and str(get_settings().projects_dir.resolve() / cars) in asked
        and "3 image(s)" in asked
    )


def test_without_somebody_to_ask_it_needs_yes(run: Run, cars: str, gone: list[object]) -> None:
    ended = run("projects", "delete", cars)
    assert ended.code == 2 and "--yes" in ended.err and gone == []


def test_a_path_shows_no_project(run: Run, cars: str) -> None:
    assert run("projects", "show", f"/photos/{cars}").code == 1
    assert run("projects", "show", cars).code == 0


@pytest.mark.parametrize("command", ["columns --remove", "tasks --remove", "tasks --name X --update"])
@pytest.mark.parametrize("key", [".", "..", ""])
def test_a_key_of_dots_does_not_mean_the_project(
    run: Run, sdk: Client, cars: str, command: str, key: str
) -> None:
    """In an address ``/projects/Cars/columns/..`` is ``/projects/Cars``, which a DELETE removes whole."""
    ended = run(*command.split(), key, "--project", cars)
    assert cars in [found.name for found in sdk.projects()]
    assert ended.code == 2 and len(ended.err.splitlines()) == 1


# ------------------------------------------------------------ by the name it is shown with
def _shown_as(folder: str, name: str) -> None:
    with transaction() as conn:
        conn.execute(update(project).where(project.c.folder == folder).values(name=name))


def test_the_name_shown_is_taken_where_the_folder_has_another(
    run: Run, cars: str, gone: list[object]
) -> None:
    _shown_as(cars, f"All {cars}")
    shown = run("projects", "show", f"All {cars}")
    assert shown.code == 0 and cars in shown.out
    record = get_organisation_store().project_record
    for action, archived in (("archive", True), ("unarchive", False)):
        assert run("projects", action, f"All {cars}").code == 0
        assert record(cars).archived is archived
    asked = run("projects", "delete", f"All {cars}")
    assert asked.code == 2 and f"'All {cars}' ({cars})" in asked.err and gone == []
    assert run("projects", "delete", f"All {cars}", "--yes").code == 0
    assert gone == [cars, get_settings().projects_dir.resolve() / cars]


def test_a_name_of_two_projects_is_refused_with_both(
    run: Run, sdk: Client, cars: str, gone: list[object]
) -> None:
    other = f"{cars}b"
    sdk.create_project(other, setup_type="Bounding Box", classes=["cat"])
    for folder in (cars, other):
        _shown_as(folder, f"Both {cars}")
    for given in (["show"], ["archive"], ["unarchive"], ["delete", "--yes"]):
        ended = run("projects", *given, f"Both {cars}")
        assert ended.code == 2 and cars in ended.err and other in ended.err, ended
    assert gone == []
    # The folder still tells them apart, also from another project shown with that name.
    _shown_as(other, cars)
    assert run("projects", "delete", cars, "--yes").code == 0 and gone[0] == cars
