"""Ultralytics' models, with the ``ultralytics`` extra. Only this module runs them."""

from __future__ import annotations

import logging
import math
import threading
import warnings
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import cv2
import numpy as np
from PIL import Image

from visiofirm.core.arrays import Bytes, Floats, Integers, Truths
from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.boxes import box_of
from visiofirm.inference.class_names import model_classes
from visiofirm.inference.detection import Found
from visiofirm.inference.failures import loading, running
from visiofirm.inference.weights import fetch_asset, get_or_download_model, require_ultralytics

if TYPE_CHECKING:
    from torch import Tensor

logger = logging.getLogger(__name__)

# The TorchScript text encoders Ultralytics prompts YOLOE with, by the family
# the model names. CLIP variants come from the `clip` package, which keeps its
# own cache.
_TEXT_ENCODERS = {"mobileclip": "mobileclip_blt.ts", "mobileclip2": "mobileclip2_b.ts"}
FINDS_OBJECTS = frozenset({"detect", "segment", "obb", "pose"})

# Which of a model's classes to keep, and what to call each.
Naming = Callable[[Sequence[str]], Mapping[str, str]]


class _Dense(Protocol):
    data: Tensor


class _Told(Protocol):
    cls: Tensor
    conf: Tensor


class _Boxes(_Told, Protocol):
    xyxy: Tensor


class _Oriented(_Told, Protocol):
    xyxyxyxy: Tensor
    xywhr: Tensor


class _Result(Protocol):
    """An answer of Ultralytics, of which each task fills a part."""

    names: Mapping[int, str]
    boxes: _Boxes | None
    obb: _Oriented | None
    masks: _Dense | None
    keypoints: _Dense | None
    semantic_mask: _Dense | None
    depth: _Dense | None


class _Model(Protocol):
    task: str
    names: Mapping[int, str]
    model: object

    def predict(self, source: Image.Image | Bytes, **_how: str | float) -> list[_Result]: ...

    def set_classes(self, classes: list[str]) -> None: ...


class Yolo:
    """One weight, whatever its task: ``detect``, ``segment``, ``obb``, ``pose``, ``semantic`` or ``depth``."""

    def __init__(self, weights: str, *, device: str = "auto") -> None:
        require_ultralytics()  # before torch, whose absence would be told as that of another extra
        from visiofirm.inference.device import DevicePolicy

        self.policy = DevicePolicy.resolve(device)
        self.weights = weights
        self.name = Path(weights).name  # for people, who are not told where the server keeps it
        path = get_or_download_model(weights)
        with loading(self.name):
            from ultralytics.models import YOLO

            self._model = cast(_Model, YOLO(path))
        self.task = self._model.task
        # Its predictor keeps the picture it is at, and the prompt is the model's: one at a time.
        self._turn = threading.RLock()
        self._prompt: list[str] = []
        logger.info("%s ready on %s", weights, self.policy.describe())

    def require(self, tasks: Collection[str], lack: str) -> None:
        """Let go of a weight that is made for none of ``tasks``, before it answers nothing on every picture."""
        if self.task not in tasks:
            self.close()
            raise ValidationFailed(
                f"{self.name} is a model for another task ({self.task}): {lack}",
                model=self.name,
                task=self.task,
            )

    @property
    def names(self) -> dict[int, str]:
        return dict(self._model.names)

    def dense(self, image: Image.Image | Bytes) -> Floats | Integers:
        """The value a semantic or a depth model gives each pixel of an RGB picture, or a BGR array."""
        with self._turn, running(self.name):
            [result] = self._model.predict(image, device=self.policy.device, verbose=False)
            answer = result.semantic_mask if self.task == "semantic" else result.depth
            if answer is None:
                raise InferenceFailed(f"{self.name} gives no value to each pixel", model=self.name)
            values: Floats | Integers = answer.data.cpu().numpy()
            return values

    def objects(
        self,
        image: Image.Image | Bytes,
        naming: Naming,
        *,
        threshold: float = 0.25,
        prompt: Sequence[str] = (),
    ) -> list[Found]:
        """The objects of an RGB picture, or a BGR array, whose classes ``naming`` keeps."""
        with self._turn, running(self.name):
            if prompt:
                self._look_for(list(prompt))
            [result] = self._model.predict(
                image, conf=threshold, device=self.policy.device, verbose=False, retina_masks=True
            )
            called = naming(list(result.names.values()))
            # Oriented heads answer in ``obb`` and leave ``boxes`` empty.
            told: _Told | None = result.obb if result.boxes is None else result.boxes
            labels = [] if told is None else [called.get(result.names[int(one)]) for one in told.cls.tolist()]
            kept = [(at, label) for at, label in enumerate(labels) if label is not None]
            if result.obb is not None:
                return _turned(kept, result.obb)
            return (
                [] if result.boxes is None else _upright(kept, result.boxes, result.masks, result.keypoints)
            )

    def _look_for(self, labels: list[str]) -> None:
        """Tell an open-vocabulary model which classes to look for: it finds those and nothing else.

        A model of a fixed vocabulary is left as it is, a prompt-free YOLOE too.
        """
        from ultralytics.nn.tasks import WorldModel, YOLOEModel

        network = self._model.model
        if self._prompt == labels or not isinstance(network, WorldModel | YOLOEModel):
            return
        with loading(f"the text encoder of {self.name}"), warnings.catch_warnings():
            # Ultralytics loads the encoder with torch.jit, which torch now
            # flags as deprecated; there is nothing to act on from here.
            warnings.filterwarnings("ignore", r"`torch\.jit\.load` is deprecated", FutureWarning)
            if isinstance(network, YOLOEModel):
                _fetch_text_encoder(
                    str(cast(Mapping[str, object], network.yaml).get("text_model", "mobileclip:blt"))
                )
            try:
                self._model.set_classes(labels)
            except AssertionError as exc:
                logger.info("%s keeps its own classes: %s", self.weights, exc)
        self._prompt = labels

    def close(self) -> None:
        del self._model


