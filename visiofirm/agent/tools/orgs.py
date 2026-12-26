"""Agent tools for organisations: who belongs to them, and invitations.

Each change goes through the service that the API uses, so it needs what the API
needs (an owner, and the admin scope on a token), and shows what it would do
until it is confirmed. Invitation links are a person's: the tool invites one named
address, and its answer carries neither the link nor its token.
"""

from __future__ import annotations

from typing import Literal

from pydantic import TypeAdapter

from visiofirm.agent.switch import org_enabled, require_enabled
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import parameters
from visiofirm.core.actor import current
from visiofirm.db.organisations import Organisation, Role, get_organisation_store
from visiofirm.db.users import Account
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.organisations import InvitationIn, OrganisationCreate
from visiofirm.services import organisations

_ROLE = TypeAdapter[Literal["owner", "editor", "viewer"]](Literal["owner", "editor", "viewer"])

ORG = {"type": "string", "description": "Workspace slug, as list_orgs returns it."}
ROLE = {
    "type": "string",
    "enum": ["owner", "editor", "viewer"],
    "description": "owner manages members and projects, editor annotates, viewer only looks.",
}
NO_LINK = (
    "Agents are not given invitation links, and VisioFirm sends no email. An owner who wants to pass one on "
    "invites the address under Settings > Workspaces, which shows the link to copy."
)
MEMBER = {"type": "string", "description": "Username or email of an existing account."}


def _organisation(ctx: ToolContext, args: Arguments, *, administer: bool) -> Organisation:
    """The workspace the call names, if the caller belongs to it (or owns it) and it lets agents in."""
    org = organisations.require_role(args.text("org"), ctx.user.id, administer=administer)
    require_enabled(org.org_id)
    return org


def list_orgs(ctx: ToolContext, args: Arguments) -> ToolResult:
    accounts = get_organisation_store()
    if not args.maybe_text("org"):
        found = organisations.list_organisations(ctx.user)
        ids = {org.slug: org.org_id for org, _role in accounts.organisations_for(ctx.user.id)}
        return ToolResult(
            data={"orgs": [org.model_dump(mode="json") for org in found if org_enabled(ids[org.slug])]}
        )
    org = _organisation(ctx, args, administer=False)
    details: JSON = {
        "org": org.slug,
        "name": org.name,
        "members": [m.model_dump(mode="json") for m in organisations.list_members(org)],
    }
    role = accounts.role_in(org.org_id, ctx.user.id)
    who = current()
    managing = role is not None and role.can_administer and who.allows("admin") and who.projects is None
    if managing and not org.personal:
        pending = organisations.list_invitations(org)
        details["invitations"] = [item.model_dump(mode="json") for item in pending]
    return ToolResult(data=details)


def create_org(ctx: ToolContext, args: Arguments) -> ToolResult:
    made = organisations.create_organisation(OrganisationCreate(name=args.text("name")).name, ctx.user)
    return ToolResult(data=made.model_dump(mode="json"))


def _account(named: str) -> Account:
    return organisations.account_named(named, "No such account; invite_member invites an address")


def set_member(ctx: ToolContext, args: Arguments) -> ToolResult:
    org = _organisation(ctx, args, administer=True)
    role = Role(args.read("role", _ROLE))
    account = _account(args.text("member"))

    def preview() -> JSON:
        now = get_organisation_store().check_change(org.org_id, account.id, role)
        return {
            "org": org.slug,
            "member": account.username,
            "role": str(now) if now else None,
            "would_be": str(role),
        }

    def act() -> JSON:
        organisations.set_role(org, account, role)
        return {"org": org.slug, "username": account.username, "email": account.email, "role": str(role)}

    return confirm(args, preview, act, "add a member or change their role")


def remove_member(ctx: ToolContext, args: Arguments) -> ToolResult:
    org = _organisation(ctx, args, administer=True)
    account = _account(args.text("member"))

    def preview() -> JSON:
        role = get_organisation_store().check_change(org.org_id, account.id, None)
        return {"org": org.slug, "would_remove": {"member": account.username, "role": str(role)}}

    def act() -> JSON:
        organisations.remove_member(org, account)
        return {"org": org.slug, "removed": account.username}

    return confirm(args, preview, act, "remove a member")


def invite_member(ctx: ToolContext, args: Arguments) -> ToolResult:
    org = _organisation(ctx, args, administer=True)
    body = InvitationIn.model_validate(args.without("org", "confirm"))
    if not body.email:
        raise ValidationFailed(
            "Name the email address to invite; an open invitation link is made by a person, in the "
            "workspace's page or through the API"
        )

    def preview() -> JSON:
        existing = organisations.invitee(org, body.email)
        return {
            "org": org.slug,
            "email": body.email,
            "role": body.role,
            "would": "add this existing account at once"
            if existing is not None
            else f"make an invitation for this address, good for {body.expires_in_days} days",
        }

    def act() -> JSON:
        made = organisations.invite(org, body, ctx.user, str)
        out = made.model_dump(mode="json", exclude_none=True, exclude={"link"})
        if made.invitation is not None:
            out["note"] = NO_LINK
        return out

    return confirm(args, preview, act, "invite someone into a workspace")


def cancel_invitation(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.accounts import invitations

    org = _organisation(ctx, args, administer=True)
    invitation_id = args.integer("invitation_id")

    def preview() -> JSON:
        found = next((i for i in invitations.pending(org.org_id) if i.id == invitation_id), None)
        if found is None:
            raise NotFound("No such pending invitation", invitation_id=invitation_id)
        return {
            "org": org.slug,
            "would_cancel": {"id": found.id, "email": found.email, "role": str(found.role)},
        }

    def act() -> JSON:
        invitations.cancel(org.org_id, invitation_id)
        return {"org": org.slug, "cancelled": invitation_id}

    return confirm(args, preview, act, "cancel an invitation")


TOOLS: list[Tool] = [
    Tool(
        "list_orgs",
        "The workspaces you belong to, with your role; with org, that one's members and, for its "
        "owners, the invitations still pending. A token limited to some projects lists their workspaces only.",
        parameters(org=ORG),
        list_orgs,
    ),
    Tool(
        "create_org",
        "Create a workspace to share projects in; you become its owner.",
        parameters(["name"], name={"type": "string"}),
        create_org,
        scope="write",
        unasked=True,
    ),
    Tool(
        "set_member",
        "Add an existing account to a workspace, or change a member's role. Owners only.",
        parameters(["org", "member", "role"], org=ORG, member=MEMBER, role=ROLE),
        set_member,
        scope="write",
        destructive=True,
    ),
    Tool(
        "remove_member",
        "Remove a member from a workspace: they lose its projects, which stay. Owners only.",
        parameters(["org", "member"], org=ORG, member=MEMBER),
        remove_member,
        scope="write",
        destructive=True,
    ),
    Tool(
        "invite_member",
        "Invite an email address into a workspace. An address that has an account is added at once; any "
        "other gets an invitation, whose link a person copies from the workspace's page. Owners only.",
        parameters(
            ["org", "email"],
            org=ORG,
            email={"type": "string"},
            role={**ROLE, "default": "editor"},
            expires_in_days={"type": "integer", "minimum": 1, "maximum": 90, "default": 7},
        ),
        invite_member,
        scope="write",
        destructive=True,
    ),
    Tool(
        "cancel_invitation",
        "Cancel a pending invitation (its id is in list_orgs with org). Owners only.",
        parameters(["org", "invitation_id"], org=ORG, invitation_id={"type": "integer"}),
        cancel_invitation,
        scope="write",
        destructive=True,
    ),
]
