"""Pre-annotation orchestration.

Drives the detector over a project's un-annotated images and stores what it
finds as predictions.  The legacy ``PreAnnotator`` owned its own sqlite
connection and embedded the table layout; here persistence belongs to the
repository and this module only decides *what* to run and how to turn model
output into :class:`~visiofirm.domain.Annotation` values.
"""

from __future__ import annotations

import collections
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.registry import DETECTORS
from visiofirm.schemas import PreannotateRequest
from visiofirm.services import semantic
from visiofirm.services.detect import Prompting, prompting
from visiofirm.services.jobs import JobHandle
from visiofirm.services.scenes import require_photographs
from visiofirm.storage import local_path

if TYPE_CHECKING:  # imports torch
    from visiofirm.inference.semantic import ClassMap, SemanticModel

logger = logging.getLogger(__name__)

PROCESSOR_MODE = {
    SetupType.BOUNDING_BOX: "BoundingBox",
    # Oriented models keep their angle there; others give rotation 0.
    SetupType.ORIENTED_BOUNDING_BOX: "OrientedBoundingBox",
    SetupType.VIDEO_DETECTION: "BoundingBox",
    SetupType.SEGMENTATION: "Segmentation",
    SetupType.VIDEO_SEGMENTATION: "Segmentation",
    SetupType.CLASSIFICATION: "Classification",
    # Masks, not boxes: each detection's mask is lifted into a 3D box from the
    # image's depth map (see _to_box3d), as the one-click tool does.
    SetupType.BOUNDING_BOX_3D: "Segmentation",
    # Each detection's mask is painted into the label map; a semantic model
    # answers with the label map itself (see _semantic_model).
    SetupType.SEMANTIC_SEGMENTATION: "Segmentation",
}


def processor_kwargs(request: PreannotateRequest, setup_type: SetupType) -> dict[str, str]:
    """Translate the API request into ImageProcessor construction arguments."""
    if setup_type is SetupType.CLASSIFICATION or request.mode == "clip":
        return {"model_type": "clip"}
    if request.mode == "zero-shot" and request.model in ("tiny", "base"):
        return {"model_type": f"grounding_dino_{request.model}"}
    if request.model in DETECTORS:
        return {"model_type": "rtdetr", "yolo_model_path": request.model}
    return {"model_type": "yolo", "yolo_model_path": request.model}


def mask_to_polygon(mask: np.ndarray, *, epsilon_factor: float = 0.002) -> Polygon | None:
    """Largest external contour of a binary mask, lightly simplified."""
    binary = (mask > 0).astype(np.uint8)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    if len(largest) < 3:
        return None
    if len(largest) > 15:
        epsilon = epsilon_factor * cv2.arcLength(largest, closed=True)
        simplified = cv2.approxPolyDP(largest, epsilon, closed=True)
        if len(simplified) >= 3:
            largest = simplified
    try:
        return Polygon.from_flat(largest.reshape(-1, 2).astype(float).flatten().tolist())
    except ValidationFailed:
        return None


def to_annotations(results: dict, setup_type: SetupType) -> list[Annotation]:
    """Map raw model output onto the project's geometry."""
    labels = list(results.get("labels", []))
    scores = list(results.get("scores", []))

    if setup_type is SetupType.CLASSIFICATION:
        if not labels:
            return []
        return [
            Annotation(
                label=str(labels[0]),
                kind=AnnotationKind.CLASSIFICATION,
                confidence=float(scores[0]) if scores else 0.0,
            )
        ]

    boxes = results.get("boxes", [])
    rotations = results.get("rotations") or []
    masks = results.get("masks")
    if setup_type.is_semantic:
        return semantic.from_instances(list(masks) if masks is not None else [], labels, scores)
    want_polygons = setup_type.kind is AnnotationKind.POLYGON

    annotations: list[Annotation] = []
    for index, label in enumerate(labels):
        confidence = float(scores[index]) if index < len(scores) else 0.0
        polygon = None
        if want_polygons and masks is not None and index < len(masks):
            polygon = mask_to_polygon(masks[index])

        try:
            if want_polygons:
                if polygon is None:
                    continue
                annotations.append(
                    Annotation(
                        label=str(label), kind=AnnotationKind.POLYGON, polygon=polygon, confidence=confidence
                    )
                )
            else:
                if index >= len(boxes):
                    continue
                x1, y1, x2, y2 = (float(v) for v in boxes[index][:4])
                annotations.append(
                    Annotation(
                        label=str(label),
                        kind=setup_type.kind,
                        box=BBox.from_xyxy(x1, y1, x2, y2),
                        rotation=float(rotations[index]) if index < len(rotations) else 0.0,
                        confidence=confidence,
                    )
                )
        except ValidationFailed as exc:
            logger.debug("Dropping degenerate detection for %r: %s", label, exc.detail)
    return annotations


