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
npm run check                  # TypeScript
npm run build                  # static/ts -> static/js
npm run e2e                    # a real browser session (needs a server on :8940, see tests/e2e/serve.py)
```

All of these run in CI on every push to `main` and on every pull request,
along with the suite on Python 3.11 to 3.13, the platform install on Linux,
macOS and Windows, PostgreSQL, the Docker image, a package build and CodeQL.

## Conventions

These are not style preferences; each one is load-bearing somewhere.

- **pydantic at the HTTP boundary, dataclasses inside.** If a type crosses the
  wire it belongs in `schemas.py`; if it does not, it belongs in `domain.py` as
  a frozen dataclass.
- **Raise from `visiofirm.errors`.** Never `raise HTTPException(500,
  detail=str(e))` — that leaks SQL, paths and stack internals to clients.
  Unexpected exceptions are logged with a full traceback under an incident id
  and reported without internals; that happens automatically, so letting one
  propagate is correct.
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
