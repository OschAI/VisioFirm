# Model runs and evaluation

Every write of suggestions in VisioFirm is a **model run**: a
pre-annotation job, a one-image detection, a tracker, an agent tool call or a
dataset import. A run records its model and version, the parameters it was
asked for, who ran it and when, and the counts it produced. Each suggestion
carries the run's id (`annotation.run_id`), so the editor's suggestion filter,
custom columns and Compare can pick one run apart from another, and an
evaluation can measure exactly what a model wrote.

## Model runs

| Where it comes from | `kind` | `model` |
|---|---|---|
| `POST /projects/{name}/predictions` (pre-annotation) | `preannotate` | the requested model or weight; OCR engines use the engine name |
| `POST /projects/{name}/images/{file}/detect` with `save_as_predictions` | `detect` | the detector the reply names |
| Video tracking (`POST .../videos/{id}/tracking`) | `track` | the tracker, SAM 2 checkpoint, flow/interpolate method or YOLO-pose weight |
| Agent tools (`write_predictions`, `detect`, `segment`, `classify_images`) | `agent` | the model used, when the tool knows it |
| `PUT .../predictions`, `annotations/batch` suggestions | `manual` | the origin's model name (`manual` for a person) |
| Dataset import | `import` | the task kind (`box`, `polygon`, `text_region`, `mask`) |

```bash
curl -s http://localhost:8000/api/v1/projects/Cars/runs -H "Authorization: Bearer $KEY"
```

Each run carries `id`, `task`, `kind`, `model`, `version` (the installed
runtime package version when known), `parameters` (thresholds, classes,
prompt map, engine, language…), `origin`, `created_by`, `created_at`, and the
counts `image_count`, `prediction_count` and `by_class`. A new run that replaces
pending suggestions takes them out of the older run's counts; accepting, editing
or rejecting suggestions leaves the counts of what the run wrote. Saving an item response whose timeline events
or segments carry a `confidence` records a run for them (or uses the response's
`run_id`), so timeline tasks can be evaluated too.
Filter with `task`, `kind` and `limit`. In the UI, **Project settings → Runs &
evaluation** lists the runs, evaluates them and shows saved evaluations.

### Run-aware views

- **Suggestion filter** (editor header): the *Model run* picker lists the runs
  with suggestions on the current image. Choosing one shows only that run's
  suggestions, and *Approve* keeps exactly what is shown.
- **Compare**: turning on *Show AI* adds the model as one more participant;
  the *Model* picker chooses which run it represents (all suggestions by
  default). The participant is reported as `Model · <model>`.
- **Custom columns**: a suggestion column's `source` may name a `run_id`
  (`max_confidence`, `mean_confidence`, `min_confidence` or `count`); without
  it the column aggregates every stored suggestion. `Column.prediction(...,
  run_id=...)` in the SDK and `GET /projects/{name}/runs` give the ids.
- **Accepting and discarding**: `POST .../predictions/accept` and
  `DELETE .../predictions` take `run_id` to limit the operation to one run.

## Evaluating a run against the Final set

`POST /api/v1/projects/{name}/runs/{run_id}/evaluate` measures what a run
predicted against the **Final** human annotations, per task.

VisioFirm keeps a copy of every suggestion as its run wrote it, out of the
editor's sight. Approve an image, accept its suggestions, correct them or
reject them: the run is still measured on what it predicted, so run the model,
review the images as usual, then evaluate. A suggestion you rejected counts
against the run, and one you corrected counts as the model drew it. Only the
suggestions that a later run replaced before anyone decided on them are dropped.

Images that no one has annotated or approved yet have no Final annotations to
measure against: they are left out, and the result says how many
(`unannotated`). An image approved with nothing on it counts, and every
suggestion there is a false positive.

A run records the images it wrote suggestions on, not those it went over and
found nothing on. So the result also says how many of the measured images have
no suggestion of the run, whatever its confidence (`without_predictions`; videos
for events and segments, and the same for the baseline). If the run never went over them, their
objects still count as missed and its recall is lower than it should be: compare
runs on images that both saw. Evaluations stored before 2.0.0 counted this have `null` there.

- **Boxes, rotated boxes, polygons, polylines, points, 3D boxes and masks**:
  matched by IoU at the evaluation threshold (default 0.5; `iou_threshold`).
  Each suggestion is matched to one object at most, so that the total overlap is
  as large as it can be. For AP the most confident suggestion chooses first, as
  in COCO. Per class: precision, recall, F1, AP (the area under the whole curve,
  where COCO reads it at 101 points: a difference of thousandths), and the task's
  mAP@0.5 and mAP@0.5:0.95 (mean over 0.50, 0.55 … 0.95, over classes present
  in the Final set). Summary precision, recall and F1 are micro-averaged.
