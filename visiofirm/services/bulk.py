"""Bulk actions on selected images or on every image matching a filter.

Every action runs as a background job (the W2 tray card follows it, with
counts and progress), so a project of 100k images never blocks a request. The
target is either the selected filenames or the same structured filter tree the
image browser uses.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, JsonValue

from visiofirm import events
from visiofirm.accounts.access import project_root, require_right_to_change
from visiofirm.core.actor import Actor, Channel, acting_as
from visiofirm.core.fields import AttributeDef, clean_value
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.answers import Answer
from visiofirm.db.columns.stored import refresh_items
from visiofirm.db.engine import after_commit, connection
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound, ValidationFailed, VisioFirmError
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.bulk import BulkAction, BulkRequest
from visiofirm.services import kept_exports, workflow
from visiofirm.services.annotating import rejecting
from visiofirm.services.filter_rules import image_rules
from visiofirm.services.jobs import JobHandle, Right
from visiofirm.services.media import deletion
from visiofirm.services.project_schema.reading import read_schema

CHUNK = 200
SPLIT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")


def require_rights(repo: ProjectRepository, body: BulkRequest, user_id: int) -> Right:
    """Handing out work, accepting, rejecting on more than one image, and a status in a reviewer's place are a
    reviewer's; deleting, exporting and setting splits are named to plugins as they are elsewhere.

    Asked of all the images together: the job takes them a batch at a time. Returns the right, which its
    person must still have when the job starts.
    """
    if body.action in ("assign", "accept_predictions"):
        require_right_to_change(repo.folder, "review")
        return "review"
    if body.action == "delete":
        require_right_to_change(repo.folder, "media")
        return "media"
    if body.action == "export":
        require_right_to_change(repo.folder, "export")
        return "export"
    if body.action == "split":
        require_right_to_change(repo.folder, "settings")
        return "settings"
    if body.action not in ("status", "discard_predictions"):
        return "write"
    try:
        there = resolve_targets(repo, body, user_id)
    except VisioFirmError:
        return "write"  # the job says what is wrong with them
    if body.stage is not None and body.action == "status":
        return "review" if workflow.require_to_move(repo, there, user_id, body.stage) else "write"
    losing = repo.predictions.images(replace(_proposals_of(body), image_ids=there))
    reviews = rejecting.require_right(repo, losing, otherwise="Reject them image by image")
    return "review" if reviews else "write"


def resolve_targets(repo: ProjectRepository, body: BulkRequest, user_id: int | None = None) -> list[int]:
    """The image ids the action applies to: the selected files, or the filter's matches."""
    if body.images is not None:
        named = repo.images.ids_named(body.images)
        missing = [name for name in body.images if name not in named]
        if missing:
            raise NotFound("Images not found in project", images=missing[:20], missing=len(missing))
        return list(dict.fromkeys(named[name] for name in body.images))
    queue_scope = None
    if body.queue is not None:
        if user_id is None:
            raise ValidationFailed("A queue filter needs the signed-in person")
        queue_scope = workflow.scope(repo, workflow.settings(repo), user_id, body.queue)
    rules = None if body.filter is None else image_rules(repo, body.filter)
    return repo.browser.ids(ImageFilter(rules=rules, queue=queue_scope))


@dataclass(frozen=True, slots=True)
class _Bulk:
    """One action on the images it was asked for."""

    repo: ProjectRepository
    asked: BulkRequest
    ids: list[int]
    handle: JobHandle
    actor: Actor
    user_id: int

    def report(self, processed: int, detail: str = "") -> None:
        total = len(self.ids)
        self.handle.progress(
            100.0 * processed / total if total else 100.0,
            detail or f"{processed}/{total} images",
            done=processed,
            total=total,
            items="images",
        )

    def in_batches(
        self, change: Callable[[list[int]], int], announce: Callable[[int], object] | None = None
    ) -> int:
        """Apply ``change`` to the images a batch at a time; returns how many it says it changed.

        Each batch is held, without those deleted since, and stored whole or not at all. Cancelled, or
        failing part way, the job keeps the batches already done, its last progress says how many images
        that is, and ``announce`` is told, as it is after a full run.
        """
        changed = 0
        self.report(0)
        try:
            for start in range(0, len(self.ids), CHUNK):
                self.handle.raise_if_cancelled()
                batch = self.ids[start : start + CHUNK]
                with self.repo.project_scope.holding(batch) as there:
                    done = change(there) if there else 0
                changed += done  # only now is it stored
                self.report(start + len(batch))
        finally:
            if announce is not None and changed:
                announce(changed)
        return changed


_Result = dict[str, JsonValue]


