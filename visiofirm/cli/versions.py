"""The versions of a project's annotations."""

from __future__ import annotations

import argparse

from visiofirm.cli import clone_files, console
from visiofirm.cli.arguments import Commands, UsedWrongly, common
from visiofirm.cli.database import db_status
from visiofirm.cli.server import clone_here, handle, place_of
from visiofirm.config import get_settings
from visiofirm.core.addresses import shown
from visiofirm.sdk import Project


def _has_install() -> bool:
    settings = get_settings()
    return settings.database_url_override is not None or settings.database_file.is_file()


def status(args: argparse.Namespace) -> int:
    """Of a project on a server; where none is named, and outside a clone, of the install on this machine."""
    if args.project is None and clone_here() is None and _has_install():
        return db_status(args)
    remote, name, root, clone = place_of(args)
    project = Project(remote, name)
    found = project.version_status()
    console.heading(f"{name} on {shown(remote.base_url)}")
    if root and clone:
        behind = clone.pulled_head != found.head and clone.ref == "main"
        console.info(
            f"clone: {root} at {clone.ref} ({clone.format})"
            + (" - new commits on the server, run `visiofirm pull`" if behind else "")
        )
    if found.head:
        console.info(f"{found.branch}: {found.head[:10]} {project.get_commit(found.head).message}")
    else:
        console.info(f"{found.branch}: no commits yet")
    console.info(f"{found.commits} commit(s), {found.tags} tag(s), {found.branches} branch(es)")
    if found.uncommitted_images:
        console.warn(f"{found.uncommitted_images} image(s) changed since the last commit")
    else:
        console.info("nothing to commit")
    return 0


def log(args: argparse.Namespace) -> int:
    project = handle(args)
    commits = project.log(ref=args.ref or "main", limit=args.limit)
    labels: dict[str, list[str]] = {}
    for ref in project.refs():
        if ref.commit:
            labels.setdefault(ref.commit, []).append(ref.name)
    for commit in commits:
        names = labels.get(commit.sha, [])
        decoration = f" ({', '.join(names)})" if names else ""
        console.info(f"{console.paint(commit.sha[:10], 'yellow')}{decoration} {commit.message}")
        stats = commit.stats
        console.hint(
            f"    {commit.origin or ''}  {commit.created_at[:19]}  "
            f"{stats.get('images', '?')} images, {stats.get('annotations', '?')} annotations"
        )
    if not commits:
        console.info('No commits yet: `visiofirm commit -m "first version"`')
    return 0


def diff(args: argparse.Namespace) -> int:
    found = handle(args).diff(args.base, args.target or "main", limit=args.limit)
    if args.json:
        console.info(found.model_dump_json(by_alias=True, indent=2))
        return 0
    console.heading(f"{args.base} → {args.target or 'main'}")
    console.info("  ".join(f"{k}: {v}" for k, v in found.summary.model_dump().items()))
    colours = {"added": "green", "removed": "red", "relabeled": "yellow", "moved": "cyan"}
    for image in found.images[: args.limit]:
        console.info(console.paint(image.image, "bold"))
        lines = [
            *(("added", str(a.get("label", ""))) for a in image.added),
            *(("removed", str(a.get("label", ""))) for a in image.removed),
            *(("relabeled", f"{r.from_label} → {r.to_label}") for r in image.relabeled),
            *(("moved", str(m.after.get("label", ""))) for m in image.moved),
        ]
        for kind, text in lines:
            console.info(f"  {console.paint(kind.ljust(9), colours[kind])} {text}")
    return 0


def commit(args: argparse.Namespace) -> int:
    remote, name, root, clone = place_of(args)
    made = Project(remote, name).commit(args.message, branch=args.branch, allow_empty=args.allow_empty)
    if root and clone and (clone.project, clone.server) == (name, remote.base_url):
        clone_files.committed(root, made)
    console.success(f"[{made.branch} {made.sha[:10]}] {made.message}")
    return 0


def tag(args: argparse.Namespace) -> int:
    project = handle(args)
    if args.delete:
        if not args.name:
            raise UsedWrongly("tag --delete needs the name of the tag")
        project.delete_tag(args.name)
        console.success(f"Deleted tag {args.name}")
        return 0
    if not args.name:
        for ref in project.refs():
            if ref.kind == "tag":
                lock = " (protected)" if ref.protected else ""
                console.info(f"{ref.name}{lock}  {(ref.commit or '')[:10]}")
        return 0
    made = project.tag(args.name, args.ref, protected=args.protected)
    console.success(f"Tagged {(made.commit or '')[:10]} as {made.name}")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("status", help="Commits and uncommitted changes, or the state of this install.")
    common(p)
    p.set_defaults(run=status)

    p = sub.add_parser("log", help="Commit history.")
    common(p)
    p.add_argument("--ref")
    p.add_argument("-n", "--limit", type=int, default=20)
    p.set_defaults(run=log)

    p = sub.add_parser("diff", help="What changed between two versions.")
    common(p)
    p.add_argument("base", help="From: tag, branch, commit or @empty.")
    p.add_argument("target", nargs="?", help="To (default: main, the live annotations).")
    p.add_argument("-n", "--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=diff)

    p = sub.add_parser("commit", help="Record the annotations as a version.")
    common(p)
    p.add_argument("-m", "--message", required=True)
    p.add_argument("--branch", default="main", help="The branch to commit (default: main).")
    p.add_argument("--allow-empty", action="store_true")
    p.set_defaults(run=commit)

    p = sub.add_parser("tag", help="List tags, or tag a version.")
    common(p)
    p.add_argument("name", nargs="?")
    p.add_argument("ref", nargs="?", help="What to tag (default: main).")
    p.add_argument("--protected", action="store_true", help="The tag cannot be moved or deleted.")
    p.add_argument("-d", "--delete", action="store_true")
    p.set_defaults(run=tag)
