"""Evaluations measured in an earlier way, which are not to be compared with new ones."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import delete, update

from tests.commands.conftest import Run, pictures
from visiofirm import Client
from visiofirm.db.engine import transaction
from visiofirm.db.tables import evaluation, run_prediction

BOX = {"label": "cat", "bbox": [5, 5, 30, 30]}


def test_scores_of_an_older_method_are_marked(run: Run, sdk: Client, tmp_path: Path) -> None:
    here = ("--project", "Older")
    photos = pictures(tmp_path / "in", 1)
    project = sdk.create_project("Older", setup_type="Bounding Box", classes=["cat"], files=[photos])
    project.save_annotations("p0.png", [BOX])
    project.save_predictions("p0.png", [{**BOX, "confidence": 0.9}])
    made = project.evaluate_run(project.runs()[0].id, iou_threshold=0.6)
    shown = ("evaluate", "--evaluation", str(made.id), *here)
    assert run(*shown).err == run("evaluations", *here).err == ""

    old = made.result.model_copy(update={"method": 1}).model_dump_json()
    with transaction() as conn:
        conn.execute(update(evaluation).where(evaluation.c.id == made.id).values(result=old))
    for said in (run(*shown), run(*shown, "--json")):
        assert said.code == 0 and "earlier way" in said.err
        assert f"visiofirm evaluate {made.run_id} --iou 0.6" in said.err
    assert f"{made.id}" in run("evaluations", *here).err

    with transaction() as conn:
        conn.execute(delete(run_prediction).where(run_prediction.c.run_id == made.run_id))
    said = run(*shown)
    assert "earlier way" in said.err and "visiofirm evaluate" not in said.err
