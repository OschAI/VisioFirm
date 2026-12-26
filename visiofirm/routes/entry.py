"""Where the bare address leads, and the API's own documentation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from visiofirm.accounts.security import current_user_optional
from visiofirm.accounts.user import User

router = APIRouter()


@router.get("/api/v1/docs", include_in_schema=False)
async def api_docs() -> HTMLResponse:
    return get_swagger_ui_html(
        openapi_url="/api/v1/openapi.json",
        title="VisioFirm API",
        swagger_js_url="/static/vendor/swagger-ui/swagger-ui-bundle.js",
        swagger_css_url="/static/vendor/swagger-ui/swagger-ui.css",
        swagger_favicon_url="/static/img/brand/favicon.svg",
        # Its badge would send the schema's address to validator.swagger.io.
        swagger_ui_parameters={"validatorUrl": None},
    )


@router.get("/api/v1/redoc", include_in_schema=False)
async def api_redoc() -> RedirectResponse:
    """Kept for old links: ReDoc always loads its logo from its maker's server."""
    return RedirectResponse(url="/api/v1/docs", status_code=status.HTTP_308_PERMANENT_REDIRECT)


@router.get("/")
def root(current_user: Annotated[User | None, Depends(current_user_optional)]) -> Response:
    destination = "/dashboard" if current_user else "/auth/login"
    return RedirectResponse(url=destination, status_code=status.HTTP_303_SEE_OTHER)
