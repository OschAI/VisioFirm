"""The project schema document (``project.json``) and its SDK builders.

``from visiofirm.schema import Number, Choice, Column`` builds field and column
definitions for :meth:`visiofirm.sdk.client.Project.add_field` and friends; the
document itself is :class:`ProjectSchemaDocument`.
"""

from visiofirm.schema.builders import (
    Bool,
    Choice,
    Column,
    Count,
    Date,
    DateTime,
    Event,
    Multi,
    Number,
    Rating,
    Segment,
    Text,
)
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
