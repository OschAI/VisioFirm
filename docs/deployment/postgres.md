# PostgreSQL

Unset, `VISIOFIRM_DATABASE_URL` means one SQLite file in the cache directory —
no driver, no server, no configuration. That is the right storage for a laptop
and for a single-process server, and switching away from it before you need to
is work with no payoff.

## When SQLite stops being enough

Not at a throughput wall. The measured numbers, on one project database in WAL
mode, are in [Architecture](../architecture.md):

```
 1 writer    0.22 ms median   2588 saves/s
64 writers   3.43 ms median   1264 saves/s   p95 68.59 ms
```

Throughput falls past about four concurrent writers because SQLite serialises
them, but even the degraded figure is far above what human annotation
generates. If you are deciding on throughput alone, stay on SQLite.

The two reasons that actually force the move:

- **A second application instance.** SQLite's file locking does not survive
  two processes on the same file, especially over a network filesystem. One
  replica is fine; two is not.
- **Backups that are not a file copy.** `pg_dump` gives you a consistent dump
  of a live database. Copying a SQLite file out from under a running server
  does not.

Everything else — more users, more projects, more annotations — SQLite
handles. The test suite runs unchanged on both backends and CI runs it twice,
so neither is a second-class path.

## The URL

```
VISIOFIRM_DATABASE_URL=postgresql+psycopg://user:password@host:5432/visiofirm
```

It is a SQLAlchemy URL. Two details matter:

- **Keep `+psycopg`.** The `postgres` extra installs `psycopg[binary]>=3.2`
  (psycopg 3). A bare `postgresql://` URL asks SQLAlchemy for psycopg2, which
  is not installed, and the server will not start.
- **Percent-encode the password** if it contains `@`, `:`, `/` or `#`. The
  URL is parsed as a URL.

The value can hold a password, which is why `visiofirm setup` and
`visiofirm config set` write `visiofirm.env` with owner-only permissions, and
why `visiofirm config show` and `visiofirm db status` print the URL with the
password masked.

## The extra

```bash
pip install -U 'visiofirm[postgres]'
```

The Docker images already include it: both build targets install
`.[queue,postgres]`, so switching a container to PostgreSQL is one environment
variable and no rebuild.

## How migrations run

Alembic owns the upgrade path and ships inside the package. The application's
lifespan calls one function on every start, which does three things that each
no-op on an install already in the current shape:

1. move any pre-1.4 project folders under `projects/`
2. upgrade the schema to the newest revision
3. import a pre-1.4 install, if one is there ([Upgrading](upgrading.md))

So an installed copy migrates itself, on SQLite and on PostgreSQL alike, and
there is no migration command to run before starting. The CLI exposes the same
steps for when you want them without serving:

```bash
visiofirm db status     # backend, current revision, head revision, paths
visiofirm db upgrade    # apply pending migrations and exit
```

`db status` prints `Up to date: no — run visiofirm db upgrade` when the two
revisions differ, which is the check worth putting in a deploy script.

With more than one replica, every one of them runs this on start. Nothing
coordinates them, so prefer a single `visiofirm db upgrade` before the
rollout, or let one replica come up before the rest, over starting several
against an out-of-date schema at the same moment.

## Worked example: compose

```bash
POSTGRES_PASSWORD='something-not-the-default' \
  docker compose -f docker-compose.yml -f docker-compose.postgres.yml up
```

What that gives you:

- a `postgres:17-alpine` service with its own `visiofirm-postgres` volume,
  `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` all defaulting to
  `visiofirm`, and a `pg_isready` healthcheck
- `VISIOFIRM_DATABASE_URL=postgresql+psycopg://…@postgres:5432/…` set on the
  `visiofirm` service **and** on `worker`, built from those same three
  variables
- `depends_on: postgres: condition: service_healthy`, so the app waits for the
  database rather than crash-looping against it

Change the password. The default is `visiofirm`, which is fine for a laptop
experiment and nothing else.

The overlay exists because `docker compose --profile postgres up` starts the
server but leaves the application on SQLite — see
[Docker](docker.md#why-overlay-files-and-not-profile).

## Worked example: an external server

On the database server:

```sql
CREATE USER visiofirm WITH PASSWORD 'secret';
CREATE DATABASE visiofirm OWNER visiofirm;
```

On the application host:

```bash
pip install -U 'visiofirm[postgres]'
export VISIOFIRM_DATABASE_URL='postgresql+psycopg://visiofirm:secret@db.lab.local:5432/visiofirm'
visiofirm db upgrade     # creates the schema; optional, serving does it too
visiofirm db status
visiofirm serve --host 0.0.0.0 --no-browser
```

To persist the URL instead of exporting it on every start:

```bash
visiofirm config set database_url='postgresql+psycopg://visiofirm:secret@db.lab.local:5432/visiofirm'
```

Environment variables still override the file, so a container can set one
variable without losing the rest of the configuration.

### Connections

Each process builds one engine with `pool_size=10`, `max_overflow=20` and
`pool_pre_ping=True` — so up to 30 connections per process under load, and a
connection reaped by an idle timeout or a database restart is detected rather
than handed to a request. Size the server's `max_connections` for
(replicas + workers) × 30, or put pgbouncer in front.

### What PostgreSQL does not move

The database holds projects, accounts, annotations and reviews. It does not
hold:

- **media** — images and videos stay on local disk under
  `<cache dir>/projects/`, and there is no object-storage backend. Replicas
  and workers need a shared volume regardless of the database.
- **the signing key** — `secret.key` is still per-install. Set
  `VISIOFIRM_SECRET_KEY` explicitly with more than one replica.
- **model weights** — re-downloaded on demand, so they need no backup.

A backup is therefore `pg_dump` plus a copy of `projects/`. If a plugin keeps
the media in object storage, `projects/` has only the files that were opened
here: back up the storage itself too.

### Migrating an existing install

There is no built-in copy from an existing unified SQLite database into
PostgreSQL. `visiofirm db import` reads the *pre-1.4* layout — one SQLite file
per project — and nothing else.

That gives one clean path: if you are upgrading from a pre-1.4 install, point
`VISIOFIRM_DATABASE_URL` at PostgreSQL *before* the first start, and the
importer lands the old projects and accounts directly in PostgreSQL, resetting
identity sequences afterwards so later inserts do not collide. If you are
already on a 1.4 SQLite install, moving to PostgreSQL means moving the data
yourself.
