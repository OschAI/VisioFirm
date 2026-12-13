# Concepts

## Projects

A project is a set of images or videos, a fixed list of classes, and one
**setup type** that decides what the editor lets you draw. The setup type is
chosen at creation and does not change afterwards: an exporter maps geometry
to a format, and a project that held both rotated boxes and polygons could not
be written as either.

| Setup type | Geometry | Exports to |
|---|---|---|
| `Bounding Box` | axis-aligned rectangles | COCO, YOLO, Pascal VOC, CSV, masks |
| `Oriented Bounding Box` | rectangles plus a rotation | YOLO-OBB, CSV |
| `Segmentation` | polygons | COCO, YOLO-seg, masks |
| `Classification` | one label per image | CSV |
| `Video Detection` | boxes on frames | the video formats: COCO video, MOT, masks |
| `Video Segmentation` | polygons on frames | the video formats except MOT |
| `3D Bounding Box` | boxes in metres on a depth map | KITTI 3D, nuScenes, CSV |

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

| Role | Read | Annotate, import, change classes | Delete, archive, transfer, change visibility | Manage members |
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

A project is visible to every member of its workspace by default. Its owner
can make it **private** (only its creator and the workspace's owners see it),
**transfer** it to another workspace, or **archive** it: an archived project
is read-only and leaves the dashboard for the *Archived* tab. See the
[Danger zone](guides/settings.md#danger-zone).

Manage workspaces under **Settings > Organisations**, or with
[`visiofirm workspaces`](cli.md#visiofirm-workspaces).

## Jobs

Pre-annotation, tracking, depth estimation and bulk acceptance are
long-running, so they return a **job id** immediately and report progress at
`GET /api/v1/jobs/{id}` (add `?wait=60` to hold the request until the job
finishes). See [the REST API](api/index.md#jobs).

Where they run is configuration, not code: `inprocess` (the default) runs them
on threads inside the web process, and `redis` hands them to separate
`visiofirm worker` processes that can be scaled on their own. The platform
process never needs the model stack in the second arrangement. See
[Scaling](deployment/scaling.md).

## Accounts, tokens and API keys

An account signs in to the browser with a password or a passkey, optionally
followed by a code from an authenticator app. Scripts, the command line and MCP
agents use an **access token**, made under **Settings > Security** and limited
to the projects and access they need, with an expiry. Each account also has one
**API key** with all of its rights, for older scripts. Either goes in
`Authorization: Bearer <token>`. See [Security](security.md).
