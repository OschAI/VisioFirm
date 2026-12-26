"""Which of the poses found in a frame is of which track."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from visiofirm.annotypes.agreement import common_joints
from visiofirm.domain import Annotation

# The box says as much as this many joints; and fewer joints than this say nothing by themselves.
JOINTS_OF_A_BOX = 3


def associate_poses(
    tracks: Mapping[int, Annotation], detections: Sequence[Annotation], threshold: float = 0.2
) -> list[tuple[int, Annotation]]:
    """Each track with its pose at most, and each pose with one track, the nearest first."""
    near = [
        (likeness, track_id, index)
        for track_id, reference in tracks.items()
        for index, pose in enumerate(detections)
        if pose.label == reference.label and (likeness := _likeness(reference, pose, threshold)) >= threshold
    ]
    paired: dict[int, int] = {}
    for _likeness_of_both, track_id, index in sorted(near, key=lambda one: (-one[0], *one[1:])):
        if track_id not in paired and index not in paired.values():
            paired[track_id] = index
    return [(track_id, detections[index]) for track_id, index in paired.items()]


def _likeness(reference: Annotation, pose: Annotation, threshold: float) -> float:
    """How near the two are, 0 to 1, by the joints that both show and by their boxes.

    A joint that one of them leaves out says nothing. One or two in common are not enough where the boxes lie apart.
    """
    joints = common_joints(reference, pose)
    boxes = reference.box.iou(pose.box) if reference.box is not None and pose.box is not None else 0.0
    if len(joints) < JOINTS_OF_A_BOX and boxes < threshold:
        return 0.0
    return (sum(joints) + JOINTS_OF_A_BOX * boxes) / (len(joints) + JOINTS_OF_A_BOX)
