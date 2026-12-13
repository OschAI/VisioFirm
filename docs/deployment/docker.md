# Docker

One `Dockerfile`, two runtime targets, three compose arrangements.

## Published images

Every release is published to GitHub Container Registry:

| Image | Carries | Architectures |
|---|---|---|
| `ghcr.io/oschai/visiofirm:latest` | the platform: API, UI, storage | amd64, arm64 |
| `ghcr.io/oschai/visiofirm:latest-inference` | the platform plus the CPU model stack | amd64 |

`latest` follows the newest release; pin `1.5.0`, or `1.5` for its patch
releases, and the same with `-inference`.

```bash
docker pull ghcr.io/oschai/visiofirm:latest
docker run -d --name visiofirm -p 8000:8000 -v visiofirm-data:/data ghcr.io/oschai/visiofirm:latest
```

Open http://localhost:8000. Everything VisioFirm keeps is in the `visiofirm-data`
volume, so the container can be replaced with a newer image without losing data.

To keep the data in a folder you can see instead, run the container as your own
user, so it can write there:

```bash
mkdir -p mydata
docker run -d --name visiofirm -p 8000:8000 --user "$(id -u):$(id -g)" \
  -v "$(pwd)/mydata:/data" ghcr.io/oschai/visiofirm:latest
```

Without `--user` the container runs as uid `10001`, which cannot write to a
folder you own, and stops with a permission error.

## The two build targets

| Target | Build | Carries | For |
|---|---|---|---|
| `platform` (default) | `docker build -t visiofirm:platform .` | the package plus the `queue` and `postgres` extras | the API, the UI and storage |
| `inference` | `docker build --target inference -t visiofirm:inference .` | the same, plus the `inference` extra: torch, torchvision, transformers. Add the YOLO models with `--build-arg EXTRAS=inference,ultralytics,queue,postgres` | `visiofirm worker`, or an all-in-one server that also runs models |

For CUDA, build the inference target against the matching torch index:

```bash
docker build --target inference \
  --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu128 \
  -t visiofirm:cuda .
```

The index URL is also frozen into a pip constraints file during the build,
because several dependencies declare a bare `torch` requirement and would
otherwise pull the CUDA wheel from PyPI over the CPU one you asked for.

The inference image serves either role. Its default command is the web app;
`visiofirm worker` drains the job queue instead.

### Weight

The published numbers are dependency footprints, not measured image sizes:
roughly 120 MB of Python dependencies for the platform and roughly 1.9 GB with
the model stack, on top of `python:3.12-slim` (`ARG PYTHON_VERSION=3.12`). A
CUDA build is larger again. Measure your own with `docker images` after a
build; this page does not claim a figure it has not measured.

### What is and is not in the image

Both runtime stages install into `/opt/venv`, which is on `PATH`, and drop
`pip`, `setuptools` and `wheel` from the final virtualenv — you cannot
`pip install` inside a running container. Derive a new image if you need to
add something.

The only apt packages are `libglib2.0-0` and `curl`.
`opencv-contrib-python-headless` bundles its own FFmpeg and needs no X11, so
`libgl1` and the rest of the GUI stack are deliberately absent. If you derive
an image and install anything that depends on `opencv-python`, it unpacks into
the same `cv2` directory as the contrib build and removes the legacy trackers;
the inference build reinstalls the contrib wheel last for exactly this reason,
and `tests/test_opencv_build.py` asserts the result.

## Ports, volume, user

| | |
|---|---|
| Port | `8000` — `EXPOSE 8000`, and the default command passes `--host 0.0.0.0 --port 8000` |
| Command | `uvicorn visiofirm:create_app --factory --host 0.0.0.0 --port 8000` |
| Data | `/data` — the image sets `VISIOFIRM_CACHE_DIR=/data` |
| User | `visiofirm`, uid `10001`, created with a home directory |
| Baked-in environment | `VISIOFIRM_HOST=0.0.0.0`, `VISIOFIRM_CACHE_DIR=/data`, `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`, `PATH=/opt/venv/bin:$PATH` |

```bash
docker run -p 8000:8000 -v visiofirm-data:/data visiofirm:platform
```

`/data` holds everything that must survive the container: `visiofirm.db`,
`projects/` (the images and videos), `weights/`, `uploads/`, `tmp/`,
`secret.key` and `visiofirm.env`. Lose the volume and you lose the
annotations and the session signing key.

### The bind-mount ownership trap

The Dockerfile creates `/data` owned by uid 10001 and the final stages run as
that user. An empty **named volume** inherits that ownership, so the first
example works.

A **bind mount** does not: `-v "$PWD/data:/data"` keeps the host directory's
ownership, uid 10001 cannot create `projects/`, `weights/`, `tmp/` or
`uploads/` inside it, and the container dies on the first write. Either hand
the directory to the image's user:

```bash
mkdir -p ./data && sudo chown -R 10001:10001 ./data
docker run -p 8000:8000 -v "$PWD/data:/data" visiofirm:platform
```

or run as yourself, on a directory you already own:

```bash
docker run -p 8000:8000 --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" visiofirm:platform
```

