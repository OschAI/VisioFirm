"""Agent tools for organisations: who belongs to them, and invitations.

Each change goes through the API's own functions, so it needs what the API
needs (an owner, and the admin scope on a token), and shows what it would do
until it is confirmed. Invitation links are a person's: the tool invites one named
address, and its answer carries neither the link nor its token.
"""

from __future__ import annotations

from visiofirm.actor import current
from visiofirm.agent.switch import org_enabled, require_enabled
from visiofirm.agent.tools import JSON, Tool, ToolContext, ToolResult, _confirm, _obj
from visiofirm.db.accounts import Account, Organisation, Role, get_account_store
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.models.user import get_user_by_email, get_user_by_username
from visiofirm.schemas import InvitationIn, MemberUpsert, OrganisationCreate

ORG = {"type": "string", "description": "Organisation slug, as list_orgs returns it."}
ROLE = {
    "type": "string",
    "enum": ["owner", "editor", "viewer"],
    "description": "owner manages members and projects, editor annotates, viewer only looks.",
}
NO_LINK = (
    "Agents are not given invitation links, and VisioFirm sends no email. An owner who wants to pass one on "
    "invites the address under Settings > Organisations, which shows the link to copy."
)
MEMBER = {"type": "string", "description": "Username or email of an existing account."}


def _organisation(ctx: ToolContext, args: JSON, *, administer: bool) -> Organisation:
    """The organisation the call names, if the caller belongs to it (or owns it) and it lets agents in."""
    from visiofirm.api.v1.orgs import require_role

    org = require_role(get_account_store(), str(args["org"]), ctx.user.id, administer=administer)
    require_enabled(org.org_id)
    return org


def list_orgs(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1 import orgs

    accounts = get_account_store()
    if not args.get("org"):
        found = orgs.list_organisations(ctx.user, accounts)
        ids = {org.slug: org.org_id for org, _role in accounts.organisations_for(ctx.user.id)}
        return ToolResult(
            data={"orgs": [org.model_dump(mode="json") for org in found if org_enabled(ids[org.slug])]}
        )
    org = _organisation(ctx, args, administer=False)
    details: JSON = {
        "org": org.slug,
        "name": org.name,
        "members": [m.model_dump(mode="json") for m in orgs.list_members(org.slug, ctx.user, accounts)],
    }
    role = accounts.role_in(org.org_id, ctx.user.id)
    who = current()
    managing = role is not None and role.can_administer and who.allows("admin") and who.projects is None
    if managing and not org.personal:
        pending = orgs.list_invitations(org.slug, ctx.user, accounts)
        details["invitations"] = [item.model_dump(mode="json") for item in pending]
    return ToolResult(data=details)


def create_org(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.orgs import create_organisation

    made = create_organisation(OrganisationCreate(name=args["name"]), ctx.user, get_account_store())
    return ToolResult(data=made.model_dump(mode="json"))


def _account(named: str) -> Account:
    account = get_user_by_username(named) or get_user_by_email(named)
    if account is None:
        raise NotFound("No such account; invite_member invites an address", member=named)
    return account


def set_member(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.orgs import check_member, upsert_member

    org = _organisation(ctx, args, administer=True)
    body = MemberUpsert(username=args["member"], role=args["role"])

    def preview() -> JSON:
        account = _account(body.username)
        now = check_member(get_account_store(), org, account, Role(body.role))
        return {
            "org": org.slug,
            "member": account.username,
            "role": str(now) if now else None,
            "would_be": body.role,
        }

    def act() -> JSON:
        return {
            "org": org.slug,
            **upsert_member(org.slug, body, ctx.user, get_account_store()).model_dump(mode="json"),
        }

    return _confirm(args, preview, act, "add a member or change their role")


def remove_member(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.orgs import check_member
    from visiofirm.api.v1.orgs import remove_member as remove

    org = _organisation(ctx, args, administer=True)
    account = _account(str(args["member"]))

    def preview() -> JSON:
        role = check_member(get_account_store(), org, account, None)
        return {"org": org.slug, "would_remove": {"member": account.username, "role": str(role)}}

    def act() -> JSON:
        remove(org.slug, account.username, ctx.user, get_account_store())
        return {"org": org.slug, "removed": account.username}

    return _confirm(args, preview, act, "remove a member")


def invite_member(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.orgs import invite_to, invitee

    org = _organisation(ctx, args, administer=True)
    body = InvitationIn.model_validate({k: v for k, v in args.items() if k not in ("org", "confirm")})
    if not body.email:
        raise ValidationFailed(
            "Name the email address to invite; an open invitation link is made by a person, in the "
            "organisation's page or through the API"
        )

    def preview() -> JSON:
        existing = invitee(get_account_store(), org, body.email)
        return {
            "org": org.slug,
            "email": body.email,
            "role": body.role,
            "would": "add this existing account at once"
            if existing is not None
            else f"make an invitation for this address, good for {body.expires_in_days} days",
        }

    def act() -> JSON:
        made = invite_to(org.slug, body, ctx.user, get_account_store(), str)
        out = made.model_dump(mode="json", exclude_none=True, exclude={"link"})
        if made.invitation is not None:
            out["note"] = NO_LINK
        return out

    return _confirm(args, preview, act, "invite someone into an organisation")


def cancel_invitation(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import invitations
    from visiofirm.api.v1.orgs import cancel_invitation as cancel

    org = _organisation(ctx, args, administer=True)
    invitation_id = int(args["invitation_id"])

    def preview() -> JSON:
        found = next((i for i in invitations.pending(org.org_id) if i.id == invitation_id), None)
        if found is None:
            raise NotFound("No such pending invitation", invitation_id=invitation_id)
        return {
            "org": org.slug,
            "would_cancel": {"id": found.id, "email": found.email, "role": str(found.role)},
        }

    def act() -> JSON:
        cancel(org.slug, invitation_id, ctx.user, get_account_store())
        return {"org": org.slug, "cancelled": invitation_id}

    return _confirm(args, preview, act, "cancel an invitation")


ORG_TOOLS: list[Tool] = [
    Tool(
        "list_orgs",
        "The organisations you belong to, with your role; with org, that one's members and, for its "
        "owners, the invitations still pending. A token limited to some projects lists their organisations only.",
        _obj(org=ORG),
        list_orgs,
    ),
    Tool(
        "create_org",
        "Create an organisation to share projects in; you become its owner.",
        _obj(["name"], name={"type": "string"}),
        create_org,
        scope="write",
    ),
    Tool(
        "set_member",
        "Add an existing account to an organisation, or change a member's role. Owners only.",
        _obj(["org", "member", "role"], org=ORG, member=MEMBER, role=ROLE),
        set_member,
        scope="write",
        destructive=True,
    ),
    Tool(
        "remove_member",
        "Remove a member from an organisation: they lose its projects, which stay. Owners only.",
        _obj(["org", "member"], org=ORG, member=MEMBER),
        remove_member,
        scope="write",
        destructive=True,
    ),
    Tool(
        "invite_member",
        "Invite an email address into an organisation. An address that has an account is added at once; any "
        "other gets an invitation, whose link a person copies from the organisation's page. Owners only.",
        _obj(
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
        _obj(["org", "invitation_id"], org=ORG, invitation_id={"type": "integer"}),
        cancel_invitation,
        scope="write",
        destructive=True,
    ),
]
