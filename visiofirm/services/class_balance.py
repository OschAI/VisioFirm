"""Class balance: how a project's labels are spread, and what would even them out.

The database counts, per class, how many there are, on how many images, how big,
and (for video) on how many frames and in how many unbroken runs. From that come
the imbalance ratio, the classes that are short, and a few concrete next steps
the dashboard shows and the assistant can act on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from visiofirm.core.frame_address import video_of_frame
from visiofirm.db.class_tallies import ClassTally
from visiofirm.db.engine import at_one_moment
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.classes import ClassBalance, ClassBalanceRow, SizeBuckets

# A class is short when under half the mean count per class, or when the
# largest class outnumbers it this many times: either alone misses a case
# (two classes 3:1 sit on both sides of half the mean).
UNDER_FACTOR = 0.5
MAX_RATIO = 3
# Below this share a class is a candidate for merging into a bigger one.
TINY_SHARE = 0.02


@at_one_moment()
def class_balance(repo: ProjectRepository) -> ClassBalance:
    """One task's balance: the task ``repo`` is bound to, else the first (a preset's only one)."""
    repo = repo.for_task(repo.tasks.current())
    is_video = repo.setup_type.is_video
    found = repo.class_tallies.by_class()
    if is_video:
        repo.class_tallies.add_frames(found)
    objects = repo.class_tallies.per_image()
    if is_video:  # counted in frames, those a tracker has proposed something on included
        total, labelled = sum(video.frame_count for video in repo.videos.all()), objects.images
    else:
        total, labelled = repo.statistics.totals().images, objects.annotated
    rows = _rows(repo.classes.names(), found, _examples(repo, found), is_video=is_video)
    count = sum(row.instances for row in rows)
    present = [row.instances for row in rows if row.instances]
    balance = ClassBalance(
        setup_type=repo.setup_type,
        unit="frame" if is_video else "image",
        total_images=total,
        labelled_images=labelled,
        unlabelled_images=max(0, total - labelled),
        instances=count,
        predictions=sum(tally.predictions for tally in found.values()),
        objects_per_image=round(count / objects.annotated, 2) if objects.annotated else 0.0,
        max_objects_per_image=objects.most,
        imbalance_ratio=round(max(present) / min(present), 2) if len(present) > 1 else None,
        classes=rows,
        suggestions=[],
    )
    balance.suggestions = suggestions(balance)
    return balance


def _examples(repo: ProjectRepository, found: Mapping[str, ClassTally]) -> dict[int, str]:
    """The first image of each class by its id; a frame is named after its video."""
    names = repo.images.filenames({tally.first_image for tally in found.values()})
    if not repo.setup_type.is_video:
        return names
    return {image_id: video_of_frame(name) for image_id, name in names.items()}


def _rows(
    classes: Sequence[str], found: Mapping[str, ClassTally], examples: Mapping[int, str], *, is_video: bool
) -> list[ClassBalanceRow]:
    """The project's classes and any other that has annotations, the largest first."""
    counts = {label: tally.instances for label, tally in found.items() if tally.instances}
    labels = [*classes, *sorted(counts.keys() - set(classes))]
    count, largest = sum(counts.values()), max(counts.values(), default=0)
    short = UNDER_FACTOR * count / max(1, len(labels))
    rows = []
    for label in labels:
        tally = found.get(label, ClassTally())
        rows.append(
            ClassBalanceRow(
                label=label,
                instances=tally.instances,
                images=tally.frames if is_video else tally.images,
                predictions=tally.predictions,
                share=tally.instances / count if count else 0.0,
                under_represented=tally.instances < short or largest >= MAX_RATIO * tally.instances,
                sizes=tally.sizes if tally.sizes != SizeBuckets() else None,
                example_image=examples[tally.first_image] if tally.first_image else None,
                frames=tally.frames if is_video else None,
                tracks=tally.tracks if is_video else None,
            )
        )
    return sorted(rows, key=lambda row: (-row.instances, row.label))


def suggestions(balance: ClassBalance) -> list[str]:
    """Concrete next steps, most useful first; empty when nothing stands out."""
    out: list[str] = []
    top = balance.classes[0] if balance.classes and balance.classes[0].instances else None
    for row in balance.classes:
        out += _about_class(row, top, balance.unit)
    if balance.unlabelled_images and balance.unit == "image":
        one = balance.unlabelled_images == 1
        has, them = ("image has", "it") if one else ("images have", "them")
        out.append(f"{balance.unlabelled_images} {has} no annotations: pre-annotate {them}, then review.")
    if balance.predictions:
        are = "suggestion is" if balance.predictions == 1 else "suggestions are"
        out.append(f"{balance.predictions} {are} waiting for review.")
    return out


def _about_class(row: ClassBalanceRow, top: ClassBalanceRow | None, unit: str) -> list[str]:
    out = []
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
    return out
