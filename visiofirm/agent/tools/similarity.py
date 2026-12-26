"""Tools that find images like another one, or like a text."""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter
from typing_extensions import TypedDict

from visiofirm.agent.tools.answers import image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import IMAGE, PROJECT, parameters


class _Hit(TypedDict):
    path: str
    score: float


_HITS = TypeAdapter[list[_Hit]](list[_Hit])


def find_similar(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.similarity import search

    repo = ctx.project(args, write=True)  # as its route
    image_id = image_id_of(repo, args.text("image")) if args.maybe_text("image") else None
    hits = _HITS.validate_python(
        search([repo.project_id], image_id=image_id, text=args.maybe_text("text"), k=args.integer("k", 10))
    )
    return ToolResult(
        data={"similar": [{"image": Path(h["path"]).name, "score": round(h["score"], 4)} for h in hits]}
    )


def build_similarity_index(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.similarity import embed_project, index_project

    repo = ctx.project(args, write=True)
    if ctx.jobs is None:
        return ToolResult(data=embed_project(repo).report())
    job = index_project(ctx.jobs, repo)
    return ToolResult(data={"job_id": job.id, "hint": "Call wait_job with this id."})


TOOLS: list[Tool] = [
    Tool(
        "find_similar",
        "Images similar to an example image, or matching a text description. Needs the "
        "similarity index (build_similarity_index), and the right to annotate: a viewer is refused.",
        parameters(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            text={"type": "string"},
            k={"type": "integer", "default": 10},
        ),
        find_similar,
    ),
    Tool(
        "build_similarity_index",
        "Compute CLIP embeddings for the project's images (background job).",
        parameters(["project"], project=PROJECT),
        build_similarity_index,
        scope="write",
        unasked=True,
    ),
]
