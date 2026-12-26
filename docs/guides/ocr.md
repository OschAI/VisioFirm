# OCR projects

A **Text recognition (OCR)** project transcribes the text in images: each
text region is a box, rotated box or polygon that carries a transcription,
its language and metadata, and its place in **reading order**. The local
recognition models are permissively licensed and nothing leaves the machine.

An OCR task is an annotation type (`text_region`), so it can also be added to
a [multi-task project](tasks.md) beside boxes, polygons, keypoints or an
image's class. Its classes are optional **entity types** — *phone number*,
*address* — for light key-information extraction; without classes every line
is labelled `text`.

## Create a project

On **New project**, pick **Text recognition (OCR)** under *Text →
Recognition*. Name the project, pick the **default language** (a BCP-47 code
such as `en` or `fr-FR`), and optionally give entity classes. Upload your
images; COCO-Text, ICDAR, PAGE-XML and PaddleOCR label files in the upload
are imported and matched to the images automatically.

Over the API:

```python
project = vf.create_project(
    "Signs",
    setup_type="Text Recognition (OCR)",
    classes=["text", "phone number"],
    ocr_language="en",
    files=["./images"],
)
```

The preset is a project with one `text_region` task. Its per-task options
(`config`) hold the defaults a new line takes: `language`, `script`
(`printed` or `handwritten`), `legibility` (`legible`, `partly` or
`illegible`) and `granularity` (`word`, `line` or `block`).

## Annotate

Open an image in the editor. The right panel opens on **Text lines**:

- each line in reading order, with an **inline editor**, its confidence and
  `entity · language · script`; dashed borders are suggestions not yet
  accepted;
- **Unit**: Word, Line or Block — the granularity of new and selected lines;
- **Show only confidence < 0.80** to review the unsure lines first;
- **Accept ≥ 0.90** promotes every suggestion at 0.90 or above to your own
  annotation; the OCR confidence is kept with the line;
- the summary counts the lines, accepted and still to check.

**Enter** moves to the next line (Shift+Enter to the previous one), and
**Alt+↑/↓** reorders the selected line. On the canvas every text region carries
its reading-order badge.

**Text box** (<kbd>T</kbd>): draw a box (or a polygon with <kbd>P</kbd>) and
the recognition model fills its transcription at once. **Reading order**
(<kbd>O</kbd>): click the regions in sequence; each click appends it to the
order and renumbers 1..n. The **Select** tool moves and resizes regions as
usual.

## Pre-annotation with local models

*Pre-annotate* on an OCR task runs the recognition engine over every image
that has no annotations yet and stores the regions, in reading order, as
suggestions for you to review. Three engines are supported:

| Engine | Licence | Runtime | Notes |
|---|---|---|---|
| **RapidOCR** (PP-OCRv5 ONNX) | Apache-2.0, code and models | onnxruntime, CPU-fast | The **default**; `pip install 'visiofirm[ocr]'` |
| **docTR** | Apache-2.0 (code) | PyTorch | Document-like projects; `pip install 'visiofirm[doctr]'` |
| **Tesseract** | Apache-2.0 | system binary | Used when `tesseract` is on `PATH`; 100+ languages |

EasyOCR is not shipped (its detector weights carry no stated licence) and
Surya is excluded (its weights have commercial limits). Models download on
first use into VisioFirm's cache, and `GET /api/v1/models` lists each engine
with its licence, runtime and whether it is available here.

In the dialog, choose the engine, the languages (comma-separated BCP-47 codes)
and the granularity. Over the API:

```json
{"mode": "ocr", "engine": "auto", "languages": ["en"], "granularity": "line"}
```

with `POST /api/v1/projects/{name}/predictions`. `engine` is `auto`,
`rapidocr`, `doctr` or `tesseract`.

## Read one image or region

`POST /api/v1/projects/{name}/images/{filename}/ocr` reads synchronously and
stores nothing:

```json
{"region": {"bbox": [10, 20, 240, 30]}, "engine": "auto", "languages": ["en"], "granularity": "line"}
```

