"""Undoing a change to an approved image leaves who approved it, and when."""

from __future__ import annotations

import os

from sqlalchemy import select

from tests.assistant.people import Person, new_project
from visiofirm.db.engine import connection
from visiofirm.db.tables import image

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def _approval(project: str) -> tuple:
    with connection() as conn:
        found = select(image.c.reviewed_by, image.c.reviewed_at).where(
            image.c.path.contains(f"{project}{os.sep}", autoescape=True)
        )
        return tuple(conn.execute(found).one())


def test_an_undo_keeps_who_approved_the_image(people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "UndoApproved", images=1)
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    before = _approval(name)
    assert None not in before
    agent = owner.in_session(owner.client.post("/agent/sessions", json={"project": name}).json()["id"])
    held = agent.call("get_annotations", project=name, image="i0.png")["annotations"][0]["id"]
    agent.call("update_annotation", project=name, annotation_id=held, label="bus")
    agent.call("undo_my_session", project=name, confirm=True)
    assert _approval(name) == before
