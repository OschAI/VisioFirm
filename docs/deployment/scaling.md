# Scaling

Pre-annotation, tracking and bulk acceptance are long-running, so they return
a job id immediately and report progress at `GET /api/v1/jobs/{id}`. Where
they run is a setting, not a rewrite.

## The two job backends

| | `inprocess` (default) | `redis` |
|---|---|---|
| Runs work on | threads inside the web process | separate `visiofirm worker` processes |
| Needs | nothing | `visiofirm[queue]` and a Redis server |
| Job state lives in | a dictionary in that one process | Redis |
| Survives a platform restart | no | yes, queued work does |
| Settings | `VISIOFIRM_JOB_WORKERS` (2), `VISIOFIRM_JOB_HISTORY` (100) | `VISIOFIRM_REDIS_URL`, `VISIOFIRM_JOB_HISTORY_SECONDS` (3600) |

`VISIOFIRM_JOB_BACKEND=redis` selects the second. If Redis cannot be reached
when the backend is built, VisioFirm logs an error and falls back to
in-process rather than refusing to start — a platform that cannot reach the
queue should still serve annotation work. On a platform-only install that
fallback means inference jobs will then fail for lack of a model stack, so
treat the log line as the alert it is.

### How the queue behaves

- A job moves from the queue list to a claim list atomically, so a worker
  dying mid-job leaves evidence instead of silently dropping the work.
- `visiofirm worker` calls `requeue_stale()` **once at startup**, returning
  claimed jobs older than 30 minutes to the queue. Nothing sweeps the claim
  list while a worker is already running, so a job orphaned by a crash waits
  until a worker next starts.
- Finished jobs expire from Redis after `VISIOFIRM_JOB_HISTORY_SECONDS`.
- Cancellation sets a flag the worker checks at its next progress checkpoint;
  it is cooperative, not a kill.
- One live job per target key. Submitting a second pre-annotation for the same
  project while one is running answers 409.
- [Webhook deliveries](../guides/webhooks.md) are not jobs, on either backend:
  the web process and every worker send them on threads of their own, and the
  database says who makes which attempt.

## Splitting the platform from the workers

The platform install carries no machine-learning dependencies. That is not a
figure of speech: calling `create_app()` and inspecting `sys.modules`
afterwards shows none of `torch`, `ultralytics`, `transformers`, `cv2`,
`redis` or `psycopg` loaded. The inference registry describes backends without
importing them, which is what keeps the split honest as the code changes.

| Process | Install | Needs |
|---|---|---|
| Platform (`visiofirm serve`, or the `platform` image) | `visiofirm`, plus `[postgres]` and `[queue]` as used | the database, the media volume, Redis |
| Worker (`visiofirm worker`, or the `inference` image) | `visiofirm[inference]`, plus the same extras | the database, the same media volume, Redis, a GPU if you want one |

Workers write annotations, so they need the same database as the platform —
not just the queue. They also open images by the absolute path recorded in the
database, so they need the same media volume mounted at the same path.

With compose:

```bash
docker compose -f docker-compose.yml -f docker-compose.queue.yml up --scale worker=3
```

That overlay starts Redis and a worker *and* switches the platform to
enqueueing. The profile alone would start the worker and leave the platform
running jobs itself — see
[Docker](docker.md#why-overlay-files-and-not-profile).

For GPU workers, build the worker image against the CUDA index and give the
service devices:

```yaml
    build:
      args:
        TORCH_INDEX_URL: https://download.pytorch.org/whl/cu128
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
```

The `deploy` block is present in `docker-compose.yml`, commented out, on the
`worker` service.

A worker announces what it will execute when it starts:

```
VisioFirm worker connected to redis://redis:6379/0
Handling: blind_trust, preannotate
```

A job whose kind no worker has a handler for fails with a typed error naming
the kind — which is how a version skew between platform and workers surfaces.

## More than one platform replica

Three settings stop being optional, for three different reasons.

**`VISIOFIRM_SECRET_KEY`.** Unset, each process generates a random key and
persists it to `secret.key` in the cache directory. Session cookies are JWTs
signed with it, so a cookie minted by one replica is rejected by any replica
holding a different key — users get signed out at random as requests move
around. Even with a shared volume, two replicas starting at once can both find
no key, both generate one, and each keep its own in memory. Set it explicitly:

```bash
VISIOFIRM_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

Rotating it invalidates every session at once; it does not touch API keys,
which are stored on the account.

**PostgreSQL.** SQLite's file locking does not survive two application
instances. See [PostgreSQL](postgres.md).

**The Redis job backend.** In-process job state is a dictionary inside one
process. With two replicas behind a load balancer, a job submitted to A is
genuinely unknown to B, so the browser polling `GET /api/v1/jobs/{id}` gets a
404 roughly half the time. The queue backend puts that state in Redis where
both can see it.

And one thing that is not a setting: **shared media storage**. Images and
videos live on local disk under `<cache dir>/projects/`. There is no
object-storage backend yet, so every replica and every worker needs the same
volume — a network filesystem, or all of them on one host. This is the limit
that most constrains how far the current design spreads.

## Honest limits

- **Media is local disk.** No S3, no object storage. Shared volume or one
  host.
- **Tracking does not distribute.** Pre-annotation and bulk acceptance carry a
  JSON payload a worker can rebuild the job from; a tracking job is submitted
  as a closure with no payload. Under the Redis backend it is logged with a
  warning and run on the submitting process — which, on a platform-only
  install, fails when it tries to import the tracker. If you track video, the
  process serving the API needs the model stack.
- **An assistant's run belongs to one replica.** The process that took the
  message runs it, and only that process can stop it. *Stop* sent to another
  replica marks the conversation idle while the run goes on, and a new message
  could then start a second run beside it. Keep one person's requests on one
  replica (sticky sessions, by the `access_token` cookie or the client's
  address).
- **One uvicorn process per container.** Neither `visiofirm serve` nor the
  image's default command passes `--workers`. Scale by running more
  containers, not by threads inside one.
- **No scheduler.** Whichever worker claims a job first runs it. There is no
  routing by model, by project, or by GPU memory; the only per-worker control
  is `VISIOFIRM_DEVICE` on that worker.
- **Orphaned jobs wait for a worker restart,** as described above.
- **Finished job history is short-lived.** In-process, the newest
  `VISIOFIRM_JOB_HISTORY` entries, lost on restart. On Redis,
  `VISIOFIRM_JOB_HISTORY_SECONDS`. Neither is an audit log — the annotations a
  job produced are in the database, but the job record is not.
- **Compose cannot `--scale visiofirm`** as shipped: the service publishes a
  fixed host port, so a second replica collides. Remove the port mapping and
  put a proxy in front, or deploy replicas with something that assigns ports.
