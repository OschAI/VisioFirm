"""Class balance: how a project's labels are spread, and what would even them out.

The database counts, per class, how many there are, on how many images, how big,
and (for video) on how many frames and in how many unbroken runs. From that come
the imbalance ratio, the classes that are short, and a few concrete next steps
the dashboard shows and the assistant can act on.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import Connection, case, distinct, func, select

from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation, frame, image, video
from visiofirm.domain import AnnotationKind, Polygon
from visiofirm.schemas import ClassBalance, ClassBalanceRow, SizeBuckets

# COCO's small / medium thresholds, in square pixels.
SMALL_AREA = 32**2
MEDIUM_AREA = 96**2
# A class is short when under half the mean count per class, or when the
# largest class outnumbers it this many times: either alone misses a case
# (two classes 3:1 sit on both sides of half the mean).
UNDER_FACTOR = 0.5
MAX_RATIO = 3
# Below this share a class is a candidate for merging into a bigger one.
TINY_SHARE = 0.02


def _runs(frames: list[int]) -> int:
    """Unbroken runs in sorted frame numbers: a track interrupted once counts twice."""
    return sum(1 for i, n in enumerate(frames) if i == 0 or n != frames[i - 1] + 1)


@dataclass(slots=True)
class _Tally:
    """One class's annotations, as counted."""

    instances: int = 0
    predictions: int = 0
    images: int = 0
    frames: int = 0
    tracks: int = 0
    first_image: int | None = None
    sizes: SizeBuckets = field(default_factory=SizeBuckets)


def _tallies(conn: Connection, repo: ProjectRepository) -> dict[str, _Tally]:
    """Each class's counts, by the database: reading every annotation would take seconds."""
    human = annotation.c.confidence.is_(None)
    # A polygon's area is not its box's: those are measured below.
    area = case(
        (human & (annotation.c.kind != AnnotationKind.POLYGON), annotation.c.width * annotation.c.height)
    )
    of_task = (image.c.project_id == repo.project_id, repo.in_scope(annotation))
    found: dict[str, _Tally] = {}
    for row in conn.execute(
        select(
            annotation.c.label,
            func.count().filter(human).label("instances"),
            func.count().filter(~human).label("predictions"),
            func.count(distinct(annotation.c.image_id)).filter(human).label("images"),
            func.min(annotation.c.image_id).filter(human).label("first_image"),
            func.count().filter(area < SMALL_AREA).label("small"),
            func.count().filter(area >= SMALL_AREA, area < MEDIUM_AREA).label("medium"),
            func.count().filter(area >= MEDIUM_AREA).label("large"),
        )
        .join(image, image.c.id == annotation.c.image_id)
        .where(*of_task)
        .group_by(annotation.c.label)
    ).mappings():
        found[row["label"]] = _Tally(
            instances=row["instances"],
            predictions=row["predictions"],
            images=row["images"],
            first_image=row["first_image"],
            sizes=SizeBuckets(small=row["small"], medium=row["medium"], large=row["large"]),
        )
    for label, points in conn.execute(
        select(annotation.c.label, annotation.c.segmentation)
        .join(image, image.c.id == annotation.c.image_id)
        .where(*of_task, human, annotation.c.kind == AnnotationKind.POLYGON)
    ):
        size = Polygon.from_flat(json.loads(points)).area
        sizes = found[label].sizes
        if size < SMALL_AREA:
            sizes.small += 1
        elif size < MEDIUM_AREA:
            sizes.medium += 1
        else:
            sizes.large += 1
    return found


def _count_frames(conn: Connection, repo: ProjectRepository, found: dict[str, _Tally]) -> None:
    """For video: the frames each class is on, and their unbroken runs; a proposal counts too."""
    frames: dict[tuple[str, int], list[int]] = {}
    for label, video_id, number in conn.execute(
        select(annotation.c.label, frame.c.video_id, frame.c.frame_number)
        .distinct()
        .join(frame, frame.c.image_id == annotation.c.image_id)
        .join(video, video.c.id == frame.c.video_id)
        .where(video.c.project_id == repo.project_id, repo.in_scope(annotation))
        .order_by(frame.c.frame_number)
    ):
        frames.setdefault((label, video_id), []).append(number)
    for (label, _), numbers in frames.items():
        tally = found.setdefault(label, _Tally())
        tally.frames += len(numbers)
        tally.tracks += _runs(numbers)


