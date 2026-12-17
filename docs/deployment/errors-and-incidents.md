# Errors and incidents

When something breaks, VisioFirm keeps what an administrator needs to find
out why, on the server itself and without anyone's secrets:

- every request has an **id**, in the `X-Request-ID` header, in every error
  answer and in every log line written while it was served;
- the **logs** are JSON lines in `<cache>/logs/visiofirm.jsonl`;
- every **unexpected error** becomes an **incident**, which install
  administrators review under **Admin console > Incidents**;
- `visiofirm support-bundle` writes one **redacted zip** to attach to a bug
  report.

Nothing leaves the machine unless you turn on Sentry or OpenTelemetry below.

## Request ids

The server takes the `X-Request-ID` a proxy or a client sends (8 to 64
letters, digits, `.`, `_` or `-`) or makes one, and sends it back on the
response. Every error answer carries it in its body too:

```json
{
  "error": "internal_error",
  "detail": "An unexpected error occurred. The administrator can see it under Incidents.",
  "incident": "66f82c2f4b35",
  "request_id": "2b05e447b1534283"
}
```

A refusal (`400`, `403`, `404`, `409`...) has a `request_id` but no
`incident`: it is the answer working as intended. Background jobs keep the id
of the request that started them, so a job's log lines and its incident share
it. In nginx, `proxy_set_header X-Request-ID $request_id;` makes the access
log and VisioFirm's agree.

## Logs

Logging is set up once when the server starts:

- `<cache>/logs/visiofirm.jsonl`: one JSON object per line (`ts`, `level`,
  `logger`, `request_id`, `message`, and `traceback` for errors), rotated at
  10 MB with ten files kept;
- the console: the same records, readable.

`VISIOFIRM_LOG_LEVEL` (`INFO` by default) sets both. The
`VisioFirm_session_*.json` files of earlier versions are no longer written;
old ones can be deleted.

```bash
# Everything one request did:
grep '"request_id": "2b05e447b1534283"' ~/.cache/visiofirm_cache/logs/visiofirm.jsonl
```

## Incidents

An incident is one bug in one place. Four sources feed them:

| Source | What files one |
|---|---|
| `server` | an unexpected exception in a request, or a deliberate `5xx` (a model that failed to load, a full disk) |
| `job` | a background job (pre-annotation, tracking, depth, embeddings...) that stopped on an unexpected error; the job's status carries the incident id and a plain message, never the raw exception |
| `agent` | an assistant or MCP tool that broke, or the assistant's model provider failing |
| `browser` | an uncaught error, a rejected promise, an image that arrived but would not decode, or a `5xx` from a proxy, reported by people's browsers (ten a minute per account at most) |

Occurrences are grouped by a fingerprint: the source, the error's type, where
it happened (the route template, the job kind, the tool, the page) and the
frames of VisioFirm's own code without their line numbers. The incident's id
is the start of that fingerprint, so the same bug keeps its id across
restarts. When a browser meets a `5xx` the server already filed, it adds the
last 20 things the person did (API calls with their status and time, editor
actions) to the server's event as breadcrumbs.

**Statuses.** *Open*, *resolved* or *ignored*. A resolved incident that
happens again on a newer release opens again by itself; on the release it was
resolved on, it only counts. An ignored one stays ignored.

**Retention.** Each incident keeps its newest 50 events, and incidents not
seen for 90 days are dropped. Both are settings, on the Incidents page or
through `PUT /api/v1/admin/incidents/settings`.

**What is never stored.** Tokens (`vfp_`, `vfs_`, `vfo_`, bearer tokens,
JWTs, provider keys), passwords and secrets in `key=value` form, credentials
in URLs and e-mail addresses are removed from messages, tracebacks and
breadcrumbs before anything is written. Events keep the route template
(`/api/v1/projects/{name}/images/{filename}`), not the address, and no host
name. *Copy as GitHub issue* and the support bundle also remove the cache and
home folders and media file names.

### The Incidents page

**Admin console > Incidents** (a red badge counts the open ones) shows:

- open incidents and new ones today, events in 24 hours against the day
  before, people affected, browser errors, failed jobs and this server's
  error rate;
- the list, filtered by status, period, source, release and project, or by a
  search over the type, message, place, incident id or a **request id**, each
  with its events, a 14-day trend and the people it touched;
- for the one picked: the traceback with VisioFirm's frames highlighted, the
  latest event (request id and timing, who and through which channel, the
  project, the server, the trace), its breadcrumbs, and *Resolve*, *Ignore*
  and *Copy as GitHub issue*.

The Overview has an *Open incidents* tile. Everything is also in the API, the
SDK, the CLI and the agent tools:

| | |
|---|---|
| REST | `GET /admin/incidents?status&source&since&q&release&project`, `GET /admin/incidents/{id}`, `…/events`, `…/github-issue`, `PATCH /admin/incidents/{id}`, `GET /admin/incidents/summary`, `GET`/`PUT /admin/incidents/settings`, `GET /admin/support-bundle`; `POST /client-errors` for browsers |
| SDK | `client.admin.incidents(...)`, `incident.resolve()`, `.ignore()`, `.reopen()`, `.events()`, `client.admin.support_bundle(to=...)`; every SDK error has `.request_id`, and `.incident` for a `5xx` |
| CLI | `visiofirm incidents list\|show\|resolve\|ignore\|reopen`, `visiofirm support-bundle` |
| Agents | `list_incidents`, `get_incident`, `set_incident_status` (administrators, while *Agents may use admin tokens* is on) |

## Support bundle

```bash
visiofirm support-bundle                       # this machine's install
visiofirm support-bundle --server https://labels.example -o bundle.zip
```

The zip holds `about.json` (versions of VisioFirm, Python and the main
packages, the platform, the schema revision, the settings with secret ones
left out), `incidents.json` (open incidents with their latest event) and the
logs, newest first up to 50 MB, each redacted as above. Read it before you
attach it to an issue.

## Sentry and OpenTelemetry

Both are optional extras, off by default, configured only by the environment.

```bash
pip install 'visiofirm[sentry]'
VISIOFIRM_SENTRY_DSN=https://<key>@o0.ingest.sentry.io/0 visiofirm serve
```

With `VISIOFIRM_SENTRY_DSN` set, what VisioFirm logs at error level (every
incident is) also goes to Sentry, through the same redaction, with
`send_default_pii` off and no user attached.

```bash
pip install 'visiofirm[otel]'
OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318 visiofirm serve
```

With `OTEL_EXPORTER_OTLP_ENDPOINT` set, requests, SQL and outgoing HTTP are
traced to that OTLP collector (the other `OTEL_*` variables apply), and each
incident event stores its trace id. Set `VISIOFIRM_TRACE_URL` to a link with
`{trace_id}` in it, e.g. `https://jaeger.example/trace/{trace_id}`, and the
Incidents page links each event to its trace.

A variable set without its extra installed logs a warning and changes
nothing. The Incidents page says which exporters are on.
