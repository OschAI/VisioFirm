"""Comments on images: threads, pinned to a point or not, with @mentions.

Anyone who can open a project may comment on its images -- a viewer who
spots a mistake should be able to say so. A comment is edited or deleted by
its author (an owner of the organisation may delete any); a thread is
resolved, or reopened, by its author or anyone who may change the project.
Resolving a thread resolves its replies with it: only threads are resolved.

An issue is a thread that says something is wrong, under a category: a
reviewer's rejection opens one, and the image browser counts the open ones.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import RowMapping, Select, delete, insert, literal, select, update

from visiofirm import events
from visiofirm.db.accounts import Role, get_account_store
from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, as_utc, comment_mention, image, image_comment, users
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.models.user import initials_of
from visiofirm.schemas import CommentCreate, CommentKind, CommentOut, CommentPatch

MENTION = re.compile(r"(?<![\w.])@([A-Za-z0-9_.-]+)")


def _select() -> Select:
    author = users.alias("author")
    return (
        select(
            image_comment,
            image.c.path,
            (author.c.first_name + literal(" ") + author.c.last_name).label("author"),
        )
        .join(image, image.c.id == image_comment.c.image_id)
        .join(author, author.c.id == image_comment.c.author_id)
    )


def _read(statement: Select, user_id: int) -> list[CommentOut]:
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
        named: dict[int, list[str]] = {}
        for comment_id, username in conn.execute(
            select(comment_mention.c.comment_id, users.c.username)
            .join(users, users.c.id == comment_mention.c.user_id)
            .where(among(comment_mention.c.comment_id, [r["id"] for r in rows]))
            .order_by(users.c.username)
        ):
            named.setdefault(comment_id, []).append(username)
    initials = initials_of(r["author_id"] for r in rows)
    return [_out(r, named.get(r["id"], []), initials.get(r["author_id"]), user_id) for r in rows]


def _out(row: RowMapping, mentions: list[str], initials: str | None, user_id: int) -> CommentOut:
    return CommentOut(
        id=row["id"],
        kind=row["kind"],
        category=row["category"],
        image=Path(row["path"]).name,
        parent_id=row["parent_id"],
        author_id=row["author_id"],
        author=row["author"],
        initials=initials,
        body=row["body"],
        x=row["x"],
        y=row["y"],
        mentions=mentions,
        created_at=as_utc(row["created_at"]).isoformat(),
        updated_at=as_utc(row["updated_at"]).isoformat() if row["updated_at"] else None,
        resolved=row["resolved_at"] is not None,
        mine=row["author_id"] == user_id,
    )


def _org_members(repo: ProjectRepository) -> dict[str, int]:
    accounts = get_account_store()
    record = accounts.project_record(repo.folder)
    return {m.username: m.user_id for m in accounts.members(record.org_id)} if record else {}


def _row(repo: ProjectRepository, comment_id: int) -> RowMapping:
    with connection() as conn:
        row = (
            conn.execute(
                _select().where(image_comment.c.id == comment_id, image.c.project_id == repo.project_id)
            )
            .mappings()
            .first()
        )
    if row is None:
        raise NotFound("Comment not found", comment_id=comment_id)
    return row


def _one(repo: ProjectRepository, comment_id: int, user_id: int) -> CommentOut:
    _row(repo, comment_id)
    return _read(_select().where(image_comment.c.id == comment_id), user_id)[0]


def list_for_image(image_id: int, user_id: int) -> list[CommentOut]:
    """Every comment on an image, oldest first; the page threads replies under their comment."""
    return _read(_select().where(image_comment.c.image_id == image_id).order_by(image_comment.c.id), user_id)


def list_for_project(
    repo: ProjectRepository,
    user_id: int,
    *,
    unresolved: bool,
    mentioning_me: bool,
    kind: CommentKind | None = None,
) -> list[CommentOut]:
    """Comments across the project, newest first: what is still open, what asks something of you, or the issues."""
    statement = _select().where(image.c.project_id == repo.project_id)
    if kind is not None:
        statement = statement.where(image_comment.c.kind == kind)
    if unresolved:
        statement = statement.where(image_comment.c.resolved_at.is_(None))
    if mentioning_me:
        statement = statement.where(
            image_comment.c.id.in_(
                select(comment_mention.c.comment_id).where(comment_mention.c.user_id == user_id)
            )
        )
    return _read(statement.order_by(image_comment.c.id.desc()).limit(500), user_id)


def create(repo: ProjectRepository, image_id: int, user_id: int, body: CommentCreate) -> CommentOut:
    repo.require_image_by_id(image_id)
    if body.parent_id is not None:
        parent = _row(repo, body.parent_id)
        if parent["image_id"] != image_id or parent["parent_id"] is not None:
            raise ValidationFailed("Reply to a thread on the same image", parent_id=body.parent_id)
        if body.kind == "issue":
            raise ValidationFailed(
                "An issue opens a thread; reply to it as a comment", parent_id=body.parent_id
            )
    issue = body.kind == "issue"
    members = _org_members(repo)
    named = {members[name] for name in MENTION.findall(body.body) if name in members}
    with transaction() as conn:
        comment_id = conn.execute(
            insert(image_comment).values(
                image_id=image_id,
                author_id=user_id,
                parent_id=body.parent_id,
                body=body.body.strip(),
                x=body.x,
                y=body.y,
                kind=body.kind,
                category=(body.category or "other") if issue else None,
            )
        ).inserted_primary_key[0]
        if named:
            conn.execute(insert(comment_mention), [{"comment_id": comment_id, "user_id": u} for u in named])
    events.emit(
        "issue.created" if issue else "comment.created",
        project_id=repo.project_id,
        target=str(image_id),
        comment_id=comment_id,
        mentions=sorted(named),
    )
    return _one(repo, comment_id, user_id)


def _may_change_project(repo: ProjectRepository, user_id: int) -> bool:
    accounts = get_account_store()
    record = accounts.project_record(repo.folder)
    role = accounts.role_in(record.org_id, user_id) if record else None
    return role is not None and role.can_write


def patch(repo: ProjectRepository, comment_id: int, user_id: int, changes: CommentPatch) -> CommentOut:
    row = _row(repo, comment_id)
    mine = row["author_id"] == user_id
    values: dict[str, object] = {}
    if changes.body is not None:
        if not mine:
            raise AuthorizationFailed("Only its author can edit a comment", comment_id=comment_id)
        values.update(body=changes.body.strip(), updated_at=_now())
    if changes.resolved is not None:
        if row["parent_id"] is not None:
            raise ValidationFailed("Resolve the thread, not a reply", comment_id=comment_id)
        if not mine and not _may_change_project(repo, user_id):
            raise AuthorizationFailed(
                "Only its author or an editor can resolve a thread", comment_id=comment_id
            )
        values.update(
            resolved_at=_now() if changes.resolved else None,
            resolved_by=user_id if changes.resolved else None,
        )
    if values:
        with transaction() as conn:
            conn.execute(update(image_comment).where(image_comment.c.id == comment_id).values(**values))
            if "resolved_at" in values:
                conn.execute(
                    update(image_comment)
                    .where(image_comment.c.parent_id == comment_id)
                    .values(resolved_at=values["resolved_at"], resolved_by=values["resolved_by"])
                )
    if changes.resolved is not None:
        noun = "issue" if row["kind"] == "issue" else "comment"
        verb = "resolved" if changes.resolved else "reopened"
        events.emit(
            f"{noun}.{verb}", project_id=repo.project_id, target=str(row["image_id"]), comment_id=comment_id
        )
    return _one(repo, comment_id, user_id)


def remove(repo: ProjectRepository, comment_id: int, user_id: int) -> None:
    row = _row(repo, comment_id)
    if row["author_id"] != user_id:
        accounts = get_account_store()
        record = accounts.project_record(repo.folder)
        if record is None or accounts.role_in(record.org_id, user_id) is not Role.OWNER:
            raise AuthorizationFailed(
                "Only its author or an owner can delete a comment", comment_id=comment_id
            )
    with transaction() as conn:
        conn.execute(delete(image_comment).where(image_comment.c.id == comment_id))
