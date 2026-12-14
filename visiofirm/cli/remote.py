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

A clone is a folder holding the exported dataset plus ``.visiofirm/config.json``
(server, project, ref, format), so the commands inside it need no arguments.
Credentials live in ``~/.config/visiofirm/credentials.json`` (mode 600), one
access token per server; ``visiofirm logout`` revokes it on the server too.
"""

from __future__ import annotations

import argparse
import getpass
import io
import json
import os
import platform
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, get_args

import requests
from pydantic import BaseModel, Field, JsonValue

from visiofirm.actor import Via
from visiofirm.cli import console
from visiofirm.client import Client, Project
from visiofirm.domain import SignupMode
from visiofirm.errors import AuthenticationFailed, ValidationFailed, VisioFirmError

CLONE_DIR = ".visiofirm"


# ------------------------------------------------------------------ credentials
class ServerLogin(BaseModel):
    token: str
    # Set when `login` made the token, so `logout` revokes it; a token passed
    # with --token is the user's to keep.
    token_id: int | None = None
    username: str | None = None


class Credentials(BaseModel):
    default: str | None = None
    servers: dict[str, ServerLogin] = Field(default_factory=dict)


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


def credentials_path() -> Path:
    override = os.environ.get("VISIOFIRM_CREDENTIALS")
    if override:
        return Path(override)
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "visiofirm" / "credentials.json"


def _load_credentials() -> Credentials:
    path = credentials_path()
    return Credentials.model_validate_json(path.read_text()) if path.exists() else Credentials()


def _save_credentials(creds: Credentials) -> None:
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(creds.model_dump_json(indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _normalise(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


# ----------------------------------------------------------------------- client
class Remote(Client):
    """A signed-in server, as the CLI and its plugins talk to it."""

    def __init__(self, url: str, token: str) -> None:
        # Exports of a large dataset take minutes to build.
        super().__init__(_normalise(url), api_key=token, timeout=600)
        self._session.headers["User-Agent"] = "visiofirm-cli"

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """:meth:`Client.request`, with an unreachable server reported like any other error."""
        try:
            return super().request(method, path, **kwargs)
        except requests.RequestException as exc:
            raise VisioFirmError(f"Cannot reach {self.base_url}", cause=str(exc)[:200]) from exc

    call = request  # the name CLI plugins use


def _remote(args: argparse.Namespace, clone: CloneConfig | None = None) -> Remote:
    creds = _load_credentials()
    url = args.server or (clone.server if clone else None) or creds.default
    if not url:
        raise AuthenticationFailed("Not signed in: run `visiofirm login <server-url>` first")
    url = _normalise(url)
    entry = creds.servers.get(url)
    token = os.environ.get("VISIOFIRM_TOKEN") or (entry.token if entry else None)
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


# ---------------------------------------------------------------------- login
def login(args: argparse.Namespace) -> int:
    url = _normalise(args.server)
    token = args.token or os.environ.get("VISIOFIRM_TOKEN")
    if not token:
        if not console.interactive() and not (args.username and args.password_stdin):
            console.error("Pass --token, or run interactively to sign in with your password.")
            return 2
        username = args.username or input("Username or email: ")
        password = sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Password: ")
        browser = requests.Session()
        signed = browser.post(
            f"{url}/auth/login",
            data={"identifier": username, "password": password},
            allow_redirects=False,
            timeout=60,
        )
        if "vf_2fa" in browser.cookies:  # two-step sign-in is on: ask for the second step
            if not console.interactive():
                console.error("This account uses two-step sign-in: pass --token instead.")
                return 2
            browser.post(
                f"{url}/auth/2fa",
                data={"code": input("Authentication code (or a recovery code): ").strip()},
                allow_redirects=False,
                timeout=60,
            )
        if "access_token" not in browser.cookies:
            console.error(
                "Sign-in failed: wrong username/email or password."
                if signed.status_code < 500
                else f"Sign-in failed ({signed.status_code})."
            )
            return 1
        name = f"CLI on {platform.node() or 'this machine'}"
        made = browser.post(f"{url}/api/v1/me/tokens", json={"name": name}, timeout=60)
        if not made.ok:
            console.error(f"Could not create an access token: {made.text[:200]}")
            return 1
        token, token_id = made.json()["token"], made.json()["id"]
    else:
        token_id = None
    username = Remote(url, token).me()["username"]
    creds = _load_credentials()
    creds.servers[url] = ServerLogin(token=token, token_id=token_id, username=username)
    creds.default = url
    _save_credentials(creds)
    console.success(f"Signed in to {url} as {username}")
    console.hint(f"Token stored in {credentials_path()}")
    return 0


def logout(args: argparse.Namespace) -> int:
    creds = _load_credentials()
    url = _normalise(args.server) if args.server else creds.default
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
    _save_credentials(creds)
    console.success(f"Signed out of {url}")
    return 0


def whoami(args: argparse.Namespace) -> int:
    remote = _remote(args)
    console.info(f"{remote.me()['username']} on {remote.base_url}")
    return 0


# ---------------------------------------------------------------- clone / pull
def _download(remote: Remote, clone: CloneConfig, root: Path) -> int:
    """Replace the clone's dataset with the export of ``clone.ref``; returns the file count."""
    archive = Project(remote, clone.project).export(format=clone.format, ref=clone.ref)
    for child in root.iterdir() if root.exists() else []:
        if child.name != CLONE_DIR:
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        # extractall drops absolute paths and "..", so nothing lands outside the clone.
        zipped.extractall(root)
        files = sum(not member.is_dir() for member in zipped.infolist())
    clone.pulled_head = remote.call("GET", f"/projects/{clone.project}/versions").get("head")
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
    remote, project, _, _ = _project_and_remote(args)
    added = total = 0
    for path in args.paths:
        result = Project(remote, project).upload(path)
        added += result["added"]
        total += result["total"]
    console.success(f"Pushed {added} of {total} image(s) to {project}")
    return 0


