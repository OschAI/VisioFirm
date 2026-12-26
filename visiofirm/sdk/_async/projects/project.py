"""A project on the server, its calls in a module per feature."""

from __future__ import annotations

from visiofirm.sdk._async.fields import AsyncColumns, AsyncFields
from visiofirm.sdk._async.projects.annotations import AsyncAnnotationCalls
from visiofirm.sdk._async.projects.classes import AsyncClassCalls
from visiofirm.sdk._async.projects.files import AsyncFileCalls
from visiofirm.sdk._async.projects.images import AsyncImageCalls
from visiofirm.sdk._async.projects.predictions import AsyncPredictionCalls
from visiofirm.sdk._async.projects.review import AsyncReviewCalls
from visiofirm.sdk._async.projects.runs import AsyncRunCalls
from visiofirm.sdk._async.projects.scenes import AsyncSceneCalls
from visiofirm.sdk._async.projects.schema import AsyncSchemaCalls
from visiofirm.sdk._async.projects.settings import AsyncSettingsCalls
from visiofirm.sdk._async.projects.versions import AsyncVersionCalls
from visiofirm.sdk._async.projects.videos import AsyncVideoCalls
from visiofirm.sdk._async.tasks import AsyncTasks
from visiofirm.sdk._async.webhooks import AsyncWebhooks


class AsyncProject(
    AsyncClassCalls,
    AsyncImageCalls,
    AsyncFileCalls,
    AsyncVideoCalls,
    AsyncAnnotationCalls,
    AsyncReviewCalls,
    AsyncSettingsCalls,
    AsyncPredictionCalls,
    AsyncSceneCalls,
    AsyncVersionCalls,
    AsyncRunCalls,
    AsyncSchemaCalls,
):
    """A project on the server: ``client.project("Cars")``. Methods map onto its API endpoints."""

    @property
    def _whole(self) -> AsyncProject:
        return self

    @property
    def tasks(self) -> AsyncTasks:
        """The project's tasks: ``project.tasks.list()``, ``project.tasks.add("signs", "polygon", ...)``."""
        return AsyncTasks(self)

    @property
    def fields(self) -> AsyncFields:
        """The project's item fields: ``project.fields.add(Choice("time_of_day", ["day", "night"]))``."""
        return AsyncFields(self)

    @property
    def columns(self) -> AsyncColumns:
        """The project's custom grid columns: ``project.columns.add(Column.count("Pedestrians", task="pose"))``."""
        return AsyncColumns(self)

    @property
    def webhooks(self) -> AsyncWebhooks:
        """The project's webhook subscriptions and delivery log: ``project.webhooks.create(url, events=["annotations.*"])``."""
        return AsyncWebhooks(self.client, {"project": self.name})
