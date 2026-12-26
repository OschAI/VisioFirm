# Webhooks

A webhook subscription POSTs a JSON document to your URL whenever a documented
event happens in VisioFirm. Subscriptions are **project-scoped** (events of
that project) or **workspace-scoped** (events of every project in the
workspace, plus workspace events such as members and invitations).

Deliveries are signed with **HMAC-SHA256** in `X-VisioFirm-Signature`, retried
with exponential backoff on network failures, 5xx and 429, and recorded in a
delivery log with the response status, a response excerpt, the error and the
latency.

## Subscribing

- **Project:** *Project settings → Webhooks → New subscription*. Owners and
  editors can create, edit, disable, test and delete subscriptions.
- **Workspace:** *Admin console → Webhooks* (install administrators) or
  `POST /api/v1/webhooks` with `org` (workspace owners).

A subscription names one or more events: exact names such as
`annotations.saved`, globs such as `annotations.*`, or `*` for every
documented event. `GET /api/v1/webhooks/events` lists the catalogue. The
catalogue the panel shows:

| Group | Events |
|---|---|
| Annotations and suggestions | `annotations.saved`, `annotations.deleted`, `annotations.relabelled`, `annotation.updated`, `annotation.deleted`, `predictions.written`, `predictions.accepted`, `predictions.discarded`, `flag.raised`, `flag.resolved` |
| Items and workflow | `images.added`, `images.deleted`, `image.assigned`, `image.submitted`, `image.accepted`, `image.rejected`, `image.skipped` |
| Comments and issues | `comment.created`, `comment.resolved`, `comment.reopened`, `issue.created`, `issue.resolved`, `issue.reopened` |
| Classes, tasks and schema | `class.schema_updated`, `class.renamed`, `class.merged`, `class.deleted`, `task.added`, `task.updated`, `task.archived`, `task.removed`, `schema.updated`, `column.created`, `column.updated`, `column.deleted`, `response.updated`, `meta.updated` |
| Video and model runs | `track.created`, `track.updated`, `track.deleted`, `tracking.completed`, `preannotation.completed`, `ocr.completed`, `depth.completed` |
| Projects and versions | `project.archived`, `project.unarchived`, `project.visibility`, `project.transferred`, `project.deleted`, `guide.updated`, `commit.created`, `branch.created`, `branch.merged`, `tag.created`, `annotation_set.submitted` |
| Workspace | `org.created`, `org.logo_changed`, `member.added`, `member.role_changed`, `member.removed`, `invitation.created`, `invitation.cancelled`, `invitation.accepted` |

A project-scoped subscription receives the events whose `project_id` is its
project. A workspace-scoped subscription receives every event in that
workspace. Internal events (agent tool calls, token use) are not delivered
even to `*`.

A model run over a project or a video tells when it has ended, with what it did in `data`:

| Event | After | `data` |
|---|---|---|
| `preannotation.completed` | pre-annotation: detection, segmentation, a scene model or CLIP | `run_id`, `model`, `processed`, `skipped`, `predictions` |
| `ocr.completed` | OCR pre-annotation | `run_id`, `engine`, `processed`, `skipped`, `predictions` |
| `depth.completed` | depth maps for the project | `model`, `processed`, `skipped` |
| `tracking.completed` | tracking in a video, whose id is the `target` | `run_id`, `video`, `model`, `frames`, `predictions` |

A run that fails, is cancelled or finds nothing to do sends none of them.

The **signing secret** (`whsec_…`) is returned once, when the subscription is
created, and stored sealed with `secretbox` (Fernet, derived from the install's
secret key). It can never be read back through the API or the UI. When one is
lost or has leaked, `POST /api/v1/webhooks/{id}/secret` replaces it and returns
the new one; deliveries are signed with it from then on.

A URL often carries a token of its receiver: chat services put it in the path,
others in the query string. Someone who may not change the subscription sees only
the URL's scheme and host, and the delivery log without the receiver's answers.
For everyone, those answers never repeat the query, the long parts of the path or
the signature. A webhook you may not see answers `404 Webhook not found`, as one
that does not exist.

## The payload

