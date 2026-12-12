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
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import requests

from visiofirm.errors import (
    AuthenticationFailed,
    AuthorizationFailed,
    Conflict,
    NotFound,
    PayloadTooLarge,
    StorageFull,
    ValidationFailed,
    VisioFirmError,
)

_ERROR_BY_STATUS: dict[int, type[VisioFirmError]] = {
    400: ValidationFailed,
    401: AuthenticationFailed,
    403: AuthorizationFailed,
    404: NotFound,
    409: Conflict,
    413: PayloadTooLarge,
    422: ValidationFailed,
    507: StorageFull,
}

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".avif"}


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

    # ------------------------------------------------------------- transport
    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Issue a request, translating error responses into typed exceptions."""
        kwargs.setdefault("timeout", self.timeout)
        response = self._session.request(method, f"{self.base_url}/api/v1{path}", **kwargs)
        if response.ok:
            return response.json() if response.content else None

        try:
            payload = response.json()
        except ValueError:
            payload = {}
        error = _ERROR_BY_STATUS.get(response.status_code, VisioFirmError)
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
    ) -> Project:
        body = {
            "name": name,
            "setup_type": setup_type,
            "classes": list(classes),
            "description": description,
        }
        created = self.request("POST", "/projects", json=body)
        return Project(self, created["name"])

    # ------------------------------------------------------------------- jobs
    def job(self, job_id: str) -> Job:
        return Job(self, job_id)

    def jobs(self) -> list[Job]:
        return [Job(self, item["id"]) for item in self.request("GET", "/jobs")]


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

    def classes(self) -> list[str]:
        return self.client.request("GET", f"{self._base}/classes")

    def add_classes(self, classes: Iterable[str]) -> dict[str, Any]:
        return self.client.request("POST", f"{self._base}/classes", json={"classes": list(classes)})

    def images(
        self, *, annotated: bool | None = None, limit: int = 0, offset: int = 0
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if annotated is not None:
            params["annotated"] = str(annotated).lower()
        return self.client.request("GET", f"{self._base}/images", params=params)

    def videos(self) -> list[dict[str, Any]]:
        return self.client.request("GET", f"{self._base}/videos")

    def annotations(self, filename: str) -> dict[str, Any]:
        """Human annotations and model predictions for one image."""
        return self.client.request("GET", f"{self._base}/images/{filename}/annotations")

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

    def delete_annotations(self, **filters: Any) -> dict[str, int]:
        return self.client.request("DELETE", f"{self._base}/annotations", params=filters)

    def delete(self) -> None:
        self.client.request("DELETE", self._base)

    # -------------------------------------------------------------- inference
    def preannotate(
        self,
        *,
        mode: str = "zero-shot",
        model: str = "tiny",
        device: str = "auto",
        box_threshold: float = 0.2,
        segmenter: str = "auto",
    ) -> Job:
        """Queue AI pre-annotation and return the job handle."""
        started = self.client.request(
            "POST",
            f"{self._base}/predictions",
            json={
                "mode": mode,
                "model": model,
                "device": device,
                "box_threshold": box_threshold,
                "segmenter": segmenter,
            },
        )
        return Job(self.client, started["id"])

    def accept_predictions(
        self, *, min_confidence: float = 0.5, video_id: int | None = None
    ) -> dict[str, int]:
        """Promote model predictions to annotations without review."""
        return self.client.request(
            "POST",
            f"{self._base}/predictions/accept",
            json={"min_confidence": min_confidence, "video_id": video_id},
        )

    def discard_predictions(self) -> dict[str, int]:
        return self.client.request("DELETE", f"{self._base}/predictions")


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


def _chunked(items: list[Path], size: int) -> Iterator[list[Path]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
