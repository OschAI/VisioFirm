"""The open-vocabulary detector on one image."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import as_json, brief, photograph
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import DETECTION, IMAGE, PROJECT, TASK, parameters
from visiofirm.core import actor
from visiofirm.domain import Annotation

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository


_PROMPTS = TypeAdapter[dict[str, str]](dict[str, str])


def detect(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals
    from visiofirm.storage import local_path

    save = args.flag("save_as_predictions")
    repo = ctx.project(args, write=True)  # as its route: running a detector is an annotator's
    record = photograph(repo, args.text("image"))
    image_id = record.image_id
    found = detect_on(repo, local_path(record.path), args)
    model_used = found[0].origin if found else None
    saved = 0
    if save:
        to_store = found
        if actor.current().kind == "agent":
            # The agent chose to keep them: credit its session, so its work can
            # be found, reviewed and undone together. The model is in the reply.
            to_store = [replace(a, origin=None) for a in found]
        saved, _ = proposals.put_predictions(
            repo,
            image_id,
            to_store,
            run_model=(model_used or "").split(":", 1)[-1] or None,
            run_parameters=as_json(
                {
                    "tool": "detect",
                    "prompt": args.maybe_text("prompt"),
                    "classes": args.maybe_texts("classes"),
                    "prompt_map": args.maybe("prompt_map", _PROMPTS),
                    "box_threshold": args.maybe_number("box_threshold"),
                    "mode": (args.maybe_text("mode") or "zero-shot"),
                    "model": (args.maybe_text("model") or "tiny"),
                }
            ),
        )
    return ToolResult(
        data={
            "image": args.text("image"),
            "model": model_used,
            "detections": [brief(a) for a in found],
            "saved_as_predictions": saved,
        }
    )


def detect_on(repo: ProjectRepository, path: str, args: Arguments) -> list[Annotation]:
    """The detector on one picture, prompted as the ``detect`` tool documents."""
    from visiofirm.schemas.assists import DetectRequest
    from visiofirm.schemas.predictions import PreannotateRequest
    from visiofirm.services.detect import detect as run_detect
    from visiofirm.services.preannotate.prompting import prompting

    request = DetectRequest.model_validate(args.only(*DETECTION))
    plan = prompting(
        repo.classes.names(), only=request.classes, prompt_map=request.prompt_map, prompt=request.prompt
    )
    return run_detect(
        path,
        repo.tasks.current().type,
        plan,
        PreannotateRequest.model_validate(
            request.model_dump(include={"mode", "model", "box_threshold", "device"})
        ),
    )


TOOLS: list[Tool] = [
    Tool(
        "detect",
        "Run the open-vocabulary detector on one image now with any prompt and return the boxes. "
        "Nothing is saved unless save_as_predictions. Use it to tune prompts and thresholds before a batch run. "
        "The first call after a while loads the model and can take a minute. Needs the right to annotate, also "
        "when nothing is saved: a viewer is refused.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image=IMAGE,
            **DETECTION,
            task=TASK,
            save_as_predictions={"type": "boolean"},
        ),
        detect,
        unasked=True,
        keeps_with="save_as_predictions",
    ),
]
