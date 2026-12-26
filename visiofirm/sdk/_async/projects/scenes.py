"""Depth and three dimensions: depth maps, cameras, 3D boxes and 3D scenes."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from visiofirm.domain import SceneUp, UpAxis
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.annotations import Box3DIn
from visiofirm.schemas.scenes import CameraOut, DepthModelOut, DepthOut, SceneOut
from visiofirm.sdk._async.jobs import AsyncJob
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._shared import until
from visiofirm.sdk.clouds import PointCloud, image_cloud, scene_cloud
from visiofirm.sdk.models import many, one


class AsyncSceneCalls(AsyncProjectCalls):
    """Depth and three dimensions: depth maps, cameras, 3D boxes and 3D scenes."""

    async def depth(
        self, filename: str, *, model: str | None = None, refresh: bool = False, device: str = "auto"
    ) -> DepthOut:
        """Estimate (or read the cached) depth map of an image."""
        body: dict[str, JsonValue] = {"refresh": refresh, "device": device}
        if model:
            body["model"] = model
        return one(
            DepthOut,
            await self.client._call(
                "POST", "/projects/{name}/images/{filename}/depth", self._path(filename=filename), json=body
            ),
        )

    async def cached_depth(self, filename: str) -> DepthOut:
        """The depth map already estimated for an image, without running a model; NotFound if none."""
        return one(
            DepthOut,
            await self.client._call(
                "GET", "/projects/{name}/images/{filename}/depth", self._path(filename=filename)
            ),
        )

    async def depth_preview(self, filename: str) -> bytes:
        """An image's depth map as a coloured PNG; NotFound until :meth:`depth` estimated it."""
        found = await self.client._call(
            "GET", "/projects/{name}/images/{filename}/depth/preview", self._path(filename=filename)
        )
        return found if isinstance(found, bytes) else b""

    async def point_cloud(
        self, filename: str, *, stride: int = 2, hfov: float | None = None, max_depth: float | None = None
    ) -> PointCloud:
        """An image's depth map as coloured points, every ``stride``-th pixel, in metres."""
        params = {"stride": stride, "hfov": hfov, "max_depth": max_depth}
        found = await self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/pointcloud",
            self._path(filename=filename),
            params=params,
        )
        return image_cloud(found if isinstance(found, bytes) else b"")

    async def estimate_depths(
        self, *, model: str | None = None, refresh: bool = False, device: str = "auto"
    ) -> AsyncJob:
        """Estimate the depth of every image as a background job."""
        body: dict[str, JsonValue] = {"refresh": refresh, "device": device}
        if model:
            body["model"] = model
        return self._job(await self.client._call("POST", "/projects/{name}/depth", self._path(), json=body))

    async def depth_models(self) -> list[DepthModelOut]:
        """The depth models this server can run, and which is the default."""
        return many(
            DepthModelOut, await self.client._call("GET", "/projects/{name}/depth/models", self._path())
        )

    async def camera(self, filename: str, *, hfov: float | None = None) -> CameraOut:
        """The image's camera: focal length and principal point, from its depth map, or from
        ``hfov``, its horizontal field of view in degrees."""
        return one(
            CameraOut,
            await self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/camera",
                self._path(filename=filename),
                params={"hfov": hfov},
            ),
        )

    async def lift_box3d(
        self,
        filename: str,
        bbox: tuple[float, float, float, float],
        *,
        polygon: Sequence[tuple[float, float]] | None = None,
        model: str | None = None,
        device: str = "auto",
    ) -> Box3DIn:
        """A metric 3D box standing in the 2D box ``(x, y, w, h)``, fitted to ``polygon`` when given."""
        x, y, width, height = bbox
        body: dict[str, JsonValue] = {
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "polygon": [list(p) for p in polygon] if polygon else None,
            "model": model,
            "device": device,
        }
        return one(
            Box3DIn,
            await self.client._call(
                "POST", "/projects/{name}/images/{filename}/box3d", self._path(filename=filename), json=body
            ),
        )

    async def scene(self, filename: str, *, timeout: float = 600.0, poll: float = 1.0) -> SceneOut:
        """A 3D scene once it is converted: its points, bounds, and the up its view stands on.

        A scene is converted in the background after it is imported; this
        waits for that, and raises with the reason when the file could not be read.
        """
        deadline = time.monotonic() + timeout
        while True:
            info = one(
                SceneOut,
                await self.client._call(
                    "GET", "/projects/{name}/scenes/{filename}", self._path(filename=filename)
                ),
            )
            if info.ready:
                return info
            if info.error:
                raise ValidationFailed(info.error, scene=filename)
            if time.monotonic() > deadline:
                raise TimeoutError(f"{filename} was not converted within {timeout}s")
            await self.client._pause(until(deadline, poll))

    async def scene_points(self, filename: str) -> PointCloud:
        """Every point of a converted 3D scene, and a mesh's triangles, in the file's coordinates."""
        found = await self.client._call(
            "GET", "/projects/{name}/scenes/{filename}/data", self._path(filename=filename)
        )
        return scene_cloud(found if isinstance(found, bytes) else b"", filename)

    async def convert_scene(self, filename: str, *, up: UpAxis = "auto") -> AsyncJob:
        """Convert a scene again, e.g. after it failed, levelled on another ``up`` axis."""
        return self._job(
            await self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/convert",
                self._path(filename=filename),
                json={"up_axis": up},
            )
        )

    async def click_box(self, filename: str, point: tuple[float, float, float]) -> Box3DIn:
        """The box one click at ``point``, in the scene file's coordinates, makes round the object there."""
        return one(
            Box3DIn,
            await self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/click-box",
                self._path(filename=filename),
                json={"point": list(point)},
            ),
        )

    async def fit_box(self, filename: str, box3d: Mapping[str, float] | Box3DIn) -> Box3DIn:
        """``box3d`` shrunk or grown to the scene's points inside it, keeping its orientation."""
        body: JsonValue = box3d.model_dump() if isinstance(box3d, Box3DIn) else dict(box3d)
        return one(
            Box3DIn,
            await self.client._call(
                "POST", "/projects/{name}/scenes/{filename}/fit-box", self._path(filename=filename), json=body
            ),
        )

    async def set_scene_up(self, filename: str, up: SceneUp) -> SceneOut:
        """Stand the scene's view on a file axis, on its floor again (``auto``), or ``flip`` it.

        Only the view turns: its points and boxes keep their coordinates.
        """
        return one(
            SceneOut,
            await self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/up",
                self._path(filename=filename),
                json={"up": up},
            ),
        )
