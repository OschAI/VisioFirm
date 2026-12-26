"""Workspaces as somebody sees and changes them: their organisations, who belongs to them, and invitations.

The routes, the assistant's tools and the command line all change a membership here, so that each is refused
alike and told to the audit trail and the webhooks once.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from visiofirm import events
from visiofirm.accounts import invitations
from visiofirm.accounts.user import User, get_user_by_email
from visiofirm.config import get_settings
from visiofirm.core.actor import require_every_project, require_scope
from visiofirm.db.organisations import Organisation, Role, get_organisation_store
from visiofirm.db.users import Account, get_account_store
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound
from visiofirm.schemas.organisations import (
    InvitationCreated,
    InvitationIn,
    InvitationOut,
    MemberOut,
    OrganisationOut,
)


# ---------------------------------------------------------------- organisations
def require_role(slug: str, user_id: int, *, administer: bool = False) -> Organisation:
    orgs = get_organisation_store()
    org = orgs.organisation_by_slug(slug)
    role = next((r for o, r in orgs.organisations_for(user_id) if o.org_id == org.org_id), None)
    if role is None:
        # Same answer a non-existent slug gets: membership is not discoverable.
        raise NotFound("Workspace not found", org=slug)
    if administer:
        if not role.can_administer:
            raise AuthorizationFailed("Only an owner can change membership", role=str(role))
        require_scope("admin")
        require_every_project("This token is limited to some projects; it cannot manage a workspace")
    return org


def logo_file(org: Organisation) -> Path:
    return get_settings().cache_dir / "logos" / f"{org.org_id}.png"


def logo_url(org: Organisation) -> str | None:
    """Where the browser fetches the logo; the file's time in it lets the browser keep it until it changes."""
    logo = logo_file(org)
    return f"/api/v1/orgs/{org.slug}/logo?v={int(logo.stat().st_mtime)}" if logo.is_file() else None


def shown(org: Organisation, role: Role, members: int | None = None) -> OrganisationOut:
    """The organisation for somebody with ``role`` in it; its members are counted unless given."""
    if members is None:
        members = get_organisation_store().member_counts([org.org_id]).get(org.org_id, 0)
    return OrganisationOut(
        slug=org.slug,
        name=org.name,
        personal=org.personal,
        role=str(role),
        members=members,
        logo_url=logo_url(org),
    )


def list_organisations(user: User) -> list[OrganisationOut]:
    orgs = get_organisation_store()
    # Touching the personal workspace here creates it on first sign-in, so the
    # list is never empty and project creation always has somewhere to go.
    orgs.personal_organisation(user.id, user.username)
    mine = orgs.organisations_for(user.id)
    counts = orgs.member_counts([org.org_id for org, _ in mine])
    return [shown(org, role, counts.get(org.org_id, 0)) for org, role in mine]


def create_organisation(name: str, user: User) -> OrganisationOut:
    require_scope("write")
    require_every_project("This token is limited to some projects; it cannot create a workspace")
    org = get_organisation_store().create_organisation(name, owner_id=user.id)
    events.emit("org.created", org_id=org.org_id, target=org.slug)
    return shown(org, Role.OWNER)


# ---------------------------------------------------------------------- members
def list_members(org: Organisation) -> list[MemberOut]:
    """Their names and email addresses, which a token limited to some projects is not given."""
    require_every_project("This token is limited to some projects; it cannot list a workspace's members")
    members = get_organisation_store().members(org.org_id)
    return [MemberOut(username=m.username, email=m.email, role=str(m.role)) for m in members]


def account_named(named: str, otherwise: str) -> Account:
    """The account with this username or email address; ``otherwise`` is what to say when there is none."""
    account = get_account_store().named(named)
    if account is None:
        raise NotFound(otherwise, username=named)
    return account


def set_role(org: Organisation, account: Account, role: Role) -> Role | None:
    """Add the account with this role, or give a member it; returns the role they had."""
    before = get_organisation_store().add_member(org.org_id, account.id, role)
    if before is not role:
        action = "member.added" if before is None else "member.role_changed"
        events.emit(action, org_id=org.org_id, target=account.username, role=str(role))
    return before


def remove_member(org: Organisation, account: Account) -> None:
    get_organisation_store().remove_member(org.org_id, account.id)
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


def list_invitations(org: Organisation) -> list[InvitationOut]:
    return [_invitation_out(i) for i in invitations.pending(org.org_id)]


def invitee(org: Organisation, email: str | None) -> Account | None:
    """The account behind an address to invite, if there is one; someone who already belongs is refused."""
    org.require_shared()
    account = get_user_by_email(email) if email else None
    role = get_organisation_store().role_in(org.org_id, account.id) if account is not None else None
    if account is not None and role is not None:
        raise Conflict(
            "Already a member of this workspace. An invitation does not change a role: "
            "set_member does, or PUT /orgs/{slug}/members",
            member=account.username,
            role=str(role),
        )
    return account


def invite(
    org: Organisation, body: InvitationIn, user: User, link: Callable[[str], str]
) -> InvitationCreated:
    """Add the account with this email, or make an invitation; ``link`` turns its token into an address."""
    account = invitee(org, body.email)
    if account is not None:
        set_role(org, account, Role(body.role))
        member = MemberOut(username=account.username, email=account.email, role=body.role)
        return InvitationCreated(member=member)
    raw, found = invitations.create(
        org, Role(body.role), created_by=user.id, email=body.email, days=body.expires_in_days
    )
    return InvitationCreated(invitation=_invitation_out(found), link=link(raw))
