# Exporting

An export builds a ZIP in memory and streams it back. The archive carries the
media as well as the labels, so what you download trains a model without
needing the server afterwards.

From the browser: *Export Annotations* in the project header (image projects)
or *Export* above the timeline (video projects). The export is built while
the page stays usable: a card in the activity tray, bottom right, follows it
and can cancel it, and when the file is ready it downloads and the card offers
*Download* again. *Download* on a selection of images works the same way. From
a script:

```
POST /api/v1/projects/{name}/exports
```

An export carries each image's final annotation. Where
[several people annotated an image](multiple-annotators.md), their own passes
stay out of it until a reviewer merges them into the final one.

The response is the ZIP itself, named `{project}_{FORMAT}.zip`, or
`{project}_{FORMAT}_video.zip` for a video project. The server writes it to its
temporary directory and deletes it once the response has been sent.

Exporting counts as a **read**: a `viewer` may export, because it only produces
a copy of data they can already see. See
[Workspaces](../concepts.md#workspaces).

## The request

| Field | Default | Meaning |
|---|---|---|
| `format` | — | one of the formats below; with several tasks, one every task can use, or a unified format |
| `tasks` | — | instead of `format`, a format per task key, e.g. `{"objects": "COCO", "weather": "CSV"}` |
| `images` | every annotated image | absolute paths or filenames to include; matched by basename |
| `videos` | every annotated video | absolute video paths; video projects only |
| `split_choices` | `["train"]` | which splits to produce |
| `split_ratios` | `{"train": 100}` | percentage per split, summing to 100 |
| `extract_frames` | `false` | video only: also write decoded frame JPEGs |
| `semantic` | `false` | `MASK_SEQUENCE` only: fill with class id instead of instance id |

Only **annotated** images are exported — an image with nothing on it, or with
only unaccepted proposals, is not in the archive. If the selection ends up
empty the export fails with *"No annotated images to export"* rather than
producing an empty ZIP. Annotated images whose file has gone missing from disk
are skipped with a warning.

## Image formats

Each writer produces a conventional on-disk layout; the formats a task offers
come from its annotation type's registry (so the API, the SDK and the format
menus in the UI list them automatically).

### `COCO`

```
images/<split>/<file>
annotations/instances_<split>.json
```

One JSON per split, with `info`, `licenses`, `images`, `annotations` and
`categories`. Category ids start at 1 in class order; a label the project does
not know becomes category 0. A Bounding Box project writes `bbox` and the box
area. Anything else writes `segmentation` as a single ring — the polygon's
points, or an oriented box's four rotated corners — plus the axis-aligned
`bbox` of that ring's extent and the `area` the ring encloses, which is what
COCO's small, medium and large sizes go by.

A **keypoints** task writes `keypoints` (`[x, y, v, ...]`), `num_keypoints`,
`bbox` and `area`, and its classes list `keypoints` names and the 1-based
`skeleton` edges. A **polyline** writes its points as `segmentation`,
with `bbox` and `area` those of their extent, a line enclosing nothing; a
**point** writes `keypoints: [x, y, 2]`. When a class has
[attributes](attributes.md), each annotation carries `"attributes": {…}`.

### `YOLO`

```
<split>/images/<file>
<split>/labels/<stem>.txt
data.yaml
```

Label lines are normalised to the image's width and height. A Bounding Box
project writes the usual `class cx cy w h`. A Segmentation project writes
`class x1 y1 x2 y2 …` over the polygon, and an Oriented Bounding Box project
the same over the four rotated corners — YOLO-OBB. An annotation whose label
is not in the class list is skipped, which is why class **order** matters:
`data.yaml` numbers classes by it, and so does every label file.

A **keypoints** task writes YOLO-pose rows: `class cx cy w h x1 y1 v1 …`,
with `kpt_shape: [N, 3]` and, when the skeleton has flip pairs, `flip_idx` in
`data.yaml`.

`data.yaml` carries `names`, `nc`, the `train` / `val` / `test` image
directories (blank for splits you did not ask for) and a `VisioFirm` block of
provenance.

### `PASCAL_VOC`

```
VOC2007/JPEGImages/<file>
VOC2007/Annotations/<stem>.xml
VOC2007/ImageSets/Main/<split>.txt
```

