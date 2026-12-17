"""Prediction runs, their evaluation against the Final set, and uncertainty ordering."""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject
from visiofirm.schemas import (
    EvaluationOut,
    EvaluationRequest,
    PredictionRunOut,
    UncertaintyOut,
)
from visiofirm.services import evaluation, runs, uncertainty

router = APIRouter(prefix="/projects/{name}", tags=["prediction runs"])


@router.get("/runs", response_model=list[PredictionRunOut], summary="List prediction runs")
def list_runs(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    task: str | None = Query(default=None, description="Only runs of this task."),
    kind: str | None = Query(default=None, description="Only runs of this kind."),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[PredictionRunOut]:
    """Every pre-annotation, detection, tracker, agent and import write, newest first."""
    return runs.list_runs(repo, task=task, kind=kind, limit=limit)


@router.get("/runs/{run_id}", response_model=PredictionRunOut, summary="One prediction run")
def get_run(name: str, run_id: str, user: CurrentUser, repo: ReadableProject) -> PredictionRunOut:
    return runs.get_run(repo, run_id)


@router.post(
    "/runs/{run_id}/evaluate",
    response_model=EvaluationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Evaluate a prediction run against the Final set",
)
def evaluate_run(
    name: str, run_id: str, body: EvaluationRequest, user: CurrentUser, repo: Projects
) -> EvaluationOut:
    """Per task: per-class precision, recall, F1, AP, mAP@.5 and mAP@.5:.95, a confusion
    matrix and per-item FP/FN counts; OCR adds detection F1, CER and WER per language.
    ``baseline_run_id`` evaluates a second run side by side."""
    return evaluation.evaluate_and_store(repo, run_id, body, user_id=user.id)


@router.get("/evaluations", response_model=list[EvaluationOut], summary="List evaluations")
def list_evaluations(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    run_id: str | None = Query(default=None, description="Only evaluations of this run."),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[EvaluationOut]:
    return evaluation.list_evaluations(repo, run_id=run_id, limit=limit)


@router.get("/evaluations/{evaluation_id}", response_model=EvaluationOut, summary="One evaluation")
def get_evaluation(name: str, evaluation_id: int, user: CurrentUser, repo: ReadableProject) -> EvaluationOut:
    return evaluation.get_evaluation(repo, evaluation_id)


@router.get(
    "/uncertainty",
    response_model=UncertaintyOut,
    summary="Images to label next by uncertainty",
)
def list_uncertain(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    order: str = Query(
        default="least_confident",
        description="least_confident, margin or no_predictions_above.",
    ),
    threshold: float = Query(default=0.5, ge=0.0, le=1.0),
    run_id: str | None = Query(default=None, description="Only this prediction run's predictions."),
    task: str | None = Query(default=None, description="Only this task's predictions."),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> UncertaintyOut:
    """Active-learning lite: least confident (lowest top confidence), margin (top minus
    next distinct confidence) or images with no prediction above ``threshold``."""
    return uncertainty.list_uncertain(
        repo,
        order=order,
        threshold=threshold,
        run_id=run_id,
        task=task,
        limit=limit,
        offset=offset,
    )
