"""A project's ``project.json``, and each item's answers and metadata."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import JsonValue

from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import (
    ItemMetaOut,
    ItemResponseOut,
    MetaApplied,
    ResponseValidation,
    SchemaApplyResult,
    SchemaVersionOut,
    TemplateOut,
)
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._http import Json
from visiofirm.sdk._shared import response_body, schema_document_json
from visiofirm.sdk.models import many, one


class AsyncSchemaCalls(AsyncProjectCalls):
    """A project's ``project.json``, and each item's answers and metadata."""

    async def schema(self, version: int | None = None) -> ProjectSchemaDocument:
        """The project's ``project.json``: tasks, item fields, custom columns and field weights."""
        return one(
            ProjectSchemaDocument,
            await self.client._call(
                "GET", "/projects/{name}/schema", self._path(), params={"version": version}
            ),
        )

    async def set_schema(
        self,
        document: ProjectSchemaDocument | Mapping[str, JsonValue],
        *,
        dry_run: bool = False,
        confirm: bool = False,
        strategy: Literal["archive", "map"] = "archive",
        note: str | None = None,
        if_match: str | None = None,
    ) -> SchemaApplyResult:
        """Apply a new ``project.json``. Additive changes apply at once; destructive ones return a 409
        carrying the impact preview unless ``confirm=True`` (then ``strategy`` keeps old data or maps it).
        ``if_match``, the ``version`` of the document you read, refuses it (:class:`Stale`) if someone
        changed the schema since: without it, what they added is taken away again."""
        body: dict[str, JsonValue] = {
            "document": schema_document_json(document),
            "dry_run": dry_run,
            "confirm": confirm,
            "strategy": strategy,
            "note": note,
        }
        tag = {"If-Match": if_match} if if_match else None
        done = await self.client._call("PUT", "/projects/{name}/schema", self._path(), json=body, headers=tag)
        return one(SchemaApplyResult, done)

    async def schema_versions(self) -> list[SchemaVersionOut]:
        return many(
            SchemaVersionOut, await self.client._call("GET", "/projects/{name}/schema/versions", self._path())
        )

    async def copy_schema_from(
        self, other: str, *, confirm: bool = False, strategy: Literal["archive", "map"] = "archive"
    ) -> SchemaApplyResult:
        """Copy another project's schema (tasks, fields, columns) into this one."""
        source = await self.client.project(other)
        doc, mine = await source.schema(), await self._whole.detail()
        doc = doc.model_copy(update={"version": 1, "setup_type": None, "media": mine.setup_type.media})
        return await self.set_schema(doc, confirm=confirm, strategy=strategy)

    async def save_as_template(
        self, name: str, *, description: str = "", key: str | None = None
    ) -> TemplateOut:
        """Save this project's schema as a reusable template."""
        return await self.client.create_template(name, description=description, project=self.name, key=key)

    async def response(
        self, item_id: int, *, set: int | None = None, set_id: int | None = None
    ) -> ItemResponseOut:
        """One item's answers: field values and, on video, timeline events and segments."""
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ItemResponseOut,
            await self.client._call(
                "GET",
                "/projects/{name}/items/{item_id}/response",
                self._path(item_id=item_id),
                params={"set": chosen_set},
            ),
        )

    async def respond(
        self,
        item_id: int,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
        draft: bool = False,
        if_match: str | None = None,
        schema_version: int | None = None,
        origin: str | None = None,
        confidence: float | None = None,
        run_id: str | None = None,
    ) -> ItemResponseOut:
        """Write an item's answers; blocking validation issues raise ValidationFailed with ``context.issues``."""
        body = response_body(
            values=values,
            events=events,
            segments=segments,
            schema_version=schema_version,
            origin=origin,
            confidence=confidence,
            run_id=run_id,
        )
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ItemResponseOut,
            await self.client._call(
                "PUT",
                "/projects/{name}/items/{item_id}/response",
                self._path(item_id=item_id),
                params={"set": chosen_set, "draft": draft},
                json=body,
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    async def validate_response(
        self,
        item_id: int,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
    ) -> ResponseValidation:
        """Validate an item's answers without saving them (blocking and warning issues)."""
        body = response_body(
            values=values,
            events=events,
            segments=segments,
            schema_version=None,
            origin=None,
            confidence=None,
            run_id=None,
        )
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ResponseValidation,
            await self.client._call(
                "POST",
                "/projects/{name}/items/{item_id}/response:validate",
                self._path(item_id=item_id),
                params={"set": chosen_set},
                json=body,
            ),
        )

    async def set_meta(
        self, item_id: int, meta: Mapping[str, JsonValue], *, replace: bool = False
    ) -> ItemMetaOut:
        """Change an item's read-only metadata; a null value removes a key."""
        return one(
            ItemMetaOut,
            await self.client._call(
                "PATCH",
                "/projects/{name}/items/{item_id}/meta",
                self._path(item_id=item_id),
                json={"meta": dict(meta), "replace": replace},
            ),
        )

    async def set_items_meta(
        self,
        items: Mapping[str, Mapping[str, JsonValue]] | Iterable[tuple[str, Mapping[str, JsonValue]]],
        *,
        merge: bool = True,
    ) -> MetaApplied:
        """Set metadata on many items by filename."""
        pairs = items.items() if isinstance(items, Mapping) else items
        body: dict[str, Json] = {
            "items": [{"filename": name, "meta": dict(meta)} for name, meta in pairs],
            "merge": merge,
        }
        return one(
            MetaApplied,
            await self.client._call("POST", "/projects/{name}/items/meta", self._path(), json=body),
        )
