"""The sample project: something to practise on, made on request."""

from __future__ import annotations

from fastapi import APIRouter

from visiofirm.api.deps import Jobs, WritingUser
from visiofirm.schemas.projects import SampleProject, SampleProjectCreate
from visiofirm.services import sample_project

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("/sample", response_model=SampleProject, summary="Get a sample project to practise on")
def create_sample_project(body: SampleProjectCreate, user: WritingUser, jobs: Jobs) -> SampleProject:
    """A small project of drawings, some labelled and some with suggestions to check; no model is needed.

    It is an ordinary project of yours, to change and delete as you like. Asked for
    again in the same workspace, it is the one you already have.
    """
    return sample_project.create_sample_project(body, user, jobs)
