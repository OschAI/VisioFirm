"""One-click segmentation, run on the server.

The editor's one-click tool used to run SlimSAM in the browser. On some GPUs
WebGPU loaded it and then failed every run, and the CPU fallback took seconds
per image. Here the click goes to the server, where EfficientSAM3 (or SAM 2.1
when it is not installed) answers it on the same GPU the depth model uses.

**When the model is in memory.** It is loaded by the first click, or by
``prepare`` when the annotator picks the tool, and kept while an editor that
uses it is open. Each editor sends a heartbeat and, when its tab closes, a
release. The model is dropped -- GPU memory and all -- when the last editor
releases it, when no heartbeat has arrived for :data:`STALE_AFTER` seconds
(a tab that crashed or lost its network says nothing), and when VisioFirm
shuts down.

**What is cached.** The expensive half of a click is encoding the image; the
answer to the click itself is milliseconds. The last few images' encodings
are kept, so every click after the first on an image is fast.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from visiofirm.errors import InferenceFailed
from visiofirm.inference.registry import Segmenter, load

logger = logging.getLogger(__name__)

# An editor that has not been heard from for this long is gone.
STALE_AFTER = 90.0
# How often the reaper looks.
REAP_EVERY = 15.0
# Encodings kept: the image being annotated, plus a couple to go back to.
ENCODINGS_KEPT = 3
# How close to the best score a bigger mask has to be to be preferred when the
# caller wants the whole object rather than SAM's best-scored part.
WHOLE_OBJECT_SCORE = 0.85


@dataclass(frozen=True, slots=True)
class ClickResult:
    mask: np.ndarray  # (H, W) bool
    score: float
    backend: str


def choose(masks: np.ndarray, scores: np.ndarray, *, whole_object: bool = False) -> int:
    """Which of SAM's answers to a click to keep.

    SAM answers one click with nested masks -- a part, a bigger part, the
    whole object -- and the best-scored is often a part: a person's jacket
    rather than the person. With ``whole_object``, the biggest mask scoring
    nearly as well as the best is kept instead.
    """
    best = int(np.argmax(scores))
    if not whole_object:
        return best
    areas = masks.reshape(len(masks), -1).sum(axis=1)
    candidates = np.flatnonzero(scores >= WHOLE_OBJECT_SCORE * scores[best])
    return int(candidates[np.argmax(areas[candidates])])


class ClickSegmenter:
    """One loaded model, shared by every editor, dropped when none is open."""

    def __init__(self, *, loader: Callable[[], Segmenter] = load, stale_after: float = STALE_AFTER) -> None:
        self._loader = loader
        self._stale_after = stale_after
        self._model: Segmenter | None = None
        # Opaque to this class: whatever the backend's ``encode`` returns.
        self._encodings: OrderedDict[tuple[str, float], object] = OrderedDict()
        self._clients: dict[str, float] = {}
        # One model on one GPU: clicks are served one at a time.
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._reaper: threading.Thread | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # ------------------------------------------------------------- lifetime
    def heartbeat(self, client: str) -> None:
        with self._lock:
            self._clients[client] = time.monotonic()
        self._ensure_reaper()

    def release(self, client: str) -> None:
        with self._lock:
            self._clients.pop(client, None)
            if not self._clients and not self.pinned():
                self.unload()

    def unload(self) -> None:
        with self._lock:
            if self._model is None:
                return
            logger.info("Unloading the %s click model: no editor is using it", self._model.name)
            self._encodings.clear()
            try:
                self._model.close()
            finally:
                self._model = None
            try:
                import torch
            except ImportError:
                return
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    def shutdown(self) -> None:
        self._stop.set()
        self.unload()

    def pinned(self) -> bool:
        """Whether a plugin keeps the model loaded with no editor open (a shared pool)."""
        from visiofirm.plugins import registry

        return bool(registry.keep_segmenter_loaded and registry.keep_segmenter_loaded())

    def reap(self) -> None:
        """Forget editors that stopped calling in; unload if none is left."""
        cutoff = time.monotonic() - self._stale_after
        with self._lock:
            # Stale once stale_after has fully elapsed, even on a coarse clock (Windows ticks ~15 ms).
            self._clients = {c: seen for c, seen in self._clients.items() if seen > cutoff}
            if not self._clients and not self.pinned():
                self.unload()

    def preload(self) -> None:
        """Load the model now (a pinned pool loads at start-up)."""
        with self._lock:
            self._ensure_model()
        self._ensure_reaper()

    def _ensure_reaper(self) -> None:
        if self._reaper is not None and self._reaper.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.wait(REAP_EVERY):
                try:
                    self.reap()
                except Exception:  # noqa: BLE001 - a reaper that dies leaks the GPU
                    logger.exception("Click model reaper failed")

        self._reaper = threading.Thread(target=loop, name="click-model-reaper", daemon=True)
        self._reaper.start()

    # -------------------------------------------------------------- serving
    def _ensure_model(self) -> Segmenter:
        if self._model is None:
            self._model = self._loader()
            logger.info("Loaded the %s click model", self._model.name)
        return self._model

    def _encoded(self, image_path: str) -> object:
        path = Path(image_path)
        key = (str(path), path.stat().st_mtime)
        if key in self._encodings:
            self._encodings.move_to_end(key)
            return self._encodings[key]
        with Image.open(path) as image:
            encoded = self._ensure_model().encode(image.convert("RGB"))
        self._encodings[key] = encoded
        while len(self._encodings) > ENCODINGS_KEPT:
            self._encodings.popitem(last=False)
        return encoded

    def prepare(self, image_path: str, client: str) -> None:
        """Load the model and encode the image ahead of the first click."""
        self.heartbeat(client)
        with self._lock:
            self._encoded(image_path)

    def click(
        self,
        image_path: str,
        client: str,
        points: list[tuple[float, float]],
        labels: list[int],
        box: tuple[float, float, float, float] | None = None,
        *,
        whole_object: bool = False,
    ) -> ClickResult:
        if not points and box is None:
            raise InferenceFailed("A click needs at least one point or a box")
        self.heartbeat(client)
        with self._lock:
            model = self._ensure_model()
            masks, scores = model.prompt(
                self._encoded(image_path), points, labels, box, multimask=box is None
            )
            if len(masks) == 0:
                raise InferenceFailed("Nothing was found at that point")
            index = choose(masks, scores, whole_object=whole_object)
            return ClickResult(
                mask=np.asarray(masks[index], dtype=bool), score=float(scores[index]), backend=model.name
            )


# Shared by every request in the process; VisioFirm's lifespan shuts it down.
SEGMENTER = ClickSegmenter()
