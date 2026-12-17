"""A class's attribute schema, skeleton template and key: reading and changing them.

The REST route, the SDK and the assistant tools all go through here, so the
validation holds everywhere: attribute definitions are checked against the
field engine and the project's media, and a skeleton is resolved from a
preset or a full template before it is stored.
"""

from __future__ import annotations

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.fields import ClassSchema, parse_attribute_schema
from visiofirm.keys import normalize_class_key
from visiofirm.schemas import ClassSchemaIn, ClassSchemaOut
from visiofirm.skeletons import parse_skeleton


def schema_out(schema: ClassSchema) -> ClassSchemaOut:
    return ClassSchemaOut(
        name=schema.name,
        attributes=list(schema.attributes),
        skeleton=schema.skeleton,
        hotkey=schema.hotkey,
    )


def read_class_schema(repo: ProjectRepository, class_name: str) -> ClassSchemaOut:
    """A class's attributes and skeleton, from the task the repository is bound to."""
    return schema_out(repo.class_schema(class_name))


def set_class_schema(repo: ProjectRepository, class_name: str, body: ClassSchemaIn) -> ClassSchemaOut:
    """Replace the fields the body names; an omitted field keeps its current value."""
    current = repo.class_schema(class_name)
    sent = body.model_fields_set
    attributes = current.attributes
    if "attributes" in sent:
        attributes = tuple(parse_attribute_schema(body.attributes or [], media=repo.setup_type.media))
    skeleton = current.skeleton
    if "skeleton" in sent:
        skeleton = parse_skeleton(body.skeleton)
    hotkey = current.hotkey
    if "hotkey" in sent:
        hotkey = _free_hotkey(repo, class_name, body.hotkey)
    stored = repo.set_class_schema(class_name, attributes=attributes, skeleton=skeleton, hotkey=hotkey)
    if "attributes" in sent:
        repo.reconcile_class_attributes(class_name, attributes)
    events.emit(
        "class.schema_updated",
        project_id=repo.project_id,
        target=class_name,
        attributes=len(stored.attributes),
        has_skeleton=stored.skeleton is not None,
        hotkey=stored.hotkey or "",
    )
    from visiofirm.schema.service import record_change

    record_change(repo, note=f"class schema updated: {class_name}")
    return schema_out(stored)


def _free_hotkey(repo: ProjectRepository, class_name: str, hotkey: str | None) -> str | None:
    """The key in its one spelling, refused where something in this task's editor already has it."""
    from visiofirm.schema.hotkeys import check_class_hotkeys
    from visiofirm.schema.service import build_document

    if not hotkey:
        return None
    key = normalize_class_key(hotkey)
    stored = build_document(repo)
    document = stored.model_copy(deep=True)
    task = next(task for task in document.tasks if task.key == repo.task.key)
    next(cls for cls in task.classes if cls.name == class_name).hotkey = key
    check_class_hotkeys(document, repo.setup_type.media, stored=stored)
    return key
