# Written by tools/sync_sdk.py from visiofirm/sdk/aio.py: edit that file, then run the script again.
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

import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Literal, overload

from pydantic import JsonValue

from visiofirm.actor import Via
from visiofirm.domain import (
    IncidentSource,
    IncidentStatus,
    QueueKind,
    SceneUp,
    SignupMode,
    UpAxis,
    UserActionName,
)
from visiofirm.errors import ValidationFailed, VisioFirmError
from visiofirm.fields import AttributeDef
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas import (
    MAX_BATCH_IMAGES,
    Accepted,
    AdminOrg,
    AdminProject,
    AdminSettings,
    AdminToken,
    AdminUser,
    AgentChannel,
    AgentConversation,
    AgentMessageSent,
    AgentProvider,
    AgentProviderTest,
    AgentSession,
    AgentStatus,
    AgentStopping,
    AnnotationOut,
    AnnotationPage,
    AnnotationSetOut,
    AnnotationSetPage,
    AnnotationSets,
    AnnotationStyleConfig,
    AnnotationSummary,
    AnnotationTypeOut,
    ApiKey,
    AssignmentResult,
    AuditOut,
    BatchSaved,
    Box3DIn,
    BulkChange,
    CameraOut,
    ClassBalance,
    ClassChange,
    ClassesResult,
    ClassSchemaOut,
    ColumnUpdate,
    CommentOut,
    CommitOut,
    Comparison,
    Deleted,
    DepthModelOut,
    DepthOut,
    DetectOut,
    DeviceInfo,
    EvaluationOut,
    FlagOut,
    FrameAnnotations,
    FrameOut,
    GithubIssue,
    GridView,
    GuideOut,
    Health,
    ImageCountsOut,
    ImageHistory,
    ImagePosition,
    ImageTask,
    ImportResult,
    IncidentEvent,
    IncidentSettings,
    IncidentSummary,
    InvitationCreated,
    InvitationOut,
    IssueCategory,
    ItemMetaOut,
    ItemResponseOut,
    JobStatus,
    Live,
    LlmUsage,
    McpConnected,
    McpDisconnected,
    McpInstalled,
    McpSnippetsOut,
    McpStatus,
    McpSwitched,
    MemberOut,
    MetaApplied,
    ModelCatalog,
    NextTask,
    OcrResult,
    OrganisationOut,
    Overview,
    PasskeyOut,
    Preferences,
    ProjectAnalytics,
    ProjectColumnOut,
    ProjectDetail,
    ProjectOwner,
    ProjectSchemaDocument,
    ProjectSettings,
    ProjectStatisticsOut,
    ProjectSummary,
    ReadingOrderResult,
    RecoveryCodes,
    RefOut,
    ResponseValidation,
    SavedAnnotation,
    SaveResult,
    SceneOut,
    SchemaApplyResult,
    SchemaVersionOut,
    SegmentOut,
    SessionOut,
    SimilarImage,
    Storage,
    SuggestedName,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    TemplateOut,
    TextSearch,
    TimeRecorded,
    TokenCreated,
    TokenOut,
    TokenScope,
    TrackAttributeOut,
    TrackCreate,
    TrackingOptions,
    TrackUpdate,
    TwoFactorEnrolment,
    TwoFactorStatus,
    UncertaintyOut,
    UndoResult,
    UploadResult,
    UploadStatus,
    Usage,
    VersionStatus,
    WebhookCreated,
    WebhookDelivery,
    WebhookEvents,
    WebhookOut,
    WebhookUpdate,
)
from visiofirm.sdk._shared import (
    PAGE_SIZE,
    TERMINAL,
    UNSET,
    JobProgress,
    Order,
    Progress,
    Unset,
    Where,
    bulk_body,
    chunked,
    class_schema_body,
    close_all,
    export_body,
    failure,
    images_under,
    listed,
    ocr_body,
    opened,
    preannotate_body,
    progress_of,
    response_body,
    schema_document_json,
    scope,
    task_bodies,
    where_of,
)
from visiofirm.sdk._transport import SyncTransport
from visiofirm.sdk.clouds import PointCloud, image_cloud, scene_cloud
from visiofirm.sdk.me import Me
from visiofirm.sdk.models import (
    AgentsState,
    AnnotationInput,
    Frames,
    Staged,
    Uploaded,
    VersionDiff,
    annotation_json,
    many,
    one,
)
from visiofirm.sdk.pages import Page
from visiofirm.sdk.records import (
    Image,
    ImagePage,
    Incident,
    Queue,
    Run,
    Track,
    Video,
)


class Client(SyncTransport):
    """Connection to a VisioFirm server.

    ``api_key`` is an access token (``vfp_...``) or an account's API key.
    Reads, and writes that are safe to repeat, are retried ``retries`` times
    on a dropped connection or a 502, 503 or 504, waiting longer each time.
    """

    @property
    def admin(self) -> Admin:
        """The admin console, for install administrators."""
        return Admin(self)

    # ----------------------------------------------------------------- server
    def health(self) -> Health:
        return one(Health, self._call("GET", "/health"))

    def models(self) -> ModelCatalog:
        """Inference backends this server can run, and its resolved device."""
        return one(ModelCatalog, self._call("GET", "/models"))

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
        if files is not None:
            body["upload_id"] = (self.upload(files, progress=progress)).upload_id
        return Project(self, one(ProjectDetail, self._call("POST", "/projects", json=body)).name)

    def devices(self) -> DeviceInfo:
        """What the server can run models on: CPU, CUDA, MPS, and the one it picked."""
        return one(DeviceInfo, self._call("GET", "/devices"))

    def tracking_options(self) -> TrackingOptions:
        """Video tracking this server can run: methods, OpenCV trackers in its cv2 build, SAM 2.1 models."""
        return one(TrackingOptions, self._call("GET", "/tracking"))

    # ---------------------------------------------------------------- account
    @property
    def me(self) -> Me:
        """The account this client is signed in as, ``vf.me()``, and its keys, ``vf.me.shortcuts``."""
        return Me(self)

    def tokens(self) -> list[TokenOut]:
        """Your access tokens: scopes, projects, expiry and last use (never the secret)."""
        return many(TokenOut, self._call("GET", "/me/tokens"))

    def create_token(
        self,
        name: str,
        *,
        scopes: Iterable[TokenScope] = ("read", "write", "review", "admin"),
        projects: Iterable[str] | None = None,
        expires_in_days: int | None = 90,
    ) -> TokenCreated:
        """Make an access token; its ``token`` is shown this once.

        Like everything that changes how an account signs in, this needs a
        client signed in with :meth:`sign_in`: a token cannot make another,
        so a leaked one never mints a broader one.
        """
        body: dict[str, JsonValue] = {
            "name": name,
            "scopes": list(scopes),
            "projects": listed(projects),
            "expires_in_days": expires_in_days,
        }
        return one(TokenCreated, self._call("POST", "/me/tokens", json=body))

    def revoke_token(self, token_id: int) -> TokenOut:
        return one(TokenOut, self._call("DELETE", "/me/tokens/{token_id}", {"token_id": token_id}))

    def sessions(self) -> list[SessionOut]:
        """Browsers signed in to your account."""
        return many(SessionOut, self._call("GET", "/me/sessions"))

    def sign_out(self, session_id: int) -> None:
        """End one browser session."""
        self._call("DELETE", "/me/sessions/{session_id}", {"session_id": session_id})

    def sign_out_others(self) -> int:
        """End every session but this one, and say how many; needs :meth:`sign_in`."""
        found = self._call("POST", "/me/sessions/revoke-others")
        revoked = found.get("revoked") if isinstance(found, dict) else None
        return revoked if isinstance(revoked, int) else 0

    def change_password(self, current: str, new: str) -> None:
        """Every other session is signed out; needs :meth:`sign_in`."""
        self._call("POST", "/me/password", json={"current_password": current, "new_password": new})

    def create_api_key(self) -> str:
        """A new account-wide API key, shown this once; the old one stops working at once.

        Prefer :meth:`create_token`, which can be narrowed and expires.
        """
        return one(ApiKey, self._call("POST", "/me/api-key")).api_key

    def two_factor(self) -> TwoFactorStatus:
        """Whether two-step sign-in is on, and how many recovery codes are left."""
        return one(TwoFactorStatus, self._call("GET", "/me/2fa"))

    def enrol_two_factor(self) -> TwoFactorEnrolment:
        """Start two-step sign-in: put ``secret`` (or ``uri``) in an authenticator app, then
        :meth:`confirm_two_factor`. Needs :meth:`sign_in`, as the next three do."""
        return one(TwoFactorEnrolment, self._call("POST", "/me/2fa/enrol"))

    def confirm_two_factor(self, code: str) -> list[str]:
        """Turn two-step sign-in on with the app's first code; returns the recovery codes, shown once."""
        return one(RecoveryCodes, self._call("POST", "/me/2fa/confirm", json={"code": code})).codes

    def new_recovery_codes(self, password: str) -> list[str]:
        """Replace the recovery codes; the earlier ones stop working."""
        found = self._call("POST", "/me/2fa/recovery-codes", json={"password": password})
        return one(RecoveryCodes, found).codes

    def disable_two_factor(self, password: str) -> TwoFactorStatus:
        found = self._call("POST", "/me/2fa/disable", json={"password": password})
        return one(TwoFactorStatus, found)

    def passkeys(self) -> list[PasskeyOut]:
        """Your passkeys. Adding one needs the browser or device that will hold it."""
        return many(PasskeyOut, self._call("GET", "/me/passkeys"))

    def rename_passkey(self, passkey_id: int, name: str) -> None:
        self._call("PATCH", "/me/passkeys/{passkey_id}", {"passkey_id": passkey_id}, json={"name": name})

    def delete_passkey(self, passkey_id: int) -> None:
        """Needs :meth:`sign_in`."""
        self._call("DELETE", "/me/passkeys/{passkey_id}", {"passkey_id": passkey_id})

    # ------------------------------------------------------------ preferences
    def preferences(self) -> Preferences:
        """Your display preferences: opacity, line thickness, labels, handles, zoom, autosave..."""
        return one(Preferences, self._call("GET", "/me/preferences"))

    def set_preferences(self, **changes: JsonValue) -> Preferences:
        """Change some preferences and keep the rest, e.g. ``set_preferences(prediction_opacity=0.5)``.

        They scale each project's annotation layout rather than replace it:
        ``annotation_thickness=2`` doubles the line width the project sets.
        """
        return one(Preferences, self._call("PATCH", "/me/preferences", json=changes))

    def reset_preferences(self) -> Preferences:
        return one(Preferences, self._call("DELETE", "/me/preferences"))

    # --------------------------------------------------------------- projects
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
        tasks: Iterable[TaskCreate] | None = None,
        description: str = "",
        files: Iterable[str | Path] | None = None,
        target_fps: float = 5.0,
        up_axis: UpAxis = "auto",
        org: str | None = None,
        progress: Progress = False,
        ocr_language: str | None = None,
    ) -> Project:
        """Create a project; with ``files`` (images, videos, zips, folders, COCO/YOLO files) import them too.

        A preset (``setup_type="Bounding Box"``...) takes ``classes``; ``setup_type="Multi-task"``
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
        if ocr_language is not None:
            body["ocr_language"] = ocr_language
        if files is not None:
            body["upload_id"] = (self.upload(files, progress=progress)).upload_id
        return Project(self, one(ProjectDetail, self._call("POST", "/projects", json=body)).name)

    # ---------------------------------------------------------------- uploads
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
        return self._run(self._staged(sources, upload_id, progress))

    def upload_status(self, upload_id: str) -> UploadStatus:
        """What an upload holds: files assembled, and chunks received of files still arriving."""
        return one(UploadStatus, self._call("GET", "/uploads/{upload_id}", {"upload_id": upload_id}))

    def inspect_upload(self, upload_id: str, *, classes: Iterable[str] = ()) -> AnnotationSummary:
        """The COCO and YOLO files in an upload, the classes they name, how those map onto ``classes``,
        and any annotation files (or entries) that were skipped, with the reason and count per file."""
        params = {"classes": ",".join(classes)}
        return one(
            AnnotationSummary,
            self._call("GET", "/uploads/{upload_id}/annotations", {"upload_id": upload_id}, params=params),
        )

    def discard_upload(self, upload_id: str) -> None:
        self._call("DELETE", "/uploads/{upload_id}", {"upload_id": upload_id})

    # ------------------------------------------------------------------- jobs
    def job(self, job_id: str) -> Job:
        return Job(self, job_id)

    def jobs(self) -> list[Job]:
        """Your jobs still queued or running."""
        found = many(JobStatus, self._call("GET", "/jobs"))
        return [Job(self, status.id) for status in found]

    # ------------------------------------------------------------- workspaces
    def orgs(self) -> list[OrganisationOut]:
        """The workspaces you belong to: your personal one and each organisation, with your role."""
        return many(OrganisationOut, self._call("GET", "/orgs"))

    def create_org(self, name: str) -> OrganisationOut:
        """A new organisation, owned by you; its ``slug`` names it everywhere else."""
        return one(OrganisationOut, self._call("POST", "/orgs", json={"name": name}))

    def members(self, org: str) -> list[MemberOut]:
        return many(MemberOut, self._call("GET", "/orgs/{slug}/members", {"slug": org}))

    def set_member(
        self, org: str, username: str, role: Literal["owner", "editor", "viewer"] | None = None
    ) -> MemberOut:
        """Add an existing account to ``org`` (owners only), or change its role.

        Without ``role`` a member keeps theirs, and someone new joins as an editor.
        """
        body = {"username": username, "role": role}
        return one(MemberOut, self._call("PUT", "/orgs/{slug}/members", {"slug": org}, json=body))

    def remove_member(self, org: str, username: str) -> None:
        self._call("DELETE", "/orgs/{slug}/members/{username}", {"slug": org, "username": username})

    def invite(
        self,
        org: str,
        *,
        email: str | None = None,
        role: Literal["owner", "editor", "viewer"] = "editor",
        expires_in_days: int = 7,
    ) -> InvitationCreated:
        """Invite someone into ``org`` (its slug); without ``email``, make a link anyone holding it may use.

        An address that already has an account joins at once (``member``);
        otherwise the answer carries the ``link`` to pass on, shown once.
        """
        body = {"email": email, "role": role, "expires_in_days": expires_in_days}
        return one(
            InvitationCreated, self._call("POST", "/orgs/{slug}/invitations", {"slug": org}, json=body)
        )

    def invitations(self, org: str) -> list[InvitationOut]:
        return many(InvitationOut, self._call("GET", "/orgs/{slug}/invitations", {"slug": org}))

    def cancel_invitation(self, org: str, invitation_id: int) -> None:
        self._call(
            "DELETE",
            "/orgs/{slug}/invitations/{invitation_id}",
            {"slug": org, "invitation_id": invitation_id},
        )

    def org_logo(self, org: str) -> bytes:
        found = self._call("GET", "/orgs/{slug}/logo", {"slug": org})
        return found if isinstance(found, bytes) else b""

    def set_org_logo(
        self, org: str, image: bytes | str | Path, *, filename: str = "logo.png"
    ) -> OrganisationOut:
        """Upload ``org``'s logo (PNG, JPEG or WebP; owners only)."""
        data = image if isinstance(image, bytes) else self._on_disk(Path(image).read_bytes)
        name = filename if isinstance(image, bytes) else Path(image).name
        return one(
            OrganisationOut,
            self._call("PUT", "/orgs/{slug}/logo", {"slug": org}, files=[("file", (name, data))]),
        )

    def org_webhooks(self, org: str) -> Webhooks:
        """An organisation's own subscriptions, for events in any of its projects (owners only to change)."""
        return Webhooks(self, {"org": org})

    def delete_org_logo(self, org: str) -> OrganisationOut:
        """Back to the generated emblem."""
        return one(OrganisationOut, self._call("DELETE", "/orgs/{slug}/logo", {"slug": org}))

    # ------------------------------------------------------------------ agents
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


