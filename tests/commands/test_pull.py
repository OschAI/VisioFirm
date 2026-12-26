"""``pull`` replaces what a clone or a pull put there, and touches no other file."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.commands.conftest import Run, Server, pictures
from visiofirm import Client, Project

BOX = {"label": "cat", "bbox": [5, 5, 30, 30]}


@pytest.fixture
def project(sdk: Client, tmp_path: Path) -> Project:
    name = f"Pull{time.time_ns()}"
    made = sdk.create_project(
        name, setup_type="Bounding Box", classes=["cat"], files=[pictures(tmp_path / "photos")]
    )
    for i in range(3):
        made.save_annotations(f"p{i}.png", [BOX])
    return made


@pytest.fixture
def here(run: Run, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A clone, with the working folder in it."""
    assert run("clone", project.name, "mine").code == 0
    monkeypatch.chdir(tmp_path / "mine")
    return tmp_path / "mine"


def _files(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and ".visiofirm" not in path.parts
    }


def _one(folder: Path, name: str) -> Path:
    [found] = [path for path in folder.rglob(name) if ".visiofirm" not in path.parts]
    return found


def _kept(said: str) -> Path:
    found = re.search(r"visiofirm-kept-\S+", said)
    assert found, said
    return Path(found[0].rstrip(":.,"))


def _own(folder: Path) -> list[str]:
    """What is in ``.visiofirm`` once nothing is under way."""
    return sorted(re.sub(r"files-.*", "files", path.name) for path in (folder / ".visiofirm").iterdir())


def test_what_the_person_added_stays(run: Run, project: Project, here: Path) -> None:
    (here / "notes.txt").write_text("mine", encoding="utf-8")
    (here / "runs").mkdir()
    (here / "runs" / "best.pt").write_text("weights", encoding="utf-8")
    beside = _one(here, "p0.txt").with_name("p0.bak")
    beside.write_text("mine too", encoding="utf-8")
    project.delete_images(["p2.png"])
    assert run("pull").code == 0
    assert (here / "notes.txt").read_text(encoding="utf-8") == "mine"
    assert (here / "runs" / "best.pt").read_text(encoding="utf-8") == "weights"
    assert beside.read_text(encoding="utf-8") == "mine too"
    assert not [name for name in _files(here) if "p2." in name]
    assert run("pull", "--format", "COCO").code == 0  # another layout: every file of the clone goes
    assert beside.exists() and not beside.with_name("p0.txt").exists()
    assert _own(here) == ["config.json", "files", "lock"]


def test_a_file_changed_since_stops_it_before_anything_changes(
    run: Run, project: Project, here: Path
) -> None:
    label = _one(here, "p0.txt")
    label.write_text("0 0.1 0.1 0.1 0.1\n", encoding="utf-8")
    project.save_annotations("p0.png", [{**BOX, "bbox": [1, 1, 9, 9]}])
    before = _files(here)
    ended = run("pull")
    assert ended.code == 1 and "p0.txt" in ended.err and "--force" in ended.err
    assert _files(here) == before
    forced = run("pull", "--force")
    assert forced.code == 0 and label.read_bytes() != before[label.relative_to(here).as_posix()]
    kept = here / _kept(forced.err) / label.relative_to(here)
    assert kept.read_text(encoding="utf-8") == "0 0.1 0.1 0.1 0.1\n"
    assert run("pull").code == 0 and kept.exists()


