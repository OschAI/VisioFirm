# Contributing

Thanks for looking at VisioFirm. Read [architecture.md](architecture.md) first —
it explains the layering and the extension points, which is most of what you
need to place a change correctly.

## Setting up

```bash
python -m venv .venv && . .venv/bin/activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu  # or the CUDA index
pip install -e ".[all,ultralytics,dev]"   # drop ultralytics to test the default stack

# ultralytics requires non-contrib opencv, which unpacks into the same cv2
# directory and has no tracking module. Remove it, then reinstall the contrib
# build: uninstalling opencv-python afterwards would delete cv2's shared files.
# (Without the ultralytics extra these two lines are no-ops.)
pip uninstall -y opencv-python
pip install --force-reinstall --no-deps "opencv-contrib-python-headless>=5.1"

pre-commit install   # ruff on every commit
npm ci               # front-end toolchain
```

Run it with `visiofirm`. The platform install (`pip install -e .`, no extra)
works too and starts without any machine-learning dependency — useful when you
are only touching the API or the UI.

## Checks

```bash
ruff check . && ruff format --check .   # lint and formatting
pytest tests/ -q               # add -m "not slow" to skip the ones that boot a server
pytest -n auto --dist loadfile # the same suite, a worker per core; a test file stays on one worker
npm run check                  # TypeScript
npm run build                  # static/ts -> static/js
npm run e2e                    # every browser suite, each on its own seeded server
```

On PostgreSQL (`VISIOFIRM_DATABASE_URL`), a run with workers needs a role with
`CREATEDB`, as each worker creates its own database, and a run without workers
needs an empty one.

The browser suites need Chromium (`npx playwright install chromium`), `ffmpeg`
and the `all` and `ultralytics` extras: a suite whose data or model is missing
fails. `npm run e2e -- video a11y` runs the suites named,
`npm run e2e -- "a11y/image editor"` one session of a suite, and
`npm run e2e -- --shard 1/4` a quarter of the work, balanced by the times in
`tests/e2e/suites.mjs`: a new suite or session needs a time there.
`VF_LANES` sets how many run at once and `VF_WEIGHTS` a folder that keeps the
models they download (1.3 GB). `tests/e2e/scale.mjs` is not among them: it
measures the image grid by hand, on a server started with `E2E_LARGE=200000`.

All of these run in CI on every pull request, along with the platform install on
Linux, macOS and Windows, PostgreSQL, the Docker image, a package build and
CodeQL. The browser suites are split over six jobs, and a job that fails keeps
its logs as an artifact. Pushes to `main` and `release/**`, and the weekly run,
add Python 3.11 and 3.13 to the 3.12 of pull requests. A browser suite that uses
another model needs it in `tests/e2e/models.py`, which fills CI's cache.

## Conventions

These are not style preferences; each one is load-bearing somewhere.

- **pydantic at the HTTP boundary, dataclasses inside.** If a type crosses the
  wire it belongs in `schemas.py`; if it does not, it belongs in `domain.py` as
  a frozen dataclass.
- **Raise from `visiofirm.errors`.** Never `raise HTTPException(500,
  detail=str(e))` — that leaks SQL, paths and stack internals to clients.
  Unexpected exceptions are logged with a full traceback, filed as an
  [incident](deployment/errors-and-incidents.md) and reported without
  internals; that happens automatically, so letting one propagate is correct.
  Never call `logging.basicConfig`: logging is configured once at startup.
- **No SQL outside `db/`.** Go through `ProjectRepository`. Build `IN` clauses
  with `db.connection.in_clause` — formatting a tuple produces `IN (5,)`, which
  SQLite rejects.
- **`create_app()` must not import torch.** Keep machine-learning imports inside
  the functions that use them. `tests/` will not catch this; check with:
  ```bash
  python -c "import sys, visiofirm; visiofirm.create_app(); \
    print(sorted({m for m in ('torch','ultralytics','transformers','cv2') if m in sys.modules}))"
  ```
  It must print `[]`.
- **Edit `static/ts`, never `static/js`.** The latter is generated and
  committed; CI fails if it is stale.
- **Edit `sdk/aio.py`, `sdk/aio_records.py` and `sdk/aio_me.py`, never
  `sdk/client.py`, `sdk/records.py` and `sdk/me.py`.** The blocking client is written from the async one by
  `python tools/sync_sdk.py`, so the two always have the same methods and
  arguments. `tests/test_sdk_parity.py` fails when it is stale, when a route or
  an option has no SDK method, and when an SDK method has no agent tool, unless
  a reason is written there.
- **VisioFirm's components, not the browser's.** The kit in `static/ts/ui`
  replaces the browser's own UI, which looks foreign and behaves differently
  in every browser:

  | Instead of | Use |
  |---|---|
  | `alert()`, `confirm()`, `prompt()` | `vfAlert`, `vfConfirm`, `vfPrompt` (`ui/dialog.ts`) |
  | `<select>` | `<select class="vf-select">` and `initSelects()`, or `enhanceSelect()` (`ui/select.ts`); call `refreshSelect()` after setting `.value` from code |
  | a bare checkbox or radio | `class="vf-check"` on the real input, or the `vf-switch` toggle |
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
- **Literal routes before catch-alls.** FastAPI matches in declaration order, so
  `/projects/{name}` registered first will swallow `/projects/suggest-name`.
  `tests/test_route_order.py` guards this.
- Comments explain *why*. The code already says what.

## Pull requests

Include the reasoning for the change and the output of whatever you ran to
convince yourself it works. A failing test that demonstrates the bug, fixed in
the same PR, is the most useful shape.

If you are adding an inference backend, it needs an entry in
`inference/registry.py` declaring its imports, so that the install stays
self-contained when the dependency is absent.
