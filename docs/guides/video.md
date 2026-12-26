# Video

A video project is the same editor over frames of a clip, plus a timeline, a
tracker and persistent tracks. You annotate a few frames by hand — boxes,
polygons or skeleton joints — give objects attributes, and let the tracker fill
in the rest, then review what it produced.

## Creating a video project

Choose **Video Detection** (boxes), **Video Segmentation** (polygons) or
**Video Keypoints** (skeleton poses) as the setup type. A preset is a project
with one task; a video project can also add a keypoints task beside its shape
task under **Settings → Tasks & fields**. See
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

The new-project page sets it with a slider; through the API or the SDK pass
`target_fps` to `POST /api/v1/projects` or `POST /api/v1/projects/{name}/imports`.

## The player

The frame fills the canvas, with the tools on its right and the transport
under it: first frame, previous keyframe, previous frame, play/pause, next
frame, next keyframe, last frame, a loop toggle and the playback speed. The
frame number is an input: type a number and press <kbd>Enter</kbd> to go
there. The clock beside it shows the time of the frame on screen.

The shapes always belong to the frame you see. The page follows the frames the
browser actually presents (`requestVideoFrameCallback`), both while playing and
after a seek, so pausing, stepping or scrubbing never leaves the annotations of
one frame over the picture of another. Pausing settles on a whole frame. Clips
whose first frame is not at time zero, common with H.264, are measured on load
and handled.

Where the browser shows another picture than that of the frame, as Chrome does
just before some keyframes of HEVC, the page shows the server's picture of it,
and nothing can be drawn until it is there. A video that the browser cannot
play, whose beginning is damaged, or at one of whose frames the browser fails, is
shown by the server's pictures from then on, and a note says so: going through its
frames takes longer.

A file can also be damaged inside a picture. Nothing tells of it: the frame shows
parts of other frames, or grey, until the next keyframe, and the page and an export
can show it differently. Do not annotate such frames: convert the original file
again, and add that one.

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

## Persistent tracks

Every object in a video is a **track**: one identity across frames, stored in
`video_track` with its label and its per-track attribute values. Each frame's
annotation points at it through `track_id`. Drawing a shape creates its track
when the frame is saved; the tracker, interpolation, *Accept suggestions* and every
frame save keep it, so the same person gets the same id on every frame.

A track goes with its last object: when that is deleted, put on another track, or replaced by a
save or another tracking run. Undo of an assistant's session brings both back. What you delete on the
page is saved as a draft, which keeps the track, so that <kbd>Ctrl</kbd>+<kbd>Z</kbd> can put the object back on it.

The timeline draws one row per track with its keyframes as diamonds and tracked
spans as bars. A track's name on the canvas is `person #1 · track`.

Click a track's name on the timeline, or go to it with <kbd>Tab</kbd> and the
arrow keys and press <kbd>Enter</kbd>, to edit all of it at once:

- **Split at frame *n*** makes the rest of the track, from the current frame on,
  a track of its own: for a tracker that went over to another object;
- **Merge into another track** makes two tracks of a class one: for an object
  that left the picture and came back. Tracks with a frame in common are
  two objects, and are not offered. The track you pick keeps its number and its
  values, and gets those that only the other one had;
- **Give it another class** changes the class on every frame. Values that the
  other class has no place for go;
- **Delete the track** deletes its shapes and suggestions on every frame.

Undo takes each of them back, from any frame, with the values as they were. A
track that was merged away or deleted comes back under a new id, after the
others of its class. On more than 10,000 frames a track cannot be put back at
once: the page asks before a merge, another class or a deletion that would have
no undo. A track with objects of an archived task is not changed; bring the task
back first.

Each is done on all frames or on none, also when the connection breaks or the
page is closed right after the click. If a colleague saved a frame of the track
since you opened the video, nothing is changed: the page reads the video again
and says so. If the answer is lost, it shows what the server has by then.

A script does the same:

