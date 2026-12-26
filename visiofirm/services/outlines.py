"""The outline of a mask, as a polygon."""

from __future__ import annotations

import cv2
import numpy as np

from visiofirm.core.arrays import Truths
from visiofirm.domain import Polygon


def mask_to_polygon(mask: Truths, *, epsilon_factor: float = 0.002) -> Polygon | None:
    """Largest external contour of a binary mask, lightly simplified."""
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    if len(largest) < 3:
        return None
    if len(largest) > 15:
        epsilon = epsilon_factor * cv2.arcLength(largest, closed=True)
        simplified = cv2.approxPolyDP(largest, epsilon, closed=True)
        if len(simplified) >= 3:
            largest = simplified
    polygon = Polygon.from_flat(largest.reshape(-1).astype(float).tolist())
    return None if polygon.is_flat else polygon
