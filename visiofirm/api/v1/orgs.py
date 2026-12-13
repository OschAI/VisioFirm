"""Organisations: the workspaces that own projects, and who belongs to them.

A single-user install never needs these routes -- signing in and creating a
project puts it in a personal workspace automatically. They exist so a team
can share one deployment without sharing one login.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from visiofirm.actor import require_scope
from visiofirm.api.deps import Accounts, CurrentUser
from visiofirm.db.accounts import Role
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.models.user import get_user_by_email, get_user_by_username
from visiofirm.schemas import MemberOut, MemberUpsert, OrganisationCreate, OrganisationOut

router = APIRouter(prefix="/orgs", tags=["organisations"])


def _require_role(accounts: Accounts, slug: str, user_id: int, *, administer: bool = False) -> int:
    org = accounts.organisation_by_slug(slug)
    role = accounts.role_in(org.org_id, user_id)
    if role is None:
        # Same answer a non-existent slug gets: membership is not discoverable.
        raise NotFound("Organisation not found", org=slug)
    if administer:
        if not role.can_administer:
            raise AuthorizationFailed("Only an owner can change membership", role=str(role))
        require_scope("admin")
    return org.org_id


@router.get("", response_model=list[OrganisationOut], summary="Workspaces you belong to")
async def list_organisations(user: CurrentUser, accounts: Accounts) -> list[OrganisationOut]:
    # Touching the personal workspace here creates it on first sign-in, so the
    # list is never empty and project creation always has somewhere to go.
    accounts.personal_organisation(user.id, user.username)
    return [
        OrganisationOut(slug=org.slug, name=org.name, personal=org.personal, role=str(role))
        for org, role in accounts.organisations_for(user.id)
    ]


@router.post(
    "",
    response_model=OrganisationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shared workspace",
)
async def create_organisation(
    body: OrganisationCreate, user: CurrentUser, accounts: Accounts
) -> OrganisationOut:
    require_scope("write")
    org = accounts.create_organisation(body.name, owner_id=user.id)
    return OrganisationOut(slug=org.slug, name=org.name, personal=False, role=str(Role.OWNER))


@router.get("/{slug}/members", response_model=list[MemberOut], summary="List members")
async def list_members(slug: str, user: CurrentUser, accounts: Accounts) -> list[MemberOut]:
    org_id = _require_role(accounts, slug, user.id)
    return [MemberOut(username=m.username, email=m.email, role=str(m.role)) for m in accounts.members(org_id)]


@router.put("/{slug}/members", response_model=MemberOut, summary="Invite or re-role a member")
async def upsert_member(slug: str, body: MemberUpsert, user: CurrentUser, accounts: Accounts) -> MemberOut:
    org_id = _require_role(accounts, slug, user.id, administer=True)
    account = get_user_by_username(body.username) or get_user_by_email(body.username)
    if account is None:
        raise NotFound("No such account", username=body.username)
    accounts.add_member(org_id, account.id, Role(body.role))
    return MemberOut(username=account.username, email=account.email, role=body.role)


@router.delete(
    "/{slug}/members/{username}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a member"
)
async def remove_member(slug: str, username: str, user: CurrentUser, accounts: Accounts) -> None:
    org = accounts.organisation_by_slug(slug)
    if org.personal:
        raise ValidationFailed("A personal workspace has exactly one member", org=slug)
    org_id = _require_role(accounts, slug, user.id, administer=True)
    account = get_user_by_username(username) or get_user_by_email(username)
    if account is None:
        raise NotFound("No such account", username=username)
    accounts.remove_member(org_id, account.id)
