"""Open-vocabulary detection with Grounding DINO.

Replaces the ``groundingdino-py`` package: an unmaintained fork that compiles a
C++/CUDA extension at install time (hence the ``--no-build-isolation`` step in
the Dockerfile), publishes no wheels, and needs two vendored config files plus
a hand-rolled ``.pth`` download to run at all.  ``transformers`` carries the
official implementation and pulls weights and config together from the Hub, so
``utils/GroundingDinoConfigs/`` and the ``.pth`` entries in the model
downloader both become unnecessary.

Behaviour worth knowing: the model wants lower-case noun phrases separated by
" . ".  Long captions degrade it, so classes are sent in batches, exactly as
the previous implementation did.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.hub import pretrained
from visiofirm.inference.registry import DETECTORS
from visiofirm.utils.class_names import model_classes

logger = logging.getLogger(__name__)

MODEL_IDS = {
    "tiny": "IDEA-Research/grounding-dino-tiny",
    "base": "IDEA-Research/grounding-dino-base",
}

# More phrases than this in one caption measurably hurts recall.
CLASSES_PER_CAPTION = 10


@dataclass(frozen=True, slots=True)
class Detection:
    label: str
    box: BBox
    score: float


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


class GroundingDinoDetector:
    """Detects arbitrary classes named in plain text."""

    def __init__(self, *, variant: str = "tiny", device: str = "auto") -> None:
        from transformers import AutoProcessor, GroundingDinoForObjectDetection

        model_id = MODEL_IDS.get(variant, variant)
        self.policy = DevicePolicy.resolve(device)
        self.model_id = model_id
        try:
            self._processor = pretrained(AutoProcessor, model_id)
            self._model = (
                pretrained(GroundingDinoForObjectDetection, model_id).to(self.policy.torch_device).eval()
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed("Could not load Grounding DINO", model=model_id, cause=str(exc)) from exc
        logger.info("Grounding DINO %s ready on %s", model_id, self.policy.describe())

    def detect(
        self,
        image: Image.Image,
        labels: Sequence[str],
        *,
        box_threshold: float = 0.25,
        text_threshold: float = 0.25,
    ) -> list[Detection]:
        """Detect every named class in the image."""
        requested = [label for label in labels if label and label.strip()]
        if not requested:
            raise ValidationFailed("No classes to detect")

        width, height = image.size
        detections: list[Detection] = []

        for start in range(0, len(requested), CLASSES_PER_CAPTION):
            batch = requested[start : start + CLASSES_PER_CAPTION]
            inputs = self._processor(images=image, text=_caption(batch), return_tensors="pt").to(
                self.policy.torch_device
            )

            try:
                with self.policy.inference():
                    outputs = self._model(**inputs)
                results = self._processor.post_process_grounded_object_detection(
                    outputs,
                    inputs["input_ids"],
                    threshold=box_threshold,
                    text_threshold=text_threshold,
                    target_sizes=[(height, width)],
                )[0]
            except Exception as exc:  # noqa: BLE001
                raise InferenceFailed(
                    "Grounding DINO inference failed", classes=len(batch), cause=str(exc)
                ) from exc

            phrases = results.get("text_labels") or results.get("labels") or []
            for box, score, phrase in zip(results["boxes"], results["scores"], phrases):
                matched = _match(str(phrase), batch)
                if matched is None:
                    continue
                x1, y1, x2, y2 = (float(v) for v in box.tolist())
                try:
                    detections.append(
                        Detection(label=matched, box=BBox.from_xyxy(x1, y1, x2, y2), score=float(score))
                    )
                except ValidationFailed:
                    logger.debug("Dropping degenerate box for %r", matched)
        return detections

    def close(self) -> None:
        self._model = None
        self._processor = None
        self.policy.release()


class RTDetrDetector:
    """RT-DETRv2: a fast detector for COCO's 80 classes, with no extra to install.

    Only detections whose COCO name matches one of the requested classes are
    kept, the same contract as the Ultralytics weights it stands in for.
    """

    def __init__(self, *, weights: str = "rtdetr-v2-r18", device: str = "auto") -> None:
        from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection

        self.policy = DevicePolicy.resolve(device)
        self.model_id = DETECTORS.get(weights, weights)
        try:
            self._processor = pretrained(AutoImageProcessor, self.model_id)
            self._model = (
                pretrained(RTDetrV2ForObjectDetection, self.model_id).to(self.policy.torch_device).eval()
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed("Could not load RT-DETRv2", model=self.model_id, cause=str(exc)) from exc
        self._names: dict[int, str] = dict(self._model.config.id2label)
        logger.info("RT-DETRv2 %s ready on %s", self.model_id, self.policy.describe())

    def detect(
        self, image: Image.Image, labels: Sequence[str], *, box_threshold: float = 0.25
    ) -> list[Detection]:
        """Detect the requested classes among the 80 the model knows."""
        requested = [label for label in labels if label and label.strip()]
        if not requested:
            raise ValidationFailed("No classes to detect")
        width, height = image.size
        inputs = self._processor(images=image.convert("RGB"), return_tensors="pt").to(
            self.policy.torch_device
        )
        try:
            with self.policy.inference():
                outputs = self._model(**inputs)
            results = self._processor.post_process_object_detection(
                outputs, threshold=box_threshold, target_sizes=[(height, width)]
            )[0]
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("RT-DETRv2 inference failed", cause=str(exc)) from exc
        detections: list[Detection] = []
        answers = model_classes(self._names.values(), requested)
        for box, score, label_id in zip(results["boxes"], results["scores"], results["labels"]):
            matched = answers.get(self._names[int(label_id)])
            if matched is None:
                continue
            x1, y1, x2, y2 = (float(v) for v in box.tolist())
            try:
                detections.append(
                    Detection(label=matched, box=BBox.from_xyxy(x1, y1, x2, y2), score=float(score))
                )
            except ValidationFailed:
                logger.debug("Dropping degenerate box for %r", matched)
        return detections
