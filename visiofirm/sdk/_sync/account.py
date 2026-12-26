# Written by tools/sync_sdk.py from visiofirm/sdk/_async/account.py: edit that file, then run the script again.
"""The account a client is signed in as: ``vf.me()`` and its own keyboard shortcuts, ``vf.me.shortcuts``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas.account import Account, ApiKey, Preferences
from visiofirm.schemas.security import (
    PasskeyOut,
    RecoveryCodes,
    SessionOut,
    TokenCreated,
    TokenOut,
    TokenScope,
    TwoFactorEnrolment,
    TwoFactorStatus,
)
from visiofirm.schemas.shortcuts import Shortcuts
from visiofirm.sdk._shared import listed
from visiofirm.sdk._sync.transport import Transport
from visiofirm.sdk.models import many, one

if TYPE_CHECKING:
    from visiofirm.sdk._sync.client import Client

#: An action's keys: one, several, or None for its default.
Keys = str | Sequence[str] | None


def _body(changes: Mapping[str, Keys]) -> dict[str, JsonValue]:
    shortcuts: dict[str, JsonValue] = {
        action: [keys] if isinstance(keys, str) else None if keys is None else list(keys)
        for action, keys in changes.items()
    }
    return {"shortcuts": shortcuts}


class MyShortcuts:
    """Your keys for the editors' actions, by action id (``tool.rect``, ``image.next``...)."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def get(self) -> Shortcuts:
        """Every action with its keys and default, your own changes, and where a class takes one of them."""
        return one(Shortcuts, self._client._call("GET", "/me/shortcuts"))

    def set(self, changes: Mapping[str, Keys]) -> Shortcuts:
        """Change some actions and keep the rest: ``set({"tool.rect": "x", "image.next": ["right", "d"]})``.

        ``[]`` leaves an action without a key, ``None`` puts its default back.
        A key another action has, or one the browser keeps, is refused.
        """
        return one(Shortcuts, self._client._call("PATCH", "/me/shortcuts", json=_body(changes)))

    def reset(self, *actions: str) -> Shortcuts:
        """Put the actions named back on their default keys; every action when none is named."""
        if actions:
            return self.set(dict.fromkeys(actions))
        return one(Shortcuts, self._client._call("PUT", "/me/shortcuts", json=_body({})))


class Me:
    """The signed-in account: ``vf.me()`` reads it, ``vf.me.shortcuts`` is its keyboard."""

    def __init__(self, client: Client) -> None:
        self._client = client
        self.shortcuts = MyShortcuts(client)

    def __call__(self) -> Account:
        return one(Account, self._client._call("GET", "/me"))


class AccountCalls(Transport):
    """Your account: how it signs in, its tokens and its display preferences."""

    def tokens(self) -> list[TokenOut]:
        """Your access tokens: scopes, projects, expiry and last use (never the secret)."""
        return many(TokenOut, self._call("GET", "/me/tokens"))

    def create_token(
        self,
        name: str,
        *,
        scopes: Iterable[TokenScope] = ("read", "write", "review", "admin"),
        projects: Iterable[str] | None = None,
        expires_in_days: int | None = 90,
    ) -> TokenCreated:
        """Make an access token; its ``token`` is shown this once.

        Like everything that changes how an account signs in, this needs a
        client signed in with :meth:`sign_in`: a token cannot make another,
        so a leaked one never mints a broader one.
        """
        body: dict[str, JsonValue] = {
            "name": name,
            "scopes": list(scopes),
            "projects": listed(projects),
            "expires_in_days": expires_in_days,
        }
        return one(TokenCreated, self._call("POST", "/me/tokens", json=body))

    def revoke_token(self, token_id: int) -> TokenOut:
        return one(TokenOut, self._call("DELETE", "/me/tokens/{token_id}", {"token_id": token_id}))

    def sessions(self) -> list[SessionOut]:
        """Browsers signed in to your account."""
        return many(SessionOut, self._call("GET", "/me/sessions"))

    def sign_out(self, session_id: int) -> None:
        """End one browser session."""
        self._call("DELETE", "/me/sessions/{session_id}", {"session_id": session_id})

    def sign_out_others(self) -> int:
        """End every session but this one, and say how many; needs :meth:`sign_in`."""
        found = self._call("POST", "/me/sessions/revoke-others")
        revoked = found.get("revoked") if isinstance(found, dict) else None
        return revoked if isinstance(revoked, int) else 0

    def change_password(self, current: str, new: str) -> None:
        """Every other session is signed out; needs :meth:`sign_in`."""
        self._call("POST", "/me/password", json={"current_password": current, "new_password": new})

    def create_api_key(self) -> str:
        """A new account-wide API key, shown this once; the old one stops working at once.

        Prefer :meth:`create_token`, which can be narrowed and expires.
        """
        return one(ApiKey, self._call("POST", "/me/api-key")).api_key

    def two_factor(self) -> TwoFactorStatus:
        """Whether two-step sign-in is on, and how many recovery codes are left."""
        return one(TwoFactorStatus, self._call("GET", "/me/2fa"))

    def enrol_two_factor(self) -> TwoFactorEnrolment:
        """Start two-step sign-in: put ``secret`` (or ``uri``) in an authenticator app, then
        :meth:`confirm_two_factor`. Needs :meth:`sign_in`, as the next three do."""
        return one(TwoFactorEnrolment, self._call("POST", "/me/2fa/enrol"))

    def confirm_two_factor(self, code: str) -> list[str]:
        """Turn two-step sign-in on with the app's first code; returns the recovery codes, shown once."""
        return one(RecoveryCodes, self._call("POST", "/me/2fa/confirm", json={"code": code})).codes

    def new_recovery_codes(self, password: str) -> list[str]:
        """Replace the recovery codes; the earlier ones stop working."""
        found = self._call("POST", "/me/2fa/recovery-codes", json={"password": password})
        return one(RecoveryCodes, found).codes

    def disable_two_factor(self, password: str) -> TwoFactorStatus:
        found = self._call("POST", "/me/2fa/disable", json={"password": password})
        return one(TwoFactorStatus, found)

    def passkeys(self) -> list[PasskeyOut]:
        """Your passkeys. Adding one needs the browser or device that will hold it."""
        return many(PasskeyOut, self._call("GET", "/me/passkeys"))

    def rename_passkey(self, passkey_id: int, name: str) -> None:
        self._call("PATCH", "/me/passkeys/{passkey_id}", {"passkey_id": passkey_id}, json={"name": name})

    def delete_passkey(self, passkey_id: int) -> None:
        """Needs :meth:`sign_in`."""
        self._call("DELETE", "/me/passkeys/{passkey_id}", {"passkey_id": passkey_id})

    def preferences(self) -> Preferences:
        """Your display preferences: opacity, line thickness, labels, handles, zoom, autosave..."""
        return one(Preferences, self._call("GET", "/me/preferences"))

    def set_preferences(self, **changes: JsonValue) -> Preferences:
        """Change some preferences and keep the rest, e.g. ``set_preferences(prediction_opacity=0.5)``.

        They scale each project's annotation layout rather than replace it:
        ``annotation_thickness=2`` doubles the line width the project sets.
        """
        return one(Preferences, self._call("PATCH", "/me/preferences", json=changes))

    def reset_preferences(self) -> Preferences:
        return one(Preferences, self._call("DELETE", "/me/preferences"))
