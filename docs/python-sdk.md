# Python SDK

Two ways to drive VisioFirm from Python, for two different situations.

| | `visiofirm.Client` | `visiofirm.VFProjects` and friends |
|---|---|---|
| Talks to | a running server, over [`/api/v1`](api/index.md) | the local cache directory |
| Needs | a URL and an access token or API key | nothing; it opens the database itself |
| Use when | the server is somewhere else, or you want the same checks the UI gets | scripting on the machine that holds the data |

Both come with `pip install visiofirm`. `import visiofirm` is cheap: the
machine-learning dependencies load only when a local helper that needs them is
first used.

## Connecting

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key="vfp_...")
vf.health()  # {'status': 'ok', 'version': '...'}
vf.me()["username"]
```

`api_key` takes either kind of credential, both sent as
`Authorization: Bearer`:

- an **access token** (`vfp_...`), made under **Settings > Security**. It can be
  limited to read-only, to some projects, and given an expiry. Prefer it.
- the account's **API key**, which carries all of the account's rights and
  does not expire.

See [Account security](guides/account-security.md#access-tokens) for making
one. `Client(base_url, *, api_key=None, timeout=60.0)`: `timeout` is per
request, in seconds.

## Methods

### `Client`

| Method | Does | REST call |
|---|---|---|
| `health()` | liveness and server version | `GET /health` |
| `models()` | the detectors and segmenters this server can run | `GET /models` |
| `tracking_options()` | video tracking methods, the OpenCV trackers in the server's cv2 build, SAM 2.1 models | `GET /tracking` |
| `me()` | the account you are signed in as | `GET /me` |
| `tokens()` | your access tokens: access, projects, expiry, last use (never the secret) | `GET /me/tokens` |
| `revoke_token(token_id)` | revoke one token | `DELETE /me/tokens/{id}` |
| `sessions()` | browsers signed in to your account | `GET /me/sessions` |
| `sign_out(session_id)` | end one browser session | `DELETE /me/sessions/{id}` |
| `preferences()` | your display preferences | `GET /me/preferences` |
| `set_preferences(**changes)` | change some preferences, keep the rest | `PATCH /me/preferences` |
| `reset_preferences()` | back to the defaults | `DELETE /me/preferences` |
| `projects()` | every project you can see, as `Project` objects | `GET /projects` |
| `project(name)` | one project; raises `NotFound` at once if you cannot see it | `GET /projects/{name}` |
| `create_project(name, *, setup_type, classes, description="", files=None, target_fps=5.0, org=None)` | a new project of any type; `files` (images, videos, zips, folders, COCO/YOLO files) are uploaded and imported | `POST /projects` |
| `upload(sources)` | stage files and folders for an import, in batches and chunks as the browser does; returns `upload_id`, `stored`, `rejected` | `POST /uploads`, `/uploads/{id}/batch`, `/chunks`, `/files` |
| `job(job_id)` | a `Job` handle for an id | none until you call it |
| `jobs()` | active jobs | `GET /jobs` |
| `orgs()` | your workspaces: personal and each organisation, your role, member count, logo | `GET /orgs` |
| `invite(org, *, email=None, role="editor", expires_in_days=7)` | invite into an organisation you own: an existing account joins at once (`member`), anyone else gets a `link` to pass on, shown once; no `email` makes a link anyone may use | `POST /orgs/{slug}/invitations` |
| `invitations(org)` / `cancel_invitation(org, id)` | pending invitations, and cancelling one | `GET`, `DELETE /orgs/{slug}/invitations` |
| `admin` | the [admin console](#the-admin-console-clientadmin), for install administrators | `/admin/...` |
| `tools()` | the assistant's tool catalogue, as MCP clients see it | `GET /agent/tools` |
| `call_tool(tool, **arguments)` | run one tool; destructive ones return a dry run unless `confirm=True` | `POST /agent/tools/{tool}` |
| `request(method, path, **kwargs)` | any JSON endpoint under `/api/v1`, with errors raised as exceptions | the one you name |

### `Project`

| Method | Does | REST call |
|---|---|---|
| `detail()` | name, setup type, counts, classes, your role | `GET /projects/{name}` |
| `statistics()` | progress and class distribution | `GET /projects/{name}/statistics` |
| `class_balance()` | per class: annotations, images, share, sizes, under-represented; video frames and tracks; imbalance ratio; suggestions | `GET /projects/{name}/class-balance` |
| `classes()` | the class list, in order | `GET /projects/{name}/classes` |
| `add_classes(classes)` | add classes | `POST /projects/{name}/classes` |
| `rename_class(name, new_name, *, dry_run=False)` | rename a class and relabel everything carrying it | `POST /projects/{name}/classes/{class}/rename` |
| `merge_classes(sources, target, *, dry_run=False)` | fold classes into one | `POST /projects/{name}/classes/merge` |
| `delete_class(name, *, delete_annotations=False, dry_run=False)` | remove a class (and its annotations, if asked) | `DELETE /projects/{name}/classes/{class}` |
| `reorder_classes(classes)` | every class, in the new order | `PUT /projects/{name}/classes` |
| `guide()` · `set_guide(text)` | the labelling guide | `GET`, `PUT /projects/{name}/guide` |
| `images(*, annotated=None, limit=0, offset=0)` | images, all by default | `GET /projects/{name}/images` |
| `videos()` | videos | `GET /projects/{name}/videos` |
| `video_frames(video_id)` | every frame: number, timestamp, sampled or not | `GET /projects/{name}/videos/{id}/frames` |
| `video_annotations(video_id)` | by frame number: `annotations` (keyframes) and `predictions` (tracked, origin `tracker:<method>`) | `GET /projects/{name}/videos/{id}/annotations` |
| `save_frame_annotations(video_id, frame_number, annotations)` | replace one frame's boxes, e.g. to correct a tracked one | `PUT /projects/{name}/videos/{id}/frames/{n}/annotations` |
| `track(video_id, *, start_frame, end_frame, annotations, method, tracker_type, use_keyframes, output_type, sam_model, device)` | track from keyframe boxes (each with `keyframe_frame`); returns a `Job` | `POST /projects/{name}/videos/{id}/tracking` |
| `upload(source, *, batch_size=25)` | one image, or every image in a directory tree | `POST /projects/{name}/images` |
| `import_files(sources, *, target_fps=5.0)` | upload and import anything the import dialog takes: images, videos, zips, folders, annotation files | `POST /uploads…`, then `POST /projects/{name}/imports` |
| `import_upload(upload_id, *, target_fps=5.0)` | import what `Client.upload` staged | `POST /projects/{name}/imports` |
| `delete_images(filenames, *, dry_run=False)` | delete images with their annotations | `DELETE /projects/{name}/images` |
| `annotations(filename)` | annotations, predictions, reviewed flag and ETag of one image | `GET /projects/{name}/images/{file}/annotations` |
| `render(filename, *, overlay="both", max_side=1024)` | JPEG of the image with its boxes drawn and numbered | `GET /projects/{name}/images/{file}/render` |
| `save_annotations(filename, annotations, *, mark_reviewed=True)` | replace everything on one image | `PUT /projects/{name}/images/{file}/annotations` |
| `save_predictions(filename, predictions, *, replace=True)` | proposals for review; human annotations stay | `PUT /projects/{name}/images/{file}/predictions` |
| `update_annotation(annotation_id, **changes)` · `delete_annotation(annotation_id)` | edit or delete one annotation or prediction | `PATCH`, `DELETE /projects/{name}/annotations/{id}` |
| `delete_annotations(*, images, annotation_ids, classes, kind="all", dry_run=False)` | delete what the filters match | `POST /projects/{name}/annotations/delete` |
| `relabel(to, *, images, annotation_ids, classes, kind="all", dry_run=False)` | give what the filters match the class `to` | `POST /projects/{name}/annotations/relabel` |
| `preannotate(*, mode, model, device, box_threshold, segmenter, images, classes, prompt_map)` | start pre-annotation; returns a `Job` | `POST /projects/{name}/predictions` |
| `accept_predictions(*, min_confidence=0.5, video_id, images, classes, dry_run=False)` | turn predictions into annotations | `POST /projects/{name}/predictions/accept` |
| `discard_predictions(*, images, classes, max_confidence, dry_run=False)` | throw predictions away | `DELETE /projects/{name}/predictions` |
| `detect(filename, *, prompt, classes, prompt_map, model, box_threshold, save_as_predictions)` | the detector on one image now (CLIP in a classification project) | `POST /projects/{name}/images/{file}/detect` |
| `segment(filename, *, points, labels, box, box3d=False, mask=False)` | the object under clicks or in a box; with `box3d` its 3D box too, with `mask` its pixels as RLE | `POST /projects/{name}/images/{file}/segment` |
| `label_map(filename, *, predictions=False)` · `set_label_map(filename, png, *, draft=False)` | a [semantic segmentation](guides/semantic-segmentation.md) image's label map as an indexed PNG (index `i + 1` is `classes[i]`, 0 unlabelled), or replace it with one | `GET`, `PUT /projects/{name}/images/{file}/mask` |
| `depth(filename, *, model, refresh)` | estimate or read an image's depth map | `POST /projects/{name}/images/{file}/depth` |
| `lift_box3d(filename, bbox, *, polygon=None)` | a metric 3D box standing in a 2D box | `POST /projects/{name}/images/{file}/box3d` |
| `scene(filename, *, timeout=600)` | a [3D scene](guides/three-d-scenes.md) once converted (waits; raises if unreadable) | `GET /projects/{name}/scenes/{file}` |
| `click_box(filename, point)` · `fit_box(filename, box3d)` | one click at a point of a scene; a box fitted to the points inside it | `POST /projects/{name}/scenes/{file}/click-box`, `/fit-box` |
| `set_scene_up(filename, up)` | stand a scene's view on `+z`, `+y`, `-y`, its floor (`auto`), or `flip` it | `POST /projects/{name}/scenes/{file}/up` |
| `flags(*, include_resolved=False)` · `flag(filename, reason)` · `resolve_flag(flag_id, resolution)` | review flags | `/projects/{name}/flags`, `/images/{file}/flags` |
| `build_similarity_index()` · `similar(*, image, text, k=10)` | CLIP index (a `Job`), and search by image or text | `/projects/{name}/similarity/…` |
| `version_status(branch)` · `commit(message)` · `log()` · `refs()` · `tag(name, ref)` · `delete_tag(name)` · `diff(base, target)` | [dataset versions](guides/versions.md) | `/projects/{name}/versions/…` |
| `undo_agent_session(session_id, *, dry_run=False)` | put back what an agent session changed | `POST /projects/{name}/agent-sessions/{id}/undo` |
| `settings()` | name, description, guide, classes, layout, pre-annotation defaults, visibility, archived | `GET /projects/{name}/settings` |
| `update_settings(**changes)` | change `name`, `description`, `labeling_guide`, `annotation_style` or `preannotation` | `PATCH /projects/{name}/settings` |
| `set_visibility("organisation" \| "private")` | who in the organisation sees it | `PUT /projects/{name}/visibility` |
| `transfer(*, org=None, user=None)` | hand it to an organisation you own, or to a person | `POST /projects/{name}/transfer` |
| `archive()` · `unarchive()` | make it read-only, or writable again | `POST /projects/{name}/archive`, `/unarchive` |
| `delete()` | delete it, its media and its history | `DELETE /projects/{name}` |

Every filter argument (`images`, `classes`, `annotation_ids`) left as `None`
matches everything. `kind` is `predictions`, `annotations` or `all`. A
`dry_run` changes nothing and counts what would change.

Visibility, transfer, archive and delete are for owners of the project's
organisation. See [Settings](guides/settings.md#danger-zone).

`track` takes `method="interpolate"` (linear boxes between consecutive
keyframes), `"cv2"` (an OpenCV tracker; `tracker_type` from
`tracking_options()`, `use_keyframes=True` to restart it on every keyframe) or
`"sam2"` (SAM 2.1). The tracked boxes arrive as predictions; see
[Video annotation](guides/video.md).

```python
video = project.videos()[0]["id"]
project.save_frame_annotations(video, 0, [{"label": "car", "bbox": [120, 80, 60, 40]}])
project.save_frame_annotations(video, 50, [{"label": "car", "bbox": [300, 90, 64, 42]}])
keyframes = [
    {**a, "keyframe_frame": int(n)}
    for n, f in project.video_annotations(video).items()
    for a in f["annotations"]
]
project.track(video, start_frame=0, end_frame=50, method="interpolate", annotations=keyframes).wait()
```

### `Job`

| Method | Does | REST call |
|---|---|---|
| `status()` | state, progress, detail and result | `GET /jobs/{id}` |
| `wait(*, timeout=3600.0, poll=1.0)` | block until it finishes; a failed job raises `VisioFirmError` | `GET /jobs/{id}`, repeatedly |
| `cancel()` | ask it to stop | `DELETE /jobs/{id}` |

`state` is `pending`, `running`, `completed`, `failed` or `cancelled`.

### Errors

A failed request raises the exception the server raised, from
`visiofirm.errors`, with the server's message in `.detail` and its structured
`context` in `.context`:

| Exception | Status | Typical cause |
|---|---|---|
| `ValidationFailed` | 400, 422 | a bad argument; `.context["problems"]` names each field on a 422 |
| `AuthenticationFailed` | 401 | no credential, an expired or revoked one, or a browser-only endpoint |
| `AuthorizationFailed` | 403 | a viewer writing, or a read-only token |
| `AdminRequired` | 403 | an `AuthorizationFailed` from `client.admin`: `.context["reason"]` is `not_admin`, `token_scope` or `agents_off` |
| `TwoFactorRequired` | 403 | the install requires two-step sign-in and this browser session has not set it up |
| `NotFound` | 404 | no such thing, or one you may not see |
| `Conflict` | 409 | it exists already, or the project is archived |
| `PreconditionFailed` | 412 | the annotations changed since you read them |
| `StorageFull` | 507 | not enough disk space on the server |

```python
from visiofirm.errors import NotFound

