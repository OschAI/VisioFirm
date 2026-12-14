"""Python client for a VisioFirm server.

Talks to the same ``/api/v1`` surface as the browser, so anything the UI can do
a script can do::

    from visiofirm import Client

    vf = Client("http://localhost:8000", api_key="...")
    project = vf.create_project("Cars", setup_type="Bounding Box", classes=["car", "truck"])
    project.upload("./dataset")
    project.preannotate(mode="zero-shot", model="tiny").wait()

    for image in project.images(annotated=False):
        print(image["filename"], project.annotations(image["filename"])["predictions"])

Server-side failures arrive as the same :mod:`visiofirm.errors` types the
server raised, so callers catch ``NotFound`` rather than inspecting status
codes.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Literal, TypeVar

import requests
from pydantic import JsonValue

from visiofirm.actor import Via
from visiofirm.domain import SceneUp, SignupMode, UserActionName
from visiofirm.errors import (
    AdminRequired,
    AuthenticationFailed,
    AuthorizationFailed,
    Conflict,
    NotFound,
    PayloadTooLarge,
    PreconditionFailed,
    QuotaExceeded,
    StorageFull,
    TwoFactorRequired,
    ValidationFailed,
    VisioFirmError,
)

_ERROR_BY_STATUS: dict[int, type[VisioFirmError]] = {
    400: ValidationFailed,
    401: AuthenticationFailed,
    403: AuthorizationFailed,
    404: NotFound,
    409: Conflict,
    412: PreconditionFailed,
    429: QuotaExceeded,
    413: PayloadTooLarge,
    422: ValidationFailed,
    507: StorageFull,
}

# A refusal precise enough to have its own type, by the envelope's ``error`` code.
_ERROR_BY_CODE: dict[str, type[VisioFirmError]] = {
    AdminRequired.code: AdminRequired,
    TwoFactorRequired.code: TwoFactorRequired,
}

T = TypeVar("T")

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".avif"}
# The browser's sizes: files up to this travel whole in batches, bigger ones in chunks of it.
UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024
UPLOAD_BATCH_FILES = 50


class Client:
    """Connection to a VisioFirm server."""

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()
        if api_key:
            self._session.headers["Authorization"] = f"Bearer {api_key}"
        self.admin = Admin(self)

    # ------------------------------------------------------------- transport
    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Issue a request, translating error responses into typed exceptions.

        Returns the decoded JSON, the raw bytes of a file (an export archive),
        or None for an empty reply.
        """
        kwargs.setdefault("timeout", self.timeout)
        response = self._session.request(method, f"{self.base_url}/api/v1{path}", **kwargs)
        if response.ok:
            if not response.content:
                return None
            if response.headers.get("content-type", "").startswith("application/json"):
                return response.json()
            return response.content

        try:
            payload = response.json()
        except ValueError:
            payload = {}
        error = _ERROR_BY_CODE.get(payload.get("error", "")) or _ERROR_BY_STATUS.get(
            response.status_code, VisioFirmError
        )
        detail = payload.get("detail") or response.text[:200] or response.reason
        context = payload.get("context") or {}
        if payload.get("incident"):
            context["incident"] = payload["incident"]
        raise error(detail, **context)

    # ----------------------------------------------------------------- server
    def health(self) -> dict[str, str]:
        return self.request("GET", "/health")

    def models(self) -> dict[str, Any]:
        """Inference backends this server can run, and its resolved device."""
        return self.request("GET", "/models")

    def tracking_options(self) -> dict[str, JsonValue]:
        """Video tracking this server can run: methods, OpenCV trackers in its cv2 build, SAM 2.1 models."""
        return self.request("GET", "/tracking")

    # ---------------------------------------------------------------- account
    def me(self) -> dict[str, Any]:
        """The account this client is signed in as."""
        return self.request("GET", "/me")

    def tokens(self) -> list[dict[str, Any]]:
        """Your access tokens: scopes, projects, expiry and last use (never the secret).

        New tokens are made from a signed-in browser (Settings > Security), so
        that a leaked token can never mint a broader one.
        """
        return self.request("GET", "/me/tokens")

    def revoke_token(self, token_id: int) -> dict[str, Any]:
        return self.request("DELETE", f"/me/tokens/{token_id}")

    def sessions(self) -> list[dict[str, Any]]:
        """Browsers signed in to your account."""
        return self.request("GET", "/me/sessions")

    def sign_out(self, session_id: int) -> None:
        """End one browser session."""
        self.request("DELETE", f"/me/sessions/{session_id}")

    # ------------------------------------------------------------ preferences
    def preferences(self) -> dict[str, JsonValue]:
        """Your display preferences: opacity, line thickness, labels, handles, zoom, autosave..."""
        return self.request("GET", "/me/preferences")

    def set_preferences(self, **changes: JsonValue) -> dict[str, JsonValue]:
        """Change some preferences and keep the rest, e.g. ``set_preferences(prediction_opacity=0.5)``.

        They scale each project's annotation layout rather than replace it:
        ``annotation_thickness=2`` doubles the line width the project sets.
        """
        return self.request("PATCH", "/me/preferences", json=changes)

    def reset_preferences(self) -> dict[str, JsonValue]:
        return self.request("DELETE", "/me/preferences")

    # --------------------------------------------------------------- projects
    def projects(self) -> list[Project]:
        return [Project(self, item["name"]) for item in self.request("GET", "/projects")]

    def project(self, name: str) -> Project:
        project = Project(self, name)
        project.detail()  # 404s now rather than on first use
        return project

    def create_project(
        self,
        name: str | None = None,
        *,
        setup_type: str,
        classes: Iterable[str],
        description: str = "",
        files: Iterable[str | Path] | None = None,
        target_fps: float = 5.0,
        org: str | None = None,
    ) -> Project:
        """Create a project; with ``files`` (images, videos, zips, folders, COCO/YOLO files) import them too."""
        body: dict[str, JsonValue] = {
            "name": name,
            "setup_type": setup_type,
            "classes": list(classes),
            "description": description,
            "target_fps": target_fps,
            "org": org,
        }
        if files is not None:
            body["upload_id"] = self.upload(files)["upload_id"]
        created = self.request("POST", "/projects", json=body)
        return Project(self, created["name"])

    def upload(self, sources: Iterable[str | Path]) -> dict[str, JsonValue]:
        """Stage files (folders are walked) for a project to import, as the browser does.

        Small files travel in batches, large ones in chunks the server reassembles.
        Returns ``upload_id`` (for :meth:`create_project` or :meth:`Project.import_upload`),
        how many files were ``stored`` and which were ``rejected``.
        """
        files = [f for source in sources for f in _walk(Path(source))]
        upload_id = self.request("POST", "/uploads")["upload_id"]
        small = [f for f in files if f.stat().st_size <= UPLOAD_CHUNK_BYTES]
        stored, rejected = 0, []
        for batch in _chunked(small, UPLOAD_BATCH_FILES):
            handles = [("files", (p.name, p.open("rb"))) for p in batch]
            try:
                result = self.request("POST", f"/uploads/{upload_id}/batch", files=handles)
            finally:
                for _, (_, handle) in handles:
                    handle.close()
            stored += len(result["stored"])
            rejected += result["rejected"]
        for path in (f for f in files if f.stat().st_size > UPLOAD_CHUNK_BYTES):
            file_id = uuid.uuid4().hex
            with path.open("rb") as handle:
                index = 0
                while chunk := handle.read(UPLOAD_CHUNK_BYTES):
                    self.request(
                        "PUT",
                        f"/uploads/{upload_id}/chunks",
                        data={"file_id": file_id, "chunk_index": index},
                        files={"chunk": (path.name, chunk)},
                    )
                    index += 1
            self.request(
                "POST",
                f"/uploads/{upload_id}/files",
                data={"file_id": file_id, "filename": path.name, "total_chunks": index},
            )
            stored += 1
        return {"upload_id": upload_id, "stored": stored, "rejected": rejected}

    # ------------------------------------------------------------------- jobs
    def job(self, job_id: str) -> Job:
        return Job(self, job_id)

    def jobs(self) -> list[Job]:
        return [Job(self, item["id"]) for item in self.request("GET", "/jobs")]

    # ------------------------------------------------------------- workspaces
    def orgs(self) -> list[dict[str, JsonValue]]:
        """The workspaces you belong to: your personal one and each organisation, with your role."""
        return self.request("GET", "/orgs")

    def invite(
        self,
        org: str,
        *,
        email: str | None = None,
        role: Literal["owner", "editor", "viewer"] = "editor",
        expires_in_days: int = 7,
    ) -> dict[str, JsonValue]:
        """Invite someone into ``org`` (its slug); without ``email``, make a link anyone holding it may use.

        An address that already has an account joins at once (``member``);
        otherwise the answer carries the ``link`` to pass on, shown once.
        """
        body = {"email": email, "role": role, "expires_in_days": expires_in_days}
        return self.request("POST", f"/orgs/{org}/invitations", json=body)

    def invitations(self, org: str) -> list[dict[str, JsonValue]]:
        return self.request("GET", f"/orgs/{org}/invitations")

    def cancel_invitation(self, org: str, invitation_id: int) -> None:
        self.request("DELETE", f"/orgs/{org}/invitations/{invitation_id}")

    # ------------------------------------------------------------------ agents
    def tools(self) -> list[dict[str, JsonValue]]:
        """The assistant's tool catalogue, as MCP clients see it."""
        return self.request("GET", "/agent/tools")

    def call_tool(self, tool: str, /, **arguments: JsonValue) -> dict[str, JsonValue]:
        """Run one assistant tool, e.g. ``call_tool("class_balance", project="Cars")``.

        Destructive tools answer with a dry run unless ``confirm=True``.
        """
        return self.request("POST", f"/agent/tools/{tool}", json={"arguments": arguments})


