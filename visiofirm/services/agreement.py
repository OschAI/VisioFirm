"""How far several annotations of one image agree, object by object.

Each person's objects are matched to everyone else's one to one, by overlap
(Hungarian assignment on IoU, whatever the label, at an IoU of 0.5 or more),
so a box two people drew around the same car is one object even when they
named it differently. That gives the Compare tab its rows:

* **agreed** -- every participant drew it, with the same label;
* **conflict** -- the participants who drew it disagree on its label;
* **missing** -- some participants did not draw it at all.

The image's agreement is the mean, over every pair of participants, of their
F1: twice the objects they matched with the same label, over the objects both
drew. Two empty annotations agree perfectly. An image's class (Classification)
matches whatever its geometry, so there the score compares labels alone.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations
from statistics import fmean
from typing import Literal

from visiofirm.annotypes.agreement import MATCH_IOU, RASTER, assign, cer, f1, iou, is_ocr, wer
from visiofirm.domain import Annotation, AnnotationKind, BBox

# The scores are defined in visiofirm.annotypes.agreement, and part of what this module documents.
__all__ = [
    "MATCH_IOU",
    "RASTER",
    "Cluster",
    "Comparison",
    "ObjectState",
    "Participant",
    "cer",
    "compare",
    "f1",
    "iou",
    "wer",
]

ObjectState = Literal["agreed", "conflict", "missing"]


@dataclass(frozen=True, slots=True)
class Participant:
    """One annotation of the image being compared: a person's set, the final one, or the model's."""

    key: str
    objects: Sequence[Annotation]


@dataclass(slots=True)
class Cluster:
    """One object as the participants drew it: at most one annotation from each."""

    members: dict[str, Annotation] = field(default_factory=dict)
    iou: float = 1.0

    def label(self) -> str:
        """The label most participants gave it; the first one given on a tie."""
        return Counter(a.label for a in self.members.values()).most_common(1)[0][0]

    def state(self, participants: int) -> ObjectState:
        if len({a.label for a in self.members.values()}) > 1:
            return "conflict"
        members = list(self.members.values())
        if is_ocr(members):
            texts = [m.text or "" for m in members]
            if len(texts) > 1 and max(cer(a, b) for i, a in enumerate(texts) for b in texts[i + 1 :]) > 0.1:
                return "conflict"
        return "agreed" if len(self.members) == participants else "missing"

    def transcription_cer(self) -> float | None:
        """The largest pairwise character error rate between the members' transcriptions."""
        members = list(self.members.values())
        if not is_ocr(members):
            return None
        texts = [m.text or "" for m in members]
        pairs = [cer(a, b) for i, a in enumerate(texts) for b in texts[i + 1 :]]
        return round(max(pairs), 4) if pairs else 0.0

    def merged(self) -> Annotation:
        """The object to keep: boxes averaged over who gave it the winning label, else the first such shape.

        For OCR, the winning label's first voter's transcription and metadata are kept.
        """
        label = self.label()
        voters = [a for a in self.members.values() if a.label == label]
        first = voters[0]
        kept = Annotation(
            label=label,
            kind=first.kind,
            box=first.box,
            polygon=first.polygon,
            rotation=first.rotation,
            geometry=first.geometry,
            attributes=first.attributes,
            task_id=first.task_id,
            text=first.text,
            reading_order=first.reading_order,
            text_meta=first.text_meta,
        )
        boxes = [a.box.xywh for a in voters if a.kind is AnnotationKind.RECT and a.box is not None]
        if len(boxes) < len(voters):
            return kept
        box = BBox(*(fmean(side) for side in zip(*boxes, strict=True)))
        return replace(kept, box=box, polygon=None, rotation=0.0, geometry=None)


@dataclass(frozen=True, slots=True)
class Comparison:
    clusters: list[Cluster]
    pairwise: dict[tuple[str, str], float]

    @property
    def agreement(self) -> float | None:
        return fmean(self.pairwise.values()) if self.pairwise else None


def compare(participants: Sequence[Participant]) -> Comparison:
    clusters: list[Cluster] = []
    for participant in participants:
        objects = list(participant.objects)
        # Each cluster is represented by its first member: the one the
        # others were matched against.
        anchors = [next(iter(c.members.values())) for c in clusters]
        matched: set[int] = set()
        for i, j, overlap in assign(anchors, objects):
            clusters[i].members[participant.key] = objects[j]
            clusters[i].iou = min(clusters[i].iou, overlap)
            matched.add(j)
        clusters.extend(
            Cluster(members={participant.key: item}) for j, item in enumerate(objects) if j not in matched
        )
    pairwise = {(a.key, b.key): f1(a.objects, b.objects) for a, b in combinations(participants, 2)}
    return Comparison(clusters=clusters, pairwise=pairwise)
