"""Git-style commands against a VisioFirm server: your datasets, from a terminal.

    visiofirm login http://labels.acme.com      sign in once; stores an access token
    visiofirm clone warehouse-ppe --ref v3      the dataset at a tag, branch or commit
    visiofirm pull                              refresh a clone (or switch with --ref)
    visiofirm push ./new_images                 upload images to the clone's project
    visiofirm status | log | diff v2 v3         where the annotations stand
    visiofirm commit -m "..." | tag v4          record a version
    visiofirm prefs set show_labels=true        your display preferences
    visiofirm balance                           class balance, and what would even it out
    visiofirm videos | track 3 --to 120         a video project's videos; track through one
    visiofirm assign a.jpg b.jpg --to ada       hand images out; `visiofirm queue` shows yours

A clone is a folder holding the exported dataset plus ``.visiofirm/config.json``
(server, project, ref, format), so the commands inside it need no arguments.
Credentials live in ``~/.config/visiofirm/credentials.json`` (mode 600), one
access token per server; ``visiofirm logout`` revokes it on the server too.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import get_args

from pydantic import BaseModel, JsonValue

from visiofirm.actor import Via
from visiofirm.cli import console
from visiofirm.days import TZ_HELP
from visiofirm.domain import IncidentSource, IncidentStatus, SignupMode
from visiofirm.errors import AuthenticationFailed, ValidationFailed, VisioFirmError
from visiofirm.keys import label
from visiofirm.schemas import AnnotationIn, JobStatus, TokenCreated
from visiofirm.sdk import Client, Job, Project
from visiofirm.sdk._shared import UNSET
from visiofirm.sdk.config import Credentials, ServerLogin, normalise

CLONE_DIR = ".visiofirm"


class CloneConfig(BaseModel):
    """``.visiofirm/config.json``: what a clone holds, so commands inside it need no arguments."""

    server: str
    project: str
    ref: str = "main"
    format: str = "YOLO"
    pulled_head: str | None = None

    def save(self, root: Path) -> None:
        (root / CLONE_DIR).mkdir(exist_ok=True)
        (root / CLONE_DIR / "config.json").write_text(self.model_dump_json(indent=2))


# ----------------------------------------------------------------------- client
class Remote(Client):
    """A signed-in server, as the CLI and its plugins talk to it."""

    def __init__(self, url: str, token: str) -> None:
        # Exports of a large dataset take minutes to build.
        super().__init__(normalise(url), api_key=token, timeout=600, user_agent="visiofirm-cli")

    call = Client.request  # the name CLI plugins use


def _remote(args: argparse.Namespace, clone: CloneConfig | None = None) -> Remote:
    creds = Credentials.load()
    url = args.server or (clone.server if clone else None) or os.environ.get("VISIOFIRM_URL") or creds.default
    if not url:
        raise AuthenticationFailed("Not signed in: run `visiofirm login <server-url>` first")
    url = normalise(url)
    entry = creds.servers.get(url)
    token = (
        os.environ.get("VISIOFIRM_API_KEY")
        or os.environ.get("VISIOFIRM_TOKEN")
        or (entry.token if entry else None)
    )
    if not token:
        raise AuthenticationFailed(f"Not signed in to {url}: run `visiofirm login {url}`")
    return Remote(url, token)


def _clone_config() -> tuple[Path, CloneConfig] | None:
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        config = folder / CLONE_DIR / "config.json"
        if config.exists():
            return folder, CloneConfig.model_validate_json(config.read_text())
    return None


def _project_and_remote(args: argparse.Namespace) -> tuple[Remote, str, Path | None, CloneConfig | None]:
    """The server and project a command acts on: its --server/--project, else the clone it runs in."""
    root, clone = _clone_config() or (None, None)
    project = args.project or (clone.project if clone else None)
    if not project:
        raise ValidationFailed("Name the project with --project, or run this inside a clone")
    return _remote(args, clone), project, root, clone


def remote_of(args: argparse.Namespace) -> Remote:
    """The server a command acts on when it names no project: --server, the clone's, else the default."""
    return _remote(args, (_clone_config() or (None, None))[1])


def handle(args: argparse.Namespace) -> Project:
    """The project a command acts on."""
    remote, project, _, _ = _project_and_remote(args)
    return Project(remote, project)


def report(args: argparse.Namespace, answer: BaseModel | None, said: str) -> int:
    """What a change did: one line, or with --json what the API returned (null when that is nothing)."""
    if not args.json:
        console.success(said)
    elif answer is None:
        print("null")
    else:
        print_json(answer)
    return 0


def print_json(answer: BaseModel | Sequence[BaseModel]) -> None:
    """What the API returned, as --json prints it."""
    found = (
        answer.model_dump(mode="json")
        if isinstance(answer, BaseModel)
        else [row.model_dump(mode="json") for row in answer]
    )
    print(json.dumps(found, indent=2))


def read_json(path: str) -> dict[str, JsonValue]:
    """The JSON object a file holds."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValidationFailed("Could not read the JSON file", file=path, reason=str(exc)) from exc
    if not isinstance(data, dict):
        raise ValidationFailed("The file must hold a JSON object", file=path)
    return data


def _report_progress(status: JobStatus) -> None:
    """One line per step a job reports: "120/360 frames"."""
    if status.counts is not None and status.state == "running":
        counts = status.counts
        console.detail(f"  {counts.done}/{counts.total} {counts.items or ''}".rstrip())


def report_job(
    job: Job, args: argparse.Namespace, what: str, done: Callable[[Mapping[str, JsonValue]], str]
) -> int:
    """Follow a job to its end and say what it did, or with --no-wait only print its id."""
    if args.no_wait:
        if args.json:
            print_json(job.status())
        else:
            console.info(job.id)
        return 0
    result = job.wait(progress=_report_progress)
    if args.json:
        print_json(result)
        return 1 if result.state == "cancelled" else 0
    if result.state == "cancelled":
        console.warn(f"{what} was cancelled")
        return 1
    console.success(done(result.result or {}))
    return 0


def words(text: str | None) -> list[str] | None:
    """A comma-separated option's values; None when the option was left out."""
    return None if text is None else [part.strip() for part in text.split(",") if part.strip()]


# ---------------------------------------------------------------------- login
def _new_token(url: str, username: str, password: str) -> TokenCreated:
    """Sign in as a browser does, asking for the second step if there is one, and make an access token."""
    try:
        browser = Client.sign_in(url, username, password)
    except AuthenticationFailed as exc:
        if exc.context.get("reason") != "two_factor":
            raise
        if not console.interactive():
            raise AuthenticationFailed("This account uses two-step sign-in: pass --token instead") from exc
        code = input("Authentication code (or a recovery code): ").strip()
        browser = Client.sign_in(url, username, password, code=code)
    with browser:
        return browser.create_token(f"CLI on {platform.node() or 'this machine'}")


