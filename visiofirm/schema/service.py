"""Reading, validating, versioning and applying the ``project.json`` document."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Connection, delete, func, insert, or_, select, update

from visiofirm import events
from visiofirm.annotypes import get_type
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_set,
    image,
    item_response,
    project,
    project_class,
    project_schema,
    project_task,
    set_annotation,
    timeline_item,
    video,
    video_track,
)
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.fields import (
    AttributeDef,
    dump_attribute_schema,
    dump_values,
    load_attribute_schema,
    load_values,
    parse_field_schema,
    reconcile_values,
)
from visiofirm.schema.document import ClassDoc, ProjectSchemaDocument, TaskDoc
from visiofirm.schema.hotkeys import check_class_hotkeys
from visiofirm.schema.store import (
    schema_version_row,
    stored_document_fields,
)
from visiofirm.schemas import (
    SchemaApplyResult,
    SchemaImpact,
    SchemaUpdate,
    SchemaVersionOut,
)
from visiofirm.skeletons import dump_skeleton, load_skeleton


def _stored_task_weights(conn: Connection, project_id: int) -> dict[str, float]:
    row = conn.execute(
        select(project_schema.c.document)
        .where(project_schema.c.project_id == project_id)
        .order_by(project_schema.c.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if not row:
        return {}
    try:
        raw = json.loads(row)
    except json.JSONDecodeError:
        return {}
    tasks = raw.get("tasks") if isinstance(raw, dict) else None
    if not isinstance(tasks, list):
        return {}
    weights: dict[str, float] = {}
    for task in tasks:
        if isinstance(task, dict) and isinstance(task.get("key"), str):
            value = task.get("agreement_weight", 1.0)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                weights[task["key"]] = float(value)
    return weights


def build_document(repo: ProjectRepository, *, conn: Connection | None = None) -> ProjectSchemaDocument:
    """The project's current schema document, from the live tables and the latest snapshot's fields."""
    if conn is None:
        with connection() as own:
            return build_document(repo, conn=own)
    project_row = (
        conn.execute(
            select(project.c.setup_type, project.c.schema_version).where(project.c.id == repo.project_id)
        )
        .mappings()
        .one()
    )
    setup_type = repo.setup_type
    media = setup_type.media
    fields, weights = stored_document_fields(conn, repo.project_id)
    task_weights = _stored_task_weights(conn, repo.project_id)

    task_rows = (
        conn.execute(
            select(project_task)
            .where(project_task.c.project_id == repo.project_id, project_task.c.archived_at.is_(None))
            .order_by(project_task.c.position, project_task.c.id)
        )
        .mappings()
        .all()
    )
    class_rows = (
        conn.execute(
            select(project_class)
            .where(project_class.c.project_id == repo.project_id)
            .order_by(project_class.c.position, project_class.c.id)
        )
        .mappings()
        .all()
    )
    by_task: dict[int, list[ClassDoc]] = {}
    for row in class_rows:
        by_task.setdefault(row["task_id"], []).append(
            ClassDoc(
                name=row["name"],
                attributes=load_attribute_schema(row["attributes"], media=media),
                skeleton=load_skeleton(row["skeleton"]),
                hotkey=row["hotkey"],
            )
        )
    tasks = [
        TaskDoc(
            key=row["key"],
            name=row["name"],
            type=row["type_key"],
            config=json.loads(row["config"]) if row["config"] else {},
            classes=by_task.get(row["id"], []),
            position=row["position"],
            agreement_weight=task_weights.get(row["key"], 1.0),
        )
        for row in task_rows
    ]
    from visiofirm.schema.store import column_doc_from_row, column_rows

    columns = [column_doc_from_row(row) for row in column_rows(repo, conn=conn)]
    return ProjectSchemaDocument(
        version=int(project_row["schema_version"] or 1),
        media=media,
        setup_type=str(setup_type),
        tasks=tasks,
        fields=fields,
        columns=columns,
        field_weights=weights,
    )


def read_schema(repo: ProjectRepository, *, version: int | None = None) -> ProjectSchemaDocument:
    if version is None:
        return build_document(repo)
    with connection() as conn:
        current = int(
            conn.execute(select(project.c.schema_version).where(project.c.id == repo.project_id)).scalar_one()
        )
        # The live document is authoritative for the current version; a stored
        # snapshot can lag behind a class/task edit made before the next bump.
        if int(version) == current:
            return build_document(repo, conn=conn)
        row = schema_version_row(conn, repo.project_id, version)
        if row is None:
            raise NotFound("Schema version not found", version=version)
        return ProjectSchemaDocument.model_validate(json.loads(row["document"]))


def list_versions(repo: ProjectRepository) -> list[SchemaVersionOut]:
    with connection() as conn:
        current = int(
            conn.execute(select(project.c.schema_version).where(project.c.id == repo.project_id)).scalar_one()
        )
        rows = (
            conn.execute(
                select(project_schema)
                .where(project_schema.c.project_id == repo.project_id)
                .order_by(project_schema.c.version)
            )
            .mappings()
            .all()
        )
        found = {int(row["version"]): row for row in rows}
        out: list[SchemaVersionOut] = []
        if current not in found:
            doc = build_document(repo, conn=conn)
            out.append(
                SchemaVersionOut(
                    version=current,
                    current=True,
                    tasks=len(doc.tasks),
                    fields=len(doc.fields),
                    columns=len(doc.columns),
                )
            )
        for version in sorted(found):
            row = found[version]
            try:
                doc = ProjectSchemaDocument.model_validate(json.loads(row["document"]))
                tasks, fields, cols = len(doc.tasks), len(doc.fields), len(doc.columns)
            except Exception:  # noqa: BLE001 - an old broken snapshot still lists
                tasks = fields = cols = 0
            created = row["created_at"]
            out.append(
                SchemaVersionOut(
                    version=version,
                    created_at=created.isoformat() if hasattr(created, "isoformat") else created,
                    created_by=row["created_by"],
                    note=row["note"],
                    current=version == current,
                    tasks=tasks,
                    fields=fields,
                    columns=cols,
                )
            )
    return sorted(out, key=lambda item: item.version)


def validate_document(
    repo: ProjectRepository,
    doc: ProjectSchemaDocument,
    *,
    allow_missing_fields: set[str] | None = None,
    allow_missing_tasks: set[str] | None = None,
    existing_columns: Mapping[str, Any] | set[str] | None = None,
    stored: ProjectSchemaDocument | None = None,
) -> None:
    """Check a proposed document against the registry, the media, the field engine and column rules."""
    from visiofirm.services import runs

    validate_template_document(
        doc,
        repo.setup_type.media,
        allow_missing_fields=allow_missing_fields,
        allow_missing_tasks=allow_missing_tasks,
        existing_columns=existing_columns,
        run_ids=runs.known_run_ids(repo),
        stored=stored,
    )


def validate_template_document(
    doc: ProjectSchemaDocument,
    media: str,
    *,
    allow_missing_fields: set[str] | None = None,
    allow_missing_tasks: set[str] | None = None,
    existing_columns: Mapping[str, Any] | set[str] | None = None,
    run_ids: set[str] | None = None,
    stored: ProjectSchemaDocument | None = None,
) -> None:
    """Validate a document against a media. ``stored`` is the project's own, before the change."""
    from visiofirm.services.annotation_tasks import check_combination
    from visiofirm.services.columns import _validate_source

    if doc.media is not None and doc.media != media:
        raise ValidationFailed("The document's media does not match the project", media=media)
    if not doc.tasks:
        raise ValidationFailed("A project keeps at least one task")
    keys = [task.key for task in doc.tasks]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise ValidationFailed("Task keys must be unique", keys=duplicates)
    kinds = []
    for task in doc.tasks:
        kind = get_type(task.type)
        kinds.append(kind)
        if kind.config is not None:
            try:
                kind.config.model_validate(task.config)
            except Exception as exc:  # noqa: BLE001 - pydantic validation error
                raise ValidationFailed(
                    "These options do not suit this annotation type", type=kind.key, config=task.config
                ) from exc
        class_names = [cls.name for cls in task.classes]
        if len(set(class_names)) != len(class_names):
            raise ValidationFailed("Class names must be unique within a task", task=task.key)
        for cls in task.classes:
            parse_field_schema(
                [att.model_dump(mode="json", exclude_none=True) for att in cls.attributes],
                media=media,
            )
    check_combination(media, kinds)

    parse_field_schema([f.model_dump(mode="json", exclude_none=True) for f in doc.fields], media=media)
    check_class_hotkeys(doc, media, stored=stored)
    field_keys = {f.key for f in doc.fields}
    tasks_by_key = {task.key: task for task in doc.tasks}
    for defn in doc.fields:
        if defn.derive is not None:
            target = tasks_by_key.get(defn.derive.task)
            if target is None:
                raise ValidationFailed(
                    "A derived count names an unknown event task", field=defn.key, task=defn.derive.task
                )
            if target.type != "event":
                raise ValidationFailed(
                    "A derived count must name an event task", field=defn.key, task=defn.derive.task
                )
    unknown_weights = sorted(set(doc.field_weights) - field_keys)
    if unknown_weights:
        raise ValidationFailed("field_weights names unknown fields", fields=unknown_weights)

    seen_columns: set[str] = set()
    for column in doc.columns:
        if column.key in seen_columns:
            raise ValidationFailed("Column keys must be unique", column=column.key)
        seen_columns.add(column.key)
        if existing_columns and column.key in existing_columns:
            # An unchanged existing column survives a field/task/class removal
            # under the archive strategy; a changed definition is validated.
            if isinstance(existing_columns, Mapping):
                if column.source == existing_columns[column.key]:
                    continue
            else:
                continue
        _validate_source(column.source, doc, run_ids=run_ids)


