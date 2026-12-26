"""The evaluations that were made, each with its result as it was then."""

from __future__ import annotations

from visiofirm.core.actor import current as current_actor
from visiofirm.db.engine import at_one_moment
from visiofirm.db.evaluations import NewEvaluation
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.runs import EvaluationOut, EvaluationRequest
from visiofirm.services.evaluation.report import compute


def evaluate_and_store(
    repo: ProjectRepository, run_id: str, asked: EvaluationRequest, *, user_id: int | None
) -> EvaluationOut:
    """Measure a run, and beside it another where one is asked for."""
    baseline_id = asked.baseline_run_id
    get_run(repo.project_scope, run_id)
    if baseline_id == run_id:
        raise ValidationFailed("A run cannot be its own baseline", run_id=run_id)
    if baseline_id is not None:
        get_run(repo.project_scope, baseline_id)
    with at_one_moment():
        result = compute(repo, run_id, asked)
        baseline = compute(repo, baseline_id, asked) if baseline_id is not None else None
    made = NewEvaluation(
        run_id=run_id,
        baseline_run_id=baseline_id,
        task=asked.task,
        parameters=asked.model_dump(),
        result=result,
        baseline=baseline,
        created_by=user_id if user_id is not None else current_actor().user_id,
    )
    return repo.evaluations.add(made)


def get_evaluation(repo: ProjectRepository, evaluation_id: int) -> EvaluationOut:
    return repo.evaluations.get(evaluation_id)


def list_evaluations(
    repo: ProjectRepository, *, run_id: str | None = None, limit: int = 50
) -> list[EvaluationOut]:
    return repo.evaluations.all(run_id=run_id, limit=max(1, min(limit, 200)))
