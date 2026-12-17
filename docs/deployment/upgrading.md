# Upgrading

## From 1.6 to 2.0

Start 2.0 on the same cache folder and database: the first start brings the
schema up to date, on SQLite and PostgreSQL alike, with the migrations
`0010_annotation_sets` to `0022_keyboard`. Copy the database first, as
before any upgrade. Projects, annotations, versions, exports and REST answers
stay what they were, with two differences you may notice:

- **Videos and label maps show uncommitted changes.** Versions now record a
  video object's track and a label map's pixels, which 1.6 commits left out, so
  every annotated frame or label map differs from its last version until you
  commit once. A 1.6 version of a Semantic Segmentation project cannot be
  exported, as before: it never held the pixels.
- **Video exports carry track numbers.** MOT and COCO-Video exports wrote `-1`
  or nothing as an object's identity; boxes tracked or keyed under one class
  now have their track's number.

Filters on a date or date-time column computed by a development version of 2.0
find nothing until it is computed again: delete the column and add it back. No
release had such columns.

## From a pre-1.4 install

Before 1.4 every project carried its own SQLite file — `config.db` inside the
project folder — and accounts lived in a separate `users.db`. Project folders
sat directly in the cache root, next to `weights/` and `tmp/`.

1.4 keeps everything in one database. Projects are rows, and everything below
them is keyed by `project_id`. That is what makes "which projects may this
account open?" a query instead of a directory walk, makes cross-project
questions answerable, and makes PostgreSQL possible at all.

```
before                          after
~/.cache/visiofirm_cache/       ~/.cache/visiofirm_cache/
  users.db                        visiofirm.db
  MyProject/config.db             projects/MyProject/
  MyProject/images/               projects/MyProject/images/
  weights/                        weights/
```

## It happens on the first start

```bash
pip install -U visiofirm
visiofirm
```

Nothing to run by hand. The application's startup performs three steps, each
of which does nothing on an install already in the current shape:

1. **Move the layout.** Directories in the cache root that contain a
   `config.db` move under `projects/`. Reserved names — `projects`, `weights`,
   `tmp`, `uploads`, `temp_chunks`, `logs` — and dot-directories are skipped,
   and a folder is left alone if the destination already exists.
2. **Upgrade the schema.** Alembic, from inside the package, to the newest
   revision.
3. **Import the old files.** `users.db` and every `projects/*/config.db` are
   read once and copied into the configured database.

The import runs inside a transaction per project, so a project either arrives
whole or not at all. Allow extra time on the first start of a large install:
rows are inserted in batches of 5000, and the container healthcheck allows a
60-second start period before it begins failing.

## What it preserves

| | |
|---|---|
| Accounts | **with their ids**, usernames, emails, password hashes (bcrypt, upgraded to argon2id at each person's next sign-in), names, company and **API keys** (stored hashed from 1.4) |
| Projects | name, description, setup type, annotation style and the original creation date |
| Classes | names *and* their order, which a YOLO export numbers by |
| Images | path, dimensions, and `reviewed_at` / `reviewed_by` |
| Annotations | geometry, label, confidence, timestamp, and the annotator's user id |
| Predictions | as annotations with their `confidence` intact |
| Videos and frames | with frame numbers, timestamps and the subsampled flag |

Account ids are kept deliberately: annotations record who drew them, so
renumbering accounts would silently reattribute everybody's work.

Three shapes are normalised on the way in:

- the old `Annotations` and `Preannotations` tables become one table with a
  nullable `confidence` — `NULL` means a person drew it;
- `ReviewedImages` folds into `reviewed_at` / `reviewed_by` on the image;
- 1.3 spelled a box `bbox`; everything since says `rect`.

**Ownership.** Projects belong to a workspace, which belongs to an account.
The importer puts every imported project into the personal workspace of the
first account in the database — on a single-user install, the only account. If
the install has *no* accounts at all, the projects are left untouched until
somebody registers, and they are imported on the next start.

**Media is not touched.** Images and videos stay exactly where they are; only
the database rows move.

## Nothing is deleted

Once a file has been imported it is renamed, not removed:

```
projects/MyProject/config.db   ->  config.db.imported
~/.cache/visiofirm_cache/users.db  ->  users.db.imported
```

WAL companions (`-wal`, `-shm`) are renamed alongside. The rename is what
makes the import idempotent — a second start finds nothing to do — and it
means the old data is still on disk if something looks wrong.

Keep those files until you have opened a few projects and checked that the
annotation counts and the account list look right. Then delete them if you
want the space back.

## Doing it by hand

```bash
visiofirm db status    # backend, current and head revision, paths
visiofirm db import    # upgrade the schema, then import a pre-1.4 install
```

`db import` reports what it moved, or says `Nothing to import; this install is
already current.` It reminds you that the originals were renamed rather than
deleted.

One difference from a normal start: `db import` looks only inside
`projects/`. It does not perform step 1 above, so if your project folders are
still sitting in the cache root, either start the server once or move them
under `projects/` yourself before running it.

`visiofirm doctor` is the other thing to run afterwards — it prints the
database backend, the schema revision, how many accounts exist, and whether
the cache directory is writable.

## Two things worth checking before you start

**Keep the cache directory at the same path.** Image rows store absolute
paths, and the importer copies them as they were. Export and pre-annotation
open files by that path, so an install moved to a new location — or into a
container with `VISIOFIRM_CACHE_DIR=/data` — leaves those rows pointing at a
directory that is no longer there. Mount the old cache directory at its
original path, or stay put.

**Decide on PostgreSQL first, if you want it.** The importer writes into
whatever `VISIOFIRM_DATABASE_URL` names, resetting identity sequences
afterwards on PostgreSQL. Setting the URL *before* the first start lands the
old projects and accounts directly in PostgreSQL. There is no built-in path
from an already-imported SQLite database into PostgreSQL afterwards. See
[PostgreSQL](postgres.md).

## If the import looks wrong

The old files are still there as `*.imported`. Renaming them back is only half
a rollback, though: the importer skips a project folder that already has a row
and an account whose username already exists, so a re-run against the same
database imports nothing. A genuine retry means an empty target database —
delete or move `visiofirm.db` (or drop and recreate the PostgreSQL database),
rename the `*.imported` files back, and start again. Your media is untouched
throughout.

## Routine upgrades

After 1.4, upgrading is `pip install -U visiofirm` (or pulling a new image)
and restarting. Migrations run on startup; `visiofirm db upgrade` applies them
without serving, which is the better shape for a deployment with more than one
replica. `visiofirm db status` says whether anything is pending.
