"""The analytics as a table for a spreadsheet: a row of totals, one for each person and one for each day."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping

from visiofirm.schemas.analytics import ProjectAnalytics

CSV_COLUMNS = (
    "section",
    "name",
    "username",
    "day",
    "images",
    "objects",
    "time_seconds",
    "time_per_image",
    "reviews_accepted",
    "reviews_rejected",
    "review_accept_rate",
    "predictions_accepted",
    "predictions_rejected",
    "accept_rate",
    "agreement",
    "accuracy",
)
_NO_REVIEWS = {"reviews_accepted": 0, "reviews_rejected": 0}


def analytics_csv(data: ProjectAnalytics) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)

    def write(section: str, figures: Mapping[str, object]) -> None:
        cells = {"section": section, **figures}
        writer.writerow([_csv_cell(cells.get(column)) for column in CSV_COLUMNS])

    write("total", {**data.totals.model_dump(), **_NO_REVIEWS, "name": data.project})
    for person in data.people:
        write("person", person.model_dump())
    for day in data.by_day:
        write("day", {**day.model_dump(), **_NO_REVIEWS})
    return out.getvalue()


def _csv_cell(value: object) -> object:
    """Neutralise spreadsheet formulas in user-controlled text cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
