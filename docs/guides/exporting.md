# Exporting

An export builds a ZIP in memory and streams it back. The archive carries the
media as well as the labels, so what you download trains a model without
needing the server afterwards.

From the browser: *Export Annotations* in the project header (image projects)
or *Export* above the timeline (video projects). From a script:

```
POST /api/v1/projects/{name}/exports
```

The response is the ZIP itself, named `{project}_{FORMAT}.zip`, or
`{project}_{FORMAT}_video.zip` for a video project. The server writes it to its
temporary directory and deletes it once the response has been sent.

Exporting counts as a **read**: a `viewer` may export, because it only produces
a copy of data they can already see. See
[Workspaces](../concepts.md#workspaces).

## The request

| Field | Default | Meaning |
|---|---|---|
| `format` | — | one of the formats below |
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

Five writers, each producing a conventional on-disk layout.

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
`xmin/ymin/xmax/ymax`. Images keep their original name and extension, so a PNG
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

## Which formats a project may use

| Setup type | Allowed |
|---|---|
| Bounding Box | `COCO`, `YOLO`, `PASCAL_VOC`, `CSV`, `MASK` |
| Oriented Bounding Box | `CSV`, `YOLO` |
| Segmentation | `COCO`, `YOLO`, `MASK` |
| Semantic Segmentation | `MASK` (label PNGs), `COCO` (RLE) |
| Classification | `CSV` |
| Video Detection / Video Segmentation | video formats only |

Anything else is refused with `400` and the list of formats that project does
support. The reasoning behind each exclusion:

- **Oriented boxes have no COCO or VOC form.** Both formats describe an
  axis-aligned rectangle; writing a rotated box as its extent would silently
  lose the angle, which is the only reason the project chose that setup type.
  YOLO-OBB and the CSV `angle` column keep it.
- **Segmentation cannot be Pascal VOC**, for the same reason in reverse: VOC
  has only `bndbox`.
- **Classification has no geometry**, so every geometry writer would emit empty
  files. Its CSV goes through a different writer that pairs each image with its
  label.
- **Bounding Box is allowed every format**, `MASK` included, even though a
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
otherwise. There are **no track ids**: this is detection per frame, not
tracking.

Both names reach the same writer, and a Video Segmentation project asking for
`COCO_VIDEO` is served `COCO_SEG_VIDEO` automatically, because a segmentation
project asking for COCO means polygons. The geometry written follows the
project, not the format name: polygons for Video Segmentation, boxes for Video
Detection.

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

The identity column is `-1` throughout: VisioFirm stores per-frame shapes, not
tracks, so there is no id to put there. Rotation is dropped — MOT boxes are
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

## Refused combinations, in one place

| Request | Result |
|---|---|
| Image format on a video project, or vice versa | `400`, unknown format for this kind of project |
| `PASCAL_VOC` or `COCO` on an Oriented Bounding Box project | `400`, supported: `CSV`, `YOLO` |
| `PASCAL_VOC` or `CSV` on a Segmentation project | `400`, supported: `COCO`, `MASK`, `YOLO` |
| Anything but `CSV` on a Classification project | `400` |
| `MOT` on a Video Segmentation project | `400`, MOT export needs a video detection project |
| `MASK_SEQUENCE` or `MASK_VIDEO` on a Video Detection project | `400`, mask exports need a video segmentation project |
| `semantic: true` with `MASK_VIDEO` | `400`, export `MASK_SEQUENCE` instead |
| A video project with no annotated videos | `400`, no annotated videos in this project |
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
- [Video](video.md) · [REST API](../api/index.md) · [Python SDK](../python-sdk.md)
