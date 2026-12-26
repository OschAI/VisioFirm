"""Comments on images: threads, pinned or not, with @mentions; resolved when dealt with."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from visiofirm.api.deps import CurrentUser, ReadableProject, WritingUser
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.schemas.comments import CommentCreate, CommentKind, CommentOut, CommentPatch
from visiofirm.services import comments

router = APIRouter(prefix="/projects/{name}", tags=["comments"])

# Anyone who can open the project may comment, a viewer included: the
# service decides who may edit, resolve or delete.


@router.get("/images/{filename}/comments", response_model=list[CommentOut], summary="An image's comments")
def image_comments(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> list[CommentOut]:
    return comments.list_for_image(image_id_of(repo, name, filename), user.id)


@router.post(
    "/images/{filename}/comments",
    response_model=CommentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Comment on an image",
)
def add_comment(
    name: str, filename: str, body: CommentCreate, user: WritingUser, repo: ReadableProject
) -> CommentOut:
    """``@username`` names a member of the project's workspace, who then finds it under
    ``GET /comments?mentions=me``. ``kind: issue`` files an issue, under a ``category``."""
    return comments.create(repo, image_id_of(repo, name, filename), user.id, body)


@router.get("/comments", response_model=list[CommentOut], summary="Comments across the project")
def project_comments(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    unresolved: bool = Query(default=False, description="Only what is not resolved yet."),
    mentions: str | None = Query(default=None, pattern="^me$", description="'me': only what names you."),
    kind: CommentKind | None = Query(default=None, description="'issue': only the issues."),
) -> list[CommentOut]:
    return comments.list_for_project(
        repo, user.id, unresolved=unresolved, mentioning_me=mentions == "me", kind=kind
    )


@router.patch(
    "/comments/{comment_id}", response_model=CommentOut, summary="Edit, resolve or reopen a comment"
)
def change_comment(
    name: str, comment_id: int, body: CommentPatch, user: WritingUser, repo: ReadableProject
) -> CommentOut:
    return comments.patch(repo, comment_id, user.id, body)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a comment")
def delete_comment(name: str, comment_id: int, user: WritingUser, repo: ReadableProject) -> Response:
    comments.remove(repo, comment_id, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
