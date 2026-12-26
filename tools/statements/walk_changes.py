"""Changes that reach what people stored: narrower attributes, a new project.json, a rejection."""

from __future__ import annotations

import json
from collections.abc import Sequence

import numpy as np
from PIL.Image import Image

import visiofirm.services.similarity
from tools.statements.pictures import BUS, CAR, clip, guess, moved, pictures
from tools.statements.session import Session
from visiofirm.services.similarity import Embedder

DEPOT = "/projects/Depot"
FILM = "/projects/Film"
COLOUR = {"key": "colour", "type": "choice", "options": ["red", "blue"]}
SEATS = {"key": "seats", "type": "number"}
LIGHTS = {"key": "lights", "type": "bool", "scope": "frame"}
DOORS = {"key": "doors", "type": "number", "scope": "track"}
BLUE = {**CAR, "attributes": {"colour": "blue", "seats": 4}}
AREA = {"label": "roof", "segmentation": [4, 4, 30, 6, 28, 30, 6, 26]}


class _Embedder(Embedder):
    """Stands in for CLIP: an image is its colour, a text the first of them."""

    def __init__(self) -> None:
        pass

    def images(self, pictures: Sequence[Image]) -> np.ndarray:
        found = np.stack([np.asarray(picture, dtype=np.float32)[0, 0] for picture in pictures])
        return np.asarray(found / np.linalg.norm(found, axis=1, keepdims=True), dtype=np.float32)

    def text(self, query: str) -> np.ndarray:
        return np.asarray([0.0, 0.8, 0.6], dtype=np.float32)


def several_on_one_image(at: Session) -> None:
    """Two people on each image, whose work is then rejected."""
    tasks = [
        {"key": "boxes", "type": "box", "classes": ["car", "bus"]},
        {"key": "areas", "type": "polygon", "classes": ["roof"]},
    ]
    body = {"name": "Depot", "setup_type": "Multi-task", "tasks": tasks, "org": "field-lab"}
    at.ask("POST", "/projects", json=body)
    at.ask("POST", f"{DEPOT}/images", files=pictures("p", 4))
    boxes = {"task": "boxes"}
    at.ask("PUT", f"{DEPOT}/classes/car/schema", params=boxes, json={"attributes": [COLOUR, SEATS]})
    at.ask(
        "PATCH", f"{DEPOT}/settings", json={"workflow": {"overlap": 2, "review": "all", "self_review": True}}
    )
    with at.step("Take the next image of a queue where two people do each"):
        taken = at.ask("POST", f"{DEPOT}/queue/next").json()["image"]["image"]
    with at.step("See the queue of an image two people do"):
        at.ask("GET", f"{DEPOT}/queue", who="ben")
    for who in ("ada", "ben"):
        mine = at.ask("POST", f"{DEPOT}/images/{taken}/sets", params=boxes, json={"start": "blank"}, who=who)
        body = {"annotations": [BLUE], "submit": True}
        path = f"{DEPOT}/sets/{mine.json()['id']}/annotations"
        at.ask("PUT", path, params=boxes, json=body, who=who)
    with at.step("Reject an image that two people did"):
        body = {"decision": "reject", "comment": "Too large", "category": "inaccurate_shape"}
        at.ask("POST", f"{DEPOT}/images/{taken}/review", json=body)
    at.ask("PATCH", f"{DEPOT}/settings", json={"workflow": {"overlap": 1}})


def narrower_attributes(at: Session) -> None:
    boxes = {"task": "boxes"}
    for name in ("p1.png", "p2.png"):
        at.ask("PUT", f"{DEPOT}/images/{name}/annotations", params=boxes, json={"annotations": [BLUE, BUS]})
    at.ask(
        "PUT", f"{DEPOT}/images/p2.png/annotations", params={"task": "areas"}, json={"annotations": [AREA]}
    )
    column = {"key": "seats", "name": "Seats", "source": {"type": "count", "task": "boxes"}}
    at.ask("POST", f"{DEPOT}/columns", json=column)
    with at.step("List a project's columns"):
        at.ask("GET", f"{DEPOT}/columns")
    with at.step("Narrow a class's attributes when objects and people's own annotations have values"):
        only = {**COLOUR, "options": ["red"]}
        at.ask("PUT", f"{DEPOT}/classes/car/schema", params=boxes, json={"attributes": [only, SEATS]})


