# Semantic segmentation

A `Semantic Segmentation` project gives every pixel of an image one class, or
none: road, sky, building, person. Where an
[instance segmentation](annotating.md) project outlines each object with its
own polygon, a semantic one paints a **label map**, and two cars side by side
are one `car` area.

## Painting a label map

The editor is the one every project has: the class list, the tool rail, the
image browser, predictions and **Approve**. The tools paint with the class
picked in the class list. Picking a class makes the pixels painted with it
pulse, and they stay highlighted while the eraser is in hand, so you see what
it will clear: masks of other classes that touch or overlap it are safe.
Predictions are not erased: lower their opacity or filter them in the
predictions menu, or paint over them.

| Tool | Key | What it does |
|---|---|---|
| Brush | <kbd>B</kbd> | paints a round brush; <kbd>[</kbd> and <kbd>]</kbd> make it smaller or larger |
| Eraser | <kbd>E</kbd> | clears the picked class where it passes, and leaves every other class alone |
| Fill | <kbd>F</kbd> | fills the area of one class (or the unlabelled area) the click lands in |
| Polygon fill | <kbd>P</kbd> | click the corners, then the first one again (or <kbd>Esc</kbd>) to fill the shape |
| One-click fill | | one click and SAM 2.1 (or EfficientSAM3) finds the object; its pixels take the class |

The strip under the image sets the brush size, **Unlabelled only**, the
opacity of the map, and whether it is drawn filled, outlined or both. With
**Unlabelled only** every tool paints only where nothing is labelled yet: fill
the ground round the objects without touching them. The eye beside a class in
the class list hides its pixels.

Each stroke, fill or click is one step of undo (<kbd>Ctrl</kbd>+<kbd>Z</kbd>)
and redo (<kbd>Ctrl</kbd>+<kbd>Y</kbd>), and is saved as a draft when you let
go of the mouse. **Approve** marks the image reviewed.

## How it is stored

An image's label map is stored as one mask per class, in COCO's run-length
encoding, beside every other annotation. So reviewing, accepting
predictions, dataset versions, the agent's undo and the image's status all
work as they do for boxes. Masks of an image never overlap: where two would,
the first keeps the pixel.

## Pre-annotation

**AI pre-annotation** offers, under *Pretrained (scenes)*, models that label
every pixel:

| Model | Classes | Needs | Licence |
|---|---|---|---|
| UperNet ConvNeXt-T (`upernet-convnext-tiny`) | ADE20K, 150 | the `inference` extra | MIT |
| SegFormer-B0 (`segformer-b0-ade`) | ADE20K, 150 | the `inference` extra | NVIDIA, non-commercial |
| YOLO26 `-sem-ade20k` | ADE20K, 150 | the `ultralytics` extra | AGPL-3.0 |
| YOLO26 `-sem` | Cityscapes, 19 | the `ultralytics` extra | AGPL-3.0 |

Only the classes named like yours are kept: name them as the model's dataset
does (`road`, `sky`, `person`), or, from the SDK or the API, map a class to
the model's name with `prompt_map` (`{"street": "road"}`). A class's confidence is the mean probability of the
pixels it won; the YOLO26 models give no probability, and theirs is 1.

Open-vocabulary models (Grounding DINO, YOLOE) work too: each object they
find is painted with its class, the surest on top. Either way the result is a
proposal, drawn fainter, until it is accepted like any other prediction.

## Importing and exporting

**Label PNGs** (Pascal VOC style): `{split}/images/`, `{split}/labels/` with
one indexed PNG per image, where index `i + 1` is the project's `i`-th class
and 0 is unlabelled, and a `classes.json` naming each index with its colour.

**COCO**, COCO-Stuff style: one annotation per class per image, its
`segmentation` an uncompressed RLE.

Both import back. A dataset's label PNGs are read from folders named
`labels`, `masks` or `SegmentationClass` (Pascal VOC's), matched to their
images by name; its `classes.json`, if there is one, names the indices, and
otherwise index `i + 1` is the project's `i`-th class. 255 (VOC's "void") is
unlabelled. A COCO file's RLE or polygon masks are read; compressed RLE is
not.

## From code

```python
from visiofirm import Client

project = Client("http://localhost:8000", api_key="...").project("Streets")
png = project.label_map("street.jpg")  # indexed PNG bytes
project.set_label_map("street.jpg", "street.png")  # one class index per pixel
```

The REST API has the same pair, `GET` and `PUT
/api/v1/projects/{name}/images/{filename}/mask`; see the
[Python SDK](../python-sdk.md) and the [MCP guide](mcp.md) for the rest.
