"""Which model a request names, and that model at work on the task's pictures."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from PIL import Image

from visiofirm.annotypes import AnnotationType
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.inference import detection, segmentation, semantic
from visiofirm.inference.detection import OPEN_VOCABULARY, Detector, Found
from visiofirm.inference.failures import loading
from visiofirm.inference.loaded import Shared, placed
from visiofirm.inference.registry import resolve
from visiofirm.inference.segmentation import Segmenter
from visiofirm.inference.semantic import SemanticModel
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services.preannotate.prompting import Prompting
from visiofirm.services.preannotate.results import from_class_map, from_objects
from visiofirm.services.scores import score_of, usable, usable_classes

if TYPE_CHECKING:  # torch
    from visiofirm.inference.clip import ClipLabeler

POSE_MODEL = "yolo26n-pose.pt"
_NAME_LENGTH = 100  # an origin is stored in 120 characters
# What detectors answer, as the task stores it: a box, an outline, a label map, a 3D box, joints.
_FROM_OBJECTS = frozenset(
    {
        AnnotationKind.RECT,
        AnnotationKind.OBBOX,
        AnnotationKind.POLYGON,
        AnnotationKind.MASK,
        AnnotationKind.BOX3D,
        AnnotationKind.KEYPOINTS,
    }
)
_NEEDS_MASKS = frozenset({AnnotationKind.POLYGON, AnnotationKind.MASK, AnnotationKind.BOX3D})

# A picture and its path in; the predictions, and how many objects had no score to store, out.
Look = Callable[[Image.Image, str], tuple[list[Annotation], int]]
# Fits a 3D box to one object of the picture at a path, or None where there is no depth.
Lift = Callable[[str, Found], Annotation | None]

_LABELLERS: Shared[ClipLabeler] = Shared()
_SEMANTIC: Shared[SemanticModel] = Shared()
_DETECTORS: Shared[Detector] = Shared()
_SEGMENTERS: Shared[Segmenter] = Shared()


@dataclass(frozen=True, slots=True)
class Choice:
    """The model of a run: what loads it, the origin of its predictions, and the name the run records."""

    family: Literal["clip", "semantic", "detector"]
    weights: str
    origin: str
    model: str


def weight_origin(weight: str) -> str:
    """The origin of what a weight file finds: its name, and for a path a mark that tells one ``best.pt`` from another."""
    name = Path(weight).name
    if name == weight and len(name) <= _NAME_LENGTH:
        return f"model:{name}"
    return f"model:{name[-_NAME_LENGTH:]}@{hashlib.sha256(weight.encode()).hexdigest()[:8]}"


def choose(request: PreannotateRequest, kind: AnnotationType) -> Choice:
    """The model ``request`` names, for a task of ``kind``; a type no model can fill is refused."""
    if kind.scope == "item":
        if request.mode != "clip" and request.model not in OPEN_VOCABULARY:
            raise ValidationFailed(
                f"CLIP names whole pictures, no other model does: {Path(request.model).name} cannot be used here",
                type=kind.key,
            )
        return Choice("clip", "clip", "model:clip", "clip")
    if kind.kind not in _FROM_OBJECTS or not kind.preannotators:
        raise ValidationFailed(f"No model can pre-annotate {kind.label} tasks yet", type=kind.key)
    if request.mode == "clip":
        raise ValidationFailed(
            "CLIP names whole pictures: it only fills a classification task", type=kind.key
        )
    name = request.model
    if kind.kind is AnnotationKind.KEYPOINTS:
        # Pose detection is optional: a YOLO-pose weight, through [ultralytics].
        weights = POSE_MODEL if name in OPEN_VOCABULARY else name
        return Choice("detector", weights, weight_origin(weights), weights)
    if name in OPEN_VOCABULARY:
        return Choice("detector", name, f"model:grounding_dino_{name}", f"grounding-dino-{name}")
    # On a semantic project, any other model runs as on an instance one, its masks painted into the map.
    if kind.kind is AnnotationKind.MASK and semantic.is_semantic(name):
        return Choice("semantic", name, weight_origin(name), name)
    return Choice("detector", name, weight_origin(name), name)


@contextmanager
def looking(
    choice: Choice,
    request: PreannotateRequest,
    kind: AnnotationType,
    plan: Prompting,
    lift: Lift,
    *,
    keep: float = 0.0,
) -> Iterator[Look]:
    """The chosen model, loaded for as long as the block runs and ``keep`` seconds more."""
    device = placed(request.device)
    if choice.family == "clip":
        with _LABELLERS.borrow(device, lambda: _labeller(device), keep=keep) as clip:
            yield lambda image, _path: _labelled(*clip.best(image, plan.prompts), plan)
    elif choice.family == "semantic":
        with _SEMANTIC.borrow(
            (choice.weights, device), lambda: semantic.load_semantic(choice.weights, device=device), keep=keep
        ) as model:
            yield lambda image, _path: _scene(model, image, plan)
    else:
        with (
            _DETECTORS.borrow(
                (choice.weights, device),
                lambda: detection.load_detector(choice.weights, device=device),
                keep=keep,
            ) as detector,
            _outlining(request.segmenter, device, kind, detector, keep) as segmenter,
        ):
            if kind.kind is AnnotationKind.KEYPOINTS and not detector.finds_joints:
                raise ValidationFailed(
                    f"{Path(choice.weights).name} finds no joints: {kind.label} needs a pose model, such as {POSE_MODEL}",
                    model=Path(choice.weights).name,
                )
            yield lambda image, path: _objects(detector, segmenter, request, kind, plan, lift, image, path)


def _labeller(device: str) -> ClipLabeler:
    with loading("CLIP"):
        from visiofirm.inference.clip import ClipLabeler

        return ClipLabeler(device=device)


def _outlining(
    name: str, device: str, kind: AnnotationType, detector: Detector, keep: float
) -> AbstractContextManager[Segmenter | None]:
    """The model that turns boxes into masks, where the task needs them and the detector has none."""
    if kind.kind not in _NEEDS_MASKS or detector.draws_masks:
        return nullcontext()
    name = resolve(name)
    return _SEGMENTERS.borrow(
        (name, device), lambda: segmentation.load_segmenter(name, device=device), keep=keep
    )


def _labelled(label: str, raw: float, plan: Prompting) -> tuple[list[Annotation], int]:
    if (score := score_of(raw)) is None:
        return [], 1
    return [Annotation(plan.label_of(label), AnnotationKind.CLASSIFICATION, confidence=score)], 0


def _scene(model: SemanticModel, image: Image.Image, plan: Prompting) -> tuple[list[Annotation], int]:
    found, lost = usable_classes(model.predict(image))
    return from_class_map(found, plan), lost


def _objects(
    detector: Detector,
    segmenter: Segmenter | None,
    request: PreannotateRequest,
    kind: AnnotationType,
    plan: Prompting,
    lift: Lift,
    image: Image.Image,
    path: str,
) -> tuple[list[Annotation], int]:
    found, lost = usable(detector.detect(image, plan.prompts, request.box_threshold))
    found = [replace(one, label=plan.label_of(one.label)) for one in found]
    if segmenter is not None and found:
        masks = segmenter.segment(image, [one.box for one in found])
        found = [replace(one, mask=mask) for one, mask in zip(found, masks, strict=True)]
    if kind.kind is AnnotationKind.BOX3D:
        return [box for one in found if (box := lift(path, one)) is not None], lost
    return from_objects(found, kind.kind), lost
