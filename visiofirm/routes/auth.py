"""Signing in, up and out: the pages and what their forms send to."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit

import jwt
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from visiofirm import events, preferences
from visiofirm.accounts import administrators, attempts, invitations, passkeys, sessions, twofactor
from visiofirm.accounts.passwords import (
    NO_ACCOUNT,
    check_new_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from visiofirm.accounts.security import (
    SECRET_KEY,
    client_ip,
    current_user_optional,
    get_current_user_from_cookie,
    refuse_another_site,
    sid_from_cookie,
)
from visiofirm.accounts.user import (
    User,
    UserUpdate,
    check_new_account,
    create_user,
    get_user_by_username,
    is_username_of_another,
    update_user,
)
from visiofirm.api.json_objects import JSON_OBJECT
from visiofirm.config import get_settings, public_url
from visiofirm.core.actor import Actor, acting_as
from visiofirm.core.threads import in_thread
from visiofirm.db.users import Account, get_account_store
from visiofirm.errors import AuthenticationFailed, NotFound, TooManyAttempts, ValidationFailed
from visiofirm.templating import TEMPLATES

router = APIRouter(prefix="/auth")


@router.get("/login", response_class=HTMLResponse, name="auth.login")
async def login_get(request: Request) -> Response:
    from visiofirm.plugins import registry

    next_url = safe_next(request.query_params.get("next"))

    def page() -> Response:
        providers = [p for source in registry.login_providers for p in source()]
        if not providers and not get_account_store().has_any():
            return RedirectResponse(url="/auth/register", status_code=303)  # nobody could sign in yet
        return TEMPLATES.TemplateResponse(
            request, "login.html", {"sso_providers": providers, "next_url": next_url}
        )

    return await in_thread(page)


def safe_next(target: str | None) -> str | None:
    """A same-site path to return to after signing in, or None.

    Only local paths: "//host" and "/\\host" are protocol-relative in browsers
    and would make the login page an open redirect.
    """
    if not target or not target.startswith("/") or target.startswith(("//", "/\\")):
        return None
    return target


def check_password(request: Request, identifier: str, password: str) -> Account | None:
    """The account ``identifier`` names when ``password`` is right; TooManyAttempts when it comes too soon.

    A bcrypt hash from an earlier version is replaced by argon2id here: the
    only moment the plain password is known.

    An address signs its owner in. Somebody else who carries it as a username, from before that was
    refused, signs in with it too, by their own password.
    """
    found = get_account_store().all_named(identifier)
    meant = found[0] if found else None
    attempt = attempts.begin(
        request,
        "password",
        identifier,
        user_id=meant.id if meant else None,
        account=meant.username if meant else None,
    )
    if not found:
        verify_password(password, NO_ACCOUNT)  # the time of the answer must not tell
    account = next((one for one in found if verify_password(password, one.password_hash)), None)
    if account is None:
        attempt.wrong()
        return None
    if len(found) == 1:
        attempt.right()
    else:
        attempt.cancel()  # the wrong tries before may have been at the other's password
    if needs_rehash(account.password_hash):
        get_account_store().set_password_hash(account.id, hash_password(password))
    return account


# Between a right password and the second step: who passed the first, for five
# minutes, in a signed cookie the second step reads back.
_PENDING_COOKIE = "vf_2fa"
_PENDING_TTL = timedelta(minutes=5)


def _flash(url: str, message: str, kind: str = "error") -> RedirectResponse:
    """Back to ``url`` (which may carry a query already), with a message for the page to show."""
    joiner = "&" if "?" in url else "?"
    return RedirectResponse(url=f"{url}{joiner}flash={kind}&message={quote(message)}", status_code=303)


def _signed_in(response: RedirectResponse, request: Request, user_id: int, back: str) -> RedirectResponse:
    """``response`` with the session started, or back to ``back`` saying why it could not be."""
    try:
        sessions.start(response, request, user_id, "password")
    except AuthenticationFailed as exc:
        return _flash(back, exc.detail)
    return response


@router.get("/signed-in", response_class=HTMLResponse, name="auth.signed_in")
def signed_in_get(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """Where signing in for a page in another tab ends: that page hears of it, and goes on."""
    return TEMPLATES.TemplateResponse(request, "signed_in.html", {"signed_in": user})


@router.post("/login", name="auth.login_post")
def login_post(
    request: Request, identifier: str = Form(...), password: str = Form(...), next: str = Form("")
) -> Response:
    # Where they were going is kept over a wrong password.
    wanted = safe_next(next)
    back = f"/auth/login?next={quote(wanted)}" if wanted else "/auth/login"
    try:
        refuse_another_site(request)
        account = check_password(request, identifier, password)
    except (AuthenticationFailed, TooManyAttempts) as exc:
        return _flash(back, exc.detail)
    if account is None:
        return _flash(back, "Invalid username/email or password")
    target = wanted or "/dashboard?flash=success&message=You are signed in."
    if twofactor.status(account.id).enabled:
        response = RedirectResponse(url="/auth/2fa", status_code=303)
        pending = {"sub": str(account.id), "next": target, "exp": datetime.now(UTC) + _PENDING_TTL}
        response.set_cookie(
            _PENDING_COOKIE,
            jwt.encode(pending, SECRET_KEY, algorithm="HS256"),
            max_age=int(_PENDING_TTL.total_seconds()),
            httponly=True,
            samesite="lax",
            secure=get_settings().secure_cookies,
        )
        return response
    return _signed_in(RedirectResponse(url=target, status_code=303), request, account.id, back)


def _pending(request: Request) -> tuple[int, str] | None:
    try:
        claims = jwt.decode(request.cookies.get(_PENDING_COOKIE, ""), SECRET_KEY, algorithms=["HS256"])
        return int(claims["sub"]), str(claims["next"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


@router.get("/2fa", response_class=HTMLResponse, name="auth.two_factor")
def two_factor_get(request: Request) -> Response:
    if _pending(request) is None:
        return _flash("/auth/login", "Sign in again")
    return TEMPLATES.TemplateResponse(request, "two_factor.html")


@router.post("/2fa", name="auth.two_factor_post")
def two_factor_post(request: Request, code: str = Form(...)) -> Response:
    pending = _pending(request)
    if pending is None:
        return _flash("/auth/login", "That took too long; sign in again")
    user_id, target = pending
    account = get_account_store().by_id(user_id)
    try:
        attempt = attempts.begin(
            request, "code", str(user_id), user_id=user_id, account=account.username if account else None
        )
        if not twofactor.verify(user_id, code):
            attempt.wrong()
            return _flash("/auth/2fa", "That code is not right")
    except TooManyAttempts as exc:
        return _flash("/auth/2fa", exc.detail)
    attempt.right()
    response = RedirectResponse(url=target, status_code=303)
    response.delete_cookie(
        _PENDING_COOKIE, httponly=True, samesite="lax", secure=get_settings().secure_cookies
    )
    return _signed_in(response, request, user_id, "/auth/login")


class PasskeySignIn(BaseModel):
    credential: str
    next: str = ""


@router.post("/passkey/options", name="auth.passkey_options")
def passkey_options(request: Request, response: Response) -> dict[str, object]:
    return JSON_OBJECT.validate_json(passkeys.authentication_options(request, response))


@router.post("/passkey", name="auth.passkey_post")
def passkey_post(request: Request, response: Response, body: PasskeySignIn) -> dict[str, str]:
    """A verified passkey is both factors: it signs in without a password or code."""
    user_id = passkeys.authenticate(request, response, body.credential)
    sessions.start(response, request, user_id, "passkey")
    return {"redirect": safe_next(body.next) or "/dashboard"}


def _invitation(token: str) -> invitations.Invitation | None:
    try:
        return invitations.find(token) if token else None
    except NotFound:
        return None


def _signup_refusal(invited: invitations.Invitation | None) -> str | None:
    """Why the sign-up policy refuses this visitor, or None. The first account is always allowed.

    An invitation opens an invite-only server, not a closed one: closed means
    no account is made here at all.
    """
    mode = administrators.signup_policy().mode
    if mode == "open" or (mode == "invite" and invited is not None) or not get_account_store().has_any():
        return None
    if mode == "invite":
        return "Sign-up on this server needs an invitation; ask the owner of a workspace for a link."
    return "Sign-up is closed on this server; ask an administrator for an account."


@router.get("/register", response_class=HTMLResponse, name="auth.register")
def register_get(request: Request, invite: str = "") -> Response:
    invited = _invitation(invite)
    return TEMPLATES.TemplateResponse(
        request,
        "register.html",
        {
            "invited": invited,
            "invite": invite if invited else "",
            "invite_invalid": bool(invite) and invited is None,
            "refusal": _signup_refusal(invited),
            "first": not get_account_store().has_any(),
        },
    )


def _sent_from_here(request: Request) -> bool:
    """Whether a form was on a page of this site, as far as the browser says; a script says nothing."""
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc in (
        request.url.netloc,
        urlsplit(public_url(request)).netloc,
    )


@router.post("/register", name="auth.register_post")
def register_post(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    first_name: str = Form(""),
    last_name: str = Form(""),
    company: str = Form(""),
    invite: str = Form(""),
) -> Response:
    """Make the account and sign it in. The page asks for no name: the username stands for it until there is one."""
    back = f"/auth/register?invite={quote(invite)}" if invite else "/auth/register"
    invited = _invitation(invite)
    refusal = _signup_refusal(invited)
    if refusal:
        return _flash(back, refusal)
    if invited is not None and invited.email is not None and invited.email != email.strip().lower():
        return _flash(back, "This invitation is for another email address")
    if not all([username, email, password]):
        return _flash(back, "All required fields must be filled")
    try:
        check_new_account(username, email, password)
        if is_username_of_another(email) or not create_user(
            first_name or username, last_name, username, email, password, company
        ):
            return _flash(back, "Username or email already exists")
    except ValidationFailed as exc:
        return _flash(back, exc.detail)
    account = get_user_by_username(username)
    if account is None:  # it was made just above
        raise AuthenticationFailed("Account not found after sign-up")
    with acting_as(
        Actor(
            user_id=account.id,
            kind="human",
            ip=client_ip(request),
            channel="web",
        )
    ):
        events.emit(
            "user.signed_up", target=account.username, invited_to=invited.org.slug if invited else None
        )
        if invited is not None:
            invitations.accept(invite, user_id=account.id, email=account.email)
            # The dashboard opens on the organisation they were invited to.
            preferences.update_preferences(account.id, {"workspace": invited.org.slug})
    if not _sent_from_here(request):
        # Another site knows this password: signed in, the visitor would work in its account unawares.
        return _flash("/auth/login", "Your account is ready. Sign in to start.", "success")
    welcome = f"Welcome to {invited.org.name}." if invited else "Welcome! Your account is ready."
    return _signed_in(_flash("/dashboard/", welcome, "success"), request, account.id, "/auth/login")


@router.get("/invite/{token}", name="invitation")
def invitation_get(
    request: Request, token: str, user: User | None = Depends(current_user_optional)
) -> Response:
    """An invitation link: a signed-in account is asked to accept it; anyone else signs up (or in) first.

    Opening the link joins nobody: a page on another site can send a signed-in
    browser here, and its cookie comes along on that navigation.
    """
    invited = _invitation(token)
    if invited is None:
        return _flash("/auth/login", "This invitation is no longer valid; ask for a new one")
    if user is None:
        return RedirectResponse(url=f"/auth/register?invite={quote(token)}", status_code=303)
    inviter = get_account_store().by_id(invited.created_by)
    return TEMPLATES.TemplateResponse(
        request,
        "invitation.html",
        {
            "invited": invited,
            "token": token,
            "inviter": inviter.username if inviter else None,
            "current_user": user,
        },
    )


@router.post("/invite/{token}", name="invitation_accept")
def invitation_post(
    request: Request, token: str, user: User | None = Depends(current_user_optional)
) -> Response:
    """Accept an invitation. A POST, so the session cookie (SameSite=Lax) only comes from this site's own form."""
    invited = _invitation(token)
    if invited is None:
        return _flash("/auth/login", "This invitation is no longer valid; ask for a new one")
    if user is None:
        return RedirectResponse(url=f"/auth/register?invite={quote(token)}", status_code=303)
    try:
        invitations.accept(token, user_id=user.id, email=user.email)
    except ValidationFailed as exc:
        return _flash("/dashboard/", exc.detail)
    message = f"You joined {invited.org.name} as {invited.role}."
    return _flash(f"/dashboard/?workspace={quote(invited.org.slug)}", message, "success")


