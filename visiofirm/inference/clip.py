"""CLIP zero-shot labelling.

Replaces the ``openai_clip`` package, unreleased since 2021, whose
``from pkg_resources import packaging`` broke outright under setuptools >= 81
and forced a ``setuptools<81`` pin on the whole project.  ``transformers``
serves the same OpenAI weights and is already a dependency.

The scoring also changes, deliberately.  The old code took a raw dot product of
unnormalised embeddings and softmaxed it::

    similarities = (image_features @ text_features.T).softmax(dim=-1)[0]

CLIP's similarity is defined on L2-normalised embeddings scaled by a learned
temperature.  ``logits_per_image`` applies both, so confidences here are
calibrated where the previous ones were an arbitrary monotonic transform.
Rankings are usually the same; the numbers are not.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.hub import pretrained

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "openai/clip-vit-base-patch32"


@dataclass(frozen=True, slots=True)
class LabelScore:
    label: str
    score: float


class ClipLabeler:
    """Scores an image against candidate labels."""

    def __init__(self, *, model_id: str = DEFAULT_MODEL, device: str = "auto") -> None:
        from transformers import CLIPModel, CLIPProcessor

        self.policy = DevicePolicy.resolve(device)
        self.model_id = model_id
        try:
            self._model = pretrained(CLIPModel, model_id).to(self.policy.torch_device).eval()
            self._processor = pretrained(CLIPProcessor, model_id)
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed("Could not load CLIP", model=model_id, cause=str(exc)) from exc
        logger.info("CLIP %s ready on %s", model_id, self.policy.describe())

    def rank(self, image: Image.Image, labels: Sequence[str]) -> list[LabelScore]:
        """Score every label, most likely first."""
        candidates = [label for label in labels if label and label.strip()]
        if not candidates:
            raise ValidationFailed("No candidate labels to rank")

        prompts = [f"a photo of a {label}" for label in candidates]
        inputs = self._processor(text=prompts, images=image, return_tensors="pt", padding=True).to(
            self.policy.torch_device
        )

        with self.policy.inference():
            probabilities = self._model(**inputs).logits_per_image.softmax(dim=-1)[0]

        scored = [
            LabelScore(label, float(probability))
            for label, probability in zip(candidates, probabilities.tolist())
        ]
        return sorted(scored, key=lambda item: item.score, reverse=True)

    def best(self, image: Image.Image, labels: Sequence[str]) -> LabelScore:
        """The single most likely label."""
        return self.rank(image, labels)[0]

    def close(self) -> None:
        self._model = None
        self._processor = None
        self.policy.release()
