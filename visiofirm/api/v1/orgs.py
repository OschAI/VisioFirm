"""Organisations: the workspaces that own projects, who belongs to them, and invitations.

A single-user install never needs these routes -- signing in and creating a
project puts it in a personal workspace automatically. They exist so a team
can share one deployment without sharing one login.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, File, Request, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError

from visiofirm import events, invitations
from visiofirm.actor import require_every_project, require_scope
from visiofirm.api.deps import Accounts, CurrentUser
from visiofirm.config import get_settings
from visiofirm.db.accounts import Account, Organisation, Role
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.models.user import User, get_user_by_email, get_user_by_username
from visiofirm.schemas import (
    InvitationCreated,
    InvitationIn,
    InvitationOut,
    MemberOut,
    MemberUpsert,
    OrganisationCreate,
    OrganisationOut,
)

router = APIRouter(prefix="/orgs", tags=["organisations"])

LOGO_MAX_BYTES = 2 * 1024 * 1024
LOGO_SIZE = 256
LOGO_MAX_SIDE = 4096


def require_role(accounts: Accounts, slug: str, user_id: int, *, administer: bool = False) -> Organisation:
    org = accounts.organisation_by_slug(slug)
    role = next((r for o, r in accounts.organisations_for(user_id) if o.org_id == org.org_id), None)
    if role is None:
        # Same answer a non-existent slug gets: membership is not discoverable.
        raise NotFound("Organisation not found", org=slug)
    if administer:
        if not role.can_administer:
            raise AuthorizationFailed("Only an owner can change membership", role=str(role))
        require_scope("admin")
        require_every_project("This token is limited to some projects; it cannot manage an organisation")
    return org


def logo_file(org: Organisation) -> Path:
    return get_settings().cache_dir / "logos" / f"{org.org_id}.png"


def logo_url(org: Organisation) -> str | None:
    """Where the browser fetches the logo; the file's time in it lets the browser keep it until it changes."""
    logo = logo_file(org)
    return f"/api/v1/orgs/{org.slug}/logo?v={int(logo.stat().st_mtime)}" if logo.is_file() else None


def _out(org: Organisation, role: Role, members: int) -> OrganisationOut:
    return OrganisationOut(
        slug=org.slug,
        name=org.name,
        personal=org.personal,
        role=str(role),
        members=members,
        logo_url=logo_url(org),
    )


def _one_out(accounts: Accounts, org: Organisation, role: Role) -> OrganisationOut:
    return _out(org, role, accounts.member_counts([org.org_id]).get(org.org_id, 0))


@router.get("", response_model=list[OrganisationOut], summary="Workspaces you belong to")
def list_organisations(user: CurrentUser, accounts: Accounts) -> list[OrganisationOut]:
    # Touching the personal workspace here creates it on first sign-in, so the
    # list is never empty and project creation always has somewhere to go.
    accounts.personal_organisation(user.id, user.username)
    mine = accounts.organisations_for(user.id)
    counts = accounts.member_counts([org.org_id for org, _ in mine])
    return [_out(org, role, counts.get(org.org_id, 0)) for org, role in mine]


@router.post(
    "",
    response_model=OrganisationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shared workspace",
)
def create_organisation(body: OrganisationCreate, user: CurrentUser, accounts: Accounts) -> OrganisationOut:
    require_scope("write")
    require_every_project("This token is limited to some projects; it cannot create an organisation")
    org = accounts.create_organisation(body.name, owner_id=user.id)
    events.emit("org.created", org_id=org.org_id, target=org.slug)
    return _one_out(accounts, org, Role.OWNER)


@router.get("/{slug}/members", response_model=list[MemberOut], summary="List members")
def list_members(slug: str, user: CurrentUser, accounts: Accounts) -> list[MemberOut]:
    """Their names and email addresses, which a token limited to some projects is not given."""
    org = require_role(accounts, slug, user.id)
    require_every_project("This token is limited to some projects; it cannot list an organisation's members")
    return [
        MemberOut(username=m.username, email=m.email, role=str(m.role)) for m in accounts.members(org.org_id)
    ]


def check_member(accounts: Accounts, org: Organisation, account: Account, role: Role | None) -> Role | None:
    """Refuse a change of membership that cannot be made (None removes); answers the role they have now."""
    if org.personal:
        raise ValidationFailed("A personal workspace has exactly one member", org=org.slug)
    return accounts.check_change(org.org_id, account.id, role)


def _add_member(accounts: Accounts, org: Organisation, account: Account, role: str) -> MemberOut:
    """Add ``account`` to ``org`` with ``role``, or give a member that role."""
    before = check_member(accounts, org, account, Role(role))
    if before != role:
        accounts.add_member(org.org_id, account.id, Role(role))
        events.emit(
            "member.added" if before is None else "member.role_changed",
            org_id=org.org_id,
            target=account.username,
            role=role,
        )
    return MemberOut(username=account.username, email=account.email, role=role)


@router.put(
    "/{slug}/members", response_model=MemberOut, summary="Add an existing account, or change its role"
)
def upsert_member(slug: str, body: MemberUpsert, user: CurrentUser, accounts: Accounts) -> MemberOut:
    org = require_role(accounts, slug, user.id, administer=True)
    account = get_user_by_username(body.username) or get_user_by_email(body.username)
    if account is None:
        raise NotFound("No such account; invite them by email or with a link", username=body.username)
    role = body.role or accounts.role_in(org.org_id, account.id) or Role.EDITOR
    return _add_member(accounts, org, account, str(role))


