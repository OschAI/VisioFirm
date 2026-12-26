"""Stored history names what it is about: the task of an object, and ids that nothing else gets later.

Revision ID: 0026_commit_home
Revises: 0025_readable_json

An object of a commit that names no task belongs to the project's oldest one. That is known now, and not once
the task was deleted, so ``dataset_commit.home_task_id`` keeps it. A beta could delete tasks already: a commit
from before the oldest task was lost keeps none, and says so when it is read. Manifests, and with them every
sha, date and image hash, stay as they are. What was saved on a branch, and an undo not yet used, name the
task themselves.

SQLite gave the id of a deleted row to the next one if it was the highest, and what history holds of the first
became the second's. The tables whose ids it names count on from the highest that was ever used.
Projects have a way of their own (``db.settings.unused_project_id``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import zlib
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import pairwise
from typing import NamedTuple

import sqlalchemy as sa
from alembic import op

revision = "0026_commit_home"
down_revision = "0025_readable_json"
branch_labels = None
depends_on = None

logger = logging.getLogger(__name__)
COUNTING = ("project_task", "image", "video_track", "annotation")
_ID = re.compile(r'^(\s*"?id"? INTEGER) NOT NULL,', re.MULTILINE)
_KEY = re.compile(r',\s*(?:CONSTRAINT "?\w+"? )?PRIMARY KEY \("?id"?\)')


def _table(name: str, *columns: str) -> sa.TableClause:
    return sa.table(name, *map(sa.column, columns))


_task = _table("project_task", "id", "project_id", "key", "type_key", "archived_at")
_image = _table("image", "id", "project_id")
_blob = _table("annotation_blob", "project_id", "hash", "content")
_commit = sa.table(
    "dataset_commit",
    *map(sa.column, ("id", "project_id", "sha", "home_task_id")),
    sa.column("manifest", sa.LargeBinary),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
_entry = sa.table(
    "branch_entry",
    *map(sa.column, ("project_id", "branch", "image_id", "blob_hash")),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_schema = sa.table(
    "project_schema",
    *map(sa.column, ("project_id", "version", "document", "note")),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
_message = sa.table(
    "agent_message",
    *map(sa.column, ("id", "role", "content")),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def _manifest(conn: sa.Connection, commit_id: int) -> dict:
    packed = conn.execute(sa.select(_commit.c.manifest).where(_commit.c.id == commit_id)).scalar_one()
    return json.loads(zlib.decompress(packed))


# --------------------------------------------------------------- the home of older objects
def _named(key: str) -> str:
    """The key a task had before it was archived as "key-archived-id", which keeps 45 characters of it."""
    return re.sub(r"-archived-\d+x*$", "", key)[:45]


def _since(conn: sa.Connection, project_id: int, home: int) -> datetime | None:
    """When the last task that may have been older than ``home`` was deleted, as the project's schemas tell.

    A schema lists the active tasks. One that a later schema lacks, or lists with another type, is lost unless it
    was archived: a task with its key and type may be another one.
    """
    tasks = conn.execute(
        sa.select(_task.c.id, _task.c.key, _task.c.type_key, _task.c.archived_at).where(
            _task.c.project_id == project_id
        )
    ).all()
    today = {task.id: (_named(task.key), task.type_key) for task in tasks}
    archived = Counter(today[task.id] for task in tasks if task.archived_at is not None)
    listed = [
        ({(t["key"][:45], t["type"]) for t in json.loads(text)["tasks"]}, note or "", _utc(at))
        for text, note, at in conn.execute(
            sa.select(_schema.c.document, _schema.c.note, _schema.c.created_at)
            .where(_schema.c.project_id == project_id)
            .order_by(_schema.c.version)
        )
    ]
    ended = Counter(
        task
        for (before, _, _), (after, note, _) in pairwise(listed)
        for task in before - after
        if note != f"task removed: {task[0]}"
    )
    began: dict[tuple[str, str], int] = {}  # each active task, and the first schema that lists it
    aside: dict[tuple[str, str], int] = {}  # the same of those that were archived
    lost: list[tuple[int, datetime]] = []
    for number, (active, note, at) in enumerate(listed):
        removed = _named(note.removeprefix("task removed: ")) if note.startswith("task removed: ") else None
        for task in began.keys() - active:
            first = began.pop(task)
            hidden = note.startswith(f"task archived: {task[0]}") or ended[task] <= archived[task]
            if hidden and task[0] != removed:
                aside[task] = first
            else:
                lost.append((first, at))
        lost += [(aside.pop(task), at) for task in list(aside) if task[0] == removed]
        for task in active - began.keys():
            began[task] = aside.get(task, number)
    seen = aside | began
    # Gone without a schema that tells when.
    lost += [(first, datetime.max.replace(tzinfo=UTC)) for task, first in seen.items() if task not in today.values()]
    mine = seen.get(today[home], len(listed))
    return max((at for first, at in lost if first <= mine), default=None)


class _Home(NamedTuple):
    """A project's oldest task, for what was written after ``since``, when an older one was last there."""

    task_id: int
    since: datetime | None

    def of(self, written: datetime | None) -> int | None:
        known = self.since is None or (written is not None and _utc(written) > self.since)
        return self.task_id if known else None