# ------------------------------------------------------------------- versions
def status(args: argparse.Namespace) -> int:
    remote, project, root, clone = _project_and_remote(args)
    found = remote.call("GET", f"/projects/{project}/versions")
    console.heading(f"{project} on {remote.base_url}")
    if root and clone:
        behind = clone.pulled_head != found.get("head") and clone.ref == "main"
        console.info(
            f"clone: {root} at {clone.ref} ({clone.format})"
            + (" - new commits on the server, run `visiofirm pull`" if behind else "")
        )
    head = found.get("head")
    if head:
        message = remote.call("GET", f"/projects/{project}/versions/commits/{head}").get("message", "")
        console.info(f"{found['branch']}: {head[:10]} {message}")
    else:
        console.info(f"{found['branch']}: no commits yet")
    console.info(f"{found['commits']} commit(s), {found['tags']} tag(s), {found['branches']} branch(es)")
    if found.get("uncommitted_images"):
        console.warn(f"{found['uncommitted_images']} image(s) changed since the last commit")
    else:
        console.info("nothing to commit")
    return 0


def log(args: argparse.Namespace) -> int:
    remote, project, _, _ = _project_and_remote(args)
    commits = remote.call(
        "GET",
        f"/projects/{project}/versions/commits",
        params={"ref": args.ref or "main", "limit": args.limit},
    )
    refs = remote.call("GET", f"/projects/{project}/versions/refs")
    labels: dict[str, list[str]] = {}
    for ref in refs:
        if ref.get("commit"):
            labels.setdefault(ref["commit"], []).append(ref["name"])
    for commit in commits:
        names = labels.get(commit["sha"], [])
        decoration = f" ({', '.join(names)})" if names else ""
        console.info(f"{console.paint(commit['sha'][:10], 'yellow')}{decoration} {commit['message']}")
        stats = commit.get("stats") or {}
        console.hint(
            f"    {commit.get('origin') or ''}  {commit.get('created_at', '')[:19]}  "
            f"{stats.get('images', '?')} images, {stats.get('annotations', '?')} annotations"
        )
    if not commits:
        console.info('No commits yet: `visiofirm commit -m "first version"`')
    return 0


def diff(args: argparse.Namespace) -> int:
    remote, project, _, _ = _project_and_remote(args)
    found = remote.call(
        "GET",
        f"/projects/{project}/versions/diff",
        params={"from": args.base, "to": args.target or "main", "limit": args.limit},
    )
    if args.json:
        console.info(json.dumps(found, indent=2))
        return 0
    summary = found.get("summary") or {}
    console.heading(f"{args.base} → {args.target or 'main'}")
    console.info("  ".join(f"{k}: {v}" for k, v in summary.items()) or "no changes")
    colours = {"added": "green", "removed": "red", "relabeled": "yellow", "moved": "cyan"}
    for image in found.get("images", [])[: args.limit]:
        console.info(console.paint(image["image"], "bold"))
        for kind in ("added", "removed", "relabeled", "moved"):
            for change in image.get(kind, []):
                if kind == "relabeled":
                    text = f"{change['from']} → {change['to']}"
                elif kind == "moved":
                    text = change["after"].get("label", "")
                else:
                    text = change.get("label", "")
                console.info(f"  {console.paint(kind.ljust(9), colours[kind])} {text}")
    return 0


