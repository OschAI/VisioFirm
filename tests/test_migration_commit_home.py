"""Older commits get the task of their objects, and ids are used once: up and down with data, on both databases."""

from __future__ import annotations

import json
import logging
import os
import zlib
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command

from visiofirm.db.engine import create, get_engine
from visiofirm.db.schema import _config

DOWN, HERE = "0025_readable_json", "0026_commit_home"
COUNTING = ("project_task", "image", "video_track", "annotation")
BOX = {"label": "car", "kind": "rect", "bbox": [1.0, 2.0, 3.0, 4.0]}


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-commits.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_commits_{os.getpid()}"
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


def _at(minute: int) -> str:
    """As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps."""
    return f"2026-01-01 12:{minute:02}:00+00:00"


def _seed(conn: sa.Connection) -> None:
    """A beta's: "whole" has its two tasks; "lost" had its oldest one deleted at 12:20, after two of its commits."""

    def add(table: str, **values: object) -> None:
        names = ", ".join(f'"{name}"' for name in values)
        marks = ", ".join(f":{name}" for name in values)
        conn.execute(sa.text(f"INSERT INTO {table} ({names}) VALUES ({marks})"), values)

    person = {"password_hash": "x", "first_name": "U", "last_name": "U", "company": ""}
    add("users", id=1, username="u", email="u@test.local", created_at=_at(0), **person)
    add("organisation", id=1, name="o", slug="o", personal=False, created_at=_at(0))
    for id_, folder in ((1, "whole"), (2, "lost")):
        add(
            "project",
            id=id_,
            folder=folder,
            name=folder,
            org_id=1,
            description="",
            setup_type="Multi-task",
            created_at=_at(0),
        )
    for id_, project_id, key in ((1, 1, "one"), (2, 1, "two"), (4, 2, "two")):
        task = {"type_key": "box", "type_version": 1, "name": key, "config": "{}", "position": id_}
        add("project_task", id=id_, project_id=project_id, key=key, **task)
    for version, minute, keys in ((2, 1, ["one", "two"]), (3, 20, ["two"])):
        document = json.dumps({"tasks": [{"key": key, "type": "box"} for key in keys]})
        add("project_schema", project_id=2, version=version, document=document, created_at=_at(minute))
    for id_, project_id in ((1, 1), (2, 2)):
        add("image", id=id_, project_id=project_id, path=f"/k/{id_}.png", width=64, height=48)
        shape = {"kind": "rect", "label": "car", "rotation": 0, "created_at": _at(0)}
        add("annotation", id=id_, image_id=id_, task_id=(1, 4)[id_ - 1], **shape)
    add("annotation_flag", project_id=1, image_id=1, annotation_id=70, reason="?", created_at=_at(0))
    blobs = {"plain": [BOX], "naming": [BOX, {**BOX, "task": 9, "track_id": 50}]}
    for project_id in (1, 2):
        for digest, content in blobs.items():
            add("annotation_blob", project_id=project_id, hash=digest, content=json.dumps(content))
        for number, minute in enumerate((5, 10, 30)):
            add(
                "dataset_commit",
                project_id=project_id,
                sha=f"{project_id}{number}",
                parent_sha=f"{project_id}{number - 1}" if number else None,
                branch="main",
                message="m",
                manifest=zlib.compress(json.dumps({"home": "plain", "tasks": "naming"}).encode()),
                stats="{}",
                created_at=_at(minute),
            )
        for branch, minute in (("early", 10), ("late", 30)):
            add(
                "branch_entry",
                project_id=project_id,
                branch=branch,
                image_id=project_id,
                blob_hash="plain",
                updated_at=_at(minute),
            )
        add(
            "agent_session",
            id=f"s{project_id}",
            user_id=1,
            channel="mcp",
            title="",
            status="active",
            prompt_tokens=0,
            completion_tokens=0,
            updated_at=_at(0),
            created_at=_at(0),
        )
        for seq, minute in ((1, 10), (2, 30)):
            held = {
                "image_id": project_id,
                "rows": [{"id": 1, "label": "car"}, {"task_id": 4, "track_id": 60}],
            }
            content = json.dumps(held)
            message = {"session_id": f"s{project_id}", "seq": seq, "role": "journal", "content": content}
            add("agent_message", **message, created_at=_at(minute))
    gone = json.dumps({"image_id": 80, "rows": []})
    add("agent_message", session_id="s1", seq=3, role="journal", content=gone, created_at=_at(1))


def _stored(engine: sa.Engine) -> dict[str, list[tuple[object, ...]]]:
    """Every row but the revision's."""
    held = sa.MetaData()
    held.reflect(engine)
    with engine.connect() as conn:
        return {
            table.name: sorted(tuple(row) for row in conn.execute(sa.select(table)).all())
            for table in held.sorted_tables
            if table.name != "alembic_version"
        }


def _commits(engine: sa.Engine, *columns: str) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        rows = conn.execute(sa.text(f"SELECT {', '.join(columns)} FROM dataset_commit ORDER BY sha")).all()
    return [tuple(row) for row in rows]


@pytest.fixture
def filled(engine: sa.Engine) -> sa.Engine:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)
    return engine


AS_THEY_WERE = (
    "sha",
    "parent_sha",
    "merge_parent_sha",
    "branch",
    "message",
    "manifest",
    "stats",
    "created_at",
)


