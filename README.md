<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/brand/lexend-landing-dark.webp">
  <img src="docs/media/brand/lexend-landing.webp" alt="VisioFirm" width="420">
</picture>

# VisioFirm: fast, mostly automated annotation for computer vision

**English** · [Français](README-fr.md)

[![CI](https://github.com/OschAI/VisioFirm/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OschAI/VisioFirm/actions/workflows/ci.yml)
[![CodeQL](https://github.com/OschAI/VisioFirm/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/OschAI/VisioFirm/actions/workflows/codeql.yml)
[![GitHub Stars](https://img.shields.io/github/stars/OschAI/VisioFirm?style=social)](https://github.com/OschAI/VisioFirm/stargazers)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://github.com/OschAI/VisioFirm/blob/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/visiofirm.svg)](https://pypi.org/project/visiofirm/)
[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![arXiv](https://img.shields.io/badge/arXiv-2509.04180-b31b1b.svg)](https://arxiv.org/abs/2509.04180)

**VisioFirm** is an open-source annotation tool for computer vision datasets.
A model makes the first pass; you review and correct instead of drawing from
scratch. It runs on a laptop with one command, or as a multi-user server behind
nginx and PostgreSQL, from the same codebase.

![VisioFirm in 25 seconds: drawing a box, AI suggestions, one-click segmentation, and a 3D box from a single photo](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/overview.webp)

> [!NOTE]
> **New in 2.0**
> * **A guided tour and a sample project**, edits that save themselves, a list
>   of objects to hide and lock, and *Share* on every project.
> * **Image OCR:** a *Text recognition (OCR)* preset and `text_region` type:
>   text boxes, rotated boxes or polygons with a transcription, language,
>   legibility, granularity and reading order. Local engines (RapidOCR with
>   PP-OCRv5 ONNX by default, docTR, Tesseract), inline review with confidence
>   filters, full-text search, COCO-Text, ICDAR, PAGE-XML and PaddleOCR
>   exports and imports.
> * **Multi-task projects and the annotation-type registry**, plus teams,
>   review, several annotators per image, incidents, the component kit and the
>   typed Python SDK v2.
> * **Interoperability and webhooks:** CVAT XML 1.1 (images and video tracks
>   with attributes and skeletons), Label Studio JSON (its predictions kept as
>   suggestions), LabelMe JSON and DOTA import and export; HMAC-SHA256-signed
>   project- or workspace-scoped webhooks with retries, a delivery log and
>   test sends.
> * **Fields, metadata, timeline events and custom columns** on every project:
>   typed item fields, read-only item metadata from CSV/JSON sidecars, video
>   events and segments with derived counts, up to 10 sortable/filterable
>   custom grid columns, versioned `project.json` schemas with impact previews,
>   and five project templates including the pack-picks video example.
> * **Data manager and analytics:** a structured filter builder with AND/OR
>   groups saved in the URL and view, sorts by updated, confidence, agreement,
>   uncertainty, objects and comments, bulk actions on all matching images as
>   background jobs, active time tracking in the editor, and a project
>   Analytics page (per person and per day, CSV export) with time and accuracy
>   in the admin console.
> * **The editor from the keyboard:** a key for any class, shortcuts you can
>   change, a command palette (<kbd>Ctrl</kbd>+<kbd>K</kbd>), an attribute mode
>   that goes from object to object, the labelling guide inside the editor, and
>   a history of the image's edits and saves.
>
> See the [changelog](CHANGELOG.md) for everything.

## Install

VisioFirm needs Python 3.11 or newer, or only Docker.

### With a Python package manager

**pip**

```bash
pip install -U visiofirm
```

**uv**

```bash
uv tool install visiofirm        # the visiofirm command, in an environment of its own
uvx visiofirm                    # or run it once without installing
uv pip install -U visiofirm      # or into the active environment
```

**conda** (VisioFirm comes from PyPI inside a conda environment)

```bash
conda create -n visiofirm python=3.12
conda activate visiofirm
pip install -U visiofirm
```

Pick the extras you need, with any of them, e.g. `pip install -U 'visiofirm[all]'`
or `uv tool install 'visiofirm[all]'`:

| Extra | Adds | For |
|---|---|---|
| *(none)* | the app alone: API, UI and storage | a server that only serves annotation work (about 300 MB, 500 MB on Linux) |
| `inference` | torch, transformers | pre-annotation (Grounding DINO, RT-DETRv2), SAM 2.1 segmentation and tracking, depth (about 1.6 GB in all, more with CUDA) |
| `ultralytics` | `inference` plus ultralytics | YOLO26, YOLOE, YOLO-World, your own YOLO weights, YOLO depth heads (AGPL-3.0, not in `all`) |
| `postgres` | psycopg | PostgreSQL instead of the default SQLite file |
| `queue` | redis | spreading jobs across `visiofirm worker` processes |
| `plots` | matplotlib | the plotting helpers in the Python SDK |
| `parquet` | pyarrow | the VisioFirm Parquet export, every task in one table |
| `ocr` | rapidocr, onnxruntime | reading text in pictures (RapidOCR) |
| `doctr` | `inference` plus docTR | a second engine for reading text, for documents (not in `all`) |
| `all` | everything except `doctr` and `ultralytics` | a workstation |

After `ocr`, `doctr`, `ultralytics` or `all`, run
`pip install --force-reinstall --no-deps opencv-contrib-python-headless`: these extras can overwrite VisioFirm's OpenCV
with one that lacks most video trackers. `visiofirm doctor` tells you, with the command for uv too.

From a clone, for development:

```bash
git clone https://github.com/OschAI/VisioFirm.git
cd VisioFirm
pip install -e '.[all,dev]'
```

### With Docker

Nothing to install but Docker itself:

```bash
docker pull ghcr.io/oschai/visiofirm:latest
docker run -d -p 8000:8000 -v visiofirm-data:/data ghcr.io/oschai/visiofirm:latest
```

Then open http://localhost:8000. Projects, accounts and weights live in the
`visiofirm-data` volume.

| Image | Contents |
|---|---|
| `ghcr.io/oschai/visiofirm:latest` | the app: API, UI and storage (amd64, arm64) |
| `ghcr.io/oschai/visiofirm:latest-inference` | the app plus the CPU model stack (amd64) |

Pin a release with `1.6.0` (or `1.6.0-inference`). See [Docker](docs/deployment/docker.md)
to keep the data in a folder of your own, or to run with PostgreSQL.

## What it does

- **Every common annotation type**: bounding boxes, oriented boxes, polygons,
  semantic label maps and classification, on images and on video, plus
  keypoints with skeletons on images and video, and polylines and points on
  images, in one editor.
- **Per-object attributes**: typed fields on any class (select, multi,
  checkbox, number, free text) with defaults, required fields and Alt+1–9
  toggles; in video, per-track and per-frame values with timeline lanes; a
  shared field engine behind them.
- **Several tasks on the same images**: a multi-task project asks for boxes,
  rotated boxes, polygons and an image's class at once, each with its own
  classes; a switcher above the image moves between them. New annotation
  types plug in through a registry.
- **AI pre-annotation**: run a detector over the whole project and get
  suggestions, not finished work. Filter them by confidence, class, source
  (model or assistant) and model run, reveal them on first draw when
  anchoring bias matters, and *Accept suggestions* takes everything above a
  threshold in one go. Every model, agent and import write is a **suggestion
  run**; evaluate one against the Final set (per-class precision, recall, F1,
  mAP@.5 and @.5:.95, confusion matrix, per-image FP/FN, OKS for keypoints,
  OCR CER/WER, two runs side by side) and label next by uncertainty.
- **Large projects**: imports upload in batches with progress, retry and
  cancel; the image browser pages through a project on demand, so a million
  images open and scroll like ten.
- **One-click segmentation**: click an object and SAM 2.1 returns its outline as
  an editable polygon.
- **3D bounding boxes from a single photograph**: depth per pixel in metres, a
  box fitted from one click, a point cloud to check it in.
- **3D point clouds and meshes**: PLY, PCD, LAS/LAZ, OBJ, glTF or STL as they
  are, with boxes placed on the surface and fitted in top, side and front views.
- **Video**: persistent object tracks across frames; annotate one frame and let
  a tracker carry the boxes or polygons through the clip (OpenCV trackers,
  interpolation, or SAM 2 propagation); skeleton keypoints tracked per joint
  with interpolation, Lucas–Kanade optical flow or an optional pose model;
  per-track and per-frame attributes with draggable timeline lanes.
- **Exports** to COCO, YOLO, Pascal VOC, CSV, masks, MOT, KITTI and nuScenes,
  with train / validation / test splits, or every task in one VisioFirm JSONL
  or Parquet file.
- **Built for teams too**: workspaces with owner, editor and viewer roles,
  SQLite or PostgreSQL, and a job queue for separate model workers.
- **Errors you can trace**: every request has an id, logs are JSON lines, and
  unexpected errors from the server, jobs, agents and browsers are grouped
  into redacted incidents in the admin console, with `visiofirm
  support-bundle` for bug reports. Sentry and OpenTelemetry are optional.
- **Several annotators per image**: in a shared project each member can
  annotate an image on their own (blind by default), then a Compare tab
  matches their passes object by object, scores the agreement with and
  without the AI's suggestions, and merges the result into the final
  annotation. Comments with @mentions sit in a foldable panel beside the image.
- **Queues and review for teams**: assign images or share them out, work
  through your queue with Submit & next, see who else has an image open (a
  soft claim that never blocks a save), skip with a reason, and have a
  reviewer accept or send images back with an issue. Sampling, rework routing
  and a per-person task limit are project settings.
- **An image browser you lay out**: pick, order and save the columns of the
  list -- status, annotators, pre-annotator, agreement, classes, comments and
  more -- and the cards show the same fields.
- **Nothing lost, nothing hidden**: a save chip beside *Approve* says whether
  the image in view is saved, saving, waiting for the network or refused, and
  failed saves are kept and retried. Pre-annotation, tracking, exports and
  imports run in an activity tray with progress, counts and time left while
  you keep working; a failure says why, with *Retry*, the incident id to quote
  and, when the GPU runs out of memory, *Resume on CPU*.
- **Fast from the keyboard**: every action has a shortcut you can change, or is
  a few letters away in the command palette; classes have keys of their own;
  attribute mode fills in a whole image with <kbd>Tab</kbd> and the digits. The
  labelling guide opens in the editor whenever it changes, and the history goes
  back to any step.
- **Settings that stay out of the way**: a project's classes, colours, line
  widths and labelling guide in one place, private or shared visibility,
  transfer, archive (read-only) and delete; and per-person display
  preferences (opacity, line thickness, labels, crosshair, autosave…) applied
  live in the editor. All of it is in the API, the SDK and the agent tools.
- **Secure sign-in**: passkeys, two-step sign-in with an authenticator app and
  recovery codes, a list of signed-in sessions you can end, and access tokens
  limited to chosen projects, read-only or read-write, with an expiry.
- **An assistant and your own agents**: connect any OpenAI-compatible model
  (Ollama, LM Studio, vLLM, a hosted API) and ask it to label in plain words,
  or let Claude Code, Codex and other MCP clients work on a project with their
  own revocable tokens. Their boxes arrive as suggestions, and anything
  destructive waits for your approval.
- **Dataset versions**: commit, tag, diff and export from a tag, from the
  browser, the API or a git-like command line.
- **Open formats and webhooks**: import and export CVAT XML 1.1 (images and
  video tracks with attributes and skeletons), Label Studio JSON (its predictions
  kept as suggestions), LabelMe JSON and DOTA; subscribe project- or
  workspace-wide webhooks to the event catalogue with HMAC-SHA256 signing,
  retries, a delivery log and a test send.

## See it work

**AI pre-annotation**: open-vocabulary or pretrained models propose, you decide.

![AI pre-annotation: running a model across the project, filtering by confidence, and accepting the suggestions](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/pre-annotation.webp)

**One-click segmentation**: one click, an editable polygon.

![One-click segmentation: clicking an object returns its outline as a polygon](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/one-click.webp)

**3D bounding boxes**: depth from a single photo, a metric box from one click,
and a point cloud to orbit.

![3D annotation: depth estimation, one click to a 3D box, the point cloud, and its size in metres](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/three-d.webp)

**3D point clouds & meshes**: PLY, PCD, LAS, OBJ, glTF or STL as they are,
boxes placed on the surface and fitted in top, side and front views.

![3D scenes: one click on an object of a point cloud for a box, its top, side and front views, and turning the scene](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/three-d-scenes.webp)

**Semantic segmentation**: a class for every pixel, painted with a brush, a
fill or one SAM click, or proposed by a scene model.

![Semantic segmentation: a scene model's label map approved, then corrected with one-click fills, the fill and the brush](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/semantic-segmentation.webp)

**Video tracking**: annotate a frame or two, track the rest.

![Video annotation: drawing on two frames and letting a tracker follow the car in between](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0/docs/media/tracking.webp)

[Twenty-four short films](https://oshai.dev/docs/getting-started/video-tutorials/),
with captions you can switch off, show the rest: from the guided tour to review,
evaluation, sign-in security, the assistant and Codex. The photographs are by
other people: [credits](docs/media/CREDITS.md).

## Quick start

```bash
visiofirm
```

The first run asks where to listen, where to keep data and which device to run
models on, and offers to create your first account. Then it opens
`http://localhost:8000`.

1. **Create a project**: pick its type (box, oriented box, polygon, semantic
   segmentation, classification, video, 3D boxes from photos or 3D scenes) and
   its classes.
2. **Upload** images, a folder, a video, or an archive. COCO or YOLO labels in
   an archive are imported with the images; unsupported or malformed annotation
   files (such as COCO captions or a YOLO config without names) are skipped
   with a reason instead of failing the import.
3. **Pre-annotate**: choose an open-vocabulary, pretrained or custom model and
   run it across the project.
4. **Correct** in the editor. Press <kbd>?</kbd> for the keyboard map.
5. **Export** the dataset in the format your training code expects.

## Command line

```bash
visiofirm                         # start the server (same as `visiofirm serve`)
visiofirm doctor                  # what is installed, which device, what is reachable
visiofirm users list|add|passwd|sign-out|enable|reset-2fa|api-key
visiofirm workspaces ...          # shared workspaces and their members
visiofirm worker                  # run queued model jobs in a separate process
visiofirm login <server>          # then clone, push, commit, tag, diff, pull: datasets like git
visiofirm create|preannotate|accept|evaluate|compare|bulk ...   # and the work itself
```

Passwords are stored as argon2id hashes and cannot be recovered;
`visiofirm users passwd <user>` sets a new one. See [docs/cli.md](docs/cli.md).

## Python SDK and REST API

```python
from visiofirm import Box, Client

vf = Client.from_env()  # VISIOFIRM_URL and VISIOFIRM_API_KEY (a token from Settings > Security)
cars = vf.project("Cars")
for image in cars.images(where={"status": "pre_annotated"}):  # typed, paged lazily
    print(image.filename, image.max_confidence)
with cars.batch() as batch:  # many images per request
    batch.predict("a.jpg", Box("car", 10, 20, 120, 80, confidence=0.9))
cars.export("coco", to="cars.zip")  # streamed to disk
```

The client covers every endpoint and option of the API, with typed answers,
retries, resumable uploads, typed errors and an `AsyncClient` with the same
methods; `VFExporter` writes any
export format on the machine that holds the data; see
[docs/guides/python-sdk.md](docs/guides/python-sdk.md). Every endpoint is in the OpenAPI
schema, browsable at `/api/v1/docs` on a running server, and in
[docs/api/](docs/api/index.md).

## Use it from an LLM agent (MCP)

[`visiofirm-mcp`](https://github.com/OschAI/visiofirm-mcp) ([PyPI](https://pypi.org/project/visiofirm-mcp/))
connects Claude Code, Codex, Claude Desktop and other MCP clients to a
VisioFirm server, so an agent can list images, propose labels, segment, review,
manage projects and export in plain words. It is a small separate package; the agent's machine
needs only [uv](https://docs.astral.sh/uv/):

```bash
uvx visiofirm-mcp --version
```

In VisioFirm, open **Settings → Assistant & MCP**, turn on **MCP: use your own
agent** and click **Connect** next to your agent: it gets its own revocable
token. The agent's labels arrive as suggestions, and anything destructive
waits for your approval. See [MCP](docs/guides/mcp.md).

## Running it for a team

A laptop install needs nothing more. When several instances share the data,
use PostgreSQL:

```bash
pip install -U 'visiofirm[postgres]'
export VISIOFIRM_DATABASE_URL='postgresql+psycopg://visiofirm:secret@localhost/visiofirm'
visiofirm serve
```

The schema is created and upgraded on startup. `docker compose --profile
postgres up` brings up a server configured this way. Deployment behind nginx,
scaling workers and upgrading are covered in [docs/deployment/](docs/deployment/index.md).

## Documentation

| You want to | Read |
|---|---|
| Watch rather than read | [Video tutorials](docs/videos.md) |
| Annotate something today | [Getting started](docs/getting-started.md) |
| Ask for several kinds of annotation at once | [Tasks and multi-task projects](docs/guides/tasks.md) · [Annotation types](docs/guides/annotation-types.md) |
| Add attributes to objects | [Attributes](docs/guides/attributes.md) |
| Add fields, metadata and custom columns | [Fields, metadata and custom columns](docs/guides/fields-columns.md) |
| Start from a template | [Templates](docs/guides/templates.md) · [project.json reference](docs/guides/project-json.md) |
| Label poses, polylines or points | [Keypoints and skeletons](docs/guides/keypoints.md) |
| Bring data in | [Importing](docs/guides/importing.md) · [Image browser](docs/guides/image-browser.md) |
| Let a model do the first pass | [AI pre-annotation](docs/guides/pre-annotation.md) · [Models](docs/guides/models.md) · [Runs and evaluation](docs/guides/evaluation.md) |
| Annotate video | [Video](docs/guides/video.md) |
| Label every pixel | [Semantic segmentation](docs/guides/semantic-segmentation.md) |
| Transcribe text in images | [OCR projects](docs/guides/ocr.md) |
| Annotate in 3D | [3D boxes from a photo](docs/guides/three-d.md) · [3D point clouds and meshes](docs/guides/three-d-scenes.md) |
| Annotate an image several times, compare, discuss | [Several annotators](docs/guides/multiple-annotators.md) |
| Hand work out to a team and review it | [Teams, queues and review](docs/guides/teams-and-review.md) |
| Get the data out | [Exporting](docs/guides/exporting.md) |
| Tune the display, set a project up | [Settings](docs/guides/settings.md) |
| Secure your account | [Account security](docs/guides/account-security.md) |
| Ask a model or an agent to label | [Assistant](docs/guides/assistant.md) · [MCP](docs/guides/mcp.md) |
| Version a dataset | [Dataset versions](docs/guides/versions.md) |
| Look something up | [FAQ](docs/faq.md) · [Glossary](docs/glossary.md) · [Command line](docs/cli.md) |
| Drive it from a script | [Python SDK](docs/guides/python-sdk.md) · [REST API](docs/api/index.md) |
| Run it for a team | [Deployment](docs/deployment/index.md) · [Security](docs/security.md) |
| Change the code | [Architecture](docs/architecture.md) · [Contributing](docs/contributing.md) |

## Community and support

- **Issues**: report bugs or request features [here](https://github.com/OschAI/VisioFirm/issues).
- **Security**: see [SECURITY.md](SECURITY.md).

## Roadmap

- Object storage for media, so replicas need no shared volume.
- 3D boxes from stereo pairs, alongside the single-photo depth model and point clouds.

## License

Apache 2.0. See [LICENSE](LICENSE).

VisioFirm uses third-party software and models under their own licences:

| Project | Used for | Licence |
|---|---|---|
| [SAM 2](https://github.com/facebookresearch/sam2) | one-click segmentation, video propagation | Apache 2.0 and BSD 3-Clause |
| [Hugging Face Transformers](https://github.com/huggingface/transformers) | runtime for SAM 2.1, Grounding DINO, RT-DETRv2, CLIP | Apache 2.0 |
| [RT-DETRv2](https://github.com/lyuwenyu/RT-DETR) | fixed-class (COCO) detection | Apache 2.0 |
| [Ultralytics](https://github.com/ultralytics/ultralytics) (optional extra) | YOLO, YOLOE, YOLO-World | AGPL-3.0 |
| [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) | open-vocabulary detection | Apache 2.0 |
| [OpenAI CLIP](https://github.com/openai/CLIP) | classification suggestions | MIT |
| [EoMT](https://github.com/tue-mps/eomt) | semantic segmentation | MIT |
| [UperNet ConvNeXt-T](https://huggingface.co/openmmlab/upernet-convnext-tiny) | semantic segmentation | MIT |
| [SegFormer-B0](https://huggingface.co/nvidia/segformer-b0-finetuned-ade-512-512) | semantic segmentation | NVIDIA, non-commercial |
| [MoGe](https://github.com/microsoft/MoGe) | monocular depth for 3D (vendored code) | MIT; weights per their model card |
| [EfficientSAM3](https://github.com/SimonZeng7108/efficientsam3) (optional) | alternative segmenter | SAM License |

## Citation

```bibtex
@misc{ghazouali2025visiofirm,
    title={VisioFirm: Cross-Platform AI-assisted Annotation Tool for Computer Vision},
    author={Safouane El Ghazouali and Umberto Michelucci},
    year={2025},
    eprint={2509.04180},
    archivePrefix={arXiv},
    primaryClass={cs.CV}
}
```

Built by [Safouane El Ghazouali](https://github.com/safouaneelg). If it helps
your workflow, a star helps others find it.
