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

import importlib.util
import logging
import urllib.request
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from visiofirm.config import WEIGHTS_FOLDER
from visiofirm.core.arrays import Floats, Truths
from visiofirm.domain import BBox
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.storage import atomic_write

logger = logging.getLogger(__name__)

CHECKPOINT_REPOSITORY = "Simon7108528/EfficientSAM3"
CHECKPOINT_FILE = "stage1_all_converted/efficient_sam3_tinyvit_m_geo_ft.pt"
BACKBONE, SIZE = "tinyvit", "11m"

# The CLIP tokenizer vocabulary the text encoder is built with. Installing the
# package from git leaves out the repo's assets folder, so it is looked for in
# OpenAI's ``clip`` package and otherwise fetched once.
VOCABULARY_FILE = "bpe_simple_vocab_16e6.txt.gz"
VOCABULARY_URL = (
    "https://raw.githubusercontent.com/SimonZeng7108/efficientsam3/main/sam3/assets/" + VOCABULARY_FILE
)


def _weights_dir() -> Path:
    directory = Path(WEIGHTS_FOLDER) / "efficientsam3"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _checkpoint() -> str:
    """The geometry checkpoint: from disk if it is there, downloaded if not."""
    from huggingface_hub import hf_hub_download

    cache = str(_weights_dir())
    try:
        return hf_hub_download(CHECKPOINT_REPOSITORY, CHECKPOINT_FILE, cache_dir=cache, local_files_only=True)
    except OSError:  # not on disk yet
        logger.info("Downloading %s from %s (1.6 GB, once)", CHECKPOINT_FILE, CHECKPOINT_REPOSITORY)
        return hf_hub_download(CHECKPOINT_REPOSITORY, CHECKPOINT_FILE, cache_dir=cache)


def _vocabulary() -> str:
    spec = importlib.util.find_spec("clip")
    if spec is not None and spec.origin:
        bundled = Path(spec.origin).parent / VOCABULARY_FILE
        if bundled.is_file():
            return str(bundled)
    target = _weights_dir() / VOCABULARY_FILE
    if not target.is_file():
        with atomic_write(target) as partial:
            urllib.request.urlretrieve(VOCABULARY_URL, partial)
    return str(target)


class EfficientSAM3Segmenter:
    """Click- and box-prompted segmentation through EfficientSAM3's instance head."""

    name = "efficientsam3"

    def __init__(self, *, device: str = "auto") -> None:
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_efficientsam3_image_model

        self.policy = DevicePolicy.resolve(device)
        self._model = build_efficientsam3_image_model(
            checkpoint_path=_checkpoint(),
            device=self.policy.device,
            backbone_type=BACKBONE,
            model_name=SIZE,
            # Without this the head that answers clicks and boxes is absent.
            enable_inst_interactivity=True,
            bpe_path=_vocabulary(),
        )
        self._processor = Sam3Processor(self._model)
        logger.info("EfficientSAM3 (%s/%s) ready on %s", BACKBONE, SIZE, self.policy.describe())

    def encode(self, image: Image.Image) -> object:
        with running("EfficientSAM3"), self.policy.inference():
            encoded: object = self._processor.set_image(image)
            return encoded

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]],
        labels: Sequence[int],
        box: tuple[float, float, float, float] | None,
        *,
        multimask: bool = True,
    ) -> tuple[Truths, Floats]:
        with running("EfficientSAM3"), self.policy.inference():
            masks, scores, _ = self._model.predict_inst(
                encoded,
                point_coords=np.asarray(points, dtype=np.float32) if points else None,
                point_labels=np.asarray(labels, dtype=np.int32) if points else None,
                box=np.asarray(box, dtype=np.float32) if box is not None else None,
                multimask_output=multimask,
            )
            return np.asarray(masks) > 0, np.asarray(scores, dtype=np.float32).reshape(-1)

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> Truths:
        found = np.zeros((len(boxes), image.height, image.width), dtype=bool)
        encoded = self.encode(image) if boxes else None
        for mask, box in zip(found, boxes, strict=True):
            masks, scores = self.prompt(encoded, (), (), box.xyxy, multimask=False)
            if len(masks):
                mask[:] = masks[int(np.argmax(scores))]
        return found

    def close(self) -> None:
        del self._model, self._processor
