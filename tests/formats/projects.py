"""One small project for every annotation type and medium, stored without the server."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import replace
from functools import cache
from pathlib import Path

import sqlalchemy as sa
from conftest import ensure_organisation
from numbered_clips import steady, varying
from scene_fixtures import ply_bytes, room

from formats.pictures import PICTURES, draw
from formats.shapes import ATTRIBUTES, CLASSES, FORMULA, OBJECTS, RESEARCH, SKELETONS, TWO_LINES
from formats.video_shapes import CLIPS, FRAMES
from formats.written import IDS
from visiofirm.config import get_settings
from visiofirm.core.fields import dump_values
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.domain import Media, SetupType
from visiofirm.services.media.probing import read_video
from visiofirm.services.scenes import converting

# The archive is called after the project, so the name is one that Windows takes.
NAME, DESCRIPTION = "Cats & 'dogs', é", "=About <them>\n🐈"
SCENES = ("a & b, 'c'.ply", "=1+1..é🚗.ply")
_PRESETS = {(preset.preset_type, preset.media): preset for preset in SetupType if preset.preset_type}


@cache
def number_from_the_bases() -> None:
    """Rows are numbered from now on so that an export shows which kind of row a number is of."""
    ensure_organisation()
    tables = {"image": "image", "object": "annotation", "track": "video_track"}
    with transaction() as conn:
        for base, kind in IDS.items():
            table = tables[kind]
            if conn.dialect.name == "sqlite":
                conn.execute(sa.text("DELETE FROM sqlite_sequence WHERE name = :name"), {"name": table})
                numbering = "INSERT INTO sqlite_sequence (name, seq) VALUES (:name, :base)"
            else:
                numbering = "SELECT setval(pg_get_serial_sequence(:name, 'id'), :base)"
            conn.execute(sa.text(numbering), {"name": table, "base": base})


def empty_project(kind: str, media: Media, classes: Sequence[str] = CLASSES) -> ProjectRepository:
    """A project of one task with its classes, and with the pictures, videos or scenes; nothing is drawn."""
    number_from_the_bases()
    preset = _PRESETS.get((kind, media), SetupType.MULTI_TASK)
    repo = ProjectRepository.create(
        get_settings().projects_dir / f"formats-{uuid.uuid4().hex[:12]}",
        name=NAME,
        description=DESCRIPTION,
        setup_type=preset,
        org_id=ensure_organisation(),
    )
    if preset is SetupType.MULTI_TASK:
        repo.tasks.add(kind, kind, f"The {kind}s")
    add_classes(repo, kind, classes)
    _ADD_MEDIA[media](repo)
    return repo


def add_classes(repo: ProjectRepository, task: str, classes: Sequence[str]) -> None:
    """The classes in this order, with their attributes and, for poses, skeletons."""
    own = repo.for_task(task) if any(t.key == task for t in repo.tasks.all()) else repo
    own.classes.add(classes)
    posed = own.tasks.current().type_key == "keypoints"
    colour = "track" if repo.setup_type.is_video else "frame"
    for name in classes:
        attributes = [
            a.model_copy(update={"scope": colour}) if a.key == "colour" else a
            for a in ATTRIBUTES.get(name, [])
        ]
        skeleton = SKELETONS.get(name) if posed else None
        own.classes.set_schema(name, attributes=attributes, skeleton=skeleton)


def _add_pictures(repo: ProjectRepository) -> None:
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    for number, picture in enumerate(PICTURES, start=1):
        path = repo.images_dir / picture.name
        draw(path, picture.width, picture.height, number)
        repo.images.add([(str(path.resolve()), picture.width, picture.height)])
        with transaction() as conn:
            conn.execute(
                image.update()
                .where(image.c.id == repo.images.named(picture.name).image_id)
                .values(split=picture.split)
            )


def _add_scenes(repo: ProjectRepository) -> None:
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    for seed, name in enumerate(SCENES):
        path = repo.images_dir / name
        path.write_bytes(ply_bytes(*room(800, seed=seed)))
        repo.images.add([(str(path.resolve()), 0, 0)])
        converting.convert(repo, repo.images.named(name).image_id, "+z" if seed else "+y")


def _add_videos(repo: ProjectRepository) -> None:
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    for name, clip in zip(CLIPS, _clips(), strict=True):
        path = repo.videos_dir / name
        path.write_bytes(clip)
        read = read_video(path)
        assert read is not None
        repo.videos.add(*read)


@cache
def _clips() -> tuple[bytes, bytes]:
    """One at 30 pictures a second, and one whose rate varies."""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        path = Path(folder) / "clip.mp4"
        return steady(path).read_bytes(), varying(path).read_bytes()


_ADD_MEDIA = {"image": _add_pictures, "scene": _add_scenes, "video": _add_videos}


def seeded(kind: str, media: Media) -> ProjectRepository:
    """The same with its objects, and those of a model, which only Label Studio's format may show."""
    repo = empty_project(kind, media)
    if media == "video":
        draw_on_video(repo, kind)
    else:
        draw_on_items(repo, kind)
    return repo


def draw_on_items(repo: ProjectRepository, kind: str) -> None:
    items = repo.images.all()
    for item, objects in zip(items, OBJECTS[kind], strict=False):
        repo.annotations.replace(item.image_id, objects, user_id=None)
    guesses = [
        replace(OBJECTS[kind][0][n], confidence=c, attributes=None) for n, c in ((-1, 0.625), (0, 0.25))
    ]
    repo.predictions.put({items[1].image_id: guesses})


def draw_on_video(repo: ProjectRepository, kind: str) -> None:
    """Objects on a few frames, some of them of one track, whose colour the track has; on each a model's guess."""
    videos = {video.name: video.video_id for video in repo.videos.all()}
    attributes = dump_values({"colour": "red"})
    tracks = {
        RESEARCH: repo.tracks.create(videos[CLIPS[0]], RESEARCH, attributes=attributes, created_by=None),
        TWO_LINES: repo.tracks.create(videos[CLIPS[0]], TWO_LINES, attributes=None, created_by=None),
        FORMULA: repo.tracks.create(videos[CLIPS[1]], FORMULA, attributes=None, created_by=None),
    }
    for (clip, number), objects in FRAMES[kind].items():
        drawn = [replace(o, track_id=tracks[o.label].track_id if tracked else None) for o, tracked in objects]
        frame = repo.videos.frame_image_id(videos[clip], number)
        repo.annotations.replace(frame, drawn, user_id=None, mark_reviewed=False)
        guess = replace(objects[0][0], label=FORMULA, confidence=0.5, attributes=None)
        repo.predictions.put({frame: [guess]})


def places(repo: ProjectRepository) -> dict[int, int]:
    """Each picture's, object's and track's place in the project, by its id."""
    images = [item.image_id for item in repo.images.all()]
    objects = [a.annotation_id for held in repo.annotations.by_image(predictions=None).values() for a in held]
    tracks = [t.track_id for video in repo.videos.all() for t in repo.tracks.of_video(video.video_id)]
    return {
        number: place
        for ids in (images, objects, tracks)
        for place, number in enumerate(sorted(ids), start=1)
    }


def inputs(repo: ProjectRepository) -> dict[str, bytes]:
    """The files of the project, which an export may copy."""
    folders = [folder for folder in (repo.images_dir, repo.videos_dir) if folder.is_dir()]
    return {path.name: path.read_bytes() for folder in folders for path in folder.iterdir()}