# ------------------------------------------------------------------------ tags
def _tag_field(doc: ProjectSchemaDocument, key: str | None) -> AttributeDef:
    """The field a tag goes to: the one with this key, else the first of the project's tags."""
    fields = {defn.key: defn for defn in doc.fields}
    if key:
        if key not in fields:
            raise ValidationFailed("Unknown item field", field=key, known=sorted(fields))
        defn = fields[key]
    else:
        tags = [defn for defn in doc.fields if (defn.group or "").lower() == "tags"]
        tags = tags or [defn for defn in doc.fields if defn.key in ("tags", "tag")]
        if not tags:
            raise ValidationFailed(
                "This project has no tag fields: add a choice or multi field in the group Tags"
            )
        defn = tags[0]
    if defn.type not in ("choice", "select", "multi"):
        raise ValidationFailed("Tags are choice or multi item fields", field=defn.key, type=defn.type)
    return defn


def _retagged(defn: AttributeDef, current: JsonValue, asked: BulkRequest) -> JsonValue:
    """The field's value with the tag added, removed or set; ``None`` or empty leaves it without one."""
    if asked.value is None:
        return None
    given: list[JsonValue] = asked.value if isinstance(asked.value, list) else [asked.value]
    had = current if isinstance(current, list) else []
    if asked.mode == "remove":
        if defn.type != "multi":
            return None if current in given else current
        value: JsonValue = list[JsonValue](tag for tag in had if tag not in given)
    elif not given:
        raise ValidationFailed("tag needs a value", field=defn.key)
    elif defn.type != "multi":
        value = given[0]
    else:
        value = given if asked.mode == "set" else had + given
    if value == []:
        return None
    try:
        return clean_value(defn, value)
    except ValueError as exc:
        raise ValidationFailed(f"{defn.key}: {exc}", field=defn.key) from None


def _tag(bulk: _Bulk) -> _Result:
    from visiofirm.services.responses.stored import response_etag

    repo, asked = bulk.repo, bulk.asked
    field = _tag_field(read_schema(repo), asked.field)
    if asked.mode != "remove":
        _retagged(field, None, asked)  # refused before any item is touched

    def change(there: list[int]) -> int:
        doc = read_schema(repo)  # held, no item is fitted to another schema before this is stored
        defn = _tag_field(doc, field.key)
        answers = repo.answers.of_images(there)
        with connection() as conn:
            for image_id in there:
                answer = answers.get(image_id) or Answer({}, doc.version, origin=bulk.actor.origin)
                values = {**answer.values, defn.key: _retagged(defn, answer.values.get(defn.key), asked)}
                if values[defn.key] in (None, "", []):
                    del values[defn.key]
                tagged = replace(answer, values=values, schema_version=doc.version)
                etag = response_etag(values, [], doc.version)
                repo.answers.put(conn, "image", image_id, tagged, etag=etag, replacing=image_id in answers)
            repo.project_scope.touch(conn, there)
            refresh_items(conn, repo.project_scope, "image", there)
        return len(there)

    def announce(count: int) -> None:
        events.emit(
            "images.tagged",
            project_id=repo.project_id,
            count=count,
            field=field.key,
            value=asked.value,
            mode=asked.mode,
        )

    return {"updated": bulk.in_batches(change, announce), "field": field.key}


# --------------------------------------------------------------- the other acts
def _assign(bulk: _Bulk) -> _Result:
    bulk.report(0, f"Assigning {len(bulk.ids)} images")
    if not bulk.ids:
        return {"images": 0, "tasks": 0}
    asked = bulk.asked
    made = workflow.assign_ids(
        bulk.repo, bulk.user_id, bulk.ids, to=list(asked.to), kind=asked.kind, split=asked.split_evenly
    )
    bulk.report(len(bulk.ids))
    return {"images": made.images, "tasks": made.tasks}


def _set_stage(bulk: _Bulk) -> _Result:
    stage = bulk.asked.stage
    assert stage is not None  # which the request makes sure of

    def change(there: list[int]) -> int:
        workflow.require_to_move(bulk.repo, there, bulk.user_id, stage)
        bulk.repo.images.set_stage(there, stage)
        return len(there)

    def announce(count: int) -> None:
        events.emit("images.status", project_id=bulk.repo.project_id, count=count, stage=stage)

    return {"updated": bulk.in_batches(change, announce), "stage": stage}


def _set_split(bulk: _Bulk) -> _Result:
    split = (bulk.asked.split or "").strip() or None
    if split is not None and not SPLIT_NAME.fullmatch(split):
        raise ValidationFailed("A split name is letters, digits, _ or - (at most 16)", split=bulk.asked.split)

    def change(there: list[int]) -> int:
        bulk.repo.images.set_split(there, split)
        return len(there)

    def announce(count: int) -> None:
        events.emit("images.split", project_id=bulk.repo.project_id, count=count, split=split)

    return {"updated": bulk.in_batches(change, announce), "split": split}