def login(args: argparse.Namespace) -> int:
    url = normalise(args.server)
    token = args.token or os.environ.get("VISIOFIRM_TOKEN")
    if not token:
        if not console.interactive() and not (args.username and args.password_stdin):
            console.error("Pass --token, or run interactively to sign in with your password.")
            return 2
        username = args.username or input("Username or email: ")
        password = sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Password: ")
        made = _new_token(url, username, password)
        token, token_id = made.token, made.id
    else:
        token_id = None
    username = Remote(url, token).me().username
    creds = Credentials.load()
    creds.servers[url] = ServerLogin(token=token, token_id=token_id, username=username)
    creds.default = url
    creds.save()
    console.success(f"Signed in to {url} as {username}")
    console.hint(f"Token stored in {Credentials.path()}")
    return 0


def logout(args: argparse.Namespace) -> int:
    creds = Credentials.load()
    url = normalise(args.server) if args.server else creds.default
    entry = creds.servers.pop(url, None) if url else None
    if url is None or entry is None:
        console.warn("Not signed in.")
        return 0
    if entry.token_id is not None:
        try:
            Remote(url, entry.token).revoke_token(entry.token_id)
        except VisioFirmError:  # signing out locally must not depend on the server
            console.hint("Could not revoke the token on the server; it was removed locally.")
    if creds.default == url:
        creds.default = next(iter(creds.servers), None)
    creds.save()
    console.success(f"Signed out of {url}")
    return 0


def whoami(args: argparse.Namespace) -> int:
    remote = _remote(args)
    console.info(f"{remote.me().username} on {remote.base_url}")
    return 0


# ---------------------------------------------------------------- clone / pull
def _download(remote: Remote, clone: CloneConfig, root: Path) -> int:
    """Replace the clone's dataset with the export of ``clone.ref``; returns the file count."""
    project = Project(remote, clone.project)
    (root / CLONE_DIR).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=root / CLONE_DIR
    ) as scratch:  # on the clone's disk, kept by the wipe
        archive = project.export(
            clone.format, ref=clone.ref, to=Path(scratch) / "export.zip", progress=console.interactive()
        )
        for child in root.iterdir() if root.exists() else []:
            if child.name != CLONE_DIR:
                shutil.rmtree(child) if child.is_dir() else child.unlink()
        root.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zipped:
            # extractall drops absolute paths and "..", so nothing lands outside the clone.
            zipped.extractall(root)
            files = sum(not member.is_dir() for member in zipped.infolist())
    clone.pulled_head = project.version_status().head
    clone.save(root)
    return files


def clone(args: argparse.Namespace) -> int:
    remote = _remote(args)
    target = Path(args.directory or args.project).resolve()
    if target.exists() and any(target.iterdir()):
        console.error(f"{target} exists and is not empty")
        return 1
    config = CloneConfig(
        server=remote.base_url, project=args.project, ref=args.ref or "main", format=args.format
    )
    files = _download(remote, config, target)
    console.success(f"Cloned {config.project}@{config.ref} ({config.format}, {files} files) into {target}")
    return 0


def pull(args: argparse.Namespace) -> int:
    found = _clone_config()
    if not found:
        raise ValidationFailed("Not inside a clone: run `visiofirm clone <project>` first")
    root, config = found
    remote = _remote(args, config)
    config.ref = args.ref or config.ref
    config.format = args.format or config.format
    files = _download(remote, config, root)
    console.success(f"Pulled {config.project}@{config.ref} ({config.format}, {files} files)")
    return 0


def push(args: argparse.Namespace) -> int:
    project = handle(args)
    added = total = 0
    for path in args.paths:
        result = project.upload(path, progress=console.interactive())
        added += result.added
        total += result.total
    console.success(f"Pushed {added} of {total} image(s) to {project.name}")
    return 0


# ------------------------------------------------------------------- versions
def status(args: argparse.Namespace) -> int:
    remote, name, root, clone = _project_and_remote(args)
    project = Project(remote, name)
    found = project.version_status()
    console.heading(f"{name} on {remote.base_url}")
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
    remote, name, _, _ = _project_and_remote(args)
    project = Project(remote, name)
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
    made = handle(args).commit(args.message, branch=args.branch, allow_empty=args.allow_empty)
    console.success(f"[{made.branch} {made.sha[:10]}] {made.message}")
    return 0


def tag(args: argparse.Namespace) -> int:
    remote, name, _, _ = _project_and_remote(args)
    project = Project(remote, name)
    if args.delete:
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


# ----------------------------------------------------------------- preferences
def _assignment(text: str) -> tuple[str, JsonValue]:
    """``key=value``, the value read as JSON when it is JSON (0.5, true) and as text otherwise."""
    key, sep, raw = text.partition("=")
    if not sep or not key.strip():
        raise ValidationFailed("Write it as KEY=value", got=text)
    try:
        value: JsonValue = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    return key.strip(), value


def assignments(texts: Sequence[str]) -> dict[str, JsonValue]:
    """Repeated ``KEY=value`` options as a mapping."""
    return dict(map(_assignment, texts))


def _shortcuts(remote: Client, assignments: list[str]) -> int:
    """The editors' actions with your keys; ``tool.rect=x,shift+x`` sets some, ``tool.rect=`` resets one."""
    changes: dict[str, list[str] | None] = {}
    for text in assignments:
        action, sep, keys = text.partition("=")
        if not sep:
            raise ValidationFailed("Write each shortcut as ACTION=key,key", got=text)
        changes[action.strip()] = [key for key in keys.split(",") if key.strip()] or None
    found = remote.me.shortcuts.set(changes) if changes else remote.me.shortcuts.get()
    console.table(
        ["Action", "What it does", "Keys", ""],
        [
            [
                action.id,
                action.label,
                ", ".join(map(label, action.keys)) or "-",
                "yours" if action.id in found.custom else "",
            ]
            for action in found.actions
            if not action.gesture
        ],
    )
    for warning in found.warnings:
        console.warn(warning.message)
    return 0


def prefs(args: argparse.Namespace) -> int:
    remote = _remote(args)
    if args.action == "shortcuts":
        return _shortcuts(remote, args.assignments)
    if args.action == "set":
        found = remote.set_preferences(**assignments(args.assignments))
    elif args.action == "reset":
        found = remote.reset_preferences()
    else:
        found = remote.preferences()
    rows = found.model_dump(mode="json").items()
    console.table(["Preference", "Value"], [[key, json.dumps(value)] for key, value in rows])
    return 0