try:
    vf.project("Nope")
except NotFound as error:
    print(error.detail)  # Project not found
```

### The admin console: `client.admin`

For an install administrator, with an API key or a token that has the `admin`
scope. Everyone else gets `AdminRequired`, a subclass of `AuthorizationFailed`.

| Method | Does | REST call |
|---|---|---|
| `overview(*, days=30)` | the console's first page: counts, work per day, storage by organisation, live jobs, what needs attention, recent audit entries | `GET /admin/overview` |
| `usage(*, days=30, org=None)` | work per day by people and by accepted predictions, and per organisation | `GET /admin/usage` |
| `users(search=None)` | every account: administrator, disabled, two-step sign-in, organisations, last seen | `GET /admin/users` |
| `orgs()` / `projects()` | every organisation, and every project's workspace, type and size | `GET /admin/orgs`, `/admin/projects` |
| `storage()` / `live()` | disk use per organisation and project; jobs, sessions, agents, the click model | `GET /admin/storage`, `/admin/live` |
| `audit(*, days=None, channel=None, search=None, limit=200)` | the audit trail, newest first | `GET /admin/audit` |
| `act(user_id, action)` | `disable`, `enable`, `reset_two_factor`, `make_admin`, `remove_admin` or `sign_out_everywhere` | `POST /admin/users/{id}` |
| `set_signup(mode, *, require_two_factor=False)` | `open`, `invite` or `closed` | `PUT /admin/signup` |
| `set_agents(enabled)` / `set_agents_may_administer(allowed)` | the install's agents switch, and whether agents may use admin tools | `PUT /admin/settings/agents`, `/agents-administer` |
| `settings()`, `tokens()`, `revoke_token(id)` | install settings, live admin tokens, revoking one | `GET /admin/settings`, `/admin/tokens`, `DELETE /admin/tokens/{id}` |

```python
from visiofirm import Client
from visiofirm.errors import AdminRequired

