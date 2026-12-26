"""The image browser and the work queue: lists, filters, orders, selections, comments and deletion."""

from __future__ import annotations

import json

from tools.statements.pictures import pictures
from tools.statements.session import Session

YARD = "/projects/Yard"

RULES: list[tuple[str, dict[str, object]]] = [
    ("class", {"key": "class", "op": "in", "value": ["car", "bus"]}),
    ("lack of a class", {"key": "class", "op": "ne", "value": "bus"}),
    ("attribute", {"key": "attribute", "name": "colour", "class": "car", "value": "blue"}),
    ("attribute being there", {"key": "attribute", "name": "seats", "op": "exists", "value": True}),
    ("tag", {"key": "tag", "value": "sun"}),
    ("no such tag", {"key": "tag", "op": "ne", "value": "rain"}),
    ("a choice field", {"key": "field", "name": "weather", "op": "in", "value": ["sun", "rain"]}),
    ("a number field", {"key": "field", "name": "people", "op": "gte", "value": 2}),
    ("a yes or no field", {"key": "field", "name": "checked", "value": True}),
    ("a date field", {"key": "field", "name": "seen", "op": "lt", "value": "2026-03-01"}),
    ("a text field", {"key": "field", "name": "notes", "op": "contains", "value": "dark"}),
    ("a field with several values", {"key": "field", "name": "marks", "op": "has", "value": "blur"}),
    ("metadata", {"key": "meta", "name": "site", "value": "north"}),
    ("column of numbers", {"key": "col", "name": "cars", "op": "gte", "value": 1}),
    ("column of text", {"key": "col", "name": "site", "op": "contains", "value": "nor"}),
    ("annotator", {"key": "annotator", "value": "ada"}),
    ("reviewer", {"key": "reviewer", "value": "ben"}),
    ("status", {"key": "status", "op": "in", "value": ["done", "pre_annotated", "unannotated"]}),
    ("stage", {"key": "stage", "value": "in_review"}),
    ("confidence", {"key": "confidence", "op": "between", "value": [0.2, 0.6]}),
    ("agreement", {"key": "agreement", "op": "lt", "value": 0.9}),
    (
        "agreement with the model",
        {"key": "agreement", "target": "agreement_ai", "op": "exists", "value": True},
    ),
    ("open issues", {"key": "comments", "kind": "issue", "op": "gte", "value": 1}),
    ("size", {"key": "size", "dimension": "min_side", "op": "gte", "value": 10}),
    ("origin", {"key": "origin", "value": "model:*"}),
    ("last change", {"key": "updated", "op": "gte", "value": "2026-01-01", "tz": "Europe/Zurich"}),
    ("text read", {"key": "text", "op": "contains", "value": "exit"}),
    ("name", {"key": "filename", "op": "contains", "value": "a"}),
    ("id", {"key": "id", "op": "lte", "value": 100}),
    ("number of objects", {"key": "objects", "op": "gte", "value": 1}),
    ("number of predictions", {"key": "predictions", "op": "gte", "value": 1}),
    ("open flags", {"key": "flagged", "value": True}),
    ("split", {"key": "split", "value": "val"}),
    ("track", {"key": "track", "value": "car"}),
]

PLAIN: dict[str, dict[str, object]] = {
    "being annotated": {"annotated": True},
    "having no predictions": {"predicted": False},
    "being reviewed": {"reviewed": True},
    "class and certainty": {"has_class": "car", "min_confidence": 0.2, "max_confidence": 0.9},
    "how many boxes": {"min_boxes": 1, "max_boxes": 5},
    "flag, origin and part of the name": {"flagged": True, "origin": "model:*", "search": "a_1"},
    "text, status and split": {"text": "exit", "status": "done", "split": "val"},
    "stage and my queue": {"stage": "new", "queue": "annotate"},
}

ORDERS = [
    "id",
    "-id",
    "name",
    "-name",
    "updated",
    "min_confidence",
    "-max_confidence",
    "uncertainty",
    "agreement",
    "agreement_ai",
    "objects",
    "-comments",
    "col:cars",
    "-col:site",
]