def balance(args: argparse.Namespace) -> int:
    """The class balance table and what to do about it."""
    found = handle(args).class_balance(task=args.task)
    if args.json:
        print_json(found)
        return 0
    video = found.unit == "frame"
    rows = [
        [
            row.label,
            row.instances,
            row.images,
            f"{row.share:.0%}",
            "/".join(str(getattr(row.sizes, k)) if row.sizes else "-" for k in ("small", "medium", "large")),
            *([row.tracks] if video else []),
            "short" if row.under_represented else "",
        ]
        for row in found.classes
    ]
    unit = "Frames" if video else "Images"
    console.table(["Class", "Annotations", unit, "Share", "S/M/L", *(["Tracks"] if video else []), ""], rows)
    ratio = found.imbalance_ratio
    console.info(
        f"\n{found.labelled_images}/{found.total_images} {unit.lower()} labelled, "
        f"{found.objects_per_image} per labelled {found.unit}" + (f", imbalance {ratio}:1" if ratio else "")
    )
    for line in found.suggestions:
        console.info(f"- {line}")
    return 0


def analytics(args: argparse.Namespace) -> int:
    """Per-person and per-day project analytics, or its CSV."""
    found = handle(args).analytics(
        from_date=args.from_date,
        to_date=args.to_date,
        days=args.days,
        tz=args.tz,
        format="csv" if args.csv else "json",
    )
    if isinstance(found, str):
        print(found, end="" if found.endswith("\n") else "\n")
        return 0
    if args.json:
        print_json(found)
        return 0
    console.heading(f"{found.project}: {found.from_date} to {found.to_date} ({found.tz})")
    totals = found.totals
    console.info(
        f"{totals.images} images, {totals.annotated_images} worked on, {totals.reviewed_images} reviewed, "
        f"{totals.objects} objects, {totals.time_seconds:.0f} s active"
        + (f" ({totals.accept_rate:.0%} prediction accept)" if totals.accept_rate is not None else "")
    )
    console.table(
        ["Person", "Images", "Objects", "Time", "s/image", "Accept", "Agreement", "Accuracy"],
        [
            [
                person.username,
                person.images,
                person.objects,
                f"{person.time_seconds:.0f}s",
                "-" if person.time_per_image is None else f"{person.time_per_image:.1f}",
                "-" if person.accept_rate is None else f"{person.accept_rate:.0%}",
                "-" if person.agreement is None else f"{person.agreement:.2f}",
                "-" if person.accuracy is None else f"{person.accuracy:.2f}",
            ]
            for person in found.people
        ],
    )
    active_days = [
        day
        for day in found.by_day
        if day.images or day.time_seconds or day.predictions_accepted or day.predictions_rejected
    ]
    console.table(
        ["Day", "Images", "Objects", "Time", "Reviewed", "Accepted", "Rejected"],
        [
            [
                day.day,
                day.images,
                day.objects,
                f"{day.time_seconds:.0f}s",
                day.reviewed,
                day.predictions_accepted,
                day.predictions_rejected,
            ]
            for day in (active_days or found.by_day[:7])
        ],
    )
    return 0


# --------------------------------------------------------------------- workflow
def assign(args: argparse.Namespace) -> int:
    """Hand images to people, or with no --to back to the pool."""
    kind = "review" if args.review else "annotate"
    done = handle(args).assign(args.images, args.to, kind=kind, split=args.split)
    if args.to:
        console.success(f"{done.images} image(s) assigned to {kind}: {done.tasks} task(s)")
    else:
        console.success(f"{done.images} image(s) back in the pool")
    return 0


def queue(args: argparse.Namespace) -> int:
    """Where your queue stands, and with --next the image to open next, claimed for you."""
    project = handle(args)
    kind = "review" if args.review else "annotate"
    if args.next:
        found = project.next_task(
            kind,
            order=args.order,
            threshold=args.threshold,
            task=args.task,
            run_id=args.run_id,
        )
        if found.image is None:
            console.info(
                "Nothing in your queue" + (": task limit reached" if found.queue.limit_reached else "")
            )
            return 0
        console.success(f"{found.image.image} ({found.image.stage.replace('_', ' ')}), claimed for you")
        return 0
    state = project.queue(kind)
    limit = f" of {state.task_limit}" if state.task_limit else ""
    console.info(
        f"{state.remaining} image(s) to {kind}, {state.assigned} assigned to you; "
        f"you submitted {state.submitted}{limit}"
    )
    return 0


# ---------------------------------------------------------------------- video
def tasks(args: argparse.Namespace) -> int:
    """The project's tasks: list what each asks of its annotators, add one, change one or remove one."""
    project = handle(args)
    made = None
    if args.add:
        if not args.type:
            raise ValidationFailed("tasks --add needs --type")
        made = project.tasks.add(
            args.add,
            args.type,
            name=args.name,
            classes=words(args.classes) or (),
            config=assignments(args.config) or None,
        )
    elif args.update:
        changes: dict[str, JsonValue] = {
            "name": args.name,
            "position": args.position,
            "archived": args.archive,
            "config": assignments(args.config) or None,
        }
        changes = {key: value for key, value in changes.items() if value is not None}
        if not changes:
            raise ValidationFailed("Say what to change: --name, --config, --position, --archive or --restore")
        made = project.tasks.update(args.update, **changes)
    elif args.remove:
        made = project.tasks.remove(args.remove, archive=bool(args.archive))
        if made is None:
            return report(args, None, f"Deleted task {args.remove}")
    if made is not None:
        if args.json:
            print_json(made)
            return 0
        console.success(f"Task {made.key} ({made.name}, {made.type}){', archived' if made.archived else ''}")
        return 0
    found = project.tasks.list(archived=args.archived)
    if args.json:
        print_json(found)
        return 0
    rows = [
        [task.key, task.name, task.type, ", ".join(task.classes) or "-", "archived" if task.archived else ""]
        for task in found
    ]
    console.table(["Key", "Task", "Type", "Classes", ""], rows)
    return 0


def schema(args: argparse.Namespace) -> int:
    """A class's attribute schema and skeleton; --set FILE replaces them from a JSON file."""
    project = handle(args)
    if args.set_file:
        data = read_json(args.set_file)
        attributes = data["attributes"] if "attributes" in data else None
        skeleton = data["skeleton"] if "skeleton" in data else UNSET
        hotkey = data.get("hotkey", UNSET)
        found = project.class_schema(
            args.class_name, attributes=attributes, skeleton=skeleton, hotkey=hotkey, task=args.task
        )
    else:
        found = project.class_schema(args.class_name, task=args.task)
    if args.json:
        print_json(found)
        return 0
    if found.attributes:
        rows = [
            [
                attr.key,
                attr.type,
                ", ".join(attr.options or []),
                "yes" if attr.required else "",
                f"Alt+{attr.hotkey}" if attr.hotkey else "",
            ]
            for attr in found.attributes
        ]
        console.table(["Attribute", "Type", "Options", "Required", "Hotkey"], rows)
    else:
        console.info("No attributes on this class.")
    if found.skeleton:
        console.info(f"Skeleton {found.skeleton.name}: {len(found.skeleton.points)} points")
    if found.hotkey:
        console.info(f"Key in the editors: {label(found.hotkey)}")
    return 0


def ocr(args: argparse.Namespace) -> int:
    """Read an image's text, search the project's transcriptions, or OCR every pending image."""
    project = handle(args)
    if args.search:
        found = project.search_text(args.search, limit=args.limit, task=args.task)
        if args.json:
            print_json(found)
            return 0
        console.table(
            ["Image", "Annotation", "Label", "Text"],
            [[m.image, m.annotation_id, m.label, m.text] for m in found.matches],
        )
        console.info(f"{found.total} match(es)")
        return 0
    languages = args.language or None
    if args.preannotate:
        job = project.ocr(
            engine=args.engine, languages=languages, granularity=args.granularity, task=args.task
        )
        return report_job(
            job,
            args,
            "OCR",
            lambda counts: (
                f"Read {counts.get('processed', 0)} image(s); "
                f"{counts.get('predictions', 0)} text region(s) stored"
            ),
        )
    if not args.image:
        raise ValidationFailed("Give an image to read, --search TEXT, or --preannotate")
    region = [float(v) for v in args.region.split(",")] if args.region else None
    found = project.read_text(
        args.image,
        region=region,
        engine=args.engine,
        languages=languages,
        granularity=args.granularity,
        task=args.task,
    )
    if args.json:
        print_json(found)
        return 0
    print(found.text)
    return 0


def videos(args: argparse.Namespace) -> int:
    project = handle(args)
    rows = []
    for video in project.videos():
        frames = project.video_annotations(video.id).values()
        keyframes = sum(bool(group.annotations) for group in frames)
        tracked = sum(bool(group.predictions) for group in frames)
        rows.append([video.id, video.name, video.frame_count, f"{video.fps:g}", keyframes, tracked])
    console.table(["Id", "Video", "Frames", "fps", "Keyframes", "Tracked"], rows)
    return 0


def track(args: argparse.Namespace) -> int:
    """Track from the boxes saved on frames in the range: they are the keyframes."""
    project = handle(args)
    end = (
        args.end
        if args.end is not None
        else next(v.frame_count - 1 for v in project.videos() if v.id == args.video)
    )
    seeds = [
        AnnotationIn.model_validate({**annotation.model_dump(exclude_none=True), "keyframe_frame": n})
        for n, group in project.video_annotations(args.video).items()
        if args.start <= n <= end
        for annotation in group.annotations
        if args.kind != "keypoints" or annotation.type == "keypoints"
    ]
    if not seeds:
        raise ValidationFailed("No saved annotation in the range to track from", start=args.start, end=end)
    method = args.method or ("flow" if args.kind == "keypoints" else "cv2")
    if args.kind != "keypoints" and method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints: pass --kind keypoints")
    job = project.track(
        args.video,
        start_frame=args.start,
        end_frame=end,
        annotations=seeds,
        method=method,
        kind=args.kind,
        tracker_type=args.tracker,
        use_keyframes=args.keyframes,
        sam_model=args.sam_model,
        pose_model=args.pose_model,
        device=args.device,
        output_type=args.output,
        bbox_padding_px=args.padding,
    )
    return report_job(
        job,
        args,
        "Tracking",
        lambda counts: (
            f"Tracked {counts.get('frames', 0)} frame(s); "
            f"{counts.get('stored', 0)} box(es) stored as predictions"
        ),
    )


def tracks(args: argparse.Namespace) -> int:
    """A video's persistent tracks, with their labels and per-track attributes."""
    found = handle(args).tracks(args.video)
    if args.json:
        print_json(found)
        return 0
    rows = [
        [track.id, track.label, json.dumps(track.attributes, ensure_ascii=False), track.created_at or ""]
        for track in found
    ]
    console.table(["Id", "Track", "Attributes", "Created"], rows)
    return 0


def track_attr(args: argparse.Namespace) -> int:
    """Set an attribute on a track (the whole track, a frame, until the next change or to the end)."""
    try:
        value = json.loads(args.value)
    except json.JSONDecodeError:
        value = args.value
    if value == "null":
        value = None
    result = handle(args).set_track_attribute(
        args.track, args.key, value, from_frame=args.from_frame, until=args.until, task=args.task
    )
    if args.json:
        print_json(result)
        return 0
    console.success(
        f"Track {result.track_id}: {result.key} = {result.value!r} ({result.scope}, {result.updated} row(s))"
    )
    return 0


# ---------------------------------------------------------------------- parser
# ---------------------------------------------------------------------- admin
def _size(n: JsonValue) -> str:
    value = float(n) if isinstance(n, int | float) else 0.0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def admin(args: argparse.Namespace) -> int:
    """The admin console's reads, for install administrators; anyone else exits 1 with the reason."""
    console_admin = _remote(args).admin
    answer: BaseModel | Sequence[BaseModel]
    if args.what == "signup":
        if args.mode is None:
            raise ValidationFailed("Say the sign-up mode: open, invite or closed")
        answer = console_admin.set_signup(args.mode, require_two_factor=args.require_two_factor)
    elif args.what == "overview":
        answer = console_admin.overview(days=args.days, tz=args.tz)
    elif args.what == "users":
        answer = console_admin.users(search=args.search)
    elif args.what == "orgs":
        answer = console_admin.orgs()
    elif args.what == "projects":
        answer = console_admin.projects()
    elif args.what == "storage":
        answer = console_admin.storage()
    else:
        answer = console_admin.audit(
            days=args.days, channel=args.channel, limit=args.limit, search=args.search
        )
    if args.json or isinstance(answer, BaseModel):
        print_json(answer)
        return 0
    columns = {
        "users": ["username", "email", "admin", "disabled", "two_factor", "organisations", "last_seen_at"],
        "orgs": ["slug", "name", "members", "projects", "bytes"],
        "projects": ["name", "org", "setup_type", "images", "bytes", "archived"],
        "audit": ["ts", "username", "channel", "action", "target"],
    }[args.what]
    console.table(
        columns,
        [[_size(getattr(row, c)) if c == "bytes" else getattr(row, c) for c in columns] for row in answer],
    )
    return 0


# ------------------------------------------------------- fields, columns, templates
def templates(args: argparse.Namespace) -> int:
    """List the built-in project.json templates and saved custom ones, save one or delete one."""
    remote = remote_of(args)
    if args.save:
        if args.from_file:
            saved = remote.create_template(
                args.save, description=args.description, document=read_json(args.from_file)
            )
        else:
            saved = handle(args).save_as_template(args.save, description=args.description)
        if args.json:
            print_json(saved)
            return 0
        console.success(f"Saved template {saved.key} ({saved.name})")
        return 0
    if args.delete:
        remote.delete_template(args.delete)
        return report(args, None, f"Deleted template {args.delete}")
    if args.show:
        found = remote.get_template(args.show)
        print_json(found)
        return 0
    listed = remote.list_templates()
    if args.json:
        print(json.dumps([item.model_dump(mode="json", exclude_none=True) for item in listed], indent=2))
        return 0
    console.table(
        ["Key", "Name", "Media", "Built-in", "Tasks", "Fields", "Columns"],
        [
            [
                item.key,
                item.name,
                item.media,
                "yes" if item.builtin else "",
                len(item.document.tasks),
                len(item.document.fields),
                len(item.document.columns),
            ]
            for item in listed
        ],
    )
    return 0


