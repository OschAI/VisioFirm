"""The people and projects that the recordings show, made through the API as a person would make them.

A chapter names what it opens (``needs`` in ``chapters/``), and its server gets only that: see ``PROJECTS``.
People and companies are made up. Pictures are those of ``material.py``, or drawn here.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
from sqlalchemy import select, update

from tools.tutorial import material, seed
from visiofirm.db.engine import transaction
from visiofirm.db.tables import annotation, annotation_time, image, project
from visiofirm.services.sample_images import SCENES, draw

VEHICLES = ("car", "bus", "truck", "person")
CLIP = "car-park.mp4"
#: What a photograph is called in the projects: its set and a number.
SHOTS = {
    group: {f"{prefix}-{n:02}.jpg": name for n, name in enumerate(material.SETS[group], start=1)}
    for group, prefix in (
        ("street", "town"),
        ("animals", "safari"),
        ("scenes", "corner"),
        ("depth", "depot"),
        ("city", "street"),
    )
}
NAMES = {shown: name for group in SHOTS.values() for shown, name in group.items()}
SURVEY = SHOTS["city"]
#: Who labelled the first ones of City Survey, how many days ago and in how many seconds.
DONE = (
    ("noah", 9, 148),
    ("noah", 9, 171),
    ("omar", 8, 233),
    ("noah", 7, 126),
    ("omar", 7, 198),
    ("lena", 6, 164),
    ("noah", 5, 119),
    ("omar", 4, 187),
    ("lena", 3, 142),
    ("noah", 2, 131),
    ("omar", 1, 176),
)
ACCEPTED = 8  # of those; the others wait for a review
INCOMPLETE = "street-10.jpg"  # the car in front is not labelled: the reviewer sends it back

#: The two cars of the clip, as a person boxed them on some frames: x, y, width, height.
WHITE_CAR = {16: [152, 0, 110, 62], 24: [130, 0, 137, 162], 32: [105, 12, 155, 272], 40: [75, 115, 173, 317]}
RED_CAR = {
    20: [330, 366, 160, 66],
    28: [318, 246, 176, 186],
    36: [315, 143, 170, 289],
    44: [310, 55, 146, 245],
    52: [307, 0, 138, 187],
    60: [312, 0, 116, 92],
}

ABOUT = {
    "Street Scenes": "Cars, buses and trucks in town.",
    "Animal Shapes": "Outlines of animals on safari.",
    "Animal Photos": "Which animal is it?",
    "Street Labels": "A class for every pixel of a street.",
    "Street Depth": "Vehicles as boxes in metres.",
    "Showroom": "A room as a point cloud.",
    "Harbour": "Drawings of a harbour.",
    "Car Park": "Cars that drive through a car park.",
    "Car Park Masks": "The same cars, as outlines.",
    "Pilot Run": "A first try, before the survey.",
    "City Survey": "Traffic in town, photographed for the city.",
}

Json = dict[str, object]


@dataclass
class World:
    """What is there so far, and who can ask the server for more."""

    base: str
    pictures: Path
    folder: Path
    keys: dict[str, str]
    team: str
    #: For the chapters: files to choose, and where things are.
    found: Json = field(default_factory=dict)

    def client(self, who: str = "iris") -> httpx.Client:
        headers = {"Authorization": f"Bearer {self.keys[who]}"}
        return httpx.Client(base_url=f"{self.base}/api/v1", headers=headers, timeout=600)

    def ask(self, who: str, method: str, path: str, body: Json | None = None) -> httpx.Response:
        with self.client(who) as client:
            return client.request(method, path, json=body).raise_for_status()

    def create(
        self, name: str, kind: str, classes: list[str], files: list[Path], org: str | None = None
    ) -> None:
        with self.client() as client:
            seed.create(client, name, kind, classes, files, org=org, description=ABOUT[name])

    def photographs(self, group: str) -> list[Path]:
        """Copies of a set of photographs, under the names they have in a project."""
        folder = self.folder / group
        folder.mkdir(exist_ok=True)
        for shown, name in SHOTS[group].items():
            shutil.copy(self.pictures / name, folder / shown)
        return [folder / shown for shown in SHOTS[group]]


def boxes(picture: str, at_least: float = 0.012) -> list[Json]:
    """The vehicles and people of a photograph, as somebody who took their time drew them."""
    return [
        {"label": one.label, "bbox": one.bbox}
        for one in material.things(picture, at_least)
        if one.label in VEHICLES
    ]


def street(world: World) -> None:
    """Pictures of nobody else, to draw on."""
    files = world.photographs("street")
    world.create("Street Scenes", "Bounding Box", ["car", "bus", "truck"], files)


def dataset(world: World) -> None:
    """A folder of pictures, and the same as a zip with a COCO file, for the chapters that make a project."""
    files = world.photographs("street")
    names = {label: number for number, label in enumerate(VEHICLES, start=1)}
    images: list[Json] = []
    annotations: list[Json] = []
    for number, path in enumerate(files, start=1):
        source = NAMES[path.name]
        width, height = material.KNOWN["pictures"][source]["size"]
        images.append({"id": number, "file_name": path.name, "width": width, "height": height})
        for one in material.things(source, 0.004):
            if one.label in names:
                known = {"image_id": number, "category_id": names[one.label], "bbox": one.bbox, "iscrowd": 0}
                annotations.append(known | {"id": len(annotations) + 1, "area": one.width * one.height})
    categories = [{"id": number, "name": label} for label, number in names.items()]
    archive = world.folder / "street-cars.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        for path in files:
            packed.write(path, path.name)
        coco = {"images": images, "annotations": annotations, "categories": categories}
        packed.writestr("annotations.json", json.dumps(coco))
    world.found |= {"street_dir": str(files[0].parent), "street_zip": str(archive)}


def animals(world: World) -> None:
    kinds = ["elephant", "giraffe", "zebra"]
    world.create("Animal Shapes", "Segmentation", kinds, world.photographs("animals"))


def animal_photos(world: World) -> None:
    kinds = ["elephant", "giraffe", "zebra"]
    world.create("Animal Photos", "Classification", kinds, world.photographs("animals"))


def semantic(world: World) -> None:
    classes = ["road", "sky", "building", "tree", "car", "bus", "person"]
    world.create("Street Labels", "Semantic Segmentation", classes, world.photographs("scenes"))


def depth(world: World) -> None:
    world.create("Street Depth", "3D Bounding Box", ["car", "bus", "person"], world.photographs("depth"))


def showroom(world: World) -> None:
    scan = world.folder / "showroom.ply"
    world.found |= {"scene_objects": seed.showroom(scan)}
    world.create("Showroom", "3D Scene", ["crate", "barrel", "table"], [scan])


def harbour(world: World) -> None:
    """The drawings of the sample project."""
    folder = world.folder / "harbour"
    folder.mkdir()
    for scene in SCENES:
        draw(scene).save(folder / scene.filename)
    files = sorted(folder.iterdir())
    world.create("Harbour", "Bounding Box", ["sailboat", "buoy", "lighthouse"], files)


def clip(world: World) -> None:
    world.create("Car Park", "Video Detection", ["car", "truck"], [world.pictures / CLIP])


def masks(world: World) -> None:
    world.create("Car Park Masks", "Video Segmentation", ["car", "truck"], [world.pictures / CLIP])


def _between(known: dict[int, list[int]], frame: int) -> list[float]:
    at = list(known)
    return [float(np.interp(frame, at, [known[one][side] for one in at])) for side in range(4)]


def tracks(world: World) -> None:
    """The clip as a tracker leaves it that mixed up two cars: one track jumps from one to the other at frame 28."""
    clip(world)
    place = "/projects/Car_Park"
    video = world.ask("iris", "GET", f"{place}/videos").json()[0]["id"]
    jump = 28
    parts = (
        ("car", [(WHITE_CAR, 16, jump), (RED_CAR, jump, 61)]),
        ("car", [(WHITE_CAR, jump, 41)]),
        ("truck", [(RED_CAR, 20, jump)]),
    )
    frames: dict[int, list[Json]] = {}
    for label, pieces in parts:
        track = world.ask("iris", "POST", f"{place}/videos/{video}/tracks", {"label": label}).json()["id"]
        for known, first, end in pieces:
            for frame in range(first, end):
                box = {"type": "rect", "label": label, "bbox": _between(known, frame), "track_id": track}
                frames.setdefault(frame, []).append(box)
    for frame, found in frames.items():
        path = f"{place}/videos/{video}/frames/{frame}/annotations"
        world.ask("iris", "PUT", path, {"annotations": found, "draft": False})


def pilot(world: World) -> None:
    """One to rename classes in, archive and delete."""
    world.create(
        "Pilot Run", "Bounding Box", ["car", "person"], world.photographs("street")[:3], org=world.team
    )


def survey_unlabelled(world: World) -> None:
    """The survey before anybody worked on it."""
    world.create("City Survey", "Bounding Box", list(VEHICLES), world.photographs("city"), org=world.team)


def survey(world: World) -> None:
    """Two weeks of work of four people: labelled, reviewed, and some waiting for a review."""
    survey_unlabelled(world)
    place = "/projects/City_Survey"
    world.ask("iris", "PATCH", f"{place}/settings", {"workflow": {"review": "all"}})
    truth = {shot: boxes(name, 0.008) for shot, name in SURVEY.items()}
    truth[INCOMPLETE] = [one for one in truth[INCOMPLETE] if one["label"] != "car"]
    for number, (shot, (who, _, seconds)) in enumerate(zip(SURVEY, DONE, strict=False)):
        world.ask(who, "PUT", f"{place}/images/{shot}/annotations", {"annotations": truth[shot]})
        world.ask(who, "POST", f"{place}/images/{shot}/time", {"seconds": seconds})
        if number < ACCEPTED:
            reviewer = "iris" if who == "lena" else "lena"
            world.ask(reviewer, "POST", f"{place}/images/{shot}/review", {"decision": "accept"})
    _back_in_time("City_Survey", {shot: days for shot, (_, days, _) in zip(SURVEY, DONE, strict=False)})


def _back_in_time(folder: str, age: dict[str, int]) -> None:
    """Move the work on these images to the day it is said to be from: the API only knows today."""
    now = datetime.now(UTC).replace(tzinfo=None)
    with transaction() as conn:
        of = select(project.c.id).where(project.c.folder == folder).scalar_subquery()
        ids = conn.execute(select(image.c.path, image.c.id).where(image.c.project_id == of)).all()
        for path, number in ids:
            days = age.get(Path(path).name)
            if days is None:
                continue
            then = now - timedelta(days=days)
            made = {"created_at": then, "updated_at": then}
            conn.execute(update(annotation).where(annotation.c.image_id == number).values(made))
            conn.execute(
                update(annotation_time).where(annotation_time.c.image_id == number).values(started_at=then)
            )
            reviewed = image.c.id == number, image.c.reviewed_at.is_not(None)
            conn.execute(update(image).where(*reviewed).values(reviewed_at=then + timedelta(hours=5)))


PROJECTS: dict[str, Callable[[World], None]] = {
    "street": street,
    "dataset": dataset,
    "animals": animals,
    "animal_photos": animal_photos,
    "semantic": semantic,
    "depth": depth,
    "showroom": showroom,
    "harbour": harbour,
    "clip": clip,
    "masks": masks,
    "tracks": tracks,
    "pilot": pilot,
    "survey": survey,
    "survey_unlabelled": survey_unlabelled,
}
