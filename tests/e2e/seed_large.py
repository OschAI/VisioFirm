"""Seed a project with a very large number of images, for the scale session.

Every row points at a real file -- hard links to one small PNG, so 200,000
images cost a few images' worth of disk -- and a share of them carry
annotations and predictions, so the status filters have something to find.
"""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from visiofirm.config import get_settings
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation

BATCH = 10_000
LINKS = 60_000  # ext4 allows a file 65,000 names


def seed_large(project: str, count: int, objects: int = 0) -> None:
    """Grow ``project`` (an image project with at least one image) to ``count`` images.

    The first three get ``objects`` boxes each.
    """
    repo = ProjectRepository.open(get_settings().projects_dir / project)
    source = Path(repo.images.all()[0].path)
    now = datetime.now(UTC)
    for start in range(0, count, BATCH):
        entries = []
        for index in range(start, min(start + BATCH, count)):
            target = repo.images_dir / f"bulk{index:07d}.png"
            if not target.exists():
                if source.stat().st_nlink >= LINKS:
                    shutil.copy(source, target)
                    source = target
                else:
                    os.link(source, target)
            entries.append((str(target.resolve()), 640, 480))
        repo.images.add(entries)

    task_id = repo.tasks.all()[0].task_id
    rows = []
    images = repo.images.all()
    for record in images[:3]:
        rows += [_small_box(record.image_id, task_id, index, now) for index in range(objects)]
    for record in images[3:] if objects else images:
        if record.image_id % 10 == 0:
            rows.append(_box(record.image_id, task_id, "circle", None, "human", now))
        if record.image_id % 7 == 0:
            origin = "model:yolo26n" if record.image_id % 14 == 0 else "agent:seed"
            rows.append(
                _box(record.image_id, task_id, "square", 0.3 + (record.image_id % 70) / 100, origin, now)
            )
    with transaction() as conn:
        for start in range(0, len(rows), BATCH):
            conn.execute(annotation.insert(), rows[start : start + BATCH])


def _box(
    image_id: int, task_id: int, label: str, confidence: float | None, origin: str, now: datetime
) -> dict[str, object]:
    return {
        "image_id": image_id,
        "task_id": task_id,
        "kind": "rect",
        "label": label,
        "x": 80.0,
        "y": 90.0,
        "width": 220.0,
        "height": 220.0,
        "rotation": 0.0,
        "confidence": confidence,
        "origin": origin,
        "created_at": now,
    }


def _small_box(image_id: int, task_id: int, index: int, now: datetime) -> dict[str, object]:
    """One of many, in rows over the 640 by 480 picture."""
    row, column = divmod(index, 40)
    box = _box(image_id, task_id, "circle" if index % 2 else "square", None, "human", now)
    return box | {"x": 4.0 + 15.8 * column, "y": 4.0 + 18.0 * row, "width": 13.0, "height": 15.0}
