# Concepts

## Projects

A project is a set of images or videos, a fixed list of classes, and one
**setup type** that decides what the editor lets you draw. The setup type is
chosen at creation and does not change afterwards: an exporter maps geometry
to a format, and a project that held both rotated boxes and polygons could not
be written as either.

| Setup type | Geometry | Exports to |
|---|---|---|
| `Bounding Box` | axis-aligned rectangles | COCO, YOLO, Pascal VOC, CSV, MOT |
| `Oriented Bounding Box` | rectangles plus a rotation | YOLO-OBB, CSV |
| `Segmentation` | polygons | COCO, YOLO-seg, masks |
| `Classification` | one label per image | CSV, folder-per-class |
| `Video Detection` | boxes on frames | COCO, MOT, mask sequence |
| `Video Segmentation` | polygons on frames | COCO, mask sequence |

Each project has a folder under `projects/` holding its media. The annotations
live in the database, not in that folder.

## Annotations and predictions

They are the same thing, distinguished by one field: an annotation with a
**confidence** came from a model, and one without came from a person. That is
why *accepting* a prediction is a single update rather than a copy — the
confidence is cleared and the annotator's id is recorded.

Saving an image marks it **reviewed** and replaces everything on it, including
any predictions still pending. Accepting a frame means its proposals have been
adjudicated, so leaving some behind would be misleading.

## Workspaces

Projects belong to a **workspace**, not to a person. Signing in creates your
own private one, so a single annotator never meets the concept; a team creates
a shared workspace and invites each other into it.

| Role | Read | Annotate, import, change classes | Delete the project | Manage members |
|---|---|---|---|---|
| `viewer` | yes | no | no | no |
| `editor` | yes | yes | no | no |
| `owner` | yes | yes | yes | yes |

Exports and image archives count as reads despite being `POST`s: a viewer may
take a copy of data they can already see.

A project in a workspace you do not belong to answers **404, not 403**, so
project names cannot be discovered by probing. Membership is checked before
the project is opened, and the same check guards the API, the dashboard, the
annotation page and the media route.

Manage workspaces from your profile page, or with
[`visiofirm workspaces`](cli.md#visiofirm-workspaces).

## Jobs

Pre-annotation, tracking and blind-trust acceptance are long-running, so they
return a **job id** immediately and report progress at `GET /api/v1/jobs/{id}`.

Where they run is configuration, not code: `inprocess` (the default) runs them
on threads inside the web process, and `redis` hands them to separate
`visiofirm worker` processes that can be scaled on their own. The platform
process never needs the model stack in the second arrangement. See
[Scaling](deployment/scaling.md).

## Accounts and API keys

An account signs in to the browser with a password and to the API with a key.
Generate a key on your profile page or with `visiofirm users api-key <user>`;
it goes in `Authorization: Bearer <key>`. Keys do not expire — issuing a new
one immediately invalidates the previous one.
