"""One depth map per image: estimated once, then read from a 16-bit PNG.

Two numbers beside it turn its integers back into metres; see
:class:`visiofirm.inference.depth.DepthMap`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from pydantic import JsonValue

from visiofirm import events
from visiofirm.accounts.access import require_right_to_change
from visiofirm.config import DevicePreference
from visiofirm.core.arrays import Bytes
from visiofirm.core.pictures import UNREADABLE, read_rgb, size_of
from visiofirm.db.records import DepthRecord
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NO_FILES, NO_MODEL, NotFound, VisioFirmError
from visiofirm.inference import depth as inference
from visiofirm.inference.depth import DEFAULT_HFOV_DEGREES, DEFAULT_MODEL, DepthMap, Intrinsics, model_named
from visiofirm.services.jobs import Job, JobBackend, JobHandle
from visiofirm.services.skipping import NAMED, Skipped
from visiofirm.storage import BorrowedFiles

logger = logging.getLogger(__name__)
DEPTH_DIRECTORY = "depth"


def depth_path(repo: ProjectRepository, image_id: int) -> Path:
    """Where one image's depth map is cached.

    Keyed by image id, not by filename: a project may hold both ``scene.jpg``
    and ``scene.png``, and a shared stem meant one silently read the other's
    depth, rescaled to the wrong metres. Inside the project folder, so
    deleting a project takes its depth maps with it.
    """
    return repo.root / DEPTH_DIRECTORY / f"{image_id}.png"


def read_image(path: str) -> Bytes:
    with _here(path) as local:
        return np.asarray(read_rgb(local))


def size_of_image(path: str) -> tuple[int, int]:
    with _here(path) as local:
        return size_of(local)


@contextmanager
def _here(path: str) -> Iterator[Path]:
    try:
        with BorrowedFiles() as files:
            yield Path(files.path(path)).resolve(strict=True)
    except FileNotFoundError as exc:
        raise NotFound("Image file is missing", image=Path(path).name) from exc


def estimate_for_image(
    repo: ProjectRepository,
    image_path: str,
    *,
    model: str = DEFAULT_MODEL,
    device: str | None = None,
    refresh: bool = False,
) -> tuple[DepthMap, DepthRecord]:
    """Depth for one image, from cache unless ``refresh`` or the model changed.

    Who may look at a project sees the depth there is; one that would be stored asks for write.
    """
    record = repo.images.at(image_path)
    cached = repo.depth.get(record.image_id)
    if cached is not None and not refresh and cached.model == model:
        stored = load_cached(cached)
        if stored is not None:
            return stored, cached
    require_right_to_change(repo.folder)
    colours = read_image(image_path)
    depth = inference.estimate(colours, model=model, device=device)

    raw, low, high = depth.to_png16()
    target = depth_path(repo, record.image_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    _write_png16(target, raw)

    camera = depth.intrinsics
    saved = DepthRecord(
        image_id=record.image_id,
        path=str(target),
        model=model,
        min_depth=low,
        max_depth=high,
        width=depth.width,
        height=depth.height,
        fx=camera.fx if camera else None,
        fy=camera.fy if camera else None,
        cx=camera.cx if camera else None,
        cy=camera.cy if camera else None,
    )
    repo.depth.save(saved)
    logger.info("Depth for %s: %.2f-%.2f m", Path(image_path).name, low, high)
    return depth, saved


def estimate_project(
    jobs: JobBackend, repo: ProjectRepository, *, model: str, device: DevicePreference, refresh: bool
) -> Job:
    """Estimate every image without a depth map yet (all of them with ``refresh``), in the background."""
    model_named(model)
    pending = repo.images.all() if refresh else repo.depth.missing()

    def work(handle: JobHandle) -> dict[str, JsonValue]:
        with inference.staying(model, device=device):
            return estimate_all(handle)

    def estimate_all(handle: JobHandle) -> dict[str, JsonValue]:
        failed = Skipped()
        for index, image in enumerate(pending):
            handle.raise_if_cancelled()
            name = Path(image.path).name
            percent = 100.0 * index / max(1, len(pending))
            handle.progress(percent, name, done=index, total=len(pending), items="images")
            try:
                estimate_for_image(repo, image.path, model=model, device=device, refresh=refresh)
            except (*NO_FILES, *NO_MODEL):  # the rest would fail too
                raise
            except VisioFirmError as exc:
                # One unreadable image should not abandon the other thousand.
                logger.warning("Depth failed for %s: %s", image.path, exc.detail)
                failed.add(handle.job, name, exc)
        failed.tell(handle, len(pending))
        if pending:
            events.emit(
                "depth.completed",
                project_id=repo.project_id,
                model=model,
                processed=len(pending) - len(failed.names),
                skipped=len(failed.names),
            )
        return _batch_report(failed, len(pending))

    return jobs.submit("depth", f"depth:{repo.folder}", work, project=repo.folder)


def _batch_report(failed: Skipped, total: int) -> dict[str, JsonValue]:
    return {
        "estimated": total - len(failed.names),
        "failed": len(failed.names),
        "failed_images": [*failed.names[:NAMED]],
        "failed_reasons": dict(failed.reasons.most_common()),
    }


def map_of(
    repo: ProjectRepository, image_path: str, *, model: str | None = None, device: str | None = None
) -> DepthMap:
    """Depth for one image; ``model=None`` keeps whatever is cached.

    Defaulting to a model here instead meant opening the 3D view threw away a
    map the annotator had deliberately produced with a larger one.
    """
    if model is None:
        cached = repo.depth.get(repo.images.at(image_path).image_id)
        model = cached.model if cached else DEFAULT_MODEL
    return estimate_for_image(repo, image_path, model=model, device=device)[0]


def load_cached(record: DepthRecord) -> DepthMap | None:
    """Read a stored map back, or ``None`` if the file has gone."""
    try:
        with Image.open(record.path) as handle:
            raw = np.asarray(handle)
    except UNREADABLE:
        logger.warning("Depth map missing from disk, re-estimating: %s", record.path)
        return None
    return DepthMap.from_png16(
        raw, record.min_depth, record.max_depth, record.model, intrinsics=stored_intrinsics(record)
    )


def stored_intrinsics(record: DepthRecord) -> Intrinsics | None:
    """The camera the backend inferred for this image, if it inferred one."""
    if record.fx is None or record.fy is None or record.cx is None or record.cy is None:
        return None
    return Intrinsics(fx=record.fx, fy=record.fy, cx=record.cx, cy=record.cy)


def intrinsics_for_image(
    repo: ProjectRepository,
    image_id: int,
    width: int,
    height: int,
    *,
    hfov_degrees: float | None = None,
) -> Intrinsics:
    """The camera to unproject this image with.

    An explicit `hfov_degrees` always wins -- that is the viewer's slider, and
    an annotator who knows the lens should be able to say so. Otherwise a
    stored estimate is used, and only failing that an assumed 60 degrees.
    """
    if hfov_degrees is not None:
        return Intrinsics.assumed(width, height, hfov_degrees)
    record = repo.depth.get(image_id)
    inferred = stored_intrinsics(record) if record else None
    return inferred or Intrinsics.assumed(width, height, DEFAULT_HFOV_DEGREES)


def _write_png16(target: Path, raw: NDArray[np.uint16]) -> None:
    # Pillow infers "I;16" from a uint16 array and round-trips it losslessly.
    # Passing the mode explicitly is rejected as "invalid mode for data type".
    Image.fromarray(raw).save(target, format="PNG", optimize=True)
