# Models

VisioFirm uses a handful of pretrained models, each for one job. None is
needed to label by hand: `pip install visiofirm` is the platform alone, and
the models come with an extra.

| Install | Adds |
|---|---|
| `pip install visiofirm` | The platform: UI, API, storage. No PyTorch. |
| `pip install "visiofirm[inference]"` | PyTorch and the permissively licensed models below |
| `pip install "visiofirm[ultralytics]"` | The same, plus Ultralytics and its YOLO models |

A model whose packages are missing does not appear in the menus or in
`GET /api/v1/models`, so a platform-only install shows no model choices
rather than failing when one is used.

## The models

| Model | Used for | Default size | Licence | Extra |
|---|---|---|---|---|
| SAM 2.1 | one-click segmentation, masks for detections, video propagation | tiny (`facebook/sam2.1-hiera-tiny`) | Apache-2.0 | `inference` |
| EfficientSAM3 | an alternative segmenter for pre-annotation | one checkpoint | code Apache-2.0, weights SAM License | installed separately |
| RT-DETRv2 | pre-annotation with COCO's 80 classes | r18 (`rtdetr-v2-r18`) | Apache-2.0 | `inference` |
| Grounding DINO | open-vocabulary pre-annotation and the agents' `detect` tool | tiny | Apache-2.0 | `inference` |
| MoGe-2 | metric depth, 3D boxes | large (`moge-2-vitl`) | MIT | `inference` |
| CLIP | Classification pre-annotation, similarity search | ViT-B/32 (`openai/clip-vit-base-patch32`) | MIT | `inference` |
| YOLO26, YOLO11, YOLOv8 and earlier | pre-annotation with fixed classes: detect, segment, oriented boxes, classify, pose keypoints (`-pose.pt`) | small (`yolo26s.pt`; pose `yolo26n-pose.pt`) | AGPL-3.0 | `ultralytics` |
| YOLO-World, YOLOE | open-vocabulary pre-annotation | | AGPL-3.0 | `ultralytics` |
| YOLO26 depth heads | depth, as a lighter alternative to MoGe-2 | | AGPL-3.0 | `ultralytics` |
| Your own `.pt` | pre-annotation with your classes | | yours | `ultralytics` |

### SAM 2.1