| Change | Request | SDK | Command |
|---|---|---|---|
| split | `POST .../tracks/{id}/split` with `at_frame` | `split_track` | `visiofirm track-split` |
| merge | `POST .../tracks/{id}/merge` with `into` | `merge_tracks` | `visiofirm track-merge` |
| delete | `POST .../tracks/{id}/delete` | `delete_track` | `visiofirm track-delete` |
| another class | `PATCH .../tracks/{id}` with `label` | `update_track` | `visiofirm track-class` |

Tracks with a frame in common are not merged: `409`, with the numbers in
`context.frames`. With `etags`, the tag of each frame that the track is on, a
frame saved since you read it refuses the change (`409 frames_changed`, also
with `frames`). `PUT .../videos/{id}/annotations` saves several frames, and the
class and values of their tracks, in one step under the same rule: 10,000 frames
at most, as the video's `frames_at_once` says; more is refused with `422`. The assistant
has `split_track`, `merge_tracks` and `delete_track`; it asks before the last two.

`GET /api/v1/projects/{name}/videos/{id}/tracks` lists them,
`POST .../videos/{id}/tracks` starts one, and `PATCH .../tracks/{id}` changes its
label or per-track attributes. Upgrading an existing project assigns track ids
to its video annotations by chaining the tracker's own pairing (same class,
nearest centre) across keyframes.

## Attributes: per track and per frame

A class's attribute schema marks each field's scope:

- **`scope: "track"`** — one value for the whole track, stored on
  `video_track`. Editing it changes every frame.
- **`scope: "frame"`** — stored on each frame's annotation row. Editing it on
  frame *n* applies:

| Choice | Applies to |
|---|---|
| **This frame** | frame *n* only |
| **Until next change** (default) | from frame *n* until the next frame where that attribute changes on the track |
| **To track end** | from frame *n* to the track's last frame |

The selected object's panel on the left shows both forms, under **Per track**
and **Per frame**, with those three choices. Interpolated and tracked frames
inherit the per-frame values of the keyframe before them.

