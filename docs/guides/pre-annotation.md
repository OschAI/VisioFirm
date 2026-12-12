# AI pre-annotation

Pre-annotation runs a model over every image a project has not touched yet and
stores what it finds as **proposals**. You then review them in the editor —
correcting and approving is several times faster than drawing from scratch,
and it is the same work either way, so nothing is lost if the model is wrong.

It needs the model stack: `pip install 'visiofirm[inference]'`. A platform-only
install can still list what backends exist (`GET /api/v1/models`) but cannot
run one.

Start it from *AI Pre-annotator* in the project header, which opens a dialog with a progress bar for the run, or with
`POST /api/v1/projects/{name}/predictions`. Either way it returns a job id
immediately and reports progress at `GET /api/v1/jobs/{id}`.

## What gets processed

Only images with **neither annotations nor proposals**. A run you start twice
does not re-do the first run's work, and it never overwrites a human
annotation. To redo a project, discard the proposals first
(`DELETE /api/v1/projects/{name}/predictions`).

Video frames are excluded. They are database rows addressed as
`clip.mp4#137` rather than files on disk, so there is nothing for the detector
to open; a video project has no plain images either, which means a
pre-annotation run on one processes nothing and returns zeros. Propagating
labels through a video is [tracking](video.md#tracking), a different operation.

## Choosing a model

The dialog asks first where proposals should come from:

| Source | Models | Finds | Sent as |
|---|---|---|---|
| **Open vocabulary** | Grounding DINO, YOLOE, YOLO-World | your class names as written, including things never seen in training | `mode: "zero-shot"` |
| **Pretrained** | YOLO26, YOLO12, YOLO11, YOLOv10 … v3, grouped by training set (COCO first, then Objects365 and Open Images V7) | the fixed classes of that set, kept when the name matches one of yours | `mode: "custom-model"` |
| **Custom model** | your own Ultralytics `.pt` | your model's classes, kept when the name matches one of yours | `mode: "custom-model"`, `model` = the absolute path |

The pretrained list follows the project: segmentation projects get `-seg`
models, oriented-box projects the DOTA-trained `-obb` models (and is titled
*Pretrained (DOTA)*). Under the model menu, a line says what the chosen model
does differently -- whether it returns its own masks, what it was trained on.
Your project's classes are shown in the dialog, since every source matches
against them.

Over the API, `mode` is one of three values:

| `mode` | Model | `model` field means |
|---|---|---|
| `zero-shot` | Grounding DINO, YOLOE or YOLO-World | `tiny` / `base` select Grounding DINO; anything else is an open-vocabulary weight name |
| `custom-model` | ultralytics YOLO | a published weight filename, or an absolute path to your own `.pt` |
| `clip` | CLIP | ignored |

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

### `custom-model` — your own or a published YOLO

`model` is either a filename ultralytics publishes (`yolo11m.pt`,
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
label set; only predictions whose name matches one of your project's classes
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
  a promptable segmenter as box prompts: SAM 2.1 tiny (`sam2.1_t.pt`,
  through ultralytics) unless the request names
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

What comes back is a proposal like any other, shown dashed until accepted.
Solid objects -- people, cars, crates -- fit well. Thin or open ones -- a
bicycle, a fence -- take in the ground seen through them, which sits at
nearly the same depth, and come out too long; shorten them in the panel.
A detection with no usable depth under its mask is dropped.

## The confidence threshold

`box_threshold`, 0 to 1, default **0.2**. It is the model's own cut-off, not a
display filter:

| Mode | Where it goes |
|---|---|
| `zero-shot` (DINO) | the box score threshold in post-processing; the text threshold stays at 0.3 |
| `zero-shot` / `custom-model` (YOLO) | `conf` passed to `predict` |
| `clip` | unused |

Below it, a detection is never stored. Set it low (0.1–0.2) and use the
editor's confidence slider to sort the result out: a proposal that was never
produced cannot be recovered without a second run, while a weak proposal you
do not want costs one drag of a slider. Set it high only when the run itself is
expensive.

## Proposals versus annotations

In the database they are rows in the same table, distinguished by one column:
**a proposal has a confidence, an annotation does not**. That is why accepting
one is an `UPDATE` — the confidence is cleared and the accepting account's id
is recorded — rather than a copy between tables.

In the editor they differ in three ways:

- they are drawn with a dashed stroke (10/10) and a lighter fill
  (`preannotation.fill_opacity`, 0.08 by default);
- the confidence slider hides the ones below it, and they are skipped by hit
  testing while hidden;
- the summary line above the canvas counts them: `AI: 12 predicted | 5 shown`.

An image that has proposals but has not been approved shows as *Pre-Annotated*
in the grid, not *Annotated*.

Over the API they are returned in separate lists by
`GET /api/v1/projects/{name}/images/{filename}/annotations`: `annotations` and
`predictions`.

## Accepting in bulk

Two ways, with different consequences.

**Per image, in the editor.** *Approve* keeps the proposals above the
confidence slider, drops the rest, and marks the image reviewed. See
[Saving](annotating.md#saving-and-the-reviewed-state).

**Whole project, "Blind Trust".** The button beside *AI Pre-annotator* asks for
a confidence threshold (default 0.5) and promotes every proposal at or above it
in one statement:

```
POST /api/v1/projects/{name}/predictions/accept
{"min_confidence": 0.5}
```

Pass `video_id` to limit it to one video's frames. It returns
`{"accepted": n}`.

Blind trust does **not** mark anything reviewed — it only turns proposals into
annotations. Proposals below the threshold are left in place, so you can accept
the confident half and review the rest by hand. `DELETE .../predictions`
discards whatever is still pending.

The video editor's save button does the same accept with `min_confidence: 0`
for the current video, after saving the frames you edited. That is deliberate:
tracked shapes are stored as proposals with confidence 1.0, and committing the
video is the point at which they become the annotation set.

## Where it runs

**Device.** `device` is `auto`, `cpu`, `cuda` or `mps`; the browser form offers
CPU and GPU, and disables GPU when the server reports no CUDA. `auto` picks
CUDA, then MPS, then CPU, and a request for a device that is not there falls
back rather than failing.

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
KEY=...        # from your profile page, or `visiofirm users api-key alice`

# Start the run
JOB=$(curl -s -X POST "$VF/projects/Forklifts/predictions" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"mode":"zero-shot","model":"base","device":"cuda","box_threshold":0.15}' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["id"])')

# Poll it
curl -s "$VF/jobs/$JOB" -H "Authorization: Bearer $KEY"
# {"id":"8f3a...","kind":"preannotate","state":"running","progress":42.0,
#  "detail":"84/200 images","result":null}

# When it reports "completed", result holds the counters:
# {"processed": 200, "skipped": 0, "predictions": 713}

# Accept everything at 0.5 or better; review the remainder by hand
curl -s -X POST "$VF/projects/Forklifts/predictions/accept" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"min_confidence":0.5}'
# {"accepted": 489}
```

The same thing with the [Python SDK](../python-sdk.md):

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key="...")
project = vf.project("Forklifts")

job = project.preannotate(mode="zero-shot", model="base",
                          device="cuda", box_threshold=0.15)
print(job.wait()["result"])        # blocks, raises if the job failed

print(project.accept_predictions(min_confidence=0.5))   # {'accepted': 489}

# What is left, image by image
for image in project.images(annotated=False):
    page = project.annotations(image["filename"])
    print(image["filename"], len(page["predictions"]), "left to review")
```

`Job.wait()` raises on a failed job rather than returning a status you have to
remember to check.

## Related

- [Annotating](annotating.md) — reviewing what the model proposed
- [Video](video.md) — propagating labels through frames instead
- [REST API](../api/index.md) · [Python SDK](../python-sdk.md)
- [Configuration](../configuration.md) — the default device and job backend