def class_balance(repo: ProjectRepository) -> ClassBalance:
    """One task's balance: the task ``repo`` is bound to, else the first (a preset's only one)."""
    repo = repo.for_task(repo.task)
    setup = repo.setup_type
    classes = repo.classes()
    human = annotation.c.confidence.is_(None)
    with connection() as conn:
        found = _tallies(conn, repo)
        if setup.is_video:
            _count_frames(conn, repo, found)
        per_image = (
            select(func.count().filter(human).label("objects"))
            .join(image, image.c.id == annotation.c.image_id)
            .where(image.c.project_id == repo.project_id, repo.in_scope(annotation))
            .group_by(annotation.c.image_id)
            .subquery()
        )
        objects = per_image.c.objects
        touched, holding, most = conn.execute(
            select(func.count(), func.count().filter(objects > 0), func.max(objects)).select_from(per_image)
        ).one()
    if setup.is_video:  # counted in frames, those a tracker has proposed something on included
        total, labelled = sum(v.frame_count for v in repo.videos()), touched
    else:
        total, labelled = repo.totals().images, holding
    examples = repo.filenames({t.first_image for t in found.values()})
    if setup.is_video:  # a frame is named after its video: ``clip.mp4#12``
        examples = {image_id: name.rpartition("#")[0] for image_id, name in examples.items()}

    instances = {label: tally.instances for label, tally in found.items() if tally.instances}
    labels = classes + sorted(set(instances) - set(classes))
    count = sum(instances.values())
    mean = count / len(labels) if labels else 0.0
    largest = max(instances.values(), default=0)
    rows = [
        ClassBalanceRow(
            label=label,
            instances=tally.instances,
            images=tally.frames if setup.is_video else tally.images,
            predictions=tally.predictions,
            share=tally.instances / count if count else 0.0,
            under_represented=tally.instances == 0
            or tally.instances < UNDER_FACTOR * mean
            or largest >= MAX_RATIO * tally.instances,
            sizes=tally.sizes if tally.sizes != SizeBuckets() else None,
            example_image=examples[tally.first_image] if tally.first_image else None,
            frames=tally.frames if setup.is_video else None,
            tracks=tally.tracks if setup.is_video else None,
        )
        for label, tally in ((label, found.get(label, _Tally())) for label in labels)
    ]
    rows.sort(key=lambda r: (-r.instances, r.label))
    present = [r.instances for r in rows if r.instances]
    balance = ClassBalance(
        setup_type=setup,
        unit="frame" if setup.is_video else "image",
        total_images=total,
        labelled_images=labelled,
        unlabelled_images=max(0, total - labelled),
        instances=count,
        predictions=sum(tally.predictions for tally in found.values()),
        objects_per_image=round(count / holding, 2) if holding else 0.0,
        max_objects_per_image=most or 0,
        imbalance_ratio=round(max(present) / min(present), 2) if len(present) > 1 else None,
        classes=rows,
        suggestions=[],
    )
    balance.suggestions = suggestions(balance)
    return balance


def suggestions(balance: ClassBalance) -> list[str]:
    """Concrete next steps, most useful first; empty when nothing stands out."""
    unit = balance.unit
    out: list[str] = []
    top = balance.classes[0] if balance.classes and balance.classes[0].instances else None
    for row in balance.classes:
        if row.instances == 0:
            out.append(
                f"'{row.label}' has no annotations yet: label some, or remove the class if it is not needed."
            )
        elif row.under_represented and top is not None:
            line = f"Label more '{row.label}': {row.instances} ({row.share:.0%}) against {top.instances} '{top.label}'."
            if row.example_image and unit == "image":
                line += f" Images similar to {row.example_image} may hold more of them."
            out.append(line)
        if top is not None and row is not top and 0 < row.share < TINY_SHARE:
            out.append(
                f"'{row.label}' is under {TINY_SHARE:.0%} of the labels: if it is a kind of '{top.label}', relabel or merge it."
            )
        if row.sizes and row.instances >= 10 and row.sizes.small > row.instances / 2:
            out.append(f"Most '{row.label}' annotations are small (under 32x32 px): zoom in to check them.")
    if balance.unlabelled_images and unit == "image":
        out.append(f"{balance.unlabelled_images} images have no annotations: pre-annotate them, then review.")
    if balance.predictions:
        out.append(f"{balance.predictions} predictions are waiting for review.")
    return out
