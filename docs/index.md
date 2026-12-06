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
| Understand projects, workspaces and roles | [Concepts](concepts.md) |
| Let a model do the first pass | [AI pre-annotation](guides/pre-annotation.md) |
| Annotate video | [Video](guides/video.md) |
| Annotate in 3D from a single photo | [3D bounding boxes](guides/three-d.md) |
| Get the data out | [Exporting](guides/exporting.md) |
| Drive it from a script | [Python SDK](python-sdk.md) · [REST API](api/index.md) |
| Run it for a team | [Deployment](deployment/index.md) |
| Change the code | [Architecture](architecture.md) · [Contributing](contributing.md) |

## What it does

- **Bounding boxes, oriented boxes, polygons and classification**, on images
  and on video, with the same editor.
- **3D bounding boxes** from ordinary photographs: a monocular depth model
  lifts the image into a point cloud you can orbit and annotate, exporting to
  KITTI and nuScenes.
- **Pre-annotation** with YOLO (through v26), YOLO-World, YOLOE and Grounding
  DINO for open-vocabulary prompts, plus SAM 2.1 and EfficientSAM3 for
  segmentation. Review and correct rather than draw from scratch.
- **Tracking** across video frames: classical OpenCV trackers, linear
  interpolation between keyframes, or SAM 2 propagation.
- **Exports** to COCO, YOLO, Pascal VOC, CSV, binary and semantic masks, and
  MOT, with train/validation/test splits.
- **Workspaces** so a team shares a server without sharing a login.

## How it is put together

```
browser ──► FastAPI ──► SQLite or PostgreSQL
                  └──► job backend ──► in-process threads
                                   └─► Redis + `visiofirm worker` (model stack)
```

The platform install carries no machine-learning dependencies at all —
`create_app()` imports neither torch nor ultralytics — which is what keeps a
server that only serves annotation work down to ~120 MB of dependencies
instead of ~1.9 GB. [Architecture](architecture.md) explains the seams.
