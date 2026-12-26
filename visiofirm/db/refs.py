"""The tags and branches of a project, and what was saved on a branch since its last commit."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Connection, delete, insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.core.versions import Ref, RefKind
from visiofirm.db.engine import connection, insert_ignore, lock_rows, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import branch_entry, dataset_ref, image


def _ref(row: RowMapping) -> Ref:
    return Ref(
        name=row["name"],
        kind=row["kind"],
        commit_sha=row["commit_sha"],
        protected=row["protected"],
        created_by=row["created_by"],
        created_at=row["created_at"].isoformat(),
    )


class Refs:
    """The rows there are: ``main`` has none before its first commit."""

    def __init__(self, scope: ProjectScope) -> None:
        self._project_id = scope.project_id
        self._ours = dataset_ref.c.project_id == scope.project_id
        self._branches = dataset_ref.c.kind == "branch"

    def all(self, kind: str | None = None) -> list[Ref]:
        statement = select(dataset_ref).where(self._ours)
        if kind:
            statement = statement.where(dataset_ref.c.kind == kind)
        with connection() as conn:
            rows = conn.execute(statement.order_by(dataset_ref.c.kind, dataset_ref.c.name)).mappings()
            return [_ref(row) for row in rows]

    def add(
        self, name: str, kind: RefKind, sha: str | None, *, user_id: int | None, protected: bool = False
    ) -> bool:
        """Name a commit, unless the name is taken already, also by someone at the same moment."""
        with transaction() as conn:
            added = (
                insert_ignore(conn, dataset_ref)
                .values(
                    project_id=self._project_id,
                    name=name,
                    kind=kind,
                    commit_sha=sha,
                    protected=protected,
                    created_by=user_id,
                )
                .returning(dataset_ref.c.id)
            )
            return conn.execute(added).first() is not None

    def advance(self, conn: Connection, branch: str, sha: str) -> None:
        named = (self._ours, self._branches, dataset_ref.c.name == branch)
        conn.execute(update(dataset_ref).where(*named).values(commit_sha=sha))

    def protect(self, name: str, kind: RefKind, protected: bool) -> None:
        named = (self._ours, dataset_ref.c.kind == kind, dataset_ref.c.name == name)
        with transaction() as conn:
            conn.execute(update(dataset_ref).where(*named).values(protected=protected))

    def delete(self, name: str, kind: RefKind) -> None:
        """A branch goes with what was saved on it."""
        with transaction() as conn:
            conn.execute(
                delete(dataset_ref).where(self._ours, dataset_ref.c.kind == kind, dataset_ref.c.name == name)
            )
            if kind == "branch":
                self.forget_saved(conn, name)

    def lock(self, conn: Connection, kind: RefKind, names: Collection[str]) -> None:
        """Others who change these refs, or write to, commit or merge these branches, wait until the end."""
        named = select(dataset_ref.c.id).where(
            self._ours, dataset_ref.c.kind == kind, dataset_ref.c.name.in_(names)
        )
        lock_rows(conn, dataset_ref.c.id, conn.execute(named).scalars().all())

    # ------------------------------------------------- what is saved on a branch
    def saved(self, branch: str) -> dict[str, str]:
        """The hash of each image's objects that differ from the branch's last commit, by the image's path."""
        statement = (
            select(image.c.path, branch_entry.c.blob_hash)
            .join_from(branch_entry, image, image.c.id == branch_entry.c.image_id)
            .where(branch_entry.c.project_id == self._project_id, branch_entry.c.branch == branch)
        )
        with connection() as conn:
            return {path: digest for path, digest in conn.execute(statement)}

    def save(
        self, conn: Connection, branch: str, image_id: int, digest: str | None, *, user_id: int | None
    ) -> None:
        """Store what an image has on a branch; ``None`` where that is what the last commit has."""
        conn.execute(
            delete(branch_entry).where(
                branch_entry.c.project_id == self._project_id,
                branch_entry.c.branch == branch,
                branch_entry.c.image_id == image_id,
            )
        )
        if digest is not None:
            conn.execute(
                insert(branch_entry).values(
                    project_id=self._project_id,
                    branch=branch,
                    image_id=image_id,
                    blob_hash=digest,
                    updated_by=user_id,
                )
            )

    def forget_saved(self, conn: Connection, branch: str) -> None:
        """A new commit contains it, or the branch is gone."""
        conn.execute(
            delete(branch_entry).where(
                branch_entry.c.project_id == self._project_id, branch_entry.c.branch == branch
            )
        )