def similar_images(at: Session) -> None:
    model = _Embedder()
    visiofirm.services.similarity.embedder = lambda: model
    with at.step("Index the images by what they show"):
        at.ask("POST", f"{DEPOT}/similarity/index", json={})
    with at.step("Find images like one"):
        at.ask("POST", f"{DEPOT}/similarity/search", json={"image": "p1.png"})
    with at.step("Filter the images by a class of one task and who drew it"):
        me = at.ask("GET", "/me").json()["id"]
        rules = [{"key": "class", "task": "boxes", "value": "car"}, {"key": "annotator", "value": me}]
        params = {"filter": json.dumps({"rules": rules}), "limit": 2}
        at.ask("GET", f"{DEPOT}/images/page", params=params)
    with at.step("Filter the images by likeness to a text"):
        rule = '{"rules": [{"key": "similarity", "text": "a car", "limit": 2}]}'
        at.ask("GET", f"{DEPOT}/images/page", params={"filter": rule, "limit": 2})


def smaller_project_json(at: Session) -> None:
    """A document without a field's option, a class, a column and a task that are in use."""
    weather = {"key": "weather", "type": "choice", "options": ["sun", "rain"]}
    marks = {"key": "marks", "type": "multi", "options": ["blur", "glare"]}
    document = at.ask("GET", f"{DEPOT}/schema").json()
    document["fields"] = [weather, marks]
    extra = {"key": "roofs", "name": "Roofs", "source": {"type": "count", "task": "areas"}}
    document["columns"].append(extra)
    at.ask("PUT", f"{DEPOT}/schema", json={"document": document, "confirm": True})
    ids = {i["filename"]: i["id"] for i in at.ask("GET", f"{DEPOT}/images").json()}
    values = {"weather": "rain", "marks": ["blur", "glare"]}
    at.ask("PUT", f"{DEPOT}/items/{ids['p1.png']}/response", json={"values": values})

    document["columns"][0]["name"] = "Seats in all"
    boxes = next(task for task in document["tasks"] if task["key"] == "boxes")
    document["fields"] = [{**weather, "options": ["sun"]}, {**marks, "options": ["blur"]}]
    document["columns"] = [column for column in document["columns"] if column["key"] != "roofs"]
    boxes["classes"] = [
        {"name": "car", "attributes": [{**COLOUR, "options": ["green"]}]},
        {"name": "lorry", "attributes": []},
    ]
    with at.step("Try out a project.json that takes away what is in use"):
        at.ask("PUT", f"{DEPOT}/schema", json={"document": document, "dry_run": True})
    with at.step("Apply a project.json with fewer options and classes, dropping what no longer fits"):
        body = {"document": document, "confirm": True, "strategy": "map"}
        at.ask("PUT", f"{DEPOT}/schema", json=body)
    areas = next(task for task in document["tasks"] if task["key"] == "areas")
    areas["type"] = "point"
    with at.step("Apply a project.json with a task of another type, keeping the old one hidden"):
        body = {"document": document, "confirm": True, "strategy": "archive"}
        at.ask("PUT", f"{DEPOT}/schema", json=body)
    document["tasks"] = [boxes]
    with at.step("Apply a project.json without a task, keeping it hidden"):
        at.ask("PUT", f"{DEPOT}/schema", json={**body, "document": document})
    with at.step("Read an earlier project.json"):
        at.ask("GET", f"{DEPOT}/schema", params={"version": 1})
    document["tasks"] = [boxes, {**areas, "key": "spots"}]
    at.ask("PUT", f"{DEPOT}/schema", json={**body, "document": document})
    document["tasks"] = [{**boxes, "classes": []}, {**areas, "key": "spots", "type": "polyline"}]
    spot = {"annotations": [{"label": "roof", "points": [[7, 9]]}]}
    at.ask("PUT", f"{DEPOT}/images/p1.png/annotations", params={"task": "spots"}, json=spot)
    at.ask("DELETE", f"{DEPOT}/tasks/spots", params={"archive": True})
    with at.step("Apply a project.json that names a task as an archived one was"):
        at.ask("PUT", f"{DEPOT}/schema", json={**body, "document": document})
    document["tasks"] = [{**boxes, "classes": []}, {**areas, "key": "spots"}]
    with at.step("Apply a project.json with a task of another type, dropping its work"):
        at.ask("PUT", f"{DEPOT}/schema", json={**body, "document": document, "strategy": "map"})
    document["tasks"] = [{**boxes, "classes": []}]
    with at.step("Apply a project.json without a task, dropping its work"):
        at.ask("PUT", f"{DEPOT}/schema", json={**body, "document": document, "strategy": "map"})


