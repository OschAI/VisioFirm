"""How the signed-in account signs in: password, sessions, two-step codes, passkeys, tokens.

Anything that creates or weakens a way in (a token, adding or removing a
passkey, turning the second step off) needs a browser session, not a token:
a leaked token must not be able to mint more tokens, lock the owner out of a
passkey or switch two-step sign-in off. Turning the
second step off and changing the password also ask for the password again.
Listing and revoking work with any credential, so ``visiofirm logout`` can
revoke its own token.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from visiofirm.accounts import attempts, browsers, passkeys, sessions, tokens, twofactor
from visiofirm.accounts.access import project_root
from visiofirm.accounts.passwords import verify_password
from visiofirm.accounts.user import User, UserUpdate, update_user
from visiofirm.api.deps import BrowserSession, CurrentUser, WritingUser
from visiofirm.api.errors import refusals
from visiofirm.api.json_objects import JSON_OBJECT
from visiofirm.core.actor import current as current_actor
from visiofirm.core.actor import require_scope
from visiofirm.errors import TooManyAttempts, WrongCredential
from visiofirm.schemas.security import (
    PasskeyCreate,
    PasskeyOut,
    PasskeyRename,
    PasswordChange,
    PasswordConfirm,
    RecoveryCodes,
    SessionOut,
    TokenCreated,
    TokenIn,
    TokenOut,
    TwoFactorCode,
    TwoFactorEnrolment,
    TwoFactorStatus,
)

router = APIRouter(prefix="/me", tags=["me"])


def _confirm_password(request: Request, user: User, password: str) -> None:
    from visiofirm.accounts.user import get_user_by_id

    account = get_user_by_id(user.id)
    attempt = attempts.begin(request, "password", user.username, user_id=user.id, account=user.username)
    if account is None or not verify_password(password, account.password_hash):
        attempt.wrong()
        raise WrongCredential("That password is not right")
    attempt.right()


# --------------------------------------------------------------------- password
@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change your password",
    responses=refusals(TooManyAttempts),
)
def change_password(
    request: Request, response: Response, body: PasswordChange, browser: BrowserSession
) -> None:
    """Every other browser is signed out; this one stays signed in."""
    user, session = browser
    _confirm_password(request, user, body.current_password)
    known = browsers.recognised(request, user.id)
    update_user(user.id, UserUpdate(password=body.new_password))
    sessions.revoke_all(user.id, keep=session.id)
    if known is not None:
        browsers.remember(response, user.id, known)


# --------------------------------------------------------------------- sessions
@router.get("/sessions", response_model=list[SessionOut], summary="Where you are signed in")
def list_sessions(request: Request, user: CurrentUser) -> list[SessionOut]:
    from visiofirm.accounts.security import sid_from_cookie

    sid = sid_from_cookie(request)
    current = sessions.live(sid, user.id) if sid else None
    return [
        SessionOut(
            id=s.id,
            method=s.method,
            ip=s.ip,
            user_agent=s.user_agent,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            expires_at=s.expires_at,
            current=current is not None and s.id == current.id,
        )
        for s in sessions.of_user(user.id)
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Sign a browser out")
def revoke_session(session_id: int, user: WritingUser) -> None:
    sessions.revoke(user.id, session_id)


@router.post("/sessions/revoke-others", summary="Sign out everywhere else")
def revoke_other_sessions(request: Request, response: Response, browser: BrowserSession) -> dict[str, int]:
    user, session = browser
    known = browsers.recognised(request, user.id)
    revoked = sessions.revoke_all(user.id, keep=session.id)
    if known is not None:
        browsers.remember(response, user.id, known)
    return {"revoked": revoked}


# ------------------------------------------------------------- two-step sign-in
def _status(user_id: int) -> TwoFactorStatus:
    found = twofactor.status(user_id)
    return TwoFactorStatus(enabled=found.enabled, recovery_codes_left=found.recovery_codes_left)


@router.get("/2fa", response_model=TwoFactorStatus, summary="Two-step sign-in status")
def two_factor_status(user: CurrentUser) -> TwoFactorStatus:
    return _status(user.id)


@router.post("/2fa/enrol", response_model=TwoFactorEnrolment, summary="Start setting up an authenticator app")
def two_factor_enrol(browser: BrowserSession) -> TwoFactorEnrolment:
    user, _ = browser
    found = twofactor.begin(user.id, user.email or user.username)
    return TwoFactorEnrolment(secret=found.secret, uri=found.uri, qr_svg=found.qr_svg)


@router.post("/2fa/confirm", response_model=RecoveryCodes, summary="Finish setup with the app's first code")
def two_factor_confirm(body: TwoFactorCode, browser: BrowserSession) -> RecoveryCodes:
    user, _ = browser
    return RecoveryCodes(codes=twofactor.confirm(user.id, body.code))


@router.post(
    "/2fa/recovery-codes",
    response_model=RecoveryCodes,
    summary="Replace your recovery codes",
    responses=refusals(TooManyAttempts),
)
def two_factor_new_codes(request: Request, body: PasswordConfirm, browser: BrowserSession) -> RecoveryCodes:
    user, _ = browser
    _confirm_password(request, user, body.password)
    return RecoveryCodes(codes=twofactor.regenerate_codes(user.id))


@router.post(
    "/2fa/disable",
    response_model=TwoFactorStatus,
    summary="Turn two-step sign-in off",
    responses=refusals(TooManyAttempts),
)
def two_factor_disable(request: Request, body: PasswordConfirm, browser: BrowserSession) -> TwoFactorStatus:
    user, _ = browser
    _confirm_password(request, user, body.password)
    twofactor.disable(user.id)
    return _status(user.id)


# --------------------------------------------------------------------- passkeys
def _passkey_out(found: passkeys.Passkey) -> PasskeyOut:
    return PasskeyOut(
        id=found.id, name=found.name, created_at=found.created_at, last_used_at=found.last_used_at
    )


@router.get("/passkeys", response_model=list[PasskeyOut], summary="Your passkeys")
def list_passkeys(user: CurrentUser) -> list[PasskeyOut]:
    return [_passkey_out(p) for p in passkeys.of_user(user.id)]


@router.post("/passkeys/options", summary="Options for navigator.credentials.create")
def passkey_options(request: Request, response: Response, browser: BrowserSession) -> dict[str, object]:
    user, _ = browser
    options = passkeys.registration_options(request, response, user.id, user.username)
    return JSON_OBJECT.validate_json(options)


@router.post(
    "/passkeys", response_model=PasskeyOut, status_code=status.HTTP_201_CREATED, summary="Add a passkey"
)
def add_passkey(
    request: Request, response: Response, body: PasskeyCreate, browser: BrowserSession
) -> PasskeyOut:
    user, _ = browser
    return _passkey_out(passkeys.register(request, response, user.id, body.credential, body.name))


@router.patch("/passkeys/{passkey_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Rename a passkey")
def rename_passkey(passkey_id: int, body: PasskeyRename, user: WritingUser) -> None:
    passkeys.rename(user.id, passkey_id, body.name)


@router.delete("/passkeys/{passkey_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a passkey")
def remove_passkey(passkey_id: int, browser: BrowserSession) -> None:
    user, _ = browser
    passkeys.remove(user.id, passkey_id)


# ----------------------------------------------------------------------- tokens
@router.get("/tokens", response_model=list[TokenOut], summary="Your access tokens")
def list_tokens(user: CurrentUser) -> list[TokenOut]:
    return [t.public() for t in tokens.of_user(user.id)]


@router.post(
    "/tokens",
    response_model=TokenCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fine-grained access token (shown once)",
)
def create_token(body: TokenIn, browser: BrowserSession) -> TokenCreated:
    user, _ = browser
    raw, token = tokens.create(
        user.id,
        body.name,
        scopes=list(body.scopes),
        # Stored as folders, which is what each request is checked against:
        # "City Survey" from the picker is the City_Survey project.
        projects=[project_root(p).name for p in body.projects] if body.projects is not None else None,
        expires_in_days=body.expires_in_days,
    )
    return TokenCreated(token=raw, **token.public().model_dump())


@router.delete("/tokens/{token_id}", response_model=TokenOut, summary="Revoke an access token")
def revoke_token(token_id: int, user: CurrentUser) -> TokenOut:
    """A read-only token may revoke itself, as signing out of the CLI does, and no other."""
    if current_actor().extra.get("token_id") != token_id:
        require_scope("write")
    return tokens.revoke(token_id, user.id).public()
