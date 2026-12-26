"""Wire contracts for workspaces, their members and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from visiofirm.schemas.base import Schema


class OrganisationOut(Schema):
    """A workspace the signed-in account belongs to."""

    slug: str
    name: str
    personal: bool
    role: str
    members: int = Field(default=1, description="How many accounts belong to it.")
    logo_url: str | None = Field(default=None, description="The logo an owner uploaded; none for the emblem.")


class OrganisationCreate(Schema):
    name: str = Field(min_length=1, max_length=120)


class MemberOut(Schema):
    username: str
    email: str
    role: str


class MemberUpsert(Schema):
    username: str = Field(min_length=1, max_length=120, description="Username or email.")
    role: Literal["owner", "editor", "viewer"] | None = Field(
        default=None, description="Left out, a member keeps their role and someone new joins as an editor."
    )


class InvitationIn(Schema):
    """Invite someone into a workspace.

    With ``email`` of an existing account, that account is added at once, as
    ``PUT /members`` does. Any other address gets an invitation for that
    address; without ``email`` the invitation is a link anyone holding it may use.
    """

    email: str | None = Field(default=None, max_length=255, description="Leave out for a link.")
    role: Literal["owner", "editor", "viewer"] = "editor"
    expires_in_days: int = Field(default=7, ge=1, le=90)


class InvitationOut(Schema):
    id: int
    org: str = Field(description="The workspace's slug.")
    email: str | None = Field(description="None for a link.")
    role: str
    created_at: datetime
    expires_at: datetime


class InvitationCreated(Schema):
    """What an invitation produced: a member added at once, or a link to pass on."""

    member: MemberOut | None = None
    invitation: InvitationOut | None = None
    link: str | None = Field(default=None, description="Shown once; the app sends no email.")
