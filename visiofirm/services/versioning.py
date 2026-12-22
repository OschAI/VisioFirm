"""Dataset versioning: commits, tags, branches, diffs and merges of annotations.

The model is git's, reduced to what a labelled dataset needs:

* A **blob** is one image's human annotations in canonical JSON, stored once
  per project under its SHA-256 (:data:`annotation_blob`). Images are
  immutable files, so only annotations are versioned.
* A **commit** is a manifest ``{image name: blob hash}`` plus a parent. An
  image whose annotations did not change costs nothing in a new commit.
* ``main`` has a working tree: the live ``annotation`` table every editor
  writes to. Committing snapshots it.
* Any other **branch** keeps its working state as an overlay
  (:data:`branch_entry`) of images that differ from the branch's head commit,
  so an agent or a team can work without touching ``main``.
* A **tag** names a commit forever; exporting from a tag is reproducible.

Merging is three-way per image against the merge base: an image changed only
on the branch takes the branch's version, one changed only on the target keeps
it, and one changed on both to different results is a conflict.
"""

from __future__ import annotations

import hashlib
import json
import os
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update

from visiofirm import events
from visiofirm.actor import current as current_actor
from visiofirm.db.engine import among, atomic, connection, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository, _geometry, insert_ignore
from visiofirm.db.tables import (
    annotation,
    annotation_blob,
    branch_entry,
    dataset_commit,
    dataset_ref,
    image,
)
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, Mask, Polygon
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.fields import dump_values, readable_values
from visiofirm.services import history

MAIN = "main"
# A ref naming the empty dataset, so "diff since nothing" works before a first commit.
EMPTY_REF = "@empty"
EMPTY = hashlib.sha256(b"[]").hexdigest()
_NAME_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./")


def _r(value: float) -> float:
    return round(float(value), 3)


# --------------------------------------------------------------------------- blobs
def home_task(repo: ProjectRepository) -> int | None:
    """The task a blob's annotations belong to unless they say otherwise.

    The project's oldest task -- a preset's only one, the one migration 0014
    gave it -- archived or not, so moving or archiving tasks never re-files
    what history holds.
    """
    return min((t.task_id for t in repo.tasks(archived=True)), default=None)


def canonical(annotations: Iterable[Annotation], home: int | None) -> list[dict[str, Any]]:
    """The content of an image's annotations, independent of row ids and authors.

    An annotation of any task but ``home`` names its task, so a preset's
    content -- and its hash -- is what it was before projects had tasks.
    """
    items = []
    for a in annotations:
        if a.is_prediction:
            continue
        item: dict[str, Any] = {"label": a.label, "kind": str(a.kind)}
        if a.task_id is not None and a.task_id != home:
            item["task"] = a.task_id
        if a.box is not None:
            item["bbox"] = [_r(v) for v in a.box.xywh]
        if a.rotation:
            item["rotation"] = _r(a.rotation)
        if a.polygon is not None:
            item["polygon"] = [_r(v) for v in a.polygon.points]
        if a.mask is not None:
            item["mask"] = a.mask.as_values()
        if a.box3d is not None:
            item["box3d"] = {k: _r(v) for k, v in a.box3d.as_values().items()}
        if a.geometry is not None:
            item["geometry"] = a.geometry
        if a.attributes:
            item["attributes"] = json.loads(a.attributes)
        if a.text is not None:
            item["text"] = a.text
        if a.reading_order is not None:
            item["reading_order"] = a.reading_order
        if a.text_meta is not None:
            item["text_meta"] = json.loads(a.text_meta)
        if a.track_id is not None:
            item["track_id"] = a.track_id
        items.append(item)
    return sorted(items, key=lambda i: json.dumps(i, sort_keys=True))


