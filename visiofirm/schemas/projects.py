"""Wire contracts for projects: creating, importing into, styling, configuring and handing over one."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from visiofirm.core.fields import AttributeDef
from visiofirm.domain import Media, SetupType, UpAxis
from visiofirm.schemas.base import BOX_THRESHOLD, Kept, Schema
from visiofirm.schemas.classes import TaskCreate, TaskOut
from visiofirm.schemas.names import ClassName
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.schemas.workflow import AnnotatorSettings, WorkflowSettings


class ProjectCreate(Schema):
    name: str | None = Field(default=None, max_length=120, description="Auto-generated when omitted.")
    description: str = ""
    setup_type: SetupType | None = Field(
        default=None,
        description="A preset -- a project with one task of its type -- or 'Multi-task' with ``tasks``. "
        "Derived from ``template`` when omitted.",
    )
    classes: list[ClassName] = Field(
        default_factory=list,
        description="A preset's classes; at least one, except on an OCR project where they are optional entity types.",
    )
    attributes: dict[ClassName, list[AttributeDef]] = Field(
        default_factory=dict,
        description="A preset's attributes by class, which are there before ``upload_id`` is imported.",
    )
    tasks: list[TaskCreate] | None = Field(
        default=None, description="A Multi-task project's tasks, at least one; each with its own classes."
    )
    template: str | None = Field(
        default=None,
        max_length=64,
        description="Create the project from a template key (GET /templates): its tasks, fields and columns.",
    )
    upload_id: str | None = Field(default=None, description="Chunked-upload batch to import.")
    target_fps: float = Field(default=5.0, gt=0, le=120)
    up_axis: UpAxis = Field(
        default="auto",
        description="3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one "
        "follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame.",
    )
    org: str | None = Field(
        default=None,
        description="Slug of the workspace it belongs to. Defaults to your personal workspace.",
    )

    ocr_language: str | None = Field(
        default=None,
        max_length=35,
        description="An OCR project's default language, as a BCP-47 code (e.g. 'en', 'fr'); 'en' when omitted.",
    )

    @model_validator(mode="after")
    def _preset_or_tasks(self) -> Self:
        if missing := self.attributes.keys() - set(self.classes):
            raise ValueError(f"Attributes of classes that are not among ``classes``: {sorted(missing)}")
        if self.template is not None:
            return self
        if self.setup_type is None:
            raise ValueError("Name a setup_type, or a template")
        if self.setup_type is SetupType.MULTI_TASK:
            if not self.tasks or self.classes:
                raise ValueError("A Multi-task project takes tasks, each with its own classes")
        elif self.tasks is not None:
            raise ValueError("A preset takes no tasks")
        elif not self.classes and self.setup_type is not SetupType.OCR:
            # An OCR project's classes are optional entity types: phone number, address...
            raise ValueError("A preset takes classes, at least one, and no tasks")
        return self


class ClassStyle(BaseModel):
    """How one class is drawn. Every field falls back to ``defaults``.

    Open to extra keys, unlike the rest of the schema: this is presentation
    state the canvas owns, and a browser running yesterday's bundle must not
    have its settings silently dropped by today's server.
    """

    model_config = ConfigDict(extra="allow", str_min_length=0)

    stroke_color: str | None = None
    fill_color: str | None = None
    stroke_width: float | None = Field(default=None, ge=0)
    fill_opacity: float | None = Field(default=None, ge=0, le=1)
    render_mode: Literal["outline", "fill", "outline_fill"] | None = None
    dash: list[float] | None = None


class AnnotationStyleConfig(BaseModel):
    """The canvas's display settings, saved per project."""

    model_config = ConfigDict(extra="allow", str_min_length=0)

    version: int = 1
    defaults: ClassStyle = Field(default_factory=ClassStyle)
    selected: ClassStyle = Field(default_factory=ClassStyle)
    preannotation: ClassStyle = Field(default_factory=ClassStyle)
    classes: dict[str, ClassStyle] = Field(default_factory=dict)


Visibility = Literal["organisation", "private"]


class ProjectSummary(Schema):
    name: str
    setup_type: SetupType
    created_at: str
    image_count: int
    annotated_count: int
    org: str
    role: str
    visibility: Visibility = "organisation"
    archived: bool = False


class ProjectDetail(ProjectSummary):
    description: str
    classes: list[str] = Field(description="The first task's classes: all of a preset's.")
    tasks: list[TaskOut] = Field(default_factory=list)
    annotation_style: AnnotationStyleConfig | None = None
    rejected: list[RejectedFile] = Field(
        default_factory=list, description="On creation: uploaded files that were not imported, and why."
    )


