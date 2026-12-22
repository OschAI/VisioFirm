# Changelog

## 2.0.0 beta

### Added

- **Keyboard**: every action of both editors comes from one list
  (`visiofirm/shortcuts.py`), which the keys, the *Shortcuts* card, the
  tooltips, the command palette and the server's checks all read. **Shortcuts
  of your own** (Settings > Keyboard shortcuts): record a key, with conflicts
  refused by name and settled on the spot, reset one or all; `GET`, `PUT` and
  `PATCH /me/shortcuts`, the `shortcuts` preference, SDK `vf.me.shortcuts`
  (sync and async), CLI `visiofirm prefs shortcuts`. **Keys for classes**
  beyond 1–9: a letter or a digit, alone or with Shift, stored with the class
  and set on Tasks & fields, through REST, `class_schema(hotkey=...)` or
  the `set_class_style` tool. **Command palette** (`Ctrl+K`) over every action
  and class. **Attribute mode** (`A`) in both editors: Tab goes from object to
  object, the view follows, digits set the values. **The labelling guide in the
  editor**, opening on the first visit and after each change until it is
  acknowledged (`GET /projects/{name}/guide`, `POST .../guide/ack`, SDK
  `guide_status()`, `acknowledge_guide()`). **History pane**: the image's undo
  steps to jump between, and every change of its annotations, the bulk
  accepts, imports, API edits and merges too (`GET
  /projects/{name}/images/{filename}/history`, SDK `history()`). The video
  editor gains redo, duplicate, and field and attribute hotkeys. Migration
  `0022_keyboard`.
- **Days in your time zone**: the Analytics page, the admin console's *Usage* and
  *Overview*, and the *Updated* filter count days from your own midnight, over
  clock changes too; they used to mix the browser's days with UTC's. `tz` (an
  IANA name, UTC by default) on `GET /projects/{name}/analytics`,
  `/admin/usage`, `/admin/overview` and the `updated` filter rule, the SDK's
  `analytics()`, `admin.usage()` and `admin.overview()`, the
  `project_analytics` tool, and `--tz` on `visiofirm analytics` and
  `visiofirm admin overview`.
- **A run can be evaluated on the images you approved**: what each run predicted
  is kept (`run_prediction`, migration `0023_run_predictions`), whatever people
  then accept, correct or discard. Images no one has annotated or approved are
  left out and counted (`unannotated`) instead of reading as false positives.
