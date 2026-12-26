"""Splitting, merging, deleting and relabelling a whole track: all of it or nothing, whoever else saves meanwhile."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between, race, refusals, tried
from sqlalchemy import event, insert, select

from tests.assistant.writes import everything
from visiofirm import events
from visiofirm.core.actor import Actor, acting_as
from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import Conflict, FramesChanged, NotFound, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.tracks import TrackAttributeSet, TrackPutBack, TrackUpdate, TrackValues
from visiofirm.services import class_schema, video_tracks, whole_tracks
from visiofirm.services.annotating import saving, saving_many, undoing
from visiofirm.services.etags import frame_etags

FRAMES = 12
Op = Callable[[ProjectRepository, dict[int, str] | None], object]


def clip_in(tmp_path: Path) -> ProjectRepository:
    """A car on frames 0 to 5, its last box a suggestion, and one on 8 and 9; a bus on 0 and 1."""
    folder = tmp_path / f"Whole{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car", "bus"])
    values = [
        AttributeDef(key="plate", type="text", scope="track"),
        AttributeDef(key="colour", type="text", scope="track"),
        AttributeDef(key="pose", type="text", scope="frame"),
    ]
    class_schema.set_class_schema(made, "car", ClassSchemaIn(attributes=values))
    path = str(made.images.path("c.mp4"))
    video_id = made.videos.add(VideoRecord(0, path, "c.mp4", 1.0, 5.0, FRAMES, 64, 48))
    assert video_id is not None
    one = made.tracks.create(video_id, "car", attributes='{"plate":"A"}').track_id
    two = made.tracks.create(video_id, "car", attributes='{"plate":"B"}').track_id
    three = made.tracks.create(video_id, "bus").track_id
    for number in range(10):
        boxes = [_box("car", one, pose=str(number))] if number < 5 else []
        if number == 5:
            boxes = [_box("car", one, confidence=0.5)]
        if number in (8, 9):
            boxes = [_box("car", two)]
        if number < 2:
            boxes.append(_box("bus", three))
        saving.save_frame(made, video_id, number, boxes, user_id=None, draft=True)
    return made


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    return clip_in(tmp_path)


def _box(label: str, track: int, confidence: float | None = None, **values: str) -> Annotation:
    return Annotation(
        label,
        AnnotationKind.RECT,
        box=BBox(1 + track % 40, 1, 5, 5),
        track_id=track,
        attributes=json.dumps(values) if values else None,
        confidence=confidence,
    )


def _video(repo: ProjectRepository) -> int:
    return repo.videos.all()[0].video_id


def _tracks(repo: ProjectRepository) -> list[int]:
    return [track.track_id for track in repo.tracks.of_video(_video(repo))]


def _on(repo: ProjectRepository) -> dict[int, tuple[str, list[int]]]:
    """By track, the class of its objects and their frames; each has the class of its track."""
    found: dict[int, tuple[str, list[int]]] = {t: (repo.tracks.get(t).label, []) for t in _tracks(repo)}
    for number, group in repo.videos.annotations(_video(repo)).items():
        for a in group:
            assert a.track_id is not None and found[a.track_id][0] == a.label
            found[a.track_id][1].append(number)
    return found


def _seen(repo: ProjectRepository) -> dict[int, str]:
    return frame_etags(repo, _video(repo), range(10))


def _split(repo: ProjectRepository, seen: dict[int, str] | None = None) -> object:
    return whole_tracks.split_track(repo, _tracks(repo)[0], 3, seen=seen, user_id=None)


def _merge(repo: ProjectRepository, seen: dict[int, str] | None = None) -> object:
    return whole_tracks.merge_tracks(repo, _tracks(repo)[1], _tracks(repo)[0], seen=seen)


def _delete(repo: ProjectRepository, seen: dict[int, str] | None = None) -> object:
    return whole_tracks.delete_track(repo, _tracks(repo)[0], seen=seen)


def _reclass(repo: ProjectRepository, seen: dict[int, str] | None = None) -> object:
    return video_tracks.update_track(repo, _tracks(repo)[0], TrackUpdate(label="bus", etags=seen))


def _put_back(repo: ProjectRepository, seen: dict[int, str] | None = None) -> object:
    """The first car gets the class of the bus and is on two more frames, and the second is made anew."""
    one, two, _ = _tracks(repo)
    frames = {number: [_box("bus", one)] for number in range(7)}
    frames |= {8: [], 9: [_box("car", two + 1000)]}
    now = repo.tracks.get(one)
    was = TrackValues(label=now.label, attributes=json.loads(now.attributes or "{}"))
    return saving_many.save_frames(
        repo,
        _video(repo),
        frames,
        seen=seen or {},
        tracks=[TrackPutBack(id=one, label="bus", was=was), TrackPutBack(id=two + 1000, label="car")],
        user_id=None,
        draft=True,
    )


def _pose(repo: ProjectRepository, _seen: dict[int, str] | None = None) -> object:
    """A value of the first car on all of its frames, which is one of theirs and not of the track."""
    body = TrackAttributeSet(key="pose", value="new", from_frame=0, until="end")
    return video_tracks.set_track_attribute(repo, _tracks(repo)[0], body)


OPS = [_split, _merge, _delete, _reclass, _put_back]


# ---------------------------------------------------------------- what each does
def test_a_split_puts_the_rest_on_a_track_of_its_own(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    before = _seen(clip)
    ids = {r.annotation_id for r in clip.tracks.frame_rows(one)}
    done = whole_tracks.split_track(clip, one, 3, seen=before, user_id=None)
    assert done.track is not None and done.track.attributes == {"plate": "A"}
    assert _on(clip) == {
        one: ("car", [0, 1, 2]),
        two: ("car", [8, 9]),
        bus: ("bus", [0, 1]),
        done.track.id: ("car", [3, 4, 5]),
    }
    assert ids == {r.annotation_id for t in (one, done.track.id) for r in clip.tracks.frame_rows(t)}
    now = _seen(clip)
    assert done.etags == {number: now[number] for number in (3, 4, 5)}
    assert {n for n in now if now[n] != before[n]} == {3, 4, 5}


@pytest.mark.parametrize("at_frame", [0, 6])
def test_a_split_that_leaves_one_side_empty_is_refused(clip: ProjectRepository, at_frame: int) -> None:
    with pytest.raises(ValidationFailed, match="after its first one"):
        whole_tracks.split_track(clip, _tracks(clip)[0], at_frame, user_id=None)
    assert len(_tracks(clip)) == 3


def test_a_merge_keeps_the_values_of_the_track_that_stays(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    clip.tracks.set_attributes(two, '{"colour":"red","plate":"B"}')
    done = whole_tracks.merge_tracks(clip, two, one, seen=_seen(clip))
    assert done.track is not None and done.track.attributes == {"plate": "A", "colour": "red"}
    assert _on(clip) == {one: ("car", [0, 1, 2, 3, 4, 5, 8, 9]), bus: ("bus", [0, 1])}
    assert set(done.etags) == {8, 9}


def test_tracks_that_share_a_frame_are_not_merged(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    video = _video(clip)
    for number in (2, 4):
        both = [*clip.videos.annotations(video)[number], _box("car", two)]
        saving.save_frame(clip, video, number, both, user_id=None, draft=True)
    before = everything()
    with pytest.raises(Conflict, match="frames 2, 4") as refused:
        whole_tracks.merge_tracks(clip, two, one)
    assert refused.value.context["frames"] == [2, 4] and not isinstance(refused.value, FramesChanged)
    for into, why in ((bus, "two classes"), (two, "another one")):
        with pytest.raises(ValidationFailed, match=why):
            whole_tracks.merge_tracks(clip, two, into)
    assert everything() == before


def test_a_deleted_track_takes_its_objects_along(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    done = whole_tracks.delete_track(clip, one, seen=_seen(clip))
    assert done.track is None and set(done.etags) == set(range(6))
    assert _on(clip) == {two: ("car", [8, 9]), bus: ("bus", [0, 1])}
    with pytest.raises(NotFound):
        whole_tracks.delete_track(clip, one)


def test_a_tracks_other_class_is_of_all_its_objects(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    video_tracks.update_track(clip, one, TrackUpdate(label="bus", etags=_seen(clip)))
    assert _on(clip)[one] == ("bus", [0, 1, 2, 3, 4, 5])
    assert {row.attributes for row in clip.tracks.frame_rows(one)} == {None}


def test_frames_saved_together_with_their_tracks(clip: ProjectRepository) -> None:
    one, two, bus = _tracks(clip)
    done = _put_back(clip, _seen(clip))
    new = done.tracks[two + 1000].id
    assert done.tracks[one].label == "bus" and new not in (one, two, bus)
    # The second car and the bus were left without an object.
    assert _on(clip) == {one: ("bus", list(range(7))), new: ("car", [9])}
    assert done.etags == {number: _seen(clip)[number] for number in done.etags}


def test_a_track_put_back_is_compared_with_what_its_sender_read(clip: ProjectRepository) -> None:
    one, two, _ = _tracks(clip)

    def put(track: TrackPutBack, *frames: int) -> object:
        sent = {number: [_box(track.label, one)] for number in frames}
        return saving_many.save_frames(clip, _video(clip), sent, seen={}, tracks=[track], user_id=None)

    before = everything()
    with pytest.raises(Conflict, match="Somebody changed the track"):
        put(TrackPutBack(id=one, label="car", was=TrackValues(label="car")), 0)
    as_it_is = TrackValues(label="car", attributes={"plate": "A"})
    with pytest.raises(Conflict, match="frames 2, 3, 4, 5 as well"):
        put(TrackPutBack(id=one, label="bus", was=as_it_is), 0, 1)
    with pytest.raises(Conflict, match="there again"):
        put(TrackPutBack(id=two, label="car"), 0)
    assert everything() == before


# ---------------------------------------------------------------- all of it, or nothing
class _CutOff(Exception):
    """The server went down here."""


@contextmanager
def _failing_at(nth: int) -> Iterator[None]:
    """The ``nth`` change of a row fails."""
    engine, seen = get_engine(), 0

    def count(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        nonlocal seen
        if not statement.lstrip().startswith(("INSERT", "UPDATE", "DELETE")):
            return
        seen += 1
        if seen == nth:
            raise _CutOff

    event.listen(engine, "before_cursor_execute", count)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", count)


@pytest.mark.parametrize("change", OPS)
def test_a_change_broken_off_anywhere_leaves_everything_as_it_was(
    clip: ProjectRepository, change: Op, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(events, "_subscribers", [("*", lambda e: said.append(e.action))])
    before, seen = everything(), _seen(clip)
    for nth in range(1, 200):
        with _failing_at(nth):
            try:
                change(clip, seen)
            except _CutOff:
                assert everything() == before and not said
                continue
        break
    assert nth > 2 and everything() != before and said


# ---------------------------------------------------------------- somebody else saves
@pytest.mark.parametrize("change", OPS)
def test_a_frame_saved_since_it_was_read_keeps_the_change_from_being_made(
    clip: ProjectRepository, change: Op
) -> None:
    seen = _seen(clip)
    number = 9 if change is _merge else 4
    theirs = [_box("car", _tracks(clip)[change is _merge], pose="theirs")]
    saving.save_frame(clip, _video(clip), number, theirs, user_id=None, draft=True)
    before = everything()
    with pytest.raises(FramesChanged, match=f"frame {number}") as refused:
        change(clip, seen)
    assert refused.value.context["frames"] == [number]
    assert everything() == before


@pytest.mark.parametrize("change", [_split, _merge, _delete, _reclass])
def test_a_frame_that_got_the_track_since_counts_too(clip: ProjectRepository, change: Op) -> None:
    seen = {number: tag for number, tag in _seen(clip).items() if number != 7}
    saving.save_frame(clip, _video(clip), 7, [_box("car", _tracks(clip)[0])], user_id=None, draft=True)
    with pytest.raises(FramesChanged) as refused:
        change(clip, seen)
    assert refused.value.context["frames"] == [7]
    change(clip, None)  # without the tags it is of what is there


@pytest.mark.parametrize("change", OPS)
@pytest.mark.parametrize("number", [1, 4, 9, 11], ids=["first", "last", "other", "new"])
def test_a_save_beside_a_change_is_before_it_or_after(
    clip: ProjectRepository, change: Op, number: int
) -> None:
    """Whoever comes second sees what the first stored: a save is refused or kept, and never half taken along."""
    one, *_ = _tracks(clip)
    seen = _seen(clip)
    video = _video(clip)
    theirs = _box("car", one, pose="theirs")

    def save() -> object:
        return saving.save_frame(
            clip, video, number, [theirs], user_id=None, draft=True, if_match=seen.get(number)
        )

    def changing() -> object:
        return change(clip, seen)

    results = race(changing, save)
    broken = [r for r in results if isinstance(r, Exception) and not refusals([r])]
    assert not broken
    _on(clip)  # every object has the class of its track
    changed, saved = results
    if number < 10 and number in _touched(change):
        assert len(refusals([changed, saved])) == 1
    elif not refusals([saved]):
        assert "theirs" in str(clip.videos.annotations(video)[number])


def _touched(change: Op) -> set[int]:
    return {_split: {4}, _merge: {9}, _delete: {1, 4}, _reclass: {1, 4}, _put_back: {1, 4, 9}}[change]


@pytest.mark.parametrize("change", OPS)
def test_a_save_that_starts_in_the_middle_of_a_change_waits_for_all_of_it(
    clip: ProjectRepository, change: Op
) -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has one writer at a time")
    seen, video = _seen(clip), _video(clip)
    number = 9 if change is _merge else 4
    late = [_box("car", _tracks(clip)[0], pose="late")]
    changed, saved = between(
        tried(lambda: change(clip, seen)),
        "UPDATE",
        tried(
            lambda: saving.save_frame(
                clip, video, number, late, user_id=None, draft=True, if_match=seen[number]
            )
        ),
    )
    assert not refusals([changed]) and len(refusals([saved])) == 1
    _on(clip)


def test_two_changes_of_the_same_track_at_once(clip: ProjectRepository) -> None:
    for first, second in ((_split, _delete), (_merge, _split), (_reclass, _split)):
        seen = _seen(clip)
        assert refusals(race(partial(first, clip, seen), partial(second, clip, seen)))
        _on(clip)


def test_a_frame_registered_while_a_change_waits_is_told(clip: ProjectRepository) -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has one writer at a time")
    one, *_ = _tracks(clip)
    changed, saved = between(
        tried(lambda: _delete(clip)),
        "FROM annotation JOIN frame",
        tried(
            lambda: saving.save_frame(clip, _video(clip), 10, [_box("car", one)], user_id=None, draft=True)
        ),
    )
    assert not refusals([saved])
    assert isinstance(changed, FramesChanged) and changed.context["frames"] == [10]
    assert _on(clip)[one] == ("car", [0, 1, 2, 3, 4, 5, 10])


# ---------------------------------------------------------------- the assistant's undo
@pytest.mark.parametrize("change", [_split, _merge, _delete, _reclass, _pose])
@pytest.mark.parametrize("person", [False, True], ids=["alone", "a person since"])
def test_what_an_assistant_did_to_a_track_is_undone(
    clip: ProjectRepository, change: Op, person: bool
) -> None:
    before = _on(clip)
    values = {t: clip.tracks.get(t).attributes for t in before}
    poses = {row.frame_number: row.attributes for row in clip.tracks.frame_rows(_tracks(clip)[0])}
    session = uuid.uuid4().hex
    with transaction() as conn:
        user_id = conn.execute(select(users.c.id)).scalars().first()
        conn.execute(insert(agent_session).values(id=session, user_id=user_id, title="t", model="m"))
    with acting_as(Actor(user_id=user_id, kind="agent", session_id=session)):
        change(clip, None)
    if person:
        number = 9 if change is _merge else 4
        theirs = [_box("bus", max(t for t, (label, _) in before.items() if label == "bus"))]
        saving.save_frame(clip, _video(clip), number, theirs, user_id=None, draft=True)
    result = undoing.undo_session(clip, session)
    assert len(result["skipped_human_edited"]) == person
    assert not result["tracks_without_values"]
    if person:
        assert [a.label for a in clip.videos.annotations(_video(clip))[number]] == ["bus"]
        _on(clip)
        return
    assert _on(clip) == before and result["objects_without_track"] == 0
    assert {t: clip.tracks.get(t).attributes for t in before} == values
    assert {row.frame_number: row.attributes for row in clip.tracks.frame_rows(_tracks(clip)[0])} == poses