def _response_values(conn: Connection, project_id: int) -> list[dict[str, Any]]:
    image_ids = select(image.c.id).where(image.c.project_id == project_id)
    video_ids = select(video.c.id).where(video.c.project_id == project_id)
    rows = conn.execute(
        select(item_response.c["values"]).where(
            or_(item_response.c.image_id.in_(image_ids), item_response.c.video_id.in_(video_ids))
        )
    ).scalars()
    return [load_values(raw) for raw in rows]


def _task_data_count(conn: Connection, task_id: int) -> int:
    total = 0
    for table in (annotation, set_annotation, timeline_item):
        total += int(
            conn.execute(
                select(func.count()).select_from(table).where(table.c.task_id == task_id)
            ).scalar_one()
        )
    return total


def _class_data_count(conn: Connection, task_id: int, cls: str) -> int:
    total = 0
    for table in (annotation, set_annotation, timeline_item):
        total += int(
            conn.execute(
                select(func.count())
                .select_from(table)
                .where(table.c.task_id == task_id, table.c.label == cls)
            ).scalar_one()
        )
    return total


def _class_stored_values(conn: Connection, task_id: int, label: str) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for table, column in (
        (annotation, annotation.c.attributes),
        (set_annotation, set_annotation.c.attributes),
        (timeline_item, timeline_item.c["values"]),
    ):
        for stored in conn.execute(
            select(column).where(table.c.task_id == task_id, table.c.label == label)
        ).scalars():
            values.append(load_values(stored))
    return values


