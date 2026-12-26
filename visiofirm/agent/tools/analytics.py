"""Tools for how a project is going: class balance, analytics and active time."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import PROJECT, TASK, parameters
from visiofirm.core.days import TZ_HELP
from visiofirm.schemas.analytics import TimeReport
from visiofirm.services.analytics import report, table, time_spent


def class_balance(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.class_balance import class_balance as compute

    return ToolResult(data=compute(ctx.project(args)).model_dump(mode="json"))


def project_analytics(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    from_date = None
    to_date = None
    if args.maybe_text("from"):
        from datetime import date

        from_date = date.fromisoformat(args.text("from"))
    if args.maybe_text("to"):
        from datetime import date

        to_date = date.fromisoformat(args.text("to"))
    data = report.project_analytics(
        repo, from_date=from_date, to_date=to_date, days=args.integer("days", 30), tz=args.maybe_text("tz")
    )
    if args.maybe_text("format") == "csv":
        csv_text = table.analytics_csv(data)
        return ToolResult(text=csv_text, data={"csv": csv_text})
    return ToolResult(data=data.model_dump(mode="json"))


def log_time(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = TimeReport.model_validate({"seconds": args.get("seconds")})
    recorded = time_spent.log_time(repo, args.text("image"), ctx.user.id, body.seconds)
    return ToolResult(data=recorded.model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "class_balance",
        "Is the dataset balanced? Per class: accepted annotations, images (frames for video) carrying it, "
        "pending suggestions, share, size spread (COCO small/medium/large), and for video frames and tracks; "
        "then the imbalance ratio (largest/smallest class), the under-represented classes, objects per image, "
        "unlabelled images, and suggested next steps. Use it to answer questions about the label distribution. "
        "In a project of several tasks it is one task's: the first, or the one named.",
        parameters(["project"], project=PROJECT, task=TASK),
        class_balance,
    ),
    Tool(
        "project_analytics",
        "A project's analytics for a period: per person (images, objects, active time per image, "
        "review and suggestion accept/reject rates, agreement and accuracy) and per day (throughput, "
        "active time, accepted/rejected suggestions). format=csv returns the tables as CSV.",
        {
            "type": "object",
            "properties": {
                "project": PROJECT,
                "from": {"type": "string", "description": "First day, YYYY-MM-DD."},
                "to": {"type": "string", "description": "Last day, YYYY-MM-DD, inclusive."},
                "days": {"type": "integer", "minimum": 1, "maximum": 3660, "default": 30},
                "tz": {"type": "string", "description": TZ_HELP},
                "format": {"type": "string", "enum": ["json", "csv"], "default": "json"},
            },
            "required": ["project"],
            "additionalProperties": False,
        },
        project_analytics,
    ),
    Tool(
        "log_time",
        "Report active seconds spent on one image visit (idle gaps above a minute are left out).",
        parameters(
            ["project", "image", "seconds"],
            project=PROJECT,
            image={"type": "string", "description": "Image filename within the project."},
            seconds={"type": "number", "minimum": 0.01},
        ),
        log_time,
        scope="write",
        unasked=True,
    ),
]
