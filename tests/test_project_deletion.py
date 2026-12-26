"""Deleting a project takes everything that names it, so the next one starts clean.

A new project can have the deleted one's name, and on SQLite could have its id;
neither may hand it the old settings, views, members or access.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from visiofirm.accounts import tokens
from visiofirm.db import settings as settings_store
from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.tables import (
    access_token,
    metadata,
    organisation,
    platform_setting,
    project,
    project_member,
    users,
)

NAME = "Deleted_And_Back"
# What names a project on purpose without a foreign key. Settings and tokens are
# cleaned by hand when it is deleted; the audit trail and the usage record stay.
KEYLESS = {"audit_event", "llm_usage"}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Del", "Eter", "deleter", "deleter@test.local", "pw", "acme")
    create_user("Del", "Egate", "delegate", "delegate@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("deleter").id)
    with TestClient(visiofirm.create_app(), headers={"Authorization": f"Bearer {key}"}) as client:
        client.base_url = client.base_url.join("/api/v1")
        yield client


def _create(client: TestClient) -> int:
    made = client.post("/projects", json={"name": NAME, "setup_type": "Bounding Box", "classes": ["car"]})
    assert made.status_code == 201, made.text
    with connection() as conn:
        return conn.execute(sa.select(project.c.id).where(project.c.folder == NAME)).scalar_one()


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield
    client.delete(f"/projects/{NAME}")


def _user_id(username: str) -> int:
    with connection() as conn:
        return conn.execute(sa.select(users.c.id).where(users.c.username == username)).scalar_one()


def _furnish(client: TestClient, project_id: int) -> str:
    """Give the project settings, a saved view, a member and a token limited to it; returns the token."""
    changed = client.patch(
        f"/projects/{NAME}/settings",
        json={"annotators": {"blind": False}, "workflow": {"overlap": 3}},
    )
    assert changed.status_code == 200, changed.text
    view = client.put(f"/projects/{NAME}/grid-view", json={"per_row": 4})
    assert view.status_code == 200, view.text
    with transaction() as conn:
        conn.execute(
            project_member.insert().values(project_id=project_id, user_id=_user_id("delegate"), role="editor")
        )
    raw, _ = tokens.create(_user_id("deleter"), "one project", scopes=["read"], projects=[NAME])
    assert client.get(f"/projects/{NAME}", headers={"Authorization": f"Bearer {raw}"}).status_code == 200
    return raw


def _left(project_id: int) -> dict[str, int]:
    """Rows still naming the project, by table."""
    found = {}
    with connection() as conn:
        for table in metadata.tables.values():
            if "project_id" in table.c and table.name not in KEYLESS:
                count = conn.scalar(
                    sa.select(sa.func.count()).select_from(table).where(table.c.project_id == project_id)
                )
                if count:
                    found[table.name] = count
        settings = conn.scalar(
            sa.select(sa.func.count())
            .select_from(platform_setting)
            .where(
                sa.or_(
                    sa.and_(platform_setting.c.scope == "project", platform_setting.c.scope_id == project_id),
                    platform_setting.c.key == settings_store.grid_view_key(project_id),
                )
            )
        )
    return found | ({"platform_setting": settings} if settings else {})


def test_a_new_project_of_the_same_name_inherits_nothing(client: TestClient) -> None:
    first = _create(client)
    fresh = client.get(f"/projects/{NAME}/settings").json()
    raw = _furnish(client, first)
    assert client.get(f"/projects/{NAME}/settings").json() != fresh

    assert client.delete(f"/projects/{NAME}").status_code < 300
    assert _left(first) == {}

    second = _create(client)
    assert second > first, "an id is never given twice"
    assert client.get(f"/projects/{NAME}/settings").json() == fresh
    assert client.get(f"/projects/{NAME}/grid-view").json().get("per_row") is None
    limited = {"Authorization": f"Bearer {raw}"}
    assert client.get(f"/projects/{NAME}", headers=limited).status_code in (403, 404)
    assert client.get("/projects", headers=limited).json() == []
    with connection() as conn:
        assert (
            conn.execute(sa.select(project_member).where(project_member.c.project_id == second)).all() == []
        )
    client.delete(f"/projects/{NAME}")


def test_a_reused_id_inherits_nothing(client: TestClient) -> None:
    """Whatever hands the id out again (a restored copy, a script), nothing waits for it."""
    first = _create(client)
    _furnish(client, first)
    client.delete(f"/projects/{NAME}")
    with transaction() as conn:
        org = conn.scalar(sa.select(organisation.c.id).limit(1))
        conn.execute(
            project.insert().values(
                id=first, folder="Reused", name="Reused", org_id=org, setup_type="Bounding Box"
            )
        )
    assert settings_store.get("project", first, "annotators") is None
    assert _left(first) == {}
    with transaction() as conn:
        conn.execute(project.delete().where(project.c.id == first))


def test_a_token_keeps_its_other_projects(client: TestClient) -> None:
    _create(client)
    _, token = tokens.create(_user_id("deleter"), "two projects", projects=[NAME, "Another"])
    client.delete(f"/projects/{NAME}")
    assert tokens.get(token.id).projects == ("Another",)


def test_every_table_that_names_a_project_goes_with_it() -> None:
    """A new table must point at the project with a foreign key, or be added to the clean-up."""
    for table in metadata.tables.values():
        for column in table.c:
            if column.name == "project_id" and table.name not in KEYLESS:
                assert column.foreign_keys, f"{table.name}.project_id has no foreign key"
                assert {key.ondelete for key in column.foreign_keys} <= {"CASCADE", "SET NULL"} or (
                    table.name == "agent_session"
                ), table.name


def test_the_migration_clears_what_earlier_deletes_left(client: TestClient) -> None:
    import importlib.util

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from visiofirm.db.migrations.versions import __path__ as versions

    spec = importlib.util.spec_from_file_location("m0024", f"{list(versions)[0]}/0024_deleted_projects.py")
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    kept = _create(client)
    gone = kept + 1000
    owner = _user_id("deleter")
    before = datetime.now(UTC) - timedelta(days=30)
    settings_store.put("project", kept, "annotators", {"blind": False})
    settings_store.put("project", kept, "workflow", {"overlap": 3})
    settings_store.put("project", gone, "annotators", {"blind": False})
    settings_store.put("user", owner, settings_store.grid_view_key(kept), {"per_row": 2})
    settings_store.put("user", owner, settings_store.grid_view_key(gone), {"per_row": 3})
    _, current = tokens.create(owner, "current", projects=[NAME, "Gone"])
    _, inherited = tokens.create(owner, "inherited", projects=[NAME])
    _, everywhere = tokens.create(owner, "everywhere")
    with transaction() as conn:
        # Older than the project they point at: left by one that had its id, or its name.
        conn.execute(
            platform_setting.update()
            .where(platform_setting.c.scope_id == kept, platform_setting.c.key == "workflow")
            .values(updated_at=before)
        )
        conn.execute(access_token.update().where(access_token.c.id == inherited.id).values(created_at=before))

    with get_engine().begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()

    assert settings_store.get("project", kept, "annotators") == {"blind": False}
    assert settings_store.get("project", kept, "workflow") is None
    assert settings_store.get("project", gone, "annotators") is None
    assert settings_store.get("user", owner, settings_store.grid_view_key(kept)) == {"per_row": 2}
    assert settings_store.get("user", owner, settings_store.grid_view_key(gone)) is None
    assert tokens.get(current.id).projects == (NAME,)
    assert tokens.get(inherited.id).projects == ()
    assert tokens.get(everywhere.id).projects is None


def test_a_deletion_with_a_body_was_not_meant_for_the_project(client: TestClient) -> None:
    """``/projects/./images`` with the images to delete, as 1.6.1's SDK sends it for a project ``.``."""
    _create(client)
    refused = client.request("DELETE", f"/projects/{NAME}", json={"images": ["a.png"]})
    assert refused.status_code == 422 and "no body" in refused.json()["detail"]
    chunked = client.request("DELETE", f"/projects/{NAME}", content=iter([b'{"images": ["a.png"]}']))
    assert chunked.status_code == 422
    assert client.get(f"/projects/{NAME}").status_code == 200
    assert client.request("DELETE", f"/projects/{NAME}", content=b"").status_code == 204
