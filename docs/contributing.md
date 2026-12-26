# Contributing

Thanks for looking at VisioFirm. Read [architecture.md](architecture.md) first —
it explains the layering and the extension points, which is most of what you
need to place a change correctly.

## Setting up

```bash
python -m venv .venv && . .venv/bin/activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu  # or the CUDA index
pip install -e ".[all,ultralytics,dev]"   # drop ultralytics to test the default stack

# docTR, RapidOCR and ultralytics require another OpenCV, which unpacks into the same
# cv2 directory and lacks most trackers. Bring the contrib build back, last.
pip install --force-reinstall --no-deps "opencv-contrib-python-headless>=5.1"

pre-commit install   # ruff and the fast guards on every commit
npm ci               # front-end toolchain
```

Run it with `visiofirm`. The platform install (`pip install -e .`, no extra)
works too and starts without any machine-learning dependency — useful when you
are only touching the API or the UI.

## Checks

```bash
ruff check . && ruff format --check .   # lint and formatting
python -m tools.guards         # no Any, dynamic attribute or inline exemption, short files and functions
lint-imports                   # one-way imports between the layers
vulture                        # dead code
python -m tools.guards --mypy  # types, strict; about 20 seconds (`mypy visiofirm` leaves out the listed modules)
pytest tests/ -q               # add -m "not slow" to skip the ones that boot a server
pytest -n auto --dist loadfile # the same suite, a worker per core; a test file stays on one worker
npm run check                  # TypeScript, `strict`, and one-way imports between the front end's folders
npm run build                  # static/ts, static/css -> static/dist
npm run watch                  # the same after each change, without the types; restart the server once
npm run e2e                    # every browser suite, each on its own seeded server
npm run perf                   # how fast the pages open: docs/development/performance.md
```

### The guards and their lists

Each guard has a list of what broke its rule on the day it was added:

| Guard | List |
|---|---|
| `tools.guards`: `any`, `dynamic` (`getattr` and its kin), `inline` (`# type: ignore`, `# noqa` and the like), `lines` (over 500), ruff's `C901` (complexity above 12) and `PLR0915` (more than 50 statements); in the browser suites `waits` (a pause for time to go by) and `lines` | `tools/guards.toml`, as counts per file |
| `lint-imports` | `ignored_imports` in `.importlinter` |
| `npm run check`: one-way imports in `static/ts`, no circles | `exceptions` in `tools/imports.json`, with the task that removes each |
| `tools.guards --mypy` | the last `ignore_errors` override in `pyproject.toml`, and the errors of each module as `mypy` in `tools/guards.toml` |

**The lists only shrink.** Nothing is added to them, no number goes up, and there
are no inline exemptions (`# type: ignore`, `# noqa`): fix the code instead. A
change that improves a listed file also lowers or removes its entry; the guards
fail until it does. `vulture` has no list: delete what it finds.

The guards compare the code with the lists, not the lists with those of the base
branch, so **review enforces that they do not grow**: look at every added line of
`tools/guards.toml`, `.importlinter`, `tools/imports.json` and `pyproject.toml`. A file that moves takes its entry
along. When a guard starts to count something new, the commit that adds to the
list says why in a line `Guards-raised: <reason>`.

The `mypy` numbers count the errors of VisioFirm's own types, with every library
taken as `Any`. The libraries' types would make them depend on the Python
version, on each release of numpy or torch and on whether ultralytics is
installed. So a listed module can gain an error against a library's types
unseen; a module that is not listed is checked against those too.

`dynamic` also counts `exec`, `eval`, `getattr_static`, `no_type_check` and
`import_module`. A plugin loads through `EntryPoint.load()` or
`pkgutil.resolve_name`.

A new top-level module needs a place in the layers of `.importlinter`. A library
without types gets a line under `ignore_missing_imports` in `pyproject.toml`,
never a global setting. Tests keep to the limits on files and functions only.

On PostgreSQL (`VISIOFIRM_DATABASE_URL`), a run with workers needs a role with
`CREATEDB`, as each worker creates its own database, and a run without workers
needs an empty one.

`tests/test_statements.py` compares what each step of a walk through VisioFirm
asks the database with `tests/golden/statements_*.txt`. After a change that is
meant to differ, run `python -m tools.statements` with `VISIOFIRM_DATABASE_URL`
naming a PostgreSQL server, which writes both files (without it, SQLite's
only), and read their diff before committing it.

`tests/formats` does the same for what every format writes and reads, with the
texts in `tests/formats/golden`, and `tests/commands` for the command line: every option, the names in
each `--json` answer and how a command ends. After a change that is meant to differ, run
`VF_UPDATE_GOLDEN=1 pytest tests/formats` or `tests/commands`, read the diff and name each changed
format in the changelog, as somebody reads those files.

