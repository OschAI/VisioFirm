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
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image

from visiofirm import actor
from visiofirm.annotypes import AnnotationType
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.fields import ClassSchema, dump_values, load_values, reconcile_values
from visiofirm.inference.registry import DETECTORS
from visiofirm.schemas import PreannotateRequest
from visiofirm.services import semantic
from visiofirm.services.detect import Prompting, prompting
from visiofirm.services.jobs import Job, JobBackend, JobHandle, out_of_gpu_memory
from visiofirm.services.scenes import require_photographs
from visiofirm.storage import local_path

if TYPE_CHECKING:  # imports torch
    from visiofirm.inference.semantic import ClassMap, SemanticModel

logger = logging.getLogger(__name__)

# What the image processor is asked for, by the geometry the task stores.
PROCESSOR_MODE = {
    AnnotationKind.RECT: "BoundingBox",
    # Oriented models keep their angle there; others give rotation 0.
    AnnotationKind.OBBOX: "OrientedBoundingBox",
    AnnotationKind.POLYGON: "Segmentation",
    AnnotationKind.CLASSIFICATION: "Classification",
    # Masks, not boxes: each detection's mask is lifted into a 3D box from the
    # image's depth map (see _to_box3d), as the one-click tool does.
    AnnotationKind.BOX3D: "Segmentation",
    # Each detection's mask is painted into the label map; a semantic model
    # answers with the label map itself (see _semantic_model).
    AnnotationKind.MASK: "Segmentation",
    # YOLO-pose weights via the optional [ultralytics] extra: boxes and joints.
    AnnotationKind.KEYPOINTS: "Pose",
}


def processor_mode(kind: AnnotationType) -> str:
    """The processor's mode for a task of ``kind``; a type no model can fill is refused."""
    mode = PROCESSOR_MODE.get(kind.kind)
    if mode is None or not kind.preannotators:
        raise ValidationFailed(f"No model can pre-annotate {kind.label} tasks yet", type=kind.key)
    return mode


def processor_kwargs(request: PreannotateRequest, kind: AnnotationType) -> dict[str, str]:
    """Translate the API request into ImageProcessor construction arguments."""
    if kind.scope == "item" or request.mode == "clip":
        return {"model_type": "clip"}
    if kind.kind is AnnotationKind.KEYPOINTS:
        # Pose detection is optional: a YOLO-pose weight, through [ultralytics].
        weight = request.model if request.model not in ("tiny", "base") else "yolo26n-pose.pt"
        return {"model_type": "yolo", "yolo_model_path": weight}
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


def _to_keypoints(results: dict) -> list[Annotation]:
    """Pose detections: one keypoints annotation per detection with a placed joint."""
    import json

    labels = list(results.get("labels", []))
    scores = list(results.get("scores", []))
    boxes = results.get("boxes", [])
    poses = results.get("keypoints") or []
    found: list[Annotation] = []
    for index, label in enumerate(labels):
        if index >= len(poses):
            continue
        rows = list(poses[index])
        points = []
        for row in rows:
            values = [float(v) for v in row]
            if len(values) < 2:
                continue
            v = int(values[2]) if len(values) >= 3 else 2
            if v not in (0, 1, 2):
                v = 2 if v > 0 else 0
            points.append([values[0], values[1], v])
        if not points or not any(point[2] > 0 for point in points):
            continue
        box = None
        if index < len(boxes):
            x1, y1, x2, y2 = (float(v) for v in boxes[index][:4])
            try:
                box = BBox.from_xyxy(x1, y1, x2, y2)
            except ValidationFailed:
                box = None
        geometry: dict[str, object] = {"points": points}
        if box is not None:
            geometry["bbox"] = list(box.xywh)
        found.append(
            Annotation(
                label=str(label),
                kind=AnnotationKind.KEYPOINTS,
                box=box,
                geometry=json.dumps(geometry, separators=(",", ":")),
                confidence=float(scores[index]) if index < len(scores) else 0.0,
            )
        )
    return found


def _fit_schema(found: list[Annotation], schemas: dict[str, ClassSchema]) -> list[Annotation]:
    """Keep predictions that fit their class: matching skeleton count, valid defaults."""
    from visiofirm.annotypes.keypoints import points_of

    kept: list[Annotation] = []
    for annotation in found:
        schema = schemas.get(annotation.label)
        if (
            annotation.kind is AnnotationKind.KEYPOINTS
            and schema is not None
            and schema.skeleton is not None
            and len(points_of(annotation)) != len(schema.skeleton.points)
        ):
            continue
        defs = schema.attributes if schema is not None else ()
        values = reconcile_values(defs, load_values(annotation.attributes))
        kept.append(replace(annotation, attributes=dump_values(values)))
    return kept


def to_annotations(results: dict, kind: AnnotationType) -> list[Annotation]:
    """Map raw model output onto the task's geometry."""
    labels = list(results.get("labels", []))
    scores = list(results.get("scores", []))

    if kind.scope == "item":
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
    if kind.kind is AnnotationKind.MASK:
        return semantic.from_instances(list(masks) if masks is not None else [], labels, scores)
    if kind.kind is AnnotationKind.KEYPOINTS:
        return _to_keypoints(results)
    want_polygons = kind.kind is AnnotationKind.POLYGON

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
                        kind=kind.kind,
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


