"""The files that a clone or a pull put in a folder: listed there, and replaced without touching any other.

``.visiofirm`` has the clone's ``config.json``, the list of files that it names, and while files are being
replaced a folder ``tmp...`` with a journal of what moves where. Naming the new list in ``config.json`` is the
moment at which the new files count: before it everything is put back, after it only the clearing up is left.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import time
import zlib
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import mkdtemp
from typing import Annotated, NamedTuple

from pydantic import AfterValidator, BaseModel, Field

from visiofirm.cli import console
from visiofirm.cli.server import CLONE_DIR, CloneConfig
from visiofirm.cli.whole import locked, to_the_end, written_whole
from visiofirm.core.filenames import folder_key
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.versions import CommitOut

NAMED = 10  # of the files that are in the way


def _inside(name: str) -> str:
    """A name in a list or a journal is of something in the clone, whoever wrote it."""
    path = Path(name)
    if not path.parts or path.anchor or path.drive or "\0" in name:
        raise ValueError("names no file of the clone")
    if ".." in path.parts or ".." in PurePosixPath(name).parts:
        raise ValueError("names a file outside the clone")
    return name


Name = Annotated[str, AfterValidator(_inside)]


class Mark(NamedTuple):
    """What tells whether a file is still as it was put there."""

    size: int
    changed_ns: int
    crc: int


class Listing(BaseModel):
    files: dict[Name, Mark] = {}


class Journal(BaseModel):
    listing: str = Field(pattern=r"^files-\w+\.json$")
    kept: str = Field(pattern=r"^visiofirm-kept-[\d-]+$")
    folders: list[Name]
    moves: list[tuple[Name, Name]]
    respelled: list[tuple[Name, Name]] = []


class Plan(NamedTuple):
    """What a replacement does with the files in the way of the new ones, or gone from them."""

    same: dict[str, Mark]
    stale: list[str]  # put there by the clone, and as it was
    theirs: list[str]  # the person's, or changed by the person
    respelled: list[tuple[str, str]]  # the names of files and folders that stay, but for case or accents


@contextmanager
def held(root: Path) -> Iterator[None]:
    """One clone or pull at a time in a folder."""
    (root / CLONE_DIR).mkdir(parents=True, exist_ok=True)
    with locked(root / CLONE_DIR / "lock", "Another clone or pull is at work in this folder"):
        yield


@contextmanager
def scratch_in(root: Path) -> Iterator[Path]:
    """A folder on the clone's disk, so that moving is instant; afterwards nothing is left half done."""
    try:
        yield Path(mkdtemp(prefix="tmp", dir=root / CLONE_DIR))
    finally:
        with to_the_end():
            settle(root)


def settle(root: Path) -> None:
    """Put back, or clear away, what a clone or pull that ended before its time left."""
    own = root / CLONE_DIR
    config = CloneConfig.of(root)
    current = config.files if config else None
    for scratch in sorted(own.glob("tmp*")):
        entry = _journal(root, scratch / "moves.json")
        if entry is None:
            _keep_what_was_taken(root, scratch / "old")
        elif entry.listing != current:
            _put_back(root, entry)
        # Under another name first: a half removed one would look like files to put back.
        scratch.rename(scratch.with_name(scratch.name.replace("tmp", "done", 1)))
    if config and current and _listing(root, current) is None:
        if (own / current).exists():
            _set_aside(root, own / current)
        config.files = current = None  # as in a clone that never had a list
        _record(root, config)
    for done in own.glob("done*"):
        shutil.rmtree(done, ignore_errors=True)
    for left in (*own.glob("files-*.json"), *own.glob(".*.partial")):
        if left.name != current:
            left.unlink()


def _journal(root: Path, path: Path) -> Journal | None:
    """The moves that were under way; None when none had begun, or when it cannot be told which."""
    if not path.is_file():
        return None
    try:
        return Journal.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        _set_aside(root, path)
        return None


def _set_aside(root: Path, damaged: Path) -> None:
    kept = root / CLONE_DIR / f"damaged-{time.time_ns()}-{damaged.name}"
    damaged.rename(kept)
    console.warn(f"A file of the clone's own was damaged and is not used: it is now {kept}")


def _keep_what_was_taken(root: Path, old: Path) -> None:
    """Without a journal it is not known whose these files are."""
    if any(old.glob("*")):
        kept = _kept_name(root)
        old.rename(root / kept)
        console.warn(f"A pull was stopped before its end; the files it had taken away are in {kept}")