class Admin:
    """The admin console, for install administrators: ``client.admin.overview()``.

    Anyone else gets :class:`~visiofirm.errors.AdminRequired` (a subclass of
    ``AuthorizationFailed``) whose ``context["reason"]`` is ``not_admin``,
    ``token_scope`` (the token lacks the ``admin`` scope) or ``agents_off``.
    """

    def __init__(self, client: Client) -> None:
        self.client = client

    def settings(self) -> dict[str, JsonValue]:
        return self.client.request("GET", "/admin/settings")

    def overview(self, *, days: int = 30) -> dict[str, JsonValue]:
        """Counts, usage per day, storage per organisation, live jobs, and what needs attention."""
        return self.client.request("GET", "/admin/overview", params={"days": days})

    def usage(self, *, days: int = 30, org: str | None = None) -> dict[str, JsonValue]:
        return self.client.request("GET", "/admin/usage", params={"days": days, "org": org})

    def storage(self) -> dict[str, JsonValue]:
        return self.client.request("GET", "/admin/storage")

    def live(self) -> dict[str, JsonValue]:
        return self.client.request("GET", "/admin/live")

    def users(self, search: str | None = None) -> list[dict[str, JsonValue]]:
        return self.client.request("GET", "/admin/users", params={"q": search})

    def orgs(self) -> list[dict[str, JsonValue]]:
        return self.client.request("GET", "/admin/orgs")

    def projects(self) -> list[dict[str, JsonValue]]:
        """Every project's name, organisation, type and size; opening one still needs membership."""
        return self.client.request("GET", "/admin/projects")

    def audit(
        self,
        *,
        days: int | None = None,
        channel: Via | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, JsonValue]]:
        params = {"days": days, "channel": channel, "q": search, "limit": limit}
        return self.client.request("GET", "/admin/audit", params=params)

    def act(
        self,
        user_id: int,
        action: UserActionName,
    ) -> dict[str, JsonValue]:
        """Disable or enable an account, reset its two-step sign-in, change administrators, or sign it out."""
        return self.client.request("POST", f"/admin/users/{user_id}", json={"action": action})

    def set_signup(self, mode: SignupMode, *, require_two_factor: bool = False) -> dict[str, JsonValue]:
        body = {"mode": mode, "require_two_factor": require_two_factor}
        return self.client.request("PUT", "/admin/signup", json=body)

    def set_agents(self, enabled: bool) -> dict[str, JsonValue]:
        """Turn the assistant and MCP on or off for the whole install."""
        return self.client.request("PUT", "/admin/settings/agents", json={"enabled": enabled})

    def set_agents_may_administer(self, allowed: bool) -> dict[str, JsonValue]:
        """Whether agents may use administrator tools; off by default."""
        return self.client.request("PUT", "/admin/settings/agents-administer", json={"enabled": allowed})

    def tokens(self) -> list[dict[str, JsonValue]]:
        """Live tokens with the admin scope; one stops working for the console when its owner stops being an admin."""
        return self.client.request("GET", "/admin/tokens")

    def revoke_token(self, token_id: int) -> dict[str, JsonValue]:
        return self.client.request("DELETE", f"/admin/tokens/{token_id}")


