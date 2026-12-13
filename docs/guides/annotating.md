# Annotating

The editor is one canvas, one toolbar and one class list, and it behaves the
same for images and — with the differences in [Video](video.md) — for video
frames. What it lets you draw is fixed by the project's
[setup type](../concepts.md#projects): a Bounding Box or Oriented Bounding Box
project draws rectangles, a Segmentation project polygons (by hand or with
one-click SAM), a 3D Bounding Box project 3D boxes, and a Classification
project has no drawing tools at all.

Open it by clicking an image in the image browser, or with *Annotate*.
*Grid* above the strip of images on the left takes you back.

## The image browser

The project page opens on the image browser: a grid (or a list) of every image
in the project, with a toolbar above it.

- **Status filter.** *All*, *Annotated* (annotated or reviewed), *To review* (only
  predictions) and *Not annotated*, each with its count.
- **Search** narrows the list to filenames containing the text; the sort menu
  orders by upload date or name, either way.
- **Select all** ticks every image matching the current filter (up to
  10,000 at a time), for *Download* or *Delete*. *Export* exports the
  selection, or the whole project when nothing is ticked.
- *Import*, *Pre-annotate*, *Accept predictions*, the display settings and
  *Annotate* sit on the same toolbar.

The browser reads the project a page at a time and only draws the cells on
screen, with 256 px thumbnails rather than the originals, so a project of a
million images opens and scrolls like one of ten. In the editor the strip on
the left works the same way; <kbd>←</kbd> / <kbd>→</kbd> walk the filtered,
sorted list, and *Go to file* jumps to an image by name.

## Tools

The tool rail at the top right of the canvas, the same in the image and the
video editor:

| Button | Does |
|---|---|
| Draw Rectangle | rectangle tool, Bounding Box and Oriented Bounding Box projects; in the latter the rectangles carry a rotation |
| Draw Polygon | polygon tool, Segmentation projects |
| One Click Annotation | Segmentation and 3D projects: click an object and a model outlines it — see [One-click annotation](#one-click-annotation) |
| Select Labels | selection tool: click to select, drag to move or resize |
| Undo Last Action | step back one state |
| Delete Selected Annotation | remove the selection |
| Duplicate Selected Annotation | copy the selection, offset from the original |
| Toggle Grid | snap-to-grid on and off |
| Reset View | fit the image to the canvas |
| Zoom In / Zoom Out | zoom in or out by 10% |
| Save Annotations | the same as *Approve* |
| Previous Image / Next Image | move through the filtered list |

Only the drawing tools of the project's setup type are on the rail, so it
never offers geometry the project could not store:

| Setup type | Drawing tools |
|---|---|
| Bounding Box, Oriented Bounding Box | rectangle |
| Segmentation | polygon, one-click |
| 3D Bounding Box | 3D box, one-click 3D box |
| Classification | none |

The selection, undo, delete, duplicate and grid tools are there whenever there
are shapes to edit.

## Drawing

**Rectangles.** Drag. The box is clamped to the image while you draw, and a
drag smaller than 5 px in either direction is discarded rather than left as a
sliver.

**Polygons.** Click to place each point. Clicking within 10 screen pixels of
the first point closes the ring; so does <kbd>Escape</kbd>, once there are
more than two points. A polygon that is never closed is discarded.

**Oriented boxes.** Draw as a rectangle first, then rotate:

- drag the round handle that sits just above the top edge of the selected box,
- or hold <kbd>R</kbd> and move the mouse — the box tracks the pointer and
  stops rotating when you release the key,
- or hold <kbd>Alt</kbd> and drag with the rectangle tool while a box is
  selected.

Rotation is about the box centre, which is also how the exporters compute the
four corners, so what you see is what is written out.

New annotations take the class currently selected in the class list.

## Selecting, moving, editing

With the selection tool, click an annotation to select it. The hit test runs
from the most recently added annotation backwards, so a shape drawn on top of
another gets picked first, and hidden classes and proposals the predictions
filter hides are skipped entirely — you cannot accidentally grab
something you cannot see.

A selected box shows eight handles: four corners and four edge midpoints.
Anything within 12 screen pixels of a handle grabs it; corners resize both
axes, edge handles resize one. For an oriented box the resize is done in the
box's own rotated frame, holding the opposite corner or edge still, so a
rotated box does not drift while you resize it. Dragging the body moves the
shape, and everything is clamped to the image.

**Polygon points.** Drag a point to move it. With a polygon selected,
<kbd>Ctrl</kbd>+click on empty canvas inserts a new point into the edge
nearest the pointer (appending to the end if no edge is closer). There is no
point-removal shortcut; undo is the way back.

**Relabelling.** With an annotation selected, clicking a label (or pressing its
number) changes that annotation's label instead of changing the drawing label.

## Deleting and undo

<kbd>Delete</kbd> removes the selection; so does the delete button. Undo keeps
up to 50 states **per image**, pushed before each mutating action, and is
discarded when the page reloads — it is an editing convenience, not a history
of the project.

## Copy and paste

<kbd>Ctrl</kbd>+<kbd>C</kbd> writes the selected annotation to the *system*
clipboard as JSON, together with the current image's resolution.
<kbd>Ctrl</kbd>+<kbd>V</kbd> reads it back, rescales it to the resolution of
the image you are now on and offsets it by 10 px. Going through the real
clipboard rather than an in-page buffer is what makes paste work across
images, tabs and projects; the rescale is what stops a box copied from a 4K
frame landing a quarter of the way across a 1080p one.

<kbd>Ctrl</kbd>+<kbd>D</kbd> duplicates in place instead, offsetting the copy
by 30% of its own position and clamping it back inside the image.

## Zoom, pan and the grid

The wheel zooms about the pointer by 10% a notch;
<kbd>Alt</kbd>+wheel zooms by 1% for fine work. <kbd>Shift</kbd>+drag pans.
<kbd>Space</kbd> or *Reset View* fits the image again. Zoom is bounded: the
floor is half the fit-to-window zoom (recomputed whenever the canvas is
resized) and the ceiling is 20×.

<kbd>G</kbd> or the grid button toggles a 5-pixel grid, drawn in image
coordinates. It is a snap, not just a guide: while it is on, every point you
place or drag is rounded to the nearest 5 px. That matters most when several
annotators are boxing the same kind of object and you want their edges to
agree.

## Labels

The project's labels are buttons in the bar under the canvas, each with a
solid band in the colour used to draw it; the picked label is filled with its
colour.

- Click a label, or press its number (<kbd>1</kbd>–<kbd>9</kbd> for the first
  nine), to make it the label for the next annotation you draw, or to relabel
  the current selection. In a Classification project it toggles the image's
  label.
- The eye button on each label hides and shows every annotation with that
  label. Hidden labels are also excluded from hit testing, and selecting one
  deselects it.
- *Search labels* filters the bar by name; <kbd>Enter</kbd> picks the first
  match and <kbd>Escape</kbd> clears the search. That is the practical way to
  work with a project that has a hundred labels.

A class's colour comes from the project's annotation layout, or else from a
fixed palette by its position in the class list, so it is the same in the
image editor, the video editor and the settings pages. Change it in
[project settings](settings.md#project-settings).

## Predictions and the predictions filter

Model and assistant output arrives as **predictions** (proposals), drawn dashed
and with a lighter fill than annotations a person drew. The button in the
header above the canvas says how many are shown on this image
(`5 of 12 predictions`) and opens the filter:

- **Show predictions** hides or shows all of them at once.
- **Minimum confidence** — a slider, 0 to 1, default 0.40. Predictions scoring
  below it are hidden.
- **Source** — *Model* (a pre-annotation run) and *Assistant* (written by an
  agent), each with its count on this image. Shown when the image has both.
- **Class** — one entry per predicted class, with its count.

The filter is not only a display filter. See
[Saving](#saving-and-the-reviewed-state).

## One-click annotation

The *One Click Annotation* tool segments whatever you click. The click is
answered **by the server**, with SAM 2.1 tiny, on the same GPU the other
models use.

Picking the tool loads the model, which takes about half a second; the very
first use also downloads the 78 MB checkpoint into the Hugging Face cache. A click
then takes about 25 ms on an RTX 2080 Ti, and around a second on a CPU.

The model is kept in memory only while it is used. Every open editor tells the
server it is still there, and closing the tab releases it; the server drops
the model when the last editor has gone, when no editor has called in for 90
seconds, and when VisioFirm stops.

In a Segmentation project it produces a polygon, contour-traced from the
mask and simplified. The result takes the currently selected class.

In a 3D project the click becomes a 3D box, fitted to the depth inside the
mask. Click the middle of the object: a click on a part (a window, a wheel)
can return just that part. See
[3D bounding boxes](three-d.md#drawing-one).

One-click needs the model stack (`pip install "visiofirm[inference]"`), like
[pre-annotation](pre-annotation.md), which runs over a whole project at once.

### EfficientSAM3

EfficientSAM3, a distilled SAM3, is available as a second segmenter for
pre-annotation (`"segmenter": "efficientsam3"`). It is not the default: on 80
COCO objects its point-and-box checkpoint gave a mask overlapping the truth by
more than 0.7 for 39% of single clicks and 66% of boxes, against 57% and 86%
for SAM 2.1 tiny, and it needs a 1.6 GB checkpoint and 2.4 GB of GPU memory.

It has no PyPI release, and PyPI refuses packages that depend on a git URL,
so it cannot come with `visiofirm` itself. Install it next to it:

```bash
pip install "git+https://github.com/SimonZeng7108/efficientsam3.git" einops
```

(`einops` is imported by its model code but missing from its requirements.)
Its weights are under Meta's SAM License, which allows commercial use with
restrictions (trade controls; no military, weapons or ITAR uses).

## Display settings

Two layers decide how a shape is drawn:

- The project's **annotation layout**, under the gear button (project
  settings): each class's colour, line width, fill opacity and render mode.
  It is shared by everyone working on the project.
- Your **display preferences**, under *Display* above the image: opacity and
  line thickness for annotations and for predictions, the outline that marks
  a prediction (dashed, dotted or solid), labels, confidence, crosshair and
  dimming. They scale the project's layout for you alone, are saved to your
  account, and take effect at once.

*All display settings* in that menu opens the full list, including handle
size, the zoom an image opens at, autosave and delete confirmation. See
[Settings](settings.md).

## Saving and the reviewed state

*Approve* (or <kbd>Ctrl</kbd>+<kbd>S</kbd>, or the save button) saves the
current image. Three things happen, in this order:

1. Predictions the predictions filter hides are **dropped**. What is left —
   your own shapes plus the predictions you left visible — is promoted to
   ordinary annotations, losing its confidence.
2. The result is sent with `PUT .../images/{filename}/annotations`, which
   replaces *everything* on that image, including any prediction rows still
   stored for it.
3. The image is marked **reviewed**: the server records the time and your
   account id.

So the filter is the accept/reject control. Lowering the confidence before
approving accepts more of the model's work; unticking a class or a source
rejects those predictions, and turning *Show predictions* off rejects all of
them. Nothing is left in an in-between state, because a frame
with unadjudicated proposals still sitting under an approved annotation set
would misreport how much of the project is done.

The image's status in the browser switches to *Annotated* as soon as the save
returns. An image with predictions but no save shows *To review*.

## Keyboard shortcuts

These apply only while the editor view is open, and are suppressed while the
focus is in a text field, so typing in the label search box never triggers a
tool.

| Keys | Does |
|---|---|
| <kbd>R</kbd> | rectangle tool (Bounding Box and Oriented Bounding Box projects) |
| <kbd>P</kbd> | polygon tool (Segmentation projects) |
| <kbd>S</kbd> | selection tool |
| <kbd>1</kbd>–<kbd>9</kbd> | pick a label |
| <kbd>R</kbd> held, with a box selected | Oriented Bounding Box projects: rotate the box with the mouse |
| <kbd>G</kbd> | grid snap on/off |
| <kbd>Space</kbd> | reset the view |
| <kbd>Delete</kbd> | delete the selected annotation |
| <kbd>Escape</kbd> | close the polygon being drawn |
| <kbd>Ctrl</kbd>+<kbd>A</kbd> | deselect |
| <kbd>Ctrl</kbd>+<kbd>C</kbd> | copy the selection to the clipboard |
| <kbd>Ctrl</kbd>+<kbd>V</kbd> | paste, rescaled to this image |
| <kbd>Ctrl</kbd>+<kbd>D</kbd> | duplicate the selection |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd> | undo |
| <kbd>Ctrl</kbd>+<kbd>S</kbd> | approve and save |
| <kbd>←</kbd> / <kbd>→</kbd> | previous / next image |
| <kbd>Ctrl</kbd>+arrow | nudge the selection by one screen pixel |

A nudge moves by `1 / zoom` image pixels, so it is always one pixel on screen:
zoomed in to 8×, four nudges move the box half an image pixel.

Mouse:

| Action | Does |
|---|---|
| <kbd>Shift</kbd>+drag | pan |
| Wheel | zoom 10% about the pointer |
| <kbd>Alt</kbd>+wheel | zoom 1% about the pointer |
| <kbd>Ctrl</kbd>+click | with a polygon selected: insert a point into the nearest edge |
| <kbd>Alt</kbd>+drag | Oriented Bounding Box projects: rotate the selected box |

The right mouse button does nothing on the canvas; every action is on the left
button, a key, or the tool rail.

*Shortcuts* in the header above the canvas lists the same map inside the app,
with the entries for the project's setup type.

## Related

- [AI pre-annotation](pre-annotation.md) — let a model draw the first pass
- [Video](video.md) — the same editor over frames, plus tracking
- [Exporting](exporting.md) — getting the annotations out
