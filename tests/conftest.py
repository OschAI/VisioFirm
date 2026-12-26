"""Test fixtures.

The cache directory is redirected before anything imports ``visiofirm``:
``get_settings`` is cached for the process lifetime, so a later override would
not take effect and the suite would write into the developer's real projects.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

_CACHE = Path(tempfile.mkdtemp(prefix="visiofirm-tests-"))
os.environ["VISIOFIRM_CACHE_DIR"] = str(_CACHE)
# As the server does: Ultralytics would install what it finds missing, from the internet.
os.environ["YOLO_AUTOINSTALL"] = "false"
# No test fetches a model: some take gigabytes, and a job left loading one holds up the tests after it.
# One that needs a real model is skipped where it is not cached (``cached_models.py``).
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["YOLO_OFFLINE"] = "true"

# Model weights are hundreds of megabytes and identical between runs, so they
# live outside the throwaway cache.
_WEIGHTS = Path(
    os.environ.get("VISIOFIRM_TEST_WEIGHTS") or Path(tempfile.gettempdir()) / "visiofirm-test-weights"
)
_WEIGHTS.mkdir(parents=True, exist_ok=True)
(_CACHE / "weights").symlink_to(_WEIGHTS, target_is_directory=True)


@atexit.register
def _remove_cache() -> None:
    """Take the throwaway cache with us; the weights symlink is not followed."""
    shutil.rmtree(_CACHE, ignore_errors=True)


import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402

# Test workers each have their own SQLite file in their own cache, but would share
# the one PostgreSQL database, so each gets a database of its own.
_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
_SHARED_URL = os.environ.get("VISIOFIRM_DATABASE_URL", "")


def _on_shared_server(*statements: str) -> None:
    server = sa.create_engine(_SHARED_URL, isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)
    server.dispose()


if _WORKER and _SHARED_URL.startswith("postgresql"):
    _url = sa.make_url(_SHARED_URL)
    _database = f"{_url.database}_{_WORKER}"
    _DROP = f'DROP DATABASE IF EXISTS "{_database}" WITH (FORCE)'
    _on_shared_server(_DROP, f'CREATE DATABASE "{_database}"')
    os.environ["VISIOFIRM_DATABASE_URL"] = _url.set(database=_database).render_as_string(hide_password=False)

    def pytest_unconfigure() -> None:
        _on_shared_server(_DROP)


@pytest.fixture(scope="session")
def cache_dir() -> Path:
    return _CACHE


def ensure_organisation() -> int:
    """An organisation id for tests that build projects without the API.

    Projects are owned, so creating one needs somewhere to put it. The web
    layer resolves that from the signed-in account; a unit test has none, so
    this makes the install's first account and workspace on demand.
    """
    from visiofirm.accounts.user import create_user
    from visiofirm.db.organisations import get_organisation_store
    from visiofirm.db.schema import migrate
    from visiofirm.db.users import get_account_store

    migrate()
    accounts = get_account_store().users()
    if not accounts:
        create_user("Fixture", "User", "fixture", "fixture@test.local", "pw", "acme")
        accounts = get_account_store().users()
    owner = accounts[0]
    return get_organisation_store().personal_organisation(owner.id, owner.username).org_id


@pytest.fixture(autouse=True)
def _no_models_left():
    """A model is kept for a while after its last use, which may be another test's."""
    yield
    from visiofirm.inference.loaded import release_all

    release_all()


@pytest.fixture(autouse=True)
def _no_deliveries_left():
    """Webhook deliveries a test leaves pending would be sent, to receivers gone by then, during the next."""
    yield
    from visiofirm.services.webhooks import dispatching

    if dispatching._dispatcher is None:
        return
    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import webhook_delivery

    with transaction() as conn:
        conn.execute(
            webhook_delivery.update()
            .where(webhook_delivery.c.status == "pending")
            .values(status="failed", next_attempt_at=None, error="The test is over")
        )
