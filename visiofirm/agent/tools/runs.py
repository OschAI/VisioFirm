"""Agent tools for the model loop: model runs, evaluation and uncertainty ordering."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.db import runs as stored_runs
from visiofirm.schemas.runs import EvaluationRequest
from visiofirm.services import runs, uncertainty
from visiofirm.services.evaluation import stored

RUN_ID = {"type": "string", "description": "Model run id, as list_runs returns it."}
ORDER = {
    "type": "string",
    "enum": list(uncertainty.ORDERS),
    "description": "least_confident, margin or no_predictions_above.",
}


def list_runs(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = runs.list_runs(
        repo,
        task=args.maybe_text("task"),
        kind=args.maybe_text("kind"),
        limit=args.integer("limit", 100),
    )
    return ToolResult(data={"runs": [run.model_dump(mode="json") for run in found]})


def get_run(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = stored_runs.get_run(repo.project_scope, args.text("run_id"))
    return ToolResult(data={"run": found.model_dump(mode="json")})


def evaluate_run(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = EvaluationRequest.model_validate(
        args.only("task", "baseline_run_id", "iou_threshold", "confidence_threshold")
    )
    made = stored.evaluate_and_store(repo, args.text("run_id"), body, user_id=ctx.user.id)
    return ToolResult(data={"evaluation": made.model_dump(mode="json")})


def list_evaluations(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = stored.list_evaluations(repo, run_id=args.maybe_text("run_id"), limit=args.integer("limit", 50))
    return ToolResult(data={"evaluations": [item.model_dump(mode="json") for item in found]})


def get_evaluation(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = stored.get_evaluation(repo, args.integer("evaluation_id"))
    return ToolResult(data={"evaluation": found.model_dump(mode="json")})


def uncertain_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = uncertainty.list_uncertain(
        repo,
        order=(args.maybe_text("order") or "least_confident"),
        threshold=args.number("threshold", 0.5),
        run_id=args.maybe_text("run_id"),
        task=args.maybe_text("task"),
        limit=args.integer("limit", 50),
        offset=args.integer("offset", 0),
    )
    return ToolResult(data=found.model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "list_runs",
        "Model runs of a project, newest first: model, version, parameters, who, when and counts. "
        "Every pre-annotation, detection, tracker, agent and import write has one.",
        parameters(
            ["project"],
            project=PROJECT,
            task={"type": "string", "description": "Only this task's runs."},
            kind={
                "type": "string",
                "description": "Only this kind: preannotate, detect, track, agent, import, manual.",
            },
            limit={"type": "integer", "default": 100},
        ),
        list_runs,
    ),
    Tool(
        "get_run",
        "One model run by id, with its parameters and counts.",
        parameters(["project", "run_id"], project=PROJECT, run_id=RUN_ID),
        get_run,
    ),
    Tool(
        "evaluate_run",
        "Evaluate a model run against the Final (human) annotations: per task, per-class precision, "
        "recall, F1, AP, mAP@.5 and mAP@.5:.95, confusion matrix, per-image FP/FN counts, and for OCR "
        "detection F1, CER, WER and per-language accuracy. without_predictions: measured images the run says nothing "
        "about; if it did not go over them, their objects still count as missed. Pass baseline_run_id to evaluate two runs side by side.",
        parameters(
            ["project", "run_id"],
            project=PROJECT,
            run_id=RUN_ID,
            task={"type": "string", "description": "Evaluate only this task."},
            baseline_run_id={"type": "string", "description": "Second run to evaluate side by side."},
            iou_threshold={"type": "number", "default": 0.5, "minimum": 0.05, "maximum": 0.95},
            confidence_threshold={"type": "number", "default": 0.0, "minimum": 0, "maximum": 1},
        ),
        evaluate_run,
        scope="write",
        unasked=True,
    ),
    Tool(
        "list_evaluations",
        "Stored evaluations of a project's model runs, newest first.",
        parameters(
            ["project"],
            project=PROJECT,
            run_id=RUN_ID,
            limit={"type": "integer", "default": 50},
        ),
        list_evaluations,
    ),
    Tool(
        "get_evaluation",
        "One stored evaluation by id, with its run and optional baseline results.",
        parameters(["project", "evaluation_id"], project=PROJECT, evaluation_id={"type": "integer"}),
        get_evaluation,
    ),
    Tool(
        "uncertain_images",
        "Active-learning lite: images ordered by uncertainty — least_confident (lowest top suggestion "
        "confidence), margin (top minus next distinct confidence) or no_predictions_above a threshold.",
        parameters(
            ["project"],
            project=PROJECT,
            order=ORDER,
            threshold={"type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
            run_id={"type": "string", "description": "Only this run's suggestions."},
            task={"type": "string", "description": "Only this task's suggestions."},
            limit={"type": "integer", "default": 50},
            offset={"type": "integer", "default": 0},
        ),
        uncertain_images,
    ),
]