def on_a_video(at: Session) -> None:
    upload = at.ask("POST", "/uploads").json()["upload_id"]
    at.ask("POST", f"/uploads/{upload}/batch", files=[("files", ("film.mp4", clip(at.folder)))])
    body = {"name": "Film", "setup_type": "Video Detection", "classes": ["car"], "upload_id": upload}
    at.ask("POST", "/projects", json=body)
    video = at.ask("GET", f"{FILM}/videos").json()[0]["id"]
    at.ask("PUT", f"{FILM}/classes/car/schema", json={"attributes": [COLOUR, LIGHTS, DOORS]})
    at.ask("POST", f"{FILM}/tasks", json={"key": "events", "type": "event", "classes": ["stop"]})
    events = {"task": "events"}
    at.ask("PUT", f"{FILM}/classes/stop/schema", params=events, json={"attributes": [COLOUR, SEATS]})
    with at.step("Add a column that counts a video's objects"):
        task = at.ask("GET", f"{FILM}/tasks").json()[0]["key"]
        column = {"key": "cars", "name": "Cars", "source": {"type": "count", "task": task}}
        at.ask("POST", f"{FILM}/columns", json=column)
    track = at.ask("POST", f"{FILM}/videos/{video}/tracks", json={"label": "car"}).json()["id"]
    at.ask("PATCH", f"{FILM}/tracks/{track}", json={"attributes": {"doors": 4}})
    blue = {"attributes": {"colour": "blue", "lights": True}}
    with at.step("Annotate a frame of a video with a column"):
        body = {"annotations": [{**CAR, **blue, "track_id": track}]}
        at.ask("PUT", f"{FILM}/videos/{video}/frames/0/annotations", json=body)
    with at.step("Mark a moment of a video"):
        moment = {"task": "events", "label": "stop", "frame": 3, "values": {"colour": "blue", "seats": 2}}
        at.ask("PUT", f"{FILM}/items/{video}/response", json={"values": {}, "events": [moment]})
    with at.step("Export everything of a video project with a column"):
        at.ask("POST", f"{FILM}/exports", json={"format": "VISIOFIRM_JSONL"})
    with at.step("Narrow a class's attributes when objects and tracks have values"):
        at.ask("PUT", f"{FILM}/classes/car/schema", json={"attributes": [LIGHTS]})
    with at.step("Narrow the attributes of a kind of moment"):
        only = {**COLOUR, "options": ["red"]}
        at.ask("PUT", f"{FILM}/classes/stop/schema", params=events, json={"attributes": [only, SEATS]})
    document = at.ask("GET", f"{FILM}/schema").json()
    document["tasks"][0]["classes"].append({"name": "bus", "attributes": []})
    with at.step("Apply a project.json to a video project, dropping what no longer fits"):
        body = {"document": document, "confirm": True, "strategy": "map"}
        at.ask("PUT", f"{FILM}/schema", json=body)
    with at.step("Rename a class of tracks"):
        at.ask("POST", f"{FILM}/classes/car/rename", json={"new_name": "auto"})
    with at.step("Delete a class of a video project"):
        at.ask("DELETE", f"{FILM}/classes/bus")
    with at.step("Archive a task of a video project"):
        at.ask("DELETE", f"{FILM}/tasks/{task}", params={"archive": True})


def undone_predictions(at: Session) -> None:
    """An assistant's session that replaced a run's proposals, taken back."""
    path = f"{DEPOT}/images/p3.png"
    before = {"predictions": [guess(CAR, 0.6)], "origin": "model:yolo"}
    at.ask("PUT", f"{path}/predictions", params={"task": "boxes"}, json=before)
    session = at.ask("POST", "/agent/sessions", json={"project": "Depot", "title": "Again"}).json()["id"]
    signed = {"x-visiofirm-agent-session": session}
    after = {"predictions": [guess(moved(CAR, 2), 0.7)], "origin": "model:other", "replace": True}
    at.ask("PUT", f"{path}/predictions", params={"task": "boxes"}, json=after, headers=signed)
    with at.step("Undo an assistant's predictions, which had replaced others"):
        at.ask("POST", f"{DEPOT}/agent-sessions/{session}/undo", json={})


def changes(at: Session) -> None:
    several_on_one_image(at)
    narrower_attributes(at)
    undone_predictions(at)
    similar_images(at)
    smaller_project_json(at)
    on_a_video(at)
