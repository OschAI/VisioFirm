"""More commands against a VisioFirm server: the work itself, from a terminal.

    visiofirm create Harbour --type "Bounding Box" --classes boat,buoy ./photos
    visiofirm preannotate --project Harbour --threshold 0.3
    visiofirm accept --min-confidence 0.8 | discard --max-confidence 0.2
    visiofirm uncertainty | evaluations        what to label next; how good the runs are
    visiofirm flags | comments | sets | compare what people said and where they disagree
    visiofirm bulk tag --set field=weather --set value=rain --images a.jpg b.jpg
    visiofirm document --versions              project.json and its history

They name a server and a project as :mod:`visiofirm.cli.remote`'s commands do.
"""

from __future__ import annotations

import argparse
import json
from typing import get_args

from pydantic import JsonValue

from visiofirm.cli import console
from visiofirm.cli.remote import (
    assignments,
    common,
    handle,
    print_json,
    read_json,
    remote_of,
    report,
    report_job,
    words,
)
from visiofirm.domain import UpAxis
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import IssueCategory
from visiofirm.schemas_analytics import BulkAction, BulkRequest
from visiofirm.schemas_runs import UncertaintyOrder


# ------------------------------------------------------------ projects and uploads
def create(args: argparse.Namespace) -> int:
    """Create a project from a type or a template, importing files when given."""
    if (args.type is None) == (args.template is None):
        raise ValidationFailed("Say what the project is: --type, or --template KEY")
    made = remote_of(args).create_project(
        args.name,
        setup_type=args.type,
        template=args.template,
        classes=words(args.classes) or (),
        description=args.description,
        files=args.files or None,
        target_fps=args.fps,
        up_axis=args.up_axis,
        org=args.org,
        ocr_language=args.ocr_language,
        progress=console.interactive(),
    )
    if args.json:
        print_json(made.detail())
        return 0
    console.success(f"Created {made.name}")
    return 0


def uploads(args: argparse.Namespace) -> int:
    """Stage files on the server, see what arrived, import them, or throw them away."""
    remote = remote_of(args)
    if args.action == "send":
        if not args.what:
            raise ValidationFailed("uploads send needs files, folders or zips")
        staged = remote.upload(args.what, upload_id=args.resume, progress=console.interactive())
        if args.json:
            print_json(staged)
            return 0
        console.success(f"Upload {staged.upload_id}: {staged.stored} file(s) staged")
        for refused in staged.rejected:
            console.warn(f"{refused.filename}: {refused.reason}")
        return 0
    if len(args.what) != 1:
        raise ValidationFailed(f"uploads {args.action} needs one upload id, as `uploads send` prints it")
    upload_id = args.what[0]
    if args.action == "discard":
        remote.discard_upload(upload_id)
        return report(args, None, f"Discarded upload {upload_id}")
    if args.action == "import":
        done = handle(args).import_upload(upload_id, target_fps=args.fps, up_axis=args.up_axis)
        if args.json:
            print_json(done)
            return 0
        console.success(f"Imported {done.new_images} image(s) and {done.new_videos} video(s)")
        for refused in done.rejected:
            console.warn(f"{refused.filename}: {refused.reason}")
        return 0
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


# ---------------------------------------------------------------------- predictions
def preannotate(args: argparse.Namespace) -> int:
    """Run the detector over the images still to annotate (or --images), as predictions."""
    job = handle(args).preannotate(
        mode=args.mode,
        model=args.model,
        device=args.device,
        box_threshold=args.threshold,
        segmenter=args.segmenter,
        images=args.images,
        classes=words(args.classes),
        prompt_map={cls: str(phrase) for cls, phrase in assignments(args.prompt).items()} or None,
        task=args.task,
    )
    return report_job(
        job,
        args,
        "Pre-annotation",
        lambda counts: (
            f"{counts.get('processed', 0)} image(s) processed; "
            f"{counts.get('predictions', 0)} prediction(s) to review"
        ),
    )


def accept(args: argparse.Namespace) -> int:
    """Turn predictions into annotations; --dry-run only counts them."""
    done = handle(args).accept_predictions(
        min_confidence=args.min_confidence,
        video_id=args.video,
        images=args.images,
        classes=words(args.classes),
        origin=args.origin,
        run_id=args.run_id,
        task=args.task,
        dry_run=args.dry_run,
    )
    if args.json:
        print_json(done)
    elif args.dry_run:
        console.info(f"{done.would_accept} prediction(s) would be accepted")
    else:
        console.success(f"Accepted {done.accepted} prediction(s)")
    return 0


