# Configuration reference

Three sources, least important first:

1. `visiofirm.env` in the cache directory, written by `visiofirm config set`
   and `visiofirm setup`
2. a project-local `.env`
3. environment variables

So a deployment can set one variable without losing the rest of its
configuration, and the wizard can persist answers without touching the
environment. `visiofirm config show` prints each value and which source it
came from.

Every setting is an environment variable named `VISIOFIRM_` plus the key in
upper case.

## Server

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_HOST` | `127.0.0.1` | Bind address. `0.0.0.0` to accept connections from elsewhere. |
| `VISIOFIRM_PORT` | `0` | `0` picks the first free port from 8000. |
| `VISIOFIRM_PUBLIC_URL` | the address of each request | The address people open VisioFirm at, e.g. `https://label.example.com`, without a path. Invitation links, passkeys, the MCP setup and plugins use it. Passkeys made at another host name stop working once it is set. Set it behind a proxy and wherever the server answers at several names. |
| `VISIOFIRM_SECRET_KEY` | generated | Signs session cookies. Generated once and persisted to `secret.key` with owner-only permissions. **Set the same one explicitly for every replica and worker** that does not share the cache folder, or sessions break as requests move between them and workers cannot sign webhooks. |
| `VISIOFIRM_TOKEN_TTL_DAYS` | `15` | How long a session cookie stays valid. |
| `VISIOFIRM_SECURE_COOKIES` | `false` | `true` behind TLS, so cookies carry the `Secure` flag. |
| `VISIOFIRM_MAX_UPLOAD_BYTES` | `20971520` | Largest file sent whole (direct and batched uploads), and largest chunk of a chunked one. A larger file is skipped and listed in the upload summary. |

An empty value means *unset*, not *set to empty* — Docker Compose's map form
always defines a variable, and an empty `VISIOFIRM_SECRET_KEY` arriving as a
configured empty key used to break every sign-in.

## Storage

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_CACHE_DIR` | per-platform | Root for the database, projects, weights and the signing key. |
| `VISIOFIRM_DATABASE_URL` | one SQLite file | A SQLAlchemy URL. PostgreSQL: `postgresql+psycopg://user:password@host/visiofirm`. Needs the `postgres` extra. |

## Media

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_MEDIA_MAX_AGE` | `3600` | `Cache-Control: private, max-age=…` on project media. Revalidation costs a 304. |
| `VISIOFIRM_MEDIA_ACCEL_PREFIX` | unset | An internal nginx location, e.g. `/_media`. When set, VisioFirm still authorises and resolves every request but hands the transfer to nginx. See [nginx](deployment/nginx.md). |

## Background jobs

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_JOB_BACKEND` | `inprocess` | `inprocess` runs jobs on threads in the web process; `redis` hands them to `visiofirm worker`. |
| `VISIOFIRM_REDIS_URL` | `redis://localhost:6379/0` | Used when the backend is `redis`. |
| `VISIOFIRM_JOB_WORKERS` | `2` | In-process job threads. |
| `VISIOFIRM_JOB_HISTORY` | `100` | Finished jobs kept in memory. |
| `VISIOFIRM_JOB_HISTORY_SECONDS` | `3600` | How long Redis keeps a finished job. |

## Errors and tracing

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_LOG_LEVEL` | `INFO` | Level of `<cache>/logs/visiofirm.jsonl` and of the console. |
| `VISIOFIRM_SENTRY_DSN` | unset | Also send errors to Sentry, redacted; needs `pip install 'visiofirm[sentry]'`. |
| `VISIOFIRM_TRACE_URL` | unset | A link to a trace, with `{trace_id}` in it; the Incidents page links each event to it. |

Tracing itself is on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set and the `otel`
extra is installed. See [Errors and incidents](deployment/errors-and-incidents.md).

## Inference

| Variable | Default | Meaning |
|---|---|---|
| `VISIOFIRM_DEVICE` | `auto` | `auto`, `cpu`, `cuda` or `mps`. `auto` falls back rather than failing when a device is absent. |
| `VISIOFIRM_BATCH_SIZE` | `0` | `0` selects a per-device default. |
| `VISIOFIRM_DETECTOR_IMAGE_SIZE` | `800` | Long-edge resize for open-vocabulary detection. |
| `VISIOFIRM_TORCH_THREADS` | `0` | `0` keeps the PyTorch default. |

Precision is chosen per device rather than configured: bfloat16 where it is
native, float16 on GPUs that only emulate it, and no autocast on CPUs without
AVX-512, where emulated bfloat16 is slower than float32. `visiofirm doctor`
prints the decision and its reason.

## Outside the server settings

These are read directly from the environment, not through `visiofirm config`.

| Variable | Read by | Meaning |
|---|---|---|
| `VISIOFIRM_CREDENTIALS` | `visiofirm login` and the commands that use it | The credentials file, instead of `~/.config/visiofirm/credentials.json`. |
| `VISIOFIRM_TOKEN` | the same, and the Python SDK's `Client.from_env()` | An access token to use instead of the stored one, e.g. in CI; `VISIOFIRM_API_KEY` wins when both are set. |
| `VISIOFIRM_PLUGINS` | the server and the CLI | Extra plugins to load, as comma-separated `module:function` entries, besides installed ones. |
| `VISIOFIRM_URL`, `VISIOFIRM_API_KEY`, `VISIOFIRM_PROJECT` | `visiofirm-mcp`; the URL and key also the CLI and `Client.from_env()` | The server, the token and a default project; see [MCP](guides/mcp.md) and the [Python SDK](guides/python-sdk.md#clientfrom_env). |
| `HF_HUB_OFFLINE` | the Hugging Face libraries | `1` never contacts the Hub; models must already be cached. See the [FAQ](faq.md#can-it-run-without-internet-access). |
| `HF_HOME` | the Hugging Face libraries | Where Hugging Face models are cached (default `~/.cache/huggingface`). |

To return a setting to its default, delete its line from the file
`visiofirm config path` prints.
