"""Whatever administrators do to each other, at once or not, one who can sign in is left."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest
from conftest import ensure_organisation
from in_between import race, refusals

from visiofirm.accounts import administrators
from visiofirm.db.users import get_account_store
from visiofirm.errors import Conflict
from visiofirm.schemas.administration import UserAction
from visiofirm.services import administration

TRIES = 60
Pair = tuple[int, int]


@pytest.fixture
def pair() -> Iterator[Pair]:
    """Two administrators, and nobody else."""
    ensure_organisation()
    before = administrators.admins()
    ann, ben = (
        get_account_store().create_user(
            first_name="A", last_name="B", username=name, email=f"{name}@t.test", password_hash="x"
        )
        for name in (f"last{uuid.uuid4().hex[:8]}" for _ in range(2))
    )
    assert ann is not None and ben is not None
    administrators.set_admins([ann, ben])
    yield ann, ben
    administrators.set_admins(before)


def _can_sign_in() -> list[int]:
    accounts = get_account_store().by_ids(administrators.admins())
    return [account.id for account in accounts if not account.disabled]


def _acts(action: str, on: int, by: int) -> Callable[[], object]:
    return lambda: administration.act_on_user(on, UserAction(action=action), by=by)


@pytest.mark.parametrize(
    ("one", "other"), [("disable", "disable"), ("disable", "remove_admin"), ("remove_admin", "remove_admin")]
)
def test_of_two_who_act_on_each_other_at_once_one_is_left(pair: Pair, one: str, other: str) -> None:
    ann, ben = pair
    for _ in range(TRIES):
        done = race(_acts(one, ben, ann), _acts(other, ann, ben))
        assert len(_can_sign_in()) == 1
        assert [type(refused) for refused in refusals(done)] == [Conflict]
        for user_id in pair:
            get_account_store().set_disabled(user_id, False)
        administrators.set_admins([ann, ben])


def test_one_chosen_while_they_are_disabled(pair: Pair) -> None:
    """The list is replaced by one name, and that account is disabled at the same moment."""
    ann, ben = pair
    for _ in range(TRIES):
        race(lambda: administrators.set_admins([ben]), _acts("disable", ben, ann))
        assert len(_can_sign_in()) >= 1
        get_account_store().set_disabled(ben, False)
        administrators.set_admins([ann, ben])


def test_a_list_without_one_who_can_sign_in_is_refused(pair: Pair) -> None:
    ann, ben = pair
    get_account_store().set_disabled(ben, True)
    for chosen in ([ben], [987654321], []):
        with pytest.raises(Conflict, match="administrator who can sign in"):
            administrators.set_admins(chosen)
        assert administrators.admins() == [ann, ben]
    get_account_store().set_disabled(ben, False)
