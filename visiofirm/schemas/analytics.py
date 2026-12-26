"""Wire contracts for time tracking and project analytics."""

from __future__ import annotations

from pydantic import Field

from visiofirm.schemas.base import Schema


class TimeReport(Schema):
    """Active seconds spent on one image visit; idle gaps are removed by the editor."""

    seconds: float = Field(gt=0.0, le=86_400.0)


class TimeRecorded(Schema):
    image: str
    recorded: float = Field(description="Seconds stored for this visit.")
    total: float = Field(description="Seconds you have reported on this image so far.")


# ------------------------------------------------------------------ analytics
class PersonAnalytics(Schema):
    user_id: int | None
    username: str
    name: str
    initials: str | None = None
    images: int = Field(description="Images the person annotated or worked on in the period.")
    objects: int = Field(description="Human annotations (including submitted passes) they made.")
    time_seconds: float = Field(description="Active seconds reported in the period.")
    time_per_image: float | None = Field(description="Active seconds per annotated image; null without work.")
    reviews_accepted: int = Field(description="Images they approved as reviewer in the period.")
    reviews_rejected: int = Field(description="Rejections/issues they filed in the period.")
    review_accept_rate: float | None = Field(description="Accepted / (accepted + rejected); null with none.")
    predictions_accepted: int = Field(description="Suggestions they accepted.")
    predictions_rejected: int = Field(description="Suggestions they rejected.")
    accept_rate: float | None = Field(description="Accepted / (accepted + rejected); null with none.")
    agreement: float | None = Field(description="Mean image agreement where they annotated; null without.")
    accuracy: float | None = Field(
        description="How closely their submitted passes match other people's on the same images, 0 to 1 "
        "(F1 for shapes, OKS for keypoints, character accuracy for text); null until someone else "
        "submitted a pass on one."
    )


class DayAnalytics(Schema):
    day: str = Field(description="YYYY-MM-DD, in the report's time zone.")
    images: int = Field(description="Images that received human annotations that day.")
    objects: int = Field(description="Human annotations created or updated that day.")
    time_seconds: float = Field(description="Active time reported that day.")
    reviewed: int = Field(description="Images approved that day.")
    predictions_accepted: int = 0
    predictions_rejected: int = 0


class AnalyticsTotals(Schema):
    images: int
    annotated_images: int
    reviewed_images: int
    objects: int
    time_seconds: float
    time_per_image: float | None
    predictions_accepted: int
    predictions_rejected: int
    accept_rate: float | None
    agreement: float | None


class ProjectAnalytics(Schema):
    """A project's work in a period: per person and per day."""

    project: str
    from_date: str = Field(description="YYYY-MM-DD, inclusive.")
    to_date: str = Field(description="YYYY-MM-DD, inclusive.")
    tz: str = Field(default="UTC", description="The time zone the days are in.")
    totals: AnalyticsTotals
    people: list[PersonAnalytics]
    by_day: list[DayAnalytics]


__all__ = [
    "AnalyticsTotals",
    "DayAnalytics",
    "PersonAnalytics",
    "ProjectAnalytics",
    "TimeRecorded",
    "TimeReport",
]
