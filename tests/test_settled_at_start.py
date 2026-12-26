"""What the next start makes of the files that a stopped process was placing: see also ``test_stopped_creations``."""

from __future__ import annotations

import errno
import shutil
import uuid
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import pytest
from conftest import ensure_organisation
from media_site import Bucket, picture

from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import NotFound, StorageFull
from visiofirm.plugins import registry
from visiofirm.services.media import broken_off, journal, placing
from visiofirm.services.media.strays import strays


@pytest.fixture
def repo() -> Iterator[ProjectRepository]:
    name = f"Settled{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        get_settings().projects_dir / name,
        name=name,
        setup_type=SetupType.BOUNDING_BOX,
        org_id=ensure_organisation(),
    )
    made.images_dir.mkdir()
    yield made
    with suppress(NotFound):
        made.delete()


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Bucket:
    found = Bucket()
    monkeypatch.setattr(registry, "storage", found)
    return found


def _placed(repo: ProjectRepository, upload: Path, name: str = "a.png") -> tuple[placing.Placed, Path]:
    (upload / name).write_bytes(picture(10))
    placed = placing.Placed(repo)
    target = repo.images_dir / name
    assert placed.put(upload / name, target)
    return placed, target


def _stopped(placed: placing.Placed) -> None:
    placed.journal.close(done=False)


def _journals() -> int:
    return len(list((get_settings().tmp_dir / journal.KIND).glob("*")))


def test_a_file_that_the_storage_did_not_get_is_sent(repo, bucket, tmp_path):
    placed, target = _placed(repo, tmp_path)
    repo.images.add([(str(target.resolve()), 32, 24)])
    _stopped(placed)
    bucket.down = True
    broken_off.settle()
    assert target.is_file() and _journals() == 1, "a storage that does not answer is asked at the next start"
    bucket.down = False
    broken_off.settle()
    assert bucket.held == {str(target.resolve()): picture(10)}
    assert _journals() == 0


def test_nothing_is_left_of_a_journal_whose_lock_stays_while_it_is_held(repo, tmp_path, monkeypatch):
    """Windows removes no file that is open, and the lock is until all is settled."""

    def all_but_the_lock(folder: Path, **_: bool) -> None:
        for entry in folder.iterdir():
            if entry.name != ".lock":
                entry.unlink()

    placed, _target = _placed(repo, tmp_path)
    _stopped(placed)
    monkeypatch.setattr(broken_off, "rmtree", all_but_the_lock)
    broken_off.settle()
    assert (tmp_path / "a.png").is_file() and _journals() == 0


def test_a_file_that_another_server_took_the_name_of_goes(repo, bucket, tmp_path):
    placed, target = _placed(repo, tmp_path)
    repo.images.add([(str(target.resolve()), 32, 24)])
    bucket.held[str(target.resolve())] = picture(200)
    _stopped(placed)
    broken_off.settle()
    assert not target.exists()
    assert bucket.held == {str(target.resolve()): picture(200)}


def test_what_a_living_process_is_placing_is_left_to_it(repo, tmp_path):
    placed, target = _placed(repo, tmp_path)
    stopped = placing.Placed(repo)
    stopped.journal.note(journal.Line(target=str(target.resolve())))  # both found the name free
    _stopped(stopped)
    broken_off.settle()
    assert target.is_file()
    placed.end(back=True)
    broken_off.settle()
    assert (tmp_path / "a.png").read_bytes() == picture(10)
    assert _journals() == 0


def test_a_file_that_was_there_before_is_not_ours(repo, tmp_path):
    there = repo.images_dir / "a.png"
    there.write_bytes(picture(99))
    placed = placing.Placed(repo)
    assert not placed.announce(there)
    _stopped(placed)
    broken_off.settle()
    assert there.read_bytes() == picture(99)


def test_a_file_that_cannot_go_back_is_kept(repo, tmp_path, monkeypatch):
    placed, target = _placed(repo, tmp_path)

    def full(*_: object) -> bool:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(placing, "put_in_place", full)
        placed.end(back=True)
    assert target.read_bytes() == picture(10)
    broken_off.settle()
    assert not target.exists() and (tmp_path / "a.png").read_bytes() == picture(10)


