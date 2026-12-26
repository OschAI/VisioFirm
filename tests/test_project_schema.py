"""A project's schema document in the database: read from its tables, recorded in the caller's transaction."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import event, insert, select, update

from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.project_schema import build_document, record_change, stored_document_fields
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import project, project_schema
from visiofirm.domain import SetupType


@pytest.fixture
def scope(tmp_path: Path) -> ProjectScope:
    """A project with the class car, whose newest stored version is 2."""
    folder = tmp_path / f"Schema{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    return repo.project_scope


def _versions(scope: ProjectScope) -> list[int]:
    with connection() as conn:
        rows = conn.execute(
            select(project_schema.c.version)
            .where(project_schema.c.project_id == scope.project_id)
            .order_by(project_schema.c.version)
        )
        return list(rows.scalars())


def test_a_change_is_recorded_as_the_next_version_of_the_live_document(scope: ProjectScope) -> None:
    before = _versions(scope)
    with transaction() as conn:
        live = build_document(conn, scope)
        recorded = record_change(conn, scope, note="again")
    assert [cls.name for cls in live.tasks[0].classes] == ["car"]
    assert recorded == live.model_copy(update={"version": live.version + 1})
    assert _versions(scope) == [*before, recorded.version]


def test_a_change_that_fails_after_it_was_recorded_leaves_no_version(scope: ProjectScope) -> None:
    before = _versions(scope)
    with pytest.raises(RuntimeError), transaction() as conn:
        record_change(conn, scope)
        raise RuntimeError
    assert _versions(scope) == before
    with connection() as conn:
        assert build_document(conn, scope).version == before[-1]


def test_a_project_of_the_same_transaction_is_read_on_its_connection(tmp_path: Path) -> None:
    folder, org_id = f"Schema{uuid.uuid4().hex[:8]}", ensure_organisation()
    opened: list[object] = []
    heard = opened.append
    event.listen(get_engine(), "engine_connect", heard)
    try:
        with transaction() as conn:
            made = insert(project).values(
                folder=folder, name=folder, org_id=org_id, setup_type=str(SetupType.VIDEO_DETECTION)
            )
            fresh = ProjectScope(conn.execute(made).inserted_primary_key[0], tmp_path / folder)
            recorded = record_change(conn, fresh)
    finally:
        event.remove(get_engine(), "engine_connect", heard)
    assert len(opened) == 1
    assert (recorded.version, recorded.media) == (2, "video")
    assert _versions(fresh) == [2]


@pytest.mark.parametrize(
    ("stored", "fields", "weights"),
    [
        ("not json", [], {}),
        ("[]", [], {}),
        ('{"fields": [{"key": "9 no"}], "field_weights": {"a": 2, "b": true, "c": "x"}}', [], {"a": 2.0}),
        ('{"fields": [{"key": "day", "type": "bool"}], "field_weights": [1]}', ["day"], {}),
    ],
)
def test_what_cannot_be_read_of_a_snapshot_is_left_out(
    scope: ProjectScope, stored: str, fields: list[str], weights: dict[str, float]
) -> None:
    with get_engine().connect() as conn:  # not stored: other tests read every project's
        conn.execute(
            update(project_schema)
            .where(project_schema.c.project_id == scope.project_id)
            .values(document=stored)
        )
        found, found_weights = stored_document_fields(conn, scope.project_id)
        assert build_document(conn, scope).tasks[0].agreement_weight == 1.0
    assert ([defn.key for defn in found], found_weights) == (fields, weights)
