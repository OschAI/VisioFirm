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
from visiofirm.errors import InferenceFailed, ValidationFailed

logger = logging.getLogger(__name__)


def known_models() -> set[str]:
    """Every weight ultralytics publishes, as filenames; none without the inference extra."""
    try:
        from ultralytics.utils.downloads import GITHUB_ASSETS_NAMES
    except ImportError:
        return set()

    return set(GITHUB_ASSETS_NAMES)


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

    suffix = {
        "detect": "",
        "segment": "-seg",
        "obb": "-obb",
        "classify": "-cls",
        "pose": "-pose",
        "semantic": "-sem",
    }[task]

    names = []
    for name in known_models():
        if not name.endswith(".pt") or not name.startswith("yolo"):
            continue
        stem = name[: -len(".pt")]
        # Semantic-segmentation heads (``yolo26n-sem-ade20k``) label every
        # pixel with a scene class: offered to semantic projects only.
        if ("-sem" in stem) != (task == "semantic"):
            continue
        # Open-vocabulary weights have their own list: they are prompted with
        # the project's class names, the fixed-class ones here are not.
        if "-world" in stem or stem.startswith("yoloe"):
            continue
        # YOLO-NAS needs super-gradients, which VisioFirm does not install:
        # offered, it failed every run.
        if stem.startswith("yolo_nas"):
            continue
        if task == "semantic":
            names.append(name)
        elif suffix:
            # The YOLO26 text-region detectors are oriented-box models.
            if stem.endswith(suffix) or (task == "obb" and stem.endswith("-text")):
                names.append(name)
        elif not any(
            stem.endswith(s)
            for s in ("-seg", "-obb", "-cls", "-pose", "-depth", "-text", "-distill", "-reid", "-seg-pf")
        ):
            names.append(name)

    return sorted(names, key=_ordering)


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
        raise ValidationFailed("Model file not found", path=str(candidate))

    weights_dir = Path(WEIGHTS_FOLDER)
    weights_dir.mkdir(parents=True, exist_ok=True)
    cached = weights_dir / candidate.name
    if cached.is_file():
        return str(cached.resolve())

    if candidate.name not in known_models():
        raise ValidationFailed(
            "Unknown model. Use a local .pt path or a published ultralytics weight.",
            model=candidate.name,
            examples=catalogue("detect")[:5],
        )

    return str(fetch_asset(cached).resolve())


def fetch_asset(target: Path) -> Path:
    """The ultralytics release asset ``target``, downloaded if it is not there."""
    if target.is_file():
        return target
    from ultralytics.utils.downloads import attempt_download_asset

    failed = "Could not download the model: check the server's connection and disk space, then try again"
    logger.info("Downloading %s into %s", target.name, target.parent)
    try:
        fetched = Path(attempt_download_asset(target))
    except (OSError, MemoryError) as exc:  # MemoryError: a full disk
        raise InferenceFailed(failed, model=target.name, cause=str(exc)) from exc
    # It answers the path it was given, without raising, for an asset it cannot find.
    if not fetched.is_file():
        raise InferenceFailed(failed, model=target.name)
    return fetched
