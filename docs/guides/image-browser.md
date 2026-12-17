# The image browser

A project opens on its image browser: every image in a grid or a list, with
filters, search, sorting and a selection for bulk actions. The same list,
under the same filter, runs down the left of the editor. Both are built to
stay quick on a project of a hundred thousand images or more.

<video src="../videos/annotate.webm" poster="../videos/annotate.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="../videos/annotate.vtt" srclang="en" label="English" default></video>

Video projects open on their own editor instead; see [Video](video.md).

## Finding images

**Status.** Four buttons, each with its count for the whole project:

| Button | Shows images that |
|---|---|
| *All* | are in the project |
| *Annotated* | carry at least one annotation, or were marked reviewed |
| *To review* | carry predictions only, from a model or an agent |
| *Not annotated* | carry neither |

In a shared project two more follow: *My queue*, what is yours to annotate,
and, for reviewers, *Needs review*, each with its count; see
[Teams, queues and review](teams-and-review.md#your-queue). Select images and
**Assign** hands them to people.

Each cell carries the same status as a label, and whichever other
[columns](#columns) you chose.

**Search** keeps the images whose filename contains the text, as you type.
It looks at the filename only, not the folder, and ignores case.

**Sort**: *Oldest first* (the order images were added, the default),
*Newest first*, *Name A–Z* or *Name Z–A* (names sort character by character,
so `img10.jpg` comes before `img2.jpg`), *Updated* (newest or oldest first),
*Confidence* (highest or lowest maximum prediction confidence, or by minimum
confidence), *Agreement* (or incl. AI), *Uncertainty* (how unsure the
predictions are on average; highest first), *Objects* and *Comments*. Clicking
a custom column's header sorts by that column too.

Status, search, filters and sort combine. Changing any of them clears the
selection and scrolls back to the top.

## Filters

**Filters** opens the filter builder: rules combined with AND or OR, in groups
that nest. Each rule can be on:

| Rule | Compares |
|---|---|
| Class | Is / is not a class |
| Attribute | An object attribute's value, or whether it is set |
| Tag | A choice or multi item field's tag value |
| Annotator, Reviewer | A member's username (who annotated on their own, or who approved) |
| Status, Stage | Annotated / To review / Not annotated, or the [team workflow](teams-and-review.md) stage |
| Confidence | Prediction confidence (≥, >, ≤, <, =, between) |
| Agreement | The image's agreement, or agreement incl. AI |
| Comments | How many open threads/issues it has, or whether it has any |
| Size | Width, height, area or the shorter/longer side |
| Origin | Where predictions came from, e.g. `model:*` |
| Updated | The range of days its annotations last changed (calendar picker) |
| Similarity | Like an example image or a text description (needs the similarity index); a minimum score |
| Split | Its assigned dataset split |
| Item field, Metadata | A typed item field's value or a metadata key |

**Apply filters** writes the rules to the URL (`?filter=...`) and to your saved
view for the project, so the same view reopens in another tab or later. Active
rules show as chips beside the builder; the × on a chip removes that rule.

Custom columns also have their own header filter button (in the list view),
with typed ranges, choice chips, `has` for multi fields and the date picker;
both filters combine.

## Layout

The two buttons at the right of the filters switch between a **grid** of
thumbnails and a **list** of one row per image. Thumbnails are WebP images of
at most 256 px, made on first request and kept beside the project, so a
screenful costs a few hundred kilobytes rather than the originals.

The browser opens in the layout and thumbnail size your
[display preferences](settings.md#display-preferences) say:
`browser_layout` (`grid` or `list`) and `thumbnail_size` (`small`, `medium`
or `large`). The buttons change the layout for the current visit only. A
new thumbnail size chosen in the settings applies at once to a browser open
in another tab.

## Columns

*Columns* (beside the layout buttons, with how many are shown) picks what
each image shows. Tick a column to show it, drag it by its handle to move it,
type in the box to find one, and *Reset to default* to start over. The list
shows the columns in that order, under a header that stays at the top as you
scroll; a card shows the same fields, in the same order, under its thumbnail,
leaving out the ones that are empty. In the grid, *Cards per row* fixes how
many cards sit side by side (2 to 12) instead of following the thumbnail size.

| Column | Shows |
|---|---|
| *#* | The image's position in the list |
| *Image*, *Filename* | Always shown |
| *Status* | Annotated, To review or Not annotated |
| *Stage* · *Assignee* · *Editing* | Where the image is in the [team workflow](teams-and-review.md), who it is assigned to, and who has it open. Shown by default in a shared project |
| *Annotators* | Who annotated the image on their own; see [Several annotators](multiple-annotators.md) |
| *Pre-annotator* | The model or agent whose predictions are on the image, and how many wait for review |
| *Agreement* · *Agreement incl. AI* | How far those annotators agree, without and with the predictions |
| *Objects* | Human annotations |
| *Classes* | The labels on the image |
| *Comments* | Open comment threads |
| *Predictions* · *Max confidence* | Predictions waiting for review, and the most confident |
| *Issues* | Open issues and review flags |
| *Reviewer* | Initials of whoever last approved it |
| *Updated* · *Size* | When its annotations last changed; its pixel size |

The choice is saved for you, in this project, and follows you to any
browser. Through the API it is `GET` and `PUT /projects/{name}/grid-view`,
`{"columns": ["filename", "status", ...], "per_row": 6}`; an empty list means
the default columns.

## Selecting, downloading, deleting

Tick the box on a thumbnail to select it. *Select all* ticks every image that
matches the current filter, up to 10,000; for more, narrow the filter and
work in parts. The count of selected images replaces the *Select all* label.

| Action | What it does |
|---|---|
| *Download* | A zip of the selected images, as they were uploaded |
| *Delete* | Removes the selected images, their annotations and their depth maps, after a confirmation. It cannot be undone. |
| *Export* | Exports the selection, or the whole project when nothing is selected; see [Exporting](exporting.md) |
| *Bulk actions* | Acts on the selected images or on **all matching** the current filter, as a background job in the activity tray |

The *Bulk actions* panel offers: **Assign to people** (annotate or review, and
share out), **Set status** (a workflow stage), **Accept predictions** (above a
minimum confidence), **Discard predictions**, **Set split** (`train`, `val`,
`test`...; exports keep assigned splits and draw the rest by ratio), **Tag**
(set, add or remove a choice/multi item field value), **Flag for review**,
**Export** (choose a format; download the archive from the tray when it is
ready) and **Delete**. Each job shows its progress and counts in the tray and
outlives the panel and the page. The work is stored 200 images at a time, each
lot whole or not at all: a job that is cancelled or fails keeps the lots it
finished, and its count says how many images that is. An export's download
link works for a day, and a project keeps its five newest.

*Import*, *Pre-annotate*, *Accept predictions*, the project settings and
*Annotate* share the toolbar; see [Importing data](importing.md) and
[AI pre-annotation](pre-annotation.md).

## In the editor

Clicking a thumbnail opens that image in the editor; *Annotate* opens the
image you were last on, or the first. The strip on the left of the editor is
the browser's list, under the same filter and sort, with the position above
it (`1,204 / 100,001`). *Grid* returns to the browser.

| To | Do |
|---|---|
| Go to the next or previous image | <kbd>→</kbd> / <kbd>←</kbd>, or the *Previous image* and *Next image* buttons in the toolbar |
| Open a particular image | click it in the strip, or type its full filename in *Go to file* and press <kbd>Enter</kbd> |
| Pick a class | <kbd>1</kbd>–<kbd>9</kbd> |
| Approve the image and save | <kbd>Ctrl</kbd>+<kbd>S</kbd> |

The arrow keys walk the filtered, sorted list, so *To review* plus
<kbd>→</kbd> steps through the images still waiting for review and nothing
else. *Go to file* looks for the exact filename within the current filter:
an image hidden by the filter is not found, and the box turns red. The rest
of the editor's shortcuts are in [Annotating](annotating.md#keyboard-shortcuts).

## Why it stays fast

Nothing on the page holds the whole project.

- **Pages, not lists.** The browser asks for 200 images at a time, as the
  view scrolls to them, and keeps at most 40 pages (8,000 images) in memory,
  dropping the ones furthest from where you are. Filtering, search and
  sorting happen in the database.
- **A cursor, not an offset.** Each page returns a `next_cursor`, the sort
  key of its last image; the next page starts right after it through an
  index on `(project_id, id)` (database migration `0006`). A page deep in the
  project therefore costs what the first one does. A jump to an arbitrary
  position, such as dragging the scrollbar, uses an offset for that one page.
- **A virtual grid.** Only the cells on screen, plus two rows either side,
  exist in the page; they are reused as you scroll. Every cell has the same
  size, so the row under any scroll position is one division.
- **Counts in one query.** The four status counts come from a single pass
  over the project.

The repository carries a test for this: `tests/e2e/seed_large.py` grows a
project to 200,000 images (hard links to one file, a share of them annotated
or pre-annotated), and `tests/e2e/scale.mjs` loads it in a browser and checks
that the first thumbnails appear within 3 seconds, the page carries no image
list (under 200 KB of HTML), scrolling causes no task over 50 ms, the page
stays under 5,000 DOM nodes, and every API page answers in under 500 ms.

For scale, on a laptop with SQLite and a project of 100,001 images, a page
of 200 answered in about 5 ms whether it was the first, the next by cursor,
or the last by offset; a status filter or a filename search in about 20 ms;
and the counts in about 60 ms.

## Through the API

The browser uses three endpoints, which any client can call:

```bash
VF=http://localhost:8000/api/v1
KEY=vfp_...

# Totals by status, and how many match the filter
curl -s "$VF/projects/Harbour/images/counts?status=pre_annotated" -H "Authorization: Bearer $KEY"
# {"total":100001,"done":10000,"pre_annotated":12858,"unannotated":77143,"matching":12858}

# One page; pass next_cursor back as after= for the next one
curl -s "$VF/projects/Harbour/images/page?limit=200&status=pre_annotated&order=name" -H "Authorization: Bearer $KEY"
curl -s "$VF/projects/Harbour/images/page?limit=200&status=pre_annotated&order=name&after=<next_cursor>" -H "Authorization: Bearer $KEY"

# Where an image falls under a filter and order (null when it is not in it)
curl -s "$VF/projects/Harbour/images/position?filename=bulk0050000.png" -H "Authorization: Bearer $KEY"
# {"index":50001}
```

| Parameter | |
|---|---|
| `status` | `done`, `pre_annotated` or `unannotated` |
| `split` | the assigned dataset split |
| `search` | part of the filename |
| `order` / `sort` | `id` (default), `-id`, `name`, `-name`, `updated`, `min_confidence`, `max_confidence`, `confidence`, `agreement`, `agreement_ai`, `uncertainty`, `objects`, `comments`, `col:<key>`; prefix `-` for descending |
| `filter` | a JSON filter tree (as the builder writes it), or repeatable `col.<key>__op=value` custom-column filters |
| `columns` | comma-separated custom column keys to include |
| `limit` | 1 to 500 per page (default 100) |
| `after` | the previous page's `next_cursor`, passed back unchanged; it is `null` on the last page |
| `offset` | rows to skip, for a jump |

They also take `annotated`, `predicted`, `reviewed`, `has_class`,
`min_confidence`, `max_confidence`, `min_boxes`, `max_boxes`, `flagged` and
`origin`. Each image in a page carries its `thumbnail` URL. See
[REST API](../api/index.md#listing-images).

A filter tree combines rules with `and`, `or` or `not` groups:

```json
{"op": "and", "rules": [
  {"key": "class", "op": "eq", "value": "car"},
  {"key": "confidence", "op": "gte", "value": 0.6},
  {"op": "or", "rules": [
    {"key": "tag", "op": "has", "value": "night"},
    {"key": "updated", "op": "between", "value": ["2026-12-01", "2026-12-16"], "tz": "Europe/Paris"}
  ]}
]}
```

Keys: `class`, `attribute` (`name`), `tag`, `annotator`, `reviewer`, `status`,
`stage`, `confidence`, `agreement` (`target: agreement_ai`), `comments`
(`kind: issue`), `size` (`dimension`), `origin`, `updated` (`tz`: the time zone of its days, UTC by default), `similarity`
(`image` or `text`, `min_score`), `split`, `field` (`name`), `meta` (`name`),
`col` (`column`), `text`, `filename`, `track`, `id`, `objects`, `predictions`,
`flagged`. Operators are `eq`, `ne`, `in`, `not_in`, `gte`, `gt`, `lte`, `lt`,
`between`, `contains`, `has` and `exists`.

```bash
# Filtered page with a sort
curl -sG "$VF/projects/Harbour/images/page" --data-urlencode \
  'filter={"op":"and","rules":[{"key":"class","op":"eq","value":"car"}]}' \
  --data-urlencode 'order=-uncertainty' -H "Authorization: Bearer $KEY"

# Bulk action on everything matching: a job id comes back
curl -s -X POST "$VF/projects/Harbour/images/bulk" -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" \
  -d '{"action":"split","split":"val","filter":{"key":"class","value":"car"}}'
```

Downloading and deleting are `POST .../images/archive` and
`DELETE .../images`, both with `{"images": [filenames]}`. Bulk jobs are
`POST .../images/bulk`, followed through `GET /jobs/{id}`; the Python SDK has
`project.images(where={"filter": ...})`, `project.bulk(...)` and
`project.analytics()`; see [Analytics](analytics.md) and
[Python SDK](python-sdk.md).

## Related

- [Annotating](annotating.md): the editor itself
- [Importing data](importing.md)
- [Settings](settings.md): the layout and thumbnail preferences
- [Fields, metadata and custom columns](fields-columns.md): custom columns,
  typed sorting and filtering in the grid
- [Analytics and time tracking](analytics.md): per-person and per-day analytics,
  bulk actions and the admin console's usage page