def _proposals_of(asked: BulkRequest) -> AnnotationScope:
    """The suggestions to accept, which are the sure ones unless it says otherwise, or to discard."""
    from visiofirm.services.annotating.proposals import least_sure

    accepting = asked.action == "accept_predictions"
    sure = least_sure(asked.min_confidence) if accepting else asked.min_confidence or 0.0
    return AnnotationScope(min_confidence=sure, origin=asked.origin, labels=asked.classes)


def _accept(bulk: _Bulk) -> _Result:
    from visiofirm.services.annotating import proposals

    wanted = _proposals_of(bulk.asked)
    return {
        "accepted": bulk.in_batches(
            lambda there: proposals.accept(bulk.repo, replace(wanted, image_ids=there))["accepted"]
        )
    }


def _discard(bulk: _Bulk) -> _Result:
    from visiofirm.services.annotating import proposals

    wanted = _proposals_of(bulk.asked)
    return {
        "deleted": bulk.in_batches(
            lambda there: proposals.discard(bulk.repo, replace(wanted, image_ids=there))["deleted"]
        )
    }


def _flag(bulk: _Bulk) -> _Result:
    reason = bulk.asked.reason.strip() or "Flagged in bulk"

    def change(there: list[int]) -> int:
        bulk.repo.flags.add_to_many(there, reason, origin=bulk.actor.origin, user_id=bulk.user_id)
        return len(there)

    def announce(count: int) -> None:
        events.emit("images.flagged", project_id=bulk.repo.project_id, count=count, reason=reason)

    return {"flagged": bulk.in_batches(change, announce)}


def _delete(bulk: _Bulk) -> _Result:
    names: list[str] = []

    def change(there: list[int]) -> int:
        removed = deletion.delete_images(bulk.repo, there)
        after_commit(lambda: names.extend(removed[: 100 - len(names)]))
        return len(removed)

    def announce(count: int) -> None:
        events.emit("images.deleted", project_id=bulk.repo.project_id, count=count, images=names)

    return {"deleted": bulk.in_batches(change, announce)}


def _export(bulk: _Bulk) -> _Result:
    from visiofirm.exporter import VFExporter
    from visiofirm.services.versions.snapshots import source_at

    repo, asked = bulk.repo, bulk.asked
    paths = repo.images.paths(bulk.ids)
    if not paths:
        raise ValidationFailed("No images match the selection")
    bulk.report(0, "Building the export")
    bulk.handle.raise_if_cancelled()
    source = source_at(repo, asked.ref)

    def build(folder: Path) -> Path:
        exporter = VFExporter(
            project=source,
            path=str(folder),
            format=asked.format.upper() if asked.format else None,
            tasks={key: value.upper() for key, value in asked.tasks.items()} if asked.tasks else None,
            selected_images=paths,
            split_choices=asked.split_choices or ["train"],
            split_ratios=asked.split_ratios or {"train": 100},
            extract_frames=asked.extract_frames,
            semantic=asked.semantic,
            unannotated=asked.unannotated,
        )
        return Path(exporter.export())

    kept = kept_exports.keep(repo, build)
    bulk.report(len(bulk.ids), f"Exported {kept.archive.name}")
    return {
        "token": kept.token,
        "filename": kept.archive.name,
        "url": kept.url,
        "images": kept.contents.images if kept.contents else len(paths),
        "contents": kept.contents.model_dump() if kept.contents else None,
        "missing": kept.missing.model_dump(),
    }


_ACTIONS: dict[BulkAction, Callable[[_Bulk], _Result]] = {
    "assign": _assign,
    "status": _set_stage,
    "accept_predictions": _accept,
    "discard_predictions": _discard,
    "split": _set_split,
    "tag": _tag,
    "flag": _flag,
    "delete": _delete,
    "export": _export,
}


def run_bulk(
    repo: ProjectRepository,
    body: BulkRequest,
    *,
    user_id: int,
    actor: Actor | None = None,
    handle: JobHandle,
) -> dict[str, JsonValue]:
    """Execute one bulk action against its resolution of matching images."""
    who = actor or Actor(user_id=user_id, kind="human", channel="web")
    with acting_as(who):
        ids = resolve_targets(repo, body, user_id)
        return _ACTIONS[body.action](_Bulk(repo, body, ids, handle, who, user_id))


class _Payload(BaseModel):
    """A bulk job as plain data."""

    project: str
    request: BulkRequest
    user_id: int
    actor_kind: str = "human"
    channel: Channel = "web"
    session_id: str | None = None


def run_bulk_payload(handle: JobHandle, payload: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Rebuild a bulk job from its plain-data payload (distributable workers)."""
    sent = _Payload.model_validate(payload)
    repo = ProjectRepository.open(project_root(sent.project))
    actor = Actor(
        user_id=sent.user_id, kind=sent.actor_kind, channel=sent.channel, session_id=sent.session_id
    )
    return run_bulk(repo, sent.request, user_id=sent.user_id, actor=actor, handle=handle)
