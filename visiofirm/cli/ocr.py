"""Text on images."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report_job
from visiofirm.cli.arguments import Commands, UsedWrongly, common, waits
from visiofirm.cli.server import handle


def _region(text: str | None) -> list[float] | None:
    """``x,y,w,h`` as numbers."""
    if not text:
        return None
    try:
        x, y, width, height = map(float, text.split(","))
    except ValueError as exc:
        raise UsedWrongly("Write --region as x,y,w,h: four numbers, in pixels", got=text) from exc
    return [x, y, width, height]


def ocr(args: argparse.Namespace) -> int:
    """Read an image's text, search the project's transcriptions, or OCR every pending image."""
    project = handle(args)
    if args.search:
        found = project.search_text(args.search, limit=args.limit, task=args.task)
        if args.json:
            print_json(found)
            return 0
        console.table(
            ["Image", "Annotation", "Label", "Text"],
            [[m.image, m.annotation_id, m.label, m.text] for m in found.matches],
        )
        console.info(f"{found.total} match(es)")
        return 0
    languages = args.language or None
    if args.preannotate:
        job = project.ocr(
            engine=args.engine, languages=languages, granularity=args.granularity, task=args.task
        )
        return report_job(
            job,
            args,
            "OCR",
            lambda counts: (
                f"Read {counts.get('processed', 0)} image(s); "
                f"{counts.get('predictions', 0)} text region(s) stored"
            ),
        )
    if not args.image:
        raise UsedWrongly("Give an image to read, --search TEXT, or --preannotate")
    read = project.read_text(
        args.image,
        region=_region(args.region),
        engine=args.engine,
        languages=languages,
        granularity=args.granularity,
        task=args.task,
    )
    if args.json:
        print_json(read)
        return 0
    print(read.text)
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("ocr", help="Read text on an image, search transcriptions, or OCR pending images.")
    common(p)
    p.add_argument("image", nargs="?", help="Image filename to read; omit with --search or --preannotate.")
    p.add_argument("--search", metavar="TEXT", help="Search the project's transcriptions.")
    p.add_argument("--preannotate", action="store_true", help="Read every pending image, as suggestions.")
    p.add_argument("--engine", choices=["auto", "rapidocr", "doctr", "tesseract"], default="auto")
    p.add_argument("--language", action="append", metavar="CODE", help="BCP-47 code, e.g. en; repeatable.")
    p.add_argument("--granularity", choices=["word", "line", "block"], default="line")
    p.add_argument("--region", metavar="x,y,w,h", help="Read only this box, in pixels.")
    p.add_argument("--task", help="Only this OCR task.")
    p.add_argument("--limit", type=int, default=200, help="--search: at most this many matches.")
    waits(p, no_wait="--preannotate: return at once.", as_json=None)
    p.set_defaults(run=ocr)
