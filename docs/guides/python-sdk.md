# Python SDK

Two ways to drive VisioFirm from Python, for two different situations.

| | `visiofirm.Client` | `visiofirm.VFProjects` and friends |
|---|---|---|
| Talks to | a running server, over [`/api/v1`](../api/index.md) | the local cache directory |
| Needs | a URL and an access token or API key | nothing; it opens the database itself |
| Use when | the server is somewhere else, or you want the same checks the UI gets | scripting on the machine that holds the data |

Both come with `pip install visiofirm`. `import visiofirm` is cheap: the
machine-learning dependencies load only when a local helper that needs them is
first used, and the client needs none of them.

## In one page

```python
from visiofirm import Box, Client

vf = Client.from_env()  # VISIOFIRM_URL and VISIOFIRM_API_KEY, or `visiofirm login`
cars = vf.project("Cars")

for image in cars.images(where={"status": "done", "has_class": "car"}):  # lazy, page by page
    print(image.filename, image.agreement, len(image.annotations().annotations))

cars.export("coco", to="cars.zip")  # streamed to disk, never whole in memory

with cars.batch() as batch:  # many images per request
    batch.predict("a.jpg", Box("car", 1, 2, 30, 40, confidence=0.8))

job = cars.preannotate(mode="custom-model", model="yolo26n.pt")
job.wait(progress=True)
```

Answers are typed [pydantic](https://docs.pydantic.dev/) models: an editor
completes `image.filename`, a type checker catches `image.filname`, and
`image.model_dump()` gives the plain JSON. Requests that are safe to repeat
are retried when the server is restarting, and every refusal raises a typed
exception that carries the server's request id.

### Coming from 1.6

Scripts written for 1.6 keep working through 2.x. What changes is how much
they have to do themselves:

Before, in 1.6:

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key=KEY)
p = vf.project("Cars")
done, offset = [], 0
while True:  # manual paging over plain dicts
    page = p.images(annotated=True, limit=500, offset=offset)
    if not page:
        break
    done += [i["filename"] for i in page]
    offset += 500
zip_bytes = p.export(format="COCO")  # the whole archive in memory
open("cars.zip", "wb").write(zip_bytes)
for name in done:  # one request per image
    p.save_predictions(name, [{"label": "car", "bbox": [1, 2, 3, 4], "confidence": 0.8}])
try:
    vf.request(
        "PUT", "/projects/Cars/images/a.jpg/annotations", json={"annotations": []}, headers={"If-Match": etag}
    )
except Exception as e:  # VisioFirmError(detail, **context)
    print(e, getattr(e, "context", {}))
```

After, in 2.0:

```python
from visiofirm import Box, Client
from visiofirm.errors import Stale

vf = Client.from_env()
p = vf.project("Cars")
done = [image.filename for image in p.images(annotated=True)]
p.export("coco", to="cars.zip")
with p.batch() as batch:
    for name in done:
        batch.predict(name, Box("car", 1, 2, 3, 4, confidence=0.8))
try:
    p.save_annotations("a.jpg", [], if_match=etag)
except Stale as e:  # someone saved this image since you read it
    print(e)  # These annotations changed ... [request 3f9c...]
```

What still works, and until when:

| 1.6 | 2.0 | Until |
|---|---|---|
| `image["filename"]`, `page.get("etag")`, `"classes" in detail`, `dict(answer)` | `image.filename`, `page.etag`, `answer.model_dump()` | 3.0; each use warns with a `DeprecationWarning` naming the line |
| `json.dumps(answer)`, `isinstance(answer, dict)` | `answer.model_dump_json()`, or `json.dumps(answer.model_dump())` | no longer works: answers are models, not dicts |
| `page["annotations"].append(x)` changing `page` | `page.annotations.append(x)` | each dict-style read is a fresh copy |
| `images(limit=500, offset=...)` returning a list | the same call returns a `Page` you iterate, index, slice and `len()` | kept |
| `export(format="COCO")` returning bytes | `export("coco", to="out.zip")` returning the path | the bytes form is kept |
| `video_annotations(id)["0"]` | `video_annotations(id)[0]`: frame numbers are ints | string keys warn through 2.x, and are removed in 3.0 |
| `from visiofirm.client import Client` | `from visiofirm import Client` | kept |

To see each place a script still reads an answer as a dict, run it once with
`python -W error::DeprecationWarning script.py`.

## Attributes, keypoints and class schemas

```python
from visiofirm import Client, Keypoints, Point, Polyline

vf = Client.from_env()
pose = vf.project("Poses")

# A class's attribute schema and keypoint skeleton.
pose.class_schema(
    "person",
    attributes=[
        {"key": "occluded", "type": "bool", "hotkey": "1"},
        {"key": "activity", "type": "select", "options": ["Standing", "Walking"], "required": True},
        {"key": "note", "type": "text"},
    ],
    # Or "coco17", a whole person.
    skeleton={"name": "Arm", "points": ["shoulder", "hand"], "edges": [[0, 1]]},
    task="pose",
)
print(pose.class_schema("person", task="pose").skeleton)

# Predictions with attributes, keypoints, a polyline and a point.
pose.save_predictions(
    "a.jpg",
    [
        Keypoints("person", [[100, 120, 2], [110, 130, 2]], attributes={"activity": "Standing"}, task="pose"),
        Polyline("route", [(10, 10), (30, 40)], task="lines"),
        Point("dot", 50, 60, task="dots"),
    ],
)

# Filters use attr.<key>=value.
for image in pose.images(where={"attr.occluded": "true"}):
    print(image.filename, image.annotations().annotations[0].attributes)
```

`Annotation` answers carry `.attributes` and `.keypoints`; `Box`, `Polygon`,
`Keypoints`, `Polyline` and `Point` all take `attributes=`. The async client has
the same `class_schema`, `save_predictions` and `annotations` methods.

## Fields, metadata, columns and templates

```python
from visiofirm.schema import Choice, Count, Number, Text, Column, Event, Segment

vf = Client.from_env()
clips = vf.create_project("Picks", template="count_video_events")  # or create_project_from_template(...)

# Item fields and custom columns are part of the project's project.json.
clips.fields.add(Choice("pick_status", ["P", "X", "N"], required=True))
clips.fields.add(Count("cases_placed", events="case_placed", mode="must_match", required=True))
clips.fields.add(Number("packs_on_screen", min=0, max=50, required=True))
clips.fields.add(Text("device", default_from="meta.device"))
clips.columns.add(Column.count("Placed", task="case_placed", cls="case_placed"), show_in_editor=True)
clips.columns.add(Column.field("Packs", "packs_on_screen"), show_in_editor=True)

# Item metadata and answers (fields and, on video, timeline events/segments).
# On a video project they belong to the video, not to its frames.
clip = clips.videos()[0]
clip.set_meta({"device": "TC52", "site": "Daytona"})
saved = clip.respond(
    values={"pick_status": "P", "cases_placed": 1, "packs_on_screen": 7},
    events=[Event("case_placed", frame=31, values={"size": "M", "hand": "left"})],
    segments=[Segment("hands_occluded", start=80, end=98)],
)
print(saved.etag, saved.validation)
clip.validate_response(values={"pick_status": "P"})

# On an image project each item is an image.
streets = vf.project("Streets")
for item in streets.items(where={"col.pedestrians__gte": 2}, order="-col:vehicles", limit=5):
    print(item.meta, item.columns)
    item.respond(values={"weather": "rain"})

# Compare returns a field-by-field table and per-task agreement too.
compared = streets.compare("a.jpg")
print(compared.fields, compared.tasks)

# Templates.
print([t.key for t in vf.list_templates()])
vf.create_template("My template", project="Picks")
```

`project.items()` lists images, and on a video project the frames of its videos;
a frame refuses `respond`, `response` and `set_meta`, and points to
`project.videos()`. `project.respond(item_id, ...)` takes an image's id, or on a
video project a video's.

`project.schema()`, `project.set_schema(document, confirm=..., strategy="archive"|"map")`,
`project.schema_versions()`, `project.save_as_template(...)` and
`project.copy_schema_from(...)` cover `project.json` and its versions
([reference](project-json.md)). `AsyncClient` / `AsyncProject` have the same
methods awaited. `Event`/`Segment` accept plain dicts too.

## Connecting

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key="vfp_...")
vf.health()  # Health(status='ok', version='2.0.0')
vf.me().username
```

The SDK works with servers of its own line: SDK 2.x with VisioFirm 2.x. A 1.x
server refuses fields that it does not know, in `save_annotations` and
`create_project` for example, and the error then says that the server is older.
For such a server install its own SDK, `pip install 'visiofirm<2'`. The SDK of 1.6
works with a 2.x server, so upgrade the server first, then the scripts.

