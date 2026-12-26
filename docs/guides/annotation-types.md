# Annotation types (provisional plugin API)

Every [task](tasks.md) of a project has an **annotation type**. VisioFirm
ships twelve: `box`, `obb`, `polygon`, `classification`, `mask`, `box3d`,
`keypoints`, `polyline`, `point`, `text_region` for [OCR projects](ocr.md), and
the timeline types `event` and `segment` for [videos](video.md).
`GET /api/v1/annotation-types` lists them with everything a client needs: the
media a task of the type can be part of, its scope (objects on the item, or
one value per item), the JSON Schema of its geometry and of its per-task
options, its export formats and its pre-annotators.

Another package can add types. The API for it is **provisional** in 2.0: it
may change in a minor release, and becomes stable, with semantic versioning,
in a later 2.x.

## What a type is

A type is an object with the attributes and methods of
`visiofirm.annotypes.AnnotationType`:

| Member | What it says |
|---|---|
| `key`, `version`, `label`, `icon` | its identity; bump `version` when the geometry changes |
| `media` | `image`, `video`, `scene`: where a task of it can be |
| `shares` | the media on which it can sit beside other tasks in one project |
| `scope` | `object`, `item` or `timeline` |
| `kind` | `AnnotationKind.GEOMETRY` for a type of your own |
| `geometry`, `config` | pydantic models: one object's geometry, a task's options (`NoOptions` for none) |
| `agreement` | how two people's objects compare (`Agreement(name, score)`), or `None` |
| `exporters` | format name to `TaskExporter(media, write)`; `write(job)` returns the zip as a binary file, such as a `BytesIO`; a subclass of one of VisioFirm's types has that type's, and `get_type("box").exporters["COCO"]` can be taken into another |
| `importers`, `preannotators`, `interpolates` | what can fill a task of it |
| `from_payload(item, media)` | the `Annotation` a client sent, checked; raise `ValidationFailed` |
| `from_import(label, box=, polygon=, rotation=)` | a shape read from a dataset file, or `None` |
| `geometry_of(annotation)`, `extent(annotation)` | a stored object's geometry, and the box it covers |

In `write(job)`, `job.repo` is an `ExportSource` (`visiofirm.annotypes`): the project as it is, or as a tag or a commit
has it, with that moment's tasks, classes and annotations. What no version holds, such as videos, tracks and custom
columns, is on `job.repo.live`, which is always the project of today.

Storage is VisioFirm's: an object of your type is stored with the kind
`geometry` and its geometry as canonical JSON (`Annotation.geometry`), which
`geometry_of` reads back. No migration is needed to add a type. Clients send
and receive that geometry as the annotation's `geometry` field.

## Registering one

Declare the type under the `visiofirm.annotation_types` entry point; the object
may be one type or a sequence of them:

```toml
[project.entry-points."visiofirm.annotation_types"]
dot = "my_package.types:DOT"
```

```python
import json
from pydantic import BaseModel
from visiofirm.annotypes import NoOptions
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed


class DotGeometry(BaseModel):
    x: float
    y: float


class DotType:
    key, version, label, icon = "dot", 1, "Dot", "point"
    media = shares = frozenset({"image"})
    scope = "object"
    kind = AnnotationKind.GEOMETRY
    geometry, config = DotGeometry, NoOptions
    agreement = None
    exporters = {}
    importers = frozenset()
    preannotators = ()
    interpolates = False

    def from_payload(self, item, media):
        if item.geometry is None:
            raise ValidationFailed("A dot needs geometry {x, y}")
        dot = DotGeometry.model_validate(item.geometry)
        return Annotation(
            label=item.label, kind=self.kind, geometry=dot.model_dump_json(), confidence=item.confidence
        )

    def from_import(self, label, *, box, polygon, rotation):
        return None

    def geometry_of(self, annotation):
        return DotGeometry.model_validate(json.loads(annotation.geometry))

    def extent(self, annotation):
        dot = self.geometry_of(annotation)
        return BBox(dot.x - 0.5, dot.y - 0.5, 1, 1)


DOT = DotType()
```

A key can be registered once: a second type with the same key, a built-in one's
included, is refused, not shadowed. A project whose tasks use a type that is no longer installed refuses
those tasks' annotations with a clear error, and keeps them.

## In the editor

The editor's half of a type lives in
`visiofirm/static/ts/core/annotypes/registry.ts` (`AnnotationTypeUI`): its tools,
what it stores, whether it turns, paints or lifts, and its model family. Its
keys are in the editors' one list of actions, `visiofirm/shortcuts.py`. A type the editor does not know is listed, counted and exported,
but offers no drawing tool yet.
