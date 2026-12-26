"""Detection on demand: one image, any prompt, nothing saved.

Pre-annotation runs over a project with its class list as the prompt. An agent
(or a person) tuning a prompt needs the opposite: try "person wearing a hard
hat" on five images, look, adjust, and only then run the batch.
"""

from __future__ import annotations

import logging
from dataclasses import replace

from visiofirm.annotypes import AnnotationType, get_type
from visiofirm.core.pictures import read_rgb
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.inference.loaded import KEEP_FOR
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services.preannotate.choosing import choose, looking
from visiofirm.services.preannotate.prompting import Prompting

logger = logging.getLogger(__name__)


def detect(path: str, kind: AnnotationType, plan: Prompting, request: PreannotateRequest) -> list[Annotation]:
    """Run the model on one image and return proposals, labelled by class."""
    # A 3D task is asked for boxes here: lifting them needs the depth map, which a preview skips.
    asked = kind if kind.kind is not AnnotationKind.BOX3D else get_type("box")
    choice = choose(request, asked)
    picture = read_rgb(path)
    with looking(choice, request, asked, plan, lambda _path, _one: None, keep=KEEP_FOR) as look:
        found, left_out = look(picture, path)
    if left_out:
        logger.warning("Left out %d objects whose score is no number from 0 to 1", left_out)
    return [replace(a, origin=choice.origin) for a in found]