`api_key` takes either kind of credential, both sent as
`Authorization: Bearer`:

- an **access token** (`vfp_...`), made under **Settings > Security**. It can be
  limited to read-only, to some projects, and given an expiry. Prefer it.
- the account's **API key**, which carries all of the account's rights and
  does not expire.

See [Account security](account-security.md#access-tokens) for making one, or
make it from Python with a password sign-in:

```python
with Client.sign_in("http://localhost:8000", "ada", password) as me:  # code="123456" with two-step sign-in
    token = me.create_token("Nightly export", scopes=["read"], projects=["Cars"], expires_in_days=30)
print(token.token)  # shown this once
```

`Client(base_url, *, api_key=None, timeout=60.0, retries=3, backoff=0.5)`:
`timeout` is how long the server may be silent, in seconds: an answer that keeps
arriving may take longer. `retries` and `backoff` are described in
[Retries](#retries). A `Client` holds a connection pool: use it as a context
manager (`with Client(...) as vf:`), or call `vf.close()`, when a long-lived
program is done with it. Give each process its own, made after a `fork`, and an
`AsyncClient` to each event loop.

A key is taken without the spaces and line ends around it, as one read from a
file has them.

### `Client.from_env()`

`Client.from_env()` builds a client with no URL or key in the code:

1. the URL is `VISIOFIRM_URL`, else the server you last signed in to with
   [`visiofirm login`](../cli.md#working-with-a-server-from-another-machine),
   else `http://localhost:8000`;
2. the credential is `VISIOFIRM_API_KEY` (or `VISIOFIRM_TOKEN`), else the
   token `visiofirm login` stored for that server.

So the same script runs on a laptop after `visiofirm login`, and in CI with
two secrets set as environment variables.

## Typed answers

Each method returns the model the [REST reference](../api/reference.md) names
for its endpoint: `Project.detail()` a `ProjectDetail`, `annotations()` an
`AnnotationPage`, `Job.wait()` a `JobStatus`, and so on. They are the
server's own models, from `visiofirm.schemas`, so the SDK and the API cannot
disagree about a field. A field a newer server adds is kept, in
`answer.model_extra`, rather than refused.

Annotations go in as `Box` and `Polygon`, or as the dicts 1.6 took:

```python
from visiofirm import Box, Polygon

Box("car", 10, 20, 120, 80)  # label, x, y, width, height in pixels
Box("car", 10, 20, 120, 80, rotation=15, confidence=0.9)  # a prediction: a box with a confidence
Polygon("lane", [(0, 400), (640, 380), (640, 480)])
{"label": "car", "bbox": [10, 20, 120, 80]}  # still accepted
```

## Images: lazy pages

### Filter, sort and bulk actions

`project.images(where=...)` (and the async client) takes the browser's filters:
plain keys (`status`, `has_class`, `search`, `split`, `stage`, ...), custom
columns (`col.pedestrians__gte`), and a structured `filter` tree for classes,
attributes, tags, annotators, reviewers, confidence, agreement, comments, size,
origin, updated ranges, similarity, item fields, metadata and AND/OR groups:

```python
from visiofirm import Client

vf = Client.from_env()
project = vf.project("Harbour")

matching = project.images(
    where={
        "filter": {
            "op": "and",
            "rules": [
                {"key": "class", "op": "eq", "value": "car"},
                {"key": "confidence", "op": "gte", "value": 0.6},
            ],
        }
    },
    order="-uncertainty",
).list()

job = project.bulk(
    "split",
    split="val",
    filter={"op": "and", "rules": [{"key": "class", "value": "car"}]},
)
print(job.wait(progress=True).result)

data = project.analytics(days=30, tz="Europe/Paris")  # ProjectAnalytics: people, by_day, totals
csv_text = project.analytics(format="csv")
project.log_time("img0001.jpg", 42.5)  # active seconds for one visit
```

Bulk actions are `assign`, `status`, `accept_predictions`,
`discard_predictions`, `split`, `tag`, `flag`, `export` and `delete`; each runs
as a job, followed with `job.wait()` or `job.events()`. See
[Analytics and time tracking](analytics.md).

`project.images(...)` returns a `Page`. Nothing is fetched until you read it;
then it asks for 200 images at a time, following the server's cursor, so a
project of a million images costs one page of memory.

```python
images = cars.images(where={"status": "pre_annotated", "max_confidence": 0.5}, order="-name")
len(images)  # one count request, nothing listed
images.first()  # one image, or None
images.list(50)  # the first 50, as a list
images[10], images[-1]  # by position
for image in images:  # all of them, page by page
    ...
```

`where` narrows the list the way the [image browser](image-browser.md)
filters do:

| Key | Matches |
|---|---|
| `status` | `"done"` (reviewed), `"pre_annotated"` (suggestions waiting), `"unannotated"` |
| `annotated`, `predicted`, `reviewed`, `flagged` | `True` or `False` |
| `has_class` | images carrying an annotation or suggestion of this class |
| `min_confidence`, `max_confidence` | the best suggestion's confidence |
| `min_boxes`, `max_boxes` | how many objects |
| `origin` | the model or person that proposed them, e.g. `"model:yolo26n"` |
| `search` | part of the file name |

`order` is `id` (the import order) or `name`, with a leading `-` to reverse
it. `limit` and `offset` still cut a window from the list.
`image_counts(where)` counts each status at once; `sample(n, where=..., seed=...)`
draws `n` images at random (the same ones for the same `seed`).

An image from a page is a handle too: `image.annotations()`,
`image.save_predictions([...])` and `image.render()` (a PIL image of it with
its boxes drawn) act on it without repeating the project and the file name.

## Files

| Helper | Does |
|---|---|
| `project.export("coco", to="cars.zip", progress=True)` | streams the archive to disk (through a `.part` file of its own, renamed when it is a whole archive and removed however else it ends) and returns the `Path` |
| `project.download_images(to="originals.zip", images=None)` | the original image files, all of them or those named, as a zip |
| `project.import_files(["clips/", "labels.json"], progress=True)` | upload and import anything the import dialog takes |
| `vf.upload(paths, upload_id=None, progress=True)` | stage files for an import: small ones in batches, large ones in 8 MB chunks |
| `project.upload("./images")` | the 1.6 helper: images only, 25 per request |

`progress=True` draws a progress bar (with `tqdm`, when it is installed); a
function `progress(done, total)` gets the numbers instead.

An upload that was cut off resumes. Give the `upload_id` the first call
returned (it is also in the exception's `context`): files already stored are
skipped, and a large file restarts from its last chunk. Stopped by Ctrl-C or a
cancelled task, the exception names the id in a note. `create_project(files=)` and
`import_files` started without an `upload_id` remove what they had sent instead,
and name it only when that fails or the server is already importing it.

```python
staged = vf.upload(["./night-drive"], progress=True)  # stopped half way? run it again with:
staged = vf.upload(["./night-drive"], upload_id=staged.upload_id, progress=True)
vf.create_project("Night", setup_type="Bounding Box", classes=["car"]).import_upload(staged.upload_id)
```

An export of a project makes it again, with the classes and attributes its files have:

```python
staged = vf.upload(["cars.zip"])
found = vf.inspect_upload(staged.upload_id).classes
again = vf.create_project(
    "Cars again",
    setup_type="Bounding Box",
    classes=[item.name for item in found],
    attributes={item.name: item.attributes for item in found},
)
again.import_upload(staged.upload_id)
```

## Batch writes

`save_annotations` and `save_predictions` write one image per request. To
write many images, buffer them in a batch:

```python
with cars.batch(size=100) as batch:  # one request per 100 images
    for name, boxes in detections.items():
        batch.predict(name, *(Box(label, *xywh, confidence=score) for label, xywh, score in boxes))
    batch.annotate("checked.jpg", Box("car", 4, 4, 50, 30))
print(batch.saved)  # BatchSaved(images=1201, annotations=1, predictions=3480)
```

The server checks every image and every annotation of a request before it
writes any, so a wrong file name or a bad box refuses the whole request, and
it writes them in one transaction: a failure part way leaves every image as it
was. A write that had to give way to someone else's on the same images is
refused with `Conflict`, nothing stored: send it again.
Each request replaces the annotations (or suggestions) of the images it
carries, so give an image all of its items before its request leaves:
adding to an image the batch already sent raises `ValidationFailed` rather
than replacing what was sent. Leaving the block flushes what is left;
leaving it on an exception sends nothing more. `project.save_batch(annotations=...,
predictions=...)` is the same request without the buffering, for up to 500
images. `batch(origin="model:my-detector")` records where the suggestions
came from, as the [review](pre-annotation.md) queue shows it.

## Retries

A read (`GET`), and the parts of an upload, are retried when the connection
fails or the server answers 502, 503 or 504, as it does while restarting.
It waits half a second, then a second, then two, with some jitter, or what
the server's `Retry-After` asks. A write is retried only when the connection
could not be made at all: once the server has it, sending it again could do
the work twice (append suggestions twice, or refuse an `If-Match` write that
landed), so its failure is raised for you to decide. Exports are not sent
again either, as a large one can take longer than the timeout to build.

`Client(..., retries=0)` turns retries off. When every attempt fails, the
call raises `Unreachable`.

## Errors

A refusal raises the exception the server raised, from `visiofirm.errors`.
Each carries:

| Attribute | Is |
|---|---|
| `.detail` | the server's message |
| `.code` | its stable error code, e.g. `not_found`, `stale`; the [REST API](../api/index.md#errors) lists them |
| `.status_code` | the HTTP status |
| `.context` | the structured details, e.g. `problems` for each bad field of a 422 |
| `.request_id` | the server's id for the request (its `X-Request-ID`), in its logs; quote it when you report a problem |
| `.incident` | the incident an unexpected server error (`500`) was filed under, which an administrator finds under [Incidents](../deployment/errors-and-incidents.md); a failed job's `wait()` raises with it too |

`str(error)` is one line: the message, then the request id and the incident
when there are any.

| Exception | Status | Typical cause |
|---|---|---|
| `ValidationFailed` | 400, 422 | a bad argument; `.context["problems"]` names each field on a 422 |
| `AuthenticationFailed` | 401 | no credential, an expired or revoked one, or a browser-only endpoint |
| `AuthorizationFailed` | 403 | a viewer writing, or a read-only token |
| `AdminRequired` | 403 | an `AuthorizationFailed` from `client.admin`: `.context["reason"]` is `not_admin`, `token_scope`, `token_projects` or `agents_off` |
| `TwoFactorRequired` | 403 | the install requires two-step sign-in and this browser session has not set it up |
| `NotFound` | 404 | no such thing, or one you may not see |
| `Conflict` | 409 | it exists already, the project is archived, or someone else was changing the same data: try again |
| `FramesChanged` (a `Conflict`) | 409 | somebody saved some of these frames since you read them: `context["frames"]`; nothing was stored |
| `Stale` (`PreconditionFailed`) | 412 | the annotations changed since you read them |
| `StorageFull` | 507 | not enough disk space on the server |
| `Unreachable` | 503 | the server did not answer, or answered 502-504 to every retry; or what answered is not VisioFirm: a redirect, a sign-in page, half an archive |

A name that goes into an address cannot be empty, `.` or `..`, nor hold a slash
(a tag may): it would lead to something else, so `ValidationFailed` names it and
nothing is sent. A class that is called so goes with
`project.merge_classes([".."], "car")`, which sends names in its body.

```python
from visiofirm.errors import NotFound, Stale, VisioFirmError

try:
    page = cars.annotations("road_01.jpg")
    cars.save_annotations("road_01.jpg", [Box("car", 1, 1, 9, 9)], if_match=page.etag)
except Stale:
    ...  # someone saved it in between: read it again and redo your change
except NotFound as error:
    print(error.detail)  # Image not found
except VisioFirmError as error:
    log.error("VisioFirm refused: %s", error)  # ... [request 3f9c0e..., incident 41]
```

## Async

`AsyncClient` is the same client on `asyncio`, for a service that labels
while it does other work, or to send many requests at once:

```python
import asyncio
from visiofirm import AsyncClient, Box


async def main() -> None:
    async with AsyncClient.from_env() as vf:
        cars = await vf.project("Cars")
        names = [image.filename async for image in cars.images(where={"status": "unannotated"})]
        await asyncio.gather(
            *(cars.save_predictions(n, [Box("car", 0, 0, 10, 10, confidence=0.5)]) for n in names)
        )
        job = await cars.preannotate(mode="custom-model", model="yolo26n.pt")
        await job.wait()
        await cars.export("coco", to="cars.zip")


asyncio.run(main())
```

It has every method of the blocking client, with the same arguments: both are
written from one source, and a test keeps them equal. Properties (`vf.admin`,
`project.tasks`) and methods that return a page (`project.images()`) are not
awaited. `await vf.request("GET", "/...")` reaches any endpoint directly.

## Methods

### `Client`

| Method | Does | REST call |
|---|---|---|
| `from_env()` | a client from the environment or `visiofirm login`; see [above](#clientfrom_env) | none |
| `sign_in(url, username, password, *, code=None)` | a client signed in with a password, which [making credentials](#tokens-and-sessions) needs | `POST /auth/login` |
| `health()` | liveness and server version | `GET /health` |
| `models()` · `devices()` | the models that a job can use, and its GPU; `on="server"`: what the server itself has for a click or one image | `GET /models`, `/devices` |
| `tracking_options()` | video tracking methods, the OpenCV trackers in the server's cv2 build, SAM 2.1 models | `GET /tracking` |
| `me()` | the account you are signed in as | `GET /me` |
| `tokens()` · `create_token(name, *, scopes, projects=None, expires_in_days=90)` † | your access tokens: access, projects, expiry, last use; a new one, its secret shown once | `GET`, `POST /me/tokens` |
| `revoke_token(token_id)` | revoke one token | `DELETE /me/tokens/{id}` |
| `sessions()` | browsers signed in to your account | `GET /me/sessions` |
| `sign_out(session_id)` · `sign_out_others()` † | end one browser session, or every other one | `DELETE /me/sessions/{id}`, `POST /me/sessions/revoke-others` |
| `change_password(current, new)` † · `create_api_key()` † | change the password, which signs out the other sessions; a new API key in place of the old one | `POST /me/password`, `/me/api-key` |
| `two_factor()` · `enrol_two_factor()` † · `confirm_two_factor(code)` † · `new_recovery_codes(password)` † · `disable_two_factor(password)` † | two-step sign-in: its state, turning it on (the secret, then the app's first code), new recovery codes, turning it off | `/me/2fa…` |
| `passkeys()` · `rename_passkey(id, name)` · `delete_passkey(id)` † | your passkeys; a browser makes them | `/me/passkeys…` |
| `preferences()` | your display preferences | `GET /me/preferences` |
| `set_preferences(**changes)` | change some preferences, keep the rest | `PATCH /me/preferences` |
| `reset_preferences()` | back to the defaults | `DELETE /me/preferences` |
| `me.shortcuts.get()` | the editors' actions with your keys, the defaults and any warning | `GET /me/shortcuts` |
| `me.shortcuts.set({action: keys})` | change some actions' keys; `[]` for none, `None` for the default | `PATCH /me/shortcuts` |
| `me.shortcuts.reset(*actions)` | those actions back to their default, or every one | `PATCH`, `PUT /me/shortcuts` |
| `projects()` | every project you can see, as `Project` objects | `GET /projects` |
| `project(name)` | one project; raises `NotFound` at once if you cannot see it | `GET /projects/{name}` |
| `annotation_types()` | the [annotation types](annotation-types.md) a task can have: media, scope, geometry schema, export formats | `GET /annotation-types` |
| `create_project(name=None, *, setup_type, classes=(), tasks=None, template=None, description="", files=None, target_fps=5.0, up_axis="auto", org=None, ocr_language=None, attributes=None, progress=False)` · `suggest_project_name()` | a new project of any type; `files` (images, videos, zips, folders, COCO/YOLO files) are uploaded and imported; `setup_type="Multi-task"` takes `tasks` (`TaskCreate`) instead of `classes`; `attributes` gives classes theirs, `{"car": [AttributeDef(...)]}`; no `name` takes a free one | `POST /projects`, `GET /projects/suggest-name` |
| `sample_project(org=None)` | a small project to practise on, or the one you already have ([the tour](tour.md#sample-project)) | `POST /projects/sample` |
| `list_templates()` · `get_template(key)` · `create_template(name, *, project=None, document=None)` · `delete_template(key)` · `create_project_from_template(template, name)` | the [templates](templates.md) | `/templates…`, `POST /projects` |
| `upload(sources, *, upload_id=None, progress=False)` | stage files for an import, resumably; returns `upload_id`, `stored`, `rejected` | `POST /uploads`, `/uploads/{id}/batch`, `/chunks`, `/files` |
| `upload_status(upload_id)` · `inspect_upload(upload_id)` · `discard_upload(upload_id)` | what an upload holds, the classes in its annotation files, also in archives, with attributes that take their values, ignored files with their reasons and counts, and dropping it | `/uploads/{id}…` |
| `job(job_id)` | a `Job` handle for an id | none until you call it |
| `jobs()` | active jobs | `GET /jobs` |
| `orgs()` · `create_org(name)` | your workspaces: your personal one and each shared one, your role, member count, logo | `GET`, `POST /orgs` |
| `members(org)` · `set_member(org, username, role=None)` · `remove_member(org, username)` | a workspace's members; without `role` a member keeps theirs and someone new joins as an editor | `/orgs/{slug}/members…` |
| `invite(org, *, email=None, role="editor", expires_in_days=7)` | invite into a workspace you own: an existing account joins at once (`member`), anyone else gets a `link` to pass on, shown once; no `email` makes a link anyone may use | `POST /orgs/{slug}/invitations` |
| `invitations(org)` · `cancel_invitation(org, id)` | pending invitations, and cancelling one | `GET`, `DELETE /orgs/{slug}/invitations` |
| `org_logo(org)` · `set_org_logo(org, png)` · `delete_org_logo(org)` | the workspace's logo | `/orgs/{slug}/logo` |
| `admin` | the [admin console](#the-admin-console-clientadmin), for install administrators | `/admin/...` |
| `assistant` | [the assistant](#the-assistant-clientassistant): conversations, LLM endpoints, MCP setup | `/agent/...` |
| `org_webhooks(org)` | a workspace's own [webhooks](#webhooks) | `/webhooks?org=…` |
| `tools()` | the assistant's tool catalogue, as MCP clients see it | `GET /agent/tools` |
| `call_tool(tool, **arguments)` | run one tool; destructive ones return a dry run unless `confirm=True` | `POST /agent/tools/{tool}` |
| `request(method, path, **kwargs)` | any endpoint under `/api/v1`: decoded JSON, a file's bytes, or `None`; errors raised as exceptions | the one you name |

† needs a client from `sign_in`: the server refuses these to a token or an API
key, so that a leaked one cannot make another.

### `Project`

| Method | Does | REST call |
|---|---|---|
| `detail()` | name, setup type, counts, classes, your role | `GET /projects/{name}` |
| `statistics()` | progress and class distribution | `GET /projects/{name}/statistics` |
| `class_balance(*, task=None)` | per class: annotations, images, share, sizes, under-represented; video frames and tracks; imbalance ratio; suggestions | `GET /projects/{name}/class-balance` |
| `tasks.list(*, archived=False)` · `tasks.add(key, type, *, name, classes, config)` · `tasks.update(key, **changes)` · `tasks.remove(key, *, archive=False)` | the project's [tasks](tasks.md): list, add one, rename, move or archive one, delete an empty one | `/projects/{name}/tasks…` |
| `classes(*, task=None)` | the class list, in order: the first task's, or `task`'s | `GET /projects/{name}/classes` |
| `add_classes(classes, *, task=None)` | add classes | `POST /projects/{name}/classes` |
| `rename_class(name, new_name, *, dry_run=False, task=None)` | rename a class and relabel everything carrying it | `POST /projects/{name}/classes/rename` |
| `merge_classes(sources, target, *, dry_run=False, task=None)` | fold classes into one | `POST /projects/{name}/classes/merge` |
| `delete_class(name, *, delete_annotations=False, dry_run=False, task=None)` | remove a class (and its annotations, if asked) | `POST /projects/{name}/classes/delete` |
| `reorder_classes(classes, *, task=None)` | every class, in the new order | `PUT /projects/{name}/classes` |
| `request_class_change(change)` | where the class list is locked, ask for a change such as `{"action": "add", "classes": ["truck"]}`; a `ClassesLocked` error has them in `changes` | `POST /projects/{name}/classes/requests` |
| `guide()` · `set_guide(text)` | the labelling guide | `GET`, `PUT /projects/{name}/guide` |
| `guide_status()` · `acknowledge_guide(version=None)` | the guide with its version and whether you have read it; say that you have. Given the `version` you read, it raises `Conflict` if the guide changed since | `GET /projects/{name}/guide`, `POST /projects/{name}/guide/ack` |
| `history(filename, *, limit=50)` | an image's saves, newest first: who saved, submitted, approved or sent back which annotation, and what changed it from elsewhere (accepted suggestions, edits through the API, imports, merges) | `GET /projects/{name}/images/{filename}/history` |
| `images(where=None, *, order=None, annotated=None, limit=None, offset=0)` | a lazy [`Page`](#images-lazy-pages) of images, in upload order unless you give another; with a similarity rule the best match first | `GET /projects/{name}/images/page` |
| `image_counts(where=None)` · `image_position(filename, where=None, *, order=None)` · `sample(n, *, where=None, seed=None)` | images per status; an image's place in a filtered list, from 0; `n` at random | `GET /projects/{name}/images/counts`, `/images/position`, `/images` |
| `grid_view()` · `set_grid_view(*, columns, per_row, filter, sort)` | your layout of the [image browser](image-browser.md); what you leave out stays | `GET`, `PUT /projects/{name}/grid-view` |
| `items(where=None, ...)` · `response(id)` · `respond(id, *, values, events, segments)` · `set_meta(id, meta)` · `set_items_meta(items)` | [fields and metadata](#fields-metadata-columns-and-templates) of an image or a video | `/projects/{name}/items…` |
| `videos()` | videos: `Video` objects with `respond(...)`, `response()` and `set_meta(...)` | `GET /projects/{name}/videos` |
| `video_frames(video_id)` | every frame: number, timestamp, sampled or not | `GET /projects/{name}/videos/{id}/frames` |
| `video_annotations(video_id, *, task=None)` | by frame number: `annotations` (keyframes) and `predictions` (tracked, origin `tracker:<method>`), and the frame's `etag` | `GET /projects/{name}/videos/{id}/annotations` |
| `save_frame_annotations(video_id, frame_number, annotations, *, mark_reviewed=True, draft=False, if_match=None, task=None)` | replace one frame's shapes (each may carry `track_id` and `attributes`), e.g. to correct a tracked one; with `if_match`, only if nobody changed the frame since | `PUT /projects/{name}/videos/{id}/frames/{n}/annotations` |
| `track(video_id, *, start_frame, end_frame, annotations, method, kind="shape", tracker_type, use_keyframes, output_type, sam_model, pose_model, device, bbox_padding_px=0)` | track from keyframe boxes or (`kind="keypoints"`) poses; methods `cv2`, `interpolate`, `sam2`, and for keypoints `flow` or `pose`; returns a `Job` | `POST /projects/{name}/videos/{id}/tracking` |
| `track_keypoints(video_id, *, start_frame, end_frame, annotations, method="flow", pose_model, device)` | track skeleton joints with optical flow, interpolation or a pose model | `POST /projects/{name}/videos/{id}/tracking` |
| `tracks(video_id)` | the video's persistent tracks, each a `Track` with `set(...)`, `update(...)`, `split(...)`, `merge(...)` and `delete()` | `GET /projects/{name}/videos/{id}/tracks` |
| `create_track(video_id, label, *, attributes=None)` · `update_track(track_id, *, label=None, attributes=None, etags=None)` | start a track, or change its label and per-track attributes | `POST /projects/{name}/videos/{id}/tracks`, `PATCH /projects/{name}/tracks/{id}` |
| `split_track(track_id, at_frame, *, etags=None)` · `merge_tracks(track_id, into, *, etags=None)` · `delete_track(track_id, *, etags=None)` | change a whole track, on all its frames or none; with the `etags` of its frames, only if nobody saved one since | `POST /projects/{name}/tracks/{id}/split`, `/merge`, `/delete` |
| `save_video_annotations(video_id, frames, *, etags=None, tracks=(), mark_reviewed=True, draft=False, task=None)` | replace the shapes of several frames, by number, all of them or none | `PUT /projects/{name}/videos/{id}/annotations` |
| `set_track_attribute(track_id, key, value=None, *, from_frame=None, until="next")` | set a track- or frame-scoped attribute; `until` is `next`, `end` or `frame` | `PATCH /projects/{name}/tracks/{id}/attributes` |
| `upload(source, *, batch_size=25, progress=False)` | one image, or every image in a directory tree | `POST /projects/{name}/images` |
| `import_files(sources, *, target_fps=5.0, up_axis="auto", upload_id=None, progress=False)` | upload and import anything the import dialog takes: images, videos, zips, folders, annotation files | `POST /uploads…`, then `POST /projects/{name}/imports` |
| `import_upload(upload_id, *, target_fps=5.0, up_axis="auto")` | import what `Client.upload` staged | `POST /projects/{name}/imports` |
| `delete_images(filenames, *, dry_run=False)` | delete images with their annotations | `DELETE /projects/{name}/images` |
| `download_images(to, *, images=None, progress=False)` | the original files as a zip on disk; warns of files that are gone, as `export` does | `POST /projects/{name}/images/archive` |
| `annotations(filename, *, ref=None, task=None)` | annotations, suggestions, reviewed flag and ETag of one image, now or at a version; every task's, or `task`'s | `GET /projects/{name}/images/{file}/annotations` |
| `render(filename, *, overlay="both", max_side=1024, crop=None, numbered=True, ref=None)` · `thumbnail(filename)` | JPEG of the image with its boxes drawn and numbered; its thumbnail | `GET /projects/{name}/images/{file}/render`, `/thumbnail` |
| `save_annotations(filename, annotations, *, mark_reviewed=True, draft=False, if_match=None, task=None, ref=None, stage=None)` | replace everything on one image, or only `task`'s; with `if_match`, only if it has not changed; `stage`, the one you read the image at, keeps an approval sent twice from accepting its own submission; an annotation may name its `task` | `PUT /projects/{name}/images/{file}/annotations` |
| `save_predictions(filename, predictions, *, replace=True, task=None, run_id=None, origin=None, if_match=None)` | suggestions for review; human annotations stay; without `run_id` a new model run is recorded | `PUT /projects/{name}/images/{file}/predictions` |
| `batch(*, size=100, mark_reviewed=True, origin=None)` · `save_batch(*, annotations, predictions, mark_reviewed=True, origin=None, task=None, draft=False, if_match=None, ref=None, stage=None)` | [many images per request](#batch-writes) | `POST /projects/{name}/annotations/batch` |
| `update_annotation(annotation_id, *, if_match=None, **changes)` · `delete_annotation(annotation_id, *, if_match=None)` | edit or delete one annotation or suggestion | `PATCH`, `DELETE /projects/{name}/annotations/{id}` |
| `delete_annotations(*, images, annotation_ids, classes, kind="all", origin, run_id, task, dry_run=False)` | delete what the filters match; on more than one image this needs the review permission | `POST /projects/{name}/annotations/delete` |
| `relabel(to, *, images, annotation_ids, classes, kind="all", origin, run_id, task, dry_run=False)` | give what the filters match the class `to` | `POST /projects/{name}/annotations/relabel` |
| `export_contents(*, format=None, tasks=None, images=None, ref=None, unannotated=False)` | how many images an export would hold: `images`, `annotated`, `empty`, `unannotated`, and `left_out` | `POST /projects/{name}/exports/contents` |
| `export(fmt, *, to=None, tasks=None, ref=None, images=None, videos=None, splits=None, extract_frames=False, semantic=False, unannotated=False, progress=False)` | the dataset as a zip, with `unannotated` also the images that nobody annotated: streamed to `to`, or bytes; `tasks` gives each task its format, `visiofirm_jsonl` / `visiofirm_parquet` carry every task in one file; a `MissingFilesWarning` names files that are gone, listed in the archive's `missing_files.txt` | `POST /projects/{name}/exports` |
| `preannotate(*, mode, model, device, box_threshold, segmenter, images, classes, prompt_map, task=None, engine="auto", languages=None, granularity="line")` | start pre-annotation, for the first task or `task`; returns a `Job` | `POST /projects/{name}/predictions` |
| `ocr(*, engine="auto", languages=None, granularity="line", images=None, task=None)` | OCR pre-annotation on a `text_region` task: a `Job`, so `.wait()` reads every pending image; see [OCR projects](ocr.md) | `POST /projects/{name}/predictions` (`mode="ocr"`) |
| `read_text(filename, *, region=None, engine="auto", languages=None, granularity="line", task=None)` | read an image, or one region ([x, y, w, h] or geometry), synchronously: `OcrResult` with `text` and `regions` | `POST /projects/{name}/images/{file}/ocr` |
| `search_text(q, *, limit=200, task=None)` | every annotation and suggestion whose transcription contains `q`: `TextSearch` | `GET /projects/{name}/text` |
| `set_reading_order(filename, annotation_ids, *, task=None)` | number text regions 1..n in the order given | `POST /projects/{name}/images/{file}/reading-order` |
| `accept_predictions(*, min_confidence=0.5, video_id, images, annotation_ids, classes, origin, run_id, task, dry_run=False)` | turn suggestions into annotations | `POST /projects/{name}/predictions/accept` |
| `discard_predictions(*, images, annotation_ids, classes, origin, run_id, max_confidence, task, dry_run=False)` | throw suggestions away; on more than one image this needs the review permission | `DELETE /projects/{name}/predictions` |
| `runs(*, task=None, kind=None, limit=100)` · `run(run_id)` | [model runs](evaluation.md): `Run` objects with `.evaluate(...)` | `GET /projects/{name}/runs`, `/runs/{id}` |
| `evaluate_run(run_id, *, task=None, baseline_run_id=None, iou_threshold=0.5, confidence_threshold=0.0)` | evaluate a run against the Final set, optionally beside a baseline: `EvaluationOut` | `POST /projects/{name}/runs/{id}/evaluate` |
| `evaluations(*, run_id=None, limit=50)` · `evaluation(evaluation_id)` | saved evaluations | `GET /projects/{name}/evaluations…` |
| `uncertainty(*, order="least_confident", threshold=0.5, run_id=None, task=None, limit=50, offset=0)` | images to label next by uncertainty (`least_confident`, `margin`, `no_predictions_above`) | `GET /projects/{name}/uncertainty` |
| `detect(filename, *, prompt, classes, prompt_map, mode, model, box_threshold, save_as_predictions, device, task)` | the detector on one image now (CLIP in a classification project) | `POST /projects/{name}/images/{file}/detect` |
| `segment(filename, *, points, labels, box, box3d=False, mask=False, whole_object=False, model=None)` | the object under clicks or in a box; with `box3d` its 3D box too, with `mask` its pixels as RLE | `POST /projects/{name}/images/{file}/segment` |
| `label_map(filename, *, predictions=False)` · `set_label_map(filename, png, *, draft=False, if_match=None)` | a [semantic segmentation](semantic-segmentation.md) image's label map as an indexed PNG (index `i + 1` is `classes[i]`, 0 unlabelled), or replace it with one | `GET`, `PUT /projects/{name}/images/{file}/mask` |
| `depth(filename, *, model, refresh, device)` · `cached_depth(filename)` · `depth_preview(filename)` · `camera(filename, *, hfov=None)` · `estimate_depths(*, model, refresh, device)` · `depth_models()` | depth maps: one image's, its picture as PNG, every image's (a `Job`), the camera they assume, the models | `/projects/{name}/images/{file}/depth…`, `/camera`, `/projects/{name}/depth` |
| `point_cloud(filename, *, stride=2, hfov=None, max_depth=None)` · `scene_points(filename)` | a `PointCloud` of numpy arrays (`points`, `colours`, `intensity`, `faces`, `levelled()`): an image's depth map in 3D, or a 3D scene | `/projects/{name}/images/{file}/pointcloud`, `/scenes/{file}/data` |
| `lift_box3d(filename, bbox, *, polygon=None, model=None, device="auto")` | a metric 3D box standing in a 2D box | `POST /projects/{name}/images/{file}/box3d` |
| `scene(filename, *, timeout=600)` · `convert_scene(filename, up=None)` | a [3D scene](three-d-scenes.md) once converted (waits; raises if unreadable); converting it again | `GET`, `POST /projects/{name}/scenes/{file}` |
| `click_box(filename, point)` · `fit_box(filename, box3d)` | one click at a point of a scene; a box fitted to the points inside it | `POST /projects/{name}/scenes/{file}/click-box`, `/fit-box` |
| `set_scene_up(filename, up)` | stand a scene's view on `+z`, `+y`, `-y`, its floor (`auto`), or `flip` it | `POST /projects/{name}/scenes/{file}/up` |
| `flags(*, include_resolved=False, image=None)` · `flag(filename, reason)` · `resolve_flag(flag_id, resolution)` | review flags | `/projects/{name}/flags`, `/images/{file}/flags` |
| `build_similarity_index()` · `similar(*, image, text, k=10)` | CLIP index (a `Job`), and search by image or text | `/projects/{name}/similarity/…` |
| `annotation_sets(filename)` · `start_annotation_set(filename, *, start="blank")` | [several annotators](multiple-annotators.md): the image's passes, and starting yours (`blank`, `predictions` or `final`) | `GET`, `POST /projects/{name}/images/{file}/sets` |
| `annotation_set(set_id)` · `save_annotation_set(set_id, annotations, *, submit=False)` · `delete_annotation_set(set_id)` | one pass; replace yours and submit it | `/projects/{name}/sets/{id}…` |
| `compare(filename, *, ai=False, run_id=None)` | the submitted passes matched object by object, pairwise F1 and the agreement; `run_id` picks one model run for the model participant | `GET /projects/{name}/images/{file}/compare` |
| `comments(filename=None, *, unresolved=False, mentions_me=False, issues=False)` · `comment(filename, body, *, parent_id=None, issue=None, at=None)` · `resolve_comment(comment_id, *, resolved=True)` · `edit_comment(comment_id, *, body=None, resolved=None)` · `delete_comment(comment_id)` | comments on an image or across the project | `/projects/{name}/images/{file}/comments`, `/projects/{name}/comments…` |
| `assign(images, to=(), *, kind="annotate", split=False)` · `queue(kind)` · `next_task(kind, *, order, threshold, task, run_id)` · `claim(filename)` · `release(filename)` · `skip(filename, reason)` · `review(filename, decision, comment)` | the [team workflow](teams-and-review.md): hand images out, take your next one, accept or reject | `/projects/{name}/assignments`, `/queue`, `/queue/next`, `/images/{file}/claim`, `/skip`, `/review` |
| `version_status(branch)` · `commit(message)` · `log()` · `get_commit(sha)` · `refs()` · `tag(name, ref)` · `delete_tag(name)` · `diff(base, target)` | [dataset versions](versions.md) | `/projects/{name}/versions/…` |
| `undo_agent_session(session_id, *, dry_run=False, force=False)` | put back what an agent session changed | `POST /projects/{name}/agent-sessions/{id}/undo` |
| `settings()` | name, description, guide, classes, layout, pre-annotation defaults, visibility, archived | `GET /projects/{name}/settings` |
| `update_settings(**changes)` · `set_annotation_style(style)` | change `name`, `description`, `labeling_guide`, `annotation_style` or `preannotation`; the canvas's colours and line widths alone | `PATCH /projects/{name}/settings`, `PUT /projects/{name}/style` |
| `set_visibility("organisation" \| "private")` | who in the workspace sees it | `PUT /projects/{name}/visibility` |
| `transfer(*, org=None, user=None)` | hand it to a workspace you own, or to a person | `POST /projects/{name}/transfer` |
| `archive()` · `unarchive()` | make it read-only, or writable again | `POST /projects/{name}/archive`, `/unarchive` |
| `delete()` | delete it, its media and its history | `DELETE /projects/{name}` |

Every filter argument (`images`, `classes`, `annotation_ids`) left as `None`
matches everything. `kind` is `predictions`, `annotations` or `all`. A
`dry_run` changes nothing and counts what would change.

Visibility, transfer, archive and delete are for owners of the project's
workspace. See [Settings](settings.md#danger-zone).

`track` takes `method="interpolate"` (linear boxes between consecutive
keyframes), `"cv2"` (an OpenCV tracker; `tracker_type` from
`tracking_options()`, by default the best the server has, `use_keyframes=True` to restart it on every keyframe),
`"sam2"` (SAM 2.1), or — with `kind="keypoints"` — `"flow"` (Lucas-Kanade
optical flow per joint) or `"pose"` (YOLO-pose, optional). `track_keypoints`
is the same for poses. Results arrive as suggestions carrying their persistent
`track_id` and the per-frame attributes of the keyframe before them; see
[Video annotation](video.md).

```python
video = project.videos()[0].id
project.save_frame_annotations(video, 0, [Box("car", 120, 80, 60, 40)])
project.save_frame_annotations(video, 50, [Box("car", 300, 90, 64, 42)])
keyframes = [
    {**a.model_dump(exclude_none=True), "keyframe_frame": n}
    for n, frame in project.video_annotations(video).items()
    for a in frame.annotations
]
project.track(video, start_frame=0, end_frame=50, method="interpolate", annotations=keyframes).wait()

# Persistent tracks and their attributes
tracks = project.tracks(video)
tracks[0].set("role", "Driver")  # per track: the whole track
tracks[0].set("activity", "Walking", from_frame=20, until="next")  # per frame

# Whole tracks, on all their frames or none; `etags` refuses it if somebody saved one of them since
etags = {number: frame.etag for number, frame in project.video_annotations(video).items() if frame.etag}
rest = project.split_track(tracks[0].id, 30, etags=etags).track
if rest:
    project.merge_tracks(rest.id, into=tracks[0].id)
```

### Webhooks

`project.webhooks` lists, creates, edits and deletes project-scoped
subscriptions, sends a test delivery, redelivers a past one and reads the
delivery log; the signing secret is returned once by `create`.
`client.org_webhooks(org)` does the same for a workspace's own
subscriptions, which hear all its projects. See
[Webhooks](webhooks.md).

| Method | Does | REST call |
|---|---|---|
| `webhooks.list()` · `webhooks.events()` · `webhooks.get(id)` | the subscriptions, the event catalogue, one subscription | `GET /webhooks?project=…` or `?org=…`, `/webhooks/events`, `/webhooks/{id}` |
| `webhooks.create(url, *, events=("*",), name="", enabled=True)` | create a subscription; returns `WebhookCreated` with `secret` | `POST /webhooks` |
| `webhooks.update(id, *, url=None, events=None, name=None, enabled=None)` · `webhooks.delete(id)` | change or delete one | `PATCH`, `DELETE /webhooks/{id}` |
| `webhooks.rotate_secret(id)` | replace the signing secret; returns `WebhookCreated` with the new one, shown once | `POST /webhooks/{id}/secret` |
| `webhooks.test(id)` | POST a synthetic `webhook.test` event once and return its delivery row | `POST /webhooks/{id}/test` |
| `webhooks.deliveries(webhook_id=None, *, status=None, limit=100)` | the delivery log of one subscription, or of them all | `GET /webhooks/{id}/deliveries`, `/deliveries?project=…` or `?org=…` |
| `webhooks.redeliver(id, delivery_id)` | send a past event again | `POST /webhooks/{id}/deliveries/{delivery_id}/redeliver` |

```python
hook = project.webhooks.create("https://receiver.example/hook", events=["annotations.saved"])
print(hook.secret)  # shown once
result = project.webhooks.test(hook.id)
print(result.status, result.response_status, result.duration_ms)
for delivery in project.webhooks.deliveries(hook.id):
    print(delivery.event, delivery.status)
```

The async client has the same methods awaited (`await project.webhooks.list()`).

### `Job`

| Method | Does | REST call |
|---|---|---|
| `status()` | state, progress, detail, counts, time left and result | `GET /jobs/{id}` |
| `events(*, timeout=3600.0, poll=1.0)` | yield the status each time it changes, until the job ends (`async for` on an `AsyncJob`) | `GET /jobs/{id}`, repeatedly |
| `wait(*, timeout=3600.0, poll=1.0, progress=False)` | block until it finishes; a failed job raises `VisioFirmError`; `progress=True` draws a bar, a function is called with each status | `GET /jobs/{id}`, repeatedly |
| `cancel()` | ask it to stop | `DELETE /jobs/{id}` |

`state` is `pending`, `running`, `completed`, `failed` or `cancelled`. While it
runs, `counts` says how far it got (`done=84, total=200, items="images"`) and
`eta_s` how many seconds are left. A failed job says why in `detail`, in words
safe to show, with an `error_code` (`cuda_oom` when the GPU ran out of memory:
start it again with `device="cpu"`; `all_left_out` when every image had to be
left out, where a run that left out some is `completed` and says so in `detail`) and, for an unexpected error, the
`incident` it was filed under. The `VisioFirmError` that `wait()` raises
carries them, with the `request_id` that started the job.

```python
for status in job.events():
    if status.counts:
        print(f"{status.counts.done}/{status.counts.total} {status.counts.items}, {status.eta_s} s left")
```

### The assistant: `client.assistant`

The [assistant](assistant.md) from a script: each account has its own
conversations and LLM endpoints.

| Method | Does | REST call |
|---|---|---|
| `status()` · `usage(*, days=30)` | whether it can answer; your LLM tokens per model | `GET /agent/status`, `/agent/usage` |
| `sessions()` · `session(id)` · `start(*, project=None, title="")` · `delete(id)` | conversations | `/agent/sessions…` |
| `say(id, text, *, upload_id=None)` · `messages(id, *, after=0, wait=0)` | send a message; read what came after it, waiting up to 60 s | `POST`, `GET /agent/sessions/{id}/messages` |
| `decide(id, tool_call_id, *, approve)` · `stop(id)` | answer a destructive call it asks about; stop it | `/agent/sessions/{id}/…` |
| `providers()` · `add_provider(name, base_url, model, *, api_key=None)` · `update_provider(id, ...)` · `delete_provider(id)` · `provider_models(id)` · `test_provider(id)` | your LLM endpoints; a key is stored and never read back | `/agent/providers…` |
| `mcp()` · `install_mcp_server()` · `disconnect_mcp(client_id)` | the MCP server and its clients, installing it on the server's machine, disconnecting a client | `/agent/mcp…` |
| `set_mcp(enabled)` · `connect_mcp(clients)` · `mcp_snippets()` | MCP setup, as **Settings > Assistant & MCP** does it; needs a client from `sign_in` | `/agent/mcp…` |

```python
chat = vf.assistant
talk = chat.start(project="Cars")
sent = chat.say(talk.id, "Which classes are short of examples?")
for message in chat.messages(talk.id, after=sent.seq, wait=30).messages:
    print(message.role, message.content)
```

### The admin console: `client.admin`

For an install administrator, with an API key or a token that has the `admin`
scope. Everyone else gets `AdminRequired`, a subclass of `AuthorizationFailed`.

| Method | Does | REST call |
|---|---|---|
| `overview(*, days=30)` | the console's first page: counts, work per day, storage by workspace, live jobs, what needs attention, recent audit entries | `GET /admin/overview` |
| `usage(*, days=30, org=None)` | work per day by people and by accepted suggestions, and per workspace | `GET /admin/usage` |
| `users(search=None)` | every account: administrator, disabled, two-step sign-in, workspaces, last seen | `GET /admin/users` |
| `orgs(*, include_bytes=True)` / `projects()` | every workspace (`include_bytes=False` skips measuring their disk use), and every project's workspace, type and size | `GET /admin/orgs`, `/admin/projects` |
| `storage()` / `live()` | disk use per workspace and project; jobs, sessions, agents, the click model | `GET /admin/storage`, `/admin/live` |
| `audit(*, days=None, channel=None, search=None, limit=200)` | the audit trail, newest first | `GET /admin/audit` |
| `act(user_id, action)` | `disable`, `enable`, `reset_two_factor`, `make_admin`, `remove_admin` or `sign_out_everywhere` | `POST /admin/users/{id}` |
| `set_signup(mode, *, require_two_factor=None)` | `open`, `invite` or `closed`; whether two-step sign-in is required stays as it is unless you say | `PUT /admin/signup` |
| `set_admins(user_ids)` | who administers the install | `PUT /admin/settings/admins` |
| `set_agents(enabled)` / `set_agents_may_administer(allowed)` | the install's agents switch, and whether agents may use admin tools | `PUT /admin/settings/agents`, `/agents-administer` |
| `settings()`, `tokens()`, `create_token(name, *, expires_in_days=90)`, `revoke_token(id)` | install settings, live admin tokens, making one (needs a client from `sign_in`), revoking one | `GET /admin/settings`, `GET`, `POST /admin/tokens`, `DELETE /admin/tokens/{id}` |
| `incidents(*, status=None, source=None, since=None, search=None, release=None, project=None, limit=200)` | unexpected errors, grouped, newest first; each one can `resolve()`, `ignore()`, `reopen()`, `events()` and `github_issue()` | `GET /admin/incidents` |
| `incident(id)` / `incident_events(id)` / `set_incident_status(id, status)` | one incident with its `latest` event, its kept events, a new status | `GET`/`PATCH /admin/incidents/{id}`, `…/events` |
| `incidents_summary()`, `incident_settings()`, `set_incident_settings(*, retention_days=None, max_events=None)` | the Incidents page's counts, and how long incidents are kept; what you leave out stays | `GET /admin/incidents/summary`, `GET`/`PUT /admin/incidents/settings` |
| `github_issue(id)`, `support_bundle(to)` | a redacted bug report; the server's redacted support zip, streamed to `to` | `GET /admin/incidents/{id}/github-issue`, `/admin/support-bundle` |

```python
from visiofirm import Client
from visiofirm.errors import AdminRequired

admin = Client.from_env().admin
week = admin.overview(days=7)
print(week.kpis.active_users, week.attention)
no_2fa = [u.username for u in admin.users() if not u.two_factor]
admin.set_signup("invite", require_two_factor=True)
for incident in admin.incidents(status="open", source="job"):
    print(incident.title, incident.count, incident.culprit)
    incident.resolve()  # reopens by itself if it happens again on a newer release

try:
    Client("https://labels.example", api_key=a_members_key).admin.users()
except AdminRequired as refused:
    print(refused.detail, refused.context["reason"])  # Only an install administrator can do this not_admin
```

## Worked examples

Each block below continues from the one before it.

### Create a project and upload images

```python
project = vf.create_project("Streets", setup_type="Bounding Box", classes=["car", "cat"], files=["./dataset"])
project.detail().image_count  # 8
```

`files` takes images, videos, zip archives, folders and COCO/YOLO/VOC label
files, as the import dialog does; see [Importing data](importing.md). A file
whose name is already in the project is left as it is, with its annotations.

### Pre-annotate and wait for the job

```python
job = project.preannotate(mode="custom-model", model="yolo26n.pt", box_threshold=0.3)
done = job.wait(progress=True)
done.result  # {'processed': 8, 'skipped': 0, 'predictions': 24, 'left_out': 0, 'by_class': {'car': 20, 'cat': 4}}
```

By default every image with nothing on it yet is processed, for every class.
`images=[...]` and `classes=[...]` narrow it; `prompt_map={"cat": "a small
house cat"}` gives an open-vocabulary detector a better phrase for a class.
`vf.models()` lists the models a run can use; the modes and models are
described in [AI pre-annotation](pre-annotation.md). YOLO weights need the
`ultralytics` extra on the server.

### Review and accept suggestions

```python
for image in project.images(where={"status": "pre_annotated"}).list(3):
    print(image.filename, image.predictions, "predictions, best", image.max_confidence)

project.accept_predictions(min_confidence=0.5, dry_run=True)  # would_accept=24
project.accept_predictions(min_confidence=0.5)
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
page.annotations[0]
# AnnotationOut(id=5, image_id=5, label='car', type='rect', bbox=[352.9, 361.2, 100.1, 96.1],
#               rotation=0.0, confidence=None, user_id=1, origin='model:yolo26n.pt', ...)

project.save_annotations("road_01.jpg", [Box("car", 40, 60, 120, 80)], if_match=page.etag)
```

A box is `bbox: [x, y, width, height]` in pixels. A polygon is
`segmentation: [x1, y1, x2, y2, ...]`. A suggestion is an annotation with a
`confidence`.

`save_annotations` replaces everything on the image, pending suggestions
included, and marks it reviewed (`mark_reviewed=False` leaves it unreviewed).
With `if_match`, it is refused with `Stale` if someone changed the image since
you read it.

### Export a dataset

```python
project.export("yolo", to="streets.zip", splits={"train": 80, "val": 20})
project.export("coco", to="streets-v1.zip", ref="v1")  # as it was at a tag
```

The format is one of the names in [Exporting](exporting.md). Only annotated
images are exported. On the command line,
[`visiofirm clone`](../cli.md#working-with-a-server-from-another-machine) does
the same and unpacks the zip.

### Preferences and project settings

```python
vf.set_preferences(prediction_opacity=0.6, show_labels=True)
vf.reset_preferences()

vf.me.shortcuts.set({"tool.rect": "x", "image.next": ["right", "d"]})
vf.me.shortcuts.reset("tool.rect")  # without a name, every action

project.update_settings(
    labeling_guide="car: anything with four wheels and a roof",
    preannotation={"box_threshold": 0.35, "review_threshold": 0.5},
)
project.reorder_classes(["cat", "car"])  # the order numbers a YOLO export
project.class_schema("car", hotkey="c")  # the key that picks it, for everyone
```

The preferences and settings are listed in [Settings](settings.md).

### Visibility, archive, transfer, delete

```python
from visiofirm.errors import Conflict

project.set_visibility("private")  # only you and the workspace's owners
project.archive()
try:
    project.add_classes(["bus"])
except Conflict as error:
    print(error.detail)  # This project is archived: unarchive it to make changes
project.unarchive()

scratch = vf.create_project("Scratch", setup_type="Bounding Box", classes=["car"])
scratch.transfer(user="alice")  # Transferred(org='alice', org_name="alice's workspace")

draft = vf.create_project("Draft", setup_type="Bounding Box", classes=["car"])
draft.delete()
```

After a transfer you may no longer see the project; that depends on your role
in the workspace that received it.

### Workspaces and invitations

```python
[(org.slug, org.role, org.members) for org in vf.orgs()]
# [('alice', 'owner', 1), ('robotics-lab', 'owner', 6)]
made = vf.invite("robotics-lab", role="viewer", expires_in_days=7)
print(made.link)  # https://labels.example/auth/invite/... : pass it on; the app sends no email
vf.invite("robotics-lab", email="maria@example.org")  # an existing account joins at once
for invitation in vf.invitations("robotics-lab"):
    vf.cancel_invitation("robotics-lab", invitation.id)
```

### Model runs, evaluation and uncertainty

```python
project = vf.project("Cars")
for run in project.runs():
    print(run.id, run.kind, run.model, run.prediction_count)

evaluation = project.runs()[0].evaluate(baseline_run_id=None)
task = evaluation.result.tasks[0]
print(task.precision, task.recall, task.f1, task.map50, task.map50_95)
print([(c.label, c.ap) for c in task.classes])

# Side by side: pass a baseline run id, or evaluate it directly.
older = project.run(run_id)
compared = project.evaluate_run(evaluation.run_id, baseline_run_id=older.id)
if compared.baseline:  # None when that run cannot be compared
    print(compared.result.tasks[0].map50, compared.baseline.tasks[0].map50)

# Label next by uncertainty; the same orders work for next_task(order=...).
queue = project.uncertainty(order="least_confident", limit=10)
print([item.filename for item in queue.items])
# Compare against one run only.
print(project.compare("p0.png", ai=True, run_id=evaluation.run_id).participants)
```

See [Model runs and evaluation](evaluation.md) for the metrics and rules.

### Several annotators and comments

```python
project = vf.project("Harbour")
mine = project.start_annotation_set("a.jpg", start="predictions")
project.save_annotation_set(mine.id, [Box("car", 10, 20, 80, 40)], submit=True)

result = project.compare("a.jpg", ai=True)
print(result.agreement, [o.state for o in result.objects])

project.comment("a.jpg", "Truck or bus? @sam")
for note in project.comments(unresolved=True, mentions_me=True):
    print(note.image, note.body)
```

### Versions: commit, tag, diff

See [Dataset versions](versions.md) for the model.

```python
project.version_status()  # VersionStatus(branch='main', head=None, uncommitted_images=8, ...)
first = project.commit("First pass from yolo26n")
project.tag("v1")  # tags main's head

project.save_annotations("road_02.jpg", [])  # change something

project.diff("v1", "main").summary
# DiffSummary(images_changed=1, added=0, removed=5, relabeled=0, moved=0)
project.log(limit=5)
project.refs()  # branches and tags
project.annotations("road_02.jpg", ref="v1")  # one image as it was at the tag
```

### Class balance

```python
balance = project.class_balance()
balance.imbalance_ratio  # 6.5: the largest class over the smallest
[c.label for c in balance.classes if c.under_represented]  # ['bus']
balance.suggestions[0]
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
# [SimilarImage(image='cat_02.jpg', image_id=2, score=0.99, project=None), ...]
```

Give exactly one of `image` and `text`. The embedding model is downloaded from
the Hugging Face Hub on first use.

### Every project type

```python
# A video project from a folder of clips; follow a car with SAM 2.1.
traffic = vf.create_project("Traffic", setup_type="Video Detection", classes=["car"], files=["./clips"])
video = traffic.videos()[0].id
traffic.save_frame_annotations(video, 0, [Box("car", 120, 80, 60, 40)])
seeds = [
    {**a.model_dump(exclude_none=True), "keyframe_frame": 0}
    for a in traffic.video_annotations(video)[0].annotations
]
traffic.track(video, start_frame=0, end_frame=90, method="sam2", annotations=seeds).wait()

# Classification: CLIP proposes, you accept.
pets = vf.create_project("Pets", setup_type="Classification", classes=["cat", "dog"], files=["pets.zip"])
pets.detect("cat_01.jpg", save_as_predictions=True)
pets.accept_predictions(min_confidence=0.6)

# 3D: a 2D box from the detector, stood up in 3D from the depth map.
rooms = vf.create_project("Rooms", setup_type="3D Bounding Box", classes=["chair"], files=["./rooms"])
for chair in rooms.detect("room_01.jpg", prompt="chair").detections:
    if chair.bbox:
        x, y, w, h = chair.bbox
        box3d = rooms.lift_box3d("room_01.jpg", (x, y, w, h))
        rooms.save_predictions(
            "room_01.jpg", [{"label": "chair", "bbox": [x, y, w, h], "box3d": box3d.model_dump()}]
        )

# Semantic segmentation: a scene model labels every pixel; read the result as a label PNG.
streets = vf.create_project(
    "Streets", setup_type="Semantic Segmentation", classes=["road", "sky"], files=["./roads"]
)
streets.preannotate(mode="custom-model", model="upernet-convnext-tiny").wait()
streets.accept_predictions()
Path("road_01.png").write_bytes(streets.label_map("road_01.jpg"))
```

### Several tasks in one project

```python
from visiofirm import Box, Polygon
from visiofirm.schemas import TaskCreate

streets = vf.create_project(
    "Streets",
    setup_type="Multi-task",
    tasks=[
        TaskCreate(key="objects", type="box", name="Objects", classes=["car", "bus"]),
        TaskCreate(key="signs", type="polygon", name="Signs", classes=["stop"]),
    ],
    files=["./streets"],
)
streets.tasks.add("weather", "classification", name="Weather", classes=["sunny", "rain"])
streets.save_annotations(
    "road_01.jpg",
    [
        Box("car", 120, 80, 60, 40, task="objects"),
        Polygon("stop", [(300, 40), (340, 40), (340, 80), (300, 80)], task="signs"),
        {"label": "rain", "task": "weather"},
    ],
)
streets.preannotate(task="objects", mode="zero-shot").wait()
streets.export("visiofirm_jsonl", to="streets-jsonl.zip")
streets.export(tasks={"objects": "coco", "signs": "yolo", "weather": "csv"}, to="streets.zip")
```

### Tokens and sessions

```python
for token in vf.tokens():
    print(token.id, token.name, token.scopes, token.expires_at, token.last_used_at)
    if token.name == "old pipeline":
        vf.revoke_token(token.id)

for session in vf.sessions():
    print(session.id, session.user_agent, session.ip, session.last_seen_at)
    if session.ip != "127.0.0.1":
        vf.sign_out(session.id)
```

Making a token, issuing an API key and anything else that changes how the
account signs in are refused to a token: called with one, they raise
`AuthenticationFailed`. Use a client from [`Client.sign_in`](#connecting).

## Headless recipes

### Pre-label in CI

A CI job that pre-annotates whatever was uploaded since the last run, and
fails if the model proposed nothing:

```python
from visiofirm import Client

with Client.from_env() as vf:  # VISIOFIRM_URL, VISIOFIRM_API_KEY as CI secrets
    cars = vf.project("Cars")
    fresh = [image.filename for image in cars.images(where={"status": "unannotated"})]
    if fresh:
        done = cars.preannotate(mode="custom-model", model="yolo26n.pt", images=fresh).wait()
        assert (done.result or {}).get("predictions"), done.detail
```

### Nightly export

Commit what was reviewed today, tag it, and keep the archive of the tag:

```python
import datetime
from visiofirm import Client

tag = f"nightly-{datetime.date.today():%Y%m%d}"
with Client.from_env() as vf:
    cars = vf.project("Cars")
    if cars.version_status().uncommitted_images:
        cars.commit(f"Reviewed up to {tag}")
        cars.tag(tag)
        cars.export("coco", ref=tag, to=f"/backups/cars-{tag}.zip")
```

### Consensus from several annotators

With [several annotators per image](multiple-annotators.md), find the images
the people disagree on and flag them for a reviewer:

```python
from visiofirm import Client

with Client.from_env() as vf:
    harbour = vf.project("Harbour")
    for image in harbour.images():
        if image.agreement is not None and image.agreement < 0.7:
            harbour.flag(image.filename, f"Annotators agree at {image.agreement:.0%}: please settle it")
```

### Your own model, many images at once

```python
from visiofirm import Box, Client

with Client.from_env() as vf:
    cars = vf.project("Cars")
    with cars.batch(origin="model:my-detector") as batch:
        for image in cars.images(where={"status": "unannotated"}):
            boxes = my_detector(image.render(overlay="none"))  # a PIL image of it
            batch.predict(image.filename, *(Box("car", *xywh, confidence=score) for xywh, score in boxes))
```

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

`delete_project` takes the project's exact name, and gives `False` when there is none. It removes the project's own
folder only: for a folder without a project, or files kept in another folder than the one given, it raises an error and
changes nothing.

Local projects belong to the first account on the install, in its personal
workspace. With no account at all, `new_project` refuses with a message
saying so; create one first with `visiofirm users add`. An export with no
annotated image raises `ValidationFailed`.

Other local helpers: `VFPreAnnotator`, `VFBlindTrust`, `VFImageDownloader`,
`VFImageRemover` and `VFImagePlot` (the last needs the `plots` extra).
