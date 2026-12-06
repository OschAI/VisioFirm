# Video

A video project is the same editor over frames of a clip, plus a timeline and
a tracker. You annotate a few frames by hand and let one of three tracking
methods fill in the rest, then review what it produced.

## Creating a video project

Choose **Video Detection** (boxes) or **Video Segmentation** (polygons) as the
setup type. Like every setup type it is fixed at creation; see
[Concepts](../concepts.md#projects).

Picking a video type changes what the upload area accepts: `.mp4`, `.avi`,
`.mov` and `.mkv`, individually, as a folder, or inside a `.zip`, `.tar` or
`.rar`. Images are ignored by a video project and videos by an image project,
so a mixed archive imports only the half that fits.

On import each video is probed with OpenCV for fps, frame count, duration and
frame size, and those numbers are stored. Width and height matter beyond
display: every frame is registered as a *virtual image* carrying them, and
frame annotations are unscalable without them.

Add more videos later with *Import* on the dashboard, or
`POST /api/v1/projects/{name}/imports`.

## Frames and `target_fps`

Registration creates a row for **every** frame of the video, addressed by the
virtual path `clip.mp4#137`. No frames are extracted to disk — a 90-second
1080p clip would otherwise become thousands of JPEGs, and the editor can seek
the original file faster than it could load them.

`target_fps` (default 5, maximum 120) does not drop frames. It marks them:

```
step = max(1, round(video_fps / target_fps))   when 0 < target_fps < video_fps
frame.subsampled = (frame_number % step == 0)
```

So at 30 fps with `target_fps: 5`, every 6th frame is flagged, and the
timeline draws a white dot under it. Those dots are the frames you are meant
to annotate — a sampling plan, not a filter. Everything else stays reachable:
you can annotate, track through and export any frame, flagged or not. Nothing
is thrown away, so raising the rate later needs no re-import.

!!! note
    The frames-per-second slider in the *Create New Project* dialog currently
    has no effect: the form reads an element id that does not exist and falls
    back to 5. Pass `target_fps` through the API or the SDK to set it — on
    `POST /api/v1/projects` or `POST /api/v1/projects/{name}/imports`.

## The timeline

The timeline under the canvas is one canvas-drawn strip, with time ticks at
hierarchical intervals, a per-frame tick when there is room, the subsampled
dots, and one horizontal row per class showing where that class is annotated.

| Action | Does |
|---|---|
| Click | seek to the nearest frame |
| Left-drag | scrub |
| <kbd>Ctrl</kbd>+drag | pan the timeline |
| <kbd>Ctrl</kbd>+wheel | zoom the timeline about the pointer, up to 50 px a frame |
| Wheel | scroll the class rows vertically |
| Double-click | reset zoom, pan and scroll |
| Right-drag | select a frame range |
| Double right-click | clear the selection |

The **range selection is the unit of work** for everything below the canvas:
*VFTracker* and the two bin buttons, *Annotations* and *Preannotations*, all
refuse to run without one. The two bin buttons remove, respectively, human
annotations and model proposals from the selected frames, after a
confirmation.

Transport controls sit above: first frame, previous, play/pause, next, last,
and a loop toggle. <kbd>←</kbd> and <kbd>→</kbd> step a frame.

## Annotating a frame

Drawing, selecting, moving and point editing work as described in
[Annotating](annotating.md), with the differences that come from there being
no image list and no per-image approve:

- the class list is the coloured table bottom-left; click a class to arm it,
  click it again to disarm. **With no class selected, drawing does nothing** —
  the rect and polygon tools refuse to start a shape without a label;
- right-dragging moves the annotation under the pointer, left-dragging a
  handle resizes it, and both are clamped to the frame;
- the rectangle tool is hidden in a Video Segmentation project and the polygon
  tool in a Video Detection project;
- there is no oriented box and no one-click annotation here.

Shortcuts on this page: <kbd>Space</kbd> reset view, <kbd>Escape</kbd> close
the polygon, <kbd>Delete</kbd> delete the selection,
<kbd>Ctrl</kbd>+<kbd>C</kbd> / <kbd>Ctrl</kbd>+<kbd>V</kbd> copy and paste
within the page, <kbd>Ctrl</kbd>+<kbd>Z</kbd> undo (per frame),
<kbd>G</kbd> grid, <kbd>←</kbd>/<kbd>→</kbd> step frames,
<kbd>Ctrl</kbd>+<kbd>S</kbd> save.

**Saving.** Edits live in the page until you save; the timeline updates as you
draw so you can see your coverage. The save button writes every frame that
carries annotations, then accepts *all* of that video's proposals with
`min_confidence: 0`. That second step is the point: tracked shapes are stored
as proposals, and committing the video is what turns them into the annotation
set. Review before you press it — the delete-segment buttons are how you throw
out a bad tracking run.

<kbd>Ctrl</kbd>+<kbd>S</kbd> differs slightly: it writes every frame,
including the empty ones, which is how you record that a frame genuinely has
nothing in it.

## Tracking

*VFTracker* propagates the annotations in the selected range across that
range. All three methods share a contract:

- they are seeded from annotations you already drew in the range — at least
  one annotated frame, or the button refuses;
- they write their output as **proposals** with confidence 1.0, never
  overwriting a frame a human has annotated (such frames are skipped at write
  time);
- any proposals already on a frame they do write are replaced;
- they run as a job: `POST /api/v1/projects/{name}/videos/{id}/tracking`
  returns a job id, polled at `GET /api/v1/jobs/{id}`.

Unlike pre-annotation, a tracking job is submitted as a closure rather than a
payload, so it always runs **in the web process** even when the job backend is
Redis. A long run on a long clip occupies that process; this is the one job
kind `visiofirm worker` cannot take off your hands.

Seed boxes can be grown before tracking with `bbox_padding_px`, clamped to the
frame — useful for a tracker that keeps losing a target whose box is cropped
tight.

### `cv2` — OpenCV trackers

Classical, frame-by-frame appearance tracking. The tracker is initialised on
the first frame of the range and updated on each subsequent one; a frame where
it reports failure, or a degenerate box, gets nothing.

| `tracker_type` | In the dialog | Character |
|---|---|---|
| `csrt` (default) | CSRT | accurate |
| `kcf` | KCF | fast |
| `mil` | MIL | medium |
| `boosting` | Boosting | robust |
| `medianflow` | MedianFlow | smooth |
| `tld` | TLD | long-term |
| `mosse` | MOSSE | very fast |

The last four live in `cv2.legacy`, which only the contrib build of OpenCV
provides. VisioFirm depends on `opencv-contrib-python-headless`, so they are
there by default — but ultralytics declares a hard `opencv-python`
requirement, and installing `visiofirm[inference]` can leave that plain build
on top of the same `cv2` package. If those four trackers raise
`AttributeError`, reinstall the contrib build last; the Dockerfile and CI do
exactly that.

Use this when the object is visible throughout and moves continuously: it
re-estimates each box from the pixels rather than assuming a path, so it
follows acceleration and direction changes that interpolation would cut
across.

Honours: `tracker_type`, `use_keyframes`, `start_frame`, `end_frame`,
`bbox_padding_px`. Output is always boxes.

`use_keyframes` is meant to re-initialise the trackers at each further
annotated frame and pull the boxes between two bracketing keyframes towards
what you drew, on the grounds that a tracker drifts and you did not. See the
limitation below.

### `interpolate` — between keyframes

No model, no video decoding at all: it reads the keyframes' boxes from the
request and blends them linearly, component by component, clamping each result
into the frame. Every keyframe must carry the **same number of annotations**,
matched by position, or the job fails — there is no association step, so the
first box on one keyframe is understood to be the same object as the first box
on the next.

Use it when motion is smooth and roughly constant and the object is easy to
place by hand at both ends: it is instant, needs no GPU and produces no drift.
The dialog warns against view switches in the range, which is exactly when
linear blending stops describing the motion.

Honours: `start_frame`, `end_frame`, the keyframes. Output is always boxes.

!!! warning "Keyframe positions are not currently forwarded"
    The browser sends a `keyframe_frame` with each seed annotation, but the
    API layer rebuilds seeds as box and label only, so the tracker sees every
    seed as belonging to `start_frame`. In practice that means `interpolate`
    fails with *"For interpolation, at least 2 keyframes are required"*, and
    `use_keyframes` on the `cv2` tracker behaves as if all your keyframes were
    on the first frame. Until that is fixed, use `cv2` without keyframes, or
    `sam2`.

### `sam2` — SAM 2 propagation

The dialog calls it *Smart Propagator*. It is the heaviest and the only one
that can produce polygons.

How it works: SAM runs once on the first frame of the range, prompted with
each seed (a box, a polygon's centroid, or a point), to get a mask per object.
From each mask it samples up to 6 positive points spread through the interior
and up to 12 negative points from a 25-pixel dilation ring around it. Those
per-object point prompts — not the original boxes — are what
`SAM2VideoPredictor` propagates, over a temporary MP4 cut from the range. If
SAM returns no mask for a prompt, the seed is rasterised directly (box filled,
polygon filled, or a 5-pixel disc) so the object is still tracked.

Each propagated mask becomes the largest external contour, then either a
simplified polygon (`output_type: "mask"`) or its bounding rectangle
(`output_type: "bbox"`). The browser sets `mask` for Video Segmentation
projects and `bbox` otherwise. A frame SAM returns nothing for carries the
previous frame's result forward.

| Parameter | Values | Default |
|---|---|---|
| `sam_model` | `sam2.1_t/s/b/l.pt`, `sam2_t/s/b/l.pt` | `sam2.1_t.pt` |
| `device` | `auto`, `cpu`, `cuda`, `mps` | `auto` |
| `output_type` | `bbox`, `mask` | `bbox` |

Weights are downloaded on first use into the shared `weights/` cache. The
dialog preselects CUDA when the server reports a GPU and disables it
otherwise; CPU works and is slow.

Use it for deformable objects, occlusion, and anything where a rectangle is a
poor description. In a Video Segmentation project the editor preselects it and
hides the other two, since neither can produce polygons.

`use_keyframes` is ignored for this method.

### Choosing

| Situation | Method |
|---|---|
| Rigid object, continuous motion, boxes are fine | `cv2` with `csrt` |
| Linear motion between two hand-drawn frames | `interpolate` |
| Polygons needed, or occlusion and deformation | `sam2` |
| No GPU and a long range | `cv2` or `interpolate` |

### After a run

Two post-processing passes apply to `cv2`, `interpolate` and to `sam2` when it
outputs boxes:

- **Gap filling.** Frames inside the range with no result, bracketed by frames
  that have one, are linearly interpolated from the bracket. Shapes are paired
  by position, as in the `interpolate` method.
- **Smoothing at multiples of 30.** Every 30th frame is replaced by the
  average of its neighbouring results, or copied from the nearer one at the
  ends. Polygons are left alone, because their vertices do not correspond
  between frames and averaging them would produce nonsense.

Tracked shapes appear as proposals in the timeline and on the canvas. Correct
them frame by frame, drop a bad segment with the *Preannotations* bin button,
or commit the lot with the save button.

## Exporting

Video projects have their own formats and no train/validation/test split —
*Export* in the timeline header offers COCO and MOT for detection projects,
COCO, Mask Sequence and Mask Video for segmentation ones, with an option to
extract frame JPEGs alongside. See [Exporting](exporting.md#video-formats).

## Related

- [Annotating](annotating.md) — the editor in detail
- [AI pre-annotation](pre-annotation.md) — the image-project equivalent
- [Exporting](exporting.md) · [REST API](../api/index.md)
