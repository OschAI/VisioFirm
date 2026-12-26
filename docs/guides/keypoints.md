# Keypoints, skeletons, polylines and points

Besides boxes, polygons and image classes, a project can ask for three more
shapes, as tasks of their own or mixed with the others (in video, keypoints
are the **Video Keypoints** preset or a task beside a shape task):

| Annotation type | Shape | Stored as |
|---|---|---|
| `keypoints` | a pose: joints of a skeleton, each visible, occluded or not labelled | `points: [[x, y, v], ...]`, v = 0, 1 or 2 |
| `polyline` | an open line through two or more points | `points: [[x, y], ...]` |
| `point` | one marked location | `x`, `y` |

Add them under **Settings → Tasks** (**Add task**) or in a **Multi-task**
project. Keypoints use the class's skeleton template.

## Skeleton templates

A skeleton names a class's joints in placement order, the edges between them,
optional per-point colours and optional left/right flip pairs. **COCO person**
(17 joints, 19 edges, 8 left/right pairs) is built in as `coco17`.

In **Settings → Classes**, **Edit attributes and skeleton** on a keypoints
class: pick *COCO person (17 keypoints)* or *Custom JSON*, for example:

```json
{
  "name": "Hand",
  "points": [
    {"name": "thumb", "color": "#dc2626"},
    {"name": "index"}, {"name": "middle"}, {"name": "ring"}, {"name": "pinky"}
  ],
  "edges": [[0, 1], [1, 2], [2, 3], [3, 4]],
  "flip": [[1, 4], [2, 3]]
}
```

Edges and flip pairs are 0-based indices into `points`; each point may appear
in at most one flip pair. Set it through the API with:

```http
PUT /api/v1/projects/{name}/classes/person/schema?task=pose
Content-Type: application/json

{"skeleton": "coco17"}
```

or `{"skeleton": {...}}`, or `{"skeleton": null}` to clear it. The server
refuses a pose whose number of joints differs from its class skeleton.

## Drawing a pose

Pick the keypoints tool (<kbd>K</kbd>). A hint over the top-left of the canvas
names the joint being placed:

- **Click** to place each joint in template order; it is visible (v = 2).
- **O** marks the point occluded (v = 1): press it just after placing a joint
  to mark that one, or before clicking to place the next one occluded.
- **N** skips the current joint as not labelled (v = 0) and moves on.
- **Tab** moves to the next joint without placing it.
- **Enter** finishes the pose early; the remaining joints stay unlabelled.
- **Backspace** or <kbd>Ctrl</kbd>+<kbd>Z</kbd> takes the last joint back.
- **Esc** drops the pose; <kbd>Ctrl</kbd>+<kbd>Z</kbd> brings it back.

A class without a skeleton accepts free joints: each click adds one; finish
with <kbd>Enter</kbd> or <kbd>Tab</kbd>.

The box around a pose is derived from its labelled joints (or is the box
stored with it), so a pose with a drawn box keeps it.

## Editing a pose

Select a pose with the selection tool: the **Objects** pane lists every joint
with **V** (visible), **O** (occluded) and **N** (not labelled) toggles, and
its **Template** link opens the class settings.

- **Drag** a joint handle to move it; drag the body to move the whole pose.
- **Mirror** flips the pose left to right about its own centre and swaps each
  flip pair.
- **Copy pose** remembers the joints; on another keypoints object of the same
  size **Paste pose** replaces its joints.
- <kbd>Ctrl</kbd>+arrow keys nudge the pose (or the selected joint).

## Polylines and points

- **Polyline** (<kbd>L</kbd>): click to add points; click the first point or
  press <kbd>Enter</kbd> to finish (at least two points).
  With the select tool, drag a point, drag the body to move it, and
  <kbd>Ctrl</kbd>+click a segment to insert a point, <kbd>Alt</kbd>+click a
  point to remove it.
- **Point** (<kbd>T</kbd>): each click places one point annotation of the
  selected class; drag it with the select tool.

## Keypoints in video

A **Video Keypoints** project draws a skeleton pose on any frame. Joints follow
the same placement keys (click in template order, <kbd>O</kbd> occluded,
<kbd>N</kbd> skipped, <kbd>Tab</kbd> next, <kbd>Enter</kbd> to finish) and can be
dragged on the frame; dragging a tracked pose's joint makes that frame a
keyframe. The canvas draws keyframed joints solid and interpolated or tracked
ones hollow, with a faint ghost trail of the selected track's previous frames.

The object panel shows how many joints are keyframed, interpolated and not
visible, with **Make keyframe** (<kbd>K</kbd>) and **Track points → last frame**
(optical flow from the current keyframe to the end), plus the joint V/O/N
toggles. The tracker offers:

- `interpolate`: linear per joint between two skeleton keyframes; a joint
  hidden (v=0) in both stays hidden, occlusion follows the earlier keyframe;
- `flow`: pyramidal Lucas–Kanade optical flow per visible joint, snapping to
  the next keyframe and spreading the drift back, as box tracking does;
- `pose`: optional YOLO-pose on every frame through `[ultralytics]`,
  associated to tracks by the joints that both frames show and by the box.

Keypoint tracks have a persistent track id and per-track/per-frame attributes
like boxes; see [Video](video.md#keypoints-in-video). A tracked pose keeps its
track id and inherits the per-frame attribute values of the keyframe before it.
COCO video exports keypoints per frame with the skeleton in `categories`.

## Exports and imports

| Task | Formats |
|---|---|
| Keypoints | **COCO** (`keypoints`, `num_keypoints`, `bbox`, and `keypoints` names + `skeleton` in `categories`), **YOLO pose** (`kpt_shape`, `flip_idx`, box + joint triples), **CSV** (`keypoints` as JSON); in video, **COCO video** with keypoints per frame and `track_id` |
| Polyline | **COCO** (as `segmentation`), **CSV** (`points` as JSON) |
| Point | **COCO** (as `keypoints: [x, y, 2]`), **CSV** (`x`, `y`) |

All of them also carry [attributes](attributes.md) when the class defines any.

**Import** reads COCO keypoints and attributes into a keypoints task and YOLO
pose label files (`class cx cy w h x y v …`, with `kpt_shape` in `data.yaml`).
COCO polygons are read into a polyline task, and COCO keypoints or box centres
into a point task.

## Pre-annotation

Pose pre-annotation is optional: with the `[ultralytics]` extra and a YOLO-pose
weight (`yolo26n-pose.pt` or your own `.pt`), **Pre-annotate** on a keypoints
task proposes boxes with 17 joints in COCO-17 order. No new dependency is
installed by default.
