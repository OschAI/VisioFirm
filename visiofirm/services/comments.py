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
from collections.abc import Sequence
from pathlib import Path

from visiofirm import events
from visiofirm.accounts.user import initials_of
from visiofirm.db import comments as stored
from visiofirm.db.comments import Comment, NewComment
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, ValidationFailed
from visiofirm.schemas.comments import CommentCreate, CommentKind, CommentOut, CommentPatch

MENTION = re.compile(r"(?<![\w.])@([A-Za-z0-9_.-]+)")


def _shown(found: Sequence[Comment], user_id: int) -> list[CommentOut]:
    initials = initials_of(comment.author_id for comment in found)
    return [_out(comment, initials.get(comment.author_id), user_id) for comment in found]


def _out(comment: Comment, initials: str | None, user_id: int) -> CommentOut:
    return CommentOut(
        id=comment.comment_id,
        kind=comment.kind,
        category=comment.category,
        image=Path(comment.path).name,
        parent_id=comment.parent_id,
        author_id=comment.author_id,
        author=comment.author,
        initials=initials,
        body=comment.body,
        x=comment.x,
        y=comment.y,
        mentions=comment.named,
        created_at=comment.created_at.isoformat(),
        updated_at=comment.updated_at.isoformat() if comment.updated_at else None,
        resolved=comment.resolved,
        mine=comment.author_id == user_id,
    )


def _org_members(repo: ProjectRepository) -> dict[str, int]:
    accounts = get_organisation_store()
    record = accounts.project_record(repo.folder)
    return {m.username: m.user_id for m in accounts.members(record.org_id)} if record else {}


def _one(repo: ProjectRepository, comment_id: int, user_id: int) -> CommentOut:
    return _shown([repo.comments.shown(comment_id)], user_id)[0]


def list_for_image(image_id: int, user_id: int) -> list[CommentOut]:
    """Every comment on an image, oldest first; the page threads replies under their comment."""
    return _shown(stored.of_image(image_id), user_id)


def list_for_project(
    repo: ProjectRepository,
    user_id: int,
    *,
    unresolved: bool,
    mentioning_me: bool,
    kind: CommentKind | None = None,
) -> list[CommentOut]:
    """Comments across the project, newest first: what is still open, what asks something of you, or the issues."""
    naming = user_id if mentioning_me else None
    return _shown(repo.comments.of_project(unresolved=unresolved, naming=naming, kind=kind), user_id)


def create(repo: ProjectRepository, image_id: int, user_id: int, body: CommentCreate) -> CommentOut:
    issue = body.kind == "issue"
    members = _org_members(repo)
    named = {members[name] for name in MENTION.findall(body.body) if name in members}
    new = NewComment(
        image_id=image_id,
        author_id=user_id,
        parent_id=body.parent_id,
        body=body.body.strip(),
        x=body.x,
        y=body.y,
        kind=body.kind,
        category=(body.category or "other") if issue else None,
    )
    with repo.project_scope.holding([image_id]), transaction() as conn:
        repo.images.get(image_id)
        if body.parent_id is not None:
            _check_reply(repo, image_id, body.parent_id, issue=issue)
        comment_id = repo.comments.add(conn, new, naming=named)
        made = _one(repo, comment_id, user_id)
    events.emit(
        "issue.created" if issue else "comment.created",
        project_id=repo.project_id,
        target=str(image_id),
        comment_id=comment_id,
        mentions=sorted(named),
    )
    return made


def _check_reply(repo: ProjectRepository, image_id: int, parent_id: int, *, issue: bool) -> None:
    parent = repo.comments.get(parent_id)
    if parent.image_id != image_id or parent.parent_id is not None:
        raise ValidationFailed("Reply to a thread on the same image", parent_id=parent_id)
    if issue:
        raise ValidationFailed("An issue opens a thread; reply to it as a comment", parent_id=parent_id)


def _role(repo: ProjectRepository, user_id: int) -> Role | None:
    accounts = get_organisation_store()
    record = accounts.project_record(repo.folder)
    return accounts.role_in(record.org_id, user_id) if record else None


def patch(repo: ProjectRepository, comment_id: int, user_id: int, changes: CommentPatch) -> CommentOut:
    comment = repo.comments.get(comment_id)
    if changes.body is not None and comment.author_id != user_id:
        raise AuthorizationFailed("Only its author can edit a comment", comment_id=comment_id)
    if changes.resolved is not None:
        _check_resolving(repo, comment, user_id)
    body = None if changes.body is None else changes.body.strip()
    repo.comments.change(comment_id, body=body, resolved=changes.resolved, user_id=user_id)
    if changes.resolved is not None:
        verb = "resolved" if changes.resolved else "reopened"
        events.emit(
            f"{comment.kind}.{verb}",
            project_id=repo.project_id,
            target=str(comment.image_id),
            comment_id=comment_id,
        )
    return _one(repo, comment_id, user_id)


def _check_resolving(repo: ProjectRepository, comment: Comment, user_id: int) -> None:
    if comment.parent_id is not None:
        raise ValidationFailed("Resolve the thread, not a reply", comment_id=comment.comment_id)
    if comment.author_id == user_id:
        return
    role = _role(repo, user_id)
    if role is None or not role.can_write:
        raise AuthorizationFailed(
            "Only its author or an editor can resolve a thread", comment_id=comment.comment_id
        )


def remove(repo: ProjectRepository, comment_id: int, user_id: int) -> None:
    comment = repo.comments.get(comment_id)
    if comment.author_id != user_id and _role(repo, user_id) is not Role.OWNER:
        raise AuthorizationFailed("Only its author or an owner can delete a comment", comment_id=comment_id)
    repo.comments.delete(comment)
