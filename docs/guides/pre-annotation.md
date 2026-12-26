# AI pre-annotation

Pre-annotation runs a model over every image a project has not touched yet and
stores what it finds as **suggestions**. You then review them in the editor:
correcting and approving is several times faster than drawing from scratch,
and it is the same work either way, so nothing is lost if the model is wrong.

Watch it in a short film: [Let a model go first](https://oshai.dev/docs/getting-started/video-tutorials/#let-a-model-go-first).

It needs the model stack: `pip install "visiofirm[inference]"`. A platform-only
install can still list what backends exist (`GET /api/v1/models`) but cannot
run one, unless a [worker](../deployment/scaling.md) with the stack runs its jobs:
the dialog then offers the worker's models. Which model does what, their licences, where their weights are kept
and how to run offline are in [Models](models.md).

## The dialog

*Pre-annotate* in the image browser's toolbar opens it.

1. **Where suggestions come from.** Three cards:
   *Open vocabulary* (your class names as a text prompt),
   *Pretrained* (a fixed-class detector, trained on COCO, Objects365 or Open
   Images V7 as its menu says; only detections whose name matches one of your
   classes are kept) and
   *Custom model* (an Ultralytics `.pt` you trained, given as an absolute
   path on the machine running VisioFirm). In an Oriented Bounding Box
   project the second card reads *Pretrained (DOTA)*. A Classification
   project has one card instead, *CLIP zero-shot*.
2. **Model.** A menu for the chosen source, with a line under it on what
   that model does differently: whether it returns its own masks, what it
   was trained on.
3. **Your classes**, as every source matches against them.
4. **Run on**: *GPU* or *CPU*. GPU is chosen when the server has one,
   NVIDIA's or Apple's, and disabled when it has none, with a note that the
   run will be slower.
5. **Minimum confidence**, from 0.05 to 0.95. It starts at the project's
   default (0.20 unless changed in
   [project settings](settings.md#project-settings)).
6. **Run pre-annotation.** The dialog closes and the run goes on in the
   activity tray, bottom right, so you can keep annotating. Its card shows
   the progress, the images done (`84 / 200 images`) and the time left;
   *Hide* folds it away and *Cancel* stops the run. A run still going when
   you reload the page, or open the editor in another tab, gets its card
   back. When it finishes, the card gives the number of suggestions and
   images, the browser's statuses update, and *Review suggestions* shows the
   images that need review.

   If the run fails, the card stays until you dismiss it. It says at which
   image it stopped and why, with *Retry* and, for an unexpected error, the
   incident id your administrator finds under *Incidents*. When the GPU runs
   out of memory the run stops at once rather than skip every image after,
   and *Resume on CPU* starts it again on the CPU: the images already done
   keep their suggestions, so only the rest are processed.

The same run starts with `POST /api/v1/projects/{name}/predictions`, which
returns a job id at once and reports progress at `GET /api/v1/jobs/{id}`.

Every run is recorded as a **model run** with its model, parameters, who
started it and the counts it produced; each suggestion carries the run's id.
List runs at `GET /api/v1/projects/{name}/runs`, filter suggestions by run in
the editor, and evaluate a run against the Final set — see [Model runs
and evaluation](evaluation.md).

## Reveal suggestions on demand

In **Project settings → Pre-annotation**, set *Reveal suggestions* to *On
first draw or request* (`preannotation.reveal: "on_demand"`) to start each
image with its suggestions hidden. Drawing a first region, picking an image
class or pressing **Reveal suggestions** shows them for that image. The
project settings page also shows the project's reveal choice to everyone;
per-person suggestion opacity and outline style remain in [display
settings](settings.md).

## What gets processed

By default, only images with **neither annotations nor suggestions**. A run
you start twice does not redo the first run's work, and it never overwrites a
human annotation. To redo a project, reject the suggestions first
(`DELETE /api/v1/projects/{name}/predictions`).

Over the API three fields narrow or widen that:

| Field | Effect |
|---|---|
| `images` | Only these files, annotated or not (at most 10,000). Their earlier suggestions are replaced; their annotations are kept. Replacing another model's on more than one image needs the review permission. |
| `classes` | Look for only these project classes. |
| `prompt_map` | A better detector phrase per class, e.g. `{"worker": "person wearing a hard hat"}`; detections are still stored under the class name. |

Video frames are excluded. They are database rows addressed as
`clip.mp4#137` rather than files on disk, so there is nothing for the detector
to open; a video project has no plain images either, which means a
pre-annotation run on one processes nothing and returns zeros. Propagating
labels through a video is [tracking](video.md#tracking), a different operation.

## Choosing a model

| Source | Models | Finds | Sent as |
|---|---|---|---|
| **Open vocabulary** | Grounding DINO; with the `ultralytics` extra also YOLOE and YOLO-World | your class names as written, including things never seen in training | `mode: "zero-shot"` |
| **Pretrained** | RT-DETRv2 (COCO); with the `ultralytics` extra also YOLO26, YOLO12, YOLO11, YOLOv10 … v3, grouped by training set (COCO first, then Objects365 and Open Images V7) | the fixed classes of that set, kept when the name matches one of yours | `mode: "custom-model"` |
| **Custom model** | your own Ultralytics `.pt` (`ultralytics` extra) | your model's classes, kept when the name matches one of yours | `mode: "custom-model"`, `model` = the absolute path |

The YOLO models need `pip install "visiofirm[ultralytics]"`, which is
AGPL-3.0 and kept apart from the rest for that reason; see
[Models](models.md#ultralytics-an-optional-extra). The *Custom model* card is
shown either way, but a run with it fails without the extra.

The pretrained list follows the project: segmentation projects get `-seg`
models, oriented-box projects the DOTA-trained `-obb` models (and is titled
*Pretrained (DOTA)*), and keypoints tasks get YOLO-pose `-pose.pt` weights
(*Pretrained (COCO pose)*, through the `ultralytics` extra) whose detections
become skeleton suggestions.

Over the API, `mode` is one of four values:

| `mode` | Model | `model` field means |
|---|---|---|
| `zero-shot` | Grounding DINO, YOLOE or YOLO-World | `tiny` / `base` select Grounding DINO; anything else is an open-vocabulary weight name |
| `custom-model` | RT-DETRv2, or Ultralytics YOLO | `rtdetr-v2-r18`, `-r34`, `-r50` or `-r101`; with the extra, a published YOLO filename or an absolute path to your own `.pt` |
| `clip` | CLIP | ignored |
| `ocr` | A local OCR engine on a text region task: RapidOCR (PP-OCRv5 ONNX, the default), docTR or Tesseract | ignored; pick the engine with `engine` (`auto`, `rapidocr`, `doctr`, `tesseract`), plus `languages` and `granularity` (`word`, `line`, `block`). See [OCR projects](ocr.md) |

A Classification project is forced to `clip` whatever you ask for, because the
other two modes produce geometry it cannot store.

### `zero-shot` — Grounding DINO

`model: "tiny"` loads `IDEA-Research/grounding-dino-tiny`, `model: "base"`
loads `IDEA-Research/grounding-dino-base`, both from the Hugging Face Hub.

Your class names are the prompt. They are lower-cased, joined with `" . "` and
sent as a caption, in batches of ten — longer captions measurably cost recall,
so a thirty-class project is three passes over each image rather than one.
What comes back is a matched text span, not a class id, so `traffic` is mapped
back to your `traffic light` by exact match first and substring match second;
a span that matches nothing you asked for is dropped.

This is the mode for vocabulary a COCO-trained detector has never seen. The
prompt is literally a phrase, so `red forklift` or
`person wearing a hard hat` are legitimate class names here in a way they are
not anywhere else.

### `zero-shot` with an ultralytics weight

The model menu also offers open-vocabulary YOLO weights — YOLO-World and
YOLOE (YOLOE-26, YOLOE-11 and YOLOE-v8) — listed under `open_vocabulary` by
`GET /api/v1/models`. These are prompted with your project's class names
before they run, so they look for exactly your classes rather than a fixed
training vocabulary. The text-prompted YOLOE `-seg` weights return their own
masks, so a Segmentation project needs no separate segmenter; the prompt-free
`-seg-pf` weights detect from a built-in vocabulary of thousands of classes,
and their results are then matched against your classes by name.

The YOLO26 `-text` weights are not open-vocabulary despite the name: they
find regions of *writing* in an image, as oriented boxes, and are offered
with the other oriented-box models.

### `custom-model` — RT-DETRv2, or your own or a published YOLO

`rtdetr-v2-r18` (the menu's first choice without the `ultralytics` extra;
with it, `yolo26s.pt`) up to `rtdetr-v2-r101` are
RT-DETRv2 detectors trained on COCO's 80 classes. They need nothing beyond the
`inference` extra; r18 takes about 0.3 s per image on a laptop CPU.

With the `ultralytics` extra installed, `model` can also be either a filename ultralytics publishes (`yolo11m.pt`,
`yolo26s-seg.pt`, `yolov8n-obb.pt`, …) or an absolute path to a `.pt` file you
trained. Published weights are downloaded on first use into the shared
`weights/` folder in the cache directory, never into the project folder. An
unknown name is rejected with a few valid examples rather than being fetched
blindly.

The catalogue is ultralytics' own asset list, read at runtime, which is why
new model families appear in the menu after a dependency upgrade without
anyone editing a list. The menus filter it by task to match your setup type:
`detect` by default, `-seg` for Segmentation, `-obb` (and the `-text`
region detectors) for Oriented Bounding Box, `-cls` for Classification.
Semantic-segmentation heads such as `yolo26n-sem-ade20k.pt` are not offered:
they label every pixel with a scene class rather than finding objects. Nor is
YOLO-NAS, which needs the `super-gradients` package VisioFirm does not
install. Open-vocabulary weights appear only in their own list.

**Oriented boxes keep their angle.** An `-obb` model in an Oriented Bounding
Box project stores each box with its rotation; in a plain Bounding Box
project it stores the axis-aligned box that encloses the oriented one.

**Detections are filtered by class name.** A YOLO model predicts its own fixed
label set; only suggestions whose name matches one of your project's classes
(case-insensitively) are kept. A COCO-trained model on a project whose classes
are `anode`, `cathode` will therefore store nothing at all. That is the
trade-off against `zero-shot`: a fixed-vocabulary model is faster and usually
sharper, but it can only find the things it was trained on.

### `clip` — classification

CLIP (`openai/clip-vit-base-patch32`) scores the image against every class
name, prompted as `a photo of a {class}`, and the top one is stored with its
probability. Scores come from `logits_per_image` — normalised embeddings scaled
by the learned temperature — so they are calibrated probabilities over your
label set, and always sum to one across your classes. A low top score means
"none of these fit well", not "nothing is there".

`box_threshold` is not used in this mode: one label is always produced.

## Segmentation projects

In a Segmentation or Video Segmentation project the pipeline has to end with
polygons:

- a `-seg` YOLO weight already returns masks and they are used directly;
- anything else — Grounding DINO, a plain detector — has its boxes handed to
  a promptable segmenter as box prompts: SAM 2.1 tiny
  (`facebook/sam2.1-hiera-tiny`, through `transformers`) unless the request names
  [EfficientSAM3](annotating.md#efficientsam3). It is loaded only when a
  project needs masks.

Each mask is then reduced to its largest external contour and simplified with
`approxPolyDP` at 0.2% of the contour perimeter, but only when it has more
than 15 points. A contour that collapses below three points is dropped.

The reverse also holds: a `-seg` weight used in a box project has its masks
converted to tight bounding rectangles, which are usually tighter than the
model's own box head.

The request's `segmenter` field picks it: `auto` (the default) is SAM 2.1,
or EfficientSAM3 if SAM 2.1's dependencies are missing; `sam2` or
`efficientsam3` asks for one by name. `GET /api/v1/models` lists which have their
dependencies installed. Video tracking still uses SAM 2.1's video predictor.

## 3D projects

A 3D Bounding Box project runs the same detectors, then turns each detection
into a 3D box: the detection's mask (from a `-seg` model, or from the
segmenter given its box) is lifted into a box fitted to the depth inside it,
as the [one-click tool](annotating.md#one-click-annotation) does. The image's
depth map is estimated on the way, once, and cached for the 3D view.

What comes back is a suggestion like any other, shown dashed until accepted.
Solid objects -- people, cars, crates -- fit well. Thin or open ones -- a
bicycle, a fence -- take in the ground seen through them, which sits at
nearly the same depth, and come out too long; shorten them in the panel.
A detection with no usable depth under its mask is dropped.

## The confidence threshold

`box_threshold`, 0 to 1, default **0.2** over the API; the dialog's
*Minimum confidence* slider starts at the project's default, which is also
0.2 until changed. It is the model's own cut-off, not a display filter:

| Mode | Where it goes |
|---|---|
| `zero-shot` (DINO) | the box score threshold in post-processing; the text threshold stays at 0.3 |
| `zero-shot` / `custom-model` (YOLO) | `conf` passed to `predict` |
| `clip` | unused |

Below it, a detection is never stored. Set it low (0.1–0.2) and use the
editor's suggestions filter to sort the result out: a suggestion that was never
produced cannot be recovered without a second run, while a weak one you
do not want costs one drag of a slider. Set it high only when the run itself is
expensive.

## Suggestions versus annotations

In the database they are rows in the same table, distinguished by one column:
**a suggestion has a confidence, an annotation does not**. That is why accepting
one is an `UPDATE` — the confidence is cleared and the accepting account's id
is recorded — rather than a copy between tables.

In the editor they differ in three ways:

- they are drawn with a dashed outline (or dotted, or solid: the
  `prediction_outline` [display preference](settings.md#display-preferences))
  and a lighter fill (the project's suggestion fill opacity, 0.08 by default);
- the suggestions filter can hide them, and a hidden suggestion cannot be
  selected or dragged;
- the header above the canvas counts them: `5 of 12 predictions`.

### The suggestions filter

That count is a button. It opens a panel with:

| Control | Effect |
|---|---|
| **Show suggestions** | Hides or shows all of them at once. |
| **Minimum confidence** | A slider from 0 to 1; suggestions below it are hidden. It starts at the project's review threshold (0.40 unless changed in [project settings](settings.md#project-settings)). |
| **Source** | *Model* (a pre-annotation run) and *Assistant* (written by an [agent](assistant.md)), each with its count on this image, told apart by the suggestion's `origin`. Shown when the image has both. |
| **Classes** | One entry per predicted class on this image, with its count. |

The filter decides what *Approve* keeps (see below), so it is more than a
display setting.

An image that has suggestions but has not been approved shows as *With suggestions*
in the [image browser](image-browser.md), not *Annotated*.

Over the API they are returned in separate lists by
`GET /api/v1/projects/{name}/images/{filename}/annotations`: `annotations` and
`predictions`.

## Accepting in bulk

Two ways, with different consequences.

**Per image, in the editor.** *Approve* keeps the suggestions the filter
shows, drops the rest, and marks the image reviewed. See
[Saving](annotating.md#saving-and-approving).

**Whole project, *Accept suggestions*.** The button in the image browser's
toolbar (called *Blind Trust* in earlier versions) asks for a minimum
confidence (default 0.5) and turns every suggestion at or above it, on every
image, into an annotation:

```
POST /api/v1/projects/{name}/predictions/accept
{"min_confidence": 0.5}
```

It returns `{"accepted": n}`. Without `min_confidence` it is 0.5 too, here, in the bulk action
`accept_predictions` and for the assistant; `0` takes them all. Over the API it can be narrowed further:

| Field | Limits it to |
|---|---|
| `images` | suggestions on these files |
| `classes` | suggestions of these classes |
| `annotation_ids` | these suggestions, however unsure when `min_confidence` is left out |
| `origin` | one source, in full, e.g. `model:rtdetr-v2-r18` or `model:yolo26n.pt`, or `agent:*` for everything agents wrote. `model:yolo*` also takes what any YOLO weight suggested before 2.0, stored as `model:yolo`, and `model:rtdetr*` the same for RT-DETR |
| `video_id` | one video's frames |
| `dry_run: true` | nothing: the reply says how many would be accepted (`would_accept`) |

*Accept suggestions* does **not** mark anything reviewed; it only turns
suggestions into annotations. Those below the threshold are left in place,
so you can accept the confident half and review the rest by hand.

To throw suggestions away instead, `DELETE .../predictions` discards whatever
is still pending; `image`, `class`, `annotation_id`, `origin` and
`max_confidence` query parameters narrow it, and `dry_run=true` only counts.
Where suggestions on more than one image would go, this needs the review
permission, and so does every other call that would take them along. The
frames of one video count as one image.

The video editor's save button does the same accept with `min_confidence: 0`
for the current video, after saving the frames you edited. That is deliberate:
tracked shapes are stored as suggestions with confidence 1.0, and committing
the video is the point at which they become the annotation set.

## Where it runs

**Device.** `device` is `auto`, `cpu`, `cuda` or `mps`; the dialog offers
GPU and CPU, and disables GPU when the server has none. `auto` picks
CUDA, then MPS, then CPU, and a request for a device that is not there falls
back rather than failing. See [Models](models.md#gpu-or-cpu).

**Precision** is decided with the device, and not by the obvious rule:

| Device | Autocast | Why |
|---|---|---|
| CUDA, sm_80 and newer | bfloat16 | native bfloat16 |
| CUDA, older | float16 | bfloat16 is *emulated* below sm_80; on an RTX 2080 Ti a 4096-cube matmul takes 2.46 ms in float16, 11.65 ms in float32 and 18.48 ms in bfloat16 — the "optimisation" was slower than no autocast at all |
| CPU with AVX-512 | bfloat16 | pays off |
| CPU without AVX-512 | none | emulated bfloat16 would be slower than float32 |
| MPS | none | not supported |

`visiofirm doctor` prints the device and precision this host would choose.

**Process.** The job runs wherever the job backend puts it: on a thread inside
the web process (`inprocess`, the default) or in a `visiofirm worker` process
(`redis`). Pre-annotation is submitted with a payload rather than a closure
precisely so a worker can rebuild it, which is what keeps the model stack out
of the platform process. See [Scaling](../deployment/scaling.md).

One run per project at a time: submitting a second returns 409 while the first
is live.

## A worked example

Create a project, upload images, pre-annotate with Grounding DINO, wait, then
accept the confident half.

```bash
VF=http://localhost:8000/api/v1
KEY=vfp_...    # an access token from Settings > Security

# Start the run
JOB=$(curl -s -X POST "$VF/projects/Forklifts/predictions" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"mode":"zero-shot","model":"base","device":"cuda","box_threshold":0.15}' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["id"])')

# Poll it
curl -s "$VF/jobs/$JOB" -H "Authorization: Bearer $KEY"
# {"id":"8f3a...","kind":"preannotate","state":"running","progress":42.0,
#  "detail":"84/200 images","counts":{"done":84,"total":200,"items":"images"},
#  "started_at":1765900000.0,"eta_s":61.3,"result":null,
#  "error_code":null,"incident":null, ...}
# A failed job says why in "detail", safe to show, with "error_code"
# ("cuda_oom": run it again with "device":"cpu") and, for a bug, an
# "incident" id that the server's log and the Incidents page carry.

# Or wait for it: ?wait= holds the request until the job ends (up to 120 s)
curl -s "$VF/jobs/$JOB?wait=120" -H "Authorization: Bearer $KEY"
# When it reports "completed", result holds the counters:
# {"processed": 200, "skipped": 0, "skipped_images": [], "skipped_reasons": {}, "predictions": 713, "left_out": 0, "by_class": {"forklift": 713}}
# skipped: images left out; skipped_reasons counts them by reason, and "detail" says so too.
# A run that had to leave out every image is "failed", with "error_code":"all_left_out"
# left_out: objects whose score was no number from 0 to 1, which are not stored

# Accept everything at 0.5 or better; review the remainder by hand
curl -s -X POST "$VF/projects/Forklifts/predictions/accept" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"min_confidence":0.5}'
# {"accepted": 489, "dry_run": false, "would_accept": null}
```

The same thing with the [Python SDK](python-sdk.md):

```python
from visiofirm import Client

vf = Client.from_env()  # VISIOFIRM_URL and VISIOFIRM_API_KEY
project = vf.project("Forklifts")

job = project.preannotate(mode="zero-shot", model="base", device="cuda", box_threshold=0.15)
print(job.wait(progress=True).result)  # blocks, raises if the job failed

print(project.accept_predictions(min_confidence=0.5))
# Accepted(accepted=489, dry_run=False, would_accept=None)

# What is left, image by image
for image in project.images(where={"status": "pre_annotated"}):
    print(image.filename, image.predictions, "left to review")
```

`Job.wait()` raises on a failed job rather than returning a status you have to
remember to check.

## Related

- [Models](models.md) — every model, its licence, and where its weights live
- [Annotating](annotating.md) — reviewing what the model proposed
- [The assistant](assistant.md) — asking for a run in plain words
- [Video](video.md) — propagating labels through frames instead
- [REST API](../api/index.md) · [Python SDK](python-sdk.md)
- [Configuration](../configuration.md) — the default device and job backend
