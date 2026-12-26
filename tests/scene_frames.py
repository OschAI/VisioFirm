"""What the 3D scene tests share: the skip without the extra, and points between the file's frame and the view's."""

from __future__ import annotations

import numpy as np
import pytest

from visiofirm.domain import Box3D
from visiofirm.services.scenes import levelling, support

needs_extra = pytest.mark.skipif(bool(support.missing_modules()), reason="the scenes extra is not installed")


# The levelled frame of a +z-up file: x' = -y, y' = -z, z' = x.
UP_Z = np.array(levelling.ROTATIONS["+z"])


def _in_file(solid) -> np.ndarray:
    """A solid's centre in the room's own +z-up frame."""
    return np.array([solid.centre[0], solid.centre[1], solid.size[2] / 2])


def _expected(solid) -> tuple[np.ndarray, np.ndarray]:
    """A solid's centre in the levelled frame, and its footprint's two sides, shorter first."""
    return UP_Z @ _in_file(solid), np.sort(solid.size[:2])


def _upright_in_file(box: dict) -> bool:
    """Whether a box stored in the room's frame stands on its floor: its own down is the file's -z."""
    return bool(np.allclose(np.array(Box3D.from_values(box).rotation())[:, 1], [0.0, 0.0, -1.0], atol=1e-6))