class ProjectStatisticsOut(Schema):
    total_images: int
    annotated_images: int
    non_annotated_images: int
    reviewed_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]


class AnnotationStyle(Schema):
    style: AnnotationStyleConfig = Field(validation_alias=AliasChoices("style", "styleConfig"))


class PreannotationDefaults(Schema):
    """Where the pre-annotation dialog and the editor's suggestion filter start, per project."""

    box_threshold: float = Field(
        default=BOX_THRESHOLD,
        ge=0.05,
        le=0.95,
        description="Confidence floor the pre-annotation dialog starts at.",
    )
    review_threshold: float = Field(
        default=0.4, ge=0.0, le=1.0, description="Suggestions below this start hidden in the editor."
    )
    reveal: Literal["always", "on_demand"] = Field(
        default="always",
        description="always: suggestions show on open. on_demand: they stay hidden until the annotator "
        "draws a first region or asks to reveal them.",
    )


class ClassLockOut(Schema):
    """Why you may not change the classes: your role, or a locked class list."""

    reason: str
    can_ask: bool = Field(description="You can ask for a change: POST /projects/{name}/classes/requests.")
    decided_by: str = Field(description="Who decides on what you ask for.")


class ProjectSettings(Schema):
    """Everything the project settings page shows."""

    project: str = Field(description="The folder: the name in every URL. It never changes.")
    name: str = Field(description="The display name.")
    description: str
    labeling_guide: str
    setup_type: SetupType
    media: Media = Field(description="What it annotates: images, videos or 3D scenes.")
    classes: list[str] = Field(
        description="The first task's classes; GET /projects/{name}/tasks has each task's."
    )
    class_lock: ClassLockOut | None = Field(
        default=None, description="Set when you may not change the classes there are now."
    )
    class_add_lock: ClassLockOut | None = Field(
        default=None, description="Set when you may not add classes now: whoever may annotate may."
    )
    annotation_style: AnnotationStyleConfig | None = None
    preannotation: PreannotationDefaults
    annotators: AnnotatorSettings
    workflow: WorkflowSettings
    org: str
    org_name: str
    personal: bool = Field(
        description="Owned by a personal workspace, so visible to one person whatever its visibility."
    )
    role: str
    visibility: Visibility
    archived: bool


class ProjectSettingsUpdate(Schema):
    """Any subset of the editable settings, and of the fields in each; what is left out stays as it is."""

    name: Kept[Annotated[str, Field(min_length=1, max_length=255)]] = None
    description: Kept[Annotated[str, Field(max_length=10_000)]] = None
    labeling_guide: Kept[Annotated[str, Field(max_length=200_000)]] = None
    annotation_style: Kept[AnnotationStyleConfig] = None
    preannotation: Kept[PreannotationDefaults] = None
    annotators: Kept[AnnotatorSettings] = None
    workflow: Kept[WorkflowSettings] = None


class VisibilityChange(Schema):
    visibility: Visibility = Field(
        description="organisation: every member of its workspace. "
        "private: only the project's creator and the workspace's owners."
    )


class ProjectTransfer(Schema):
    """Exactly one of the two: a workspace you own, or a person (their personal workspace)."""

    org: str | None = Field(default=None, description="Slug of a workspace you are an owner of.")
    user: str | None = Field(default=None, description="Username or email of the new owner.")

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.org is None) == (self.user is None):
            raise ValueError("Give either org or user")
        return self


class ProjectOwner(Schema):
    org: str
    org_name: str


class ImportRequest(Schema):
    """Add an existing upload's contents to a project already created."""

    upload_id: str
    target_fps: float = Field(default=5.0, gt=0, le=120)
    up_axis: UpAxis = Field(
        default="auto",
        description="3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one "
        "follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame.",
    )


class ImportResult(Schema):
    new_images: int
    new_videos: int
    annotated_images: int
    converting_scenes: int = Field(
        default=0, description="3D scenes queued for conversion; each opens once its job is done."
    )
    rejected: list[RejectedFile] = Field(
        default_factory=list,
        description="Uploaded files that were not imported, or not whole, with the reason.",
    )
    advice: str | None = Field(
        default=None,
        description="What to do if the file of a taken name was lost; null when no name was taken.",
    )


class SuggestedName(Schema):
    name: str


class SampleProjectCreate(Schema):
    org: str | None = Field(
        default=None,
        description="Slug of the workspace it goes to; the one you are working in, or your personal one, when omitted.",
    )


class SampleProject(Schema):
    """The project to practise on."""

    project: str = Field(description="Its folder: the name every other request takes.")
    created: bool = Field(description="False when you already had one there, which is then left as it is.")
