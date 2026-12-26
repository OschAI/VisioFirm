"""SQLite held by another writer: reading goes on, and a write is told to try again."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from visiofirm.db import engine as db
from visiofirm.db.tables import access_token, user_session


@contextmanager
def _another_writer() -> Iterator[None]:
    other = sqlite3.connect(db.get_engine().url.database, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        other.execute("ROLLBACK")
        other.close()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import init_db

    init_db()
    if db.get_engine().dialect.name != "sqlite":
        pytest.skip("PostgreSQL locks rows, not the database")
    monkeypatch.setattr(db, "BUSY_TIMEOUT_MS", 200)
    db.dispose()
    with TestClient(visiofirm.create_app(), raise_server_exceptions=False) as client:
        yield client
    db.dispose()


def test_a_locked_database_still_answers_reads_and_asks_writes_to_wait(app: TestClient) -> None:
    from visiofirm.accounts.user import create_user, get_user_by_username

    if get_user_by_username("locked") is None:
        create_user("Lo", "Cked", "locked", "locked@test.local", "correct horse battery", "acme")
    user_id = get_user_by_username("locked").id
    app.post("/auth/login", data={"identifier": "locked", "password": "correct horse battery"})
    token = app.post("/api/v1/me/tokens", json={"name": "script"}).json()["token"]
    long_ago = datetime.now(UTC) - timedelta(minutes=5)

    def last_seen() -> datetime:
        with db.connection() as conn:
            return conn.execute(
                select(user_session.c.last_seen_at).where(user_session.c.user_id == user_id)
            ).scalar_one()

    # Both were last used more than a minute ago, so reading with them wants to note it.
    with db.transaction() as conn:
        conn.execute(update(user_session).values(last_seen_at=long_ago))
        conn.execute(update(access_token).values(last_used_at=long_ago))
    before = last_seen()
    with _another_writer():
        assert app.get("/api/v1/me").status_code == 200
        script = TestClient(app.app, headers={"Authorization": f"Bearer {token}"})
        assert script.get("/api/v1/me").status_code == 200
        refused = app.patch("/api/v1/me/preferences", json={"handle_size": 9})
    assert refused.status_code == 503, refused.text
    assert refused.headers["Retry-After"] == "1"
    assert refused.json()["error"] == "database_busy" and "incident" not in refused.json()
    assert last_seen() == before

    # Free again: the same write goes through, and the use is noted.
    assert app.patch("/api/v1/me/preferences", json={"handle_size": 9}).status_code == 200
    assert last_seen() > before
