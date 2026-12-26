"""Reading a project's pictures with an OCR engine; what is read is stored as text regions."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image
from pydantic import JsonValue, ValidationError

from visiofirm import events
from visiofirm.annotypes.ocr import default_meta
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.inference.ocr.engines import borrow_engine
from visiofirm.inference.ocr.reading import TextBox, read_text, reading_order
from visiofirm.schemas.annotations import Granularity, TextMeta
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services.jobs import JobHandle
from visiofirm.services.preannotate.running import Run, Tally, targets_of
from visiofirm.services.scenes.support import require_photographs
from visiofirm.services.scores import usable_texts

# An engine reads text; entity classes are a person's call.
LABEL = "text"


@dataclass(frozen=True, slots=True)
class Reading:
    """How pictures are read, and what is said of a text that nobody looked at yet."""

    languages: Sequence[str]
    granularity: Granularity
    usual: TextMeta

    @classmethod
    def of(
        cls, repo: ProjectRepository, languages: Sequence[str] | None, granularity: Granularity
    ) -> Reading:
        """As asked, in the task's own language when none is named."""
        defaults = default_meta(repo.tasks.current().config)
        language = languages[0] if languages else str(defaults.get("language", "en"))
        try:
            usual = TextMeta.model_validate({**defaults, "language": language, "granularity": granularity})
        except ValidationError as exc:
            raise ValidationFailed("Not a valid BCP-47 language code", language=language) from exc
        return cls(languages or [language], granularity, usual)

    def meta(self, box: TextBox) -> TextMeta:
        return self.usual.model_copy(update={"confidence": round(box.confidence, 4)})

    def annotation(self, box: TextBox, order: int, origin: str) -> Annotation | None:
        """A turned box keeps its four corners as a polygon; a level one is a plain box."""
        try:
            shape = BBox(*box.box)
        except ValidationFailed:
            return None
        polygon = _corners(box)
        return Annotation(
            label=LABEL,
            kind=AnnotationKind.RECT if polygon is None else AnnotationKind.POLYGON,
            box=shape if polygon is None else None,
            polygon=polygon,
            text=box.text,
            reading_order=order,
            text_meta=json.dumps(self.meta(box).model_dump(mode="json"), sort_keys=True),
            confidence=max(0.0, min(1.0, box.confidence)),
            origin=origin,
        )


def _corners(box: TextBox) -> Polygon | None:
    if abs(box.rotation) < 0.5 or len(box.polygon) < 6:
        return None
    try:
        return Polygon.from_flat(box.polygon).enclosing(LABEL)
    except ValidationFailed:
        return None


def run_ocr(repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle) -> dict[str, JsonValue]:
    """Recognise every pending (or named) image and store text regions as predictions."""
    require_photographs(repo)
    reading = Reading.of(repo, request.languages, request.granularity)
    targets = targets_of(repo, request)
    if not targets:
        return Tally().report()
    with borrow_engine(request.engine) as engine:
        name = engine.name
        origin = f"model:{name}"

        def look(image: Image.Image, _path: str) -> tuple[list[Annotation], int]:
            read = read_text(engine, image, languages=reading.languages, granularity=reading.granularity)
            texts, lost = usable_texts(read)
            made = (
                reading.annotation(box, order, origin)
                for order, box in enumerate(reading_order(texts), start=1)
            )
            return [annotation for annotation in made if annotation is not None], lost

        run = Run.start(repo, request, origin, name, targets)
        tally = run.over(targets, look, handle)
    events.emit(
        "ocr.completed",
        project_id=repo.project_id,
        run_id=run.run_id,
        engine=name,
        processed=tally.processed,
        skipped=len(tally.skipped.names),
        predictions=tally.stored,
    )
    return tally.report()
