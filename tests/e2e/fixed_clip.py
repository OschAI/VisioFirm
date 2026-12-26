"""The similarity model of the browser suites: no weights, and scores as low for a text as CLIP's are."""

from collections.abc import Sequence

import numpy as np
from PIL.Image import Image

CHANNELS = ("red", "green", "blue")


class FixedClip:
    """Pictures are alike when one colour leads in them; a text names it."""

    def images(self, pictures: Sequence[Image]) -> np.ndarray:
        leads = [int(np.asarray(picture.convert("RGB")).mean(axis=(0, 1)).argmax()) for picture in pictures]
        return np.eye(4, dtype=np.float32)[leads]

    def text(self, query: str) -> np.ndarray:
        scores = [0.24 if channel in query else 0.18 for channel in CHANNELS]
        return np.array([*scores, (1 - np.square(scores).sum()) ** 0.5], dtype=np.float32)
