# Getting started

## Install

VisioFirm needs Python 3.11 or newer.

```bash
pip install -U visiofirm                  # the platform: API, UI, storage
pip install -U 'visiofirm[all]'           # plus the model stack for pre-annotation
pip install -U 'visiofirm[ultralytics]'   # plus the YOLO models, which `all` leaves out
```

The extras are separate because they are different weight classes: the
platform is around 120 MB of dependencies, the model stack around 1.9 GB.
Install `visiofirm` on a server that only serves annotation work, and
`visiofirm[inference]` wherever models actually run.

| Extra | Adds | For |
|---|---|---|
| `inference` | torch, transformers, docTR | pre-annotation, tracking, segmentation, depth, the docTR OCR engine |
| `ocr` | rapidocr, onnxruntime | local OCR: RapidOCR with PP-OCRv5 ONNX (the default engine) |
| `ultralytics` | the above plus ultralytics (AGPL-3.0) | the YOLO models; not part of `all` |
| `postgres` | psycopg | PostgreSQL instead of the default SQLite file |
| `queue` | redis | spreading jobs across worker processes |
| `plots` | matplotlib | the plotting helpers in the Python SDK |
| `all` | all of the above | a workstation |

Or run the published image, with nothing to install but Docker:

```bash
docker run -d -p 8000:8000 -v visiofirm-data:/data ghcr.io/oschai/visiofirm:latest
```

See [Docker](deployment/docker.md) for the model-stack image and for keeping the
data in a folder of your own.

## First run

```bash
visiofirm
```

On a fresh install this starts the [setup wizard](cli.md#visiofirm-setup):
it asks where to listen, where the data lives, which device to run models on,
and offers to create your first account. Then it starts the server and opens
a browser at `http://localhost:8000`.

Everything it asks is also a flag or an environment variable; skip it with
Ctrl-C and run `visiofirm setup` whenever you like.

## Annotate something

<video src="videos/create.webm" poster="videos/create.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/create.vtt" srclang="en" label="English" default></video>

1. **Create a project.** *New project* on the dashboard. Pick a setup
   type — this fixes what the editor lets you draw, so it cannot be changed
   later:

   | Setup type | You draw |
   |---|---|
   | Bounding Box | axis-aligned rectangles |
   | Oriented Bounding Box | rectangles with a rotation handle |
   | Segmentation | polygons |
   | Semantic Segmentation | a class for every pixel, with a brush, a fill and one-click SAM |
   | Text Recognition (OCR) | text boxes, rotated boxes or polygons transcribed in reading order; see [OCR projects](guides/ocr.md) |
   | Classification | one label per image, no geometry |
   | Video Detection / Video Segmentation / Video Keypoints | boxes, polygons or skeleton poses, on video frames |
   | 3D Bounding Box | boxes in metres, on a depth map from the photo |
   | 3D Scene | boxes in point clouds and meshes you import (needs `visiofirm[scenes]`) |

2. **Add classes.** Comma-separated, or search the COCO list (*Select all* and
   *Clear* act on the classes the search shows). The order matters: a YOLO
   export numbers classes by it. In an OCR project the classes are optional
   entity types (phone number, address), and you pick its default language.

3. **Upload.** Drag in images, videos, a folder, or a zip or tar archive. An archive
   that also contains COCO or YOLO annotation files has them imported and
   matched to the images automatically. Small files travel in batches of up to
   50 files or 8 MB, large ones in 8 MB chunks, three requests at a time; a
   failed request is retried, the progress bar counts files and bytes,
   *Cancel* stops the upload, and the summary lists any file that was skipped
   and why.

4. **Let a model have the first pass.** *Pre-annotate*, pick a model, and
   review what it proposes. See [AI pre-annotation](guides/pre-annotation.md).

5. **Correct.** Click an image to open the editor. Drag to draw, click to
   select, drag a handle to resize; *Shortcuts* above the canvas lists the
   keyboard map. Saving marks the image reviewed.

6. **Export.** *Export* on the dashboard, choose a format and your splits, and
   a zip downloads. See [Exporting](guides/exporting.md).

## Where things are kept

Everything lives in one cache directory:

| Platform | Path |
|---|---|
| Linux | `~/.cache/visiofirm_cache` |
| macOS | `~/Library/Caches/visiofirm_cache` |
| Windows | `%LOCALAPPDATA%\visiofirm_cache` |

```
visiofirm.db        every project, account and annotation
projects/<name>/    the images and videos themselves
weights/            downloaded model weights, shared between projects
visiofirm.env       what `visiofirm config set` writes
secret.key          the session signing key, generated on first run
```

Override the root with `VISIOFIRM_CACHE_DIR`. `visiofirm doctor` prints the
resolved paths.

## Next

- [Concepts](concepts.md): projects, predictions, organisations and roles.
- [Account security](guides/account-security.md): passkeys, two-step sign-in
  and access tokens.
- [Command line](cli.md) and [Python SDK](guides/python-sdk.md), to script it.
- [FAQ and troubleshooting](faq.md), when something does not work.
