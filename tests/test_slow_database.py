"""While the database is slow for one, the server still answers the others."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import Engine, event

import visiofirm
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

DELAY = 0.2


@pytest.fixture()
def key() -> str:
    init_db()
    create_user("Slow", "Reader", "slowreader", "slow@reader.test", "pw-long-enough", "acme")
    found = get_user_by_username("slowreader")
    assert found is not None
    return generate_api_key(found.id)


@pytest.fixture()
def slow_database(key: str) -> Iterator[None]:
    def wait(*_: object) -> None:
        time.sleep(DELAY)

    event.listen(Engine, "before_cursor_execute", wait)
    yield
    event.remove(Engine, "before_cursor_execute", wait)


async def _longest_wait(asked: httpx.AsyncClient, headers: dict[str, str]) -> tuple[int, float]:
    """The answer's status, and how long the event loop did nothing else meanwhile."""
    request = asyncio.ensure_future(asked.get("/api/v1/me/preferences", headers=headers))
    longest, last = 0.0, time.monotonic()
    while not request.done():
        await asyncio.sleep(0.005)
        longest, last = max(longest, time.monotonic() - last), time.monotonic()
    return request.result().status_code, longest


@pytest.mark.usefixtures("slow_database")
def test_a_slow_database_holds_up_nobody_else(key: str) -> None:
    async def ask() -> tuple[int, float]:
        transport = httpx.ASGITransport(visiofirm.create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await _longest_wait(client, {"Authorization": f"Bearer {key}"})

    status, longest = asyncio.run(ask())
    assert status == 200
    assert longest < DELAY, f"the event loop stood still for {longest:.2f} s"
