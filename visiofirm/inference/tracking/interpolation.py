"""Linear shapes between keyframes: no model, and no look at the frames."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise, zip_longest

from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.inference.tracking.kinds import NOWHERE, Joint, Keyframes, Tracks, boxed, joints_of, posed
from visiofirm.inference.tracking.pairing import match


def interpolate(keyframes: Keyframes) -> Tracks:
    """Linear shapes for every frame strictly between two consecutive keyframes.

    Boxes blend their rectangle; keypoints blend each joint on its own. A
    joint hidden in both keyframes stays hidden, and occlusion follows the
    earlier keyframe. Nothing before the first keyframe or after the last:
    there is no second end to interpolate towards, and holding a shape still
    would be a guess.
    """
    out: Tracks = {}
    for start, end in pairwise(sorted(keyframes)):
        before, after = keyframes[start], keyframes[end]
        pairs = [(before[i], after[j]) for i, j in match(before, after)]
        for n in range(start + 1, end):
            t = (n - start) / (end - start)
            between = (_between(a, b, t) for a, b in pairs)
            out[n] = [found for found in between if found is not None]
    return out


def lerp(a: BBox, b: BBox, t: float) -> BBox:
    x, y, width, height = (p + t * (q - p) for p, q in zip(a.xywh, b.xywh, strict=True))
    return BBox(x, y, width, height)


def _between(a: Annotation, b: Annotation, t: float) -> Annotation | None:
    if a.kind is AnnotationKind.KEYPOINTS and b.kind is AnnotationKind.KEYPOINTS:
        return posed(a, _joints_between(joints_of(a), joints_of(b), t))
    if a.box is None or b.box is None:
        return None
    return boxed(a, lerp(a.box, b.box, t))


def _joints_between(first: Sequence[Joint], second: Sequence[Joint], t: float) -> list[Joint]:
    """Linear per joint; a joint hidden in both stays hidden; occlusion follows the earlier keyframe."""
    out = []
    for (ax, ay, a), (bx, by, b) in zip_longest(first, second, fillvalue=NOWHERE):
        if a and b:
            out.append((ax + t * (bx - ax), ay + t * (by - ay), a))
        elif a:
            out.append((ax, ay, a))
        else:
            out.append((bx, by, b) if b else NOWHERE)
    return out
