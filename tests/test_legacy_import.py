"""Upgrading a 1.3 install.

Every existing VisioFirm install is a ``users.db`` plus one SQLite file per
project. 1.4 keeps everything in one database, so the first start after the
upgrade has to read those files and copy them across without losing an
annotation, an account or a review.

The fixture below writes the genuine 1.3 table shapes rather than a
convenient approximation, because the difference is what breaks: 1.3's
``users`` table has no ``created_at``, and its annotations are spelled
``bbox`` where everything since says ``rect``.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from visiofirm.config import Settings
from visiofirm.db.engine import dispose
from visiofirm.db.repository import ProjectRepository

LEGACY_USERS = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
  email TEXT UNIQUE NOT NULL, company TEXT, api_key TEXT UNIQUE);
INSERT INTO users (username, password_hash, first_name, last_name, email, company, api_key)
VALUES ('olduser', '$2b$12$notarealhash', 'Old', 'User', 'old@local', 'acme', 'legacy-key-1');
"""

LEGACY_PROJECT = """
CREATE TABLE Project_Configuration (project_name TEXT, description TEXT, setup_type TEXT,
  annotation_style_config TEXT, creation_date TEXT);
CREATE TABLE Classes (class_name TEXT);
CREATE TABLE Images (image_id INTEGER PRIMARY KEY AUTOINCREMENT, absolute_path TEXT,
  width INTEGER, height INTEGER);
CREATE TABLE Annotations (annotation_id INTEGER PRIMARY KEY AUTOINCREMENT, image_id INTEGER,
  user_id INTEGER, type TEXT, class_name TEXT, x REAL, y REAL, width REAL, height REAL,
  rotation REAL, segmentation TEXT);
CREATE TABLE Preannotations (preannotation_id INTEGER PRIMARY KEY AUTOINCREMENT, image_id INTEGER,
  type TEXT, class_name TEXT, x REAL, y REAL, width REAL, height REAL, rotation REAL,
  segmentation TEXT, confidence REAL);
CREATE TABLE ReviewedImages (image_id INTEGER, reviewed_at TEXT, user_id INTEGER);

INSERT INTO Project_Configuration VALUES ('OldProject', 'from 1.3', 'Bounding Box', NULL,
                                          '2024-05-01 10:00:00');
INSERT INTO Classes (class_name) VALUES ('car'), ('truck');
INSERT INTO Images (absolute_path, width, height) VALUES ('/data/a.png', 640, 480),
                                                         ('/data/b.png', 640, 480);
INSERT INTO Annotations (image_id, user_id, type, class_name, x, y, width, height, rotation, segmentation)
VALUES (1, 1, 'bbox', 'car', 10, 20, 100, 50, 0, NULL),
       (2, 1, 'bbox', 'truck', 5, 5, 60, 60, 0, NULL);
INSERT INTO Preannotations (image_id, type, class_name, x, y, width, height, rotation, segmentation, confidence)
VALUES (2, 'bbox', 'car', 300, 300, 40, 40, 0, NULL, 0.82);
INSERT INTO ReviewedImages VALUES (1, '2024-05-02 11:00:00', 1);
"""


@pytest.fixture
def upgraded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """A 1.3 install, upgraded by the code that runs on startup."""
    cache = tmp_path / "cache"
    (cache / "projects" / "OldProject").mkdir(parents=True)

    # closing(): a bare ``with sqlite3.connect`` leaves the file open, and Windows
    # then refuses to rename it when the import retires it.
    with closing(sqlite3.connect(cache / "users.db")) as conn:
        conn.executescript(LEGACY_USERS)
    with closing(sqlite3.connect(cache / "projects" / "OldProject" / "config.db")) as conn:
        conn.executescript(LEGACY_PROJECT)

    # Pinned to its own SQLite file rather than whatever the suite is
    # configured with: the import writes rows with explicit ids, so it needs an
    # empty database to land in. The PostgreSQL path differs only in resetting
    # identity sequences afterwards.
    settings = Settings(
        cache_dir=cache,
        VISIOFIRM_DATABASE_URL=f"sqlite+pysqlite:///{cache / 'visiofirm.db'}",
    )
    monkeypatch.setattr("visiofirm.config.get_settings", lambda: settings)
    dispose()
    try:
        settings.ensure_layout()
        from visiofirm.migrate import migrate_all

        migrate_all(settings)
        yield settings
    finally:
        # The engine is process-wide; put the next test back on its own database.
        dispose()


def test_accounts_keep_their_identity(upgraded: Settings) -> None:
    from visiofirm.db.users import get_account_store

    accounts = get_account_store().users()
    assert [(a.id, a.username, a.api_key) for a in accounts] == [(1, "olduser", "legacy-key-1")]


def test_the_project_lands_in_the_first_account_workspace(upgraded: Settings) -> None:
    from visiofirm.db.organisations import get_organisation_store

    store = get_organisation_store()
    record = store.project_record("OldProject")
    assert record is not None
    assert store.organisation(record.org_id).slug == "olduser"
    assert store.organisation(record.org_id).personal is True
    assert record.created_by == 1


def test_annotations_classes_and_reviews_survive(upgraded: Settings) -> None:
    repo = ProjectRepository.open(upgraded.projects_dir / "OldProject")
    info = repo.project.info()
    assert info.name == "OldProject"
    assert info.description == "from 1.3"
    # The original creation date is data, not metadata about the upgrade.
    assert info.created_at.startswith("2024-05-01")
    assert repo.classes.names() == ["car", "truck"]

    statuses = {status.path: status for status in repo.browser.statuses()}
    assert statuses["/data/a.png"].annotated and statuses["/data/a.png"].reviewed
    assert statuses["/data/a.png"].reviewer_id == 1
    assert statuses["/data/b.png"].predicted and not statuses["/data/b.png"].reviewed

    stats = repo.statistics.summary()
    assert stats.total_images == 2
    assert stats.annotated_images == 2
    assert stats.class_distribution == {"car": 1, "truck": 1}

    # 1.3 spelled a box 'bbox'; nothing since does.
    first = repo.images.find("/data/a.png")
    assert [str(a.kind) for a in repo.annotations.of_image(first.image_id)] == ["rect"]


def test_the_old_files_are_kept_but_retired(upgraded: Settings) -> None:
    folder = upgraded.projects_dir / "OldProject"
    assert (folder / "config.db.imported").is_file()
    assert not (folder / "config.db").exists()
    assert (upgraded.cache_dir / "users.db.imported").is_file()


def test_a_second_start_imports_nothing(upgraded: Settings) -> None:
    from visiofirm.db.legacy import import_legacy_install

    report = import_legacy_install(upgraded.projects_dir, upgraded.users_db)
    assert not report