def test_metadata_set_aside_is_in_its_upload_again(repo, tmp_path):
    (tmp_path / "metadata.csv").write_text("name\n")
    placed = placing.Placed(repo)
    placed.set_aside(tmp_path / "metadata.csv")
    assert not (tmp_path / "metadata.csv").exists()
    _stopped(placed)
    broken_off.settle()
    assert (tmp_path / "metadata.csv").read_text() == "name\n"


def test_a_journal_cut_off_in_a_line_is_read_up_to_there(repo, tmp_path):
    placed, target = _placed(repo, tmp_path)
    placed.journal._file.write(b'\n{"target": "/som')
    _stopped(placed)
    broken_off.settle()
    assert not target.exists() and (tmp_path / "a.png").is_file()


def _full(*_: object, **__: object) -> None:
    raise OSError(28, "No space left on device")


def test_a_creation_is_undone_on_a_full_disk_too(repo, tmp_path, monkeypatch):
    """Not even the journal can be written then."""
    (tmp_path / "a.png").write_bytes(picture(10))
    with pytest.raises(StorageFull), placing.placing(repo, whole=True) as placed:
        placed.put(tmp_path / "a.png", repo.images_dir / "a.png")
        monkeypatch.setattr(placed.journal, "_write", _full)
        placed.journal.note(journal.Line(target_fps=5))
    assert (tmp_path / "a.png").read_bytes() == picture(10)
    assert not repo.root.exists() and _journals() == 0
    with pytest.raises(NotFound):
        repo.project.info()


def test_a_creation_whose_journal_cannot_be_made_is_undone(repo, monkeypatch):
    monkeypatch.setattr(journal, "WorkingFolder", _full)
    with pytest.raises(StorageFull), placing.placing(repo, whole=True):
        pass
    assert not repo.root.exists()
    with pytest.raises(NotFound):
        repo.project.info()


def test_a_picture_that_was_sent_stays_when_the_journal_cannot_say_so(repo, bucket, tmp_path, monkeypatch):
    (tmp_path / "a.png").write_bytes(picture(10))
    target = repo.images_dir / "a.png"
    with placing.placing(repo) as placed:
        placed.put(tmp_path / "a.png", target)
        monkeypatch.setattr(placed.journal, "_write", _full)
        assert placing.add_images(repo, placed, [(str(target.resolve()), 32, 24)]) == []
    assert target.is_file() and list(bucket.held) == [str(target.resolve())]


def test_a_line_that_was_half_written_hides_none_after_it(repo, tmp_path):
    placed, _target = _placed(repo, tmp_path)
    placed.journal._file.write(b'\n{"target": "/som')
    (tmp_path / "b.png").write_bytes(picture(20))
    placed.put(tmp_path / "b.png", repo.images_dir / "b.png")
    _stopped(placed)
    broken_off.settle()
    assert list(repo.images_dir.iterdir()) == []
    assert (tmp_path / "a.png").is_file() and (tmp_path / "b.png").is_file()