@router.delete(
    "/{slug}/members/{username}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a member"
)
def remove_member(slug: str, username: str, user: CurrentUser, accounts: Accounts) -> None:
    org = require_role(accounts, slug, user.id, administer=True)
    account = get_user_by_username(username) or get_user_by_email(username)
    if account is None:
        raise NotFound("No such account", username=username)
    check_member(accounts, org, account, None)
    accounts.remove_member(org.org_id, account.id)
    events.emit("member.removed", org_id=org.org_id, target=account.username)


# ------------------------------------------------------------------ invitations
def _invitation_out(found: invitations.Invitation) -> InvitationOut:
    return InvitationOut(
        id=found.id,
        org=found.org.slug,
        email=found.email,
        role=str(found.role),
        created_at=found.created_at,
        expires_at=found.expires_at,
    )


@router.get("/{slug}/invitations", response_model=list[InvitationOut], summary="Pending invitations")
def list_invitations(slug: str, user: CurrentUser, accounts: Accounts) -> list[InvitationOut]:
    org = require_role(accounts, slug, user.id, administer=True)
    return [_invitation_out(i) for i in invitations.pending(org.org_id)]


def invitee(accounts: Accounts, org: Organisation, email: str | None) -> Account | None:
    """The account behind an address to invite, if there is one; someone who already belongs is refused."""
    if org.personal:
        raise ValidationFailed("A personal workspace has exactly one member", org=org.slug)
    account = get_user_by_email(email) if email else None
    role = accounts.role_in(org.org_id, account.id) if account is not None else None
    if account is not None and role is not None:
        raise Conflict(
            "Already a member of this organisation. An invitation does not change a role: "
            "set_member does, or PUT /orgs/{slug}/members",
            member=account.username,
            role=str(role),
        )
    return account


def invite_to(
    slug: str, body: InvitationIn, user: User, accounts: Accounts, link: Callable[[str], str]
) -> InvitationCreated:
    """Add the account with this email, or make an invitation; ``link`` turns its token into an address."""
    org = require_role(accounts, slug, user.id, administer=True)
    existing = invitee(accounts, org, body.email)
    if existing is not None:
        return InvitationCreated(member=_add_member(accounts, org, existing, body.role))
    raw, found = invitations.create(
        org, Role(body.role), created_by=user.id, email=body.email, days=body.expires_in_days
    )
    return InvitationCreated(invitation=_invitation_out(found), link=link(raw))


@router.post(
    "/{slug}/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Invite by email, or make an invite link",
)
def invite(
    slug: str, body: InvitationIn, request: Request, user: CurrentUser, accounts: Accounts
) -> InvitationCreated:
    """An address that already has an account is added at once; any other gets a link to pass on.

    A member is refused with 409: ``PUT /orgs/{slug}/members`` changes their role."""
    return invite_to(
        slug, body, user, accounts, lambda token: str(request.url_for("invitation", token=token))
    )


@router.delete(
    "/{slug}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel a pending invitation",
)
def cancel_invitation(slug: str, invitation_id: int, user: CurrentUser, accounts: Accounts) -> None:
    org = require_role(accounts, slug, user.id, administer=True)
    invitations.cancel(org.org_id, invitation_id)


# ------------------------------------------------------------------------- logo
@router.get("/{slug}/logo", response_class=FileResponse, summary="The organisation's logo")
async def get_logo(slug: str, user: CurrentUser, accounts: Accounts) -> FileResponse:
    logo = logo_file(require_role(accounts, slug, user.id))
    if not logo.is_file():
        raise NotFound("This organisation has no logo", org=slug)
    return FileResponse(logo, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000"})


@router.put("/{slug}/logo", response_model=OrganisationOut, summary="Upload a logo (owners)")
async def put_logo(
    slug: str, user: CurrentUser, accounts: Accounts, file: UploadFile = File(...)
) -> OrganisationOut:
    """Any image Pillow reads, up to 2 MB; stored as a square PNG of 256 pixels at most."""
    org = require_role(accounts, slug, user.id, administer=True)
    if org.personal:
        raise ValidationFailed("A personal workspace shows your avatar", org=slug)
    data = await file.read(LOGO_MAX_BYTES + 1)
    if len(data) > LOGO_MAX_BYTES:
        raise ValidationFailed("A logo must be at most 2 MB")
    try:
        picture = Image.open(io.BytesIO(data))
        # Measured from the header before decoding: 2 MB of PNG can claim gigabytes of pixels.
        if max(picture.size) > LOGO_MAX_SIDE:
            raise ValidationFailed(
                f"A logo must be at most {LOGO_MAX_SIDE} pixels a side", size=list(picture.size)
            )
        picture.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValidationFailed("That file is not an image") from exc
    picture = ImageOps.exif_transpose(picture).convert("RGBA")
    side = min(LOGO_SIZE, *picture.size)
    picture = ImageOps.fit(picture, (side, side))
    target = logo_file(org)
    target.parent.mkdir(parents=True, exist_ok=True)
    picture.save(target, format="PNG")
    events.emit("org.logo_changed", org_id=org.org_id, target=org.slug)
    return _one_out(accounts, org, Role.OWNER)


@router.delete("/{slug}/logo", response_model=OrganisationOut, summary="Go back to the generated emblem")
async def delete_logo(slug: str, user: CurrentUser, accounts: Accounts) -> OrganisationOut:
    org = require_role(accounts, slug, user.id, administer=True)
    logo_file(org).unlink(missing_ok=True)
    events.emit("org.logo_changed", org_id=org.org_id, target=org.slug, removed=True)
    return _one_out(accounts, org, Role.OWNER)
