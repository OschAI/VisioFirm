# `project.json` reference

Every project has a schema document, **`project.json`**, read and written by
`GET/PUT /api/v1/projects/{name}/schema`. It holds the project's tasks (each
with its classes and object attributes), its item fields, its custom columns
and the agreement weights. Templates are simply saved `project.json` documents
([Templates](templates.md)).

```json
{
  "version": 4,
  "media": "image",
  "setup_type": "Multi-task",
  "tasks": [
    {
      "key": "vehicles",
      "name": "Vehicles",
      "type": "box",
      "config": {},
      "position": 0,
      "agreement_weight": 1.0,
      "classes": [
        {
          "name": "car",
          "attributes": [
            {"key": "occluded", "type": "bool", "hotkey": "1"}
          ],
          "skeleton": null
        }
      ]
    }
  ],
  "fields": [
    {"key": "time_of_day", "type": "select", "options": ["day", "dusk", "night"], "required": true}
  ],
  "columns": [
    {"key": "pedestrians", "name": "Pedestrians",
     "source": {"type": "count", "task": "vehicles", "cls": "person"},
     "format": "number", "sortable": true, "filterable": true,
     "show_in_grid": true, "show_in_editor": false}
  ],
  "field_weights": {"time_of_day": 1.0}
}
```

## Tasks

| Field | Meaning |
|---|---|
| `key` | Stable task key used in URLs, filters and exports (`^[a-z0-9][a-z0-9_-]{0,63}$`) |
| `name` | Display name (the type's label when omitted) |
| `type` | An annotation type key from `GET /api/v1/annotation-types` (`box`, `obb`, `polygon`, `classification`, `keypoints`, `polyline`, `point`, `text_region`, `event`, `segment`, plugins) |
| `config` | The type's per-task options (skeleton, OCR defaults...) |
| `classes` | Each class's `name`, `attributes` (object attributes, the shared field engine) and `skeleton` |
| `position` | Order in the task switcher |
| `agreement_weight` | Weight of the task's agreement in the combined score (default 1) |

## Item fields

`fields` is a list of field definitions (types and options in
[Fields, metadata and custom columns](fields-columns.md#item-fields)).
`field_weights` scales each field's agreement in the combined score (1 when
omitted).

## Custom columns

Each column has `key`, `name`, `source`, `format` (omitted derives it), and
`sortable`, `filterable`, `show_in_grid`, `show_in_editor`. At most **10**
columns per project. Sources are discriminated by `type`:

- `field`: `{"type": "field", "field": "<item field key>"}`
- `meta`: `{"type": "meta", "meta": "<metadata key>"}`
- `count`: `{"type": "count", "task": "<task key>", "cls": "<class or null>"}`
- `agreement`: `{"type": "agreement", "task": "<task key>"}` or `{"type": "agreement", "field": "<field key>"}`
- `aggregate`: `{"type": "aggregate", "task": "<task key>", "cls": null, "field": "<attribute key>", "op": "count|mean|sum|min|max|ratio|text_ratio|text_count"}`
- `prediction`: `{"type": "prediction", "task": "<task key>", "stat": "max_confidence|mean_confidence|min_confidence|count", "run_id": null}`

## Versions and destructive changes

Each accepted change stores a snapshot in `project_schema` and increments
`project.schema_version`; `GET /api/v1/projects/{name}/schema/versions` lists
them and `?version=N` reads an old snapshot.

Additive changes (adding a task, class, field, option, column) apply at once.
Destructive changes — removing an item field, removing a select/multi option,
removing a task or class, removing/retyping a class attribute or removing one
of its options, or changing a field's or task's type — return
**409** with an `impact` preview (what is removed and how many responses,
annotations or labels carry it) unless the request confirms:

```json
{"document": {...}, "confirm": true, "strategy": "archive"}
```

- `dry_run: true` returns the preview without changing anything, which is how
  the assistant drafts schemas for review (`set_schema`).
- `strategy: "archive"` keeps old response values and timeline values intact,
  archives removed or retyped tasks under a suffixed key, and removes only the
  schema definition.
- `strategy: "map"` reconciles stored values against the new fields and class
  attributes (dropping values that no longer fit), deletes the data of
  removed/retyped tasks and classes (including their video tracks), and records
  the new schema version on the migrated responses and timeline items.
  Destructive changes recompute every custom column, because counts,
  aggregates and agreements can depend on the removed data.
- Impact kinds: `field_removed`, `field_retyped`, `option_removed`,
  `task_removed`, `task_retyped`, `class_removed`, `attribute_removed`,
  `attribute_retyped`, `attribute_option_removed`.
- Task/class CRUD (add, reorder, rename, merge, delete, class schema) also
  bumps the version. `GET /schema` and `?version=<current>` read the live
  document; older versions read their stored snapshot.

A `PUT` replaces the whole document, so one you read a while ago takes away
what others added since. `GET /schema` gives an `ETag`; send it back as
`If-Match`, and the change is refused with `412 stale` if the schema changed in
between; without it, the last write wins. `PUT .../classes/{class}/schema` takes
the same tag. The SDK takes the version: `project.set_schema(doc, if_match=str(doc.version))`.

Every response records the schema version it was written against
(`schema_version`, alongside `current_schema_version` on reads).

## Import and export

Read `GET /projects/{name}/schema` and write the document to another project
with `PUT /projects/{name}/schema` (or `project.copy_schema_from("Other")`), or
save it as a template (`POST /api/v1/templates`). Built-in templates live in
`GET /api/v1/templates`.
