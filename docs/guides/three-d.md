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
The editor then offers three views of every image:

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

## The camera

With no calibration available, VisioFirm assumes a pinhole camera with square
pixels, a centred principal point, and a **60° horizontal field of view**.
Unprojection is linear in 1/f, so a wrong focal length shears the cloud across
x and y and leaves depth untouched — the scene looks too wide or too narrow,
but distances along the view direction stay right.

`GET /api/v1/projects/{name}/images/{filename}/camera?hfov=…` reports what any
given field of view implies, and the point-cloud endpoint takes the same
parameter.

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
     -d '{"model":"yolo26n-depth.pt","device":"auto"}'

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
samples every Nth pixel, `hfov` sets the assumed field of view, and `max_depth`
drops distant points.

## Depth models

Five YOLO26 depth weights, smallest first: `yolo26n-depth.pt` (the default,
12 MB), then `s`, `m`, `l` and `x`. They return metres directly — not
disparity, not a normalised 0–1 map — which is what makes the rest of this
possible without a calibration step. They need no dependency beyond the
`inference` extra, and they run on CPU.
