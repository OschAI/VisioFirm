"""Authorization: who can see and change which project.

Before organisations existed, any signed-in account could read, modify and
delete any project on the deployment -- the API authenticated but never
authorised. These tests pin the fix: two accounts, two personal workspaces,
and no path between them except an explicit invitation.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from visiofirm.db.repository import ProjectRepository

pytestmark = pytest.mark.slow


def _client(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("alice", "bob", "carol"):
        create_user(name.title(), "Tester", name, f"{name}@tenancy.local", "pw", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)

    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        yield client, keys


@pytest.fixture(scope="module")
def alice_project(api):
    client, keys = api
    response = client.post(
        "projects",
        json={"name": "AliceSecret", "setup_type": "Bounding Box", "classes": ["cat"]},
        headers=_client(keys["alice"]),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_creator_sees_their_own_project(api, alice_project):
    client, keys = api
    assert alice_project["org"] == "alice"
    assert alice_project["role"] == "owner"

    listed = client.get("projects", headers=_client(keys["alice"])).json()
    assert [p["name"] for p in listed] == ["AliceSecret"]


def test_outsider_cannot_read_modify_or_delete(api, alice_project):
    client, keys = api
    bob = _client(keys["bob"])

    assert client.get("projects/AliceSecret", headers=bob).status_code == 404
    assert client.get("projects/AliceSecret/classes", headers=bob).status_code == 404
    assert (
        client.post("projects/AliceSecret/classes", json={"classes": ["dog"]}, headers=bob).status_code == 404
    )
    assert client.delete("projects/AliceSecret", headers=bob).status_code == 404
    # A 404 rather than a 403: the project's existence is not disclosed.
    assert client.get("projects", headers=bob).json() == []


def test_a_name_is_claimed_even_if_the_folder_is_gone(api, alice_project):
    """A half-deleted project must not let a stranger reuse its name."""
    import shutil

    from visiofirm.config import get_settings

    client, keys = api
    shutil.rmtree(get_settings().projects_dir / "AliceSecret", ignore_errors=True)
    response = client.post(
        "projects",
        json={"name": "AliceSecret", "setup_type": "Bounding Box", "classes": ["dog"]},
        headers=_client(keys["bob"]),
    )
    assert response.status_code == 409


def test_anonymous_is_rejected_before_authorization(api, alice_project):
    client, _ = api
    assert client.get("projects/AliceSecret").status_code == 401


def test_invited_editor_can_annotate_but_not_delete(api, alice_project):
    client, keys = api
    alice, bob = _client(keys["alice"]), _client(keys["bob"])

    created = client.post("orgs", json={"name": "Lab Team"}, headers=alice)
    assert created.status_code == 201, created.text
    slug = created.json()["slug"]

    shared = client.post(
        "projects",
        json={"name": "LabWork", "setup_type": "Bounding Box", "classes": ["cat"], "org": slug},
        headers=alice,
    )
    assert shared.status_code == 201, shared.text

    assert client.get("projects/LabWork", headers=bob).status_code == 404
    assert (
        client.put(
            f"orgs/{slug}/members", json={"username": "bob", "role": "editor"}, headers=alice
        ).status_code
        == 200
    )

    assert client.get("projects/LabWork", headers=bob).status_code == 200
    assert client.post("projects/LabWork/classes", json={"classes": ["dog"]}, headers=bob).status_code == 200
    # Editors change data; only owners destroy the project.
    assert client.delete("projects/LabWork", headers=bob).status_code == 403


def test_viewer_may_read_and_export_but_not_write(api):
    client, keys = api
    alice, carol = _client(keys["alice"]), _client(keys["carol"])
    slug = client.get("orgs", headers=alice).json()[-1]["slug"]

    assert (
        client.put(
            f"orgs/{slug}/members", json={"username": "carol", "role": "viewer"}, headers=alice
        ).status_code
        == 200
    )

    assert client.get("projects/LabWork/classes", headers=carol).status_code == 200
    assert (
        client.post("projects/LabWork/classes", json={"classes": ["bird"]}, headers=carol).status_code == 403
    )
    # Exports are POSTs but only read, so a viewer reaches the exporter itself:
    # the 400 below comes from the empty project, not from the permission check.
    export = client.post("projects/LabWork/exports", json={"format": "YOLO"}, headers=carol)
    assert export.status_code == 400 and "annotated" in export.text


def test_only_owners_change_membership(api):
    client, keys = api
    alice, carol = _client(keys["alice"]), _client(keys["carol"])
    slug = client.get("orgs", headers=alice).json()[-1]["slug"]

    assert (
        client.put(
            f"orgs/{slug}/members", json={"username": "bob", "role": "owner"}, headers=carol
        ).status_code
        == 403
    )
    assert client.get(f"orgs/{slug}/members", headers=carol).status_code == 200


def test_personal_workspace_exists_for_every_account(api):
    client, keys = api
    orgs = client.get("orgs", headers=_client(keys["carol"])).json()
    assert [o for o in orgs if o["personal"]] == [
        {
            "slug": "carol",
            "name": "carol's workspace",
            "personal": True,
            "role": "owner",
            "members": 1,
            "logo_url": None,
        }
    ]


def test_last_owner_cannot_be_removed(api):
    from visiofirm.db.accounts import get_account_store
    from visiofirm.errors import Conflict
    from visiofirm.models.user import get_user_by_username

    store = get_account_store()
    org = store.organisation_by_slug("lab-team")
    with pytest.raises(Conflict):
        store.remove_member(org.org_id, get_user_by_username("alice").id)


@pytest.mark.parametrize("change", ["remove", "demote"])
def test_two_owners_who_act_on_each_other_leave_one(api, change):
    """On PostgreSQL the two really run at once; SQLite makes one wait for the other."""
    from threading import Barrier

    from visiofirm.db.accounts import Role, get_account_store
    from visiofirm.errors import Conflict
    from visiofirm.models.user import get_user_by_username

    store = get_account_store()
    pair = [get_user_by_username(name).id for name in ("alice", "bob")]
    org_id = store.create_organisation(f"Race {change}", owner_id=pair[0]).org_id

    def act(other: int, ready: Barrier) -> str:
        ready.wait()
        try:
            if change == "remove":
                store.remove_member(org_id, other)
            else:
                store.add_member(org_id, other, Role.VIEWER)
        except Conflict:
            return "refused"
        return "done"

    with ThreadPoolExecutor(2) as pool:
        for _ in range(25):
            for user_id in pair:
                store.add_member(org_id, user_id, Role.OWNER)
            ready = Barrier(2)
            ended = list(pool.map(lambda other, ready=ready: act(other, ready), reversed(pair)))
            assert sorted(ended) == ["done", "refused"]
            assert [store.role_in(org_id, user_id) for user_id in pair].count(Role.OWNER) == 1


def test_pre_tenancy_install_is_imported(api, tmp_path):
    """A pre-1.4 project file is copied in and owned by the first account."""
    from visiofirm.config import get_settings
    from visiofirm.db.accounts import get_account_store
    from visiofirm.db.connection import transaction as sqlite_transaction
    from visiofirm.db.legacy import import_legacy_install
    from visiofirm.db.schema_legacy_sqlite import migrate_project_db
    from visiofirm.models.user import get_user_by_id

    folder = get_settings().projects_dir / "LegacyProject"
    folder.mkdir(parents=True, exist_ok=True)
    migrate_project_db(folder / "config.db")
    with sqlite_transaction(folder / "config.db") as conn:
        conn.execute(
            "INSERT INTO project (id, name, description, setup_type) VALUES (1, ?, '', ?)",
            ("LegacyProject", "Bounding Box"),
        )
        conn.execute("INSERT INTO project_class (name, position) VALUES ('cat', 0)")
        conn.execute("INSERT INTO image (path, width, height) VALUES ('/tmp/a.png', 10, 10)")
        conn.execute(
            "INSERT INTO annotation (image_id, kind, label, x, y, width, height) "
            "VALUES (1, 'rect', 'cat', 1, 1, 4, 4)"
        )

    store = get_account_store()
    assert store.project_record("LegacyProject") is None

    report = import_legacy_install(get_settings().projects_dir, get_settings().users_db)
    assert "LegacyProject" in report.projects

    record = store.project_record("LegacyProject")
    assert record is not None
    # The oldest account on the install inherits it, in their own workspace.
    first = get_user_by_id(1)
    assert store.organisation(record.org_id) == store.personal_organisation(1, first.username)

    repo = ProjectRepository.open(folder)
    assert repo.classes() == ["cat"]
    assert len(repo.images()) == 1
    assert [a.label for a in repo.annotations(repo.images()[0].image_id)] == ["cat"]

    # The original file is moved aside, so a second run is a no-op.
    assert (folder / "config.db.imported").is_file()
    assert not import_legacy_install(get_settings().projects_dir, get_settings().users_db).projects
