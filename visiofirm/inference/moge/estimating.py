"""MoGe-2 at work: a checkpoint from the Hub or the disk, and what it says of one picture."""

from __future__ import annotations

import logging
import warnings
from pathlib import Path
from typing import Protocol, cast

import numpy as np
import torch

from visiofirm.config import WEIGHTS_FOLDER
from visiofirm.core.arrays import Bytes
from visiofirm.inference.depth import DepthMap, Intrinsics
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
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


class _Network(Protocol):
    """What VisioFirm uses of the vendored model, which has no types."""

    def to(self, device: torch.device) -> _Network: ...

    def eval(self) -> _Network: ...

    def infer(self, image: torch.Tensor, **_how: bool) -> dict[str, torch.Tensor]: ...


class _Published(Protocol):
    def from_pretrained(self, _repository: str, /, **_how: str | bool) -> _Network: ...


class MoGe:
    """Metric depth, where it holds, and the camera of the shot."""

    def __init__(self, name: str, *, device: str) -> None:
        self.policy = DevicePolicy.resolve(device)
        self.name = name
        logger.info("Loading %s onto %s", name, self.policy.device)
        self._network = _from_hub(REPOSITORIES[name]).to(self.policy.torch_device).eval()

    def estimate(self, image: Bytes) -> DepthMap:
        """The autocast is MoGe's own, not the policy's: it runs its backbone in
        float16 and its geometry solve in float32, and wrapping that in a second
        autocast context either fights it or, on CPU, trips torch's "only
        bfloat16 and float16" guard. ``use_fp16`` lets it make the same call.
        """
        height, width = image.shape[:2]
        with running(self.name):
            # copy(): the caller's array is usually a read-only PIL view, and torch
            # refuses to alias one without complaining.
            pixels = torch.from_numpy(np.ascontiguousarray(image).copy()).to(self.policy.torch_device)
            pixels = pixels.permute(2, 0, 1).float() / 255.0
            with torch.inference_mode(), warnings.catch_warnings():
                # MoGe asks for a float32 autocast around its geometry solve, which
                # torch declines on CPU and on MPS with a warning per block. The fallback it
                # describes -- plain float32 -- is exactly what is wanted here.
                warnings.filterwarnings("ignore", message=".*(CPU|MPS) autocast.*")
                output = self._network.infer(
                    pixels,
                    use_fp16=self.policy.device == "cuda",
                    # VisioFirm unprojects with its own pixel intrinsics, so the
                    # reprojected point map MoGe would build here is dead weight.
                    force_projection=False,
                )
            depth = output["depth"].float().cpu().numpy()
            if "mask" in output:
                depth = np.where(output["mask"].cpu().numpy(), depth, np.float32(np.inf))
            (fx, _, cx), (_, fy, cy), _ = output["intrinsics"].float().cpu().tolist()
        # MoGe normalises intrinsics by the image size; VisioFirm works in pixels.
        camera = Intrinsics(fx=fx * width, fy=fy * height, cx=cx * width, cy=cy * height)
        return DepthMap(depth.astype(np.float32), self.name, camera)

    def close(self) -> None:
        del self._network


def _cache_dir() -> Path:
    """Keep MoGe's checkpoints with every other weight VisioFirm downloads."""
    directory = Path(WEIGHTS_FOLDER) / "moge"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _from_hub(repo: str) -> _Network:
    """Load a checkpoint from disk if it is there, and download it if not.

    The disk first, under the current name or the one it was published under
    before: the weights did not change when the repos moved from ``Ruicheng``
    to ``microsoft`` (same file, same sha256), so a copy fetched under the old
    name is the model. Asking the Hub first would re-download 1.3 GB under the
    new name, and the Hub checks the remote before it looks locally, so a
    weight file sitting on disk would not help when it is unreachable either.
    """
    published = cast(_Published, MoGeModel)
    cache = str(_cache_dir())
    for candidate in (repo, LEGACY_REPOSITORIES[repo]):
        try:
            model = published.from_pretrained(candidate, cache_dir=cache, local_files_only=True)
        except Exception:  # not there, or not whole
            continue
        if candidate != repo:
            logger.info("Using %s, the same weights as %s, already on disk", candidate, repo)
        return model
    logger.info("Downloading %s", repo)
    return published.from_pretrained(repo, cache_dir=cache)
