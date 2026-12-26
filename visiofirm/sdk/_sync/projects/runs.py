# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/runs.py: edit that file, then run the script again.
"""A project's model runs, how good they are, and which images they are unsure of."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm.schemas.runs import EvaluationOut, UncertaintyOut
from visiofirm.sdk._sync.projects.base import ProjectCalls
from visiofirm.sdk._sync.records import Run
from visiofirm.sdk.models import many, one


class RunCalls(ProjectCalls):
    """A project's model runs, how good they are, and which images they are unsure of."""

    def runs(self, *, task: str | None = None, kind: str | None = None, limit: int = 100) -> list[Run]:
        """Model runs of the project, newest first."""
        found = self.client._call(
            "GET",
            "/projects/{name}/runs",
            self._path(),
            params={"task": task, "kind": kind, "limit": limit},
        )
        return [run.bind(self._whole) for run in many(Run, found)]

    def run(self, run_id: str) -> Run:
        """One model run by id."""
        return one(
            Run,
            self.client._call("GET", "/projects/{name}/runs/{run_id}", self._path(run_id=run_id)),
        ).bind(self._whole)

    def evaluate_run(
        self,
        run_id: str,
        *,
        task: str | None = None,
        baseline_run_id: str | None = None,
        iou_threshold: float = 0.5,
        confidence_threshold: float = 0.0,
    ) -> EvaluationOut:
        """Evaluate a run against the Final annotations, optionally beside a baseline run."""
        body: dict[str, JsonValue] = {
            "task": task,
            "baseline_run_id": baseline_run_id,
            "iou_threshold": iou_threshold,
            "confidence_threshold": confidence_threshold,
        }
        return one(
            EvaluationOut,
            self.client._call(
                "POST", "/projects/{name}/runs/{run_id}/evaluate", self._path(run_id=run_id), json=body
            ),
        )

    def evaluations(self, *, run_id: str | None = None, limit: int = 50) -> list[EvaluationOut]:
        """Stored evaluations, newest first."""
        return many(
            EvaluationOut,
            self.client._call(
                "GET",
                "/projects/{name}/evaluations",
                self._path(),
                params={"run_id": run_id, "limit": limit},
            ),
        )

    def evaluation(self, evaluation_id: int) -> EvaluationOut:
        """One stored evaluation by id."""
        return one(
            EvaluationOut,
            self.client._call(
                "GET",
                "/projects/{name}/evaluations/{evaluation_id}",
                self._path(evaluation_id=evaluation_id),
            ),
        )

    def uncertainty(
        self,
        *,
        order: str = "least_confident",
        threshold: float = 0.5,
        run_id: str | None = None,
        task: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> UncertaintyOut:
        """Images ordered by uncertainty: least_confident, margin or no_predictions_above."""
        return one(
            UncertaintyOut,
            self.client._call(
                "GET",
                "/projects/{name}/uncertainty",
                self._path(),
                params={
                    "order": order,
                    "threshold": threshold,
                    "run_id": run_id,
                    "task": task,
                    "limit": limit,
                    "offset": offset,
                },
            ),
        )
