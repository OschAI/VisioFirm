# 3D scenes: point clouds and meshes

A `3D Scene` project annotates 3D data you already have — a lidar sweep, an
RGB-D reconstruction, a photogrammetry mesh — with 3D boxes. Unlike a
[3D Bounding Box](three-d.md) project there is no photograph and no depth
estimate: the scene is the data, and the only view is the 3D one.

It needs the `scenes` extra, the readers for each file format:

```bash
pip install 'visiofirm[scenes]'
```

Without it the server still starts; *Point clouds & meshes* on the
new-project page is greyed out with what to install, and the API refuses the type with the same line.

## Importing

| Format | Read with | Notes |
|---|---|---|
| PLY | trimesh | ASCII or binary, points or mesh, RGB (also `diffuse_red`…) and `intensity` |
| PCD | pypcd4 | ASCII, binary and LZF-compressed; packed `rgb` or `r g b`; `intensity` |
| LAS, LAZ | laspy (lazrs) | colour and intensity; survey coordinates are kept, to the millimetre |
| OBJ, GLB, STL | trimesh | meshes; vertex colours, or a texture sampled at the vertices |
| glTF | trimesh | only self-contained (embedded buffers): prefer GLB |

Each file is converted once, on the server, in the background: a large scan
does not hold up the import. The converted form is what the browser loads —
float32 positions, colour and intensity bytes, a mesh's triangles — with a
**preview** of 150 000 points first, so a scene is on screen after its first
2 MB and fills in while you look at it. The original file is kept as
uploaded.

### Coordinates, and which way is up

A scene keeps its file's coordinates. The points are drawn where the file
puts them, and boxes are stored in the file's own frame, so a box's centre is
a point of the original data. The corner of the view shows the file's X
(red), Y (green) and Z (blue) as the camera sees them.

Only the camera is turned: it orbits about the scene's up, starts in front
of the scene and above it, and the grid lies on the floor. By default that up
is read off the scan itself, once, on import: the floor and every tabletop
share one normal, and the floor is the densest plane at one end of it, so
even a camera's tilted RGB-D reconstruction is seen level. A scan with no
clear floor -- a single object, a facade -- is taken by its format's
convention: PLY, PCD, LAS, LAZ and STL +Z up, OBJ and glTF +Y up. If the guess
is wrong, **View up** in the scene panel stands the view on a file axis,
reads the floor again, or flips it, at any time: nothing but the view moves.

## Working in a scene

The editor is the one every project has: the class list, the tool rail on
the right, the shortcuts, undo, suggestions and **Approve**, the assistant.
The canvas is the 3D view of [3D Bounding Box](three-d.md) projects, without
the photograph and depth views, since a scene has neither.

| Action | How |
|---|---|
| Box an object | the one-click tool (the default), then click the object, even inside another box |
| Place a box to size by hand | click the 3D box tool, then **Add a shape** in its flyout: the box follows the pointer, standing on the surface under it, and a click puts it down; <kbd>Esc</kbd> drops it |
| Select a box | with the 3D box or select tool, click it, left or right; a click on empty space selects nothing |
| Orbit / pan / zoom | drag / right-drag / scroll or the zoom buttons |
| Reset the camera | <kbd>Space</kbd>, or the reset button |
| Nudge a box | <kbd>Ctrl</kbd>+arrows along its width and length, <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+↑/↓ up and down |
| Turn it | <kbd>Z</kbd> / <kbd>X</kbd> by a degree about the vertical (with <kbd>Shift</kbd>, five), or the rotation buttons |
| Delete, duplicate, undo | <kbd>Delete</kbd>, <kbd>Ctrl</kbd>+<kbd>D</kbd> (beside the original), <kbd>Ctrl</kbd>+<kbd>Z</kbd>, or the rail |
| Tighten it | **Fit to points** |
| Floor grid | <kbd>G</kbd>, or the grid button |
| Next / previous scene | <kbd>→</kbd> / <kbd>←</kbd>, or the arrows |

The mouse only ever moves the camera: a drag that starts on a box turns the
view, never the box. Boxes are shaped in the top, side and front views, the
panel and the keyboard. A box added with **Add a shape** takes the size of
the last box of its class in the scene, or a twentieth of the scene across.

**One click.** The one-click tool finds the floor or table under the point,
sets it aside, takes the points still joined to the click and fits the
smallest level box round them. A click on a tabletop boxes the table. A click
that would take most of the scene -- on a wall, or on a scan whose up is
wrong -- is refused with a note in the panel rather than boxing the room.

