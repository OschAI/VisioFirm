"""Builders of custom columns: ``Column.count("Pedestrians", task="pose", cls="person")``."""

from __future__ import annotations

import re

from pydantic import JsonValue

from visiofirm.core.fields import ShowIf
from visiofirm.schema.document import (
    AggregateColumnSource,
    AgreementColumnSource,
    ColumnDoc,
    ColumnFormat,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    PredictionColumnSource,
    PredictionStat,
)

ShowIfInput = ShowIf | dict[str, JsonValue] | None


def column_key(name: str) -> str:
    """The key of a column that was given only a name."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not slug:
        slug = "column"
    if slug[0].isdigit():
        slug = f"col_{slug}"
    return slug[:64]


def _column_doc(
    name: str,
    source: object,
    *,
    key: str | None = None,
    format: ColumnFormat | None = None,
    position: int | None = None,
    sortable: bool = True,
    filterable: bool = True,
    show_in_grid: bool = True,
    show_in_editor: bool = False,
) -> ColumnDoc:
    return ColumnDoc.model_validate(
        {
            "key": key or column_key(name),
            "name": name,
            "source": source,
            "format": format,
            "position": position,
            "sortable": sortable,
            "filterable": filterable,
            "show_in_grid": show_in_grid,
            "show_in_editor": show_in_editor,
        }
    )


class Column:
    """Builders for custom grid columns: ``Column.field(name, field)``, ``Column.count(...)``..."""

    @staticmethod
    def field(
        name: str,
        field: str,
        *,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            FieldColumnSource(field=field),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def meta(
        name: str,
        meta: str,
        *,
        key: str | None = None,
        format: ColumnFormat | None = "text",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            MetaColumnSource(meta=meta),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def count(
        name: str,
        *,
        task: str,
        cls: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = "number",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            CountColumnSource(task=task, cls=cls),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def agreement(
        name: str,
        *,
        task: str | None = None,
        field: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = "percent",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        if (task is None) == (field is None):
            raise ValueError("Column.agreement takes exactly one of task= or field=")
        return _column_doc(
            name,
            AgreementColumnSource(task=task, field=field),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def aggregate(
        name: str,
        *,
        task: str,
        op: str = "count",
        cls: str | None = None,
        field: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            AggregateColumnSource.model_validate({"task": task, "op": op, "cls": cls, "field": field}),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def prediction(
        name: str,
        *,
        task: str,
        stat: PredictionStat = "max_confidence",
        run_id: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            PredictionColumnSource(task=task, stat=stat, run_id=run_id),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )
