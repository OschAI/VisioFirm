"""The files of a clone, replaced version by version, on whatever disk and whatever became of ``.visiofirm``."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from visiofirm.cli import clone_files
from visiofirm.cli.server import CLONE_DIR, CloneConfig
from visiofirm.errors import VisioFirmError

Files = dict[str, bytes]
COMPOSED, APART = (unicodedata.normalize(form, "bär.png") for form in ("NFC", "NFD"))


def _to(root: Path, files: Files, *, force: bool = False) -> list[str]:
    """What ``pull`` does once it has the files of the new version."""
    config = CloneConfig.of(root) or CloneConfig(server="http://h", project="P")
    with clone_files.held(root):
        clone_files.settle(root)
        config = CloneConfig.of(root) or config
        with clone_files.scratch_in(root) as scratch:
            for name, content in files.items():
                path = scratch / "fresh" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            return clone_files.replace(
                root, scratch, clone_files.marks_of(scratch / "fresh", {}), config, force=force
            )


def _there(root: Path) -> Files:
    """The files as the disk spells them."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and CLONE_DIR not in path.parts
    }


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "clone").mkdir()
    return tmp_path / "clone"


@pytest.fixture
def one_name(tmp_path: Path) -> None:
    (tmp_path / "case").write_bytes(b"")
    if not (tmp_path / "CASE").exists():
        pytest.skip("this disk tells upper case from lower case")


@pytest.mark.usefixtures("one_name")
@pytest.mark.parametrize("content", [b"same", b"other"])
@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("t2.png", "T2.png"),
        ("t2.png", "t2.PNG"),
        (COMPOSED, APART),
        (APART, COMPOSED),
        ("i/p.txt", "I/p.txt"),
        ("a/b/p.txt", "A/B/P.txt"),
        ("bär/p.txt", unicodedata.normalize("NFD", "bär/p.txt")),
    ],
)
def test_a_name_that_changes_in_its_spelling_alone(
    root: Path, old: str, new: str, content: bytes, force: bool
) -> None:
    _to(root, {old: b"same", "z.txt": b"z"})
    assert _to(root, {new: content, "z.txt": b"z"}, force=force) == []
    assert _there(root) == {new: content, "z.txt": b"z"}
    _to(root, {"z.txt": b"z"})
    assert _there(root) == {"z.txt": b"z"}


@pytest.mark.usefixtures("one_name")
def test_a_folder_that_changes_in_its_spelling_and_has_files_of_the_person(root: Path) -> None:
    _to(root, {"i/p.txt": b"1"})
    (root / "i" / "notes").write_bytes(b"mine")
    (root / "i" / "p.txt").write_bytes(b"edited")
    with pytest.raises(VisioFirmError, match=r"i/p\.txt"):
        _to(root, {"I/p.txt": b"2"})
    assert _there(root) == {"i/p.txt": b"edited", "i/notes": b"mine"}
    kept, *names = _to(root, {"I/p.txt": b"2"}, force=True)
    assert names == ["i/p.txt"]
    assert _there(root) == {"I/p.txt": b"2", "I/notes": b"mine", f"{kept}/i/p.txt": b"edited"}


@pytest.mark.usefixtures("one_name")
def test_a_file_in_the_place_of_a_folder_of_another_spelling(root: Path) -> None:
    _to(root, {"a": b"1"})
    _to(root, {"A/b": b"2"})
    assert _there(root) == {"A/b": b"2"}
    _to(root, {"a": b"1"})
    assert _there(root) == {"a": b"1"}


@pytest.mark.usefixtures("one_name")
@pytest.mark.parametrize("at", range(1, 7))
def test_a_change_of_spelling_that_is_cut_off_is_put_back(
    root: Path, monkeypatch: pytest.MonkeyPatch, at: int
) -> None:
    before, after = {"i/p.txt": b"1", "t.png": b"2"}, {"I/p.txt": b"3", "T.png": b"2"}
    _to(root, before)
    rename, count = Path.rename, 0

    def full(path: Path, target: Path) -> Path:
        nonlocal count
        count += 1
        if count == at:
            raise OSError(28, "No space left on device")
        return rename(path, target)

    with monkeypatch.context() as cut:
        cut.setattr(Path, "rename", full)
        with contextlib.suppress(OSError):
            _to(root, after)
    assert _there(root) == (before if at <= 5 else after)  # the sixth clears up
    _to(root, after)
    assert _there(root) == after


def _cut_off(root: Path, tmp_path: Path) -> Path:
    """A pull that was killed once the old file was away; returns its journal."""
    _to(root, {"a.txt": b"1", "b.txt": b"b"})
    shutil.copytree(root / CLONE_DIR, tmp_path / "before")
    scratch = root / CLONE_DIR / "tmpcut"
    (scratch / "old").mkdir(parents=True)
    (root / "a.txt").rename(scratch / "old" / "a.txt")
    (root / "folder").mkdir()
    return scratch / "moves.json"