def discard(args: argparse.Namespace) -> int:
    """Delete predictions; --dry-run only counts them."""
    narrowed = (args.images, args.classes, args.origin, args.run_id, args.max_confidence, args.task)
    if not (args.dry_run or args.yes) and all(item is None for item in narrowed):
        raise ValidationFailed(
            "discard without a filter deletes every prediction of the project: add --yes to go ahead"
        )
    done = handle(args).discard_predictions(
        images=args.images,
        classes=words(args.classes),
        origin=args.origin,
        run_id=args.run_id,
        max_confidence=args.max_confidence,
        task=args.task,
        dry_run=args.dry_run,
    )
    if args.json:
        print_json(done)
    elif args.dry_run:
        console.info(f"{done.would_delete} prediction(s) would be deleted")
    else:
        console.success(f"Deleted {done.deleted} prediction(s)")
    return 0


def evaluations(args: argparse.Namespace) -> int:
    """The stored evaluations; `visiofirm evaluate --evaluation ID` shows one."""
    found = handle(args).evaluations(run_id=args.run_id, limit=args.limit)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Run", "Baseline", "Task", "Created", "By"],
        [
            [
                item.id,
                item.run_id,
                item.baseline_run_id or "",
                item.task or "",
                item.created_at.strftime("%Y-%m-%d %H:%M"),
                item.created_by_name or "",
            ]
            for item in found
        ],
    )
    return 0


def uncertainty(args: argparse.Namespace) -> int:
    """The images whose predictions are least certain, first."""
    found = handle(args).uncertainty(
        order=args.order,
        threshold=args.threshold,
        run_id=args.run_id,
        task=args.task,
        limit=args.limit,
        offset=args.offset,
    )
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Image", "Predictions", "Best confidence", "Margin"],
        [
            [
                item.filename,
                item.predictions,
                "" if item.max_confidence is None else f"{item.max_confidence:.2f}",
                "" if item.margin is None else f"{item.margin:.2f}",
            ]
            for item in found.items
        ],
    )
    return 0


# ---------------------------------------------------------------------- review
def flags(args: argparse.Namespace) -> int:
    """Review flags: list them, add one to an image, or resolve one."""
    project = handle(args)
    if args.action == "add":
        if not args.target or not args.text:
            raise ValidationFailed("flags add needs an image and a reason")
        made = project.flag(args.target, args.text, annotation_id=args.annotation)
        return report(args, made, f"Flag {made.id} on {made.image}")
    if args.action == "resolve":
        done = project.resolve_flag(_number(args.target, "flags resolve"), args.text or "")
        return report(args, done, f"Resolved flag {done.id}")
    found = project.flags(include_resolved=args.all, image=args.target)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Image", "Annotation", "Reason", "Created", "Resolution"],
        [
            [
                item.id,
                item.image or "",
                item.annotation_id or "",
                item.reason,
                item.created_at,
                (item.resolution or "resolved") if item.resolved_at else "",
            ]
            for item in found
        ],
    )
    return 0


def comments(args: argparse.Namespace) -> int:
    """Comments and issues: list them, add one, reply, resolve or reopen."""
    project = handle(args)
    if args.action == "add":
        if not args.target or not args.text:
            raise ValidationFailed("comments add needs an image and a text")
        made = project.comment(args.target, args.text, parent_id=args.reply_to, issue=args.issue)
        return report(args, made, f"Comment {made.id} on {made.image}")
    if args.action in ("resolve", "reopen"):
        comment_id = _number(args.target, f"comments {args.action}")
        done = project.resolve_comment(comment_id, resolved=args.action == "resolve")
        return report(args, done, f"Comment {done.id} is {'resolved' if done.resolved else 'open'}")
    found = project.comments(
        args.target, unresolved=args.unresolved, mentions_me=args.mentions_me, issues=args.issues
    )
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Image", "Author", "Kind", "State", "Text"],
        [
            [
                item.id,
                item.image,
                item.author,
                item.category or item.kind,
                "resolved" if item.resolved else "open",
                item.body,
            ]
            for item in found
        ],
    )
    return 0


def sets(args: argparse.Namespace) -> int:
    """Who annotated an image on their own, and how far each pass is."""
    found = handle(args).annotation_sets(args.image)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Annotator", "State", "Objects", "Updated"],
        [
            [item.id, item.owner, item.status, "hidden" if item.hidden else item.objects, item.updated_at]
            for item in found.sets
        ],
    )
    if found.blind:
        console.hint("Blind annotation is on: submit your own pass to see the others'.")
    return 0


