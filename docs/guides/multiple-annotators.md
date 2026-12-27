# Several annotators per image

In a shared project -- one owned by a workspace rather than a personal
workspace -- several people can annotate the same image, each on their own.
Their passes are then compared object by object, scored for agreement, and
merged by a reviewer into the image's final annotation. Redundancy finds the
mistakes one person alone would keep.

It works on Bounding Box, Oriented Bounding Box, Segmentation and
Classification projects. Video, 3D and Semantic Segmentation projects keep one
annotation per image.

## Final, and everyone's own pass

Every image keeps one **final** annotation: the one the image browser's
status reflects, and the only one exports, dataset versions, the assistant and
every other tool read. Approve writes it, as it always has.

Beside it, each member can keep their own **pass** of the image. The editor's
info strip shows a tab for each:

| Tab | What it shows |
|---|---|
| *Compare* | Every submitted pass over one another; see below. It appears once a pass is submitted |
| *Final* | The final annotation, editable as before |
| *+ My annotation* / *Mine* | Your own pass, with its state: *draft* or *submitted* |
| One per other person | Their pass, read-only: it pans and zooms, the editing tools step aside |

Your pass starts on its first save, from a blank canvas with the image's
suggestions on it, as in Final. In *Mine*, Approve becomes
**Submit**: a submitted pass counts in the agreement. Saving again without
submitting reopens it as a draft. Each person has at most one pass per image.

The tab you pick stays picked as you move from image to image, so an
annotator works through a filter in *Mine* and a reviewer in *Compare*.
Unsaved edits are kept per tab.

The item fields and tags you fill in under *Mine* belong to your pass too.
While suggestions on the image are undecided, they stay in the page with your
objects, until you submit or save.

### Blind mode

On by default, blind mode keeps everyone else's pass from you until you
submit your own: their tabs are greyed out, and *Compare* stays hidden. Passes
stay independent, which is what makes their agreement mean something. The
workspace's owners, who lead the work rather than do a pass, see every
pass at once.

Turn it off under *Project settings*, *Several annotators*, or with
`PATCH /projects/{name}/settings` and `{"annotators": {"blind": false}}`.

## Compare

*Compare* lays the submitted passes over the image, each in its annotator's
colour, and lists one row per object below:

| State | Means |
|---|---|
| *Agreed* | Everyone drew it, with the same class |
| *Class conflict* | They drew it, and disagree on what it is; the differing classes are in red |
| *Missing* | Someone did not draw it |

Objects are matched one to one by how much they overlap, whatever their
label: an assignment (the Hungarian algorithm) that pairs the shapes so their
total overlap is as large as possible, keeping only pairs with an IoU of 0.5
or more. Rotated boxes and polygons are compared as filled shapes, so a
concave polygon overlaps the way it looks. Poses are compared by the joints that
both people labelled, and do not match when those are less than half of the joints
of the one who labelled fewer. On a Classification project the
image's class is compared, one against the other.

*Show AI* adds the image's suggestions as one more participant.

### The agreement

For each pair of participants, the **F1**: twice the objects they matched
*with the same class*, over all the objects the two drew. The image's
**agreement** is the mean over every pair. Two empty passes agree perfectly.
When fewer than two people submitted, the final annotation, if it has any
objects, takes part as one more participant, so a single pass is still checked
against what was approved.

**Agreement incl. AI** is the same with the suggestions counted as one more
participant: how far the model agrees with the people.

Both are kept on the image, refreshed whenever a pass is saved or deleted,
suggestions are written, or the comparison is opened. The image browser shows
them as columns.

### Merging into Final

Each row has a choice: *Keep as* one of the classes it was given, or *Drop*.
By default an object most participants drew is kept, under the class most of
them gave it. A kept box is the average of the boxes that gave it that class;
a polygon or a rotated box is the first one drawn with it.

*Approve final* writes the objects kept as the image's final annotation and
marks it reviewed, exactly as Approve does in *Final*. Item fields that Final
has no answer to get the one that more than half of the passes gave (*Most
say* in the table by field; of a multi-choice field, each option on its own). It needs the same
permission as approving an image.

## The right panel: info and comments

The editor's right panel shows the image's [objects](annotating.md#the-list-of-objects),
its **info** -- every column the image browser has -- and its **comments**. It
is folded to its rail, which leaves the room to the image, unless the project
has something to fill in there. Its buttons open it; the chevron or
<kbd>]</kbd> folds and opens it (on a Semantic Segmentation project
<kbd>]</kbd> sizes the brush instead). It stays as you left it, in every
project. Only an image that was sent back opens it, to show the reason.

Comments are threads: a comment and its replies. Anyone who can open the
project may comment, a viewer included, so a question is asked where the
image is rather than in a chat elsewhere.

- `@username` asks a member of the project's workspace; they find it again
  through the API or the assistant (*comments that mention me*).
