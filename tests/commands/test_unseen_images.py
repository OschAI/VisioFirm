"""An evaluation of a run that has nothing on some of the images it is measured on."""

from __future__ import annotations

from pathlib import Path

from tests.commands.conftest import Run, pictures
from visiofirm import Client

BOX = {"label": "cat", "bbox": [5, 5, 30, 30]}


def test_the_images_without_a_suggestion_are_told(run: Run, sdk: Client, tmp_path: Path) -> None:
    here = ("--project", "Unseen")
    project = sdk.create_project(
        "Unseen", setup_type="Bounding Box", classes=["cat"], files=[pictures(tmp_path / "in", 2)]
    )
    for name in ("p0.png", "p1.png"):
        project.save_annotations(name, [BOX])
    project.save_predictions("p0.png", [{**BOX, "confidence": 0.9}])
    [seen_one] = project.runs()
    said = run("evaluate", seen_one.id, *here)
    assert "measured images without a suggestion from this run: 1." in " ".join(said.out.split())

    project.save_predictions("p1.png", [{**BOX, "confidence": 0.9}], run_id=seen_one.id)
    assert "without a suggestion" not in run("evaluate", seen_one.id, *here).out