def _homes(conn: sa.Connection) -> dict[int, _Home]:
    """The home of each project's older objects, given to its commits."""
    homes: dict[int, _Home] = {}
    oldest = sa.select(sa.func.min(_task.c.id)).group_by(_task.c.project_id)
    tasks = conn.execute(sa.select(_task.c.id, _task.c.project_id).where(_task.c.id.in_(oldest)))
    for task_id, project_id in tasks.all():
        since = _since(conn, project_id, task_id)
        # One that has its home already got it before a downgrade.
        mine = sa.and_(_commit.c.project_id == project_id, _commit.c.home_task_id.is_(None))
        homes[project_id] = home = _Home(task_id, since)
        if since is None:
            conn.execute(sa.update(_commit).where(mine).values(home_task_id=task_id))
            continue
        for commit_id, made in _made(conn, mine):
            this = _commit.c.id == commit_id
            if home.of(made) is not None:
                conn.execute(sa.update(_commit).where(this).values(home_task_id=task_id))
                continue
            sha = conn.execute(sa.select(_commit.c.sha).where(this)).scalar_one()
            logger.warning(
                "Commit %s of project %s: a task it may have had was deleted, and it is not known which. "
                "Its objects that name no task cannot be read.",
                sha,
                project_id,
            )
    return homes


def _made(conn: sa.Connection, mine: sa.ColumnElement[bool]) -> list[tuple[int, datetime]]:
    rows = conn.execute(sa.select(_commit.c.id, _commit.c.created_at).where(mine).order_by(_commit.c.id))
    return [(commit_id, made) for commit_id, made in rows]


def _images(manifest: dict) -> dict:
    held = manifest.get("images")
    return held if isinstance(held, dict) else manifest


def _name_branches(conn: sa.Connection, homes: dict[int, _Home]) -> None:
    """What was saved on a branch names its tasks; 0 is a task that is not known."""
    for project_id, branch, image_id, digest, written in conn.execute(sa.select(_entry)).all():
        of_blob = sa.and_(_blob.c.project_id == project_id, _blob.c.hash == digest)
        text = conn.execute(sa.select(_blob.c.content).where(of_blob)).scalar_one_or_none()
        items = json.loads(text or "[]")  # an image without objects has no blob
        if all("task" in item for item in items):
            continue
        home = homes[project_id].of(written) or 0
        named = sorted(({"task": home} | item for item in items), key=lambda i: json.dumps(i, sort_keys=True))
        content = json.dumps(named, sort_keys=True, separators=(",", ":"))
        kept = hashlib.sha256(content.encode()).hexdigest()
        there = sa.select(_blob.c.hash).where(_blob.c.project_id == project_id, _blob.c.hash == kept)
        if conn.execute(there).first() is None:
            conn.execute(sa.insert(_blob).values(project_id=project_id, hash=kept, content=content))
        entry = sa.and_(
            _entry.c.project_id == project_id, _entry.c.branch == branch, _entry.c.image_id == image_id
        )
        conn.execute(sa.update(_entry).where(entry).values(blob_hash=kept))


def _journals(conn: sa.Connection) -> Iterator[tuple[int, dict, datetime]]:
    """The state of each image an assistant's session changed, for its undo."""
    for message_id in conn.execute(sa.select(_message.c.id).where(_message.c.role == "journal")).scalars().all():
        one = sa.select(_message.c.content, _message.c.created_at).where(_message.c.id == message_id)
        content, written = conn.execute(one).one()
        yield message_id, json.loads(content), written


