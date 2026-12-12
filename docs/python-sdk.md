# Python SDK

Two ways to drive VisioFirm from Python, for two different situations.

| | `visiofirm.Client` | `visiofirm.VFProjects` |
|---|---|---|
| Talks to | a running server, over `/api/v1` | the local cache directory |
| Needs | a URL and an API key | nothing; it opens the database itself |
| Use when | the server is somewhere else, or you want the same path the UI takes | scripting on the machine that holds the data |

## `Client` — against a server

```python
from visiofirm import Client

vf = Client("http://localhost:8000", api_key="...")

project = vf.create_project("Cars", setup_type="Bounding Box", classes=["car", "truck"])
project.upload("./dataset")              # one image, or every image in a directory tree

job = project.preannotate(mode="zero-shot", model="tiny")
job.wait()                               # blocks until the job finishes

for image in project.images(annotated=False):
    page = project.annotations(image["filename"])
    print(image["filename"], len(page["predictions"]), "proposals")

project.accept_predictions(min_confidence=0.5)
```

Server-side failures arrive as the same exception types the server raised, so
you catch the meaning rather than a status code:

```python
from visiofirm.errors import Conflict, NotFound

try:
    vf.project("Nope").detail()
except NotFound:
    ...
```

| On `Client` | |
|---|---|
| `health()` | liveness and version |
| `models()` | the model catalogue the UI shows |
| `projects()` | every project you can see |
| `project(name)` | one, without a round trip |
| `create_project(name, setup_type, classes, …)` | |
| `job(id)` / `jobs()` | background work |

| On `Project` | |
|---|---|
| `detail()` · `statistics()` · `classes()` · `add_classes()` | |
| `images(annotated=…, limit=…, offset=…)` · `videos()` | |
| `annotations(filename)` | annotations and predictions for one image |
| `save_annotations(filename, annotations)` | replaces everything on it |
| `upload(path)` | one image, or every image in a directory tree |
| `preannotate(mode=…, model=…, box_threshold=…)` → `Job` | |
| `accept_predictions(min_confidence=…)` · `discard_predictions()` | |
| `delete_annotations(…)` · `delete()` | |

| On `Job` | |
|---|---|
| `status()` · `wait(timeout=…)` · `cancel()` | |

## `VFProjects` — against the local cache

No server, no key: it opens the same database the server would.

```python
from visiofirm import VFProjects, VFExporter

project = VFProjects.new_project(
    classes=["car", "truck"],
    data="./dataset",            # directory, archive, or a folder with COCO/YOLO labels
    setup_type="Bounding Box",
    name="Cars",
)

VFProjects.list()                       # name, title, path, creation date, setup type
VFProjects.get_project_overview("Cars") # counts and class distribution

VFExporter(project=project, path="./out", format="YOLO").export()
```

Local projects are owned by the first account on the install, in its personal
workspace — a project nobody can open would not be much use. Create an account
first (`visiofirm users add`) or you will get a clear error saying so.

Other local helpers: `VFPreAnnotator`, `VFBlindTrust`, `VFImageDownloader`,
`VFImageRemover` and `VFImagePlot`. They are imported lazily, so
`import visiofirm` still pulls no machine-learning dependencies — the cost is
paid on first use.
