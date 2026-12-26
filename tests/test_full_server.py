"""While slow requests hold every thread, what tells that the server lives, or ends something, still answers."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterator

import httpx
import pytest
from anyio import to_thread

import visiofirm
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.engine import CONNECTIONS
from visiofirm.services.jobs import Job, JobHandle

PASSWORD = "pw-long-enough"
Ask = Callable[[httpx.AsyncClient, Job], Awaitable[httpx.Response]]
WITHIN = 3.0


@pytest.fixture(scope="module", autouse=True)
def person() -> Iterator[None]:
    init_db()
    create_user("Full", "House", "fullhouse", "full@house.test", PASSWORD, "acme")
    yield


async def _health(asked: httpx.AsyncClient, _: Job) -> httpx.Response:
    return await asked.get("/api/v1/health")


async def _follow(asked: httpx.AsyncClient, job: Job) -> httpx.Response:
    return await asked.get(f"/api/v1/jobs/{job.id}")


async def _cancel(asked: httpx.AsyncClient, job: Job) -> httpx.Response:
    return await asked.delete(f"/api/v1/jobs/{job.id}")


async def _sign_out(asked: httpx.AsyncClient, _: Job) -> httpx.Response:
    return await asked.get("/auth/logout")


async def _sign_in(asked: httpx.AsyncClient, _: Job) -> httpx.Response:
    return await asked.get("/auth/login")


async def _script(asked: httpx.AsyncClient, _: Job) -> httpx.Response:
    return await asked.get("/static/css/admin.css")


async def _picture(asked: httpx.AsyncClient, _: Job) -> httpx.Response:
    return await asked.get("/static/img/brand/vf-180.png")


async def _while_full(ask: Ask) -> httpx.Response:
    app = visiofirm.create_app()
    transport = httpx.ASGITransport(app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        signed_in = await client.post("/auth/login", data={"identifier": "fullhouse", "password": PASSWORD})
        assert signed_in.status_code == 303
        found = get_user_by_username("fullhouse")
        assert found is not None

        def wait(handle: JobHandle) -> None:
            while not handle.cancelled:
                time.sleep(0.01)

        with acting_as(Actor(user_id=found.id)):
            job = app.state.jobs.submit("bulk", "full", wait)
        threads = to_thread.current_default_thread_limiter()
        for number in range(int(threads.total_tokens)):
            threads.acquire_on_behalf_of_nowait(number)
        try:
            return await asyncio.wait_for(ask(client, job), WITHIN)
        finally:
            for number in range(int(threads.total_tokens)):
                threads.release_on_behalf_of(number)
            app.state.jobs.cancel(job.id)


@pytest.mark.parametrize(
    ("ask", "status"),
    [
        (_health, 200),
        (_follow, 200),
        (_cancel, 200),
        (_sign_out, 303),
        (_sign_in, 200),
        (_script, 200),
        (_picture, 200),
    ],
)
def test_it_answers_while_every_thread_is_taken(ask: Ask, status: int) -> None:
    assert asyncio.run(_while_full(ask)).status_code == status


def test_slow_requests_leave_the_database_some_connections() -> None:
    async def threads() -> float:
        app = visiofirm.create_app()
        async with app.router.lifespan_context(app):
            return to_thread.current_default_thread_limiter().total_tokens

    assert asyncio.run(threads()) < CONNECTIONS
