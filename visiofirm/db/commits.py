"""The commits of a project. A manifest grows with the project, and only a checkout reads it."""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import Connection, false, func, insert, select
from sqlalchemy.engine import RowMapping

from visiofirm.core.versions import Commit, Manifest
from visiofirm.db.engine import connection
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import dataset_commit
from visiofirm.errors import NotFound, ValidationFailed

_DESCRIBED = [column for column in dataset_commit.c if column.name != "manifest"]


def _commit(row: RowMapping) -> Commit:
    return Commit(
        sha=row["sha"],
        parent=row["parent_sha"],
        merge_parent=row["merge_parent_sha"],
        branch=row["branch"],
        message=row["message"],
        author_id=row["author_id"],
        origin=row["origin"],
        created_at=row["created_at"].isoformat(),
        stats=json.loads(row["stats"] or "{}"),
    )


class Commits:
    def __init__(self, scope: ProjectScope) -> None:
        self._project_id = scope.project_id
        self._ours = dataset_commit.c.project_id == scope.project_id

    def get(self, sha: str) -> Commit:
        """The commit whose name starts so; refused if there are several."""
        starts = dataset_commit.c.sha.startswith(sha, autoescape=True)
        named = select(*_DESCRIBED).where(self._ours, starts if sha else false())
        with connection() as conn:
            rows = conn.execute(named).mappings().all()
        if not rows:
            raise NotFound("Commit not found", sha=sha)
        if len(rows) > 1:
            raise ValidationFailed("Ambiguous commit prefix", sha=sha)
        return _commit(rows[0])

    def by_sha(self) -> dict[str, Commit]:
        with connection() as conn:
            rows = conn.execute(select(*_DESCRIBED).where(self._ours)).mappings()
            return {row["sha"]: _commit(row) for row in rows}

    def count(self) -> int:
        with connection() as conn:
            return conn.execute(
                select(func.count()).select_from(dataset_commit).where(self._ours)
            ).scalar_one()

    def manifest(self, sha: str) -> tuple[Manifest, int | None]:
        """What a commit stored, and the task of its objects that name none."""
        stored = select(dataset_commit.c.manifest, dataset_commit.c.home_task_id)
        with connection() as conn:
            row = conn.execute(stored.where(self._ours, dataset_commit.c.sha == sha)).one_or_none()
        if row is None:
            raise NotFound("Commit not found", sha=sha)
        return Manifest.unpack(row.manifest), row.home_task_id

    def add(self, conn: Connection, made: Commit, packed: bytes) -> None:
        conn.execute(
            insert(dataset_commit).values(
                project_id=self._project_id,
                sha=made.sha,
                parent_sha=made.parent,
                merge_parent_sha=made.merge_parent,
                branch=made.branch,
                message=made.message,
                author_id=made.author_id,
                origin=made.origin,
                manifest=packed,
                stats=json.dumps(dict(made.stats)),
                created_at=datetime.fromisoformat(made.created_at),
            )
        )