def compute_impact(
    repo: ProjectRepository, current: ProjectSchemaDocument, proposed: ProjectSchemaDocument
) -> list[SchemaImpact]:
    """The destructive differences between two documents, with how much data each touches."""
    impacts: list[SchemaImpact] = []
    old_fields = {defn.key: defn for defn in current.fields}
    new_fields = {defn.key: defn for defn in proposed.fields}
    with connection() as conn:
        values_list = _response_values(conn, repo.project_id)

        def field_affected(key: str) -> int:
            return sum(1 for values in values_list if values.get(key) is not None)

        for key, old in old_fields.items():
            if key not in new_fields:
                affected = field_affected(key)
                impacts.append(
                    SchemaImpact(
                        kind="field_removed",
                        name=key,
                        field=key,
                        affected=affected,
                        message=f"Item field '{key}' is removed; {affected} response(s) carry a value for it.",
                    )
                )
                continue
            new = new_fields[key]
            if old.type != new.type:
                affected = field_affected(key)
                impacts.append(
                    SchemaImpact(
                        kind="field_retyped",
                        name=key,
                        field=key,
                        affected=affected,
                        message=(
                            f"Item field '{key}' changes type from {old.type} to {new.type}; "
                            f"{affected} response(s) carry a value."
                        ),
                    )
                )
                continue
            if old.type in ("select", "choice", "multi"):
                for option in old.options:
                    if option in new.options:
                        continue
                    if old.type in ("select", "choice"):
                        affected = sum(1 for values in values_list if values.get(key) == option)
                    else:
                        affected = sum(
                            1
                            for values in values_list
                            if isinstance(values.get(key), list) and option in values[key]
                        )
                    impacts.append(
                        SchemaImpact(
                            kind="option_removed",
                            name=option,
                            field=key,
                            option=option,
                            affected=affected,
                            message=(
                                f"Option '{option}' is removed from item field '{key}'; "
                                f"{affected} response(s) use it."
                            ),
                        )
                    )

        task_ids = {
            row["key"]: int(row["id"])
            for row in conn.execute(
                select(project_task).where(project_task.c.project_id == repo.project_id)
            ).mappings()
        }
        old_tasks = {task.key: task for task in current.tasks}
        new_tasks = {task.key: task for task in proposed.tasks}
        for key, old in old_tasks.items():
            task_id = task_ids.get(key)
            if key not in new_tasks:
                affected = _task_data_count(conn, task_id) if task_id else 0
                impacts.append(
                    SchemaImpact(
                        kind="task_removed",
                        name=key,
                        task=key,
                        affected=affected,
                        message=f"Task '{key}' is removed; {affected} annotation(s)/label(s) belong to it.",
                    )
                )
                continue
            new = new_tasks[key]
            if old.type != new.type:
                affected = _task_data_count(conn, task_id) if task_id else 0
                impacts.append(
                    SchemaImpact(
                        kind="task_retyped",
                        name=key,
                        task=key,
                        affected=affected,
                        message=(
                            f"Task '{key}' changes type from {old.type} to {new.type}; "
                            f"{affected} annotation(s)/label(s) belong to it."
                        ),
                    )
                )
                continue
            old_classes = {cls.name for cls in old.classes}
            new_classes = {cls.name for cls in new.classes}
            for removed in sorted(old_classes - new_classes):
                affected = _class_data_count(conn, task_id, removed) if task_id else 0
                impacts.append(
                    SchemaImpact(
                        kind="class_removed",
                        name=removed,
                        task=key,
                        affected=affected,
                        message=(
                            f"Class '{removed}' is removed from task '{key}'; {affected} item(s) carry it."
                        ),
                    )
                )
            old_cls_by_name = {cls.name: cls for cls in old.classes}
            new_cls_by_name = {cls.name: cls for cls in new.classes}
            for cls_name, old_cls in old_cls_by_name.items():
                new_cls = new_cls_by_name.get(cls_name)
                if new_cls is None:
                    continue
                old_attrs = {attr.key: attr for attr in old_cls.attributes}
                new_attrs = {attr.key: attr for attr in new_cls.attributes}
                if not old_attrs:
                    continue
                stored_values = _class_stored_values(conn, task_id, cls_name) if task_id else []

                for attr_key, old_attr in old_attrs.items():
                    new_attr = new_attrs.get(attr_key)
                    if new_attr is None:
                        affected = sum(1 for values in stored_values if values.get(attr_key) is not None)
                        impacts.append(
                            SchemaImpact(
                                kind="attribute_removed",
                                name=attr_key,
                                task=key,
                                field=attr_key,
                                affected=affected,
                                message=(
                                    f"Attribute '{attr_key}' is removed from class '{cls_name}' in task "
                                    f"'{key}'; {affected} item(s) carry a value."
                                ),
                            )
                        )
                        continue
                    if old_attr.type != new_attr.type:
                        affected = sum(1 for values in stored_values if values.get(attr_key) is not None)
                        impacts.append(
                            SchemaImpact(
                                kind="attribute_retyped",
                                name=attr_key,
                                task=key,
                                field=attr_key,
                                affected=affected,
                                message=(
                                    f"Attribute '{attr_key}' of class '{cls_name}' in task '{key}' changes "
                                    f"type from {old_attr.type} to {new_attr.type}; {affected} item(s) carry a value."
                                ),
                            )
                        )
                        continue
                    if old_attr.type in ("select", "choice", "multi"):
                        for option in old_attr.options:
                            if option in new_attr.options:
                                continue
                            if old_attr.type in ("select", "choice"):
                                affected = sum(
                                    1 for values in stored_values if values.get(attr_key) == option
                                )
                            else:
                                affected = sum(
                                    1
                                    for values in stored_values
                                    if isinstance(values.get(attr_key), list) and option in values[attr_key]
                                )
                            impacts.append(
                                SchemaImpact(
                                    kind="attribute_option_removed",
                                    name=option,
                                    task=key,
                                    field=attr_key,
                                    option=option,
                                    affected=affected,
                                    message=(
                                        f"Option '{option}' is removed from attribute '{attr_key}' of class "
                                        f"'{cls_name}' in task '{key}'; {affected} item(s) use it."
                                    ),
                                )
                            )
    return impacts


