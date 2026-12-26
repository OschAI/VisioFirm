"""EoMT, through ``transformers``: scenes from *queries*, each a mask and a guess of the mask's class."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator

import torch
from PIL import Image
from torch.nn.functional import interpolate
from transformers import AutoImageProcessor, EomtForUniversalSegmentation
from transformers.image_transforms import get_size_with_aspect_ratio

from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained
from visiofirm.inference.scene_models import class_map, working_size
from visiofirm.inference.semantic import ClassMap

logger = logging.getLogger(__name__)

# The weights that take a whole picture get square windows of one longer than this times its
# short side: shrunk to fit, a panorama would be a few rows of pixels. Measured on three
# photographs side by side, windows give an mIoU of 60 where the whole gives 46.
LONGEST = 2.0
# Classes of COCO that ADE20K, and most projects, call by another name.
ALSO = {"pavement": "pavement;sidewalk", "couch": "couch;sofa"}


class EomtScene:
    def __init__(self, model_id: str, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._name = model_id
        self._processor = pretrained(AutoImageProcessor, model_id)
        self._model = pretrained(EomtForUniversalSegmentation, model_id)
        self._model.to(self.policy.torch_device).eval()
        # COCO panoptic has five kinds of wall ("wall-brick", "wall-other-merged"): one class, "wall".
        plain = [name.partition("-")[0] for _, name in sorted((self._model.config.id2label or {}).items())]
        plain = [ALSO.get(name, name) for name in plain]
        self._names = dict(enumerate(dict.fromkeys(plain)))
        numbers = {name: index for index, name in self._names.items()}
        self._folded = torch.tensor([numbers[name] for name in plain], device=self.policy.torch_device)
        logger.info("Semantic model %s ready on %s", model_id, self.policy.describe())

    def predict(self, image: Image.Image) -> ClassMap:
        height, width = working_size(image)
        longest = 1.0 if self._processor.do_split_image else LONGEST
        with running(self._name):
            total = torch.zeros((len(self._names), height, width), device=self.policy.torch_device)
            seen = torch.zeros((height, width), device=self.policy.torch_device)
            # One window at a time, so that a panorama takes no more memory than a photograph.
            for left, top, right, bottom in windows(image.width, image.height, longest):
                rows = slice(top * height // image.height, math.ceil(bottom * height / image.height))
                columns = slice(left * width // image.width, math.ceil(right * width / image.width))
                size = (rows.stop - rows.start, columns.stop - columns.start)
                total[:, rows, columns] += self._probabilities(image.crop((left, top, right, bottom)), size)
                seen[rows, columns] += 1
            return class_map(total.div_(seen), image, self._names)

    def _probabilities(self, window: Image.Image, size: tuple[int, int]) -> torch.Tensor:
        """How likely each class is at each pixel: the queries' guesses, each weighted by its mask there."""
        inputs = self._processor(images=window, do_split_image=False, return_tensors="pt")
        pixels = inputs["pixel_values"].to(self.policy.torch_device)
        with self.policy.inference():
            found = self._model(pixel_values=pixels)
        masks = interpolate(found.masks_queries_logits.float(), size=pixels.shape[-2:], mode="bilinear")
        edges = self._processor.size
        rows, columns = get_size_with_aspect_ratio(
            (window.height, window.width), edges["shortest_edge"], edges["longest_edge"]
        )
        # The rest is padding. The last guess is "nothing", which no pixel is given.
        masks = masks[0, :, :rows, :columns].sigmoid()
        guesses = found.class_queries_logits[0].float().softmax(dim=-1)[:, :-1]
        folded = guesses.new_zeros(len(guesses), len(self._names)).index_add_(1, self._folded, guesses)
        scores = torch.einsum("qc,qhw->chw", folded, masks)
        # Where masks overlap the sum can pass 1; where none reaches, it stays low, and the class unsure.
        scores = scores / scores.sum(dim=0).clamp(min=1.0)
        return interpolate(scores[None], size=size, mode="bilinear", align_corners=False)[0]

    def close(self) -> None:
        del self._model, self._processor


def windows(width: int, height: int, longest: float) -> Iterator[tuple[int, int, int, int]]:
    """The whole picture (left, top, right, bottom), or squares along it if it is longer than ``longest`` allows."""
    long, short = max(width, height), min(width, height)
    reach = long if long <= short * longest else short
    count = math.ceil(long / reach)
    for index in range(count):
        start = index * (long - reach) // max(1, count - 1)
        yield (start, 0, start + reach, height) if width >= height else (0, start, width, start + reach)
