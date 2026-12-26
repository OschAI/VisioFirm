# Tasks and multi-task projects

A project asks its annotators for one or more **tasks**. Each task has an
**annotation type** (box, rotated box, polygon, image classification...), its
own classes and its own exports. A project made from one of the familiar
types -- `Bounding Box`, `Segmentation`, `Classification` and the others -- is
a **preset**: a project with one task of the matching type. It works exactly
as it always has.

A **Multi-task** project mixes several tasks on the same images: boxes around
the vehicles, polygons around the road signs and a class for the weather of
each picture, say.

| Preset | Its task's type |
|---|---|
| Bounding Box, Video Detection | `box` |
| Video Keypoints | `keypoints` |
| Oriented Bounding Box | `obb` (rotated box) |
| Segmentation, Video Segmentation | `polygon` |
| Classification | `classification` (one per image) |
| Keypoints, Polyline, Point | `keypoints`, `polyline`, `point` (registry types; on images keypoints can be a Multi-task project, on video the Video Keypoints preset) |
| Semantic Segmentation | `mask` |
| 3D Bounding Box, 3D Scene | `box3d` |
| Text Recognition (OCR) | `text_region` ([OCR projects](ocr.md)) |

In 2.0, boxes, rotated boxes, polygons, image classification, keypoints,
polylines and points can share an image project ([keypoints and skeletons](keypoints.md)).
A video project can hold several tasks too: boxes, polygons, keypoints, and
[events and segments](video.md) on its timeline. Start it from a video preset
and add the others. A semantic mask and a 3D box keep a project of their own.

## Creating a multi-task project

On **New project**, pick **Several tasks**. Instead of one list of classes the
form asks for the tasks: a type, a name and classes for each. It starts you
with two, *Objects* (boxes) and *Weather* (image classification); change them,
add more or remove one. Each task's key, used by the API and in exports, is
made from its name: *Traffic signs* is `traffic-signs`.

## Working on one task at a time

With several tasks the editor shows a **task switcher** above the image: one
chip per task, with how many objects it has on this image (or, for an image's
class, the class it carries). Click a chip, or press <kbd>Alt</kbd>+<kbd>1</kbd>
to <kbd>Alt</kbd>+<kbd>9</kbd>, to work on that task. The tool rail, the class
bar (titled with the task's name), the shortcuts card and AI pre-annotation all
follow the active task: the rectangle tool for a box task, the polygon and
one-click tools for a polygon task, the class bar alone for an image's class.

**Other tasks** on the right of the switcher says how the other tasks' objects
show:

- **Hidden**: not at all;
- **Dimmed** (the default): faded, and a click goes through them;
- **Full**: as they are; clicking one selects it and switches to its task.

**Approve** saves every task's annotations on the image at once.

## Managing tasks

**Settings → Tasks & fields** lists the project's tasks with their type,
classes, the formats they export to and their <kbd>Alt</kbd> shortcut.
Rename a task in place, move it up or down (which changes its shortcut), or:

- **Add task**: pick a type. *Objects on the image* and *One per image* are the
  types that can join this project; *Not in this project* lists the others with
  the reason (a video project's, one that keeps a project of its own, or one
  this project's tasks cannot share with);
- **Archive**: hides the task from the editor, exports and the API's reads,
  and keeps its annotations; **Restore** brings it back;
- **Delete**: only a task with no annotations can be deleted, with its classes.
  One holding annotations is refused: archive it instead.

A project keeps at least one task. The **Classes** card edits one task's
classes at a time: with several tasks, pick the task above the list.

The same page is the project's schema editor: its **Fields** outline shows
every item field and each task's classes, attributes and skeletons, with
weight controls; the **Builder** and **JSON** tabs, **Grid columns** table,
versions, impact preview, templates and `project.json` import/export are
described in [Fields, metadata and custom columns](fields-columns.md) and
[Templates](templates.md).

## Exporting

Each export format belongs to a type: COCO and YOLO to boxes and polygons,
CSV to boxes, rotated boxes and image classes, and so on. A multi-task
project's export dialog offers the formats every task can use; the archive has
a folder per task, named by its key. A preset's export is the archive it has
always been, byte for byte.

Two formats carry every task in one file, whatever their types:

- **VisioFirm JSONL** (`VISIOFIRM_JSONL`): `visiofirm.jsonl`, one JSON line per
  image with its split, size and objects (`task`, `type`, `label`, `geometry`
  as the type describes it, `bbox`, the `track_id` of a tracked one), and `tasks.json` with each task's type,
  options and classes. In the base install.
- **VisioFirm Parquet** (`VISIOFIRM_PARQUET`): the same as one table, for
  pandas, Polars or DuckDB; each object's geometry is a JSON string. Needs the
  `parquet` extra: `pip install 'visiofirm[parquet]'`.

From the API or the SDK each task can also go its own way:

```python
from pathlib import Path
from visiofirm.client import Client

project = Client("http://localhost:8000", api_key="...").project("street-scenes")
Path("street.zip").write_bytes(project.export(tasks={"objects": "COCO", "weather": "CSV"}))
Path("all.zip").write_bytes(project.export(format="VISIOFIRM_JSONL"))
```

## From the API, the SDK and agents

| | REST | Python SDK |
|---|---|---|
| The annotation types | `GET /api/v1/annotation-types` | `client.annotation_types()` |
| A project's tasks | `GET /projects/{name}/tasks` | `project.tasks.list()` |
| Add one | `POST /projects/{name}/tasks` | `project.tasks.add("signs", "polygon", classes=["stop"])` |
| Rename, move, archive | `PATCH /projects/{name}/tasks/{key}` | `project.tasks.update("signs", archived=True)` |
| Delete (or archive) | `DELETE /projects/{name}/tasks/{key}?archive=` | `project.tasks.remove("signs", archive=True)` |
| A Multi-task project | `POST /projects` with `setup_type: "Multi-task"` and `tasks` | `client.create_project(setup_type="Multi-task", tasks=[...])` |

Every annotation carries its `task_id`, and one being written may name its
`task` by key. The annotation, suggestion and class routes take `?task=` to
work on one task only: reading an image's annotations returns every task's
without it; writing without it files each annotation under the task it names,
else under the project's first. The SDK's `annotations`, `save_annotations`,
`save_predictions`, `classes`, `add_classes` and `preannotate` take `task=`.

Events `task.added`, `task.updated`, `task.archived` and `task.removed` reach
webhooks and plugins.

The assistant and MCP clients have `list_annotation_types`, `list_tasks`,
`add_task`, `update_task` and `delete_task`, and the tools that read or write
annotations, classes and suggestions take a `task` argument. On the command
line `visiofirm tasks` lists them, and adds, changes or removes one with
`--add`, `--update` and `--remove`.

Types beyond the built-in ones come from plugins: see
[Annotation types](annotation-types.md).