The second form ignores the image's user entirely. Pick one and stay with it —
switching leaves files the other identity cannot write.

## Healthcheck

```
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3
  CMD curl -fsS http://localhost:8000/api/v1/health || exit 1
```

`GET /api/v1/health` needs no session and answers `{"status": "ok",
"version": "…"}`. It is a liveness probe: it says the ASGI app is answering,
not that the database is reachable. The 60-second start period gives the first
start room: it migrates the schema and, on an upgraded install, runs the
one-shot import described in [Upgrading](upgrading.md).

## The three compose arrangements

```bash
docker compose up                                                        # base
docker compose -f docker-compose.yml -f docker-compose.queue.yml up      # + Redis and a worker
docker compose -f docker-compose.yml -f docker-compose.postgres.yml up   # + PostgreSQL
```

Both overlays can be combined.

| Arrangement | Services | Platform ends up with |
|---|---|---|
| base | `visiofirm` | SQLite on the volume, `VISIOFIRM_JOB_BACKEND=inprocess` |
| `+ docker-compose.queue.yml` | `visiofirm`, `redis`, `worker` | `VISIOFIRM_JOB_BACKEND=redis`, `VISIOFIRM_REDIS_URL=redis://redis:6379/0` |
| `+ docker-compose.postgres.yml` | `visiofirm`, `postgres` | `VISIOFIRM_DATABASE_URL=postgresql+psycopg://…@postgres:5432/…` |
| both overlays | all of the above | both of the above, on the platform and on the worker |

### Why overlay files and not `--profile`

`redis`, `worker` and `postgres` are declared with profiles, so they do not
start by default. But a profile only starts a *service* — it does not tell the
application to use it. `docker compose --profile queue up` brings up Redis and
a worker while the platform keeps `VISIOFIRM_JOB_BACKEND=inprocess`: jobs
still run in the web process and the worker sits idle, which looks like it
worked and is not.

Each overlay file does both halves. It clears the profile (`profiles: !reset
[]`) so the service starts, *and* sets the environment variable that points
the app at it. `docker compose -f … -f … config` prints the result if you want
to check before starting.

### The nginx profile

`nginx` is profile-only, and it has the same split. Starting it is not enough:

```bash
VISIOFIRM_MEDIA_ACCEL_PREFIX=/_media docker compose --profile nginx up
```

Without that variable nginx proxies fine but the app keeps streaming media
itself, which is most of the reason to run nginx at all. Note also that the
`visiofirm` service still publishes its own port to the host under this
profile, so the app stays reachable on `8000` beside nginx on `80`; set
`VISIOFIRM_PORT` to something you are not exposing, or drop the mapping, if
that matters to you. [nginx](nginx.md) explains the config.

## Environment the compose files pass through

On the `visiofirm` service:

| Variable | Default in compose | Effect |
|---|---|---|
| `VISIOFIRM_SECRET_KEY` | unset, inherited from your shell | Unset, a key is generated and persisted on the volume. Set it with more than one replica. |
| `VISIOFIRM_DATABASE_URL` | unset, inherited | Unset, one SQLite file on the volume. The postgres overlay sets it. |
| `VISIOFIRM_MEDIA_ACCEL_PREFIX` | unset, inherited | Set to `/_media` only behind the nginx profile. |
| `VISIOFIRM_SECURE_COOKIES` | `false` | `true` behind TLS. |
| `VISIOFIRM_DEVICE` | `auto` | Passed through to inference. |
| `VISIOFIRM_JOB_BACKEND` | `inprocess` | The queue overlay sets `redis`. |
| `VISIOFIRM_REDIS_URL` | `redis://redis:6379/0` | Fixed in the file; only used when the backend is `redis`. |

The first three use the bare-name list form, so a variable you have not set on
the host stays genuinely unset rather than arriving as an empty string.

The `worker` service gets `VISIOFIRM_JOB_BACKEND=redis`,
`VISIOFIRM_REDIS_URL`, `VISIOFIRM_DEVICE`, `VISIOFIRM_MEDIA_ACCEL_PREFIX` and
`VISIOFIRM_DATABASE_URL` — workers write annotations, so they need the same
database and the same `/data` volume as the platform.

Variables read by compose itself, not by the application:

| Variable | Default | Effect |
|---|---|---|
| `VISIOFIRM_PORT` | `8000` | Host port mapped to the platform's 8000. |
| `VISIOFIRM_HTTP_PORT` | `80` | Host port mapped to nginx. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `visiofirm` for all three | The database server's credentials, and the URL the postgres overlay builds. |
| `TORCH_INDEX_URL` | `https://download.pytorch.org/whl/cpu` | Which torch wheels the worker image is built from. |

## First account

The container starts with an empty database. Register through the web UI, or
from the host:

```bash
docker compose exec visiofirm visiofirm users add --username alice --email alice@lab.local
docker compose exec visiofirm visiofirm doctor
docker compose exec visiofirm visiofirm db status
```

`users add` prompts for the password without echoing it, and also creates the
account's personal workspace. See [the CLI reference](../cli.md).