def _to_box3d(repo: ProjectRepository, path: str, results: dict, *, device: str) -> list[Annotation]:
    """Lift each detection's mask into a metric 3D box.

    The depth map is estimated once per image (and cached); each mask then
    gets a box fitted to the depth inside it, sized and turned the way the
    object faces. A detection whose mask has no usable depth -- too small, or
    on sky -- is dropped rather than failing the image.
    """
    from visiofirm.services.depth import lift_object

    masks = results.get("masks")
    if masks is None:
        return []
    found: list[Annotation] = []
    for label, score, mask in zip(results["labels"], results["scores"], masks, strict=False):
        if not np.any(mask > 0):
            continue
        try:
            box3d = lift_object(repo, path, mask > 0, device=device)
        except (InferenceFailed, ValidationFailed) as exc:
            logger.debug("No 3D box for %r: %s", label, exc)
            continue
        found.append(
            Annotation(label=str(label), kind=AnnotationKind.BOX3D, box3d=box3d, confidence=float(score))
        )
    return found


def _semantic_model(request: PreannotateRequest, setup_type: SetupType) -> SemanticModel | None:
    """The semantic model a semantic project's run uses, if it names one.

    Anything else -- an open-vocabulary detector, an instance-segmentation
    weight -- runs as on an instance project, its masks painted into the map.
    """
    if not setup_type.is_semantic:
        return None
    from visiofirm.inference.semantic import load

    return load(request.model, device=request.device)


def from_class_map(found: ClassMap, plan: Prompting) -> list[Annotation]:
    """A semantic model's classes, named as the project names them.

    A model class matches a class (or its ``prompt_map`` phrase) of the same
    name; ADE20K names several classes at once ("person;individual"), and any
    of them will do.
    """

    def project_label(name: str) -> str | None:
        aliases = (alias.strip().lower() for alias in re.split(r"[;,]", name))
        return next((plan.to_class[a] for a in aliases if a in plan.to_class), None)

    return semantic.from_class_map(found.classes, found.names, found.scores, project_label)


def pending_images(repo: ProjectRepository) -> list[tuple[int, str]]:
    """Images with neither human annotations nor predictions yet.

    Virtual video-frame paths (``clip.mp4#12``) are excluded: they are database
    rows, not files on disk.
    """
    statuses = {s.image_id: s for s in repo.image_statuses()}
    return [
        (image.image_id, image.path)
        for image in repo.images()
        if "#" not in image.path
        and (s := statuses.get(image.image_id)) is not None
        and not s.annotated
        and not s.predicted
    ]


def scoped_images(repo: ProjectRepository, filenames: list[str]) -> list[tuple[int, str]]:
    """The named images, in the order given; unknown names are an error."""
    by_name = {Path(r.path).name: r for r in repo.images() if "#" not in r.path}
    missing = [n for n in filenames if n not in by_name]
    if missing:
        raise ValidationFailed("Images not in project", images=missing[:20], count=len(missing))
    return [(by_name[n].image_id, by_name[n].path) for n in dict.fromkeys(filenames)]


def run_preannotation(
    repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle
) -> dict[str, int]:
    """Detect objects in the pending (or the named) images and store the results.

    ``request.images`` limits the run to those files -- annotated or not, with
    their earlier predictions replaced -- and ``request.classes`` /
    ``request.prompt_map`` choose what is asked for and how.
    """
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

    setup_type = repo.setup_type
    require_photographs(repo)
    classes = repo.classes()
    if not classes:
        raise ValidationFailed("Project has no classes to detect", project=repo.info().name)
    plan = prompting(classes, only=request.classes, prompt_map=request.prompt_map)

    targets = scoped_images(repo, request.images) if request.images else pending_images(repo)
    if not targets:
        return {"processed": 0, "skipped": 0, "predictions": 0, "by_class": {}}

    model = _semantic_model(request, setup_type)
    processor = (
        None
        if model is not None
        else ImageProcessor(
            device=request.device,
            box_threshold=request.box_threshold,
            segmenter=request.segmenter,
            **processor_kwargs(request, setup_type),
        )
    )
    classes_str = plan.caption
    mode = PROCESSOR_MODE[setup_type]
    origin = f"model:{request.model if model else processor_kwargs(request, setup_type)['model_type']}"

    processed = skipped = stored = 0
    # Per class, so a caller (an agent, say) can report the run without
    # reading back every image's predictions.
    by_class: collections.Counter[str] = collections.Counter()
    try:
        for index, (image_id, path) in enumerate(targets, start=1):
            handle.raise_if_cancelled()
            try:
                with Image.open(local_path(path)) as handle_image:
                    image = handle_image.convert("RGB")
                if model is not None:
                    found = from_class_map(model.predict(image), plan)
                else:
                    results = processor.process_image(
                        image=image,
                        classes_str=classes_str,
                        mode=mode,
                        box_threshold=request.box_threshold,
                    )
                    results["labels"] = [plan.label_of(str(label)) for label in results.get("labels", [])]
                    if setup_type.is_3d:
                        found = _to_box3d(repo, path, results, device=request.device)
                    else:
                        found = to_annotations(results, setup_type)
                if request.images:
                    repo.discard_predictions(image_ids=[image_id])
                stored += repo.add_predictions(image_id, found, origin=origin)
                by_class.update(str(a.label) for a in found)
                processed += 1
            except Exception:  # noqa: BLE001 - one bad image must not end the run
                logger.exception("Pre-annotation failed for %s", path)
                skipped += 1
            handle.progress(index / len(targets) * 100, f"{index}/{len(targets)} images")
    finally:
        (model or processor).policy.release()

    return {
        "processed": processed,
        "skipped": skipped,
        "predictions": stored,
        "by_class": dict(by_class.most_common()),
    }
