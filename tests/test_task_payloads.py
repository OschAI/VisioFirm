"""What a worker does with the plain data that a job came with."""

from __future__ import annotations

import uuid

import pytest
from conftest import ensure_organisation

import visiofirm.services.tasks  # noqa: F401 - registers the handlers
from visiofirm.config import get_settings
from visiofirm.core import actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.services.jobs import Job, JobHandle, run_task
from visiofirm.services.preannotate import running
from visiofirm.services.scenes import converting


@pytest.fixture
def repo() -> ProjectRepository:
    name = f"Payloads{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        get_settings().projects_dir / name,
        name=name,
        setup_type=SetupType.BOUNDING_BOX,
        org_id=ensure_organisation(),
    )
    made.classes.add(["car"])
    made.images.add([(str(made.images.path("a.png")), 64, 48)])
    return made


def _handle(kind: str) -> JobHandle:
    return JobHandle(Job(id="1", kind=kind, key=f"{kind}:1"))


def test_blind_trust_accepts_from_the_confidence_on(repo: ProjectRepository) -> None:
    [image] = repo.images.all()
    said = [
        Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=sure)
        for sure in (0.9, 0.6, 0.4)
    ]
    repo.predictions.put({image.image_id: said})
    handle = _handle("blind_trust")
    assert run_task("blind_trust", {"project": repo.folder, "min_confidence": 0.8}, handle) == {"accepted": 1}
    assert (handle.job.progress, handle.job.detail) == (100, "1 accepted")
    assert run_task("blind_trust", {"project": repo.folder, "user_id": None}, handle) == {"accepted": 1}


def test_columns_that_are_asked_for_are_computed(repo: ProjectRepository) -> None:
    found = run_task("recompute_columns", {"project": repo.folder, "keys": []}, _handle("recompute_columns"))
    assert found == {"items": 0, "columns": 0}


def test_pre_annotation_is_run_as_whoever_asked(repo: ProjectRepository, monkeypatch) -> None:
    seen = []

    def run(opened, request, _handle):
        seen.append((opened.folder, request.model, actor.current()))
        return {"processed": 0}

    monkeypatch.setattr(running, "run_preannotation", run)
    asked = {"project": repo.folder, "request": {"model": "yolo26n.pt"}}
    who = {"user_id": 7, "actor_kind": "agent", "session_id": "s1", "channel": "mcp"}
    assert run_task("preannotate", {**asked, **who}, _handle("preannotate")) == {"processed": 0}
    run_task("preannotate", {"project": repo.folder}, _handle("preannotate"))
    (folder, model, first), (_, _, second) = seen
    assert (folder, model) == (repo.folder, "yolo26n.pt")
    assert (first.user_id, first.kind, first.session_id, first.channel) == (7, "agent", "s1", "mcp")
    assert (second.user_id, second.kind, second.session_id, second.channel) == (None, "human", None, "system")


def test_a_scene_is_converted_the_way_up_that_was_asked(repo: ProjectRepository, monkeypatch) -> None:
    seen = []

    class Header:
        points, faces = 10, 2

    def convert(opened, image_id, up_axis="auto"):
        seen.append((opened.folder, image_id, up_axis))
        return Header

    monkeypatch.setattr(converting, "convert", convert)
    sent = {"project": repo.folder, "image_id": 5, "up_axis": "+z"}
    assert run_task("scene", sent, _handle("scene")) == {"points": 10, "faces": 2}
    run_task("scene", {"project": repo.folder, "image_id": 6}, _handle("scene"))
    assert seen == [(repo.folder, 5, "+z"), (repo.folder, 6, "auto")]