**Top, side and front views.** While a box is selected three small views
show it square-on, cut to a slab just deeper than the box so nothing in
front or behind gets in the way. In each, the box's face has the handles of
an oriented box on a photograph: drag a corner or an edge to resize it along
that view's two axes, the round handle to turn it about the axis the view
looks along (yaw from the top, pitch and roll from the side and front), or
the inside to move it. The main view follows as you drag; each drag is one
undo step and is saved when you let go. Click a view to turn the main view
that way, and scroll to zoom.

The angles in the panel are on the scene's floor, so yaw is always a turn
about the vertical, whichever way up the file is. The centre is in the
file's coordinates.

**Fit to points** shrinks or grows the selected box to the points inside it
(and a little beyond), leaving out the floor it stands on, without turning it.

Drag the panel by its head, or focus the head and use the arrow keys, to move it
off what you look at; the arrow in its corner folds it. It stays where you put
it, in this browser. In a small window it begins folded, so as not to stand over the
middle of the scene. The numbers show while a box is selected.

The panel also sets the point size and the colouring: as scanned, by height,
or by intensity when the file has it.

Boxes are saved as drafts when you finish with them -- select another, delete
one, or move to another scene, but not on an approved one -- exactly as in a
3D Bounding Box project.
**Pre-annotate** is not offered: its models look at photographs, and a scene
has none.

## Exporting

**KITTI 3D** and **nuScenes**, as for 3D Bounding Box projects. Both want a
camera-like frame with a known up, so their boxes are in each scene's
levelled frame (+y down). The archive also carries `scenes.json`: for each
file, its boxes exactly as stored, in the file's own frame, and the levelled
frame's `origin` and 3×3 `rotation`, with
`levelled = rotation @ (file - origin)`.

## From Python

The [Python SDK](python-sdk.md) covers a scene project end to end.
Every coordinate is in the scene file's own frame.

```python
from visiofirm import Client

vf = Client.from_env()
project = vf.create_project(
    "Rooms", setup_type="3D Scene", classes=["crate", "drum"], files=["scans/"]
)  # .ply, .pcd, .las, .obj, .glb, .stl...

info = project.scene("room.ply")  # waits for the conversion
print(info.points, info.up_axis, info.bounds_min, info.bounds_max)

box = project.click_box("room.ply", (1.0, 0.5, 0.5))  # one click on the crate
box = project.fit_box("room.ply", box.model_copy(update={"height": box.height + 0.2}))
project.save_annotations("room.ply", [{"label": "crate", "box3d": box}])
print(project.annotations("room.ply").annotations)

project.set_scene_up("room.ply", "flip")  # the view only; boxes keep their numbers
project.export("kitti_3d", to="rooms.zip")
```

A box is `cx, cy, cz, length, width, height` in metres and `yaw, pitch,
roll` in radians, `Ry(yaw) · Rx(pitch) · Rz(roll)`, as everywhere in
VisioFirm.

## For agents

Over MCP, a 3D Scene project has three tools of its own. Boxes are in the
file's own frame, and are read with `get_annotations`, written with
`write_predictions` and changed with `update_annotation`, as everywhere. See
[MCP and your own agents](mcp.md).

| Tool | What it does |
|---|---|
| `view_scene` | the scene from above, levelled and coloured by height, with its boxes numbered, and how the picture's pixels map to metres |
| `scene_box` | one click: at `[x, y, z]` in the file's frame, or at `[x, z]` read off `view_scene`'s picture; the box round the object there, saved as a suggestion with `save_as_prediction` |
| `fit_scene_box` | a box shrunk or grown to the points inside it |

```json
{"tool": "view_scene", "arguments": {"project": "Rooms", "image": "room.ply"}}
{"tool": "scene_box", "arguments": {"project": "Rooms", "image": "room.ply",
                                    "point": [1.0, 0.5, 0.5], "save_as_prediction": "crate"}}
{"tool": "fit_scene_box", "arguments": {"project": "Rooms", "image": "room.ply",
  "box3d": {"cx": 1.0, "cy": 0.5, "cz": 0.25, "length": 0.8, "width": 0.6, "height": 0.7, "yaw": 0}}}
```

A typical agent loop looks at `view_scene`, calls `scene_box` on each object
it can see, checks the result in a second `view_scene`, and leaves the boxes
as suggestions for a person to accept.
