"""The pre-1.4 SQLite layout, kept so it can be read and imported.

VisioFirm now stores everything in one database (see :mod:`visiofirm.db.tables`).
Installs created before that have one SQLite file per project plus a separate
``users.db``; :mod:`visiofirm.db.legacy` normalises each of those files with the
migrations below and then copies the rows across. Nothing else uses this module.

Original notes follow.


The schema is tracked with ``PRAGMA user_version`` instead of the previous
approach -- ``CREATE TABLE IF NOT EXISTS`` plus ``PRAGMA table_info`` probes
and conditional ``ALTER TABLE`` on every single open -- which made the real
shape of a database impossible to state.

Two structural changes carry most of the simplification:

* ``Annotations`` and ``Preannotations`` become one ``annotations`` table with
  a nullable ``confidence``.  ``NULL`` means a human drew it.  The two tables
  held identical geometry and forced every read, write and delete path to be
  written twice.
* ``ReviewedImages`` folds into ``image.reviewed_at``/``reviewed_by``,
  removing a table and a ``LEFT JOIN`` from the hot listing query.

``classes`` also gains an explicit ``position``.  YOLO imports map a numeric
class id onto the project's class list, and that list used to come from a
``SELECT`` with no ``ORDER BY`` -- so the mapping depended on undefined row
order.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from visiofirm.db.legacy_files import transaction


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    description: str
    statements: tuple[str, ...]


PROJECT_MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="Unified annotation schema",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS project (
                id               INTEGER PRIMARY KEY CHECK (id = 1),
                name             TEXT    NOT NULL,
                description      TEXT    NOT NULL DEFAULT '',
                setup_type       TEXT    NOT NULL,
                annotation_style TEXT,
                created_at       TEXT    NOT NULL DEFAULT (datetime('now'))
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS project_class (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                name     TEXT    NOT NULL UNIQUE,
                position INTEGER NOT NULL DEFAULT 0
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS image (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                path        TEXT    NOT NULL UNIQUE,
                width       INTEGER NOT NULL,
                height      INTEGER NOT NULL,
                reviewed_at TEXT,
                reviewed_by INTEGER
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS annotation (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                image_id     INTEGER NOT NULL REFERENCES image(id) ON DELETE CASCADE,
                user_id      INTEGER,
                kind         TEXT    NOT NULL CHECK (kind IN ('rect','obbox','polygon','classification')),
                label        TEXT    NOT NULL,
                x            REAL,
                y            REAL,
                width        REAL,
                height       REAL,
                rotation     REAL    NOT NULL DEFAULT 0,
                segmentation TEXT,
                confidence   REAL,
                created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS video (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                path        TEXT    NOT NULL UNIQUE,
                name        TEXT    NOT NULL,
                duration    REAL    NOT NULL DEFAULT 0,
                fps         REAL    NOT NULL DEFAULT 0,
                frame_count INTEGER NOT NULL DEFAULT 0,
                width       INTEGER NOT NULL DEFAULT 0,
                height      INTEGER NOT NULL DEFAULT 0
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS frame (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id     INTEGER NOT NULL REFERENCES video(id) ON DELETE CASCADE,
                image_id     INTEGER NOT NULL REFERENCES image(id) ON DELETE CASCADE,
                frame_number INTEGER NOT NULL,
                subsampled   INTEGER NOT NULL DEFAULT 0,
                timestamp    REAL    NOT NULL DEFAULT 0,
                UNIQUE (video_id, frame_number)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_annotation_image ON annotation(image_id)",
            "CREATE INDEX IF NOT EXISTS idx_annotation_pending ON annotation(image_id) WHERE confidence IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_annotation_label ON annotation(label)",
            "CREATE INDEX IF NOT EXISTS idx_frame_video ON frame(video_id, frame_number)",
        ),
    ),
    Migration(
        version=2,
        description="Compatibility views for modules not yet ported",
        statements=(
            # Transitional.  Exporters, the tracker and the plotting helpers
            # still read the pre-1.4 table names; these views let them keep
            # working against the unified schema while they are ported one at
            # a time.  Each view is dropped as its last reader moves over --
            # `grep -rn "FROM Images\|FROM Annotations"` shows what is left.
            # Reads only: writes go through ProjectRepository.
            """
            CREATE VIEW IF NOT EXISTS Project_Configuration AS
            SELECT name AS project_name, description, setup_type,
                   annotation_style AS annotation_style_config, created_at AS creation_date
            FROM project
            """,
            """
            CREATE VIEW IF NOT EXISTS Classes AS
            SELECT name AS class_name FROM project_class ORDER BY position, id
            """,
            """
            CREATE VIEW IF NOT EXISTS Images AS
            SELECT id AS image_id, path AS absolute_path, width, height FROM image
            """,
            """
            CREATE VIEW IF NOT EXISTS Annotations AS
            SELECT id AS annotation_id, image_id, user_id, kind AS type, label AS class_name,
                   x, y, width, height, rotation, segmentation
            FROM annotation WHERE confidence IS NULL
            """,
            """
            CREATE VIEW IF NOT EXISTS Preannotations AS
            SELECT id AS preannotation_id, image_id, kind AS type, label AS class_name,
                   x, y, width, height, rotation, segmentation, confidence
            FROM annotation WHERE confidence IS NOT NULL
            """,
            """
            CREATE VIEW IF NOT EXISTS ReviewedImages AS
            SELECT id AS image_id, reviewed_at, reviewed_by AS user_id
            FROM image WHERE reviewed_at IS NOT NULL
            """,
            """
            CREATE VIEW IF NOT EXISTS Videos AS
            SELECT id AS video_id, path AS absolute_path, name, duration, fps,
                   frame_count, width, height
            FROM video
            """,
            """
            CREATE VIEW IF NOT EXISTS Frames AS
            SELECT id AS frame_id, video_id, image_id, frame_number, subsampled, timestamp
            FROM frame
            """,
        ),
    ),
    Migration(
        version=3,
        description="Drop the pre-1.4 compatibility views",
        statements=tuple(
            # Every reader has been ported to ProjectRepository, so the bridge
            # comes down.  Migrations are append-only history: a fresh database
            # briefly creates these in v2 and drops them here, which costs
            # microseconds and keeps the upgrade path honest for databases that
            # stopped at v2.
            f"DROP VIEW IF EXISTS {name}"
            for name in (
                "Frames",
                "Videos",
                "ReviewedImages",
                "Preannotations",
                "Annotations",
                "Images",
                "Classes",
                "Project_Configuration",
            )
        ),
    ),
)

USER_MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="Accounts",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT    NOT NULL UNIQUE,
                email         TEXT    NOT NULL UNIQUE,
                password_hash TEXT    NOT NULL,
                first_name    TEXT    NOT NULL,
                last_name     TEXT    NOT NULL,
                company       TEXT    NOT NULL DEFAULT '',
                api_key       TEXT    UNIQUE,
                created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
            )
            """,
        ),
    ),
)