def values(at: Session) -> None:
    found = at.ask("GET", f"{YARD}/images").json()
    first = next(image["id"] for image in found if image["filename"] == "a0.png")
    with at.step("Note where images were taken"):
        items = [{"filename": f"a{index}.png", "meta": {"site": "north"}} for index in range(3)]
        at.ask("POST", f"{YARD}/items/meta", json={"items": items})
    with at.step("Correct where an image was taken"):
        at.ask("PATCH", f"{YARD}/items/{first}/meta", json={"meta": {"site": "south"}})
    with at.step("Fill in an image's fields"):
        body = {"values": {"weather": "sun", "people": 3, "checked": True, "marks": ["blur"]}}
        at.ask("PUT", f"{YARD}/items/{first}/response", json=body)
    with at.step("Read an image's fields"):
        at.ask("GET", f"{YARD}/items/{first}/response")


def lists(at: Session) -> None:
    place = f"{YARD}/images/position"
    with at.step("Browse the images"):
        page = at.ask(
            "GET", f"{YARD}/images/page", params={"limit": 3, "columns": "cars,weather,site"}
        ).json()
    with at.step("Browse further"):
        at.ask("GET", f"{YARD}/images/page", params={"limit": 3, "after": page["next_cursor"]})
    for order in ("-name", "col:cars", "-updated"):
        params = {"limit": 2, "sort": order, "columns": ""}
        page = at.ask("GET", f"{YARD}/images/page", params=params).json()
        with at.step(f"Browse further, ordered by {order}"):
            at.ask("GET", f"{YARD}/images/page", params={**params, "after": page["next_cursor"]})
    for order in ORDERS:
        with at.step(f"Find an image's place in the list ordered by {order}"):
            at.ask("GET", place, params={"filename": "a3.png", "sort": order})
    with at.step("List a random sample of the images"):
        at.ask("GET", f"{YARD}/images", params={"random": 3, "seed": 1})
    for name, params in PLAIN.items():
        with at.step(f"Find an image among those chosen by {name}"):
            at.ask("GET", place, params={**params, "filename": "a3.png"})
    for name, rule in RULES:
        with at.step(f"Find an image among those filtered by {name}"):
            chosen = json.dumps({"rules": [rule]})
            at.ask("GET", place, params={"filename": "a3.png", "filter": chosen})
    with at.step("Count the images, and those that several rules let through"):
        rules = [{"op": "or", "rules": [RULES[0][1], RULES[8][1]]}, {"op": "not", "rules": [RULES[30][1]]}]
        at.ask("GET", f"{YARD}/images/counts", params={"filter": json.dumps({"op": "and", "rules": rules})})
    with at.step("See a project's statistics"):
        at.ask("GET", f"{YARD}/statistics")
    with at.step("See who did how much"):
        at.ask("GET", f"{YARD}/analytics", params={"from": "2026-01-01", "to": "2026-01-31"})
    with at.step("See an image with its annotations drawn"):
        at.ask("GET", f"{YARD}/images/a0.png/render")
    with at.step("See an image's preview"):
        at.ask("GET", f"{YARD}/images/a0.png/thumbnail")
    with at.step("Download images"):
        at.ask("POST", f"{YARD}/images/archive", json={"images": ["a0.png", "a1.png"]})


def remarks(at: Session) -> None:
    with at.step("Flag an image"):
        flag = at.ask("POST", f"{YARD}/images/a0.png/flags", json={"reason": "Too dark"}).json()
    with at.step("Resolve a flag"):
        at.ask("POST", f"{YARD}/flags/{flag['id']}/resolve", json={"resolution": "It is fine"})
    with at.step("Comment on an image"):
        body = {"body": "Is this a car, @ben?", "x": 5, "y": 5}
        said = at.ask("POST", f"{YARD}/images/a0.png/comments", json=body).json()
    with at.step("Resolve a comment"):
        at.ask("PATCH", f"{YARD}/comments/{said['id']}", json={"resolved": True})
    with at.step("Read a project's comments"):
        at.ask("GET", f"{YARD}/comments")


