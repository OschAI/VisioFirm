"""Wire contracts for a project's commits, branches and tags."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.schemas.base import Schema


class CommitIn(Schema):
    message: str = Field(min_length=1, max_length=5000)
    branch: str = "main"
    allow_empty: bool = False


class CommitOut(Schema):
    sha: str
    parent: str | None
    merge_parent: str | None = None
    branch: str
    message: str
    author_id: int | None
    origin: str | None = None
    created_at: str
    stats: dict[str, object] = Field(default_factory=dict)


class RefOut(Schema):
    name: str
    kind: Literal["branch", "tag"]
    commit: str | None
    protected: bool = False
    created_by: int | None = None
    created_at: str = ""


class TagIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    ref: str | None = Field(default=None, description="Branch, tag or commit to tag (default: main's head).")
    protected: bool = False


class VersionStatus(Schema):
    branch: str
    head: str | None
    uncommitted_images: int
    commits: int
    branches: int
    tags: int
