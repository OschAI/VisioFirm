"""What an agent's session changed: each image as it was before, and the tag of what was left on it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import chain

from pydantic import BaseModel, JsonValue

from visiofirm.core.actor import current as current_actor
from visiofirm.db.agent_journal import (
    AFTER,
    BEFORE,
    append_entries,
    changes_on_record,
    hold_session,
    images_on_record,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.etags import etag_of_rows

# The images an enclosing :func:`journalled` block already records.
_recorded: ContextVar[frozenset[int]] = ContextVar("visiofirm_journalled", default=frozenset())


@contextmanager
def journalled(repo: ProjectRepository, image_ids: Iterable[int]) -> Iterator[None]:
    """In an agent's session, record each image before the block first changes it, and its state after.

    The state it was left in is what tells a later edit by a person. A write
    to many images opens one block for all: every save inside joins it.
    """
    ids = sorted(set(image_ids) - _recorded.get())
    session_id = current_actor().session_id if current_actor().kind == "agent" else None
    # Held also with nothing to add: the block may lock a run, and always in this order.
    if session_id is None or not ids or not hold_session(session_id):
        yield
        return
    done = images_on_record(session_id)
    append_entries(session_id, BEFORE, _as_they_are(repo, [i for i in ids if i not in done]))
    token = _recorded.set(_recorded.get().union(ids))
    try:
        yield
    finally:
        _recorded.reset(token)
    rows = repo.annotations.rows_by_image(ids)
    tracks = _tracks_of(repo, rows)
    left = [{"image_id": i, "etag": etag_of_rows(rows.get(i, ())), "tracks": tracks.get(i, [])} for i in ids]
    append_entries(session_id, AFTER, left)


def _as_they_are(repo: ProjectRepository, image_ids: Collection[int]) -> list[dict[str, object]]:
    rows = repo.annotations.rows_by_image(image_ids)
    reviewed = repo.images.reviewed_among(image_ids)
    tracks = _tracks_of(repo, rows)
    return [
        {
            "image_id": image_id,
            "project_id": repo.project_id,
            "reviewed": image_id in reviewed,
            "rows": rows.get(image_id, []),
            "tracks": tracks.get(image_id, []),
        }
        for image_id in image_ids
    ]


def _tracks_of(
    repo: ProjectRepository, rows: Mapping[int, Iterable[Mapping[str, object]]]
) -> dict[int, list[dict[str, object]]]:
    """The tracks that the objects of each of these images are on."""
    named = {
        image_id: {track_id for row in of_image if isinstance(track_id := row["track_id"], int)}
        for image_id, of_image in rows.items()
    }
    found = repo.tracks.those_there(set(chain.from_iterable(named.values())))
    entry: dict[int, dict[str, object]] = {
        i: {"track_id": i, "video_id": t.video_id, "label": t.label, "attributes": t.attributes}
        for i, t in found.items()
    }
    return {image_id: [entry[i] for i in sorted(ids & entry.keys())] for image_id, ids in named.items()}


class Track(BaseModel):
    """A track that an image's objects were on."""

    track_id: int
    video_id: int
    label: str
    attributes: str | None = None


class Before(BaseModel):
    """An image before a session changed it."""

    image_id: int
    project_id: int | None = None  # of an entry without one: the project that asks
    reviewed: bool = False
    rows: list[dict[str, JsonValue]]
    tracks: list[Track] = []  # an entry of before 2.0 has none


class After(BaseModel):
    """What a session left on an image."""

    image_id: int
    etag: str
    tracks: list[Track] = []


def states(repo: ProjectRepository, session_id: str) -> tuple[dict[int, Before], dict[int, After]]:
    """This project's images as they were before a session, and what it left on any."""
    before: dict[int, Before] = {}
    after: dict[int, After] = {}
    for role, content in changes_on_record(session_id):
        if role == AFTER:
            left = After.model_validate_json(content)
            after[left.image_id] = left
            continue
        entry = Before.model_validate_json(content)
        if entry.project_id in (None, repo.project_id):
            before.setdefault(entry.image_id, entry)
    return before, after


def accepted(rows: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """An image's objects among its rows, without the proposals."""
    return [row for row in rows if row.get("confidence") is None]