admin = Client("https://labels.example", api_key="vfp_...").admin
week = admin.overview(days=7)
print(week["kpis"]["active_users"], week["attention"])
no_2fa = [u["username"] for u in admin.users() if not u["two_factor"]]
admin.set_signup("invite", require_two_factor=True)

try:
    Client("https://labels.example", api_key=a_members_key).admin.users()
except AdminRequired as refused:
    print(refused.detail, refused.context["reason"])  # Only an install administrator can do this not_admin
```

### Workspaces and invitations

```python
vf.orgs()
# [{'slug': 'alice', 'name': "alice's workspace", 'personal': True, 'role': 'owner', 'members': 1, ...},
#  {'slug': 'robotics-lab', 'name': 'Robotics lab', 'personal': False, 'role': 'owner', 'members': 6, ...}]
made = vf.invite("robotics-lab", role="viewer", expires_in_days=7)
print(made["link"])  # https://labels.example/auth/invite/... : pass it on; the app sends no email
vf.invite("robotics-lab", email="maria@example.org")  # an existing account joins at once
vf.cancel_invitation("robotics-lab", made["invitation"]["id"])
```

## Worked examples

Each block below continues from the one before it.

### Create a project and upload images

```python
project = vf.create_project("Streets", setup_type="Bounding Box", classes=["car", "cat"])
project.upload("./dataset")  # {'added': 8, 'rejected': 0, 'total': 8}
```

`upload` sends `.jpg`, `.jpeg`, `.png`, `.webp` and `.avif` files, 25 per
request. A file that is not a readable image counts in `rejected`. So does a
file whose name is already in the project: it is not uploaded again, and the
image already there, with its annotations, is left as it is.
Archives, videos and annotation files go through the resumable import in the
browser or the `/uploads` endpoints; see [Importing data](guides/importing.md).

### Pre-annotate and wait for the job

```python
job = project.preannotate(mode="custom-model", model="yolo26n.pt", box_threshold=0.3)
job.wait()
# {'id': '2f19b54011a0', 'kind': 'preannotate', 'state': 'completed', 'progress': 100.0,
#  'detail': '8/8 images', 'result': {'processed': 8, 'skipped': 0, 'predictions': 24,
#  'by_class': {'car': 20, 'cat': 4}}}
```

By default every image with nothing on it yet is processed, for every class.
`images=[...]` and `classes=[...]` narrow it; `prompt_map={"cat": "a small
house cat"}` gives an open-vocabulary detector a better phrase for a class.
`vf.models()` lists the models this server can run; the modes and models are
described in [AI pre-annotation](guides/pre-annotation.md). YOLO weights need
the `ultralytics` extra on the server.

### Review and accept predictions

```python
for image in project.images()[:3]:
    page = project.annotations(image["filename"])
    print(image["filename"], len(page["predictions"]), "predictions")

# {'accepted': 0, 'dry_run': True, 'would_accept': 24}
project.accept_predictions(min_confidence=0.5, dry_run=True)
project.accept_predictions(min_confidence=0.5)  # {'accepted': 24, ...}
```

Bulk changes take the same filters, and a dry run first is cheap:

```python
project.discard_predictions(classes=["cat"], dry_run=True)
project.relabel("car", classes=["truck"], dry_run=True)  # every truck would become a car
project.delete_annotations(images=["road_03.jpg"], kind="predictions")
```

### Read and write annotations

```python
page = project.annotations("road_01.jpg")
page["annotations"][0]
# {'id': 5, 'image_id': 5, 'label': 'car', 'type': 'rect', 'bbox': [352.9, 361.2, 100.1, 96.1],
#  'rotation': 0.0, 'segmentation': None, 'box3d': None, 'confidence': None,
#  'user_id': 1, 'origin': 'model:yolo'}

project.save_annotations(
    "road_01.jpg",
    [
        {"label": "car", "type": "rect", "x": 40, "y": 60, "width": 120, "height": 80},
    ],
)  # {'saved': 1, 'etag': '"43bfd2d4aba2541ad5f9"'}
```

A box is `bbox: [x, y, width, height]` in pixels, or the same as `x`, `y`,
`width`, `height`. A polygon is `segmentation: [x1, y1, x2, y2, ...]`. A
prediction is an annotation with a `confidence`.

`save_annotations` replaces everything on the image, pending predictions
included, and marks it reviewed (`mark_reviewed=False` leaves it unreviewed).
To refuse the write if someone changed the image since you read it, send the
ETag back as `If-Match` through `request`:

```python
from visiofirm.errors import PreconditionFailed

try:
    vf.request(
        "PUT",
        "/projects/Streets/images/road_01.jpg/annotations",
        json={"annotations": []},
        headers={"If-Match": page["etag"]},
    )
except PreconditionFailed as error:
    print(error.detail)  # These annotations changed since you read them; reload and try again
```

### Export a dataset

An export is a zip file, which `request` does not return (it decodes JSON), so
call the endpoint with `requests` and the same header:

```python
import requests

response = requests.post(
    "http://localhost:8000/api/v1/projects/Streets/exports",
    headers={"Authorization": "Bearer vfp_..."},
    json={"format": "YOLO", "split_choices": ["train", "val"], "split_ratios": {"train": 80, "val": 20}},
)
response.raise_for_status()
open("streets.zip", "wb").write(response.content)
```

`format` is one of the names in [Exporting](guides/exporting.md). Only
annotated images are exported. On the command line,
[`visiofirm clone`](cli.md#working-with-a-server-from-another-machine) does
the same and unpacks the zip.

### Preferences and project settings

```python
vf.set_preferences(prediction_opacity=0.6, show_labels=True)
vf.reset_preferences()

project.update_settings(
    labeling_guide="car: anything with four wheels and a roof",
    preannotation={"box_threshold": 0.35, "review_threshold": 0.5},
)
project.reorder_classes(["cat", "car"])  # the order numbers a YOLO export
```

The preferences and settings are listed in [Settings](guides/settings.md).

### Visibility, archive, transfer, delete

```python
from visiofirm.errors import Conflict

project.set_visibility("private")  # only you and the organisation's owners
project.archive()
try:
    project.add_classes(["bus"])
except Conflict as error:
    print(error.detail)  # This project is archived: unarchive it to make changes
project.unarchive()

scratch = vf.create_project("Scratch", setup_type="Bounding Box", classes=["car"])
scratch.transfer(user="alice")  # {'org': 'alice', 'org_name': "alice's workspace"}

draft = vf.create_project("Draft", setup_type="Bounding Box", classes=["car"])
draft.delete()
```

After a transfer you may no longer see the project; that depends on your role
in the organisation that received it.

### Versions: commit, tag, export at a tag

See [Dataset versions](guides/versions.md) for the model.

```python
project.version_status()  # {'branch': 'main', 'head': None, 'uncommitted_images': 8, ...}
first = project.commit("First pass from yolo26n")
project.tag("v1")  # tags main's head

project.save_annotations("road_02.jpg", [])  # change something

project.diff("v1", "main")["summary"]
# {'images_changed': 1, 'added': 0, 'removed': 5, 'relabeled': 0, 'moved': 0}
project.log(limit=5)
project.refs()  # branches and tags

# One image as it was at the tag
vf.request("GET", "/projects/Streets/images/road_02.jpg/annotations", params={"ref": "v1"})
Path("streets-v1.zip").write_bytes(project.export(format="COCO", ref="v1"))
```

### Class balance

```python
balance = project.class_balance()
balance["imbalance_ratio"]  # 6.5: the largest class over the smallest
[c["label"] for c in balance["classes"] if c["under_represented"]]  # ['bus']
balance["suggestions"][0]
# "Label more 'bus': 12 (4%) against 78 'car'. Images similar to road_07.jpg may hold more of them."
```

Each class row has `instances`, `images` (frames in a video project),
`predictions`, `share`, `sizes` (`small`/`medium`/`large` by COCO's area
thresholds, `None` for classification) and, for video, `frames` and `tracks`.

### Similarity search

Index the project once (a job that computes a CLIP embedding per image), then
search by an image or by a sentence:

```python
project.build_similarity_index().wait()

project.similar(image="cat_01.jpg", k=3)
project.similar(text="a cat on a sofa", k=3)
# [{'image': 'cat_02.jpg', 'image_id': 2, 'score': 0.99, 'project': None}, ...]
```

Give exactly one of `image` and `text`. The embedding model is downloaded from
the Hugging Face Hub on first use.

### Every project type

```python
# A video project from a folder of clips; follow a car with SAM 2.1.
traffic = vf.create_project("Traffic", setup_type="Video Detection", classes=["car"], files=["./clips"])
video = traffic.videos()[0]["id"]
traffic.save_frame_annotations(video, 0, [{"label": "car", "bbox": [120, 80, 60, 40]}])
seeds = [{**a, "keyframe_frame": 0} for a in traffic.video_annotations(video)["0"]["annotations"]]
traffic.track(video, start_frame=0, end_frame=90, method="sam2", annotations=seeds).wait()

# Classification: CLIP proposes, you accept.
pets = vf.create_project("Pets", setup_type="Classification", classes=["cat", "dog"], files=["pets.zip"])
pets.detect("cat_01.jpg", save_as_predictions=True)
pets.accept_predictions(min_confidence=0.6)

# 3D: a 2D box from the detector, stood up in 3D from the depth map.
rooms = vf.create_project("Rooms", setup_type="3D Bounding Box", classes=["chair"], files=["./rooms"])
x, y, w, h = rooms.detect("room_01.jpg", prompt="chair")["detections"][0]["bbox"]
box3d = rooms.lift_box3d("room_01.jpg", (x, y, w, h))
rooms.save_predictions("room_01.jpg", [{"label": "chair", "bbox": [x, y, w, h], "box3d": box3d}])

# Semantic segmentation: a scene model labels every pixel; read the result as a label PNG.
streets = vf.create_project(
    "Streets", setup_type="Semantic Segmentation", classes=["road", "sky"], files=["./roads"]
)
streets.preannotate(mode="custom-model", model="upernet-convnext-tiny").wait()
streets.accept_predictions()
Path("road_01.png").write_bytes(streets.label_map("road_01.jpg"))
```

### Tokens and sessions

```python
for token in vf.tokens():
    print(token["id"], token["name"], token["scopes"], token["expires_at"], token["last_used_at"])
    if token["name"] == "old pipeline":
        vf.revoke_token(token["id"])

for session in vf.sessions():
    print(session["id"], session["user_agent"], session["ip"], session["last_seen_at"])
    if session["ip"] != "127.0.0.1":
        vf.sign_out(session["id"])
```

Making a token, issuing an API key and anything that changes how the account
signs in need a signed-in browser: called with a token, they raise
`AuthenticationFailed`.

## Local scripting: `VFProjects`

No server and no key: these open the same database and media folder the
server would, so run them on the machine that holds the data, with the same
`VISIOFIRM_CACHE_DIR`.

```python
from visiofirm import VFExporter, VFProjects

project = VFProjects.new_project(
    classes=["car", "cat"],
    data="./dataset",  # a directory, a zip/tar/rar archive, or a folder with COCO/YOLO labels
    setup_type="Bounding Box",
    name="LocalCars",
)

VFProjects.list()  # name, title, path, creation date, setup type
VFProjects.get_project_overview("LocalCars")  # counts and class distribution

VFExporter(project="Streets", path="./out", format="COCO").export()  # 'out/Streets_COCO.zip'
VFProjects.delete_project("LocalCars")
```

Local projects belong to the first account on the install, in its personal
workspace. With no account at all, `new_project` refuses with a message
saying so; create one first with `visiofirm users add`. An export with no
annotated image raises `ValidationFailed`.

Other local helpers: `VFPreAnnotator`, `VFBlindTrust`, `VFImageDownloader`,
`VFImageRemover` and `VFImagePlot` (the last needs the `plots` extra).
