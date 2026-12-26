"""Workspaces: what projects belong to, who belongs to them, and invitations.

A single-user install never needs these routes -- signing in and creating a
project puts it in a personal workspace automatically. They exist so a team
can share one deployment without sharing one login.
"""

from __future__ import annotations

import io

from fastapi import APIRouter, File, Request, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from visiofirm import events
from visiofirm.accounts import invitations
from visiofirm.api.deps import CurrentUser, Organisations
from visiofirm.config import public_url
from visiofirm.core.pictures import UNREADABLE
from visiofirm.db.organisations import Role
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.organisations import (
    InvitationCreated,
    InvitationIn,
    InvitationOut,
    MemberOut,
    MemberUpsert,
    OrganisationCreate,
    OrganisationOut,
)
from visiofirm.services import organisations
from visiofirm.services.organisations import logo_file, require_role

router = APIRouter(prefix="/orgs", tags=["organisations"])

LOGO_MAX_BYTES = 2 * 1024 * 1024
LOGO_SIZE = 256
LOGO_MAX_SIDE = 4096


@router.get("", response_model=list[OrganisationOut], summary="Workspaces you belong to")
def list_organisations(user: CurrentUser) -> list[OrganisationOut]:
    return organisations.list_organisations(user)


@router.post(
    "",
    response_model=OrganisationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shared workspace",
)
def create_organisation(body: OrganisationCreate, user: CurrentUser) -> OrganisationOut:
    return organisations.create_organisation(body.name, user)


@router.get("/{slug}/members", response_model=list[MemberOut], summary="List members")
def list_members(slug: str, user: CurrentUser) -> list[MemberOut]:
    """Their names and email addresses, which a token limited to some projects is not given."""
    return organisations.list_members(require_role(slug, user.id))


@router.put(
    "/{slug}/members", response_model=MemberOut, summary="Add an existing account, or change its role"
)
def upsert_member(slug: str, body: MemberUpsert, user: CurrentUser, orgs: Organisations) -> MemberOut:
    org = require_role(slug, user.id, administer=True)
    account = organisations.account_named(
        body.username, "No such account; invite them by email or with a link"
    )
    role = Role(body.role or orgs.role_in(org.org_id, account.id) or Role.EDITOR)
    organisations.set_role(org, account, role)
    return MemberOut(username=account.username, email=account.email, role=str(role))


@router.delete(
    "/{slug}/members/{username}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a member"
)
def remove_member(slug: str, username: str, user: CurrentUser) -> None:
    org = require_role(slug, user.id, administer=True)
    organisations.remove_member(org, organisations.account_named(username, "No such account"))


# ------------------------------------------------------------------ invitations
@router.get("/{slug}/invitations", response_model=list[InvitationOut], summary="Pending invitations")
def list_invitations(slug: str, user: CurrentUser) -> list[InvitationOut]:
    return organisations.list_invitations(require_role(slug, user.id, administer=True))


@router.post(
    "/{slug}/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Invite by email, or make an invite link",
)
def invite(slug: str, body: InvitationIn, request: Request, user: CurrentUser) -> InvitationCreated:
    """An address that already has an account is added at once; any other gets a link to pass on.

    A member is refused with 409: ``PUT /orgs/{slug}/members`` changes their role."""

    def link(token: str) -> str:
        return public_url(request) + str(request.app.url_path_for("invitation", token=token))

    return organisations.invite(require_role(slug, user.id, administer=True), body, user, link)


@router.delete(
    "/{slug}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel a pending invitation",
)
def cancel_invitation(slug: str, invitation_id: int, user: CurrentUser) -> None:
    invitations.cancel(require_role(slug, user.id, administer=True).org_id, invitation_id)


# ------------------------------------------------------------------------- logo
@router.get("/{slug}/logo", response_class=FileResponse, summary="The workspace's logo")
def get_logo(slug: str, user: CurrentUser) -> FileResponse:
    logo = logo_file(require_role(slug, user.id))
    if not logo.is_file():
        raise NotFound("This workspace has no logo", org=slug)
    return FileResponse(logo, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000"})


def _emblem(data: bytes) -> Image.Image:
    """The uploaded picture as a square of ``LOGO_SIZE`` pixels at most; refused when it is none, or too large."""
    if len(data) > LOGO_MAX_BYTES:
        raise ValidationFailed("A logo must be at most 2 MB")
    try:
        with Image.open(io.BytesIO(data)) as sent:
            # Measured from the header before decoding: 2 MB of PNG can claim gigabytes of pixels.
            if max(sent.size) > LOGO_MAX_SIDE:
                raise ValidationFailed(
                    f"A logo must be at most {LOGO_MAX_SIDE} pixels a side", size=list(sent.size)
                )
            sent.load()
            upright = ImageOps.exif_transpose(sent).convert("RGBA")
    except UNREADABLE as exc:
        raise ValidationFailed("That file is not an image") from exc
    side = min(LOGO_SIZE, *upright.size)
    return ImageOps.fit(upright, (side, side))


@router.put("/{slug}/logo", response_model=OrganisationOut, summary="Upload a logo (owners)")
def put_logo(slug: str, user: CurrentUser, file: UploadFile = File(...)) -> OrganisationOut:
    """Any image Pillow reads, up to 2 MB; stored as a square PNG of 256 pixels at most."""
    org = require_role(slug, user.id, administer=True)
    if org.personal:
        raise ValidationFailed("A personal workspace shows your avatar", org=slug)
    picture = _emblem(file.file.read(LOGO_MAX_BYTES + 1))
    target = logo_file(org)
    target.parent.mkdir(parents=True, exist_ok=True)
    picture.save(target, format="PNG")
    events.emit("org.logo_changed", org_id=org.org_id, target=org.slug)
    return organisations.shown(org, Role.OWNER)


@router.delete("/{slug}/logo", response_model=OrganisationOut, summary="Go back to the generated emblem")
def delete_logo(slug: str, user: CurrentUser) -> OrganisationOut:
    org = require_role(slug, user.id, administer=True)
    logo_file(org).unlink(missing_ok=True)
    events.emit("org.logo_changed", org_id=org.org_id, target=org.slug, removed=True)
    return organisations.shown(org, Role.OWNER)
