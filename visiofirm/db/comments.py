"""Remarks on images: threads with their replies, and who they name."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import asdict, dataclass, field
from datetime import datetime

from sqlalchemy import Connection, Select, delete, func, insert, literal, select, update
from sqlalchemy.engine import Row, RowMapping

from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, comment_mention, image, image_comment, users
from visiofirm.errors import NotFound
from visiofirm.schemas.comments import CommentKind, IssueCategory

MOST_LISTED = 500  # of a whole project, newest first


@dataclass(frozen=True, slots=True)
class Comment:
    """A remark as it is stored, with the name of its author and the path of its image."""

    comment_id: int
    image_id: int
    path: str
    author_id: int
    author: str
    body: str
    created_at: datetime
    kind: CommentKind = "comment"
    category: IssueCategory | None = None
    parent_id: int | None = None
    x: float | None = None
    y: float | None = None
    updated_at: datetime | None = None
    resolved: bool = False
    named: list[str] = field(default_factory=list)  # the usernames it mentions, when it was read to be shown


@dataclass(frozen=True, slots=True)
class NewComment:
    """A remark to be stored, under the names of its columns."""

    image_id: int
    author_id: int
    parent_id: int | None
    body: str
    x: float | None
    y: float | None
    kind: CommentKind
    category: IssueCategory | None


def _comments() -> Select[tuple[object, ...]]:
    author = users.alias("author")
    return (
        select(
            image_comment,
            image.c.path,
            func.trim(author.c.first_name + literal(" ") + author.c.last_name).label("author"),
        )
        .join(image, image.c.id == image_comment.c.image_id)
        .join(author, author.c.id == image_comment.c.author_id)
    )


def _shown(statement: Select[tuple[object, ...]]) -> list[Comment]:
    """The comments of a query, each with whom it names."""
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
        named: dict[int, list[str]] = {}
        for comment_id, username in conn.execute(
            select(comment_mention.c.comment_id, users.c.username)
            .join(users, users.c.id == comment_mention.c.user_id)
            .where(among(comment_mention.c.comment_id, [row["id"] for row in rows]))
            .order_by(users.c.username)
        ):
            named.setdefault(comment_id, []).append(username)
    return [_comment(row, named.get(row["id"], [])) for row in rows]


def of_image(image_id: int) -> list[Comment]:
    """Every comment on an image, oldest first."""
    return _shown(_comments().where(image_comment.c.image_id == image_id).order_by(image_comment.c.id))


class Comments:
    """The remarks on a project's images."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def of_project(
        self, *, unresolved: bool = False, naming: int | None = None, kind: CommentKind | None = None
    ) -> list[Comment]:
        """The newest first; with ``naming`` those that mention this account."""
        statement = _comments().where(image.c.project_id == self._scope.project_id)
        if kind is not None:
            statement = statement.where(image_comment.c.kind == kind)
        if unresolved:
            statement = statement.where(image_comment.c.resolved_at.is_(None))
        if naming is not None:
            mentioned = select(comment_mention.c.comment_id).where(comment_mention.c.user_id == naming)
            statement = statement.where(image_comment.c.id.in_(mentioned))
        return _shown(statement.order_by(image_comment.c.id.desc()).limit(MOST_LISTED))

    def get(self, comment_id: int) -> Comment:
        """One comment, without whom it names."""
        mine = _comments().where(
            image_comment.c.id == comment_id, image.c.project_id == self._scope.project_id
        )
        with connection() as conn:
            row = conn.execute(mine).mappings().first()
        if row is None:
            raise NotFound("Comment not found", comment_id=comment_id)
        return _comment(row, [])

    def shown(self, comment_id: int) -> Comment:
        """One comment with whom it names."""
        self.get(comment_id)  # it is the project's
        return _shown(_comments().where(image_comment.c.id == comment_id))[0]

    # ----------------------------------------------------------------- write
    def add(self, conn: Connection, new: NewComment, *, naming: Collection[int]) -> int:
        """Store a comment and whom it mentions; its id. The caller holds the image."""
        key: Row[int] | None = conn.execute(insert(image_comment).values(asdict(new))).inserted_primary_key
        assert key is not None
        if naming:
            mentions = [{"comment_id": key[0], "user_id": user_id} for user_id in naming]
            conn.execute(insert(comment_mention), mentions)
        return key[0]

    def change(self, comment_id: int, *, body: str | None, resolved: bool | None, user_id: int) -> None:
        """Another text, or a thread resolved or reopened with its replies; ``None`` leaves one as it is."""
        values: dict[str, str | int | datetime | None] = {}
        if body is not None:
            values |= {"body": body, "updated_at": _now()}
        done: dict[str, int | datetime | None] = {"resolved_at": None, "resolved_by": None}
        if resolved:
            done = {"resolved_at": _now(), "resolved_by": user_id}
        if resolved is not None:
            values |= done
        if not values:
            return
        with transaction() as conn:
            conn.execute(update(image_comment).where(image_comment.c.id == comment_id).values(values))
            if resolved is not None:
                conn.execute(
                    update(image_comment).where(image_comment.c.parent_id == comment_id).values(done)
                )

    def delete(self, comment: Comment) -> None:
        """Remove a comment, a thread with its replies."""
        with self._scope.holding([comment.image_id]), transaction() as conn:
            conn.execute(delete(image_comment).where(image_comment.c.id == comment.comment_id))


def _comment(row: RowMapping, named: list[str]) -> Comment:
    return Comment(
        comment_id=row["id"],
        image_id=row["image_id"],
        path=row["path"],
        author_id=row["author_id"],
        author=row["author"],
        body=row["body"],
        created_at=row["created_at"],
        kind=row["kind"],
        category=row["category"],
        parent_id=row["parent_id"],
        x=row["x"],
        y=row["y"],
        updated_at=row["updated_at"],
        resolved=row["resolved_at"] is not None,
        named=named,
    )
