# REST API

One authenticated API over the same services the browser uses, so the UI, the
[Python SDK](../guides/python-sdk.md), the [command line](../cli.md) and `curl` all
go through one implementation. Every endpoint, with its parameters and models,
is in [the reference](reference.md), generated from the schema the
application produces.

The base URL is the server's address plus `/api/v1`:

```bash
BASE=http://localhost:8000/api/v1
curl "$BASE/health"     # {"status":"ok","version":"..."}; needs no credential
```

A running server also describes itself:

| URL | What |
|---|---|
| `/api/v1/docs` | Swagger UI: try requests against your own data |
| `/api/v1/openapi.json` | the OpenAPI document, for generating a client |

## Authentication

Every endpoint except `/health` needs an identity. Three are accepted:

| Credential | Sent as | Rights | Made |
|---|---|---|---|
| Access token (`vfp_...`) | `Authorization: Bearer vfp_...` | read only, read and annotate, or everything the account can do; all projects or a chosen few; an expiry | **Settings > Security**, shown once |
| API key | `Authorization: Bearer <key>` | everything the account can do; no expiry | **Settings > Security**, or `visiofirm users api-key` on the server; shown once |
| Session cookie | the `access_token` cookie the sign-in page sets | everything the account can do, until the session ends | signing in from a browser |

```bash
TOKEN=vfp_...
curl -H "Authorization: Bearer $TOKEN" "$BASE/projects"
curl -H "Authorization: Bearer $TOKEN" "$BASE/me"
```