# The video-frame save path wrote 'bbox'/'segmentation' while every other path
# wrote 'rect'/'polygon', so a project could hold both spellings of one kind.
_LEGACY_KIND = {
    "bbox": "rect",
    "rect": "rect",
    "obbox": "obbox",
    "segmentation": "polygon",
    "polygon": "polygon",
    "classification": "classification",
}


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


def _apply(conn: sqlite3.Connection, migrations: Sequence[Migration]) -> int:
    current: int = conn.execute("PRAGMA user_version").fetchone()[0]
    for migration in migrations:
        if migration.version <= current:
            continue
        for statement in migration.statements:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {int(migration.version)}")
        current = migration.version
    return current


def _normalise_kind(raw: str | None, setup_type: str, *, has_box: bool, has_polygon: bool) -> str:
    """Map a legacy ``type`` onto the constrained ``kind`` vocabulary.

    The geometry actually present on the row wins: a project may be declared
    "Oriented Bounding Box" and still hold polygons, and the old reader simply
    relabelled those as ``obbox`` while leaving them without a box.
    """
    kind = _LEGACY_KIND.get((raw or "").lower(), "rect")
    if kind == "polygon" and not has_polygon:
        kind = "rect" if has_box else "classification"
    if kind in ("rect", "obbox"):
        if not has_box:
            kind = "polygon" if has_polygon else "classification"
        elif setup_type == "Oriented Bounding Box":
            kind = "obbox"
    return kind


_LEGACY_TABLES = (
    "Project_Configuration",
    "Classes",
    "Images",
    "Annotations",
    "Preannotations",
    "ReviewedImages",
    "Videos",
    "Frames",
)


def _upgrade_legacy_project(conn: sqlite3.Connection) -> None:
    """Copy a pre-1.4 project database onto the unified schema.

    SQLite matches table names case-insensitively, so the legacy ``Images`` and
    the new ``images`` are the same table.  The old ones are therefore renamed
    out of the way first and dropped once their rows have been copied across.

    Rows whose image is missing are left behind rather than carried over:
    foreign keys were never enforced before, so orphans are expected.
    """
    config = conn.execute(
        "SELECT project_name, description, setup_type, annotation_style_config, creation_date "
        "FROM Project_Configuration LIMIT 1"
    ).fetchone()
    setup_type = (config["setup_type"] if config else None) or "Bounding Box"

    # Enforcement is deferred to COMMIT: the legacy tables reference each
    # other, and they are dropped in dependency order only at the very end.
    conn.execute("PRAGMA defer_foreign_keys = ON")

    present = [table for table in _LEGACY_TABLES if _table_exists(conn, table)]
    for table in present:
        conn.execute(f"ALTER TABLE {table} RENAME TO legacy_{table}")

    for statement in PROJECT_MIGRATIONS[0].statements:
        conn.execute(statement)

    if config is not None:
        _copy_config(conn, config, setup_type)
    _copy_classes_and_images(conn)
    for table in ("legacy_Annotations", "legacy_Preannotations"):
        if _table_exists(conn, table):
            _copy_annotations(conn, table, setup_type)
    _copy_videos(conn)

    for table in reversed(present):  # children before parents
        conn.execute(f"DROP TABLE IF EXISTS legacy_{table}")

    # Views are created after the legacy tables are gone: they share names.
    for migration in PROJECT_MIGRATIONS[1:]:
        for statement in migration.statements:
            conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {PROJECT_MIGRATIONS[-1].version}")


