"""Tools for the caller's background jobs."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import parameters


def wait_job(ctx: ToolContext, args: Arguments) -> ToolResult:
    import time

    from visiofirm.services.jobs import JobState

    jobs = ctx.require_jobs()
    deadline = time.monotonic() + min(args.number("timeout", 60), 600)
    job = jobs.own(args.text("job_id"), ctx.user.id)
    while not JobState(job.state).is_final and time.monotonic() < deadline:
        time.sleep(0.5)
        job = jobs.get(args.text("job_id"))
    return ToolResult(data=job.snapshot())


def list_jobs(ctx: ToolContext, args: Arguments) -> ToolResult:
    jobs = ctx.require_jobs()
    return ToolResult(data={"jobs": [job.snapshot() for job in jobs.active_for(ctx.user.id)]})


def cancel_job(ctx: ToolContext, args: Arguments) -> ToolResult:
    jobs = ctx.require_jobs()
    jobs.own(args.text("job_id"), ctx.user.id)
    jobs.cancel(args.text("job_id"))
    return ToolResult(data=jobs.get(args.text("job_id")).snapshot())


TOOLS: list[Tool] = [
    Tool(
        "wait_job",
        "Wait for a background job to finish (up to timeout seconds) and return its status: state, "
        "progress, counts (done of total images or frames), eta_s while it runs, and on failure an "
        "error_code ('cuda_oom' means retry with device 'cpu') and an incident id to quote.",
        parameters(["job_id"], job_id={"type": "string"}, timeout={"type": "number", "default": 60}),
        wait_job,
    ),
    Tool("list_jobs", "Your background jobs still running or queued.", parameters(), list_jobs),
    Tool(
        "cancel_job",
        "Cancel one of your background jobs.",
        parameters(["job_id"], job_id={"type": "string"}),
        cancel_job,
        scope="write",
        unasked=False,
    ),
]