def fields(args: argparse.Namespace) -> int:
    """A project's item fields: list, add or replace from a JSON file, or remove one."""
    project = handle(args)
    result: JsonValue | None = None
    if args.add_file:
        data = read_json(args.add_file)
        added = project.fields.add(data, position=args.position, confirm=args.confirm, strategy=args.strategy)
        result = added.model_dump(mode="json", exclude_none=True)
    elif args.remove:
        result = project.fields.remove(args.remove, confirm=args.confirm, strategy=args.strategy).model_dump(
            mode="json", exclude_none=True
        )
    if args.json and result is not None:
        print(json.dumps(result, indent=2))
        return 0
    listed = project.fields.list()
    if args.json:
        print(json.dumps([item.model_dump(mode="json", exclude_none=True) for item in listed], indent=2))
        return 0
    console.table(
        ["Key", "Type", "Required", "Group", "Options", "Default"],
        [
            [
                item.key,
                item.type,
                "yes" if item.required else "",
                item.group or "",
                ", ".join(item.options or []),
                json.dumps(item.default) if item.default is not None else "",
            ]
            for item in listed
        ],
    )
    return 0


def columns(args: argparse.Namespace) -> int:
    """A project's custom grid columns: list, add from a JSON file, or remove one."""
    project = handle(args)
    if args.add_file:
        data = read_json(args.add_file)
        created = project.columns.add(data)
        if args.json:
            print_json(created)
            return 0
        console.success(f"Added column {created.key} ({created.name}); values are being computed")
        return 0
    if args.remove:
        project.columns.remove(args.remove)
        return report(args, None, f"Removed column {args.remove}")
    listed = project.columns.list()
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Key", "Name", "Source", "Format", "Editor", "Grid"],
        [
            [
                item.key,
                item.name,
                item.source.type,
                item.format,
                "yes" if item.show_in_editor else "",
                "yes" if item.show_in_grid else "",
            ]
            for item in listed
        ],
    )
    console.info(f"{len(listed)} of 10 custom columns")
    return 0


def model_runs(args: argparse.Namespace) -> int:
    """A project's prediction runs: every pre-annotation, detection, tracker, agent and import write."""
    listed = handle(args).runs(task=args.task, kind=args.kind, limit=args.limit)
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Id", "Kind", "Model", "Task", "Images", "Predictions", "Created", "By"],
        [
            [
                item.id,
                item.kind,
                item.model,
                item.task or "",
                item.image_count,
                item.prediction_count,
                item.created_at.strftime("%Y-%m-%d %H:%M"),
                item.created_by_name or "",
            ]
            for item in listed
        ],
    )
    return 0


def _fmt_metric(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def evaluate(args: argparse.Namespace) -> int:
    """Evaluate a run against the Final set, or show a stored evaluation with --evaluation."""
    project = handle(args)
    if args.evaluation is not None:
        found = project.evaluation(args.evaluation)
    else:
        if not args.run_id:
            raise ValidationFailed("Name a run id (visiofirm runs lists them), or --evaluation ID")
        found = project.evaluate_run(
            args.run_id,
            task=args.task,
            baseline_run_id=args.baseline,
            iou_threshold=args.iou,
            confidence_threshold=args.confidence,
        )
    if args.json:
        print_json(found)
        return 0
    against = f" vs {found.baseline_run_id}" if found.baseline_run_id else ""
    console.success(f"Evaluation {found.id}: run {found.run_id}{against}")
    for task_result in found.result.tasks:
        console.info(
            f"Task {task_result.task} ({task_result.type}): P {_fmt_metric(task_result.precision)} "
            f"R {_fmt_metric(task_result.recall)} F1 {_fmt_metric(task_result.f1)} "
            f"mAP@.5 {_fmt_metric(task_result.map50)} mAP@.5:.95 {_fmt_metric(task_result.map50_95)}"
        )
        if task_result.ocr is not None:
            console.info(
                f"OCR detection F1 {_fmt_metric(task_result.ocr.detection_f1)} "
                f"CER {_fmt_metric(task_result.ocr.cer)} WER {_fmt_metric(task_result.ocr.wer)}"
            )
        console.table(
            ["Class", "GT", "Pred", "TP", "FP", "FN", "P", "R", "F1", "AP"],
            [
                [
                    item.label,
                    item.ground_truth,
                    item.predictions,
                    item.tp,
                    item.fp,
                    item.fn,
                    _fmt_metric(item.precision),
                    _fmt_metric(item.recall),
                    _fmt_metric(item.f1),
                    _fmt_metric(item.ap),
                ]
                for item in task_result.classes
            ],
        )
    return 0


def webhooks(args: argparse.Namespace) -> int:
    """A project's or organisation's webhook subscriptions, and their delivery log."""
    if args.org:
        if args.project:
            raise ValidationFailed("Name a --project or an --org, not both")
        hooks = remote_of(args).org_webhooks(args.org)
    else:
        hooks = handle(args).webhooks
    action = args.action
    if action == "create":
        if not args.url:
            raise ValidationFailed("webhooks create needs --url")
        events = words(args.events) or ["*"]
        created = hooks.create(
            args.url, events=events, name=args.name or "", enabled=args.enabled is not False
        )
        if args.json:
            print_json(created)
            return 0
        console.success(f"Created webhook {created.id} ({created.name or created.url})")
        console.info(f"Signing secret (shown once): {created.secret}")
        return 0
    if action in ("update", "secret", "delete", "test", "redeliver") and args.webhook_id is None:
        raise ValidationFailed(f"webhooks {action} needs a webhook id")
    if action == "update":
        changed = hooks.update(
            args.webhook_id, url=args.url, events=words(args.events), name=args.name, enabled=args.enabled
        )
        if args.json:
            print_json(changed)
            return 0
        console.success(f"Webhook {changed.id}: {', '.join(changed.events)} to {changed.url}")
        console.info("On" if changed.enabled else "Off")
        return 0
    if action == "secret":
        renewed = hooks.rotate_secret(args.webhook_id)
        if args.json:
            print_json(renewed)
            return 0
        console.success(f"Webhook {renewed.id} signs with a new secret; the old one no longer works")
        console.info(f"Signing secret (shown once): {renewed.secret}")
        return 0
    if action == "delete":
        hooks.delete(args.webhook_id or 0)
        return report(args, None, f"Deleted webhook {args.webhook_id}")
    if action == "test":
        delivery = hooks.test(args.webhook_id or 0)
        if args.json:
            print_json(delivery)
            return 0
        console.info(
            f"Test delivery {delivery.id}: {delivery.status} ({delivery.response_status or delivery.error})"
        )
        return 0
    if action == "redeliver":
        if args.delivery_id is None:
            raise ValidationFailed("webhooks redeliver needs a delivery id")
        delivery = hooks.redeliver(args.webhook_id or 0, args.delivery_id)
        if args.json:
            print_json(delivery)
            return 0
        console.info(f"Redelivery {delivery.id}: {delivery.status}")
        return 0
    if action == "deliveries":
        listed_deliveries = hooks.deliveries(args.webhook_id, status=args.status, limit=args.limit)
        if args.json:
            print_json(listed_deliveries)
            return 0
        console.table(
            ["Id", "Webhook", "Event", "Status", "Attempts", "Response", "Ms"],
            [
                [
                    str(item.id),
                    str(item.webhook_id),
                    item.event,
                    item.status,
                    str(item.attempts),
                    str(item.response_status or item.error or ""),
                    str(item.duration_ms if item.duration_ms is not None else ""),
                ]
                for item in listed_deliveries
            ],
        )
        return 0
    listed = hooks.list()
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Id", "Name", "URL", "Events", "Enabled", "Last status"],
        [
            [
                str(item.id),
                item.name,
                item.url,
                ", ".join(item.events),
                "yes" if item.enabled else "no",
                item.last_status or "",
            ]
            for item in listed
        ],
    )
    return 0