def _copy_config(conn: sqlite3.Connection, config: sqlite3.Row, setup_type: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO project (id, name, description, setup_type, annotation_style, created_at) "
        "VALUES (1, ?, ?, ?, ?, COALESCE(?, datetime('now')))",
        (
            config["project_name"],
            config["description"] or "",
            setup_type,
            config["annotation_style_config"],
            config["creation_date"],
        ),
    )


def _copy_classes_and_images(conn: sqlite3.Connection) -> None:
    if _table_exists(conn, "legacy_Classes"):
        conn.execute(
            "INSERT OR IGNORE INTO project_class (name, position) "
            "SELECT class_name, ROW_NUMBER() OVER (ORDER BY rowid) - 1 "
            "FROM legacy_Classes WHERE class_name IS NOT NULL"
        )
    if _table_exists(conn, "legacy_Images"):
        conn.execute(
            "INSERT OR IGNORE INTO image (id, path, width, height) "
            "SELECT image_id, absolute_path, COALESCE(width, 0), COALESCE(height, 0) "
            "FROM legacy_Images WHERE absolute_path IS NOT NULL"
        )
    if _table_exists(conn, "legacy_ReviewedImages"):
        conn.execute(
            "UPDATE image SET"
            "  reviewed_at = (SELECT COALESCE(r.reviewed_at, datetime('now'))"
            "                 FROM legacy_ReviewedImages r WHERE r.image_id = image.id),"
            "  reviewed_by = (SELECT r.user_id FROM legacy_ReviewedImages r WHERE r.image_id = image.id)"
            " WHERE EXISTS (SELECT 1 FROM legacy_ReviewedImages r WHERE r.image_id = image.id)"
        )


def _copy_annotations(conn: sqlite3.Connection, table: str, setup_type: str) -> None:
    predicted = table == "legacy_Preannotations"
    rows = conn.execute(f"SELECT a.* FROM {table} a JOIN image i ON i.id = a.image_id").fetchall()
    conn.executemany(
        "INSERT INTO annotation "
        "(image_id, user_id, kind, label, x, y, width, height, rotation, segmentation, confidence) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                row["image_id"],
                None if predicted else row["user_id"],
                _normalise_kind(
                    row["type"],
                    setup_type,
                    has_box=row["width"] is not None and row["height"] is not None,
                    has_polygon=bool(row["segmentation"]),
                ),
                row["class_name"] or "",
                row["x"],
                row["y"],
                row["width"],
                row["height"],
                row["rotation"] or 0.0,
                row["segmentation"],
                float(row["confidence"]) if predicted and row["confidence"] is not None else None,
            )
            for row in rows
        ],
    )


def _copy_videos(conn: sqlite3.Connection) -> None:
    if _table_exists(conn, "legacy_Videos"):
        conn.execute(
            "INSERT OR IGNORE INTO video (id, path, name, duration, fps, frame_count, width, height) "
            "SELECT video_id, absolute_path, COALESCE(name, ''), COALESCE(duration, 0), COALESCE(fps, 0), "
            "       COALESCE(frame_count, 0), COALESCE(width, 0), COALESCE(height, 0) "
            "FROM legacy_Videos WHERE absolute_path IS NOT NULL"
        )
    if _table_exists(conn, "legacy_Frames"):
        conn.execute(
            "INSERT OR IGNORE INTO frame (video_id, image_id, frame_number, subsampled, timestamp) "
            "SELECT f.video_id, f.image_id, f.frame_number, COALESCE(f.subsampled, 0), COALESCE(f.timestamp, 0) "
            "FROM legacy_Frames f JOIN video v ON v.id = f.video_id JOIN image i ON i.id = f.image_id"
        )


def migrate_project_db(path: str | Path) -> int:
    """Bring a project database to the current schema; returns its version."""
    with transaction(path) as conn:
        if conn.execute("PRAGMA user_version").fetchone()[0] == 0 and _table_exists(
            conn, "Project_Configuration"
        ):
            _upgrade_legacy_project(conn)
            return PROJECT_MIGRATIONS[-1].version
        return _apply(conn, PROJECT_MIGRATIONS)


def migrate_user_db(path: str | Path) -> int:
    """Bring the accounts database to the current schema; returns its version."""
    with transaction(path) as conn:
        return _apply(conn, USER_MIGRATIONS)
