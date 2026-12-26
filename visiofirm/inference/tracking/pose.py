"""Poses found on every frame by a YOLO-pose model, and paired to the tracks they continue."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from visiofirm.core.arrays import Bytes
from visiofirm.domain import Annotation
from visiofirm.errors import ValidationFailed
from visiofirm.inference.tracking.kinds import Frames, Joint, Keyframes, Tracks, pose
from visiofirm.inference.tracking.poses import associate_poses
from visiofirm.inference.yolo import Yolo

# A joint at least this sure is seen; one less sure than the other is not there.
SEEN = 0.5
THERE = 0.2


class PoseTracker:
    """Pairs what the model finds to tracks by OKS."""

    def __init__(self, model: Yolo) -> None:
        if model.task != "pose":
            raise ValidationFailed(
                f"{Path(model.weights).name} finds no poses: pose tracking needs a YOLO-pose weight",
                model=Path(model.weights).name,
                task=model.task,
            )
        self._model = model

    def follow(self, frames: Frames, keyframes: Keyframes, size: tuple[int, int]) -> Tracks:
        labels = {one.label for group in keyframes.values() for one in group}
        # Each track's latest pose, from the keyframe it starts on.
        latest: dict[int, Annotation] = {}
        attributes: dict[int, str | None] = {}
        out: Tracks = {}
        for n, image in frames:
            drawn = _by_track(keyframes.get(n, ()), n)
            latest |= drawn
            attributes |= {track_id: one.attributes for track_id, one in drawn.items()}
            active = {track_id: one for track_id, one in latest.items() if track_id not in drawn}
            if not active:
                continue
            for track_id, found in associate_poses(active, self._poses(image, labels)):
                latest[track_id] = found
                out.setdefault(n, []).append(
                    replace(found, track_id=track_id, attributes=attributes[track_id])
                )
        return out

    def _poses(self, image: Bytes, labels: set[str]) -> list[Annotation]:
        only = next(iter(labels)) if len(labels) == 1 else None

        def naming(names: Sequence[str]) -> Mapping[str, str]:
            """A model's class outside the project stands for the only one there is."""
            called = {name: name if name in labels else only for name in names}
            return {name: label for name, label in called.items() if label is not None}

        poses = []
        for found in self._model.objects(image, naming):
            joints = [_joint(*joint) for joint in found.joints]
            if any(seen for _, _, seen in joints):
                poses.append(pose(found.label, joints, found.box))
        return poses


def _joint(x: float, y: float, sure: float) -> Joint:
    return x, y, 2 if sure >= SEEN else 1 if sure >= THERE else 0


def _by_track(group: Sequence[Annotation], n: int) -> dict[int, Annotation]:
    drawn = {}
    for one in group:
        if one.track_id is None:
            raise ValidationFailed("Pose tracking needs tracks on its keyframes", frame=n)
        drawn[one.track_id] = one
    return drawn