class Admin:
    """The admin console, for install administrators: ``client.admin.overview()``.

    Anyone else gets :class:`~visiofirm.errors.AdminRequired` (a subclass of
    ``AuthorizationFailed``) whose ``context["reason"]`` is ``not_admin``,
    ``token_scope`` (the token lacks the ``admin`` scope), ``token_projects`` (it
    is limited to some projects) or ``agents_off``.
    """

    def __init__(self, client: Client) -> None:
        self.client = client

    def settings(self) -> AdminSettings:
        return one(AdminSettings, self.client._call("GET", "/admin/settings"))

    def overview(self, *, days: int = 30, tz: str | None = None) -> Overview:
        """Counts, usage per day, storage per organisation, live jobs, and what needs attention."""
        return one(Overview, self.client._call("GET", "/admin/overview", params={"days": days, "tz": tz}))

    def usage(self, *, days: int = 30, org: str | None = None, tz: str | None = None) -> Usage:
        """Work per day, the days being those of ``tz`` (an IANA name; UTC by default)."""
        params = {"days": days, "org": org, "tz": tz}
        return one(Usage, self.client._call("GET", "/admin/usage", params=params))

    def storage(self) -> Storage:
        return one(Storage, self.client._call("GET", "/admin/storage"))

    def live(self) -> Live:
        return one(Live, self.client._call("GET", "/admin/live"))

    def users(self, search: str | None = None) -> list[AdminUser]:
        return many(AdminUser, self.client._call("GET", "/admin/users", params={"q": search}))

    def orgs(self, *, include_bytes: bool = True) -> list[AdminOrg]:
        """Every organisation, with its members and, unless left out, its size on disk."""
        return many(
            AdminOrg,
            self.client._call("GET", "/admin/orgs", params={"include_bytes": include_bytes}),
        )

    def projects(self) -> list[AdminProject]:
        """Every project's name, organisation, type and size; opening one still needs membership."""
        return many(AdminProject, self.client._call("GET", "/admin/projects"))

    def audit(
        self,
        *,
        days: int | None = None,
        channel: Via | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[AuditOut]:
        params = {"days": days, "channel": channel, "q": search, "limit": limit}
        return many(AuditOut, self.client._call("GET", "/admin/audit", params=params))

    def act(self, user_id: int, action: UserActionName) -> AdminUser:
        """Disable or enable an account, reset its two-step sign-in, change administrators, or sign it out."""
        return one(
            AdminUser,
            self.client._call(
                "POST", "/admin/users/{user_id}", {"user_id": user_id}, json={"action": action}
            ),
        )

    def set_admins(self, user_ids: Iterable[int]) -> list[int]:
        """Choose the install administrators (at least one); returns who they are now."""
        found = self.client._call("PUT", "/admin/settings/admins", json={"user_ids": list(user_ids)})
        admins = found.get("install_admins") if isinstance(found, dict) else None
        return [int(i) for i in admins if isinstance(i, int)] if isinstance(admins, list) else []

    def set_signup(self, mode: SignupMode, *, require_two_factor: bool | None = None) -> AdminSettings:
        """Who may sign up. Two-step sign-in stays required, or not, unless ``require_two_factor`` says."""
        body = {"mode": mode, "require_two_factor": require_two_factor}
        return one(AdminSettings, self.client._call("PUT", "/admin/signup", json=body))

    def set_agents(self, enabled: bool) -> AgentsState:
        """Turn the assistant and MCP on or off for the whole install."""
        return one(AgentsState, self.client._call("PUT", "/admin/settings/agents", json={"enabled": enabled}))

    def set_agents_may_administer(self, allowed: bool) -> AdminSettings:
        """Whether agents may use administrator tools; off by default."""
        return one(
            AdminSettings,
            self.client._call("PUT", "/admin/settings/agents-administer", json={"enabled": allowed}),
        )

    def tokens(self) -> list[AdminToken]:
        """Live tokens with the admin scope; one stops working for the console when its owner stops being an admin."""
        return many(AdminToken, self.client._call("GET", "/admin/tokens"))

    def create_token(self, name: str, *, expires_in_days: int | None = 90) -> TokenCreated:
        """Make yourself a token with the ``admin`` scope, shown this once; needs :meth:`Client.sign_in`."""
        body = {"name": name, "expires_in_days": expires_in_days}
        return one(TokenCreated, self.client._call("POST", "/admin/tokens", json=body))

    def revoke_token(self, token_id: int) -> AdminToken:
        return one(
            AdminToken, self.client._call("DELETE", "/admin/tokens/{token_id}", {"token_id": token_id})
        )

    # -------------------------------------------------------------- incidents
    def incidents(
        self,
        *,
        status: IncidentStatus | None = None,
        source: IncidentSource | None = None,
        since: datetime | None = None,
        search: str | None = None,
        release: str | None = None,
        project: str | None = None,
        limit: int = 200,
    ) -> list[Incident]:
        """Unexpected errors from the server, jobs, agents and browsers, most recently seen first."""
        params = {
            "status": status,
            "source": source,
            "since": since.isoformat() if since else None,
            "q": search,
            "release": release,
            "project": project,
            "limit": limit,
        }
        found = many(Incident, self.client._call("GET", "/admin/incidents", params=params))
        return [incident.bind(self) for incident in found]

    def incident(self, incident_id: str) -> Incident:
        """One incident, with its latest event in ``latest``."""
        path = {"incident_id": incident_id}
        found = self.client._call("GET", "/admin/incidents/{incident_id}", path)
        return one(Incident, found).bind(self)

    def incident_events(self, incident_id: str, *, limit: int = 50) -> list[IncidentEvent]:
        path, params = {"incident_id": incident_id}, {"limit": limit}
        return many(
            IncidentEvent,
            self.client._call("GET", "/admin/incidents/{incident_id}/events", path, params=params),
        )

    def set_incident_status(self, incident_id: str, status: IncidentStatus) -> Incident:
        path, body = {"incident_id": incident_id}, {"status": status}
        found = self.client._call("PATCH", "/admin/incidents/{incident_id}", path, json=body)
        return one(Incident, found).bind(self)

    def incidents_summary(self) -> IncidentSummary:
        """Open incidents, events and people in 24 hours, browser and job errors, the error rate."""
        return one(IncidentSummary, self.client._call("GET", "/admin/incidents/summary"))

    def incident_settings(self) -> IncidentSettings:
        return one(IncidentSettings, self.client._call("GET", "/admin/incidents/settings"))

    def set_incident_settings(
        self, *, retention_days: int | None = None, max_events: int | None = None
    ) -> IncidentSettings:
        """Change how long incidents are kept, and how many events of each; one left out stays."""
        body = {"retention_days": retention_days, "max_events": max_events}
        return one(IncidentSettings, self.client._call("PUT", "/admin/incidents/settings", json=body))

    def github_issue(self, incident_id: str) -> GithubIssue:
        """A redacted bug report: ``title``, ``body`` and a new-issue ``url``."""
        path = {"incident_id": incident_id}
        return one(GithubIssue, self.client._call("GET", "/admin/incidents/{incident_id}/github-issue", path))

    def support_bundle(self, to: str | Path) -> Path:
        """Save the server's redacted support zip (versions, settings, open incidents, logs) to ``to``."""
        return self.client._download("GET", "/admin/support-bundle", {}, to=to)


class Assistant:
    """The in-app assistant from a script: ``client.assistant``. Each account has its own
    conversations and LLM endpoints.

        chat = client.assistant
        talk = chat.start(project="Cars")
        sent = chat.say(talk.id, "How balanced are the classes?")
        reply = chat.messages(talk.id, after=sent.seq, wait=30)

    To run the assistant's tools without a model, use :meth:`Client.call_tool`.
    """

    def __init__(self, client: Client) -> None:
        self.client = client

    def status(self) -> AgentStatus:
        """Whether agents are on, an endpoint is set up and MCP is allowed."""
        return one(AgentStatus, self.client._call("GET", "/agent/status"))

    def usage(self, *, days: int = 30) -> LlmUsage:
        """Your LLM tokens, per model."""
        return one(LlmUsage, self.client._call("GET", "/agent/usage", params={"days": days}))

    # ----------------------------------------------------------- conversations
    def sessions(self) -> list[AgentSession]:
        """Your conversations, latest first, MCP clients' runs included."""
        return many(AgentSession, self.client._call("GET", "/agent/sessions"))

    def session(self, session_id: str) -> AgentSession:
        path = {"session_id": session_id}
        return one(AgentSession, self.client._call("GET", "/agent/sessions/{session_id}", path))

    def start(
        self,
        *,
        project: str | None = None,
        title: str = "",
        channel: AgentChannel = "chat",
        provider_id: int | None = None,
        ref: str | None = None,
    ) -> AgentSession:
        """Open a conversation, about ``project`` when given."""
        body: dict[str, JsonValue] = {
            "project": project,
            "title": title,
            "channel": channel,
            "provider_id": provider_id,
            "ref": ref,
        }
        return one(AgentSession, self.client._call("POST", "/agent/sessions", json=body))

    def delete(self, session_id: str) -> None:
        self.client._call("DELETE", "/agent/sessions/{session_id}", {"session_id": session_id})

    def messages(self, session_id: str, *, after: int = 0, wait: float = 0) -> AgentConversation:
        """The messages numbered above ``after``, with the session's state; ``wait`` holds the
        request up to that many seconds (60 at most) for something new while it is working."""
        found = self.client._call(
            "GET",
            "/agent/sessions/{session_id}/messages",
            {"session_id": session_id},
            params={"after": after, "wait": wait},
            timeout=self.client.timeout + wait,
        )
        return one(AgentConversation, found)

    def say(
        self, session_id: str, text: str, *, provider_id: int | None = None, upload_id: str | None = None
    ) -> AgentMessageSent:
        """Send a message; the reply arrives in :meth:`messages`. ``upload_id`` attaches files
        staged with :meth:`Client.upload`."""
        body: dict[str, JsonValue] = {"text": text, "provider_id": provider_id, "upload_id": upload_id}
        return one(
            AgentMessageSent,
            self.client._call(
                "POST", "/agent/sessions/{session_id}/messages", {"session_id": session_id}, json=body
            ),
        )

    def decide(
        self, session_id: str, tool_call_id: str, *, approve: bool, provider_id: int | None = None
    ) -> None:
        """Approve or refuse the tool call a conversation waits on."""
        body: dict[str, JsonValue] = {
            "tool_call_id": tool_call_id,
            "approve": approve,
            "provider_id": provider_id,
        }
        self.client._call(
            "POST", "/agent/sessions/{session_id}/approvals", {"session_id": session_id}, json=body
        )

    def stop(self, session_id: str) -> bool:
        """Interrupt a working conversation; False when it was not working."""
        path = {"session_id": session_id}
        found = self.client._call("POST", "/agent/sessions/{session_id}/stop", path)
        return one(AgentStopping, found).stopping

    # --------------------------------------------------------------- endpoints
    def providers(self) -> list[AgentProvider]:
        """The LLM endpoints you can chat through."""
        return many(AgentProvider, self.client._call("GET", "/agent/providers"))

    def add_provider(
        self, name: str, base_url: str, model: str, *, api_key: str | None = None, vision: bool = True
    ) -> AgentProvider:
        """Add an OpenAI-compatible endpoint (Ollama, vLLM, OpenRouter...); its key is stored encrypted."""
        body: dict[str, JsonValue] = {
            "name": name,
            "base_url": base_url,
            "model": model,
            "api_key": api_key,
            "vision": vision,
        }
        return one(AgentProvider, self.client._call("POST", "/agent/providers", json=body))

    def update_provider(
        self,
        provider_id: int,
        *,
        name: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        vision: bool | None = None,
    ) -> AgentProvider:
        """Change some of an endpoint; ``api_key=""`` forgets its key."""
        given = {"name": name, "base_url": base_url, "model": model, "api_key": api_key, "vision": vision}
        body: dict[str, JsonValue] = {key: value for key, value in given.items() if value is not None}
        path = {"provider_id": provider_id}
        return one(
            AgentProvider, self.client._call("PATCH", "/agent/providers/{provider_id}", path, json=body)
        )

    def delete_provider(self, provider_id: int) -> None:
        self.client._call("DELETE", "/agent/providers/{provider_id}", {"provider_id": provider_id})

    def provider_models(self, provider_id: int) -> list[str]:
        """The models the endpoint says it serves."""
        path = {"provider_id": provider_id}
        found = self.client._call("GET", "/agent/providers/{provider_id}/models", path)
        return [str(model) for model in found] if isinstance(found, list) else []

    def test_provider(self, provider_id: int) -> AgentProviderTest:
        """Ask the endpoint for one word."""
        path = {"provider_id": provider_id}
        return one(AgentProviderTest, self.client._call("POST", "/agent/providers/{provider_id}/test", path))

    # --------------------------------------------------------------- MCP setup
    def mcp(self) -> McpStatus:
        """The MCP server: whether it is installed and allowed, and which agents are connected."""
        return one(McpStatus, self.client._call("GET", "/agent/mcp"))

    def set_mcp(self, enabled: bool) -> bool:
        """Let your MCP clients in, or shut them out at once; needs :meth:`Client.sign_in`."""
        return one(McpSwitched, self.client._call("PUT", "/agent/mcp", json={"enabled": enabled})).enabled

    def install_mcp_server(self) -> McpInstalled:
        """Install visiofirm-mcp beside the server: administrators, from the server's own machine."""
        return one(McpInstalled, self.client._call("POST", "/agent/mcp/server", timeout=600))

    def connect_mcp(self, clients: Iterable[str], *, project: str | None = None) -> list[McpConnected]:
        """Register visiofirm-mcp with agents on the server's own machine, each with its own token;
        needs :meth:`Client.sign_in`."""
        body: dict[str, JsonValue] = {"clients": list(clients), "project": project}
        return many(McpConnected, self.client._call("POST", "/agent/mcp/clients", json=body, timeout=600))

    def disconnect_mcp(self, client_id: str) -> McpDisconnected:
        """Remove visiofirm-mcp from an agent and revoke its tokens."""
        found = self.client._call("DELETE", "/agent/mcp/clients/{client_id}", {"client_id": client_id})
        return one(McpDisconnected, found)

    def mcp_snippets(
        self, *, project: str | None = None, remote_url: str | None = None, token_name: str = "MCP"
    ) -> McpSnippetsOut:
        """What to paste into each agent, with a new access token filled in; needs :meth:`Client.sign_in`."""
        body: dict[str, JsonValue] = {"project": project, "remote_url": remote_url, "token_name": token_name}
        return one(McpSnippetsOut, self.client._call("POST", "/agent/mcp/snippets", json=body))


class Project:
    """A project on the server: ``client.project("Cars")``. Methods map onto its API endpoints."""

    def __init__(self, client: Client, name: str) -> None:
        self.client = client
        self.name = name

    def __repr__(self) -> str:
        return f"Project({self.name!r})"

    def _path(self, **more: str | int) -> dict[str, str | int]:
        return {"name": self.name, **more}

    def _job(self, found: JsonValue | bytes) -> Job:
        return Job(self.client, one(JobStatus, found).id)

    # ---------------------------------------------------------------- reading
    def detail(self) -> ProjectDetail:
        return one(ProjectDetail, self.client._call("GET", "/projects/{name}", self._path()))

    def statistics(self) -> ProjectStatisticsOut:
        return one(
            ProjectStatisticsOut, self.client._call("GET", "/projects/{name}/statistics", self._path())
        )

    def class_balance(self, *, task: str | None = None) -> ClassBalance:
        """Per class: annotations, images, share, sizes (COCO small/medium/large), whether it is
        under-represented, and for video frames and tracks; plus the imbalance ratio and suggestions."""
        return one(
            ClassBalance,
            self.client._call("GET", "/projects/{name}/class-balance", self._path(), params={"task": task}),
        )

    @property
    def tasks(self) -> Tasks:
        """The project's tasks: ``project.tasks.list()``, ``project.tasks.add("signs", "polygon", ...)``."""
        return Tasks(self)

    def classes(self, *, task: str | None = None) -> list[str]:
        """A task's classes; the first task's when ``task`` is omitted."""
        found = self.client._call("GET", "/projects/{name}/classes", self._path(), params={"task": task})
        return [str(c) for c in found] if isinstance(found, list) else []

    def class_schema(
        self,
        class_name: str,
        attributes: Iterable[JsonValue | Mapping[str, JsonValue]] | Mapping[str, JsonValue] | None = None,
        *,
        skeleton: JsonValue | None | Unset = UNSET,
        hotkey: str | None | Unset = UNSET,
        task: str | None = None,
    ) -> ClassSchemaOut:
        """A class's attribute schema, skeleton template and key.

        With none of them given it reads them. Passing ``attributes=[...]``
        replaces the list (``[]`` clears it); passing ``skeleton="coco17"``,
        an object or ``None`` sets or clears the keypoint template;
        ``hotkey="c"`` (or ``"shift+3"``, or ``None``) the key that picks the
        class in the editors. Omitted fields keep their value.
        """
        if isinstance(attributes, Mapping) and ("attributes" in attributes or "skeleton" in attributes):
            if isinstance(skeleton, Unset) and "skeleton" in attributes:
                skeleton = attributes["skeleton"]
            attributes = attributes.get("attributes")  # type: ignore[assignment]
        path = self._path(class_name=class_name)
        params = {"task": task}
        if attributes is None and isinstance(skeleton, Unset) and isinstance(hotkey, Unset):
            return one(
                ClassSchemaOut,
                self.client._call("GET", "/projects/{name}/classes/{class_name}/schema", path, params=params),
            )
        body = class_schema_body(attributes, skeleton, UNSET)
        if not isinstance(hotkey, Unset):
            body["hotkey"] = hotkey
        return one(
            ClassSchemaOut,
            self.client._call(
                "PUT", "/projects/{name}/classes/{class_name}/schema", path, params=params, json=body
            ),
        )

    def add_classes(self, classes: Iterable[str], *, task: str | None = None) -> ClassesResult:
        body = {"classes": list(classes)}
        return one(
            ClassesResult,
            self.client._call(
                "POST", "/projects/{name}/classes", self._path(), params={"task": task}, json=body
            ),
        )

    def rename_class(
        self, name: str, new_name: str, *, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Rename a class and relabel everything carrying it."""
        return one(
            ClassChange,
            self.client._call(
                "POST",
                "/projects/{name}/classes/{class_name}/rename",
                self._path(class_name=name),
                params={"task": task},
                json={"new_name": new_name, "dry_run": dry_run},
            ),
        )

    def merge_classes(
        self, sources: Iterable[str], target: str, *, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Fold ``sources`` into ``target`` ("van" -> "car"), across every annotation."""
        body = {"sources": list(sources), "target": target, "dry_run": dry_run}
        return one(
            ClassChange,
            self.client._call(
                "POST", "/projects/{name}/classes/merge", self._path(), params={"task": task}, json=body
            ),
        )

    def delete_class(
        self, name: str, *, delete_annotations: bool = False, dry_run: bool = False, task: str | None = None
    ) -> ClassChange:
        """Remove a class; refused while annotations use it, unless ``delete_annotations``."""
        params = {"delete_annotations": delete_annotations, "dry_run": dry_run, "task": task}
        return one(
            ClassChange,
            self.client._call(
                "DELETE", "/projects/{name}/classes/{class_name}", self._path(class_name=name), params=params
            ),
        )

    def reorder_classes(self, classes: Iterable[str], *, task: str | None = None) -> list[str]:
        """Every class, in the order that numbers them in a YOLO export."""
        found = self.client._call(
            "PUT",
            "/projects/{name}/classes",
            self._path(),
            params={"task": task},
            json={"classes": list(classes)},
        )
        return [str(c) for c in found] if isinstance(found, list) else []

    def guide(self) -> str:
        """The labelling guide: class definitions and edge cases."""
        return (self.guide_status()).guide

    def guide_status(self) -> GuideOut:
        """The guide with its version, and whether you acknowledged that version."""
        return one(GuideOut, self.client._call("GET", "/projects/{name}/guide", self._path()))

    def acknowledge_guide(self, version: int | None = None) -> GuideOut:
        """Record that you read the guide. Given the ``version`` you read, it is refused
        (:class:`~visiofirm.errors.Conflict`) when the guide changed since."""
        found = self.client._call(
            "POST", "/projects/{name}/guide/ack", self._path(), json={"version": version}
        )
        return one(GuideOut, found)

    def set_guide(self, guide: str) -> str:
        found = self.client._call("PUT", "/projects/{name}/guide", self._path(), json={"guide": guide})
        return one(GuideOut, found).guide

    # ---------------------------------------------------------------- images
    def images(
        self,
        where: Where | None = None,
        *,
        order: Order = "id",
        columns: Iterable[str] | None = None,
        annotated: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
        page_size: int = PAGE_SIZE,
    ) -> Page[Image]:
        """The project's images, fetched lazily a page at a time as you iterate.

        ``where`` narrows them like the image browser's filters
        (``{"status": "done", "has_class": "car"}``); ``order`` is ``id``
        (upload order) or ``name``, reversed with a leading ``-``. ``len()``
        counts on the server; ``.first()`` and ``.list(n)`` fetch only what
        they return.
        """
        filters = where_of(where, annotated)
        if columns is not None:
            filters["columns"] = ",".join(columns)

        def fetch(after: str | None, skip: int, size: int) -> tuple[list[Image], str | None]:
            params = {**filters, "order": order, "after": after, "offset": skip, "limit": size}
            found = self.client._call("GET", "/projects/{name}/images/page", self._path(), params=params)
            page = ImagePage.model_validate(found, extra="allow")
            return [image.bind(self) for image in page.items], page.next_cursor

        def count() -> int:
            found = self.image_counts(where, annotated=annotated)
            return found.matching

        return Page(
            fetch,
            count,
            limit=limit or None,  # 1.6 spelled "all of them" limit=0
            offset=offset,
            size=page_size,
        )

    def image_counts(self, where: Where | None = None, *, annotated: bool | None = None) -> ImageCountsOut:
        """Totals by status, and how many images ``where`` matches."""
        params = where_of(where, annotated)
        return one(
            ImageCountsOut,
            self.client._call("GET", "/projects/{name}/images/counts", self._path(), params=params),
        )

    def image_position(self, filename: str, where: Where | None = None, *, order: Order = "id") -> int | None:
        """Where an image stands, from 0, among those ``where`` matches in ``order``; None if it is not one."""
        params = {**where_of(where, None), "filename": filename, "order": order}
        found = self.client._call("GET", "/projects/{name}/images/position", self._path(), params=params)
        return one(ImagePosition, found).index

    def grid_view(self) -> GridView:
        """Your own layout of this project's image browser: columns, cards per row, filter and sort."""
        return one(GridView, self.client._call("GET", "/projects/{name}/grid-view", self._path()))

    def set_grid_view(
        self,
        *,
        columns: Iterable[str] | Unset = UNSET,
        per_row: int | None | Unset = UNSET,
        filter: Mapping[str, JsonValue] | None | Unset = UNSET,
        sort: str | None | Unset = UNSET,
    ) -> GridView:
        """Change your layout of the image browser; what is left out stays, ``[]`` or ``None`` is the default."""
        body: dict[str, JsonValue] = {}
        if not isinstance(columns, Unset):
            body["columns"] = list(columns)
        if not isinstance(per_row, Unset):
            body["per_row"] = per_row
        if not isinstance(filter, Unset):
            body["filter"] = dict(filter) if filter is not None else None
        if not isinstance(sort, Unset):
            body["sort"] = sort
        return one(GridView, self.client._call("PUT", "/projects/{name}/grid-view", self._path(), json=body))

    def log_time(self, filename: str, seconds: float) -> TimeRecorded:
        """Report active seconds spent on one image visit; idle gaps above a minute are left out."""
        return one(
            TimeRecorded,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/time",
                self._path(filename=filename),
                json={"seconds": seconds},
            ),
        )

    def bulk(
        self,
        action: str,
        *,
        images: Iterable[str] | None = None,
        filter: Mapping[str, JsonValue] | None = None,
        **params: JsonValue,
    ) -> Job:
        """Start a background job over selected ``images`` or every image the structured ``filter`` matches.

        ``action`` is assign, status, accept_predictions, discard_predictions, split, tag, flag,
        export or delete; the action's arguments are keywords: ``to``, ``kind``, ``split_evenly``,
        ``stage``, ``min_confidence``, ``split``, ``field``, ``value``, ``mode``, ``reason``,
        ``format``... Returns the job; ``job.wait(progress=True)`` returns its final status.
        """
        body = bulk_body(action, images=images, filter_spec=filter, params=params)
        return self._job(self.client._call("POST", "/projects/{name}/images/bulk", self._path(), json=body))

    def analytics(
        self,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        days: int = 30,
        tz: str | None = None,
        format: Literal["json", "csv"] = "json",
    ) -> ProjectAnalytics | str:
        """Per person and per day: images, objects, time per image, accept/reject rates, agreement,
        accuracy and throughput. ``format="csv"`` returns the CSV text. ``tz`` is the time zone
        of the days (an IANA name, UTC by default)."""
        params = {"from": from_date, "to": to_date, "days": days, "tz": tz, "format": format}
        found = self.client._call("GET", "/projects/{name}/analytics", self._path(), params=params)
        if format == "csv":
            return found.decode() if isinstance(found, bytes) else str(found or "")
        return one(ProjectAnalytics, found)

    def sample(self, n: int, *, where: Where | None = None, seed: int | None = None) -> list[Image]:
        """``n`` images drawn at random from those ``where`` matches; the same ``seed`` draws the same ones."""
        params = {**where_of(where, None), "random": n, "seed": seed}
        found = self.client._call("GET", "/projects/{name}/images", self._path(), params=params)
        return [image.bind(self) for image in many(Image, found)]

    def videos(self) -> list[Video]:
        """The project's videos. Item fields, events and metadata belong to a video, not to its
        frames: ``video.respond(values=...)``, ``video.set_meta(...)``."""
        found = self.client._call("GET", "/projects/{name}/videos", self._path())
        return [video.bind(self) for video in many(Video, found)]

    def video_frames(self, video_id: int) -> list[FrameOut]:
        """Every registered frame of a video: number, timestamp, and whether it is a sampled frame."""
        found = self.client._call(
            "GET", "/projects/{name}/videos/{video_id}/frames", self._path(video_id=video_id)
        )
        return many(FrameOut, found)

    def video_annotations(self, video_id: int, *, task: str | None = None) -> Frames:
        """Every frame that has something on it, by frame number: ``annotations`` (keyframes a
        person drew) and ``predictions`` (tracked boxes carry origin ``tracker:<method>``)."""
        found = self.client._call(
            "GET",
            "/projects/{name}/videos/{video_id}/annotations",
            self._path(video_id=video_id),
            params={"task": task},
        )
        frames = found if isinstance(found, dict) else {}
        return Frames({int(number): one(FrameAnnotations, group) for number, group in frames.items()})

    def save_frame_annotations(
        self,
        video_id: int,
        frame_number: int,
        annotations: Sequence[AnnotationInput],
        *,
        mark_reviewed: bool = True,
        draft: bool = False,
        task: str | None = None,
    ) -> SaveResult:
        """Replace one frame's annotations, e.g. to correct a tracked box; that frame becomes a keyframe,
        unless it is a ``draft``."""
        return one(
            SaveResult,
            self.client._call(
                "PUT",
                "/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations",
                self._path(video_id=video_id, frame_number=frame_number),
                params={"task": task},
                json={
                    "annotations": [annotation_json(a) for a in annotations],
                    "mark_reviewed": mark_reviewed,
                    "draft": draft,
                },
            ),
        )

    def track(
        self,
        video_id: int,
        *,
        start_frame: int,
        end_frame: int,
        annotations: Sequence[AnnotationInput],
        method: Literal["cv2", "interpolate", "sam2", "flow", "pose"] = "cv2",
        kind: Literal["shape", "keypoints"] = "shape",
        tracker_type: str = "csrt",
        use_keyframes: bool = False,
        output_type: Literal["bbox", "mask"] = "bbox",
        sam_model: str = "facebook/sam2.1-hiera-tiny",
        pose_model: str = "yolo26n-pose.pt",
        device: str = "auto",
        bbox_padding_px: int = 0,
    ) -> Job:
        """Track objects across ``start_frame``..``end_frame`` and return the job.

        Each annotation is a keyframe box with ``label``, ``bbox`` and ``keyframe_frame``
        (the frame it was drawn on), or a :class:`Keypoints` with ``kind="keypoints"``.
        ``interpolate`` blends boxes or joints between keyframes; ``cv2`` follows boxes
        with an OpenCV tracker (see :meth:`Client.tracking_options`); ``sam2`` with
        SAM 2.1; for keypoints, ``flow`` follows joints with Lucas-Kanade optical flow
        and ``pose`` runs a YOLO-pose model. Results land as predictions.
        """
        body: dict[str, JsonValue] = {
            "method": method,
            "kind": kind,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "annotations": [annotation_json(a) for a in annotations],
            "tracker_type": tracker_type,
            "use_keyframes": use_keyframes,
            "output_type": output_type,
            "sam_model": sam_model,
            "pose_model": pose_model,
            "device": device,
            "bbox_padding_px": bbox_padding_px,
        }
        return self._job(
            self.client._call(
                "POST",
                "/projects/{name}/videos/{video_id}/tracking",
                self._path(video_id=video_id),
                json=body,
            )
        )

    def track_keypoints(
        self,
        video_id: int,
        *,
        start_frame: int,
        end_frame: int,
        annotations: Sequence[AnnotationInput],
        method: Literal["interpolate", "flow", "pose"] = "flow",
        pose_model: str = "yolo26n-pose.pt",
        device: str = "auto",
    ) -> Job:
        """Track skeleton joints with interpolation, optical flow or a pose model."""
        return self.track(
            video_id,
            start_frame=start_frame,
            end_frame=end_frame,
            annotations=annotations,
            method=method,
            kind="keypoints",
            pose_model=pose_model,
            device=device,
        )

    def tracks(self, video_id: int) -> list[Track]:
        """A video's persistent tracks: id, label and per-track attributes."""
        found = self.client._call(
            "GET", "/projects/{name}/videos/{video_id}/tracks", self._path(video_id=video_id)
        )
        return [track.bind(self) for track in many(Track, found)]

    def create_track(
        self, video_id: int, label: str, *, attributes: Mapping[str, JsonValue] | None = None
    ) -> Track:
        """Start a persistent track on a video for one class."""
        body = TrackCreate(label=label, attributes=dict(attributes) if attributes is not None else None)
        found = self.client._call(
            "POST",
            "/projects/{name}/videos/{video_id}/tracks",
            self._path(video_id=video_id),
            json=body.model_dump(mode="json", exclude_none=True),
        )
        return one(Track, found).bind(self)

    def update_track(
        self,
        track_id: int,
        *,
        label: str | None = None,
        attributes: Mapping[str, JsonValue] | None = None,
        task: str | None = None,
    ) -> Track:
        """Change a track's label and/or its per-track attribute values."""
        payload: dict[str, object] = {}
        if label is not None:
            payload["label"] = label
        if attributes is not None:
            payload["attributes"] = dict(attributes)
        body = TrackUpdate.model_validate(payload).model_dump(mode="json", exclude_unset=True)
        found = self.client._call(
            "PATCH",
            "/projects/{name}/tracks/{track_id}",
            self._path(track_id=track_id),
            params={"task": task},
            json=body,
        )
        return one(Track, found).bind(self)

    def set_track_attribute(
        self,
        track_id: int,
        key: str,
        value: JsonValue = None,
        *,
        from_frame: int | None = None,
        until: Literal["next", "end", "frame"] = "next",
        task: str | None = None,
    ) -> TrackAttributeOut:
        """Set one attribute on a track; per-frame ones need ``from_frame`` and ``until``."""
        body: dict[str, JsonValue] = {"key": key, "value": value, "until": until}
        if from_frame is not None:
            body["from_frame"] = from_frame
        found = self.client._call(
            "PATCH",
            "/projects/{name}/tracks/{track_id}/attributes",
            self._path(track_id=track_id),
            params={"task": task},
            json=body,
        )
        return one(TrackAttributeOut, found)

    def annotations(
        self, filename: str, *, ref: str | None = None, task: str | None = None
    ) -> AnnotationPage:
        """Human annotations and model predictions for one image: every task's, or ``task``'s only;
        ``ref`` reads a tag, branch or commit."""
        return one(
            AnnotationPage,
            self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/annotations",
                self._path(filename=filename),
                params={"ref": ref, "task": task},
            ),
        )

    def render(
        self,
        filename: str,
        *,
        overlay: str = "both",
        max_side: int = 1024,
        crop: Sequence[float] | None = None,
        numbered: bool = True,
        ref: str | None = None,
    ) -> bytes:
        """The image as JPEG with its annotations drawn and numbered, as an agent sees it.
        ``crop`` is ``(x, y, width, height)``; ``ref`` draws a branch, tag or commit."""
        params = {
            "overlay": overlay,
            "max_side": max_side,
            "crop": ",".join(map(str, crop)) if crop else None,
            "numbered": numbered,
            "ref": ref,
        }
        found = self.client._call(
            "GET", "/projects/{name}/images/{filename}/render", self._path(filename=filename), params=params
        )
        return found if isinstance(found, bytes) else b""

    def thumbnail(self, filename: str) -> bytes:
        """The image's small WebP preview, at most 256 pixels a side; one empty pixel while a 3D scene is converted."""
        found = self.client._call(
            "GET", "/projects/{name}/images/{filename}/thumbnail", self._path(filename=filename)
        )
        return found if isinstance(found, bytes) else b""

    def download_images(
        self, to: str | Path, *, images: Iterable[str] | None = None, progress: Progress = False
    ) -> Path:
        """The original image files as one zip at ``to``: ``images``, or every image."""
        names = list(images) if images is not None else [image.filename for image in self.images()]
        if not names:
            raise ValidationFailed("The project has no images to download", project=self.name)
        return self.client._download(
            "POST",
            "/projects/{name}/images/archive",
            self._path(),
            to=to,
            json={"images": names},
            progress=progress,
        )

    # ---------------------------------------------------------------- writing
    def upload(self, source: str | Path, *, batch_size: int = 25, progress: Progress = False) -> Uploaded:
        """Upload a single image, or every image in a directory tree.

        Images whose name the project already has are counted in ``rejected``
        and left as they are. For videos, archives, annotation files, or a
        large set to resume if it is cut off, use :meth:`import_files`.
        """
        files = self.client._on_disk(lambda: images_under(Path(source)))
        added = rejected = 0
        with progress_of(progress, len(files), "images", unit="image") as advance:
            for batch in chunked(files, batch_size):
                files_of_batch = self.client._on_disk(lambda batch=batch: opened("files", batch))
                try:
                    result = one(
                        UploadResult,
                        self.client._call(
                            "POST", "/projects/{name}/images", self._path(), files=files_of_batch
                        ),
                    )
                finally:
                    close_all(files_of_batch)
                added += result.added
                rejected += len(result.rejected)
                advance(len(batch))
        return Uploaded(added=added, rejected=rejected, total=len(files))

    def import_upload(
        self, upload_id: str, *, target_fps: float = 5.0, up_axis: UpAxis = "auto"
    ) -> ImportResult:
        """Add what :meth:`Client.upload` staged: media, archives, and annotation files for them."""
        body = {"upload_id": upload_id, "target_fps": target_fps, "up_axis": up_axis}
        return one(
            ImportResult, self.client._call("POST", "/projects/{name}/imports", self._path(), json=body)
        )

    def import_files(
        self,
        sources: Iterable[str | Path],
        *,
        target_fps: float = 5.0,
        up_axis: UpAxis = "auto",
        upload_id: str | None = None,
        progress: Progress = False,
    ) -> ImportResult:
        """Upload and import files or folders: images, videos, zips, COCO/YOLO annotations.

        Chunked and resumable: pass the ``upload_id`` an interrupted run
        printed (``Staged.upload_id``) to send only what is missing.
        """
        staged = self.client.upload(sources, upload_id=upload_id, progress=progress)
        return self.import_upload(staged.upload_id, target_fps=target_fps, up_axis=up_axis)

    def save_annotations(
        self,
        filename: str,
        annotations: Sequence[AnnotationInput],
        *,
        mark_reviewed: bool = True,
        draft: bool = False,
        if_match: str | None = None,
        task: str | None = None,
        ref: str | None = None,
    ) -> SaveResult:
        """Replace everything on one image, or with ``task`` that task's only; ``if_match`` (an ETag
        you read) refuses it if someone changed it since. An annotation may name its own ``task``.
        ``draft`` keeps work in progress: the image stays unreviewed and items with a confidence
        stay proposals. ``ref`` writes to that branch instead of main."""
        return one(
            SaveResult,
            self.client._call(
                "PUT",
                "/projects/{name}/images/{filename}/annotations",
                self._path(filename=filename),
                params={"task": task, "ref": ref},
                json={
                    "annotations": [annotation_json(a) for a in annotations],
                    "mark_reviewed": mark_reviewed,
                    "draft": draft,
                },
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def save_predictions(
        self,
        filename: str,
        predictions: Sequence[AnnotationInput],
        *,
        replace: bool = True,
        task: str | None = None,
        run_id: str | None = None,
        origin: str | None = None,
        if_match: str | None = None,
    ) -> SaveResult:
        """Proposals for a person to review; human annotations are never touched. With ``task``,
        they are that task's, and only its earlier predictions are replaced. Without ``run_id``
        a new prediction run is recorded. ``origin`` names who proposed them, e.g. ``model:mine``."""
        body = {
            "predictions": [annotation_json(p) for p in predictions],
            "replace": replace,
            "run_id": run_id,
            "origin": origin,
        }
        return one(
            SaveResult,
            self.client._call(
                "PUT",
                "/projects/{name}/images/{filename}/predictions",
                self._path(filename=filename),
                params={"task": task},
                json=body,
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def batch(self, *, size: int = 100, mark_reviewed: bool = True, origin: str | None = None) -> Batch:
        """Buffer annotation writes and send them ``size`` images per request::

        with project.batch() as batch:
            for name, boxes in detections.items():
                batch.predict(name, *boxes)
        """
        return Batch(self, size=size, mark_reviewed=mark_reviewed, origin=origin)

    def save_batch(
        self,
        *,
        annotations: Mapping[str, Sequence[AnnotationInput]] | None = None,
        predictions: Mapping[str, Sequence[AnnotationInput]] | None = None,
        mark_reviewed: bool = True,
        origin: str | None = None,
        task: str | None = None,
        draft: bool = False,
        if_match: Mapping[str, str] | None = None,
        ref: str | None = None,
    ) -> BatchSaved:
        """Several images in one request: each image's annotations, or predictions, replaced by those given.

        ``draft`` and ``ref`` are those of :meth:`save_annotations`; ``if_match``
        gives the ETag each image was read with, and one changed since refuses them all.
        """

        def by_image(given: Mapping[str, Sequence[AnnotationInput]] | None) -> dict[str, JsonValue]:
            return {image: [annotation_json(a) for a in items] for image, items in (given or {}).items()}

        body: dict[str, JsonValue] = {
            "annotations": by_image(annotations),
            "predictions": by_image(predictions),
            "mark_reviewed": mark_reviewed,
            "origin": origin,
            "draft": draft,
            "if_match": dict(if_match or {}),
            "ref": ref,
        }
        return one(
            BatchSaved,
            self.client._call(
                "POST", "/projects/{name}/annotations/batch", self._path(), params={"task": task}, json=body
            ),
        )

    def label_map(self, filename: str, *, predictions: bool = False) -> bytes:
        """A Semantic Segmentation image's label map as an indexed PNG: index ``i + 1`` is
        ``classes[i]``, 0 unlabelled; ``predictions`` for the model's instead."""
        found = self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/mask",
            self._path(filename=filename),
            params={"predictions": predictions},
        )
        return found if isinstance(found, bytes) else b""

    def set_label_map(
        self, filename: str, png: bytes | str | Path, *, draft: bool = False, if_match: str | None = None
    ) -> SaveResult:
        """Replace a Semantic Segmentation image's annotations with a label PNG (indexed or
        greyscale, the image's size; 0 and 255 unlabelled). ``draft`` keeps it unreviewed."""
        data = png if isinstance(png, bytes) else self.client._on_disk(Path(png).read_bytes)
        return one(
            SaveResult,
            self.client._call(
                "PUT",
                "/projects/{name}/images/{filename}/mask",
                self._path(filename=filename),
                files=[("file", ("labels.png", data, "image/png"))],
                params={"draft": draft},
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def delete_annotations(
        self,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
        image: str | None = None,
        video_id: int | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        predictions: bool | None = None,
        mine_only: bool = False,
    ) -> BulkChange | Deleted:
        """Delete annotations matching every filter given (``kind``: predictions, annotations or all;
        ``origin`` takes a ``*``).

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
            return one(
                Deleted,
                self.client._call(
                    "DELETE",
                    "/projects/{name}/annotations",
                    self._path(),
                    params={**legacy, "task": task, "dry_run": dry_run},
                ),
            )
        body = scope(
            images, annotation_ids, classes, kind=kind, origin=origin, run_id=run_id, dry_run=dry_run
        )
        return one(
            BulkChange,
            self.client._call(
                "POST", "/projects/{name}/annotations/delete", self._path(), params={"task": task}, json=body
            ),
        )

    def relabel(
        self,
        to: str,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> BulkChange:
        """Give matching annotations the class ``to``, e.g. ``relabel("car", classes=["van"])``."""
        body = {
            **scope(
                images, annotation_ids, classes, kind=kind, origin=origin, run_id=run_id, dry_run=dry_run
            ),
            "to": to,
        }
        return one(
            BulkChange,
            self.client._call(
                "POST", "/projects/{name}/annotations/relabel", self._path(), params={"task": task}, json=body
            ),
        )

    def update_annotation(
        self, annotation_id: int, *, if_match: str | None = None, **changes: JsonValue
    ) -> AnnotationOut:
        """Relabel or move one annotation or prediction: ``label``, ``bbox``, ``rotation``, ``segmentation``, ``box3d``."""
        return one(
            AnnotationOut,
            self.client._call(
                "PATCH",
                "/projects/{name}/annotations/{annotation_id}",
                self._path(annotation_id=annotation_id),
                json=changes,
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def delete_annotation(self, annotation_id: int, *, if_match: str | None = None) -> AnnotationOut:
        return one(
            AnnotationOut,
            self.client._call(
                "DELETE",
                "/projects/{name}/annotations/{annotation_id}",
                self._path(annotation_id=annotation_id),
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def delete_images(self, filenames: Iterable[str], *, dry_run: bool = False) -> Deleted:
        """Delete images with their annotations, for good; ``dry_run`` counts them."""
        body = {"images": list(filenames), "dry_run": dry_run}
        return one(Deleted, self.client._call("DELETE", "/projects/{name}/images", self._path(), json=body))

    # ---------------------------------------------------------------- export
    @overload
    def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: None = None,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        progress: Progress = False,
    ) -> bytes: ...
    @overload
    def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: str | Path,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        progress: Progress = False,
    ) -> Path: ...
    def export(
        self,
        fmt: str | None = None,
        /,
        *,
        to: str | Path | None = None,
        format: str = "YOLO",
        tasks: Mapping[str, str] | None = None,
        ref: str | None = None,
        images: Iterable[str] | None = None,
        videos: Iterable[str] | None = None,
        splits: Mapping[str, float] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        progress: Progress = False,
    ) -> bytes | Path:
        """The dataset as a zip archive: ``export("coco", to="cars.zip")`` streams it to disk and returns the path.

        The format is YOLO, COCO, PASCAL_VOC, CSV, MASK..., for every task (a
        folder each when there are several), or VISIOFIRM_JSONL / VISIOFIRM_PARQUET
        for every task in one file; ``tasks`` exports only those tasks,
        each its own way, e.g. ``{"objects": "COCO", "weather": "CSV"}``. ``ref``
        exports a tag, branch or commit instead of the live annotations;
        ``images`` narrows it; ``splits`` divides it, e.g. ``{"train": 80, "val": 20}``.
        Without ``to`` the archive comes back as bytes, in memory.
        """
        body = export_body(
            fmt or format,
            tasks=tasks,
            ref=ref,
            images=images,
            videos=videos,
            splits=splits,
            extract_frames=extract_frames,
            semantic=semantic,
        )
        if to is not None:
            return self.client._download(
                "POST", "/projects/{name}/exports", self._path(), to=to, json=body, progress=progress
            )
        found = self.client._call("POST", "/projects/{name}/exports", self._path(), json=body)
        return found if isinstance(found, bytes) else b""

    # ------------------------------------------------ several annotators
    def annotation_sets(self, filename: str) -> AnnotationSets:
        """Who annotated the image on their own, and each pass's state. In blind mode a
        pass is ``hidden`` from you until you submit your own."""
        return one(
            AnnotationSets,
            self.client._call(
                "GET", "/projects/{name}/images/{filename}/sets", self._path(filename=filename)
            ),
        )

    def history(self, filename: str, *, limit: int = 50) -> list[SavedAnnotation]:
        """The image's saves, newest first: who saved, submitted, approved or returned which annotation."""
        found = self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/history",
            self._path(filename=filename),
            params={"limit": limit},
        )
        return one(ImageHistory, found).saves

    def start_annotation_set(self, filename: str, *, start: str = "blank") -> AnnotationSetOut:
        """Start your own pass on an image: ``blank``, from the ``predictions`` or from the ``final`` one."""
        return one(
            AnnotationSetOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/sets",
                self._path(filename=filename),
                json={"start": start},
            ),
        )

    def annotation_set(self, set_id: int) -> AnnotationSetPage:
        """One pass and its objects."""
        return one(
            AnnotationSetPage,
            self.client._call("GET", "/projects/{name}/sets/{set_id}/annotations", self._path(set_id=set_id)),
        )

    def save_annotation_set(
        self, set_id: int, annotations: Sequence[AnnotationInput], *, submit: bool = False
    ) -> AnnotationSetOut:
        """Replace your pass's objects; ``submit`` marks it done, so it counts in the agreement."""
        body = {"annotations": [annotation_json(a) for a in annotations], "submit": submit}
        return one(
            AnnotationSetOut,
            self.client._call(
                "PUT", "/projects/{name}/sets/{set_id}/annotations", self._path(set_id=set_id), json=body
            ),
        )

    def delete_annotation_set(self, set_id: int) -> None:
        self.client._call("DELETE", "/projects/{name}/sets/{set_id}", self._path(set_id=set_id))

    def compare(self, filename: str, *, ai: bool = False, run_id: str | None = None) -> Comparison:
        """The submitted passes matched object by object, with the image's agreement;
        ``ai`` counts the predictions as one more participant, ``run_id`` picks one run."""
        return one(
            Comparison,
            self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/compare",
                self._path(filename=filename),
                params={"ai": ai, "run_id": run_id},
            ),
        )

    # --------------------------------------------------------------- comments
    def comments(
        self,
        filename: str | None = None,
        *,
        unresolved: bool = False,
        mentions_me: bool = False,
        issues: bool = False,
    ) -> list[CommentOut]:
        """One image's comments, or the project's: ``unresolved`` ones, those that @mention you,
        or only the ``issues``."""
        if filename is not None:
            return many(
                CommentOut,
                self.client._call(
                    "GET", "/projects/{name}/images/{filename}/comments", self._path(filename=filename)
                ),
            )
        params = {
            "unresolved": unresolved,
            "mentions": "me" if mentions_me else None,
            "kind": "issue" if issues else None,
        }
        return many(
            CommentOut,
            self.client._call("GET", "/projects/{name}/comments", self._path(), params=params),
        )

    def comment(
        self,
        filename: str,
        body: str,
        *,
        parent_id: int | None = None,
        issue: IssueCategory | None = None,
        at: tuple[float, float] | None = None,
    ) -> CommentOut:
        """Comment on an image, or reply in a thread; ``@username`` asks a member. ``issue``
        files it as an issue under that category, and ``at`` pins it to a point, in pixels."""
        body_json: dict[str, JsonValue] = {"body": body, "parent_id": parent_id}
        if issue is not None:
            body_json.update(kind="issue", category=issue)
        if at is not None:
            body_json.update(x=at[0], y=at[1])
        return one(
            CommentOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/comments",
                self._path(filename=filename),
                json=body_json,
            ),
        )

    def resolve_comment(self, comment_id: int, *, resolved: bool = True) -> CommentOut:
        """Resolve a thread, or reopen it with ``resolved=False``."""
        return self.edit_comment(comment_id, resolved=resolved)

    def edit_comment(
        self, comment_id: int, *, body: str | None = None, resolved: bool | None = None
    ) -> CommentOut:
        """Change your comment's text, or resolve or reopen its thread."""
        changes = {k: v for k, v in (("body", body), ("resolved", resolved)) if v is not None}
        return one(
            CommentOut,
            self.client._call(
                "PATCH",
                "/projects/{name}/comments/{comment_id}",
                self._path(comment_id=comment_id),
                json=changes,
            ),
        )

    def delete_comment(self, comment_id: int) -> None:
        self.client._call(
            "DELETE", "/projects/{name}/comments/{comment_id}", self._path(comment_id=comment_id)
        )

    # ---------------------------------------------------------- team workflow
    def assign(
        self,
        images: Iterable[str],
        to: Iterable[str] = (),
        *,
        kind: QueueKind = "annotate",
        split: bool = False,
    ) -> AssignmentResult:
        """Give images to people (usernames) to annotate or review; no one returns them to the
        pool. ``split`` shares them evenly instead of giving each person all of them."""
        body = {"images": list(images), "to": list(to), "kind": kind, "split": split}
        return one(
            AssignmentResult,
            self.client._call("POST", "/projects/{name}/assignments", self._path(), json=body),
        )

    def queue(self, kind: QueueKind = "annotate") -> Queue:
        """Your queue: ``project.queue().next()`` claims and returns your next image."""
        found = self.client._call("GET", "/projects/{name}/queue", self._path(), params={"kind": kind})
        return one(Queue, found).bind(self)

    def next_task(
        self,
        kind: QueueKind = "annotate",
        *,
        order: str = "default",
        threshold: float = 0.5,
        task: str | None = None,
        run_id: str | None = None,
    ) -> NextTask:
        """Claim the next image of your queue; ``image`` is None when there is none for you.
        ``order`` picks it by uncertainty: least_confident, margin or no_predictions_above."""
        return one(
            NextTask,
            self.client._call(
                "POST",
                "/projects/{name}/queue/next",
                self._path(),
                params={
                    "kind": kind,
                    "order": order,
                    "threshold": threshold,
                    "task": task,
                    "run_id": run_id,
                },
            ),
        )

    def claim(self, filename: str) -> ImageTask:
        """Say you have the image open; renew it within ten minutes to keep it. It never blocks a save."""
        return one(
            ImageTask,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/claim", self._path(filename=filename)
            ),
        )

    def release(self, filename: str) -> None:
        self.client._call("POST", "/projects/{name}/images/{filename}/release", self._path(filename=filename))

    def skip(self, filename: str, reason: str = "", *, kind: QueueKind = "annotate") -> ImageTask:
        """Leave an image for now; the reason is posted as a comment."""
        return one(
            ImageTask,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/skip",
                self._path(filename=filename),
                json={"reason": reason, "kind": kind},
            ),
        )

    def review(
        self,
        filename: str,
        decision: Literal["accept", "reject"],
        comment: str = "",
        *,
        category: IssueCategory | None = None,
        assignee: str | None = None,
    ) -> ImageTask:
        """Accept a submitted image, or reject it: ``comment`` becomes an issue on it, and the
        rework goes where the project says, or to ``assignee``."""
        body = {"decision": decision, "comment": comment, "category": category, "assignee": assignee}
        return one(
            ImageTask,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/review", self._path(filename=filename), json=body
            ),
        )

    # --------------------------------------------------------------- settings
    def settings(self) -> ProjectSettings:
        """Name, description, guide, classes, annotation layout, pre-annotation defaults, visibility."""
        return one(ProjectSettings, self.client._call("GET", "/projects/{name}/settings", self._path()))

    def update_settings(self, **changes: JsonValue) -> ProjectSettings:
        """Change some settings: ``name``, ``description``, ``labeling_guide``,
        ``annotation_style``, ``preannotation``, ``annotators`` or ``workflow``. What is
        left out stays, in each of the last four too, and so does the folder (the URL)."""
        return one(
            ProjectSettings,
            self.client._call("PATCH", "/projects/{name}/settings", self._path(), json=changes),
        )

    def set_annotation_style(self, style: AnnotationStyleConfig | Mapping[str, JsonValue]) -> None:
        """Change how annotations are drawn, for everyone who may write: the editor's style panel.
        A part left out stays: ``defaults``, ``selected``, ``preannotation`` or ``classes``.
        ``update_settings(annotation_style=...)`` does the same for a project's administrators."""
        config = style if isinstance(style, AnnotationStyleConfig) else AnnotationStyleConfig(**style)
        body = {"style": config.model_dump(mode="json", exclude_none=True, exclude_unset=True)}
        self.client._call("PUT", "/projects/{name}/style", self._path(), json=body)

    def archive(self) -> ProjectSettings:
        """Make the project read-only and hide it from the dashboard. Owners only."""
        return one(ProjectSettings, self.client._call("POST", "/projects/{name}/archive", self._path()))

    def unarchive(self) -> ProjectSettings:
        return one(ProjectSettings, self.client._call("POST", "/projects/{name}/unarchive", self._path()))

    def set_visibility(self, visibility: Literal["organisation", "private"]) -> ProjectSettings:
        """``private``: only you and the organisation's owners; ``organisation``: every member."""
        body = {"visibility": visibility}
        return one(
            ProjectSettings,
            self.client._call("PUT", "/projects/{name}/visibility", self._path(), json=body),
        )

    def transfer(self, *, org: str | None = None, user: str | None = None) -> ProjectOwner:
        """Hand the project to an organisation you own (its slug) or to a person (username or email)."""
        body = {"org": org, "user": user}
        return one(
            ProjectOwner,
            self.client._call("POST", "/projects/{name}/transfer", self._path(), json=body),
        )

    def delete(self) -> None:
        """Delete the project, its media and every annotation, for good. Owners only."""
        self.client._call("DELETE", "/projects/{name}", self._path())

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
        prompt_map: Mapping[str, str] | None = None,
        task: str | None = None,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
    ) -> Job:
        """Queue AI pre-annotation and return the job handle.

        By default it covers every image the first task (or ``task``) has
        nothing on yet, for every class of it; ``images`` and ``classes``
        narrow that, and ``prompt_map`` gives the detector a better phrase for a class.
        On an OCR task ``mode="ocr"`` reads text with ``engine`` and ``languages``
        (see :meth:`ocr`).
        """
        body = preannotate_body(
            mode=mode,
            model=model,
            device=device,
            box_threshold=box_threshold,
            segmenter=segmenter,
            images=images,
            classes=classes,
            prompt_map=prompt_map,
            task=task,
            engine=engine,
            languages=languages,
            granularity=granularity,
        )
        return self._job(self.client._call("POST", "/projects/{name}/predictions", self._path(), json=body))

    # ------------------------------------------------------------------- OCR
    def ocr(
        self,
        *,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
        images: Iterable[str] | None = None,
        task: str | None = None,
    ) -> Job:
        """Pre-annotate the project's images with text regions, as predictions.

        ``project.ocr(languages=["fr"]).wait()`` reads every pending image with
        ``engine`` (RapidOCR by default) and stores the regions in reading order.
        """
        return self.preannotate(
            mode="ocr",
            engine=engine,
            languages=languages,
            granularity=granularity,
            images=images,
            task=task,
        )

    def read_text(
        self,
        filename: str,
        *,
        region: Mapping[str, JsonValue] | Sequence[float] | None = None,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
        task: str | None = None,
    ) -> OcrResult:
        """Read text on one image, or inside ``region`` ([x, y, w, h] or a geometry), now.

        Nothing is stored; returns the regions and their joined text.
        """
        body = ocr_body(region=region, engine=engine, languages=languages, granularity=granularity, task=task)
        return one(
            OcrResult,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/ocr",
                self._path(filename=filename),
                json=body,
            ),
        )

    def set_reading_order(
        self, filename: str, annotation_ids: Iterable[int], *, task: str | None = None
    ) -> ReadingOrderResult:
        """Number one image's text regions 1..n in the order given."""
        body = {"annotation_ids": [int(i) for i in annotation_ids], "task": task}
        return one(
            ReadingOrderResult,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/reading-order",
                self._path(filename=filename),
                json=body,
            ),
        )

    def search_text(self, q: str, *, limit: int = 200, task: str | None = None) -> TextSearch:
        """Find every annotation or prediction whose transcription contains ``q``."""
        found = self.client._call(
            "GET",
            "/projects/{name}/text",
            self._path(),
            params={"q": q, "limit": limit, "task": task},
        )
        return one(TextSearch, found)

    def accept_predictions(
        self,
        *,
        min_confidence: float = 0.5,
        video_id: int | None = None,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> Accepted:
        """Promote model predictions to annotations without review."""
        body = {
            "min_confidence": min_confidence,
            "video_id": video_id,
            "images": listed(images),
            "annotation_ids": listed(annotation_ids),
            "classes": listed(classes),
            "origin": origin,
            "run_id": run_id,
            "dry_run": dry_run,
        }
        return one(
            Accepted,
            self.client._call(
                "POST", "/projects/{name}/predictions/accept", self._path(), params={"task": task}, json=body
            ),
        )

    def discard_predictions(
        self,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        max_confidence: float | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> Deleted:
        """Throw predictions away, e.g. ``discard_predictions(classes=["person"])``.

        An empty ``images``, ``annotation_ids`` or ``classes`` matches nothing, as with the other
        bulk calls; ``None`` matches everything. ``run_id`` limits it to one run, ``origin``
        to one source (``*`` is a wildcard).
        """
        image_list, id_list, class_list = listed(images), listed(annotation_ids), listed(classes)
        if [] in (image_list, id_list, class_list):
            return one(Deleted, {"deleted": 0, "dry_run": dry_run, "would_delete": 0 if dry_run else None})
        params = {
            "image": image_list or [],
            "annotation_id": id_list or [],
            "class": class_list or [],
            "origin": origin,
            "task": task,
            "run_id": run_id,
            "dry_run": dry_run,
            "max_confidence": max_confidence,
        }
        return one(
            Deleted,
            self.client._call("DELETE", "/projects/{name}/predictions", self._path(), params=params),
        )

    # ------------------------------------------------------------------ assist
    def detect(
        self,
        filename: str,
        *,
        prompt: str | None = None,
        classes: Iterable[str] | None = None,
        prompt_map: Mapping[str, str] | None = None,
        mode: Literal["zero-shot", "custom-model", "clip"] = "zero-shot",
        model: str = "tiny",
        box_threshold: float = 0.25,
        save_as_predictions: bool = False,
        device: str = "auto",
        task: str | None = None,
    ) -> DetectOut:
        """Run the detector on one image now (CLIP on a classification project); nothing is kept unless asked."""
        body: dict[str, JsonValue] = {
            "prompt": prompt,
            "classes": listed(classes),
            "prompt_map": dict(prompt_map) if prompt_map is not None else None,
            "mode": mode,
            "model": model,
            "device": device,
            "box_threshold": box_threshold,
            "save_as_predictions": save_as_predictions,
        }
        return one(
            DetectOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/detect",
                self._path(filename=filename),
                params={"task": task},
                json=body,
            ),
        )

    def segment(
        self,
        filename: str,
        *,
        points: Sequence[tuple[float, float]] | None = None,
        labels: Sequence[int] | None = None,
        box: tuple[float, float, float, float] | None = None,
        box3d: bool = False,
        mask: bool = False,
        whole_object: bool = False,
        model: str | None = None,
    ) -> SegmentOut:
        """The object under clicks (``labels`` 1 keep, 0 exclude) or in a box ``(x1, y1, x2, y2)``;
        with ``box3d`` also its metric 3D box from the depth map, with ``mask`` its pixels as RLE.
        ``whole_object`` prefers the whole object to its best-scored part; ``model`` is the depth
        model ``box3d`` uses."""
        clicks = [list(p) for p in points or []]
        body: dict[str, JsonValue] = {
            "points": clicks,
            "labels": list(labels or [1] * len(clicks)),
            "box": list(box) if box else None,
            "box3d": box3d,
            "mask": mask,
            "whole_object": whole_object,
            "model": model,
        }
        return one(
            SegmentOut,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/segment", self._path(filename=filename), json=body
            ),
        )

    def depth(
        self, filename: str, *, model: str | None = None, refresh: bool = False, device: str = "auto"
    ) -> DepthOut:
        """Estimate (or read the cached) depth map of an image."""
        body: dict[str, JsonValue] = {"refresh": refresh, "device": device}
        if model:
            body["model"] = model
        return one(
            DepthOut,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/depth", self._path(filename=filename), json=body
            ),
        )

    def cached_depth(self, filename: str) -> DepthOut:
        """The depth map already estimated for an image, without running a model; NotFound if none."""
        return one(
            DepthOut,
            self.client._call(
                "GET", "/projects/{name}/images/{filename}/depth", self._path(filename=filename)
            ),
        )

    def depth_preview(self, filename: str) -> bytes:
        """An image's depth map as a coloured PNG; NotFound until :meth:`depth` estimated it."""
        found = self.client._call(
            "GET", "/projects/{name}/images/{filename}/depth/preview", self._path(filename=filename)
        )
        return found if isinstance(found, bytes) else b""

    def point_cloud(
        self, filename: str, *, stride: int = 2, hfov: float | None = None, max_depth: float | None = None
    ) -> PointCloud:
        """An image's depth map as coloured points, every ``stride``-th pixel, in metres."""
        params = {"stride": stride, "hfov": hfov, "max_depth": max_depth}
        found = self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/pointcloud",
            self._path(filename=filename),
            params=params,
        )
        return image_cloud(found if isinstance(found, bytes) else b"")

    def estimate_depths(
        self, *, model: str | None = None, refresh: bool = False, device: str = "auto"
    ) -> Job:
        """Estimate the depth of every image as a background job."""
        body: dict[str, JsonValue] = {"refresh": refresh, "device": device}
        if model:
            body["model"] = model
        return self._job(self.client._call("POST", "/projects/{name}/depth", self._path(), json=body))

    def depth_models(self) -> list[DepthModelOut]:
        """The depth models this server can run, and which is the default."""
        return many(DepthModelOut, self.client._call("GET", "/projects/{name}/depth/models", self._path()))

    def camera(self, filename: str, *, hfov: float | None = None) -> CameraOut:
        """The image's camera: focal length and principal point, from its depth map, or from
        ``hfov``, its horizontal field of view in degrees."""
        return one(
            CameraOut,
            self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/camera",
                self._path(filename=filename),
                params={"hfov": hfov},
            ),
        )

    def lift_box3d(
        self,
        filename: str,
        bbox: tuple[float, float, float, float],
        *,
        polygon: Sequence[tuple[float, float]] | None = None,
        model: str | None = None,
        device: str = "auto",
    ) -> Box3DIn:
        """A metric 3D box standing in the 2D box ``(x, y, w, h)``, fitted to ``polygon`` when given."""
        x, y, width, height = bbox
        body: dict[str, JsonValue] = {
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "polygon": [list(p) for p in polygon] if polygon else None,
            "model": model,
            "device": device,
        }
        return one(
            Box3DIn,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/box3d", self._path(filename=filename), json=body
            ),
        )

    # -------------------------------------------------------------- 3D scenes
    def scene(self, filename: str, *, timeout: float = 600.0, poll: float = 1.0) -> SceneOut:
        """A 3D scene once it is converted: its points, bounds, and the up its view stands on.

        A scene is converted in the background after it is imported; this
        waits for that, and raises with the reason when the file could not be read.
        """
        deadline = time.monotonic() + timeout
        while True:
            info = one(
                SceneOut,
                self.client._call("GET", "/projects/{name}/scenes/{filename}", self._path(filename=filename)),
            )
            if info.ready:
                return info
            if info.error:
                raise ValidationFailed(info.error, scene=filename)
            if time.monotonic() > deadline:
                raise TimeoutError(f"{filename} was not converted within {timeout}s")
            self.client._pause(poll)

    def scene_points(self, filename: str) -> PointCloud:
        """Every point of a converted 3D scene, and a mesh's triangles, in the file's coordinates."""
        found = self.client._call(
            "GET", "/projects/{name}/scenes/{filename}/data", self._path(filename=filename)
        )
        return scene_cloud(found if isinstance(found, bytes) else b"", filename)

    def convert_scene(self, filename: str, *, up: UpAxis = "auto") -> Job:
        """Convert a scene again, e.g. after it failed, levelled on another ``up`` axis."""
        return self._job(
            self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/convert",
                self._path(filename=filename),
                json={"up_axis": up},
            )
        )

    def click_box(self, filename: str, point: tuple[float, float, float]) -> Box3DIn:
        """The box one click at ``point``, in the scene file's coordinates, makes round the object there."""
        return one(
            Box3DIn,
            self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/click-box",
                self._path(filename=filename),
                json={"point": list(point)},
            ),
        )

    def fit_box(self, filename: str, box3d: Mapping[str, float] | Box3DIn) -> Box3DIn:
        """``box3d`` shrunk or grown to the scene's points inside it, keeping its orientation."""
        body: JsonValue = box3d.model_dump() if isinstance(box3d, Box3DIn) else dict(box3d)
        return one(
            Box3DIn,
            self.client._call(
                "POST", "/projects/{name}/scenes/{filename}/fit-box", self._path(filename=filename), json=body
            ),
        )

    def set_scene_up(self, filename: str, up: SceneUp) -> SceneOut:
        """Stand the scene's view on a file axis, on its floor again (``auto``), or ``flip`` it.

        Only the view turns: its points and boxes keep their coordinates.
        """
        return one(
            SceneOut,
            self.client._call(
                "POST",
                "/projects/{name}/scenes/{filename}/up",
                self._path(filename=filename),
                json={"up": up},
            ),
        )

    # ------------------------------------------------------------------ review
    def flags(self, *, include_resolved: bool = False, image: str | None = None) -> list[FlagOut]:
        params = {"open": not include_resolved, "image": image}
        return many(FlagOut, self.client._call("GET", "/projects/{name}/flags", self._path(), params=params))

    def flag(self, filename: str, reason: str, *, annotation_id: int | None = None) -> FlagOut:
        """Ask a person to look at an image or one annotation."""
        return one(
            FlagOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/flags",
                self._path(filename=filename),
                json={"reason": reason, "annotation_id": annotation_id},
            ),
        )

    def resolve_flag(self, flag_id: int, resolution: str = "") -> FlagOut:
        return one(
            FlagOut,
            self.client._call(
                "POST",
                "/projects/{name}/flags/{flag_id}/resolve",
                self._path(flag_id=flag_id),
                json={"resolution": resolution},
            ),
        )

    def build_similarity_index(self) -> Job:
        """Compute CLIP embeddings for every image, for :meth:`similar`."""
        return self._job(self.client._call("POST", "/projects/{name}/similarity/index", self._path()))

    def similar(
        self, *, image: str | None = None, text: str | None = None, k: int = 10
    ) -> list[SimilarImage]:
        """Images like ``image``, or matching ``text`` ("a forklift carrying pallets")."""
        body = {"image": image, "text": text, "k": k}
        return many(
            SimilarImage,
            self.client._call("POST", "/projects/{name}/similarity/search", self._path(), json=body),
        )

    def undo_agent_session(
        self, session_id: str, *, dry_run: bool = False, force: bool = False
    ) -> UndoResult:
        """Put back every image an agent session changed (images a person edited since are kept, unless ``force``)."""
        return one(
            UndoResult,
            self.client._call(
                "POST",
                "/projects/{name}/agent-sessions/{session_id}/undo",
                self._path(session_id=session_id),
                json={"dry_run": dry_run, "force": force},
            ),
        )

    # --------------------------------------------------------------- versions
    def version_status(self, branch: str = "main") -> VersionStatus:
        found = self.client._call("GET", "/projects/{name}/versions", self._path(), params={"branch": branch})
        return one(VersionStatus, found)

    def commit(self, message: str, *, branch: str = "main", allow_empty: bool = False) -> CommitOut:
        """Snapshot the annotations as a dataset version."""
        body = {"message": message, "branch": branch, "allow_empty": allow_empty}
        return one(
            CommitOut,
            self.client._call("POST", "/projects/{name}/versions/commits", self._path(), json=body),
        )

    def log(self, *, ref: str | None = None, limit: int = 20) -> list[CommitOut]:
        params = {"limit": limit, "ref": ref}
        return many(
            CommitOut,
            self.client._call("GET", "/projects/{name}/versions/commits", self._path(), params=params),
        )

    def get_commit(self, sha: str) -> CommitOut:
        return one(
            CommitOut,
            self.client._call("GET", "/projects/{name}/versions/commits/{sha}", self._path(sha=sha)),
        )

    def refs(self, kind: Literal["branch", "tag"] | None = None) -> list[RefOut]:
        """Branches and tags."""
        return many(
            RefOut,
            self.client._call("GET", "/projects/{name}/versions/refs", self._path(), params={"kind": kind}),
        )

    def tag(self, name: str, ref: str | None = None, *, protected: bool = False) -> RefOut:
        """Name a version (default: main's head) so it can be exported reproducibly."""
        body = {"name": name, "ref": ref, "protected": protected}
        return one(
            RefOut, self.client._call("POST", "/projects/{name}/versions/tags", self._path(), json=body)
        )

    def delete_tag(self, name: str) -> Deleted:
        return one(
            Deleted,
            self.client._call("DELETE", "/projects/{name}/versions/tags/{tag}", self._path(tag=name)),
        )

    def diff(self, base: str | None = None, target: str | None = None, *, limit: int = 200) -> VersionDiff:
        """What changed between two versions (default: the last commit and now)."""
        params = {"limit": limit, "from": base, "to": target}
        return one(
            VersionDiff,
            self.client._call("GET", "/projects/{name}/versions/diff", self._path(), params=params),
        )

    # ------------------------------------------------------------------- runs
    def runs(self, *, task: str | None = None, kind: str | None = None, limit: int = 100) -> list[Run]:
        """Prediction runs of the project, newest first."""
        found = self.client._call(
            "GET",
            "/projects/{name}/runs",
            self._path(),
            params={"task": task, "kind": kind, "limit": limit},
        )
        return [run.bind(self) for run in many(Run, found)]

    def run(self, run_id: str) -> Run:
        """One prediction run by id."""
        return one(
            Run,
            self.client._call("GET", "/projects/{name}/runs/{run_id}", self._path(run_id=run_id)),
        ).bind(self)

    def evaluate_run(
        self,
        run_id: str,
        *,
        task: str | None = None,
        baseline_run_id: str | None = None,
        iou_threshold: float = 0.5,
        confidence_threshold: float = 0.0,
    ) -> EvaluationOut:
        """Evaluate a run against the Final annotations, optionally beside a baseline run."""
        body: dict[str, JsonValue] = {
            "task": task,
            "baseline_run_id": baseline_run_id,
            "iou_threshold": iou_threshold,
            "confidence_threshold": confidence_threshold,
        }
        return one(
            EvaluationOut,
            self.client._call(
                "POST", "/projects/{name}/runs/{run_id}/evaluate", self._path(run_id=run_id), json=body
            ),
        )

    def evaluations(self, *, run_id: str | None = None, limit: int = 50) -> list[EvaluationOut]:
        """Stored evaluations, newest first."""
        return many(
            EvaluationOut,
            self.client._call(
                "GET",
                "/projects/{name}/evaluations",
                self._path(),
                params={"run_id": run_id, "limit": limit},
            ),
        )

    def evaluation(self, evaluation_id: int) -> EvaluationOut:
        """One stored evaluation by id."""
        return one(
            EvaluationOut,
            self.client._call(
                "GET",
                "/projects/{name}/evaluations/{evaluation_id}",
                self._path(evaluation_id=evaluation_id),
            ),
        )

    def uncertainty(
        self,
        *,
        order: str = "least_confident",
        threshold: float = 0.5,
        run_id: str | None = None,
        task: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> UncertaintyOut:
        """Images ordered by uncertainty: least_confident, margin or no_predictions_above."""
        return one(
            UncertaintyOut,
            self.client._call(
                "GET",
                "/projects/{name}/uncertainty",
                self._path(),
                params={
                    "order": order,
                    "threshold": threshold,
                    "run_id": run_id,
                    "task": task,
                    "limit": limit,
                    "offset": offset,
                },
            ),
        )

    # -------------------------------------------------- schema, fields, columns
    def schema(self, version: int | None = None) -> ProjectSchemaDocument:
        """The project's ``project.json``: tasks, item fields, custom columns and field weights."""
        return one(
            ProjectSchemaDocument,
            self.client._call("GET", "/projects/{name}/schema", self._path(), params={"version": version}),
        )

    def set_schema(
        self,
        document: ProjectSchemaDocument | Mapping[str, JsonValue],
        *,
        dry_run: bool = False,
        confirm: bool = False,
        strategy: Literal["archive", "map"] = "archive",
        note: str | None = None,
    ) -> SchemaApplyResult:
        """Apply a new ``project.json``. Additive changes apply at once; destructive ones return a 409
        carrying the impact preview unless ``confirm=True`` (then ``strategy`` keeps old data or maps it)."""
        body: dict[str, JsonValue] = {
            "document": schema_document_json(document),
            "dry_run": dry_run,
            "confirm": confirm,
            "strategy": strategy,
            "note": note,
        }
        return one(
            SchemaApplyResult,
            self.client._call("PUT", "/projects/{name}/schema", self._path(), json=body),
        )

    def schema_versions(self) -> list[SchemaVersionOut]:
        return many(
            SchemaVersionOut, self.client._call("GET", "/projects/{name}/schema/versions", self._path())
        )

    @property
    def fields(self) -> Fields:
        """The project's item fields: ``project.fields.add(Choice("time_of_day", ["day", "night"]))``."""
        return Fields(self)

    @property
    def columns(self) -> Columns:
        """The project's custom grid columns: ``project.columns.add(Column.count("Pedestrians", task="pose"))``."""
        return Columns(self)

    @property
    def webhooks(self) -> Webhooks:
        """The project's webhook subscriptions and delivery log: ``project.webhooks.create(url, events=["annotations.*"])``."""
        return Webhooks(self.client, {"project": self.name})

    def copy_schema_from(
        self, other: str, *, confirm: bool = False, strategy: Literal["archive", "map"] = "archive"
    ) -> SchemaApplyResult:
        """Copy another project's schema (tasks, fields, columns) into this one."""
        source = self.client.project(other)
        doc, mine = source.schema(), self.detail()
        doc = doc.model_copy(update={"version": 1, "setup_type": None, "media": mine.setup_type.media})
        return self.set_schema(doc, confirm=confirm, strategy=strategy)

    def save_as_template(self, name: str, *, description: str = "", key: str | None = None) -> TemplateOut:
        """Save this project's schema as a reusable template."""
        return self.client.create_template(name, description=description, project=self.name, key=key)

    def items(
        self,
        where: Where | None = None,
        *,
        order: Order = "id",
        columns: Iterable[str] | None = None,
        annotated: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
        page_size: int = PAGE_SIZE,
    ) -> Page[Image]:
        """The project's images with custom column filters and sorting::

            project.items(where={"col.pedestrians__gte": 2}, order="-col:vehicles")

        On a video project these are frames; what is answered and stored per
        item belongs to the videos, which :meth:`videos` lists.
        """
        return self.images(
            where,
            order=order,
            columns=columns,
            annotated=annotated,
            limit=limit,
            offset=offset,
            page_size=page_size,
        )

    # ----------------------------------------------------------- item responses and metadata
    def response(self, item_id: int, *, set: int | None = None, set_id: int | None = None) -> ItemResponseOut:
        """One item's answers: field values and, on video, timeline events and segments."""
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ItemResponseOut,
            self.client._call(
                "GET",
                "/projects/{name}/items/{item_id}/response",
                self._path(item_id=item_id),
                params={"set": chosen_set},
            ),
        )

    def respond(
        self,
        item_id: int,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
        draft: bool = False,
        if_match: str | None = None,
        schema_version: int | None = None,
        origin: str | None = None,
        confidence: float | None = None,
        run_id: str | None = None,
    ) -> ItemResponseOut:
        """Write an item's answers; blocking validation issues raise ValidationFailed with ``context.issues``."""
        body = response_body(
            values=values,
            events=events,
            segments=segments,
            schema_version=schema_version,
            origin=origin,
            confidence=confidence,
            run_id=run_id,
        )
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ItemResponseOut,
            self.client._call(
                "PUT",
                "/projects/{name}/items/{item_id}/response",
                self._path(item_id=item_id),
                params={"set": chosen_set, "draft": draft},
                json=body,
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    def validate_response(
        self,
        item_id: int,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
    ) -> ResponseValidation:
        """Validate an item's answers without saving them (blocking and warning issues)."""
        body = response_body(
            values=values,
            events=events,
            segments=segments,
            schema_version=None,
            origin=None,
            confidence=None,
            run_id=None,
        )
        chosen_set = set if set is not None else (set_id or 0)
        return one(
            ResponseValidation,
            self.client._call(
                "POST",
                "/projects/{name}/items/{item_id}/response:validate",
                self._path(item_id=item_id),
                params={"set": chosen_set},
                json=body,
            ),
        )

    def set_meta(self, item_id: int, meta: Mapping[str, JsonValue], *, replace: bool = False) -> ItemMetaOut:
        """Change an item's read-only metadata; a null value removes a key."""
        return one(
            ItemMetaOut,
            self.client._call(
                "PATCH",
                "/projects/{name}/items/{item_id}/meta",
                self._path(item_id=item_id),
                json={"meta": dict(meta), "replace": replace},
            ),
        )

    def set_items_meta(
        self,
        items: Mapping[str, Mapping[str, JsonValue]] | Iterable[tuple[str, Mapping[str, JsonValue]]],
        *,
        merge: bool = True,
    ) -> MetaApplied:
        """Set metadata on many items by filename."""
        pairs = items.items() if isinstance(items, Mapping) else items
        body = {
            "items": [{"filename": name, "meta": dict(meta)} for name, meta in pairs],
            "merge": merge,
        }
        return one(
            MetaApplied,
            self.client._call("POST", "/projects/{name}/items/meta", self._path(), json=body),
        )


class Fields:
    """A project's item fields, edited through its ``project.json`` document: ``project.fields``."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.client = project.client

    def list(self) -> list[AttributeDef]:
        doc = self.project.schema()
        return list(doc.fields)

    def add(
        self,
        field: AttributeDef | Mapping[str, JsonValue],
        *,
        position: int | None = None,
        confirm: bool = False,
        strategy: Literal["archive", "map"] = "archive",
    ) -> AttributeDef:
        """Add (or replace) an item field; e.g. ``Choice("time_of_day", ["day", "night"], required=True)``."""
        parsed = field if isinstance(field, AttributeDef) else AttributeDef.model_validate(field)
        doc = self.project.schema()
        fields = [existing for existing in doc.fields if existing.key != parsed.key]
        index = len(fields) if position is None else max(0, min(position, len(fields)))
        fields.insert(index, parsed)
        self.project.set_schema(doc.model_copy(update={"fields": fields}), confirm=confirm, strategy=strategy)
        return parsed

    def remove(
        self, key: str, *, confirm: bool = False, strategy: Literal["archive", "map"] = "archive"
    ) -> SchemaApplyResult:
        """Remove an item field; with data it answers a 409 impact preview until ``confirm=True``."""
        doc = self.project.schema()
        fields = [existing for existing in doc.fields if existing.key != key]
        return self.project.set_schema(
            doc.model_copy(update={"fields": fields}), confirm=confirm, strategy=strategy
        )


class Columns:
    """A project's custom grid columns: ``project.columns.add(...)``, ``.update()``, ``.remove()``."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.client = project.client

    def list(self) -> list[ProjectColumnOut]:
        return many(
            ProjectColumnOut, self.client._call("GET", "/projects/{name}/columns", self.project._path())
        )

    def add(self, column: ColumnDoc | Mapping[str, JsonValue], **changes: JsonValue) -> ProjectColumnOut:
        """Add a custom column (at most 10); e.g. ``project.columns.add(Column.count("Pedestrians", task="pose", cls="person"), show_in_editor=True)``."""
        if hasattr(column, "model_dump"):
            payload: dict[str, JsonValue] = column.model_dump(mode="json", exclude_none=True)  # type: ignore[union-attr]
        else:
            payload = dict(column)
        payload.update(changes)
        payload.pop("position", None) if payload.get("position") is None else None
        return one(
            ProjectColumnOut,
            self.client._call("POST", "/projects/{name}/columns", self.project._path(), json=payload),
        )

    def update(self, key: str, **changes: JsonValue) -> ProjectColumnOut:
        body = ColumnUpdate.model_validate(changes).model_dump(mode="json", exclude_unset=True)
        return one(
            ProjectColumnOut,
            self.client._call(
                "PATCH", "/projects/{name}/columns/{key}", self.project._path(key=key), json=body
            ),
        )

    def remove(self, key: str) -> None:
        self.client._call("DELETE", "/projects/{name}/columns/{key}", self.project._path(key=key))


class Tasks:
    """A project's tasks, what each asks of its annotators: ``project.tasks``."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.client = project.client

    def list(self, *, archived: bool = False) -> list[TaskOut]:
        """In their order, each with its type, options and classes; a preset has one."""
        found = self.client._call(
            "GET", "/projects/{name}/tasks", self.project._path(), params={"archived": archived}
        )
        return many(TaskOut, found)

    def add(
        self,
        key: str,
        type: str,
        *,
        name: str | None = None,
        classes: Iterable[str] = (),
        config: Mapping[str, JsonValue] | None = None,
    ) -> TaskOut:
        """Add a task of an annotation type (see :meth:`Client.annotation_types`), e.g.
        ``project.tasks.add("weather", "classification", classes=["sunny", "rain"])``."""
        body = TaskCreate(key=key, type=type, name=name, classes=list(classes), config=dict(config or {}))
        found = self.client._call(
            "POST", "/projects/{name}/tasks", self.project._path(), json=body.model_dump(mode="json")
        )
        return one(TaskOut, found)

    def update(self, key: str, **changes: JsonValue) -> TaskOut:
        """Change ``name``, ``config`` or ``position``, or set ``archived``."""
        body = TaskUpdate.model_validate(changes).model_dump(mode="json", exclude_unset=True)
        found = self.client._call(
            "PATCH", "/projects/{name}/tasks/{key}", self.project._path(key=key), json=body
        )
        return one(TaskOut, found)

    def remove(self, key: str, *, archive: bool = False) -> TaskOut | None:
        """Delete an empty task. One holding annotations raises Conflict, with what it holds,
        unless ``archive``: then it is archived, its work kept, and returned."""
        found = self.client._call(
            "DELETE", "/projects/{name}/tasks/{key}", self.project._path(key=key), params={"archive": archive}
        )
        return one(TaskOut, found) if found else None


class Webhooks:
    """The webhook subscriptions of a project (``project.webhooks``) or of an organisation
    (``client.org_webhooks("field-lab")``), and their delivery log.

    ``create`` and ``rotate_secret`` return the signing secret once; the other methods read or
    change subscriptions, send a test delivery, redeliver a past one, and list the log.
    """

    def __init__(self, client: Client, scope: Mapping[Literal["project", "org"], str]) -> None:
        self.client = client
        self._scope = scope

    def list(self) -> list[WebhookOut]:
        """Newest first; an organisation's include those of its projects you can see."""
        found = self.client._call("GET", "/webhooks", params=self._scope)
        return many(WebhookOut, found)

    def events(self) -> list[str]:
        """Every documented event name a subscription may subscribe to."""
        found = one(WebhookEvents, self.client._call("GET", "/webhooks/events"))
        return found.events

    def get(self, webhook_id: int) -> WebhookOut:
        return one(WebhookOut, self.client._call("GET", "/webhooks/{webhook_id}", {"webhook_id": webhook_id}))

    def create(
        self,
        url: str,
        *,
        events: Iterable[str] = ("*",),
        name: str = "",
        enabled: bool = True,
    ) -> WebhookCreated:
        """Subscribe ``url``; the answer carries its signing ``secret`` once."""
        body = {
            "url": url,
            "events": list(events),
            "name": name,
            "enabled": enabled,
            **self._scope,
        }
        return one(WebhookCreated, self.client._call("POST", "/webhooks", json=body))

    def update(
        self,
        webhook_id: int,
        *,
        url: str | None = None,
        events: Iterable[str] | None = None,
        name: str | None = None,
        enabled: bool | None = None,
    ) -> WebhookOut:
        body: dict[str, JsonValue] = {}
        if url is not None:
            body["url"] = url
        if events is not None:
            body["events"] = list(events)
        if name is not None:
            body["name"] = name
        if enabled is not None:
            body["enabled"] = enabled
        validated = WebhookUpdate.model_validate(body).model_dump(mode="json", exclude_unset=True)
        return one(
            WebhookOut,
            self.client._call("PATCH", "/webhooks/{webhook_id}", {"webhook_id": webhook_id}, json=validated),
        )

    def rotate_secret(self, webhook_id: int) -> WebhookCreated:
        """Replace a lost or leaked signing secret; the answer carries the new one once."""
        return one(
            WebhookCreated,
            self.client._call("POST", "/webhooks/{webhook_id}/secret", {"webhook_id": webhook_id}),
        )

    def delete(self, webhook_id: int) -> None:
        self.client._call("DELETE", "/webhooks/{webhook_id}", {"webhook_id": webhook_id})

    def deliveries(
        self,
        webhook_id: int | None = None,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[WebhookDelivery]:
        """The delivery log of one subscription, or of all of them when ``webhook_id`` is omitted."""
        params = {"status": status, "limit": limit}
        if webhook_id is None:
            found = self.client._call("GET", "/deliveries", params={**self._scope, **params})
        else:
            found = self.client._call(
                "GET",
                "/webhooks/{webhook_id}/deliveries",
                {"webhook_id": webhook_id},
                params=params,
            )
        return many(WebhookDelivery, found)

    def test(self, webhook_id: int) -> WebhookDelivery:
        """Send a synthetic ``webhook.test`` event once, synchronously, and return its log row."""
        return one(
            WebhookDelivery,
            self.client._call("POST", "/webhooks/{webhook_id}/test", {"webhook_id": webhook_id}),
        )

    def redeliver(self, webhook_id: int, delivery_id: int) -> WebhookDelivery:
        """Deliver a past event again as a new delivery (scheduled; poll ``deliveries`` for the result)."""
        return one(
            WebhookDelivery,
            self.client._call(
                "POST",
                "/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
                {"webhook_id": webhook_id, "delivery_id": delivery_id},
            ),
        )


class Batch(AbstractContextManager["Batch"]):
    """Annotation writes buffered and sent ``size`` images per request; see :meth:`Project.batch`.

    Each image's annotations (or predictions) are replaced by everything the
    batch was given for it, so give an image's items before the request that
    carries it leaves: adding to an image already sent is refused rather than
    replacing what was sent. Leaving the ``with`` block sends the rest; an
    exception in it sends nothing more.
    """

    def __init__(self, project: Project, *, size: int, mark_reviewed: bool, origin: str | None) -> None:
        if not 0 < size <= MAX_BATCH_IMAGES:
            raise ValueError(f"A batch request holds 1 to {MAX_BATCH_IMAGES} images, not {size}")
        self.project = project
        self.size = size
        self.mark_reviewed = mark_reviewed
        self.origin = origin
        self.saved = BatchSaved(images=0, annotations=0, predictions=0)
        self._annotations: dict[str, list[AnnotationInput]] = {}
        self._predictions: dict[str, list[AnnotationInput]] = {}
        self._sent: dict[str, set[str]] = {"annotations": set(), "predictions": set()}

    def annotate(self, image: str, *annotations: AnnotationInput) -> None:
        self._add(self._annotations, "annotations", image, annotations)

    def predict(self, image: str, *predictions: AnnotationInput) -> None:
        self._add(self._predictions, "predictions", image, predictions)

    def _add(
        self,
        buffer: dict[str, list[AnnotationInput]],
        kind: str,
        image: str,
        items: Sequence[AnnotationInput],
    ) -> None:
        if image in self._sent[kind]:
            raise ValidationFailed(
                f"{image}'s {kind} were already sent by this batch; more would replace them", image=image
            )
        buffer.setdefault(image, []).extend(items)
        self._maybe_flush()

    def _maybe_flush(self) -> None:
        if len(self._annotations.keys() | self._predictions.keys()) >= self.size:
            self.flush()

    def flush(self) -> None:
        if not (self._annotations or self._predictions):
            return
        done = self.project.save_batch(
            annotations=self._annotations,
            predictions=self._predictions,
            mark_reviewed=self.mark_reviewed,
            origin=self.origin,
        )
        self._sent["annotations"] |= self._annotations.keys()
        self._sent["predictions"] |= self._predictions.keys()
        self._annotations, self._predictions = {}, {}
        self.saved = BatchSaved(
            images=self.saved.images + done.images,
            annotations=self.saved.annotations + done.annotations,
            predictions=self.saved.predictions + done.predictions,
        )

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if kind is None:
            self.flush()


class Job:
    """A background job. Poll with :meth:`status`, follow with :meth:`events`, or block with :meth:`wait`."""

    TERMINAL = TERMINAL  # the states that do not change any more, as 1.6 named them

    def __init__(self, client: Client, job_id: str) -> None:
        self.client = client
        self.id = job_id

    def __repr__(self) -> str:
        return f"Job({self.id!r})"

    def status(self) -> JobStatus:
        return one(JobStatus, self.client._call("GET", "/jobs/{job_id}", {"job_id": self.id}))

    def cancel(self) -> JobStatus:
        return one(JobStatus, self.client._call("DELETE", "/jobs/{job_id}", {"job_id": self.id}))

    def events(self, *, timeout: float = 3600.0, poll: float = 1.0) -> Iterator[JobStatus]:
        """Each new status of the job, as it changes, until it finishes; the final one included.

        ``for status in job.events(): print(status.counts)`` shows a run as it
        goes. A failed job ends the stream with its failed status; it does not raise.
        """
        deadline = time.monotonic() + timeout
        last: dict[str, JsonValue] | None = None
        while True:
            current = self.status()
            seen = current.model_dump(mode="json", exclude={"eta_s"})  # the estimate moves on every poll
            if seen != last:
                last = seen
                yield current
            if current.state in TERMINAL:
                return
            if time.monotonic() > deadline:
                raise TimeoutError(f"Job {self.id} did not finish within {timeout}s")
            self.client._pause(poll)

    def wait(self, *, timeout: float = 3600.0, poll: float = 1.0, progress: JobProgress = False) -> JobStatus:
        """Block until the job finishes and return its final status.

        A failed job raises, so callers do not have to remember to check
        ``state``. ``progress=True`` draws a bar; a function is called with
        each status polled.
        """
        deadline = time.monotonic() + timeout
        with progress_of(progress is True, 100, self.id, unit="%") as advance:
            shown = 0
            while True:
                current = self.status()
                advance(int(current.progress) - shown)
                shown = int(current.progress)
                if callable(progress):
                    progress(current)
                if current.state in TERMINAL:
                    if current.state == "failed":
                        raise VisioFirmError(current.detail or "Job failed", **failure(current))
                    return current
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Job {self.id} did not finish within {timeout}s")
                self.client._pause(poll)
