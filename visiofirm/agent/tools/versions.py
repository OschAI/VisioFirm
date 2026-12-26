"""Tools for dataset versions, and for undoing what a session did."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.errors import NotFound, ValidationFailed


def commit(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions import committing
    from visiofirm.services.versions.policy import require_commit, write_to
    from visiofirm.services.versions.refs import MAIN

    branch = args.maybe_text("branch") or MAIN
    repo = ctx.project(args, write=True, action=write_to(branch))
    require_commit(repo, branch, ctx.user.id)
    made = committing.commit(repo, args.text("message"), branch=branch, allow_empty=args.flag("allow_empty"))
    return ToolResult(data=made.as_dict())


def list_commits(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions import lineage, reading
    from visiofirm.services.versions.refs import MAIN, list_refs

    repo = ctx.project(args)
    refs = list_refs(repo)
    ref = args.maybe_text("ref") or MAIN
    branches = {MAIN, *(r.name for r in refs if r.kind == "branch")}
    return ToolResult(
        data={
            "commits": [
                c.as_dict()
                for c in lineage.log(repo, args.maybe_text("ref"), limit=args.integer("limit", 20))
            ],
            "refs": [r.as_dict() for r in refs],
            # A tag or a commit is settled; a branch may hold work no version has yet.
            "uncommitted_images": reading.uncommitted(repo, ref) if ref in branches else None,
        }
    )


def diff_versions(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions import comparing
    from visiofirm.services.versions.refs import EMPTY_REF, head

    repo = ctx.project(args)
    start = args.maybe_text("from") or head(repo) or EMPTY_REF
    return ToolResult(
        data=comparing.diff(repo, start, args.maybe_text("to"), detail_limit=args.integer("limit", 20))
    )


def create_tag(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions import policy

    repo = ctx.project(args, write=True)
    made = policy.create_tag(
        repo, args.text("name"), args.maybe_text("ref"), protected=args.flag("protected")
    )
    return ToolResult(data=made.as_dict())


def undo_my_session(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating.undoing import undo_session

    session_id = ctx.session_id
    if not session_id:
        raise ValidationFailed("There is no agent session to undo")
    repo = ctx.project(args, write=True)
    return confirm(
        args,
        lambda: undo_session(repo, session_id, dry_run=True),
        lambda: undo_session(repo, session_id),
        "undo everything this session changed",
        rehearsed=False,
    )


def delete_tag(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions.policy import require_tag_change
    from visiofirm.services.versions.refs import delete_ref, list_refs

    repo = ctx.project(args, write=True, action="settings", annotates=False)
    name = args.text("name")

    def act() -> JSON:
        require_tag_change(repo, name)
        delete_ref(repo, name, "tag")
        return {"deleted_tag": name}

    found = next((r.as_dict() for r in list_refs(repo) if r.name == name and r.kind == "tag"), None)
    if found is None:
        raise NotFound("Tag not found", name=name)
    return confirm(args, lambda: {"would_delete_tag": found}, act, f"delete tag {name}")


TOOLS: list[Tool] = [
    Tool(
        "commit",
        "Snapshot the current annotations as a dataset version.",
        parameters(
            ["project", "message"],
            project=PROJECT,
            message={"type": "string"},
            branch={"type": "string"},
            allow_empty={"type": "boolean", "description": "Commit even when nothing changed."},
        ),
        commit,
        scope="write",
        unasked=True,
    ),
    Tool(
        "list_commits",
        "Dataset version history, branches and tags, and how many images changed since the last version.",
        parameters(["project"], project=PROJECT, ref={"type": "string"}, limit={"type": "integer"}),
        list_commits,
    ),
    Tool(
        "diff_versions",
        "What changed between two versions (default: last commit vs now): boxes added, "
        "removed, relabelled, moved.",
        parameters(
            ["project"],
            project=PROJECT,
            **{"from": {"type": "string"}, "to": {"type": "string"}},
            limit={"type": "integer"},
        ),
        diff_versions,
    ),
    Tool(
        "create_tag",
        "Name a version (e.g. v3-train) so it can be exported reproducibly.",
        parameters(
            ["project", "name"],
            project=PROJECT,
            name={"type": "string"},
            ref={"type": "string"},
            protected={
                "type": "boolean",
                "description": "Nobody can move or delete it; refused where the server has no protected tags.",
            },
        ),
        create_tag,
        scope="write",
        unasked=True,
    ),
    Tool(
        "undo_my_session",
        "Restore every image this agent session changed in a project.",
        parameters(["project"], project=PROJECT),
        undo_my_session,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_tag",
        "Delete a version tag (the commit stays).",
        parameters(["project", "name"], project=PROJECT, name={"type": "string"}),
        delete_tag,
        scope="write",
        destructive=True,
    ),
]