def _archived_key(conn: Connection, project_id: int, key: str, task_id: int) -> str:
    candidate = f"{key[:45]}-archived-{task_id}"
    while conn.execute(
        select(project_task.c.id).where(
            project_task.c.project_id == project_id, project_task.c.key == candidate
        )
    ).first():
        candidate = f"{candidate[:60]}x"
    return candidate


def _sync_classes(
    conn: Connection,
    repo: ProjectRepository,
    task_id: int,
    classes: Sequence[ClassDoc],
    *,
    strategy: str,
    media: str,
) -> None:
    existing_rows = (
        conn.execute(select(project_class).where(project_class.c.task_id == task_id)).mappings().all()
    )
    existing = {row["name"]: row for row in existing_rows}
    desired = {cls.name for cls in classes}
    for row in existing_rows:
        if row["name"] in desired:
            continue
        if strategy == "map":
            for table in (annotation, set_annotation, timeline_item):
                conn.execute(delete(table).where(table.c.task_id == task_id, table.c.label == row["name"]))
            conn.execute(
                delete(video_track).where(
                    video_track.c.video_id.in_(
                        select(video.c.id).where(video.c.project_id == repo.project_id)
                    ),
                    video_track.c.label == row["name"],
                )
            )
        conn.execute(delete(project_class).where(project_class.c.id == row["id"]))
    for position, cls in enumerate(classes):
        attributes = dump_attribute_schema(
            parse_field_schema(
                [a.model_dump(mode="json", exclude_none=True) for a in cls.attributes], media=media
            )
        )
        skeleton = dump_skeleton(cls.skeleton)
        if cls.name in existing:
            conn.execute(
                update(project_class)
                .where(project_class.c.id == existing[cls.name]["id"])
                .values(attributes=attributes, skeleton=skeleton, hotkey=cls.hotkey, position=position)
            )
        else:
            conn.execute(
                insert(project_class).values(
                    project_id=repo.project_id,
                    task_id=task_id,
                    name=cls.name,
                    position=position,
                    attributes=attributes,
                    skeleton=skeleton,
                    hotkey=cls.hotkey,
                )
            )