def compare(args: argparse.Namespace) -> int:
    """Where the annotators of an image agree, object by object."""
    found = handle(args).compare(args.image, ai=args.ai or args.run_id is not None, run_id=args.run_id)
    if args.json:
        print_json(found)
        return 0
    names = {person.key: person.name for person in found.participants}
    console.table(
        ["Object", "State", "IoU", "Who has it"],
        [
            [
                item.label,
                item.state,
                f"{item.iou:.2f}",
                ", ".join(names.get(key, key) for key in item.members),
            ]
            for item in found.objects
        ],
    )
    for pair in found.pairwise:
        console.info(f"{names.get(pair.a, pair.a)} and {names.get(pair.b, pair.b)}: F1 {pair.f1:.2f}")
    if found.agreement is not None:
        console.info(f"Agreement: {found.agreement:.2f}")
    return 0


def log_time(args: argparse.Namespace) -> int:
    """Add active seconds to an image's time, for work done in another tool."""
    done = handle(args).log_time(args.image, args.seconds)
    if args.json:
        print_json(done)
        return 0
    console.success(f"{done.recorded:g} s recorded on {done.image}; {done.total:g} s in all")
    return 0


# ---------------------------------------------------------------------- many images
# What --set may name: the action and its images have arguments of their own.
BULK_OPTIONS = BulkRequest.model_fields.keys() - {"action", "images", "filter"}


def bulk(args: argparse.Namespace) -> int:
    """One action on many images, as a background job."""
    if [args.images is not None, args.filter_file is not None, args.all].count(True) != 1:
        raise ValidationFailed("Say which images with one of --images, --filter FILE or --all")
    if args.action == "delete" and not args.yes:
        raise ValidationFailed("bulk delete removes the images and everything on them: add --yes to go ahead")
    if args.action == "discard_predictions" and args.all and not args.yes:
        raise ValidationFailed(
            "bulk discard_predictions --all deletes every prediction of the project: add --yes to go ahead"
        )
    params: dict[str, JsonValue] = assignments(args.params)
    unknown = sorted(params.keys() - BULK_OPTIONS)
    if unknown:
        raise ValidationFailed(
            f"--set takes the action's options, not {', '.join(unknown)}", options=sorted(BULK_OPTIONS)
        )
    spec = read_json(args.filter_file) if args.filter_file else None
    job = handle(args).bulk(args.action, images=args.images, filter=spec, **params)
    return report_job(job, args, f"Bulk {args.action}", lambda counts: json.dumps(counts))


def similar(args: argparse.Namespace) -> int:
    """Images that look like one, or like a description; --build indexes the project first."""
    project = handle(args)
    if args.build:
        return report_job(
            project.build_similarity_index(),
            args,
            "The similarity index",
            lambda counts: f"Indexed {counts.get('embedded', 0)} image(s)",
        )
    if (args.image is None) == (args.text is None):
        raise ValidationFailed("Give an image, or --text for a description")
    found = project.similar(image=args.image, text=args.text, k=args.limit)
    if args.json:
        print_json(found)
        return 0
    console.table(["Image", "Score"], [[item.image, f"{item.score:.3f}"] for item in found])
    return 0


def depth(args: argparse.Namespace) -> int:
    """An image's depth map in metres, every image's with --all, or the models with --models."""
    project = handle(args)
    if args.models:
        models = project.depth_models()
        if args.json:
            print_json(models)
            return 0
        console.table(
            ["Model", "Backend", "Parameters (M)", "Note"],
            [
                [m.name + (" (default)" if m.default else ""), m.backend, m.parameters_m, m.note]
                for m in models
            ],
        )
        return 0
    if args.all:
        job = project.estimate_depths(model=args.model, refresh=args.refresh, device=args.device)
        return report_job(
            job,
            args,
            "Depth",
            lambda counts: (
                f"Depth of {counts.get('estimated', 0)} image(s); {counts.get('failed', 0)} could not be read"
            ),
        )
    if not args.image:
        raise ValidationFailed("Give an image, --all or --models")
    found = project.depth(args.image, model=args.model, refresh=args.refresh, device=args.device)
    if args.json:
        print_json(found)
        return 0
    console.success(
        f"{found.image}: {found.min_depth:.2f} to {found.max_depth:.2f} m, "
        f"{found.width}x{found.height}, {found.model}"
    )
    return 0


