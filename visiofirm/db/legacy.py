"""Importing a pre-1.4 install into the unified database.

Before 1.4 each project carried its own SQLite file and accounts lived in
``users.db``. Both are read once, copied into the configured database, and the
originals renamed to ``*.imported`` so the work is never repeated. Nothing is
deleted: if the import goes wrong the old files are still there.

The per-project files are first brought to the last per-file schema by
:mod:`visiofirm.db.schema_legacy_sqlite`, which already knew how to read every
earlier shape. This module only has to move rows.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection, insert, select, text

from visiofirm.db.engine import transaction
from visiofirm.db.legacy_files import connect as sqlite_connect
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.schema_legacy_sqlite import migrate_project_db, migrate_user_db
from visiofirm.db.tables import annotation, frame, image, project, project_class, users, video
from visiofirm.db.tasks import insert_preset_task
from visiofirm.db.users import get_account_store
from visiofirm.domain import SetupType

logger = logging.getLogger(__name__)

IMPORTED_SUFFIX = ".imported"


@dataclass(frozen=True, slots=True)
class ImportReport:
    users: int
    projects: tuple[str, ...]

    def __bool__(self) -> bool:
        return bool(self.users or self.projects)


def _reset_sequences(conn: Connection) -> None:
    """Realign PostgreSQL identity columns after rows arrive with explicit ids."""
    if conn.dialect.name != "postgresql":
        return
    for table in (users,):
        conn.execute(
            text(
                f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table.name}), 1))"
            )
        )


def _import_users(conn: Connection, path: Path) -> int:
    """Copy accounts across, keeping their ids.

    Annotations record the annotator's id, so renumbering accounts would
    silently reattribute everybody's work.
    """
    migrate_user_db(path)
    # Only the columns 1.3 actually had: the table is created with
    # CREATE TABLE IF NOT EXISTS, so an existing one never gained the rest.
    columns = ("id", "username", "email", "password_hash", "first_name", "last_name", "company", "api_key")
    with sqlite_connect(path) as legacy:
        rows = legacy.execute(f"SELECT {', '.join(columns)} FROM users ORDER BY id").fetchall()
    if not rows:
        return 0

    existing = set(conn.execute(select(users.c.username)).scalars())
    pending = [
        {
            **{column: row[column] for column in columns},
            "company": row["company"] or "",
            "created_at": datetime.now(UTC),
        }
        for row in rows
        if row["username"] not in existing
    ]
    if pending:
        conn.execute(insert(users), pending)
        _reset_sequences(conn)
    return len(pending)


_ROW_LIMIT = 5000


def _import_project(conn: Connection, folder: Path, org_id: int, created_by: int | None) -> bool:
    """Copy one project database in, returning False if it was already there."""
    database = folder / "config.db"
    if conn.execute(select(project.c.id).where(project.c.folder == folder.name)).first():
        return False

    migrate_project_db(database)
    with sqlite_connect(database) as legacy:
        config = legacy.execute("SELECT * FROM project WHERE id = 1").fetchone()
        classes = legacy.execute("SELECT name, position FROM project_class ORDER BY position, id").fetchall()
        images = legacy.execute("SELECT * FROM image ORDER BY id").fetchall()
        annotations = legacy.execute("SELECT * FROM annotation ORDER BY id").fetchall()
        videos = legacy.execute("SELECT * FROM video ORDER BY id").fetchall()
        frames = legacy.execute("SELECT * FROM frame ORDER BY id").fetchall()

    setup_type = SetupType(config["setup_type"] if config else "Bounding Box")
    project_id: int = conn.execute(
        insert(project)
        .values(
            folder=folder.name,
            name=config["name"] if config else folder.name,
            org_id=org_id,
            created_by=created_by,
            description=(config["description"] if config else "") or "",
            setup_type=str(setup_type),
            annotation_style=config["annotation_style"] if config else None,
            created_at=(_timestamp(config["created_at"]) if config else None) or _utcnow(),
        )
        .returning(project.c.id)
    ).scalar_one()
    # A 1.x project is a preset: its classes and annotations are its one task's.
    task_id = insert_preset_task(conn, project_id, setup_type)

    if classes:
        conn.execute(
            insert(project_class),
            [
                {
                    "project_id": project_id,
                    "task_id": task_id,
                    "name": row["name"],
                    "position": row["position"],
                }
                for row in classes
            ],
        )

    image_ids: dict[int, int] = {}
    for start in range(0, len(images), _ROW_LIMIT):
        chunk = images[start : start + _ROW_LIMIT]
        result = conn.execute(
            insert(image).returning(image.c.id, image.c.path),
            [
                {
                    "project_id": project_id,
                    "path": row["path"],
                    "width": row["width"],
                    "height": row["height"],
                    "reviewed_at": _timestamp(row["reviewed_at"]),
                    "reviewed_by": row["reviewed_by"],
                }
                for row in chunk
            ],
        )
        by_path = {path: new_id for new_id, path in result}
        for row in chunk:
            image_ids[row["id"]] = by_path[row["path"]]

    pending = [
        {
            "image_id": image_ids[row["image_id"]],
            "task_id": task_id,
            "user_id": row["user_id"],
            "kind": row["kind"],
            "label": row["label"],
            "x": row["x"],
            "y": row["y"],
            "width": row["width"],
            "height": row["height"],
            "rotation": row["rotation"] or 0.0,
            "segmentation": row["segmentation"],
            "confidence": row["confidence"],
            "created_at": _timestamp(row["created_at"]),
        }
        for row in annotations
        if row["image_id"] in image_ids
    ]
    for start in range(0, len(pending), _ROW_LIMIT):
        conn.execute(insert(annotation), pending[start : start + _ROW_LIMIT])

    video_ids: dict[int, int] = {}
    for row in videos:
        video_ids[row["id"]] = conn.execute(
            insert(video)
            .values(
                project_id=project_id,
                path=row["path"],
                name=row["name"],
                duration=row["duration"],
                fps=row["fps"],
                frame_count=row["frame_count"],
                width=row["width"],
                height=row["height"],
            )
            .returning(video.c.id)
        ).scalar_one()

    pending_frames = [
        {
            "video_id": video_ids[row["video_id"]],
            "image_id": image_ids[row["image_id"]],
            "frame_number": row["frame_number"],
            "subsampled": bool(row["subsampled"]),
            "timestamp": row["timestamp"],
        }
        for row in frames
        if row["video_id"] in video_ids and row["image_id"] in image_ids
    ]
    for start in range(0, len(pending_frames), _ROW_LIMIT):
        conn.execute(insert(frame), pending_frames[start : start + _ROW_LIMIT])

    logger.info(
        "Imported %s: %d images, %d annotations, %d videos",
        folder.name,
        len(image_ids),
        len(pending),
        len(video_ids),
    )
    return True


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _timestamp(value: str | None) -> datetime | None:
    """Legacy timestamps are ``YYYY-MM-DD HH:MM:SS`` text in UTC."""
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _retire(path: Path) -> None:
    """Move an imported file aside, along with any WAL companions."""
    for companion in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        if companion.exists():
            companion.rename(companion.with_name(companion.name + IMPORTED_SUFFIX))


def import_legacy_install(projects_dir: Path, users_db: Path) -> ImportReport:
    """Bring a pre-1.4 install into the configured database. Idempotent."""
    candidates = (
        sorted(entry for entry in projects_dir.iterdir() if (entry / "config.db").is_file())
        if projects_dir.exists()
        else []
    )
    if not users_db.is_file() and not candidates:
        return ImportReport(0, ())

    with transaction() as conn:
        imported_users = _import_users(conn, users_db) if users_db.is_file() else 0

    accounts = get_account_store().users()
    owner = accounts[0] if accounts else None
    if owner is None:
        # Projects need an owning organisation, and an organisation needs an
        # account. Leave the folders untouched until somebody signs up.
        if users_db.is_file():
            _retire(users_db)
        return ImportReport(imported_users, ())

    org = get_organisation_store().personal_organisation(owner.id, owner.username)
    imported: list[str] = []
    for folder in candidates:
        with transaction() as conn:
            moved = _import_project(conn, folder, org.org_id, owner.id)
        if moved:
            imported.append(folder.name)
        _retire(folder / "config.db")

    if users_db.is_file():
        _retire(users_db)
    return ImportReport(imported_users, tuple(imported))