def _sync_tasks(
    conn: Connection,
    repo: ProjectRepository,
    doc: ProjectSchemaDocument,
    *,
    strategy: str,
    media: str,
) -> None:
    old_rows = (
        conn.execute(
            select(project_task)
            .where(project_task.c.project_id == repo.project_id, project_task.c.archived_at.is_(None))
            .order_by(project_task.c.position, project_task.c.id)
        )
        .mappings()
        .all()
    )
    old_by_key = {row["key"]: row for row in old_rows}
    new_by_key = {task.key: task for task in doc.tasks}

    for key, row in old_by_key.items():
        if key in new_by_key:
            continue
        if strategy == "archive":
            conn.execute(
                update(project_task)
                .where(project_task.c.id == row["id"])
                .values(key=_archived_key(conn, repo.project_id, key, row["id"]), archived_at=_now())
            )
        else:
            conn.execute(delete(project_task).where(project_task.c.id == row["id"]))

    for position, task in enumerate(doc.tasks):
        kind = get_type(task.type)
        config_json = kind.config.model_validate(task.config).model_dump_json()
        name = task.name or kind.label
        old = old_by_key.get(task.key)
        if old is not None and old["type_key"] == task.type:
            conn.execute(
                update(project_task)
                .where(project_task.c.id == old["id"])
                .values(
                    name=name,
                    type_version=kind.version,
                    config=config_json,
                    position=position,
                )
            )
            task_id = int(old["id"])
        else:
            if old is not None:
                if strategy == "archive":
                    conn.execute(
                        update(project_task)
                        .where(project_task.c.id == old["id"])
                        .values(
                            key=_archived_key(conn, repo.project_id, task.key, old["id"]), archived_at=_now()
                        )
                    )
                else:
                    conn.execute(delete(project_task).where(project_task.c.id == old["id"]))
            hidden = conn.execute(
                select(project_task.c.id)
                .where(project_task.c.project_id == repo.project_id, project_task.c.key == task.key)
                .order_by(project_task.c.id)
            ).first()
            if hidden is not None:
                hidden_id = int(hidden[0])
                conn.execute(
                    update(project_task)
                    .where(project_task.c.id == hidden_id)
                    .values(
                        key=_archived_key(conn, repo.project_id, task.key, hidden_id),
                        archived_at=_now(),
                    )
                )
            task_id = int(
                conn.execute(
                    insert(project_task).values(
                        project_id=repo.project_id,
                        key=task.key,
                        type_key=task.type,
                        type_version=kind.version,
                        name=name,
                        config=config_json,
                        position=position,
                    )
                ).inserted_primary_key[0]
            )
        _sync_classes(conn, repo, task_id, task.classes, strategy=strategy, media=media)


