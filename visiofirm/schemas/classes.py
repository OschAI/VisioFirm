"""Wire contracts for a project's tasks and their classes: attributes, skeletons, renames and balance."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue

from visiofirm.core.fields import AttributeDef
from visiofirm.core.skeletons import Skeleton
from visiofirm.domain import Media, SetupType
from visiofirm.schemas.base import Kept, Schema
from visiofirm.schemas.names import ClassName

TaskKey = Annotated[
    str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$", description="Lower-case letters, digits, - and _.")
]


class TaskCreate(Schema):
    """A task to add to a project: what it is called, which annotation type, and its classes."""

    key: TaskKey
    type: str = Field(max_length=64, description="An annotation type's key, from GET /annotation-types.")
    name: str | None = Field(
        default=None, max_length=255, description="Shown in the editor; the type's label when omitted."
    )
    classes: list[ClassName] = Field(default_factory=list)
    config: dict[str, JsonValue] = Field(
        default_factory=dict, description="The type's per-task options; see its config_schema."
    )


class TaskUpdate(Schema):
    """What to change on a task; anything omitted is kept."""

    name: Kept[Annotated[str, Field(max_length=255)]] = None
    config: Kept[dict[str, JsonValue]] = None
    position: Kept[Annotated[int, Field(ge=0)]] = Field(
        default=None, description="Its place among the tasks, from 0."
    )
    archived: Kept[bool] = Field(
        default=None, description="Hide it and its work from the editor and exports."
    )


class ClassSchemaOut(Schema):
    """A class's attribute schema, its skeleton template and its own key."""

    name: str
    attributes: list[AttributeDef] = Field(default_factory=list)
    skeleton: Skeleton | None = None
    hotkey: str | None = Field(default=None, description="The key that picks it, besides 1-9 by position.")


class ClassSchemaIn(Schema):
    """What to change on a class's schema; an omitted field keeps its value."""

    attributes: list[AttributeDef] | None = Field(
        default=None, description="The class's attributes, replacing its list; [] clears it."
    )
    skeleton: Skeleton | str | None = Field(
        default=None,
        description="A skeleton template, a preset name ('coco17'), or null to clear it.",
    )
    hotkey: str | None = Field(
        default=None,
        description="A letter or a digit from 1 to 9, alone or with Shift ('c', 'shift+3'), or null for none.",
    )


class TaskOut(Schema):
    id: int
    key: str
    name: str
    type: str
    type_version: int
    config: dict[str, JsonValue]
    position: int
    archived: bool
    classes: list[str]
    class_schemas: dict[str, ClassSchemaOut] = Field(
        default_factory=dict, description="Each class's attributes and skeleton, keyed by class name."
    )


class AnnotationTypeOut(Schema):
    """One annotation type of the registry: what a task of it holds and how it travels."""

    key: str
    version: int
    label: str
    icon: str
    media: list[Media]
    scope: Literal["object", "item", "timeline"]
    geometry_schema: dict[str, JsonValue] = Field(description="JSON Schema of one annotation's geometry.")
    config_schema: dict[str, JsonValue] = Field(description="JSON Schema of a task's options.")
    agreement: str | None = Field(
        description="How two passes are compared; none keeps one annotation per item."
    )
    export_formats: dict[str, list[Media]] = Field(description="Each export format, and the media it serves.")
    import_formats: list[str]
    preannotators: list[str]
    interpolates: bool
    shares: list[Media] = Field(
        description="Media on which its tasks may share a project with other tasks; empty: a project of its own."
    )
    builtin: bool = Field(description="Shipped with VisioFirm; others come from a plugin (provisional API).")


class SizeBuckets(Schema):
    """Annotations by area, with COCO's thresholds: small < 32², medium < 96² pixels, large above."""

    small: int = 0
    medium: int = 0
    large: int = 0


class ClassBalanceRow(Schema):
    label: str
    instances: int = Field(description="Accepted annotations of this class.")
    images: int = Field(description="Images (frames, in a video project) carrying at least one.")
    predictions: int = Field(description="Suggestions of this class still waiting for review.")
    share: float = Field(description="Fraction of all accepted annotations, 0 to 1.")
    under_represented: bool = Field(
        description="None at all, under half the mean per class, or the largest class has 3 times as many."
    )
    sizes: SizeBuckets | None = Field(default=None, description="None where annotations have no extent.")
    example_image: str | None = Field(
        default=None, description="An image carrying it, for similarity search."
    )
    frames: int | None = Field(default=None, description="Video: frames carrying it, keyframes or tracked.")
    tracks: int | None = Field(default=None, description="Video: unbroken runs of frames, per video.")


class ClassBalance(Schema):
    """How the labels are spread over classes, sizes and images, and what to do about it."""

    setup_type: SetupType
    unit: Literal["image", "frame"]
    total_images: int
    labelled_images: int
    unlabelled_images: int
    instances: int
    predictions: int
    objects_per_image: float = Field(description="Mean accepted annotations per labelled image.")
    max_objects_per_image: int
    imbalance_ratio: float | None = Field(
        description="Largest class over smallest non-empty class; None with fewer than two labelled classes."
    )
    classes: list[ClassBalanceRow]
    suggestions: list[str]


class ClassesAdd(Schema):
    classes: list[ClassName] = Field(min_length=1)


class ClassesOrder(Schema):
    classes: list[str] = Field(
        min_length=1, description="Every class of the project, in the new order (it numbers a YOLO export)."
    )


class ClassesResult(Schema):
    added: int
    classes: list[str]


class ClassRename(Schema):
    new_name: ClassName
    dry_run: bool = False


class ClassRenameByName(ClassRename):
    name: str = Field(description="The class as it is called now.")


class ClassDelete(Schema):
    name: str
    delete_annotations: bool = Field(default=False, description="Also delete annotations using it.")
    dry_run: bool = False


class ClassMerge(Schema):
    sources: list[str] = Field(min_length=1)
    target: ClassName
    dry_run: bool = False


class AskOfClasses(Schema):
    task: str | None = Field(default=None, description="The task whose classes; the first when left out.")


class AskToAdd(AskOfClasses):
    action: Literal["add"]
    classes: list[ClassName] = Field(min_length=1)


class AskToRename(AskOfClasses):
    action: Literal["rename"]
    old: str = Field(alias="from")
    new: ClassName = Field(alias="to")


class AskToMerge(AskOfClasses):
    action: Literal["merge"]
    sources: list[str] = Field(min_length=1)
    target: ClassName


class AskToDelete(AskOfClasses):
    action: Literal["delete"]
    name: str
    delete_annotations: bool = False


class AskToReorder(AskOfClasses):
    action: Literal["reorder"]
    classes: list[str] = Field(description="Every class, in the order wanted.")


class AskToRecolour(AskOfClasses):
    action: Literal["recolour"]
    name: str
    stroke_color: str | None = None
    fill_color: str | None = None


AskedChange = Annotated[
    AskToAdd | AskToRename | AskToMerge | AskToDelete | AskToReorder | AskToRecolour,
    Field(discriminator="action"),
]


class ClassRequestOut(Schema):
    """A change of a locked class list that waits for a decision."""

    id: int | str
    action: str
    decided_by: str = Field(description="Who decides.")


class ClassChange(Schema):
    changed: int = Field(description="Annotations relabelled or removed.")
    dry_run: bool = False
    classes: list[str]
