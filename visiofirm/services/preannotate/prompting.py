"""What a model is asked for, and which of the project's classes its answers stand for."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from visiofirm.errors import ValidationFailed


@dataclass(frozen=True, slots=True)
class Prompting:
    """What to ask the detector for, and how to name what it returns."""

    prompts: list[str]
    to_class: dict[str, str]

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
    phrase is labelled with the project class it names (see ``_class_for``).
    Otherwise each wanted class is asked for by its ``prompt_map`` phrase,
    falling back to its own name.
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