def _map_values(conn: Connection, repo: ProjectRepository, doc: ProjectSchemaDocument, version: int) -> None:
    """Reconcile stored responses and timeline values with the new fields/classes."""
    fields = doc.fields
    image_ids = select(image.c.id).where(image.c.project_id == repo.project_id)
    video_ids = select(video.c.id).where(video.c.project_id == repo.project_id)
    rows = (
        conn.execute(
            select(item_response).where(
                or_(item_response.c.image_id.in_(image_ids), item_response.c.video_id.in_(video_ids))
            )
        )
        .mappings()
        .all()
    )
    allowed = {defn.key: set(defn.options) for defn in fields if defn.type == "multi"}
    for row in rows:
        stored = load_values(row["values"])
        for key, choices in allowed.items():
            current = stored.get(key)
            if isinstance(current, list):
                stored[key] = [choice for choice in current if choice in choices]
        values = reconcile_values(fields, stored)
        conn.execute(
            update(item_response)
            .where(item_response.c.id == row["id"])
            .values(
                values=dump_values(values) or "{}",
                schema_version=version,
                updated_at=_now(),
            )
        )
    tasks = {
        row["key"]: row
        for row in conn.execute(
            select(project_task).where(
                project_task.c.project_id == repo.project_id, project_task.c.archived_at.is_(None)
            )
        ).mappings()
    }
    class_attrs: dict[tuple[int, str], list[AttributeDef]] = {}
    for task in doc.tasks:
        task_row = tasks.get(task.key)
        if task_row is None:
            continue
        for cls in task.classes:
            class_attrs[(int(task_row["id"]), cls.name)] = [
                attr for attr in cls.attributes if attr.scope != "track"
            ]
    # Reconcile object attributes on final annotations and annotation-set rows.
    ann_rows = conn.execute(
        select(annotation.c.id, annotation.c.task_id, annotation.c.label, annotation.c.attributes)
        .join(image, image.c.id == annotation.c.image_id)
        .where(image.c.project_id == repo.project_id, annotation.c.attributes.is_not(None))
    ).all()
    for row_id, task_id, label, stored in ann_rows:
        attrs = class_attrs.get((int(task_id), label))
        if attrs is None:
            continue
        old_values = load_values(stored)
        new_values = reconcile_values(attrs, old_values)
        if new_values != old_values:
            conn.execute(
                update(annotation).where(annotation.c.id == row_id).values(attributes=dump_values(new_values))
            )
    set_rows = conn.execute(
        select(
            set_annotation.c.id, set_annotation.c.task_id, set_annotation.c.label, set_annotation.c.attributes
        )
        .join(annotation_set, annotation_set.c.id == set_annotation.c.set_id)
        .join(image, image.c.id == annotation_set.c.image_id)
        .where(image.c.project_id == repo.project_id, set_annotation.c.attributes.is_not(None))
    ).all()
    for row_id, task_id, label, stored in set_rows:
        attrs = class_attrs.get((int(task_id), label))
        if attrs is None:
            continue
        old_values = load_values(stored)
        new_values = reconcile_values(attrs, old_values)
        if new_values != old_values:
            conn.execute(
                update(set_annotation)
                .where(set_annotation.c.id == row_id)
                .values(attributes=dump_values(new_values))
            )
    tl_rows = (
        conn.execute(
            select(timeline_item)
            .join(video, video.c.id == timeline_item.c.video_id)
            .where(video.c.project_id == repo.project_id)
        )
        .mappings()
        .all()
    )
    for row in tl_rows:
        attrs = class_attrs.get((int(row["task_id"]), row["label"]))
        if attrs is None:
            continue
        values = reconcile_values(attrs, load_values(row["values"]))
        conn.execute(
            update(timeline_item)
            .where(timeline_item.c.id == row["id"])
            .values(
                values=dump_values(values) or "{}",
                schema_version=version,
                updated_at=_now(),
            )
        )


