# Fields, metadata and custom columns

Every project, whatever its annotation type, can carry extra structured data
beside the objects: **item fields** (one value per image or video per
annotation set), **item metadata** (read-only values imported with the
media), **video timeline events and segments**, and up to **10 custom grid
columns** computed from any of them. Object attributes on a class use the same
field engine ([Attributes](attributes.md)).

## Item fields

An item field is a typed value on each item: time of day, pick status, number
of packs, a date, a rating, notes. The types are:

| Type | Value | Options |
|---|---|---|
| `number` | any finite number | `min`, `max` |
| `count` | whole number, 0 or more | `min`, `max`, `derive` from an event task |
| `text` | string | `pattern` (regular expression, matched whole) |
| `choice` (alias `select`) | one of `options` | `options` |
| `multi` | a list of `options` | `options` |
| `boolean` (alias `bool`) | true or false | |
| `rating` | whole number, 1–5 by default | `min`, `max` |
| `date` | `YYYY-MM-DD` | `tolerance` (days) for agreement |
| `datetime` | ISO 8601 date-time, its offset from UTC under 16 hours | `tolerance` (days) for agreement |

Ranges may be written `min`/`max` or `range: [min, max]`. Common options: `required` (blocking validation when empty), `default`, `hotkey`
(`1`–`9`, or `shift+1`), `group` (side-panel group), `description`,
`show_if` (one level: `{"field": "pick_status", "equals": "P"}` or
`{"field": "pick_status", "in": ["P", "X"]}`), and
`default_from: "meta.<key>"` to start a new answer from an item metadata key.
Defaults are filled only while a field is visible (`show_if` matches); an
explicit `default` wins over `default_from`. A required `boolean` must be
`true` to count as answered.
A `count` field can derive from a video event task with
`derive: {"task": "case_placed", "mode": "must_match"}` (a mismatch blocks) or
`"suggest"` (a mismatch is only a warning).

Fields are edited on **Settings → Tasks & fields**, through
`GET/PUT /api/v1/projects/{name}/schema`, the SDK
(`project.fields.add(Choice("time_of_day", ["day", "dusk", "night"], required=True))`)
or the assistant/MCP tools (`add_field`, `set_schema`). Image "tags" are simply
choice or multi item fields shown in the editor's bottom bar.

### Responses and validation

