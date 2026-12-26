"""RT-DETRv2, through ``transformers``: a fast detector for COCO's 80 classes that needs no extra."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from PIL import Image
from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection

from visiofirm.inference.boxes import objects
from visiofirm.inference.class_names import model_classes
from visiofirm.inference.detection import Found
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained

logger = logging.getLogger(__name__)


class RTDetr:
    """Keeps the objects whose COCO name matches one of the classes asked for."""

    draws_masks = False
    finds_joints = False

    def __init__(self, model_id: str, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._processor = pretrained(AutoImageProcessor, model_id)
        self._model = pretrained(RTDetrV2ForObjectDetection, model_id)
        self._model.to(self.policy.torch_device).eval()
        self._names: dict[int, str] = {int(k): str(v) for k, v in (self._model.config.id2label or {}).items()}
        logger.info("RT-DETRv2 %s ready on %s", model_id, self.policy.describe())

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        with running("RT-DETRv2"):
            inputs = self._processor(images=image, return_tensors="pt").to(self.policy.torch_device)
            with self.policy.inference():
                outputs = self._model(**inputs)
            [result] = self._processor.post_process_object_detection(
                outputs, threshold=threshold, target_sizes=[(image.height, image.width)]
            )
            asked = model_classes(self._names.values(), labels)
            named = [asked.get(self._names[number]) for number in result["labels"].tolist()]
            return objects(named, result["scores"].tolist(), result["boxes"].tolist())

    def close(self) -> None:
        del self._model, self._processor