def test_at_most_ten_are_named(
    run: Run, sdk: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"Many{time.time_ns()}"
    made = sdk.create_project(
        name, setup_type="Bounding Box", classes=["cat"], files=[pictures(tmp_path / "many", 12)]
    )
    for i in range(12):
        made.save_annotations(f"p{i}.png", [BOX])
    assert run("clone", name, "all").code == 0
    monkeypatch.chdir(tmp_path / "all")
    for label in (tmp_path / "all").rglob("p*.txt"):
        label.write_text("", encoding="utf-8")
    ended = run("pull")
    assert ended.code == 1 and len(re.findall(r"p\d+\.txt", ended.err)) == 10 and "2 more" in ended.err


def test_a_touched_file_is_not_a_changed_one(run: Run, here: Path) -> None:
    os.utime(_one(here, "p0.txt"), (1, 1))
    assert run("pull").code == 0


def test_a_picture_put_there_and_pushed_since(run: Run, project: Project, here: Path) -> None:
    """The same file is taken as it is; another one of that name is in the way."""
    folder = _one(here, "p0.png").parent
    pictures(folder, 5)
    (folder / "p0.png.bak").write_bytes(b"")
    assert run("push", str(folder)).code == 0
    project.save_annotations("p3.png", [BOX])
    project.save_annotations("p4.png", [BOX])
    (folder / "p4.png").write_bytes(b"not that one any more")
    ended = run("pull")
    assert ended.code == 1 and "p4.png" in ended.err and "p3.png" not in ended.err
    forced = run("pull", "--force")
    assert forced.code == 0
    assert _files(here / _kept(forced.err)) == {
        (folder / "p4.png").relative_to(here).as_posix(): b"not that one any more"
    }


def test_a_folder_in_the_place_of_a_file(run: Run, here: Path) -> None:
    label = _one(here, "p0.txt")
    label.unlink()
    label.mkdir()
    (label / "mine").write_text("mine", encoding="utf-8")
    assert run("pull").code == 1 and (label / "mine").exists()
    forced = run("pull", "--force")
    assert forced.code == 0 and label.is_file()
    assert (here / _kept(forced.err) / label.relative_to(here) / "mine").exists()


def test_a_clone_from_before_the_list(run: Run, project: Project, here: Path) -> None:
    for listing in (here / ".visiofirm").glob("files-*"):
        listing.unlink()
    config = here / ".visiofirm" / "config.json"
    stored = json.loads(config.read_text(encoding="utf-8"))
    del stored["files"]
    config.write_text(json.dumps(stored), encoding="utf-8")
    label = _one(here, "p0.txt")
    label.write_text("mine", encoding="utf-8")
    project.delete_images(["p2.png"])
    ended = run("pull")
    assert ended.code == 0 and "before" in ended.err and "nothing was deleted" in ended.err
    assert (here / _kept(ended.err) / label.relative_to(here)).read_text(encoding="utf-8") == "mine"
    assert _one(here, "p2.txt").exists() and label.read_text(encoding="utf-8") != "mine"
    again = run("pull")
    assert again.code == 0 and again.err == ""


def test_a_list_that_names_other_folders_is_not_followed(run: Run, here: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("", encoding="utf-8")
    changed = outside.stat()
    [listing] = (here / ".visiofirm").glob("files-*")
    stored = json.loads(listing.read_text(encoding="utf-8"))
    stored["files"]["../outside.txt"] = [0, changed.st_mtime_ns, 0]
    listing.write_text(json.dumps(stored), encoding="utf-8")
    ended = run("pull")
    assert ended.code == 0 and "damaged" in ended.err and outside.exists()


# Runs a command and sends itself a signal at the given rename.
KILLER = """
import os, signal, sys
from pathlib import Path
from visiofirm.cli import main

rename, count = Path.rename, 0


def cut(path, target):
    global count
    done = rename(path, target)
    count += 1
    if count == int(sys.argv[2]):
        os.kill(os.getpid(), getattr(signal, sys.argv[1]))
    return done


Path.rename = cut
sys.exit(main(sys.argv[3:]))
"""


def _killed(server: Server, folder: Path, name: str, at: int, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", KILLER, name, str(at), *argv],
        env={**os.environ, "VISIOFIRM_URL": server.url, "VISIOFIRM_API_KEY": server.key},
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.skipif(os.name == "nt", reason="sends signals")
@pytest.mark.parametrize(("name", "code"), [("SIGINT", 130), ("SIGTERM", 143), ("SIGHUP", 129)])
def test_a_clone_interrupted_as_its_files_move_is_finished(
    run: Run, server: Server, project: Project, tmp_path: Path, name: str, code: int
) -> None:
    ended = _killed(server, tmp_path, name, 1, "clone", project.name, "mine")
    assert ended.returncode == code and "Cloned" in ended.stdout, ended.stderr
    assert _own(tmp_path / "mine") == ["config.json", "files", "lock"]
    assert len(_files(tmp_path / "mine")) > 3


@pytest.mark.skipif(os.name == "nt", reason="sends signals")
@pytest.mark.parametrize("at", [1, 2, 4, 6])
def test_what_a_killed_pull_left_is_put_back(
    run: Run, server: Server, project: Project, here: Path, at: int
) -> None:
    (here / "notes.txt").write_text("mine", encoding="utf-8")
    label = _one(here, "p1.txt")
    label.write_text("edited", encoding="utf-8")
    before = _files(here)
    ended = _killed(server, here, "SIGKILL", at, "pull", "--force", "--format", "COCO")
    assert ended.returncode == -signal.SIGKILL
    stopped = run("pull")  # puts back first, then finds the edited label
    assert stopped.code == 1 and "p1.txt" in stopped.err
    assert _files(here) == before and _own(here) == ["config.json", "files", "lock"]


@pytest.mark.skipif(os.name == "nt", reason="sends signals")
def test_what_was_edited_after_the_kill_is_kept(
    run: Run, server: Server, project: Project, here: Path
) -> None:
    ended = _killed(server, here, "SIGKILL", 8, "pull", "--format", "COCO")
    assert ended.returncode == -signal.SIGKILL
    names = [path for path in here.rglob("*") if path.is_file() and ".visiofirm" not in path.parts]
    for path in names:
        path.write_bytes(b"the only copy of " + path.name.encode())
    run("pull", "--force")
    contents = [*_files(here).values()]
    assert names and all(b"the only copy of " + path.name.encode() in contents for path in names)


@pytest.mark.skipif(os.name == "nt", reason="sends signals")
def test_a_clone_killed_as_its_files_move_can_be_made_again(
    run: Run, server: Server, project: Project, tmp_path: Path
) -> None:
    assert _killed(server, tmp_path, "SIGKILL", 2, "clone", project.name, "mine").returncode < 0
    assert run("clone", project.name, "mine").code == 0
    assert run("clone", project.name, "mine").code == 1  # now it is one


def test_one_at_a_time(run: Run, here: Path) -> None:
    fcntl = pytest.importorskip("fcntl")
    with (here / ".visiofirm" / "lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ended = run("pull")
    assert ended.code == 1 and "at work" in ended.err
    assert run("pull").code == 0


def test_it_says_how_many_images_there_are_and_takes_the_others_when_asked(
    run: Run, project: Project, here: Path, tmp_path: Path
) -> None:
    assert "(YOLO, 3 images, " in run("pull").out
    project.upload(pictures(tmp_path / "more", count=5))
    assert "3 images, 2 not annotated left out, " in run("pull").out
    ended = run("clone", project.name, str(tmp_path / "all"), "--unannotated")
    assert ended.code == 0 and "(YOLO, 5 images, " in ended.out