# ---------------------------------------------------------------------- project.json
def document(args: argparse.Namespace) -> int:
    """The project's project.json: print it (or an older version), list versions, or apply a file."""
    project = handle(args)
    if args.versions:
        found = project.schema_versions()
        if args.json:
            print_json(found)
            return 0
        console.table(
            ["Version", "Created", "Tasks", "Fields", "Columns", "Note"],
            [
                [
                    f"{item.version}{' (current)' if item.current else ''}",
                    item.created_at or "",
                    item.tasks,
                    item.fields,
                    item.columns,
                    item.note or "",
                ]
                for item in found
            ],
        )
        return 0
    if args.apply is None:
        print_json(project.schema(args.at_version))
        return 0
    result = project.set_schema(
        read_json(args.apply),
        dry_run=args.dry_run,
        confirm=args.confirm,
        strategy=args.strategy,
        note=args.note,
    )
    if args.json:
        print_json(result)
        return 0
    for change in result.impact:
        console.warn(change.message)
    if result.applied:
        console.success(f"project.json is at version {result.schema_version}")
        return 0
    if result.requires_confirmation and not args.dry_run:
        console.error("Nothing was changed: add --confirm to go ahead")
        return 1
    console.info("Nothing was changed: this was a dry run")
    return 0


def _number(text: str | None, what: str) -> int:
    if text is None or not text.isdigit():
        raise ValidationFailed(f"{what} needs an id, as the list shows it")
    return int(text)


