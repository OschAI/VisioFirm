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
timeline marks it with a dot on the ruler. Those dots are the frames you are meant
to annotate — a sampling plan, not a filter. Everything else stays reachable:
you can annotate, track through and export any frame, flagged or not. Nothing
is thrown away, so raising the rate later needs no re-import.

!!! note
    The frames-per-second slider in the *Create New Project* dialog currently
    has no effect: the form reads an element id that does not exist and falls
    back to 5. Pass `target_fps` through the API or the SDK to set it — on
    `POST /api/v1/projects` or `POST /api/v1/projects/{name}/imports`.

## The player

The frame fills the canvas, with the tools on its right and the transport
under it: first frame, previous keyframe, previous frame, play/pause, next
frame, next keyframe, last frame, a loop toggle and the playback speed. The
frame number is an input: type a number and press <kbd>Enter</kbd> to go
there. The clock beside it shows the time of the frame on screen.

The boxes always belong to the frame you see. The page follows the frames
the browser actually presents (`requestVideoFrameCallback`), both while
playing and after a seek, so pausing, stepping or scrubbing never leaves the
annotations of one frame over the picture of another. Pausing settles on a
whole frame. Clips whose first frame is not at time zero, common with H.264,
are measured on load and handled.

Seeking never flashes a blank canvas: the frame on screen stays until the
next one has decoded. One seek runs at a time, so dragging across the
timeline shows frames as fast as the browser decodes them; where the browser
has `fastSeek` (Firefox, Safari) a drag shows the nearest keyframe and
settles on the exact frame when you let go.

!!! tip "Slow stepping? Shorten the keyframe interval"
    A browser seeks by decoding forward from the keyframe before the target,
    so a seek costs up to a whole keyframe interval (GOP) of decoding. Many
    encoders put a keyframe only every 250 frames: on a 1080p clip that made a
    seek near the end of a GOP take about 275 ms, against under 40 ms with one
    keyframe a second, for a file 4% larger. VisioFirm plays your file as
    uploaded (re-encoding it could shift frame numbers), so if stepping feels
    slow, re-encode before importing:

    ```bash
    ffmpeg -i input.mp4 -c:v libx264 -g 25 -pix_fmt yuv420p -c:a copy output.mp4
    ```

    with `-g` about the clip's frame rate.

## The timeline

Under the transport is the timeline: a ruler, then one row per class that has
annotations in this video.

- a **diamond** is a keyframe: a frame where you drew that class;
- a **bar** covers frames where a tracker proposed it;
- small dots on the ruler are the frames `target_fps` flagged for annotation;
- the blue line is the current frame, and a shaded band the selected range.

| Action | Does |
|---|---|
| Click or drag | seek, scrub |
| <kbd>Shift</kbd>+drag | select a frame range |
| Click without dragging | clear the range |
| <kbd>Ctrl</kbd>+wheel, or the zoom buttons | zoom about the pointer |
| Wheel | pan when zoomed |
| Double-click | fit the whole video |

**In** and **Out** in the transport bar, or <kbd>I</kbd> and <kbd>O</kbd>, set
the range to start or end at the current frame. The range is what the tracker
works through (the whole video when there is none) and what the two bin
buttons clear: *Annotations* removes your shapes from those frames,
*Tracked* removes the proposals, each after a confirmation.

## Annotating a frame

Drawing, selecting, moving and point editing work as described in
[Annotating](annotating.md), with the differences that come from there being
no image list and no per-image approve:

- the sidebar lists the videos on top and the labels below, each scrolling
  on its own. Click a label or press its number; *Search labels* filters them,
  <kbd>Enter</kbd> picks the first match and <kbd>Escape</kbd> clears the
  search. **With no label selected, drawing does nothing**;
- dragging a shape moves it, its handles resize it, and both stay inside the
  frame. <kbd>Shift</kbd>+drag pans the view, the wheel zooms it;
- a Video Detection project draws rectangles and a Video Segmentation project
  polygons;
- there is no oriented box and no one-click annotation here.

