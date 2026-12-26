# Annotating

The editor is one canvas, one toolbar and one class list, and it behaves the
same for images and — with the differences in [Video](video.md) — for video
frames. What it lets you draw is fixed by the project's
[setup type](../concepts.md#projects): a Bounding Box or Oriented Bounding Box
project draws rectangles, a Segmentation project polygons (by hand or with
one-click SAM), a 3D Bounding Box project 3D boxes, and a Classification
project has no drawing tools at all.

Open it by clicking an image in the image browser, or with *Annotate*.
*Grid* above the strip of images on the left takes you back, and so does your
browser's Back.

## The image browser

The project page opens on the image browser: a grid (or a list) of every image
in the project, with a toolbar above it.

- **Status filter.** *All*, *Annotated* (annotated or reviewed), *With suggestions* (only
  suggestions) and *Not annotated*, each with its count.
- **Search** narrows the list to filenames containing the text; the sort menu
  orders by upload date or name, either way.
- **Select all** ticks every image matching the current filter (up to
  10,000 at a time), for *Download* or *Delete*. *Export* exports the
  selection, or the whole project when nothing is ticked.
- *Import*, *Pre-annotate*, *Accept suggestions*, the display settings and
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
| Keypoints | keypoints tool, Keypoints tasks: click each joint in skeleton order ([guide](keypoints.md)) |
| Draw Polyline | polyline tool: an open line of two or more points ([guide](keypoints.md)) |
| Place Point | point tool: one click marks one location ([guide](keypoints.md)) |
| One Click Annotation | Segmentation and 3D projects: click an object and a model outlines it — see [One-click annotation](#one-click-annotation) |
| Select | selection tool: click to select, drag to move or resize; drag empty ground to move the picture |
| Undo Last Action | step back one state, or one point of the shape being drawn |
| Delete Selected Annotation | remove the selected point, or the selection |
| Duplicate Selected Annotation | copy the selection, offset from the original |
| Toggle Grid | snap-to-grid on and off |
| Reset View | fit the image to the canvas |
| Zoom In / Zoom Out | zoom in or out by 10% |
| Save | store the work as it stands; suggestions stay suggestions — see [Saving](#saving-and-approving) |
| Previous Image / Next Image | move through the filtered list |

Only the drawing tools of the project's setup type are on the rail, so it
never offers geometry the project could not store:

| Setup type | Drawing tools |
|---|---|
| Bounding Box, Oriented Bounding Box | rectangle |
| Segmentation | polygon, one-click |
| Keypoints | keypoints |
| Polyline | polyline |
| Point | point |
| 3D Bounding Box | 3D box, one-click 3D box |
| Classification | none |

The selection, undo, delete, duplicate and grid tools are there whenever there
are shapes to edit.

## Drawing

**Rectangles.** Drag. The box is clamped to the image while you draw, and a
drag smaller than 5 px in either direction is discarded rather than left as a
sliver.

**Polygons.** Click to place each point. Clicking within 10 screen pixels of
the first point closes the ring; so does <kbd>Enter</kbd>, once there are
more than two points.

**A shape half drawn**, a polygon, a polyline or a pose:

| Key | Does |
|---|---|
| <kbd>Enter</kbd> | finishes it |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd> or <kbd>Backspace</kbd> | takes its last point back |
| <kbd>Esc</kbd> | drops it; <kbd>Ctrl</kbd>+<kbd>Z</kbd> brings it back, until your next edit |

It is not saved before it is finished: going to another image drops it, and a
note says so.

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
another gets picked first, and hidden classes and suggestions the filter
hides are skipped entirely — you cannot accidentally grab
something you cannot see.

A selected box shows eight handles: four corners and four edge midpoints.
Anything within 12 screen pixels of a handle grabs it; corners resize both
axes, edge handles resize one. For an oriented box the resize is done in the
box's own rotated frame, holding the opposite corner or edge still, so a
rotated box does not drift while you resize it. Dragging the body moves the
shape, and everything is clamped to the image.

The handles of the selected shape work with a drawing tool in hand too: a drag on
one edits the shape. A click there, or a drag anywhere else, draws.

**Polygon points.** Drag a point to move it. With a polygon selected,
<kbd>Ctrl</kbd>+click on empty canvas inserts a new point into the edge
nearest the pointer (appending to the end if no edge is closer). Click a point
and press <kbd>Delete</kbd> to remove it, or <kbd>Alt</kbd>+click it. A polygon
keeps three points and a polyline two: after that, <kbd>Delete</kbd> removes the
shape. A joint of a pose becomes *not labelled*.

**Another class.** With an annotation selected, clicking a class (or pressing its
number) gives it that class, and the class in hand for drawing stays. An
annotation is also selected as you draw it, so it can be adjusted or deleted at
once; a class picked right after that is for the next one. Select the annotation
to change its class.

**Attributes.** The selected object is described in the **Objects** pane of the
right panel: the class's attributes, and for a pose its joints. The panel stands
open in a project with something to fill in there, and stays as you leave it. A checkbox with a
hotkey toggles with <kbd>Alt</kbd>+its digit; a required attribute blocks
**Approve** until filled. See [Attributes](attributes.md).

## The list of objects

The **Objects** pane, the first button of the right panel's rail, lists every
object on the image with its class and colour.

- Click one, or go to it with <kbd>↑</kbd> <kbd>↓</kbd> <kbd>Home</kbd>
  <kbd>End</kbd> and press <kbd>Enter</kbd>, to select it. One that is out of
  view is brought into it.
- The **eye** hides one object, as when it covers another. It is saved and
  approved with the others all the same.
- The **lock** keeps one from being selected, and so from being moved or
  deleted by mistake.

What you hide or lock is so in this page only, until you load it again: nobody
else sees it. Suggestions are listed too, with their confidence, as the
[filter](#the-filter) shows them.

## Deleting and undo

<kbd>Delete</kbd> removes the selection, or the one point of it that is selected;
so does the delete button. Undo keeps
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
<kbd>Alt</kbd>+wheel zooms by 1% for fine work. To move the picture,
drag empty ground with the selection tool, or hold <kbd>Space</kbd> or
<kbd>Shift</kbd> and drag with any tool. A tap on <kbd>Space</kbd> or *Reset View* fits the image again. Zoom is bounded: the
floor is half the fit-to-window zoom (recomputed whenever the canvas is
resized) and the ceiling is 20×.

<kbd>G</kbd> or the grid button toggles a 5-pixel grid, drawn in image
coordinates. It is a snap, not just a guide: while it is on, every point you
place or drag is rounded to the nearest 5 px. That matters most when several
annotators are boxing the same kind of object and you want their edges to
agree.

## Classes

The project's classes are buttons in the bar under the canvas, each with a
solid band in the colour used to draw it; the picked class is filled with its
colour.

- Click a class, or press its number (<kbd>1</kbd>–<kbd>9</kbd> for the first
  nine), to draw the next annotation with it, or to give it to the selected
  one. In a Classification project it turns the image's class on and off.
- The eye button on each class hides and shows every annotation of it. Hidden
  classes are also excluded from hit testing, and hiding the class of the
  selected annotation deselects it.
- *Search classes* filters the bar by name; <kbd>Enter</kbd> picks the first
  match and <kbd>Escape</kbd> clears the search. That is the practical way to
  work with a project that has a hundred classes.

A class's colour comes from the project's annotation layout, or else from a
fixed palette by its position in the class list, so it is the same in the
image editor, the video editor and the settings pages. Change it in
[project settings](settings.md#project-settings).

## Suggestions

What a model or the assistant proposes arrives as **suggestions**, drawn dashed
and with a lighter fill than annotations a person drew. They stay suggestions
until someone accepts them.

### One at a time

Select a suggestion and press *Accept* or *Reject* above the canvas, or
<kbd>Y</kbd> or <kbd>N</kbd>. The others are left alone, and one undo takes the
decision back. <kbd>U</kbd> selects the next one, so a whole image is decided
from the keyboard; accept one, press a class, and it is corrected too. On a
label map the two act on the suggested mask of the class in hand, and in a
Classification project on the class suggested for the image. The keys can be
[changed](settings.md#keyboard-shortcuts).

### The filter

The button in the header above the canvas says how many are shown on this image
(`5 of 12 suggestions`) and opens the filter:

- **Show suggestions** hides or shows all of them at once.
- **Minimum confidence** — a slider, 0 to 1, default 0.40. Suggestions scoring
  below it are hidden.
- **Source** — *Model* (a pre-annotation run) and *Assistant* (written by an
  agent), each with its count on this image. Shown when the image has both.
- **Class** — one entry per suggested class, with its count.

The filter is not only a display filter. See
[Approving](#saving-and-approving).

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
  line thickness for annotations and for suggestions, the outline that marks
  a suggestion (dashed, dotted or solid), class names, confidence, crosshair and
  dimming. They scale the project's layout for you alone, are saved to your
  account, and take effect at once.

*All display settings* in that menu opens the full list, including handle
size, the zoom an image opens at, autosave and delete confirmation. See
[Settings](settings.md).

## Saving and approving

**Your edits save themselves**: as a draft, about a second after the last one, and
when you leave the image or the page. It is the *Save* below, pressed for you. A
draft approves and submits nothing, undo still goes back past it, and those of
one sitting are one line in the image's history. An image that you left before
its save came through has a dot in the strip. The [video editor](video.md) saves
the frames you edit in the same way.

What is finished waits for your own *Save*, so that a nudge while you look at it
changes nothing: an image or a frame that is approved, and
[your own pass](multiple-annotators.md) once you submitted it. So does a pass with
suggestions you have not decided on, which a draft has no room for. The save chip
and the dot in the strip show those edits, and the page asks before you leave with
them. You can turn all of it off: *Autosave*, in your [settings](settings.md).

*Save* (<kbd>Ctrl</kbd>+<kbd>S</kbd>, or the save button of the tools) stores
the work as it stands. Suggestions you have not decided on stay suggestions, and
the image stays open. It means the same for a video.

*Approve* (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>) says the image is done.
Three things happen, in this order:

1. Suggestions the filter hides are **dropped**. What is left — your own shapes
   plus the suggestions you left visible — becomes ordinary annotations, losing
   its confidence.
2. The result is sent with `PUT .../images/{filename}/annotations`, which
   replaces *everything* on that image, including any suggestion still
   stored for it.
3. The image is marked **reviewed**: the server records the time and your
   account id.

So the filter decides on all that you did not decide on yourself. Lowering the
confidence before approving accepts more of the model's work; unticking a class
or a source rejects those suggestions, and turning *Show suggestions* off rejects
all of them. Nothing is left in an in-between state, because an image with
undecided suggestions still under an approved annotation would misreport how much
of the project is done.

The image's status in the browser is *Annotated* as soon as it has a saved object, or is
approved. An image with suggestions only shows *With suggestions*.

### The save chip

The chip beside *Approve* always says where the image in view stands:

| The chip says | Meaning |
|---|---|
| *Saved* | nothing to save |
| *3 unsaved edits* | edits since the last save; an undo takes one back |
| *Saving…* | a save is on its way |
| *Saved · 4 s ago* | the last save went through, a moment ago (*Draft saved* for a draft) |
| *Offline · will retry · 2 queued* | the server could not be reached; the saves wait and are sent again, a little later each time and as soon as the browser is back online |
| *No answer · will retry · 1 queued* | the server has taken the save and said nothing for half a minute; it is looked up whether it was stored, and sent again if not |
| *Server disk full · will retry · 1 queued* | the server has no disk space left for the save; it is sent again in the same way, so keep the page open until there is room |
| *Not saved · will retry · 1 queued* | the server was reached, and could not take the save now; it is sent again in the same way |
| *Not saved · Retry* | the server refused the save; a click sends it again |

A click on the chip lists the image's last saves in this session: when, what
(*Approved, 14 objects*, *Draft, label map*) and whether it went through. A
refused save also leaves a note in the activity tray, bottom right, with the
server's reason, a *Retry* and the incident or request id to quote to your
administrator. Nothing is lost while a save waits or fails: the edits stay in
the page, and leaving it with any of them (closing the tab, or following a link in
VisioFirm) asks first. The chip also speaks of the answers to the image's or the video's
fields, and of the events and segments on its timeline: they are saved by
themselves, apart from the shapes, and kept in the same way.

In a project that you may only look at, there is no chip, and no tool that
edits: you open, zoom, play and select, in pictures, videos and 3D.

If someone else saved the image after you opened it (a colleague, the
assistant, a pre-annotation run), your save is refused rather than written
over theirs: the editor reads the image with its `ETag` and saves with
`If-Match`. The note offers **Compare & merge**, which makes one of what you
both did, for you to check, and **Overwrite**, which saves your
copy as it is. If the image is changed once more before you answer, you are
asked again.

What a merge does, on an image, a frame of a video and a label map (there
pixel by pixel):

- What you left alone is as they have it, whether they moved it, gave it another
  class, accepted, rejected or deleted it; what they added is there.
- What they left alone is as you have it, whatever you did.
- Where you both changed the same thing, each otherwise, what each of you has is
  there, and a save keeps it, until you answer the note: **Keep theirs** or
  **Keep mine**. An image has one class and a pixel of a label map one, so there
  theirs shows until you say otherwise. The note can be answered later as well,
  once you saved, or came back to the item.
- Where objects of one class lie close together, it cannot always be told which
  of theirs was which. Then all of theirs stay, and the note says so.

The note after the merge also says how many objects are gone since they deleted
them.

In a very crowded image a merge can leave out an object, where one of you moved
a box exactly to where another one was: what is saved does not tell the two
apart. In a stress test of 60,000 merges of crowded images, with many edits on
both sides, it happened in 28. So where objects lie close together, look over
the crowded part, and compare the number of objects with what
you expect. Undo takes the merge back; after another save, the image's history has
the saves before it.

One undo takes the whole merge back, and your next save is then refused as
before, so that it does not go over their work. When you come back to an image
that somebody else saved meanwhile, undo starts anew, and a note says so.

Drafts go through the chip too: those made for you, a 3D box you changed, and each
brush stroke on a label map.

## Keyboard shortcuts

Every tool, every move through the images and every edit has a key, or can be
given one. They apply while the editor is open and stop while you type in a
field, so a comment or a class search never picks a tool.

- **<kbd>?</kbd>** opens the *Shortcuts* card, with what works on this
  project's tasks.
- **<kbd>Ctrl</kbd>+<kbd>K</kbd>** (<kbd>Cmd</kbd>+<kbd>K</kbd> on a Mac) opens
  the [command palette](#command-palette), which finds an action or a class by
  name, with or without a key.
- The tools' tooltips, the card and the palette show your own keys once you
  [change them](settings.md#keyboard-shortcuts).

On a Mac, <kbd>Cmd</kbd> does what <kbd>Ctrl</kbd> does here.

### Classes

<kbd>1</kbd>–<kbd>9</kbd> pick the first nine classes of the task, by their
place in the list. A class can have a key of its own as well, a letter or
<kbd>1</kbd>–<kbd>9</kbd>, alone or with <kbd>Shift</kbd>: set it under
[Tasks & fields](fields-columns.md#class-keys), and everyone on the project
gets it. The key is written on the class in the class bar. With an object
selected, picking a class gives it that class.

### Other keyboard layouts

Letters and symbols are matched by the character you type, so
<kbd>Z</kbd> is where your own layout has it. Digits are matched by the key
itself: on AZERTY, where they need <kbd>Shift</kbd>, the <kbd>1</kbd> key still
picks the first class, and <kbd>Shift</kbd> with it is still
<kbd>Shift</kbd>+<kbd>1</kbd>. On a layout without Latin letters (Cyrillic,
Greek), a letter is the key that carries it on a QWERTY keyboard.
<kbd>AltGr</kbd> types its character and is never taken for
<kbd>Ctrl</kbd>+<kbd>Alt</kbd>.

A symbol that shares a key with a digit is therefore out of reach, because that
key always means the digit:

| Layout | Out of reach | What it did |
|---|---|---|
| French AZERTY | <kbd>-</kbd>, on the <kbd>6</kbd> key | zoom out |
| German, Spanish, Italian, Nordic | <kbd>/</kbd>, <kbd>Shift</kbd>+<kbd>7</kbd> | search the classes |

Give the action another key under
[Settings > Keyboard shortcuts](settings.md#keyboard-shortcuts), or run it from
the command palette.

### Command palette

<kbd>Ctrl</kbd>+<kbd>K</kbd> lists every action of the editor and every class.
Type a few letters of the name, in order (`trlg` finds *traffic light*), move
with the arrows, press <kbd>Enter</kbd>. Each line shows its key, and an action
that cannot run now says why. An action whose key is held down, such as
marking a video segment, lasts until you press <kbd>Enter</kbd>. Over the image
browser it lists what the bars there do: import, export, share, filter.

### Attribute mode

<kbd>A</kbd> starts it: the view goes to the first object, and a bar over the
canvas lists its attributes, each with a digit.

| Keys | Does |
|---|---|
| <kbd>Tab</kbd> / <kbd>Shift</kbd>+<kbd>Tab</kbd> | next / previous object |
| <kbd>1</kbd>–<kbd>9</kbd> | set the attribute with that digit |
| <kbd>Esc</kbd> | drop the shape being drawn, then back from a choice, then out of the mode |

A yes or no turns at once. A choice, several choices or a rating then asks for
the digit of the value. A text, a number or a date moves the focus to the form:
type it, and <kbd>Enter</kbd> comes back. An attribute's digit is its own
`hotkey` when it has one, and the next free digit otherwise.

The mode stays on from image to image. In the video editor it stays on the
same track from frame to frame. Leaving it puts the view back. It goes through
the objects you can edit: suggestions are skipped until they are accepted, and it
is not available on another person's annotation.

### History

<kbd>Shift</kbd>+<kbd>H</kbd>, or the clock in the side panel, opens the
**History** pane of the image.

- **Edits** are the undo steps since you opened the image, newest first, up to
  the last 50. Click one to go to that state. What you undid stays in the list,
  and a click does it again, until a new edit takes its place.
- **Saves** are every draft, submission, approval and send-back of the image,
  and every change made to it from elsewhere: suggestions accepted in bulk or
  by an assistant, objects edited, given another class or deleted through the API, a
  class merged or deleted, an import, a merged branch, an assistant's session
  undone. Each says who and when. Where
  [several people](multiple-annotators.md) annotate the image, a click opens
  that annotation in its tab. In blind mode a pass you may not see yet is
  listed without its content. New suggestions are not a save, and a change of
  the schema (a class renamed, an attribute removed) is in the
  [schema versions](fields-columns.md#editing-the-schema-on-settings-tasks-fields). Saves made before 2.0 were
  not recorded.

The video editor has undo and redo per frame, and no list of saves.

### The labelling guide

**Guide** in the header, or <kbd>Shift</kbd>+<kbd>G</kbd>, opens the project's
labelling guide. It opens by itself the first time you open an image of the
project, and again each time the guide changes, until you press *I have read
it*. *Later*, or <kbd>Esc</kbd>, puts it off to the next visit; a dot on the
button says it is still unread. Headings (`#`), lists (`-`), `**bold**` and
`` `code` `` are formatted.

### All shortcuts

These are the defaults. *None* means the action is in the palette and can be
given a key.

#### General

| Action | Keys | Where |
|---|---|---|
| Command palette | `Ctrl+K` | images, video |
| Keyboard shortcuts | `?` | images, video |
| Labelling guide | `Shift+G` | images, video |
| Save | `Ctrl+S` | images |
| Approve the image | `Ctrl+Shift+S` | images |
| Save | `Ctrl+S` | video |
| Search the classes | `/` | images, video |
| Pick a class | `1–9` | images, video |
| Switch task | `Alt+1–9` | images |

#### Navigate

| Action | Keys | Where |
|---|---|---|
| Previous image | `Left` | images |
| Next image | `Right` | images |
| Back to the image grid | none | images |
| Play / pause | `Space` | video |
| Previous frame | `Left` | video |
| Next frame | `Right` | video |
| Previous keyframe | `Shift+Left` | video |
| Next keyframe | `Shift+Right` | video |
| First frame | `Home` | video |
| Last frame | `End` | video |
| Loop | `L` | video |
| Previous video | none | video |
| Next video | none | video |

#### Keypoints

| Action | Keys | Where |
|---|---|---|
| Place the next point as occluded | `O` | images, video: keypoints |
| Skip the next point (not labelled) | `N` | images, video: keypoints |
| Next point | `Tab` | images, video: keypoints |
| Finish the pose | `Enter` | images, video: keypoints |

#### Timeline

| Action | Keys | Where |
|---|---|---|
| Mark a segment: hold from start to end | `S` | video: segment |
| Mark an event at this frame | `M` | video: event |
| Previous event or segment | `[` | video: event, segment |
| Next event or segment | `]` | video: event, segment |
| Range starts here | `I` | video |
| Range ends here | `O` | video |
| Clear the range | none | video |
| Select a range on the timeline | `Shift+Drag` | video |
| Track through the range | `T` | video |
| Make the selected tracked object a keyframe | `K` | video |
| Zoom the timeline in | `+`, `=` | video |
| Zoom the timeline out | `-` | video |
| Zoom the timeline | `Ctrl+Scroll` | video |

#### Edit

| Action | Keys | Where |
|---|---|---|
| Undo | `Ctrl+Z` | images, video |
| Redo | `Ctrl+Y`, `Ctrl+Shift+Z` | images, video |
| History of this image | `Shift+H` | images |
| Delete selected | `Delete`, `Backspace` | images, video |
| Duplicate selected | `Ctrl+D` | images, video |
| Copy selected | `Ctrl+C` | images, video |
| Paste | `Ctrl+V` | images, video |
| Deselect | `Ctrl+A` | images, video |
| Attribute mode: Tab through objects, digits set values | `A` | images, video |
| Set an attribute of the selected object | `Alt+1–9` | images, video |
| Set an item field | `Shift+1–9` | images, video |
| Nudge left | `Ctrl+Left` | images |
| Nudge right | `Ctrl+Right` | images |
| Nudge up | `Ctrl+Up` | images |
| Nudge down | `Ctrl+Down` | images |
| Rotate the selected box: hold and move | `R` | images: rotated box, text region |
| Add a point to the selected shape | `Ctrl+Click` | images: polygon, polyline, text region |
| Delete a point of the selected shape | `Alt+Click` | images: polygon, polyline, keypoints, text region |
| Close the polygon | `Enter` | images, video: polygon, semantic mask, text region |
| Finish the polyline | `Enter` | images: polyline |
| Take back the last point of the shape being drawn | `Backspace` | images, video: polygon, polyline, keypoints, semantic mask, text region |
| Drop the shape being drawn | `Esc` | images, video: polygon, polyline, keypoints, semantic mask, text region |

#### Suggestions

| Action | Keys | Where |
|---|---|---|
| Accept the selected suggestion | `Y` | images |
| Reject the selected suggestion | `N` | images |
| Select the next suggestion | `U` | images |

#### Tools

| Action | Keys | Where |
|---|---|---|
| Select | `S` | images, video |
| Rectangle | `R` | images, video: box, rotated box |
| Text box | `T`, `R` | images: text region |
| Polygon | `P` | images, video: polygon, semantic mask, text region |
| One-click (SAM) | `M` | images: polygon, semantic mask, 3d box |
| Keypoints | `K` | images: keypoints |
| Keypoints | none | video: keypoints |
| Polyline | `L` | images: polyline |
| Point | `T` | images: point |
| Reading order | `O` | images: text region |
| Brush | `B` | images: semantic mask |
| Eraser (the picked class only) | `E` | images: semantic mask |
| Fill an area | `F` | images: semantic mask |
| Smaller brush | `[` | images: semantic mask |
| Larger brush | `]` | images: semantic mask |
| Brush size | `Ctrl+Scroll` | images: semantic mask |
| 3D box | `B` | images: 3d box |

#### Text

| Action | Keys | Where |
|---|---|---|
| Read the selected line earlier | `Alt+Up` | images: text region |
| Read the selected line later | `Alt+Down` | images: text region |
| Next line, in the text list | `Enter` | images: text region |

#### 3D

| Action | Keys | Where |
|---|---|---|
| Raise the 3D box | `Ctrl+Shift+Up` | images: 3d box |
| Lower the 3D box | `Ctrl+Shift+Down` | images: 3d box |
| Turn the 3D box left by 1° | `Z` | images: 3d box |
| Turn the 3D box right by 1° | `X` | images: 3d box |
| Turn the 3D box left by 5° | `Shift+Z` | images: 3d box |
| Turn the 3D box right by 5° | `Shift+X` | images: 3d box |
| Orbit the 3D view | `Drag` | images: 3d box |
| Pan the 3D view | `Right+Drag` | images: 3d box |

#### View

| Action | Keys | Where |
|---|---|---|
| Reset the view | `Space` | images |
| Move the picture | `Space+Drag` | images |
| Fit the frame | `F` | video |
| Toggle the grid | `G` | images, video |
| Zoom in | `+`, `=` | images |
| Zoom out | `-` | images |
| Zoom the frame in | none | video |
| Zoom the frame out | none | video |
| Fold or open the side panel | `]` | images |
| Object panel | none | images |
| Info panel | none | images |
| Item fields panel | none | images |
| Comments panel | none | images |
| Text lines panel | none | images: text region |
| Zoom | `Scroll` | images, video |
| Fine zoom | `Alt+Scroll` | images |
| Pan | `Shift+Drag` | images, video |

A nudge moves by `1 / zoom` image pixels, so it is always one pixel on screen:
zoomed in to 8×, eight nudges move the box one image pixel.

<kbd>Alt</kbd>+drag also rotates the selected box in an Oriented Bounding Box
project. The right mouse button does nothing on the canvas of an image; every
action is on the left button, a key, or the tool rail.

## Item fields, tags and validation

When the project has item fields or columns shown in the editor, the right
panel has a **Fields** rail button. Its **Columns shown in the editor**
section shows the columns marked *Show in editor*: field-backed columns are
editable there, and metadata and computed columns update live as objects are
drawn. The **Fields** section groups item fields by their `group` and shows a
widget per type: number/count steppers, choice and multi selects, a checkbox,
a 1–5 rating and date/date-time fields. A field with `show_if` stays hidden
until its condition matches; a field with `default_from` shows its
`from meta.<key>` badge. Item metadata is listed as read-only chips.

Choice and multi-choice fields in the group **Tags** appear as chips in the
bottom bar; click a chip to set or toggle it. A field with a hotkey can also
be toggled or cycled with <kbd>Shift</kbd>+<kbd>1</kbd>–<kbd>9</kbd>. Field
edits are saved as drafts as you work and saved for real with **Approve**
(<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>). Inline errors and warnings appear under the
field, and the summary chip beside the save chip says whether all required
fields are set or how many issues remain; clicking it opens the fields pane
on the first issue. A blocking issue stops **Approve** with a note naming the
field. See [Fields, metadata and custom columns](fields-columns.md).

## Related

- [AI pre-annotation](pre-annotation.md) — let a model draw the first pass
- [Video](video.md) — the same editor over frames, plus tracking
- [Exporting](exporting.md) — getting the annotations out
