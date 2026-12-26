"""Which detected pose is of which track, when joints come and go and people cross."""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Collection
from dataclasses import replace

from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.inference.tracking.poses import associate_poses

# A person of 100 by 200, as six joints: the shoulders, the hips and the feet.
BODY = [(20, 20), (80, 20), (30, 100), (70, 100), (25, 190), (75, 190)]
EVERY = range(len(BODY))


def _person(x: float, joints: Collection[int] = EVERY, *, y: float = 0) -> Annotation:
    """With these joints labelled; the others are in the corner, as a model leaves them."""
    points = [[x + px, y + py, 2] if at in joints else [0, 0, 0] for at, (px, py) in enumerate(BODY)]
    return Annotation(
        label="person",
        kind=AnnotationKind.KEYPOINTS,
        box=BBox(x, y, 100, 200),
        geometry=json.dumps({"points": points}),
    )


def _matched(tracks: dict[int, Annotation], found: list[Annotation]) -> dict[int, int]:
    return {track: found.index(pose) for track, pose in associate_poses(tracks, found)}


def test_a_person_is_followed_while_joints_come_and_go() -> None:
    seen = [EVERY, (0, 1, 2, 3), (1, 2, 3, 4, 5), (0, 1, 2), EVERY]
    reference = _person(300, seen[0])
    for step, joints in enumerate(seen[1:], start=1):
        now = _person(300 + 5 * step, joints)
        assert _matched({7: reference}, [_person(900), now]) == {7: 1}
        reference = now


def test_a_person_seen_by_other_joints_than_before_is_followed_by_the_box() -> None:
    upper, lower = _person(300, (0, 1, 2)), _person(305, (3, 4, 5))
    assert _matched({7: upper}, [_person(900, (3, 4, 5)), lower]) == {7: 1}


def _walk(seed: int, *, keyframe: Collection[int], seen: float) -> Counter[str]:
    """Two people who cross, one a little behind the other, by a model that sees this part of the joints: whose pose each track got, by frame."""
    dice = random.Random(seed)
    places = ({1: 100 + 5 * step, 2: 400 - 5 * step} for step in range(60))
    tracks = {track: _person(x, keyframe, y=12 * track) for track, x in next(places).items()}
    got: Counter[str] = Counter()
    for now in places:
        whose = {
            track: _person(x, [at for at in EVERY if dice.random() < seen], y=12 * track + dice.gauss(0, 2))
            for track, x in now.items()
        }
        found = dict(associate_poses(tracks, dice.sample([whose[1], whose[2]], 2)))
        for track in tracks:
            pose = found.get(track)
            got["nobody" if pose is None else "right" if pose is whose[track] else "other"] += 1
        tracks.update(found)
    return got


def test_two_people_cross_while_the_model_sees_half_of_their_joints() -> None:
    walks = sum((_walk(seed, keyframe=EVERY, seen=0.5) for seed in range(40)), Counter())
    assert walks["other"] / walks.total() < 0.06


def test_people_whose_keyframes_leave_joints_out_are_followed_to_the_end() -> None:
    for keyframe in ((0, 1, 4), (0,)):
        walks = sum((_walk(seed, keyframe=keyframe, seen=0.8) for seed in range(20)), Counter())
        assert walks["right"] / walks.total() > 0.99


def test_one_or_two_joints_alone_do_not_make_a_match() -> None:
    """The same shoulders, of people who are elsewhere for the rest."""
    for joints in ((0,), (0, 1)):
        reference = _person(300, joints)
        crouched = _person(300, joints)
        elsewhere = Annotation(
            label="person",
            kind=AnnotationKind.KEYPOINTS,
            box=BBox(300, -170, 100, 200),
            geometry=crouched.geometry,
        )
        assert _matched({1: reference}, [elsewhere]) == {}
        assert _matched({1: reference}, [elsewhere, _person(320)]) == {1: 1}


def test_a_person_whose_keyframe_leaves_joints_out_is_followed() -> None:
    """The joints that only the model shows say nothing against it, wherever the keyframe puts them."""
    for joints in ((0, 1, 4), (0, 1), (0,)):
        assert _matched({7: _person(300, joints)}, [_person(900), _person(306)]) == {7: 1}


def test_two_people_with_few_joints_are_told_apart_by_joints_and_box_together() -> None:
    """One joint of the other person lies better, and the box says whose it is."""
    left, right = _person(300, (0, 1, 2)), _person(360, (0, 1, 2))
    left_now, right_now = _person(310, (2, 3, 4, 5)), _person(350, (2, 3, 4, 5))
    assert _matched({1: left, 2: right}, [right_now, left_now]) == {1: 1, 2: 0}
    three = _moved(_person(340, (0, 1, 2)), 300)  # whose joints are drawn where the left person was
    assert _matched({1: left}, [_person(306, (0,)), three]) == {1: 0}


def _moved(pose: Annotation, x: float) -> Annotation:
    """Its joints as they are, in a box elsewhere."""
    return replace(pose, box=BBox(x + 200, 0, 100, 200))


def test_a_skeleton_of_two_joints_is_matched_by_both() -> None:
    def stick(x: float) -> Annotation:
        points = json.dumps({"points": [[x, 0, 2], [x + 50, 0, 2]]})
        return Annotation(
            label="stick", kind=AnnotationKind.KEYPOINTS, box=BBox(x, 0, 50, 1), geometry=points
        )

    assert _matched({1: stick(100)}, [stick(400), stick(100.5)]) == {1: 1}


def test_a_pose_of_another_class_is_not_matched() -> None:
    pose = _person(0)
    dog = Annotation(label="dog", kind=pose.kind, box=pose.box, geometry=pose.geometry)
    assert _matched({1: pose}, [dog]) == {}
