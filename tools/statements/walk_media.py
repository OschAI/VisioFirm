"""Projects of videos, of text in images and of 3D boxes. Stand-ins answer for the models."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from PIL import Image

import visiofirm.inference.depth
from tools.statements.pictures import BUS, CAR, clip, guess, moved, pictures
from tools.statements.session import Session
from visiofirm.inference.depth import DepthMap
from visiofirm.inference.ocr import engines
from visiofirm.inference.ocr.reading import TextBox


def videos(at: Session) -> None:
    road = "/projects/Road"
    with at.step("Create a project from an uploaded video"):
        upload = at.ask("POST", "/uploads").json()["upload_id"]
        at.ask("POST", f"/uploads/{upload}/batch", files=[("files", ("clip.mp4", clip(at.folder)))])
        body = {
            "name": "Road",
            "setup_type": "Video Detection",
            "classes": ["car", "bus"],
            "upload_id": upload,
        }
        at.ask("POST", "/projects", json=body)
    video = at.ask("GET", f"{road}/videos").json()[0]["id"]
    seats = {"key": "seats", "type": "number", "scope": "track"}
    lights = {"key": "lights", "type": "bool", "scope": "frame"}
    at.ask("PUT", f"{road}/classes/car/schema", json={"attributes": [seats, lights]})
    with at.step("List a project's videos"):
        at.ask("GET", f"{road}/videos")
    with at.step("List a video's frames"):
        frames = [f["frame_number"] for f in at.ask("GET", f"{road}/videos/{video}/frames").json()]
    first, last = frames[0], frames[-1]
    with at.step("Create a track"):
        track = at.ask("POST", f"{road}/videos/{video}/tracks", json={"label": "car"}).json()["id"]
    other = at.ask("POST", f"{road}/videos/{video}/tracks", json={"label": "car"}).json()["id"]
    at.ask("PATCH", f"{road}/tracks/{other}", json={"attributes": {"seats": 5}})
    with at.step("Annotate a frame"):
        body = {"annotations": [{**CAR, "track_id": track}, BUS]}
        at.ask("PUT", f"{road}/videos/{video}/frames/{first}/annotations", json=body)
    body = {"annotations": [{**moved(CAR, 6), "track_id": other}, moved(BUS, 2)]}
    at.ask("PUT", f"{road}/videos/{video}/frames/{last}/annotations", json=body)
    with at.step("Change one object of a frame"):
        drawn = at.ask("GET", f"{road}/videos/{video}/annotations").json()
        shape = drawn[str(first)]["annotations"][0]["id"]
        at.ask("PATCH", f"{road}/annotations/{shape}", json={"attributes": {"lights": True}})
    seeds = [
        {**CAR, "track_id": track, "keyframe_frame": first},
        {**BUS, "keyframe_frame": first},
        {**moved(CAR, 6), "track_id": other, "keyframe_frame": last},
        {**moved(BUS, 2), "keyframe_frame": last},
    ]
    with at.step("Track objects between two keyframes, one of them drawn as two tracks"):
        body = {"method": "interpolate", "start_frame": first, "end_frame": last, "annotations": seeds}
        at.ask("POST", f"{road}/videos/{video}/tracking", json=body)
    _tracks(at, road, video, track, frames)


def _tracks(at: Session, road: str, video: int, track: int, frames: list[int]) -> None:
    with at.step("Read a video's annotations"):
        at.ask("GET", f"{road}/videos/{video}/annotations")
    with at.step("List a video's tracks"):
        at.ask("GET", f"{road}/videos/{video}/tracks")
    with at.step("Set an attribute of a whole track"):
        at.ask("PATCH", f"{road}/tracks/{track}", json={"attributes": {"seats": 4}})
    with at.step("Set an attribute from one frame on"):
        body = {"key": "lights", "value": True, "from_frame": frames[0], "until": "end"}
        at.ask("PATCH", f"{road}/tracks/{track}/attributes", json=body)
    with at.step("Relabel a track"):
        at.ask("PATCH", f"{road}/tracks/{track}", json={"label": "bus"})
    with at.step("Accept a video's predictions"):
        at.ask("POST", f"{road}/predictions/accept", json={"video_id": video, "min_confidence": 0})
    with at.step("Clear a range of frames"):
        params = {"video_id": video, "start_frame": frames[1], "end_frame": frames[1]}
        at.ask("DELETE", f"{road}/annotations", params=params)
    with at.step("Browse the frames"):
        at.ask("GET", f"{road}/images/page", params={"limit": 2})
    with at.step("Let an assistant read a video's tracks"):
        at.tool("list_tracks", project="Road", video_id=video)
    with at.step("Export a video's annotations"):
        at.ask("POST", f"{road}/exports", json={"format": "MOT"})
    with at.step("Export everything of a video project"):
        at.ask("POST", f"{road}/exports", json={"format": "VISIOFIRM_JSONL"})


class _Reader:
    name = "rapidocr"

    def close(self) -> None: ...

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        width = float(image.width - 2)
        rows = [(1.0, 2.0, width, 10.0), (1.0, 20.0, width, 10.0)]
        return [
            TextBox(word, 0.9, (x, y, w, h), (x, y, x + w, y, x + w, y + h, x, y + h))
            for word, (x, y, w, h) in zip(("EXIT", "LEFT"), rows, strict=True)
        ]


def texts(at: Session) -> None:
    signs = "/projects/Signs"
    engine = _Reader()
    engines.resolve_ocr = lambda name: name
    engines.load_engine = lambda name: engine
    at.ask(
        "POST",
        "/projects",
        json={"name": "Signs", "setup_type": "Text Recognition (OCR)", "classes": ["text"]},
    )
    at.ask("POST", f"{signs}/images", files=pictures("s", 3))
    with at.step("Read the text of an image"):
        at.ask("POST", f"{signs}/images/s0.png/ocr", json={"engine": "rapidocr"})
    with at.step("Predict the text of every image"):
        at.ask(
            "POST", f"{signs}/predictions", json={"mode": "ocr", "engine": "rapidocr", "images": ["s1.png"]}
        )
    lines = [
        {"label": "text", "bbox": [1, 2, 60, 10], "text": "Exit", "reading_order": 2},
        {"label": "text", "bbox": [1, 20, 60, 10], "text": "Left", "reading_order": 1},
    ]
    with at.step("Annotate the text of an image"):
        at.ask("PUT", f"{signs}/images/s0.png/annotations", json={"annotations": lines})
    shapes = at.ask("GET", f"{signs}/images/s0.png/annotations").json()["annotations"]
    with at.step("Set the reading order"):
        order = [shape["id"] for shape in reversed(shapes)]
        at.ask("POST", f"{signs}/images/s0.png/reading-order", json={"annotation_ids": order})
    with at.step("Search the text read"):
        at.ask("GET", f"{signs}/text", params={"q": "exit"})
    with at.step("Browse the images with their text"):
        at.ask("GET", f"{signs}/images/page", params={"text": "exit", "limit": 2})


def depths(at: Session) -> None:
    lot = "/projects/Lot"
    ramp = np.tile(np.linspace(1, 20, 64, dtype=np.float32), (48, 1))
    visiofirm.inference.depth.estimate = lambda image, *, model, device=None: DepthMap(ramp, model)
    at.ask("POST", "/projects", json={"name": "Lot", "setup_type": "3D Bounding Box", "classes": ["car"]})
    at.ask("POST", f"{lot}/images", files=pictures("d", 3))
    with at.step("Estimate the depth of an image"):
        at.ask("POST", f"{lot}/images/d0.png/depth", json={})
    with at.step("Estimate the depth of every image without one"):
        at.ask("POST", f"{lot}/depth", json={})
    with at.step("Draw a 3D box"):
        box = {"cx": 0.5, "cy": 1.2, "cz": 8.0, "length": 4.2, "width": 1.8, "height": 1.5}
        body = {"annotations": [{**CAR, "box3d": box}, guess({**CAR, "box3d": box}, 0.5)]}
        at.ask("PUT", f"{lot}/images/d0.png/annotations", json=body)


def masks(at: Session) -> None:
    field = "/projects/Field"
    at.ask(
        "POST",
        "/projects",
        json={"name": "Field", "setup_type": "Semantic Segmentation", "classes": ["grass"]},
    )
    at.ask("POST", f"{field}/images", files=pictures("f", 1))
    with at.step("Paint a class on an image"):
        body = {"annotations": [{"label": "grass", "mask": {"size": [48, 64], "counts": [100, 200, 2772]}}]}
        at.ask("PUT", f"{field}/images/f0.png/annotations", json=body)
