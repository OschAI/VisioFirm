"""Saves of a video's frames beside each other and beside changes of its tracks: each order, on real threads.

A save holds the tracks it names after its image, in the order of their ids, and reads them then. So no value of a
track is lost, no object has another class than its track, and none loses its track without a word.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between, race, refusals, tried

from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import atomic, get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.tracks import TrackAttributeSet, TrackCreate, TrackUpdate
from visiofirm.services import class_schema, runs, video_tracks
from visiofirm.services.annotating import proposals, saving, single
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.tracking.running import store

ROUNDS = 12
FRAMES = 6


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """A video of six frames; a car's plate and colour belong to its track."""
    folder = tmp_path / f"Tracks{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car", "bus"])
    of_track = [AttributeDef(key=key, type="text", scope="track") for key in ("plate", "colour")]
    class_schema.set_class_schema(made, "car", ClassSchemaIn(attributes=of_track))
    video_id = made.videos.add(
        VideoRecord(0, str(made.images.path("c.mp4")), "c.mp4", 1.0, 5.0, FRAMES, 64, 48)
    )
    assert video_id is not None
    for number in range(FRAMES):
        made.videos.frame_image_id(video_id, number)
    return made


def _video(repo: ProjectRepository) -> int:
    return repo.videos.all()[0].video_id


def _track(repo: ProjectRepository) -> int:
    return video_tracks.create_track(repo, _video(repo), TrackCreate(label="car")).id


def _car(track: int, confidence: float | None = None, **values: str) -> Annotation:
    box = BBox(1 + track % 40, 1, 5, 5)
    attributes = json.dumps(values) if values else None
    return Annotation(
        "car", AnnotationKind.RECT, box=box, track_id=track, attributes=attributes, confidence=confidence
    )


def _frame(repo: ProjectRepository, number: int, *cars: Annotation) -> Callable[[], object]:
    return lambda: saving.save_frame(repo, _video(repo), number, cars, user_id=None)


def _values(repo: ProjectRepository, track: int) -> dict[str, object]:
    return json.loads(repo.tracks.get(track).attributes or "{}")


# ---------------------------------------------------------------- two frames, the same tracks
def test_two_frames_with_the_same_tracks_wait_for_each_other(clip: ProjectRepository) -> None:
    one, two = _track(clip), _track(clip)

    def both() -> tuple[Callable[[], object], Callable[[], object]]:
        value = uuid.uuid4().hex
        first = _frame(clip, 1, _car(one, plate=value), _car(two, plate=value))
        return tried(first), tried(_frame(clip, 2, _car(two, plate="b"), _car(one, plate="b")))

    assert not refusals(list(between(both()[0], "UPDATE video_track", both()[1])))
    for _ in range(ROUNDS):
        assert not refusals(race(*both()))


def test_two_frames_set_different_values_of_a_track(clip: ProjectRepository) -> None:
    track = _track(clip)
    between(
        _frame(clip, 1, _car(track, plate="A")),
        "FROM video_track",
        _frame(clip, 2, _car(track, colour="red")),
    )
    assert _values(clip, track) == {"plate": "A", "colour": "red"}
    for _ in range(ROUNDS):
        track = _track(clip)
        race(_frame(clip, 1, _car(track, plate="A")), _frame(clip, 2, _car(track, colour="red")))
        assert _values(clip, track) == {"plate": "A", "colour": "red"}


def test_a_value_set_on_a_track_beside_a_save(clip: ProjectRepository) -> None:
    track = _track(clip)
    colour = TrackAttributeSet(key="colour", value="red")

    def paint() -> object:
        return video_tracks.set_track_attribute(clip, track, colour)

    save = _frame(clip, 1, _car(track, plate="A"))
    for nth in (1, 2):  # it reads the track, and then again under the lock
        clip_values = between(paint, "FROM video_track", save, nth=nth) and _values(clip, track)
        assert clip_values == {"plate": "A", "colour": "red"}
        video_tracks.update_track(clip, track, TrackUpdate(attributes={}))
    between(save, "FROM video_track", paint)
    assert _values(clip, track) == {"plate": "A", "colour": "red"}


