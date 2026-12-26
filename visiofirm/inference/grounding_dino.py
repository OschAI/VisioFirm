"""Open-vocabulary detection with Grounding DINO, through ``transformers``.

Behaviour worth knowing: the model wants lower-case noun phrases separated by
" . ".  Long captions degrade it, so classes are sent in batches.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from PIL import Image
from transformers import AutoProcessor, GroundingDinoForObjectDetection

from visiofirm.inference.boxes import objects
from visiofirm.inference.detection import Found
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained

logger = logging.getLogger(__name__)

# More phrases than this in one caption measurably hurts recall.
CLASSES_PER_CAPTION = 10
TEXT_THRESHOLD = 0.3


def _caption(labels: Sequence[str]) -> str:
    return " . ".join(label.strip().lower() for label in labels) + " ."


def _match(phrase: str, requested: Sequence[str]) -> str | None:
    """Map a predicted phrase back onto the class the caller asked for.

    The model echoes the matched span, which may be a substring of the prompt
    ("traffic" for "traffic light") or carry a stray article.
    """
    cleaned = phrase.strip().lower().removeprefix("a ").removeprefix("an ").strip()
    if not cleaned:
        return None
    for original in requested:
        if cleaned == original.strip().lower():
            return original
    for original in requested:
        target = original.strip().lower()
        if cleaned in target or target in cleaned:
            return original
    return None


class GroundingDino:
    """Detects arbitrary classes named in plain text."""

    draws_masks = False
    finds_joints = False

    def __init__(self, model_id: str, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._processor = pretrained(AutoProcessor, model_id)
        self._model = pretrained(GroundingDinoForObjectDetection, model_id)
        self._model.to(self.policy.torch_device).eval()
        logger.info("Grounding DINO %s ready on %s", model_id, self.policy.describe())

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        found: list[Found] = []
        for start in range(0, len(labels), CLASSES_PER_CAPTION):
            found += self._detect(image, labels[start : start + CLASSES_PER_CAPTION], threshold)
        return found

    def _detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        with running("Grounding DINO"):
            inputs = self._processor(images=image, text=_caption(labels), return_tensors="pt")
            inputs = inputs.to(self.policy.torch_device)
            with self.policy.inference():
                outputs = self._model(**inputs)
            [result] = self._processor.post_process_grounded_object_detection(
                outputs,
                inputs["input_ids"],
                threshold=threshold,
                text_threshold=TEXT_THRESHOLD,
                target_sizes=[(image.height, image.width)],
            )
            named = [_match(str(phrase), labels) for phrase in result["text_labels"]]
            return objects(named, result["scores"].tolist(), result["boxes"].tolist())

    def close(self) -> None:
        del self._model, self._processor
