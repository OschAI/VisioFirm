"""The ASGI application: routers, static files, and the project media route."""

from __future__ import annotations

import logging
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request, status
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from visiofirm import __version__, audit
from visiofirm.api.v1 import router as v1_router
from visiofirm.config import PROJECTS_FOLDER, get_settings
from visiofirm.db.accounts import get_account_store
from visiofirm.errors import (
    NotFound,
    TwoFactorRequired,
    VisioFirmError,
    answer_unexpected,
    error_response,
    install_error_handlers,
)
from visiofirm.migrate import migrate_all
from visiofirm.models.user import User
from visiofirm.observability import exporters, incidents
from visiofirm.observability.context import RequestIdMiddleware
from visiofirm.observability.logs import configure_logging
from visiofirm.routes.auth import router as auth_router
from visiofirm.routes.pages import current_user_optional as get_current_user_optional
from visiofirm.routes.pages import router as pages_router
from visiofirm.security import SECRET_KEY, get_current_user_from_cookie
from visiofirm.services.jobs import create_job_backend
from visiofirm.templating import install as install_template_globals

logger = logging.getLogger(__name__)

# Resolve the system MIME database first, then override: on Windows the
# registry can map .js to text/plain, and a later implicit mimetypes.init()
# would otherwise undo these entries.  The previous approach swapped
# mimetypes.guess_type globally for the duration of each request, which races
# whenever two static files are served concurrently.
mimetypes.init()
for _extension in (".js", ".min.js", ".mjs"):
    mimetypes.add_type("application/javascript", _extension, strict=True)

app_instance = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Migrate storage, start the job registry, and tear it down cleanly."""
    settings = get_settings()
    settings.ensure_layout()
    configure_logging(settings.logs_dir, settings.log_level)
    # Schema upgrade, layout move and the one-shot import of a pre-1.4 install.
    # All three no-op once an install is current.
    migrate_all(settings)

    app.state.settings = settings
    # In-process by default; VISIOFIRM_JOB_BACKEND=redis hands work to
    # separate `visiofirm worker` processes instead.
    app.state.jobs = create_job_backend(settings)

    incidents.purge()

    from visiofirm.services import kept_exports, webhooks

    kept_exports.sweep()

    webhooks.start()

    from visiofirm.plugins import registry

    for hook in registry.startup:
        hook(app)

    try:
        yield
    finally:
        webhooks.stop()
        for hook in registry.shutdown:
            try:
                hook(app)
            except Exception:  # noqa: BLE001 - keep shutting the rest down
                logger.exception("Plugin shutdown hook failed")
        # The one-click model holds GPU memory until the last editor closes;
        # stopping VisioFirm is the last editor closing.
        from visiofirm.services.click_segment import SEGMENTER

        SEGMENTER.shutdown()
        app.state.jobs.shutdown()
        from visiofirm.db.engine import dispose

        dispose()


class RevalidatedStaticFiles(StaticFiles):
    """Static files the browser checks before reusing.

    With no Cache-Control a browser may reuse a script without asking, for
    a while after it last changed, so after an upgrade a page could run new
    HTML against the old JavaScript: a 3D project's one-click tool then made
    2D boxes, because the cached worker predated the 3D path. ``no-cache``
    still lets it keep the copy; it asks first, and an unchanged file costs a
    304 against the ETag the server already sends.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


