# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/base.py: edit that file, then run the script again.
"""What the calls of each feature of a project start from."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.sdk._sync.jobs import Job
from visiofirm.sdk.models import one

if TYPE_CHECKING:
    from visiofirm.sdk._sync.client import Client
    from visiofirm.sdk._sync.projects.project import Project


class ProjectCalls(ABC):
    """What the calls of one feature start from; :class:`Project` has those of all."""

    def __init__(self, client: Client, name: str) -> None:
        self.client = client
        self.name = name
        # Of the files it was created with, those the server did not take.
        self.refused: list[RejectedFile] = []

    def __repr__(self) -> str:
        return f"Project({self.name!r})"

    def _path(self, **more: str | int) -> dict[str, str | int]:
        return {"name": self.name, **more}

    def _job(self, found: JsonValue | bytes) -> Job:
        return Job(self.client, one(JobStatus, found).id)

    @property
    @abstractmethod
    def _whole(self) -> Project:
        """The project itself, for the calls of another feature."""
