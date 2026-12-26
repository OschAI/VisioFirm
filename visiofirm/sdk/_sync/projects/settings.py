# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/settings.py: edit that file, then run the script again.
"""A project's settings and numbers: name, visibility, owner, statistics and time spent."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, overload

from pydantic import JsonValue

from visiofirm.schemas.analytics import ProjectAnalytics, TimeRecorded
from visiofirm.schemas.projects import (
    AnnotationStyleConfig,
    ProjectDetail,
    ProjectOwner,
    ProjectSettings,
    ProjectStatisticsOut,
)
from visiofirm.sdk._sync.projects.base import ProjectCalls
from visiofirm.sdk.models import one


class SettingsCalls(ProjectCalls):
    """A project's settings and numbers: name, visibility, owner, statistics and time spent."""

    def detail(self) -> ProjectDetail:
        return one(ProjectDetail, self.client._call("GET", "/projects/{name}", self._path()))

    def statistics(self) -> ProjectStatisticsOut:
        return one(
            ProjectStatisticsOut, self.client._call("GET", "/projects/{name}/statistics", self._path())
        )

    def log_time(self, filename: str, seconds: float) -> TimeRecorded:
        """Report active seconds spent on one image visit; idle gaps above a minute are left out."""
        return one(
            TimeRecorded,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/time",
                self._path(filename=filename),
                json={"seconds": seconds},
            ),
        )

    @overload
    def analytics(
        self,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        days: int = 30,
        tz: str | None = None,
        format: Literal["json"] = "json",
    ) -> ProjectAnalytics: ...

    @overload
    def analytics(
        self,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        days: int = 30,
        tz: str | None = None,
        format: Literal["csv"],
    ) -> str: ...

    def analytics(
        self,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        days: int = 30,
        tz: str | None = None,
        format: Literal["json", "csv"] = "json",
    ) -> ProjectAnalytics | str:
        """Per person and per day: images, objects, time per image, accept/reject rates, agreement,
        accuracy and throughput. ``format="csv"`` returns the CSV text. ``tz`` is the time zone
        of the days (an IANA name, UTC by default)."""
        params = {"from": from_date, "to": to_date, "days": days, "tz": tz, "format": format}
        found = self.client._call("GET", "/projects/{name}/analytics", self._path(), params=params)
        if format == "csv":
            return found.decode() if isinstance(found, bytes) else str(found or "")
        return one(ProjectAnalytics, found)

    def settings(self) -> ProjectSettings:
        """Name, description, guide, classes, annotation layout, pre-annotation defaults, visibility."""
        return one(ProjectSettings, self.client._call("GET", "/projects/{name}/settings", self._path()))

    def update_settings(self, **changes: JsonValue) -> ProjectSettings:
        """Change some settings: ``name``, ``description``, ``labeling_guide``,
        ``annotation_style``, ``preannotation``, ``annotators`` or ``workflow``. What is
        left out stays, in each of the last four too, and so does the folder (the URL)."""
        return one(
            ProjectSettings,
            self.client._call("PATCH", "/projects/{name}/settings", self._path(), json=changes),
        )

    def set_annotation_style(self, style: AnnotationStyleConfig | Mapping[str, JsonValue]) -> None:
        """Change how annotations are drawn, for everyone who may write: the editor's style panel.
        A part left out stays: ``defaults``, ``selected``, ``preannotation`` or ``classes``.
        ``update_settings(annotation_style=...)`` does the same for a project's administrators."""
        config = (
            style
            if isinstance(style, AnnotationStyleConfig)
            else AnnotationStyleConfig.model_validate(dict(style))
        )
        body = {"style": config.model_dump(mode="json", exclude_none=True, exclude_unset=True)}
        self.client._call("PUT", "/projects/{name}/style", self._path(), json=body)

    def archive(self) -> ProjectSettings:
        """Make the project read-only and hide it from the dashboard. Owners only."""
        return one(ProjectSettings, self.client._call("POST", "/projects/{name}/archive", self._path()))

    def unarchive(self) -> ProjectSettings:
        return one(ProjectSettings, self.client._call("POST", "/projects/{name}/unarchive", self._path()))

    def set_visibility(self, visibility: Literal["organisation", "private"]) -> ProjectSettings:
        """``private``: only you and the workspace's owners; ``organisation``: every member."""
        body = {"visibility": visibility}
        return one(
            ProjectSettings,
            self.client._call("PUT", "/projects/{name}/visibility", self._path(), json=body),
        )

    def transfer(self, *, org: str | None = None, user: str | None = None) -> ProjectOwner:
        """Hand the project to a workspace you own (its slug) or to a person (username or email)."""
        body = {"org": org, "user": user}
        return one(
            ProjectOwner,
            self.client._call("POST", "/projects/{name}/transfer", self._path(), json=body),
        )

    def delete(self) -> None:
        """Delete the project, its media and every annotation, for good. Owners only."""
        self.client._call("DELETE", "/projects/{name}", self._path())