[SAM 2.1](https://github.com/facebookresearch/sam2), run through Hugging Face
`transformers`, is the segmenter. It answers the editor's
[one-click tool](annotating.md#one-click-annotation), turns the boxes of a
detector into masks when a Segmentation project is
[pre-annotated](pre-annotation.md#segmentation-projects), and propagates
objects through a clip as the
[SAM 2.1 video tracking](video.md#sam2-sam-21-video-tracking). The tiny checkpoint is
the default everywhere; video tracking can name a larger one (`small`,
`base-plus`, `large`) with `sam_model`.

### EfficientSAM3

A distilled SAM3, offered as a second segmenter for pre-annotation
(`"segmenter": "efficientsam3"`). It has no PyPI release, so it is installed
next to VisioFirm rather than with it:

```bash
pip install "git+https://github.com/SimonZeng7108/efficientsam3.git" einops
```

It is not the default: SAM 2.1 tiny gave better masks in VisioFirm's
measurements and loads faster in less memory. Its 1.6 GB checkpoint is
downloaded on first use. Its weights are under Meta's SAM License, which
allows commercial use with restrictions. See
[Annotating](annotating.md#efficientsam3).

### RT-DETRv2

A closed-set detector trained on COCO's 80 classes, in four sizes:
`rtdetr-v2-r18`, `-r34`, `-r50` and `-r101`. It is the *Pretrained*
choice when Ultralytics is not installed. Detections are kept when their
COCO name is one of your classes: the same name, its COCO or Pascal VOC synonym
(`motorbike` for `motorcycle`), or part of it when only one class can be meant
(`table` for `dining table`). A `hot dog` is never stored as `dog`.

### Grounding DINO

An open-vocabulary detector: it is prompted with your class names as
written, so it can find things a COCO model has never seen (`forklift`,
`person wearing a hard hat`). Two sizes, `tiny` and `base`. It is the
*Open vocabulary* choice in the pre-annotation dialog, and the model behind
the agents' `detect` and `run_preannotation` tools. How the prompt is built is
in [AI pre-annotation](pre-annotation.md#zero-shot-grounding-dino).

### MoGe-2

Microsoft's monocular geometry model: from one photograph, a depth map in
metres and the camera that took it. VisioFirm uses it for
[3D bounding boxes](three-d.md): the depth view, the point cloud, and standing
a 3D box inside a 2D rectangle. Three sizes, `moge-2-vits`, `-vitb` and
`-vitl` (the default, about 1.3 GB on first use). Its inference code is
vendored into VisioFirm. See [Depth models](three-d.md#depth-models).

### CLIP

OpenAI's CLIP ViT-B/32 does two things: it labels each image of a
Classification project by scoring it against your class names
([pre-annotation](pre-annotation.md#clip-classification)), and it embeds
images for similarity search (*images like this one*, or *matching this
description*), which the agents' `build_similarity_index` and `find_similar`
tools use.

## Ultralytics, an optional extra

```bash
pip install "visiofirm[ultralytics]"
```

This adds [Ultralytics](https://github.com/ultralytics/ultralytics) and with
it the YOLO family: YOLO26, YOLO12, YOLO11, YOLOv10 back to YOLOv3, for
detection, segmentation (`-seg`), oriented boxes (`-obb`), classification
(`-cls`) and pose keypoints (`-pose`, 17 COCO joints); the open-vocabulary
YOLO-World and YOLOE; the YOLO26 depth heads;
and your own trained `.pt` files. The list in the menus is Ultralytics' own
catalogue, read at run time, so a newer Ultralytics brings its new models
without a VisioFirm release. With the extra installed, *Pretrained* starts on
`yolo26s.pt`.

It is optional for two reasons:

- **Licence.** VisioFirm is Apache-2.0, and everything `[inference]`
  installs is Apache-2.0 or MIT. Ultralytics is AGPL-3.0, so it is kept to
  its own extra: it is not in `[inference]` nor in `[all]`. A build check
  (`tools/check_licences.py`, tested in `tests/test_model_licences.py`) fails
  if a wheel ever pulls it in any other way. Check the AGPL's terms before
  shipping a product that includes it.
- **Weight.** It brings its own dependencies, among them a second OpenCV
  build that replaces the one VisioFirm installs: see
  [Getting started](../getting-started.md#bring-back-the-video-trackers) (the Docker
  images have the right one).

Without it, every task still has a model: RT-DETRv2 for fixed classes,
Grounding DINO for open vocabulary, SAM 2.1 for masks, MoGe-2 for depth, CLIP
for classification.

Ultralytics can install packages it misses by itself, with pip. VisioFirm switches
that off in the server and its workers (`YOLO_AUTOINSTALL=false`), which never
install anything on their own.

## Where weights are kept

Nothing is downloaded at install time. Each model is fetched the first time
it is used, then loaded from disk.

| Models | Kept in |
|---|---|
| SAM 2.1, Grounding DINO, RT-DETRv2, CLIP | the Hugging Face cache (`~/.cache/huggingface/hub`, or `$HF_HOME/hub`) |
| MoGe-2 | `<cache dir>/weights/moge/` |
| EfficientSAM3 | `<cache dir>/weights/` |
| Ultralytics weights | `<cache dir>/weights/`, never in the project folder |

`<cache dir>` is `VISIOFIRM_CACHE_DIR`, by default `~/.cache/visiofirm_cache`
on Linux; `visiofirm doctor` and `visiofirm db status` print it. A model that
is already on disk is loaded without asking the Hub whether it is current, so
a slow or broken network does not delay it.

### Offline

To run where there is no network, fetch the models once on a machine that has
one, then copy the two caches across, or let a first run fill them. The
Hugging Face models can be fetched ahead of time with the `hf` command that
comes with `huggingface-hub`:

```bash
hf download facebook/sam2.1-hiera-tiny
hf download IDEA-Research/grounding-dino-tiny
hf download PekingU/rtdetr_v2_r18vd
hf download openai/clip-vit-base-patch32
```

Then set `HF_HUB_OFFLINE=1` in the server's environment. Models in the cache
load as usual, and one that is missing fails at once with an error instead of
waiting on the network.

## GPU or CPU

Every model runs on a CPU, more slowly. A device is chosen per run:

- The pre-annotation dialog and the video tracker offer **GPU** and **CPU**. GPU
  is the one the server has, NVIDIA's (CUDA) or Apple's (MPS), and is disabled
  when it has none. Over the API, `device` is `auto`, `cpu`,
  `cuda` or `mps`, and the video tracker takes the same; `gpu` in
  `GET /api/v1/devices` says which of the two is there.
- `auto` means the server's `VISIOFIRM_DEVICE` setting, which is itself
  `auto` by default: CUDA, then Apple's MPS, then the CPU. A request for a
  device that is not there falls back to the CPU rather than failing.
- Every model follows `VISIOFIRM_DEVICE` unless a request names a device:
  detection, segmentation, depth, similarity and tracking. `visiofirm doctor`
  and `GET /api/v1/devices` describe it. See
  [Configuration](../configuration.md#inference).

Precision follows the device: bfloat16 where the hardware has it natively,
float16 on older NVIDIA GPUs, none on CPUs without AVX-512 or on MPS. The
reasons are in [AI pre-annotation](pre-annotation.md#where-it-runs).

## What is installed: `GET /api/v1/models`

```bash
curl -s http://localhost:8000/api/v1/models -H "Authorization: Bearer $KEY"
```

```json
{
  "segmenters": [
    {"name": "sam2", "available": true, "description": "SAM 2.1 tiny (default)", "missing": []},
    {"name": "efficientsam3", "available": false,
     "description": "EfficientSAM3 distilled SAM3 (install from git)", "missing": ["sam3", "einops"]}
  ],
  "detectors": {
    "detect": ["rtdetr-v2-r18", "rtdetr-v2-r34", "rtdetr-v2-r50", "rtdetr-v2-r101", "yolo26n.pt", "..."],
    "segment": ["yolo26n-seg.pt", "..."],
    "obb": ["yolo26n-obb.pt", "..."],
    "classify": ["yolo26n-cls.pt", "..."]
  },
  "open_vocabulary": ["tiny", "base", "yolov8s-world.pt", "yoloe-11l-seg.pt", "..."],
  "device": "cuda/float16 (sm_75 emulates bfloat16; float16 is the fast path)"
}
```

`detectors` holds, per task, the fixed-class models a run can name;
`open_vocabulary` the open-vocabulary ones (`tiny` and `base` are Grounding
DINO). Without the `ultralytics` extra, `detect` holds the four RT-DETRv2
models and the other tasks are empty. Where separate workers run the jobs, both
addresses tell what the workers have, `workers` how many there are (`0`: none is
running), and `?on=server` what the server itself can run on one image; see
[Scaling](../deployment/scaling.md#what-the-workers-can-run). `GET /api/v1/devices` says whether a
GPU is usable, and `GET /api/v1/projects/{name}/depth/models` lists the depth
models.

## Related

- [AI pre-annotation](pre-annotation.md): running the detectors over a project
- [Model runs and evaluation](evaluation.md): run history, mAP/OKS/OCR metrics and uncertainty ordering
- [Annotating](annotating.md#one-click-annotation): one-click segmentation
- [Video](video.md#tracking) and [3D bounding boxes](three-d.md)
- [Configuration](../configuration.md)