def _semantic_model(request: PreannotateRequest, kind: AnnotationType) -> SemanticModel | None:
    """The semantic model a semantic project's run uses, if it names one.

    Anything else -- an open-vocabulary detector, an instance-segmentation
    weight -- runs as on an instance project, its masks painted into the map.
    """
    if kind.kind is not AnnotationKind.MASK:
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


def run_model(request: PreannotateRequest, kind: AnnotationType, kwargs: dict[str, str]) -> str:
    """The model a run names: the requested weight, or the family behind a preset name."""
    if kind.scope == "item" or request.mode == "clip":
        return "clip"
    if kwargs["model_type"] == "yolo":
        return kwargs["yolo_model_path"]
    if kwargs["model_type"].startswith("grounding_dino"):
        return f"grounding-dino-{request.model}"
    return request.model


def run_parameters(request: PreannotateRequest) -> dict[str, object]:
    """What a pre-annotation run was asked to do, with the image list counted rather than stored."""
    data = request.model_dump(mode="json", exclude_none=True, exclude={"images"})
    if request.images:
        data["images"] = len(request.images)
    return data


def start_preannotation(
    jobs: JobBackend, repo: ProjectRepository, request: PreannotateRequest, user_id: int
) -> Job:
    """Run the detector over the project's images in the background, as whoever asked."""
    who = actor.for_user(user_id)

    def work(handle: JobHandle) -> object:
        with actor.acting_as(who):
            return run_preannotation(repo, request, handle)

    return jobs.submit(
        "preannotate",
        f"preannotate:{repo.folder}",
        work,
        # Lets a worker process pick this up; a closure cannot cross a process
        # boundary, so services.tasks rebuilds the run from this payload.
        payload={
            "project": repo.folder,
            "request": request.model_dump(mode="json"),
            "user_id": who.user_id,
            "actor_kind": who.kind,
            "session_id": who.session_id,
            "channel": who.channel,
        },
        project=repo.folder,
    )


def run_preannotation(
    repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle
) -> dict[str, int]:
    """Detect objects in the pending (or the named) images and store the results.

    ``request.images`` limits the run to those files -- annotated or not, with
    their earlier predictions replaced -- and ``request.classes`` /
    ``request.prompt_map`` choose what is asked for and how.
    """
    # One task at a time: the one named, else the first, whose pending images are its own.
    repo = repo.for_task(request.task or repo.task)
    kind = repo.task.type
    if kind.key == "text_region":
        from visiofirm.services.ocr import run_ocr_preannotation

        return run_ocr_preannotation(repo, request, handle)
    if request.mode == "ocr":
        raise ValidationFailed("OCR pre-annotation only fills a text region task", type=kind.key)
    # Imported here, not at the top: the platform install has no torch, and OCR runs never need it.
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

    mode = processor_mode(kind)
    require_photographs(repo)
    classes = repo.classes()
    if not classes:
        raise ValidationFailed("Project has no classes to detect", project=repo.info().name)
    plan = prompting(classes, only=request.classes, prompt_map=request.prompt_map)

    targets = scoped_images(repo, request.images) if request.images else pending_images(repo)
    if not targets:
        return {"processed": 0, "skipped": 0, "predictions": 0, "by_class": {}}

    model = _semantic_model(request, kind)
    kwargs = processor_kwargs(request, kind)
    processor = (
        None
        if model is not None
        else ImageProcessor(
            device=request.device,
            box_threshold=request.box_threshold,
            segmenter=request.segmenter,
            **kwargs,
        )
    )
    classes_str = plan.caption
    schemas = repo.class_schemas()
    origin = f"model:{request.model if model else kwargs['model_type']}"
    from visiofirm.actor import current as current_actor
    from visiofirm.services import runs

    run = runs.create_run(
        repo,
        kind="preannotate",
        model=run_model(request, kind, kwargs),
        parameters=run_parameters(request),
        origin=origin,
        task_id=repo.task.task_id,
        user_id=current_actor().user_id,
    )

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
                    if kind.kind is AnnotationKind.BOX3D:
                        found = _to_box3d(repo, path, results, device=request.device)
                    else:
                        found = to_annotations(results, kind)
                found = _fit_schema(found, schemas)
                if request.images:
                    repo.discard_predictions(image_ids=[image_id])
                stored += repo.add_predictions(image_id, found, origin=origin, run_id=run.id)
                by_class.update(str(a.label) for a in found)
                processed += 1
            except Exception as exc:  # noqa: BLE001 - one bad image must not end the run
                # Out of GPU memory, every image after it fails too: stop, so the
                # run can be resumed on the CPU from the images still pending.
                if out_of_gpu_memory(exc):
                    raise
                logger.exception("Pre-annotation failed for %s", path)
                skipped += 1
            handle.progress(
                index / len(targets) * 100,
                f"{index}/{len(targets)} images",
                done=index,
                total=len(targets),
                items="images",
            )
    finally:
        (model or processor).policy.release()

    return {
        "processed": processed,
        "skipped": skipped,
        "predictions": stored,
        "by_class": dict(by_class.most_common()),
    }