def test_two_values_set_on_the_frames_of_a_track(clip: ProjectRepository) -> None:
    of_frame = [AttributeDef(key=key, type="text", scope="frame") for key in ("pose", "light")]
    class_schema.set_class_schema(clip, "car", ClassSchemaIn(attributes=of_frame))
    track = _track(clip)
    for number in (1, 2):
        _frame(clip, number, _car(track))()

    def put(key: str, value: str) -> Callable[[], object]:
        body = TrackAttributeSet(key=key, value=value, from_frame=1, until="end")
        return lambda: video_tracks.set_track_attribute(clip, track, body)

    def seen() -> list[dict[str, object]]:
        return [json.loads(row.attributes or "{}") for row in clip.tracks.frame_rows(track)]

    between(put("pose", "parked"), "JOIN frame", put("light", "on"))
    assert seen() == [{"pose": "parked", "light": "on"}] * 2
    for number in range(ROUNDS):
        race(put("pose", str(number)), put("light", str(number)))
        assert seen() == [{"pose": str(number), "light": str(number)}] * 2


@pytest.mark.parametrize(
    "body",
    [
        TrackAttributeSet(key="plate", value="A"),
        TrackAttributeSet(key="pose", value="parked", from_frame=1),
    ],
    ids=["track", "frame"],
)
def test_a_value_for_a_class_the_track_has_no_more_is_refused(
    clip: ProjectRepository, body: TrackAttributeSet
) -> None:
    of_both = [AttributeDef(key="plate", type="text", scope="track"), AttributeDef(key="pose", type="text")]
    class_schema.set_class_schema(clip, "car", ClassSchemaIn(attributes=of_both))
    track = _track(clip)
    _frame(clip, 1, _car(track))()
    refused, relabelled = between(
        tried(lambda: video_tracks.set_track_attribute(clip, track, body)),
        "FROM video_track",
        tried(lambda: video_tracks.update_track(clip, track, TrackUpdate(label="bus"))),
    )
    assert not refusals([relabelled])
    assert isinstance(refused, ValidationFailed) and "Unknown attribute" in str(refused)
    assert _values(clip, track) == {}
    assert [row.attributes for row in clip.tracks.frame_rows(track)] == [None]


def test_two_batches_name_the_same_tracks_in_two_orders(clip: ProjectRepository) -> None:
    one, two = _track(clip), _track(clip)

    def batch(first: tuple[int, int], second: tuple[int, int]) -> Callable[[], object]:
        sent = {
            f"c.mp4#{number}": [{"label": "car", "bbox": [1, 1, 5, 5], "track_id": track}]
            for number, track in (first, second)
        }
        body = AnnotationBatch.model_validate({"annotations": sent, "mark_reviewed": False})
        return tried(lambda: save_batch(clip, body))

    a, b = batch((0, one), (1, two)), batch((2, two), (3, one))
    assert not refusals([a()])
    assert not refusals(list(between(a, "INSERT INTO annotation", b)))
    for _ in range(ROUNDS):
        assert not refusals(race(a, b))


def test_tracks_are_held_in_the_order_of_their_ids(clip: ProjectRepository) -> None:
    """Whoever has the lowest is waited for before any other is taken."""
    tracks = [_track(clip) for _ in range(3)]
    merge = tried(lambda: clip.tracks.merge(tracks[1], tracks[0]))

    def one_by_one() -> None:
        with atomic():
            for track in tracks:
                clip.tracks.hold([track])

    for others in (_frame(clip, 1, *map(_car, reversed(tracks))), merge):
        assert not refusals(list(between(tried(one_by_one), "FROM video_track", tried(others))))


# ---------------------------------------------------------------- beside a change of the track
def _image(repo: ProjectRepository, number: int, *cars: Annotation) -> Callable[[], object]:
    image_id = repo.videos.frame_image_id(_video(repo), number)
    return lambda: saving.save_annotations(repo, image_id, cars, mark_reviewed=False)


def _patched(repo: ProjectRepository, number: int, car: Annotation) -> Callable[[], object]:
    image_id = repo.videos.frame_image_id(_video(repo), number)
    link_to = {"track_id": car.track_id, "attributes": {"plate": "A"}}
    repo.annotations.replace(
        image_id, [Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5))], user_id=None
    )
    [drawn] = repo.annotations.of_image(image_id)
    assert drawn.annotation_id is not None
    annotation_id = drawn.annotation_id
    return lambda: single.patch_annotation(repo, annotation_id, link_to)


def _proposed(repo: ProjectRepository, number: int, car: Annotation) -> Callable[[], object]:
    image_id = repo.videos.frame_image_id(_video(repo), number)
    return lambda: proposals.put_predictions(repo, image_id, [car])


def _tracked(repo: ProjectRepository, number: int, car: Annotation) -> Callable[[], object]:
    run = runs.create_run(repo, kind="track", model="m")
    found = {number: [_car(car.track_id or 0, 0.9)]}
    span = (number, number)
    return lambda: store(repo, _video(repo), found, "tracker:m", span, {"car"}, run_id=run.id)


