"""MoGe-2 monocular geometry, wrapped for VisioFirm.

MoGe-2 returns three things VisioFirm's 3D editor needs and YOLO26's depth
heads do not: metric depth that does not saturate, a validity mask, and the
camera intrinsics it inferred for the shot.  Measured on the sample frames in
``tools/tutorial/samples`` the YOLO heads top out around 51 m, so a road
running to the horizon came back as a wall; MoGe-2 resolves the same scene to
several hundred metres.

The model code lives under ``vendor/`` and is third-party; see ``VENDOR.md``.
Everything in this module is the adapter between it and VisioFirm.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from visiofirm.errors import InferenceFailed

if TYPE_CHECKING:  # importing it for real would pull torch into every install
    from visiofirm.inference.moge.vendor.model.v2 import MoGeModel

logger = logging.getLogger(__name__)

# The checkpoint each catalogue entry resolves to. MoGe publishes the small and
# base sizes only in their "-normal" form; the extra normal head is a few
# megabytes and VisioFirm simply does not read it.
#
# Microsoft moved the checkpoints from the author's account to its own in
# December 2026 and emptied the old repos, which broke every fresh install.
# The files are byte-identical (same LFS sha256), so a copy downloaded from
# the old repo is still good: LEGACY_REPOSITORIES is where to look for one.
REPOSITORIES = {
    "moge-2-vits": "microsoft/moge-2-vits-normal",
    "moge-2-vitb": "microsoft/moge-2-vitb-normal",
    "moge-2-vitl": "microsoft/moge-2-vitl",
}
LEGACY_REPOSITORIES = {
    "microsoft/moge-2-vits-normal": "Ruicheng/moge-2-vits-normal",
    "microsoft/moge-2-vitb-normal": "Ruicheng/moge-2-vitb-normal",
    "microsoft/moge-2-vitl": "Ruicheng/moge-2-vitl",
}


@dataclass(frozen=True, slots=True)
class Prediction:
    """What one MoGe-2 pass yields, in the image's own pixels and in metres."""

    depth: np.ndarray  # (H, W) float32 metres; non-finite where invalid
    mask: np.ndarray  # (H, W) bool
    fx: float
    fy: float
    cx: float
    cy: float


def _cache_dir() -> Path:
    """Keep MoGe's checkpoints with every other weight VisioFirm downloads."""
    from visiofirm.config import WEIGHTS_FOLDER

    directory = Path(WEIGHTS_FOLDER) / "moge"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@lru_cache(maxsize=2)
def _load(repo: str, device: str) -> MoGeModel:
    """The model on one device, kept across images in a batch run."""
    from visiofirm.inference.moge.vendor.model.v2 import MoGeModel

    logger.info("Loading %s onto %s", repo, device)
    return _from_hub(MoGeModel, repo).to(device).eval()


def _from_hub(model_class: type[MoGeModel], repo: str) -> MoGeModel:
    """Load a checkpoint from disk if it is there, and download it if not.

    The disk first, under the current name or the one it was published under
    before: the weights did not change when the repos moved from ``Ruicheng``
    to ``microsoft`` (same file, same sha256), so a copy fetched under the old
    name is the model. Asking the Hub first would re-download 1.3 GB under the
    new name, and the Hub checks the remote before it looks locally, so a
    weight file sitting on disk would not help when it is unreachable either.
    """
    cache = str(_cache_dir())
    for candidate in (repo, LEGACY_REPOSITORIES.get(repo)):
        if candidate is None:
            continue
        try:
            model = model_class.from_pretrained(candidate, cache_dir=cache, local_files_only=True)
        except Exception:
            continue
        if candidate != repo:
            logger.info("Using %s, the same weights as %s, already on disk", candidate, repo)
        return model
    logger.info("Downloading %s", repo)
    return model_class.from_pretrained(repo, cache_dir=cache)


def estimate(image: np.ndarray, *, name: str, device: str) -> Prediction:
    """Depth, validity and intrinsics for one RGB image.

    `device` comes from :class:`~visiofirm.inference.device.DevicePolicy`, but
    the autocast does not: MoGe runs its backbone in float16 and its geometry
    solve in float32, and wrapping that in a second autocast context either
    fights it or, on CPU, trips torch's "only bfloat16 and float16" guard.
    Passing `use_fp16` lets MoGe make the same call the policy would.
    """
    import warnings

    import torch

    repo = REPOSITORIES.get(name)
    if repo is None:
        raise InferenceFailed("Unknown MoGe model", model=name)

    height, width = image.shape[:2]
    try:
        model = _load(repo, device)
        # copy(): the caller's array is usually a read-only PIL view, and torch
        # refuses to alias one without complaining.
        pixels = torch.from_numpy(np.ascontiguousarray(image).copy()).to(device)
        pixels = pixels.permute(2, 0, 1).float() / 255.0
        with torch.inference_mode(), warnings.catch_warnings():
            # MoGe asks for a float32 autocast around its geometry solve, which
            # torch declines on CPU with a warning per block. The fallback it
            # describes -- plain float32 -- is exactly what is wanted here.
            warnings.filterwarnings("ignore", message=".*CPU autocast.*")
            output = model.infer(
                pixels,
                use_fp16=(device == "cuda"),
                # VisioFirm unprojects with its own pixel intrinsics, so the
                # reprojected point map MoGe would build here is dead weight.
                force_projection=False,
            )
    except ImportError as exc:
        # scipy backs the focal-length solve and is part of the inference
        # extra; say so rather than letting a bare ModuleNotFoundError out.
        raise InferenceFailed(
            "MoGe needs the full inference extra: pip install 'visiofirm[inference]'",
            model=name,
            missing=str(exc),
        ) from exc
    except Exception as exc:  # noqa: BLE001 - any model failure is one failure here
        raise InferenceFailed(
            f"MoGe depth estimation failed: {type(exc).__name__}: {exc}",
            model=name,
            device=device,
            checkpoint=repo,
        ) from exc

    depth = output["depth"].float().cpu().numpy().astype(np.float32)
    mask = output["mask"].cpu().numpy().astype(bool) if "mask" in output else np.isfinite(depth)
    # MoGe normalises intrinsics by the image size; VisioFirm works in pixels.
    normalised = output["intrinsics"].float().cpu().numpy()
    return Prediction(
        depth=depth,
        mask=mask,
        fx=float(normalised[0, 0]) * width,
        fy=float(normalised[1, 1]) * height,
        cx=float(normalised[0, 2]) * width,
        cy=float(normalised[1, 2]) * height,
    )


def release() -> None:
    """Drop the loaded checkpoints; a 326M-parameter backbone is worth giving back."""
    _load.cache_clear()
