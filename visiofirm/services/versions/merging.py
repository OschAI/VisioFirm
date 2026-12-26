"""Merging a branch into another, or into ``main``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from functools import partial

from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.core.versions import EMPTY, UNKNOWN, Content, blob_hash, canonical, to_annotations
from visiofirm.db.engine import at_one_moment, atomic, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.services.track_links import dropping_emptied
from visiofirm.services.versions import restoring
from visiofirm.services.versions.committing import Merged, commit
from visiofirm.services.versions.contents import Version, contents_of, read_commit
from visiofirm.services.versions.lineage import merge_base
from visiofirm.services.versions.reading import read
from visiofirm.services.versions.refs import MAIN, head, hold_branches
from visiofirm.services.versions.tasks import VersionTasks
from visiofirm.services.versions.tracks_back import TracksBack, with_tracks


@dataclass(frozen=True, slots=True)
class MergePlan:
    apply: dict[str, str]  # image -> blob to write into the target
    conflicts: list[str]
    base: str | None


class MergeResult(TypedDict):
    commit: dict[str, JsonValue]
    images_applied: int
    conflicts: list[str]
    objects_left_out: int
    objects_without_track: int
    tracks_without_values: list[int]


def plan_merge(repo: ProjectRepository, source: str, target: str = MAIN) -> MergePlan:
    with at_one_moment():
        theirs, ours = read(repo, source), read(repo, target)
        return _plan(theirs, ours, *_base(repo, theirs.sha, ours.sha))


def _base(repo: ProjectRepository, theirs: str | None, ours: str | None) -> tuple[str | None, dict[str, str]]:
    """The commit both sides of a merge come from, and its images."""
    sha = merge_base(repo, theirs, ours)
    return sha, read_commit(repo, "commit", None, sha, None).images if sha else {}


def _plan(source: Version, target: Version, base_sha: str | None, base: dict[str, str]) -> MergePlan:
    theirs, ours = source.images, target.images
    apply: dict[str, str] = {}
    conflicts: list[str] = []
    for key in sorted({*base, *theirs, *ours}):
        b, t, o = base.get(key, EMPTY), theirs.get(key, EMPTY), ours.get(key, EMPTY)
        if t in (b, o):
            continue  # unchanged on the source, or both sides agree
        if o == b:
            apply[key] = t
        else:
            conflicts.append(key)
    return MergePlan(apply, conflicts, base_sha)


@dataclass(slots=True)
class _Incoming:
    """What a merge puts on the images of its target: the hash of each one's objects, and those by hash."""

    images: dict[str, str]
    contents: dict[str, Content]
    left_out: int = 0  # objects of tasks that main has no place for
    tracks: TracksBack = field(default_factory=TracksBack)


def merge(
    repo: ProjectRepository,
    source: str,
    target: str = MAIN,
    *,
    message: str | None = None,
    strategy: str = "fail",
) -> MergeResult:
    """Merge ``source`` into ``target`` and record a merge commit on the target.

    ``strategy`` decides conflicts: ``fail`` refuses the merge, ``theirs``
    takes the source's version, ``ours`` keeps the target's. ``main`` has no
    place for the objects of a deleted or archived task: they are left out,
    and counted. So are those whose track has another class there by now,
    which come without it; a track that is gone comes back, but not its values.
    """
    if strategy not in ("fail", "theirs", "ours"):
        raise ValidationFailed("strategy is fail, theirs or ours", strategy=strategy)
    with atomic(), transaction() as conn:
        hold_branches(conn, repo, source, target)
        theirs = read(repo, source)
        base_sha, base = _base(repo, theirs.sha, head(repo, target))
        # Held before the target is read: what is saved on main until then is part of the plan.
        by_name = restoring.hold_named(repo, {name for name, _ in theirs.images.items() ^ base.items()})
        ours = read(repo, target)
        plan = _plan(theirs, ours, base_sha, base)
        if plan.conflicts and strategy == "fail":
            raise Conflict("Merge conflicts", images=plan.conflicts[:50], count=len(plan.conflicts))
        taken = [*plan.apply, *(plan.conflicts if strategy == "theirs" else ())]
        images = {key: theirs.images.get(key, EMPTY) for key in taken if key in by_name}
        incoming = _Incoming(images, contents_of(repo, theirs, only=images.values()))
        write = None
        if target == MAIN:
            found = _for_main(repo, incoming, by_name)
            write = partial(_write_main, repo, found, source, theirs.tasks)
        merged = Merged(
            version=_with_incoming(ours, incoming),
            sources=[theirs.tasks] if theirs.tasks else [],
            parent=theirs.sha,
            write=write,
        )
        made = commit(repo, message or f"Merge branch '{source}' into {target}", branch=target, merged=merged)
    events.emit(
        "branch.merged",
        project_id=repo.project_id,
        target=f"{source}->{target}",
        images=len(incoming.images),
        conflicts=len(plan.conflicts),
        objects_left_out=incoming.left_out,
        **asdict(incoming.tracks),
        commit=made.sha,
    )
    return {
        "commit": made.as_dict(),
        "images_applied": len(incoming.images),
        "conflicts": plan.conflicts,
        "objects_left_out": incoming.left_out,
        "objects_without_track": incoming.tracks.objects_without_track,
        "tracks_without_values": incoming.tracks.tracks_without_values,
    }


def _with_incoming(ours: Version, incoming: _Incoming) -> Version:
    images = {key: digest for key, digest in (ours.images | incoming.images).items() if digest != EMPTY}
    live = {digest: incoming.contents[digest] for digest in incoming.images.values()}
    return replace(ours, images=images, live=ours.live | live)


def _for_main(
    repo: ProjectRepository, incoming: _Incoming, by_name: Mapping[str, int]
) -> dict[int, list[Annotation]]:
    """The objects that main takes, by image, and ``incoming`` made to be just those.

    Archived tasks are frozen: a merge writes only the active tasks' work.
    """
    active = {task.task_id for task in repo.tasks.all()} | {UNKNOWN}  # which reading them refuses
    found: dict[int, list[Annotation]] = {}
    for key, digest in incoming.images.items():
        content = incoming.contents[digest]
        kept = [item for item in content if item["task"] in active]
        incoming.left_out += len(content) - len(kept)
        found[by_name[key]] = to_annotations(kept)
    _hold_tracks(repo, found)
    found, incoming.tracks = with_tracks(repo, found)
    for key in incoming.images:
        content = canonical(found[by_name[key]], UNKNOWN)
        incoming.images[key] = blob_hash(content)
        incoming.contents[incoming.images[key]] = content
    return found


def _hold_tracks(repo: ProjectRepository, found: Mapping[int, Sequence[Annotation]]) -> None:
    """Those that are on these images and those that come, at once: one after the other could cross a save."""
    named = {a.track_id for items in found.values() for a in items if a.track_id is not None}
    repo.tracks.hold(repo.tracks.on_images(found) | repo.tracks.those_there(named).keys())


def _write_main(
    repo: ProjectRepository,
    found: Mapping[int, Sequence[Annotation]],
    source: str,
    tasks: VersionTasks | None,
) -> None:
    """Replace the human annotations of these images with those of the branch ``source``; predictions stay."""
    with dropping_emptied(repo, found):
        repo.annotations.replace_final(found, origin=f"merge:{source}", user_id=current_actor().user_id)
    used = [(item.task_id, item.label) for items in found.values() for item in items]
    restoring.add_missing_classes(repo, used, tasks)
    repo.mark_changed(list(found))
    repo.saves.record_many(found, "merged")
