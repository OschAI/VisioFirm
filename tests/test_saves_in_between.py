"""Two writes at once to a project's columns, its runs' counts or a token's projects: neither loses the other.

The second starts when the first has read and not yet written. It has to wait: what the first makes of what
it read would otherwise be stored over the second.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between
from sqlalchemy import Connection, CursorResult, event

from visiofirm.accounts import tokens
from visiofirm.accounts.user import create_user
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import Conflict, LimitExceeded, NotFound
from visiofirm.schema.document import MAX_COLUMNS
from visiofirm.schemas.labels import ColumnCreate, ColumnUpdate, SchemaUpdate
from visiofirm.services import columns, runs
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema

READ_COLUMNS = "FROM project_column"
READ_RUN = "FROM prediction_run WHERE"


def _project(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Busy{uuid.uuid4().hex[:8]}"
    return ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )


def _column(name: str) -> ColumnCreate:
    return ColumnCreate.model_validate({"name": name, "source": {"type": "meta", "meta": "batch"}})


# --------------------------------------------------------------------- columns
def test_two_changes_of_one_column_are_both_kept(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    columns.create_column(repo, _column("Batch"))
    between(
        lambda: columns.update_column(repo, "batch", ColumnUpdate(name="Lot", format="number")),
        READ_COLUMNS,
        lambda: columns.update_column(repo, "batch", ColumnUpdate(show_in_editor=True)),
    )
    [column] = list_columns(repo.project_scope)
    assert (column.name, column.format, column.show_in_editor) == ("Lot", "number", True)


def test_a_column_added_meanwhile_counts(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    for number in range(MAX_COLUMNS - 2):
        columns.create_column(repo, _column(f"Column {number}"))
    _, added = between(
        lambda: columns.create_column(repo, _column("Ninth")),
        READ_COLUMNS,
        lambda: columns.create_column(repo, _column("Tenth")),
    )
    assert added.position == MAX_COLUMNS - 1

    for key in ("ninth", "tenth"):
        columns.delete_column(repo, key)
    with pytest.raises(Conflict):
        between(
            lambda: columns.create_column(repo, _column("Other")),
            READ_COLUMNS,
            lambda: columns.create_column(repo, _column("Other")),
        )
    with pytest.raises(LimitExceeded):
        between(
            lambda: columns.create_column(repo, _column("Tenth")),
            READ_COLUMNS,
            lambda: columns.create_column(repo, _column("Eleventh")),
        )


def test_a_column_is_changed_and_then_deleted_or_not_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _project(tmp_path)
    told: list[str] = []
    monkeypatch.setattr(columns.events, "emit", lambda name, /, **_: told.append(name))
    changed: list[tuple[str, int]] = []

    def note(_conn: Connection, cursor: CursorResult[object], statement: str, *_rest: object) -> None:
        if statement.startswith(("UPDATE project_column", "DELETE FROM project_column")):
            changed.append((statement.split()[0], cursor.rowcount))

    columns.create_column(repo, _column("Batch"))
    event.listen(get_engine(), "after_cursor_execute", note)
    try:
        between(
            lambda: columns.update_column(repo, "batch", ColumnUpdate(name="Lot")),
            READ_COLUMNS,
            lambda: columns.delete_column(repo, "batch"),
        )
    finally:
        event.remove(get_engine(), "after_cursor_execute", note)
    assert changed == [("UPDATE", 1), ("DELETE", 1)]

    columns.create_column(repo, _column("Batch"))
    told.clear()
    with pytest.raises(NotFound):
        between(
            lambda: columns.delete_column(repo, "batch"),
            "DELETE FROM project_column",
            lambda: columns.update_column(repo, "batch", ColumnUpdate(name="Lot")),
        )
    assert told == ["column.deleted"]


def test_a_schema_document_and_a_change_of_one_column_are_both_kept(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    columns.create_column(repo, _column("Batch"))
    document = read_schema(repo)
    renamed = [column.model_copy(update={"name": "Lot"}) for column in document.columns]
    asked = SchemaUpdate(document=document.model_copy(update={"columns": renamed}), confirm=True)
    between(
        lambda: apply_schema(repo, asked),
        "UPDATE project_task",
        lambda: columns.update_column(repo, "batch", ColumnUpdate(show_in_editor=True)),
    )
    [column] = list_columns(repo.project_scope)
    assert (column.name, column.show_in_editor) == ("Lot", True)


# ------------------------------------------------------------------------ runs
def _predictions(label: str, count: int) -> list[Annotation]:
    boxes = [BBox(4.0 * i, 0.0, 3.0, 3.0) for i in range(count)]
    return [Annotation(kind=AnnotationKind.RECT, label=label, box=box, confidence=0.5) for box in boxes]


def test_a_run_takes_an_images_predictions_off_its_counts_once(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    repo.images.add([(str(repo.images_dir / f"i{n}.png"), 64, 48) for n in range(2)])
    first, second = (record.image_id for record in repo.images.all())
    run_id = runs.create_run(repo, kind="detect", model="m").id
    for image_id in (first, second):
        repo.predictions.put({image_id: _predictions("car", 2)}, run_id=run_id)

    between(
        lambda: repo.predictions.put({first: []}, replace=True),
        "SELECT DISTINCT annotation.run_id",
        lambda: repo.predictions.put({first: []}, replace=True),
    )

    run = get_run(repo.project_scope, run_id)
    left = [a.image_id for a in repo.predictions.matching()]
    assert (left, run.image_count, run.prediction_count, run.by_class) == (
        [second, second],
        1,
        2,
        {"car": 2},
    )


def test_a_run_counts_two_writes_to_different_images(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    repo.images.add([(str(repo.images_dir / f"i{n}.png"), 64, 48) for n in range(2)])
    first, second = (record.image_id for record in repo.images.all())
    run_id = runs.create_run(repo, kind="detect", model="m").id
    repo.predictions.put({first: _predictions("car", 3)}, run_id=run_id)

    between(
        lambda: repo.predictions.put({first: []}, replace=True),
        READ_RUN,
        lambda: repo.predictions.put({second: _predictions("bus", 1)}, run_id=run_id),
    )
    run = get_run(repo.project_scope, run_id)
    assert (run.image_count, run.prediction_count, run.by_class) == (1, 1, {"bus": 1})

    repo.predictions.put({first: _predictions("car", 2)}, run_id=run_id)
    between(
        lambda: repo.predictions.put({second: _predictions("car", 1)}, run_id=run_id),
        READ_RUN,
        lambda: repo.predictions.put({first: []}, replace=True),
    )
    run = get_run(repo.project_scope, run_id)
    assert (run.image_count, run.prediction_count, run.by_class) == (1, 2, {"bus": 1, "car": 1})


# ---------------------------------------------------------------------- tokens
def test_a_token_forgets_two_projects_deleted_at_once(tmp_path: Path) -> None:
    one, two, kept = (_project(tmp_path) for _ in range(3))
    name = f"u{uuid.uuid4().hex[:8]}"
    create_user("Ada", "L", name, f"{name}@test.local", "pw", "acme")
    account = get_account_store().by_name(name.upper())
    assert account is not None
    folders = [one.folder, two.folder, kept.folder]
    _secret, token = tokens.create(account.id, "limited", projects=folders)
    _secret, everywhere = tokens.create(account.id, "every project")

    between(one.delete, "FROM access_token", two.delete, nth=2)  # it reads them again once locked

    left = tokens.get(token.id).projects
    assert left is not None and list(left) == [kept.folder]
    assert tokens.get(everywhere.id).projects is None
