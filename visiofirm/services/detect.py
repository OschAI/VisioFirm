"""Detection on demand: one image, any prompt, nothing saved.

Pre-annotation runs over a project with its class list as the prompt. An agent
(or a person) tuning a prompt needs the opposite: try "person wearing a hard
hat" on five images, look, adjust, and only then run the batch. This module is
that loop, plus the scoping the batch run shares with it: which classes, which
prompt stands for each class, which images.

Loading Grounding DINO takes seconds, so the last processor is kept for a short
while after each call instead of being rebuilt per request.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PIL import Image

from visiofirm.annotypes import AnnotationType, get_type
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import PreannotateRequest

if TYPE_CHECKING:  # imports torch
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

KEEP_FOR = 180.0


@dataclass(frozen=True, slots=True)
class Prompting:
    """What to ask the detector for, and how to name what it returns."""

    prompts: list[str]
    to_class: dict[str, str]

    @property
    def caption(self) -> str:
        return ", ".join(self.prompts)

    def label_of(self, reported: str) -> str:
        key = reported.strip().lower()
        if key in self.to_class:
            return self.to_class[key]
        # The detector reports the caption span it matched, which can be a
        # fragment of the phrase or run two phrases together.
        for phrase, cls in self.to_class.items():
            if phrase in key or key in phrase:
                return cls
        return reported


def _class_for(phrase: str, classes: Sequence[str], prompt_map: dict[str, str] | None) -> str:
    """Name a free-text phrase after the project class it describes.

    An explicit ``prompt_map`` entry wins, then an exact class name, then the
    single class whose name appears as a word in the phrase ("red circle" ->
    "circle"). Anything else keeps the phrase, so nothing is silently renamed.
    """
    for cls, mapped in (prompt_map or {}).items():
        if mapped.strip().lower() == phrase.lower() or cls.lower() == phrase.lower():
            return cls
    lowered = {c.lower(): c for c in classes}
    if phrase.lower() in lowered:
        return lowered[phrase.lower()]
    words = set(re.findall(r"[\w-]+", phrase.lower()))
    hits = [c for c in classes if set(re.findall(r"[\w-]+", c.lower())) <= words]
    return hits[0] if len(hits) == 1 else phrase


def prompting(
    classes: Sequence[str],
    *,
    only: Sequence[str] | None = None,
    prompt_map: dict[str, str] | None = None,
    prompt: str | None = None,
) -> Prompting:
    """Build the detector prompt.

    ``prompt`` (free text; phrases separated by commas or " . ") wins, and each
    phrase is labelled with the project class it names (see ``_class_for``). Otherwise each wanted class is asked for by its
    ``prompt_map`` phrase, falling back to its own name.
    """
    if prompt:
        # Grounding DINO writes phrases as "a . b"; people write "a, b". Accept both.
        phrases = [p.strip() for p in re.split(r"\s*[.,;]\s+|\s*[,;]\s*|\s+\.\s*", prompt) if p.strip(" .")]
        phrases = [p.strip(" .") for p in phrases]
        if not phrases:
            raise ValidationFailed("Empty prompt")
        return Prompting(phrases, {p.lower(): _class_for(p, classes, prompt_map) for p in phrases})
    wanted = list(only) if only else list(classes)
    unknown = [c for c in wanted if c not in classes]
    if unknown:
        raise ValidationFailed("Not classes of this project", classes=unknown)
    if not wanted:
        raise ValidationFailed("Project has no classes to detect")
    prompt_map = prompt_map or {}
    stray = set(prompt_map) - set(classes)
    if stray:
        raise ValidationFailed("prompt_map names classes the project does not have", classes=sorted(stray))
    phrases = [prompt_map.get(c, c) for c in wanted]
    return Prompting(phrases, {prompt_map.get(c, c).lower(): c for c in wanted})


class _ProcessorCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: Hashable = None
        self._processor: ImageProcessor | None = None
        self._used = 0.0
        self._timer: threading.Timer | None = None

    def get(self, key: Hashable, factory: Callable[[], ImageProcessor]) -> ImageProcessor:
        with self._lock:
            if self._key != key:
                self._release_locked()
                self._processor = factory()
                self._key = key
            self._used = time.monotonic()
            self._arm_locked()
            return self._processor

    def _arm_locked(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(KEEP_FOR, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self) -> None:
        with self._lock:
            if time.monotonic() - self._used >= KEEP_FOR - 1:
                self._release_locked()

    def _release_locked(self) -> None:
        if self._processor is not None:
            self._processor.policy.release()
        self._processor, self._key = None, None

    def release(self) -> None:
        with self._lock:
            self._release_locked()
            if self._timer is not None:
                self._timer.cancel()


PROCESSORS = _ProcessorCache()


def detect(
    path: str,
    kind: AnnotationType,
    plan: Prompting,
    *,
    mode: str = "zero-shot",
    model: str = "tiny",
    box_threshold: float = 0.25,
    device: str = "auto",
    segmenter: str = "auto",
) -> list[Annotation]:
    """Run the detector on one image and return proposals, labelled by class."""
    from visiofirm.services.preannotate import processor_kwargs, processor_mode, to_annotations
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

    request = PreannotateRequest(
        mode=mode, model=model, device=device, box_threshold=box_threshold, segmenter=segmenter
    )
    mode_name = processor_mode(kind)
    kwargs = processor_kwargs(request, kind)
    processor = PROCESSORS.get(
        (tuple(sorted(kwargs.items())), device, segmenter, box_threshold),
        lambda: ImageProcessor(device=device, box_threshold=box_threshold, segmenter=segmenter, **kwargs),
    )
    with Image.open(path) as handle:
        picture = handle.convert("RGB")
    results = processor.process_image(
        image=picture, classes_str=plan.caption, mode=mode_name, box_threshold=box_threshold
    )
    results["labels"] = [plan.label_of(str(label)) for label in results.get("labels", [])]
    origin = (
        f"model:{kwargs.get('model_type')}:{model}"
        if kwargs.get("model_type") == "yolo"
        else f"model:{kwargs['model_type']}"
    )
    # A 3D task is asked for boxes here: lifting them needs the depth map, which a preview skips.
    found = to_annotations(results, kind if kind.kind is not AnnotationKind.BOX3D else get_type("box"))
    return [replace(a, origin=origin) for a in found]
