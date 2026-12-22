# Architecture

VisioFirm is a computer-vision annotation tool that runs two ways from one
codebase: a single annotator on a laptop (`pip install visiofirm && visiofirm`,
no services, no configuration) and a multi-user server. Everything below exists
to keep both true at once.

## Layers

```
visiofirm/
  domain.py        frozen dataclasses: BBox, Polygon, Annotation, SetupType     no I/O
  schemas.py       pydantic models — the only HTTP contract                     no I/O
  errors.py        typed exception hierarchy + the handlers that render it
  db/              engine, Core schema, Alembic migrations, repositories
  services/        orchestration: jobs, pre-annotation, importing
  inference/       device policy, segmentation backends, detection, depth, CLIP
  api/v1/          REST routers — thin, validate and delegate
  routes/          the three server-rendered pages and the session forms
  static/ts/       browser sources, compiled to static/js
  client.py        Python SDK over the same /api/v1
```

Two rules keep the layers honest:

- **pydantic at the boundary, dataclasses within.** `schemas.py` validates what
  clients send; `domain.py` is what the rest of the code passes around. Anything
  crossing HTTP has a pydantic model; nothing internal does.
- **Importing the app must not import torch.** `create_app()` pulls zero
  machine-learning dependencies. That is what lets the platform install be
  ~120 MB against ~1.9 GB with the models, and it is enforced by the inference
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
| model catalogue | RT-DETRv2 names in `inference/registry.DETECTORS`, plus ultralytics' asset registry when that extra is installed | — | `api/v1/meta.models()` |

Adding a segmentation backend is a dataclass entry plus a class with one
method; it registers only when its imports resolve, so an optional dependency
never breaks the install.

## Tenancy

Projects belong to an organisation, not to a user. `db/accounts.py` holds the
whole model: `organisation`, `membership` and a `project_registry` that maps a
project folder to its owning organisation. The registry has to be global
because annotation data lives in a per-project database — something must answer
"who owns this folder?" before that database is opened.

Signing in creates a personal organisation, so the single-annotator install
never meets the concept. Enforcement is one function, `api/deps.py::open_project`,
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

The schema is defined once, in SQLAlchemy Core (`db/tables.py`), and rendered
for whichever dialect is configured. The repositories still write their own
queries -- Core is the dialect layer, not an ORM. Alembic owns the upgrade
path and runs from inside the package on startup, so an installed copy
migrates itself without the operator running a command.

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

Measured limits on SQLite, so the trade-off is explicit rather than assumed:

```
annotation saves into one project database (WAL)
   1 writer   0.22 ms median   2588 saves/s
  64 writers  3.43 ms median   1264 saves/s   p95 68.59 ms
```

Throughput falls past four concurrent writers -- SQLite serialises writers --
but that ceiling is far above what human annotation generates. The reason to
move to PostgreSQL is not throughput: it is a second application instance,
which SQLite's file locking does not survive, and backups that are not a file
copy.

All SQL lives in `db/repository.py` and `db/accounts.py`, against the tables in
`db/tables.py`. The test suite runs unchanged on both backends, and CI runs it
twice.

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
exporter relabels rather than rotates — `utils/export_3d.py` holds both
conversions, because KITTI orders dimensions height-width-length with `y` at
the bottom face while nuScenes orders them width-length-height in a different
frame with a real-first quaternion, and each is silent when written backwards.

The browser side vendors three.js under `static/js/jslib/`, matching Plotly:
`pip install visiofirm` has to work without a network. Font Awesome, the Inter
font and Swagger UI are under `static/vendor/`, each with its licence. No page
loads anything from another host, which would also tell that host who visits:
`tests/test_offline_pages.py` reads the sources for it, and `npm run e2e -- a11y`
checks every request of every page.

## Front-end

TypeScript in `static/ts`, compiled by `tsc` to `static/js`, which is
committed. No bundler: the browser resolves ES modules itself, the output stays
readable, and `pip install visiofirm` ships a working UI with no Node
toolchain. CI rebuilds and fails if the committed output is stale.

`api.ts` is the only module that talks to the server, and the only place the
two annotation shapes meet — the wire format (bbox tuples, flat polygon rings)
and the canvas format (discrete coordinates, which hit-testing and dragging
need).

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

`tests/test_functional_coverage.py` calls every endpoint the front-end calls,
taken from a grep of `fetch(` across `static/ts`. `tests/test_opencv_build.py`
guards an install-order hazard: ultralytics requires non-contrib `opencv-python`,
which unpacks into the same `cv2` directory as the contrib build and removes the
tracking module, so the contrib build must be installed last.

## Known gaps

- Media lives on local disk. There is no object-storage backend yet, so
  multiple replicas need a shared volume even on PostgreSQL.
- `strictNullChecks` is off. It is the last strictness notch, worth ~500
  errors across 8.7k lines of DOM code, and wants its own pass.
