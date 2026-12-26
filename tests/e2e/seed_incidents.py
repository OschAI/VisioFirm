"""Incidents for the Incidents session: a database error on a save, with the browser's breadcrumbs,
a background job that ran out of memory, and the assistant's model provider timing out.

Each goes through the code that files it in a real run (a transaction, the job backend, the
recorder), so the page shows what an administrator would see. Breadcrumbs are synthetic.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from visiofirm.accounts.user import get_user_by_username
from visiofirm.config import get_settings
from visiofirm.db import projects
from visiofirm.db.legacy_files import transaction
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.schemas.incidents import Crumb


def _save_annotations() -> None:
    """A write through VisioFirm's own transaction helper, on a table that is not there."""
    with transaction(get_settings().tmp_dir / "e2e-incidents.db") as conn:
        conn.execute("UPDATE annotation_lock SET held = 1")


def seed_incidents(app: FastAPI, project: str) -> None:
    project_id = projects.id_of(project)
    user = get_user_by_username("pwuser").id
    now = datetime.now(UTC)
    crumbs = [
        Crumb(
            ts=now - timedelta(seconds=13),
            kind="api",
            message="GET /api/v1/projects/{name}/images",
            status=200,
            ms=38,
        ),
        Crumb(ts=now - timedelta(seconds=5), kind="action", message="edit: moved 2 boxes, relabelled 1"),
        Crumb(ts=now - timedelta(seconds=4), kind="action", message="job preannotate writing 48 images"),
        Crumb(
            ts=now,
            kind="api",
            message="PUT /api/v1/projects/{name}/images/{filename}/annotations",
            status=500,
            ms=5020,
        ),
    ]
    route = "/api/v1/projects/{name}/images/{filename}/annotations"
    for n in range(3):
        try:
            _save_annotations()
        except Exception as exc:  # noqa: BLE001 - the error is what is being filed
            record_exception(
                "server",
                exc,
                culprit=f"PUT {route}",
                where=Where(
                    request_id=f"e2e-save-{n:04d}",
                    user_id=user,
                    project_id=project_id,
                    route=route,
                    method="PUT",
                    status=500,
                    duration_ms=5020,
                    user_agent="Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0",
                    context={"channel": "session"},
                    breadcrumbs=crumbs,
                ),
            )

    def out_of_memory(_handle: object) -> None:
        raise MemoryError("CUDA out of memory. Tried to allocate 1.20 GiB")

    job = app.state.jobs.submit("preannotate", "e2e-incidents", out_of_memory)
    for _ in range(100):
        if job.state.is_final:
            break
        time.sleep(0.05)

    try:
        raise TimeoutError('LLM provider "local-vllm" did not answer in 30 s')
    except TimeoutError as exc:
        record_exception(
            "agent", exc, culprit="assistant", where=Where(user_id=user, context={"channel": "session"})
        )
