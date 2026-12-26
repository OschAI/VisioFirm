"""What the tests of files leaving an object storage share: a site, its bucket, and a project of four pictures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from media_site import Bucket, Site, four_pictures, media_site
from sqlalchemy import insert

from visiofirm.accounts.access import project_root
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, video
from visiofirm.errors import NotFound
from visiofirm.plugins import registry


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site("storageremoval") as found:
        yield found


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Bucket:
    found = Bucket()
    monkeypatch.setattr(registry, "storage", found)
    return found


@pytest.fixture
def project(site: Site, bucket: Bucket, request: pytest.FixtureRequest) -> str:
    return four_pictures(site, f"Gone{abs(hash(request.node.name)) % 10**9}")


def is_there(name: str) -> bool:
    try:
        ProjectRepository.open(project_root(name))
    except NotFound:
        return False
    return True


def names_of(paths: list[str]) -> list[str]:
    return sorted(Path(path).name for path in paths)


def names_it_too(site: Site, other: str, path: str, *, clip: bool = False) -> None:
    four_pictures(site, other)
    repo = ProjectRepository.open(project_root(other))
    table = video if clip else image
    more = {"name": "clip.mp4", "fps": 5.0, "frame_count": 3, "duration": 0.6} if clip else {}
    with repo.project_scope.changing() as conn:
        conn.execute(insert(table).values(project_id=repo.project_id, path=path, width=32, height=24, **more))
