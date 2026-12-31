# Importing data

Images and videos get into a project in one of two places: the **Data** field
of the new-project page, or the **Import** dialog of a project that already
exists. Both use the same drop zone and the same upload, and both can carry
annotation files made elsewhere, so a dataset labelled in another tool
arrives with its labels.

Watch it in a short film: [Create a project](https://oshai.dev/docs/getting-started/video-tutorials/#create-a-project).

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
keypoints task. Values of attributes that the class does not have, or does not take, are
left out, and the import says which.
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
1 annotated image found in coco.json.
  car → car
  lorry: no matching class, left out
The files list 2 classes: car, lorry.
  car: color (red, blue)
  [Use these classes and attributes]
Skipped annotations
  captions.json: 25,014 caption entries skipped, no categories
```

Each class name found in a file is matched to one of the project's classes.
The same name always comes first, whatever its case, spaces and punctuation;
then the other name COCO or Pascal VOC gives the class (`motorbike` and
`motorcycle`, `aeroplane` and `airplane`, `sofa` and `couch`, `tvmonitor` and
`tv`), then small spelling differences (a similarity of 85% or more). Two
classes of a file never become one: with `couch` in both, a `sofa` in the same
file is skipped. A name that matches nothing is listed as left out, and its
annotations are not imported. Add or rename a class, and the summary is worked out again.

*Use these classes and attributes* takes over what the files list, so that nothing has
to be typed. The classes come in the order of the files, also those that nothing
has, so a YOLO export of the new project numbers them as before. A COCO file has no
definitions of attributes: each is made from the values that its class has there. `true`
and `false` give a yes/no attribute, numbers a number, lists a choice of several, and at
most 20 different short texts a select with these options, more or longer ones a text.
An option that no object had is not in the file, and neither is a default or whether
the attribute is required: add those in the class settings. YOLO has no attributes. A
class name with a comma, a semicolon or a dot is written in `"quotes"` in the field.

### A project's own export

The ZIP of a COCO or YOLO export makes the same project again: images,
objects, classes with their numbers, and in COCO the attributes. Images that were
approved as empty come back as done with nothing on them. An empty label file says that
in any YOLO dataset; of COCO files, only VisioFirm's own do, as other programs also
list images that nobody looked at. An image that has annotations in the project keeps them.

Under *Skipped annotations*, the preview lists annotation files it could not
use, wholly or in part: COCO caption files, annotations without a class or
geometry, malformed entries, and files that are not usable COCO or YOLO
documents at all (malformed JSON, a JSON list, an object with none of `images`,
`annotations` or `categories`, a YAML file that is not a mapping or has no
`names`). Each file is reported once with its reason and how many entries were
skipped; a bad file does not stop the others from importing.

The summary looks into `.zip` and `.tar` archives as well; `cars.zip/data.yaml` is
the `data.yaml` in `cars.zip`. Images with a YOLO label file are counted when there
is a `data.yaml` or another list of names. YOLO `.txt` files without one are
imported all the same, but they do not appear in it.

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
| not a readable archive | A `.zip` or `.tar` that could not be opened, is broken or needs a password |
| not a path inside the archive | A member of an archive whose path leads out of it or has a drive (`C:/x`) |
| not enough disk space to extract the archive | The archive's contents would not fit on the server's disk |
| not a supported image format / not a supported video format | A file inside an archive, or of the other media kind |
| the project already has a file with this name | An image or video of that name is already in the project (also two archive members with the same name in different folders). If that file was lost, an administrator can put it back into the storage; deleting the image frees the name, but deletes its labels too |
| not a readable image | The file has an image extension but does not decode |
| too large: an image can have 178,956,970 pixels at most | See [Limits](#limits) |
| not a readable video | OpenCV could not read the video's frame count, rate or size |

Annotation files that cannot be used are skipped the same way. The preview
lists them with their reason, and after creating or importing they appear in
the skipped list, for example `captions.json: 25,014 caption entries skipped,
no categories`, `labels.json: malformed JSON: …`, or `data.yaml: the YOLO
config has no class names (names)`. A file whose entries are all skipped is
listed; when only some entries were skipped, the server logs one summary
warning per file with the counts by reason. Two things are always listed: classes that the
project does not have, with how many annotations were left out for each, and values
that could not be stored, such as those of an attribute that the class does not have.

### An import that is cut off

When the media storage or the disk fails during an import, the answer is an error
(503 or 507) that names what did not get in: `added`, `not_added` (the first 100)
and `not_in_storage` in its `context`. What got in stays. The rest is still in the
upload: press **Import** again, or send the same `upload_id`, within an hour. A
project that could not be created is gone, and its upload is whole again. Images
sent directly to `POST /projects/{name}/images` have to be sent again.

Annotations are stored some images at a time, so that others can save meanwhile.
When the server stops in between, each image has either all of its new annotations
or all of its old ones: import the same files again to have the rest. A track of an
earlier import that loses its last object to a new one is removed; one that a
person made, or whose objects a person saved, stays.

What a colleague changes meanwhile holds: objects of a class that was renamed get
its new name. A picture or a frame with a new object of a class that was deleted
or merged into another keeps the annotations it has, and the import names it.

An image that somebody annotated while its file was on its way to the storage is
kept with its annotations. Its file is then only on the server that received it
(`not_in_storage`), and an administrator has to upload it to the storage.

## Annotation files

Annotations travel in the same upload as the images, loose or inside the
archive. They are matched to images [by filename](#filenames), and they are imported as
**annotations**, not predictions: they count as done in the
[image browser](image-browser.md) but are not marked reviewed. The one
exception is Label Studio `predictions`, which stay suggestions for review.

### Photos stored on their side

A phone often stores a photo lying on its side or upside down, and writes into the file
how to turn it (the EXIF orientation). VisioFirm works on the picture **as you see it**: its width and
height, every coordinate and what a model gets are those of the upright picture. The
file is not changed. A WebP is taken as it is stored, as Chrome and Firefox show it.

Some programs ignore the orientation, and their labels are for the picture on its side.

- COCO, COCO-Text, CVAT, LabelMe, Label Studio and PAGE-XML files give the size of
  each picture. Where it is that of the picture on its side, its labels are left out, and the import names
  the picture. A label PNG of that size is refused too.
- **YOLO, DOTA, ICDAR and PaddleOCR files give no size**, and the size does not tell of a
  photo that is upside down, mirrored or square. VisioFirm takes these labels as made for the upright
  picture. Look at a few after the import.

To import such labels, turn the pixels of the pictures the way that the program saw them:
save copies without the orientation, for instance with
`exiftool -Orientation= -overwrite_original *.jpg`, and import those with the labels.

### COCO

A `.json` file is read as COCO unless its content identifies it as Label
Studio (a task list with `data` and `annotations`/`predictions`) or LabelMe
(`shapes` with `imagePath`). Each entry of `images` is matched to an
image in the project by its `file_name`. A folder in it (`train/a.jpg`) is
passed over, unless the upload has a picture of the same name in another folder.
Each annotation's `category_id` is mapped through
`categories` to a name, and the name to one of your classes.

| Project type | What is taken from each annotation |
|---|---|
| Bounding Box, Oriented Bounding Box | `bbox` (`[x, y, width, height]` in pixels) |
| Segmentation | the largest polygon of `segmentation`; the import says how many other parts were left out |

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
project's class order does not matter. The lists that other programs send, with
a name in each line, serve the same way: Label Studio's `classes.txt` and CVAT's
`obj.names`. When such files differ from each other or from the `data.yaml`, no
YOLO label is imported, and the import names both files. Without any of them,
the class number is an index into **the project's class list, in its order**. A
`data.yaml` without a `names` counts as none. One that cannot be read (malformed,
not a mapping, `names` with no names in it, or with aliases (`*name`) that stand
for more than a million characters) leaves the order unknown: unless another of
these files gives it, no YOLO label is imported, and the import says why. Bad label
rows (wrong number of values, non-numeric coordinates, a zero-size box) are
skipped; the import says how many, in one line for all label files of which
nothing could be used, and the server logs the others.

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

A `<box>` goes into a task of polygons too, as a box. One with a `rotation` is
there the polygon of its four corners, and a rotated box in an Oriented Bounding
Box project; a Bounding Box project gets the upright box around it, and the
import says how many there were.

### Label Studio JSON

A JSON list of tasks (or one task) with `data` and `annotations` /
`predictions`: each region is converted from percentages of the image back to
pixels — `rectanglelabels` (with rotation), `polygonlabels`, `polyline`,
`keypointlabels` and `choices` — and its `meta.attributes` are attached as
object attributes. `annotations` import as annotations; `predictions` import
as suggestions with their `score` as confidence. The image is matched by the
basename of `data.image` (local-files URLs, paths and plain filenames alike).
A rectangle goes into a task of polygons too: as a box, or, when it is rotated,
as the polygon of its corners.

### LabelMe JSON

A JSON object with `shapes` and `imagePath`: `rectangle` becomes a box,
`polygon` a polygon, `linestrip` a polyline, `point` a point; `attributes`
(or `flags`) carry the object's attributes. A `rectangle` goes into a task of
polygons too, as a box. Images match by the basename of `imagePath`, else by the
name of the JSON file.

### DOTA

On an Oriented Bounding Box task, a `.txt` file with ten fields per row
(`x1 y1 x2 y2 x3 y3 x4 y4 label difficult`) whose stem matches an image is
read as DOTA: the four corners become the box's centre form and rotation. The
`difficult` mark is kept when the class has a true/false attribute named
`difficult`; add it before importing, as a mark with nowhere to go is dropped,
and the import's result says how many were.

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

Labels find their picture in this order:

1. by its exact name, in any folder;
2. by the `picture_names.txt` of a VisioFirm export, which
   [gives pictures that differ only in their suffix names of their own](exporting.md#pictures-that-differ-only-in-their-suffix);
3. for a file that is named after its picture, as in YOLO, DOTA, ICDAR or a folder
   of masks, by the name without its suffix, if only one picture has it, in the
   project and in the upload.

A name in another case is found too, as `IMG_1.txt` for `img_1.jpg`, where only one
picture fits it and none has it exactly.

Where two could be meant, such as `train/a.jpg` and `val/a.jpg` or `a.png` and
`a.jpg`, neither gets the labels, and the import names the file.

A file that cannot be read never stops an import: it is named with the reason, and
the rest is imported. Members of an archive with a path that leads out of it or has
a drive (`C:/x`) are not unpacked, and named too. A backslash in their names is
read as a folder, as old Windows programs write it.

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
# {..., "classes":[{"name":"car","attributes":[{"key":"color","type":"select","options":["red","blue"],...}]}, ...]}
# POST /projects takes the names as "classes", and {"car": [...]} as "attributes"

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
| `GET /uploads/{id}/annotations?classes=` | The summary above, and in `classes` those of the files with their attributes |
| `DELETE /uploads/{id}` | Discard an upload |
| `POST /projects` | Create a project; `upload_id` imports it, `attributes` gives the classes theirs before that, `target_fps` for video |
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
It answers `{"added": n, "received": n, "rejected": [filenames], "reasons":
[{"filename", "reason"}], "advice": null}`; a name already in the project is rejected rather than
written over.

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

An image can have 178,956,970 pixels at most, about 13,377 by 13,377, however
it comes in: a file of a few bytes can claim more than the memory holds. Cut a
larger one, such as a satellite image, into tiles first.

## Related

- [The image browser](image-browser.md): finding the images once they are in
- [AI pre-annotation](pre-annotation.md): labelling what arrived unlabelled
- [Exporting](exporting.md): the formats a dataset leaves in
- [Configuration](../configuration.md)