def _name_journals(conn: sa.Connection, homes: dict[int, _Home]) -> None:
    for message_id, held, written in _journals(conn):
        if all(row.get("task_id") for row in held["rows"]):
            continue
        of_image = sa.select(_image.c.project_id).where(_image.c.id == held["image_id"])
        home = homes.get(conn.execute(of_image).scalar_one_or_none() or 0)
        task_id = home.of(written) if home else None
        if task_id is not None:  # else its undo is refused
            held["rows"] = [row | {"task_id": row.get("task_id") or task_id} for row in held["rows"]]
            conn.execute(
                sa.update(_message).where(_message.c.id == message_id).values(content=json.dumps(held))
            )


# --------------------------------------------------------------- ids that are used once
def _used(conn: sa.Connection) -> dict[str, int]:
    """The highest id that history holds for each table."""
    top = dict.fromkeys(COUNTING, 0)

    def see(name: str, value: object) -> None:
        if isinstance(value, int):
            top[name] = max(top[name], value)

    flagged = sa.select(sa.func.max(sa.column("annotation_id"))).select_from(sa.table("annotation_flag"))
    see("annotation", conn.execute(flagged).scalar())
    naming = sa.or_(*(_blob.c.content.contains(f'"{key}":') for key in ("task", "track_id")))
    for text in conn.execute(sa.select(_blob.c.content).where(naming)).yield_per(100).scalars():
        for item in json.loads(text):
            see("project_task", item.get("task"))
            see("video_track", item.get("track_id"))
    for _, held, _ in _journals(conn):
        see("image", held["image_id"])
        for row in held["rows"]:
            see("project_task", row.get("task_id"))
            see("video_track", row.get("track_id"))
            see("annotation", row.get("id"))
    return top


def _count_on(conn: sa.Connection, name: str, used: int) -> None:
    """Rebuild a SQLite table as it is, with AUTOINCREMENT: its next id is above ``used`` and every one there."""
    objects = "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type {} 'table' AND sql IS NOT NULL"
    (old,) = conn.exec_driver_sql(objects.format("="), (name,)).scalars()
    if "AUTOINCREMENT" not in old:
        body, ids = _ID.subn(r"\1 NOT NULL PRIMARY KEY AUTOINCREMENT,", old[old.index("(") :])
        body, keys = _KEY.subn("", body)
        if (ids, keys) != (1, 1):
            raise RuntimeError(f"The table {name} is not as VisioFirm made it: {old}")
        indexes = conn.exec_driver_sql(objects.format("<>"), (name,)).scalars().all()
        conn.exec_driver_sql(f"CREATE TABLE _counting {body}")
        conn.exec_driver_sql(f"INSERT INTO _counting SELECT * FROM {name}")
        conn.exec_driver_sql(f"DROP TABLE {name}")
        conn.exec_driver_sql(f"ALTER TABLE _counting RENAME TO {name}")
        for index in indexes:
            conn.exec_driver_sql(index)
    highest = conn.exec_driver_sql(f"SELECT coalesce(max(id), 0) FROM {name}").scalar_one()
    counted = conn.exec_driver_sql("SELECT max(seq) FROM sqlite_sequence WHERE name = ?", (name,)).scalar()
    conn.exec_driver_sql("DELETE FROM sqlite_sequence WHERE name = ?", (name,))
    conn.exec_driver_sql(
        "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, max(highest, counted or 0, used))
    )


def upgrade() -> None:
    conn = op.get_bind()
    # A downgrade leaves it, see below.
    if "home_task_id" not in {column["name"] for column in sa.inspect(conn).get_columns("dataset_commit")}:
        op.add_column("dataset_commit", sa.Column("home_task_id", sa.Integer(), nullable=True))
    homes = _homes(conn)
    _name_branches(conn, homes)
    _name_journals(conn, homes)
    if conn.dialect.name != "sqlite":
        return  # a sequence never goes back
    used = _used(conn)
    for name in COUNTING:
        _count_on(conn, name, used[name])


def downgrade() -> None:
    """Manifests of the images alone, which is what older versions read.

    ``home_task_id`` stays, which they do not look at: a commit's home may not be known a second time, when tasks
    were deleted meanwhile. The tables go on counting.
    """
    conn = op.get_bind()
    for commit_id in conn.execute(sa.select(_commit.c.id)).scalars().all():
        stored = _manifest(conn, commit_id)
        if (images := _images(stored)) is not stored:
            packed = zlib.compress(json.dumps(images, sort_keys=True, separators=(",", ":")).encode())
            conn.execute(sa.update(_commit).where(_commit.c.id == commit_id).values(manifest=packed))
