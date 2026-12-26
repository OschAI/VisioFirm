"""VisioFirm's own export: every task of every item, in one file.

The native formats (COCO, YOLO...) are each one task's, for training. This
one carries the whole project so nothing is lost on the way out: one record
per item with each task's objects, their geometry as the task's type
describes it (``GET /annotation-types``), and ``tasks.json`` naming every
task with its type, options and classes.

* ``VISIOFIRM_JSONL``: ``visiofirm.jsonl``, one JSON line per item. Base install.
* ``VISIOFIRM_PARQUET``: ``visiofirm.parquet``, one row per item. Needs the
  ``[parquet]`` extra (pyarrow).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import IO
from zipfile import ZipFile

from visiofirm.annotypes import ExportSource
from visiofirm.schema.document import ClassDoc, ProjectSchemaDocument, TaskDoc
from visiofirm.services.annotation_tasks import list_tasks
from visiofirm.services.class_schema import schema_out
from visiofirm.services.exports.archive import packed
from visiofirm.services.exports.project_records import ItemRecord
from visiofirm.services.exports.table import UNIFIED_FORMATS
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.versions.tasks import with_labels


def _manifest(repo: ExportSource, records: Sequence[ItemRecord]) -> str:
    """Each task with its options and classes, none missing for the objects."""
    fields = {"key", "name", "type", "type_version", "config", "classes", "class_schemas"}
    tasks = list_tasks(repo)
    for task in tasks:
        labels = {o["label"] for record in records for o in record["objects"] if o["task"] == task.key}
        missing = with_labels({}, labels - set(task.classes))
        task.classes += missing
        task.class_schemas |= {name: schema_out(schema) for name, schema in missing.items()}
    return json.dumps([task.model_dump(mode="json", include=fields) for task in tasks], indent=2)


def _version_tasks(repo: ExportSource, today: ProjectSchemaDocument) -> list[TaskDoc]:
    """The tasks of an exported version, as ``project.json`` writes them."""
    weights = {task.key: task.agreement_weight for task in today.tasks}
    classes = repo.classes.schemas_by_task()
    return [
        TaskDoc(
            key=task.key,
            name=task.name,
            type=task.type_key,
            config=json.loads(task.config),
            classes=[
                ClassDoc(name=c.name, attributes=list(c.attributes), skeleton=c.skeleton, hotkey=c.hotkey)
                for c in classes.get(task.task_id, {}).values()
            ],
            position=task.position,
            agreement_weight=weights.get(task.key, 1.0),
        )
        for task in repo.tasks.all()
    ]


def _schema(repo: ExportSource) -> bytes | None:
    """The current project.json, when it says more than tasks.json: fields, columns, weights, class keys."""
    doc = read_schema(repo.live)
    if repo.is_version():
        doc = doc.model_copy(update={"tasks": _version_tasks(repo, doc)})
    keyed = any(cls.hotkey for task in doc.tasks for cls in task.classes)
    if not (doc.fields or doc.columns or doc.field_weights or keyed):
        return None
    return json.dumps(doc.model_dump(mode="json", exclude_none=True), indent=2).encode()


def project_archive(repo: ExportSource, key: str, records: Sequence[ItemRecord]) -> IO[bytes]:
    """The items in one file of the format ``key``, with their tasks and what the schema says beside them."""
    chosen = UNIFIED_FORMATS[key]
    items = chosen.encode(records)

    def fill(archive: ZipFile) -> None:
        archive.writestr(f"visiofirm.{chosen.ending}", items)
        archive.writestr("tasks.json", _manifest(repo, records))
        if (schema := _schema(repo)) is not None:
            archive.writestr("project.json", schema)

    return packed(fill)