@router.get("/profile", name="auth.profile")
async def profile_get() -> RedirectResponse:
    """The profile moved into Settings; old links and bookmarks still land there."""
    return RedirectResponse(url="/settings/account", status_code=status.HTTP_301_MOVED_PERMANENTLY)


@router.post("/profile", name="auth.profile_post")
def profile_post(
    current_user: User = Depends(get_current_user_from_cookie),
    first_name: str | None = Form(None),
    last_name: str | None = Form(None),
    email: str | None = Form(None),
    company: str | None = Form(None),
) -> Response:
    """Name, email and company. The password, API key and sign-in methods live under Security."""
    changes = UserUpdate(
        first_name=first_name or None,
        last_name=last_name or None,
        email=email or None,
        company=company or None,
    )
    if changes == UserUpdate():
        return _flash("/settings/account", "No changes provided")
    if email and is_username_of_another(email, current_user.id):
        return _flash("/settings/account", "Email already exists")
    try:
        updated = update_user(current_user.id, changes)
    except ValidationFailed as exc:
        return _flash("/settings/account", exc.detail)
    if updated:
        return _flash("/settings/account", "Profile updated", "success")
    return _flash("/settings/account", "Email already exists")


@router.get("/logout", name="auth.logout")
async def logout(request: Request) -> Response:
    response = _flash("/auth/login", "You are signed out.", "success")
    await in_thread(lambda: sessions.end(response, sid_from_cookie(request)))
    return response