- **Keypoints**: matched by OKS (0.10 sigma, derived from the annotation's
  box) at the same thresholds; the task's metric is `oks`. As in COCO, only the
  joints labelled in the Final pose count. A Final pose without any labelled
  joint is not to be found, and a suggestion on it is neither right nor wrong.
- **Image classification**: label sets per item; per-class precision, recall,
  F1 and confidence AP, overall exact-match `accuracy`, and a confusion matrix
  of the Final class against the highest-confidence suggestion.
- **OCR text regions**: region detection matched by IoU as above, plus
  detection precision, recall and F1, mean **CER** and **WER** over the Final
  regions (a missed region counts as error 1) and a **per-language** table
  (language from `text_meta.language`) with exact-match accuracy, character
  accuracy (`1 − CER`) and word accuracy (`1 − WER`).
- **Video events and segments**: events match the same frame (`time`),
  segments by temporal IoU; `segment` tasks use the same per-class AP and mAP
  tables.
- **Confusion matrix**: class-agnostic Hungarian matching at the IoU, OKS or
  temporal threshold; rows are the Final class, columns the predicted class,
  with a `background` row for spurious suggestions and column for missed
  objects.
- **Per-image FP/FN**: each image's (or video's) TP, FP, FN, ground-truth and
  suggestion counts, sortable by any column in the UI.

`confidence_threshold` (default 0) filters suggestions for every metric, so
`{"confidence_threshold": 0.5}` measures what survives a review threshold.

Two runs side by side: pass `baseline_run_id`; the stored evaluation carries
both results and the UI shows a summary table with the delta, per-class and
per-image columns for both, and both confusion matrices. A run can be the
baseline of another, never of itself.

`GET /projects/{name}/evaluations` lists saved evaluations (filter by
`run_id`), and `GET /projects/{name}/evaluations/{evaluation_id}` returns one
with its result and optional baseline.

Evaluations that are stored keep their figures. Evaluate a run again before you
compare it with a new one: `result.method` is the way it was measured, and an
evaluation from before the way was changed is `outdated`. It is marked in the
list of saved evaluations, and opening it offers *Evaluate again* where its
suggestions are all still stored (`repeatable`). That uses the same thresholds, task
and baseline, and the Final annotations of today.

What differs from COCO's own evaluation: every suggestion of an image counts, not
the 100 surest, an object imported from an `iscrowd` entry is an object like any
other, and every suggestion on a Final pose without labelled joints is left out,
where COCO leaves out one.

## Reveal suggestions on demand

In **Project settings → Pre-annotation**, *Reveal suggestions* can be set to
*On first draw or request* (`preannotation.reveal: "on_demand"` via the API).
The editor then starts each image with its suggestions hidden: the header
says how many are hidden, a **Reveal suggestions** button shows them, and
drawing a first region (or picking an image class) reveals them for that
image. This avoids anchoring bias while keeping the suggestions one click
away. The default is `always`.

## Uncertainty ordering (active-learning lite)

`GET /api/v1/projects/{name}/uncertainty` orders images by how unsure the
suggestions are, with `run_id`, `task`, `limit` and `offset`:

| `order` | What is ranked first |
|---|---|
| `least_confident` | lowest top confidence; images with no suggestions first |
| `margin` | smallest margin between the highest and second-highest distinct suggestion confidence (the highest alone when there is only one; 0 with none) |
| `no_predictions_above` | only images whose highest suggestion confidence is at most `threshold` (default 0.5), lowest first |

Each item returns the filename, suggestion count, `max_confidence`, `margin`
and whether a suggestion clears the threshold.

The team workflow's queue can use the same orders: `POST
/projects/{name}/queue/next?order=least_confident` (or `margin`,
`no_predictions_above` with `threshold`; optional `task` and `run_id`) picks
the next image of your queue by uncertainty, still serving what is assigned
to you and rework first. What you have begun comes before the pool only in the
usual order; in these it is ranked with the rest. In the editor, the order
picker sits beside **Next task**. `next_task(order=...)` and `uncertain_images(...)` expose it to the
SDK and the agent tools.

## Pose models for keypoints

Keypoint tasks can be pre-annotated with YOLO-pose weights through the
existing `[ultralytics]` extra — no new default dependency. Pick a
`-pose.pt` model in the pre-annotation dialog's *Pretrained (COCO pose)*
list (or pass `model="yolo26n-pose.pt"` / your own pose weight over the API).
Detections become keypoint suggestions with their boxes, confidence and the
joints in the class skeleton's template order; `skeleton` mismatch filtering
keeps only suggestions that fit the class skeleton. Pose tracking through
`POST .../tracking` with `method: "pose"` uses the same extra.

## Related

- [AI pre-annotation](pre-annotation.md)
- [Fields, metadata and custom columns](fields-columns.md)
- [Several annotators per image](multiple-annotators.md)
- [Teams, queues and review](teams-and-review.md)
- [Python SDK](python-sdk.md)
