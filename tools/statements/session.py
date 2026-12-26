"""An install with a few people in it, driven through the API, the command line and Python."""

from __future__ import annotations

import contextlib
import contextvars
import io
import os
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Executor, Future
from contextlib import contextmanager
from pathlib import Path
from typing import ParamSpec, TypeVar

import httpx
from fastapi.testclient import TestClient

import visiofirm
from tools.statements.recorder import Recorder
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.cli import main as command_line
from visiofirm.config import get_settings
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import metadata
from visiofirm.sdk._sync.transport import Transport
from visiofirm.services.local_jobs import InProcessJobs

PEOPLE = {"ada": "Owner", "ben": "Editor", "cyd": "Viewer"}
P = ParamSpec("P")
T = TypeVar("T")


class _Later(Executor):
    """Keeps the jobs until the response is out, then runs them one after the other in this thread."""

    def __init__(self) -> None:
        self.waiting: list[Callable[[], object]] = []

    def submit(self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        self.waiting.append(lambda: contextvars.Context().run(fn, *args, **kwargs))
        return Future()

    def run(self) -> None:
        while self.waiting:
            self.waiting.pop(0)()


class _Jobs(InProcessJobs):
    def __init__(self, later: _Later) -> None:
        super().__init__(max_workers=1)
        self._pool.shutdown()
        self._pool = later


class Session:
    """Runs named steps and keeps what each asked of the database."""

    def __init__(self) -> None:
        init_db()
        self.folder = get_settings().cache_dir
        self.steps: list[tuple[str, list[str]]] = []
        self.recorder = Recorder(get_engine(), list(metadata.tables.values()))
        self.keys: dict[str, str] = {}
        for name, last in PEOPLE.items():
            create_user(name.title(), last, name, f"{name}@test.local", "correct horse", "Field Lab")
            account = get_user_by_username(name)
            assert account is not None
            self.keys[name] = generate_api_key(account.id)
        self._later = _Later()
        app = visiofirm.create_app()
        self._jobs = _Jobs(self._later)
        app.state.settings, app.state.jobs = get_settings(), self._jobs
        # Without the app's lifespan: its webhook sender would read the database whenever it woke.
        self._app = TestClient(app)
        self.client = self._connection("http://testserver", {})
        self._commands_stay_in_this_process()

    def _connection(self, url: str, headers: Mapping[str, str]) -> httpx.Client:
        """A client whose requests the app answers here, without a socket."""

        def answer(request: httpx.Request) -> httpx.Response:
            sent = self._app.request(
                request.method, str(request.url), headers=dict(request.headers), content=request.read()
            )
            return httpx.Response(sent.status_code, headers=dict(sent.headers), content=sent.content)

        return httpx.Client(base_url=url, headers=headers, transport=httpx.MockTransport(answer))

    def _commands_stay_in_this_process(self) -> None:
        connection = self._connection
        Transport._connection = lambda client: connection(client.base_url, client._headers)
        os.environ["VISIOFIRM_URL"] = "http://testserver"
        os.environ["VISIOFIRM_CREDENTIALS"] = str(get_settings().cache_dir / "credentials.json")

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        """What the block and the jobs it starts ask, under ``name``: what a person does, not how."""
        with self.recorder.step() as lines:
            yield
            self._later.run()
        self._failed_jobs()
        self.steps.append((name, lines))

    def ask(
        self,
        method: str,
        path: str,
        *,
        who: str = "ada",
        json: object = None,
        params: dict[str, object] | None = None,
        files: list[tuple[str, tuple[str, bytes]]] | None = None,
        data: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
        refused: int = 0,
    ) -> httpx.Response:
        """One request, which has to be answered as expected."""
        signed = {"Authorization": f"Bearer {self.keys[who]}", **(headers or {})}
        answer = self.client.request(
            method, f"/api/v1{path}", headers=signed, json=json, params=params, files=files, data=data
        )
        expected = answer.status_code == refused if refused else answer.is_success
        if not expected:
            raise AssertionError(f"{method} {path}: {answer.status_code} {answer.text[:600]}")
        return answer

    def _failed_jobs(self) -> None:
        for job in self._jobs._jobs.values():
            if job.state == "failed":
                raise AssertionError(f"{job.kind}: {job.detail} ({job.incident})")

    def command(self, *argv: str, who: str = "ada") -> str:
        """Run ``visiofirm`` with these arguments and give what it printed."""
        os.environ["VISIOFIRM_API_KEY"] = self.keys[who]
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            status = command_line(list(argv))
        if status:
            raise AssertionError(f"visiofirm {' '.join(argv)}: {said.getvalue()[-600:]}")
        return said.getvalue()

    def tool(
        self, name: str, /, *, headers: dict[str, str] | None = None, **arguments: object
    ) -> httpx.Response:
        """What an assistant does: one call of a tool."""
        return self.ask("POST", f"/agent/tools/{name}", json={"arguments": arguments}, headers=headers)


def project_folder(name: str) -> Path:
    return get_settings().projects_dir / name


def opened(name: str) -> ProjectRepository:
    return ProjectRepository.open(project_folder(name))