The timeline draws one lane per attribute under its track: a bar for a
per-track value and coloured segments with their values for a per-frame one.
**Drag the boundary between two segments** to move when a value starts; the
change is saved to the server at the new frame. The API is
`PATCH /api/v1/projects/{name}/tracks/{id}/attributes` with
`{key, value, from_frame, until: "next"|"end"|"frame"}`; a `null` value clears
the attribute. The SDK's `track.set("activity", "Walking", from_frame=40,
until="next")` calls it.

## The timeline

Under the transport is the timeline: a ruler, then one row per track with one
lane per attribute.

- a **diamond** is a keyframe: a frame where you drew that track;
- a **bar** covers frames where a tracker suggested it;
- a **lane** shows an attribute (per track or per frame, as above);
- small dots on the ruler are the frames `target_fps` flagged for annotation;
- the blue line is the current frame, and a shaded band the selected range.

| Action | Does |
|---|---|
| Click or drag | seek, scrub |
| <kbd>Shift</kbd>+drag | select a frame range |
| Click without dragging | clear the range |
| Drag an attribute lane boundary | move when a per-frame value starts |
| <kbd>Ctrl</kbd>+wheel, or the zoom buttons | zoom about the pointer |
| Wheel | scroll the rows when there are more than fit, else pan when zoomed |
| <kbd>Shift</kbd>+wheel | pan when zoomed |
| Click a track's name | split it, merge it, change its class or delete it |
| Double-click | fit the whole video |

**In** and **Out** in the transport bar, or <kbd>I</kbd> and <kbd>O</kbd>, set
the range to start or end at the current frame when you are not placing a
pose. The range is what the tracker works through (the whole video when there
is none) and what **Delete…** clears: *Annotations in the range* removes your
shapes from those frames, *Suggestions in the range* the tracked boxes and other
suggestions, each after a confirmation.

## Annotating a frame

Drawing, selecting, moving and point editing work as described in
[Annotating](annotating.md), with the differences that come from there being
no image list and no per-image approve:

- the sidebar lists the videos on top, the classes below and the selected
  object's panel under them, each scrolling on its own. Click a class or press
  its number; *Search classes* filters them, <kbd>Enter</kbd> picks the first
  match and <kbd>Escape</kbd> clears the search. The first class is picked when
  the page opens;
- dragging a shape moves it, its handles resize it, and both stay inside the
  frame. <kbd>Shift</kbd>+drag pans the view, the wheel zooms it;
- Video Detection draws rectangles, Video Segmentation polygons and Video
  Keypoints skeleton poses;
- clicking a tracked shape edits it and makes that frame a **keyframe**: its
  shapes are yours from then on, drawn solid. Tracked suggestions are drawn
  dashed/hollow and labelled with what made them, for example `car · csrt`.

### Keypoints in video

A Video Keypoints project uses the class's skeleton template (see
[Keypoints and skeletons](keypoints.md)). Pick each joint in template order on
a frame; <kbd>O</kbd> occludes the point, <kbd>N</kbd> leaves it not labelled,
<kbd>Tab</kbd> moves to the next joint, and <kbd>Enter</kbd> finishes the pose.
Joints can be dragged with the selection tool; dragging a tracked pose's joint
makes that frame a keyframe.

The canvas draws keyframed joints **solid** and interpolated or tracked ones
**hollow**; the selected track's earlier frames show as a faint **ghost
trail**. The panel reports how many joints are keyframed, interpolated and not
visible, with **Make keyframe** (<kbd>K</kbd>) and **Track points → last
frame** (optical flow from this keyframe to the end). The joints list toggles
each point's V/O/N state.

### Shortcuts

<kbd>Space</kbd> plays, the arrows step a frame, <kbd>Shift</kbd> with them a
keyframe, and <kbd>I</kbd> and <kbd>O</kbd> set the range. With a segment task,
hold <kbd>S</kbd> from the start to the end of a segment. <kbd>Enter</kbd>
finishes the polygon or pose being drawn, and <kbd>Backspace</kbd> or
<kbd>Ctrl</kbd>+<kbd>Z</kbd> takes its last point back. <kbd>Esc</kbd> drops it (undo
brings it back), then the selection, then the range. A shape pasted
on another frame starts a new track.

<kbd>?</kbd> lists them all in the editor, and
[Annotating](annotating.md#all-shortcuts) has the full table, with the
[command palette](annotating.md#command-palette) and
[attribute mode](annotating.md#attribute-mode), which work here too.

**Saving.** Your edits save themselves, as drafts, about a second after the last
one and when you leave the page; undo still goes back past a draft. Only the
frames you changed are written, and suggestions on them stay suggestions. The save
chip in the toolbar says how many frames are unsaved, then whether the save went
through (see [the save chip](annotating.md#the-save-chip)). Frames a save could
not send are kept and sent again; one the server refused is sent again with your
own *Save*. When somebody else changed a frame you edited, you are asked whose
changes stay, and no frame of the video saves itself until you have answered.

A frame that is approved waits for *Save* (<kbd>Ctrl</kbd>+<kbd>S</kbd>). Changing
video, or opening the tracker, saves every edited frame first, also those. The page
asks before you leave with unsaved frames. *Autosave*, in your
[settings](settings.md), turns it off.

**Accept suggestions** turns every suggestion of this video into an annotation,
keeping its track id. Review first: *Delete…*, *Suggestions in the range* throws
out a bad run.

## Tracking

**Track** in the toolbar, or <kbd>T</kbd>, opens the tracker on the selected
range, or the whole video. All methods share a contract:

- they are seeded from the frames you annotated in the range, the
  **keyframes**; a method that needs more keyframes than there are is
  disabled in the dialog, and one the server cannot run is not offered;
- tracking starts at the first keyframe, not the start of the range, and
  nothing is written before it;
- results are **suggestions** with confidence 1.0 and the origin
  `tracker:<method>` (`tracker:interpolate`, `tracker:csrt`,
  `tracker:sam2`, `tracker:flow`, `tracker:pose`, ...), never written over a
  frame a human annotated; they carry the track id and the per-frame
  attributes of the keyframe before them;
- a rerun replaces the suggestions of the classes it tracks over its whole
  range, so tracking again neither stacks duplicates nor leaves pieces of an
  earlier run; other classes' suggestions stay;
- they run as a job: `POST /api/v1/projects/{name}/videos/{id}/tracking`
  returns a job id, polled at `GET /api/v1/jobs/{id}` for progress and
  cancelled with `DELETE /api/v1/jobs/{id}`. *Run* closes the dialog and a
  card in the activity tray follows the job, with the frames done and the
  time left; its *Cancel* stops the job, and a cancelled run stores nothing.
  The video in view shows the suggestions as soon as the run ends.

`GET /api/v1/tracking` lists what this server can run: the methods, the
OpenCV trackers in its build and those missing from it (`opencv_missing`, with
the command that brings them back in `opencv_hint`), the SAM 2.1 checkpoints, and the GPU it has
(`gpu`: `cuda`, `mps` or none).

Unlike pre-annotation, a tracking job is submitted as a closure rather than a
payload, so it always runs **in the web process** even when the job backend is
Redis. A long run on a long clip occupies that process; this is the one job
kind `visiofirm worker` cannot take off your hands.

Seed boxes can be grown before tracking with `bbox_padding_px`, clamped to the
frame — useful for a tracker that keeps losing a target whose box is cropped
tight. Objects are matched between keyframes by class, and among several of the
same class by the nearest centre. An object missing from one of two keyframes is
not interpolated between them.

### Shape methods

#### `interpolate`

No model and no decoding: straight-line boxes between each pair of
consecutive keyframes, exact at both ends. Nothing is written before the first
keyframe or after the last. Needs two keyframes. For keypoints it blends each
joint on its own: a joint hidden (v=0) in both keyframes stays hidden, and
occlusion (v=1) follows the earlier keyframe.

#### `cv2` — OpenCV trackers

Classical, frame-by-frame appearance tracking from the first keyframe. A frame
where the tracker reports failure gets nothing, and a short loss between two
found frames is bridged linearly. A box under 8 px on a side is not tracked (it is
logged): some OpenCV trackers fail or never return on one.

With **Use keyframes** (`use_keyframes`, on by default in the dialog) each
later keyframe restarts the tracker on what you drew, and the drift it had
accumulated by then is spread back over the frames before, so the track lands
exactly on each keyframe instead of jumping.

| `tracker_type` | Character |
|---|---|
| `csrt` (default, if the server has it) | accurate, follows changes of scale |
| `medianflow` | smooth motion, follows scale; loses flat, textureless objects |
| `kcf` | fast, keeps the first box's size |
| `mil` | keeps the first box's size |
| `mosse` | fastest, keeps the first box's size |
| `boosting` | keeps the first box's size |
| `tld` | re-finds lost objects, jittery |

The dialog and the API offer only the trackers the installed OpenCV has, and take the best of them unless you
name one. If some are missing, both say so and give the command that
[brings them back](../getting-started.md#bring-back-the-video-trackers).
Honours: `tracker_type`, `use_keyframes`, `start_frame`, `end_frame`,
`bbox_padding_px`. Output is always boxes.

#### `sam2` — SAM 2.1 video tracking

The heaviest method and the only one that can produce polygons. SAM 2.1
(through `transformers`) starts on the earliest keyframe of the range and
follows each object's mask frame by frame to the end of it. Every keyframe in
the range prompts it again: a box on an object it already follows (same
class, nearest centre) corrects that object there, and any other box starts a
new object from that frame. Each run is a fresh SAM session, so adding a box
and tracking again starts over from your keyframes, never from an earlier
run's output. Each mask becomes its largest region: its bounding box
(`output_type: "bbox"`) or a simplified polygon (`"mask"`, what a Video
Segmentation project uses).

| Parameter | Values | Default |
|---|---|---|
| `sam_model` | `facebook/sam2.1-hiera-tiny`, `-small`, `-base-plus`, `-large`, or a local folder | `facebook/sam2.1-hiera-tiny` |
| `device` | `auto`, `cpu`, `cuda`, `mps` | `auto` |
| `output_type` | `bbox`, `mask` | `bbox` |

### Keypoint methods (`kind: "keypoints"`)

#### `flow` — Lucas–Kanade optical flow

Pyramidal Lucas–Kanade (`cv2.calcOpticalFlowPyrLK`) follows each visible joint
from one keyframe to the next. The drift measured on the landing keyframe is
spread back linearly over the segment, as the OpenCV box tracker does with
`use_keyframes`, and the pose's box follows its joints. A joint hidden in both
keyframes stays hidden; occlusion follows the earlier keyframe. One keyframe
tracks to the end of the range. No new dependency: OpenCV is already required.

#### `pose` — optional YOLO-pose model

With the optional `[ultralytics]` extra and a YOLO-pose weight (`pose_model`,
default `yolo26n-pose.pt`), the model runs on every frame; detections are
associated to the tracks by the joints that both frames show and by the box
around the pose, and stored as suggestions with the track id. No new default dependency.

### Choosing

| Situation | Method |
|---|---|
| Linear motion between two hand-drawn frames | `interpolate` |
| Rigid object, continuous motion, boxes are fine | `cv2` with `csrt` |
| Polygons needed, or occlusion and deformation | `sam2` |
| Skeleton joints, textured object | `flow` (or `interpolate` between poses) |
| Skeleton joints, model available | `pose` |
| No GPU and a long range | `cv2`, `flow` or `interpolate` |

Tracked shapes appear as bars on the timeline and dashed/hollow on the canvas.
Correct one by dragging it (that frame becomes a keyframe), drop a bad
segment with *Delete…*, *Suggestions in the range*, or keep the lot with *Accept suggestions*.

## Timeline events and segments

Projects with a timeline task (`event` or `segment`, such as the **Count
events in a video** template) draw one lane per timeline task under the track
lanes. Events are numbered pins at their frame and segments are bars from
their start to their end frame; clicking a marker selects it and opens the
item editor in the left sidebar.

- <kbd>M</kbd> marks an event at the current frame on the first event task,
  using the selected class (or the task's first class) and opens its editor.
- Hold <kbd>S</kbd> at the start frame, move to the end frame and release to
  mark a segment. A status line shows the pending segment while you hold.
- <kbd>[</kbd> and <kbd>]</kbd> jump between events and segments (wrapping at
  the ends).
- The item editor edits the class, start/end frames and the class's
  attributes, and has a **Delete** button (with confirmation). <kbd>Esc</kbd>
  closes it.

The sidebar **Fields** panel lists the project's item fields (with group
headers, `show_if` and `default_from` metadata) and the columns marked *Show
in editor*, refreshed live from the timeline items. A validation chip beside
the save chip summarises blocking and warning issues; blocking issues (a
missing required field, a `must_match` derived count that disagrees with the
events) show a note and stop **Save** / <kbd>Ctrl</kbd>+<kbd>S</kbd>. Saving
writes both the edited frames and the item's field values, events and
segments. See [Fields, metadata and custom columns](fields-columns.md) and
[Templates](templates.md) for the pack-picks worked example.

## Exporting

Video projects have their own formats and no train/validation/test split —
*Export* in the toolbar offers COCO and MOT for detection projects, COCO,
Mask Sequence and Mask Video for segmentation ones, and COCO for keypoints,
with an option to extract frame JPEGs alongside. COCO video carries each
annotation's `track_id`, merged `attributes` and `keypoints` per frame (with
the skeleton in `categories`); MOT writes the real track ids. See
[Exporting](exporting.md#video-formats).

## Related

- [Annotating](annotating.md) — the editor in detail
- [Attributes](attributes.md) — the attribute schema and forms
- [Keypoints and skeletons](keypoints.md) — skeleton templates and editing
- [Exporting](exporting.md) · [REST API](../api/index.md)
