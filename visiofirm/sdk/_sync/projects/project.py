# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/project.py: edit that file, then run the script again.
"""A project on the server, its calls in a module per feature."""

from __future__ import annotations

from visiofirm.sdk._sync.fields import Columns, Fields
from visiofirm.sdk._sync.projects.annotations import AnnotationCalls
from visiofirm.sdk._sync.projects.classes import ClassCalls
from visiofirm.sdk._sync.projects.files import FileCalls
from visiofirm.sdk._sync.projects.images import ImageCalls
from visiofirm.sdk._sync.projects.predictions import PredictionCalls
from visiofirm.sdk._sync.projects.review import ReviewCalls
from visiofirm.sdk._sync.projects.runs import RunCalls
from visiofirm.sdk._sync.projects.scenes import SceneCalls
from visiofirm.sdk._sync.projects.schema import SchemaCalls
from visiofirm.sdk._sync.projects.settings import SettingsCalls
from visiofirm.sdk._sync.projects.versions import VersionCalls
from visiofirm.sdk._sync.projects.videos import VideoCalls
from visiofirm.sdk._sync.tasks import Tasks
from visiofirm.sdk._sync.webhooks import Webhooks


class Project(
    ClassCalls,
    ImageCalls,
    FileCalls,
    VideoCalls,
    AnnotationCalls,
    ReviewCalls,
    SettingsCalls,
    PredictionCalls,
    SceneCalls,
    VersionCalls,
    RunCalls,
    SchemaCalls,
):
    """A project on the server: ``client.project("Cars")``. Methods map onto its API endpoints."""

    @property
    def _whole(self) -> Project:
        return self

    @property
    def tasks(self) -> Tasks:
        """The project's tasks: ``project.tasks.list()``, ``project.tasks.add("signs", "polygon", ...)``."""
        return Tasks(self)

    @property
    def fields(self) -> Fields:
        """The project's item fields: ``project.fields.add(Choice("time_of_day", ["day", "night"]))``."""
        return Fields(self)

    @property
    def columns(self) -> Columns:
        """The project's custom grid columns: ``project.columns.add(Column.count("Pedestrians", task="pose"))``."""
        return Columns(self)

    @property
    def webhooks(self) -> Webhooks:
        """The project's webhook subscriptions and delivery log: ``project.webhooks.create(url, events=["annotations.*"])``."""
        return Webhooks(self.client, {"project": self.name})
