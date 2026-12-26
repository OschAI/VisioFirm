"""A project's images: listing, counting and drawing them, and changes of many at once."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from pydantic import JsonValue

from visiofirm.schemas.assists import SimilarImage
from visiofirm.schemas.base import Deleted
from visiofirm.schemas.images import GridView, ImageCountsOut, ImagePosition
from visiofirm.sdk._async.jobs import AsyncJob
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._async.records import AsyncImage, AsyncImagePage
from visiofirm.sdk._http import Json, Query
from visiofirm.sdk._shared import PAGE_SIZE, UNSET, Filters, Order, Unset, bulk_body, where_of
from visiofirm.sdk.models import many, one
from visiofirm.sdk.pages import AsyncPage


class AsyncImageCalls(AsyncProjectCalls):
    """A project's images: listing, counting and drawing them, and changes of many at once."""

    def images(
        self,
        where: Filters | None = None,
        *,
        order: Order | None = None,
        columns: Iterable[str] | None = None,
        annotated: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
        page_size: int = PAGE_SIZE,
    ) -> AsyncPage[AsyncImage]:
        """The project's images, fetched lazily a page at a time as you iterate.

        ``where`` narrows them like the image browser's filters
        (``{"status": "done", "has_class": "car"}``); ``order`` is ``id``
        (upload order) or ``name``, reversed with a leading ``-``; without one
        a similarity rule gives the best match first, else ``id``. ``len()``
        counts on the server; ``.first()`` and ``.list(n)`` fetch only what
        they return.
        """
        filters = where_of(where, annotated)
        if columns is not None:
            filters["columns"] = ",".join(columns)

        async def fetch(after: str | None, skip: int, size: int) -> tuple[list[AsyncImage], str | None]:
            params = {**filters, "order": order, "after": after, "offset": skip, "limit": size}
            found = await self.client._call(
                "GET", "/projects/{name}/images/page", self._path(), params=params
            )
            page = AsyncImagePage.model_validate(found, extra="allow")
            return [image.bind(self._whole) for image in page.items], page.next_cursor

        async def count() -> int:
            found = await self.image_counts(where, annotated=annotated)
            return found.matching

        return AsyncPage(
            fetch,
            count,
            limit=limit or None,  # 1.6 spelled "all of them" limit=0
            offset=offset,
            size=page_size,
        )

    async def image_counts(
        self, where: Filters | None = None, *, annotated: bool | None = None
    ) -> ImageCountsOut:
        """Totals by status, and how many images ``where`` matches."""
        params = where_of(where, annotated)
        return one(
            ImageCountsOut,
            await self.client._call("GET", "/projects/{name}/images/counts", self._path(), params=params),
        )

    async def image_position(
        self, filename: str, where: Filters | None = None, *, order: Order | None = None
    ) -> int | None:
        """Where an image stands, from 0, among those ``where`` matches in ``order``; None if it is not one."""
        params = {**where_of(where, None), "filename": filename, "order": order}
        found = await self.client._call(
            "GET", "/projects/{name}/images/position", self._path(), params=params
        )
        return one(ImagePosition, found).index

    async def grid_view(self) -> GridView:
        """Your own layout of this project's image browser: columns, cards per row, filter and sort."""
        return one(GridView, await self.client._call("GET", "/projects/{name}/grid-view", self._path()))

    async def set_grid_view(
        self,
        *,
        columns: Iterable[str] | Unset = UNSET,
        per_row: int | None | Unset = UNSET,
        filter: Mapping[str, JsonValue] | None | Unset = UNSET,
        sort: str | None | Unset = UNSET,
    ) -> GridView:
        """Change your layout of the image browser; what is left out stays, ``[]`` or ``None`` is the default."""
        body: dict[str, JsonValue] = {}
        if not isinstance(columns, Unset):
            body["columns"] = list(columns)
        if not isinstance(per_row, Unset):
            body["per_row"] = per_row
        if not isinstance(filter, Unset):
            body["filter"] = dict(filter) if filter is not None else None
        if not isinstance(sort, Unset):
            body["sort"] = sort
        return one(
            GridView, await self.client._call("PUT", "/projects/{name}/grid-view", self._path(), json=body)
        )

    async def bulk(
        self,
        action: str,
        *,
        images: Iterable[str] | None = None,
        filter: Mapping[str, JsonValue] | None = None,
        **params: JsonValue,
    ) -> AsyncJob:
        """Start a background job over selected ``images`` or every image the structured ``filter`` matches.

        ``action`` is assign, status, accept_predictions, discard_predictions, split, tag, flag,
        export or delete; the action's arguments are keywords: ``to``, ``kind``, ``split_evenly``,
        ``stage``, ``min_confidence``, ``split``, ``field``, ``value``, ``mode``, ``reason``,
        ``format``... Returns the job; ``job.wait(progress=True)`` returns its final status.
        """
        body = bulk_body(action, images=images, filter_spec=filter, params=params)
        return self._job(
            await self.client._call("POST", "/projects/{name}/images/bulk", self._path(), json=body)
        )

    async def sample(
        self, n: int, *, where: Filters | None = None, seed: int | None = None
    ) -> list[AsyncImage]:
        """``n`` images drawn at random from those ``where`` matches; the same ``seed`` draws the same ones."""
        params = {**where_of(where, None), "random": n, "seed": seed}
        found = await self.client._call("GET", "/projects/{name}/images", self._path(), params=params)
        return [image.bind(self._whole) for image in many(AsyncImage, found)]

    async def render(
        self,
        filename: str,
        *,
        overlay: str = "both",
        max_side: int = 1024,
        crop: Sequence[float] | None = None,
        numbered: bool = True,
        ref: str | None = None,
    ) -> bytes:
        """The image as JPEG with its annotations drawn and numbered, as an agent sees it.
        ``crop`` is ``(x, y, width, height)``; ``ref`` draws a branch, tag or commit."""
        params: Query = {
            "overlay": overlay,
            "max_side": max_side,
            "crop": ",".join(map(str, crop)) if crop else None,
            "numbered": numbered,
            "ref": ref,
        }
        found = await self.client._call(
            "GET", "/projects/{name}/images/{filename}/render", self._path(filename=filename), params=params
        )
        return found if isinstance(found, bytes) else b""

    async def thumbnail(self, filename: str) -> bytes:
        """The image's small WebP preview, at most 256 pixels a side; one empty pixel while a 3D scene is converted."""
        found = await self.client._call(
            "GET", "/projects/{name}/images/{filename}/thumbnail", self._path(filename=filename)
        )
        return found if isinstance(found, bytes) else b""

    async def delete_images(self, filenames: Iterable[str], *, dry_run: bool = False) -> Deleted:
        """Delete images with their annotations, for good; ``dry_run`` counts them."""
        body: dict[str, Json] = {"images": list(filenames), "dry_run": dry_run}
        return one(
            Deleted, await self.client._call("DELETE", "/projects/{name}/images", self._path(), json=body)
        )

    async def build_similarity_index(self) -> AsyncJob:
        """Compute CLIP embeddings for every image, for :meth:`similar`."""
        return self._job(await self.client._call("POST", "/projects/{name}/similarity/index", self._path()))

    async def similar(
        self, *, image: str | None = None, text: str | None = None, k: int = 10
    ) -> list[SimilarImage]:
        """Images like ``image``, or matching ``text`` ("a forklift carrying pallets")."""
        body = {"image": image, "text": text, "k": k}
        return many(
            SimilarImage,
            await self.client._call("POST", "/projects/{name}/similarity/search", self._path(), json=body),
        )

    def items(
        self,
        where: Filters | None = None,
        *,
        order: Order | None = None,
        columns: Iterable[str] | None = None,
        annotated: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
        page_size: int = PAGE_SIZE,
    ) -> AsyncPage[AsyncImage]:
        """The project's images with custom column filters and sorting::

            project.items(where={"col.pedestrians__gte": 2}, order="-col:vehicles")

        On a video project these are frames; what is answered and stored per
        item belongs to the videos, which :meth:`videos` lists.
        """
        return self.images(
            where,
            order=order,
            columns=columns,
            annotated=annotated,
            limit=limit,
            offset=offset,
            page_size=page_size,
        )
