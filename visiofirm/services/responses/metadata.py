"""The metadata of items: changed for one, for many by filename, and from an upload's sidecar files."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path

from pydantic import JsonValue

from visiofirm import events as event_bus
from visiofirm.core.fields import (
    json_fault,
)
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.columns.stored import refresh_items
from visiofirm.db.item_meta import changing_items, items_by_name, store_meta, stored_meta
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.labels import (
    ItemMetaOut,
    ItemMetaPatch,
    ItemsMetaIn,
    MetaApplied,
)
from visiofirm.services.responses.items import item_kind, item_ref


def checked_meta(meta: Mapping[str, JsonValue], *, file: str | None = None) -> dict[str, JsonValue]:
    """Validate one item's metadata object (key lengths and key count)."""
    where = {"file": file} if file else {}
    if len(meta) > 200:
        raise ValidationFailed("At most 200 metadata keys per item", keys=len(meta), **where)
    for key in meta:
        _check_key(key, where)
    return dict(meta)


def _check_key(key: str, where: Mapping[str, str]) -> None:
    if not 0 < len(key) <= 64:
        raise ValidationFailed("Metadata keys are 1 to 64 characters", key=key[:80], **where)


def _changed_meta(current: Mapping[str, JsonValue], changes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """``current`` with ``changes`` made; a null value removes its key."""
    for key, value in changes.items():
        _check_key(key, {})
        if value is not None and (fault := json_fault([key, value])):
            raise ValidationFailed(f"Metadata {key!r} {fault}")
    merged = {**current, **changes}
    removed = {key for key, value in changes.items() if value is None}
    return checked_meta({key: value for key, value in merged.items() if key not in removed})


def patch_meta(
    repo: ProjectRepository,
    item_id: int,
    body: ItemMetaPatch,
) -> ItemMetaOut:
    with changing_items([(item_kind(repo), item_id)]) as conn:
        item = item_ref(repo, item_id)
        meta = _changed_meta({} if body.replace else item.meta, body.meta)
        store_meta(conn, item.kind, item_id, meta)
        refresh_items(conn, repo.project_scope, item.kind, [item_id])
    event_bus.emit(
        "meta.updated", project_id=repo.project_id, target=str(item_id), item_kind=item.kind, keys=list(meta)
    )
    return ItemMetaOut(item_id=item_id, kind=item.kind, filename=item.name, meta=meta)


def bulk_meta(repo: ProjectRepository, body: ItemsMetaIn) -> MetaApplied:
    lookup = items_by_name(repo.project_scope)
    missing: list[str] = []
    changed: defaultdict[ItemKind, set[int]] = defaultdict(set)
    updated = 0
    named = [lookup.get(Path(entry.filename).name) for entry in body.items]
    with changing_items([item for item in named if item is not None]) as conn:
        for entry, found in zip(body.items, named, strict=True):
            stored = None if found is None else stored_meta(conn, *found)
            if found is None or stored is None:
                missing.append(entry.filename)
                continue
            kind, item_id = found
            store_meta(conn, kind, item_id, _changed_meta(stored if body.merge else {}, entry.meta))
            changed[kind].add(item_id)
            updated += 1
        for kind, ids in changed.items():
            refresh_items(conn, repo.project_scope, kind, sorted(ids))
    if updated:
        event_bus.emit("meta.updated", project_id=repo.project_id, target="*", count=updated)
    return MetaApplied(updated=updated, missing=missing)


def apply_upload_metadata(repo: ProjectRepository, mapping: Mapping[str, Mapping[str, JsonValue]]) -> int:
    """Apply metadata read from upload sidecars to the project's items by filename."""
    if not mapping:
        return 0
    lookup = items_by_name(repo.project_scope)
    by_stem: defaultdict[str, list[tuple[ItemKind, int]]] = defaultdict(list)
    for name, item in lookup.items():
        by_stem[Path(name).stem].append(item)
    described: list[tuple[ItemKind, int, dict[str, JsonValue]]] = []
    for filename, meta in mapping.items():
        checked = checked_meta(meta)
        bare = Path(filename).name
        matches = [lookup[bare]] if bare in lookup else by_stem.get(bare, [])
        if len(matches) == 1:
            described.append((*matches[0], checked))
    changed: defaultdict[ItemKind, set[int]] = defaultdict(set)
    with changing_items([(kind, item_id) for kind, item_id, _ in described]) as conn:
        for kind, item_id, meta in described:
            store_meta(conn, kind, item_id, meta)
            changed[kind].add(item_id)
        for kind, ids in changed.items():
            refresh_items(conn, repo.project_scope, kind, sorted(ids))
    return len(described)