A browser suite never waits for time to go by: a pause that is long enough here
is too short on a busy machine, and wasted on a fast one. `tests/e2e/waits.mjs`
has what it waits with instead: `settled(page)` until the page has done all that
was asked of it, `eventually(read, accept)` until something is so, `hold(page,
pattern)` for an answer that comes late, and `nothingFor(ms)` where the time is
the point itself, as when nothing may happen in it. `settled` also proves that
something did not happen: what has not shown by then will not, but for a timer of
more than a second, one set by another timer, and an interval. What is wrong only
while an answer is on its way is over by then: `hold` it, and look. A condition that
is true before the act waits for nothing, such as a list that is not empty after
a click that sorts it: wait for what the act changes, or for `settled`.

The browser suites need Chromium (`npx playwright install chromium`)
and the `all` and `ultralytics` extras: a suite whose data or model is missing
fails. `npm run e2e -- video a11y` runs the suites named,
`npm run e2e -- "a11y/image editor"` one session of a suite, and
`npm run e2e -- --shard 1/4` a quarter of the work, balanced by the times in
`tests/e2e/suites.mjs`: a new suite or session needs a time there.
`VF_LANES` sets how many run at once and `VF_WEIGHTS` a folder that keeps the
models they download (1.3 GB). `tests/e2e/scale.mjs` is not among them: it
measures the image grid by hand, on a server started with `E2E_LARGE=200000`.
Each lane has ten ports, from `E2E_PORT` (9000) on, and takes the first two that
are free. A run ends with its slowest sessions: one that comes near the limit of
300 seconds is split.

All of these run in CI on every pull request, along with the platform install on
Linux, macOS and Windows, PostgreSQL, the Docker image, a package build and
CodeQL. The browser suites are split over six jobs, and a job that fails keeps
its logs as an artifact. Pushes to `main` and `release/**`, and the weekly run,
add Python 3.11 and 3.13 to the 3.12 of pull requests. A browser suite that uses
another model needs it in `tests/e2e/models.py`, which fills CI's cache.

## Conventions

These are not style preferences; each one is load-bearing somewhere.

- **pydantic at the HTTP boundary, dataclasses inside.** If a type crosses the
  wire it belongs in `schemas`, in the module of the feature whose route
  returns it, and in the lists of `schemas/__init__.py`; what several features
  share is in `schemas/base.py`. If it does not, it belongs in `domain` as a
  frozen dataclass. Inside the application, import a model from its own module.
- **Raise from `visiofirm.errors`.** Never `raise HTTPException(500,
  detail=str(e))` — that leaks SQL, paths and stack internals to clients.
  Unexpected exceptions are logged with a full traceback, filed as an
  [incident](deployment/errors-and-incidents.md) and reported without
  internals; that happens automatically, so letting one propagate is correct.
  Never call `logging.basicConfig`: logging is configured once at startup.
- **New SQL goes in `db/`**, in SQLAlchemy Core, never as text put together from
  values. Only `accounts` and `observability` have some of their own. `lint-imports`
  refuses an import of `sqlalchemy` anywhere else, but for the modules of `agent`,
  `api` and `cli` that `.importlinter` lists until they are reworked. Match a column against a list with
  `db.engine.among`: a plain `in_` fails once a list is longer than the
  parameters a database takes.
- **`create_app()` must not import torch, ultralytics or transformers.** Keep
  machine-learning imports inside the functions that use them; OpenCV and scipy
  do load. `tests/` will not catch this; check with:
  ```bash
  python -c "import sys, visiofirm; visiofirm.create_app(); \
    print(sorted({'torch', 'ultralytics', 'transformers'} & sys.modules.keys()))"
  ```
  It must print `[]`.
