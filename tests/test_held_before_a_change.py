"""What a change holds before it reads: the images its objects are on, then its tracks, and what may be gone by then."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillWaiting
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import Write, between, refusals, tried
from sqlalchemy import insert, select

from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import item_response, users
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.labels import ItemResponseOut, ItemResponseSave, SchemaUpdate
from visiofirm.schemas.tracks import TrackAttributeSet
from visiofirm.services import annotation_sets, class_schema, video_tracks
from visiofirm.services.annotating import saving
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import storing


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Held{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car", "bus"])
    return made


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """Two cars, each on a frame and a track of its own, a third track of a car, and one of a bus."""
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    seen = AttributeDef(key="seen", type="text", scope="frame")
    class_schema.set_class_schema(made, "car", ClassSchemaIn(attributes=[seen]))
    video_id = made.videos.add(VideoRecord(0, str(made.videos_dir / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    for number, label in enumerate(("car", "car", "car", "bus")):
        track = made.tracks.create(video_id, label).track_id
        if number < 2:
            box = _box(label, track_id=track)
            saving.save_frame(made, video_id, number, [box], user_id=None)
    return made


@pytest.fixture
def pictures(tmp_path: Path) -> ProjectRepository:
    """One picture with two cars."""
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    made.images.add([(str(made.images.path("a.png")), 64, 48)])
    saving.save_annotations(made, _image(made), [_box("car"), _box("car", x=20)], mark_reviewed=False)
    return made


def _box(label: str, x: float = 1, track_id: int | None = None) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(x, 1, 5, 5), track_id=track_id)


def _image(repo: ProjectRepository) -> int:
    return repo.images.all()[0].image_id


def _tracks(repo: ProjectRepository) -> list[int]:
    return [track.track_id for track in repo.tracks.of_video(repo.videos.all()[0].video_id)]


def _drawn(repo: ProjectRepository) -> int:
    found = repo.annotations.of_image(_image(repo))[0].annotation_id
    assert found is not None
    return found


def _person() -> int:
    name = f"p{uuid.uuid4().hex[:10]}"
    person = {"first_name": "P", "last_name": "Q", "username": name, "email": f"{name}@x.local"}
    with transaction() as conn:
        made = insert(users).values(**person, password_hash="-", company="").returning(users.c.id)
        return conn.execute(made).scalar_one()


# ------------------------------------------------------------------------ tracks
def _merge(repo: ProjectRepository) -> object:
    first, second, *_ = _tracks(repo)
    return repo.tracks.merge(first, second)


def _link(repo: ProjectRepository) -> object:
    return repo.tracks.link(_drawn(repo), _tracks(repo)[2])


def _value(repo: ProjectRepository) -> object:
    body = TrackAttributeSet(key="seen", value="half", from_frame=0, until="end")
    return video_tracks.set_track_attribute(repo, _tracks(repo)[0], body)


def _dropped(repo: ProjectRepository) -> object:
    """What a schema document does with a class that it no longer has."""
    return repo.classes.delete_objects("car")


@pytest.mark.parametrize("change", [_merge, _link, _value, _dropped])
def test_a_change_of_tracks_waits_for_whoever_has_an_image_of_theirs(
    clip: ProjectRepository, change: Callable[[ProjectRepository], object]
) -> None:
    """A save has the image and not yet the track: what it was checked against stays until it is stored."""
    with ThreadPoolExecutor(1) as other:
        with clip.project_scope.holding([_image(clip)]):
            changed = other.submit(change, clip)
            with pytest.raises(StillWaiting):
                changed.result(timeout=0.5)
            clip.tracks.hold(
                _tracks(clip)
            )  # nor does the change have one of them, which would keep both waiting
        changed.result(timeout=30)


def test_tracks_of_two_classes_are_not_merged(clip: ProjectRepository) -> None:
    car, *_, bus = _tracks(clip)
    with pytest.raises(ValidationFailed, match="two classes"):
        clip.tracks.merge(car, bus)
    assert clip.annotations.get(_drawn(clip)).track_id == car
    assert len(_tracks(clip)) == 4


def test_an_object_of_another_project_is_not_linked(clip: ProjectRepository, tmp_path: Path) -> None:
    other = _project(tmp_path, SetupType.VIDEO_DETECTION)
    other.images.add([(str(other.images.path("a.png")), 64, 48)])
    other.annotations.replace(_image(other), [_box("car")], user_id=None)
    clip.tracks.link(_drawn(other), _tracks(clip)[0])
    assert other.annotations.get(_drawn(other)).track_id is None


def test_a_class_change_takes_its_tracks_in_the_order_of_their_ids(clip: ProjectRepository) -> None:
    """Whoever has the lowest is waited for before any other is taken."""
    tracks = _tracks(clip)[:3]
    clip.tracks.set_attributes(tracks[0], None)  # PostgreSQL has it behind the others now

    def one_by_one() -> None:
        with atomic():
            for track in tracks:
                clip.tracks.hold([track])

    rename = tried(lambda: clip.classes.rename("car", "auto"))
    assert not refusals(list(between(tried(one_by_one), "FROM video_track", rename)))
    assert [clip.tracks.get(track).label for track in tracks] == ["auto"] * 3


# ------------------------------------------------------------------- objects of an image
def test_an_order_set_beside_a_save(pictures: ProjectRepository) -> None:
    ids = [a.annotation_id for a in pictures.annotations.of_image(_image(pictures)) if a.annotation_id]
    done = between(
        tried(lambda: pictures.text.set_order(_image(pictures), ids)),
        "UPDATE annotation SET",
        tried(
            lambda: saving.save_annotations(pictures, _image(pictures), [_box("bus")], mark_reviewed=False)
        ),
    )
    assert not refusals(list(done)) and done[0] == 2
    assert [a.label for a in pictures.annotations.of_image(_image(pictures))] == ["bus"]


def _compared(repo: ProjectRepository) -> object:
    return annotation_sets.comparison(repo, _image(repo), get_account_store().users()[0].id, with_ai=False)


def _refreshed(repo: ProjectRepository) -> object:
    return annotation_sets.refresh_agreement(repo, _image(repo))


@pytest.mark.parametrize("read", [_compared, _refreshed])
def test_the_agreement_kept_is_that_of_the_last_sets(
    pictures: ProjectRepository, read: Callable[[ProjectRepository], object]
) -> None:
    """Whoever works it out again meanwhile does not store that of the sets from before."""
    image_id = _image(pictures)
    owners = [_person(), _person()]
    sets = [annotation_sets.create_set(pictures, image_id, owner, "blank").id for owner in owners]

    def save(number: int, *boxes: Annotation) -> Write:
        return lambda: annotation_sets.save_set(
            pictures, sets[number], owners[number], list(boxes), submit=True
        )

    save(0, _box("car"))()
    save(1, _box("car"))()
    before = pictures.browser.rows([image_id])[0].agreement
    between(lambda: read(pictures), "FROM annotation WHERE", save(1, _box("bus", x=40)))
    after = pictures.browser.rows([image_id])[0].agreement
    annotation_sets.refresh_agreement(pictures, image_id)
    assert after == pictures.browser.rows([image_id])[0].agreement != before


def test_an_answer_and_the_deletion_of_its_set_come_one_after_the_other(pictures: ProjectRepository) -> None:
    owner = _person()
    note = AttributeDef(key="note", type="text")
    document = read_schema(pictures).model_copy(update={"fields": [note]})
    apply_schema(pictures, SchemaUpdate(document=document, confirm=True))
    set_id = annotation_sets.create_set(pictures, _image(pictures), owner, "blank").id
    body = ItemResponseSave(values={"note": "late"})
    save = tried(
        lambda: storing.save_response(pictures, _image(pictures), body, set_id=set_id, user_id=owner)
    )
    # The save has read the set: its deletion waits for the answer, and takes it along.
    stored, _ = between(
        save, "FROM annotation_set", lambda: annotation_sets.delete_set(pictures, set_id, owner)
    )
    assert isinstance(stored, ItemResponseOut) and stored.values == {"note": "late"}
    assert isinstance(save(), NotFound)
    with connection() as conn:
        assert set_id not in conn.execute(select(item_response.c.set_id)).scalars().all()
