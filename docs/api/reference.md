# REST API reference

Generated from the application's OpenAPI schema by
`docs/generate_api_reference.py`. A running instance serves the same
document interactively at `/api/v1/docs`, and the raw schema at
`/api/v1/openapi.json`.

Every endpoint requires authentication: an API key or a JWT in
`Authorization: Bearer`, or the browser session cookie. See
[Authentication](index.md#authentication).

## Endpoints

### Annotations

#### `DELETE /api/v1/projects/{name}/annotations`

Delete annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `image` | query | no | string |
| `video_id` | query | no | integer |
| `start_frame` | query | no | integer |
| `end_frame` | query | no | integer |
| `predictions` | query | no | boolean |
| `mine_only` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/annotations`

Annotations and predictions for one image

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationPage` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/images/{filename}/annotations`

Replace an image's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/predictions`

Start AI pre-annotation

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `PreannotateRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/projects/{name}/predictions`

Discard predictions

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/predictions/accept`

Promote predictions to annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AcceptPredictionsRequest`

| Status | Returns |
|---|---|
| 200 | `Accepted` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/annotations`

Every annotation of a video, by frame

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations`

Replace a video frame's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `frame_number` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/videos/{video_id}/tracking`

Track objects across frames

Propagate the given annotations from ``start_frame`` to ``end_frame``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 422 | `HTTPValidationError` |

### Depth

#### `POST /api/v1/projects/{name}/depth`

Estimate depth for the whole project

Run the depth pass over every image that does not have one yet.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DepthRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/depth/models`

Depth models available

The catalogue, best first.

The client needs more than the names: whether a model infers the camera
decides whether the field-of-view control is worth showing at all.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DepthModelOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/box3d`

Stand a 3D box in a 2D rectangle

Turn a rectangle drawn on the photograph into a metric 3D box.

Synchronous and `def`, like the depth estimate it leans on: the work is
numpy over a cached array, and Starlette runs a sync handler in its
threadpool rather than stalling the event loop.

A read, for the same reason the depth endpoints are: it derives a
measurement from the image and stores no annotation. Saving the box is a
separate, authenticated write through the annotations endpoint.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `LiftRequest`

| Status | Returns |
|---|---|
| 200 | `Box3DIn` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/camera`

The camera a point cloud is unprojected with

What the cloud was built with: the inferred camera, or an assumed one.

`inferred` tells the viewer which it got, so it can show the field-of-view
control only when there is nothing better to use.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `hfov` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CameraOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/depth`

An image's cached depth map

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DepthOut` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/depth`

Estimate depth for one image

Estimate, or return what is cached.

Synchronous and `def`, not `async def`: the model takes a second or two,
and Starlette runs a sync handler in its threadpool rather than stalling
the event loop for every other request.

A read despite the POST and despite writing a cache entry. Depth is
derived from the image the way a thumbnail is -- it adds no annotation and
changes no data -- so a viewer who may look at the photograph may look at
its depth. The POST is only because it carries a body.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DepthRequest`

| Status | Returns |
|---|---|
| 200 | `DepthOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/depth/preview`

The depth map as a colour image

The Depth view's image.

The stored map is a 16-bit PNG, which a browser renders as a flat grey
smear: the sky and the near kerb come out nearly the same shade because
the range is linear in metres and most of it is spent on the far field.
This serves the same data inverse-scaled and colour-mapped, with the
pixels the model could not judge painted flat rather than coloured as if
it had.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/pointcloud`

Depth unprojected into points

A packed binary cloud: a 32-byte header, then positions, then colours.

Binary rather than JSON because 250 000 points is 3 MB packed and roughly
25 MB as text, and the browser can hand the bytes straight to a
``Float32Array``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `stride` | query | no | integer |
| `hfov` | query | no | number |
| `max_depth` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

### Media

#### `GET /api/v1/projects/{name}/images`

List images

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `annotated` | query | no | boolean |
| `limit` | query | no | integer |
| `offset` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images`

Upload images directly

Straightforward path for scripts and the SDK.

Browsers use the resumable ``/uploads`` endpoints instead, which survive a
dropped connection mid-file.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_upload_images_api_v1_projects__name__images_post`

| Status | Returns |
|---|---|
| 201 | `UploadResult` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/projects/{name}/images`

Delete images

Remove images from disk and the database; annotations cascade.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DeleteImagesRequest`

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/archive`

Download images as a zip

Zip the selected images. Sync so the zip runs off the event loop.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DeleteImagesRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos`

List videos

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `VideoOut[]` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/frames`

List registered frames

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `FrameOut[]` |
| 422 | `HTTPValidationError` |

### Meta

#### `GET /api/v1/devices`

What this host can run on

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DeviceInfo` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/health`

Liveness probe

| Status | Returns |
|---|---|
| 200 | `Health` |

#### `GET /api/v1/jobs`

List active jobs

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus[]` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/jobs/{job_id}`

Poll a job

| Parameter | In | Required | Type |
|---|---|---|---|
| `job_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/jobs/{job_id}`

Cancel a job

| Parameter | In | Required | Type |
|---|---|---|---|
| `job_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/me`

The signed-in account

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Account` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/api-key`

Issue a new API key

Replaces any existing key; the old one stops working immediately.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ApiKey` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/models`

Installed inference backends

Optional backends appear with ``available: false`` and their missing
imports, rather than failing only once a job is submitted.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ModelCatalog` |
| 422 | `HTTPValidationError` |

### Organisations

#### `GET /api/v1/orgs`

Workspaces you belong to

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `OrganisationOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/orgs`

Create a shared workspace

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `OrganisationCreate`

| Status | Returns |
|---|---|
| 201 | `OrganisationOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/orgs/{slug}/members`

List members

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `MemberOut[]` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/orgs/{slug}/members`

Invite or re-role a member

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `MemberUpsert`

| Status | Returns |
|---|---|
| 200 | `MemberOut` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/orgs/{slug}/members/{username}`

Remove a member

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `username` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

### Other

#### `GET /`

Root

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /annotation/{project_name}`

Annotation

Annotation workspace for one project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `project_name` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /auth/login`

Auth.Login

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/login`

Auth.Login Post

**Body** (`application/x-www-form-urlencoded`): `Body_auth_login_post_auth_login_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/logout`

Auth.Logout

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /auth/profile`

Auth.Profile

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/profile`

Auth.Profile Post

**Body** (`application/x-www-form-urlencoded`): `Body_auth_profile_post_auth_profile_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/register`

Auth.Register

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/register`

Auth.Register Post

**Body** (`application/x-www-form-urlencoded`): `Body_auth_register_post_auth_register_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/reset_password`

Auth.Reset Password

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/reset_password`

Auth.Reset Password Post

Change a password, given the current one.

It used to set any account's password from its name alone, so anyone who
could reach the server could take over any account. A forgotten password
is now reset by an administrator: ``visiofirm users passwd <user>``.

**Body** (`application/x-www-form-urlencoded`): `Body_auth_reset_password_post_auth_reset_password_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /dashboard/`

Dashboard

Project grid.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /projects/{filename}`

Serve Project File

Serve an image or video out of a project folder.

Authorisation and path containment happen here regardless of who
performs the transfer: with ``media_accel_prefix`` set, nginx does the
I/O via X-Accel-Redirect, so the files stay unreachable without a
session but never occupy the event loop.

The path is resolved before containment is checked, so "..", symlinks
and percent-encoded separators cannot escape the projects root --
unauthenticated GET /projects/../../etc/passwd used to return the file.

| Parameter | In | Required | Type |
|---|---|---|---|
| `filename` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

### Projects

#### `GET /api/v1/projects`

List projects

Every project in an organisation the signed-in account belongs to.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSummary[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects`

Create a project

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ProjectCreate`

| Status | Returns |
|---|---|
| 201 | `ProjectDetail` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/suggest-name`

A project name that is still free

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SuggestedName` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}`

Project detail

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectDetail` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/projects/{name}`

Delete a project

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/classes`

List classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/classes`

Add classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassesAdd`

| Status | Returns |
|---|---|
| 200 | `ClassesResult` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/exports`

Export annotations

Build the dataset archive and stream it back.

Declared `def`, not `async def`: building the archive is seconds of CPU
and disk, and Starlette runs a sync handler in its threadpool rather than
stalling the event loop for everyone else.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ExportRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/imports`

Import an upload

Add an upload's images, videos and annotations to an existing project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ImportRequest`

| Status | Returns |
|---|---|
| 200 | `ImportResult` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/statistics`

Annotation progress and class balance

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectStatisticsOut` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/style`

Save annotation display style

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationStyle`

| Status | Returns |
|---|---|
| 200 | `Saved` |
| 422 | `HTTPValidationError` |

### Segment

#### `POST /api/v1/projects/{name}/images/{filename}/segment`

Segment the object under a click

The object at the clicked points, as an outline and its bounds.

The first click on an image encodes it (tens of milliseconds on a GPU,
about a second on a CPU); later clicks on the same image reuse that.
With ``box3d`` the mask is also lifted into a metric 3D box, using the
image's depth map.

Synchronous and ``def``: the work is GPU-bound, and Starlette runs a sync
handler in its threadpool rather than stalling the event loop.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentRequest`

| Status | Returns |
|---|---|
| 200 | `SegmentOut` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/segment/prepare`

Load the click model and encode an image ahead of a click

Sent when the annotator picks the one-click tool or moves to another
image with it, so the first click does not also pay for loading the model.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/segment/heartbeat`

Keep the click model loaded while an editor is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/segment/release`

An editor closed; drop the click model if no other is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

### Uploads

#### `POST /api/v1/uploads`

Start an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 201 | `UploadCreated` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/uploads/{upload_id}`

Inspect an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `UploadStatus` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/uploads/{upload_id}`

Discard an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/uploads/{upload_id}/annotations`

Preview the annotation files in an upload

Report what the uploaded annotation files contain, before importing.

Lets the project wizard show which classes were recognised while the user
can still correct them.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `classes` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationSummary` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/uploads/{upload_id}/chunks`

Send one chunk

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_chunk_api_v1_uploads__upload_id__chunks_put`

| Status | Returns |
|---|---|
| 200 | `ChunkAccepted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/uploads/{upload_id}/files`

Assemble a file

Concatenate a file's chunks in order and verify it arrived intact.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/x-www-form-urlencoded`): `Body_assemble_api_v1_uploads__upload_id__files_post`

| Status | Returns |
|---|---|
| 200 | `FileAssembled` |
| 422 | `HTTPValidationError` |


## Models

### `AcceptPredictionsRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `min_confidence` | number | no |  |
| `video_id` | integer | no |  |

### `Accepted`

| Field | Type | Required | Description |
|---|---|---|---|
| `accepted` | integer | yes | Predictions promoted to annotations. |

### `Account`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `username` | string | yes |  |
| `email` | string | yes |  |
| `first_name` | string | yes |  |
| `last_name` | string | yes |  |
| `company` | string | no |  |
| `avatar` | string | yes |  |
| `api_key` | string | no |  |

### `AnnotationIn`

One annotation as a client sends it.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes |  |
| `type` | string | no |  |
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `x` | number | no |  |
| `y` | number | no |  |
| `width` | number | no |  |
| `height` | number | no |  |
| `rotation` | number | no |  |
| `segmentation` | number[] | number[][] | no | Flat [x,y,...] or nested [[x,y,...]]. |
| `points` | object[] | no |  |
| `box3d` | Box3DIn | no |  |
| `confidence` | number | no |  |
| `keyframe_frame` | integer | no | Frame this was drawn on. Interpolation and keyframe tracking need it. |

### `AnnotationOut`

One annotation as the API returns it.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | no |  |
| `image_id` | integer | no |  |
| `label` | string | yes |  |
| `type` | string | yes |  |
| `bbox` | number[] | no |  |
| `rotation` | number | no |  |
| `segmentation` | number[][] | no |  |
| `box3d` | Box3DIn | no |  |
| `confidence` | number | no |  |
| `user_id` | integer | no |  |

### `AnnotationPage`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationOut[] | yes |  |
| `predictions` | AnnotationOut[] | yes |  |
| `reviewed` | boolean | yes |  |

### `AnnotationSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationIn[] | no |  |
| `mark_reviewed` | boolean | no |  |
| `draft` | boolean | no | Keep work in progress without accepting anything: items sent with a confidence stay model proposals, and the image is not marked reviewed. Without it, a save is an approval and every item becomes the annotator's. |

### `AnnotationStyle`

| Field | Type | Required | Description |
|---|---|---|---|
| `style` | AnnotationStyleConfig | yes |  |

### `AnnotationStyleConfig`

The canvas's display settings, saved per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `version` | integer | no |  |
| `defaults` | ClassStyle | no |  |
| `selected` | ClassStyle | no |  |
| `preannotation` | ClassStyle | no |  |
| `classes` | object | no |  |

### `AnnotationSummary`

What an upload's annotation files contain, before committing to import.

| Field | Type | Required | Description |
|---|---|---|---|
| `coco_files` | string[] | no |  |
| `yolo_files` | string[] | no |  |
| `annotated_images` | integer | no |  |
| `class_mapping` | object | no |  |

### `ApiKey`

| Field | Type | Required | Description |
|---|---|---|---|
| `api_key` | string | yes |  |

### `BackendInfo`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `available` | boolean | yes |  |
| `description` | string | yes |  |
| `missing` | string[] | no |  |

### `Body_assemble_api_v1_uploads__upload_id__files_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes |  |
| `filename` | string | yes |  |
| `total_chunks` | integer | yes |  |
| `checksum` | string | no | Optional MD5 of the whole file. |

### `Body_auth_login_post_auth_login_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `identifier` | string | yes |  |
| `password` | string | yes |  |

### `Body_auth_profile_post_auth_profile_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `first_name` | string | no |  |
| `last_name` | string | no |  |
| `email` | string | no |  |
| `password` | string | no |  |
| `company` | string | no |  |
| `regenerate_api_key` | boolean | no |  |

### `Body_auth_register_post_auth_register_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `first_name` | string | yes |  |
| `last_name` | string | yes |  |
| `username` | string | yes |  |
| `email` | string | yes |  |
| `password` | string | yes |  |
| `company` | string | no |  |

### `Body_auth_reset_password_post_auth_reset_password_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `identifier` | string | yes |  |
| `current_password` | string | yes |  |
| `password` | string | yes |  |
| `password_confirm` | string | yes |  |

### `Body_put_chunk_api_v1_uploads__upload_id__chunks_put`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes | Client-chosen id, stable across a file's chunks. |
| `chunk_index` | integer | yes |  |
| `chunk` | string | yes |  |

### `Body_upload_images_api_v1_projects__name__images_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `files` | string[] | yes | One or more image files. |

### `Box3DIn`

An oriented 3D box in metres, in the camera frame.

| Field | Type | Required | Description |
|---|---|---|---|
| `cx` | number | yes |  |
| `cy` | number | yes |  |
| `cz` | number | yes | Metres in front of the camera. |
| `length` | number | yes | Extent along the view direction. |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `yaw` | number | no | Radians about the camera's down axis. |
| `pitch` | number | no | Radians about the box's width axis, after yaw. |
| `roll` | number | no | Radians about the box's length axis, after pitch. |

### `CameraOut`

The pinhole model a point cloud was unprojected with.

| Field | Type | Required | Description |
|---|---|---|---|
| `fx` | number | yes |  |
| `fy` | number | yes |  |
| `cx` | number | yes |  |
| `cy` | number | yes |  |
| `hfov_degrees` | number | yes |  |
| `inferred` | boolean | no | True when the depth backend estimated this camera rather than it being assumed. |

### `ChunkAccepted`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes |  |
| `chunk_index` | integer | yes |  |
| `received` | integer | yes |  |

### `ClassStyle`

How one class is drawn. Every field falls back to ``defaults``.

Open to extra keys, unlike the rest of the schema: this is presentation
state the canvas owns, and a browser running yesterday's bundle must not
have its settings silently dropped by today's server.

| Field | Type | Required | Description |
|---|---|---|---|
| `stroke_color` | string | no |  |
| `fill_color` | string | no |  |
| `stroke_width` | number | no |  |
| `fill_opacity` | number | no |  |
| `render_mode` | `outline` | `fill` | `outline_fill` | no |  |
| `dash` | number[] | no |  |

### `ClassesAdd`

| Field | Type | Required | Description |
|---|---|---|---|
| `classes` | string[] | yes |  |

### `ClassesResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `added` | integer | yes |  |
| `classes` | string[] | yes |  |

### `DeleteImagesRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | yes |  |

### `Deleted`

| Field | Type | Required | Description |
|---|---|---|---|
| `deleted` | integer | yes |  |

### `DepthModelOut`

One depth backend on offer.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `label` | string | yes |  |
| `backend` | `moge` | `yolo` | yes |  |
| `parameters_m` | number | yes | Parameter count, in millions. |
| `predicts_intrinsics` | boolean | yes | Whether it infers the camera, making the field of view setting unnecessary. |
| `note` | string | yes |  |
| `default` | boolean | yes |  |

### `DepthOut`

Where an image's depth map is and what it spans.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `model` | string | yes |  |
| `min_depth` | number | yes | Nearest estimated depth, in metres. |
| `max_depth` | number | yes |  |
| `width` | integer | yes |  |
| `height` | integer | yes |  |
| `url` | string | yes | The 16-bit PNG, scaled between min and max depth. |
| `preview_url` | string | no | The same map colour-mapped for display; what the Depth view shows. |
| `camera` | CameraOut | no | The camera the backend inferred, if it inferred one. |

### `DepthRequest`

Ask for one image's depth map.

| Field | Type | Required | Description |
|---|---|---|---|
| `model` | string | no | A name from GET /depth/models. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `refresh` | boolean | no | Re-estimate even if one is cached. |

### `DeviceInfo`

| Field | Type | Required | Description |
|---|---|---|---|
| `device` | string | yes | Resolved device and precision for this host. |
| `cuda_available` | boolean | yes |  |
| `inference_installed` | boolean | yes |  |

### `ExportRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `format` | string | yes |  |
| `images` | string[] | no |  |
| `videos` | string[] | no | Video filenames (or server paths) to export; all when omitted. |
| `split_choices` | string[] | no |  |
| `split_ratios` | object | no |  |
| `extract_frames` | boolean | no |  |
| `semantic` | boolean | no |  |

### `FileAssembled`

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `size` | integer | yes |  |

### `FrameAnnotations`

One frame's annotations, split by who made them.

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationOut[] | no |  |
| `predictions` | AnnotationOut[] | no |  |

### `FrameOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `frame_number` | integer | yes |  |
| `timestamp` | number | yes |  |
| `subsampled` | boolean | yes |  |

### `HTTPValidationError`

| Field | Type | Required | Description |
|---|---|---|---|
| `detail` | ValidationError[] | no |  |

### `Health`

| Field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes |  |
| `version` | string | yes |  |

### `ImageOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `filename` | string | yes |  |
| `url` | string | yes |  |
| `width` | integer | yes |  |
| `height` | integer | yes |  |
| `annotated` | boolean | no |  |
| `predicted` | boolean | no |  |
| `reviewed` | boolean | no |  |
| `annotator` | string | no |  |

### `ImportRequest`

Add an existing upload's contents to a project already created.

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |
| `target_fps` | number | no |  |

### `ImportResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `new_images` | integer | yes |  |
| `new_videos` | integer | yes |  |
| `annotated_images` | integer | yes |  |

### `JobStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `kind` | string | yes |  |
| `state` | `pending` | `running` | `completed` | `failed` | `cancelled` | yes |  |
| `progress` | number | yes |  |
| `detail` | string | no |  |
| `result` | object | no | Counters the finished job reported, e.g. {'processed': 12}. |

### `LiftRequest`

A 2D rectangle to stand a 3D box in, or an object's outline to fit one to.

| Field | Type | Required | Description |
|---|---|---|---|
| `x` | number | yes | Left edge, in image pixels. |
| `y` | number | yes | Top edge, in image pixels. |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `polygon` | object[][] | no | The object's outline in image pixels, as a one-click segmentation gives it. When present the box is fitted to the depth inside it, turned to face the way the object does; the rectangle is then only its bounds. |
| `model` | string | no | Depth model; the cached one by default. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |

### `MemberOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `username` | string | yes |  |
| `email` | string | yes |  |
| `role` | string | yes |  |

### `MemberUpsert`

| Field | Type | Required | Description |
|---|---|---|---|
| `username` | string | yes | Username or email. |
| `role` | `owner` | `editor` | `viewer` | no |  |

### `ModelCatalog`

| Field | Type | Required | Description |
|---|---|---|---|
| `segmenters` | BackendInfo[] | yes |  |
| `detectors` | object | yes | Published weights per task: detect, segment, obb, classify. |
| `open_vocabulary` | string[] | no | Zero-shot detectors addressed by name rather than a weight file. |
| `device` | string | yes | Resolved device and precision for this host. |

### `OrganisationCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |

### `OrganisationOut`

A workspace the signed-in account belongs to.

| Field | Type | Required | Description |
|---|---|---|---|
| `slug` | string | yes |  |
| `name` | string | yes |  |
| `personal` | boolean | yes |  |
| `role` | string | yes |  |

### `PreannotateRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `zero-shot` | `custom-model` | `clip` | no |  |
| `model` | string | no | 'tiny'/'base' for DINO, else a YOLO weight name or path. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `box_threshold` | number | no |  |
| `segmenter` | string | no | Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny. |

### `ProjectCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no | Auto-generated when omitted. |
| `description` | string | no |  |
| `setup_type` | SetupType | yes |  |
| `classes` | string[] | yes |  |
| `upload_id` | string | no | Chunked-upload batch to import. |
| `target_fps` | number | no |  |
| `org` | string | no | Slug of the owning organisation. Defaults to your personal workspace. |

### `ProjectDetail`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `created_at` | string | yes |  |
| `image_count` | integer | yes |  |
| `annotated_count` | integer | yes |  |
| `org` | string | yes |  |
| `role` | string | yes |  |
| `description` | string | yes |  |
| `classes` | string[] | yes |  |
| `annotation_style` | AnnotationStyleConfig | no |  |

### `ProjectStatisticsOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `total_images` | integer | yes |  |
| `annotated_images` | integer | yes |  |
| `non_annotated_images` | integer | yes |  |
| `reviewed_images` | integer | yes |  |
| `class_distribution` | object | yes |  |
| `annotations_per_image` | integer[] | yes |  |

### `ProjectSummary`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `created_at` | string | yes |  |
| `image_count` | integer | yes |  |
| `annotated_count` | integer | yes |  |
| `org` | string | yes |  |
| `role` | string | yes |  |

### `SaveResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `saved` | integer | yes | Annotations written. |

### `Saved`

Acknowledgement for a write with nothing else to report.

| Field | Type | Required | Description |
|---|---|---|---|
| `saved` | boolean | no |  |

### `SegmentClient`

Which open editor is asking; the click model stays loaded while any is.

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | yes | A random id the editor makes once per tab. |

### `SegmentOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `polygon` | object[][] | yes |  |
| `x` | number | yes |  |
| `y` | number | yes |  |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `score` | number | yes |  |
| `backend` | string | yes | The segmentation model that answered. |
| `box3d` | Box3DIn | no |  |

### `SegmentRequest`

One click (or several, or a box) on an image, to segment the object there.

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | yes | A random id the editor makes once per tab. |
| `points` | object[][] | no | Clicks in image pixels. |
| `labels` | integer[] | no | One per point: 1 keeps what is under it, 0 excludes it. |
| `box` | object[] | no | An optional box prompt, x1 y1 x2 y2 in image pixels. |
| `whole_object` | boolean | no | Prefer the whole object over SAM's best-scored part -- a person rather than their jacket. 3D projects always do. |
| `box3d` | boolean | no | Also fit a 3D box to the mask, from the image's depth map. |
| `model` | string | no | Depth model for box3d; the cached one by default. |

### `SetupType`

What a project asks its annotators to produce.

_No fields._

### `SuggestedName`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |

### `TrackRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `method` | `cv2` | `interpolate` | `sam2` | no |  |
| `tracker_type` | `csrt` | `kcf` | `mil` | `boosting` | `medianflow` | `tld` | `mosse` | no |  |
| `start_frame` | integer | yes |  |
| `end_frame` | integer | yes |  |
| `annotations` | AnnotationIn[] | yes |  |
| `use_keyframes` | boolean | no |  |
| `output_type` | `bbox` | `mask` | no |  |
| `sam_model` | string | no |  |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `bbox_padding_px` | integer | no |  |

### `UploadCreated`

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |

### `UploadResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `added` | integer | yes |  |
| `received` | integer | yes |  |
| `rejected` | string[] | no |  |

### `UploadStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |
| `files` | object | yes | Assembled filename to byte size. |
| `pending_chunks` | object | no | file_id to chunks received. |

### `ValidationError`

| Field | Type | Required | Description |
|---|---|---|---|
| `loc` | string | integer[] | yes |  |
| `msg` | string | yes |  |
| `type` | string | yes |  |
| `input` | object | no |  |
| `ctx` | object | no |  |

### `VideoOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `url` | string | yes |  |
| `duration` | number | yes |  |
| `fps` | number | yes |  |
| `frame_count` | integer | yes |  |
| `width` | integer | yes |  |
| `height` | integer | yes |  |