def test_older_commits_get_the_task_of_their_objects(filled, caplog) -> None:
    before = _commits(filled, *AS_THEY_WERE)
    with caplog.at_level(logging.WARNING):
        _migrate(filled, HERE)
    assert _commits(filled, *AS_THEY_WERE) == before
    assert _commits(filled, "sha", "home_task_id") == [
        ("10", 1),
        ("11", 1),
        ("12", 1),
        ("20", None),
        ("21", None),
        ("22", 4),
    ]
    told = [record.getMessage() for record in caplog.records if "not known which" in record.getMessage()]
    assert [line.split()[1] for line in told] == ["20", "21"]


def test_branches_and_undos_name_the_task_of_their_objects(filled) -> None:
    _migrate(filled, HERE)
    with filled.connect() as conn:
        entries = conn.execute(
            sa.text(
                "SELECT e.project_id, e.branch, b.content FROM branch_entry e "
                "JOIN annotation_blob b ON b.project_id = e.project_id AND b.hash = e.blob_hash "
                "ORDER BY e.project_id, e.branch"
            )
        ).all()
        journals = conn.execute(
            sa.text("SELECT session_id, seq, content FROM agent_message ORDER BY session_id, seq")
        ).all()
    assert [json.loads(content)[0]["task"] for _, _, content in entries] == [1, 1, 0, 4]
    named = {(s, seq): [row.get("task_id") for row in json.loads(c)["rows"]] for s, seq, c in journals}
    assert named == {
        ("s1", 1): [1, 4],
        ("s1", 2): [1, 4],
        ("s1", 3): [],
        ("s2", 1): [None, 4],
        ("s2", 2): [4, 4],
    }


def test_no_row_is_lost_and_no_id_is_used_again(filled) -> None:
    before = _stored(filled)
    _migrate(filled, HERE)
    after = _stored(filled)
    for name in ("project", "project_task", "image", "annotation", "video_track", "annotation_flag"):
        assert after[name] == before[name], name
    assert {name: len(rows) for name, rows in before.items() if name != "annotation_blob"} == {
        name: len(rows) for name, rows in after.items() if name != "annotation_blob"
    }
    if filled.dialect.name != "sqlite":
        return
    with filled.connect() as conn:
        tables = dict(conn.exec_driver_sql("SELECT name, sql FROM sqlite_master WHERE type = 'table'").all())
        assert all("PRIMARY KEY AUTOINCREMENT" in tables[name] for name in COUNTING)
        counted = dict(conn.exec_driver_sql("SELECT name, seq FROM sqlite_sequence").all())
        assert counted == {"project_task": 9, "image": 80, "video_track": 60, "annotation": 70}
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


def test_an_interrupted_upgrade_runs_again(filled, monkeypatch) -> None:
    if filled.dialect.name != "sqlite":
        pytest.skip("PostgreSQL takes the whole upgrade back")
    real = sa.Connection.exec_driver_sql

    def stopped(self: sa.Connection, statement: str, *rest: object, **options: object) -> object:
        if statement == "DROP TABLE video_track":
            raise KeyboardInterrupt
        return real(self, statement, *rest, **options)

    monkeypatch.setattr(sa.Connection, "exec_driver_sql", stopped)
    with pytest.raises(KeyboardInterrupt):
        _migrate(filled, HERE)
    monkeypatch.undo()
    _migrate(filled, HERE)
    again = _stored(filled)
    assert [home for _, home in _commits(filled, "sha", "home_task_id")] == [1, 1, 1, None, None, 4]
    assert len(again["annotation"]) == 2
    with filled.connect() as conn:
        assert (
            conn.exec_driver_sql("SELECT count(*) FROM sqlite_master WHERE name = '_counting'").scalar() == 0
        )
        assert conn.exec_driver_sql("SELECT count(*) FROM sqlite_sequence").scalar_one() == len(COUNTING)


def test_going_back_leaves_what_the_beta_reads(filled) -> None:
    _migrate(filled, HERE)
    images = {"a.png": "plain", "tasks": "naming"}
    packed = zlib.compress(json.dumps({"images": images, "tasks": []}).encode())
    with filled.begin() as conn:
        conn.execute(
            sa.text("UPDATE dataset_commit SET manifest = :packed WHERE sha = '12'"), {"packed": packed}
        )
    _migrate(filled, DOWN, down=True)
    manifests = {sha: json.loads(zlib.decompress(bytes(m))) for sha, m in _commits(filled, "sha", "manifest")}
    assert manifests["12"] == images and manifests["10"] == {"home": "plain", "tasks": "naming"}
    _migrate(filled, HERE)
    assert [home for _, home in _commits(filled, "sha", "home_task_id")] == [1, 1, 1, None, None, 4]


def test_the_database_is_as_the_code_describes_it(filled) -> None:
    _migrate(filled, "head")
    config = _config()
    config.attributes["connection"] = filled
    command.check(config)
    from visiofirm.db.tables import metadata

    marked = {t.name for t in metadata.sorted_tables if t.dialect_options["sqlite"]["autoincrement"]}
    assert marked == set(COUNTING) == set(import_module(f"visiofirm.db.migrations.versions.{HERE}").COUNTING)
