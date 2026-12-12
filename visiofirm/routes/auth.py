# visiofirm/routes/auth.py
import os

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from visiofirm.config import get_settings
from visiofirm.models.user import (
    User,
    UserUpdate,
    create_user,
    generate_api_key,
    get_user_by_email,
    get_user_by_username,
    update_user,
)
from visiofirm.passwords import verify_password
from visiofirm.security import create_access_token, get_current_user_from_cookie

router = APIRouter(prefix="/auth")
module_dir = os.path.dirname(__file__)
templates_dir = os.path.join(module_dir, "..", "templates")
templates = Jinja2Templates(directory=templates_dir)


@router.get("/login", response_class=HTMLResponse, name="auth.login")
async def login_get(request: Request):
    return templates.TemplateResponse(request, "login.html")


@router.post("/login", name="auth.login_post")
async def login_post(response: Response, identifier: str = Form(...), password: str = Form(...)):
    account = get_user_by_username(identifier) or get_user_by_email(identifier)
    if account is None or not verify_password(password, account.password_hash):
        # For error, redirect with message
        return RedirectResponse(
            url="/auth/login?flash=error&message=Invalid username/email or password", status_code=303
        )

    settings = get_settings()
    access_token = create_access_token(data={"sub": str(account.id)})
    response = RedirectResponse(url="/dashboard?flash=success&message=Login successful!", status_code=303)
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
        max_age=settings.token_ttl_days * 86_400,
    )
    return response


@router.get("/register", response_class=HTMLResponse, name="auth.register")
async def register_get(request: Request):
    return templates.TemplateResponse(request, "register.html")


@router.post("/register", name="auth.register_post")
async def register_post(
    response: Response,
    first_name: str = Form(...),
    last_name: str = Form(...),
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    company: str = Form(""),
):
    if not all([first_name, last_name, username, email, password]):
        return RedirectResponse(
            url="/auth/register?flash=error&message=All required fields must be filled", status_code=303
        )

    if create_user(first_name, last_name, username, email, password, company):
        return RedirectResponse(
            url="/auth/login?flash=success&message=Registration successful. Please log in.", status_code=303
        )
    else:
        return RedirectResponse(
            url="/auth/register?flash=error&message=Username or email already exists", status_code=303
        )


@router.get("/profile", response_class=HTMLResponse, name="auth.profile")
async def profile_get(request: Request, current_user: User = Depends(get_current_user_from_cookie)):
    return templates.TemplateResponse(request, "profile.html", {"user": current_user})


@router.post("/profile", name="auth.profile_post")
async def profile_post(
    response: Response,
    current_user: User = Depends(get_current_user_from_cookie),
    first_name: str | None = Form(None),
    last_name: str | None = Form(None),
    email: str | None = Form(None),
    password: str | None = Form(None),
    company: str | None = Form(None),
    regenerate_api_key: bool | None = Form(False),
):
    changes = UserUpdate(
        first_name=first_name or None,
        last_name=last_name or None,
        email=email or None,
        company=company or None,
        password=password or None,
    )
    if regenerate_api_key:
        generate_api_key(current_user.id)
    elif changes == UserUpdate():
        return RedirectResponse(url="/auth/profile?flash=error&message=No changes provided", status_code=303)

    success = update_user(current_user.id, changes) or regenerate_api_key
    if success:
        return RedirectResponse(
            url="/auth/profile?flash=success&message=Profile updated successfully!", status_code=303
        )
    else:
        return RedirectResponse(url="/auth/profile?flash=error&message=Email already exists", status_code=303)


@router.get("/logout", name="auth.logout")
async def logout(response: Response):
    response = RedirectResponse(
        url="/auth/login?flash=success&message=You have been logged out.", status_code=303
    )
    response.delete_cookie(
        "access_token", httponly=True, samesite="lax", secure=get_settings().secure_cookies
    )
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
        return RedirectResponse(url=f"/auth/reset_password?flash=error&message={message}", status_code=303)

    if not password:
        return back("Password cannot be empty")
    if password != password_confirm:
        return back("Passwords do not match")
    account = get_user_by_username(identifier) or get_user_by_email(identifier)
    # One answer for an unknown account and a wrong password: the form must
    # not tell a stranger which accounts exist.
    if account is None or not verify_password(current_password, account.password_hash):
        return back("Invalid username/email or current password")
    if not update_user(account.id, UserUpdate(password=password)):
        return back("Error changing the password")
    return RedirectResponse(
        url="/auth/login?flash=success&message=Password changed. Please log in.", status_code=303
    )