def apply_schema(
    repo: ProjectRepository,
    body: SchemaUpdate,
    *,
    user_id: int | None = None,
    jobs: Any = None,
    initial: bool = False,
) -> SchemaApplyResult:
    """Validate, preview or apply a schema change, with impact preview and 409 until confirmed."""
    from visiofirm.services import columns as columns_service

    proposed = body.document
    current = build_document(repo)
    old_fields = {defn.key for defn in current.fields}
    new_fields = {defn.key for defn in proposed.fields}
    old_tasks = {task.key for task in current.tasks}
    new_tasks = {task.key for task in proposed.tasks}
    validate_document(
        repo,
        proposed,
        allow_missing_fields=old_fields - new_fields,
        allow_missing_tasks=old_tasks - new_tasks,
        existing_columns={column.key: column.source for column in current.columns},
        stored=current,
    )
    version = current.version
    impact = [] if initial else compute_impact(repo, current, proposed)

    proposed_document = proposed.model_copy(update={"version": version})
    if body.dry_run:
        return SchemaApplyResult(
            applied=False,
            dry_run=True,
            requires_confirmation=bool(impact),
            schema_version=version,
            document=proposed_document,
            impact=impact,
        )
    if impact and not body.confirm:
        raise Conflict(
            "This schema change removes or retypes data; preview the impact and resend with confirm=true",
            impact=[item.model_dump(mode="json") for item in impact],
            requires_confirmation=True,
            current_version=version,
            strategies=["archive", "map"],
        )

    strategy = body.strategy
    if impact and strategy not in ("archive", "map"):
        raise ValidationFailed("Choose archive or map for a destructive schema change", strategy=strategy)
    media = repo.setup_type.media

    with transaction() as conn:
        if not initial and schema_version_row(conn, repo.project_id, version) is None:
            from visiofirm.schema.store import insert_schema_version

            insert_schema_version(conn, repo.project_id, version, current, note="initial", created_by=user_id)
        _sync_tasks(conn, repo, proposed, strategy=strategy, media=media)
        new_version = 1 if initial else version + 1
        if strategy == "map":
            _map_values(conn, repo, proposed, new_version)
        recompute_keys = columns_service.sync_columns_conn(conn, repo.project_id, proposed)
        if impact:
            # A destructive change can drop or reconcile values feeding any
            # column source (counts, aggregates, agreements), not only the
            # columns whose own definition changed.
            for column in proposed.columns:
                if column.key not in recompute_keys:
                    recompute_keys.append(column.key)
        resolved_columns = [
            column.model_copy(update={"format": proposed.resolve_format(column), "position": index})
            for index, column in enumerate(proposed.columns)
        ]
        stored = proposed.model_copy(
            update={
                "version": new_version,
                "media": media,
                "setup_type": str(repo.setup_type),
                "columns": resolved_columns,
            }
        )
        from visiofirm.schema.store import insert_schema_version

        insert_schema_version(conn, repo.project_id, new_version, stored, note=body.note, created_by=user_id)

    job_id = columns_service.schedule_recompute(jobs, repo, recompute_keys)
    if not initial:
        events.emit(
            "schema.updated",
            project_id=repo.project_id,
            target=str(new_version),
            version=new_version,
            note=body.note or "",
            tasks=len(stored.tasks),
            fields=len(stored.fields),
            columns=len(stored.columns),
        )
    return SchemaApplyResult(
        applied=True,
        dry_run=False,
        requires_confirmation=False,
        schema_version=new_version,
        document=stored,
        impact=impact,
        recompute_job_id=job_id,
    )


def record_change(
    repo: ProjectRepository,
    *,
    note: str | None = None,
    created_by: int | None = None,
) -> ProjectSchemaDocument:
    """Bump the schema version after a task, class-schema or column change through another API."""
    from visiofirm.schema.store import bump_schema_version

    return bump_schema_version(repo, None, note=note, created_by=created_by)


__all__ = [
    "apply_schema",
    "build_document",
    "compute_impact",
    "list_versions",
    "read_schema",
    "record_change",
    "validate_document",
    "validate_template_document",
]
