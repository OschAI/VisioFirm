"""The annotation-type registry.

Every task of a project names a type from here. VisioFirm registers its own
types on import; another package adds its own through the
``visiofirm.annotation_types`` entry point, whose object is an
:class:`AnnotationType` (or a sequence of them)::

    [project.entry-points."visiofirm.annotation_types"]
    pose6d = "my_package.types:POSE6D"

The plugin API is **provisional** in 2.0 and may change in a minor release;
it becomes stable, with semantic versioning, in a later 2.x.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Sequence
from importlib.metadata import entry_points

from visiofirm.annotypes.base import (
    Agreement,
    AnnotationType,
    ExportJob,
    NoOptions,
    Scope,
    TaskExporter,
)
from visiofirm.annotypes.export_source import ExportSource
from visiofirm.annotypes.formats import export_formats
from visiofirm.annotypes.task import ProjectTask
from visiofirm.errors import ValidationFailed

__all__ = [
    "Agreement",
    "AnnotationType",
    "ExportJob",
    "ExportSource",
    "NoOptions",
    "ProjectTask",
    "Scope",
    "TaskExporter",
    "all_types",
    "export_formats",
    "get_type",
    "register_type",
]

logger = logging.getLogger(__name__)
ENTRY_POINT_GROUP = "visiofirm.annotation_types"

_types: dict[str, AnnotationType] = {}
_lock = threading.RLock()
_loading = False
_loaded = False


def register_type(annotation_type: AnnotationType) -> None:
    """Add a type. A key can be registered once: a second one is refused, not shadowed."""
    if annotation_type.key in _types:
        raise ValidationFailed(
            "An annotation type with this key is already registered", key=annotation_type.key
        )
    _types[annotation_type.key] = annotation_type


def _load() -> dict[str, AnnotationType]:
    """The registry, filled on first use: the built-in types, then installed plugins'."""
    global _loaded, _loading
    if _loaded:
        return _types
    with _lock:
        # While loading, only this thread gets here: a plugin asking, as it loads, for what there is so far.
        if not _loaded and not _loading:
            _loading = True
            try:
                _fill()
                _loaded = True
            finally:
                _loading = False
    return _types


def _own_types() -> tuple[AnnotationType, ...]:
    from visiofirm.annotypes.builtin import BUILTIN_TYPES
    from visiofirm.annotypes.ocr import OCR_TYPES
    from visiofirm.annotypes.timeline import TIMELINE_TYPES

    return (*BUILTIN_TYPES, *OCR_TYPES, *TIMELINE_TYPES)


def _fill() -> None:
    for builtin in _own_types():
        if builtin.key not in _types:
            register_type(builtin)
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            loaded = ep.load()
            for found in loaded if isinstance(loaded, Iterable) else (loaded,):
                register_type(found)
        except Exception:  # a broken plugin must not stop the app
            logger.exception("Could not load annotation type %s", ep.name)


def get_type(key: str) -> AnnotationType:
    found = _load().get(key)
    if found is None:
        raise ValidationFailed("Unknown annotation type", type=key, known=sorted(_types))
    return found


def all_types() -> list[AnnotationType]:
    return list(_load().values())


def is_builtin(kind: AnnotationType) -> bool:
    """Whether it is VisioFirm's own, and not a plugin's."""
    return any(kind is own for own in _own_types())


def listed_task(types: Sequence[str]) -> int:
    """Which of a video's tasks the editor lists the classes of: the one drawn, else the first.

    Its events and segments are marked from the timeline, beside whatever is drawn.
    """
    return next((index for index, key in enumerate(types) if get_type(key).scope == "object"), 0)
