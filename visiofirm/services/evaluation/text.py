"""How well regions of text were found and read, in all and by language."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean

from visiofirm.annotypes.agreement import cer, wer
from visiofirm.domain import Annotation
from visiofirm.schemas.runs import OcrLanguageMetrics, OcrMetrics
from visiofirm.services.evaluation.matching import Overlaps
from visiofirm.services.evaluation.measures import Tally


@dataclass(frozen=True, slots=True)
class _Region:
    """How a final region was read; one that was not found has every character wrong."""

    language: str
    found: bool = False
    cer: float = 1.0
    wer: float = 1.0
    exact: bool = False


def measure_text(items: Sequence[Overlaps[Annotation]], threshold: float) -> OcrMetrics:
    regions = [region for at in items for region in _regions(at, threshold)]
    matched = sum(region.found for region in regions)
    detection = Tally(len(regions), sum(len(at.item.predicted) for at in items), matched)
    by_language: defaultdict[str, list[_Region]] = defaultdict(list)
    for region in regions:
        by_language[region.language].append(region)
    return OcrMetrics(
        detection_precision=detection.precision,
        detection_recall=detection.recall,
        detection_f1=detection.f1,
        matched=matched,
        cer=round(fmean(region.cer for region in regions), 4) if regions else None,
        wer=round(fmean(region.wer for region in regions), 4) if regions else None,
        languages=[_of_language(language, read) for language, read in sorted(by_language.items())],
    )


def _regions(at: Overlaps[Annotation], threshold: float) -> list[_Region]:
    predicted = {row: at.item.predicted[column] for row, column in at.pairs(threshold)}
    return [_read(final, predicted.get(row)) for row, final in enumerate(at.item.final)]


def _read(final: Annotation, predicted: Annotation | None) -> _Region:
    language = str(final.meta.get("language") or "en")
    if predicted is None:
        return _Region(language)
    said, read = final.text or "", predicted.text or ""
    return _Region(language, True, cer(said, read), wer(said, read), said.split() == read.split())


def _of_language(language: str, regions: Sequence[_Region]) -> OcrLanguageMetrics:
    characters, words = fmean(region.cer for region in regions), fmean(region.wer for region in regions)
    return OcrLanguageMetrics(
        language=language,
        ground_truth=len(regions),
        matched=sum(region.found for region in regions),
        cer=round(characters, 4),
        wer=round(words, 4),
        accuracy=round(sum(region.exact for region in regions) / len(regions), 4),
        char_accuracy=round(1.0 - characters, 4),
        word_accuracy=round(1.0 - words, 4),
    )
