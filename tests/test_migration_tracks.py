"""The video tracks migration, up and down, on a database of its own, with data.

SQLite in a file; PostgreSQL in a throwaway database beside the suite's when
``VISIOFIRM_DATABASE_URL`` points there. Existing video annotations are given
track ids by chaining ``match`` across their keyframes; a prediction
inherits the track of the keyframe it sits between; going down keeps every
annotation row and drops the track table and column.
"""

from __future__ import annotations

import ast
import json
import os
import random
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

import visiofirm.db.migrations
from visiofirm.db.engine import create, get_engine
from visiofirm.db.migrations.frozen import tracker as frozen
from visiofirm.db.schema import _config
from visiofirm.db.tables import metadata
from visiofirm.domain import BBox
from visiofirm.errors import ValidationFailed
from visiofirm.inference.tracking.pairing import match

BEFORE = "0015_annotation_attributes"
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_tracks_{os.getpid()}"
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    own = create(main.url.set(database=name).render_as_string(hide_password=False))
    yield own
    own.dispose()
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")


def _migrate(engine: sa.Engine, revision: str, *, down: bool = False) -> None:
    config = _config()
    config.attributes["connection"] = engine
    (command.downgrade if down else command.upgrade)(config, revision)


def _seed(conn: sa.Connection) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO users (id, username, email, password_hash, first_name, last_name, company, created_at) "
            "VALUES (1, 'u', 'u@test.local', 'x', 'U', 'U', '', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO organisation (id, name, slug, personal, created_at) VALUES (1, 'o', 'o', false, :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, "
            "visibility, created_at) VALUES (1, 'p1', 'p1', 1, '', 'Video Detection', '', 'organisation', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
            "VALUES (1, 1, 'box', 'box', 1, 'Box', '{}', 0)"
        )
    )
    conn.execute(
        sa.text("INSERT INTO project_class (project_id, task_id, name, position) VALUES (1, 1, 'car', 0)")
    )
    conn.execute(
        sa.text(
            "INSERT INTO video (id, project_id, path, name, duration, fps, frame_count, width, height) "
            "VALUES (1, 1, '/v.mp4', 'v.mp4', 1.0, 10.0, 5, 100, 100)"
        )
    )
    for n in range(5):
        conn.execute(
            sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (:i, 1, :p, 100, 100)"),
            {"i": n + 1, "p": f"/v.mp4#{n}"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO frame (id, video_id, image_id, frame_number, subsampled, timestamp) "
                "VALUES (:f, 1, :i, :n, false, 0)"
            ),
            {"f": n + 1, "i": n + 1, "n": n},
        )
    # Two cars on keyframes 0 and 4, moving right; a prediction on frame 2 near the left one.
    rows = [
        (1, "rect", 0, 0, 10, 10, None),
        (1, "rect", 100, 0, 10, 10, None),
        (5, "rect", 20, 0, 10, 10, None),
        (5, "rect", 120, 0, 10, 10, None),
        (3, "rect", 9, 0, 10, 10, 1.0),
    ]
    for image_id, kind, x, y, w, h, confidence in rows:
        conn.execute(
            sa.text(
                "INSERT INTO annotation (image_id, kind, label, x, y, width, height, rotation, "
                "confidence, task_id, user_id, created_at) "
                "VALUES (:img, :kind, 'car', :x, :y, :w, :h, 0, :c, 1, :u, :now)"
            ),
            {
                "img": image_id,
                "kind": kind,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "c": confidence,
                "u": None if confidence is not None else 1,
                "now": NOW,
            },
        )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_video_tracks_migration_upgrade_backfills_and_downgrade_keeps_data(engine: sa.Engine) -> None:
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        tracks = _rows(
            conn, "SELECT id, video_id, label, attributes, created_by FROM video_track ORDER BY id"
        )
        assert len(tracks) == 2
        assert all(t[1:] == (1, "car", None, 1) for t in tracks), tracks
        links = dict(_rows(conn, "SELECT id, track_id FROM annotation ORDER BY id"))
        # The two cars stay one object each from keyframe 0 to 4; the prediction joins the left one.
        assert links[1] == links[3] == links[5] == tracks[0][0]
        assert links[2] == links[4] == tracks[1][0]
        assert links[1] != links[2]

    # The new table and column carry data.
    with engine.begin() as conn:
        conn.execute(
            sa.text('UPDATE video_track SET attributes = \'{"role":"Driver"}\' WHERE id = :id'),
            {"id": tracks[0][0]},
        )

    _migrate(engine, BEFORE, down=True)
    with engine.connect() as conn:
        columns = {c["name"] for c in sa.inspect(conn).get_columns("annotation")}
        assert "track_id" not in columns
        assert "video_track" not in sa.inspect(conn).get_table_names()
        assert _rows(conn, "SELECT image_id, kind, label, x, confidence FROM annotation ORDER BY id") == [
            (1, "rect", "car", 0.0, None),
            (1, "rect", "car", 100.0, None),
            (5, "rect", "car", 20.0, None),
            (5, "rect", "car", 120.0, None),
            (3, "rect", "car", 9.0, 1.0),
        ]

    # Up again, as an operator retrying an upgrade would.
    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert len(_rows(conn, "SELECT id FROM video_track")) == 2
        assert all(link is not None for (link,) in _rows(conn, "SELECT track_id FROM annotation"))