def commit(args: argparse.Namespace) -> int:
    remote, project, _, _ = _project_and_remote(args)
    body: dict[str, Any] = {
        "message": args.message,
        "allow_empty": args.allow_empty,
        "branch": args.branch,
    }
    made = remote.call("POST", f"/projects/{project}/versions/commits", json=body)
    console.success(f"[{made.get('branch', 'main')} {made['sha'][:10]}] {made['message']}")
    return 0


def tag(args: argparse.Namespace) -> int:
    remote, project, _, _ = _project_and_remote(args)
    if args.delete:
        remote.call("DELETE", f"/projects/{project}/versions/tags/{args.name}")
        console.success(f"Deleted tag {args.name}")
        return 0
    if not args.name:
        for ref in remote.call("GET", f"/projects/{project}/versions/refs"):
            if ref["kind"] == "tag":
                lock = " (protected)" if ref.get("protected") else ""
                console.info(f"{ref['name']}{lock}  {(ref.get('commit') or '')[:10]}")
        return 0
    made = remote.call(
        "POST",
        f"/projects/{project}/versions/tags",
        json={"name": args.name, "ref": args.ref, "protected": args.protected},
    )
    console.success(f"Tagged {(made.get('commit') or '')[:10]} as {made['name']}")
    return 0


# ----------------------------------------------------------------- preferences
def _assignment(text: str) -> tuple[str, JsonValue]:
    """``key=value``, the value read as JSON when it is JSON (0.5, true) and as text otherwise."""
    key, sep, raw = text.partition("=")
    if not sep or not key.strip():
        raise ValidationFailed("Write each preference as KEY=value", got=text)
    try:
        value: JsonValue = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    return key.strip(), value


def prefs(args: argparse.Namespace) -> int:
    remote = _remote(args)
    if args.action == "set":
        found = remote.set_preferences(**dict(map(_assignment, args.assignments)))
    elif args.action == "reset":
        found = remote.reset_preferences()
    else:
        found = remote.preferences()
    console.table(["Preference", "Value"], [[key, json.dumps(value)] for key, value in found.items()])
    return 0


def balance(args: argparse.Namespace) -> int:
    """The class balance table and what to do about it."""
    remote, project, _, _ = _project_and_remote(args)
    found = Project(remote, project).class_balance()
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    video = found["unit"] == "frame"
    rows = [
        [
            row["label"],
            row["instances"],
            row["images"],
            f"{row['share']:.0%}",
            "/".join(str((row["sizes"] or {}).get(k, "-")) for k in ("small", "medium", "large")),
            *([row["tracks"]] if video else []),
            "short" if row["under_represented"] else "",
        ]
        for row in found["classes"]
    ]
    unit = "Frames" if video else "Images"
    console.table(["Class", "Annotations", unit, "Share", "S/M/L", *(["Tracks"] if video else []), ""], rows)
    ratio = found["imbalance_ratio"]
    console.info(
        f"\n{found['labelled_images']}/{found['total_images']} {unit.lower()} labelled, "
        f"{found['objects_per_image']} per labelled {found['unit']}"
        + (f", imbalance {ratio}:1" if ratio else "")
    )
    for line in found["suggestions"]:
        console.info(f"- {line}")
    return 0


# ---------------------------------------------------------------------- video
def videos(args: argparse.Namespace) -> int:
    remote, project, _, _ = _project_and_remote(args)
    handle = Project(remote, project)
    rows = []
    for video in handle.videos():
        frames = handle.video_annotations(video["id"])
        keyframes = [n for n, group in frames.items() if group["annotations"]]
        tracked = [n for n, group in frames.items() if group["predictions"]]
        rows.append(
            [
                video["id"],
                video["name"],
                video["frame_count"],
                f"{video['fps']:g}",
                len(keyframes),
                len(tracked),
            ]
        )
    console.table(["Id", "Video", "Frames", "fps", "Keyframes", "Tracked"], rows)
    return 0


