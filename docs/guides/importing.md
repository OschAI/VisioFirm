# Importing data

Images and videos get into a project in one of two places: the **Data** field
of the new-project page, or the **Import** dialog of a project that already
exists. Both use the same drop zone and the same upload, and both can carry
annotation files made elsewhere, so a dataset labelled in another tool
arrives with its labels.

<video src="../videos/create.webm" poster="../videos/create.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="../videos/create.vtt" srclang="en" label="English" default></video>

## What is accepted

| Kind | Extensions | Where |
|---|---|---|
| Images | `.jpg`, `.jpeg`, `.png`, `.webp`, `.avif` | image projects |
| Videos | `.mp4`, `.mov`, `.avi`, `.mkv` | Video Detection, Video Segmentation and Video Keypoints projects |
| 3D scenes | `.ply`, `.pcd`, `.las`, `.laz`, `.obj`, `.glb`, `.gltf`, `.stl` | 3D Scene projects ([how they are read](three-d-scenes.md#importing)) |
| Archives | `.zip`, `.tar` (uncompressed) | both: unpacked on the server, their contents judged like loose files |
| Annotation files | `.json` (COCO, Label Studio, LabelMe; COCO-Text on OCR projects), `.yaml` / `.yml` and `.txt` (YOLO, including YOLO pose, DOTA on oriented-box projects; ICDAR and PaddleOCR on OCR projects), `.xml` (CVAT XML; PAGE-XML on OCR projects) | image projects; CVAT XML video tracks on video projects |
| Label maps | `.png` under a `labels/`, `masks/` or `SegmentationClass/` folder, with an optional `classes.json` | Semantic Segmentation projects ([how they are read](semantic-segmentation.md#importing-and-exporting)) |

COCO keypoints, polylines and points and COCO `attributes` are read into the
matching task ([keypoints](keypoints.md), [attributes](attributes.md)); YOLO pose
label files (`class cx cy w h x y v …`, `kpt_shape` in `data.yaml`) import into a
keypoints task. Attributes whose key the class does not define are ignored.
CVAT XML images carry boxes, polygons, polylines, points, skeletons and
attributes; CVAT XML video files carry tracks with per-track and per-frame
attributes and skeleton tracks. Label Studio JSON, LabelMe JSON and DOTA are
read into the task types that export them.

Extensions are matched without regard to case. Anything else is skipped and
reported (see [Skipped files](#skipped-files)). A `.tar.gz` or `.tgz` is not
accepted: unpack it, or repack it as `.zip` or plain `.tar`.

## Item metadata sidecars

An upload may include `metadata.csv`, `metadata.json`, `meta.csv`, `meta.json`
or any `*.meta.json` / `*.meta.csv` file. Each sets read-only item metadata by
filename, usable as custom grid columns and as `default_from: meta.<key>`
defaults for item fields. The CSV has a filename column (`filename`, `file`,
`item`, `name`, `image` or `video`) and one column per key; JSON is an object
of filename to metadata, a list of rows, or `{"items": [...]}`. See
[Fields, metadata and custom columns](fields-columns.md#item-metadata).

An image project takes images only and a video project videos only: a video
dropped on an image project is skipped with *not a supported image format*.

## In the browser

### A new project

*New project* on the dashboard opens the new-project page (`/projects/new`).
On the left, every project type, grouped by domain and searchable; arrow keys
walk the list. The chosen type is shown on the right with what it can do and
the formats it exports. It is fixed for the life of the project; see
[Concepts](../concepts.md#projects).

Under it, the form: name, workspace (if you belong to more than one),
description, classes (typed, or picked from the 80 COCO classes), and the
drop zone. A video type also asks for the rate frames are sampled at
(`target_fps`, default 5; see [Video](video.md#frames-and-target_fps)), a
3D scene for which way is up in its files, and **Text recognition (OCR)** a
default language and optional entity classes (see [OCR projects](ocr.md)).
Once images are uploaded the page says what the annotation files among them
contain.

*Create project* stays disabled until the project has a name, its classes
(except on an OCR project, where they are optional) and at least one uploaded
file. Changing the type between images, video and 3D scenes empties the
upload, since its files are of the wrong kind.

### An existing project

*Import data* in a project card's menu on the dashboard, or *Import* in the
image browser's toolbar, opens the same drop zone for that project. *Import*
adds what was uploaded; the dialog then says how many images or videos were
added and lists what was skipped.

### The drop zone

Drop files, a folder, or an archive on it; click it to pick files, or use
*choose a folder*. Dropping a folder takes every file under it, however deep.
Files whose names start with a dot (`.DS_Store`) are left out without a
mention.

Files start uploading the moment they are dropped, with one progress bar for
the lot. Dropping more while you wait adds them to the same upload. *Cancel*
stops the transfer and discards what reached the server; once the upload is
done the same button reads *Clear*.

### How files travel

The browser sends small files together, in batches of up to 8 MB or 50
files, and a file larger than 8 MB on its own as 8 MB chunks that the server
reassembles. Three requests are in flight at once. A request that fails is
retried three more times with a growing delay; a batch that still fails is
reported as *N files could not be sent*, with *Retry failed* to send just
those again. Keeping every request to a few megabytes is what lets a
multi-gigabyte video through a proxy that limits request bodies.

An upload nobody imports is deleted an hour after it was last written to.

### The review step and annotation files

Before the project is created, the Review step asks the server what the
upload's annotation files contain and shows it:

```
1 annotated image(s) found in coco.json.
  car → car
  lorry: no matching class, skipped
Skipped annotations
  captions.json: 25,014 caption entries skipped, no categories
```

Each class name found in a file is matched to one of the project's classes.
The same name always comes first, whatever its case, spaces and punctuation;
then the other name COCO or Pascal VOC gives the class (`motorbike` and
`motorcycle`, `aeroplane` and `airplane`, `sofa` and `couch`, `tvmonitor` and
`tv`), then small spelling differences (a similarity of 85% or more). Two
classes of a file never become one: with `couch` in both, a `sofa` in the same
file is skipped. A name that matches nothing is listed as skipped, and its
annotations are not imported. Go back to the Details step to add or rename a class, and
the summary is worked out again.

Under *Skipped annotations*, the preview lists annotation files it could not
use, wholly or in part: COCO caption files, annotations without a class or
geometry, malformed entries, and files that are not usable COCO or YOLO
documents at all (malformed JSON, a JSON list, an object with none of `images`,
`annotations` or `categories`, a YAML file that is not a mapping or has no
`names`). Each file is reported once with its reason and how many entries were
skipped; a bad file does not stop the others from importing.

The summary reads the files at the top level of the upload. Annotation files
inside an archive, and YOLO `.txt` files without a `data.yaml`, are imported
all the same, but they do not appear in it.

### Skipped files

Nothing is dropped silently, except hidden files. In the Import dialog,
*N files skipped* opens a list of each file and the reason (the first 200 by
name, then a count). After creating a project, the skipped files are listed
in a message before the dashboard reloads.

| Reason | Meaning |
|---|---|
| unsupported file type | The extension is not one in the table above |
| another file in this import has the same name | Two files dropped in the same import share a name; the first is kept |
| larger than the upload limit | A file sent whole was over `VISIOFIRM_MAX_UPLOAD_BYTES` (see [Limits](#limits)) |
| malformed filename / filename is too long | The name is empty once made safe, or longer than 255 bytes |
| not a readable archive | A `.zip` or `.tar` that could not be opened |
| not enough disk space to extract the archive | The archive's contents would not fit on the server's disk |
| not a supported image format / not a supported video format | A file inside an archive, or of the other media kind |
| the project already has a file with this name | An image or video of that name is already in the project (also two archive members with the same name in different folders) |
| not a readable image | The file has an image extension but does not decode |
| not a readable video | OpenCV could not read the video's frame count, rate or size |

Annotation files that cannot be used are skipped the same way. The preview
lists them with their reason, and after creating or importing they appear in
the skipped list, for example `captions.json: 25,014 caption entries skipped,
no categories`, `labels.json: malformed JSON: …`, or `data.yaml: the YOLO
config has no class names (names)`. A file whose entries are all skipped is
listed; when only some entries were skipped, the server logs one summary
warning per file with the counts by reason.

## Annotation files

Annotations travel in the same upload as the images, loose or inside the
archive. They are matched to images by filename, and they are imported as
**annotations**, not predictions: they count as done in the
[image browser](image-browser.md) but are not marked reviewed. The one
exception is Label Studio `predictions`, which stay predictions for review.

### COCO

A `.json` file is read as COCO unless its content identifies it as Label
Studio (a task list with `data` and `annotations`/`predictions`) or LabelMe
(`shapes` with `imagePath`). Each entry of `images` is matched to an
image in the project by its `file_name`, which must equal the image's
filename exactly: a `file_name` that includes a folder (`train/a.jpg`)
matches nothing. Each annotation's `category_id` is mapped through
`categories` to a name, and the name to one of your classes.

| Project type | What is taken from each annotation |
|---|---|
| Bounding Box, Oriented Bounding Box | `bbox` (`[x, y, width, height]` in pixels) |
| Segmentation | the first polygon of `segmentation` |

Run-length-encoded masks (`"segmentation": {"counts": ..., "size": ...}`,
usually the `iscrowd: 1` entries) are not converted to polygons. In a box
project their `bbox` is imported; in a Segmentation project they are left
out.

An annotation without `category_id`, without the geometry the project holds,
or with a malformed `bbox` or polygon is skipped, not fatal: the rest of the
file is still imported and the server logs one summary warning per file with
the counts. COCO's `captions_*.json` beside `instances_*.json` is passed over
this way: captions have no categories, `category_id` or boxes. A `.json` file
that is not a COCO object (malformed JSON, a list, or an object with no
`images`, `annotations` or `categories`) is ignored with its reason instead of
failing the preview or the import.

### YOLO

YOLO labels are a `.txt` per image, named after it (`IMG_001.jpg` and
`IMG_001.txt`), one object per line, coordinates normalised to 0–1:

| Values after the class number | Read as |
|---|---|
| 4: `cx cy w h` | a box |
| 8: `x1 y1 … x4 y4` | an oriented box (its rotation is kept in an Oriented Bounding Box project) |
| 6 or more, even: `x1 y1 x2 y2 …` | a polygon |

When the upload has a `data.yaml` with `names` (a list, or the
`{0: name, ...}` form Ultralytics writes), the class number is an index into
those names, and each name is matched to your classes as above, so the
project's class order does not matter. Without a `data.yaml`, the class
number is an index into **the project's class list, in its order**. A
`data.yaml` that is malformed, is not a mapping or lists no `names` is
ignored with its reason and counts as no `data.yaml`. Bad label rows (wrong
number of values, non-numeric coordinates, a zero-size box) are skipped too;
the server logs one summary warning per label file.

### CVAT XML 1.1

An `.xml` file whose root is `<annotations>` with images or tracks is a CVAT
file. For an image project, each `<image name="…">` matches an image by
basename and its `<box>`, `<polygon>`, `<polyline>`, `<points>` and
`<skeleton>` children are imported into the task whose type holds them;
`<attribute name="…">` children are reconciled against the class's attribute
schema. On a video project, each `<track label="…">` becomes a persistent
track: track-scoped attributes go to the track, frame-scoped ones to each
frame's annotation, and `<skeleton>` shapes import as keypoint tracks. The
video is matched by the task's `<name>` or the XML file's stem.

### Label Studio JSON

A JSON list of tasks (or one task) with `data` and `annotations` /
`predictions`: each region is converted from percentages of the image back to
pixels — `rectanglelabels` (with rotation), `polygonlabels`, `polyline`,
`keypointlabels` and `choices` — and its `meta.attributes` are attached as
object attributes. `annotations` import as annotations; `predictions` import
as predictions with their `score` as confidence. The image is matched by the
basename of `data.image` (local-files URLs, paths and plain filenames alike).

### LabelMe JSON

A JSON object with `shapes` and `imagePath`: `rectangle` becomes a box,
`polygon` a polygon, `linestrip` a polyline, `point` a point; `attributes`
(or `flags`) carry the object's attributes. Images match by `imagePath`
basename.

### DOTA

On an Oriented Bounding Box task, a `.txt` file with ten fields per row
(`x1 y1 x2 y2 x3 y3 x4 y4 label difficult`) whose stem matches an image is
read as DOTA: the four corners become the box's centre form and rotation. The
`difficult` mark is kept when the class has a true/false attribute named
`difficult`; add it before importing, as a mark with nowhere to go is dropped,
and the import's result says how many were.

### Not read

### OCR label files

On a `text_region` task, annotation files are read as OCR datasets:

- **COCO-Text v2** JSON (`utf8_string`, `legibility`, `language`, `bbox`,
  `polygon`); its categories match the project's entity classes;
- **ICDAR 2013/2015** and **PaddleOCR** label files: `.txt` files named after
  the image with one `x1 y1 x2 y2 x3 y3 x4 y4 text` line per region (a
  4-coordinate box is accepted), or `det_gt.txt` entries
  `path<TAB>[{"transcription", "points"}]`; `###` marks an illegible region;
- **PAGE-XML** `.xml`: `TextRegion` with `Coords`, `TextEquiv/Unicode` and
  `ReadingOrder`.

PaddleOCR's `rec/` crops and `det/images/` copies belong to its labels and are
not imported as new images. See [OCR projects](ocr.md#import).

Pascal VOC `.xml` (as opposed to CVAT XML or PAGE-XML) and CSV files are not
imported. Classification projects import images and Label Studio `choices`;
their labels can also be set in the editor or by
[pre-annotation](pre-annotation.md).

## Filenames

Images and videos are stored flat in the project, under their own name:
folders inside an archive or a dropped folder are not kept, and two files
with the same name collide (the second is skipped).

Files sent loose have their names made safe on the way in: spaces become
underscores (`sea view.jpg` is stored as `sea_view.jpg`) and accents are
dropped. A name made only of non-Latin characters does not survive this, so
the file is skipped. Files inside a `.zip` or `.tar` keep their names
exactly; zip a dataset whose names have spaces or non-Latin characters,
especially when a COCO file refers to them by name.

## From a script

### REST

The browser's flow is open to any client: start an upload, send the files,
then create a project from it (or import it into one). Every request carries
an access token; see [REST API](../api/index.md#authentication).

```bash
VF=http://localhost:8000/api/v1
KEY=vfp_...    # an access token from Settings > Security

# 1. Start an upload
UP=$(curl -s -X POST $VF/uploads -H "Authorization: Bearer $KEY" \
  | python -c 'import sys,json; print(json.load(sys.stdin)["upload_id"])')

# 2a. Small files: whole, several per request (at most 200)
curl -s -X POST $VF/uploads/$UP/batch -H "Authorization: Bearer $KEY" \
  -F files=@a.jpg -F files=@b.jpg -F files=@b.txt -F files=@coco.json
# {"stored":[{"filename":"a.jpg","size":991}, ...],"rejected":[]}

# 2b. A large file: numbered chunks, then assemble (checksum is optional)
split -b 8M video.mp4 part_
i=0; for part in part_*; do
  curl -s -X PUT $VF/uploads/$UP/chunks -H "Authorization: Bearer $KEY" \
    -F file_id=video -F chunk_index=$i -F chunk=@$part; i=$((i+1)); done
curl -s -X POST $VF/uploads/$UP/files -H "Authorization: Bearer $KEY" \
  -F file_id=video -F filename=video.mp4 -F total_chunks=$i \
  -F checksum=$(md5sum video.mp4 | cut -d' ' -f1)

# 3. What arrived, and what the annotation files hold
curl -s $VF/uploads/$UP -H "Authorization: Bearer $KEY"
curl -s "$VF/uploads/$UP/annotations?classes=car,person" -H "Authorization: Bearer $KEY"

# 4a. A new project from the upload
curl -s -X POST $VF/projects -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d "{\"name\":\"Harbour\",\"setup_type\":\"Bounding Box\",\"classes\":[\"car\",\"person\"],\"upload_id\":\"$UP\"}"
# {..., "image_count": 5, "annotated_count": 2, "rejected": [{"filename":"broken.png","reason":"not a readable image"}]}

# 4b. Or into a project that exists
curl -s -X POST $VF/projects/Harbour/imports -H "Authorization: Bearer $KEY" \
  -H 'Content-Type: application/json' -d "{\"upload_id\":\"$UP\"}"
# {"new_images":2,"new_videos":0,"annotated_images":2,"rejected":[]}
```

| Endpoint | |
|---|---|
| `POST /uploads` | Start an upload; returns `upload_id` |
| `POST /uploads/{id}/batch` | Whole files, at most 200 per request; returns `stored` and `rejected` |
| `PUT /uploads/{id}/chunks` | One chunk: `file_id` (your id for the file, letters, digits, `-` and `_`), `chunk_index` from 0, `chunk`, optional `filename`, for the list of unfinished files |
| `POST /uploads/{id}/files` | Join a file's chunks: `file_id`, `filename`, `total_chunks`, optional `checksum` (MD5 of the whole file) |
| `GET /uploads/{id}` | Files stored, and the chunks received (`pending_chunks`) and names (`pending_names`) of files not yet assembled |
| `GET /uploads/{id}/annotations?classes=` | The review-step summary |
| `DELETE /uploads/{id}` | Discard an upload |
| `POST /projects` | Create a project; `upload_id` imports it, `target_fps` for video |
| `POST /projects/{name}/imports` | Import an upload into a project: `upload_id`, `target_fps` |
| `POST /projects/{name}/images` | Images sent directly, multipart, no upload id (see below) |

An upload belongs to whoever started it; to anyone else, install administrators
included, its id answers `404`. A read-only token can look at an upload but not
start, fill or discard one.

A chunk that fails can be sent again with the same `file_id` and
`chunk_index`; `GET /uploads/{id}` lists, under `pending_chunks`, how many
chunks of each unassembled file the server holds, so an interrupted script can
carry on from there. Assembly refuses with *Upload is incomplete* and the
missing indexes while any chunk is absent, and with *File corrupted in
transit* when the checksum does not match.

`POST /projects/{name}/images` is the short path: multipart `files`, images
only, no archives and no annotation files, each image under the upload limit.
It answers `{"added": n, "received": n, "rejected": [filenames]}`; a name
already in the project is rejected rather than written over.

### Python SDK

```python
from visiofirm import Client

vf = Client.from_env()
project = vf.create_project("Cars", setup_type="Bounding Box", classes=["car", "truck"])
project.import_files(["./dataset", "labels.json", "clips/"], progress=True)
```

`import_files()` takes what the import dialog takes (images, videos,
archives, folders, annotation files) through the resumable upload endpoints
above: small files in batches, large ones in 8 MB chunks. If it is cut off,
the error's `context` has the `upload_id`; pass it back
(`import_files(..., upload_id=...)`) and only what is missing is sent.
`project.upload("./images")` is the simpler 1.6 helper, for images only. See
[Python SDK](python-sdk.md#files).

### Command line

```bash
visiofirm login http://localhost:8000
visiofirm push ./new_images --project Harbour
# ✓ Pushed 12 of 12 image(s) to Harbour
```

`push` is the same as the SDK's `upload()`: images only, 25 per request.
Inside a folder made by `visiofirm clone`, `--project` is implied. See
[Dataset versions](versions.md) and [Command line](../cli.md).

## Limits

| Setting | Default | Applies to |
|---|---|---|
| `VISIOFIRM_MAX_UPLOAD_BYTES` | 20 MB | each file sent whole: in a batch, and to `POST /projects/{name}/images` |

Chunked files have no size limit beyond the server's free disk: a chunk or a
batch that would not fit is refused with `507`, and an archive is not
unpacked unless its contents fit. The browser sends anything over 8 MB in
chunks, so the limit only matters to scripts that send large files whole, or
if it is set below 8 MB. A reverse proxy in front of VisioFirm needs a body
limit above the largest request, 8 MB from the browser; see
[nginx](../deployment/nginx.md).

## Related

- [The image browser](image-browser.md): finding the images once they are in
- [AI pre-annotation](pre-annotation.md): labelling what arrived unlabelled
- [Exporting](exporting.md): the formats a dataset leaves in
- [Configuration](../configuration.md)
