# Written by tools/sync_sdk.py from visiofirm/sdk/_async/client.py: edit that file, then run the script again.
"""The client for a VisioFirm server::

    with Client.from_env() as vf:  # VISIOFIRM_URL and VISIOFIRM_API_KEY, or `visiofirm login`
        cars = vf.project("Cars")
        for image in cars.images(where={"status": "unannotated"}):
            print(image.filename, image.width, image.height)
        job = cars.preannotate(model="tiny")
        job.wait(progress=True)
        cars.export("coco", to="cars.zip")

It talks to the same ``/api/v1`` surface as the browser, so anything the UI
can do a script can do. Answers are the typed models the API documents;
refusals raise the :mod:`visiofirm.errors` type the server raised, carrying
its request id.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef
from visiofirm.domain import UpAxis
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.base import Health, JobStatus
from visiofirm.schemas.classes import AnnotationTypeOut, TaskCreate
from visiofirm.schemas.labels import TemplateOut
from visiofirm.schemas.predictions import DeviceInfo, ModelCatalog, ModelsOn
from visiofirm.schemas.projects import ProjectDetail, ProjectSummary, SampleProject, SuggestedName
from visiofirm.schemas.tracks import TrackingOptions
from visiofirm.schemas.uploads import AnnotationSummary, UploadStatus
from visiofirm.sdk._shared import Progress, attribute_bodies, naming_upload, schema_document_json, task_bodies
from visiofirm.sdk._sync.account import AccountCalls, Me
from visiofirm.sdk._sync.admin import Admin
from visiofirm.sdk._sync.assistant import Assistant
from visiofirm.sdk._sync.jobs import Job
from visiofirm.sdk._sync.projects.project import Project
from visiofirm.sdk._sync.webhooks import Webhooks
from visiofirm.sdk._sync.workspaces import WorkspaceCalls
from visiofirm.sdk.models import Staged, many, one


class Client(AccountCalls, WorkspaceCalls):
    """Connection to a VisioFirm server.

    ``api_key`` is an access token (``vfp_...``) or an account's API key.
    Reads, and writes that are safe to repeat, are retried ``retries`` times
    on a dropped connection or a 502, 503 or 504, waiting longer each time.
    """

    @property
    def admin(self) -> Admin:
        """The admin console, for install administrators."""
        return Admin(self)

    def health(self) -> Health:
        return one(Health, self._call("GET", "/health"))

    def models(self, *, on: ModelsOn = "jobs") -> ModelCatalog:
        """The models that a job can use, such as a pre-annotation, or with ``on="server"`` the server itself."""
        return one(ModelCatalog, self._call("GET", "/models", params={"on": on}))

    def annotation_types(self) -> list[AnnotationTypeOut]:
        """What a task can be: each annotation type's media, scope, geometry schema and export formats."""
        return many(AnnotationTypeOut, self._call("GET", "/annotation-types"))

    def list_templates(self) -> list[TemplateOut]:
        """The five built-in ``project.json`` templates and every saved custom one."""
        return many(TemplateOut, self._call("GET", "/templates"))

    def get_template(self, key: str) -> TemplateOut:
        return one(TemplateOut, self._call("GET", "/templates/{key}", {"key": key}))

    def create_template(
        self,
        name: str,
        *,
        description: str = "",
        project: str | None = None,
        document: ProjectSchemaDocument | dict[str, JsonValue] | None = None,
        key: str | None = None,
    ) -> TemplateOut:
        """Save a template from a project's schema (``project=``) or from a ``project.json`` document."""
        body: dict[str, JsonValue] = {
            "name": name,
            "description": description,
            "key": key,
            "project": project,
            "document": schema_document_json(document) if document is not None else None,
        }
        return one(TemplateOut, self._call("POST", "/templates", json=body))

    def delete_template(self, key: str) -> None:
        """Delete a saved template; built-in templates cannot be deleted."""
        self._call("DELETE", "/templates/{key}", {"key": key})

    def create_project_from_template(
        self,
        template: str | TemplateOut,
        name: str | None = None,
        *,
        description: str = "",
        files: Iterable[str | Path] | None = None,
        target_fps: float = 5.0,
        up_axis: UpAxis = "auto",
        org: str | None = None,
        progress: Progress = False,
    ) -> Project:
        """Create a project from a template key (or a :class:`TemplateOut`), applying its tasks, fields and columns."""
        template_key = template.key if isinstance(template, TemplateOut) else template
        body: dict[str, JsonValue] = {
            "name": name,
            "template": template_key,
            "description": description,
            "classes": [],
            "target_fps": target_fps,
            "up_axis": up_axis,
            "org": org,
        }
        with self._sent(files, progress) as staged:
            if staged is not None:
                body["upload_id"] = staged.upload_id
            made = self._call("POST", "/projects", json=body)
        return self._made(one(ProjectDetail, made), staged)

    def devices(self, *, on: ModelsOn = "jobs") -> DeviceInfo:
        """What a job, or with ``on="server"`` the server itself, runs models on: CPU, CUDA or MPS."""
        return one(DeviceInfo, self._call("GET", "/devices", params={"on": on}))

    def tracking_options(self) -> TrackingOptions:
        """Video tracking this server can run: methods, OpenCV trackers in its cv2 build, SAM 2.1 models."""
        return one(TrackingOptions, self._call("GET", "/tracking"))

    @property
    def me(self) -> Me:
        """The account this client is signed in as, ``vf.me()``, and its keys, ``vf.me.shortcuts``."""
        return Me(self)

    def projects(self) -> list[Project]:
        found = many(ProjectSummary, self._call("GET", "/projects"))
        return [Project(self, summary.name) for summary in found]

    def project(self, name: str) -> Project:
        project = Project(self, name)
        project.detail()  # 404s now rather than on first use
        return project

    def suggest_project_name(self) -> str:
        """A name no project has yet, as the new-project form offers."""
        return one(SuggestedName, self._call("GET", "/projects/suggest-name")).name

    def create_project(
        self,
        name: str | None = None,
        *,
        setup_type: str | None = None,
        template: str | None = None,
        classes: Iterable[str] = (),
        tasks: Iterable[TaskCreate | Mapping[str, object]] | None = None,
        description: str = "",
        files: Iterable[str | Path] | None = None,
        target_fps: float = 5.0,
        up_axis: UpAxis = "auto",
        org: str | None = None,
        progress: Progress = False,
        ocr_language: str | None = None,
        attributes: Mapping[str, Iterable[AttributeDef | Mapping[str, object]]] | None = None,
    ) -> Project:
        """Create a project; with ``files`` (images, videos, zips, folders, COCO/YOLO files) import them too.

        ``refused`` of the project then has the files the server did not take, each with the reason.

        A preset (``setup_type="Bounding Box"``...) takes ``classes``
        and their ``attributes``, a list for each class that has some; ``setup_type="Multi-task"``
        takes ``tasks`` instead: ``[TaskCreate(key="objects", type="box", classes=["car"]), ...]``.
        An OCR project takes optional entity ``classes`` and a default ``ocr_language`` (BCP-47).
        ``template=`` creates it from a template key (see :meth:`list_templates`).
        """
        body: dict[str, JsonValue] = {
            "name": name,
            "setup_type": setup_type,
            "template": template,
            "classes": list(classes),
            "tasks": task_bodies(tasks),
            "description": description,
            "target_fps": target_fps,
            "up_axis": up_axis,
            "org": org,
        }
        if attributes:
            body["attributes"] = attribute_bodies(attributes)
        if ocr_language is not None:
            body["ocr_language"] = ocr_language
        with self._sent(files, progress) as staged:
            if staged is not None:
                body["upload_id"] = staged.upload_id
            made = self._call("POST", "/projects", json=body)
        return self._made(one(ProjectDetail, made), staged)

    @contextmanager
    def _sent(self, files: Iterable[str | Path] | None, progress: Progress) -> Iterator[Staged | None]:
        """The upload of ``files``, if any, for the request that imports it."""
        if files is None:
            yield None
            return
        staged = self._stage(files, None, progress, keep=False)
        with naming_upload(staged.upload_id):
            yield staged

    def _made(self, detail: ProjectDetail, staged: Staged | None) -> Project:
        project = Project(self, detail.name)
        project.refused = [*(staged.rejected if staged else []), *detail.rejected]
        return project

    def sample_project(self, *, org: str | None = None) -> Project:
        """A small project to practise on: drawings, some labelled, some with suggestions to check.

        Made in the workspace ``org`` names, else the one you are working in. Asked for
        again there, it is the one you already have.
        """
        found = one(SampleProject, self._call("POST", "/projects/sample", json={"org": org}))
        return Project(self, found.project)

    def upload(
        self, sources: Iterable[str | Path], *, upload_id: str | None = None, progress: Progress = False
    ) -> Staged:
        """Stage files (folders are walked) for a project to import, as the browser does.

        Small files travel in batches, large ones in 8 MB chunks the server
        reassembles. Pass the ``upload_id`` of an upload that was cut off to
        resume it: files already stored are skipped, a large file restarts
        from its last chunk. Import the result with :meth:`create_project`
        or :meth:`Project.import_upload`.
        """
        return self._stage(sources, upload_id, progress)

    def upload_status(self, upload_id: str) -> UploadStatus:
        """What an upload holds: files assembled, and chunks received of files still arriving."""
        return one(UploadStatus, self._call("GET", "/uploads/{upload_id}", {"upload_id": upload_id}))

    def inspect_upload(self, upload_id: str, *, classes: Iterable[str] = ()) -> AnnotationSummary:
        """The COCO and YOLO files in an upload, the classes they name, how those map onto ``classes``,
        and any annotation files (or entries) that were skipped, with the reason and count per file.

        ``classes`` of the result are the files' own, in their order, with attributes that take their values:
        what :meth:`create_project` needs to take all of it.
        """
        names = list(classes)
        plain = not any(mark in name for name in names for mark in ",;")
        params = {"classes": ",".join(names) if plain else "".join(f"{name}\n" for name in names)}
        return one(
            AnnotationSummary,
            self._call("GET", "/uploads/{upload_id}/annotations", {"upload_id": upload_id}, params=params),
        )

    def discard_upload(self, upload_id: str) -> None:
        self._call("DELETE", "/uploads/{upload_id}", {"upload_id": upload_id})

    def job(self, job_id: str) -> Job:
        return Job(self, job_id)

    def jobs(self) -> list[Job]:
        """Your jobs still queued or running."""
        found = many(JobStatus, self._call("GET", "/jobs"))
        return [Job(self, status.id) for status in found]

    def org_webhooks(self, org: str) -> Webhooks:
        """A workspace's own subscriptions, for events in any of its projects (owners only to change)."""
        return Webhooks(self, {"org": org})

    @property
    def assistant(self) -> Assistant:
        """The in-app assistant: its conversations, LLM endpoints and MCP setup."""
        return Assistant(self)

    def tools(self) -> list[dict[str, JsonValue]]:
        """The assistant's tool catalogue, as MCP clients see it."""
        found = self._call("GET", "/agent/tools")
        return [tool for tool in found if isinstance(tool, dict)] if isinstance(found, list) else []

    def call_tool(self, tool: str, /, **arguments: JsonValue) -> dict[str, JsonValue]:
        """Run one assistant tool, e.g. ``call_tool("class_balance", project="Cars")``.

        Destructive tools answer with a dry run unless ``confirm=True``.
        """
        found = self._call(
            "POST", "/agent/tools/{tool_name}", {"tool_name": tool}, json={"arguments": arguments}
        )
        return found if isinstance(found, dict) else {}
