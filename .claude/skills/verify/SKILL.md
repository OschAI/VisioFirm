---
name: verify
description: Use before saying that a change to VisioFirm works, before committing or merging, and when asked to test or run the app. Says which checks to run for what was changed, and how to run them without touching anybody's data.
---

# Verify a change to VisioFirm

The commands are explained in `docs/contributing.md` ("Checks"). This says which to run, and when.

## Never use the real data folder

VisioFirm keeps its data in the user's cache folder unless told otherwise. Any script or server that you
start yourself gets a folder of its own, checked before the first write:

```bash
export VISIOFIRM_CACHE_DIR="$(mktemp -d)"
python -c "from visiofirm.config import get_settings; print(get_settings().cache_dir)"
```

`pytest`, `npm run e2e` and `tests/e2e/serve.py` do this themselves.

## What to run

| Changed | Run |
|---|---|
| anything | `python -m tools.guards --mypy`, `ruff check .`, `ruff format --check .`, `lint-imports`, `vulture` |
| Python | the tests concerned while working; the whole suite before a merge |
| `db/`, or a query | the same on PostgreSQL too, and `python -m tools.statements` if the statements changed on purpose |
| `static/ts`, `static/css`, templates | `npm run check`, `npm run build` (commit `static/dist`), the browser suites concerned: `npm run e2e -- <suite>` |
| reading or saving videos | every `video-*` browser suite |
| a page or dialog | `npm run e2e -- a11y`, and look at it yourself |
| before a merge | the whole Python suite on both databases and `npm run e2e` |

PostgreSQL for the tests: a throwaway container and `VISIOFIRM_DATABASE_URL`. Never a database that is in use.

Redis, for the job queue: `docker run --rm -d -p 6399:6379 redis:7-alpine`, or `VISIOFIRM_TEST_REDIS` for one
elsewhere. Each test empties it. Without one these tests are skipped: look for "skipped" in the last line.

## In which order

1. The quick checks of the first row and `npm run check`, side by side: seconds.
2. The tests concerned, on SQLite and PostgreSQL side by side, each with its own data folder.
3. The browser suites concerned, after `npm run build`.
4. The whole suites, only once all of that is green.

## How to judge

- A bug fix has a test that failed before the fix.
- Read the last line: "N passed", "N of N passed". No line means that it did not finish.
- A test that fails once is not "flaky" until the cause is known. Repeat it alone, then on the version before.
- Do not change files while tests run on them.
- Report what was not run.
