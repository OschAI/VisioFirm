"""One class under the names datasets and models give it.

COCO and Pascal VOC name some of the same classes differently, and a model
trained on COCO answers with either: RT-DETR says "motorbike" and "sofa" where
COCO's own files say "motorcycle" and "couch".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence

# Each group is one class. Names that differ only by spaces, case or
# punctuation ("dining table", "diningtable") are one spelling already.
_SAME_CLASS = (
    ("motorcycle", "motorbike"),
    ("airplane", "aeroplane"),
    ("couch", "sofa"),
    ("tv", "tv monitor", "television"),
    ("cell phone", "mobile phone"),
    ("hair drier", "hair dryer"),
    ("donut", "doughnut"),
)

# VOC writes these as one word.
_WORDS = {"diningtable": "dining table", "pottedplant": "potted plant", "tvmonitor": "tv monitor"}

Guess = Callable[[str, Sequence[str]], str | None]


def _spelling(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.casefold())


_GROUP = {_spelling(name): index for index, names in enumerate(_SAME_CLASS) for name in names}


def same_name(name: str, classes: Sequence[str]) -> str | None:
    """The class called ``name``: the very same first, then whatever its case, spaces and punctuation."""
    for form in (str.strip, lambda text: text.strip().casefold(), _spelling):
        wanted = form(name)
        found = next((c for c in classes if wanted and form(c) == wanted), None)
        if found is not None:
            return found
    return None


def synonym(name: str, classes: Sequence[str]) -> str | None:
    """The class COCO or VOC calls ``name``."""
    group = _GROUP.get(_spelling(name))
    return None if group is None else next((c for c in classes if _GROUP.get(_spelling(c)) == group), None)


def assign(names: Iterable[str], classes: Sequence[str], guesses: Sequence[Guess]) -> dict[str, str]:
    """The class each of ``names`` stands for; those that stand for none are left out.

    A class goes to the name that is its own. ``guesses`` are tried in turn for
    the other names, and never give a class that another name already has: two
    classes of the source would become one without anybody being told.
    """
    names = list(dict.fromkeys(names))
    found = {name: label for name in names if (label := same_name(name, classes)) is not None}
    taken = set(found.values())
    for guess in guesses:
        for name in names:
            if name in found or (label := guess(name, classes)) is None or label in taken:
                continue
            found[name] = label
            taken.add(label)
    return found


def model_classes(names: Iterable[str], requested: Sequence[str]) -> dict[str, str]:
    """Which requested class each of a model's classes answers for; the others are left out.

    Besides synonyms, a name that says more or less than the model's is taken
    by its whole words ("table" for "dining table", "delivery truck" for
    "truck") when it can mean one class only. With "dog" asked for, a "hot dog"
    is nothing: "dog" is a class of the model's own.
    """
    names = list(names)
    found = assign(names, requested, (synonym,))
    taken = set(found.values())
    for same in (_plural, _part):
        pairs = [
            (name, label)
            for name in names
            for label in requested
            if name not in found and label not in taken and same(_words(name), _words(label))
        ]
        for name, label in pairs:
            if sum(name == n or label == l for n, l in pairs) == 1:
                found[name] = label
                taken.add(label)
    return found


def _words(name: str) -> list[str]:
    """The name's words, without the endings that tell "bus" from "buses" and "horse" from "horses"."""
    words = re.findall(r"[^\W_]+", _WORDS.get(_spelling(name), name.casefold()))
    return [re.sub(r"(?<=\w\w[^\Ws])s$", "", word).removesuffix("e") for word in words]


def _plural(a: list[str], b: list[str]) -> bool:
    return bool(a) and a == b


def _part(a: list[str], b: list[str]) -> bool:
    return bool(a) and bool(b) and (set(a) <= set(b) or set(b) <= set(a))
