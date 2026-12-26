"""The class that scripts use to run a pre-annotation."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.preannotator import VFPreAnnotator
from visiofirm.services.jobs import JobHandle


@pytest.mark.parametrize("ends", ["done", "stopped", "failed"])
def test_it_says_how_it_ended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str) -> None:
    repo = ProjectRepository.create(
        tmp_path / ends, name=ends, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    annotator = VFPreAnnotator(project=repo, mode="zero-shot")

    def run(_repo: object, _request: object, handle: JobHandle) -> dict[str, int]:
        handle.progress(40)
        if ends == "stopped":
            annotator.stop()
        handle.raise_if_cancelled()
        if ends == "failed":
            raise RuntimeError("a slip")
        return {"processed": 1}

    monkeypatch.setattr("visiofirm.services.preannotate.running.run_preannotation", run)
    said: list[object] = []
    annotator.run_threaded(said.append).join()
    status = {"done": ("completed", 100.0), "stopped": ("stopped", 40.0), "failed": ("failed", 0.0)}[ends]
    result = {"processed": 1} if ends == "done" else None
    assert said == [{"status": status[0], "progress": status[1], "result": result}]
