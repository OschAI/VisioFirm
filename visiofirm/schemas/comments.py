"""Wire contracts for comments and issues on an image."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from visiofirm.schemas.base import Kept, Schema

CommentKind = Literal["comment", "issue"]

# What an issue says is wrong; a reviewer's rejection files one too.
IssueCategory = Literal["wrong_class", "missing_object", "extra_object", "inaccurate_shape", "other"]


class CommentOut(Schema):
    """One remark on an image; replies carry the id of the comment that opened their thread."""

    id: int
    kind: CommentKind = Field(default="comment", description="issue: something is wrong, under a category.")
    category: IssueCategory | None = None
    image: str = Field(description="The image's filename.")
    parent_id: int | None
    author_id: int
    author: str = Field(description="The author's full name.")
    initials: str | None
    body: str
    x: float | None = Field(
        description="Where on the image it is pinned, in pixels; null for the whole image."
    )
    y: float | None
    mentions: list[str] = Field(description="Usernames the comment names with @username.")
    created_at: str
    updated_at: str | None
    resolved: bool
    mine: bool


class CommentCreate(Schema):
    body: str = Field(min_length=1, max_length=10_000, description="Plain text; @username names a member.")
    parent_id: int | None = Field(default=None, description="Reply in this comment's thread.")
    x: float | None = None
    y: float | None = None
    kind: CommentKind = "comment"
    category: IssueCategory | None = Field(
        default=None, description="An issue's category; 'other' if left out."
    )


class CommentPatch(Schema):
    body: Kept[Annotated[str, Field(min_length=1, max_length=10_000)]] = None
    resolved: Kept[bool] = Field(default=None, description="Resolve or reopen the thread.")
