"""Pre-annotation orchestration.

Drives the detector over a project's un-annotated images and stores what it
finds as predictions.  The legacy ``PreAnnotator`` owned its own sqlite
connection and embedded the table layout; here persistence belongs to the
repository and this module only decides *what* to run and how to turn model
output into :class:`~visiofirm.domain.Annotation` values.
"""

from __future__ import annotations

import logging

import cv2
import numpy as np
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.schemas import PreannotateRequest
from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

_PROCESSOR_MODE = {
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
}


def _processor_kwargs(request: PreannotateRequest, setup_type: SetupType) -> dict[str, str]:
    """Translate the API request into ImageProcessor construction arguments."""
    if setup_type is SetupType.CLASSIFICATION or request.mode == "clip":
        return {"model_type": "clip"}
    if request.mode == "zero-shot" and request.model in ("tiny", "base"):
        return {"model_type": f"grounding_dino_{request.model}"}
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


def _to_annotations(results: dict, setup_type: SetupType) -> list[Annotation]:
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
            box3d = lift_object(repo, path, mask > 0, device=None if device == "auto" else device)
        except (InferenceFailed, ValidationFailed) as exc:
            logger.debug("No 3D box for %r: %s", label, exc)
            continue
        found.append(
            Annotation(label=str(label), kind=AnnotationKind.BOX3D, box3d=box3d, confidence=float(score))
        )
    return found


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


def run_preannotation(
    repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle
) -> dict[str, int]:
    """Detect objects in every pending image and store the results."""
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

    setup_type = repo.setup_type
    classes = repo.classes()
    if not classes:
        raise ValidationFailed("Project has no classes to detect", project=repo.info().name)

    targets = pending_images(repo)
    if not targets:
        return {"processed": 0, "skipped": 0, "predictions": 0}

    processor = ImageProcessor(
        device=request.device,
        box_threshold=request.box_threshold,
        segmenter=request.segmenter,
        **_processor_kwargs(request, setup_type),
    )
    classes_str = ", ".join(classes)
    mode = _PROCESSOR_MODE[setup_type]

    processed = skipped = stored = 0
    try:
        for index, (image_id, path) in enumerate(targets, start=1):
            handle.raise_if_cancelled()
            try:
                with Image.open(path) as handle_image:
                    image = handle_image.convert("RGB")
                results = processor.process_image(
                    image=image,
                    classes_str=classes_str,
                    mode=mode,
                    box_threshold=request.box_threshold,
                )
                if setup_type.is_3d:
                    found = _to_box3d(repo, path, results, device=request.device)
                else:
                    found = _to_annotations(results, setup_type)
                stored += repo.add_predictions(image_id, found)
                processed += 1
            except Exception:  # noqa: BLE001 - one bad image must not end the run
                logger.exception("Pre-annotation failed for %s", path)
                skipped += 1
            handle.progress(index / len(targets) * 100, f"{index}/{len(targets)} images")
    finally:
        processor.policy.release()

    return {"processed": processed, "skipped": skipped, "predictions": stored}
