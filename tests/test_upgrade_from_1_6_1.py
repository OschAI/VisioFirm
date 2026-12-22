"""A real 1.6.1 install, upgraded: the same questions get the same answers.

``tests/v161/install.zip`` was made by running 1.6.1 (see
``tests/v161/generate.py``): a project of every preset with annotations,
predictions, drafts, flags, video frames, commits and tags, plus people, a
workspace, a token, preferences, a merge request and an agent's chat.
Its ``expected.json`` is what 1.6.1 answered about it over REST, exports included.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml
from alembic import command
from alembic.script import ScriptDirectory
from v161.observe import JSON, _digest

from visiofirm.db.engine import create, get_engine
from visiofirm.db.schema import _config
from visiofirm.services import scenes

HERE = Path(__file__).resolve().parent / "v161"
with zipfile.ZipFile(HERE / "install.zip") as _install:
    EXPECTED: dict[str, JSON] = json.loads(_install.read("expected.json"))
HEAD_OF_1_6_1 = "0009_semantic_masks"


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The install's cache folder: projects' files, and the SQLite database 1.6.1 left."""
    root = tmp_path_factory.mktemp("v161").resolve()
    with zipfile.ZipFile(HERE / "install.zip") as archive:
        archive.extractall(root)
    script = root / "database.sql"
    with sqlite3.connect(root / "visiofirm.db") as database:
        rows = script.read_text(encoding="utf-8")
        # Paths as this system writes them: 1.6.1 stored the ones of the machine it ran on.
        database.executescript(re.sub(r"@CACHE@([^']*)", lambda m: str(root / m[1].lstrip("/")), rows))
    database.close()
    script.unlink()
    return root


@pytest.fixture(scope="module")
def database_url(cache: Path) -> Iterator[str]:
    """That database, or on PostgreSQL the same rows in one 1.6.1's own migrations made."""
    main = get_engine()
    old = create(f"sqlite:///{cache / 'visiofirm.db'}")
    if main.dialect.name != "postgresql":
        yield old.url.render_as_string()
        old.dispose()
        return
    name = f"vf_upgrade_{os.getpid()}"
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    url = main.url.set(database=name).render_as_string(hide_password=False)
    new = create(url)
    _copy(old, new)
    old.dispose()
    new.dispose()
    yield url
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def _copy(old: sa.Engine, new: sa.Engine) -> None:
    config = _config()
    config.attributes["connection"] = new
    command.upgrade(config, HEAD_OF_1_6_1)  # these migrations are 1.6.1's, unchanged
    source, target = sa.MetaData(), sa.MetaData()
    source.reflect(old)
    target.reflect(new)
    with old.connect() as read, new.begin() as write:
        write.execute(sa.delete(target.tables["alembic_version"]))
        for table in target.sorted_tables:
            rows = [dict(row) for row in read.execute(sa.select(source.tables[table.name])).mappings()]
            if rows:
                write.execute(sa.insert(table), rows)
            if "id" in table.c and isinstance(table.c.id.type, sa.Integer):
                write.exec_driver_sql(
                    f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                    f"(SELECT coalesce(max(id), 0) + 1 FROM {table.name}), false)"
                )


