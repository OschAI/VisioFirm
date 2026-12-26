"""A class's attribute schema, skeleton template and key: reading and changing them.

The REST route, the SDK and the assistant tools all go through here, so the
validation holds everywhere: attribute definitions are checked against the
field engine and the project's media, and a skeleton is resolved from a
preset or a full template before it is stored.
"""

from __future__ import annotations

from visiofirm import events
from visiofirm.core.fields import ClassSchema, parse_attribute_schema
from visiofirm.core.keys import normalize_class_key
from visiofirm.core.skeletons import parse_skeleton
from visiofirm.db.engine import connection
from visiofirm.db.project_schema import build_document, record_change
from visiofirm.db.repository import ProjectRepository
from visiofirm.schema.hotkeys import check_class_hotkeys
from visiofirm.schemas.classes import ClassSchemaIn, ClassSchemaOut
from visiofirm.services.etags import check_tag, schema_etag
from visiofirm.services.project_schema.reading import schema_version


def schema_out(schema: ClassSchema) -> ClassSchemaOut:
    return ClassSchemaOut(
        name=schema.name,
        attributes=list(schema.attributes),
        skeleton=schema.skeleton,
        hotkey=schema.hotkey,
    )


def read_class_schema(repo: ProjectRepository, class_name: str) -> ClassSchemaOut:
    """A class's attributes and skeleton, from the task the repository is bound to."""
    return schema_out(repo.classes.schema(class_name))


def set_class_schema(
    repo: ProjectRepository, class_name: str, body: ClassSchemaIn, *, if_match: str | None = None
) -> tuple[ClassSchemaOut, int]:
    """Replace the fields the body names, unless the project's schema changed since ``if_match``; an omitted
    field keeps its current value. What is stored, and the version of the schema that this makes."""
    sent = body.model_fields_set
    with repo.project_scope.changing() as conn:
        if if_match:
            check_tag(schema_etag(schema_version(repo)), if_match, "The schema changed since you read it")
        current = repo.classes.schema(class_name)
        attributes = current.attributes
        if "attributes" in sent:
            media = repo.setup_type.media
            attributes = tuple(parse_attribute_schema(body.attributes or [], media=media))
        skeleton = parse_skeleton(body.skeleton) if "skeleton" in sent else current.skeleton
        hotkey = _free_hotkey(repo, class_name, body.hotkey) if "hotkey" in sent else current.hotkey
        stored = repo.classes.set_schema(class_name, attributes=attributes, skeleton=skeleton, hotkey=hotkey)
        if attributes != current.attributes:
            repo.classes.reconcile(class_name, attributes)
        events.emit(
            "class.schema_updated",
            project_id=repo.project_id,
            target=class_name,
            attributes=len(stored.attributes),
            has_skeleton=stored.skeleton is not None,
            hotkey=stored.hotkey or "",
        )
        made = record_change(conn, repo.project_scope, note=f"class schema updated: {class_name}")
    return schema_out(stored), made.version


def _free_hotkey(repo: ProjectRepository, class_name: str, hotkey: str | None) -> str | None:
    """The key in its one spelling, refused where something in this task's editor already has it."""
    if not hotkey:
        return None
    key = normalize_class_key(hotkey)
    with connection() as conn:
        stored = build_document(conn, repo.project_scope)
    document = stored.model_copy(deep=True)
    task = next(task for task in document.tasks if task.key == repo.tasks.current().key)
    next(cls for cls in task.classes if cls.name == class_name).hotkey = key
    check_class_hotkeys(document, repo.setup_type.media, stored=stored)
    return key