Prefer an access token for scripts and agents: it can be limited to what the
script needs and revoked on its own. A read-only token is refused any write
with `403`. A token limited to some projects answers `404` for every other
project. `GET /me/tokens` lists your tokens with their access, projects,
expiry and last use, never the secret. How to make and revoke them is in
[Account security](../guides/account-security.md#access-tokens).

**Browser-only endpoints.** Making a token (`POST /me/tokens`), issuing an API
key (`POST /me/api-key`), MCP snippets, and anything that changes how the
account signs in (`/me/password`, `/me/2fa/*`, `/me/passkeys/*`,
`/me/sessions/revoke-others`) accept only the session cookie. A request that
carries an `Authorization` header gets `401`, so a leaked token can never mint
a broader one. Listing and revoking tokens and sessions work with any
credential.

## Projects and permissions

Projects are addressed by their folder name, which is unique on an install:
`/projects/{name}/...`. Your role in the project's organisation decides what
you may do: viewers read (exports count as reads), editors also write, owners
also change visibility, transfer, archive and delete. See
[Concepts](../concepts.md#workspaces).

- A project in an organisation you do not belong to, or one your token does
  not cover, answers **404, not 403**, so project names cannot be discovered
  by probing.
- An **archived** project can be read and exported, unarchived, transferred or
  deleted. Every other write answers `409` with `"error": "archived"`.

## Errors

Every failure has the same JSON body:

```json
{
  "error": "archived",
  "detail": "This project is archived: unarchive it to make changes",
  "context": {"project": "Harbour"}
}
```

`error` is a stable code to branch on, `detail` a sentence for a person, and
`context` (optional) structured detail.

| Status | `error` | When |
|---|---|---|
| 400 | `invalid_request` | the request does not make sense for this project, its body cannot be read, or a file is over `VISIOFIRM_MAX_UPLOAD_BYTES` |
| 401 | `unauthenticated` | no credential, an expired or revoked one, or a browser-only endpoint called with a token |
| 401 | `another_account` | the request names the person a page was made for (`X-VisioFirm-Page-User`), and somebody else is signed in on that browser now; nothing was read or changed. Only pages send it |
| 401 | `wrong_credential` | a password given to confirm a change of your account is wrong, or a passkey is not known or not verified; it says nothing of your session |
| 403 | `forbidden` | your role or your token does not allow it |
| 403 | `admin_required` | an `/admin` route for someone who is not an install administrator; `context.reason` is `not_admin`, `token_scope`, `token_projects` or `agents_off` |
| 403 | `two_factor_required` | the install requires two-step sign-in and this browser session has not set it up |
| 404 | `not_found` | no such thing, or one you may not see |
| 405 | `method_not_allowed` | the address is there, but not for this method; `Allow` names those it has |
| 409 | `conflict`, `archived` | it exists already, something is already running, or the project is archived |
| 409 | `classes_locked` | the class list is locked for you; nothing was changed. `context` has the `reason`, the `changes` refused, who decides (`decided_by`), and whether they can be asked for (`can_ask`, with `POST /projects/{name}/classes/requests`) |
| 412 | `stale` | `If-Match` no longer matches: someone changed the annotations, the answers or the schema since you read them |
| 422 | `invalid_request` | the body or a parameter failed validation; `context.problems` lists each field |
| 422 | `nothing_there` | a click or a box is where there is nothing to take, such as no points of a scene; `detail` says what to do |
| 422 | `incomplete_scope` | what to change is named by halves, such as frames without their `video_id`, or by a query parameter that the endpoint does not have or takes only once; nothing was changed |
| 422 | `all_left_out` | the `error_code` of a job, never of a request: a run of a model had to leave out every image; `detail` counts the reasons |
| 429 | `too_many_attempts` | a password was wrong too often: wait `Retry-After` seconds |
| 429 | `quota_exceeded` | a limit is reached, such as the errors a page may report in a minute; `detail` says which |
| 500 | `inference_failed` | a model could not load or run; `detail` says which |
| 500 | `internal_error` | a bug; the body carries an `incident` id that matches a traceback in the server log |
| 501 | `not_installed` | the packages of a model are not installed on the server; `detail` has the command that installs them |
| 502 | `endpoint_failed` | the language model of an LLM endpoint did not answer, or not as one does; `detail` says why |
| 503 | `database_busy` | another change held the database (SQLite) for over ten seconds: send the request again after `Retry-After` seconds |
| 503 | `storage_unavailable` | the object storage that a plugin keeps the media in does not answer: try again after `Retry-After` seconds |
| 507 | `insufficient_storage` | the server has not enough disk space for what was asked: free some, then send it again. Also the `error_code` of a job |

A validation failure names each field:

```bash
curl -s -X POST "$BASE/projects" -H "Authorization: Bearer $TOKEN" \
     -H 'Content-Type: application/json' -d '{"setup_type":"Nope"}'
```
```json
{"error": "invalid_request", "detail": "2 fields are invalid",
 "context": {"problems": [
   {"field": "setup_type", "message": "Input should be 'Bounding Box', 'Oriented Bounding Box', ..."},
   {"field": "classes", "message": "Field required"}]}}
```

A 500 never contains SQL, paths or a stack trace.

In [the schema](openapi.json), every operation lists the 4xx answers above as
`ErrorResponse`, and its `operationId` is the name of the function that
serves it (`list_images`, `save_batch`), so a generated client gets stable
method names.

## A few requests

```bash
# Create a project
curl -X POST "$BASE/projects" -H "Authorization: Bearer $TOKEN" \
     -H 'Content-Type: application/json' \
     -d '{"name":"Harbour","setup_type":"Bounding Box","classes":["boat","crane"]}'

# Upload images (multipart; one "files" part per image)
curl -X POST "$BASE/projects/Harbour/images" -H "Authorization: Bearer $TOKEN" \
     -F files=@quay.jpg -F files=@dock.jpg
# {"added":2,"received":2,"rejected":[]}

# Replace the annotations of one image
curl -X PUT "$BASE/projects/Harbour/images/quay.jpg/annotations" \
     -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
     -d '{"annotations":[{"label":"boat","type":"rect","x":12,"y":30,"width":80,"height":40}]}'
# {"saved":1,"etag":"\"9b67c3a2522050f915d7\""}

# Export a YOLO dataset
curl -X POST "$BASE/projects/Harbour/exports" -H "Authorization: Bearer $TOKEN" \
     -H 'Content-Type: application/json' -d '{"format":"YOLO"}' -o harbour.zip
```

`POST .../images` takes `.jpg`, `.jpeg`, `.png`, `.webp` and `.avif` files.
A file that is not a readable image is listed in `rejected`; one whose name
is already in the project is not added. Archives, videos and annotation files
go through the resumable `/uploads` endpoints the browser uses; see
[Importing data](../guides/importing.md).

## Concurrent edits: ETag and If-Match

`GET .../images/{file}/annotations` returns an `ETag` header (also `etag` in
the body) that fingerprints the image's annotations and suggestions (`predictions` in the API). Send it
back as `If-Match` on a write, and the write is refused with `412 stale` if
someone changed the image in between, and the body's `context.current_etag`
holds the new value:

```bash
ETAG=$(curl -s -D - -o /dev/null "$BASE/projects/Harbour/images/quay.jpg/annotations" \
       -H "Authorization: Bearer $TOKEN" | grep -i '^etag:' | cut -d' ' -f2 | tr -d '\r')

curl -X PUT "$BASE/projects/Harbour/images/quay.jpg/annotations" \
     -H "Authorization: Bearer $TOKEN" -H "If-Match: $ETAG" \
     -H 'Content-Type: application/json' -d '{"annotations":[]}'
```

A video's frames have tags as well. `GET .../videos/{id}/annotations` gives each
frame's `etag`; a frame it does not list has no annotation, and its tag is the
video's `empty_frame_etag`, in `GET .../videos`. Send it with
`PUT .../videos/{id}/frames/{n}/annotations`. `PUT .../videos/{id}/annotations`
takes up to 10,000 frames at once (`frames_at_once`), each with its `etag`.

`If-Match` is accepted by `PUT .../annotations`, also a frame's, `PUT .../predictions`,
`PATCH` and `DELETE .../annotations/{id}`, `PUT .../items/{id}/response`,
`PUT /projects/{name}/schema` and `PUT .../classes/{class}/schema`, each with the `ETag` of its own `GET`.
The last two share one: any change of the project's schema makes a new one. **Without `If-Match`, the last
write wins**, and replaces what others stored since you read, without a word.
Every successful write returns the new `ETag`.

A `PUT .../annotations` replaces everything on the image, pending suggestions
included, and marks it reviewed. `"mark_reviewed": false` leaves it
unreviewed; `"draft": true` keeps suggestions as suggestions.

A call that would remove the annotations or suggestions of more than one image,
and gives those images nothing in their place, needs the review permission (403
otherwise). The frames of one video count as one image.

What a person saves (`PUT .../annotations`, a batch's `annotations`, a video
frame, someone's own set, a `PATCH` that changes the class) has to use classes
the task has; otherwise it answers `400` and names the class. Suggestions may
name any class. Spaces around a class name are dropped, a polygon whose points
are all on one line is refused, and a mask sent without `bbox` gets the box
around its pixels. A class or such a polygon that the image already carries, in
its annotations, its suggestions or someone's own set, may stay as it is.

An object with a `track_id` has to be of the class that its track has when it is
stored: `400` otherwise, and `404` if the track was merged into another meanwhile.

What changes many frames of a video at once (a track split, merged, deleted or of
another class, `PUT .../videos/{id}/annotations`) takes `etags` in the body, by frame
number, in place of `If-Match`. If one is another by now, the answer is
`409 frames_changed` with those frames in `context.frames`, and nothing is changed.

These endpoints, and those that delete or accept, answer `422 incomplete_scope`
to a query parameter they do not have, and to one sent twice that takes a single
value: `DELETE .../annotations?class=car` would otherwise delete everything.

## Listing images

`GET .../images` returns a plain list: everything by default, or a slice with
`limit` (up to 10000) and `offset`. For a project of any size, page through it
instead:

```bash
curl "$BASE/projects/Harbour/images/page?limit=200" -H "Authorization: Bearer $TOKEN"
# {"items":[...],"next_cursor":"200"}
curl "$BASE/projects/Harbour/images/page?limit=200&after=200" -H "Authorization: Bearer $TOKEN"
```

Pass the previous page's `next_cursor` as `after`; it is `null` on the last
page. A page holds 100 images by default and 500 at most. The cursor seeks
through an index, so a page deep in a large project costs what the first one
does.

Both endpoints take the same filters: `status` (`done`, `pre_annotated`,
`unannotated`), `search` (part of the filename), `annotated`, `predicted`,
`reviewed`, `flagged`, `has_class`, `min_confidence`, `max_confidence`,
`min_boxes`, `max_boxes`, `origin` (`*` is a wildcard), and an `order` of
`id`, `-id`, `name` or `-name`. Alongside them:

| Endpoint | Returns |
|---|---|
| `GET .../images/counts` | totals by status, and how many match the filter |
| `GET .../images/position?filename=` | an image's index under the same filter and order |
| `GET .../images/{file}/thumbnail` | a cached 256 px WebP |

## Jobs

Pre-annotation, tracking, depth estimation, similarity indexing and other long
work return a job at once rather than blocking:

```bash
JOB=$(curl -s -X POST "$BASE/projects/Harbour/predictions" \
      -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
      -d '{"mode":"custom-model","model":"yolo26n.pt","box_threshold":0.35}' | jq -r .id)

curl "$BASE/jobs/$JOB?wait=60" -H "Authorization: Bearer $TOKEN"
# {"id":"af985a6efe13","kind":"preannotate","state":"completed","progress":100.0,
#  "detail":"1/1 images","result":{"processed":1,"skipped":0,"predictions":0,"by_class":{}}}
```

`GET /jobs/{id}?wait=N` holds the request until the job finishes or `N`
seconds pass (at most 120), then returns its state, so a client needs no
polling loop. Without `wait` it answers at once.

| Field | Meaning |
|---|---|
| `state` | `pending`, `running`, `completed`, `failed` or `cancelled` |
| `progress` | a percentage |
| `detail` | a short status line, or the reason it failed |
| `result` | the finished job's counters |

`DELETE /jobs/{id}` asks a job to stop; `GET /jobs` lists active jobs. Jobs
are kept in memory for a while after they finish (see `VISIOFIRM_JOB_HISTORY`
in [Configuration](../configuration.md#background-jobs)).

## Route groups

| Group | Covers | Paths |
|---|---|---|
| [Meta](reference.md#meta) | health, devices, models, jobs, your account, display preferences, API key | `/health`, `/devices`, `/models`, `/jobs`, `/me`, `/me/preferences`, `/me/api-key` |
| [Me](reference.md#me) | password, passkeys, two-step sign-in, sessions, access tokens | `/me/password`, `/me/passkeys`, `/me/2fa`, `/me/sessions`, `/me/tokens` |
| [Organisations](reference.md#organisations) | workspaces and members | `/orgs` |
| [Projects](reference.md#projects) | create, list, settings, classes, visibility, transfer, archive, delete, export, import | `/projects`, `/projects/{name}`, `.../settings`, `.../exports`, `.../imports` |
| [Uploads](reference.md#uploads) | resumable, chunked uploads that an import then consumes | `/uploads` |
| [Media](reference.md#media) | images and videos: list, page, counts, upload, delete, thumbnails, render | `.../images`, `.../videos` |
| [Annotations](reference.md#annotations) | read and write annotations and suggestions, many images in one request, a semantic segmentation image's label map as a PNG, bulk changes, pre-annotation, accepting, tracking | `.../annotations`, `.../annotations/batch`, `.../mask`, `.../predictions`, `.../tracking` |
| [OCR](reference.md#ocr) | read text on an image or region synchronously, set a reading order, search the project's transcriptions | `.../ocr`, `.../reading-order`, `.../text` |
| [Assist](reference.md#assist) | single-image detection, similarity search, the labelling guide, class rename and merge, review flags, undoing an agent session | `.../detect`, `.../similarity`, `.../guide`, `.../flags` |
| [Segment](reference.md#segment) | one-click segmentation | `.../segment` |
| [Depth](reference.md#depth) | depth maps, point clouds, 3D boxes | `.../depth`, `.../pointcloud`, `.../box3d` |
| [Versions](reference.md#versions) | commits, tags, refs, diffs | `.../versions` |
| [Agent](reference.md#agent) | the assistant: endpoints, sessions, tools, approvals, MCP setup | `/agent` |
| [Admin](reference.md#admin) | install settings, for administrators | `/admin/settings` |
| [Webhooks](reference.md#webhooks) | project- or organisation-scoped subscriptions, signed deliveries, retries, test send, redeliver and the delivery log | `/webhooks`, `/webhooks/{id}`, `/webhooks/events`, `.../deliveries`, `.../test`, `.../redeliver`, `/deliveries` |

Many read endpoints take `ref` (a tag, branch or commit) to read a past
version, and an export takes `ref` in its body. See
[Dataset versions](../guides/versions.md).

## Compatibility

The prefix is `/api/v1`. Fields are added to responses without a new prefix,
so parse permissively and ignore what you do not recognise. Removing or
renaming anything changes the prefix.
