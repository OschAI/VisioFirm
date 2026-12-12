# Annotating

The editor is one canvas, one toolbar and one class list, and it behaves the
same for images and — with the differences in [Video](video.md) — for video
frames. What it lets you draw is fixed by the project's
[setup type](../concepts.md#projects): a Bounding Box project has no polygon
tool, a Segmentation project has no rectangle tool, and a Classification
project has no drawing tools at all.

Open it by clicking an image in the grid. *Grid View* in the header takes you
back.

## Tools

The toolbar down the right of the canvas:

| Button | Does |
|---|---|
| Draw Rectangle | rectangle tool; in an Oriented Bounding Box project the rectangles carry a rotation |
| Draw Polygon | polygon tool, Segmentation projects only |
| One Click Annotation | click an object and a model outlines it — see [One-click annotation](#one-click-annotation) |
| Select Labels | selection tool: click to select, drag to move or resize |
| Undo Last Action | step back one state |
| Delete Selected Annotation | remove the selection |
| Duplicate Selected Annotation | copy the selection, offset from the original |
| Toggle Grid | snap-to-grid on and off |
| Reset View | fit the image to the canvas |
| Zoom In / Zoom Out | zoom in or out by 10% |
| Save Annotations | the same as *Approve* |
| Previous Image / Next Image | move through the list on the left |

The rectangle and polygon buttons hide themselves when the setup type cannot
use them, so the toolbar never offers geometry the project could not store.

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
another gets picked first, and hidden classes and proposals below the
confidence slider are skipped entirely — you cannot accidentally grab
something you cannot see.

A selected box shows eight handles: four corners and four edge midpoints.
Anything within 12 screen pixels of a handle grabs it; corners resize both
axes, edge handles resize one. For an oriented box the resize is done in the
box's own rotated frame, holding the opposite corner or edge still, so a
rotated box does not drift while you resize it. Dragging the body moves the
shape, and everything is clamped to the image.

Right-dragging does the same move or resize in *any* tool, which is what lets
you fix an existing shape without leaving the rectangle or polygon tool.

**Polygon points.** Drag a point to move it. With a polygon selected,
<kbd>Ctrl</kbd>+right-click on empty canvas inserts a new point into the edge
nearest the pointer (appending to the end if no edge is closer). There is no
point-removal shortcut; undo is the way back.

**Relabelling.** With an annotation selected, clicking a class in the list
changes that annotation's class instead of changing the drawing class.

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

## The class list

Classes live in the right-hand panel, each with the colour used to draw it.

- Click a class to make it the class for the next annotation you draw, or to
  relabel the current selection.
- The eye button beside each class hides and shows every annotation of that
  class. Hidden classes are also excluded from hit testing and from the
  "shown" count in the summary line, and selecting one deselects it.
- The search box filters the list by name, which is the only practical way to
  work with a project that has a hundred classes.

Colours are not stored: they are derived from the class name, so the same
label is the same colour on every page and in every project until you override
it in the style settings.

## Proposals and the confidence slider

Model output arrives as **predictions** (proposals), drawn dashed and with a
lighter fill than annotations a person drew. The **AI pre-annotation** menu
in the canvas's top-right corner controls them; its badge shows the current
threshold (`≥ 0.40`, or `hidden`) while it is closed:

- **Confidence threshold** — a slider, 0 to 1, default 0.40. Proposals scoring
  below it are hidden.
- **Hide Pred.** — sets the threshold to 1.01, which hides every proposal at
  once; the button becomes *Show Pred.* and restores the slider's last value.

The line above the canvas reads `AI: 12 predicted | 5 shown`, adding
`| 3 hidden by class` when the eye buttons are also hiding some.

The slider is not only a display filter. See [Saving](#saving-and-the-reviewed-state).

## One-click annotation

The *One Click Annotation* tool segments whatever you click. The click is
answered **by the server**, with SAM 2.1 tiny, on the same GPU the other
models use.

Picking the tool loads the model, which takes about half a second; the very
first use also downloads the 78 MB checkpoint into the weights folder. A click
then takes about 25 ms on an RTX 2080 Ti, and around a second on a CPU.

The model is kept in memory only while it is used. Every open editor tells the
server it is still there, and closing the tab releases it; the server drops
the model when the last editor has gone, when no editor has called in for 90
seconds, and when VisioFirm stops.

What it produces follows the setup type: a polygon (contour-traced from the
mask and simplified) in a Segmentation project, otherwise a rectangle — or an
oriented box with zero rotation — around the mask. The result takes the
currently selected class.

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

## Annotation style settings

*Annotation Style Settings* in the grid header opens a per-project style
editor, with a **Visual** tab and a **JSON** tab over the same document — edit
either, switch tabs, and the other reflects it.

| Setting | Default | Effect |
|---|---|---|
| Render Mode | `outline_fill` | outline only, fill only, or both |
| Stroke Width | 2 | line width in pixels, 1–24 |
| Fill Opacity | 0.16 | 0–1 |
| Selected Stroke Width | 3 | width while an annotation is selected |
| Selected Color | `#2563eb` | colour of the selection highlight |
| Preannotation Fill Opacity | 0.08 | fill for proposals, so they read as lighter |

Below that, a row per class overrides stroke colour, fill colour, width,
opacity and render mode, with a live preview. *Reset* restores the defaults for
every class. Values are clamped on the way in — an out-of-range width or
opacity falls back rather than being rejected.

*Save* writes the whole document to the project
(`PUT /api/v1/projects/{name}/style`), so it is shared by everyone working on
that project rather than being a personal preference. Proposals keep their
dashed stroke regardless of the per-class settings; that difference is how you
tell a model's guess from a person's work at a glance.

## Saving and the reviewed state

*Approve* (or <kbd>Ctrl</kbd>+<kbd>S</kbd>, or the save button) saves the
current image. Three things happen, in this order:

1. Proposals below the confidence slider are **dropped**. What is left — your
   own shapes plus the proposals you left visible — is promoted to ordinary
   annotations, losing its confidence.
2. The result is sent with `PUT .../images/{filename}/annotations`, which
   replaces *everything* on that image, including any prediction rows still
   stored for it.
3. The image is marked **reviewed**: the server records the time and your
   account id.

So the slider is the accept/reject control. Lowering it before approving
accepts more of the model's work; raising it, or pressing *Hide Pred.*,
rejects all of it. Nothing is left in an in-between state, because a frame
with unadjudicated proposals still sitting under an approved annotation set
would misreport how much of the project is done.

The thumbnail and grid card switch to *Annotated* as soon as the save returns.
An image with proposals but no save shows *Pre-Annotated*.

## Keyboard shortcuts

These apply only while the editor view is open, and are suppressed while the
focus is in a text field, so typing in the class search box never triggers a
tool.

| Keys | Does |
|---|---|
| <kbd>R</kbd> | rectangle tool (not in Segmentation projects) |
| <kbd>P</kbd> | polygon tool (Segmentation projects only) |
| <kbd>S</kbd> | selection tool |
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
| Right-drag | move or resize what is under the pointer, in any tool |
| <kbd>Ctrl</kbd>+right-click | with a polygon selected: insert a point into the nearest edge |
| <kbd>Alt</kbd>+drag | Oriented Bounding Box projects: rotate the selected box |

The *Shortcuts* panel on the canvas lists the same map inside the app. Three
of its entries do not match the handlers: duplicate is bound to
<kbd>Ctrl</kbd>+<kbd>D</kbd>, not <kbd>Alt</kbd>+<kbd>D</kbd>; "Add Point"
means <kbd>Ctrl</kbd>+**right**-click; and "Center Rect"
(<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+click) does nothing, because any click
holding <kbd>Shift</kbd> is taken as a pan before the drawing code sees it.

## Related

- [AI pre-annotation](pre-annotation.md) — let a model draw the first pass
- [Video](video.md) — the same editor over frames, plus tracking
- [Exporting](exporting.md) — getting the annotations out