def track(args: argparse.Namespace) -> int:
    """Track from the boxes saved on frames in the range: they are the keyframes."""
    remote, project, _, _ = _project_and_remote(args)
    handle = Project(remote, project)
    end = (
        args.end
        if args.end is not None
        else next(v["frame_count"] - 1 for v in handle.videos() if v["id"] == args.video)
    )
    seeds: list[dict[str, JsonValue]] = [
        {**annotation, "keyframe_frame": int(n)}
        for n, group in handle.video_annotations(args.video).items()
        if args.start <= int(n) <= end
        for annotation in group["annotations"]
    ]
    if not seeds:
        raise ValidationFailed("No saved annotation in the range to track from", start=args.start, end=end)
    job = handle.track(
        args.video,
        start_frame=args.start,
        end_frame=end,
        annotations=seeds,
        method=args.method,
        tracker_type=args.tracker,
        use_keyframes=args.keyframes,
        sam_model=args.sam_model,
        device=args.device,
    )
    if args.no_wait:
        console.info(f"Started tracking job {job.id}")
        return 0
    result = job.wait()
    if result["state"] == "cancelled":
        console.warn("Tracking was cancelled")
        return 1
    counts = result.get("result") or {}
    console.success(
        f"Tracked {counts.get('frames', 0)} frame(s); {counts.get('stored', 0)} box(es) stored as predictions"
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
    if args.what == "signup":
        if args.mode is None:
            raise ValidationFailed("Say the sign-up mode: open, invite or closed")
        found: JsonValue = console_admin.set_signup(args.mode, require_two_factor=args.require_two_factor)
    elif args.what == "overview":
        found = console_admin.overview(days=args.days)
    elif args.what == "users":
        found = console_admin.users()
    elif args.what == "orgs":
        found = console_admin.orgs()
    elif args.what == "projects":
        found = console_admin.projects()
    elif args.what == "storage":
        found = console_admin.storage()
    else:
        found = console_admin.audit(days=args.days, channel=args.channel, limit=args.limit)
    if args.json or not isinstance(found, list):
        print(json.dumps(found, indent=2))
        return 0
    columns = {
        "users": ["username", "email", "admin", "disabled", "two_factor", "organisations", "last_seen_at"],
        "orgs": ["slug", "name", "members", "projects", "bytes"],
        "projects": ["name", "org", "setup_type", "images", "bytes", "archived"],
        "audit": ["ts", "username", "channel", "action", "target"],
    }[args.what]
    console.table(
        columns,
        [
            [_size(row.get(c)) if c == "bytes" else row.get(c) for c in columns]
            for row in found
            if isinstance(row, dict)
        ],
    )
    return 0


def add_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    def common(parser: argparse.ArgumentParser, project: bool = True) -> None:
        parser.add_argument("--server", help="Server URL (default: the one you last signed in to).")
        if project:
            parser.add_argument("--project", help="Project (default: the clone you are in).")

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

    p = sub.add_parser("prefs", help="Your display preferences: show, set KEY=value..., or reset.")
    common(p, project=False)
    p.add_argument("action", nargs="?", choices=["show", "set", "reset"], default="show")
    p.add_argument("assignments", nargs="*", metavar="KEY=value", help="e.g. prediction_opacity=0.5")
    p.set_defaults(run=prefs)

    p = sub.add_parser("balance", help="Class balance: per-class counts, sizes, imbalance, suggestions.")
    common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=balance)

    p = sub.add_parser("videos", help="A video project's videos, with keyframe and tracked frame counts.")
    common(p)
    p.set_defaults(run=videos)

    p = sub.add_parser("track", help="Track objects through a video from its saved boxes (keyframes).")
    common(p)
    p.add_argument("video", type=int, help="Video id, as `visiofirm videos` lists it.")
    p.add_argument("--from", dest="start", type=int, default=0, help="First frame (default 0).")
    p.add_argument("--to", dest="end", type=int, help="Last frame (default: the video's last).")
    p.add_argument("--method", choices=["cv2", "interpolate", "sam2"], default="cv2")
    p.add_argument("--tracker", default="csrt", help="OpenCV tracker for --method cv2 (csrt, kcf, mil...).")
    p.add_argument("--keyframes", action="store_true", help="cv2: restart on every keyframe in the range.")
    p.add_argument("--sam-model", default="facebook/sam2.1-hiera-tiny")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    p.add_argument("--no-wait", action="store_true", help="Print the job id and return at once.")
    p.set_defaults(run=track)

    p = sub.add_parser("admin", help="The admin console (install administrators): overview, users, audit...")
    common(p, project=False)
    p.add_argument("what", choices=["overview", "users", "orgs", "projects", "storage", "audit", "signup"])
    p.add_argument("mode", nargs="?", choices=get_args(SignupMode), help="signup: the new policy.")
    p.add_argument("--require-two-factor", action="store_true", help="signup: require two-step sign-in.")
    p.add_argument("--days", type=int, default=30, help="overview, audit: how many days back.")
    p.add_argument("--channel", choices=get_args(Via), help="audit only.")
    p.add_argument("--limit", type=int, default=50, help="audit: at most this many entries.")
    p.add_argument("--json", action="store_true", help="Print the JSON the API returned.")
    p.set_defaults(run=admin)