```json
{
  "id": "8c1d4d0a0f3e4c6ab7f2d1e9a5b3c7d2",
  "event": "annotations.saved",
  "timestamp": "2026-12-16T10:15:30.123456+00:00",
  "project_id": 3,
  "project": "Harbour",
  "org_id": 1,
  "target": "42",
  "actor": {"user_id": 1, "kind": "human", "session_id": null, "ip": "127.0.0.1", "channel": "web"},
  "data": {"count": 4, "reviewed": true}
}
```

One save sends one `annotations.saved`, also a save of many frames of a video. Only a batch
of images (`POST .../annotations/batch`) sends one for each image:

| Saved | `target` | `data` |
|---|---|---|
| an image | the image's id | `count` of its annotations, `reviewed` |
| one frame of a video | the frame's image id | the same, `video_id`, `frame_number` |
| several frames together | the video's id | `count` for all of them, `reviewed`, `video_id`, and `frames`: how many as `count`, `first`, `last`, and up to 100 of them each in `numbers` |

A draft (`reviewed` false: *Save*, and what the editors save by themselves after each
edit) is sent up to 30 seconds later. Drafts of one image, or one frame, in that time are one
delivery, with the last count; an approval is sent at once, in place of the drafts before it.
The `goes_on` that [plugins](../architecture.md#plugins) read in the event is not in `data`: of the
drafts you get only the last, whichever that one went on from.

A track split, merged or given another class is told by the `track.*` events
alone; one deleted by `track.deleted` and `annotations.deleted`.

| Header | Meaning |
|---|---|
| `X-VisioFirm-Signature` | `sha256=<hex HMAC-SHA256 of the raw request body with the secret>` |
| `X-VisioFirm-Event` | the event name, e.g. `annotations.saved` |
| `X-VisioFirm-Delivery` | the payload's `id`; the same on a redelivery, so receivers can deduplicate |
| `X-VisioFirm-Timestamp` | Unix seconds when the attempt was signed |
| `User-Agent` | `visiofirm-webhook/1.0` |

Verify the signature against the **raw body bytes** before parsing:

```python
import hashlib
import hmac


def verify(secret: str, headers: dict[str, str], body: bytes) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers.get("X-VisioFirm-Signature", ""))
```

Answer with any `2xx` status to mark the delivery succeeded. `3xx` redirects
are not followed.

## Retries and the delivery log

Each delivery tries up to **4 times**: on a transport error, a `5xx` or a
`429`, it retries after 1 s, 5 s and 30 s (override with
`VISIOFIRM_WEBHOOK_BACKOFF=1,5,30`). A `4xx` other than `429` is permanent and
is not retried. A request times out after 10 s without an answer, and 20 s in all.

The server sends deliveries on threads of its own, so a receiver that is down
or slow holds up neither exports and other background jobs nor, for long, the
deliveries of other webhooks: webhooks take turns, and each sends first what has
been due longest. At most 16 requests are under way, two for one webhook, and the
second only while fewer than 8 are.
What is pending survives a restart. With several server or worker processes,
each attempt is made by one of them. Should a process die during an attempt, the
delivery is tried again a minute and a half later, so a receiver may see the same
`X-VisioFirm-Delivery` twice. Disabling a webhook ends its pending deliveries
at their next attempt; deleting it deletes them.

The panel's delivery log and `GET /api/v1/webhooks/{id}/deliveries` show for
each attempt:

- the event and when it happened;
- status `pending`, `success` or `failed`;
- attempt count;
- response HTTP status and the first 1000 characters of the receiver's answer,
  or the transport error;
- latency in milliseconds;
- **Redeliver**, which sends the same payload and `X-VisioFirm-Delivery` id
  again as a new delivery (`POST
  /api/v1/webhooks/{id}/deliveries/{delivery_id}/redeliver`).

**Send test** (`POST /api/v1/webhooks/{id}/test`) POSTs a synthetic
`webhook.test` event once, synchronously, and returns the delivery row; it is
useful while setting up a receiver. It is recorded in the log like any other
delivery.

## API

| Endpoint | Does |
|---|---|
| `GET /api/v1/webhooks/events` | the documented event names |
| `GET /api/v1/webhooks?project=&org=` | list subscriptions (newest first); no filter lists those you can see. With `project`, also its workspace's own subscriptions, which hear it too: `scope` is `org`, and the address is cut to its host for whoever may not change them |
| `POST /api/v1/webhooks` | create: `{url, events, name?, enabled?, project?}` or `org?`; returns `secret` once |
| `GET /api/v1/webhooks/{id}` | one subscription (never its secret) |
| `PATCH /api/v1/webhooks/{id}` | change `url`, `events`, `name` or `enabled` |
| `POST /api/v1/webhooks/{id}/secret` | replace the signing secret; returns the new `secret` once |
| `DELETE /api/v1/webhooks/{id}` | delete the subscription and its delivery log |
| `POST /api/v1/webhooks/{id}/test` | send a synthetic `webhook.test` delivery now |
| `GET /api/v1/webhooks/{id}/deliveries?status=&limit=` | that subscription's delivery log |
| `POST /api/v1/webhooks/{id}/deliveries/{delivery_id}/redeliver` | send a past delivery again |
| `GET /api/v1/deliveries?webhook_id=&project=&org=&status=&limit=` | delivery log across subscriptions |

URLs must be `http` or `https`, without credentials, whitespace or
link-local/cloud-metadata targets (`169.254.0.0/16`, `fd00:ec2::254`,
`metadata.google.internal`, multicast and reserved addresses), however they are
written: in decimal, hexadecimal or octal, with a trailing dot, or inside an
IPv6 address, a NAT64 one (`64:ff9b::/96`) included. A hostname that resolves to one of those addresses is refused when
the webhook is created or changed, and again at each attempt, retries included.
An attempt looks the name up once, checks every address it has, and connects to
one of those, so a name that changes in between leads nowhere else. Loopback and
private-network receivers are allowed: VisioFirm is local-first and self-hosted
receivers often run beside it. A name that led elsewhere when the webhook was
saved may not move there: its deliveries fail with *disallowed address* until
somebody saves the URL again. A name that does not resolve yet may lead to a
private address later only when an install administrator saves it. Webhooks of before 2.0
are looked up once, when the server starts.

If the server reaches the network through a proxy (`HTTP_PROXY`, `HTTPS_PROXY`),
the proxy looks the name up again and makes the connection itself: refuse
internal and metadata addresses there as well.

## SDK, CLI and agents

```python
from visiofirm import Client

vf = Client.from_env()
project = vf.project("Harbour")
hook = project.webhooks.create(
    "https://receiver.example/hooks/visiofirm",
    events=["annotations.saved", "issue.*"],
    name="Review bot",
)
print(hook.secret)  # shown once
project.webhooks.list()
project.webhooks.test(hook.id)
for delivery in project.webhooks.deliveries(hook.id):
    print(delivery.event, delivery.status, delivery.response_status)
project.webhooks.update(hook.id, enabled=False)
project.webhooks.redeliver(hook.id, delivery.id)
print(project.webhooks.rotate_secret(hook.id).secret)  # a new secret, shown once
project.webhooks.delete(hook.id)
```

A workspace's own subscriptions hear every one of its projects. Its owners
manage them through `vf.org_webhooks("field-lab")`, which has the same methods.
The async client has them all awaited. The CLI, with `--org field-lab` in place
of `--project` for a workspace:

```
visiofirm webhooks list --project Harbour
visiofirm webhooks create --project Harbour --url https://receiver.example/hook --events annotations.saved
visiofirm webhooks update --project Harbour 3 --events annotations.saved,issue.created --disable
visiofirm webhooks secret --project Harbour 3
visiofirm webhooks test --project Harbour 3
visiofirm webhooks deliveries --project Harbour 3 --status failed
visiofirm webhooks redeliver --project Harbour 3 --delivery-id 12
visiofirm webhooks delete --project Harbour 3
```

Agents have the same through `list_webhooks`, `list_webhook_deliveries`,
`create_webhook`, `update_webhook`, `delete_webhook` and `send_webhook`. Each
change is a dry run until it is confirmed, needs the permission a person would
need, and is refused the same targets. No tool ever returns a signing secret: a
person gets one with `visiofirm webhooks secret`.
