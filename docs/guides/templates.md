# Templates

A template is a `project.json` document with tasks, item fields and custom
columns. *New project* offers the built-in gallery, and any project's schema
can be saved as a template, copied from another project, or imported as JSON.

## The built-in templates

| Template | Media | Tasks | Item fields | Custom columns |
|---|---|---|---|---|
| **Driving scenes** | image | `vehicles` boxes (car, truck, bus with `occluded`/`truncated` attributes; person with `occluded`) | time of day (required), road type, weather | Vehicles, Pedestrians, Time of day (in editor) |
| **Retail shelf audit** | image | `products` boxes (`out_of_stock` attribute), `price_tags` OCR text regions | notes | Out-of-stock, Tags-read, Store, Aisle (from metadata) |
| **Medical study** | image | `lesions` polygons with a required `lesion_type` attribute | modality (required), body part (required), study date (required), reader confidence rating 1–5 (required) | Lesions, Reader confidence (in editor), Study date, Modality |
| **Street multimodal** | image | `vehicles` boxes, `pose` keypoints (COCO-17), `signs` OCR, `weather` classification | time of day, visibility rating | Vehicles, Pedestrians, Signs read, Time of day (in editor) |
| **Count events in a video** | video | `case_placed` events (`size`, `hand` attributes), `hands_occluded` segments | pick status P/X/N (required), cases placed count derived from `case_placed` with `must_match` (required), packs on screen 0–50 (required), device from `meta.device` | Cases placed, Device (both in editor) |

### Worked example: count events in a video (pack-picks)

Each clip is one video item. Annotators mark each placement as an event on
the `case_placed` lane, with its size (S/M/L) and hand (left/right/both), mark
the span where hands are occluded as a segment, and answer the item fields:
pick status (P/X/N), cases placed (which must match the event markers), packs
on screen, and device (filled from the metadata key `device`, e.g. `TC52`).
The *Cases placed* and *Device* columns are shown in the editor's side panel.

With `metadata.json` containing `{"pick_0412.mp4": {"device": "TC52"}}` and
three events at frames 31, 72 and 103 (1.24 s, 2.88 s and 4.12 s at 25 fps),
a packed row of the item and its columns looks like:

```
pick_0412.mp4,final,3,pick,3,7,TC52,1.24;2.88;4.10
```

The same data is in the unified export (`VISIOFIRM_JSONL` or
`VISIOFIRM_PARQUET`) as one record per video:

```json
{
  "item": "pick_0412.mp4",
  "fields": {"pick_status": "P", "cases_placed": 3, "packs_on_screen": 7, "device": "TC52"},
  "columns": {"cases_placed": {"num": 3, "text": "3"}, "device": {"num": null, "text": "TC52"}},
  "timeline": [
    {"task": "case_placed", "type": "event", "label": "case_placed", "frame": 31,
     "seconds": 1.24, "values": {"size": "M", "hand": "left"}}
  ],
  "meta": {"device": "TC52"}
}
```

## API, SDK, MCP and CLI

- API: `GET /api/v1/templates` lists built-ins and saved templates;
  `GET/POST /api/v1/templates`, `DELETE /api/v1/templates/{key}`.
  `POST /api/v1/projects` takes `"template": "<key>"` to create a project from
  one (its setup type is derived from the template unless given).
- SDK: `client.list_templates()`, `client.create_project_from_template("driving_scenes", name="Cars")`,
  `project.save_as_template("My template")`, `project.copy_schema_from("Other")`.
- MCP/assistant: `list_templates`, `create_project_from_template`,
  `save_template`, `delete_template`.
- CLI: `visiofirm templates [--show KEY]`.

Saved templates are stored in the `template` table; built-ins ship with
VisioFirm and cannot be deleted. A saved template is visible to its creator
and people in the same organisations; only its creator can delete it. Saving a
template from an existing project requires write access to that project.

## In the new-project page

On **New project**, the **Templates** block lists the five built-in templates
and any saved templates, above the usual **Custom** entry and project type
list. Picking a template shows its tasks, item fields and columns in the hero
card and switches the form to that template's media (video templates ask for
frames per second): the class and task inputs are replaced by what the
template already carries, and **Create project** sends `{"template": key}`.
Picking **Custom** or any project type returns to the preset and Multi-task
flow. **Import project.json** reads a schema document, asks for a template
name, saves it through `POST /api/v1/templates` and selects it so the next
project can be created from it. Saved templates are marked *Saved*; only their
creator can delete them.

On **Settings → Tasks & fields**, **Save as template** saves the current
working schema (including unsaved edits) under a name and description, and
**Copy from project…** replaces the working tasks, fields and columns with
another project's schema of the same media; both take effect for the template
immediately and for the copy when the schema is saved.
