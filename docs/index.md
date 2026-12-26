# VisioFirm

Fast, mostly-automated annotation for computer vision datasets. It runs two
ways from one codebase: a single annotator on a laptop — `pip install
visiofirm && visiofirm`, no services, no configuration — and a multi-user
server behind nginx and PostgreSQL.

## Where to start

| You want to | Read |
|---|---|
| Watch rather than read | [Video tutorials](videos.md) |
| Annotate something today | [Getting started](getting-started.md) |
| Understand projects, workspaces and roles | [Concepts](concepts.md) · [Glossary](glossary.md) |
| Bring data in | [Importing data](guides/importing.md) · [The image browser](guides/image-browser.md) |
| Let a model do the first pass | [AI pre-annotation](guides/pre-annotation.md) · [Models](guides/models.md) |
| Annotate video | [Video](guides/video.md) |
| Annotate in 3D from a single photo | [3D bounding boxes](guides/three-d.md) |
| Get the data out | [Exporting](guides/exporting.md) · [Dataset versions](guides/versions.md) |
| Tune the display, set a project up | [Settings](guides/settings.md) |
| Secure your account | [Account security](guides/account-security.md) · [Security model](security.md) |
| Ask a model or an agent to label | [The assistant](guides/assistant.md) · [MCP](guides/mcp.md) |
| Drive it from a script | [Python SDK](guides/python-sdk.md) · [CLI](cli.md) · [REST API](api/index.md) |
| Fix a problem | [FAQ and troubleshooting](faq.md) |
| Run it for a team | [Deployment](deployment/index.md) |
| Change the code | [Architecture](architecture.md) · [Contributing](contributing.md) |

## What it does

- **Bounding boxes, oriented boxes, polygons and classification**, on images
  and on video, with the same editor.
- **3D bounding boxes** from ordinary photographs: a monocular depth model
  lifts the image into a point cloud you can orbit and annotate, exporting to
  KITTI and nuScenes.
- **Pre-annotation** with Grounding DINO for open-vocabulary prompts,
  RT-DETRv2 for COCO classes, SAM 2.1 and EfficientSAM3 for segmentation, and
  optionally the YOLO family (YOLO26, YOLO-World, YOLOE) through the
  `ultralytics` extra. Review and correct rather than draw from scratch.
- **Tracking** across video frames: classical OpenCV trackers, linear
  interpolation between keyframes, or SAM 2 propagation.
- **Exports** to COCO, YOLO, Pascal VOC, CSV, binary and semantic masks, and
  MOT, with train/validation/test splits.
- **Workspaces** so a team shares a server without sharing a login, with
  owner, editor and viewer roles, private or shared projects, transfer and
  archive.
- **An assistant and MCP**: ask a connected model to label in plain words, or
  let Claude Code, Codex and other agents work over MCP. Their work arrives as
  suggestions, and destructive steps wait for approval.
- **Dataset versions**: commits, tags, diffs and exports from a tag.
- **Sign-in security**: passkeys, two-step sign-in, recovery codes, session
  control and scoped, expiring access tokens.

## How it is put together

```
browser ──► FastAPI ──► SQLite or PostgreSQL
                  └──► job backend ──► in-process threads
                                   └─► Redis + `visiofirm worker` (model stack)
```

The platform install carries no machine-learning dependencies at all —
`create_app()` imports neither torch nor ultralytics — which is what keeps a
server that only serves annotation work down to ~300 MB of dependencies
(~500 MB on Linux) instead of ~1.6 GB, or some gigabytes more with CUDA. [Architecture](architecture.md) explains the seams.
