# Architecture

VisioFirm is a computer-vision annotation tool that runs two ways from one
codebase: a single annotator on a laptop (`pip install visiofirm && visiofirm`,
no services, no configuration) and a multi-user server. Everything below exists
to keep both true at once.

## Layers

From the top down. A module imports only from the lines below its own;
`lint-imports` checks it against `.importlinter`.

| Layer | Packages and modules | What it holds |
|---|---|---|
| Entry points | `cli`, `create_app`, `routes`, `templating`, `__main__` | the command line, the application, the server-rendered pages and the session forms |
| Interfaces | `api`, `agent` | REST routers that validate and delegate (`api/v1`), errors over HTTP (`api/errors.py`), the assistant and its tools |
| Services | `services`, `preferences`, `projects`, `exporter`, `preannotator`, `blindtrust`, `auth_client`, `imagedownloader`, `imageplot`, `imageremover` | orchestration: jobs, pre-annotation, importing, exporting, tracking; the Python helpers |
| Access and models | `accounts`, `inference` | sign-in, sessions, tokens, invitations, administrators, who may open which project; device policy, segmentation, detection, depth, CLIP |
| Platform | `observability`, `plugins`, `events`, `audit`, `storage` | logs and incidents, extension points, the event bus, the audit trail, where media lives |
| Database | `db`, `migrate` | engine, Core schema, Alembic migrations, repositories; settings by scope |
| SDK | `sdk`, `client` | the Python client over the same `/api/v1`: a module per feature in `sdk/_async`, from which `tools/sync_sdk.py` writes the blocking `sdk/_sync` |
| Contracts | `schemas`, `schema`, `annotypes` | the only HTTP contract, a pydantic module per feature; tasks, classes and fields of a project; the annotation types |
| Base | `core`, `domain`, `errors`, `config`, `shortcuts`, `version` | what every layer shares: actor, days, keys, fields, geometry, binary layouts; the editors' actions and their keys; frozen dataclasses (`BBox`, `Polygon`, `Annotation`); the exceptions |

A route, a tool of the assistant and a command of `visiofirm` that do the same call the same function of `services`,
which checks, stores and sends the event: `class_changes`, `organisations`, `uploads`, `project_creation`. A route
keeps what is HTTP, and `lint-imports` keeps `agent` and `cli` from importing `api`.

The assistant's tools are in `agent/tools`, a module per feature with its `TOOLS`; `listing.py` puts them together,
`calling.py` runs one. A tool asks for the rights its route asks for: `tests/assistant/routes_of_tools.py` holds each
against its route. A conversation is in `agent/chat`: `conversation`, `approvals`, `turn`.

The browser's sources are in `static/ts` and `static/css`, bundled to `static/dist`.

Two rules keep the layers honest:

- **pydantic at the boundary, dataclasses within.** `schemas` validates what
  clients send; `domain` is what the rest of the code passes around. Anything
  crossing HTTP has a pydantic model; nothing internal does.
- **Importing the app must not import torch.** `create_app()` pulls zero
  machine-learning dependencies. That is what lets the platform install be
  ~300 MB (~500 MB on Linux) against ~1.6 GB and more with the models, and it is enforced by the inference
  registry describing backends without importing them.

## Extension points

Each is an interface with a default that needs no configuration, and a second
implementation that a larger deployment swaps in.

| Seam | Default | Alternative | Selected by |
|---|---|---|---|
| storage | one SQLite file | PostgreSQL | `VISIOFIRM_DATABASE_URL` |
| `services/jobs.py` `JobBackend` | in-process threads | Redis queue + `visiofirm worker` | `VISIOFIRM_JOB_BACKEND` |
| `inference/registry.py` `Segmenter` | SAM 2.1 tiny via `transformers`, or EfficientSAM3 | either by name, or your own | `segmenter` on the request |
| media transfer | uvicorn streams the file | nginx via `X-Accel-Redirect` | `VISIOFIRM_MEDIA_ACCEL_PREFIX` |
| model catalogue | RT-DETRv2 names in `inference/registry.DETECTORS`, plus ultralytics' asset registry when that extra is installed | — | `services/server_info.models()`; for jobs, what the workers have: `services/abilities.py` |