One XML per image with size, depth 3 and an `<object>` per annotation carrying
`xmin/ymin/xmax/ymax`, and `<attributes>` when the class has [attributes](attributes.md). Images keep their original name and extension, so a PNG
stays a PNG inside `JPEGImages` — the folder name is the VOC convention, not a
conversion.

### `CSV`

```
annotation/<split>.csv
<split>/<file>
```

Columns depend on the geometry, which is why there is no single CSV schema:

| Project | Header |
|---|---|
| Bounding Box, Segmentation | `image_id,image_name,class_name,x,y,width,height` |
| Oriented Bounding Box | `image_id,image_name,class_name,xc,yc,dx,dy,angle` |
| Classification | `image_id,image_name,class_name` |
| Keypoints | `image_id,image_name,class_name,x,y,width,height,keypoints` |
| Polyline | `image_id,image_name,class_name,x,y,width,height,points` |
| Point | `image_id,image_name,class_name,x,y` |

When a class defines attributes, one extra column per attribute key follows
the geometry columns (a multi value joined with `|`).

A polygon in a CSV export is written as its bounding extent — CSV has nowhere
to put a ring.

Classification goes through a separate writer: one row per image, including
images with no label (the class column stays empty), and the images under
`<split>/images/<file>` rather than at the split root.

### `MASK`

```
<split>/images/<file>
<split>/labels/<stem>.png
```

One 8-bit PNG per image, the size of the image, annotated regions filled white
(255) on black. It is a *binary* mask, not a class map: overlapping classes are
indistinguishable afterwards. For per-class values on video, see
`MASK_SEQUENCE` below.

On a Semantic Segmentation project `MASK` is the label map itself, Pascal VOC
style: each PNG is indexed, index `i + 1` the project's `i`-th class and 0
unlabelled, in VOC's palette, and a `classes.json` at the root names each
index with its colour. `COCO` on such a project is COCO-Stuff's shape: one
annotation per class per image, its `segmentation` an uncompressed RLE. See
[Semantic segmentation](semantic-segmentation.md).

### `CVAT_XML`

```
images/<split>/<file>
annotations/annotations.xml
```

