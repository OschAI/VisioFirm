"""Lazy, cursor-paged listings: nothing is fetched until you iterate.

The server hands back a cursor with each page, so the millionth item costs
what the first does. ``len()`` asks the server to count instead of fetching.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from itertools import islice
from typing import TYPE_CHECKING, Generic, Self, TypeVar, overload

T = TypeVar("T")
if TYPE_CHECKING:
    Slice = slice[int | None, int | None, int | None]
else:
    Slice = slice  # takes no arguments at run time before Python 3.14

# (cursor, offset, limit) -> (items, the next page's cursor or None on the last)
Fetch = Callable[[str | None, int, int], tuple[list[T], str | None]]
AsyncFetch = Callable[[str | None, int, int], Awaitable[tuple[list[T], str | None]]]


class _Window:
    """Which slice of the whole listing a page iterator walks: ``offset`` items in, ``limit`` long."""

    def __init__(self, *, limit: int | None, offset: int, size: int) -> None:
        self.limit = limit
        self.offset = offset
        self.size = size

    def narrowed(self, n: int | None, skip: int = 0) -> tuple[int | None, int]:
        """The window of at most ``n`` items, ``skip`` items further in."""
        left = None if self.limit is None else max(0, self.limit - skip)
        limit = left if n is None else min(n, n if left is None else left)
        return limit, self.offset + skip

    def length(self, total: int) -> int:
        left = max(0, total - self.offset)
        return left if self.limit is None else min(left, self.limit)


class Page(Generic[T]):
    """Iterate it, or take ``.first()``, ``.list(n)``, ``len()``; ``page[:10]`` works too."""

    def __init__(
        self,
        fetch: Fetch[T],
        count: Callable[[], int],
        *,
        limit: int | None = None,
        offset: int = 0,
        size: int,
    ) -> None:
        self._fetch, self._count = fetch, count
        self._window = _Window(limit=limit, offset=offset, size=size)

    def __iter__(self) -> Iterator[T]:
        cursor, offset = None, self._window.offset
        left = self._window.limit
        while left is None or left > 0:
            step = self._window.size if left is None else min(self._window.size, left)
            items, cursor = self._fetch(cursor, offset, step)
            yield from items
            if left is not None:
                left -= len(items)
            if cursor is None or not items:
                return
            offset = 0

    def _narrowed(self, n: int | None, skip: int = 0) -> Self:
        limit, offset = self._window.narrowed(n, skip)
        return type(self)(self._fetch, self._count, limit=limit, offset=offset, size=self._window.size)

    def first(self) -> T | None:
        return next(iter(self._narrowed(1)), None)

    def __len__(self) -> int:
        return self._window.length(self._count())

    def __bool__(self) -> bool:
        return self.first() is not None

    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: Slice) -> list[T]: ...
    def __getitem__(self, index: int | Slice) -> T | list[T]:
        """``page[i]`` and ``page[i:j]`` fetch from where they start; a negative index counts first."""
        if isinstance(index, slice):
            if _negative(index) or (index.step or 1) < 0:
                return self.list()[index]
            start = index.start or 0
            span = None if index.stop is None else max(0, index.stop - start)
            return [*islice(iter(self._narrowed(span, start)), 0, None, index.step)]
        if index < 0:
            index += len(self)
        found = self._narrowed(1, index).first() if index >= 0 else None
        if found is None:
            raise IndexError(index)
        return found

    def list(self, n: int | None = None) -> list[T]:
        """Everything, or the first ``n``, fetched in as few pages as that takes."""
        return [*iter(self._narrowed(n))]  # iter(): list() of the page itself would count first


def _negative(index: Slice) -> bool:
    return any(bound is not None and bound < 0 for bound in (index.start, index.stop))


class AsyncPage(Generic[T]):
    """``async for`` over it, or ``await .first()``, ``.list(n)``, ``.count()``."""

    def __init__(
        self,
        fetch: AsyncFetch[T],
        count: Callable[[], Awaitable[int]],
        *,
        limit: int | None = None,
        offset: int = 0,
        size: int,
    ) -> None:
        self._fetch, self._count = fetch, count
        self._window = _Window(limit=limit, offset=offset, size=size)

    async def __aiter__(self) -> AsyncIterator[T]:
        cursor, offset = None, self._window.offset
        left = self._window.limit
        while left is None or left > 0:
            step = self._window.size if left is None else min(self._window.size, left)
            items, cursor = await self._fetch(cursor, offset, step)
            for item in items:
                yield item
            if left is not None:
                left -= len(items)
            if cursor is None or not items:
                return
            offset = 0

    def _narrowed(self, n: int | None) -> Self:
        limit, offset = self._window.narrowed(n)
        return type(self)(self._fetch, self._count, limit=limit, offset=offset, size=self._window.size)

    async def first(self) -> T | None:
        async for item in self._narrowed(1):
            return item
        return None

    async def list(self, n: int | None = None) -> list[T]:
        return [item async for item in self._narrowed(n)]

    async def count(self) -> int:
        return self._window.length(await self._count())
