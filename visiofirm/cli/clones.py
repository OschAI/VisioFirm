"""A project's dataset in a folder of yours: cloned, refreshed, and sent new images from."""

from __future__ import annotations

import argparse
import contextlib
import shutil
import warnings
import zipfile
from pathlib import Path

from visiofirm.cli import clone_files, console
from visiofirm.cli.answers import report_refused
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.server import CLONE_DIR, CloneConfig, Remote, clone_here, handle, signed_in
from visiofirm.cli.whole import to_the_end
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.exports import ExportContents
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.sdk import MissingFilesWarning, Project


def _download(remote: Remote, clone: CloneConfig, root: Path, *, force: bool, said: str) -> None:
    """Replace the clone's dataset with the export of ``clone.ref``, and say so."""
    project = Project(remote, clone.project)
    # Read first: a commit made during the export shows as one that you do not have yet.
    clone.pulled_head = project.version_status().head
    with clone_files.scratch_in(root) as scratch:
        with warnings.catch_warnings(record=True, action="always", category=MissingFilesWarning) as gone:
            archive = project.export(
                clone.format,
                ref=clone.ref,
                to=scratch / "export.zip",
                unannotated=clone.unannotated,
                progress=console.interactive(),
            )
        new = _unpacked(archive, scratch / "fresh")
        with to_the_end():
            kept = clone_files.replace(root, scratch, new, clone, force=force)
            console.success(
                f"{said} {clone.project}@{clone.ref} ({clone.format}, {_held(archive)}{len(new)} files) in {root}"
            )
            if kept:
                console.warn(f"{len(kept) - 1} file(s) of yours were in the way and are in {root / kept[0]}")
    for warning in gone:
        console.warn(str(warning.message))


def _held(archive: Path) -> str:
    """The images in it, in words; nothing for videos, or from a server that does not say."""
    with zipfile.ZipFile(archive) as zipped:
        held = ExportContents.said_in(zipped.comment)
    if held is None:
        return ""
    left_out = f", {held.left_out} not annotated left out" if held.left_out else ""
    return f"{held.images} images{left_out}, "


def _unpacked(archive: Path, folder: Path) -> dict[str, clone_files.Mark]:
    folder.mkdir()
    with zipfile.ZipFile(archive) as zipped:
        # extractall drops absolute paths and "..", so nothing lands outside the folder.
        zipped.extractall(folder)
        crcs = {member.filename: member.CRC for member in zipped.infolist()}
    return clone_files.marks_of(folder, crcs)


def clone(args: argparse.Namespace) -> int:
    remote = signed_in(args)
    target = Path(args.directory or args.project).resolve()
    if _taken(target):
        console.error(f"{target} exists and is not empty")
        return 1
    config = CloneConfig(
        server=remote.base_url,
        project=args.project,
        ref=args.ref or "main",
        format=args.format,
        unannotated=args.unannotated,
    )
    made = [folder for folder in (target, *target.parents) if not folder.exists()]
    try:
        with clone_files.held(target):
            clone_files.settle(target)  # what a clone that was killed left
            if _taken(target):
                raise VisioFirmError(f"{target} exists and is not empty")
            _download(remote, config, target, force=False, said="Cloned")
    except BaseException:
        with to_the_end():
            _unmake(target, made)
        raise
    return 0


def _taken(target: Path) -> bool:
    """Whether something other than an unfinished clone is there."""
    own = target / CLONE_DIR
    if not target.exists() or (own.is_dir() and not (own / "config.json").exists() and any(own.glob("tmp*"))):
        return False
    return any(child != own or (own / "config.json").exists() for child in target.iterdir())


def _unmake(target: Path, made: list[Path]) -> None:
    """Take back a clone that did not get there: its own folder, and those made for it."""
    own = target / CLONE_DIR
    if (own / "config.json").exists() or any(own.glob("tmp*")):  # it did, or files wait there to be put back
        return
    shutil.rmtree(own, ignore_errors=True)
    for folder in made:
        with contextlib.suppress(OSError):  # not there yet, or somebody else's files are in it
            folder.rmdir()


def pull(args: argparse.Namespace) -> int:
    found = clone_here()
    if not found:
        raise UsedWrongly("Not inside a clone: run `visiofirm clone <project>` first")
    root, config = found
    remote = signed_in(args, config)
    with clone_files.held(root):
        clone_files.settle(root)
        config = CloneConfig.of(root) or config  # another pull may have ended just now
        config.ref = args.ref or config.ref
        config.format = args.format or config.format
        config.unannotated = config.unannotated and config.ref == "main"  # no version knows of any
        listed = config.files is not None
        if not args.force:
            clone_files.refuse(clone_files.changed_since(root, config))
        _download(remote, config, root, force=args.force or not listed, said="Pulled")
    if not listed:
        console.warn(
            "This clone has no list of its files, like those made before 2.0, so nothing was deleted: "
            "what the project no longer has is still there"
        )
    return 0


def push(args: argparse.Namespace) -> int:
    from tqdm import tqdm

    project = handle(args)
    added = before = now = 0
    refused: list[RejectedFile] = []
    with tqdm(unit=" images", disable=not console.interactive()) as bar:

        def arrived(done: int, of: int) -> None:
            nonlocal now
            now, bar.total = done, before + of
            bar.update(before + now - bar.n)

        try:
            for path in args.paths:
                result = project.upload(path, progress=arrived)
                added += result.added
                refused += result.reasons
                before, now = before + result.total, 0
        except KeyboardInterrupt as stopped:
            stopped.add_note(f"{before + now} image(s) were sent; push again to send the rest")
            raise
    console.success(f"Pushed {added} of {before} image(s) to {project.name}")
    return report_refused(refused)


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("clone", help="Download a project's dataset at a version.")
    common(p, project=False)
    p.add_argument("project")
    p.add_argument("directory", nargs="?")
    p.add_argument("--ref", help="Tag, branch or commit (default: the live annotations).")
    p.add_argument("--format", default="YOLO", help="Export format (YOLO, COCO, PASCAL_VOC, CSV, MASK...).")
    p.add_argument("--unannotated", action="store_true", help="Also the images that nobody annotated.")
    p.set_defaults(run=clone)

    p = sub.add_parser("pull", help="Refresh a clone, or move it to another version with --ref.")
    common(p, project=False)
    p.add_argument("--ref")
    p.add_argument("--format")
    p.add_argument("--force", action="store_true", help="Keep files of yours that are in the way aside.")
    p.set_defaults(run=pull)

    p = sub.add_parser("push", help="Upload images to the project.")
    common(p)
    p.add_argument("paths", nargs="+")
    p.set_defaults(run=push)
