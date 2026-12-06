# Deployment

One codebase, three shapes. Pick the smallest one that answers your problem:
everything past the first column is another service somebody has to keep
running, and nothing in it is required until the column header describes you.

| | One annotator, one machine | A team, one machine | More than one replica |
|---|---|---|---|
| Install | `visiofirm[all]` | `visiofirm[all]` | `visiofirm` on the platform, `visiofirm[inference]` on the workers |
| Database | SQLite file (default) | SQLite file | PostgreSQL — **required** |
| Job backend | `inprocess` (default) | `inprocess` | `redis` + `visiofirm worker` — **required** |
| `VISIOFIRM_SECRET_KEY` | generated and persisted | generated and persisted | set explicitly — **required** |
| Media | the cache directory | the cache directory | one shared volume — **required** |
| Reverse proxy | none | nginx, for TLS | nginx or a load balancer, for TLS |
| `VISIOFIRM_HOST` | `127.0.0.1` (default) | `0.0.0.0`, behind the proxy | `0.0.0.0`, behind the proxy |
| `VISIOFIRM_SECURE_COOKIES` | `false` (default) | `true` once TLS is in front | `true` |

## One annotator, one machine

`pip install -U 'visiofirm[all]' && visiofirm`. No database server, no Redis,
no proxy, no configuration — the defaults are this case. Jobs run on threads
inside the web process, media is streamed by uvicorn, and the signing key is
generated into `secret.key` on first run.

You do **not** need Docker, PostgreSQL, Redis or nginx here, and adding them
buys nothing. See [Getting started](../getting-started.md).

## A team, one machine

Still one process and still SQLite. What changes is exposure, not storage:
bind to `0.0.0.0`, put TLS in front, set `VISIOFIRM_SECURE_COOKIES=true`, and
create accounts with [`visiofirm users add`](../cli.md#visiofirm-users).

SQLite is not the bottleneck at this size. The measured ceiling is in
[Architecture](../architecture.md) — 2588 annotation saves/s with one writer,
1264/s with 64 — which is far above what human annotation generates. The
reasons to move to PostgreSQL are a second application instance and backups
that are not a file copy, not throughput. See [PostgreSQL](postgres.md).

You do **not** need the Redis queue here: one box running both the API and the
models is exactly what the in-process backend is for. Add nginx only for the
reasons on the [nginx](nginx.md) page — TLS, and taking media transfers off
the event loop.

## More than one replica

Four things become mandatory at once, and each one fails differently if you
skip it:

- **PostgreSQL.** SQLite's file locking does not survive two application
  instances.
- **`VISIOFIRM_SECRET_KEY`.** Each replica otherwise generates its own key,
  and a session minted by one is rejected by the next.
- **The Redis job backend.** In-process job state is a dictionary inside one
  process, so a job submitted to replica A is not found by replica B.
- **Shared media storage.** Media is on local disk; there is no object-storage
  backend. Every replica and every worker needs the same volume.

See [Scaling](scaling.md), which also covers splitting the platform from the
model stack.

## The pages

| Page | Covers |
|---|---|
| [Docker](docker.md) | the two build targets, the published port and volume, the non-root user, and the three compose arrangements |
| [PostgreSQL](postgres.md) | when to switch, the URL format, how migrations run, worked examples |
| [nginx](nginx.md) | TLS and `X-Accel-Redirect`, with the shipped config explained |
| [Scaling](scaling.md) | job backends, splitting platform from workers, and the current limits |
| [Upgrading](upgrading.md) | moving a pre-1.4 install onto the unified database |

Every setting named here is listed in full in
[Configuration](../configuration.md).
