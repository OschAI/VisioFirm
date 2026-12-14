# visiofirm/routes/auth.py
import json
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from visiofirm import admin, events, invitations, passkeys, preferences, sessions, twofactor
from visiofirm.actor import Actor, acting_as
from visiofirm.api.deps import client_ip
from visiofirm.config import get_settings
from visiofirm.db.accounts import Account, get_account_store
from visiofirm.errors import AuthenticationFailed, NotFound, ValidationFailed
from visiofirm.models.user import (
    User,
    UserUpdate,
    create_user,
    get_user_by_email,
    get_user_by_username,
    update_user,
)
from visiofirm.passwords import hash_password, needs_rehash, verify_password
from visiofirm.security import SECRET_KEY, get_current_user_from_cookie, sid_from_cookie
from visiofirm.templating import install as install_template_globals

router = APIRouter(prefix="/auth")
module_dir = os.path.dirname(__file__)
templates_dir = os.path.join(module_dir, "..", "templates")
templates = Jinja2Templates(directory=templates_dir)
install_template_globals(templates)


@router.get("/login", response_class=HTMLResponse, name="auth.login")
async def login_get(request: Request):
    from visiofirm.plugins import registry

    providers = [p for source in registry.login_providers for p in source()]
    next_url = safe_next(request.query_params.get("next"))
    return templates.TemplateResponse(
        request, "login.html", {"sso_providers": providers, "next_url": next_url}
    )


def safe_next(target: str | None) -> str | None:
    """A same-site path to return to after signing in, or None.

    Only local paths: "//host" and "/\\host" are protocol-relative in browsers
    and would make the login page an open redirect.
    """
    if not target or not target.startswith("/") or target.startswith(("//", "/\\")):
        return None
    return target


def check_password(identifier: str, password: str) -> Account | None:
    """The account ``identifier`` names when ``password`` is right.

    A bcrypt hash from an earlier version is replaced by argon2id here: the
    only moment the plain password is known.
    """
    account = get_user_by_username(identifier) or get_user_by_email(identifier)
    if account is None or not verify_password(password, account.password_hash):
        return None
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


@router.post("/login", name="auth.login_post")
async def login_post(
    request: Request, identifier: str = Form(...), password: str = Form(...), next: str = Form("")
):
    account = check_password(identifier, password)
    if account is None:
        return _flash("/auth/login", "Invalid username/email or password")
    target = safe_next(next) or "/dashboard?flash=success&message=Login successful!"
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
    return _signed_in(RedirectResponse(url=target, status_code=303), request, account.id, "/auth/login")