def blob_hash(content: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def to_annotations(content: list[dict[str, Any]], home: int | None = None) -> list[Annotation]:
    out = []
    for item in content:
        if item["kind"] == AnnotationKind.MASK and "mask" not in item:
            raise ValidationFailed(
                "This version was committed before VisioFirm 2.0, which did not keep a label map's pixels: "
                "commit the project again",
                label=item["label"],
            )
        out.append(
            Annotation(
                label=item["label"],
                kind=AnnotationKind(item["kind"]),
                box=BBox.from_sequence(item["bbox"]) if item.get("bbox") else None,
                polygon=Polygon.from_flat(item["polygon"]) if item.get("polygon") else None,
                mask=Mask.from_values(item["mask"]) if item.get("mask") else None,
                box3d=Box3D.from_values(item["box3d"]) if item.get("box3d") else None,
                rotation=float(item.get("rotation", 0.0)),
                task_id=item.get("task", home),
                geometry=item.get("geometry"),
                attributes=dump_values(readable_values(item.get("attributes") or {})),
                text=item.get("text"),
                reading_order=item.get("reading_order"),
                text_meta=json.dumps(item["text_meta"], sort_keys=True) if item.get("text_meta") else None,
                track_id=item.get("track_id"),
            )
        )
    return out


def store_blobs(project_id: int, contents: Iterable[list[dict[str, Any]]]) -> list[str]:
    rows, hashes = {}, []
    for content in contents:
        digest = blob_hash(content)
        hashes.append(digest)
        if content:
            rows[digest] = json.dumps(content, sort_keys=True, separators=(",", ":"))
    # Label maps make for large blobs: between two chunks another writer gets its turn.
    for chunk in _chunks(list(rows.items()), 100):
        with transaction() as conn:
            conn.execute(
                insert_ignore(conn, annotation_blob),
                [{"project_id": project_id, "hash": h, "content": c} for h, c in chunk],
            )
    return hashes


def load_blobs(project_id: int, hashes: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    wanted = {h for h in hashes if h != EMPTY}
    found: dict[str, list[dict[str, Any]]] = {EMPTY: []}
    for chunk in _chunks(sorted(wanted), 500):
        with connection() as conn:
            for row in conn.execute(
                select(annotation_blob.c.hash, annotation_blob.c.content).where(
                    annotation_blob.c.project_id == project_id, annotation_blob.c.hash.in_(chunk)
                )
            ):
                found[row.hash] = json.loads(row.content)
    return found


def _chunks(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def image_key(path: str) -> str:
    return os.path.basename(path)


# ----------------------------------------------------------------------- manifests
def working_contents(repo: ProjectRepository) -> dict[str, list[dict[str, Any]]]:
    """``main``'s working tree: the live human annotations of each image that has some."""
    grouped = repo.annotations_by_image(predictions=False)
    names = repo.filenames(grouped)
    home = home_task(repo)
    return {names[image_id]: canonical(items, home) for image_id, items in grouped.items() if items}


def working_manifest(repo: ProjectRepository, *, store: bool = True) -> dict[str, str]:
    """:func:`working_contents` as a manifest.

    Its blobs are stored for whoever reads or commits them; comparing hashes
    does without, and then nothing is written.
    """
    found = working_contents(repo)
    contents = found.values()
    hashes = store_blobs(repo.project_id, contents) if store else map(blob_hash, contents)
    return dict(zip(found, hashes, strict=True))


def _pack(manifest: dict[str, str]) -> bytes:
    return zlib.compress(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode())


def _unpack(raw: bytes) -> dict[str, str]:
    return json.loads(zlib.decompress(raw))


@dataclass(frozen=True, slots=True)
class Commit:
    sha: str
    parent: str | None
    merge_parent: str | None
    branch: str
    message: str
    author_id: int | None
    origin: str | None
    created_at: str
    stats: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "parent": self.parent,
            "merge_parent": self.merge_parent,
            "branch": self.branch,
            "message": self.message,
            "author_id": self.author_id,
            "origin": self.origin,
            "created_at": self.created_at,
            "stats": self.stats,
        }


# Everything but the manifest, which grows with the project and only a checkout reads.
_COMMIT = [column for column in dataset_commit.c if column.name != "manifest"]


def _commit(row: Any) -> Commit:
    created = row.created_at
    return Commit(
        sha=row.sha,
        parent=row.parent_sha,
        merge_parent=row.merge_parent_sha,
        branch=row.branch,
        message=row.message,
        author_id=row.author_id,
        origin=row.origin,
        created_at=created.isoformat() if isinstance(created, datetime) else str(created),
        stats=json.loads(row.stats or "{}"),
    )


def get_commit(repo: ProjectRepository, sha: str) -> Commit:
    with connection() as conn:
        row = conn.execute(
            select(*_COMMIT).where(
                dataset_commit.c.project_id == repo.project_id, dataset_commit.c.sha.like(f"{sha}%")
            )
        ).all()
    if not row:
        raise NotFound("Commit not found", sha=sha)
    if len(row) > 1:
        raise ValidationFailed("Ambiguous commit prefix", sha=sha)
    return _commit(row[0])


def commit_manifest(repo: ProjectRepository, sha: str) -> dict[str, str]:
    with connection() as conn:
        raw = conn.execute(
            select(dataset_commit.c.manifest).where(
                dataset_commit.c.project_id == repo.project_id, dataset_commit.c.sha == sha
            )
        ).scalar_one_or_none()
    if raw is None:
        raise NotFound("Commit not found", sha=sha)
    return _unpack(raw)


# ---------------------------------------------------------------------------- refs
@dataclass(frozen=True, slots=True)
class Ref:
    name: str
    kind: str
    commit_sha: str | None
    protected: bool
    created_by: int | None
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "commit": self.commit_sha,
            "protected": self.protected,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


def _ref(row: Any) -> Ref:
    created = row.created_at
    return Ref(
        row.name,
        row.kind,
        row.commit_sha,
        bool(row.protected),
        row.created_by,
        created.isoformat() if isinstance(created, datetime) else str(created),
    )


def refs(repo: ProjectRepository, kind: str | None = None) -> list[Ref]:
    statement = select(dataset_ref).where(dataset_ref.c.project_id == repo.project_id)
    if kind:
        statement = statement.where(dataset_ref.c.kind == kind)
    with connection() as conn:
        rows = conn.execute(statement.order_by(dataset_ref.c.kind, dataset_ref.c.name)).all()
    found = [_ref(r) for r in rows]
    if kind in (None, "branch") and not any(r.kind == "branch" and r.name == MAIN for r in found):
        found.insert(0, Ref(MAIN, "branch", None, False, None, ""))
    return found


def get_ref(repo: ProjectRepository, name: str, kind: str | None = None) -> Ref | None:
    for ref in refs(repo, kind):
        if ref.name == name:
            return ref
    return None


def _set_ref(repo: ProjectRepository, name: str, kind: str, sha: str | None, **extra: Any) -> None:
    with transaction() as conn:
        exists = conn.execute(
            select(dataset_ref.c.id).where(
                dataset_ref.c.project_id == repo.project_id,
                dataset_ref.c.kind == kind,
                dataset_ref.c.name == name,
            )
        ).first()
        if exists:
            conn.execute(
                update(dataset_ref).where(dataset_ref.c.id == exists.id).values(commit_sha=sha, **extra)
            )
        else:
            conn.execute(
                insert(dataset_ref).values(
                    project_id=repo.project_id,
                    name=name,
                    kind=kind,
                    commit_sha=sha,
                    created_by=current_actor().user_id,
                    **extra,
                )
            )


def head(repo: ProjectRepository, branch: str = MAIN) -> str | None:
    ref = get_ref(repo, branch, "branch")
    return ref.commit_sha if ref else None


def validate_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 120 or set(name) - _NAME_OK or name.startswith(("/", ".")) or ".." in name:
        raise ValidationFailed("Ref names use letters, digits, '-', '_', '.', '/'", name=name)
    return name


def resolve(repo: ProjectRepository, ref: str | None) -> tuple[str, str | None]:
    """``(kind, commit sha)`` for a branch, tag or commit name.

    ``kind`` is ``"working"`` for ``main`` (read the live table), ``"branch"``
    for another branch, ``"commit"`` for a tag or a sha (read-only).
    """
    if ref in (None, "", MAIN):
        return "working", head(repo)
    if ref == EMPTY_REF:
        return "commit", None
    branch = get_ref(repo, ref, "branch")
    if branch is not None:
        return "branch", branch.commit_sha
    tag = get_ref(repo, ref, "tag")
    if tag is not None:
        return "commit", tag.commit_sha
    return "commit", get_commit(repo, ref).sha


def _overlay(repo: ProjectRepository, branch: str) -> dict[int, str]:
    with connection() as conn:
        rows = conn.execute(
            select(branch_entry.c.image_id, branch_entry.c.blob_hash).where(
                branch_entry.c.project_id == repo.project_id, branch_entry.c.branch == branch
            )
        ).all()
    return {r.image_id: r.blob_hash for r in rows}


def manifest_of(repo: ProjectRepository, ref: str | None, *, store: bool = True) -> dict[str, str]:
    """The full manifest a ref denotes right now (including uncommitted work); see :func:`working_manifest`."""
    kind, sha = resolve(repo, ref)
    if kind == "working":
        return working_manifest(repo, store=store)
    base = commit_manifest(repo, sha) if sha else {}
    if kind == "branch":
        names = {r.image_id: image_key(r.path) for r in repo.images()}
        for image_id, digest in _overlay(repo, ref).items():
            if image_id not in names:
                continue
            if digest == EMPTY:
                base.pop(names[image_id], None)
            else:
                base[names[image_id]] = digest
    return base


# ----------------------------------------------------------------- reading a ref
def annotations_at(repo: ProjectRepository, image_id: int, ref: str | None) -> list[Annotation]:
    """One image's human annotations as a ref sees them."""
    kind, sha = resolve(repo, ref)
    if kind == "working":
        return repo.annotations(image_id, predictions=False)
    found = _held(repo, image_id, kind, ref, sha)
    return [a for a in found if repo.scope is None or a.task_id == repo.scope.task_id]


def _held(
    repo: ProjectRepository, image_id: int, kind: str, ref: str | None, sha: str | None
) -> list[Annotation]:
    """Every task's annotations a branch or commit holds for one image."""
    record = repo.require_image_by_id(image_id)
    digest = None
    if kind == "branch":
        digest = _overlay(repo, ref).get(image_id)
    if digest is None:
        digest = (commit_manifest(repo, sha) if sha else {}).get(image_key(record.path), EMPTY)
    return to_annotations(load_blobs(repo.project_id, [digest])[digest], home_task(repo))


def write_branch(
    repo: ProjectRepository, branch: str, image_id: int, annotations: Sequence[Annotation]
) -> str:
    """Save one image's annotations on a branch's overlay."""
    if branch == MAIN:
        raise ValidationFailed("main is written through the normal annotation endpoints")
    ref = get_ref(repo, branch, "branch")
    if ref is None:
        raise NotFound("Branch not found", branch=branch)
    record = repo.require_image_by_id(image_id)
    if repo.scope is not None:
        # Bound to one task: the image's other tasks keep what the branch holds for them.
        held = _held(repo, image_id, "branch", branch, ref.commit_sha)
        annotations = [*(a for a in held if a.task_id != repo.scope.task_id), *annotations]
    content = canonical(annotations, home_task(repo))
    (digest,) = store_blobs(repo.project_id, [content])
    base = (commit_manifest(repo, ref.commit_sha) if ref.commit_sha else {}).get(
        image_key(record.path), EMPTY
    )
    with transaction() as conn:
        conn.execute(
            delete(branch_entry).where(
                branch_entry.c.project_id == repo.project_id,
                branch_entry.c.branch == branch,
                branch_entry.c.image_id == image_id,
            )
        )
        if digest != base:
            conn.execute(
                insert(branch_entry).values(
                    project_id=repo.project_id,
                    branch=branch,
                    image_id=image_id,
                    blob_hash=digest,
                    updated_by=current_actor().user_id,
                )
            )
    events.emit("branch.written", project_id=repo.project_id, target=f"{branch}:{record.path}", blob=digest)
    return digest


# -------------------------------------------------------------------------- commit
def _stats(
    repo: ProjectRepository, manifest: dict[str, str], parent: dict[str, str] | None
) -> dict[str, Any]:
    blobs = load_blobs(repo.project_id, manifest.values())
    per_class: dict[str, int] = {}
    total = 0
    for digest in manifest.values():
        for item in blobs.get(digest, []):
            per_class[item["label"]] = per_class.get(item["label"], 0) + 1
            total += 1
    stats: dict[str, Any] = {"images": len(manifest), "annotations": total, "classes": per_class}
    if parent is not None:
        changed = {k for k in set(manifest) | set(parent) if manifest.get(k) != parent.get(k)}
        stats["images_changed"] = len(changed)
    return stats


def commit(
    repo: ProjectRepository,
    message: str,
    *,
    branch: str = MAIN,
    allow_empty: bool = False,
    merge_parent: str | None = None,
    manifest: dict[str, str] | None = None,
    write: Callable[[], None] | None = None,
) -> Commit:
    """Snapshot a branch's current state, or ``manifest``, as a new commit and advance the branch.

    ``write`` brings the project to that state: it is stored together with the commit, or not at all.
    """
    who = current_actor()
    if branch != MAIN and get_ref(repo, branch, "branch") is None:
        raise NotFound("Branch not found", branch=branch)
    parent = head(repo, branch)
    manifest = manifest if manifest is not None else manifest_of(repo, branch)
    parent_manifest = commit_manifest(repo, parent) if parent else None
    if parent_manifest == manifest and not allow_empty and merge_parent is None:
        raise ValidationFailed("Nothing to commit: the annotations match the last commit", branch=branch)
    created = datetime.now(UTC)
    packed = _pack(manifest)
    sha = hashlib.sha1(
        b"\0".join(
            [
                (parent or "").encode(),
                (merge_parent or "").encode(),
                hashlib.sha256(packed).hexdigest().encode(),
                message.encode(),
                str(who.user_id).encode(),
                created.isoformat().encode(),
            ]
        )
    ).hexdigest()
    stats = _stats(repo, manifest, parent_manifest)
    with atomic(), transaction() as conn:
        if head(repo, branch) != parent:
            raise Conflict("Someone else committed at the same time: try again", branch=branch)
        if write is not None:
            write()
        conn.execute(
            insert(dataset_commit).values(
                project_id=repo.project_id,
                sha=sha,
                parent_sha=parent,
                merge_parent_sha=merge_parent,
                branch=branch,
                message=message,
                author_id=who.user_id,
                origin=who.origin,
                manifest=packed,
                stats=json.dumps(stats),
                created_at=created,
            )
        )
        if branch != MAIN:
            # The overlay was relative to the old head; the new head contains it.
            conn.execute(
                delete(branch_entry).where(
                    branch_entry.c.project_id == repo.project_id, branch_entry.c.branch == branch
                )
            )
        _set_ref(repo, branch, "branch", sha)
    events.emit(
        "commit.created", project_id=repo.project_id, target=sha, branch=branch, message=message, stats=stats
    )
    return get_commit(repo, sha)


def log(repo: ProjectRepository, ref: str | None = None, *, limit: int = 100) -> list[Commit]:
    """Commits reachable from a ref, newest first (first-parent and merge parents)."""
    kind, sha = resolve(repo, ref)
    with connection() as conn:
        rows = conn.execute(select(*_COMMIT).where(dataset_commit.c.project_id == repo.project_id)).all()
    by_sha = {r.sha: _commit(r) for r in rows}
    seen: list[Commit] = []
    stack = [sha] if sha else []
    visited: set[str] = set()
    while stack and len(seen) < limit:
        current = stack.pop(0)
        if current in visited or current not in by_sha:
            continue
        visited.add(current)
        found = by_sha[current]
        seen.append(found)
        stack.extend(p for p in (found.parent, found.merge_parent) if p)
    return sorted(seen, key=lambda c: c.created_at, reverse=True)


def ancestors(repo: ProjectRepository, sha: str | None) -> list[str]:
    return [c.sha for c in log(repo, sha, limit=100_000)] if sha else []


def merge_base(repo: ProjectRepository, a: str | None, b: str | None) -> str | None:
    if not a or not b:
        return None
    theirs = set(ancestors(repo, b))
    for candidate in ancestors(repo, a):
        if candidate in theirs:
            return candidate
    return None


# ---------------------------------------------------------------------------- tags
def create_tag(repo: ProjectRepository, name: str, ref: str | None = None, *, protected: bool = False) -> Ref:
    name = validate_name(name)
    if get_ref(repo, name, "tag") is not None:
        raise Conflict("Tag already exists", tag=name)
    kind, sha = resolve(repo, ref)
    if kind == "working" or kind == "branch":
        sha = head(repo, ref or MAIN)
    if not sha:
        raise ValidationFailed("Nothing to tag: commit first", ref=ref or MAIN)
    _set_ref(repo, name, "tag", sha, protected=protected)
    events.emit("tag.created", project_id=repo.project_id, target=name, commit=sha)
    return get_ref(repo, name, "tag")


def delete_ref(repo: ProjectRepository, name: str, kind: str, *, force: bool = False) -> None:
    if kind == "branch" and name == MAIN:
        raise ValidationFailed("main cannot be deleted")
    ref = get_ref(repo, name, kind)
    if ref is None:
        raise NotFound(f"{kind.title()} not found", name=name)
    if ref.protected and not force:
        raise ValidationFailed(f"Protected {kind}s cannot be deleted", name=name)
    with transaction() as conn:
        conn.execute(
            delete(dataset_ref).where(
                dataset_ref.c.project_id == repo.project_id,
                dataset_ref.c.kind == kind,
                dataset_ref.c.name == name,
            )
        )
        if kind == "branch":
            conn.execute(
                delete(branch_entry).where(
                    branch_entry.c.project_id == repo.project_id, branch_entry.c.branch == name
                )
            )
    events.emit(f"{kind}.deleted", project_id=repo.project_id, target=name)


def set_protected(repo: ProjectRepository, name: str, kind: str, protected: bool) -> Ref:
    ref = get_ref(repo, name, kind)
    if ref is None or (kind == "branch" and name == MAIN and ref.created_at == ""):
        if kind == "branch" and name == MAIN:
            _set_ref(repo, MAIN, "branch", head(repo))
        else:
            raise NotFound(f"{kind.title()} not found", name=name)
    with transaction() as conn:
        conn.execute(
            update(dataset_ref)
            .where(
                dataset_ref.c.project_id == repo.project_id,
                dataset_ref.c.kind == kind,
                dataset_ref.c.name == name,
            )
            .values(protected=protected)
        )
    return get_ref(repo, name, kind)


# ------------------------------------------------------------------------ branches
def create_branch(repo: ProjectRepository, name: str, start: str | None = None) -> Ref:
    """A new branch at ``start`` (default: ``main``'s head, committing nothing)."""
    name = validate_name(name)
    if name == MAIN or get_ref(repo, name, "branch") is not None:
        raise Conflict("Branch already exists", branch=name)
    kind, sha = resolve(repo, start)
    if kind in ("working", "branch"):
        sha = head(repo, start or MAIN)
    if kind == "working" and sha is None:
        # main has never been committed: branch from a first snapshot of it.
        sha = commit(repo, "Initial snapshot", allow_empty=True).sha
    _set_ref(repo, name, "branch", sha)
    events.emit("branch.created", project_id=repo.project_id, target=name, commit=sha)
    return get_ref(repo, name, "branch")


# ---------------------------------------------------------------------------- diff
def _iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    if "bbox" not in a or "bbox" not in b:
        return 1.0 if a.get("polygon") == b.get("polygon") and a.get("box3d") == b.get("box3d") else 0.0
    return BBox.from_sequence(a["bbox"]).iou(BBox.from_sequence(b["bbox"]))


def diff_items(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """Per-annotation changes between two versions of one image."""
    old_left = list(old)
    new_left = []
    for item in new:
        if item in old_left:
            old_left.remove(item)
        else:
            new_left.append(item)
    relabeled, moved = [], []
    for item in list(new_left):
        best = max(old_left, key=lambda o: _iou(o, item), default=None)
        if best is None:
            continue
        overlap = _iou(best, item)
        if overlap >= 0.9 and best["label"] != item["label"]:
            relabeled.append({"from": best["label"], "to": item["label"], "annotation": item})
        elif overlap >= 0.3 and best["label"] == item["label"]:
            moved.append({"before": best, "after": item})
        else:
            continue
        old_left.remove(best)
        new_left.remove(item)
    return {"added": new_left, "removed": old_left, "relabeled": relabeled, "moved": moved}


def diff(repo: ProjectRepository, a: str | None, b: str | None, *, detail_limit: int = 200) -> dict[str, Any]:
    live: dict[str, list[dict[str, Any]]] = {}  # blobs of the working tree, which nothing has stored

    def manifest(ref: str | None) -> dict[str, str]:
        if resolve(repo, ref)[0] != "working":
            return manifest_of(repo, ref)
        contents = working_contents(repo)
        hashes = {key: blob_hash(content) for key, content in contents.items()}
        live.update((hashes[key], content) for key, content in contents.items())
        return hashes

    left, right = manifest(a), manifest(b)
    changed = sorted(k for k in set(left) | set(right) if left.get(k) != right.get(k))
    wanted = {side.get(k, EMPTY) for side in (left, right) for k in changed}
    blobs = live | load_blobs(repo.project_id, wanted - live.keys())
    summary = {"images_changed": len(changed), "added": 0, "removed": 0, "relabeled": 0, "moved": 0}
    relabels: dict[str, int] = {}
    images = []
    for key in changed:
        change = diff_items(blobs[left.get(key, EMPTY)], blobs[right.get(key, EMPTY)])
        for part in ("added", "removed", "relabeled", "moved"):
            summary[part] += len(change[part])
        for r in change["relabeled"]:
            relabels[f"{r['from']}->{r['to']}"] = relabels.get(f"{r['from']}->{r['to']}", 0) + 1
        if len(images) < detail_limit:
            images.append({"image": key, **change})
    return {"from": a or MAIN, "to": b or MAIN, "summary": summary, "relabels": relabels, "images": images}


# --------------------------------------------------------------------------- merge
@dataclass(slots=True)
class MergePlan:
    apply: dict[str, str]  # image -> blob to write into the target
    conflicts: list[str]
    base: str | None


def plan_merge(repo: ProjectRepository, source: str, target: str = MAIN) -> MergePlan:
    source_head = head(repo, source)
    target_head = head(repo, target)
    base_sha = merge_base(repo, source_head, target_head) if target_head else None
    base = commit_manifest(repo, base_sha) if base_sha else {}
    theirs = manifest_of(repo, source, store=False)
    ours = manifest_of(repo, target, store=False)
    apply, conflicts = {}, []
    for key in sorted(set(base) | set(theirs) | set(ours)):
        b, t, o = base.get(key, EMPTY), theirs.get(key, EMPTY), ours.get(key, EMPTY)
        if t == b or t == o:
            continue  # unchanged on the source, or both sides agree
        if o == b:
            apply[key] = t
        else:
            conflicts.append(key)
    return MergePlan(apply, conflicts, base_sha)


def _merged_row(item: Annotation, image_id: int, source: str) -> dict[str, Any]:
    return {
        "image_id": image_id,
        "user_id": current_actor().user_id,
        "kind": str(item.kind),
        "label": item.label,
        "confidence": None,
        "origin": f"merge:{source}",
        **_geometry(item),
    }


def merge(
    repo: ProjectRepository,
    source: str,
    target: str = MAIN,
    *,
    message: str | None = None,
    strategy: str = "fail",
) -> dict[str, Any]:
    """Merge ``source`` into ``target`` and record a merge commit on the target.

    ``strategy`` decides conflicts: ``fail`` refuses the merge, ``theirs``
    takes the source's version, ``ours`` keeps the target's.
    """
    if strategy not in ("fail", "theirs", "ours"):
        raise ValidationFailed("strategy is fail, theirs or ours", strategy=strategy)
    plan = plan_merge(repo, source, target)
    if plan.conflicts and strategy == "fail":
        raise Conflict("Merge conflicts", images=plan.conflicts[:50], count=len(plan.conflicts))
    theirs = manifest_of(repo, source)
    writes = dict(plan.apply)
    if strategy == "theirs":
        writes.update({k: theirs.get(k, EMPTY) for k in plan.conflicts})
    by_name = {image_key(r.path): r.image_id for r in repo.images()}
    writes = {key: digest for key, digest in writes.items() if key in by_name}
    manifest = manifest_of(repo, target)
    rows: list[dict[str, Any]] = []
    if target == MAIN:
        # Archived tasks are frozen: a merge writes only the active tasks' work.
        active, home = {t.task_id for t in repo.tasks()}, home_task(repo)
        blobs = load_blobs(repo.project_id, writes.values())
        contents = []
        for key, digest in writes.items():
            items = [a for a in to_annotations(blobs[digest], home) if a.task_id in active]
            rows += (_merged_row(item, by_name[key], source) for item in items)
            contents.append(canonical(items, home))
        writes = dict(zip(writes, store_blobs(repo.project_id, contents), strict=True))
    manifest = {key: digest for key, digest in (manifest | writes).items() if digest != EMPTY}
    changed = [by_name[key] for key in writes]

    def write() -> None:
        with transaction() as conn:
            lock_rows(conn, image.c.id, changed)
            # Predictions on the image survive a merge; only human work is replaced.
            conn.execute(
                delete(annotation).where(
                    among(annotation.c.image_id, changed),
                    annotation.c.confidence.is_(None),
                    repo.in_scope(annotation),
                )
            )
            if rows:
                conn.execute(insert(annotation), rows)
        repo.mark_changed(changed)
        history.record_many(repo, changed, "merged")

    result = commit(
        repo,
        message or f"Merge branch '{source}' into {target}",
        branch=target,
        merge_parent=head(repo, source),
        manifest=manifest,
        write=write if target == MAIN else None,
    )
    events.emit(
        "branch.merged",
        project_id=repo.project_id,
        target=f"{source}->{target}",
        images=len(writes),
        conflicts=len(plan.conflicts),
        commit=result.sha,
    )
    return {"commit": result.as_dict(), "images_applied": len(writes), "conflicts": plan.conflicts}


# -------------------------------------------------------------------- snapshot repo
class SnapshotRepository(ProjectRepository):
    """A project as it was at a commit, for the exporters.

    Overrides only what :class:`~visiofirm.exporter.VFExporter` reads, so an
    export from a tag is the same code path as a live export.
    """

    def __init__(self, base: ProjectRepository, manifest: dict[str, str]) -> None:
        super().__init__(base.project_id, base.root)
        self._manifest = manifest
        self._blobs = load_blobs(base.project_id, manifest.values())
        self._home = home_task(base)

    def annotated_images(self):  # noqa: ANN201 - same as the parent
        if self.scope is None:
            return [r for r in self.images() if self._manifest.get(image_key(r.path), EMPTY) != EMPTY]
        held = self.annotations_by_image()
        return [r for r in self.images() if held.get(r.image_id)]

    def annotations_by_image(self, image_ids=None, *, predictions=False):  # noqa: ANN001,ANN201
        if predictions is True:
            return {}
        wanted = set(image_ids) if image_ids is not None else None
        out: dict[int, list[Annotation]] = {}
        for record in self.images():
            if wanted is not None and record.image_id not in wanted:
                continue
            digest = self._manifest.get(image_key(record.path), EMPTY)
            if digest != EMPTY:
                out[record.image_id] = [
                    replace(a, image_id=record.image_id)
                    for a in to_annotations(self._blobs[digest], self._home)
                    if self.scope is None or a.task_id == self.scope.task_id
                ]
        return out

    def annotations(self, image_id, *, predictions=None):  # noqa: ANN001,ANN201
        return self.annotations_by_image([image_id], predictions=predictions).get(image_id, [])

    def videos_with_annotations(self):  # noqa: ANN201
        return []

    def image_splits(self) -> dict[str, str]:
        """Split assignments are live project bookkeeping, not part of a version snapshot."""
        return {}


def snapshot(repo: ProjectRepository, ref: str) -> SnapshotRepository:
    return SnapshotRepository(repo, manifest_of(repo, ref))


def counts(repo: ProjectRepository) -> dict[str, int]:
    with connection() as conn:
        commits = conn.execute(
            select(func.count())
            .select_from(dataset_commit)
            .where(dataset_commit.c.project_id == repo.project_id)
        ).scalar_one()
    return {"commits": commits, "branches": len(refs(repo, "branch")), "tags": len(refs(repo, "tag"))}


def uncommitted(repo: ProjectRepository, branch: str = MAIN) -> int:
    """How many images differ from the branch head."""
    sha = head(repo, branch)
    base = commit_manifest(repo, sha) if sha else {}
    now = manifest_of(repo, branch, store=False)
    return sum(1 for k in set(base) | set(now) if base.get(k) != now.get(k))


__all__ = [
    "MAIN",
    "Commit",
    "Ref",
    "annotations_at",
    "commit",
    "create_branch",
    "create_tag",
    "diff",
    "log",
    "manifest_of",
    "merge",
    "plan_merge",
    "resolve",
    "snapshot",
    "write_branch",
]
