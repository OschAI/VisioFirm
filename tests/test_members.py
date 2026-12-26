"""Members of a workspace: one rule, and one word to the audit trail, for the API, the tool and the commands."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from visiofirm import events
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.cli import main
from visiofirm.db.organisations import Organisation, Role, get_organisation_store
from visiofirm.db.tables import membership
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.services import organisations

PEOPLE = ("mia", "noah")


@pytest.fixture(scope="module")
def people() -> dict[str, int]:
    init_db()
    for name in PEOPLE:
        create_user(name, "Member", name, f"{name}@members.test", "pw", "")
    return {name: get_user_by_username(name).id for name in PEOPLE}


@pytest.fixture
def shared(people, request) -> Organisation:
    return get_organisation_store().create_organisation(request.node.name, owner_id=people["mia"])


@pytest.fixture
def told() -> Iterator[list[tuple[str, str | None, object]]]:
    heard: list[tuple[str, str | None, object]] = []

    def hear(event: events.Event) -> None:
        heard.append((event.action, event.target, event.details.get("role")))

    events.subscribe("member.*", hear)
    yield heard
    events.unsubscribe(hear)


def _roles(org: Organisation) -> dict[str, str]:
    return {m.username: str(m.role) for m in get_organisation_store().members(org.org_id)}


def test_the_store_adds_nobody_to_a_personal_workspace(people) -> None:
    store = get_organisation_store()
    org = store.personal_organisation(people["mia"], "mia")
    with pytest.raises(ValidationFailed, match="exactly one member"):
        store.add_member(org.org_id, people["noah"], Role.EDITOR)
    for change in (
        lambda: store.remove_member(org.org_id, people["mia"]),
        lambda: store.add_member(org.org_id, people["mia"], Role.VIEWER),
    ):
        with pytest.raises(ValidationFailed, match="exactly one member"):
            change()
    assert _roles(org) == {"mia": "owner"}


def test_one_who_got_into_a_personal_workspace_can_be_removed(people) -> None:
    """The command line of 1.6 let them in, and nothing took them out."""
    from visiofirm.db.engine import transaction

    org = get_organisation_store().personal_organisation(people["mia"], "mia")
    with transaction() as conn:
        conn.execute(membership.insert().values(org_id=org.org_id, user_id=people["noah"], role="editor"))
    organisations.remove_member(org, get_user_by_username("noah"))
    assert _roles(org) == {"mia": "owner"}


def test_the_commands_add_change_and_remove(people, shared, told, capsys) -> None:
    def run(*args: str) -> tuple[int, str]:
        code = main(["workspaces", *args])
        said = capsys.readouterr()
        return code, said.out + said.err

    assert run("invite", shared.slug, "noah")[0] == 0
    assert run("invite", shared.slug, "noah", "--role", "viewer")[0] == 0
    code, said = run("invite", shared.slug, "noah@members.test", "--role", "viewer")
    assert code == 0 and "already viewer" in said
    assert _roles(shared) == {"mia": "owner", "noah": "viewer"}
    code, said = run("remove", shared.slug, "mia")
    assert code == 1 and "at least one owner" in said
    assert run("remove", shared.slug, "noah")[0] == 0
    code, said = run("remove", shared.slug, "noah")
    assert code == 1 and "Not a member" in said
    assert told == [
        ("member.added", "noah", "editor"),
        ("member.role_changed", "noah", "viewer"),
        ("member.removed", "noah", None),
    ]
    personal = get_organisation_store().personal_organisation(people["mia"], "mia")
    code, said = run("invite", personal.slug, "noah")
    assert code == 1 and "exactly one member" in said
    assert _roles(personal) == {"mia": "owner"} and len(told) == 3


def test_what_changes_nothing_is_not_told(people, shared, told) -> None:
    noah = get_user_by_username("noah")
    assert organisations.set_role(shared, noah, Role.EDITOR) is None
    assert organisations.set_role(shared, noah, Role.EDITOR) is Role.EDITOR
    with pytest.raises(Conflict):
        organisations.set_role(shared, get_user_by_username("mia"), Role.EDITOR)
    assert told == [("member.added", "noah", "editor")]
