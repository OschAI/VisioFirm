<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/brand/lexend-landing-dark.webp">
  <img src="docs/media/brand/lexend-landing.webp" alt="VisioFirm" width="420">
</picture>

# VisioFirm: fast, mostly automated annotation for computer vision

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

![VisioFirm in 25 seconds: drawing a box, AI proposals, one-click segmentation, and a 3D box from a single photo](https://raw.githubusercontent.com/OschAI/VisioFirm/v1.4.0/docs/media/overview.webp)

> [!NOTE]
> **New in 1.4**
> * **3D bounding boxes from ordinary photos.** MoGe-2 estimates metric depth,
>   one click fits a box in metres, and the point cloud can be orbited and
>   annotated. Boxes turn on all three axes and export to KITTI and nuScenes.
> * **One-click segmentation on the server** with SAM 2.1: better outlines than
>   the old in-browser model, with no download in the browser. The model is
>   unloaded when no editor is open.
> * **A permissive model stack by default**: SAM 2.1, Grounding DINO, RT-DETRv2
>   and MoGe-2 all run through `transformers` or vendored MIT code. The YOLO
>   family (YOLO26, YOLOE, YOLO-World and your own Ultralytics weights) is an
>   opt-in extra, since Ultralytics is AGPL-3.0. Oriented-box models keep their angles.
> * **One database instead of a file per project.** The first start after
>   upgrading imports existing projects and accounts automatically (annotations,
>   reviews and API keys included) and keeps the old files as `*.imported`.
> * **Workspaces** for teams, a REST API with an OpenAPI schema, and a Python SDK.

## What it does

- **Every common annotation type**: bounding boxes, oriented boxes, polygons and
  classification, on images and on video, in one editor.
- **AI pre-annotation**: run a detector over the whole project and get
  proposals, not finished work. Filter them by confidence, class and source
  (model or assistant), and *Accept predictions* takes everything above a
  threshold in one go.
- **Large projects**: imports upload in batches with progress, retry and
  cancel; the image browser pages through a project on demand, so a million
  images open and scroll like ten.
- **One-click segmentation**: click an object and SAM 2.1 returns its outline as
  an editable polygon.
- **3D bounding boxes from a single photograph**: depth per pixel in metres, a
  box fitted from one click, a point cloud to check it in.
- **Video**: annotate one frame and let a tracker carry the boxes through the
  clip (OpenCV trackers, interpolation between keyframes, or SAM 2 propagation).
- **Exports** to COCO, YOLO, Pascal VOC, CSV, masks, MOT, KITTI and nuScenes,
  with train / validation / test splits.
- **Built for teams too**: workspaces with owner, editor and viewer roles,
  SQLite or PostgreSQL, and a job queue for separate model workers.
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
  own revocable tokens. Their boxes arrive as predictions, and anything
  destructive waits for your approval.
- **Dataset versions**: commit, tag, diff and export from a tag, from the
  browser, the API or a git-like command line.

## See it work

**AI pre-annotation**: open-vocabulary or pretrained models propose, you decide.

![AI pre-annotation: running a model across the project, filtering by confidence, and accepting the predictions](https://raw.githubusercontent.com/OschAI/VisioFirm/v1.4.0/docs/media/pre-annotation.webp)

**One-click segmentation**: one click, an editable polygon.

![One-click segmentation: clicking an object returns its outline as a polygon](https://raw.githubusercontent.com/OschAI/VisioFirm/v1.4.0/docs/media/one-click.webp)

**3D bounding boxes**: depth from a single photo, a metric box from one click,
and a point cloud to orbit.

![3D annotation: depth estimation, one click to a 3D box, rotating it, and the point cloud](https://raw.githubusercontent.com/OschAI/VisioFirm/v1.4.0/docs/media/three-d.webp)

**Video tracking**: annotate one frame, track the rest.

![Video annotation: drawing on one frame and letting a tracker label the rest of the clip](https://raw.githubusercontent.com/OschAI/VisioFirm/v1.4.0/docs/media/tracking.webp)

Thirteen full-length tutorials, with captions you can switch off, are in
[docs/videos.md](docs/videos.md): from creating a project to settings,
sign-in security, the assistant, Claude Code and Codex.

## Install

VisioFirm needs Python 3.11 or newer.

```bash
pip install -U 'visiofirm[all]'          # the app plus the model stack (torch, transformers)
pip install -U visiofirm                 # the app alone: API, UI and storage, no models
pip install -U 'visiofirm[ultralytics]'  # optional: the YOLO models (AGPL-3.0)
```

The app alone is about 120 MB of dependencies; the model stack about 1.9 GB.
Install the light one on a server that only serves annotation work, and
`visiofirm[inference]` wherever models run.

| Extra | Adds | For |
|---|---|---|
| `inference` | torch, transformers | pre-annotation (Grounding DINO, RT-DETRv2), SAM 2.1 segmentation and tracking, depth |
| `ultralytics` | the above plus ultralytics | YOLO26, YOLOE, YOLO-World, your own YOLO weights, YOLO depth heads (AGPL-3.0, not in `all`) |
| `postgres` | psycopg | PostgreSQL instead of the default SQLite file |
| `queue` | redis | spreading jobs across `visiofirm worker` processes |
| `plots` | matplotlib | the plotting helpers in the Python SDK |
| `all` | everything except `ultralytics` | a workstation |

With Docker, nothing to install but Docker itself:

```bash
docker run -d -p 8000:8000 -v visiofirm-data:/data ghcr.io/oschai/visiofirm:latest
```

Then open http://localhost:8000. Projects, accounts and weights live in the
`visiofirm-data` volume. Use `ghcr.io/oschai/visiofirm:latest-inference` for the
model stack, and see [Docker](docs/deployment/docker.md) to keep the data in a
folder of your own.

From a clone, for development:

```bash
git clone https://github.com/OschAI/VisioFirm.git
cd VisioFirm
pip install -e '.[all,dev]'
```

## Quick start

```bash
visiofirm
```

The first run asks where to listen, where to keep data and which device to run
models on, and offers to create your first account. Then it opens
`http://localhost:8000`.

1. **Create a project**: pick its type (box, oriented box, polygon,
   classification, video or 3D) and its classes.
2. **Upload** images, a folder, a video, or an archive. COCO or YOLO labels in
   an archive are imported with the images.
3. **Pre-annotate**: choose an open-vocabulary, pretrained or custom model and
   run it across the project.
4. **Correct** in the editor. Press <kbd>?</kbd> for the keyboard map.
5. **Export** the dataset in the format your training code expects.

## Command line

```bash
visiofirm                         # start the server (same as `visiofirm serve`)
visiofirm doctor                  # what is installed, which device, what is reachable
visiofirm users list|add|passwd|sign-out|reset-2fa|api-key
visiofirm workspaces ...          # shared workspaces and their members
visiofirm worker                  # run queued model jobs in a separate process
visiofirm login <server>          # then clone, push, commit, tag, diff, pull: datasets like git
```

Passwords are stored as argon2id hashes and cannot be recovered;
`visiofirm users passwd <user>` sets a new one. See [docs/cli.md](docs/cli.md).

## Python SDK and REST API

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key="vfp_...")  # a token from Settings > Security
```

The client covers projects, uploads, annotations and pre-annotation jobs, and
`VFExporter` writes any export format from a script; see
[docs/python-sdk.md](docs/python-sdk.md). Every endpoint is in the OpenAPI
schema, browsable at `/api/v1/docs` on a running server, and in
[docs/api/](docs/api/index.md).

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
| Bring data in | [Importing](docs/guides/importing.md) · [Image browser](docs/guides/image-browser.md) |
| Let a model do the first pass | [AI pre-annotation](docs/guides/pre-annotation.md) · [Models](docs/guides/models.md) |
| Annotate video | [Video](docs/guides/video.md) |
| Annotate in 3D from a single photo | [3D bounding boxes](docs/guides/three-d.md) |
| Get the data out | [Exporting](docs/guides/exporting.md) |
| Tune the display, set a project up | [Settings](docs/guides/settings.md) |
| Secure your account | [Account security](docs/guides/account-security.md) |
| Ask a model or an agent to label | [Assistant](docs/guides/assistant.md) · [MCP](docs/guides/mcp.md) |
| Version a dataset | [Dataset versions](docs/guides/versions.md) |
| Look something up | [FAQ](docs/faq.md) · [Glossary](docs/glossary.md) · [Command line](docs/cli.md) |
| Drive it from a script | [Python SDK](docs/python-sdk.md) · [REST API](docs/api/index.md) |
| Run it for a team | [Deployment](docs/deployment/index.md) · [Security](docs/security.md) |
| Change the code | [Architecture](docs/architecture.md) · [Contributing](docs/contributing.md) |

## Community and support

- **Issues**: report bugs or request features [here](https://github.com/OschAI/VisioFirm/issues).
- **Security**: see [SECURITY.md](SECURITY.md).

## Roadmap

- Object storage for media, so replicas need no shared volume.
- More ML frameworks for pre-annotation (mmdetection, detectron2).
- 3D boxes from lidar or stereo, alongside the single-photo depth model.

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
| [OpenAI CLIP](https://github.com/openai/CLIP) | classification proposals | MIT |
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
