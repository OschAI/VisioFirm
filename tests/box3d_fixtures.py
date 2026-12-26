"""One 3D box and the task that draws it, and its project."""

from __future__ import annotations

import uuid
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.annotypes import ProjectTask
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Box3D, SetupType

BOX3D_TASK = ProjectTask(task_id=1, key="box3d", name="3D box", type_key="box3d")


BOX = Box3D(cx=1.25, cy=-0.4, cz=8.5, length=4.2, width=1.8, height=1.55, yaw=0.73)


# ------------------------------------------------------------------- storage
@pytest.fixture
def project(cache_dir: Path) -> ProjectRepository:
    folder = cache_dir / "three-d" / f"Yard-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name="Yard", setup_type=SetupType.BOUNDING_BOX_3D, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / "scene.png"
    rng = np.random.default_rng(3)
    Image.fromarray(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)).save(path)
    repo.images.add([(str(path.resolve()), 160, 120)])
    return repo