@pytest.fixture(scope="module")
def answers(cache: Path, database_url: str) -> dict[str, JSON]:
    environment = {
        **os.environ,
        "VISIOFIRM_CACHE_DIR": str(cache),
        "VISIOFIRM_DATABASE_URL": database_url,
        "PYTHONPATH": os.pathsep.join([str(HERE.parents[1]), str(HERE)]),
    }
    key = EXPECTED["generated"]["keys"]["ada"]  # type: ignore[index,call-overload]
    ran = subprocess.run(
        [sys.executable, str(HERE / "ask_again.py"), str(key)],
        env=environment,
        cwd=cache,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr[-4000:]
    return json.loads(ran.stdout)


def _differences(old: JSON, new: JSON, at: str = "") -> Iterator[str]:
    """Where ``new`` no longer says what ``old`` did. Keys and flags added since are no difference."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key, value in old.items():
            here = f"{at}/{key}"
            if key not in new:
                yield f"{here}: gone, was {value!r}"
            else:
                yield from _differences(value, new[key], here)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            yield f"{at}: {len(old)} items, now {len(new)}"
        for index, (before, after) in enumerate(zip(old, new, strict=False)):
            yield from _differences(before, after, f"{at}/{index}")
    elif isinstance(old, str) and isinstance(new, str) and TIME.fullmatch(old) and TIME.fullmatch(new):
        if _moment(old) != _moment(new):
            yield f"{at}: {old}, now {new}"
    elif old != new:
        yield f"{at}: {old!r}, now {new!r}"


TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?")


def _moment(text: str) -> datetime:
    found = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=UTC)


# What this version answers differently on purpose, and why.
INTENDED = {
    # Objects of a video carry their track's number in exports; 1.6.1 wrote none, or -1.
    r"/projects/Vide\w+/exports/\w+@main/annotations/(coco_video\.json|clip\.mp4\.txt)": 4,
    # 1.6.1 said the project had no annotated videos, which was not the reason.
    r"/projects/Vide\w+/exports/\w+@v1/refused": 6,
    # ... nor why it could not export a version of label maps, whose pixels its commits left out.
    r"/projects/SemaSegm/exports/\w+@v1/refused": 2,
    # Versions keep label maps' pixels and videos' tracks now, so those commits differ from the
    # project: UNCOMMITTED says by how much.
    r"/projects/SemaSegm/uncommitted/.*": 9,
    r"/projects/Vide\w+/uncommitted/.*": 12,
    r"/projects/(SemaSegm|Vide\w+)/versions/uncommitted_images": 3,
    # The install's token was made just before the project it names. One older than its project may
    # have been for a deleted one of that name, so the upgrade takes the project off it.
    r"/tokens/0/projects": 1,
    # COCO's area is what a polygon encloses; 1.6.1 wrote that of the rectangle around it.
    r"/projects/Segm/exports/COCO@\w+/annotations/instances_train\.json": 2,
}
# Images that differ from the last version, after 1.6.1's own count of them: every annotated one,
# as 1.6.1 committed none of its pixels or tracks.
UNCOMMITTED = {"SemaSegm": (2, 4), "VideDete": (1, 3), "VideSegm": (1, 3)}


def test_every_question_gets_the_answer_1_6_1_gave(answers: dict[str, JSON]) -> None:
    asked = {key: value for key, value in EXPECTED.items() if key != "generated"}
    found = list(_differences(asked, answers))
    for pattern, count in INTENDED.items():
        matching = [line for line in found if re.fullmatch(pattern, line.split(": ", 1)[0])]
        assert len(matching) == count, (pattern, matching)
        found = [line for line in found if line not in matching]
    if scenes.missing_modules():
        # Reading a scene takes the scenes extra: without it, each of its exports says so.
        exports = answers["projects"]["3DScen"]["exports"]  # type: ignore[index,call-overload]
        assert all("scenes" in str(export["refused"]) for export in exports.values())
        found = [line for line in found if not line.startswith("/projects/3DScen/exports/")]
    assert found == []


def test_the_images_a_1_6_1_version_could_not_hold_are_uncommitted(answers: dict[str, JSON]) -> None:
    before, now = EXPECTED["projects"], answers["projects"]
    for name, counts in UNCOMMITTED.items():
        for asked, count in zip((before, now), counts, strict=True):
            project = asked[name]  # type: ignore[index,call-overload]
            assert project["versions"]["uncommitted_images"] == count
            assert project["uncommitted"]["summary"]["images_changed"] == count
            assert len(project["uncommitted"]["images"]) == count


def test_the_upgraded_database_is_whole(answers: dict[str, JSON], database_url: str) -> None:
    """At this version's head, with no row pointing at nothing."""
    upgraded = create(database_url)
    with upgraded.connect() as conn:
        revision = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        assert revision == ScriptDirectory.from_config(_config()).get_current_head()
        if upgraded.dialect.name == "sqlite":
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    upgraded.dispose()


def test_the_day_an_export_was_made_is_no_difference() -> None:
    def digest(label: str, year: int, day: str) -> str:
        manifest = {"names": [label], "VisioFirm": {"year": year, "date_created": day}}
        return _digest("data.yaml", yaml.dump(manifest, default_flow_style=False).encode())

    recorded = digest("cat", 2026, "2026-12-17")
    assert digest("cat", 2027, "2027-03-01") == recorded
    assert digest("dog", 2026, "2026-12-17") != recorded