def test_backfill_prediction_skips_frames_of_other_classes(engine: sa.Engine) -> None:
    """A prediction looks past an annotated frame that only holds another class."""
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)
        conn.execute(
            sa.text(
                "INSERT INTO annotation (image_id, kind, label, x, y, width, height, rotation, "
                "confidence, task_id, user_id, created_at) "
                "VALUES (2, 'rect', 'bus', 50, 0, 10, 10, 0, NULL, 1, 1, :now)"
            ),
            {"now": NOW},
        )

    _migrate(engine, "head")
    with engine.connect() as conn:
        # Frame 0's two cars and frame 4's two cars are separate chains because
        # frame 1 holds only a bus; the bus is the fifth track.
        assert len(_rows(conn, "SELECT id FROM video_track")) == 5
        links = dict(_rows(conn, "SELECT id, track_id FROM annotation ORDER BY id"))
        assert links[5] == links[1], "the frame 2 car prediction joins frame 0's left car"


def test_migrations_import_only_frozen_code() -> None:
    folder = Path(visiofirm.db.migrations.__file__).parent
    imported = {
        (path.name, name)
        for path in [*folder.glob("versions/*.py"), *folder.glob("frozen/*.py")]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for name in _imports(node)
        if name.split(".")[0] == "visiofirm"
    }
    assert imported == {("0017_video_tracks.py", "visiofirm.db.migrations.frozen.tracker")}


def _imports(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return [node.module or ""] if isinstance(node, ast.ImportFrom) else []


def _crowd(conn: sa.Connection) -> None:
    """Shapes of every stored kind on the five frames: close together, tied, of two labels, some unusable."""
    draw = random.Random(17)
    rows = []
    for number in range(120):
        x, y = draw.choice([0, 0.1, 12.5, 40 / 3]), draw.choice([0, 1e-9, 7.3])
        box: dict[str, float | None] = {"x": x, "y": y, "w": draw.choice([10, 0, 3.7]), "h": 5.5}
        segmentation = geometry = None
        if number % 4 == 1:
            box = dict.fromkeys(box)
            segmentation = json.dumps([x, y, x + 9, y, x, y + draw.random()])
        elif number % 4 == 2:
            box = dict.fromkeys(box)
            shapes = ({"bbox": [x, y, 0, 4]}, {"points": [[x, y], [x + 3, y + 1]]}, {"x": x, "y": y}, {})
            geometry = json.dumps(draw.choice(shapes))
        rows.append(
            {**box, "img": draw.randint(1, 5), "label": draw.choice(["car", "bus"]), "seg": segmentation,
             "geo": geometry, "c": draw.choice([None, None, 0.5]), "now": NOW}
        )  # fmt: skip
    conn.execute(
        sa.text(
            "INSERT INTO annotation (image_id, kind, label, x, y, width, height, rotation, segmentation, "
            "geometry, confidence, task_id, user_id, created_at) "
            "VALUES (:img, 'rect', :label, :x, :y, :w, :h, 0, :seg, :geo, :c, 1, 1, :now)"
        ),
        rows,
    )


def _live_box(*values: float) -> BBox:
    try:
        return BBox(*values)
    except ValidationFailed as exc:
        raise ValueError from exc


def test_the_frozen_pairing_gives_what_the_tracker_gives(
    engine: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy was taken from today's tracker. When that one learns to pair better, this test goes."""
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)
        _crowd(conn)

    def linked() -> list[tuple]:
        with engine.connect() as conn:
            return _rows(
                conn,
                "SELECT a.id, a.track_id - (SELECT min(id) FROM video_track), t.label, t.created_by "
                "FROM annotation a LEFT JOIN video_track t ON t.id = a.track_id ORDER BY a.id",
            )

    _migrate(engine, "0017_video_tracks")
    with_frozen = linked()
    assert len({row[1] for row in with_frozen}) > 10

    _migrate(engine, BEFORE, down=True)
    calls = []
    monkeypatch.setattr(frozen, "BBox", _live_box)
    monkeypatch.setattr(frozen, "match", lambda *a: calls.append(a) or match(*a))
    _migrate(engine, "0017_video_tracks")
    assert calls, "the migration did not use the live tracker"
    assert linked() == with_frozen
