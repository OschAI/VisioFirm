"""The ASGI application: routers, static files, and the project media route."""

from __future__ import annotations

import logging
import mimetypes
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request, status
from fastapi.responses import RedirectResponse, Response

from visiofirm import assets, audit
from visiofirm.accounts import attempts
from visiofirm.accounts.security import SECRET_KEY
from visiofirm.api.errors import answer_unexpected, error_response, install_error_handlers
from visiofirm.api.filters import check_deletion
from visiofirm.api.page_person import PagePersonMiddleware
from visiofirm.api.slashes import lead_only_who_looks
from visiofirm.api.v1 import router as v1_router
from visiofirm.assets import PackageFiles
from visiofirm.config import PROJECTS_FOLDER, get_settings
from visiofirm.core.threads import leave_room
from visiofirm.db import saved_addresses
from visiofirm.db.engine import CONNECTIONS
from visiofirm.errors import TwoFactorRequired
from visiofirm.migrate import migrate_all
from visiofirm.observability import exporters
from visiofirm.observability.context import RequestIdMiddleware
from visiofirm.observability.incidents import recording
from visiofirm.observability.logs import configure_logging
from visiofirm.plugins import load_plugins, registry, require_whole_storage
from visiofirm.routes.auth import router as auth_router
from visiofirm.routes.dashboard import router as dashboard_router
from visiofirm.routes.editor import router as editor_router
from visiofirm.routes.entry import router as entry_router
from visiofirm.routes.files import router as files_router
from visiofirm.routes.pages import router as pages_router
from visiofirm.services.job_backends import create_job_backend
from visiofirm.templating import TEMPLATES
from visiofirm.version import __version__

logger = logging.getLogger(__name__)

# Resolve the system MIME database first, then override: on Windows the
# registry can map .js to text/plain, and a later implicit mimetypes.init()
# would otherwise undo these entries.  The previous approach swapped
# mimetypes.guess_type globally for the duration of each request, which races
# whenever two static files are served concurrently.
mimetypes.init()
for _extension in (".js", ".min.js", ".mjs"):
    mimetypes.add_type("application/javascript", _extension, strict=True)

app_instance: FastAPI | None = None


@contextmanager
def plugins_running(app: FastAPI) -> Iterator[None]:
    """Run the plugins' start hooks, and their shutdown hooks at the end, in the server and in a worker."""
    try:
        if registry.open_storage is not None:
            registry.storage = registry.open_storage()
        for hook in registry.startup:
            hook(app)
        require_whole_storage()  # a hook may be what sets it
        yield
    finally:
        for hook in registry.shutdown:
            try:
                hook(app)
            except Exception:  # the rest is shut down all the same
                logger.exception("Plugin shutdown hook failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Migrate storage, start the job registry, and tear it down cleanly."""
    settings = get_settings()
    settings.ensure_layout()
    configure_logging(settings.logs_dir, settings.log_level)
    # Schema upgrade, layout move and the one-shot import of a pre-1.4 install.
    # All three no-op once an install is current.
    migrate_all(settings)

    leave_room(CONNECTIONS)
    app.state.settings = settings
    app.state.worker = False
    # In-process by default; VISIOFIRM_JOB_BACKEND=redis hands work to
    # separate `visiofirm worker` processes instead.
    app.state.jobs = create_job_backend(settings)

    recording.purge()
    attempts.prune()
    saved_addresses.settle_later()

    from visiofirm.services import columns, kept_exports
    from visiofirm.services.media import broken_off, sizes_before
    from visiofirm.services.webhooks import running

    kept_exports.sweep()

    running.start(meanwhile=columns.looking_again(app.state.jobs))
    try:
        with plugins_running(app), columns.refreshed_in_jobs(app.state.jobs):
            broken_off.settle()  # with the object storage that a plugin brings
            columns.refresh_left(app.state.jobs)
            sizes_before.settle_later()
            try:
                yield
            finally:
                running.stop()
    finally:
        # The one-click model holds GPU memory until the last editor closes;
        # stopping VisioFirm is the last editor closing.
        from visiofirm.inference.loaded import release_all
        from visiofirm.services.click_segment import SEGMENTER

        SEGMENTER.shutdown()
        release_all()
        app.state.jobs.shutdown()
        from visiofirm.db.engine import dispose

        dispose()


def create_app() -> FastAPI:
    """The server's app; the same one however often it is asked for."""
    global app_instance
    if app_instance is not None:
        return app_instance

    # The server and its workers start here. Ultralytics would install what it finds missing with pip,
    # into the running process; it reads this when it is first imported, which is later.
    os.environ["YOLO_AUTOINSTALL"] = "false"

    app = FastAPI(
        title="VisioFirm",
        description="Fast AI-powered image annotation tool",
        version=__version__,
        lifespan=lifespan,
        # Served below from the package: FastAPI's own pages load from a CDN.
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        redirect_slashes=False,
        dependencies=[Depends(check_deletion)],
    )
    lead_only_who_looks(app)
    install_error_handlers(app, refusal_page)
    app.add_middleware(PagePersonMiddleware)
    app.add_middleware(RequestIdMiddleware, on_error=answer_unexpected)
    exporters.install(app, get_settings())
    audit.install()
    app.add_exception_handler(TwoFactorRequired, two_factor_first)

    app.state.templates = TEMPLATES
    app.mount("/static/dist", PackageFiles(directory=assets.DIST), name="dist")
    app.mount("/static", PackageFiles(directory=assets.STATIC), name="static")
    app.state.max_content_length = get_settings().max_upload_bytes
    app.state.secret_key = SECRET_KEY
    os.makedirs(PROJECTS_FOLDER, exist_ok=True)
    _add_routes(app)
    app_instance = app  # only a whole one: a plugin's setup may have failed
    return app


def _add_routes(app: FastAPI) -> None:
    plugins = load_plugins()
    app.state.plugins = plugins
    # Plugin routers first: FastAPI matches in declaration order, and a
    # plugin's literal path must win over a core catch-all.
    for router, options in plugins.routers:
        app.include_router(router, **options)
    app.include_router(v1_router)
    app.include_router(auth_router)
    app.include_router(dashboard_router)
    app.include_router(editor_router)
    app.include_router(pages_router)
    for setup in plugins.app_setup:
        setup(app)
    app.include_router(entry_router)
    app.include_router(files_router)  # a catch-all


def refusal_page(request: Request, status_code: int, detail: str) -> Response:
    """Why an address that a person opened shows nothing, with a way back."""
    headings = {403: "You cannot open this", 404: "Nothing is here"}
    context = {"heading": headings.get(status_code, "This did not work"), "detail": detail}
    return TEMPLATES.TemplateResponse(request, "refused.html", context, status_code=status_code)


async def two_factor_first(request: Request, exc: Exception) -> Response:
    """A page sends the browser to set up two-step sign-in; the API answers 403 as usual."""
    if not isinstance(exc, TwoFactorRequired):
        raise exc
    if request.url.path.startswith("/api/"):
        return error_response(request, exc.status_code, exc.as_payload())
    return RedirectResponse(
        url=f"/settings/security?flash=error&message={quote(exc.detail)}",
        status_code=status.HTTP_303_SEE_OTHER,
    )