def response(args: argparse.Namespace) -> int:
    """One item's answers (fields, events, segments): read, validate or write from a JSON file."""
    project = handle(args)
    if args.write_file:
        data = read_json(args.write_file)
        if args.validate_only:
            found = project.validate_response(
                args.item_id,
                values=data.get("values") or {},
                events=data.get("events") or [],
                segments=data.get("segments") or [],
                set_id=args.set,
            )
        else:
            found = project.respond(
                args.item_id,
                values=data.get("values") or {},
                events=data.get("events") or [],
                segments=data.get("segments") or [],
                set_id=args.set,
                draft=args.draft,
            )
        print(found.model_dump_json(indent=2, exclude_none=True))
        return 0
    found = project.response(args.item_id, set_id=args.set)
    if args.json:
        print(found.model_dump_json(indent=2, exclude_none=True))
        return 0
    console.heading(f"Item {found.item_id} ({found.kind}, set {found.set_id})")
    if found.values:
        console.table(["Field", "Value"], [[k, json.dumps(v)] for k, v in sorted(found.values.items())])
    if found.events:
        console.table(["Event", "Frame", "Seconds"], [[e.label, e.frame, e.seconds] for e in found.events])
    if found.segments:
        console.table(
            ["Segment", "From", "To", "Seconds"],
            [[s.label, s.frame, s.end_frame, s.seconds] for s in found.segments],
        )
    if found.meta:
        console.info("Metadata: " + ", ".join(f"{k}={v}" for k, v in sorted(found.meta.items())))
    if found.validation:
        console.warn(f"{len(found.validation)} validation issue(s)")
    return 0


# ------------------------------------------------------------------ incidents
def incidents(args: argparse.Namespace) -> int:
    """List, show, resolve, ignore or reopen incidents; install administrators only."""
    console_admin = _remote(args).admin
    if args.action == "list":
        found = console_admin.incidents(
            status=args.status, source=args.source, search=args.search, limit=args.limit
        )
        if args.json:
            print_json(found)
            return 0
        columns = ["id", "status", "source", "count", "people", "last_seen", "title", "culprit"]
        console.table(columns, [[getattr(row, c) for c in columns] for row in found])
        return 0
    if not args.incident:
        raise ValidationFailed("Say which incident, by the id `visiofirm incidents list` shows")
    if args.action == "show":
        shown = console_admin.incident(args.incident)
    else:
        status = {"resolve": "resolved", "ignore": "ignored", "reopen": "open"}[args.action]
        shown = console_admin.set_incident_status(args.incident, status)
    if args.json or args.action != "show":
        print_json(shown)
        return 0
    console.heading(f"{shown.title} · {shown.status} · {shown.source}")
    print(f"{shown.message}\n{shown.culprit} · {shown.count} events · last {shown.last_seen}")
    if shown.latest:
        print(f"\nLatest: request {shown.latest.request_id} at {shown.latest.ts}\n")
        print(shown.latest.traceback)
    return 0


def support_bundle(args: argparse.Namespace) -> int:
    """Write the redacted support zip: from this machine's install, or from --server's."""
    from visiofirm.observability import bundle

    target = Path(args.output or bundle.default_name())
    if args.server:
        _remote(args).admin.support_bundle(target)
    else:
        from visiofirm.config import get_settings
        from visiofirm.db.schema import migrate

        migrate()
        bundle.write(target, get_settings())
    console.success(f"Wrote {target}")
    console.hint(
        "Tokens, passwords, e-mails, folders and file names are removed; read it before you share it."
    )
    return 0


def common(parser: argparse.ArgumentParser, project: bool = True) -> None:
    """--server and --project, as every command here takes them."""
    parser.add_argument("--server", help="Server URL (default: the one you last signed in to).")
    if project:
        parser.add_argument("--project", help="Project (default: the clone you are in).")


