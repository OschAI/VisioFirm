# REST API

One authenticated, resource-shaped surface over the same services the browser
uses, so the UI, the Python SDK and `curl` all go through a single
implementation. The full endpoint and model listing is in
[the reference](reference.md), generated from the schema the application
itself produces.

A running instance serves it interactively:

| URL | What |
|---|---|
| `/api/v1/docs` | Swagger UI — try requests against your own data |
| `/api/v1/redoc` | the same schema, laid out for reading |
| `/api/v1/openapi.json` | the raw OpenAPI document |

## Authentication

Every endpoint needs an identity. Three ways to present one, all equivalent:

```bash
# An API key: profile page, or `visiofirm users api-key <user>`
curl -H 'Authorization: Bearer <api-key>' http://localhost:8000/api/v1/projects

# A session token from /auth/login
curl -H 'Authorization: Bearer <jwt>' http://localhost:8000/api/v1/projects

# The browser's cookie, which is what the UI uses
```

API keys do not expire; issuing a new one invalidates the previous one
immediately.

## Shape of a request

```bash
BASE=http://localhost:8000/api/v1
KEY=<your api key>

# Create a project
curl -X POST "$BASE/projects" -H "Authorization: Bearer $KEY" \
     -H 'Content-Type: application/json' \
     -d '{"name":"Harbour","setup_type":"Bounding Box","classes":["boat","crane"]}'

# Upload images
curl -X POST "$BASE/projects/Harbour/images" -H "Authorization: Bearer $KEY" \
     -F files=@quay.jpg -F files=@dock.jpg

# Save annotations for one image
curl -X PUT "$BASE/projects/Harbour/images/quay.jpg/annotations" \
     -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
     -d '{"annotations":[{"label":"boat","type":"rect","x":12,"y":30,"width":80,"height":40}]}'
```

Projects are addressed by folder name, and that name is unique across an
install. A project in a workspace you do not belong to answers 404, not 403.

## Errors

Every failure uses one envelope:

```json
{
  "error": "invalid_request",
  "detail": "frame range start exceeds end",
  "context": {"start": 90, "end": 10}
}
```

| Status | `error` | When |
|---|---|---|
| 400 | `invalid_request` | the request does not make sense for this project |
| 401 | `unauthenticated` | no credentials, or expired ones |
| 403 | `forbidden` | your role does not allow it |
| 404 | `not_found` | no such thing — or you may not see it |
| 409 | `conflict` | it already exists, or something is already running |
| 413 | `payload_too_large` | the upload exceeds the configured limit |
| 422 | — | the body failed validation; `context.problems` names each field |
| 500 | `internal_error` | a bug. `context.incident` matches a logged traceback |

A 500 never leaks SQL, paths or stack internals. The incident id in the
response is what ties it to the server log.

## Long-running work

Pre-annotation, tracking and bulk acceptance return a job rather than
blocking:

```bash
JOB=$(curl -sX POST "$BASE/projects/Harbour/preannotations" \
      -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
      -d '{"mode":"custom-model","model":"yolo26m.pt","confidence":0.35}' | jq -r .id)

until [ "$(curl -s "$BASE/jobs/$JOB" -H "Authorization: Bearer $KEY" | jq -r .state)" \
        != "running" ]; do sleep 2; done
```

`state` is `pending`, `running`, `completed`, `failed` or `cancelled`;
`progress` is a percentage, and `result` carries the finished job's counters.

## Versioning

The prefix is `/api/v1`. Fields get added to responses without a version bump,
so parse permissively and ignore what you do not recognise. Anything removed
or renamed changes the prefix.
