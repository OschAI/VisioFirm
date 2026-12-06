# 3D bounding boxes

A `3D Bounding Box` project annotates ordinary photographs with boxes that
have a real size and a real distance — a car that is 4.5 m long, 8 m away.
There is no depth camera involved: a monocular model estimates depth per
pixel, and that estimate is lifted into a point cloud you can orbit.

Set expectations accordingly. Monocular depth is **metric but not
survey-grade**: it gets the layout of a scene right and the absolute scale
approximately right. It is good enough to bootstrap a 3D dataset and far
faster than drawing boxes from scratch; it is not a replacement for lidar.

## Creating one

Pick **3D Bounding Box** as the setup type. Classes work as they always do.

The editor's only drawing tool is the 3D box — a flat rectangle or polygon
cannot be exported to KITTI or nuScenes, so offering them would only produce
annotations the project cannot use.

It then offers three views of every image:

| Button | Shows |
|---|---|
| **Image** | the photograph, as any other project |
| **Depth** | the estimated depth map, near is dark and far is light |
| **3D** | the scene as a coloured point cloud, with your boxes in it |

Switching to **Depth** or **3D** the first time estimates depth for that
image, which takes a second or two on CPU and is then cached. The cache is a
16-bit PNG beside the image inside the project folder, so deleting a project
takes its depth maps with it.

## Working in the 3D view

| Action | How |
|---|---|
| Orbit | drag |
| Zoom | scroll |
| Pan | right-drag |
| Place a box | <kbd>Shift</kbd>-click a point on the cloud |
| Select a box | <kbd>Shift</kbd>-click it |
| Adjust it | the numeric panel, top right |
| Delete it | **Delete box** in the panel |

A new box is placed at the point you clicked, with a default 4.0 × 1.8 ×
1.5 m extent, and then adjusted by typing. That is deliberate: depth from a
single view is uncertain enough that typing *4.5* is both quicker and more
honest than dragging a handle through a cloud that may be a metre out.

Boxes are coloured green when a person drew them, amber when a model proposed
them, and blue when selected.

## What is stored

```
cx, cy, cz         the centre, in metres
length             along the view direction
width, height      across and down
yaw                radians about the camera's down axis
```

The frame is OpenCV's — **+x right, +y down, +z forward** — which is also
KITTI's camera frame, so exporting is a relabelling rather than a rotation.
Only yaw is stored: a single view does not constrain roll or pitch, and both
KITTI and nuScenes are effectively yaw-only for the same reason.

The Depth view is colour-mapped rather than shown as raw greys, and scaled by
*inverse* depth: a street scene runs from a few metres to the horizon, so a
ramp linear in metres spends almost its whole range on the far field and
leaves everything you are annotating one flat shade. Near is red, far is
blue, and pixels the model could not judge — sky, usually — are painted flat
so a mask reads as a mask rather than as a distance.

## Drawing one

Two ways, and they produce the same thing:

* **On the photograph.** Draw the object's rectangle with the 3D box tool.
  The depth behind those pixels decides how far away the object is, and how
  big it has to be to subtend that rectangle. The box then appears on the
  image as a wireframe, drawn through the same camera.
* **In the point cloud.** Open the 3D view and shift-click where the object
  stands.

Either way the box is then adjusted where you drew it. Selecting one on the
photograph marks its eight corners and puts a grip on the centre of each
face: drag a face and it moves along its own axis, growing that extent while
the opposite face stays put. The ring above the box turns it.

Faces rather than corners, because in a single view a corner is ambiguous —
it could be moving along any of three axes, and choosing one for you would be
wrong about half the time. A face has one meaning.

In the 3D view the mouse belongs to the boxes too: click one to select it,
drag to move it. **Ctrl**-drag turns the camera, and the scroll wheel zooms.

Only **yaw** can be edited, by the ring or by the panel's 15° and 90° steps.
Pitch and roll are not offered because they are not stored: a single view
does not constrain them, and neither KITTI nor nuScenes can carry them, so a
box tilted here would silently lose the tilt on export.

Either way the extent *along the view direction* is a guess rather than a
measurement — a single photograph only ever shows the front surface — so it
starts conservative and is the field most worth adjusting in the panel. The
other five numbers come from the depth map and the camera.

Hiding a class or moving the confidence slider filters the 3D view exactly as
it filters the canvas; boxes a filter removes are kept, not deleted.

## The camera

