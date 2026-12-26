"""An evaluation says in which way it was measured, and whether an older one can be measured again."""

from __future__ import annotations

import json
from pathlib import Path

from evaluating import measured_project
from sqlalchemy import delete, select, update

from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import evaluation, prediction_run, run_prediction
from visiofirm.schemas.runs import EVALUATION_METHOD, EvaluationOut, EvaluationRequest
from visiofirm.services.evaluation.stored import evaluate_and_store, get_evaluation, list_evaluations

CAR = {"kind": "rect", "label": "car", "x": 0, "y": 0, "width": 100, "height": 10}


def _evaluated(tmp_path: Path) -> tuple[ProjectRepository, EvaluationOut]:
    """Two runs, each with the car that is there."""
    repo, run, baseline = measured_project(tmp_path, [[CAR, {**CAR, "confidence": 0.9}]])
    asked = EvaluationRequest(baseline_run_id=baseline)
    return repo, evaluate_and_store(repo, run, asked, user_id=None)


def _as_measured_before(made: EvaluationOut) -> None:
    """The stored results without a number for the way, as the beta wrote them."""

    def without_method(result: str | None) -> str | None:
        return result and json.dumps({k: v for k, v in json.loads(result).items() if k != "method"})

    with transaction() as conn:
        mine = evaluation.c.id == made.id
        stored = conn.execute(select(evaluation.c.result, evaluation.c.baseline_result).where(mine)).one()
        older = [without_method(one) for one in stored]
        conn.execute(update(evaluation).where(mine).values(result=older[0], baseline_result=older[1]))


def test_an_evaluation_made_now_can_be_compared(tmp_path: Path) -> None:
    repo, made = _evaluated(tmp_path)
    for found in (made, get_evaluation(repo, made.id), *list_evaluations(repo)):
        assert found.baseline is not None
        assert found.result.method == found.baseline.method == EVALUATION_METHOD
        assert (found.outdated, found.repeatable) == (False, False)


def test_one_from_before_is_outdated_and_can_be_measured_again(tmp_path: Path) -> None:
    repo, made = _evaluated(tmp_path)
    _as_measured_before(made)
    for found in (get_evaluation(repo, made.id), *list_evaluations(repo)):
        assert (found.result.method, found.outdated, found.repeatable) == (1, True, True)


def test_one_whose_predictions_are_gone_cannot_be_measured_again(tmp_path: Path) -> None:
    repo, made = _evaluated(tmp_path)
    _as_measured_before(made)
    with transaction() as conn:
        conn.execute(delete(run_prediction).where(run_prediction.c.run_id == made.baseline_run_id))
    found = get_evaluation(repo, made.id)
    assert (found.outdated, found.repeatable) == (True, False)


def test_one_whose_baseline_is_gone_cannot_be_measured_again(tmp_path: Path) -> None:
    repo, made = _evaluated(tmp_path)
    _as_measured_before(made)
    with transaction() as conn:
        conn.execute(delete(prediction_run).where(prediction_run.c.id == made.baseline_run_id))
    found = get_evaluation(repo, made.id)
    assert found.baseline_run_id is None and found.baseline is not None
    assert (found.outdated, found.repeatable) == (True, False)


def test_one_that_lacks_a_single_measured_prediction_cannot_be_measured_again(tmp_path: Path) -> None:
    """Those that it did not measure, for being too unsure or on an image without annotations, do not stand in."""
    said = [{**CAR, "confidence": 0.9}, {**CAR, "x": 200, "confidence": 0.8}, {**CAR, "confidence": 0.1}]
    repo, run, _ = measured_project(tmp_path, [[CAR, *said], [{**CAR, "confidence": 0.7}]])
    made = evaluate_and_store(repo, run, EvaluationRequest(confidence_threshold=0.25), user_id=None)
    _as_measured_before(made)
    mine = run_prediction.c.run_id == run
    for left_out in (run_prediction.c.confidence < 0.25, run_prediction.c.confidence == 0.7):
        with transaction() as conn:
            conn.execute(delete(run_prediction).where(mine, left_out))
        assert get_evaluation(repo, made.id).repeatable
    with transaction() as conn:
        conn.execute(delete(run_prediction).where(mine, run_prediction.c.confidence == 0.8))
    assert not get_evaluation(repo, made.id).repeatable


def test_a_measured_prediction_is_missed_whatever_else_the_run_has(tmp_path: Path) -> None:
    said = [{**CAR, "confidence": 0.9}, {**CAR, "confidence": 0.1}]
    repo, run, _ = measured_project(tmp_path, [[CAR, *said], [{**CAR, "confidence": 0.7}]])
    made = evaluate_and_store(repo, run, EvaluationRequest(confidence_threshold=0.25), user_id=None)
    _as_measured_before(made)
    with transaction() as conn:
        conn.execute(
            delete(run_prediction).where(run_prediction.c.run_id == run, run_prediction.c.confidence == 0.9)
        )
    assert not get_evaluation(repo, made.id).repeatable


def test_one_from_before_the_images_without_a_suggestion_were_counted_says_so(tmp_path: Path) -> None:
    repo, made = _evaluated(tmp_path)
    assert made.result.tasks[0].without_predictions == 0
    before = json.loads(made.result.model_dump_json())
    for task in before["tasks"]:
        del task["without_predictions"]
    with transaction() as conn:
        conn.execute(update(evaluation).values(result=json.dumps(before)))
    found = get_evaluation(repo, made.id)
    assert found.result.tasks[0].without_predictions is None
    assert not found.outdated
