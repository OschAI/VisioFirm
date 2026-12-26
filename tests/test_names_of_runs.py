"""What the record of a model run shows of the weight that ran."""

from __future__ import annotations

import pytest
from fake_models import FakeDetector, detect_with, seen
from sqlalchemy import select
from test_model_runs import _pre_annotated, _project

from visiofirm.db.engine import connection
from visiofirm.db.tables import prediction_run
from visiofirm.services import runs
from visiofirm.services.jobs import JobState


@pytest.mark.parametrize("weight", ["/srv/w/mine.pt", "~/w/mine.pt", "w/mine.pt"])
def test_a_run_shows_the_weights_name_and_not_its_folder(tmp_path, monkeypatch, weight) -> None:
    """Every member reads the runs, and learnt the folders of the server."""
    asked = []
    detect_with(
        monkeypatch, load=lambda name, *, device: asked.append(name) or FakeDetector(seen("car", 0.9))
    )
    repo = _project(tmp_path)
    for _ in range(2):  # asked again, the run finds the same weight
        assert _pre_annotated(repo, mode="custom-model", model=weight).state is JobState.COMPLETED
    assert set(asked) == {weight}
    for run in runs.list_runs(repo):
        assert (run.model, run.parameters["model"]) == ("mine.pt", "mine.pt")
        assert "mine.pt@" in (run.origin or "")
    with connection() as conn:  # which file it was stays on record
        assert weight in conn.execute(select(prediction_run.c.model)).scalars().all()


@pytest.mark.parametrize("model", ["facebook/sam2-hiera-large", "team/three/best.pt", "GPT 5/vision"])
def test_a_model_somebody_named_keeps_its_name(tmp_path, model) -> None:
    run = runs.create_run(_project(tmp_path), kind="import", model=model, parameters={"model": model})
    assert (run.model, run.parameters["model"]) == (model, model)