def _put_back(root: Path, entry: Journal) -> None:
    refuse_links(root, [name for move in entry.moves for name in move])
    listing = _listing(root, entry.listing)
    new = listing.files if listing else {}
    for source, target in reversed(entry.moves):
        there, origin = root / target, root / source
        if not os.path.lexists(there) or os.path.lexists(origin):  # not moved yet, or the place is taken
            continue
        is_new = "/fresh/" in source and source.startswith(f"{CLONE_DIR}/")
        if is_new and not (target in new and _is(there, new[target])):  # the person has changed it since
            origin = root / entry.kept / "since" / target
        origin.parent.mkdir(parents=True, exist_ok=True)
        there.rename(origin)
    for before, after in reversed(entry.respelled):
        if (root / after).exists() and (
            not (root / before).exists() or (root / before).samefile(root / after)
        ):
            (root / after).rename(root / before)
    for folder in reversed(entry.folders):
        with contextlib.suppress(OSError):  # something is in it, or it was not made yet
            (root / folder).rmdir()
    _drop_empty(root / entry.kept)
    if (root / entry.kept).exists():
        console.warn(f"A pull was stopped before its end; files of yours are in {entry.kept}")


def _drop_empty(folder: Path) -> None:
    for inner in (*sorted(folder.rglob("*"), reverse=True), folder):
        with contextlib.suppress(OSError):
            inner.rmdir()


