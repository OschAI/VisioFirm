"""Projects: made on a server, and those of this install listed, archived and deleted."""

from __future__ import annotations

import argparse
from typing import get_args

from visiofirm.accounts.user import init_db
from visiofirm.cli import console
from visiofirm.cli.answers import print_json, refusal_code, report_refused
from visiofirm.cli.arguments import Commands, UsedWrongly, common, group, words
from visiofirm.cli.server import remote_of
from visiofirm.cli.whole import to_the_end
from visiofirm.config import get_settings
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import UpAxis
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.services.project_removal import removal_of


def create(args: argparse.Namespace) -> int:
    """Create a project from a type or a template, importing files when given."""
    if (args.type is None) == (args.template is None):
        raise UsedWrongly("Say what the project is: --type, or --template KEY")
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
        print_json(made.detail().model_copy(update={"rejected": made.refused}))
        return refusal_code(made.refused)
    console.success(f"Created {made.name}")
    return report_refused(made.refused)


def sample(args: argparse.Namespace) -> int:
    """Get the project to practise on: made the first time, then the one you have."""
    made = remote_of(args).sample_project(org=args.org)
    if args.json:
        print_json(made.detail())
        return 0
    console.success(f"{made.name} is ready to open")
    return 0


def list_projects(args: argparse.Namespace) -> int:
    init_db()
    store = get_organisation_store()
    console.heading("Projects")
    rows = []
    for folder, info in ProjectRepository.catalogue():
        record = store.project_record(folder)
        owner = store.organisation(record.org_id).slug if record else "—"
        try:
            totals = ProjectRepository.open(get_settings().projects_dir / folder).statistics.totals()
            progress = f"{totals.annotated}/{totals.images}"
        except NotFound:
            progress = "—"
        rows.append([folder, info.name, str(info.setup_type), owner, progress, info.created_at[:19]])
    console.table(["Folder", "Name", "Type", "Workspace", "Annotated", "Created"], rows)
    return 0


def show_project(args: argparse.Namespace) -> int:
    init_db()
    folder = _folder_of(args.project)
    if folder is None:
        console.error(f"No project named '{args.project}'.")
        return 1
    repo = ProjectRepository.open(get_settings().projects_dir / folder)
    info, stats = repo.project.info(), repo.statistics.summary()
    record = get_organisation_store().project_record(repo.folder)
    console.heading(info.name)
    console.table(
        ["Field", "Value"],
        [
            ["Folder", repo.folder],
            ["Type", str(info.setup_type)],
            ["Description", info.description or "—"],
            ["Created", info.created_at],
            ["Visibility", record.visibility if record else "—"],
            ["Archived", "yes" if record and record.archived else "no"],
            ["Classes", ", ".join(repo.classes.names()) or "—"],
            ["Images", stats.total_images],
            ["Annotated", stats.annotated_images],
            ["Reviewed", stats.reviewed_images],
            ["Media", str(repo.root)],
        ],
    )
    if stats.class_distribution:
        console.heading("Class distribution")
        console.table(["Class", "Annotations"], sorted(stats.class_distribution.items()))
    return 0


def delete_project(args: argparse.Namespace) -> int:
    """Delete the project of exactly this name, and the folder the install keeps its files in."""
    init_db()
    try:
        removal = removal_of(_folder_of(args.project) or args.project)
    except NotFound:
        raise UsedWrongly(
            f"No project has exactly the name '{args.project}': `visiofirm projects list`"
        ) from None
    except ValidationFailed as refused:
        raise UsedWrongly(refused.detail, **refused.context) from None
    repo = removal.repo
    called = _called(repo)
    if not args.yes:
        images = repo.statistics.summary().total_images
        what = f"{called}, {images} image(s) and every annotation on them"
        if not removal.record_only:
            what += f", and the folder {removal.place}"
        if not console.interactive():
            raise UsedWrongly(f"This deletes {what}: add --yes to go ahead")
        console.warn(f"This deletes {what}.")
        if not console.confirm(f"Delete {called} permanently", default=False):
            console.info("Left alone.")
            return 0
    with to_the_end():
        removal.carry_out()
        console.success(f"Deleted {called}.")
    return 0


def _folder_of(name: str) -> str | None:
    """The folder of the project that has exactly this name, its folder's or else the one it is shown with."""
    projects = ProjectRepository.catalogue()
    if any(folder == name for folder, _ in projects):
        return name
    shown = [folder for folder, info in projects if info.name == name]
    if len(shown) > 1:
        raise UsedWrongly(f"{len(shown)} projects are called '{name}': give the folder, {', '.join(shown)}")
    return shown[0] if shown else None


def _called(repo: ProjectRepository) -> str:
    """The project as a person knows it: by the name it is shown with, and by its folder where that differs."""
    shown = repo.project.info().name
    return f"'{repo.folder}'" if shown == repo.folder else f"'{shown}' ({repo.folder})"


def archive_project(args: argparse.Namespace) -> int:
    """Archive (read-only, hidden from the dashboard) or unarchive a project."""
    init_db()
    folder = _folder_of(args.project)
    if folder is None:
        console.error(f"No project named '{args.project}'.")
        return 1
    archived = args.action == "archive"
    get_organisation_store().set_archived(folder, archived)
    console.success(f"{'Archived' if archived else 'Unarchived'} '{folder}'.")
    return 0


def add_commands(sub: Commands) -> None:
    actions = group(sub, "projects", "Inspect and remove projects.")
    actions.add_parser("list", help="Every project, with its progress.").set_defaults(run=list_projects)
    show = actions.add_parser("show", help="One project in detail.")
    show.add_argument("project")
    show.set_defaults(run=show_project)
    for action, text in (
        ("archive", "Make a project read-only and hide it from the dashboard."),
        ("unarchive", "Make an archived project writable again."),
    ):
        archive = actions.add_parser(action, help=text)
        archive.add_argument("project")
        archive.set_defaults(run=archive_project)
    delete = actions.add_parser("delete", help="Delete a project and its media.")
    delete.add_argument("project")
    delete.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation.")
    delete.set_defaults(run=delete_project)

    p = sub.add_parser("create", help="Create a project, importing files when given.")
    common(p, project=False)
    p.add_argument("name")
    p.add_argument("files", nargs="*", help="Images, videos, zips, folders, COCO or YOLO files.")
    p.add_argument("--type", help='What it annotates: "Bounding Box", "Segmentation", "OCR"...')
    p.add_argument("--template", metavar="KEY", help="Create it from a template (`visiofirm templates`).")
    p.add_argument("--classes", help="Comma-separated classes.")
    p.add_argument("--description", default="")
    p.add_argument("--org", help="The workspace it belongs to.")
    p.add_argument("--ocr-language", metavar="CODE", help="OCR projects: the default language, e.g. fr.")
    p.add_argument("--fps", type=float, default=5.0, help="Videos: frames taken per second (default 5).")
    p.add_argument("--up-axis", choices=get_args(UpAxis), default="auto", help="3D scenes: the up axis.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=create)

    p = sub.add_parser("sample", help="Get a small sample project to practise on.")
    common(p, project=False)
    p.add_argument("--org", help="The workspace it goes to.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=sample)