@router.get("/reset_password", response_class=HTMLResponse, name="auth.reset_password")
def reset_password_get(request: Request) -> Response:
    return TEMPLATES.TemplateResponse(request, "reset.html")


@router.post("/reset_password", name="auth.reset_password_post")
def reset_password_post(
    request: Request,
    identifier: str = Form(...),
    current_password: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
) -> Response:
    """Change a password, given the current one.

    It used to set any account's password from its name alone, so anyone who
    could reach the server could take over any account. A forgotten password
    is now reset by an administrator: ``visiofirm users passwd <user>``.
    """

    def back(message: str) -> RedirectResponse:
        return _flash("/auth/reset_password", message)

    if not password:
        return back("Password cannot be empty")
    if password != password_confirm:
        return back("Passwords do not match")
    try:
        check_new_password(password)
    except ValidationFailed as exc:
        return back(exc.detail)
    # One answer for an unknown account and a wrong password: the form must
    # not tell a stranger which accounts exist.
    try:
        account = check_password(request, identifier, current_password)
    except TooManyAttempts as exc:
        return back(exc.detail)
    if account is None:
        return back("Invalid username/email or current password")
    # The password alone must not replace a second factor: these accounts
    # change it signed in, under Settings > Security.
    if twofactor.status(account.id).enabled:
        return back("This account uses two-step sign-in: sign in and change it under Settings > Security")
    if not update_user(account.id, UserUpdate(password=password)):
        return back("Error changing the password")
    sessions.revoke_all(account.id)  # whoever knew the old password is signed out
    return _flash("/auth/login", "Password changed. Sign in with the new one.", "success")
