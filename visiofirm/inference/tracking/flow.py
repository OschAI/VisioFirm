"""Poses followed joint by joint with pyramidal Lucas-Kanade optical flow."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import chain

import cv2
import numpy as np

from visiofirm.core.arrays import Bytes
from visiofirm.domain import Annotation
from visiofirm.inference.tracking.kinds import (
    NOWHERE,
    Frames,
    Joint,
    Keyframes,
    Tracks,
    joints_of,
    posed,
)
from visiofirm.inference.tracking.pairing import match

Place = tuple[float, float]


@dataclass(slots=True)
class _Followed:
    """One pose from a keyframe to the next: where its joints were on each frame, by their place in it."""

    seed: Annotation
    start: int
    joints: list[Joint]
    now: dict[int, Place]
    on: dict[int, dict[int, Place]] = field(default_factory=dict)

    @classmethod
    def from_keyframe(cls, seed: Annotation, start: int) -> _Followed:
        joints = joints_of(seed)
        return cls(seed, start, joints, {at: (x, y) for at, (x, y, seen) in enumerate(joints) if seen})


class FlowTracker:
    """Each keyframe's poses, flowed forward to the next keyframe.

    The drift found on the landing keyframe is spread back linearly, as the
    OpenCV box tracker does with ``use_keyframes``. The segment after the last
    keyframe runs to the last frame without a landing.
    """

    def follow(self, frames: Frames, keyframes: Keyframes, size: tuple[int, int]) -> Tracks:
        out: Tracks = {}
        followed: list[_Followed] = []
        before: Bytes | None = None
        n = min(keyframes)
        for n, image in frames:
            grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.uint8, copy=False)
            if before is not None and followed:
                _advance(before, grey, followed, n, size)
            if n in keyframes:
                seeds = keyframes[n]
                landings = dict(match([one.seed for one in followed], seeds))
                for i, one in enumerate(followed):
                    _write(one, n, seeds[landings[i]] if i in landings else None, out)
                followed = [_Followed.from_keyframe(seed, n) for seed in seeds]
            before = grey
        for one in followed:
            _write(one, n + 1, None, out)
        return out


def _advance(before: Bytes, now: Bytes, followed: Sequence[_Followed], n: int, size: tuple[int, int]) -> None:
    """Move every joint with the pixels around it; one that is lost, or leaves the frame, stays."""
    sources = np.array(list(chain.from_iterable(one.now.values() for one in followed)), dtype=np.float32)
    if sources.size:
        moved, found, _ = cv2.calcOpticalFlowPyrLK(
            before,
            now,
            sources.reshape(-1, 1, 2),
            np.empty(0, np.float32),
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
        )
        places = moved.reshape(-1, 2)
        # NaN is in no frame either.
        inside = np.all((places >= 0) & (places <= np.array(size) - 1), axis=1)
        steps = zip(places.tolist(), (inside & (found.reshape(-1) != 0)).tolist(), strict=True)
        for one in followed:
            for at in one.now:
                (x, y), ok = next(steps)
                if ok:
                    one.now[at] = (x, y)
    for one in followed:
        one.on[n] = dict(one.now)


def _write(one: _Followed, end: int, landing: Annotation | None, out: Tracks) -> None:
    """The pose on every frame between its keyframe and ``end``, pulled onto the one it lands on there."""
    lands = [] if landing is None else joints_of(landing)
    drift = {
        at: (lands[at][0] - x, lands[at][1] - y)
        for at, (x, y) in one.on.get(end, {}).items()
        if at < len(lands) and lands[at][2]
    }
    count = max(len(one.joints), len(lands))
    for n in range(one.start + 1, end):
        t = (n - one.start) / (end - one.start)
        joints: list[Joint] = []
        for at in range(count):
            if at in one.now:
                x, y = one.on[n][at]
                dx, dy = drift.get(at, (0.0, 0.0))
                joints.append((x + dx * t, y + dy * t, one.joints[at][2]))
            else:
                # Not on the keyframe it starts from: where the next one has it.
                joints.append(lands[at] if at < len(lands) and lands[at][2] else NOWHERE)
        if any(seen for _, _, seen in joints):
            out.setdefault(n, []).append(posed(one.seed, joints))
