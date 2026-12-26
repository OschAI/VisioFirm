"""Members and invitations, managed by the assistant."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_members_are_managed_by_owners_alone(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    assert org in {o["slug"] for o in editor.call("list_orgs")["orgs"]}
    assert "invitations" not in viewer.call("list_orgs", org=org)
    assert "not found" in outsider.refused("list_orgs", org=org)
    changes = (
        ("set_member", {"member": "walkviewer", "role": "owner"}),
        ("remove_member", {"member": "walkviewer"}),
        ("invite_member", {"email": "new@walk.test"}),
        ("cancel_invitation", {"invitation_id": 1}),
    )
    for tool, arguments in changes:
        for person in (editor, viewer, outsider):
            for confirm in (False, True):
                person.refused(tool, org=org, **arguments, confirm=confirm)
    assert {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]} == {
        "walkowner": "owner",
        "walkeditor": "editor",
        "walkviewer": "viewer",
    }
    # The last owner cannot step down or be removed: nobody could manage the organisation again.
    # A personal workspace keeps its one member. The dry run says so already.
    personal = next(o["slug"] for o in owner.call("list_orgs")["orgs"] if o["personal"])
    for confirm in (False, True):
        for tool, arguments in (
            ("set_member", {"member": "walkowner", "role": "viewer"}),
            ("remove_member", {"member": "walkowner"}),
        ):
            assert "at least one owner" in owner.refused(tool, org=org, **arguments, confirm=confirm)
        for tool, arguments in (
            ("set_member", {"member": "walkviewer", "role": "viewer"}),
            ("remove_member", {"member": "walkowner"}),
            ("invite_member", {"email": "x@walk.test"}),
        ):
            assert "exactly one member" in owner.refused(tool, org=personal, **arguments, confirm=confirm)
    # Someone else's workspace is not told apart from one that does not exist.
    for slug in (personal, "no-such-org"):
        assert people["outsider"].client.delete(f"/orgs/{slug}/members/walkowner").status_code == 404


def test_an_invitation_names_one_address_and_can_be_cancelled(people, org) -> None:
    owner = people["owner"]
    assert "email" in owner.refused("invite_member", org=org, role="viewer", confirm=True)
    preview = owner.call("invite_member", org=org, email="guest@walk.test", role="viewer")
    assert preview["dry_run"] and "invitation" in preview["would"]
    assert owner.call("list_orgs", org=org)["invitations"] == []
    made = owner.call("invite_member", org=org, email="guest@walk.test", role="viewer", confirm=True)
    assert made["invitation"]["email"] == "guest@walk.test"
    # The link is a person's to pass on: no answer carries it, or the token in it.
    assert set(made) == {"invitation", "note"} and "Settings > Workspaces" in made["note"]
    assert "/auth/" not in json.dumps(made) and "token" not in json.dumps(made)
    by_hand = owner.client.post(f"/orgs/{org}/invitations", json={"email": "person@walk.test"}).json()
    assert "/auth/invite/" in by_hand["link"]
    owner.client.delete(f"/orgs/{org}/invitations/{by_hand['invitation']['id']}")
    pending = owner.call("list_orgs", org=org)["invitations"]
    assert [i["email"] for i in pending] == ["guest@walk.test"] and "link" not in json.dumps(pending)
    wanted = {"org": org, "invitation_id": pending[0]["id"]}
    assert owner.call("cancel_invitation", **wanted)["would_cancel"]["email"] == "guest@walk.test"
    owner.call("cancel_invitation", **wanted, confirm=True)
    assert owner.call("list_orgs", org=org)["invitations"] == []
    # Someone who has an account is a member at once, and leaves again.
    known = owner.call("invite_member", org=org, email="walkoutsider@walk.test", confirm=True)
    assert known["member"]["username"] == "walkoutsider" and "note" not in known
    assert owner.call("remove_member", org=org, member="walkoutsider")["would_remove"]["role"] == "editor"
    owner.call("remove_member", org=org, member="walkoutsider", confirm=True)
    assert "walkoutsider" not in {m["username"] for m in owner.call("list_orgs", org=org)["members"]}


def test_an_invitation_never_changes_a_members_role(people, org) -> None:
    """Inviting an owner as an editor demoted them without a word."""
    owner = people["owner"]
    roles = {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]}
    for name in ("walkowner", "walkviewer"):
        invited = {"email": f"{name}@walk.test", "role": "editor"}
        for confirm in (False, True):
            assert "set_member" in owner.refused("invite_member", org=org, **invited, confirm=confirm)
        answer = owner.client.post(f"/orgs/{org}/invitations", json=invited)
        assert answer.status_code == 409 and "PUT /orgs/{slug}/members" in answer.json()["detail"]
    assert {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]} == roles


def test_two_owners_cannot_remove_each_other_at_once(people) -> None:
    """Each saw the other as the owner who stays, and the organisation was left without one."""
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.db.organisations import Role, get_organisation_store
    from visiofirm.errors import Conflict

    store = get_organisation_store()
    first, second = (get_user_by_username(f"walk{name}").id for name in ("owner", "editor"))

    def leave(org_id: int, user_id: int, together: threading.Barrier) -> str:
        together.wait()
        try:
            if user_id == first:
                store.remove_member(org_id, user_id)
            else:
                store.add_member(org_id, user_id, Role.VIEWER)
        except Conflict:
            return "refused"
        return "done"

    with ThreadPoolExecutor(2) as pool:
        for attempt in range(12):
            made = store.create_organisation(f"Race {attempt}", owner_id=first)
            store.add_member(made.org_id, second, Role.OWNER)
            together = threading.Barrier(2)
            leaving = [pool.submit(leave, made.org_id, who, together) for who in (first, second)]
            assert sorted(f.result(30) for f in leaving) == ["done", "refused"]
            assert [m.role for m in store.members(made.org_id)].count(Role.OWNER) == 1