Adding a segmentation backend is a dataclass entry plus a class with one
method; it registers only when its imports resolve, so an optional dependency
never breaks the install.

### Plugins

A plugin is a function that receives the registry of `visiofirm/plugins.py` and
adds to its hooks; that file lists them. What the core offers a plugin beside
the hooks, so that both follow one rule. What is called provisional may still change its form in a minor release:

| For | Use |
|---|---|
| refusing access to a project | return `plugins.Refused("main is protected: work on a branch")` from a `project_authorizers` hook. The API, the pages and the SDK show the reason. `False` still refuses, without one. |
| knowing what somebody is about to do | the fourth argument of a `project_authorizers` hook, `(folder, user_id, write, action)`. `plugins.ProjectAction` lists the names: `annotate`, `branch`, `media` (adding and deleting files), `export` (taking a copy out: exports, image archives, kept exports), `settings` (settings, layout, webhooks), `review`, `approve`, `admin`. `None` is any other read or write. VisioFirm itself asks no more of a member for `media`, `export` and `settings` than for another read or write; a plugin may. A job that waited is asked about again when it starts. |
| having the labelling guide read first (provisional) | a `guide_first` hook, `(folder, user_id) -> bool`: true for whoever must have confirmed the current version of the guide before they annotate. Until then the server refuses what changes pictures, annotations, runs or versions, from the page, the API, the SDK, the tools and jobs that waited. Free stay reading and what looking at an image works out, comments, and setting the project up by whoever has that right: guide, classes, tasks, fields, columns, settings, templates, webhooks. **On purpose exempt too** is what acts for no account: the local command line and `VFProjects`; the command line of a server goes through the API. `GET .../guide` says `required`. Without a guide nothing is refused. |
| a card in a project's settings (provisional) | a `settings_panels` hook, `(folder, user_id) -> SettingsPanel \| None`, with `key`, `title`, `body`, `icon` and the address of a `script` module. `body` is text unless it is a `markupsafe.Markup`: build it with `Markup("<p>{}</p>").format(name)`, which escapes the name. Where a hook raises, the page stands, and a card in its place names the incident. |
| a sign-in page of its own | `accounts.attempts.begin(request, "ldap", username, user_id=…, account=…)`, the last two when the account is known here, before the password is checked, then `right()`, `wrong()` or `cancel()`: the [limit on wrong passwords](security.md#guessing-passwords) |
| calling an address that people save | keep `accounts.administrators.may_lead_inside(url)` with it, and send with `core.netguard.client(url, local=kept, timeout=…)`, which checks every connection, redirects included |
| counting the work people do, not each save | `goes_on` in the details of `annotations.saved`: true for a draft that goes on from the same person's last draft of that image or frame, of which the history keeps one line. It is missing on the first draft, and on one made after an approval, after somebody else's save or after half an hour; on an approval; and on several frames saved together. Leave these out of a log or a count, but not where each save matters, as for undoing an agent session. |
| sending an event of its own to webhooks | `services.webhooks.queueing.queue_delivery(webhook_id, event.action, queueing.event_payload(event))`: signed, retried and logged like the core's own |
| work that runs beside the server | `registry.startup` and `registry.shutdown`, which run in `visiofirm worker` too, before its first job. `app.state.worker` tells them apart; work that only one process may do has to be claimed in the database, as with several servers. |
| an absolute link | `config.public_url(request)`: `VISIOFIRM_PUBLIC_URL`, or the address of the request |
| object storage | `registry.storage`, with `fetch_to(path, target)`, `upload(path)` and `delete_many(paths)`. Set `registry.open_storage` to a function that opens it: the server and the worker call it at their start, a command or a script that deletes files when it needs it. Where the storage is set up but cannot be opened, answer one that raises `StorageUnavailable`, not `None`: files would be taken for lost, and deletions leave them in the storage. `fetch_to` writes the file kept for `path` to `target`; it raises `FileNotFoundError` for a file the storage does not have **and for a path that is not its own**, such as one outside the projects folder, and any other error for an outage. `delete_many` answers the paths it still has, each with the reason, and raises for an outage; with no path at all it raises if it is known not to work. Deleting a project ends there, with its record kept, if a file stays. All three are required: once the start hooks have run, the server and the worker refuse to start with a storage that lacks one. |

## Tenancy

Projects belong to an organisation, not to a user. `db/organisations.py` holds the
whole model: `organisation`, `membership`, and `project.org_id`, the
organisation that owns a project. One database holds them with the annotations
of every project, so "who owns this folder?" is one row of `project`.

Signing in creates a personal organisation, so the single-annotator install
never meets the concept. Enforcement is one function, `accounts/access.py::open_project`,
and the HTTP method decides whether membership or the editor role is required;
every route that takes the `Projects` dependency is covered by construction.
Roles and the 404-not-403 rule are documented in `SECURITY.md`.

## Storage

One database, selected by `VISIOFIRM_DATABASE_URL`. Unset, it is a single
SQLite file in the cache directory, which is what a laptop install uses and
needs no driver or configuration. A server points it at PostgreSQL:

```
VISIOFIRM_DATABASE_URL=postgresql+psycopg://visiofirm:…@db/visiofirm
pip install 'visiofirm[postgres]'        # or docker compose --profile postgres up
```

The schema is defined once, in SQLAlchemy Core (`db/tables/`, a module per
feature), and rendered for whichever dialect is configured. The repositories
still write their own queries -- Core is the dialect layer, not an ORM. Alembic
owns the upgrade path and runs from inside the package on startup, so an
installed copy migrates itself without the operator running a command. An
upgrade is one transaction, with all its revisions: broken off, it leaves the
database as it was, and starts again from there. So a revision commits nothing
itself. Of several servers that start at once, one upgrades and the others wait
for it.

Before 1.4 each project carried its own SQLite file. That made "which projects
may this account open?" a directory walk, cross-project questions
unanswerable, and PostgreSQL impossible. Projects are now rows, and everything
below them is keyed by `project_id`. `db/legacy.py` reads an old install once
on first start -- accounts keep their ids and API keys, annotations keep their
reviewers -- and renames the old files to `*.imported` rather than deleting
them.

The annotation schema deliberately uses **one table for annotations and model
predictions**, separated by a nullable `confidence` -- `NULL` means a human drew
it. The previous design had two tables with identical geometry, which forced
every read, write and delete path to be written twice.

No file of a project is without a record for long, and none is lost, whatever stops the server. A process that
puts files in a project's folder writes each of them, with where it comes from, in a journal under `tmp/placing`
before it is there (`services/media/journal.py`), and holds the journal's lock as long as it lives. At a start,
`services/media/broken_off.py` reads the journals nobody holds: files with a record stay, and are sent to the
object storage if it lacks them; the others go back to their upload. It touches no file that a journal does not name: those of earlier
versions are listed by `visiofirm db status` (`services/media/strays.py`).

Measured limits on SQLite, so the trade-off is explicit rather than assumed:

```
annotation saves into one project (WAL)
   1 writer   0.22 ms median   2588 saves/s
  64 writers  3.43 ms median   1264 saves/s   p95 68.59 ms
```

Throughput falls past four concurrent writers -- SQLite serialises writers --
but that ceiling is far above what human annotation generates. The reason to
move to PostgreSQL is not throughput: it is a second application instance,
which SQLite's file locking does not survive, and backups that are not a file
copy.

SQL belongs in `db/`, against the tables in `db/tables/`. `accounts` and `observability` have their own,
and `lint-imports` lets nobody else begin. A project's are in
a module per feature (below), organisations' in `db/organisations.py`, accounts' in
`db/users.py`, which is given a password's hash and never the password, and
stored settings in `db/settings.py`, wrong sign-ins in `db/attempts.py` and the
addresses the server may call in `db/saved_addresses.py`, templates that people saved in `db/templates.py`. `db/project_schema.py` builds a project's schema
document from its tables and records each version of it, `db/schema_tasks.py` stores the tasks and classes of a new one and
`db/schema_values.py` changes the answers already given; `services/project_schema/` reads, checks and applies a whole one. What a project's queries share, its id, task
and image ownership, is the `ProjectScope` of `db/scope.py`. A `ProjectRepository` gives what each feature
stores as an attribute over that scope: `repo.project` (`db/projects.py`: name, layout, labelling guide),
`repo.tasks` (`db/tasks.py`) and `repo.classes` (`db/classes.py`; `db/class_edits.py` changes everything
labelled with a class), `repo.images` (`db/images.py`), `repo.browser` (`db/image_browser.py`: a page of the
images in any order, their number and the place of one), `repo.depth` (`db/depth.py`), `repo.annotations`
(`db/annotations.py`), `repo.predictions` (`db/predictions.py`), `repo.sets` (`db/annotation_sets.py`: what each
person drew on an image several annotate), `repo.text` (`db/ocr_text.py`), `repo.videos` (`db/videos.py`: a frame is
an image row of its own), `repo.tracks` (`db/tracks.py`), `repo.answers` (`db/answers.py`: answers to the fields, and a video's events and
segments), `repo.commits`, `repo.refs` and `repo.blobs` (`db/commits.py`, `db/refs.py`, `db/blobs.py`: versions),
`repo.saves` (`db/saves.py`: the log of saves), `repo.flags` (`db/flags.py`), `repo.comments` (`db/comments.py`), `repo.embeddings`
(`db/embeddings.py`: a vector of each picture, to find those alike), and what is counted: `repo.statistics`
(`db/statistics.py`), `repo.class_tallies` (`db/class_tallies.py`), `repo.activity` (`db/activity.py`: each person's work
and each day's), `repo.uncertain` (`db/uncertainty.py`) and `repo.evaluations` (`db/evaluations.py`: what a run predicted
beside what is final, and the results). `services/analytics/` and `services/evaluation/` have a module for each measure
that they make of these. Which annotations a bulk change means is
an `AnnotationScope` (`db/annotation_scope.py`).

One browser has one session for all its tabs, so an open page says for whom it was made: every request of `core/http.ts`
has the header `X-VisioFirm-Page-User`, and a form or a beacon `page_user` in its address. `api/page_person.py` refuses it with
401 `another_account`, before anything is read or written, when the session is somebody else's. What names nobody passes: a
token, the SDK, a script. A page that sends a request by another way than these names its person itself (`pageUser` and
`forPageUser` in `core/session.ts`).

An exporter reads an `ExportSource` (`annotypes/export_source.py`), a protocol that a `ProjectRepository` and a
`Snapshot`, the project as a commit has it (`services/versions/snapshots.py`), both satisfy. A snapshot extends no repository: what
it doesn't hold can't be asked of it, only of `source.live`, the project of today.

Whoever changes annotations first takes the locks, then reads what the change depends on, and stores the change, the
decisions about predictions and the line in the log in that one transaction. The order is the same everywhere, so that two
writers wait for each other and never for each other's locks: the branches of its versions (a commit or a merge only), then
the project (`ProjectScope.changing()`, for classes, tasks, columns, new images and frames, its own deletion and each part of an import only), then all its images at once in the order of
their ids (`ProjectScope.holding()`), then an agent's session, whose journal says what was there, then the tracks that the
objects name, at once in the order of their ids (`repo.tracks.hold`), then the project's tasks, which stay until the
objects under them are stored (`repo.tasks.hold`), then what hangs on the images
(annotations, people's sets, answers, assignments, the video whose columns follow, and the columns themselves, which stay
until their values are stored), and last the prediction runs whose counts
change (`RunCounts` in `db/runs.py`). Whoever stores an object that names a track compares its class with the held
track's (`services/track_links.py`); an object that the image has already with a track of another class may stay. An undo or a
merge brings back the tracks its objects had (`services/versions/tracks_back.py`). Whoever changes a whole track (`services/whole_tracks.py`, `video_tracks.py`) holds all frames of its video first, compares the tags it was given (`services/etags.py`), and does it in that one transaction; it never asks for a frame once it has a track. A tracking run holds every frame of its span at once. A change of many finds its images first, holds them, and reads again: `changing` and
`saving` in `db/annotation_scope.py`, `services/annotating/locking.py` in the services, which also keeps the agent's undo journal. An
`If-Match` is compared, and the new `ETag` read, while the image is held. On SQLite, whose one writer has the whole
database, the same blocks begin with `BEGIN IMMEDIATE`. An answer put together from several reads that belong
together is read `at_one_moment()`. What a new row names is held, and looked for, before the row
is stored: a deletion waits, or was first and the answer is a 404. A foreign key that refuses a row all the same is a
fault of ours, a 500 with an incident.

Which picture of a video a frame is, `services/media/frame_times.py` alone knows. Where the rate varies, `video.frame_times`
has the second of each picture, measured once when the video is added, and frame `n` is the `n`-th. It is `NULL`
at a constant rate, and for videos from before it was kept: frame `n` is then the picture shown at
`(n + 0.5) / fps`. `Pictures` reads that picture for trackers, exports and the assistant, and
`GET .../videos/{id}/frames` tells the page where to go for it, as `seek_to`: that time at a constant rate, and else
20 ms after the picture begins, since Chromium shows the next one long before the end of a pause that a keyframe
follows. Where the pictures are in the file of a video from before is measured once, when an export or an import first
needs it, and kept in `video.picture_times`, which is empty (`[]`) at a constant rate and `NULL` until then: its frames stay
what they were. Until then the page goes by what is stored in the file, read once by each server process. All times
count from where the file begins, also when the pictures there are damaged; a browser counts from the first that is
whole, so `beginning_is_damaged` tells the page not to go by it. `video/browserPictures` alone goes to a time in a
video, and compares that of the picture it got with that of the frame. Where they differ `video/serverPictures` asks
`GET .../frames/{n}/picture` for the right one, and for all of a video that the browser cannot play, or fails at
once. `video/player` has them behind the same two calls (`Source`), asks for one picture at a time and alone decides
whether one that comes is shown; what it knows of a video is one object, made anew for the next. Exports and CVAT files name a picture by its place in the file:
`FrameTimes.place` and `frame_at` go from one to the other.

A change of a task, a class or a column is made inside `ProjectScope.changing()`, which locks the
project before it reads, and stores the schema's next version (`record_change`) before it lets go; one that also changes objects locks the images next, as late as it can, since everyone
who saves then waits. A change of more than 200 images leaves their custom columns to a job that starts after
the commit: `db/columns/stale.py` stores that they are left, and a server looks when
it starts and every half minute, on the thread that looks for webhook deliveries, for those that nobody has worked
on for five minutes (`services.columns.refresh_left`). `db/runs.py` has prediction runs, and
`db/columns/` custom columns, whose values are worked out when an item is saved and stored, so that
a sort or a filter on one is a query. A filter of the image browser is a tree of rules in
`db/filters/`: each kind of rule is a class that knows its own SQL condition.
`services/filter_rules.py` makes these of what a person asked for, one function per key, and
refuses what the project does not have. Plugins import `Role` and
`get_organisation_store` from `visiofirm.db.organisations`, `get_account_store`
from `visiofirm.db.users`, and every table from `visiofirm.db.tables`. The test
suite runs unchanged on both backends, and CI runs it twice.

## 3D annotation

A `3D Bounding Box` project annotates ordinary photographs with metric boxes.
`inference/depth.py` dispatches to one of two backends, both of which return
**metres** rather than disparity or a normalised map — that is the fact the
whole feature rests on, because it means the image can be unprojected without
a calibration step.

MoGe-2 (the default, vendored under `inference/moge/`) also returns a validity
mask and the camera it inferred for the shot. The YOLO26 depth heads return
depth alone and saturate near 51 m, so they are the fallback rather than the
default.

```
image ──► depth (metres) ──► cache as 16-bit PNG ──► unproject ──► point cloud
             + mask            0 means "no estimate"      │
             + camera        ────────────────────────► inferred camera,
                                                       or assumed 60° hfov
```

The cache is a PNG rather than the float32 array it came from: a 1080p map is
8 MB raw and a few hundred kilobytes as PNG, and 65 535 steps across a scene's
depth range is finer than the estimate itself. The two numbers that undo the
quantisation live in the `depth_map` row beside it.

A box is stored as its true centre, three extents and three angles (yaw,
then pitch about the box's width axis, then roll about its length axis), in
the camera frame (+x right, +y down, +z forward). A single view does not
measure pitch or roll, so fitted boxes start level and the annotator turns
them. KITTI's format carries yaw only and drops the other two; nuScenes'
quaternion carries all three. That frame is KITTI's camera frame, so the
exporter relabels rather than rotates — `services/exports/scenes.py` holds both
conversions, because KITTI orders dimensions height-width-length with `y` at
the bottom face while nuScenes orders them width-length-height in a different
frame with a real-first quaternion, and each is silent when written backwards.

The browser's libraries, three.js, Plotly and driver.js, come from npm at an exact
version and are bundled; the fonts and Swagger UI are under `static/vendor/`.
Nothing loads from another host: `pip install visiofirm` has to work without a
network. `static/dist/LICENSES.txt`, written by the build, has every licence. No page
loads anything from another host, which would also tell that host who visits:
`tests/test_offline_pages.py` reads the sources for it, and `npm run e2e -- a11y`
checks every request of every page.

## Front-end

TypeScript in `static/ts`, checked by the TypeScript compiler and bundled by esbuild
(`tools/build.mjs`) to `static/dist`: one script per page of `static/ts/pages`, what pages share in
chunks, and the style sheets. The output is committed, so `pip install visiofirm`
ships a working UI with no Node toolchain; it is the same on every system, and CI
rebuilds and fails if it is stale.

A template names an entry, never a file: `{{ script("imageEditor") }}`, `{{ style("base") }}`.
`visiofirm/assets.py` reads the names from `dist/manifest.json` once at start. A
bundled file has a hash of its content in its name, so browsers keep it for good;
every other static file is checked before it is used again. Text is sent as gzip,
compressed the first time it is asked for and kept in memory: nothing to build,
ship or write, and the same from source, from a wheel, in Docker and offline.

Imports go one way: pages, then features, then `ui`, then `core`. `npm run check`
fails on any other, on a circle, and on a file outside these folders:

| Folder of `static/ts` | What is in it | What goes there |
|---|---|---|
| `pages/` | one short file per page, named as in `{{ script("…") }}` | the entry of a new page: it imports what the feature starts |
| `editor/` | the image editor: pointer, tabs, saves, those it makes by itself (`autosave`, on the timer of `shared/autosave`), approving, the queue (`workflow`); `startUp` wires the page | a part of the image editor |
| `editor/state/` | what the rest of the editor reads: the image in view, the selection, the tool and the task in hand, the view, what is visible | what more than one part of the editor has to know |
| `editor/draw/` | how each shape is drawn, for `editor/drawing`, which draws the canvas; what moves on it, and what is kept drawn (`sheets`) | how a new shape looks |
| `editor/views/` | an image's views besides its photograph: depth, 3D and 3D scenes, with the box panel | |
| `editor/dialogs/` | the page's dialogs: import, export, pre-annotation, accepting predictions | a new dialog |
| `editor/panels/` | the panes beside the canvas: object, fields, text (`ocr`), history, details and comments (`side`) | a new pane |
| `editor/tools/` | the toolbar, and what each tool does with the pointer | a new drawing tool: a `Press` (`gesture`), named in the table of `editor/interaction` |
| `editor/shared/` | what both editors use: the saves behind the chip, item fields, attribute mode, the guide, panning | what the video editor needs too, without the image editor's state |
| `video/` | the video editor: player, pointer, edits, saves, also by itself (`autosave`), tracking; `startUp` wires the page | a part of the video editor |
| `video/state/` | what the rest of it reads: the clip, the frame in hand and its annotations, the selection, the tool, the view, the range, the tracks | what more than one part of it has to know |
| `video/draw/` | how the canvas and each shape on it is drawn | how a new shape looks |
| `video/timeline/` | the timeline: its scale, its rows (`layout`), drawing them, the pointer on it | what the timeline shows |
| `video/items/` | the video's own fields, and its events and segments: marking, their panel, saving | |
| `scene3d/` | the point cloud viewer, its box views, the camera, the scene file | what draws or reads 3D, whatever page shows it |
| `project/` | webhooks, analytics, runs, the Import dialog and its drop zone | anything about a whole project |
| `project/dashboard/` | the cards, and the dialogs of their menus | an action of a card |
| `project/create/` | the new-project page: the type or template chosen (`choice`), and what follows it, a file per part of the page | what a new project can be made from |
| `project/settings/` | the project's settings page, a file per card; what they share is in `state`, and asking before unsaved changes are left in `cards` | a new card: a form is `saveForm()` |
| `project/schema/` | the settings page's Tasks & fields: the document in hand (`state`), the builder's lists and dialogs, the JSON tab, saving; `merge` puts together what two people changed since both read it, for the cards and the class dialog alike | a new setting of a field or a column; how it is merged, if not as a whole: a rule in `merge` |
| `project/browser/` | the image grid: what is asked for (`filters`), the images that match (`source`), those ticked (`selection`), how they are shown (`view`), the one opened (`opening`); its columns, the filter builder and bulk actions | a bulk action: a row of `bulkChoices`; a rule to filter by: `filterRules` and `filterControls` |
| `account/` | sign-in, security, preferences, shortcuts, organisations, the workspace switcher | a page of the settings |
| `admin/` | the console: a file per section, listed in `console`; their requests (`requests`) are given up when another section is opened | a new section |
| `assistant/` | the chat panel: which conversation it is (`chat`), what is said in it (`conversation`), its messages, approvals and files; its settings | a kind of message, in `messages` |
| `tour/` | the guided tours | |
| `ui/` | widgets: dialogs, selects, tooltips, the tray, the save chip | a control that more than one feature shows |
| `ui/fields/` | a widget per field type, their form, and what a project's schema says of fields and columns | a new field type |
| `ui/keyboard/` | the actions and their keys, the palette, the shortcuts card | |
| `core/` | the API client, types, preferences, error reports, DOM, day and key helpers | what needs no widget |
| `core/annotypes/` | what the editors do for each annotation type, and how shapes are drawn | a new annotation type |

A feature does not import another; what two need goes down to `ui` or `core`.
The few pairs that may, each in one direction, are in `tools/imports.json` with
the reason. Exceptions could be listed there too; none is left.

TypeScript is `strict` everywhere. No file is over 500 lines. A page's template that would be is
a page of `{% include %}` with its parts in a folder of its name, as
`templates/image_annotation/`.

Style sheets are bundled like the scripts: `static/css/<name>.css`, which a page asks
for with `style('<name>')`, is a list of `@import`s where it would be long, with
its parts in a folder. `theme.css` is on every page: the tokens, the controls,
then a file per part of the pages. Where two rules disagree the later wins, so
a new part goes last, and a rule for one page into that page's own sheet.

What a page needs only sometimes loads then: three.js with the 3D view, driver.js
with a tour, Plotly with a project's overview. Import such a part through
`loadPart()` and give its failure to `notifyError()`: a page opened before an
upgrade asks for a file that is gone, and is told to reload.

Function names are kept in the bundle, and source maps are beside it. The
incident page names the source file and the line of a browser's error
(`observability/browser_stack.py`); a browser downloads a map only when its
developer tools are open.

The image editor's state is read as plain fields, `selection.annotation` or `viewport.zoom`,
since the canvas reads much of it for each drawing, and is read-only to the types. It changes only
through the functions beside it: `select()`, `setAnnotations()`, `takeTool()`, `zoomBy()`.
An edit of a shape starts with `pushToUndoStack()`, which says whether it may be made.
Who may only look has `inView.readOnly` in the image editor and its 3D views, and `writable` false
in the video editor (`video/state/page`): `.is-readonly` takes the tools away, in one rule of `theme/editorPanels.css`.

The canvas is drawn on the next frame after something changed, and not at all while
nothing does. Those functions ask for it with `requestDraw()` (`editor/state/redraw`), so
code that uses them never does; state of its own that the canvas shows asks for itself.
Annotations changed in place without `pushToUndoStack()` need `annotationsChanged()`, which
also drops what is worked out from them, such as the rectangle each shape lies in
(`editor/placed`). What moves by itself calls `goesOn()` (`editor/draw/motion`) each time it is
drawn. From 500 shapes on, those that hold still are kept drawn (`editor/draw/sheets`):
`requestMoving()` says that nothing else changed, and is only an economy.

The video editor keeps its state and asks for a drawing in the same way (`video/state/redraw`),
for the canvas, the timeline, or its playhead alone: the rows are kept drawn, so a video that
plays copies them. `annotationsChanged()` has them made anew. `video/player` alone moves the
frame in hand (`seek()`, or a frame the video presents), and `video/picture` knows which frame
the picture on the canvas is of: until the two are the same, the canvas shows the annotations of
the picture, and nothing is edited (`canEdit()`). What the server refuses of a video is marked in
`video/state/refused` until a save takes it; `video/refusals` says where it is. Each save of a
frame is checked against its tag in `video/state/versions`, beside what this page may itself have put there: a frame
changed by anyone else is asked about (`video/conflicts`). What has the server change stored objects
without a save goes through `video/changes`: the saves of the video wait for its answer, and the objects here, those
still to be sent and those that undo brings back are changed as well. A whole track is changed in one request, and so is its undo
(`video/trackEdits`, `video/wholeTracks`): both under the tags of the frames it is on. In every editor a refused save is asked about by
`editor/shared/conflict`, and "Overwrite" is over what was asked about, by its tag; "Compare & merge" is `editor/shared/merging`
(`matching` tells which object is which), and `editor/tools/mergeMasks` for the pixels of a label map; the step back over
a merge also gives back the tag the item was read under. The page knows its own objects by their shape (`core/annotypes/identity`),
also when an item is read again; the server writes all of an item anew at each save, so theirs are told by track and by content. What a save waits for has a
`limit` in `core/http`; once that is over it is a lost answer, and what the server has by then may be the page's own
(`editor/shared/lostAnswers`, `video/state/versions`): that is not asked about. The 3D view
(`scene3d/pointCloudView`) draws in the same way, and on while its camera glides.

`tests/e2e/canvas.mjs`, `video-drawing.mjs` and `cloud.mjs` count the drawings; `redraw.mjs` compares the canvas after each kind of
change with one drawn anew: a new way to change the state gets a line there.

`core/api.ts` is the only way to the server: a file per subject in `core/api/`, over
the requests of `core/http.ts`. `core/api/wire.ts` is the only place the two
annotation shapes meet: the wire format (bbox tuples, flat polygon rings)
and the canvas format (discrete coordinates, which hit-testing and dragging
need). The types of both are in `core/types/`, a file per subject as in `schemas/`,
and all exported by `core/types.ts`.

`npm run check` holds the front end to TypeScript's `strict`. A value that may be
missing is checked, or made impossible to miss: `requireId()` and `requireQuery()` for
an element a page always has. Never `!`, a cast or `any`.

## Testing

```
pytest tests/ -q               every test; -m "not slow" skips the ones that boot a server
VISIOFIRM_DATABASE_URL=… pytest tests/ -q     the same suite on PostgreSQL
npm run check                  TypeScript; the build fails on any error
npm run e2e                    every browser suite, failing on any console error
npm run e2e -- sharing         two accounts sharing a project, and an outsider refused
npm run e2e -- video           the video workspace, which nothing else loads
npm run e2e -- threed          the depth map, the point cloud and a 3D box
```

The `tests/test_functional_*.py` files call every endpoint the front-end calls,
taken from a grep of `fetch(` across `static/ts`. `tests/test_opencv_build.py`
guards an install-order hazard: docTR, RapidOCR and ultralytics require a non-contrib OpenCV,
which unpacks into the same `cv2` directory as the contrib build and removes the
tracking module, so the contrib build must be installed last. `inference/opencv_build.py` has the
command that does it, which `visiofirm doctor` and `GET /api/v1/tracking` tell.

## Known gaps

- Media lives on local disk. There is no object-storage backend yet, so
  multiple replicas need a shared volume even on PostgreSQL.
