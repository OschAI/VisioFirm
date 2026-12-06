"""EfficientSAM3 segmentation backend (optional).

EfficientSAM3 distils SAM1/2/3 into edge-sized models (89-95M parameters).  It
is Apache-2.0 but has no PyPI release, so it cannot be a dependency of
``visiofirm``; this backend registers itself only when ``sam3`` imports, and
``GET /api/v1/models`` reports it as unavailable with the missing import until
then.

Install alongside VisioFirm::

    git clone https://github.com/SimonZeng7108/efficientsam3
    cd efficientsam3 && pip install -e ".[stage1]"

then download a Stage-3 checkpoint from
https://huggingface.co/Simon7108528/EfficientSAM3 and point ``checkpoint`` at
it.  Requires Python >= 3.12 (VisioFirm itself needs only 3.11).

Two details are easy to get wrong and are handled here.  The model builder
defaults ``enable_inst_interactivity`` to False, which disables the very head
that answers box prompts; and ``predict_inst`` takes a *single* box per call,
unlike Ultralytics' batched ``bboxes=``.  The image encoder still runs once per
image via ``set_image``, so the per-box cost is only the mask decoder.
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

logger = logging.getLogger(__name__)


class EfficientSAM3Segmenter(Segmenter):
    name = "efficientsam3"

    """Box-prompted segmentation through EfficientSAM3's instance head."""

    def __init__(
        self,
        *,
        checkpoint: str,
        backbone: str = "efficientvit",
        model_name: str = "b0",
        device: str = "auto",
        bpe_path: str | None = None,
    ) -> None:
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_efficientsam3_image_model

        self.policy = DevicePolicy.resolve(device)
        weights = Path(checkpoint).expanduser()
        if not weights.is_file():
            raise InferenceFailed("EfficientSAM3 checkpoint not found", checkpoint=str(weights))

        try:
            self._model = build_efficientsam3_image_model(
                checkpoint_path=str(weights),
                device=self.policy.device,
                backbone_type=backbone,
                model_name=model_name,
                # Without this the instance head that serves box prompts is absent.
                enable_inst_interactivity=True,
                bpe_path=bpe_path,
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

    @staticmethod
    def _best_mask(masks: np.ndarray, scores: np.ndarray, height: int, width: int) -> np.ndarray:
        if masks is None or len(masks) == 0:
            return np.zeros((height, width), dtype=np.float32)
        best = int(np.argmax(scores)) if scores is not None and len(scores) else 0
        return np.asarray(masks[best], dtype=np.float32)

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> np.ndarray:
        if not boxes:
            return self._empty(image)

        width, height = image.size
        masks: list[np.ndarray] = []
        try:
            with self.policy.inference():
                state = self._processor.set_image(image)
                for box in boxes:
                    predicted, scores, _ = self._model.predict_inst(
                        state,
                        box=np.asarray(box.xyxy, dtype=np.float32),
                        num_multimask_outputs=1,
                    )
                    masks.append(self._best_mask(predicted, scores, height, width))
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed(
                "EfficientSAM3 inference failed", prompts=len(boxes), cause=str(exc)
            ) from exc
        return np.stack(masks).astype(np.float32)

    def close(self) -> None:
        self._model = None
        self._processor = None
        self.policy.release()
