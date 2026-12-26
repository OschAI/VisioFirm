"""The classes of a project's tasks, their schemas, and the labelling guide."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from pydantic import JsonValue

from visiofirm.schemas.assists import GuideOut
from visiofirm.schemas.classes import (
    ClassBalance,
    ClassChange,
    ClassesResult,
    ClassRequestOut,
    ClassSchemaOut,
)
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._http import Json
from visiofirm.sdk._shared import UNSET, Unset, class_schema_body
from visiofirm.sdk.models import one


class AsyncClassCalls(AsyncProjectCalls):
    """The classes of a project's tasks, their schemas, and the labelling guide."""

    async def class_balance(self, *, task: str | None = None) -> ClassBalance:
        """Per class: annotations, images, share, sizes (COCO small/medium/large), whether it is
        under-represented, and for video frames and tracks; plus the imbalance ratio and suggestions."""
        return one(
            ClassBalance,
            await self.client._call(
                "GET", "/projects/{name}/class-balance", self._path(), params={"task": task}
            ),
        )

    async def classes(self, *, task: str | None = None) -> list[str]:
        """A task's classes; the first task's when ``task`` is omitted."""
        found = await self.client._call(
            "GET", "/projects/{name}/classes", self._path(), params={"task": task}
        )
        return [str(c) for c in found] if isinstance(found, list) else []

    async def class_schema(
        self,
        class_name: str,
        attributes: Iterable[JsonValue | Mapping[str, JsonValue]] | Mapping[str, JsonValue] | None = None,
        *,
        skeleton: JsonValue | None | Unset = UNSET,
        hotkey: str | None | Unset = UNSET,
        task: str | None = None,
        if_match: str | None = None,
    ) -> ClassSchemaOut:
        """A class's attribute schema, skeleton template and key.

        With none of them given it reads them. Passing ``attributes=[...]``
        replaces the list (``[]`` clears it); passing ``skeleton="coco17"``,
        an object or ``None`` sets or clears the keypoint template;
        ``hotkey="c"`` (or ``"shift+3"``, or ``None``) the key that picks the
        class in the editors. Omitted fields keep their value.
        ``if_match``, the ``version`` of :meth:`schema`, refuses the change (:class:`Stale`) if someone
        changed the project's schema since.
        """
        if isinstance(attributes, Mapping) and ("attributes" in attributes or "skeleton" in attributes):
            if isinstance(skeleton, Unset) and "skeleton" in attributes:
                skeleton = attributes["skeleton"]
            listed = attributes.get("attributes")
            attributes = list(listed) if isinstance(listed, Iterable) else None
        path = self._path(class_name=class_name)
        params = {"task": task}
        if attributes is None and isinstance(skeleton, Unset) and isinstance(hotkey, Unset):
            found = await self.client._call(
                "GET", "/projects/{name}/classes/{class_name}/schema", path, params=params
            )
            return one(ClassSchemaOut, found)
        body = class_schema_body(attributes, skeleton)
        if not isinstance(hotkey, Unset):
            body["hotkey"] = hotkey
        tag = {"If-Match": if_match} if if_match else None
        saved = await self.client._call(
            "PUT", "/projects/{name}/classes/{class_name}/schema", path, params=params, json=body, headers=tag
        )
        return one(ClassSchemaOut, saved)

    async def add_classes(self, classes: Iterable[str], *, task: str | None = None) -> ClassesResult:
        body = {"classes": list(classes)}
        return one(
            ClassesResult,
            await self.client._call(
                "POST", "/projects/{name}/classes", self._path(), params={"task": task}, json=body
            ),
        )

    async def rename_class(
        self, name: str, new_name: str, *, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Rename a class and relabel everything carrying it."""
        return one(
            ClassChange,
            await self.client._call(
                "POST",
                "/projects/{name}/classes/rename",
                self._path(),
                params={"task": task},
                json={"name": name, "new_name": new_name, "dry_run": dry_run},
            ),
        )

    async def merge_classes(
        self, sources: Iterable[str], target: str, *, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Fold ``sources`` into ``target`` ("van" -> "car"), across every annotation."""
        body: dict[str, Json] = {"sources": list(sources), "target": target, "dry_run": dry_run}
        return one(
            ClassChange,
            await self.client._call(
                "POST", "/projects/{name}/classes/merge", self._path(), params={"task": task}, json=body
            ),
        )

    async def delete_class(
        self, name: str, *, delete_annotations: bool = False, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Remove a class; refused while annotations use it, unless ``delete_annotations``."""
        body: dict[str, Json] = {"name": name, "delete_annotations": delete_annotations, "dry_run": dry_run}
        return one(
            ClassChange,
            await self.client._call(
                "POST", "/projects/{name}/classes/delete", self._path(), params={"task": task}, json=body
            ),
        )

    async def request_class_change(self, change: Mapping[str, JsonValue]) -> ClassRequestOut:
        """Ask for a change of a locked class list: one of the ``changes`` of ``ClassesLocked``, or its like."""
        asked = await self.client._call(
            "POST", "/projects/{name}/classes/requests", self._path(), json=dict(change)
        )
        return one(ClassRequestOut, asked)

    async def reorder_classes(self, classes: Iterable[str], *, task: str | None = None) -> list[str]:
        """Every class, in the order that numbers them in a YOLO export."""
        found = await self.client._call(
            "PUT",
            "/projects/{name}/classes",
            self._path(),
            params={"task": task},
            json={"classes": list(classes)},
        )
        return [str(c) for c in found] if isinstance(found, list) else []

    async def guide(self) -> str:
        """The labelling guide: class definitions and edge cases."""
        return (await self.guide_status()).guide

    async def guide_status(self) -> GuideOut:
        """The guide with its version, and whether you acknowledged that version."""
        return one(GuideOut, await self.client._call("GET", "/projects/{name}/guide", self._path()))

    async def acknowledge_guide(self, version: int | None = None) -> GuideOut:
        """Record that you read the guide. Given the ``version`` you read, it is refused
        (:class:`~visiofirm.errors.Conflict`) when the guide changed since."""
        found = await self.client._call(
            "POST", "/projects/{name}/guide/ack", self._path(), json={"version": version}
        )
        return one(GuideOut, found)

    async def set_guide(self, guide: str) -> str:
        found = await self.client._call("PUT", "/projects/{name}/guide", self._path(), json={"guide": guide})
        return one(GuideOut, found).guide
