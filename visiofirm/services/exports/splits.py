"""Which images are for training, which for validation and testing."""

from __future__ import annotations

import os
import random
from collections.abc import Mapping, Sequence

from visiofirm.errors import ValidationFailed

Splits = dict[str, list[str]]


SPLIT_SEED = 1234  # the same images always give the same splits, in the same order


def split_images(
    images: Sequence[str],
    split_choices: Sequence[str],
    split_ratios: Mapping[str, float],
    *,
    assigned: Mapping[str, str] | None = None,
) -> Splits:
    """Partition image paths into named splits by percentage.

    Images assigned a split in bulk (``assigned``: path -> split) keep it when
    that split is being exported; the rest are drawn by the ratios.
    """
    if not split_choices:
        return {"train": list(images)}

    try:
        selected = [split_ratios[name] for name in split_choices]
    except KeyError as exc:
        raise ValidationFailed("Split ratio missing for a requested split", split=str(exc)) from exc
    if sum(selected) != 100:
        raise ValidationFailed("Split ratios must sum to 100", ratios=split_ratios)

    images = sorted(images, key=lambda path: (os.path.basename(path), path))
    if assigned:
        fixed: dict[str, list[str]] = {name: [] for name in split_choices}
        extra: dict[str, list[str]] = {}
        free: list[str] = []
        for path in images:
            split = assigned.get(path)
            if split is None:
                free.append(path)
            elif split in fixed:
                fixed[split].append(path)
            else:
                extra.setdefault(split, []).append(path)
        if any(fixed.values()) or extra:
            if free:
                drawn = _by_ratios(free, split_choices, selected)
                for name in split_choices:
                    fixed[name].extend(drawn.get(name, []))
            return {**fixed, **extra}

    return _by_ratios(images, split_choices, selected)


def _by_ratios(images: Sequence[str], split_choices: Sequence[str], selected: Sequence[float]) -> Splits:
    shuffled = list(images)
    random.Random(SPLIT_SEED).shuffle(shuffled)

    boundaries, cumulative = [], 0.0
    for ratio in selected[:-1]:
        cumulative += ratio
        boundaries.append(int(len(shuffled) * cumulative / 100))

    indices = [0, *boundaries, len(shuffled)]
    return {name: shuffled[indices[i] : indices[i + 1]] for i, name in enumerate(split_choices)}
