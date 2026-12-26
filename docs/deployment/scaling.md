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
- A process that runs a job says so every 15 seconds, however long the job takes
  and whatever it reports. After 5 minutes of silence the process has ended, and
  the platform or any worker that still runs puts the job back in the queue.
- A job is started three times at most: one whose worker ended each time, for
  want of memory, say, is marked as failed with `job_lost` and an incident. So is
  a job that only the platform process itself could run, when that has ended.
- A process that was only asleep finds that its job was given away: nothing that
  it would still store in the database is stored, and the run ends there.
- A job that hangs in a process that still runs is not lost. It keeps its
  target, and a cancel is not heard: restart that worker.
- A worker of an earlier version never says that it is alive. Its jobs count as
  lost after 30 minutes, however they progress, and so do those that an earlier
  version left behind: [upgrade in this order](upgrading.md#workers-on-another-machine).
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
afterwards shows none of `torch`, `ultralytics`, `transformers`,
`redis` or `psycopg` loaded; OpenCV and SciPy, which every install has, are. The inference registry describes backends without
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

A worker needs every setting of the platform that both use, above all the same
`VISIOFIRM_SECRET_KEY`: the platform seals webhook secrets and endpoint keys with
it, and a worker with another cannot open them. The compose file gives both the
same list. Without the variable, the key kept on the shared volume serves
both. Elsewhere, set the same environment for both.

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
VisioFirm worker connected to redis://redis:6379/0 (pool default)
Handling: blind_trust, bulk, preannotate, recompute_columns, scene
```

A job whose kind no worker has a handler for fails with a typed error naming
the kind — which is how a version skew between platform and workers surfaces.

### What the workers can run

A worker also says in Redis which models, OCR engines and GPU it has, for as long as it is
alive. The platform needs none of them: the pre-annotation dialog, `GET /api/v1/models` and
`/devices`, the SDK and the assistant offer for jobs what the workers have. A job may land
on any worker of its pool, so only what all of them have is offered: give them the same
image. While none is there the dialog says *No worker is running*; a job sent all the same,
from a script say, waits for one.

What the platform runs itself goes by its own packages: a click on an object, the
detection or OCR of one image, depth, similarity search and tracking. On the `platform`
image these are not there; `?on=server` lists what is.

### Stopping a worker

On SIGTERM a worker takes no new job, finishes the one it has and exits. Compose gives it
5 minutes for that (`stop_grace_period` on the `worker` service). What takes
longer is killed; the job then waits 5 minutes and goes to another worker,
which begins it again. Raise the value if your jobs are longer; with `docker stop`, pass
`-t 300`, since its own limit is 10 seconds. With `docker run`, add `--init`, as the compose
file does (`init: true`): without it a worker stopped while it still starts does not notice.

## More than one platform replica

Three settings stop being optional, for three different reasons.

**`VISIOFIRM_SECRET_KEY`.** Unset, each process generates a random key and
persists it to `secret.key` in the cache directory. Session cookies are JWTs
signed with it, so a cookie minted by one replica is rejected by any replica
holding a different key — users get signed out at random as requests move
around. Replicas on one shared volume share the key there. Without one, set it
explicitly, for the workers too:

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
  message runs it. What starts a run is claimed in the database, on any number
  of replicas: an approval runs once, one of two messages sent at once starts a
  run, and a message sent during a run is refused (409). The process of a run
  says every ten seconds that it is at work; a conversation that has been silent for
  a minute is taken to have lost its process, and accepts messages again (after
  *Stop* too). The minute is by the database's clock. *Stop* works on any replica: the
  process of the run hears of it within ten seconds, and until its step has ended
  a message is refused (409). A run that was taken for lost and comes back does
  nothing more. Sticky sessions (by the `access_token` cookie or the client's address)
  only make replies show up sooner: the process of the run alone wakes a waiting panel.
- **One uvicorn process per container.** Neither `visiofirm serve` nor the
  image's default command passes `--workers`. Scale by running more
  containers, not by threads inside one.
- **No scheduler.** Whichever worker claims a job first runs it. There is no
  routing by model, by project, or by GPU memory; the only per-worker control
  is `VISIOFIRM_DEVICE` on that worker.
- **The job of a process that ended waits 5 minutes** before the platform or
  another worker takes it over, as described [above](#how-the-queue-behaves).
- **Finished job history is short-lived.** In-process, the newest
  `VISIOFIRM_JOB_HISTORY` entries, lost on restart. On Redis,
  `VISIOFIRM_JOB_HISTORY_SECONDS`. Neither is an audit log — the annotations a
  job produced are in the database, but the job record is not.
- **Compose cannot `--scale visiofirm`** as shipped: the service publishes a
  fixed host port, so a second replica collides. Remove the port mapping and
  put a proxy in front, or deploy replicas with something that assigns ports.