# ---------------------------------------------------------------------- parser
def add_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    def predictions(parser: argparse.ArgumentParser) -> None:
        """Which predictions: shared by accept and discard."""
        parser.add_argument("--images", nargs="+", metavar="FILE", help="Only on these images.")
        parser.add_argument("--classes", help="Only these classes, comma-separated.")
        parser.add_argument("--origin", help="Only from here, e.g. grounding-dino.")
        parser.add_argument("--run-id", help="Only from this prediction run.")
        parser.add_argument("--task", help="Only this task's.")
        parser.add_argument("--dry-run", action="store_true", help="Only say how many.")
        parser.add_argument("--json", action="store_true")

    def waits(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--no-wait", action="store_true", help="Print the job's id and return at once.")
        parser.add_argument("--json", action="store_true", help="Print the job as the API returns it.")

    p = sub.add_parser("create", help="Create a project, importing files when given.")
    common(p, project=False)
    p.add_argument("name")
    p.add_argument("files", nargs="*", help="Images, videos, zips, folders, COCO or YOLO files.")
    p.add_argument("--type", help='What it annotates: "Bounding Box", "Segmentation", "OCR"...')
    p.add_argument("--template", metavar="KEY", help="Create it from a template (`visiofirm templates`).")
    p.add_argument("--classes", help="Comma-separated classes.")
    p.add_argument("--description", default="")
    p.add_argument("--org", help="The organisation it belongs to.")
    p.add_argument("--ocr-language", metavar="CODE", help="OCR projects: the default language, e.g. fr.")
    p.add_argument("--fps", type=float, default=5.0, help="Videos: frames taken per second (default 5).")
    p.add_argument("--up-axis", choices=get_args(UpAxis), default="auto", help="3D scenes: the up axis.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=create)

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

    p = sub.add_parser("preannotate", help="Predict on the images still to annotate, for review.")
    common(p)
    p.add_argument("--mode", choices=["zero-shot", "custom-model", "clip"], default="zero-shot")
    p.add_argument("--model", default="tiny", help="tiny, base, or your own model's file.")
    p.add_argument("--threshold", type=float, default=0.2, help="Confidence floor (default 0.2).")
    p.add_argument("--segmenter", default="auto", help="What turns boxes into masks.")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    p.add_argument("--images", nargs="+", metavar="FILE", help="These images instead.")
    p.add_argument("--classes", help="Only these classes, comma-separated.")
    p.add_argument(
        "--prompt",
        action="append",
        default=[],
        metavar="CLASS=PHRASE",
        help="What to look for as that class.",
    )
    p.add_argument("--task", help="Predict for this task.")
    waits(p)
    p.set_defaults(run=preannotate)

    p = sub.add_parser("accept", help="Turn predictions into annotations.")
    common(p)
    p.add_argument("--min-confidence", type=float, default=0.5, help="Only at or above this (default 0.5).")
    p.add_argument("--video", type=int, metavar="ID", help="Only on this video.")
    predictions(p)
    p.set_defaults(run=accept)

    p = sub.add_parser("discard", help="Delete predictions.")
    common(p)
    p.add_argument("--max-confidence", type=float, help="Only below this (default: all).")
    predictions(p)
    p.add_argument("--yes", action="store_true", help="Go ahead without any of the filters.")
    p.set_defaults(run=discard)

    p = sub.add_parser("evaluations", help="The stored evaluations, newest first.")
    common(p)
    p.add_argument("--run-id", help="Only this run's.")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=evaluations)

    p = sub.add_parser("uncertainty", help="The images to label next, least certain first.")
    common(p)
    p.add_argument("--order", choices=get_args(UncertaintyOrder), default="least_confident")
    p.add_argument("--threshold", type=float, default=0.5, help="no_predictions_above: the confidence.")
    p.add_argument("--run-id", help="Rank by this run's predictions.")
    p.add_argument("--task", help="Rank by this task's predictions.")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=uncertainty)

    p = sub.add_parser("flags", help="Review flags: list, add, resolve.")
    common(p)
    p.add_argument("action", nargs="?", choices=["list", "add", "resolve"], default="list")
    p.add_argument("target", nargs="?", help="list, add: an image; resolve: the flag's id.")
    p.add_argument("text", nargs="?", help="add: the reason; resolve: the answer.")
    p.add_argument("--annotation", type=int, metavar="ID", help="add: flag this annotation.")
    p.add_argument("--all", action="store_true", help="list: the resolved ones too.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=flags)

    p = sub.add_parser("comments", help="Comments and issues: list, add, resolve, reopen.")
    common(p)
    p.add_argument("action", nargs="?", choices=["list", "add", "resolve", "reopen"], default="list")
    p.add_argument("target", nargs="?", help="list, add: an image; resolve, reopen: the comment's id.")
    p.add_argument("text", nargs="?", help="add: what to say; @username asks a member.")
    p.add_argument("--reply-to", type=int, metavar="ID", help="add: answer this comment.")
    p.add_argument("--issue", choices=get_args(IssueCategory), help="add: file it as an issue.")
    p.add_argument("--unresolved", action="store_true", help="list: the open ones.")
    p.add_argument("--mentions-me", action="store_true", help="list: those that name you.")
    p.add_argument("--issues", action="store_true", help="list: only issues.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=comments)

    p = sub.add_parser("sets", help="Who annotated an image on their own.")
    common(p)
    p.add_argument("image")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=sets)

    p = sub.add_parser("compare", help="Where an image's annotators agree.")
    common(p)
    p.add_argument("image")
    p.add_argument("--ai", action="store_true", help="Compare the predictions too.")
    p.add_argument("--run-id", help="Compare this run's predictions.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=compare)

    p = sub.add_parser("log-time", help="Record active time spent on an image elsewhere.")
    common(p)
    p.add_argument("image")
    p.add_argument("seconds", type=float)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=log_time)

    p = sub.add_parser("bulk", help="One action on many images: assign, status, split, tag, flag...")
    common(p)
    p.add_argument("action", choices=get_args(BulkAction))
    p.add_argument("--images", nargs="+", metavar="FILE", help="These images.")
    p.add_argument("--filter", dest="filter_file", metavar="FILE", help="Images matching a JSON filter.")
    p.add_argument("--all", action="store_true", help="Every image of the project.")
    p.add_argument(
        "--set",
        dest="params",
        action="append",
        default=[],
        metavar="KEY=value",
        help='The action\'s options, e.g. stage=done, split=val or to=["ada"]; repeatable.',
    )
    p.add_argument("--yes", action="store_true", help="delete, and discard_predictions with --all: go ahead.")
    waits(p)
    p.set_defaults(run=bulk)

    p = sub.add_parser("similar", help="Images like one, or like a description.")
    common(p)
    p.add_argument("image", nargs="?")
    p.add_argument("--text", help="Describe what to look for.")
    p.add_argument("--build", action="store_true", help="Index the project's images first.")
    p.add_argument("--limit", type=int, default=10)
    waits(p)
    p.set_defaults(run=similar)

    p = sub.add_parser("depth", help="3D projects: an image's depth map, or every image's.")
    common(p)
    p.add_argument("image", nargs="?")
    p.add_argument("--all", action="store_true", help="Estimate every image, in the background.")
    p.add_argument("--models", action="store_true", help="List the depth models.")
    p.add_argument("--model", help="Which of --models (default: the project's).")
    p.add_argument("--refresh", action="store_true", help="Estimate again what is already known.")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    waits(p)
    p.set_defaults(run=depth)

    p = sub.add_parser("document", help="project.json: print it, list its versions, or apply a file.")
    common(p)
    p.add_argument("--version", type=int, dest="at_version", help="Print this version.")
    p.add_argument("--versions", action="store_true", help="List the versions.")
    p.add_argument("--apply", metavar="FILE", help="Replace it with this file.")
    p.add_argument("--dry-run", action="store_true", help="--apply: only say what would change.")
    p.add_argument("--confirm", action="store_true", help="--apply: go ahead when answers would be lost.")
    p.add_argument("--strategy", choices=["archive", "map"], default="archive")
    p.add_argument("--note", help="--apply: what this version is for.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=document)
