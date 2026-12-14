"""EfficientSAM3 segmentation backend.

EfficientSAM3 distils SAM3 into edge-sized image encoders. It is the default
segmenter when it is installed: it answers clicks and boxes, and on an RTX
2080 Ti encodes an image in about 30 ms and answers a click in about 5 ms.

It has no PyPI release, so it cannot be a dependency of ``visiofirm`` (PyPI
refuses packages that depend on a git URL). Install it alongside::

    pip install "git+https://github.com/SimonZeng7108/efficientsam3.git" einops

``einops`` is imported by its model code but missing from its requirements.
Until it is installed this backend reports itself unavailable and VisioFirm
falls back to SAM 2.1.

**Which checkpoint.** The repository publishes many; most cannot do what
VisioFirm needs. The "Stage 3 fine-tuned" models (``efficientsam3_ft/``) are
for text prompts only: their files lack the whole point-and-box head
(``tracker.*``, 427 tensors), which the model builder then fills with random
weights *without failing* -- every click comes back as noise scored about 0.5.
The geometry fine-tune used here carries that head; one click inside a known
object gives a mask at IoU 0.94. It is 1.6 GB because it also holds SAM3's text
encoder, and is downloaded once into the weights folder.

**Licence.** EfficientSAM3's code is Apache-2.0, but the SAM3 code it builds on
and the weights are Meta's SAM License: commercial use is allowed, with use
restrictions (trade controls; no military, weapons or ITAR uses).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.registry import Segmenter
from visiofirm.storage import atomic_write

logger = logging.getLogger(__name__)

CHECKPOINT_REPOSITORY = "Simon7108528/EfficientSAM3"
CHECKPOINT_FILE = "stage1_all_converted/efficient_sam3_tinyvit_m_geo_ft.pt"
BACKBONE = ("tinyvit", "11m")

# The CLIP tokenizer vocabulary the text encoder is built with. Installing the
# package from git leaves out the repo's assets folder, so it is looked for in
# OpenAI's ``clip`` package and otherwise fetched once.
VOCABULARY_FILE = "bpe_simple_vocab_16e6.txt.gz"
VOCABULARY_URL = (
    "https://raw.githubusercontent.com/SimonZeng7108/efficientsam3/main/sam3/assets/" + VOCABULARY_FILE
)


def _weights_dir() -> Path:
    from visiofirm.config import WEIGHTS_FOLDER

    directory = Path(WEIGHTS_FOLDER) / "efficientsam3"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _checkpoint() -> str:
    """The geometry checkpoint: from disk if it is there, downloaded if not."""
    from huggingface_hub import hf_hub_download

    cache = str(_weights_dir())
    try:
        return hf_hub_download(CHECKPOINT_REPOSITORY, CHECKPOINT_FILE, cache_dir=cache, local_files_only=True)
    except Exception:  # noqa: BLE001 - not on disk yet
        logger.info("Downloading %s from %s (1.6 GB, once)", CHECKPOINT_FILE, CHECKPOINT_REPOSITORY)
        return hf_hub_download(CHECKPOINT_REPOSITORY, CHECKPOINT_FILE, cache_dir=cache)


def _vocabulary() -> str:
    import importlib.util

    spec = importlib.util.find_spec("clip")
    if spec is not None and spec.origin:
        bundled = Path(spec.origin).parent / VOCABULARY_FILE
        if bundled.is_file():
            return str(bundled)
    target = _weights_dir() / VOCABULARY_FILE
    if not target.is_file():
        import urllib.request

        with atomic_write(target) as partial:
            urllib.request.urlretrieve(VOCABULARY_URL, partial)  # noqa: S310 - fixed https URL
    return str(target)


class EfficientSAM3Segmenter(Segmenter):
    """Click- and box-prompted segmentation through EfficientSAM3's instance head."""

    name = "efficientsam3"

    def __init__(
        self,
        *,
        checkpoint: str | None = None,
        backbone: str = BACKBONE[0],
        model_name: str = BACKBONE[1],
        device: str = "auto",
    ) -> None:
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_efficientsam3_image_model

        self.policy = DevicePolicy.resolve(device)
        weights = Path(checkpoint).expanduser() if checkpoint else Path(_checkpoint())
        if not weights.is_file():
            raise InferenceFailed("EfficientSAM3 checkpoint not found", checkpoint=str(weights))
        try:
            self._model = build_efficientsam3_image_model(
                checkpoint_path=str(weights),
                device=self.policy.device,
                backbone_type=backbone,
                model_name=model_name,
                # Without this the head that answers clicks and boxes is absent.
                enable_inst_interactivity=True,
                bpe_path=_vocabulary(),
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(
                "Could not build the EfficientSAM3 model",
                checkpoint=str(weights),
                backbone=backbone,
                model=model_name,
                cause=str(exc),
            ) from exc
        self._processor = Sam3Processor(self._model)
        logger.info("EfficientSAM3 (%s/%s) ready on %s", backbone, model_name, self.policy.describe())

    # ----------------------------------------------------------- interactive
    def encode(self, image: Image.Image) -> object:
        """Run the image encoder once; clicks on the image reuse the result."""
        try:
            with self.policy.inference():
                return self._processor.set_image(image.convert("RGB"))
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("EfficientSAM3 could not encode the image", cause=str(exc)) from exc

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]] = (),
        labels: Sequence[int] = (),
        box: tuple[float, float, float, float] | None = None,
        *,
        multimask: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Masks and scores for clicks (label 1 keep, 0 exclude) and/or a box.

        Several masks for an ambiguous prompt -- a single click could mean a
        part or the whole -- and the caller picks.
        """
        try:
            with self.policy.inference():
                masks, scores, _ = self._model.predict_inst(
                    encoded,
                    point_coords=np.asarray(points, dtype=np.float32) if points else None,
                    point_labels=np.asarray(labels, dtype=np.int32) if points else None,
                    box=np.asarray(box, dtype=np.float32) if box is not None else None,
                    multimask_output=multimask,
                )
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("EfficientSAM3 inference failed", cause=str(exc)) from exc
        return np.asarray(masks) > 0, np.asarray(scores, dtype=np.float32).reshape(-1)

    # ---------------------------------------------------------------- batch
    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> np.ndarray:
        if not boxes:
            return self._empty(image)
        encoded = self.encode(image)
        masks = []
        for box in boxes:
            found, scores = self.prompt(encoded, box=tuple(box.xyxy), multimask=False)
            masks.append(
                found[int(np.argmax(scores))]
                if len(found)
                else np.zeros((image.size[1], image.size[0]), dtype=bool)
            )
        return np.stack(masks).astype(np.float32)

    def close(self) -> None:
        self._model = None
        self._processor = None
        self.policy.release()
