"""What the two clients do differently: wait, and work on the disk.

Everything else of the blocking client is written from the async one by ``tools/sync_sdk.py``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Iterator
from functools import partial
from typing import TypeVar

import httpx

T = TypeVar("T")
# What a download reads from the network, and writes to disk, at a time.
BLOCK_BYTES = 1024 * 1024


class Waits:
    """Blocks."""

    @staticmethod
    def pause(seconds: float) -> None:
        time.sleep(seconds)

    @staticmethod
    def on_disk(action: Callable[[], T]) -> T:
        return action()

    @staticmethod
    def sendable(request: httpx.Request) -> httpx.Request:
        return request


class AsyncWaits:
    """Lets the event loop run on, the disk work being on a thread."""

    @staticmethod
    async def pause(seconds: float) -> None:
        await asyncio.sleep(seconds)

    @staticmethod
    async def on_disk(action: Callable[[], T]) -> T:
        """Run disk work on a thread, to its end however often it is cancelled: what cleans up must find
        it finished."""
        work = asyncio.ensure_future(asyncio.to_thread(action))
        cancelled: asyncio.CancelledError | None = None
        while not work.done():
            try:
                await asyncio.wait([work])
            except asyncio.CancelledError as exc:
                cancelled = exc
        if cancelled is not None:
            work.exception()  # looked at, so that asyncio does not report it as lost
            raise cancelled
        return work.result()

    @staticmethod
    def sendable(request: httpx.Request) -> httpx.Request:
        """The request with the open files of its body read on a thread."""
        if isinstance(request.stream, httpx.SyncByteStream):
            request.stream = _FileStream(request.stream)
        return request


class _FileStream(httpx.AsyncByteStream):
    """A multipart body whose open files are read on a thread, a block at a time."""

    def __init__(self, parts: httpx.SyncByteStream) -> None:
        self._parts = parts

    async def __aiter__(self) -> AsyncIterator[bytes]:
        parts = iter(self._parts)
        while block := await AsyncWaits.on_disk(partial(_gathered, parts)):
            yield block


def _gathered(parts: Iterator[bytes]) -> bytes:
    """The next parts of a body, up to a block, so a large one is not a thread switch per 64 kB."""
    block = bytearray()
    for part in parts:
        block += part
        if len(block) >= BLOCK_BYTES:
            break
    return bytes(block)