An item's answers are read and written with
`GET/PUT /api/v1/projects/{name}/items/{item_id}/response?set=` (an image id,
or a video id on a video project; `set=0` is the final answer, an annotation
set id a person's own pass). The response carries the fields, the video events
and segments, and an `ETag`; send it back as `If-Match` to refuse a write on
stale data. A set's response follows the set's access rules: only its owner
writes it, and blind mode hides another person's unsubmitted set (404).

`POST /api/v1/projects/{name}/items/{item_id}/response:validate` validates a
candidate without saving. Issues are `blocking` or `warning`; a blocking issue
refuses the write (400 with `context.issues`) unless `draft=true`, which
downgrades missing required fields and `must_match` count mismatches to
warnings. Every write and read returns the validation results for inline
display and the summary chip.

## Item metadata

Metadata is read-only context imported with the media or patched later:

- **On upload**: include `metadata.csv`, `metadata.json`, `meta.csv`,
  `meta.json` or any `*.meta.json` / `*.meta.csv` sidecar in the upload.
  A CSV has a filename column (`filename`, `file`, `item`, `name`, `image` or
  `video`) and one column per key. JSON is `{filename: {key: value}}`, a list
  of rows, or `{"items": [...]}`.
- **Single item**: `PATCH /api/v1/projects/{name}/items/{item_id}/meta` with
  `{"meta": {"device": "TC52"}, "replace": false}`; a null value removes a key.
- **Many items**: `POST /api/v1/projects/{name}/items/meta` with
  `{"items": [{"filename": "pick_0412.mp4", "meta": {...}}], "merge": true}`.

Metadata is usable as a column source (`{"type": "meta", "meta": "device"}`)
and via `default_from` — the pack-picks template fills its `device` field from
`meta.device`.

## Video timeline items: events and segments

Video projects can have tasks of the annotation types `event` (a moment at a
frame) and `segment` (a start and end frame). Each timeline item has a label
that is a class of its task, and values for that class's attributes:

```json
{
  "values": {"pick_status": "P", "cases_placed": 2, "packs_on_screen": 7},
  "events": [
    {"label": "case_placed", "frame": 31, "values": {"size": "M", "hand": "left"}},
    {"label": "case_placed", "frame": 72, "values": {"size": "M", "hand": "right"}}
  ],
  "segments": [
    {"label": "hands_occluded", "frame": 80, "end_frame": 98}
  ]
}
```

Items are stored by frame and returned with `seconds` and `end_seconds`
(frame ÷ fps). A `count` field derived from an event task can use `must_match`
or `suggest`. The editor timeline draws events and segments as lanes under the
tracks (see [Templates](templates.md) for the pack-picks example).

## Custom grid columns

Up to **10** custom columns sit on top of the built-in grid columns. Each has
a key, a name, a source, a format, and flags for sortable, filterable, shown
in the grid and **shown in the editor**. Sources:

| Source | Example | Value |
|---|---|---|
| `field` | Time of day | The item field's value (editable in the editor) |
| `meta` | Camera | An item metadata key (read-only) |
| `count` | Pedestrians | Number of objects in a task and class, or its timeline items |
| `agreement` | Agreement · Pose | Per-task or per-field agreement between passes (0..1) |
| `aggregate` | Out-of-stock, Signs read | `count`, `mean`, `sum`, `min`, `max`, `ratio` over an attribute, `text_ratio` / `text_count` over OCR text |
| `prediction` | Max confidence | `max_confidence`, `mean_confidence`, `min_confidence` or `count` of a task's suggestions, of every run or one `run_id` (see [Model runs and evaluation](evaluation.md)) |

A column source is JSON with a `type`:

```json
{"type": "count", "task": "pose", "cls": "person"}
{"type": "aggregate", "task": "price_tags", "op": "text_ratio"}
{"type": "field", "field": "cases_placed"}
{"type": "meta", "meta": "device"}
```

Manage them with `GET/POST/PATCH/DELETE /api/v1/projects/{name}/columns`
(11th answers 422) or the SDK's `project.columns.add(Column.count("Pedestrians",
task="pose", cls="person"), show_in_editor=True)`. Values are materialised in
`column_value` (a number for sorting and ranges, a display string); item saves
refresh them in the same transaction, and a definition change recomputes them
in a background job shown in the activity tray.

### Sorting and filtering the image browser

`/api/v1/projects/{name}/images/page` accepts:

- `columns=pedestrians,time_of_day` — which custom columns to include in each
  item's `columns` map (all when omitted, none when empty);
- `sort=col:<key>` or `sort=-col:<key>` — sort by a custom column (nulls last);
- `filter=col.<key>[__op]=value` (repeatable) — ops `eq`, `ne`, `in`, `gte`,
  `gt`, `lte`, `lt`, `contains`, `has` (an exact choice in a multi field's
  list), `exists`. The same filters work on video item queries in the agent's
  `query_items` tool. For example
  `filter=col.pedestrians__gte=2&filter=col.time_of_day=dusk,night`. A parameter
  is split at its commas with `eq` and `in`; for a value that has a comma in it,
  use a rule of a filter tree with a list:
  `{"key": "col", "column": "time_of_day", "op": "in", "value": ["dusk", "night"]}`.
  In the SDK's and the agent's `where`, a list does the same:
  `{"col.time_of_day__in": ["dusk", "night"]}`, with `eq`, `ne` and `in`.

`/images/counts` applies the same filters, and each person's visible columns
and order stay in their own saved grid view (`grid:<project>`).

## API, SDK, MCP and CLI

- API: `/projects/{name}/schema`, `/schema/versions`,
  `/items/{item_id}/response`, `/response:validate`, `/items/{item_id}/meta`,
  `/items/meta`, `/columns`.
- SDK: `from visiofirm.schema import Number, Count, Choice, Multi, Text, Bool,
  Rating, Date, Event, Segment, Column`; `project.fields.add(...)`,
  `project.columns.add(...)`, `item.response()`, `item.respond(values=, events=)`,
  `item.meta`; `project.items(where={"col.pedestrians__gte": 2}, order="-col:vehicles")`.
- MCP/assistant: `get_schema`, `set_schema` (`dry_run`), `add_field`,
  `add_column`, `get_response`, `write_response`, `set_meta`, `query_items`.
- CLI: `visiofirm fields`, `visiofirm columns`, `visiofirm response`.

## Editing the schema on Settings → Tasks & fields

The **Tasks & fields** page edits the project's `project.json` in two views:

- **Builder**: the tasks on the left (add a type from the registry, rename,
  reorder, archive or delete) and the fields outline on the right -- item
  fields with their type, options, required flag, hotkey, group, default,
  `default_from`, `show_if`, `derive` and agreement weight; and each task's
  classes with their attributes, skeletons and agreement weight. Use
  **Add field**, **Edit** and **Remove** on an item field or attribute, or the
  **Class** and **Skeleton** buttons on a task. Attributes, skeletons and
  [class keys](#class-keys) are
  edited in the same project document, so they take part in the impact preview.
  The dialog of a field asks for its name, its type and, for a choice, its
  values; everything else is under *More settings*. A space in the name becomes
  an underscore. Its **Save** stores the field at once; beside other unsaved
  changes it adds the field to them.
- **JSON**: the typed `project.json` document itself. Edit it, switch back to
  the builder or press **Save changes**. A syntax or shape error is shown under
  the box before anything is sent.

The toolbar exports and imports `project.json`, copies the schema from another
project of the same media (**Copy from project…**) and saves the working schema
as a template (**Save as template**). Everything but a field's
own dialog changes on the server only with **Save changes**; additive edits apply at once and bump the schema version.
If somebody else changed the schema since you opened the page, the save is held
back: the page shows your changes on top of theirs, to look over and save again.
Removing or retyping a field, option, task, class or attribute returns the
API's `409` with its impact preview: the dialog lists every affected value and
asks for **Archive** (keep old values, archive removed tasks) or **Map** (drop
or reconcile values that no longer fit). A change to a column definition
starts a background recompute job in the activity tray. **Schema versions**
lists every snapshot with its date, note and counts; an older version opens
read-only in the JSON tab.

The **Grid columns** table shows the project's custom columns with source,
format, sortable, filterable, grid and editor switches, and a `N of 10`
counter. **Add column** and **Edit** open the source pickers described below;
**Remove** asks first. An item field's **Weight** and a task's **Weight** set
the agreement weights used by Compare.

### Class keys

Each class shows the key that picks it in the editor: its place in the list for
the first nine (dimmed), or a key of its own. Press it, then the key you want:
a letter or <kbd>1</kbd>–<kbd>9</kbd>, alone or with <kbd>Shift</kbd>. It is
checked at once, and stored with **Save changes** as the class's `hotkey` in
`project.json`:

```json
{"name": "traffic light", "hotkey": "shift+t"}
```

A key is refused when another class of the task, an item field or a default
shortcut of the task's editor has it, and the message names which. A key a
class has for itself comes before the place digit of another class. A field's
`hotkey` of a bare digit is <kbd>Alt</kbd> with it, so that digit stays free.

The video editor has every task in hand at once, and lists the classes of the
one whose shapes are drawn (the first task of a project with only events and
segments). Only those classes take keys, and theirs are checked against every
task's shortcuts: <kbd>M</kbd> belongs to the events once there is an event
task, and adding one is refused while a class has that key. From code:
`PUT /projects/{name}/classes/{class}/schema`,
`project.class_schema(name, hotkey="shift+t")`, or the assistant's
`set_class_style`.

## In the editor

With item fields in a project, the side panel grows a **Fields** rail button.
The pane opens with **Columns shown in the editor**: field-backed columns are
editable there, while metadata and computed columns are read-only and refresh
as you draw. Below it, item fields are grouped by `group` and rendered with a
widget per type (steppers for numbers and counts, a VisioFirm select for
choice and multi, a checkbox for boolean, a 1–5 rating, date and date-time
inputs); `show_if` fields hide until their condition matches; required markers,
`from meta.<key>` badges and hotkeys (Shift+1–9 for item fields) sit beside
the labels. Item metadata appears as chips under **Metadata**.

Choice and multi-choice fields in the group `Tags` appear as chips in the
editor's bottom bar (Shift+1–9 can also toggle or cycle a field with that
hotkey). Edits are saved as drafts as you work and saved for real with the
image; a blocking issue (a missing required value, a `must_match` count
mismatch) is shown inline on the field and stops **Approve** with a note. The
validation chip beside the save chip summarises the state ("All required
fields set", a warning count or a field issue count) and clicking it jumps to
the fields pane.

## Custom columns in the image browser

The **Columns** picker lists built-in columns and a **Custom · N of 10**
section for the project's custom columns (with a **Manage** link to the
schema settings), followed by cards-per-row and reset. Each person's visible
set and order are stored in their own saved view.

The answers to choice and multi-choice fields show as coloured **tags**: in the
column made for the field, or else together in the built-in **Tags** column,
which needs no setting up. They are the final answers, not those of one
person's pass. `GET /projects/{name}/images/page` and the assistant's
`query_images` give all final answers as `fields`.

Until you choose columns yourself, the list leaves out built-in columns that
no image loaded so far has a value for, and brings them back once one has. The
filename stays in sight while you scroll sideways.

In the list layout, clicking a custom column's header sorts by it (ascending,
descending, off); the filter button opens a typed filter for that column:
a min/max range for numbers, counts, ratios, percentages and booleans, option
chips for choice fields (contains chips for multi-choice), a W4 date range for
date and date-time columns, or contains/equals/is-not for text. Applied
filters appear as removable chips beside the filters and refresh both the
page and the matching count.

Dates and date-times compare as moments, whatever time zone each was written
in; one without a zone is UTC. A bare date in a filter is that whole day in
UTC, so *to 2026-03-01* includes the evening of the 1st. The same holds for
`field` rules on a `date` or `datetime` field and for sorting by such a
column. Free metadata (`meta` rules) has no type and compares as text: make it
a field or a date column to filter it by time.