def _fetch_text_encoder(variant: str) -> None:
    """Put a model's text encoder in Ultralytics' weights folder, where it looks first.

    Left to itself, Ultralytics downloads the encoder (~600 MB) into the
    directory the server happened to start in.
    """
    from ultralytics.utils import SETTINGS

    name = _TEXT_ENCODERS.get(variant.split(":")[0])
    if name is not None:
        fetch_asset(Path(SETTINGS["weights_dir"]) / name)


def _turned(kept: Sequence[tuple[int, str]], told: _Oriented) -> list[Found]:
    """An oriented model's objects: the box as it is turned, and the upright one around it."""
    scores, boxes, corners = told.conf.tolist(), told.xywhr.tolist(), told.xyxyxyxy.cpu()
    found = []
    for at, label in kept:
        x, y, width, height, radians = boxes[at]
        around = box_of([*corners[at].amin(dim=0).tolist(), *corners[at].amax(dim=0).tolist()])
        level = box_of([x - width / 2, y - height / 2, x + width / 2, y + height / 2])
        if around is not None and level is not None:
            # Ultralytics' angle turns clockwise in image coordinates (y
            # down), which is how the editor draws ``rotation`` too.
            found.append(Found(label, scores[at], around, turned=(level, math.degrees(radians))))
    return found


def _upright(
    kept: Sequence[tuple[int, str]], told: _Boxes, masks: _Dense | None, keypoints: _Dense | None
) -> list[Found]:
    scores, boxes = told.conf.tolist(), told.xyxy.tolist()
    joints = [] if keypoints is None else keypoints.data.tolist()
    # Only those kept: a mask is as large as the picture.
    drawn: Truths | None = None if masks is None else (masks.data[[at for at, _ in kept]] > 0).cpu().numpy()
    found = []
    for row, (at, label) in enumerate(kept):
        mask = None if drawn is None else drawn[row]
        box = (None if mask is None else _around(mask)) or box_of(boxes[at])
        if box is not None:
            shown = tuple(_joint(joint) for joint in joints[at]) if joints else ()
            found.append(Found(label, scores[at], box, mask=mask, joints=shown))
    return found


def _around(mask: Truths) -> BBox | None:
    x, y, width, height = cv2.boundingRect(mask.astype(np.uint8))
    return BBox(float(x), float(y), float(width), float(height)) if width and height else None


def _joint(values: Sequence[float]) -> tuple[float, float, float]:
    """A model without confidences is sure of each joint."""
    x, y, *sure = values
    return x, y, sure[0] if sure else 1.0


class YoloDetector:
    """A YOLO weight that finds objects, asked for the project's classes."""

    def __init__(self, weights: str, *, device: str = "auto") -> None:
        self._yolo = Yolo(weights, device=device)
        self._yolo.require(FINDS_OBJECTS, "it finds no objects")
        self.draws_masks = self._yolo.task == "segment"
        self.finds_joints = self._yolo.task == "pose"

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        def naming(names: Sequence[str]) -> Mapping[str, str]:
            return model_classes(names, labels)

        return self._yolo.objects(image, naming, threshold=threshold, prompt=labels)

    def close(self) -> None:
        self._yolo.close()