SAVES = [_frame, _image, _patched, _proposed, _tracked]
Save = Callable[[ProjectRepository, int, Annotation], Callable[[], object]]


@pytest.mark.parametrize("save", SAVES)
def test_an_object_has_the_class_of_its_track(clip: ProjectRepository, save: Save) -> None:
    def pair() -> tuple[int, Callable[[], object], Callable[[], object]]:
        track = _track(clip)
        saving.save_frame(clip, _video(clip), 0, [_car(track)], user_id=None)
        wanted = TrackUpdate(label="bus")
        return (
            track,
            tried(save(clip, 3, _car(track))),
            tried(lambda: video_tracks.update_track(clip, track, wanted)),
        )

    def check(track: int, saved: object) -> None:
        assert clip.tracks.get(track).label == "bus"
        of_track = [a for group in clip.videos.annotations(_video(clip)).values() for a in group]
        assert {a.label for a in of_track if a.track_id == track} == {"bus"}
        if isinstance(saved, Exception):
            assert isinstance(saved, ValidationFailed) and "another class" in str(saved), saved

    for statement in ("FROM video_track", "INSERT INTO annotation"):
        if save is _patched and statement.startswith("INSERT"):
            continue
        track, store_it, relabel = pair()
        saved, relabelled = between(store_it, statement, relabel)
        assert not refusals([saved, relabelled])
        check(track, saved)
    track, store_it, relabel = pair()
    relabelled, saved = between(relabel, "UPDATE video_track", store_it)
    assert not refusals([relabelled]) and refusals([saved])
    check(track, saved)
    for _ in range(ROUNDS // 3):
        track, store_it, relabel = pair()
        saved, relabelled = race(store_it, relabel)
        assert not refusals([relabelled])
        check(track, saved)


def test_a_track_that_gets_another_class_has_every_frame_first(clip: ProjectRepository) -> None:
    """An object it got on another frame meanwhile would be waited for while the track is held: a deadlock."""
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has one writer at a time")
    track = _track(clip)
    saving.save_frame(clip, _video(clip), 0, [_car(track)], user_id=None)
    wanted = TrackUpdate(label="bus")
    relabelled, saved = between(
        tried(lambda: video_tracks.update_track(clip, track, wanted)),
        "FROM image",
        tried(_frame(clip, 3, _car(track))),
    )
    assert not refusals([relabelled])
    assert isinstance(saved, ValidationFailed) and "another class" in str(saved), saved


@pytest.mark.parametrize("save", SAVES)
def test_an_object_saved_beside_a_merge_keeps_a_track_or_is_refused(
    clip: ProjectRepository, save: Save
) -> None:
    def pair() -> tuple[int, Callable[[], object], Callable[[], object]]:
        kept, merged = _track(clip), _track(clip)
        saving.save_frame(clip, _video(clip), 0, [_car(merged)], user_id=None)
        merge = tried(lambda: clip.tracks.merge(merged, kept))
        return kept, tried(save(clip, 3, _car(merged))), merge

    def check(kept: int, saved: object) -> None:
        on_frame = clip.videos.annotations(_video(clip)).get(3, [])
        if isinstance(saved, Exception):
            assert isinstance(saved, NotFound) and "Track" in str(saved), saved
        else:
            assert {a.track_id for a in on_frame} == {kept}

    kept, store_it, merge = pair()
    saved, merged = between(store_it, "FROM video_track", merge)
    assert not refusals([merged])
    check(kept, saved)
    kept, store_it, merge = pair()
    merged, saved = between(merge, "UPDATE annotation", store_it)
    assert not refusals([merged]) and refusals([saved])
    for _ in range(ROUNDS // 3):
        kept, store_it, merge = pair()
        saved, merged = race(store_it, merge)
        assert not refusals([merged])
        check(kept, saved)


def test_a_link_to_a_track_of_another_class_by_now_is_not_made(clip: ProjectRepository) -> None:
    track = _track(clip)
    image_id = clip.videos.frame_image_id(_video(clip), 2)
    clip.annotations.replace(
        image_id, [Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5))], user_id=None
    )
    [drawn] = clip.annotations.of_image(image_id)
    assert drawn.annotation_id is not None
    video_tracks.update_track(clip, track, TrackUpdate(label="bus"))
    clip.tracks.link(drawn.annotation_id, track)
    assert clip.annotations.get(drawn.annotation_id).track_id is None
    other = _track(clip)
    clip.tracks.link(drawn.annotation_id, other)
    assert clip.annotations.get(drawn.annotation_id).track_id == other