def create_app() -> FastAPI:
    global app_instance
    if app_instance is not None:
        return app_instance

    app_instance = FastAPI(
        title="VisioFirm",
        description="Fast AI-powered image annotation tool",
        version=__version__,
        lifespan=lifespan,
        # Served below from the package: FastAPI's own pages load from a CDN.
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    install_error_handlers(app_instance)
    app_instance.add_middleware(RequestIdMiddleware, on_error=answer_unexpected)
    exporters.install(app_instance, get_settings())
    audit.install()

    @app_instance.exception_handler(TwoFactorRequired)
    async def two_factor_first(request: Request, exc: TwoFactorRequired) -> Response:
        """A page sends the browser to set up two-step sign-in; the API answers 403 as usual."""
        if request.url.path.startswith("/api/"):
            return error_response(request, exc.status_code, exc.as_payload())
        return RedirectResponse(
            url=f"/settings/security?flash=error&message={quote(exc.detail)}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    module_dir = Path(__file__).parent
    templates = Jinja2Templates(directory=str(module_dir / "templates"))
    install_template_globals(templates)
    app_instance.state.templates = templates
    app_instance.mount("/static", RevalidatedStaticFiles(directory=str(module_dir / "static")), name="static")

    app_instance.state.max_content_length = get_settings().max_upload_bytes
    app_instance.state.secret_key = SECRET_KEY

    os.makedirs(PROJECTS_FOLDER, exist_ok=True)

    from visiofirm.plugins import load_plugins

    plugins = load_plugins()
    app_instance.state.plugins = plugins
    # Plugin routers first: FastAPI matches in declaration order, and a
    # plugin's literal path must win over a core catch-all.
    for router, options in plugins.routers:
        app_instance.include_router(router, **options)
    app_instance.include_router(v1_router)
    app_instance.include_router(auth_router)
    app_instance.include_router(pages_router)
    for setup in plugins.app_setup:
        setup(app_instance)

    @app_instance.get("/api/v1/docs", include_in_schema=False)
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

    @app_instance.get("/api/v1/redoc", include_in_schema=False)
    async def api_redoc() -> RedirectResponse:
        """Kept for old links: ReDoc always loads its logo from its maker's server."""
        return RedirectResponse(url="/api/v1/docs", status_code=status.HTTP_308_PERMANENT_REDIRECT)

    @app_instance.get("/")
    async def root(request: Request, current_user: User | None = Depends(get_current_user_optional)):
        destination = "/dashboard" if current_user else "/auth/login"
        return RedirectResponse(url=destination, status_code=status.HTTP_303_SEE_OTHER)

    projects_root = Path(PROJECTS_FOLDER).resolve()

    @app_instance.get("/projects/{filename:path}")
    async def serve_project_file(
        request: Request,
        filename: str,
        current_user: User = Depends(get_current_user_from_cookie),
    ):
        """Serve an image or video out of a project folder.

        Authorisation and path containment happen here regardless of who
        performs the transfer: with ``media_accel_prefix`` set, nginx does the
        I/O via X-Accel-Redirect, so the files stay unreachable without a
        session but never occupy the event loop.

        The path is resolved before containment is checked, so "..", symlinks
        and percent-encoded separators cannot escape the projects root --
        unauthenticated GET /projects/../../etc/passwd used to return the file.
        """
        try:
            file_path = (projects_root / filename).resolve()
            relative = file_path.relative_to(projects_root)
        except (ValueError, OSError):
            raise NotFound("File not found", path=filename[:120]) from None
        if not file_path.is_file():
            raise NotFound("File not found", path=filename[:120])

        # The first path segment is the project folder; a session alone is not
        # enough to read another organisation's pixels.
        try:
            get_account_store().authorise(relative.parts[0], current_user.id)
        except VisioFirmError:
            raise NotFound("File not found", path=filename[:120]) from None

        settings = get_settings()
        stat = file_path.stat()
        etag = f'"{int(stat.st_mtime)}-{stat.st_size}"'
        cache_control = f"private, max-age={settings.media_max_age}"

        # Project media is immutable for the life of a filename, so a
        # revalidation should cost a 304 rather than the whole file. The
        # previous handler sent an ETag but never honoured If-None-Match, so
        # every thumbnail was re-downloaded on every navigation.
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_control})

        headers = {"ETag": etag, "Cache-Control": cache_control}
        if settings.media_accel_prefix:
            # Percent-encoded: headers are latin-1, so a raw "café.jpg" would
            # reach nginx as mojibake and a CJK name would raise outright.
            target = quote(str(relative))
            headers["X-Accel-Redirect"] = f"{settings.media_accel_prefix.rstrip('/')}/{target}"
            return Response(status_code=200, headers=headers)
        return FileResponse(file_path, headers=headers)

    return app_instance