- **Every option from every interface.** The SDK reaches every API route and
  option, and the agent and MCP tools every SDK method and argument; what one of
  them leaves out has its reason written beside the test that checks it
  (`tests/test_sdk_parity.py`). The command line covers the work done from a
  terminal, checked the same way.
  - *Python SDK*: `AsyncClient` has every method and argument of `Client`; both
    are written from one source (`tools/sync_sdk.py`). New: `Client.sign_in`
    (a password sign-in, with two-step sign-in), `create_token`,
    `change_password`, `create_api_key`, two-step sign-in and passkey methods,
    `sign_out_others`, `suggest_project_name`, `client.assistant` (conversations,
    LLM endpoints, MCP setup), `admin.create_token`, `image_position`,
    `grid_view`, `set_annotation_style`, `depth_preview`, `point_cloud` and
    `scene_points` (numpy arrays), and `Video` objects that take answers and
    metadata. The options the API had and the SDK lacked: `draft`, `ref`,
    `origin`, `run_id`, `annotation_ids`, `if_match`, `task`, `device`, `hfov`,
    `up_axis`, `force` and others. Every field builder takes `default_from`.
  - *Agent and MCP tools*: organisations (`list_orgs`, `create_org`,
    `set_member`, `remove_member`, `invite_member`, `cancel_invitation`), final
    annotations (`save_annotations`, label maps included), your own pass of an
    image (`save_annotation_set`, `delete_annotation_set`), webhooks
    (`create_webhook`, `update_webhook`, `delete_webhook`, `send_webhook`), tasks,
    fields and columns (`update_task`, `delete_task`, `delete_field`,
    `update_column`, `delete_column`), `get_attributes`, uploads
    (`inspect_upload`, `discard_upload`), scenes (`convert_scene`,
    `set_scene_up`) and `get_server_info`. `accept_predictions`,
    `discard_predictions`, `delete_annotations` and `compare_annotations` take a
    `run_id`; `create_project` an `ocr_language`; `estimate_depth` every image at
    once, a `device`, the lens's `hfov` and a `preview`; `set_preferences` a
    `reset`. `set_frame_annotations` and `save_annotations` take `draft` (and
    `if_match`, `origin` and `ref` for images), `detect` a `task`, `mode` and
    `device`, `segment` a `mask`, `box3d` and `whole_object`, `lift_box3d` a
    `polygon`, `write_predictions` an `origin` and a `run_id`,
    `run_preannotation` a `device` and a `segmenter`, `track_video` an
    `output_type` and `bbox_padding_px`, `delete_annotations` a video's frames
    and `create_tag` `protected`. Anything destructive or that reaches
    outside is a dry run until confirmed, and no tool returns a credential
    ([what agents are not given](docs/guides/mcp.md#what-agents-are-not-given)).
  - *Command line*: `create`, `uploads`, `preannotate`, `accept`, `discard`,
    `evaluations`, `uncertainty`, `flags`, `comments`, `sets`, `compare`, `bulk`,
    `similar`, `depth`, `log-time` and `document`; `tasks --add`, `--update` and
    `--remove`, `templates --save` and `--delete`, `webhooks update` and `secret`.
  - *API*: `POST /webhooks/{id}/secret` replaces a webhook's signing secret;
    `POST …/annotations/batch` takes `draft`, `if_match` and `ref`; an upload's
    unfinished files are listed by name.

- **Prediction runs, evaluation and uncertainty**: every pre-annotation,
  detection, tracker, agent and import write is recorded as a `prediction_run`
  (kind, model, version, parameters, who, when, image/prediction counts and
  per-class counts), and predictions carry `annotation.run_id`. The editor's
  prediction filter picks a run, Compare's model participant picks a run
  (`?run_id=`), custom prediction columns are run-aware (`source.run_id`,
  `Column.prediction(..., run_id=...)`) and accept/discard filter by run.
  Evaluating a run against the Final set (`POST /projects/{name}/runs/{id}/evaluate`,
  `GET /evaluations/{id}`, listing routes) reports per task per-class
  precision, recall, F1, AP, mAP@0.5 and mAP@0.5:0.95, a confusion matrix with
  background, per-image TP/FP/FN counts, OKS for keypoints, temporal matching
  for video events/segments, classification accuracy, and OCR detection F1,
  CER, WER and per-language accuracy; `baseline_run_id` evaluates two runs side
  by side. Reveal predictions on demand is a project pre-annotation setting
  (`preannotation.reveal: "always" | "on_demand"`) hiding an image's
  predictions until a first draw or a *Reveal predictions* action.
  Uncertainty ordering (`GET /projects/{name}/uncertainty` and
  `POST /queue/next?order=least_confident|margin|no_predictions_above`, with
  `threshold`, `task`, `run_id`) powers a "label next by uncertainty" queue
  order in the editor. Pose pre-annotation uses YOLO-pose weights through the
  existing `[ultralytics]` extra. New **Runs & evaluation** page
  (`/projects/{name}/runs`) with run list, side-by-side metrics, sortable
  per-image errors, confusion matrices and saved evaluations; project settings
  link and reveal control; compare and editor run pickers; queue order picker.
  SDK `project.runs()`, `run.evaluate()`, `project.evaluate_run/evaluations/
  evaluation/uncertainty` (sync and async), `save_predictions(run_id=...)`,
  `next_task(order=...)`, `compare(run_id=...)`; MCP/assistant tools
  `list_runs`, `get_run`, `evaluate_run`, `list_evaluations`,
  `get_evaluation`, `uncertain_images`; CLI `runs`, `evaluate`, `queue --order`;
  migration `0019_prediction_runs`. New guide: *Prediction runs and evaluation*.

- **Data manager and analytics**: a structured **filter builder** in the
  image browser (class, attribute, tag, annotator, reviewer, status, stage,
  confidence, agreement, comments, size, origin, updated range, similarity,
  split, item fields, metadata; nested AND/OR groups), persisted in the URL
  (`filter=` JSON) and the saved grid view, compiled by one server-side
  compiler (`visiofirm/services/filters.py`) that folds in custom
  column filters and works on SQLite and PostgreSQL. Sort by updated,
  confidence (min and max), agreement, uncertainty, objects and comments beside
  the custom columns. **Bulk actions on selected or all matching images**
  (`POST /projects/{name}/images/bulk`) as background jobs in the activity
  tray: assign, set status, accept or discard predictions, set split, tag,
  flag, export and delete. **Time tracking**: the editor reports active
  seconds per image visit (idle gaps above 60 s are not counted) to
  `annotation_time` (`POST /projects/{name}/images/{filename}/time`). A
  **project Analytics** page (`/projects/{name}/analytics`, `GET
  /projects/{name}/analytics`) shows per person images, objects, active time
  per image, prediction accept rate, reviews, agreement and accuracy (pass
  agreement), and per-day throughput, with CSV export; the admin console's
  **Usage** page gains active time and prediction accuracy. SDK
  `project.images(where={"filter": ...})`, `project.bulk(...)`,
  `project.analytics()`, `project.log_time(...)` (sync and async); MCP/assistant
  tools `query_images`, `bulk_images`, `log_time`, `project_analytics`; CLI
  `visiofirm analytics`; migration `0020_analytics` (`annotation_time`,
  `image.updated_at` indexed and `image.split`, with an `image.updated_at`
  backfill); exports keep bulk-assigned splits. New guide: *Analytics and time
  tracking*.

- **Interoperability formats**: CVAT XML 1.1 import and export for
  images (boxes, polygons, polylines, points, skeleton keypoints, object
  attributes) and video (persistent `<track>`s, skeleton tracks, per-track and
  per-frame attributes); Label Studio JSON import and export with regions as
  percentages, attributes in `meta.attributes` and `predictions` kept as
  predictions; LabelMe JSON (rectangle, polygon, linestrip, point) and DOTA
  oriented boxes. All are registered through the annotation-type registry
  (formats lists in `GET /annotation-types`, the export dialog and the task
  editor follow automatically); imports are detected by file content on the
  same upload path (`POST /projects/{name}/imports`). Round-trip tests cover
  the new formats and COCO/YOLO/OBB/pose/OCR.
- **Webhooks**: project- or organisation-scoped subscriptions to the
  curated event catalogue (`GET /webhooks/events`, covering annotations,
  predictions, workflow, comments and issues, classes/tasks/schema/columns,
  video tracks, OCR, versions, projects and organisation events; globs and
  `*` supported). Deliveries are JSON with `X-VisioFirm-Signature:
  sha256=<HMAC-SHA256>`, `X-VisioFirm-Event`, `X-VisioFirm-Delivery` and
  `X-VisioFirm-Timestamp`, sent on threads of their own, so that a receiver
  that is down or slow holds up no background job, each attempt by one process
  however many there are, retried with exponential backoff on transport errors,
  5xx and 429, timed out after 10 s, resumed after a restart, with a delivery log
  (status, attempts, response status and excerpt, error, latency, next retry),
  a synchronous `webhooks.test` event, redelivery, enable/disable, URL
  validation (http/https, no credentials or link-local/metadata targets) and
  secrets sealed at rest with `secretbox` (shown once). API:
  `GET/POST /webhooks`, `GET/PATCH/DELETE /webhooks/{id}`, `POST
  /webhooks/{id}/test`, `GET /webhooks/{id}/deliveries`, `POST
  /webhooks/{id}/deliveries/{delivery_id}/redeliver`, `GET /deliveries`;
  SDK `project.webhooks` (sync and async); read-only agent/MCP tools
  `list_webhooks`, `list_webhook_deliveries`; CLI `visiofirm webhooks`; a
  Webhooks panel in project settings and the admin console; migration
  `0021_webhooks` (`webhook_delivery`, project-scoped and sealed `webhook`
  columns). New service events include `track.created`/`track.updated`,
  `ocr.completed`, `schema.updated`, `response.updated`, `meta.updated` and
  `column.created`/`column.updated`/`column.deleted`.
- **Persistent video tracks**: a new `video_track` table gives every video
  object one identity across frames (`annotation.track_id`). Drawing a frame
  creates its track, the tracker, interpolation, *Accept tracked* and frame
  saves keep it, and the migration backfills existing videos by chaining
  `tracker.match` across keyframes. Timeline rows are per track. API:
  `GET`/`POST /projects/{name}/videos/{id}/tracks`,
  `PATCH /projects/{name}/tracks/{id}`; SDK `project.tracks(video_id)`,
  `track.set(...)`; MCP/assistant `list_tracks`, `create_track`,
  `update_track`, `set_track_attribute`; CLI `tracks` and `track-attr`.
- **Attributes on video, per track and per frame**: `scope: "track"` values
  live on the track and change every frame; `scope: "frame"` values live on
  each frame's annotation, edited for this frame, until the next change
  (default) or to the track end (`PATCH .../tracks/{id}/attributes`). The
  video panel shows both forms with the three choices; the timeline draws one
  lane per attribute as coloured segments whose boundaries drag. Interpolated
  and tracked frames inherit the per-frame values of the keyframe before them.
- **Keypoints in video**: a **Video Keypoints** preset (and keypoints tasks
  beside a shape task) with per-joint keyframes; interpolation is linear per
  joint (a joint hidden in both keyframes stays hidden, occlusion follows the
  earlier keyframe); Lucas–Kanade optical flow tracks each point and snaps to
  the next keyframe, spreading drift back; optional YOLO-pose through
  `[ultralytics]` associates detections to tracks by OKS. The canvas draws
  keyframed joints solid, interpolated/tracked ones hollow, and a ghost trail
  of previous frames; **Make keyframe** (`K`) and **Track points** sit in the
  object panel.
- **Video exports**: COCO video carries `track_id`, merged track/frame
  `attributes`, keypoints per frame and the skeleton in `categories`; MOT
  writes real track ids; `COCO_VIDEO` is available to Video Keypoints
  projects.
- **API, SDK, MCP, CLI for video tracks and keypoints**: `POST
  .../videos/{id}/tracking` takes `kind: "keypoints"` and methods `flow` and
  `pose`; `PUT .../frames/{n}/annotations` keeps `track_id`, `attributes` and
  `keypoints`; SDK `project.track_keypoints(...)`, `project.create_track`,
  `project.update_track`, `project.set_track_attribute`; CLI `track --kind
  keypoints --method flow`, `tracks`, `track-attr`; migration
  `0017_video_tracks`.
- **Fields, metadata and custom columns**: typed item fields
  (`number`, `count`, `text`, `choice`/`select`, `multi`, `boolean`/`bool`,
  `rating`, `date`, `datetime`) with required/min/max/pattern/`show_if`/
  hotkey/group/`default_from: meta.<key>` and counts derived from events
  (`must_match` or `suggest`); read-only item metadata from CSV/JSON upload
  sidecars or `PATCH /items/{id}/meta`; video timeline `event` and `segment`
  registry types with per-label attribute fields, stored by frame and exported
  in frames and seconds; server-side validation (blocking/warning, inline and
  `response:validate`) with ETags on item responses; versioned `project.json`
  (`GET/PUT /projects/{name}/schema`, `/schema/versions`) with impact preview,
  409 until confirmed, archive/map strategies and schema versions recorded on
  answers. Up to 10 custom grid columns per project (422 above), sourced from
  item fields, metadata, per-task/class counts, task/field agreement,
  aggregates over objects/events (including OCR text ratios) and prediction
  stats, materialised in `column_value` on every save inside the transaction
  and recomputed by a background job; `/images/page` gains `columns=`,
  `sort=col:<key>` and `filter=col.<key>__op=value` (consistent in
  `/images/counts`), with per-person visible sets in the saved grid view.
  Field agreement per type (exact choice, Jaccard multi, tolerance numbers and
  dates, ±k ratings, 1 − CER text, Hungarian time matching for events,
  temporal IoU for segments) with weights per task and field, returned
  field-by-field and per task by Compare. Five built-in templates — *Driving
  scenes*, *Retail shelf audit*, *Medical study*, *Street multimodal* and
  *Count events in a video* (the pack-picks worked example) — plus save/copy
  as template and `GET/POST/DELETE /templates`; `POST /projects` takes
  `template`. Unified export extends `VISIOFIRM_JSONL` and `[parquet]` (now
  including video projects) with item fields, custom columns, metadata and
  timeline events/segments per item, plus `project.json` when present. SDK
  `visiofirm.schema` builders (`Number`, `Count`, `Choice`, `Multi`, `Text`,
  `Bool`, `Rating`, `Date`, `Event`, `Segment`, `Column.field/meta/count/
  agreement/aggregate/prediction`), `project.fields.add`, `project.columns`,
  `item.response/respond/meta`, `project.items(where={"col...": ...})`,
  `project.schema/set_schema/schema_versions/save_as_template/copy_schema_from`
  in synchronous and async clients; agent/MCP tools `get_schema`, `set_schema`
  (`dry_run`), `add_field`, `add_column`, `get_response`, `write_response`,
  `set_meta`, `query_items`, `list_templates`, `save_template`,
  `delete_template`, `create_project_from_template`, `export`; CLI
  `visiofirm templates|fields|columns|response`; migration
  `0018_schema_fields`. New guides: *Fields, metadata and custom columns*,
  *Templates*, *project.json reference*.
- **Tasks & fields UI**: the project settings' *Tasks & fields* page
  edits the versioned `project.json` in a Builder (tasks, item fields and
  each class's attributes/skeletons, with typed field dialogs, class/skeleton
  dialogs, agreement weights and `show_if`/`default_from`/`derive`) and a
  typed JSON tab, with `project.json` import/export, **Copy from project…**,
  **Save as template**, schema version history (read-only snapshot view) and a
  destructive-change impact preview offering *archive* or *map* through the
  API's 409 flow. A **Grid columns** table edits up to 10 custom columns
  (source picker for field, metadata, count, agreement, aggregate and
  prediction, format and flags) with an `N of 10` counter. The new-project
  page gains the template gallery (five built-ins + saved templates), a
  **Custom** entry and `project.json` import as a template. The image editor
  adds the **Fields** side-panel pane (editor columns, typed item fields,
  groups, `show_if`, hotkeys, metadata chips, inline errors), Tags chips in
  the bottom bar, a validation chip beside the save chip and blocking on
  Approve; the video editor adds event/segment timeline lanes and editors,
  <kbd>M</kbd>/<kbd>S</kbd>/<kbd>[</kbd>/<kbd>]</kbd>, the fields panel and
  validation on Save. The image browser adds custom columns to the picker's
  *Custom · N of 10* section, header-click sorting (`sort=col:<key>`) and
  typed header filters (range, choice chips, date range — date columns now
  compare ISO text for range ops) with removable filter chips and consistent
  counts. Compare adds per-task and per-field tables with weights. Playwright
  suite `e2e:fields` and a `date` column range filter API test.

- **Attributes on objects**: every class can ask for typed per-object values
  (`select`, `multi`, `bool`, `number`, `text`), with options, defaults,
  required flags, `track`/`frame` scope for video and `Alt+1`–`Alt+9` hotkeys
  for checkboxes. Values are stored as JSON on the annotation and validated on
  the server; the image editor's right panel shows the attribute form for
  the selected object; a missing required attribute blocks **Approve** with the
  field in view; a `text` attribute gives a free transcription on any object.
  A shared field engine (`visiofirm/fields.py`, `static/ts/fields/`) serves
  attributes and later item fields.
- **Keypoints and skeletons**: a `keypoints` annotation type with a per-class
  skeleton template (named joints, edges, colours, left/right flip pairs; the
  COCO-17 person is built in as `coco17`), placed in template order with
  `O` occluded, `N` skip, `Tab` next and drag to edit; the panel lists the
  joints with V/O/N toggles, Mirror and copy/paste pose; optional YOLO-pose
  pre-annotation through the existing `[ultralytics]` extra.
- **Polylines and points**: `polyline` and `point` registry types, drawn and
  edited like the polygon tool and exported to COCO and CSV.
- **Exports and imports for the new vocabulary**: COCO carries `attributes`
  on annotations and `keypoints`/`skeleton` in categories, reads COCO
  keypoints and attributes; YOLO pose (`kpt_shape`, `flip_idx`) both ways;
  Pascal VOC `<attributes>`; CSV one column per attribute key; VisioFirm JSONL
  and Parquet carry object `attributes`.
- **API, SDK, MCP, CLI**: `GET`/`PUT /projects/{name}/classes/{class}/schema`,
  `attributes` and `keypoints` on annotation schemas, `attr.<key>=<value>`
  image filters; `project.class_schema(...)`, `Annotation.attributes`,
  `Keypoints`/`Polyline`/`Point` inputs in the sync and async SDK; MCP
  `set_attributes` and keypoints/attributes in `write_predictions` and
  `update_annotation`; `visiofirm schema CLASS [--set FILE]`; migration
  `0015_annotation_attributes`.
- **Image OCR**: a *Text recognition (OCR)* preset and a `text_region`
  annotation type (box, rotated box or polygon) carrying a transcription,
  language (BCP-47, with a project default), script, legibility (illegible
  exports as `###`), granularity and reading order; optional classes are entity
  types. The editor's Text lines panel lists the regions in reading order with
  an inline editor, confidence, a `< 0.80 only` filter, `Accept ≥ 0.90`, Enter
  to the next line and Alt+↑/↓ to reorder; the reading-order tool numbers
  regions by click; drawing a text box reads it at once. Full-text search in
  the grid filters (`?text=`) and the project's Text column; `GET
  /projects/{name}/text?q=` and `POST /projects/{name}/images/{file}/ocr`
  and `/reading-order`. Pre-annotation gains `mode: "ocr"` with local engines:
  RapidOCR (PP-OCRv5 ONNX, Apache-2.0) in a new `[ocr]` extra and the default,
  docTR through `[inference]`, Tesseract when installed; neither EasyOCR nor
  Surya ships. Exports: COCO-Text v2, ICDAR 2013/2015, PAGE-XML, PaddleOCR
  labels and recognition crops, TXT, CSV, JSONL; imports: COCO-Text, ICDAR,
  PAGE-XML, PaddleOCR. Compare matches OCR regions by IoU and scores
  transcriptions by CER/WER, combining detection F1 with 1 − CER. SDK
  (`project.ocr()`, `image.text()`, `TextRegion`, `read_text`,
  `search_text`, `set_reading_order`), MCP tools (`read_text`, `ocr_region`,
  `search_text`, `set_reading_order`) and `visiofirm ocr`. Migration `0016`
  adds `annotation.text`, `reading_order`, `text_meta` (SQLite LIKE search;
  PostgreSQL trigram GIN index).
- **Several annotators per image**: in a shared project each member can
  annotate an image on their own pass, started blank, from the predictions or
  from the final annotation, and submit it. The editor's info strip has a tab
  for the final annotation, one for your own pass and one for each other
  person's, read-only. Blind mode, on by default and a project setting, hides
  the others' passes until you submit yours. Exports, versions and every tool
  still read the final annotation only.
- **Compare**: the submitted passes are matched object by object (agreed,
  label conflict, missing), scored with pairwise F1 into an agreement, with and
  without the AI's predictions, and a reviewer merges the result into the
  final annotation.
- **Comments**: a foldable right panel in the editor shows the image's details
  and its comment threads, with @mentions, replies and resolve.
- **Image browser columns**: pick, order and save the columns of the list
  (status, annotators, pre-annotator, agreement, objects, classes, comments,
  predictions, flags, reviewer and more), per person and per project; cards
  show the same fields, and the list header stays on screen. Cards per row can
  be fixed.
- API: `/projects/{name}/images/{file}/sets`, `/projects/{name}/sets/{id}`,
  `/projects/{name}/images/{file}/compare`, `/projects/{name}/images/{file}/comments`,
  `/projects/{name}/comments` and `/projects/{name}/grid-view`; events
  `annotation_set.submitted`, `comment.created` and `comment.resolved`. The
  Python SDK's `Project` and the assistant and MCP tools
  (`list_annotation_sets`, `compare_annotations`, `list_comments`,
  `add_comment`) follow.
- **Incidents**: unexpected errors from the server, background jobs, agents
  and browsers are grouped by where they happen into incidents, with their
  traceback, request, timing, project and the browser's last 20 actions.
  Tokens, passwords, credentials and e-mail addresses are removed before
  anything is stored. **Admin console > Incidents** lists and filters them,
  shows the detail, resolves, ignores and copies one as a redacted GitHub
  issue; a resolved incident reopens when it recurs on a newer release. Kept
  90 days and 50 events each, both settings.
- **Request ids**: every response has `X-Request-ID` (a proxy's own is kept),
  and every error answer carries `request_id`, plus `incident` for a `5xx`.
  SDK errors have `.request_id` and `.incident`; failed jobs carry
  `incident`, `request_id` and `error_code`.
- `visiofirm support-bundle`: a redacted zip of versions, settings, open
  incidents and logs for bug reports, also `GET /admin/support-bundle`.
- `visiofirm incidents list|show|resolve|ignore|reopen`, `client.admin.incidents()`,
  `/api/v1/admin/incidents`, `POST /api/v1/client-errors`, and the
  `list_incidents`, `get_incident` and `set_incident_status` agent and MCP
  tools.
- Optional exporters: `pip install 'visiofirm[sentry]'` with
  `VISIOFIRM_SENTRY_DSN`, and `pip install 'visiofirm[otel]'` with
  `OTEL_EXPORTER_OTLP_ENDPOINT`; `VISIOFIRM_TRACE_URL` links events to traces.
- **Python SDK v2** (`visiofirm.sdk`; `from visiofirm import Client` as
  before): answers are typed models; `project.images(where=..., order=...)`
  is a lazy page iterator with `first()`, `list(n)`, `len()` and slicing;
  `Client.from_env()` reads `VISIOFIRM_URL` and `VISIOFIRM_API_KEY` or the
  `visiofirm login` credentials; `export(fmt, to=path)` and
  `download_images(to=path)` stream to disk; `upload(..., upload_id=...)`
  resumes a cut-off upload; `with project.batch() as b:` writes many images
  per request; `Box` and `Polygon`; `progress=True` on uploads, exports and
  `Job.wait`; an `AsyncClient` on httpx. Reads and upload parts are retried
  with backoff on 502-504 and dropped connections; a write only when the
  connection could not be made.
  Errors carry `.code`, `.request_id` and `.incident`; `Stale` (a refused
  `If-Match`) and `Unreachable` are new. See the before/after in the
  [Python SDK guide](docs/guides/python-sdk.md#coming-from-16).
- API: `POST /projects/{name}/annotations/batch` saves annotations and
  predictions for up to 500 images in one request, checking every image and
  annotation before writing any. Every
  operation's id is its function name, and every route documents its 4xx
  error envelope in the OpenAPI schema.
- A parity test fails when an API route has no SDK method, an SDK method
  names no assistant tool (or why not), or the MCP guide and the tool
  catalogue disagree.
- **Save chip**: beside *Approve*, one control says whether the image in view
  is saved, has unsaved edits, is saving, was just saved, is waiting for the
  network or was refused, with *Retry*; a click lists the image's last saves.
  A save the network loses is queued and retried with backoff and when the
  browser comes back online; one the server refuses says why. A save is
  checked against the copy the page read (`If-Match`): when someone saved the
  image in between, it is refused and offers *Compare & merge*, which adds
  the objects they added beside your edits, or *Overwrite*. Leaving with unsaved edits
  asks first. Autosaved drafts, 3D box drafts, label-map strokes
  and the video editor's frames all go through it.
- **Activity tray**: pre-annotation, tracking, exports, downloads and imports
  run in cards, bottom right, with progress, counts (`30 / 48 images`), time
  left, *Hide* and *Cancel*, while the page stays usable. A job still running
  when the page loads gets its card back. A success goes by itself; a failure
  stays, says where and why, and offers *Retry*, the incident or request id
  with a copy button and, after the GPU runs out of memory, *Resume on CPU*.
- **Component kit** (`static/ts/ui`): select (combobox with type-ahead, a
  filter above eight options, groups, descriptions, disabled options that say
  why, chips for several values), checkbox and radio, tooltip (hover and
  keyboard focus, shortcut keys, a rich variant), confirm, prompt and alert
  dialogs, stepper, date range, colour picker and file drop. The image and
  video editors, the pre-annotation and export dialogs, the image browser and
  Compare use them throughout, and so does every other page: the dashboard,
  the new-project page, project settings, Settings (security, assistant,
  organisations), the workspace switcher, the assistant panel and the admin
  console, whose Incidents page picks its period on a calendar. A CI guard
  (`tools/check_native_ui.py`) fails on any browser-native dialog, select,
  `title=` tooltip or number, colour or date field. Every component is
  keyboard-operable and checked with axe.
- The message after a redirect (signed in, project deleted…) is a note in the
  activity tray instead of a toast of its own.
- Jobs report `started_at`, `eta_s` and `counts` (`done`, `total`, `items`);
  a failed job's `error_code` is `cuda_oom` when the GPU ran out of memory.
  The SDK's `Job.events()` yields each change (`async for` on an
  `AsyncJob`); `visiofirm track` prints the frames done; the
  agent and MCP tool `wait_job` returns the counts and the error code.
- **Team workflow** in shared projects: images have a stage (new, in
  progress, submitted, in review, rework, done). Assign images from the image
  browser, to one person each or shared out, to annotate or to review. **My
  queue** and **Needs review** serve your assigned images first, then rework,
  then the pool; in a queue **Submit & next** and **Accept & next** move on.
  Opening an image claims it softly for ten minutes, renewed while it stays
  open: the others see *Ada is editing* and their queues pass it by, and it
  never blocks a save. **Skip** takes a reason, posted as a comment.
  Reviewers **Reject** with a category and a comment, filed as an issue, and
  the image goes to rework. Project settings, *Team workflow*: annotators per
  image, review off, sampled or every image, self-review, where skipped and
  rejected images go, a required reason to skip, and a per-person task
  limit. The image browser gains *Stage*, *Assignee*, *Editing* and *Issues*
  columns. See [Teams, queues and review](docs/guides/teams-and-review.md).
- **Issues**: a comment can be an issue, under a category (wrong class,
  missing object, extra object, inaccurate shape, other), pinned to a point of
  the image; the agents' review flags show and resolve among them.
- API: `/projects/{name}/assignments`, `/projects/{name}/queue`,
  `/projects/{name}/queue/next`, and `claim`, `release`, `skip` and `review`
  under `/projects/{name}/images/{file}/`; `?queue=` and `?stage=` on the image
  list; `kind` and `category` on comments; events `image.assigned`,
  `image.submitted`, `image.accepted`, `image.rejected`, `image.skipped`,
  `issue.created`, `issue.resolved` and `issue.reopened`, and
  `comment.reopened`. The SDK (`project.assign`,
  `project.queue().next()`, `image.skip`, `image.accept`, `image.reject`), the
  CLI (`visiofirm assign`, `visiofirm queue`) and the assistant and MCP tools
  (`assign_images`, `next_task`, `claim_image`, `skip_image`, `review_image`)
  follow.
- **Tasks and multi-task projects**: a project asks for one or more tasks,
  each with an annotation type (box, rotated box, polygon, image
  classification...), its own classes and its own exports. A **Multi-task**
  image project mixes boxes, rotated boxes, polygons and image classes on the
  same images. The editor has a task switcher above the image (<kbd>Alt</kbd>+1
  to 9), with the other tasks hidden, dimmed or in full; tools, classes,
  shortcuts and pre-annotation follow the active task. **Settings → Tasks &
  fields** adds, renames, orders, archives and deletes tasks.
- **Annotation-type registry**, a provisional plugin API: another package adds
  a type through the `visiofirm.annotation_types` entry point, and its objects
  are stored as geometry JSON without a migration.
- **VisioFirm JSONL** export, every task of every image in one file, and
  **VisioFirm Parquet** behind the new `parquet` extra
  (`pip install 'visiofirm[parquet]'`). A multi-task project exports a folder
  per task, each in its own format if you like.
- API: `/annotation-types` and `/projects/{name}/tasks`; `task_id` on every
  annotation, `task` and `geometry` on the ones written; `?task=` on the
  annotation, prediction, class and batch routes; `tasks` on project creation
  and exports. The SDK's `Client.annotation_types()` and `Project.tasks`,
  `task=` on its annotation and class methods and on `Box` and `Polygon`; the
  assistant and MCP tools `list_annotation_types`, `list_tasks` and
  `add_task`, and a `task` argument on the tools that read or write
  annotations; `visiofirm tasks` on the command line.

- **An organisation's webhooks from code**: `client.org_webhooks("field-lab")`
  (sync and async), `visiofirm webhooks --org field-lab`, and an `org` argument
  on the agent and MCP tools `list_webhooks` and `list_webhook_deliveries`.

### Changed

- The `export` and `export_dataset` tools are one: `export_dataset` takes a
  format per task, videos and the unified formats, and answers to both names.
- The `delete_template` tool asks for confirmation, as other deletions do.
- A token limited to some projects can no longer create or manage an
  organisation, read its members or administer the server, and the lists of
  projects, organisations, jobs, tokens, templates and conversations leave out
  what lies beyond its projects.
- An upload belongs to the account that started it (or, if it was started before
  this version, to the first that goes on with it); nobody else can open it, an
  administrator included.
- A read-only token is refused every change, where some routes only checked who
  was asking: uploads, comments, preferences, shortcuts, the image browser's columns, saved
  templates, cancelling a job, model endpoints, signing a browser out, renaming
  a passkey, disconnecting an agent and deleting a conversation. It may still
  revoke itself.
- Inviting an address that is already a member answers `409` instead of changing
  that member's role.
- `visiofirm discard` without a filter, and `visiofirm bulk discard_predictions
  --all`, need `--yes`. `--no-wait` prints the job's id alone.
- The SDK runs on httpx instead of requests. Answers still read as the 1.6
  dicts (`image["filename"]`) with a `DeprecationWarning` through 2.x, until 3.0;
  `json.dumps(answer)` needs `answer.model_dump()` now. Video frame numbers
  are ints (`frames[12]`; `frames["12"]` warns). The guide moved to
  `docs/guides/python-sdk.md`.

- scipy is a base requirement.
- Database migrations 0010 (annotation sets), 0011 (image comments), 0012
  (incidents), 0013 (team workflow: image stages, claims, issue comments),
  0014 (annotation tasks), 0015 (annotation attributes), 0016 (OCR), 0017 (video
  tracks), 0018 (schema fields), 0019 (prediction runs), 0020 (analytics), 0021
  (webhooks) and 0022 (keyboard).
  Existing images that were reviewed or carry annotations start *done*.
- The image browser's *Flags* column is now *Issues*, counting open issues
  and flags together.
- Logs are written to `logs/visiofirm.jsonl` (JSON lines, rotated at 10 MB,
  ten files) at `VISIOFIRM_LOG_LEVEL`, instead of one `VisioFirm_session_*.json`
  per run. A failed job's message no longer contains the raw exception.
- Pre-annotation stops when the GPU runs out of memory, instead of skipping
  every image after it.
- The editor's green banner, the video editor's toasts, `alert()` and
  `confirm()`, and the overlay that froze the page during an export are gone.
- The project types are now **presets**: a project with one task of the
  matching type. Migration 0014 gives every existing project that task and
  files its classes and annotations under it. A preset's exports and version
  digests are unchanged, byte for byte; its annotations gain `task_id`.
- Refused exports say "*setup type* projects cannot export as *format*" for
  video formats too, with the supported list.

### Fixed

- **Names in exports**: a comma, quote or line break in a class or file name
  stays in its CSV column, and `&` or `<` in a project, file or class name no
  longer breaks Pascal VOC XML.
- **Rows and XML whatever the names**: DOTA and KITTI write a name of several
  words as one underscored field, so its objects are no longer lost on import,
  and Pascal VOC, PAGE-XML and CVAT leave out the control characters that made
  a file unreadable.
- **COCO `area`** of a polygon or a rotated box, in image, video and COCO-Text
  exports, is what the ring encloses, no longer that of the rectangle around
  it, so objects fall in the right small, medium or large bucket.
- **Messages to a busy assistant**: a message or an approval sent while a turn
  is running is refused without staying in the conversation, and a turn that
  cannot start no longer leaves its conversation stuck as running. An approval
  is answered once, and *Stop* frees a conversation whose server was stopped
  while it was working. A new message cancels the calls an earlier turn left
  behind instead of running them, and tells the model that they may have run.
  The panel gives back the text of a message that could not be sent, and an
  approval that could not be sent can be given again.
- **An approval is for one call**: with a model endpoint that repeats the ids of
  its tool calls or gives none, approving one call no longer lets a later one
  run without asking.
- **Organisation names**: two that differ past 64 characters, in accents or in
  punctuation, or are written in another script, are no longer refused as the
  same one; only the same name, whatever its case, is.
- **Model downloads**: a model that cannot be downloaded gives a clear error.
- **Values PostgreSQL cannot store**, such as a NUL character in a
  transcription, are refused with a 400 that says what to remove, no longer
  reported as a server error. In an attribute, an item field or metadata such
  a value was accepted, and then broke every filter on the project; it is now
  refused on both databases, an import leaves it out and says so, and migration
  `0025_readable_json` removes the characters from what was stored before.
- **Forms no longer covered**: *Comment* and *Issue* stay in sight beside the
  assistant's button, and only the page's own header sticks to the top, so an
  organisation's header no longer hides the form under it.
- **Class names**: RT-DETR, YOLO and imports know the names COCO and Pascal VOC
  give the same class (`motorbike`, `aeroplane`, `sofa`, `tvmonitor`), so
  detections of a project's `motorcycle`, `airplane`, `couch` or `tv` are no
  longer dropped. An exact name always wins, and two classes of a file or a
  model never become one: the other is skipped. RT-DETR no longer
  stores a hot dog as `dog`.
- **OCR of a region** reads boxes drawn tight around a line: the engine sees a
  margin around them, and the box stays as drawn.
- **A busy SQLite database** no longer answers 500: reading never waits for
  another change, and a write that waited ten seconds answers 503
  (`database_busy`) with `Retry-After`. The pages send it again by themselves,
  so an edit is kept and tables do not stay blank.
- **Project settings**: after a class was added, renamed or removed on the Classes
  card, saving *Tasks & fields* offered to delete the new class, and the dialog
  this opened swallowed the next click, such as on *Make private*. The card's
  changes now reach the builder, which keeps its own unsaved edits.
- **Editor**: the Skip and Reject panels open in front of the image strip; the
  strip ends where the list does; the reading-order tool picks the line clicked,
  not the one whose rotation handle lies over it; the 3D panel shows all its
  fields and the depth model's name on a narrow screen.
- A tool asked with `confirm: "false"` went ahead: only `true` confirms now, and
  any argument that is true or false refuses anything else.
- A dry run could promise what the call then refused, such as removing an
  organisation's last owner; it now makes the same checks.
- A webhook's id told people who may not see it which project or organisation it
  belongs to. Those who may not change a webhook see only the scheme and host of
  its address, as chat services put a token in the path, and no longer the
  receiver's answers; a receiver that echoes the request no longer puts the
  signature in the log.
- The first saves after a server start, if several came at once, could be refused
  with *Unknown annotation type*.
- Webhooks: a success was sent again when the database was locked as it was
  recorded; a lock also paused every delivery for half a minute. Four receivers
  that hang held up the other webhooks for minutes: webhooks now take turns. On
  SQLite, the answer of a webhook deleted meanwhile could be recorded for the next
  one made.
- Webhooks and model endpoints refuse a cloud metadata address however it is
  written, the IPv6 one included. Each request, retries included, connects to
  the address that was checked, so a host name that changes its address in
  between no longer gets around it; nor can it lead an ordinary user's model
  endpoint into the local network. Public addresses reached through NAT64
  (`64:ff9b::/96`) are allowed, and a bare `::1` in `NO_PROXY` is honoured.
- Two owners removing each other at the same moment could leave an organisation
  without one.
- The `commit` tool wrote to a protected `main` for people the API refuses.
- A download that was cancelled, timed out or stopped by its progress callback
  left its `.part` file behind.
- A setting left out of a change was put back to its default. Changing the
  sign-up mode alone turned the two-step sign-in rule off, adding a member again
  without a role made a viewer an editor, one workflow rule reset the others
  (review included), and one incident setting reset the other. What is left out
  now stays, in REST, the SDK, the CLI and the agent tools; the same goes for the
  annotation layout and the image browser's. `visiofirm admin signup` takes
  `--no-require-two-factor` to turn the rule off.
- An organisation's last owner could be made an editor or a viewer, which left
  it with nobody to manage it.
- The `wait_job` tool told anyone with a job's id what that job was doing; it now
  answers for your own jobs only, like `cancel_job`.
- An SDK answer that counts as empty, such as a class list without classes, was
  false in an `if`.
- The API's description of an error (`ErrorResponse`) left out `request_id` and
  `incident`.
- **The editors' saves**: the image editor compares the annotation itself with
  what was saved, so an undo followed by a new edit is no longer taken for
  saved. Each annotation of an image keeps its own undo steps and unsaved
  edits, the next image is shown once it has loaded (or says why it could not
  be, with *Retry*), and the video editor keeps the frames of a save that is
  still on its way when you change video.
- **Saves that overlap**: a frame saved again while its first save is on its way
  is sent again, a frame the server refuses no longer holds the others back, and
  what you draw while a video or a submitted annotation is read again stays. A
  save sends the image as it was when you saved it. Text the OCR model reads
  after its box was saved counts as an unsaved edit.
- **Read-only tabs**: no way to edit (the class search, the palette, SAM, paste,
  the panels) changes or saves anything while someone else's annotation or the
  comparison is shown.
- A class merged or deleted in one task of a multi-task project is in the image's
  history with the objects of every task.
- **Small windows**: at 1280x720 every tool of both editors is in view, the
  annotation tabs have a row of their own, and a strip that scrolls shows it.
- **Accessibility of every page**: the menu, the project cards and their menus,
  and opening an image from the grid work from the keyboard; dialogs keep the
  focus inside, close on Esc and give it back; every switch says which choice
  is on; secondary text is darker. `npm run e2e -- a11y` opens each page and
  main dialog, checks it with axe and for cut, covered or native controls, and goes
  through the main flows without a mouse.
- **Layout at 1280x720**: the 3D box panel and the attribute bar keep clear of the
  tool rail, the task switcher and Compare's *Approve* are whole, the image
  list's headers stand over their columns, and a long form's buttons stay in
  view. Images that cannot be loaded say so, with *Retry*, and an empty project
  says it is empty.
- The editor no longer shifts up by a few pixels when something in it takes the
  focus, and an archived project's editor shows its bottom bar whole.
- **A deleted project leaves nothing behind**: its settings, the people's views of
  its images and the limits of tokens naming it stayed, so a new project could
  start with them, and a token limited to a deleted project opened any later one
  of the same name. They now go with it, an id is never given twice, and
  migration `0024_deleted_projects` clears what is left from before: a token
  older than the project it is limited to loses that project, so make a new one
  if it was meant to have it.
- *Approve* pressed while the item's fields were still being saved no longer says
  that they changed since you read them: their saves go one after the other.
- **Pages load nothing from another host**: the icons (Font Awesome 6.5.2), the
  Inter font and the API reference's Swagger UI come with the package, each with
  its licence, so every page works without internet and no third party learns who
  opens one. `/api/v1/docs` no longer sends the schema's address to Swagger's
  validator, and `/api/v1/redoc`, which always loaded from its maker, leads there.
- A 3D scene's thumbnail asked for during its conversion is an empty pixel with
  `202 Accepted` instead of `404 Not found`, and the grid shows the picture once
  it is drawn, without a reload. Closing the import dialog after an import no
  longer asks for an upload the server has already taken.
- **3D scenes**: the viewer draws the scene only when something in it changes.
  With a box in the scene it was drawn again with every frame, which kept the
  graphics card (or, without one, every processor core) busy.
- Two changes of one person's preferences made at the same time are both kept.
- The tool rail of a classification project works with the mouse too (zoom, reset,
  save, previous and next), and Esc lets go of a video outline of one or
  two points.
- **Importing COCO and other annotation files**: a dataset can hold files
  that are not annotations for this project. COCO's `captions_*.json` (no
  `category_id` or geometry), an annotation with a malformed box or polygon,
  and a `.json` or YAML file that is unrecognised or malformed no longer fail
  the upload preview (`GET /uploads/{id}/annotations`) or the import: unusable
  entries are skipped, the rest of the file and the dataset still import, and
  the server logs one summary warning per file with how many entries were
  skipped and why. The preview's `AnnotationSummary` gains `ignored_files`
  (filename, reason, skipped and total entry counts), shown under *Skipped
  annotations* on the new-project page and returned by the SDK's
  `inspect_upload`; wholly ignored annotation files are also listed in the
  project's skipped files after import. This covers semantic label maps
  (`classes.json`, malformed masks) and YOLO configs without names too.

- **Batch writes are one transaction**: `POST /projects/{name}/annotations/batch`
  stores every image of the request or none, and its events are sent only once
  it is stored. Before, a failure part way left the first images written. The
  work on a label map's pixels comes before the transaction, so a large batch
  does not hold up other people's saves on SQLite.
- **Two writers changing the same images** take them in the same order, so on
  PostgreSQL they wait for each other instead of ending in a deadlock. A write
  that has to give way there all the same answers 409, nothing stored, not 500.
- **Bulk actions** store whole batches of 200 images. A cancelled or failed job
  reports, and announces, exactly what it did; deleting images removes their
  thumbnails, depth maps and converted scenes too.
- **Bulk exports no longer pile up**: a built archive is removed after a day,
  and a project keeps its newest five. An export still being built or
  downloaded is never removed, and one that is refused leaves nothing behind.
- **Dates compare as moments** in column filters, `field` rules and column
  sorts, on SQLite and PostgreSQL alike, where they compared as text and
  `23:30-05:00` came before `20:00Z`. A bare date is its whole day in UTC, and
  `updated` *after* a date no longer includes that date. An offset from UTC of
  16 hours or more, which PostgreSQL cannot read, is refused when it is saved.
- **Versions keep label maps**: a commit of a Semantic Segmentation project
  recorded each class's bounds but not its pixels, so a change inside them
  went unseen and a tag could not be exported. Versions committed before this
  cannot give back pixels they never had, and say so; commit again to have one
  that can. Merging a branch is one transaction as well.
- **DOTA's difficult mark** travels through a class's true/false attribute
  `difficult`, in both directions; it was dropped on import and written as 0.
  Without that attribute the import's result says how many marks were dropped.
- **Pages sorted by name** in a video project came round again and again when
  followed by cursor, and class balance cut an example image's name at a `#`.
- Comparing versions (`GET /versions/diff`) stores nothing: each look at a label
  map with uncommitted changes kept a copy of it for good.
- **Large projects**: listing, exporting or bulk-editing more images than a
  database takes parameters (32,766 on SQLite, 65,535 on PostgreSQL) failed,
  and so did a video of that many frames. Recomputing custom columns works in
  batches (100,000 images in seconds rather than minutes), class balance is
  counted by the database, project lists and image pages no longer ask for each
  project's statistics or each reviewer one by one, and reads that take long
  no longer hold up other requests.
- Merging a branch into `main` refreshes the custom columns of the images it
  changed, and the class balance of a video project with several tasks counts
  one task's frames only.
- Counts in custom columns could stay at their old values when annotations were
  saved while the columns were being recomputed.
- **Windows**: comments showed the image's full path instead of its name, text
  read by Tesseract lost its accents, and a bug report or support bundle could
  keep part of a user name that has a space in it, or the cache folder's path.
- The async SDK reads and writes files on a thread, so a large upload or
  download no longer holds up everything else on the event loop.

### Known issues

This is a beta. These faults are known.

- **Evaluating a video run** also reads the predictions nobody has accepted yet,
  in tasks annotated on the timeline. Accept or discard them first.
- **A new comment, invitation or other addition** that meets a SQLite database
  held by another change for over ten seconds is refused, and has to be sent
  again by hand. For several people at once, use PostgreSQL.

## 1.6.1

### Changed

- **One slider everywhere**: every slider in VisioFirm (brush size and
  opacity, the predictions confidence filter, the pre-annotation threshold,
  export split ratios, frame rate, display preferences, 3D point size) is
  drawn the same in every browser, with a filled track and its value beside it.
- **Semantic segmentation**:
  - The brush size is relative to the image, from 1 pixel to a tenth of its
    longer side, with fine steps at small sizes. Ctrl+scroll resizes the brush.
  - Opacity runs from fully transparent to fully opaque.
  - The tool strip is tidied into brush settings and view settings.
  - The eraser clears only the class picked in the class list, so masks that
    touch or overlap it stay. Picking a class makes its pixels pulse, and they
    stay highlighted while the eraser is in hand.
- **Shift and drag pans** the image and video canvases, with a hand cursor,
  whatever tool is in hand.
- Ctrl+scroll, pinch and Ctrl with +, - or 0 no longer zoom the page; the
  browser's menu still does.

## 1.6.0

### Added

- **3D scenes**: annotate point clouds and meshes (PLY, PCD, LAS/LAZ, STL, OBJ,
  GLB) with 3D boxes. The viewer is levelled on the scene's floor without
  touching the file's coordinates; boxes are placed with "Add a shape",
  selected by click and fitted in the Top, Side and Front views with
  oriented-box handles and a rotate button. Exports to KITTI and nuScenes.
- **A new project page** (`/projects/new`) replacing the creation dialog: a
  searchable catalogue of project types by domain, with a preview of each.
- **Workspaces**: a switcher in the top bar (personal, each organisation, or
  all), workspace emblems, and invitations by email or link with a role and
  an expiry.
- **Admin console** (`/admin`) for install administrators: overview, usage,
  users, organisations, projects, access and sign-up policy, agents, system
  and audit log. The same reach from the API (`/api/v1/admin`), the SDK
  (`client.admin`), MCP and the CLI (`visiofirm admin`), with clear refusals
  for anyone who is not an administrator.
- **Semantic segmentation** projects: a class for every pixel. Paint the label
  map with a brush, an eraser, a fill bucket, a polygon fill or one SAM click,
  with "unlabelled only" to keep what is labelled; each stroke is one undo
  step and one draft save. Redo (<kbd>Ctrl</kbd>+<kbd>Y</kbd>) in every editor.
- Pre-annotation for semantic projects with UperNet ConvNeXt-T and
  SegFormer-B0 through `transformers`, and the YOLO26 `-sem` weights with the
  `ultralytics` extra; model classes are matched to the project's by name.
  Open-vocabulary detectors paint their masks into the map.
- Label PNG (Pascal VOC style, with `classes.json`) and COCO-Stuff RLE export
  and import; `GET`/`PUT .../images/{file}/mask`, `Project.label_map` and
  `Project.set_label_map` in the SDK, and `segment(mask=True)`.
- The agent's `get_annotations` reports a semantic image's labelled fraction,
  and `segment` paints a class on it.