def add_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("login", help="Sign in to a VisioFirm server.")
    p.add_argument("server", help="e.g. http://localhost:8000")
    p.add_argument("--token", help="An access token instead of a password.")
    p.add_argument("--username")
    p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin.")
    p.set_defaults(run=login)

    p = sub.add_parser("logout", help="Forget (and revoke) the stored token.")
    p.add_argument("server", nargs="?")
    p.set_defaults(run=logout)

    p = sub.add_parser("whoami", help="Who you are signed in as.")
    common(p, project=False)
    p.set_defaults(run=whoami)

    p = sub.add_parser("clone", help="Download a project's dataset at a version.")
    common(p, project=False)
    p.add_argument("project")
    p.add_argument("directory", nargs="?")
    p.add_argument("--ref", help="Tag, branch or commit (default: the live annotations).")
    p.add_argument("--format", default="YOLO", help="Export format (YOLO, COCO, PASCAL_VOC, CSV, MASK...).")
    p.set_defaults(run=clone)

    p = sub.add_parser("pull", help="Refresh a clone, or move it to another version with --ref.")
    common(p, project=False)
    p.add_argument("--ref")
    p.add_argument("--format")
    p.set_defaults(run=pull)

    p = sub.add_parser("push", help="Upload images to the project.")
    common(p)
    p.add_argument("paths", nargs="+")
    p.set_defaults(run=push)

    p = sub.add_parser("status", help="Commits and uncommitted changes.")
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

    p = sub.add_parser("prefs", help="Your preferences: show, set KEY=value..., reset, or shortcuts.")
    common(p, project=False)
    p.add_argument("action", nargs="?", choices=["show", "set", "reset", "shortcuts"], default="show")
    p.add_argument(
        "assignments",
        nargs="*",
        metavar="KEY=value",
        help="e.g. prediction_opacity=0.5; with shortcuts, ACTION=keys: tool.rect=x,shift+x (empty: default)",
    )
    p.set_defaults(run=prefs)

    p = sub.add_parser("balance", help="Class balance: per-class counts, sizes, imbalance, suggestions.")
    common(p)
    p.add_argument("--task", help="This task's classes (default: the first task's).")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=balance)

    p = sub.add_parser(
        "assign", help="Give images to people to annotate or review; no --to: back to the pool."
    )
    common(p)
    p.add_argument("images", nargs="+", help="Filenames.")
    p.add_argument("--to", action="append", default=[], metavar="USERNAME", help="Repeat for several people.")
    p.add_argument("--split", action="store_true", help="Share the images out instead of giving each all.")
    p.add_argument("--review", action="store_true", help="To review rather than to annotate.")
    p.set_defaults(run=assign)

    p = sub.add_parser("analytics", help="Per-person and per-day project analytics (or --csv).")
    common(p)
    p.add_argument("--from", dest="from_date", help="First day, YYYY-MM-DD.")
    p.add_argument("--to", dest="to_date", help="Last day, YYYY-MM-DD, inclusive.")
    p.add_argument("--days", type=int, default=30, help="Period ending today, when --from/--to are omitted.")
    p.add_argument("--tz", help=TZ_HELP)
    p.add_argument("--csv", action="store_true", help="Print the CSV tables instead of the summary.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=analytics)

    p = sub.add_parser("queue", help="Your queue in the project; --next claims the image to open next.")
    common(p)
    p.add_argument("--review", action="store_true", help="The review queue.")
    p.add_argument("--next", action="store_true", help="Claim and print your next image.")
    p.add_argument(
        "--order",
        choices=["default", "least_confident", "margin", "no_predictions_above"],
        default="default",
        help="--next: pick the next image by uncertainty.",
    )
    p.add_argument("--threshold", type=float, default=0.5, help="no_predictions_above: confidence floor.")
    p.add_argument("--task", help="--next: rank only this task's predictions.")
    p.add_argument("--run-id", help="--next: rank only this prediction run's predictions.")
    p.set_defaults(run=queue)

    p = sub.add_parser("tasks", help="The project's tasks: list, add, update, remove.")
    common(p)
    p.add_argument("--add", metavar="KEY", help="Add a task with this key, of a --type.")
    p.add_argument("--update", metavar="KEY", help="Change a task.")
    p.add_argument("--remove", metavar="KEY", help="Delete an empty task, or with --archive put it away.")
    p.add_argument("--type", help="--add: its annotation type: box, polygon, choice...")
    p.add_argument("--name", help="--add, --update: the name people see.")
    p.add_argument("--classes", help="--add: comma-separated classes.")
    p.add_argument(
        "--config", action="append", default=[], metavar="KEY=value", help="Its type's options; repeatable."
    )
    p.add_argument("--position", type=int, help="--update: its place among the tasks, from 0.")
    hidden = p.add_mutually_exclusive_group()
    hidden.add_argument(
        "--archive", action="store_true", default=None, help="--update, --remove: hide it and its work."
    )
    hidden.add_argument(
        "--restore", dest="archive", action="store_false", default=None, help="--update: bring it back."
    )
    p.add_argument("--archived", action="store_true", help="Include archived tasks.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=tasks)

    p = sub.add_parser("schema", help="A class's attributes and keypoint skeleton.")
    common(p)
    p.add_argument("class_name", help="The class.")
    p.add_argument("--task", help="Task key holding the class (default: the first task).")
    p.add_argument(
        "--set",
        dest="set_file",
        metavar="FILE",
        help="Replace attributes/skeleton from a JSON file ({attributes, skeleton}).",
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=schema)

    p = sub.add_parser("templates", help="project.json templates: list, show, save, delete.")
    common(p)
    p.add_argument("--show", metavar="KEY", help="Show one template's full project.json.")
    p.add_argument("--save", metavar="NAME", help="Save the project's schema as a template.")
    p.add_argument("--from-file", metavar="FILE", help="--save: take it from this project.json instead.")
    p.add_argument("--description", default="", help="--save: what it is for.")
    p.add_argument("--delete", metavar="KEY", help="Delete a template you saved.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=templates)

    p = sub.add_parser("fields", help="A project's item fields: list, add or replace, remove.")
    common(p)
    p.add_argument("--add", dest="add_file", metavar="FILE", help="Add or replace one field from JSON.")
    p.add_argument("--remove", metavar="KEY", help="Remove an item field.")
    p.add_argument("--position", type=int, help="--add: its place, from 0 (default: last).")
    p.add_argument("--confirm", action="store_true", help="Replace or remove a field that has data.")
    p.add_argument("--strategy", choices=["archive", "map"], default="archive")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=fields)

    p = sub.add_parser("columns", help="A project's custom grid columns: list, add, or remove.")
    common(p)
    p.add_argument("--add", dest="add_file", metavar="FILE", help="Add a custom column from JSON.")
    p.add_argument("--remove", metavar="KEY", help="Remove a custom column.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=columns)

    p = sub.add_parser("runs", help="A project's prediction runs, newest first.")
    common(p)
    p.add_argument("--task", help="Only this task's runs.")
    p.add_argument("--kind", help="Only this kind of run.")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=model_runs)

    p = sub.add_parser("evaluate", help="Evaluate a prediction run against the Final set.")
    common(p)
    p.add_argument("run_id", nargs="?", help="Prediction run id, as `visiofirm runs` lists it.")
    p.add_argument("--baseline", help="A second run to evaluate side by side.")
    p.add_argument("--task", help="Evaluate only this task.")
    p.add_argument("--iou", type=float, default=0.5, help="IoU threshold (default 0.5).")
    p.add_argument("--confidence", type=float, default=0.0, help="Confidence floor (default 0).")
    p.add_argument("--evaluation", type=int, help="Show a stored evaluation by id instead.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=evaluate)

    p = sub.add_parser(
        "webhooks",
        help="A project's or organisation's webhook subscriptions: list, create, update, test...",
    )
    common(p)
    p.add_argument(
        "--org", help="The organisation whose own subscriptions these are, instead of a project's."
    )
    p.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "create", "update", "secret", "delete", "test", "redeliver", "deliveries"],
    )
    p.add_argument("webhook_id", nargs="?", type=int, help="The subscription's id.")
    p.add_argument("--url", help="create, update: the http(s) URL events are POSTed to.")
    p.add_argument("--events", help="create, update: comma-separated event names or globs.")
    p.add_argument("--name", help="create, update: a label for the subscription.")
    state = p.add_mutually_exclusive_group()
    state.add_argument(
        "--enable", dest="enabled", action="store_true", default=None, help="update: turn it on."
    )
    state.add_argument(
        "--disable", dest="enabled", action="store_false", default=None, help="create, update: turn it off."
    )
    p.add_argument("--status", choices=["pending", "success", "failed"], help="deliveries: filter by status.")
    p.add_argument("--delivery-id", dest="delivery_id", type=int, help="redeliver: the delivery to resend.")
    p.add_argument("--limit", type=int, default=50, help="deliveries: at most this many.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=webhooks)

    p = sub.add_parser("response", help="An item's fields and timeline answers: read, validate or write.")
    common(p)
    p.add_argument("item_id", type=int, help="Item id: image id, or video id on a video project.")
    p.add_argument("--set", type=int, default=0, help="0 for the final answer; an annotation set id.")
    p.add_argument(
        "--write", dest="write_file", metavar="FILE", help="Write values/events/segments from JSON."
    )
    p.add_argument("--validate-only", action="store_true", help="With --write: validate without saving.")
    p.add_argument("--draft", action="store_true", help="With --write: allow missing required fields.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=response)

    p = sub.add_parser("ocr", help="Read text on an image, search transcriptions, or OCR pending images.")
    common(p)
    p.add_argument("image", nargs="?", help="Image filename to read; omit with --search or --preannotate.")
    p.add_argument("--search", metavar="TEXT", help="Search the project's transcriptions.")
    p.add_argument("--preannotate", action="store_true", help="Read every pending image, as predictions.")
    p.add_argument("--engine", choices=["auto", "rapidocr", "doctr", "tesseract"], default="auto")
    p.add_argument("--language", action="append", metavar="CODE", help="BCP-47 code, e.g. en; repeatable.")
    p.add_argument("--granularity", choices=["word", "line", "block"], default="line")
    p.add_argument("--region", metavar="x,y,w,h", help="Read only this box, in pixels.")
    p.add_argument("--task", help="Only this OCR task.")
    p.add_argument("--limit", type=int, default=200, help="--search: at most this many matches.")
    p.add_argument("--no-wait", action="store_true", help="--preannotate: return at once.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=ocr)

    p = sub.add_parser("videos", help="A video project's videos, with keyframe and tracked frame counts.")
    common(p)
    p.set_defaults(run=videos)

    p = sub.add_parser("track", help="Track objects or keypoints through a video from its saved keyframes.")
    common(p)
    p.add_argument("video", type=int, help="Video id, as `visiofirm videos` lists it.")
    p.add_argument("--from", dest="start", type=int, default=0, help="First frame (default 0).")
    p.add_argument("--to", dest="end", type=int, help="Last frame (default: the video's last).")
    p.add_argument("--kind", choices=["shape", "keypoints"], default="shape")
    p.add_argument("--method", choices=["cv2", "interpolate", "sam2", "flow", "pose"])
    p.add_argument("--tracker", default="csrt", help="OpenCV tracker for --method cv2 (csrt, kcf, mil...).")
    p.add_argument("--keyframes", action="store_true", help="cv2: restart on every keyframe in the range.")
    p.add_argument("--sam-model", default="facebook/sam2.1-hiera-tiny")
    p.add_argument("--pose-model", default="yolo26n-pose.pt")
    p.add_argument("--output", choices=["bbox", "mask"], default="bbox", help="mask: outlines, with sam2.")
    p.add_argument("--padding", type=int, default=0, metavar="PX", help="Grow each keyframe's box by this.")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    p.add_argument("--no-wait", action="store_true", help="Print the job's id and return at once.")
    p.add_argument("--json", action="store_true", help="Print the job as the API returns it.")
    p.set_defaults(run=track)

    p = sub.add_parser("tracks", help="A video's persistent tracks and their per-track attributes.")
    common(p)
    p.add_argument("video", type=int, help="Video id, as `visiofirm videos` lists it.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=tracks)

    p = sub.add_parser("track-attr", help="Set an attribute on a persistent video track.")
    common(p)
    p.add_argument("track", type=int, help="Track id, as `visiofirm tracks` lists it.")
    p.add_argument("key", help="Attribute key.")
    p.add_argument("value", help="Value as JSON, or a string.")
    p.add_argument("--from", dest="from_frame", type=int, help="First frame of a per-frame change.")
    p.add_argument("--until", choices=["next", "end", "frame"], default="next")
    p.add_argument("--task", help="The task holding the track's class (default: the first).")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=track_attr)

    p = sub.add_parser("admin", help="The admin console (install administrators): overview, users, audit...")
    common(p, project=False)
    p.add_argument("what", choices=["overview", "users", "orgs", "projects", "storage", "audit", "signup"])
    p.add_argument("mode", nargs="?", choices=get_args(SignupMode), help="signup: the new policy.")
    p.add_argument(
        "--require-two-factor",
        action=argparse.BooleanOptionalAction,
        help="signup: require two-step sign-in, or stop; left out, that stays as it is.",
    )
    p.add_argument("--days", type=int, default=30, help="overview, audit: how many days back.")
    p.add_argument("--tz", help="overview: " + TZ_HELP)
    p.add_argument("--channel", choices=get_args(Via), help="audit only.")
    p.add_argument("--search", metavar="TEXT", help="users, audit: only what matches.")
    p.add_argument("--limit", type=int, default=50, help="audit: at most this many entries.")
    p.add_argument("--json", action="store_true", help="Print the JSON the API returned.")
    p.set_defaults(run=admin)

    p = sub.add_parser(
        "incidents", help="Unexpected errors, grouped (install administrators): list, show, resolve..."
    )
    common(p, project=False)
    p.add_argument("action", choices=["list", "show", "resolve", "ignore", "reopen"])
    p.add_argument("incident", nargs="?", help="The incident's id, for show, resolve, ignore and reopen.")
    p.add_argument("--status", choices=get_args(IncidentStatus), help="list: only these.")
    p.add_argument("--source", choices=get_args(IncidentSource), help="list: only from here.")
    p.add_argument("--search", help="list: match the type, message, place or a request id.")
    p.add_argument("--limit", type=int, default=50, help="list: at most this many.")
    p.add_argument("--json", action="store_true", help="Print the JSON the API returned.")
    p.set_defaults(run=incidents)

    p = sub.add_parser(
        "support-bundle",
        help="Write a redacted zip of versions, settings, incidents and logs for a bug report.",
    )
    p.add_argument("-o", "--output", help="The zip to write (default: visiofirm-support-<time>.zip here).")
    p.add_argument(
        "--server", help="Fetch it from this server (an administrator's sign-in) instead of this install."
    )
    p.set_defaults(run=support_bundle)
