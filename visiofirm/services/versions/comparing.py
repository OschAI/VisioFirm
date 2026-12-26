"""What changed between two versions, object by object."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from pydantic import JsonValue

from visiofirm.core.versions import EMPTY, Content, StoredObject
from visiofirm.db.engine import at_one_moment
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import BBox
from visiofirm.services.versions.contents import contents_of
from visiofirm.services.versions.reading import read
from visiofirm.services.versions.refs import MAIN

Item = dict[str, JsonValue]  # an object as a blob has it


@dataclass(frozen=True, slots=True)
class Changes:
    """The objects of an image that differ, each as its version has it."""

    added: Content = field(default_factory=list)
    removed: Content = field(default_factory=list)
    relabeled: list[tuple[Item, Item]] = field(default_factory=list)
    moved: list[tuple[Item, Item]] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "added": len(self.added),
            "removed": len(self.removed),
            "relabeled": len(self.relabeled),
            "moved": len(self.moved),
        }

    def as_dict(self) -> dict[str, object]:
        return {
            "added": self.added,
            "removed": self.removed,
            "relabeled": [
                {"from": old["label"], "to": new["label"], "annotation": new} for old, new in self.relabeled
            ],
            "moved": [{"before": old, "after": new} for old, new in self.moved],
        }


def changes_between(old: Content, new: Content) -> Changes:
    """Per-annotation changes between two versions of one image."""
    gone, fresh = list(old), []
    for item in new:
        if item in gone:
            gone.remove(item)
        else:
            fresh.append(item)
    changes = Changes(removed=gone)
    shapes = {id(item): StoredObject.model_validate(item) for item in [*gone, *fresh]}
    for item in fresh:
        overlaps = [(_overlap(shapes[id(other)], shapes[id(item)]), other) for other in gone]
        overlap, before = max(overlaps, key=lambda pair: pair[0], default=(0.0, item))
        same_label = before["label"] == item["label"]
        if overlap >= 0.3 and same_label:
            changes.moved.append((before, item))
        elif overlap >= 0.9 and not same_label:
            changes.relabeled.append((before, item))
        else:
            changes.added.append(item)
            continue
        gone.remove(before)
    return changes


def _overlap(a: StoredObject, b: StoredObject) -> float:
    if a.bbox and b.bbox:
        return BBox.from_sequence(a.bbox).iou(BBox.from_sequence(b.bbox))
    same = (a.polygon, a.box3d, a.geometry) == (b.polygon, b.box3d, b.geometry)
    return 1.0 if same else 0.0


def diff(
    repo: ProjectRepository, a: str | None, b: str | None, *, detail_limit: int = 200
) -> dict[str, object]:
    """The changes from ``a`` to ``b``, counted, and those of the first images in detail."""
    with at_one_moment():
        before, after = read(repo, a), read(repo, b)
        left, right = before.images, after.images
        changed = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
        wanted = {side.get(k, EMPTY) for side in (left, right) for k in changed}
        blobs = contents_of(repo, before, after, only=wanted)
    counted = Changes().counts()
    relabels: Counter[str] = Counter()
    images: list[dict[str, object]] = []
    for key in changed:
        found = changes_between(blobs[left.get(key, EMPTY)], blobs[right.get(key, EMPTY)])
        counted = {part: counted[part] + number for part, number in found.counts().items()}
        relabels.update(f"{old['label']}->{new['label']}" for old, new in found.relabeled)
        if len(images) < detail_limit:
            images.append({"image": key, **found.as_dict()})
    return {
        "from": a or MAIN,
        "to": b or MAIN,
        "summary": {"images_changed": len(changed), **counted},
        "relabels": dict(relabels),
        "images": images,
    }
