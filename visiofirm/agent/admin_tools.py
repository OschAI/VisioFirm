"""Administrator tools for agents: the admin console's reads, and its account and sign-up actions.

Listed only to a caller who would pass :func:`visiofirm.admin.require_admin`:
an install administrator, with the admin scope, and -- for an MCP client or
the assistant -- only while "Agents may use admin tokens" is on. A call
from anyone else is refused with the same reason the API gives.
"""

from __future__ import annotations

from typing import get_args

from visiofirm.actor import Via
from visiofirm.admin import set_signup_policy
from visiofirm.agent.tools import JSON, Tool, ToolContext, ToolResult, _confirm, _obj
from visiofirm.days import TZ_HELP
from visiofirm.db.accounts import get_account_store
from visiofirm.domain import SignupMode, UserActionName
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import SignupIn, UserAction
from visiofirm.services import administration

DAYS = {"type": "integer", "minimum": 1, "maximum": 365, "description": "How many days back; default 30."}


def overview(ctx: ToolContext, args: JSON) -> ToolResult:
    days = int(args.get("days") or 30)
    tz = args.get("tz")
    found = administration.overview(ctx.require_jobs(), days, tz).model_dump(mode="json")
    if args.get("org"):
        found["org_usage"] = administration.usage(days, str(args["org"]), tz).model_dump(mode="json")
    return ToolResult(data=found)


def users(ctx: ToolContext, args: JSON) -> ToolResult:
    found = administration.list_users(args.get("search"))
    return ToolResult(data={"users": [u.model_dump(mode="json") for u in found]})


def orgs(ctx: ToolContext, args: JSON) -> ToolResult:
    return ToolResult(data={"organisations": [o.model_dump(mode="json") for o in administration.list_orgs()]})


def projects(ctx: ToolContext, args: JSON) -> ToolResult:
    return ToolResult(data={"projects": [p.model_dump(mode="json") for p in administration.list_projects()]})


def storage(ctx: ToolContext, args: JSON) -> ToolResult:
    return ToolResult(data=administration.storage().model_dump(mode="json"))


def audit(ctx: ToolContext, args: JSON) -> ToolResult:
    entries = administration.audit_entries(
        days=args.get("days"),
        channel=args.get("channel"),
        search=args.get("search"),
        limit=int(args.get("limit") or 50),
    )
    return ToolResult(data={"entries": [e.model_dump(mode="json") for e in entries]})


def set_signup(ctx: ToolContext, args: JSON) -> ToolResult:
    body = SignupIn.model_validate(args)
    policy = set_signup_policy(body.mode, body.require_two_factor)
    return ToolResult(data={"mode": policy.mode, "require_two_factor": policy.require_two_factor})


def user_action(ctx: ToolContext, args: JSON) -> ToolResult:
    account = get_account_store().by_username(str(args["username"]))
    if account is None:
        raise NotFound("No such account", username=args["username"])
    action = UserAction.model_validate({"action": args["action"]})
    if action.action in ("make_admin", "remove_admin") and ctx.user.id == account.id:
        raise ValidationFailed("An agent may not change its own user's administrator role")
    return _confirm(
        args,
        lambda: {"would": action.action, "username": account.username},
        lambda: administration.act_on_user(account.id, action, by=ctx.user.id).model_dump(mode="json"),
        f"{action.action} for an account",
    )


ADMIN_TOOLS: list[Tool] = [
    Tool(
        "admin_overview",
        "Install administrators: accounts, projects, storage, work per day (people vs accepted "
        "predictions), live jobs and what needs attention.",
        _obj(
            days=DAYS,
            org={"type": "string", "description": "Also the work per day of this organisation, by its slug."},
            tz={"type": "string", "description": TZ_HELP},
        ),
        overview,
        admin=True,
    ),
    Tool(
        "admin_users",
        "Install administrators: every account with its role, last sign-in, two-step sign-in and state.",
        _obj(search={"type": "string", "description": "Match username, email or name."}),
        users,
        admin=True,
    ),
    Tool(
        "admin_orgs",
        "Install administrators: every organisation, its owners, members and size.",
        _obj(),
        orgs,
        admin=True,
    ),
    Tool(
        "admin_projects",
        "Install administrators: every project's name, organisation, type and size (not its data).",
        _obj(),
        projects,
        admin=True,
    ),
    Tool(
        "admin_storage",
        "Install administrators: disk use per organisation and project.",
        _obj(),
        storage,
        admin=True,
    ),
    Tool(
        "admin_audit",
        "Install administrators: the audit trail, newest first -- invitations, members, sign-ups, "
        "administrators, tokens, policy, projects moved or deleted -- with the channel each came through.",
        _obj(
            days=DAYS,
            channel={"type": "string", "enum": list(get_args(Via))},
            search={"type": "string", "description": "Match the action, the target or the username."},
            limit={"type": "integer", "minimum": 1, "maximum": 1000},
        ),
        audit,
        admin=True,
    ),
    Tool(
        "admin_set_signup",
        "Install administrators: who may sign up (open, invite, closed) and whether two-step sign-in is "
        "required; left out, that rule stays as it is.",
        _obj(
            ["mode"],
            mode={"type": "string", "enum": list(get_args(SignupMode))},
            require_two_factor={"type": "boolean"},
        ),
        set_signup,
        scope="write",
        admin=True,
    ),
    Tool(
        "admin_user_action",
        "Install administrators: disable or enable an account, reset its two-step sign-in, make or remove "
        "an administrator, or sign it out everywhere.",
        _obj(
            ["username", "action"],
            username={"type": "string"},
            action={"type": "string", "enum": list(get_args(UserActionName))},
        ),
        user_action,
        scope="write",
        destructive=True,
        admin=True,
    ),
]
