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
| `Semantic Segmentation` | a class for every pixel ([guide](guides/semantic-segmentation.md)) | label PNGs, COCO (RLE) |
| `Classification` | one class per image | CSV |
| `Video Detection` | boxes on frames | the video formats: COCO video, MOT, masks |
| `Video Segmentation` | polygons on frames | the video formats except MOT |
| `Video Keypoints` | skeleton poses on frames, with persistent tracks | COCO video with keypoints |
| `3D Bounding Box` | boxes in metres on a depth map | KITTI 3D, nuScenes, CSV |
| `3D Scene` | boxes in point clouds and meshes ([guide](guides/three-d-scenes.md)) | KITTI 3D, nuScenes |

Each project has a folder under `projects/` holding its media. The annotations
live in the database, not in that folder.

## Annotations and suggestions

They are the same thing, distinguished by one field: an annotation with a
**confidence** came from a model, and one without came from a person. That is
why *accepting* a suggestion is a single update rather than a copy — the
confidence is cleared and the annotator's id is recorded.

Saving an image marks it **reviewed** and replaces everything on it, including
any suggestions still pending. Accepting a frame means its suggestions have been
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

The **workspace switcher** at the top of every page chooses which workspace
the dashboard shows: *All workspaces*, *Personal*, or one shared workspace, with
your role in each. The choice is saved with your account, so it follows you to
any browser, and it is where a new project goes unless you pick another. In
*All workspaces* each project card carries its workspace's emblem and name.
A workspace's emblem is the logo an owner uploaded, or a geometric mark
drawn from its name; your personal workspace's mark is round.

**Share**, on a project's card, in its editor and in its settings, does it all in
one dialog: a project in your personal workspace moves to a shared one, picked
or made there, and you invite people into it. Members see every project of the
workspace that is not private. Who may not invite sees who the members are.

To bring people in, an owner adds an existing account by username or email,
or **invites** anyone else: by email (the invitation works for that address
only) or with a **link** anyone holding it may use, each with a role and an
expiry of 1 to 90 days. VisioFirm sends no email; the owner copies the link
and passes it on. Someone without an account signs up through the link and
lands in the workspace; someone signed in is shown who invites them, to
what and as which role, and joins only by pressing *Accept and join*. Owners
see the pending invitations and can cancel them.

Manage workspaces under **Settings > Workspaces**, or with
[`visiofirm workspaces`](cli.md#visiofirm-workspaces) and the SDK's
[`invite`](guides/python-sdk.md#workspaces-and-invitations).

## Administrators

An **install administrator** runs the whole server; a workspace owner runs
only their workspace. The first account on an install is its
administrator until others are named. Administrators have the
[admin console](guides/settings.md#the-admin-console) at `/admin`: usage,
accounts, workspaces, project sizes, the sign-up policy, agents, storage
and the audit trail. They see which projects exist and how big they are, but
open a project's data only by joining its workspace, like anyone else.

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
