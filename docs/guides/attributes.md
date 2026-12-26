# Attributes

Attributes are typed, per-object values that the editor asks for whenever an
object of a class is selected: whether a person is occluded, what they are
doing, a free transcription, a count, a note. They belong to the **class**, so
every label of a class is asked the same questions, and they are stored with
the annotation as JSON.

In image projects they work on every task: boxes, polygons, keypoints,
polylines and points. In video projects they work on boxes, polygons and
keypoints, either **per track** or **per frame**.

## Defining attributes

**Settings → Tasks & fields** edits every class's attributes with the rest of
the project's schema. For one class, open **Settings → Classes**: press the sliders button beside a class (**Edit
attributes and skeleton**) and add rows to the table. It asks for a name, a type
and the values to choose from; **More settings** shows the rest:

| Field | Meaning |
|---|---|
| **Name** | Its key: letters, digits, `-` and `_`, where a space becomes `_`; used in the value and in `attr.<key>` filters |
| **Type** | `select` (one choice), `multi` (several choices), `bool` (checkbox), `number`, `text` |
| **Values** | For `select` and `multi`: comma-separated choices |
| **Default** | Value a new object starts with (a bool as `true`/`false`, a multi as comma-separated choices) |
| **Required** | Approving an object with no value for it is refused. A required checkbox must be checked. |
| **Hotkey** | `Alt+1` to `Alt+9`: toggles a `bool` attribute, or cycles a `select`, in the editor |
| **Scope** | `frame`: one value per annotation (each frame in video). `track` (video only): one value for the whole track, stored on `video_track` and changing every frame |

The same schema can be read and written through the API:

```http
GET /api/v1/projects/{name}/classes/{class}/schema?task=pose
PUT /api/v1/projects/{name}/classes/{class}/schema?task=pose
Content-Type: application/json

{
  "attributes": [
    {"key": "occluded", "type": "bool", "hotkey": "1"},
    {"key": "activity", "type": "select", "options": ["Standing", "Walking"], "required": true},
    {"key": "carrying", "type": "multi", "options": ["newspaper", "bag"]},
    {"key": "note", "type": "text"}
  ]
}
```

An omitted field keeps its current value; `attributes: []` clears the list.
Values are checked on the server: an unknown key, a choice outside `options`,
a wrong type, or a missing required value on approval is refused with a clear
message. Removing an attribute or option from a schema drops that value from
stored objects, and relabelling an object reconciles its values with the new
class's schema.

## Filling them in the editor

Select an object: the **Objects** pane of the right panel, which stands open in
such a project, shows the class's attributes under **Attributes**. `select`, `multi`, `number` and `text` use
VisioFirm's own controls; a checkbox (or select) with a hotkey toggles or cycles with `Alt`+its
digit while the object is selected (and when it has no such hotkey, `Alt`+digit
still switches tasks in a multi-task project).

A **required** attribute blocks **Approve**: the object is selected, the field
marked and focused, and a note in the activity tray says what is missing. Draft
saves are still allowed, so work in progress is never lost.

Defaults are applied on save when a value is not given. A text attribute is a
free transcription on any object, in any project; for full OCR projects VisioFirm has an OCR project type of its own.

## On video: per track and per frame

A video object is a persistent track (see [Video](video.md#persistent-tracks)).
The selected object's panel on the left shows two forms:

- **Per track** (`scope: track`): one value for the whole track, stored on
  `video_track`; editing it changes every frame;
- **Per frame** (`scope: frame`): stored on each frame's annotation. Editing it
  on frame *n* applies to **this frame**, **until the next change** (the
  default), or **to the track end**, chosen above the form.

Interpolated and tracked frames inherit the per-frame values of the keyframe
before them. The timeline draws one lane per attribute under its track: a bar
for a per-track value, coloured segments with their values for per-frame ones.
Drag a segment boundary to move when a value starts.

```http
PATCH /api/v1/projects/{name}/tracks/{id}/attributes
Content-Type: application/json

{"key": "activity", "value": "Walking", "from_frame": 40, "until": "next"}
```

`until` is `"next"`, `"end"` or `"frame"`; a `null` value clears the attribute.
`PATCH /api/v1/projects/{name}/tracks/{id}` changes a track's label or its
per-track values, `POST /api/v1/projects/{name}/videos/{id}/tracks` starts a
track and `GET .../videos/{id}/tracks` lists a video's tracks. In Python,
`track.set("activity", "Walking", from_frame=40, until="next")` on a
`project.tracks(video_id)` track; from an agent, `list_tracks`,
`set_track_attribute`, `create_track` and `update_track`.

## Filters

Image lists accept `attr.<key>=<value>` query parameters, combined with AND:

```
GET /api/v1/projects/{name}/images?attr.occluded=true&attr.activity=Standing
GET /api/v1/projects/{name}/images/page?attr.carrying=newspaper
```

A `bool` filter takes `true`/`false`, a `number` a number, `select` and `text`
the exact string, and `multi` one of its choices. An unknown key is a 400, so
typos surface at once. In Python:

```python
for image in project.images(where={"attr.occluded": "true"}):
    print(image.filename, image.annotations().annotations[0].attributes)
```

## From the API, SDK and agents

| | REST | Python SDK |
|---|---|---|
| Read or set a class schema | `GET` / `PUT /projects/{name}/classes/{class}/schema` | `project.class_schema("person", attributes=[...], skeleton=...)` |
| Attribute values on an annotation | `attributes` in `AnnotationIn` / `AnnotationOut` | `Box(..., attributes={...})`, `Polygon`, `Keypoints`, or a dict `{"label": ..., "attributes": ...}` |
| Edit one annotation's attributes | `PATCH /projects/{name}/annotations/{id}` with `attributes` | `project.update_annotation(id, attributes={...})` |
| Read or edit video tracks | `GET`/`POST /projects/{name}/videos/{id}/tracks`, `PATCH /projects/{name}/tracks/{id}`, `PATCH .../tracks/{id}/attributes {key, value, from_frame, until}` | `project.tracks(video_id)`, `track.set(...)` |
| Filter images | `attr.<key>=<value>` | `project.images(where={"attr.<key>": "value"})` |
| MCP / assistant tool | `set_attributes`, `update_annotation` | `client.call_tool("set_attributes", ...)` |

The assistant's `write_predictions` tool accepts `attributes` on each
suggestion too; empty values are shown in the editor for a person to fill.

## Exports and imports

Attributes travel with each annotation in every format that can carry them:

- **COCO**: `"attributes": {"key": "value"}` on each annotation. COCO video
  merges a track's per-track values with each frame's per-frame values.
- **Pascal VOC**: `<attributes><attribute><name>…</name><value>…</value></attribute></attributes>` inside `<object>`.
- **CSV**: one column per attribute key, after the geometry columns.
- **VisioFirm JSONL / Parquet**: each object carries `attributes` when it has any; in a video
  they are the track's per-track values merged with the frame's.

Importing a COCO file reads `attributes` and keeps the values whose key the
class defines, ignoring unknown keys and invalid values. See
[Exporting](exporting.md) and [Importing data](importing.md).
