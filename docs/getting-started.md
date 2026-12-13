# Getting started

## Install

VisioFirm needs Python 3.11 or newer.

```bash
pip install -U visiofirm          # the platform: API, UI, storage
pip install -U 'visiofirm[all]'   # plus the model stack for pre-annotation
```

The extras are separate because they are different weight classes: the
platform is around 120 MB of dependencies, the model stack around 1.9 GB.
Install `visiofirm` on a server that only serves annotation work, and
`visiofirm[inference]` wherever models actually run.

| Extra | Adds | For |
|---|---|---|
| `inference` | torch, ultralytics, transformers | pre-annotation, tracking, segmentation |
| `postgres` | psycopg | PostgreSQL instead of the default SQLite file |
| `queue` | redis | spreading jobs across worker processes |
| `plots` | matplotlib | the plotting helpers in the Python SDK |
| `all` | all of the above | a workstation |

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

1. **Create a project.** *Create New Project* on the dashboard. Pick a setup
   type — this fixes what the editor lets you draw, so it cannot be changed
   later:

   | Setup type | You draw |
   |---|---|
   | Bounding Box | axis-aligned rectangles |
   | Oriented Bounding Box | rectangles with a rotation handle |
   | Segmentation | polygons |
   | Classification | one label per image, no geometry |
   | Video Detection / Video Segmentation | the same, on video frames |
   | 3D Bounding Box | boxes in metres, on a depth map from the photo |

2. **Add classes.** Comma-separated, or search the COCO list. The order
   matters: a YOLO export numbers classes by it.

3. **Upload.** Drag in images, a folder, or a zip/tar/rar archive. An archive
   that also contains COCO or YOLO annotation files has them imported and
   matched to the images automatically. YOLO class ids are read with the names
   in `data.yaml`; without that file they follow the order of your classes.

4. **Let a model have the first pass.** *Pre-annotate*, pick a model, and
   review what it proposes. See [AI pre-annotation](guides/pre-annotation.md).

5. **Correct.** Click an image to open the editor. Drag to draw, click to
   select, drag a handle to resize, and press <kbd>?</kbd> for the full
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