A frame you draw on, or where you correct a tracked shape, becomes a
**keyframe**: its shapes are yours from then on, drawn solid. Tracked
proposals are drawn dashed and labelled with what made them, for example
`car · csrt`.

### Shortcuts

| Keys | Does |
|---|---|
| <kbd>Space</kbd> | play / pause |
| <kbd>←</kbd> / <kbd>→</kbd> | previous / next frame |
| <kbd>Shift</kbd>+<kbd>←</kbd> / <kbd>→</kbd> | previous / next keyframe |
| <kbd>Home</kbd> / <kbd>End</kbd> | first / last frame |
| <kbd>I</kbd> / <kbd>O</kbd> | range starts / ends here |
| <kbd>T</kbd> | open the tracker |
| <kbd>L</kbd> | loop the range while playing |
| <kbd>R</kbd> / <kbd>P</kbd> / <kbd>S</kbd> | rectangle / polygon / select |
| <kbd>1</kbd>–<kbd>9</kbd> | pick a label |
| <kbd>Ctrl</kbd>+<kbd>S</kbd> | save |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd> | undo, per frame |
| <kbd>Ctrl</kbd>+<kbd>C</kbd> / <kbd>V</kbd> | copy / paste a shape, across frames too |
| <kbd>Delete</kbd> | delete the selection |
| <kbd>F</kbd> | fit the frame |
| <kbd>G</kbd> | grid |
| <kbd>+</kbd> / <kbd>-</kbd> | zoom the timeline |
| <kbd>Esc</kbd> | close the polygon, then drop the selection, then the range |

The *Shortcuts* button in the toolbar shows the same list.

**Saving.** Edits live in the page until you save, and the toolbar says how
many frames are unsaved. Saving writes only the frames you changed, as
drafts: proposals on them stay proposals. Changing video, or opening the
tracker, saves first, and the page warns before you leave with unsaved
frames.

**Accept tracked** turns every proposal of this video into an annotation.
Review first: the *Tracked* bin button throws out a bad run in the selected
range.

## Tracking

**Track** in the toolbar, or <kbd>T</kbd>, opens the tracker on the selected
range, or the whole video. All three methods share a contract:

- they are seeded from the frames you annotated in the range, the
  **keyframes**; a method that needs more keyframes than there are is
  disabled in the dialog, and one the server cannot run is not offered;
- tracking starts at the first keyframe, not the start of the range, and
  nothing is written before it;
- results are **proposals** with confidence 1.0 and the origin
  `tracker:<method>` (`tracker:interpolate`, `tracker:csrt`,
  `tracker:sam2`, ...), never written over a frame a human annotated;
- a rerun replaces the proposals of the labels it tracks over its whole
  range, so tracking again neither stacks duplicates nor leaves pieces of an
  earlier run; other labels' proposals stay;
- they run as a job: `POST /api/v1/projects/{name}/videos/{id}/tracking`
  returns a job id, polled at `GET /api/v1/jobs/{id}` for progress and
  cancelled with `DELETE /api/v1/jobs/{id}`. The dialog shows the progress,
  and its Cancel button stops the job; a cancelled run stores nothing.

`GET /api/v1/tracking` lists what this server can run: the methods, the
OpenCV trackers in its build, the SAM 2.1 checkpoints, and whether CUDA is
available.

Unlike pre-annotation, a tracking job is submitted as a closure rather than a
payload, so it always runs **in the web process** even when the job backend is
Redis. A long run on a long clip occupies that process; this is the one job
kind `visiofirm worker` cannot take off your hands.

Seed boxes can be grown before tracking with `bbox_padding_px`, clamped to the
frame — useful for a tracker that keeps losing a target whose box is cropped
tight.

Objects are matched between keyframes by label, and among several of the same
label by the nearest centre. An object missing from one of two keyframes is
not interpolated between them.

### `interpolate` — between keyframes

No model and no decoding: straight-line boxes between each pair of
consecutive keyframes, exact at both ends. Nothing is written before the first
keyframe or after the last. Needs two keyframes.

