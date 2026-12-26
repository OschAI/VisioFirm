"""What each key of a filter rule finds, with each operator it takes, among the images of test_filter_operators."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm.schemas.filters import FilterOp

ALL = [0, 1, 2, 3]
FIELDS: dict[str, dict[str, JsonValue]] = {
    "notes": {"type": "text"},
    "mood": {"type": "choice", "options": ["good", "good, x", "bad"]},
    "people": {"type": "number"},
    "seen": {"type": "date"},
    "marks": {"type": "multi", "options": ["blur", "glare"], "group": "Tags"},
    "night": {"type": "bool"},
}
ANSWERS: list[dict[str, JsonValue]] = [
    {"notes": "a", "mood": "good", "people": 3, "seen": "2026-01-05", "marks": ["blur"], "night": True},
    {"notes": "b", "mood": "good, x", "people": 5, "seen": "2026-01-10", "marks": ["blur", "glare"]}
    | {"night": False},
]

Expected = dict[FilterOp, list[tuple[JsonValue, list[int]]]]
HAS_ONE: Expected = {"exists": [(None, [0, 1]), (True, [0, 1]), (False, [2, 3])]}


def _named(first: JsonValue, second: JsonValue) -> Expected:
    """For a key where ``first`` is found on image 0 alone and ``second`` on image 1 alone."""
    return {
        "eq": [(first, [0]), ([first, second], [0, 1])],
        "ne": [(first, [1, 2, 3]), ([first, second], [2, 3])],
        "in": [([first, second], [0, 1]), ([second], [1]), (first, [0])],
        "not_in": [([first, second], [2, 3]), ([second], [0, 2, 3])],
        "has": [(second, [1])],
    }


def _numbers(low: float, high: float) -> Expected:
    """For a number that is ``low`` on image 0, ``high`` on image 1. The others have none."""
    return {
        "eq": [(low, [0])],
        "ne": [(low, [1, 2, 3])],
        "in": [([low, high], [0, 1]), ([high], [1])],
        "not_in": [([low], [1, 2, 3]), ([low, high], [2, 3])],
        "gte": [(low, [0, 1]), (high, [1])],
        "gt": [(low, [1])],
        "lte": [(low, [0])],
        "lt": [(high, [0])],
        "between": [([low, high], [0, 1]), ({"from": low, "to": low}, [0])],
    }


# Of a count, which is 0 on images 2 and 3, and 1 and 2 on the others.
FROM_NONE: Expected = {"lte": [(1, [0, 2, 3])], "lt": [(2, [0, 2, 3])]}

# Images 0 and 1 are answered and annotated, 2 has predictions alone, 3 has nothing.
ANA, BEN = "ops-ana", "ops-ben"
CASES: dict[str, tuple[dict[str, JsonValue], Expected]] = {
    "class": (
        {"key": "class"},
        {
            "eq": [("car", [0, 1]), ("bus", [1])],
            "ne": [("car", [2, 3]), ("bus", [0, 2, 3])],
            "in": [(["bus", "van"], [0, 1, 2])],
            "not_in": [(["bus"], [0, 2, 3]), (["car", "bus"], [2, 3])],
            "has": [("bus", [1])],
            "exists": [(None, [0, 1, 2]), (False, [3])],
        },
    ),
    "attribute": (
        {"key": "attribute", "name": "colour"},
        {**_named("red", "blue"), "eq": [("red", [0])], "ne": [("red", [1, 2, 3])], **HAS_ONE},
    ),
    "tag": (
        {"key": "tag"},
        {
            "eq": [("blur", [0, 1]), ("glare", [1])],
            "ne": [("glare", [0, 2, 3]), (["blur", "glare"], [2, 3])],
            "in": [(["blur", "glare"], [0, 1]), (["glare"], [1])],
            "not_in": [(["glare"], [0, 2, 3])],
            "has": [("glare", [1])],
            "contains": [("glare", [1])],
            **HAS_ONE,
        },
    ),
    "annotator": ({"key": "annotator"}, _named(ANA, BEN)),
    "reviewer": (
        {"key": "reviewer"},
        {
            "eq": [(ANA, [1]), (BEN, [])],
            "ne": [(ANA, [0, 2, 3]), (BEN, ALL)],
            "in": [([ANA, BEN], [1])],
            "not_in": [([ANA], [0, 2, 3]), ([BEN], ALL)],
            "has": [(ANA, [1])],
            "exists": [(None, [1]), (False, [0, 2, 3])],
        },
    ),
    "status": (
        {"key": "status"},
        {
            "eq": [("done", [0, 1]), ("pre_annotated", [2])],
            "ne": [("done", [2, 3])],
            "in": [(["done", "unannotated"], [0, 1, 3])],
            "not_in": [(["done", "unannotated"], [2])],
            "has": [("unannotated", [3])],
        },
    ),
    "stage": ({"key": "stage"}, {**_named("submitted", "done"), "exists": [(None, ALL), (False, [])]}),
    "split": ({"key": "split"}, {**_named("train", "val"), **HAS_ONE}),
    "track": ({"key": "track"}, {**_named("lorry", "tram"), **HAS_ONE}),
    "origin": (
        {"key": "origin"},
        {
            "eq": [("model:a", [0]), ("model:*", [0, 1, 2])],
            "ne": [("model:a", [1, 2, 3])],
            "in": [(["model:a", "model:b"], [0, 1, 2])],
            "not_in": [(["model:b"], [0, 3])],
            "has": [("model:b", [1, 2])],
            "contains": [("del:a", [0])],
            "exists": [(None, [0, 1, 2]), (False, [3])],
        },
    ),
    # An image's id is given by its position.
    "id": (
        {"key": "id"},
        {
            "eq": [(1, [1])],
            "ne": [(1, [0, 2, 3])],
            "in": [([0, 3], [0, 3])],
            "not_in": [([0, 3], [1, 2])],
            "gte": [(1, [1, 2, 3])],
            "gt": [(1, [2, 3])],
            "lte": [(1, [0, 1])],
            "lt": [(1, [0])],
            "between": [([1, 2], [1, 2])],
        },
    ),
    "size": (
        {"key": "size", "dimension": "width"},
        {
            "eq": [(20, [1])],
            "ne": [(20, [0, 2, 3])],
            "in": [([10, 40], [0, 3])],
            "not_in": [([10, 40], [1, 2])],
            "gte": [(20, [1, 2, 3])],
            "gt": [(20, [2, 3])],
            "lte": [(20, [0, 1])],
            "lt": [(20, [0])],
            "between": [([20, 30], [1, 2])],
        },
    ),
    # 0.5 on image 0, 0.9 on 1, both on 2: "not" is that no prediction has it.
    "confidence": (
        {"key": "confidence"},
        {
            "eq": [(0.5, [0, 2])],
            "ne": [(0.5, [1, 3]), (0.7, ALL)],
            "in": [([0.5], [0, 2]), ([0.5, 0.9], [0, 1, 2])],
            "not_in": [([0.5], [1, 3]), ([0.9], [0, 3]), ([0.5, 0.9], [3])],
            "gte": [(0.9, [1, 2])],
            "gt": [(0.5, [1, 2])],
            "lte": [(0.5, [0, 2])],
            "lt": [(0.9, [0, 2])],
            "between": [([0.6, 1], [1, 2])],
            "exists": [(None, [0, 1, 2]), (False, [3])],
        },
    ),
    "agreement": ({"key": "agreement"}, {**_numbers(0.5, 0.75), **HAS_ONE}),
    "comments": ({"key": "comments"}, {**_numbers(1, 2), **FROM_NONE, **HAS_ONE}),
    "objects": ({"key": "objects"}, {**_numbers(1, 2), **FROM_NONE, **HAS_ONE}),
    "predictions": (
        {"key": "predictions"},
        {
            "eq": [(1, [0, 1])],
            "ne": [(1, [2, 3])],
            "in": [([0, 2], [2, 3])],
            "not_in": [([0, 2], [0, 1])],
            "gte": [(1, [0, 1, 2])],
            "gt": [(1, [2])],
            "lte": [(1, [0, 1, 3])],
            "lt": [(1, [3])],
            "between": [([1, 2], [0, 1, 2])],
            "exists": [(None, [0, 1, 2]), (False, [3])],
        },
    ),
    "updated": (
        {"key": "updated"},
        {
            "gte": [("2026-01-10", [1])],
            "gt": [("2026-01-05", [1])],
            "lte": [("2026-01-05", [0])],
            "lt": [("2026-01-10", [0])],
            "between": [(["2026-01-05", "2026-01-10"], [0, 1])],
            **HAS_ONE,
        },
    ),
    "text": (
        {"key": "text"},
        {
            "eq": [("stop", [1])],
            "ne": [("stop", [0, 2, 3])],
            "contains": [("stop", [0, 1])],
            **HAS_ONE,
        },
    ),
    "filename": (
        {"key": "filename"},
        {
            "eq": [("i1.png", [1])],
            "ne": [("i1.png", [0, 2, 3])],
            "in": [(["i0.png", "i1.png"], [0, 1])],
            "not_in": [(["i0.png", "i1.png"], [2, 3])],
            "contains": [("I1", [1])],
            "exists": [(None, ALL), (False, [])],
        },
    ),
    # Image 1 has a flag that is resolved.
    "flagged": (
        {"key": "flagged"},
        {
            "eq": [(None, [0]), (True, [0]), (False, [1, 2, 3])],
            "ne": [(True, [1, 2, 3]), (False, [0])],
            "exists": [(None, [0]), (False, [1, 2, 3])],
        },
    ),
    "similarity": ({"key": "similarity", "image": "i0.png"}, {"eq": [(None, [2])]}),
    "meta": (
        {"key": "meta", "name": "level"},
        {**_numbers(1, 2), "between": [([1, 1], [0])], "contains": [("2", [1])], **HAS_ONE},
    ),
    "field": (
        {"key": "field", "name": "notes"},
        {
            **_named("a", "b"),
            "eq": [("a", [0])],
            "ne": [("a", [1, 2, 3])],
            "gte": [("b", [1])],
            "gt": [("a", [1])],
            "lte": [("a", [0])],
            "lt": [("b", [0])],
            "between": [(["a", "b"], [0, 1])],
            "contains": [("B", [1])],
            **HAS_ONE,
        },
    ),
    "col": (
        {"key": "col", "column": "mood"},
        {
            "eq": [("good, x", [1]), ("good", [0]), (["good", "good, x"], [0, 1])],
            "ne": [("good, x", [0, 2, 3]), (["good", "bad"], [1, 2, 3]), (["good", "good, x"], [2, 3])],
            "in": [(["good, x"], [1]), (["good", "bad"], [0]), ("good, x", [1])],
            "contains": [("X", [1]), ("good, x", [1])],
            "has": [("x", [1])],
            **HAS_ONE,
        },
    ),
}
# ``field`` and ``col`` compare by the type of the field.
BY_TYPE: dict[str, Expected] = {
    "people": {**_numbers(3, 5), "has": [(5, [1])], **HAS_ONE},
    "seen": {
        **_numbers(0, 0),
        "eq": [("2026-01-05", [0])],
        "ne": [("2026-01-05", [1, 2, 3])],
        "in": [(["2026-01-05", "2026-01-10"], [0, 1])],
        "not_in": [(["2026-01-10"], [0, 2, 3])],
        "gte": [("2026-01-05", [0, 1])],
        "gt": [("2026-01-05", [1])],
        "lte": [("2026-01-05", [0])],
        "lt": [("2026-01-10", [0])],
        "between": [(["2026-01-06", "2026-01-10"], [1])],
        "contains": [("-10", [1])],
        "has": [("2026-01-10", [1])],
        **HAS_ONE,
    },
    "marks": {**CASES["tag"][1], "ne": [("glare", [0, 2, 3])]},
    "night": {
        "eq": [(True, [0]), (False, [1])],
        "ne": [(True, [1, 2, 3])],
        "has": [(True, [0])],
        **HAS_ONE,
    },
}
