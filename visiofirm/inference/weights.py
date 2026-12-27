"""Model weight resolution.

Ultralytics already publishes the authoritative list of its release assets and
knows how to fetch them, so VisioFirm asks it rather than carrying a parallel
table of filenames and URLs. That table had grown to ninety hand-written
entries and had already drifted -- it predated YOLO26 and the YOLO11 OBB and
pose weights, and it pointed at the v8.3.0 release while ultralytics had moved
to v8.4.0.

Weights land in VisioFirm's own cache rather than the working directory, so a
project folder never accumulates stray ``.pt`` files.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from visiofirm.config import WEIGHTS_FOLDER
from visiofirm.errors import ModelUnavailable, NotInstalled, ValidationFailed
from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

logger = logging.getLogger(__name__)


def require_ultralytics() -> None:
    if not ultralytics_installed():
        raise NotInstalled(
            f"YOLO models need the Ultralytics extra: {ULTRALYTICS_HINT}", hint=ULTRALYTICS_HINT
        )


def known_models() -> set[str]:
    """Every weight ultralytics publishes, as filenames; none without the inference extra."""
    try:
        from ultralytics.utils.downloads import GITHUB_ASSETS_NAMES
    except ImportError:
        return set()

    return set(GITHUB_ASSETS_NAMES)


# A YOLO weight is its family and size, and what its head is made for: "yolo26n.pt", "yolo26n-seg.pt". The names of
# YOLOE and YOLO-NAS begin otherwise: the one is prompted, the other needs super-gradients, which is not installed.
_YOLO = re.compile(r"yolov?\d+[a-z0-9]*(?:-(.+))?\.pt")

# What follows the size, for each task. Only what is named here is offered: a head for something new, as "-ocr"
# was, is a model for none of these tasks until it is known to be one.
_HEADS: dict[str, frozenset[str]] = {
    "detect": frozenset({"", "oiv7", "objv1-150", "grayscale", "tinyu", "sppu"}),
    "segment": frozenset({"seg", "objv1-seg"}),
    "obb": frozenset({"obb", "text"}),  # "-text" finds regions of writing, as oriented boxes
    "classify": frozenset({"cls"}),
    "pose": frozenset({"pose", "pose-p6"}),
    "semantic": frozenset({"sem", "sem-ade20k"}),
}


def catalogue(task: str = "detect") -> list[str]:
    """Published weights for one task, newest family first.

    ``task`` is one of ``detect``, ``segment``, ``obb``, ``classify``,
    ``pose`` or ``semantic``; the suffix convention is ultralytics', not ours.
    """
    if task == "open_vocabulary":
        # Detectors prompted with class names rather than a fixed label set:
        # YOLO-World and YOLOE. (The YOLO26 ``-text`` heads are not among
        # them: they find regions of *text* in an image, as oriented boxes.)
        return sorted(
            (n for n in known_models() if n.endswith(".pt") and ("-world" in n or n.startswith("yoloe"))),
            key=_ordering,
        )

    heads = _HEADS[task]
    named = ((name, _YOLO.fullmatch(name)) for name in known_models())
    return sorted((name for name, parts in named if parts and (parts[1] or "") in heads), key=_ordering)


_SIZE_ORDER = {"n": 0, "s": 1, "m": 2, "l": 3, "x": 4}


def _ordering(name: str) -> tuple[int, int, int, str]:
    """Newest family first, then smallest-to-largest, plain weights before variants.

    The version and size have to be read positionally -- ``yolov5n6u`` carries
    two digits and only the first is the family.
    """
    match = re.match(r"yolo(?:v)?(\d+)([nsmlx])?", name)
    version = int(match.group(1)) if match else 0
    size = _SIZE_ORDER.get(match.group(2), 9) if match and match.group(2) else 9
    plain = 0 if name.count("-") <= 1 else 1
    return (-version, plain, size, name)


def get_or_download_model(model_name: str) -> str:
    """Resolve a weight to a local path, downloading a published one if needed.

    Accepts a path to a local ``.pt`` or the filename of any ultralytics
    release asset.
    """
    if not model_name or not str(model_name).strip():
        raise ValidationFailed("Model name or path is empty")

    name = str(model_name).strip().strip('"').strip("'")
    candidate = Path(name).expanduser()

    if candidate.is_file():
        return str(candidate.resolve())
    if candidate.is_absolute():
        raise ValidationFailed(f"{candidate.name} is not on this server at the path given", path=name)

    weights_dir = Path(WEIGHTS_FOLDER)
    weights_dir.mkdir(parents=True, exist_ok=True)
    cached = weights_dir / candidate.name
    if cached.is_file():
        return str(cached.resolve())

    if candidate.name not in known_models():
        raise ValidationFailed(
            f"{candidate.name} is no model known here: give a .pt file on this server, or a published YOLO weight",
            model=candidate.name,
            examples=catalogue("detect")[:5],
        )

    return str(fetch_asset(cached).resolve())


def fetch_asset(target: Path) -> Path:
    """The ultralytics release asset ``target``, downloaded if it is not there."""
    if target.is_file():
        return target
    from ultralytics.utils.downloads import attempt_download_asset

    failed = f"Could not download {target.name}: check the server's connection and disk space, then try again"
    logger.info("Downloading %s into %s", target.name, target.parent)
    try:
        fetched = Path(attempt_download_asset(target))
    except (OSError, MemoryError) as exc:  # MemoryError: a full disk
        raise ModelUnavailable(failed, model=target.name) from exc
    # It answers the path it was given, without raising, for an asset it cannot find.
    if not fetched.is_file():
        raise ModelUnavailable(failed, model=target.name)
    return fetched