Unprojection is linear in 1/f, so a wrong focal length shears the cloud across
x and y and leaves depth untouched — the scene looks too wide or too narrow,
but distances along the view direction stay right. Getting the camera right
therefore matters as much as getting the depth right.

The MoGe-2 backends **infer the camera from the image** and VisioFirm stores
it with the depth map, so there is nothing to configure. The 3D panel says
which camera is in use; `inferred` on the API response says the same.

When the backend infers nothing — the YOLO26 heads do not — VisioFirm falls
back to a pinhole camera with square pixels, a centred principal point and a
**60° horizontal field of view**.

`GET /api/v1/projects/{name}/images/{filename}/camera` reports the camera in
use. Pass `?hfov=…` to either that or the point-cloud endpoint to override it,
which is what to do when you know the lens.

## Exporting

| Format | Layout | Notes |
|---|---|---|
| `KITTI_3D` | `<split>/label_2/<image>.txt` | 15 fields per object. Dimensions are **height, width, length**, and `location` is the centre of the **bottom** face — KITTI's conventions, not ours. `alpha` is `-10` (unset). |
| `NUSCENES` | `<split>/sample_annotation.json` | Global frame (+x forward, +y left, +z up). `size` is **width, length, height**, and `rotation` is a quaternion with the **real part first**. |
| `CSV` | one file per split | The 2D footprint only — useful as a sanity check, not as 3D data. |

Both archives carry a `README.txt` restating the conventions, because every
one of those orderings is silent when written backwards.

## Through the API

```bash
BASE=http://localhost:8000/api/v1
KEY=<your api key>

# Estimate depth for one image (cached afterwards)
curl -X POST "$BASE/projects/Yard/images/scene.png/depth" \
     -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
     -d '{"model":"moge-2-vitl","device":"auto"}'

# Or for every image that does not have one yet — returns a job
curl -X POST "$BASE/projects/Yard/depth" -H "Authorization: Bearer $KEY" \
     -H 'Content-Type: application/json' -d '{}'

# Save a 3D box
curl -X PUT "$BASE/projects/Yard/images/scene.png/annotations" \
     -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
     -d '{"annotations":[{"label":"car","box3d":
          {"cx":1.2,"cy":-0.4,"cz":8.5,"length":4.2,"width":1.8,"height":1.55,"yaw":0.73}}]}'
```

The point cloud is served as packed binary rather than JSON — a 32-byte
header, then `count` XYZ triples as float32, then `count` RGB triples as bytes
— because 250 000 points is about 3 MB that way and 25 MB as text. `stride`
samples every Nth pixel, `hfov` overrides the field of view, and `max_depth`
drops distant points.

## Depth models

`GET /api/v1/projects/{name}/depth/models` lists them. Every one returns
metres directly — not disparity, not a normalised 0–1 map — which is what
makes the rest of this possible without a calibration step, and all of them
run on CPU with nothing beyond the `inference` extra.

| Model | Size | Camera | Notes |
|---|---|---|---|
| `moge-2-vits` | 35 M | inferred | Quickest MoGe; a few seconds per image on a CPU. |
| `moge-2-vitb` | 105 M | inferred | A middle step when the large model is too slow to iterate with. |
| `moge-2-vitl` | 326 M | inferred | **The default.** Best geometry. About 1.3 GB on first use. |
| `yolo26{n,s,m,l,x}-depth.pt` | 3–68 M | assumed | Tiny and fast, but see the ceiling below. |

**Prefer MoGe.** The YOLO26 depth heads saturate: measured across the sample
frames in `tools/tutorial/samples`, their output stops near 51 m, so a road
running to the horizon comes back as a wall at 51 m and every box beyond that
lands on it. MoGe-2 resolves the same frame past 900 m, masks out the sky
rather than guessing at it, and reports the camera it inferred. They are kept
for CPU-bound installs and for projects whose cached maps were made with them.

MoGe-2 is [Microsoft's monocular geometry model](https://github.com/microsoft/MoGe)
(MIT). Its inference code is vendored into `visiofirm/inference/moge/vendor`
rather than installed, because MoGe is not published on PyPI and its own
package pulls a CUDA extension that MoGe-3's refinement needs and this does
not; see `visiofirm/inference/moge/VENDOR.md`. Checkpoints download from the
Hugging Face Hub on first use into the weights directory — the large one takes
a minute or two the first time, and nothing after that.
