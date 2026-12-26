"""A server on an install of its own that is killed at one step of what it is asked for, and what the next one finds.

Run by ``test_stopped_creations.py``: ``killed_server.py stop <how> <step>``, then ``killed_server.py start``.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from numbered_clips import steady
from PIL import Image

import visiofirm
from visiofirm import projects as scripting
from visiofirm.accounts import tokens
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.config import get_settings
from visiofirm.db.images import Images
from visiofirm.db.repository import OWNER_FILE, ProjectRepository
from visiofirm.db.videos import Videos
from visiofirm.services import sample_project
from visiofirm.services.imports import project as importing
from visiofirm.services.media import placing

KILL = signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL  # there it ends a process at once
NAME = "Stopped"
PICTURES = [f"n{n}.png" for n in range(4)]


def _die(*_: object, **__: object) -> None:
    os.kill(os.getpid(), KILL)
    time.sleep(60)  # the other threads may see to the signal, and this one would go on until then


def _killed(owner: object, name: str, *, call: int = 1, before: bool = False) -> None:
    """Die at the n-th call of a function, before it does its work or after."""
    real, calls = getattr(owner, name), 0

    def run(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if before and calls == call:
            _die()
        answer = real(*args, **kwargs)
        if calls == call:
            _die()
        return answer

    setattr(owner, name, run)


def _user_of(name: str) -> object:
    """Where a function of ``shutil`` is looked up when files are placed."""
    return placing if hasattr(placing, name) else shutil


def _folder(*, before: bool) -> None:
    real = Path.mkdir

    def mkdir(self: Path, *args: object, **kwargs: object) -> None:
        ours = self.name == NAME and self.parent.name == "projects"
        if ours and before:
            _die()
        real(self, *args, **kwargs)
        if ours:
            _die()

    Path.mkdir = mkdir


def _half_copied() -> None:
    def no_links(*_: object, **__: object) -> None:
        raise OSError(18, "Cross-device link")

    def half(source, sink, *_: object) -> None:
        sink.write(source.read(20))
        sink.flush()
        _die()

    os.link, placing.copyfileobj = no_links, half


def _failing(then: Callable[[], None]) -> None:
    """The import fails at its annotations, and the server dies while it undoes the creation."""

    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("the import fails")

    importing.import_annotations = fail
    then()


STEPS: dict[str, Callable[[], None]] = {
    "the row is made": lambda: _folder(before=True),
    "the folder is made": lambda: _folder(before=False),
    "a file is linked": lambda: _killed(os, "link", call=2),
    "a file is half copied": _half_copied,
    "a file is in place": lambda: _killed(placing, "put_in_place", call=2),
    "the pictures have records": lambda: _killed(Images, "add"),
    "the video has a record": lambda: _killed(Videos, "add"),
    "the video has frames": lambda: _killed(Videos, "register_frames"),
    "the labels are next": lambda: _killed(importing, "import_annotations", before=True),
    "a file goes back": lambda: _failing(lambda: _killed(placing, "put_in_place", call=6)),
    "the folder goes": lambda: _failing(lambda: _killed(_user_of("rmtree"), "rmtree", before=True)),
    "the project is deleted": lambda: _failing(lambda: _killed(ProjectRepository, "delete")),
    "the project is not deleted yet": lambda: _failing(
        lambda: _killed(ProjectRepository, "delete", before=True)
    ),
    "a file is half sent": lambda: _killed(placing.Placed, "announce", call=3),
    "the sample is half drawn": lambda: _killed(placing.Placed, "announce", call=3),
    "the sample is not committed": lambda: _killed(sample_project, "fill"),
    "a file is copied": lambda: _killed(_user_of("copyfile"), "copyfile", call=2),
}


@contextmanager
def _served() -> Iterator[TestClient]:
    with TestClient(visiofirm.create_app(), raise_server_exceptions=False) as client:
        if (user := get_user_by_username("ada")) is None:
            create_user("Ada", "L", "ada", "ada@example.test", "pw", "m")
            user = get_user_by_username("ada")
        key, _ = tokens.create(user.id, "test")
        client.headers["Authorization"] = f"Bearer {key}"
        client.base_url = client.base_url.join("/api/v1/")
        yield client


def _pictures(folder: Path) -> list[Path]:
    folder.mkdir()
    for place, name in enumerate(PICTURES):
        Image.new("RGB", (32, 24), (40 * place, 10, 10)).save(folder / name)
    return [folder / name for name in PICTURES]


def _create(client: TestClient, files: list[Path], setup_type: str) -> None:
    upload = client.post("uploads").json()["upload_id"]
    sent = [("files", (file.name, file.read_bytes())) for file in files]
    stored = client.post(f"uploads/{upload}/batch", files=sent)
    assert stored.status_code < 300 and not stored.json()["rejected"], stored.text
    body = {"name": NAME, "setup_type": setup_type, "classes": ["car"], "upload_id": upload}
    client.post("projects", json=body)


def stop(how: str, step: str) -> None:
    given = get_settings().cache_dir / "given"
    with _served() as client:
        if how == "sample":
            STEPS[step]()
            client.post("projects/sample", json={})
            return
        if how == "video":
            given.mkdir()
            files = [steady(given / "clip.mp4")]
        else:
            files = _pictures(given)
        if how in ("pictures", "video"):
            STEPS[step]()
            _create(client, files, "Video Detection" if how == "video" else "Bounding Box")
        else:
            body = {"name": NAME, "setup_type": "Bounding Box", "classes": ["car"]}
            assert client.post("projects", json=body).status_code == 201
            STEPS[step]()
            if how == "direct":
                sent = [("files", (file.name, file.read_bytes())) for file in files]
                client.post(f"projects/{NAME}/images", files=sent)
            else:
                scripting.process_local_data_path(
                    ProjectRepository.open(get_settings().projects_dir / NAME), str(given)
                )


def start() -> None:
    settings = get_settings()
    with _served() as client:
        names = [project["name"] for project in client.get("projects").json()]
        repos = [ProjectRepository.open(settings.projects_dir / name) for name in names]
        records = [
            *(image.path for repo in repos for image in repo.images.all() if "#" not in image.path),
            *(video.path for repo in repos for video in repo.videos.all()),
        ]
        uploads = [path for path in settings.uploads_dir.rglob("*") if path.is_file()]
        files = [path for path in settings.projects_dir.rglob("*") if path.is_file()]
        found = {
            "folders": sorted(path.name for path in settings.projects_dir.iterdir()),
            "projects": names,
            "records": sorted(records),
            "files": sorted(str(path) for path in files if path.name != OWNER_FILE),
            "uploaded": sorted(path.name for path in uploads if path.suffix in (".png", ".mp4")),
            "frames": [len(repo.videos.frames(v.video_id)) for repo in repos for v in repo.videos.all()],
            "journals": len(list((settings.tmp_dir / "placing").glob("*"))),
        }
        found["again"] = _imported_again(client, names)
    print(json.dumps(found))


def _imported_again(client: TestClient, names: list[str]) -> list[str]:
    """The pictures of the project once what is left in the upload is imported into it."""
    for name in names:
        for area in get_settings().uploads_dir.iterdir():
            if any(area.rglob("*.png")):
                answer = client.post(f"projects/{name}/imports", json={"upload_id": area.name})
                assert answer.status_code < 300, answer.text
    repos = [ProjectRepository.open(get_settings().projects_dir / name) for name in names]
    return sorted(
        Path(image.path).name for repo in repos for image in repo.images.all() if Path(image.path).is_file()
    )


if __name__ == "__main__":
    init_db()
    if sys.argv[1] == "stop":
        stop(*sys.argv[2:])
    else:
        start()