def _pending(request: Request) -> tuple[int, str] | None:
    try:
        claims = jwt.decode(request.cookies.get(_PENDING_COOKIE, ""), SECRET_KEY, algorithms=["HS256"])
        return int(claims["sub"]), str(claims["next"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


@router.get("/2fa", response_class=HTMLResponse, name="auth.two_factor")
async def two_factor_get(request: Request):
    if _pending(request) is None:
        return _flash("/auth/login", "Sign in again")
    return templates.TemplateResponse(request, "two_factor.html")


@router.post("/2fa", name="auth.two_factor_post")
async def two_factor_post(request: Request, code: str = Form(...)):
    pending = _pending(request)
    if pending is None:
        return _flash("/auth/login", "That took too long; sign in again")
    user_id, target = pending
    try:
        accepted = twofactor.verify(user_id, code)
    except AuthenticationFailed as exc:
        return _flash("/auth/2fa", exc.detail)
    if not accepted:
        return _flash("/auth/2fa", "That code is not right")
    response = RedirectResponse(url=target, status_code=303)
    response.delete_cookie(
        _PENDING_COOKIE, httponly=True, samesite="lax", secure=get_settings().secure_cookies
    )
    return _signed_in(response, request, user_id, "/auth/login")


class PasskeySignIn(BaseModel):
    credential: str
    next: str = ""


@router.post("/passkey/options", name="auth.passkey_options")
async def passkey_options(request: Request, response: Response) -> dict[str, object]:
    return json.loads(passkeys.authentication_options(request, response))


@router.post("/passkey", name="auth.passkey_post")
async def passkey_post(request: Request, response: Response, body: PasskeySignIn) -> dict[str, str]:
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
    mode = admin.signup_policy().mode
    if mode == "open" or (mode == "invite" and invited is not None) or not get_account_store().users():
        return None
    if mode == "invite":
        return "Sign-up on this server needs an invitation; ask an organisation owner for a link."
    return "Sign-up is closed on this server; ask an administrator for an account."


@router.get("/register", response_class=HTMLResponse, name="auth.register")
async def register_get(request: Request, invite: str = ""):
    invited = _invitation(invite)
    return templates.TemplateResponse(
        request,
        "register.html",
        {
            "invited": invited,
            "invite": invite if invited else "",
            "invite_invalid": bool(invite) and invited is None,
            "refusal": _signup_refusal(invited),
        },
    )


@router.post("/register", name="auth.register_post")
async def register_post(
    request: Request,
    first_name: str = Form(...),
    last_name: str = Form(...),
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    company: str = Form(""),
    invite: str = Form(""),
):
    back = f"/auth/register?invite={quote(invite)}" if invite else "/auth/register"
    invited = _invitation(invite)
    refusal = _signup_refusal(invited)
    if refusal:
        return _flash(back, refusal)
    if invited is not None and invited.email is not None and invited.email != email.strip().lower():
        return _flash(back, "This invitation is for another email address")
    if not all([first_name, last_name, username, email, password]):
        return _flash(back, "All required fields must be filled")
    if not create_user(first_name, last_name, username, email, password, company):
        return _flash(back, "Username or email already exists")
    account = get_user_by_username(username)
    if account is None:  # pragma: no cover - created just above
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
    if invited is not None:
        return _flash("/auth/login", f"Welcome! Sign in to start in {invited.org.name}.", "success")
    return _flash("/auth/login", "Registration successful. Please log in.", "success")


async def _signed_in_user(request: Request) -> User | None:
    try:
        return await get_current_user_from_cookie(request)
    except AuthenticationFailed:
        return None


@router.get("/invite/{token}", name="invitation")
async def invitation_get(request: Request, token: str):
    """An invitation link: a signed-in account is asked to accept it; anyone else signs up (or in) first.

    Opening the link joins nobody: a page on another site can send a signed-in
    browser here, and its cookie comes along on that navigation.
    """
    invited = _invitation(token)
    if invited is None:
        return _flash("/auth/login", "This invitation is no longer valid; ask for a new one")
    user = await _signed_in_user(request)
    if user is None:
        return RedirectResponse(url=f"/auth/register?invite={quote(token)}", status_code=303)
    inviter = get_account_store().by_id(invited.created_by)
    return templates.TemplateResponse(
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
async def invitation_post(request: Request, token: str):
    """Accept an invitation. A POST, so the session cookie (SameSite=Lax) only comes from this site's own form."""
    invited = _invitation(token)
    if invited is None:
        return _flash("/auth/login", "This invitation is no longer valid; ask for a new one")
    user = await _signed_in_user(request)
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
async def profile_post(
    current_user: User = Depends(get_current_user_from_cookie),
    first_name: str | None = Form(None),
    last_name: str | None = Form(None),
    email: str | None = Form(None),
    company: str | None = Form(None),
):
    """Name, email and company. The password, API key and sign-in methods live under Security."""
    changes = UserUpdate(
        first_name=first_name or None,
        last_name=last_name or None,
        email=email or None,
        company=company or None,
    )
    if changes == UserUpdate():
        return _flash("/settings/account", "No changes provided")
    if update_user(current_user.id, changes):
        return _flash("/settings/account", "Profile updated", "success")
    return _flash("/settings/account", "Email already exists")


@router.get("/logout", name="auth.logout")
async def logout(request: Request):
    response = _flash("/auth/login", "You have been logged out.", "success")
    sessions.end(response, sid_from_cookie(request))
    return response


@router.get("/reset_password", response_class=HTMLResponse, name="auth.reset_password")
async def reset_password_get(request: Request):
    return templates.TemplateResponse(request, "reset.html")


@router.post("/reset_password", name="auth.reset_password_post")
async def reset_password_post(
    identifier: str = Form(...),
    current_password: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
):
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
    # One answer for an unknown account and a wrong password: the form must
    # not tell a stranger which accounts exist.
    account = check_password(identifier, current_password)
    if account is None:
        return back("Invalid username/email or current password")
    # The password alone must not replace a second factor: these accounts
    # change it signed in, under Settings > Security.
    if twofactor.status(account.id).enabled:
        return back("This account uses two-step sign-in: sign in and change it under Settings > Security")
    if not update_user(account.id, UserUpdate(password=password)):
        return back("Error changing the password")
    sessions.revoke_all(account.id)  # whoever knew the old password is signed out
    return _flash("/auth/login", "Password changed. Please log in.", "success")