- *Reply* answers in the thread; replies do not nest further.
- *Resolve* closes a thread, with its replies, once dealt with. It moves under
  *Resolved*, where *Reopen* brings it back. The author or anyone who may
  change the project resolves a thread.
- Its author edits or deletes a comment; an owner of the workspace may
  delete any.

<kbd>Ctrl</kbd>+<kbd>Enter</kbd> sends. The image browser's *Comments* column
counts the open threads on each image.

## In the image browser

The columns this adds, which the *Columns* menu shows, hides and orders like
the others (see [The image browser](image-browser.md#columns)):

| Column | Shows |
|---|---|
| *Annotators* | Who annotated the image on their own: initials, filled once submitted, outlined while a draft |
| *Pre-annotator* | The model or agent whose suggestions are on the image, with how many wait for review |
| *Agreement* | The image's agreement, as a figure and a bar from red to green |
| *Agreement incl. AI* | The same with the suggestions as one more participant |
| *Comments* | Open comment threads |

## Through the API, the SDK and MCP

```bash
VF=http://localhost:8000/api/v1
H="Authorization: Bearer $KEY"

# Everyone's passes on an image, and start your own (blank, predictions or final)
curl -s "$VF/projects/Harbour/images/a.jpg/sets" -H "$H"
curl -s -X POST "$VF/projects/Harbour/images/a.jpg/sets" -H "$H" -H 'Content-Type: application/json' \
     -d '{"start": "predictions"}'
# Save it, and submit
curl -s -X PUT "$VF/projects/Harbour/sets/12/annotations" -H "$H" -H 'Content-Type: application/json' \
     -d '{"annotations": [{"label": "car", "bbox": [10, 20, 80, 40]}], "submit": true}'
# The comparison, with the predictions as one more participant
curl -s "$VF/projects/Harbour/images/a.jpg/compare?ai=true" -H "$H"
# Comments: one image's, or the project's open ones that mention you
curl -s -X POST "$VF/projects/Harbour/images/a.jpg/comments" -H "$H" -H 'Content-Type: application/json' \
     -d '{"body": "Truck or bus? @sam"}'
curl -s "$VF/projects/Harbour/comments?unresolved=true&mentions=me" -H "$H"
```

| Endpoint | |
|---|---|
| `GET`, `POST /projects/{name}/images/{file}/sets` | The image's passes; start yours |
| `GET`, `PUT /projects/{name}/sets/{id}/annotations` | One pass's objects; replace yours, `submit` to mark it done |
| `DELETE /projects/{name}/sets/{id}` | Its annotator or a reviewer |
| `GET /projects/{name}/images/{file}/compare` | Matched objects, pairwise F1, the agreement; `ai=true` adds the suggestions |
| `GET`, `POST /projects/{name}/images/{file}/comments` | An image's comments; comment or reply (`parent_id`) |
| `GET /projects/{name}/comments` | Across the project: `unresolved=true`, `mentions=me` |
| `PATCH`, `DELETE /projects/{name}/comments/{id}` | Edit (`body`), resolve or reopen (`resolved`), delete |
| `GET`, `PUT /projects/{name}/grid-view` | Your columns and cards per row in this project |

Image pages (`GET .../images/page`) carry `annotators`, `agreement`,
`agreement_ai` and `open_comments` for each image. Events
`annotation_set.submitted`, `comment.created`, `comment.resolved` and
`comment.reopened` reach webhooks and plugins; an issue sends `issue.created`,
`issue.resolved` and `issue.reopened` instead (see
[Teams and review](teams-and-review.md)).

In Python, a [`Project`](python-sdk.md#several-annotators-and-comments)
has `annotation_sets`, `start_annotation_set`, `save_annotation_set`,
`compare`, `comments`, `comment` and `resolve_comment`. The assistant and MCP
clients have `list_annotation_sets`, `compare_annotations`, `list_comments`
and `add_comment`; see [MCP](mcp.md#tools).

## Related

- [The image browser](image-browser.md): columns and layouts
- [Annotating](annotating.md): the editor
- [Exporting](exporting.md): exports read the final annotation

## Per-task and per-field agreement

Below the object table, *Compare* adds two more tables when the project has
tasks and item fields:

- **By task**, in a project with more than one: each live task's metric (IoU, OKS, CER), its `agreement_weight` and its agreement; the bar also shows the
  weighted mean across tasks.
- **By field**: each item field's type and `field_weights` value, every
  participant's value (`Final`, each submitted pass, and `AI` when shown) with
  disagreements highlighted, and the field's agreement. Choice and boolean
  fields compare exactly, multi-choice by Jaccard, numbers by tolerance,
  ratings within ±k, text as 1 − CER and dates by day tolerance. Events and
  segments are not compared: people's own passes are of images. Weights are set on **Settings → Tasks & fields**.
