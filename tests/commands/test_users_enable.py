"""An account that an administrator disabled, and nobody in the console to enable it."""

from __future__ import annotations

from tests.commands.conftest import Run
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.db import audit
from visiofirm.db.users import get_account_store


def test_an_account_is_enabled_again(alone: Run) -> None:
    init_db()
    create_user("Shut", "Out", "shutout", "shutout@test.local", "pw-long-enough", "acme")
    account = get_user_by_username("shutout")
    assert account is not None
    get_account_store().set_disabled(account.id, True)
    assert "Enabled 'shutout'" in alone("users", "enable", "shutout@test.local").out
    found = get_account_store().by_id(account.id)
    assert found is not None and not found.disabled
    assert [(e.action, e.channel) for e in audit.entries(search="shutout")] == [("user.enable", "cli")]
    again = alone("users", "enable", "shutout")
    assert again.code == 0 and "not disabled" in again.out
    assert alone("users", "enable", "nobody").code == 1