- **Edit `static/ts` and `static/css`, never `static/dist`.** The latter is
  generated and committed; CI fails if it is stale. At a merge or a rebase never
  merge `static/dist` by hand, whatever Git makes of it: settle `static/ts` and
  `static/css`, then `npm run build` and commit all it wrote. A new page's script is a
  short file in `static/ts/pages`; it or a new style gets a line in
  `tools/build.mjs`, and its template `{{ script("name") }}`. Where the rest
  goes: [the map of the folders](architecture.md#front-end).
  Browser suites reach the modules of a page by their path, as
  `/dev/js/core/api.js`, on a build made for them; name a new one in `INSPECTED` there. For the image editor
  there is one, `/dev/js/editor.js`, whose `editor` has all that suites look at or do (`tests/e2e/editor.ts`).
  A suite that needs none runs on the committed files.
- **Edit `sdk/_async`, never `sdk/_sync`.** The blocking client is written from the async one, module for module, by
  `python tools/sync_sdk.py`, so the two always have the same methods and
  arguments. `tests/test_sdk_twins.py` fails when it is stale. `tests/test_sdk_routes.py` fails when a route or
  an option has no SDK method, `test_sdk_tools.py` when an SDK method has no agent tool, and `test_sdk_commands.py`
  when it has no command, unless a reason is written there.
- **Tours name controls, never places.** The guided tours are plain data in
  `static/ts/tour/steps.ts`: to change a sentence, change it there; to add a
  step, write one and put its `target` on the control in the template, as
  `data-tour="that-name"`. Controls move, and a class, an id, a place in the
  page or a text would break the tour with them; the name goes along with the
  element, and the bubble finds its own side. When you move or replace a
  control, keep its `data-tour`. A step whose control is absent is passed over,
  so a lost name shows in no error, only in `npm run e2e -- tour`, which fails.
  A hands-on step says what it waits for in `until`: a click on its control, or
  one of the deeds an editor reports with `did()` (`core/tourHooks.ts`). Mark a step
  that changes the project with `changes`: it is left out for viewers. A new
  drawing tool also goes in `tests/test_tour_targets.py`. driver.js comes from npm.
- **VisioFirm's components, not the browser's.** The kit in `static/ts/ui`
  replaces the browser's own UI, which looks foreign and behaves differently
  in every browser:

  | Instead of | Use |
  |---|---|
  | `alert()`, `confirm()`, `prompt()` | `vfAlert`, `vfConfirm`, `vfPrompt` (`ui/dialog.ts`) |
  | `<select>` | `<select class="vf-select">` and `initSelects()`, or `enhanceSelect()` (`ui/select.ts`); call `refreshSelect()` after setting `.value` from code |
  | a bare checkbox or radio | `class="vf-check"` on the real input, or the `vf-switch` toggle |
  | a list or a menu that is loading or failed | `menuSays()`, `loadingLine()`, `failedLine()` (`ui/listState.ts`) |
  | `title="…"` | `data-tip="…"` (with `data-tip-kbd` for a shortcut), or `setTip()` (`ui/tooltip.ts`) |
  | `type="number"` | `type="text" data-stepper` and `initSteppers()` (`ui/stepper.ts`) |
  | `type="color"`, `type="date"` | `colourPicker()` / `colourButton()`, `dateRange()` |
  | a banner, a toast, an overlay over the page | `notify()`, `notifyError()`, `followJob()` or `runTask()` (`ui/tray.ts`) |

  Each keeps the native element underneath where there is one, so forms,
  `change` listeners and Playwright's `selectOption` work as before. They are
  all on `/dev/ui` of the end-to-end server (`tests/e2e/serve.py`), which
  `npm run e2e -- feedback` drives by keyboard and checks with axe.
  `npm run e2e -- a11y` opens every page and main dialog and checks each with axe,
  for layout faults (`VF_SIZES=1280x720,1920x1080`, `VF_SHOTS=<folder>` for
  screenshots, `VF_ONLY=<part of a screen's name>`) and from the keyboard alone:
  add your new page or dialog to its list.
  `tools/check_native_ui.py` (run by `tests/test_native_ui.py`) fails on new
  native UI anywhere; a line that must stay native says why on the line, with
  `native-ok: <reason>`.
- **A name in an address goes through `segment()`** (`core/api/paths.ts`, and the
  filter `segment` in templates). `encodeURIComponent('..')` is `..`, which a browser
  folds away: a request for a class would reach its project. `tools/check_addresses.mjs`
  (run by `npm run check`) fails on any other way, and `core/http.ts` sends no request
  whose path the browser changed.
- **Literal routes before catch-alls.** FastAPI matches in declaration order, so
  `/projects/{name}` registered first will swallow `/projects/suggest-name`.
  `tests/test_api_contract.py` guards this.
- **A route has a right.** `tests/route_rights.py` lists each under the right it asks for, and
  `tests/test_route_rights.py` tries it as a stranger, a viewer, an editor, an owner, an
  administrator and with narrow tokens. A new route fails until it is listed there, and one that
  takes a copy out, adds or deletes files or changes settings must say so to the plugins. A tool of
  the assistant has its place in `tests/test_tool_rights.py`.
- **A name in an address can be folded away.** Browsers take `.` and `..` out of a path. What is left must
  not be another deed: `tests/test_folded_addresses.py` tries it for every route that changes something.
  A new kind of name that ends up in an address refuses `core.filenames.is_lost_in_an_address`.
- **A route that waits is `def`.** One that asks the database or reads a file runs in a thread;
  in an `async def` it would hold up everybody else, and the same test fails.
- Comments explain *why*. The code already says what.

## Pull requests

Include the reasoning for the change and the output of whatever you ran to
convince yourself it works. A failing test that demonstrates the bug, fixed in
the same PR, is the most useful shape.

If you are adding an inference backend, it needs an entry in
`inference/registry.py` declaring its imports, so that the install stays
self-contained when the dependency is absent.
