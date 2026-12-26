"""The project schema document (``project.json``) and its SDK builders.

``from visiofirm.schema import Number, Choice, Column`` builds field and column
definitions for ``project.fields.add`` and ``project.columns.add`` of the SDK; the
document itself is :class:`ProjectSchemaDocument`.
"""

from visiofirm.schema.column_builders import Column
from visiofirm.schema.document import (
    MAX_COLUMNS,
    AggregateColumnSource,
    AgreementColumnSource,
    ClassDoc,
    ColumnDoc,
    ColumnFormat,
    ColumnSource,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    PredictionColumnSource,
    ProjectSchemaDocument,
    TaskDoc,
)
from visiofirm.schema.field_builders import Bool, Choice, Count, Date, DateTime, Multi, Number, Rating, Text
from visiofirm.schema.timeline_items import Event, Segment

__all__ = [
    "MAX_COLUMNS",
    "AggregateColumnSource",
    "AgreementColumnSource",
    "Bool",
    "Choice",
    "ClassDoc",
    "Column",
    "ColumnDoc",
    "ColumnFormat",
    "ColumnSource",
    "Count",
    "CountColumnSource",
    "Date",
    "DateTime",
    "Event",
    "FieldColumnSource",
    "MetaColumnSource",
    "Multi",
    "Number",
    "PredictionColumnSource",
    "ProjectSchemaDocument",
    "Rating",
    "Segment",
    "TaskDoc",
    "Text",
]