class Project:
    """A project on the server. Methods map one-to-one onto API endpoints."""

    def __init__(self, client: Client, name: str) -> None:
        self.client = client
        self.name = name

    def __repr__(self) -> str:
        return f"Project({self.name!r})"

    @property
    def _base(self) -> str:
        return f"/projects/{self.name}"

    # ---------------------------------------------------------------- reading
    def detail(self) -> dict[str, Any]:
        return self.client.request("GET", self._base)

    def statistics(self) -> dict[str, Any]:
        return self.client.request("GET", f"{self._base}/statistics")

    def class_balance(self) -> dict[str, JsonValue]:
        """Per class: annotations, images, share, sizes (COCO small/medium/large), whether it is
        under-represented, and for video frames and tracks; plus the imbalance ratio and suggestions."""
        return self.client.request("GET", f"{self._base}/class-balance")

    def classes(self) -> list[str]:
        return self.client.request("GET", f"{self._base}/classes")

    def add_classes(self, classes: Iterable[str]) -> dict[str, Any]:
        return self.client.request("POST", f"{self._base}/classes", json={"classes": list(classes)})

    def rename_class(self, name: str, new_name: str, *, dry_run: bool = False) -> dict[str, JsonValue]:
        """Rename a class and relabel everything carrying it."""
        return self.client.request(
            "POST", f"{self._base}/classes/{name}/rename", json={"new_name": new_name, "dry_run": dry_run}
        )

    def merge_classes(
        self, sources: Iterable[str], target: str, *, dry_run: bool = False
    ) -> dict[str, JsonValue]:
        """Fold ``sources`` into ``target`` ("van" -> "car"), across every annotation."""
        body = {"sources": list(sources), "target": target, "dry_run": dry_run}
        return self.client.request("POST", f"{self._base}/classes/merge", json=body)

    def delete_class(
        self, name: str, *, delete_annotations: bool = False, dry_run: bool = False
    ) -> dict[str, JsonValue]:
        """Remove a class; refused while annotations use it, unless ``delete_annotations``."""
        params = {"delete_annotations": delete_annotations, "dry_run": dry_run}
        return self.client.request("DELETE", f"{self._base}/classes/{name}", params=params)

    def guide(self) -> str:
        """The labelling guide: class definitions and edge cases."""
        return self.client.request("GET", f"{self._base}/guide")["guide"]

    def set_guide(self, guide: str) -> str:
        return self.client.request("PUT", f"{self._base}/guide", json={"guide": guide})["guide"]

    def images(
        self, *, annotated: bool | None = None, limit: int = 0, offset: int = 0
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if annotated is not None:
            params["annotated"] = str(annotated).lower()
        return self.client.request("GET", f"{self._base}/images", params=params)

    def videos(self) -> list[dict[str, Any]]:
        return self.client.request("GET", f"{self._base}/videos")

    def video_frames(self, video_id: int) -> list[dict[str, JsonValue]]:
        """Every registered frame of a video: number, timestamp, and whether it is a sampled frame."""
        return self.client.request("GET", f"{self._base}/videos/{video_id}/frames")

    def video_annotations(self, video_id: int) -> dict[str, dict[str, list[dict[str, JsonValue]]]]:
        """Every frame that has something on it, by frame number: ``annotations`` (keyframes a
        person drew) and ``predictions`` (tracked boxes carry origin ``tracker:<method>``)."""
        return self.client.request("GET", f"{self._base}/videos/{video_id}/annotations")

    def save_frame_annotations(
        self, video_id: int, frame_number: int, annotations: list[dict[str, JsonValue]]
    ) -> dict[str, int]:
        """Replace one frame's annotations, e.g. to correct a tracked box; that frame becomes a keyframe."""
        return self.client.request(
            "PUT",
            f"{self._base}/videos/{video_id}/frames/{frame_number}/annotations",
            json={"annotations": annotations},
        )

    def track(
        self,
        video_id: int,
        *,
        start_frame: int,
        end_frame: int,
        annotations: list[dict[str, JsonValue]],
        method: Literal["cv2", "interpolate", "sam2"] = "cv2",
        tracker_type: str = "csrt",
        use_keyframes: bool = False,
        output_type: Literal["bbox", "mask"] = "bbox",
        sam_model: str = "facebook/sam2.1-hiera-tiny",
        device: str = "auto",
    ) -> Job:
        """Track objects across ``start_frame``..``end_frame`` and return the job.

        Each annotation is a keyframe box with ``label``, ``bbox`` and ``keyframe_frame``
        (the frame it was drawn on). ``interpolate`` needs two keyframes or more;
        ``cv2`` follows the boxes with an OpenCV tracker (see :meth:`Client.tracking_options`);
        ``sam2`` with SAM 2.1. Results land as predictions.
        """
        started = self.client.request(
            "POST",
            f"{self._base}/videos/{video_id}/tracking",
            json={
                "method": method,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "annotations": annotations,
                "tracker_type": tracker_type,
                "use_keyframes": use_keyframes,
                "output_type": output_type,
                "sam_model": sam_model,
                "device": device,
            },
        )
        return Job(self.client, started["id"])

    def annotations(self, filename: str) -> dict[str, Any]:
        """Human annotations and model predictions for one image."""
        return self.client.request("GET", f"{self._base}/images/{filename}/annotations")

    def render(self, filename: str, *, overlay: str = "both", max_side: int = 1024) -> bytes:
        """The image as JPEG with its annotations drawn and numbered, as an agent sees it."""
        params = {"overlay": overlay, "max_side": max_side}
        return self.client.request("GET", f"{self._base}/images/{filename}/render", params=params)

    # ---------------------------------------------------------------- writing
    def upload(self, source: str | Path, *, batch_size: int = 25) -> dict[str, int]:
        """Upload a single image, or every image in a directory tree."""
        path = Path(source)
        if path.is_dir():
            files = sorted(p for p in path.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)
        elif path.is_file():
            files = [path]
        else:
            raise ValidationFailed("No such file or directory", path=str(path))
        if not files:
            raise ValidationFailed("No images found", path=str(path))

        added = rejected = 0
        for batch in _chunked(files, batch_size):
            handles = [("files", (p.name, p.open("rb"))) for p in batch]
            try:
                result = self.client.request("POST", f"{self._base}/images", files=handles)
            finally:
                for _, (_, handle) in handles:
                    handle.close()
            added += result["added"]
            rejected += len(result["rejected"])
        return {"added": added, "rejected": rejected, "total": len(files)}

    def save_annotations(
        self, filename: str, annotations: list[dict[str, Any]], *, mark_reviewed: bool = True
    ) -> dict[str, int]:
        return self.client.request(
            "PUT",
            f"{self._base}/images/{filename}/annotations",
            json={"annotations": annotations, "mark_reviewed": mark_reviewed},
        )

    def label_map(self, filename: str, *, predictions: bool = False) -> bytes:
        """A Semantic Segmentation image's label map as an indexed PNG: index ``i + 1`` is
        ``classes[i]``, 0 unlabelled; ``predictions`` for the model's instead."""
        return self.client.request(
            "GET", f"{self._base}/images/{filename}/mask", params={"predictions": predictions}
        )

    def set_label_map(self, filename: str, png: bytes | str | Path, *, draft: bool = False) -> dict[str, int]:
        """Replace a Semantic Segmentation image's annotations with a label PNG (indexed or
        greyscale, the image's size; 0 and 255 unlabelled). ``draft`` keeps it unreviewed."""
        data = png if isinstance(png, bytes) else Path(png).read_bytes()
        return self.client.request(
            "PUT",
            f"{self._base}/images/{filename}/mask",
            files={"file": ("labels.png", data, "image/png")},
            params={"draft": draft},
        )

    def delete_annotations(
        self,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        dry_run: bool = False,
        image: str | None = None,
        video_id: int | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        predictions: bool | None = None,
        mine_only: bool = False,
    ) -> dict[str, Any]:
        """Delete annotations matching every filter given (``kind``: predictions, annotations or all).

        With ``dry_run`` nothing changes and the reply counts the matches per class.
        The 1.4 keywords (``image``, ``video_id`` with a frame range,
        ``predictions``, ``mine_only``) still work, and are not combined with the others.
        """
        legacy = {
            "image": image,
            "video_id": video_id,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "predictions": predictions,
            "mine_only": mine_only or None,
        }
        if any(v is not None for v in legacy.values()):
            if images is not None or annotation_ids is not None or classes is not None or kind != "all":
                raise ValidationFailed("Use either the 1.4 keywords or images/annotation_ids/classes/kind")
            params = {k: v for k, v in legacy.items() if v is not None}
            return self.client.request(
                "DELETE", f"{self._base}/annotations", params={**params, "dry_run": dry_run}
            )
        return self.client.request(
            "POST",
            f"{self._base}/annotations/delete",
            json=_scope(images, annotation_ids, classes, kind=kind, dry_run=dry_run),
        )

    def relabel(
        self,
        to: str,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Give matching annotations the class ``to``, e.g. ``relabel("car", classes=["van"])``."""
        body = _scope(images, annotation_ids, classes, kind=kind, dry_run=dry_run)
        return self.client.request("POST", f"{self._base}/annotations/relabel", json={**body, "to": to})

    def export(
        self, *, format: str = "YOLO", ref: str | None = None, images: Iterable[str] | None = None
    ) -> bytes:
        """The dataset as a zip archive, e.g. ``Path("cars.zip").write_bytes(project.export())``.

        ``format``: YOLO, COCO, PASCAL_VOC, CSV...; ``ref`` exports a tag, branch
        or commit instead of the live annotations; ``images`` narrows it.
        """
        body = {"format": format, "ref": ref, "images": _listed(images)}
        return self.client.request("POST", f"{self._base}/exports", json=body)

    def import_upload(self, upload_id: str, *, target_fps: float = 5.0) -> dict[str, JsonValue]:
        """Add what :meth:`Client.upload` staged: media, archives, and annotation files for them."""
        body = {"upload_id": upload_id, "target_fps": target_fps}
        return self.client.request("POST", f"{self._base}/imports", json=body)

    def import_files(self, sources: Iterable[str | Path], *, target_fps: float = 5.0) -> dict[str, JsonValue]:
        """Upload and import files or folders: images, videos, zips, COCO/YOLO annotations."""
        return self.import_upload(self.client.upload(sources)["upload_id"], target_fps=target_fps)

    def delete_images(self, filenames: Iterable[str], *, dry_run: bool = False) -> dict[str, JsonValue]:
        """Delete images with their annotations, for good; ``dry_run`` counts them."""
        body = {"images": list(filenames), "dry_run": dry_run}
        return self.client.request("DELETE", f"{self._base}/images", json=body)

    def save_predictions(
        self, filename: str, predictions: list[dict[str, JsonValue]], *, replace: bool = True
    ) -> dict[str, JsonValue]:
        """Proposals for a person to review; human annotations are never touched."""
        body = {"predictions": predictions, "replace": replace}
        return self.client.request("PUT", f"{self._base}/images/{filename}/predictions", json=body)

    def update_annotation(self, annotation_id: int, **changes: JsonValue) -> dict[str, JsonValue]:
        """Relabel or move one annotation or prediction: ``label``, ``bbox``, ``rotation``, ``segmentation``, ``box3d``."""
        return self.client.request("PATCH", f"{self._base}/annotations/{annotation_id}", json=changes)

    def delete_annotation(self, annotation_id: int) -> dict[str, JsonValue]:
        return self.client.request("DELETE", f"{self._base}/annotations/{annotation_id}")

    def delete(self) -> None:
        """Delete the project, its media and every annotation, for good. Owners only."""
        self.client.request("DELETE", self._base)

    # --------------------------------------------------------------- settings
    def settings(self) -> dict[str, JsonValue]:
        """Name, description, guide, classes, annotation layout, pre-annotation defaults, visibility."""
        return self.client.request("GET", f"{self._base}/settings")

    def update_settings(self, **changes: JsonValue) -> dict[str, JsonValue]:
        """Change some settings: ``name``, ``description``, ``labeling_guide``,
        ``annotation_style`` or ``preannotation``. The project's folder (its URL) stays."""
        return self.client.request("PATCH", f"{self._base}/settings", json=changes)

    def reorder_classes(self, classes: Iterable[str]) -> list[str]:
        """Every class, in the order that numbers them in a YOLO export."""
        return self.client.request("PUT", f"{self._base}/classes", json={"classes": list(classes)})

    def archive(self) -> dict[str, JsonValue]:
        """Make the project read-only and hide it from the dashboard. Owners only."""
        return self.client.request("POST", f"{self._base}/archive")

    def unarchive(self) -> dict[str, JsonValue]:
        return self.client.request("POST", f"{self._base}/unarchive")

    def set_visibility(self, visibility: Literal["organisation", "private"]) -> dict[str, JsonValue]:
        """``private``: only you and the organisation's owners; ``organisation``: every member."""
        return self.client.request("PUT", f"{self._base}/visibility", json={"visibility": visibility})

    def transfer(self, *, org: str | None = None, user: str | None = None) -> dict[str, JsonValue]:
        """Hand the project to an organisation you own (its slug) or to a person (username or email)."""
        return self.client.request("POST", f"{self._base}/transfer", json={"org": org, "user": user})

    # -------------------------------------------------------------- inference
    def preannotate(
        self,
        *,
        mode: str = "zero-shot",
        model: str = "tiny",
        device: str = "auto",
        box_threshold: float = 0.2,
        segmenter: str = "auto",
        images: Iterable[str] | None = None,
        classes: Iterable[str] | None = None,
        prompt_map: dict[str, str] | None = None,
    ) -> Job:
        """Queue AI pre-annotation and return the job handle.

        By default it covers every image with nothing on it yet, for every
        class; ``images`` and ``classes`` narrow that, and ``prompt_map``
        gives the detector a better phrase for a class.
        """
        started = self.client.request(
            "POST",
            f"{self._base}/predictions",
            json={
                "mode": mode,
                "model": model,
                "device": device,
                "box_threshold": box_threshold,
                "segmenter": segmenter,
                "images": _listed(images),
                "classes": _listed(classes),
                "prompt_map": prompt_map,
            },
        )
        return Job(self.client, started["id"])

    def accept_predictions(
        self,
        *,
        min_confidence: float = 0.5,
        video_id: int | None = None,
        images: Iterable[str] | None = None,
        classes: Iterable[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Promote model predictions to annotations without review."""
        return self.client.request(
            "POST",
            f"{self._base}/predictions/accept",
            json={
                "min_confidence": min_confidence,
                "video_id": video_id,
                "images": _listed(images),
                "classes": _listed(classes),
                "dry_run": dry_run,
            },
        )

    def discard_predictions(
        self,
        *,
        images: Iterable[str] | None = None,
        classes: Iterable[str] | None = None,
        max_confidence: float | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Throw predictions away, e.g. ``discard_predictions(classes=["person"])``.

        An empty ``images`` or ``classes`` matches nothing, as with the other
        bulk calls; ``None`` matches everything.
        """
        image_list, class_list = _listed(images), _listed(classes)
        if image_list == [] or class_list == []:
            return {"deleted": 0, "dry_run": dry_run, "would_delete": 0 if dry_run else None}
        params: dict[str, Any] = {"image": image_list or [], "class": class_list or [], "dry_run": dry_run}
        if max_confidence is not None:
            params["max_confidence"] = max_confidence
        return self.client.request("DELETE", f"{self._base}/predictions", params=params)

    # ------------------------------------------------------------------ assist
    def detect(
        self,
        filename: str,
        *,
        prompt: str | None = None,
        classes: Iterable[str] | None = None,
        prompt_map: dict[str, str] | None = None,
        model: str = "tiny",
        box_threshold: float = 0.25,
        save_as_predictions: bool = False,
    ) -> dict[str, JsonValue]:
        """Run the detector on one image now (CLIP on a classification project); nothing is kept unless asked."""
        body = {
            "prompt": prompt,
            "classes": _listed(classes),
            "prompt_map": prompt_map,
            "model": model,
            "box_threshold": box_threshold,
            "save_as_predictions": save_as_predictions,
        }
        return self.client.request("POST", f"{self._base}/images/{filename}/detect", json=body)

    def segment(
        self,
        filename: str,
        *,
        points: list[tuple[float, float]] | None = None,
        labels: list[int] | None = None,
        box: tuple[float, float, float, float] | None = None,
        box3d: bool = False,
        mask: bool = False,
    ) -> dict[str, JsonValue]:
        """The object under clicks (``labels`` 1 keep, 0 exclude) or in a box ``(x1, y1, x2, y2)``;
        with ``box3d`` also its metric 3D box from the depth map, with ``mask`` its pixels as RLE."""
        points = points or []
        body = {
            "points": points,
            "labels": labels or [1] * len(points),
            "box": box,
            "box3d": box3d,
            "mask": mask,
        }
        return self.client.request("POST", f"{self._base}/images/{filename}/segment", json=body)

    def depth(
        self, filename: str, *, model: str | None = None, refresh: bool = False
    ) -> dict[str, JsonValue]:
        """Estimate (or read the cached) depth map of an image."""
        body: dict[str, JsonValue] = {"refresh": refresh}
        if model:
            body["model"] = model
        return self.client.request("POST", f"{self._base}/images/{filename}/depth", json=body)

    def lift_box3d(
        self,
        filename: str,
        bbox: tuple[float, float, float, float],
        *,
        polygon: list[tuple[float, float]] | None = None,
    ) -> dict[str, float]:
        """A metric 3D box standing in the 2D box ``(x, y, w, h)``, fitted to ``polygon`` when given."""
        x, y, width, height = bbox
        body = {"x": x, "y": y, "width": width, "height": height, "polygon": polygon}
        return self.client.request("POST", f"{self._base}/images/{filename}/box3d", json=body)

    # -------------------------------------------------------------- 3D scenes
    def scene(self, filename: str, *, timeout: float = 600.0, poll: float = 1.0) -> dict[str, JsonValue]:
        """A 3D scene once it is converted: its points, bounds, and the up its view stands on.

        A scene is converted in the background after it is imported; this
        waits for that, and raises with the reason when the file could not be read.
        """
        deadline = time.monotonic() + timeout
        while True:
            info = self.client.request("GET", f"{self._base}/scenes/{filename}")
            if info["ready"]:
                return info
            if info["error"]:
                raise ValidationFailed(info["error"], scene=filename)
            if time.monotonic() > deadline:
                raise TimeoutError(f"{filename} was not converted within {timeout}s")
            time.sleep(poll)

    def click_box(self, filename: str, point: tuple[float, float, float]) -> dict[str, float]:
        """The box one click at ``point``, in the scene file's coordinates, makes round the object there."""
        return self.client.request("POST", f"{self._base}/scenes/{filename}/click-box", json={"point": point})

    def fit_box(self, filename: str, box3d: dict[str, float]) -> dict[str, float]:
        """``box3d`` shrunk or grown to the scene's points inside it, keeping its orientation."""
        return self.client.request("POST", f"{self._base}/scenes/{filename}/fit-box", json=box3d)

    def set_scene_up(self, filename: str, up: SceneUp) -> dict[str, JsonValue]:
        """Stand the scene's view on a file axis, on its floor again (``auto``), or ``flip`` it.

        Only the view turns: its points and boxes keep their coordinates.
        """
        return self.client.request("POST", f"{self._base}/scenes/{filename}/up", json={"up": up})

    def flags(self, *, include_resolved: bool = False) -> list[dict[str, JsonValue]]:
        return self.client.request("GET", f"{self._base}/flags", params={"open": not include_resolved})

    def flag(self, filename: str, reason: str, *, annotation_id: int | None = None) -> dict[str, JsonValue]:
        """Ask a person to look at an image or one annotation."""
        body = {"reason": reason, "annotation_id": annotation_id}
        return self.client.request("POST", f"{self._base}/images/{filename}/flags", json=body)

    def resolve_flag(self, flag_id: int, resolution: str = "") -> dict[str, JsonValue]:
        return self.client.request(
            "POST", f"{self._base}/flags/{flag_id}/resolve", json={"resolution": resolution}
        )

    def build_similarity_index(self) -> Job:
        """Compute CLIP embeddings for every image, for :meth:`similar`."""
        return Job(self.client, self.client.request("POST", f"{self._base}/similarity/index")["id"])

    def similar(
        self, *, image: str | None = None, text: str | None = None, k: int = 10
    ) -> list[dict[str, JsonValue]]:
        """Images like ``image``, or matching ``text`` ("a forklift carrying pallets")."""
        body = {"image": image, "text": text, "k": k}
        return self.client.request("POST", f"{self._base}/similarity/search", json=body)

    def undo_agent_session(self, session_id: str, *, dry_run: bool = False) -> dict[str, JsonValue]:
        """Put back every image an agent session changed (images a person edited since are kept)."""
        return self.client.request(
            "POST", f"{self._base}/agent-sessions/{session_id}/undo", json={"dry_run": dry_run}
        )

    # --------------------------------------------------------------- versions
    def version_status(self, branch: str = "main") -> dict[str, JsonValue]:
        return self.client.request("GET", f"{self._base}/versions", params={"branch": branch})

    def commit(
        self, message: str, *, branch: str = "main", allow_empty: bool = False
    ) -> dict[str, JsonValue]:
        """Snapshot the annotations as a dataset version."""
        body = {"message": message, "branch": branch, "allow_empty": allow_empty}
        return self.client.request("POST", f"{self._base}/versions/commits", json=body)

    def log(self, *, ref: str | None = None, limit: int = 20) -> list[dict[str, JsonValue]]:
        params: dict[str, JsonValue] = {"limit": limit}
        if ref:
            params["ref"] = ref
        return self.client.request("GET", f"{self._base}/versions/commits", params=params)

    def refs(self) -> list[dict[str, JsonValue]]:
        """Branches and tags."""
        return self.client.request("GET", f"{self._base}/versions/refs")

    def tag(self, name: str, ref: str | None = None) -> dict[str, JsonValue]:
        """Name a version (default: main's head) so it can be exported reproducibly."""
        return self.client.request("POST", f"{self._base}/versions/tags", json={"name": name, "ref": ref})

    def delete_tag(self, name: str) -> dict[str, JsonValue]:
        return self.client.request("DELETE", f"{self._base}/versions/tags/{name}")

    def diff(
        self, base: str | None = None, target: str | None = None, *, limit: int = 200
    ) -> dict[str, JsonValue]:
        """What changed between two versions (default: the last commit and now)."""
        params: dict[str, JsonValue] = {"limit": limit}
        if base:
            params["from"] = base
        if target:
            params["to"] = target
        return self.client.request("GET", f"{self._base}/versions/diff", params=params)


class Job:
    """A background job. Poll with :meth:`status` or block with :meth:`wait`."""

    TERMINAL = {"completed", "failed", "cancelled"}

    def __init__(self, client: Client, job_id: str) -> None:
        self.client = client
        self.id = job_id

    def __repr__(self) -> str:
        return f"Job({self.id!r})"

    def status(self) -> dict[str, Any]:
        return self.client.request("GET", f"/jobs/{self.id}")

    def cancel(self) -> dict[str, Any]:
        return self.client.request("DELETE", f"/jobs/{self.id}")

    def wait(self, *, timeout: float = 3600.0, poll: float = 1.0) -> dict[str, Any]:
        """Block until the job finishes.

        Returns the final status; a failed job raises so callers do not have to
        remember to check ``state`` themselves.
        """
        deadline = time.monotonic() + timeout
        while True:
            current = self.status()
            if current["state"] in self.TERMINAL:
                if current["state"] == "failed":
                    raise VisioFirmError(current.get("detail") or "Job failed", job_id=self.id)
                return current
            if time.monotonic() > deadline:
                raise TimeoutError(f"Job {self.id} did not finish within {timeout}s")
            time.sleep(poll)


def _scope(
    images: Iterable[str] | None,
    annotation_ids: Iterable[int] | None,
    classes: Iterable[str] | None,
    *,
    kind: str,
    dry_run: bool,
) -> dict[str, Any]:
    """The JSON body of a bulk change; an omitted filter matches everything."""
    return {
        "images": _listed(images),
        "annotation_ids": _listed(annotation_ids),
        "classes": _listed(classes),
        "kind": kind,
        "dry_run": dry_run,
    }


def _listed(items: Iterable[T] | None) -> list[T] | None:
    """An optional filter as JSON: None (match everything) stays None."""
    return None if items is None else list(items)


def _walk(path: Path) -> list[Path]:
    """A file, or every visible file under a folder, sorted."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise ValidationFailed("No such file or directory", path=str(path))
    return sorted(p for p in path.rglob("*") if p.is_file() and not p.name.startswith("."))


def _chunked(items: list[Path], size: int) -> Iterator[list[Path]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