Use it when motion is smooth and roughly constant: it is instant, needs no
GPU, and does not drift.

### `cv2` — OpenCV trackers

Classical, frame-by-frame appearance tracking from the first keyframe. A frame
where the tracker reports failure gets nothing, and a short loss between two
found frames is bridged linearly. A box under 8 px on a side is not tracked (it is
logged): some OpenCV trackers fail or never return on one.

With **Use keyframes** (`use_keyframes`, on by default in the dialog) each
later keyframe restarts the tracker on what you drew, and the drift it had
accumulated by then is spread back over the frames before, so the track lands
exactly on each keyframe instead of jumping.

Measured on a car growing as it nears, tracked for 60 frames from one box:

| `tracker_type` | Character |
|---|---|
| `csrt` (default) | accurate, follows changes of scale |
| `medianflow` | smooth motion, follows scale; loses flat, textureless objects |
| `kcf` | fast, keeps the first box's size |
| `mil` | keeps the first box's size |
| `mosse` | fastest, keeps the first box's size |
| `boosting` | keeps the first box's size |
| `tld` | re-finds lost objects, jittery |

The dialog and the API offer only the trackers the installed OpenCV has.
`medianflow`, `mosse`, `boosting` and `tld` live in `cv2.legacy`, which only
the contrib build provides. VisioFirm depends on
`opencv-contrib-python-headless`, but ultralytics declares a hard
`opencv-python` requirement, and installing `visiofirm[inference]` can leave
that plain build on top of the same `cv2` package. If those four disappear
from the list, reinstall the contrib build last; the Dockerfile and CI do
exactly that.

Honours: `tracker_type`, `use_keyframes`, `start_frame`, `end_frame`,
`bbox_padding_px`. Output is always boxes.

### `sam2` — SAM 2.1 video tracking

The heaviest method and the only one that can produce polygons. SAM 2.1
(through `transformers`) starts on the earliest keyframe of the range and
follows each object's mask frame by frame to the end of it. Every keyframe in
the range prompts it again: a box on an object it already follows (same
label, nearest centre) corrects that object there, and any other box starts a
new object from that frame. Each run is a fresh SAM session, so adding a box
and tracking again starts over from your keyframes, never from an earlier
run's output. Each
mask becomes its largest region: its bounding box (`output_type: "bbox"`) or
a simplified polygon (`"mask"`, what a Video Segmentation project uses).

| Parameter | Values | Default |
|---|---|---|
| `sam_model` | `facebook/sam2.1-hiera-tiny`, `-small`, `-base-plus`, `-large`, or a local folder | `facebook/sam2.1-hiera-tiny` |
| `device` | `auto`, `cpu`, `cuda`, `mps` | `auto` |
| `output_type` | `bbox`, `mask` | `bbox` |

Weights are downloaded on first use into the Hugging Face cache. CPU works
and is slow. In a Video Segmentation project the dialog offers only this
method, since the other two cannot produce polygons. `use_keyframes` is
ignored for it.

### Choosing

| Situation | Method |
|---|---|
| Linear motion between two hand-drawn frames | `interpolate` |
| Rigid object, continuous motion, boxes are fine | `cv2` with `csrt` |
| Polygons needed, or occlusion and deformation | `sam2` |
| No GPU and a long range | `cv2` or `interpolate` |

Tracked shapes appear as bars on the timeline and dashed on the canvas.
Correct one by dragging it (that frame becomes a keyframe), drop a bad
segment with the *Tracked* bin button, or keep the lot with *Accept tracked*.

## Exporting

Video projects have their own formats and no train/validation/test split —
*Export* in the toolbar offers COCO and MOT for detection projects,
COCO, Mask Sequence and Mask Video for segmentation ones, with an option to
extract frame JPEGs alongside. See [Exporting](exporting.md#video-formats).

## Related

- [Annotating](annotating.md) — the editor in detail
- [AI pre-annotation](pre-annotation.md) — the image-project equivalent
- [Exporting](exporting.md) · [REST API](../api/index.md)
