"""A project's item fields and its custom columns: ``project.fields`` and ``project.columns``."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef
from visiofirm.errors import Stale
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas.labels import ColumnUpdate, ProjectColumnOut, SchemaApplyResult
from visiofirm.sdk.models import many, one

if TYPE_CHECKING:
    from visiofirm.sdk._async.projects.project import AsyncProject


class AsyncFields:
    """A project's item fields, edited through its ``project.json`` document: ``project.fields``."""

    def __init__(self, project: AsyncProject) -> None:
        self.project = project
        self.client = project.client

    async def list(self) -> list[AttributeDef]:
        doc = await self.project.schema()
        return list(doc.fields)

    async def add(
        self,
        field: AttributeDef | Mapping[str, JsonValue],
        *,
        position: int | None = None,
        confirm: bool = False,
        strategy: Literal["archive", "map"] = "archive",
    ) -> AttributeDef:
        """Add (or replace) an item field; e.g. ``Choice("time_of_day", ["day", "night"], required=True)``."""
        parsed = field if isinstance(field, AttributeDef) else AttributeDef.model_validate(field)

        def added(fields: Sequence[AttributeDef]) -> Sequence[AttributeDef]:
            others = [existing for existing in fields if existing.key != parsed.key]
            index = len(others) if position is None else max(0, min(position, len(others)))
            return [*others[:index], parsed, *others[index:]]

        await self._change(added, confirm=confirm, strategy=strategy)
        return parsed

    async def remove(
        self, key: str, *, confirm: bool = False, strategy: Literal["archive", "map"] = "archive"
    ) -> SchemaApplyResult:
        """Remove an item field; with data it answers a 409 impact preview until ``confirm=True``."""

        def left(fields: Sequence[AttributeDef]) -> Sequence[AttributeDef]:
            return [existing for existing in fields if existing.key != key]

        return await self._change(left, confirm=confirm, strategy=strategy)

    async def _change(
        self,
        how: Callable[[Sequence[AttributeDef]], Sequence[AttributeDef]],
        *,
        confirm: bool,
        strategy: Literal["archive", "map"],
    ) -> SchemaApplyResult:
        """Change the fields of the document as it is, read again when someone changed it in between."""

        async def change() -> SchemaApplyResult:
            doc = await self.project.schema()
            changed = doc.model_copy(update={"fields": how(doc.fields)})
            return await self.project.set_schema(
                changed, confirm=confirm, strategy=strategy, if_match=str(doc.version)
            )

        for _ in range(3):
            with suppress(Stale):
                return await change()
        return await change()


class AsyncColumns:
    """A project's custom grid columns: ``project.columns.add(...)``, ``.update()``, ``.remove()``."""

    def __init__(self, project: AsyncProject) -> None:
        self.project = project
        self.client = project.client

    async def list(self) -> list[ProjectColumnOut]:
        return many(
            ProjectColumnOut, await self.client._call("GET", "/projects/{name}/columns", self.project._path())
        )

    async def add(
        self, column: ColumnDoc | Mapping[str, JsonValue], **changes: JsonValue
    ) -> ProjectColumnOut:
        """Add a custom column (at most 10); e.g. ``project.columns.add(Column.count("Pedestrians", task="pose", cls="person"), show_in_editor=True)``."""
        given = column.model_dump(mode="json", exclude_none=True) if isinstance(column, ColumnDoc) else column
        payload = {**given, **changes}
        if payload.get("position") is None:
            payload.pop("position", None)
        return one(
            ProjectColumnOut,
            await self.client._call("POST", "/projects/{name}/columns", self.project._path(), json=payload),
        )

    async def update(self, key: str, **changes: JsonValue) -> ProjectColumnOut:
        body = ColumnUpdate.model_validate(changes).model_dump(mode="json", exclude_unset=True)
        return one(
            ProjectColumnOut,
            await self.client._call(
                "PATCH", "/projects/{name}/columns/{key}", self.project._path(key=key), json=body
            ),
        )

    async def remove(self, key: str) -> None:
        await self.client._call("DELETE", "/projects/{name}/columns/{key}", self.project._path(key=key))
