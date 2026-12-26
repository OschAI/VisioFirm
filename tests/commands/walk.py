"""Every command that takes ``--json``, run on a project of each kind, and the keys of what it prints."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import cv2
import numpy as np
from pydantic import JsonValue

from tests.commands.conftest import Run, pictures
from visiofirm import Client

# argv without --json -> what the command printed with it
Ask = Callable[..., JsonValue]
Step = tuple[str, JsonValue]
FAULT = "What the walk shows of an incident"


def keys(value: JsonValue, depth: int) -> Iterator[str]:
    """The names in an answer, one on a line; the rows of a list count as one."""
    if isinstance(value, list):
        merged: dict[str, JsonValue] = {}
        for row in value:
            if isinstance(row, dict):
                merged |= {name: item for name, item in row.items() if item or name not in merged}
        yield from (f"[]{line}" for line in keys(merged, depth))
    elif isinstance(value, dict) and depth:
        # How far a job is when it is asked, and so what it can tell, depends on the machine.
        inner = 0 if {"kind", "state", "eta_s"} <= value.keys() else depth - 1
        for key, item in value.items():
            name = re.sub(r":\d+$", ":ID", key)  # a set is named by its id: set:31
            yield name
            yield from (f"{name}.{line}" for line in keys(item, inner))


def number(answer: JsonValue, name: str = "id") -> str:
    """What ``name`` is in an answer, or in the first row of one, as an argument."""
    row = answer[0] if isinstance(answer, list) else answer
    assert isinstance(row, Mapping), answer
    return str(row[name])


def _clip(path: Path) -> str:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), 10.0, (64, 48))
    for n in range(8):
        frame = np.full((48, 64, 3), 90, dtype=np.uint8)
        frame[10:30, 5 + n : 25 + n] = (40, 40, 220)
        writer.write(frame)
    writer.release()
    return str(path)


def walk(run: Run, sdk: Client, folder: Path) -> Iterator[Step]:
    """The name of each step and what it answered."""

    def ask(*argv: str) -> JsonValue:
        said = run(*argv, "--json")
        assert said.code == 0, (argv, said)
        found: JsonValue = json.loads(said.out)
        return found

    def written(name: str, content: JsonValue) -> str:
        (folder / name).write_text(json.dumps(content), encoding="utf-8")
        return str(folder / name)

    photos = pictures(folder / "photos")
    yield "create", ask("create", "Keys", photos, "--type", "Bounding Box", "--classes", "cat,dog")
    yield "sample", ask("sample")
    yield from _files(ask, sdk, photos)
    yield from _suggestions(ask, sdk)
    yield from _review(ask, sdk)
    yield from _project(ask, sdk, written)
    yield from _models(ask, photos)
    yield from _videos(ask, sdk, _clip(folder / "clip.mp4"))
    yield from _webhooks(ask)
    yield from _administration(ask, sdk)


def _files(ask: Ask, sdk: Client, photos: str) -> Iterator[Step]:
    staged = ask("uploads", "send", photos)
    upload = number(staged, "upload_id")
    yield "uploads send", staged
    yield "uploads status", ask("uploads", "status", upload)
    yield "uploads import", ask("uploads", "import", upload, "--project", "Keys")
    yield "uploads discard", ask("uploads", "discard", sdk.upload([photos]).upload_id)


def _suggestions(ask: Ask, sdk: Client) -> Iterator[Step]:
    here, project = ("--project", "Keys"), sdk.project("Keys")
    boxes = [{"label": label, "bbox": [5, 5, 30, 30], "confidence": 0.9} for label in ("cat", "dog")]
    for name in ("p0.png", "p1.png", "p2.png"):
        project.save_predictions(name, boxes)
    project.save_annotations("p2.png", [{"label": "cat", "bbox": [5, 5, 30, 30]}])
    runs = ask("runs", *here)
    yield "runs", runs
    evaluation = ask("evaluate", number(runs), *here)
    yield "evaluate", evaluation
    yield "evaluate --evaluation", ask("evaluate", "--evaluation", number(evaluation), *here)
    yield "evaluations", ask("evaluations", *here)
    yield "uncertainty", ask("uncertainty", *here)
    yield "accept --dry-run", ask("accept", "--dry-run", *here)
    yield "accept", ask("accept", "--images", "p0.png", *here)
    yield "discard --dry-run", ask("discard", "--dry-run", *here)
    yield "discard", ask("discard", "--images", "p1.png", *here)
    yield "balance", ask("balance", *here)
    yield "analytics", ask("analytics", *here)
    yield "log-time", ask("log-time", "p0.png", "12", *here)
    project.commit("First")
    project.save_annotations("p1.png", [{"label": "cat", "bbox": [5, 5, 30, 30]}])
    project.save_annotations("p0.png", [{"label": "dog", "bbox": [5, 5, 30, 30]}])
    yield "diff", ask("diff", project.log()[0].sha, *here)


def _review(ask: Ask, sdk: Client) -> Iterator[Step]:
    here, project = ("--project", "Keys"), sdk.project("Keys")
    flag = ask("flags", "add", "p0.png", "Dark", *here)
    yield "flags add", flag
    yield "flags", ask("flags", *here)
    yield "flags resolve", ask("flags", "resolve", number(flag), "Fine", *here)
    comment = ask("comments", "add", "p0.png", "Hm", *here)
    yield "comments add", comment
    yield "comments", ask("comments", *here)
    yield "comments resolve", ask("comments", "resolve", number(comment), *here)
    yield "comments reopen", ask("comments", "reopen", number(comment), *here)
    own = project.start_annotation_set("p0.png")
    project.save_annotation_set(own.id, [{"label": "cat", "bbox": [5, 5, 30, 30]}], submit=True)
    yield "sets", ask("sets", "p0.png", *here)
    yield "compare", ask("compare", "p0.png", "--ai", *here)
    yield "bulk", ask("bulk", "split", "--set", "split=val", "--images", "p0.png", *here)
    yield "bulk --no-wait", ask("bulk", "split", "--set", "split=val", "--all", "--no-wait", *here)


def _project(ask: Ask, sdk: Client, written: Callable[[str, JsonValue], str]) -> Iterator[Step]:
    here = ("--project", "Keys")
    yield "tasks", ask("tasks", *here)
    yield "tasks --add", ask("tasks", "--add", "scene", "--type", "classification", "--classes", "day", *here)
    yield "tasks --update", ask("tasks", "--update", "scene", "--name", "Moment", *here)
    yield "tasks --remove", ask("tasks", "--remove", "scene", *here)
    attributes = {"attributes": [{"key": "note", "type": "select", "options": ["a", "b"], "required": False}]}
    yield "schema --set", ask("schema", "cat", "--set", written("schema.json", attributes), *here)
    yield "schema", ask("schema", "cat", *here)
    field = written("field.json", {"key": "notes", "type": "text"})
    yield "fields --add", ask("fields", "--add", field, *here)
    yield "fields", ask("fields", *here)
    column = {"name": "Notes", "source": {"type": "field", "field": "notes"}}
    yield "columns --add", ask("columns", "--add", written("column.json", column), *here)
    yield "columns", ask("columns", *here)
    item = str(sdk.project("Keys").images()[0].id)
    answer = written("answer.json", {"values": {"notes": "Wet"}})
    yield "response --validate-only", ask("response", item, "--write", answer, "--validate-only", *here)
    yield "response --write", ask("response", item, "--write", answer, *here)
    yield "response", ask("response", item, *here)
    yield "columns --remove", ask("columns", "--remove", "notes", *here)
    yield "fields --remove", ask("fields", "--remove", "notes", "--confirm", *here)
    document = ask("document", *here)
    yield "document", document
    yield "document --versions", ask("document", "--versions", *here)
    path = written("project.json", document)
    yield "document --apply --dry-run", ask("document", "--apply", path, "--dry-run", *here)
    yield "document --apply", ask("document", "--apply", path, *here)
    saved = ask("templates", "--save", "Kept", *here)
    yield "templates --save", saved
    yield "templates", ask("templates")
    yield "templates --show", ask("templates", "--show", number(saved, "key"))
    yield "templates --delete", ask("templates", "--delete", number(saved, "key"))


def _models(ask: Ask, photos: str) -> Iterator[Step]:
    here = ("--project", "Keys")
    yield "preannotate", ask("preannotate", *here)
    yield "similar --build", ask("similar", "--build", *here)
    yield "similar", ask("similar", "p0.png", *here)
    ask("create", "Cubes", photos, "--type", "3D Bounding Box", "--classes", "box")
    yield "depth --models", ask("depth", "--models", "--project", "Cubes")
    yield "depth", ask("depth", "p0.png", "--project", "Cubes")
    yield "depth --all", ask("depth", "--all", "--project", "Cubes")
    ask("create", "Words", photos, "--type", "Text Recognition (OCR)")
    yield "ocr", ask("ocr", "p0.png", "--project", "Words")
    yield "ocr --preannotate", ask("ocr", "--preannotate", "--project", "Words")
    yield "ocr --search", ask("ocr", "--search", "60606", "--project", "Words")


def _videos(ask: Ask, sdk: Client, clip: str) -> Iterator[Step]:
    ask("create", "Walked_moves", clip, "--type", "Video Detection", "--classes", "square", "--fps", "10")
    here, project = ("--project", "Walked_moves"), sdk.project("Walked_moves")
    video = project.videos()[0].id
    for frame in (0, 6):
        box = {"label": "square", "bbox": [5 + frame, 10, 20, 20]}
        project.save_frame_annotations(video, frame, [box])
    yield "track", ask("track", str(video), "--method", "interpolate", *here)
    attributes = [{"key": "speed", "type": "text", "required": False}]
    project.class_schema("square", attributes=attributes)
    track = project.create_track(video, "square")
    drawn = {"label": "square", "bbox": [5, 10, 20, 20], "track_id": track.id}
    project.save_frame_annotations(video, 0, [drawn])
    yield "tracks", ask("tracks", str(video), *here)
    yield "track-attr", ask("track-attr", str(track.id), "speed", "slow", "--from", "0", *here)
    project.save_frame_annotations(video, 6, [{**drawn, "bbox": [11, 10, 20, 20]}])
    split = ask("track-split", str(track.id), "3", *here)
    yield "track-split", split
    yield "track-merge", ask("track-merge", str(split["track"]["id"]), str(track.id), *here)
    yield "track-class", ask("track-class", str(track.id), "square", *here)
    yield "track-delete", ask("track-delete", str(track.id), "--yes", *here)


def _webhooks(ask: Ask) -> Iterator[Step]:
    here = ("--project", "Keys")
    hook = ask("webhooks", "create", "--url", "http://127.0.0.1:9/hook", *here)
    yield "webhooks create", hook
    yield "webhooks", ask("webhooks", *here)
    yield "webhooks update", ask("webhooks", "update", number(hook), "--name", "Hook", *here)
    yield "webhooks secret", ask("webhooks", "secret", number(hook), *here)
    sent = ask("webhooks", "test", number(hook), *here)
    yield "webhooks test", sent
    again = ("webhooks", "redeliver", number(hook), "--delivery-id", number(sent))
    yield "webhooks redeliver", ask(*again, *here)
    yield "webhooks deliveries", ask("webhooks", "deliveries", number(hook), *here)
    yield "webhooks delete", ask("webhooks", "delete", number(hook), *here)


def _administration(ask: Ask, sdk: Client) -> Iterator[Step]:
    yield "admin signup", ask("admin", "signup", sdk.admin.settings().signup.mode)
    for what in ("overview", "users", "orgs", "projects", "storage", "audit"):
        yield f"admin {what}", ask("admin", what)
    listed = ask("incidents", "list", "--search", FAULT)
    yield "incidents list", listed
    yield "incidents show", ask("incidents", "show", number(listed))
    yield "incidents resolve", ask("incidents", "resolve", number(listed))
