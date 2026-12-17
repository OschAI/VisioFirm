"""Agent tools for the model loop: prediction runs, evaluation and uncertainty ordering."""

from __future__ import annotations

from visiofirm.agent.tools import JSON, PROJECT, Tool, ToolContext, ToolResult, _obj
from visiofirm.schemas import EvaluationRequest
from visiofirm.services import evaluation, runs, uncertainty

RUN_ID = {"type": "string", "description": "Prediction run id, as list_runs returns it."}
ORDER = {
    "type": "string",
    "enum": list(uncertainty.ORDERS),
    "description": "least_confident, margin or no_predictions_above.",
}


def list_runs(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = runs.list_runs(
        repo,
        task=args.get("task"),
        kind=args.get("kind"),
        limit=int(args.get("limit", 100)),
    )
    return ToolResult(data={"runs": [run.model_dump(mode="json") for run in found]})


def get_run(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = runs.get_run(repo, str(args["run_id"]))
    return ToolResult(data={"run": found.model_dump(mode="json")})


def evaluate_run(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = EvaluationRequest.model_validate(
        {
            key: args[key]
            for key in ("task", "baseline_run_id", "iou_threshold", "confidence_threshold")
            if key in args
        }
    )
    made = evaluation.evaluate_and_store(repo, str(args["run_id"]), body, user_id=ctx.user.id)
    return ToolResult(data={"evaluation": made.model_dump(mode="json")})


def list_evaluations(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = evaluation.list_evaluations(repo, run_id=args.get("run_id"), limit=int(args.get("limit", 50)))
    return ToolResult(data={"evaluations": [item.model_dump(mode="json") for item in found]})


def get_evaluation(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = evaluation.get_evaluation(repo, int(args["evaluation_id"]))
    return ToolResult(data={"evaluation": found.model_dump(mode="json")})


def uncertain_images(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = uncertainty.list_uncertain(
        repo,
        order=args.get("order", "least_confident"),
        threshold=float(args.get("threshold", 0.5)),
        run_id=args.get("run_id"),
        task=args.get("task"),
        limit=int(args.get("limit", 50)),
        offset=int(args.get("offset", 0)),
    )
    return ToolResult(data=found.model_dump(mode="json"))


MODEL_TOOLS: list[Tool] = [
    Tool(
        "list_runs",
        "Prediction runs of a project, newest first: model, version, parameters, who, when and counts. "
        "Every pre-annotation, detection, tracker, agent and import write has one.",
        _obj(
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
        "One prediction run by id, with its parameters and counts.",
        _obj(["project", "run_id"], project=PROJECT, run_id=RUN_ID),
        get_run,
    ),
    Tool(
        "evaluate_run",
        "Evaluate a prediction run against the Final (human) annotations: per task, per-class precision, "
        "recall, F1, AP, mAP@.5 and mAP@.5:.95, confusion matrix, per-image FP/FN counts, and for OCR "
        "detection F1, CER, WER and per-language accuracy. Pass baseline_run_id to evaluate two runs side by side.",
        _obj(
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
    ),
    Tool(
        "list_evaluations",
        "Stored evaluations of a project's prediction runs, newest first.",
        _obj(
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
        _obj(["project", "evaluation_id"], project=PROJECT, evaluation_id={"type": "integer"}),
        get_evaluation,
    ),
    Tool(
        "uncertain_images",
        "Active-learning lite: images ordered by uncertainty — least_confident (lowest top prediction "
        "confidence), margin (top minus next distinct confidence) or no_predictions_above a threshold.",
        _obj(
            ["project"],
            project=PROJECT,
            order=ORDER,
            threshold={"type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
            run_id={"type": "string", "description": "Only this run's predictions."},
            task={"type": "string", "description": "Only this task's predictions."},
            limit={"type": "integer", "default": 50},
            offset={"type": "integer", "default": 0},
        ),
        uncertain_images,
    ),
]