Omit `region` to find and read every text region on the image. The answer
has the joined `text` and each region's `bbox`, `polygon`, `text`,
`confidence` and `text_meta`. The editor's text box uses this endpoint. A
region may be drawn tight around its text: the engine is shown a margin of half
its shorter side around it, and only the text whose middle is in the region is
returned, cut to the region. A box drawn in the editor stays as drawn.

## Data model and search

Text regions keep their geometry in the box, rotated-box or polygon columns
and add three columns on `annotation` (and `set_annotation`):

- `text`: the transcription;
- `reading_order`: 1..n within the image;
- `text_meta`: JSON `{language, script, legibility, granularity, confidence?}`.

`GET /api/v1/projects/{name}/text?q=60606` searches every annotation and
suggestion's transcription (case-insensitive substring), across the project
or one `task`. The image browser's **Search text** box filters the grid the
same way (`/images/page?text=60606`), and the **Text** column shows each
image's transcription in reading order. On PostgreSQL a trigram GIN index
makes the search cheap; SQLite matches with `LIKE`.

`POST /api/v1/projects/{name}/images/{filename}/reading-order` with
`{"annotation_ids": [12, 9, 14]}` numbers them 1..n in that order.

## Compare

In a project where several people annotate on their own, Compare matches text
regions by IoU and then scores their transcriptions by **CER** (character
error rate; WER is also available in `visiofirm.services.agreement`). The
agreement combines detection F1 with `1 − CER`, and each compared region
reports its largest pairwise CER. Merging keeps the winning label's first
transcription.

## Export

Every export is written per split into a zip:

| Format | What it writes |
|---|---|
| `COCO_TEXT` | COCO-Text v2 JSON: `utf8_string`, `legibility`, `language`, `bbox`, `polygon`, plus the images |
| `ICDAR_2013`, `ICDAR_2015` | `<image>.txt` beside the images, one quad per line (`x1 y1 … x4 y4 text`), as CVAT reads them |
| `PAGE_XML` | PAGE-XML with `TextRegion`, `TextLine`, `Coords`, `TextEquiv/Unicode` and `ReadingOrder` |
| `PADDLEOCR` | `det/det_gt.txt` and `rec/rec_gt.txt` plus the recognition crops |
| `TXT` | One plain text file per image, lines in reading order |
| `CSV` | One row per region: split, image, id, label, text, language, script, legibility, granularity, reading order, confidence, box, rotation |
| `JSONL` | One JSON object per region (`ocr.jsonl`) |
| `VISIOFIRM_JSONL` / `VISIOFIRM_PARQUET` | Every task in one file, OCR regions carrying `text`, `reading_order` and `text_meta` |

A region whose legibility is `illegible` is written as `###` in every format.

## Import

Drop COCO-Text v2 JSON, ICDAR `.txt`, PAGE-XML `.xml` or PaddleOCR label
files into the upload (or add them to an existing project). Recognised
formats are matched by image name; entity labels are matched to the project's
classes, and a file that cannot be used is reported once with the reason.
PaddleOCR's `rec/` crops and `det/images/` copies are treated as assets of
its labels, not as new images.

## Python SDK, MCP and CLI

```python
from visiofirm import Client, TextRegion

project = vf.project("Signs")
project.ocr(languages=["en"]).wait()  # pre-annotate every pending image
result = project.read_text("sign.jpg", region=[10, 20, 240, 30])
print(result.text, result.engine)
found = project.search_text("60606")  # TextSearch: matches with image, text, order
project.set_reading_order("sign.jpg", [1, 2, 3])

image = project.images().first()
print(image.text())  # the transcription in reading order
project.save_predictions("sign.jpg", [TextRegion("60606", x=10, y=20, width=90, height=24)])
```

MCP and the assistant have `read_text`, `ocr_region`, `search_text` and
`set_reading_order`. From a terminal:

```bash
visiofirm ocr sign.jpg --language en           # read an image and print its text
visiofirm ocr --search 60606                   # search the project's transcriptions
visiofirm ocr --preannotate --engine rapidocr  # OCR every pending image
```
