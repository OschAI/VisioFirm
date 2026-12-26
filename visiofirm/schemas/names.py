"""How a class may be called, for every contract that takes a name of one."""

from __future__ import annotations

from typing import Annotated

from pydantic import BeforeValidator, Field, StringConstraints

from visiofirm.schema.class_names import LONGEST, fault_of


def _fit(name: object) -> object:
    """Said here, with the name: a list of classes would only tell the place of the one that does not fit."""
    if isinstance(name, str) and (fault := fault_of(name.strip())):
        raise ValueError(fault)
    return name


# What a class is to be called: a new one, or one that gets another name.
ClassName = Annotated[
    str,
    BeforeValidator(_fit),
    StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST),
]

# The class of an object. What is stored since an earlier version may be longer, and a page sends it back with the
# rest of the image: so the length is no limit of the contract, and `annotation_checks` knows what is there already.
ClassLabel = Annotated[
    str,
    Field(
        description=f"The class. One that no class can have, as it is longer than {LONGEST} characters or only "
        "dots, is refused (422) unless the project or the image has it already."
    ),
]