# ------------------------------------------------ a journal is of one project, whoever has its name by now
def _made_again(repo: ProjectRepository) -> tuple[ProjectRepository, Path]:
    """The project is deleted, and another gets its name and a file of the same name."""
    repo.delete()
    shutil.rmtree(repo.root)
    again = ProjectRepository.create(
        repo.root, name=repo.root.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    again.images_dir.mkdir()
    theirs = again.images_dir / "a.png"
    theirs.write_bytes(picture(200))
    again.images.add([(str(theirs.resolve()), 32, 24)])
    return again, theirs


@pytest.fixture
def cleared(repo: ProjectRepository) -> Iterator[None]:
    yield
    with suppress(NotFound):
        ProjectRepository.open(repo.root).delete()


@pytest.mark.parametrize("undone", [False, True])
def test_the_files_of_a_project_made_again_under_the_name_are_not_ours(repo, cleared, tmp_path, undone):
    placed, _target = _placed(repo, tmp_path)
    if undone:
        placed.journal.note(journal.Line(undone=True))
    _stopped(placed)
    again, theirs = _made_again(repo)
    broken_off.settle()
    assert theirs.read_bytes() == picture(200)
    assert len(again.images.all()) == 1 and _journals() == 0


@pytest.mark.parametrize("whole", [False, True])
def test_an_import_that_outlives_its_project_leaves_the_next_one_of_the_name_alone(
    repo, cleared, tmp_path, whole
):
    (tmp_path / "a.png").write_bytes(picture(10))
    with pytest.raises(NotFound), placing.placing(repo, whole=whole) as placed:
        placed.put(tmp_path / "a.png", repo.images_dir / "a.png")
        _again, theirs = _made_again(repo)
    assert theirs.read_bytes() == picture(200)
    assert _journals() == 0


def test_a_file_that_somebody_else_recorded_is_not_removed(repo, tmp_path):
    """A script takes files that it finds in the folder: this one was there before its own record."""
    placed, target = _placed(repo, tmp_path)
    repo.images.add([(str(target.resolve()), 32, 24)])
    placed.end(back=False)
    assert target.read_bytes() == picture(10)


# ------------------------------------------------------------------------- the order of things
def test_a_folder_that_holds_something_stays_when_its_project_was_never_stored(repo, tmp_path):
    placed, target = _placed(repo, tmp_path)
    kept = repo.root / "notes" / "mine.txt"
    kept.parent.mkdir()
    kept.write_text("mine")
    _stopped(placed)
    repo.delete()
    broken_off.settle()
    assert kept.read_text() == "mine"
    assert not target.exists() and not repo.images_dir.exists()


def test_the_folder_of_a_failed_creation_goes_before_its_row(repo, monkeypatch):
    """Killed in between, the other way round would leave a folder that nobody knows of."""
    found = []
    remove = placing.rmtree

    def watched(root: Path, **how: bool) -> None:
        found.append(repo.project.info().name)
        remove(root, **how)

    monkeypatch.setattr(placing, "rmtree", watched)
    placing.remove_project(repo)
    assert found == [repo.root.name] and not repo.root.exists()


@pytest.mark.parametrize("theirs", [None, "mine.txt"])
@pytest.mark.parametrize("whole", [False, True])
def test_a_project_deleted_while_files_are_placed_leaves_no_empty_folder(repo, tmp_path, whole, theirs):
    """A folder without a project keeps its name taken. One that holds something stays."""
    (tmp_path / "a.png").write_bytes(picture(10))
    with pytest.raises(NotFound), placing.placing(repo, whole=whole) as placed:
        repo.delete()
        shutil.rmtree(repo.root)
        repo.images_dir.mkdir(parents=True)  # for a file that was on its way
        if theirs:
            (repo.root / theirs).write_text("not ours")
        assert placed.put(tmp_path / "a.png", repo.images_dir / "a.png")
    assert (tmp_path / "a.png").read_bytes() == picture(10)
    left = sorted(repo.root.rglob("*")) if repo.root.exists() else None
    shutil.rmtree(repo.root, ignore_errors=True)
    assert left == ([repo.root / theirs] if theirs else None)


def test_a_folder_that_holds_only_whose_it_was_is_empty(repo):
    assert repo.made_its_folder()
    with pytest.raises(NotFound), placing.placing(repo):
        repo.delete()
    assert not repo.root.exists()


def test_a_project_whose_folder_cannot_be_made_is_not_there(tmp_path, monkeypatch):
    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    root = tmp_path / "Full"
    with monkeypatch.context() as patched, pytest.raises(OSError, match="No space"):
        patched.setattr(Path, "write_text", full)
        ProjectRepository.create(
            root, name="Full", setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
        )
    assert not root.exists()
    with pytest.raises(NotFound):
        ProjectRepository.open(root)


@pytest.mark.parametrize("deleted", [False, True])
def test_a_creation_that_is_undone_leaves_the_folder_of_its_namesake(repo, tmp_path, deleted):
    """Two that are made at once, and that are one folder on macOS and Windows."""
    root = repo.root.with_name(repo.root.name.upper())
    if not root.exists():
        pytest.skip("this disk tells the two names apart")
    (repo.images_dir / "theirs.png").write_bytes(picture(5))
    made = ProjectRepository.create(
        root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    (repo.root / "videos").mkdir()
    with pytest.raises((ValueError, NotFound)), placing.placing(made, whole=True):
        if deleted:
            made.delete()
        raise ValueError
    assert (repo.images_dir / "theirs.png").is_file() and (repo.root / "videos").is_dir()
    assert repo.made_its_folder()


def test_status_never_names_a_file_that_is_being_placed(repo, tmp_path):
    """People are told to remove what it names."""
    placed, target = _placed(repo, tmp_path)
    (repo.images_dir / "left.png").write_bytes(picture(5))
    ours = [path for path in strays() if repo.root in path.parents]
    assert ours == [repo.images_dir / "left.png"]
    _stopped(placed)
    assert target not in strays(), "the next start puts it back into its upload"
