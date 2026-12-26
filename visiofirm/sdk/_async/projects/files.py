"""What goes into a project and comes out of it as files."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import overload

from visiofirm.core.portions import chunked
from visiofirm.domain import UpAxis
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.exports import ExportContents
from visiofirm.schemas.projects import ImportResult
from visiofirm.schemas.uploads import RejectedFile, UploadResult
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._http import Json
from visiofirm.sdk._shared import Progress, export_body, images_under, listed, naming_upload, progress_of
from visiofirm.sdk.models import Uploaded, one


class AsyncFileCalls(AsyncProjectCalls):
    """What goes into a project and comes out of it as files."""

    async def download_images(
        self, to: str | Path, *, images: Iterable[str] | None = None, progress: Progress = False
    ) -> Path:
        """The original image files as one zip at ``to``: ``images``, or every image."""
        names = (
            list(images) if images is not None else [image.filename async for image in self._whole.images()]
        )
        if not names:
            raise ValidationFailed("The project has no images to download", project=self.name)
        return await self.client._download(
            "POST",
            "/projects/{name}/images/archive",
            self._path(),
            to=to,
            json={"images": names},
            progress=progress,
        )

    async def upload(
        self, source: str | Path, *, batch_size: int = 25, progress: Progress = False
    ) -> Uploaded:
        """Upload a single image, or every image in a directory tree.

        ``reasons`` says why any was refused. For other files, or to resume, use :meth:`import_files`.
        """
        files = await self.client._on_disk(lambda: images_under(Path(source)))
        added = rejected = 0
        reasons: list[RejectedFile] = []
        with progress_of(progress, len(files), "images", unit="image") as advance:
            for batch in chunked(files, batch_size):
                async with self.client._opened("files", batch) as parts:
                    found = await self.client._call(
                        "POST", "/projects/{name}/images", self._path(), files=parts
                    )
                result = one(UploadResult, found)
                added += result.added
                rejected += len(result.rejected)
                reasons += result.reasons
                advance(len(batch))
        return Uploaded(added=added, rejected=rejected, total=len(files), reasons=reasons)

    async def import_upload(
        self, upload_id: str, *, target_fps: float = 5.0, up_axis: UpAxis = "auto"
    ) -> ImportResult:
        """Add what :meth:`AsyncClient.upload` staged: media, archives, and annotation files for them."""
        body: dict[str, Json] = {"upload_id": upload_id, "target_fps": target_fps, "up_axis": up_axis}
        return one(
            ImportResult, await self.client._call("POST", "/projects/{name}/imports", self._path(), json=body)
        )

    async def import_files(
        self,
        sources: Iterable[str | Path],
        *,
        target_fps: float = 5.0,
        up_axis: UpAxis = "auto",
        upload_id: str | None = None,
        progress: Progress = False,
    ) -> ImportResult:
        """Upload and import files or folders: images, videos, zips, COCO/YOLO annotations.

        Chunked and resumable: pass the ``upload_id`` an interrupted run
        printed (``Staged.upload_id``) to send only what is missing.
        """
        staged = await self.client._stage(sources, upload_id, progress, keep=upload_id is not None)
        with naming_upload(staged.upload_id):
            done = await self.import_upload(staged.upload_id, target_fps=target_fps, up_axis=up_axis)
        return done.model_copy(update={"rejected": [*staged.rejected, *done.rejected]})

    async def export_contents(
        self,
        *,
        format: str | None = None,
        tasks: Mapping[str, str] | None = None,
        images: Iterable[str] | None = None,
        ref: str | None = None,
        unannotated: bool = False,
    ) -> ExportContents:
        """How many images :meth:`export` would hold, and how many it leaves out as nobody annotated them.

        With ``tasks``, those that none of these tasks annotated.
        """
        body: dict[str, Json] = {
            "format": format,
            "tasks": dict(tasks) if tasks else None,
            "images": listed(images),
            "ref": ref,
            "unannotated": unannotated,
        }
        return one(
            ExportContents,
            await self.client._call("POST", "/projects/{name}/exports/contents", self._path(), json=body),
        )

    @overload
    async def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: None = None,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        unannotated: bool = False,
        progress: Progress = False,
    ) -> bytes: ...

    @overload
    async def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: str | Path,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        unannotated: bool = False,
        progress: Progress = False,
    ) -> Path: ...

    async def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: str | Path | None = None,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        unannotated: bool = False,
        progress: Progress = False,
    ) -> bytes | Path:
        """The dataset as a zip archive: ``export("coco", to="cars.zip")`` streams it to disk and returns the path.

        The format is YOLO, COCO, PASCAL_VOC, CSV, MASK..., for every task (a
        folder each when there are several), or VISIOFIRM_JSONL / VISIOFIRM_PARQUET
        for every task in one file; ``tasks`` exports only those tasks,
        each its own way, e.g. ``{"objects": "COCO", "weather": "CSV"}``. ``ref``
        exports a tag, branch or commit instead of the live annotations;
        ``images`` narrows it, and :meth:`export_contents` says how many it has: those annotated or found empty,
        and with ``unannotated`` the others too; ``splits`` divides it, e.g. ``{"train": 80, "val": 20}``. Without
        ``to`` it comes back as bytes. A :class:`MissingFilesWarning` names files that are gone.
        """
        body = export_body(
            fmt or format,
            tasks=tasks,
            ref=ref,
            images=images,
            videos=videos,
            splits=splits,
            extract_frames=extract_frames,
            semantic=semantic,
            unannotated=unannotated,
        )
        if to is not None:
            return await self.client._download(
                "POST", "/projects/{name}/exports", self._path(), to=to, json=body, progress=progress
            )
        found = await self.client._call("POST", "/projects/{name}/exports", self._path(), json=body)
        return found if isinstance(found, bytes) else b""
