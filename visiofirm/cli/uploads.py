"""Files on their way into a project."""

from __future__ import annotations

import argparse
from typing import get_args

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, refusal_code, report, report_refused
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.server import Remote, handle, remote_of
from visiofirm.domain import UpAxis
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.uploads import UploadCreated
from visiofirm.sdk import Staged


def _send(remote: Remote, what: list[str], resume: str | None) -> Staged:
    """Send the files; when that is cut off, say how to carry on."""
    upload_id = resume or UploadCreated.model_validate(remote.request("POST", "/uploads")).upload_id
    try:
        return remote.upload(what, upload_id=upload_id, progress=console.interactive())
    except KeyboardInterrupt:
        console.warn(f"What arrived is kept: carry on with --resume {upload_id}")
        raise
    except VisioFirmError as exc:
        if resume is None and "upload_id" not in exc.context:  # refused before a file was sent
            remote.discard_upload(upload_id)
        raise


def uploads(args: argparse.Namespace) -> int:
    """Stage files on the server, see what arrived, import them, or throw them away."""
    remote = remote_of(args)
    if args.action == "send":
        if not args.what:
            raise UsedWrongly("uploads send needs files, folders or zips")
        staged = _send(remote, args.what, args.resume)
        if args.json:
            print_json(staged)
            return refusal_code(staged.rejected)
        console.success(f"Upload {staged.upload_id}: {staged.stored} file(s) staged")
        return report_refused(staged.rejected)
    if len(args.what) != 1:
        raise UsedWrongly(f"uploads {args.action} needs one upload id, as `uploads send` prints it")
    upload_id = args.what[0]
    if args.action == "discard":
        remote.discard_upload(upload_id)
        return report(args, None, f"Discarded upload {upload_id}")
    if args.action == "import":
        done = handle(args).import_upload(upload_id, target_fps=args.fps, up_axis=args.up_axis)
        if args.json:
            print_json(done)
            return refusal_code(done.rejected)
        console.success(f"Imported {done.new_images} image(s) and {done.new_videos} video(s)")
        code = report_refused(done.rejected)
        if done.advice:
            console.warn(done.advice)
        return code
    found = remote.upload_status(upload_id)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["File", "Bytes", "State"],
        [[name, size, "complete"] for name, size in found.files.items()]
        + [
            [found.pending_names.get(file_id, file_id), "", f"{received} chunk(s) received"]
            for file_id, received in found.pending_chunks.items()
        ],
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("uploads", help="Stage files to import: send, status, import, discard.")
    common(p)
    p.add_argument("action", choices=["send", "status", "import", "discard"])
    p.add_argument("what", nargs="+", help="send: files, folders or zips; otherwise the upload's id.")
    p.add_argument("--resume", metavar="ID", help="send: carry on an interrupted upload.")
    p.add_argument("--fps", type=float, default=5.0, help="import: frames taken per second of video.")
    p.add_argument(
        "--up-axis", choices=get_args(UpAxis), default="auto", help="import: a 3D scene's up axis."
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=uploads)
