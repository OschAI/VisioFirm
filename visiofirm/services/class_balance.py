"""Class balance: how a project's labels are spread, and what would even them out.

One pass over the project's annotations gives, per class, how many there are,
on how many images, how big, and (for video) on how many frames and in how many
unbroken runs. From that come the imbalance ratio, the classes that are short,
and a few concrete next steps the dashboard shows and the assistant can act on.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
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


def _area(item: Annotation) -> float | None:
    if item.polygon is not None:
        return item.polygon.area
    return item.box.area if item.box is not None else None


def _runs(frames: list[int]) -> int:
    """Unbroken runs in sorted frame numbers: a track interrupted once counts twice."""
    return sum(1 for i, n in enumerate(frames) if i == 0 or n != frames[i - 1] + 1)


def class_balance(repo: ProjectRepository) -> ClassBalance:
    setup = repo.setup_type
    classes = repo.classes()
    by_image = repo.annotations_by_image(predictions=None)
    names = {r.image_id: r.path for r in repo.images()}
    tracks: Counter[str] = Counter()
    frames_with: Counter[str] = Counter()

    # A video project is counted in frames: its images are the frames people and trackers touched.
    if setup.is_video:
        videos = repo.videos()
        total = sum(v.frame_count for v in videos)
        labelled = 0
        for video in videos:
            per_class: dict[str, list[int]] = defaultdict(list)
            touched = repo.video_annotations(video.video_id)
            labelled += len(touched)
            for n, group in sorted(touched.items()):
                for label in {a.label for a in group}:
                    per_class[label].append(n)
            for label, frames in per_class.items():
                frames_with[label] += len(frames)
                tracks[label] += _runs(frames)
    else:
        by_image = {i: group for i, group in by_image.items() if "#" not in names.get(i, "#")}
        total = sum(1 for path in names.values() if "#" not in path)

    instances: Counter[str] = Counter()
    predictions: Counter[str] = Counter()
    images_with: Counter[str] = Counter()
    sizes: dict[str, SizeBuckets] = defaultdict(SizeBuckets)
    example: dict[str, str] = {}
    per_image: list[int] = []
    for image_id, group in by_image.items():
        human = [a for a in group if not a.is_prediction]
        predictions.update(a.label for a in group if a.is_prediction)
        if not human:
            continue
        per_image.append(len(human))
        instances.update(a.label for a in human)
        for label in {a.label for a in human}:
            images_with[label] += 1
            example.setdefault(label, Path(names[image_id].split("#")[0]).name)
        for item in human:
            area = _area(item)
            if area is None:
                continue
            bucket = sizes[item.label]
            if area < SMALL_AREA:
                bucket.small += 1
            elif area < MEDIUM_AREA:
                bucket.medium += 1
            else:
                bucket.large += 1

    labels = classes + sorted(set(instances) - set(classes))
    count = sum(instances.values())
    mean = count / len(labels) if labels else 0.0
    largest = max(instances.values(), default=0)
    rows = [
        ClassBalanceRow(
            label=label,
            instances=instances[label],
            images=frames_with[label] if setup.is_video else images_with[label],
            predictions=predictions[label],
            share=instances[label] / count if count else 0.0,
            under_represented=instances[label] == 0
            or instances[label] < UNDER_FACTOR * mean
            or largest >= MAX_RATIO * instances[label],
            sizes=sizes.get(label),
            example_image=example.get(label),
            frames=frames_with[label] if setup.is_video else None,
            tracks=tracks[label] if setup.is_video else None,
        )
        for label in labels
    ]
    rows.sort(key=lambda r: (-r.instances, r.label))
    present = [r.instances for r in rows if r.instances]
    if not setup.is_video:
        labelled = len(per_image)
    balance = ClassBalance(
        setup_type=setup,
        unit="frame" if setup.is_video else "image",
        total_images=total,
        labelled_images=labelled,
        unlabelled_images=max(0, total - labelled),
        instances=count,
        predictions=sum(predictions.values()),
        objects_per_image=round(count / len(per_image), 2) if per_image else 0.0,
        max_objects_per_image=max(per_image, default=0),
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