CVAT XML 1.1, one `<image>` per item with `<box>`, `<polygon>`, `<polyline>`,
`<points>` or `<skeleton>` children (keypoints with one `<points>` joint per
skeleton point, `outside="1"` for unlabelled and `occluded="1"` for occluded).
Object attributes are `<attribute name="…">` children, declared with their
input type in `<meta><task><labels>`; the class skeleton is declared as a
skeleton label. Video projects write one XML per video with `<track>` elements
— see [Video formats](#video-formats).

### `LABEL_STUDIO`

```
images/<split>/<file>
annotations/labelstudio_<split>.json
```

A list of Label Studio tasks. Regions are percentages of the image:
`rectanglelabels` (with `rotation` for oriented boxes), `polygonlabels`,
`polyline`, `keypointlabels` (single points) and `choices` (image
classification). Object attributes ride in each region's
`meta.attributes`. Human work goes in `annotations`; model proposals go in
`predictions`, each with its confidence as `score`, so importing a file keeps
predictions as predictions.

### `LABELME`

```
images/<split>/<file>
images/<split>/<stem>.json
```

LabelMe JSON beside each image: `rectangle` (boxes), `polygon`, `linestrip`
(polylines) and `point` shapes in pixels. Object attributes are written to the
shape's `attributes` object.

### `DOTA`

```
images/<split>/<file>
labelTxt/<stem>.txt
```

Oriented bounding boxes only: one row per object, the four rotated corners in
pixels, the class name and the difficult mark:
`x1 y1 x2 y2 x3 y3 x4 y4 <label> <0 or 1>`. The mark is 1 where the object's
true/false attribute `difficult` is ticked, and 0 everywhere else. A row is
split on spaces, so a name of several words is written with underscores
(`small_vehicle`); importing matches it to `small vehicle` again, unless the
project also has a class `small_vehicle`, which takes the rows of both. KITTI
labels are written the same way.

## Which formats a project may use

The formats belong to the annotation type of each [task](tasks.md); a preset
project has one task, so its list is its setup type's:

| Setup type | Allowed |
|---|---|
| Bounding Box | `COCO`, `YOLO`, `PASCAL_VOC`, `CSV`, `MASK`, `CVAT_XML`, `LABEL_STUDIO`, `LABELME` |
| Oriented Bounding Box | `CSV`, `YOLO`, `DOTA`, `LABEL_STUDIO` |
| Segmentation | `COCO`, `YOLO`, `MASK`, `CVAT_XML`, `LABEL_STUDIO`, `LABELME` |
| Semantic Segmentation | `MASK` (label PNGs), `COCO` (RLE) |
| Text Recognition (OCR) | `COCO_TEXT`, `ICDAR_2013`, `ICDAR_2015`, `PAGE_XML`, `PADDLEOCR`, `TXT`, `CSV`, `JSONL` |
| Classification | `CSV`, `LABEL_STUDIO` |
| Keypoints | `COCO`, `YOLO` (pose), `CSV`, `CVAT_XML` |
| Polyline | `COCO`, `CSV`, `CVAT_XML`, `LABEL_STUDIO`, `LABELME` |
| Point | `COCO`, `CSV`, `CVAT_XML`, `LABEL_STUDIO`, `LABELME` |
| 3D Bounding Box | `KITTI_3D`, `NUSCENES`, `CSV` |
| 3D Scene | `KITTI_3D`, `NUSCENES` |
| Video Detection | `COCO_VIDEO`, `MOT`, `CVAT_XML` |
| Video Segmentation | `COCO_SEG_VIDEO`, `MASK_SEQUENCE`, `MASK_VIDEO`, `CVAT_XML` |
| Video Keypoints | `COCO_VIDEO`, `CVAT_XML` |
| Multi-task | the formats every task allows; `tasks` gives each its own |

OCR projects add COCO-Text v2, ICDAR 2013/2015, PAGE-XML, PaddleOCR detection
and recognition labels (with crops), plain TXT per image, and CSV/JSONL with
the transcription, its metadata and reading order; illegible regions export
as `###`. See [OCR projects](ocr.md#export).

Every image project can also use the two unified formats:

- `VISIOFIRM_JSONL`: `visiofirm.jsonl`, one line per image with its `split`,
  `width`, `height` and `objects` (`task`, `type`, `label`, `geometry`,
  `bbox`), and `tasks.json`, each task's key, name, type, options and classes.
- `VISIOFIRM_PARQUET`: the same rows as `visiofirm.parquet`, the geometry as a
  JSON string. It needs `pip install 'visiofirm[parquet]'`; without it the
  export is refused with that hint. If optional nested values (`fields`,
  `columns`, `meta`, `timeline`) differ in shape between rows, those columns
  fall back to JSON strings so the table still writes.

A versioned unified export (`ref` naming a commit or tag) covers only the
images annotated at that ref; item responses, fields, columns and metadata are
live project state and are not versioned. Versioned exports are refused for
video projects. Unified video exports carry human annotations only; model
predictions stay out, like the native video formats.

A multi-task archive holds a folder per task, named by its key, each laid out
as that format lays out a preset's archive.

Anything else is refused with `400` and the list of formats that project does
support. The reasoning behind each exclusion:

- **Oriented boxes have no COCO or VOC form.** Both formats describe an
  axis-aligned rectangle; writing a rotated box as its extent would silently
  lose the angle, which is the only reason the project chose that setup type.
  YOLO-OBB and the CSV `angle` column keep it.
- **Segmentation cannot be Pascal VOC**, for the same reason in reverse: VOC
  has only `bndbox`.
- **Classification has no geometry**, so every geometry writer would emit empty
  files. Its CSV and Label Studio files pair each image with its label.
- **Bounding Box is allowed `MASK`**, even though a
  box-only project yields all-black masks. That is long-standing behaviour
  callers depend on, and it is left alone rather than being turned into an
  error.

The browser's format menus are narrower than this in two places: a Segmentation
project is not offered `MASK`, and no project is offered `MASK` unless it is
Segmentation — so a Bounding Box `MASK` export, and a Segmentation one, are
reachable only through the API or the SDK.

## Splits

Splits apply to image projects only.

`split_choices` names the splits, `split_ratios` gives each a percentage, and
the percentages of the chosen splits must sum to exactly 100 — a mismatch is
a `400`, not a silent renormalisation. A split named in `split_choices` with
no entry in `split_ratios` is likewise an error.

The images are shuffled and cut at the cumulative boundaries, in the order the
splits were named. The shuffle is unseeded, so two exports of the same project
give two different partitions; export once and keep the archive if you need
the split to be reproducible.

The browser's *Split Configuration* tab defaults to train 70 / test 15 /
val 15, with train always included, and shows an error until the sliders total
100. Unticking *Enable splitting* sends `["train"]` at 100.

Every format honours splits, including `MASK` and `CSV`; only the directory
each uses differs, as shown above.

## Video formats

Video exports take no splits — all annotated frames of the selected videos form
one set. Every video format also copies the source videos into `videos/` in
the archive, and all of them accept `extract_frames`, which writes decoded
JPEGs (quality 95, resized to the stored frame size) as
`frames/<video>_<frame:06d>.jpg`. Frames are numbered from zero, matching how
they are registered.

### `COCO_VIDEO` / `COCO_SEG_VIDEO`

```
annotations/coco_video.json
videos/<video>
frames/<video>_000137.jpg      (with extract_frames)
```

COCO-shaped, with each frame as an image whose id is
`<video>_<frame:06d>` and which carries `video_id` and `frame_index`.
`file_name` is `null` unless frames were extracted — there is no file to name
otherwise.

Each annotation carries its persistent `track_id` (when it has one) and its
`attributes`: the track's per-track values merged with the frame's per-frame
values. Keypoints are written per frame as `keypoints` (`[x, y, v, ...]`) and
`num_keypoints`, and a keypoints task's `categories` name the skeleton's
`keypoints` and 1-based `skeleton` edges, as in image COCO exports.

Both names reach the same writer, and a Video Segmentation project asking for
`COCO_VIDEO` is served `COCO_SEG_VIDEO` automatically, because a segmentation
project asking for COCO means polygons. The geometry written follows the
project, not the format name: polygons for Video Segmentation, boxes for Video
Detection, and keypoints for Video Keypoints.

### `MOT`

```
annotations/<video>.txt
videos/<video>
```

One MOT-challenge text file per video:

```
# frame, -1, left, top, width, height, 1.0, -1, -1, -1
137, -1, 412.0, 233.5, 88.0, 141.0, 1.0, -1, -1, -1
```

The identity column is the annotation's persistent `track_id` when it has one,
and `-1` for an untracked box. Rotation is dropped — MOT boxes are
axis-aligned.

**Only a Video Detection project may export MOT.** A Video Segmentation
project is refused, because its annotations are polygons and MOT has no way to
express one.

### `MASK_SEQUENCE`

```
masks/<video>_000137.png
videos/<video>
```

One 8-bit PNG per annotated frame, the size of the video. With
`semantic: true` each polygon is filled with its class id (1-based, in class
order); otherwise with an instance id. Note what the instance id is: a counter
per class that advances for **every polygon drawn**, across the whole video. It
distinguishes overlapping objects within a frame, but it is not a track id and
is not stable for one object across frames.

**Segmentation projects only** — Video Segmentation through the API, and the
writer also accepts a (non-video) Segmentation project, though the exporter's
own check means that combination is not reachable through `VFExporter`.

### `MASK_VIDEO`

```
masks/<video>_mask_video.mp4
videos/<video>
```

An MP4 of binary masks (mp4v, the video's own fps, falling back to 30),
one frame for every frame of the source. Annotations are sparse, so the most
recent mask is carried forward across unannotated frames and frames before the
first annotation stay black — a mask track that blinked off between keyframes
would be useless as a training target.

Masks are white-on-black, and **`semantic` is refused here**: a lossy codec
smears intermediate greys, so class ids would not survive the encode. Use
`MASK_SEQUENCE`, which writes lossless PNGs.

**Segmentation projects only**, as above.

### `CVAT_XML` (tracks)

```
annotations/<video>.xml
videos/<video>
```

CVAT XML 1.1 with one `<track>` per persistent track (`annotation.track_id`;
untracked objects get a track of their own), holding one `<box>`, `<polygon>`
or `<skeleton>` per annotated frame with `frame`, `keyframe="1"` and the
frame's merged attributes: per-track values from the track and per-frame
values from the frame, declared mutable in the task meta. Skeleton tracks
carry one `<points>` child per joint (`outside="1"` when unlabelled,
`occluded="1"` when occluded). One file per video so each imports back on its
own.

## Unified export: every task, field, column and metadata

`VISIOFIRM_JSONL` and `VISIOFIRM_PARQUET` (the `[parquet]` extra) write one
record per item with **every** task's objects and, when the project has them,
its item `fields`, custom `columns`, item `meta` and (on video) `timeline`
events and segments:

```json
{
  "item": "pick_0412.mp4",
  "split": "train",
  "width": 64, "height": 48,
  "objects": [{"task": "vehicles", "type": "box", "label": "car",
               "geometry": {"bbox": [1, 2, 10, 8]}, "bbox": [1, 2, 10, 8]}],
  "fields": {"pick_status": "P", "cases_placed": 3, "packs_on_screen": 7, "device": "TC52"},
  "columns": {"cases_placed": {"num": 3, "text": "3"}, "device": {"num": null, "text": "TC52"}},
  "timeline": [{"task": "case_placed", "type": "event", "label": "case_placed",
                "frame": 31, "seconds": 1.24, "values": {"size": "M", "hand": "left"}}],
  "meta": {"device": "TC52"}
}
```

On video projects `objects` carry `frame` and `seconds` and the record has
`duration`, `fps` and `frame_count`. The archive also carries `tasks.json`
(each task with its type, options and classes) and, when the project has
fields or columns, `project.json`. Native per-task formats stay the default
for training; see [Fields, metadata and custom columns](fields-columns.md).

## Refused combinations, in one place

| Request | Result |
|---|---|
| Image format on a video project, or vice versa | `400`, "*setup type* projects cannot export as *format*", with the supported list |
| A format outside the setup type's row [above](#which-formats-a-project-may-use), e.g. `COCO` on Oriented Bounding Box, `PASCAL_VOC` or `CSV` on Segmentation, anything but `CSV` and `LABEL_STUDIO` on Classification | `400`, with the supported list |
| `MOT` on a Video Segmentation project | `400`, Video Segmentation projects cannot export as MOT |
| `MASK_SEQUENCE` or `MASK_VIDEO` on a Video Detection project | `400`, Video Detection projects cannot export as it |
| One `format` a task of a multi-task project cannot use | `400`, naming the task |
| `tasks` with a unified format, which carries every task already | `400` |
| `ref` on a video project | `400`, versioned exports are for image projects |
| `VISIOFIRM_PARQUET` without the `parquet` extra | `400`, with the `pip install` to run |
| `semantic: true` with `MASK_VIDEO` | `400`, export `MASK_SEQUENCE` instead |
| A video project with no annotated videos (native formats) | `400`, no annotated videos in this project |
| Splits whose ratios do not total 100 | `400` |
| A project with annotations but none on disk | `400`, no annotated images to export |

## From a script

```bash
curl -s -X POST http://localhost:8000/api/v1/projects/Forklifts/exports \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"format":"YOLO",
       "split_choices":["train","val"],
       "split_ratios":{"train":80,"val":20}}' \
  -o Forklifts_YOLO.zip
```

A video project, with frames extracted:

```bash
curl -s -X POST http://localhost:8000/api/v1/projects/Line3/exports \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"format":"MASK_SEQUENCE","semantic":true,"extract_frames":true}' \
  -o Line3_masks.zip
```

The same writers are available in-process, which is what the CLI and any
server-side automation use:

```python
from visiofirm.exporter import VFExporter
from visiofirm.projects import VFProjects

project = VFProjects.get_project("Forklifts")
path = VFExporter(
    project=project,
    path="/out",
    format="COCO",
    split_choices=["train", "val"],
    split_ratios={"train": 80, "val": 20},
).export()
print(path)  # /out/Forklifts_COCO.zip
```

`path` must be a directory; it is created if it does not exist.

## Related

- [Concepts](../concepts.md#projects) — why the setup type fixes the format list
- [Annotating](annotating.md#saving-and-the-reviewed-state) — what counts as annotated
- [Video](video.md) · [REST API](../api/index.md) · [Python SDK](python-sdk.md)