def queue(at: Session) -> None:
    at.ask("PATCH", f"{YARD}/settings", json={"workflow": {"review": "all"}})
    with at.step("Give images to people"):
        body = {"images": ["a5.png", "a6.png", "a7.png"], "to": ["ada", "ben"]}
        at.ask("POST", f"{YARD}/assignments", json=body)
    with at.step("See my queue"):
        at.ask("GET", f"{YARD}/queue")
    with at.step("Take the next image of my queue"):
        taken = at.ask("POST", f"{YARD}/queue/next", who="ben").json()["image"]["image"]
    with at.step("Finish the image I took"):
        body = {"annotations": [{"label": "car", "bbox": [1, 1, 9, 9]}]}
        at.ask("PUT", f"{YARD}/images/{taken}/annotations", json=body, who="ben")
    with at.step("Reject someone's work"):
        body = {"decision": "reject", "comment": "Too small", "category": "inaccurate_shape"}
        at.ask("POST", f"{YARD}/images/{taken}/review", json=body)
    at.ask("PUT", f"{YARD}/images/{taken}/annotations", json={"annotations": []}, who="ben")
    with at.step("Accept someone's work"):
        at.ask("POST", f"{YARD}/images/{taken}/review", json={"decision": "accept"})
    with at.step("Take one image, skip it and let another go"):
        at.ask("POST", f"{YARD}/images/a1.png/claim")
        at.ask("POST", f"{YARD}/images/a1.png/skip", json={"reason": "Not mine"})
        at.ask("POST", f"{YARD}/images/a3.png/claim")
        at.ask("POST", f"{YARD}/images/a3.png/release")
    with at.step("Take the least certain image"):
        at.ask("POST", f"{YARD}/queue/next", params={"order": "least_confident"})
    with at.step("Report time spent on an image"):
        at.ask("POST", f"{YARD}/images/a0.png/time", json={"seconds": 12})


def selections(at: Session) -> None:
    some = ["a0.png", "a1.png", "a2.png"]
    actions: dict[str, dict[str, object]] = {
        "Put the selected images in a split": {"action": "split", "images": some, "split": "val"},
        "Tag the selected images": {"action": "tag", "images": some, "value": "rain", "field": "weather"},
        "Flag the selected images": {"action": "flag", "images": some, "reason": "Look again"},
        "Set the stage of the selected images": {"action": "status", "images": some, "stage": "done"},
        "Assign the selected images": {"action": "assign", "images": some, "to": ["ben"]},
        "Accept predictions of the images filtered": {
            "action": "accept_predictions",
            "filter": {"key": "predictions", "op": "gte", "value": 1},
            "min_confidence": 0.75,
        },
        "Discard predictions of the selected images": {"action": "discard_predictions", "images": some},
        "Export the selected images": {"action": "export", "images": some, "format": "COCO"},
        "Delete the selected images": {"action": "delete", "images": ["a7.png"]},
    }
    # Those that wait for a reviewer are this person's own work.
    at.ask("PATCH", f"{YARD}/settings", json={"workflow": {"self_review": True}})
    for name, body in actions.items():
        with at.step(name):
            at.ask("POST", f"{YARD}/images/bulk", json=body)
    with at.step("Delete an image"):
        at.ask("DELETE", f"{YARD}/images", json={"images": ["a6.png"]})


def imports(at: Session) -> None:
    with at.step("Import images with a COCO file"):
        upload = at.ask("POST", "/uploads").json()["upload_id"]
        coco = {
            "images": [{"id": 1, "file_name": "n0.png", "width": 64, "height": 48}],
            "categories": [{"id": 1, "name": "car"}, {"id": 2, "name": "lorry"}],
            "annotations": [
                {"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 2, 10, 12], "area": 120, "iscrowd": 0},
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 2,
                    "bbox": [20, 9, 10, 12],
                    "area": 120,
                    "iscrowd": 0,
                },
            ],
        }
        files = [*pictures("n", 2), ("files", ("labels.json", json.dumps(coco).encode()))]
        at.ask("POST", f"/uploads/{upload}/batch", files=files)
        at.ask("POST", f"{YARD}/imports", json={"upload_id": upload})