def _listing(root: Path, name: str) -> Listing | None:
    """None when it is not there, or damaged."""
    try:
        return Listing.model_validate_json((root / CLONE_DIR / Path(name).name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _listed(root: Path, config: CloneConfig) -> dict[str, Mark]:
    listing = _listing(root, config.files) if config.files else None
    return listing.files if listing else {}


def committed(root: Path, made: CommitOut) -> None:
    """One's own commit on top of what was pulled: there is nothing new to pull."""
    # While a pull is at work it is left at that: `status` then tells of a commit too many, and no less.
    with contextlib.suppress(VisioFirmError), held(root):
        config = CloneConfig.of(root)
        if config and made.branch == "main" and made.parent == config.pulled_head:
            config.pulled_head = made.sha
            _record(root, config)


def _record(root: Path, config: CloneConfig) -> None:
    with written_whole(root / CLONE_DIR / "config.json") as partial:
        partial.write_text(config.model_dump_json(indent=2), encoding="utf-8")


def _crc(path: Path) -> int:
    found = 0
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            found = zlib.crc32(block, found)
    return found


def _is(path: Path, mark: Mark) -> bool:
    if not path.is_file():
        return False
    now = path.stat()
    if now.st_size != mark.size:
        return False
    return now.st_mtime_ns == mark.changed_ns or _crc(path) == mark.crc


def marks_of(fresh: Path, crcs: dict[str, int]) -> dict[str, Mark]:
    """What was unpacked, by its name; ``crcs`` are those of the archive."""
    found = {}
    for path in fresh.rglob("*"):
        name = path.relative_to(fresh).as_posix()
        if path.is_file() and not name.startswith(f"{CLONE_DIR}/"):
            now = path.stat()
            crc = crcs[name] if name in crcs else _crc(path)
            found[name] = Mark(now.st_size, now.st_mtime_ns, crc)
    return found


class _Disk:
    """The names in the clone as its disk has them, which may take ``a`` and ``A`` for one, or ``ä`` and ``ä``."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._names: dict[str, frozenset[str]] = {}

    def _in(self, folder: str) -> frozenset[str]:
        if folder not in self._names:
            try:
                self._names[folder] = frozenset(os.listdir(self._root / folder))
            except OSError:  # no folder
                self._names[folder] = frozenset()
        return self._names[folder]

    def name(self, name: str) -> str | None:
        """How the disk spells this name; None when nothing is there."""
        found = ""
        for part in PurePosixPath(name).parts:
            names = self._in(found)
            if part not in names:
                if not os.path.lexists(self._root / found / part):
                    return None
                part = next((one for one in names if folder_key(one) == folder_key(part)), part)
            found = f"{found}/{part}" if found else part
        return found


def _plan(root: Path, listed: dict[str, Mark], new: dict[str, Mark]) -> Plan:
    disk = _Disk(root)
    same: dict[str, Mark] = {}
    stale: dict[str, str] = {}  # each under its name on the disk, by which one file is met once only
    theirs: dict[str, str] = {}
    for name in (*sorted(listed), *sorted(new.keys() - listed.keys())):
        path, was, now, found = root / name, listed.get(name), new.get(name), disk.name(name)
        if found is None or found in stale or found in theirs:
            continue
        intact = was is not None and _is(path, was)
        if intact and was and now and (was.size, was.crc) == (now.size, now.crc):
            same[name] = was
        elif intact:
            stale[found] = name
        elif now and _is(path, now):
            same[name] = Mark(now.size, path.stat().st_mtime_ns, now.crc)
        elif was or not _is_emptied(root, found, {*stale, *theirs}):
            for inner in [one for one in (*stale, *theirs) if one.startswith(f"{found}/")]:
                stale.pop(inner, None)  # goes with its folder
                theirs.pop(inner, None)
            theirs[found] = name
    for folder in sorted(_folders_of(new)):
        found = disk.name(folder)
        if found and found not in stale and found not in theirs and not (root / folder).is_dir():
            theirs[found] = folder
    going = stale.keys() | theirs.keys()
    named = {*listed, *_folders_of(listed)}
    respelled = [
        (str(PurePosixPath(name).with_name(PurePosixPath(found).name)), name)
        for name in sorted({*same, *_folders_of(new)} - named)
        if (found := disk.name(name)) and found not in going
        if PurePosixPath(found).name != PurePosixPath(name).name
    ]
    return Plan(same, [*stale.values()], [*theirs.values()], respelled)


def _is_emptied(root: Path, folder: str, going: set[str]) -> bool:
    """Whether this is a folder that has nothing but files that go."""
    path = root / folder
    if path.is_symlink() or not path.is_dir():
        return False
    files = (one for one in path.rglob("*") if one.is_symlink() or not one.is_dir())
    return all(one.relative_to(root).as_posix() in going for one in files)


def _folders_of(names: Iterable[str]) -> set[str]:
    return {folder.as_posix() for name in names for folder in PurePosixPath(name).parents} - {"."}


def refuse_links(root: Path, names: Iterable[str]) -> None:
    """Stop when a folder of the clone was replaced by a link: what is at its end is not the clone's."""
    for folder in sorted(_folders_of(names)):
        if (root / folder).is_symlink():
            raise VisioFirmError(
                f"{folder} is a link to another place, which the clone does not write to. Nothing was changed: "
                "put the folder back, or clone the project again"
            )


def changed_since(root: Path, config: CloneConfig) -> list[str]:
    """The clone's files that the person has changed."""
    listed = _listed(root, config)
    refuse_links(root, listed)
    return [
        name for name, was in listed.items() if os.path.lexists(root / name) and not _is(root / name, was)
    ]


def refuse(names: list[str]) -> None:
    """Stop when files that are not the clone's to replace are in the way."""
    if names:
        more = f" and {len(names) - NAMED} more" if len(names) > NAMED else ""
        raise VisioFirmError(
            f"Changed since the last pull, or not from it: {', '.join(names[:NAMED])}{more}. Nothing was changed; "
            "--force keeps them aside in a folder and goes on"
        )


def _kept_name(root: Path) -> str:
    name = f"visiofirm-kept-{time.strftime('%Y%m%d-%H%M%S')}"
    taken = len([*root.glob(f"{name}*")])
    return f"{name}-{taken + 1}" if taken else name


def replace(
    root: Path, scratch: Path, new: dict[str, Mark], config: CloneConfig, *, force: bool
) -> list[str]:
    """Put the files in ``scratch/fresh`` in the clone. Returns the folder and the files that were kept aside.

    ``config`` still names the list of the files that are there; ``force`` is for files of the person in the way.
    """
    listed = _listed(root, config)
    refuse_links(root, [*listed, *new])
    plan = _plan(root, listed, new)
    if not force:
        refuse(plan.theirs)
    fresh = [name for name in new if name not in plan.same]
    kept, within = _kept_name(root), scratch.relative_to(root).as_posix()
    entry = Journal(
        listing=f"files-{scratch.name.removeprefix('tmp')}.json",
        kept=kept,
        folders=_folders_to_make(root, scratch / "fresh"),
        moves=[
            *((name, f"{within}/old/{name}") for name in plan.stale),
            *((name, f"{kept}/{name}") for name in plan.theirs),
            *((f"{within}/fresh/{name}", name) for name in fresh),
        ],
        respelled=plan.respelled,
    )
    listing = Listing(files={**plan.same, **{name: new[name] for name in fresh}})
    for path, content in ((root / CLONE_DIR / entry.listing, listing), (scratch / "moves.json", entry)):
        with written_whole(path) as partial:
            partial.write_text(content.model_dump_json(), encoding="utf-8")
    going = len(entry.moves) - len(fresh)
    _move(root, entry.moves[:going])
    for before, after in entry.respelled:
        (root / before).rename(root / after)
    _move(root, entry.moves[going:])
    for folder in entry.folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    config.files = entry.listing
    _record(root, config)
    _drop_folders(root, plan.stale)
    return [kept, *plan.theirs] if plan.theirs else []


def _move(root: Path, moves: list[tuple[str, str]]) -> None:
    for source, target in moves:
        if (root / target).is_dir():  # emptied just now
            _drop_empty(root / target)
        (root / target).parent.mkdir(parents=True, exist_ok=True)
        (root / source).rename(root / target)


def _folders_to_make(root: Path, fresh: Path) -> list[str]:
    folders = sorted(path.relative_to(fresh).as_posix() for path in fresh.rglob("*") if path.is_dir())
    return [name for name in folders if not (root / name).is_dir() and not name.startswith(CLONE_DIR)]


def _drop_folders(root: Path, gone: Iterable[str]) -> None:
    """Remove the folders that the clone's files leave empty."""
    for folder in sorted(_folders_of(gone), reverse=True):
        with contextlib.suppress(OSError):
            (root / folder).rmdir()