OUT = "../outside"
ONE_MOVE = '{"listing": "files-cut.json", "kept": "%s", "folders": ["%s"], "moves": [["%s", "%s"]]}'
KEPT, OLD = "visiofirm-kept-20260101-000000", ".visiofirm/tmpcut/old/a.txt"


@pytest.mark.parametrize(
    "journal",
    [
        "",
        "{",
        "[]",
        ONE_MOVE % (OUT, "folder", "a.txt", OLD),
        ONE_MOVE % (".", "folder", "a.txt", OLD),
        ONE_MOVE % ("folder", "folder", "a.txt", OLD),
        ONE_MOVE % (KEPT, OUT, "a.txt", OLD),
        ONE_MOVE % (KEPT, "folder", f"{OUT}/a.txt", OLD),
        ONE_MOVE % (KEPT, "folder", "a.txt", "../outside/mine"),
        ONE_MOVE % (KEPT, "folder", "a\\u0000.txt", OLD),
        ONE_MOVE % (KEPT, "folder", "", OLD),
    ],
)
def test_a_damaged_journal_is_set_aside(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], journal: str
) -> None:
    path = _cut_off(root, tmp_path)
    path.write_text(journal, encoding="utf-8")
    (tmp_path / "outside" / "empty").mkdir(parents=True)
    (tmp_path / "outside" / "mine").write_bytes(b"mine")
    _to(root, {"a.txt": b"2", "b.txt": b"b"})
    said = capsys.readouterr().err
    assert "damaged" in said
    there = _there(root)
    assert there.pop("a.txt") == b"2" and there.pop("b.txt") == b"b"
    [(kept, content)] = there.items()  # what the pull had taken away
    assert content == b"1" and kept.startswith("visiofirm-kept-") and kept.split("/")[0] in said
    assert [*(root / CLONE_DIR).glob("damaged-*")]
    assert (tmp_path / "outside" / "mine").read_bytes() == b"mine"
    assert (tmp_path / "outside" / "empty").is_dir()
    _to(root, {"a.txt": b"3", "b.txt": b"b"})
    assert "damaged" not in capsys.readouterr().err


@pytest.mark.parametrize(
    "listing", ["{", '{"files": {"../mine": [1, 1, 1]}}', '{"files": {"/mine": [1, 1, 1]}}']
)
def test_a_damaged_list_is_set_aside(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], listing: str
) -> None:
    _to(root, {"a.txt": b"1", "gone.txt": b"g"})
    (tmp_path / "mine").write_bytes(b"m")
    [path] = (root / CLONE_DIR).glob("files-*")
    path.write_text(listing, encoding="utf-8")
    with clone_files.held(root):
        clone_files.settle(root)
    config = CloneConfig.of(root)
    assert config and config.files is None and "damaged" in capsys.readouterr().err
    assert [*(root / CLONE_DIR).glob("damaged-*")] and (tmp_path / "mine").exists()
    assert _to(root, {"a.txt": b"1"}) == [] and "gone.txt" in _there(root)


@pytest.mark.skipif(os.name == "nt", reason="links need rights there")
@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("folder", ["images", "images/train"])
def test_a_link_in_the_place_of_a_folder_is_not_followed(
    root: Path, tmp_path: Path, force: bool, folder: str
) -> None:
    _to(root, {"images/train/a.png": b"1", "z.txt": b"z"})
    elsewhere = tmp_path / "elsewhere"
    (root / folder).rename(elsewhere)
    (root / folder).symlink_to(elsewhere)
    before = _there(elsewhere)
    for files in ({"images/train/a.png": b"2"}, {"images/train/b.png": b"2"}, {"z.txt": b"y"}):
        with pytest.raises(VisioFirmError, match=f"{folder}\\b.*link"):
            _to(root, files, force=force)
        assert _there(elsewhere) == before and (root / "z.txt").read_bytes() == b"z"
    (root / folder).unlink()
    elsewhere.rename(root / folder)
    _to(root, {"images/train/a.png": b"2"})
    assert _there(root) == {"images/train/a.png": b"2"}


def test_two_that_change_the_settings_at_once(tmp_path: Path) -> None:
    code = (
        "import sys, time\n"
        "from visiofirm.cli import settings_file\n"
        "changed = settings_file._changed\n"
        "settings_file._changed = lambda *how: (changed(*how), time.sleep(1))[0]\n"
        "from visiofirm.cli import main\n"
        "sys.exit(main(['config', 'set', sys.argv[1]]))\n"
    )
    environment = {**os.environ, "VISIOFIRM_CACHE_DIR": str(tmp_path)}
    given = ("port=9001", "host=0.0.0.0", "device=cpu")
    running = [subprocess.Popen([sys.executable, "-c", code, one], env=environment) for one in given]
    assert [one.wait(timeout=60) for one in running] == [0, 0, 0]
    text = (tmp_path / "visiofirm.env").read_text(encoding="utf-8")
    assert all(f"VISIOFIRM_{one.partition('=')[0].upper()}=" in text for one in given)
