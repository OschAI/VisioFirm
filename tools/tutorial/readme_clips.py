"""Cut the README's animated clips out of the tutorial recordings.

Each clip is one or more spans of a docs/videos/<name>.webm, sped up, with that
span's captions burned in, encoded as an animated WebP: it plays inline on
GitHub and PyPI, which a <video> in a README does not, at a fraction of a GIF's
size.

    python tools/tutorial/readme_clips.py            # writes docs/media/*.webp
    python tools/tutorial/readme_clips.py overview   # just the named clips

Needs ffmpeg built with libass and libwebp.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VIDEOS = ROOT / "docs" / "videos"
OUT = ROOT / "docs" / "media"
WIDTH = 960
FPS = 15
STYLE = (
    "FontName=DejaVu Sans,FontSize=15,Bold=0,PrimaryColour=&H00F3EEE9,"
    "BackColour=&H33100B08,BorderStyle=4,Outline=6,Shadow=0,MarginV=18"
)


@dataclass(frozen=True)
class Span:
    video: str
    start: float
    end: float
    speed: float = 1.75


CLIPS: dict[str, list[Span]] = {
    "overview": [
        Span("annotate", 29.8, 44.0, 2.4),
        Span("assist", 38.4, 51.5, 2.4),
        Span("segment", 24.2, 40.0, 2.4),
        Span("threeD", 36.7, 58.5, 2.4),
    ],
    "pre-annotation": [Span("assist", 14.5, 71.8)],
    "one-click": [Span("segment", 13.0, 46.9, 1.5)],
    "three-d": [Span("threeD", 18.4, 87.0, 2.0)],
    "three-d-scenes": [Span("scenes", 59.5, 96.0, 1.4)],
    "semantic-segmentation": [Span("semantic", 29.1, 51.9, 1.4)],
    "tracking": [Span("video", 40.8, 83.4, 2.5)],
}


def _seconds(stamp: str) -> float:
    total = 0.0
    for part in stamp.split(":"):
        total = total * 60 + float(part)
    return total


def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def _captions(span: Span) -> str:
    """The span's cues as SRT, shifted to start at zero and clipped to the span."""
    vtt = (VIDEOS / f"{span.video}.vtt").read_text().replace("\r", "")
    cues = []
    for block in re.split(r"\n\n+", vtt):
        lines = block.split("\n")
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        start, end = (_seconds(s.strip().split(" ")[0]) for s in lines[timing].split("-->"))
        start, end = max(start, span.start), min(end, span.end)
        if end - start < 0.3:
            continue
        text = "\n".join(lines[timing + 1 :]).replace("&nbsp;", " ").strip()
        cues.append(
            f"{len(cues) + 1}\n{_srt_time(start - span.start)} --> {_srt_time(end - span.start)}\n{text}\n"
        )
    return "\n".join(cues)


def _piece(span: Span, srt: Path, out: Path) -> None:
    """One span: trimmed, captioned at its own pace, then sped up and scaled."""
    filters = (
        f"subtitles={srt}:force_style='{STYLE}',"
        f"setpts=PTS/{span.speed},fps={FPS},scale={WIDTH}:-2:flags=lanczos"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-ss",
            str(span.start),
            "-to",
            str(span.end),
            "-i",
            str(VIDEOS / f"{span.video}.webm"),
            "-vf",
            filters,
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            "10",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv444p",
            str(out),
        ],
        check=True,
    )


def build(name: str, spans: list[Span], work: Path) -> Path:
    pieces = []
    for index, span in enumerate(spans):
        srt = work / f"{name}-{index}.srt"
        srt.write_text(_captions(span))
        pieces.append(work / f"{name}-{index}.mp4")
        _piece(span, srt, pieces[-1])
    listing = work / f"{name}.txt"
    listing.write_text("".join(f"file '{piece}'\n" for piece in pieces))
    target = OUT / f"{name}.webp"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c:v",
            "libwebp_anim",
            "-lossless",
            "0",
            "-quality",
            "72",
            "-compression_level",
            "6",
            "-loop",
            "0",
            "-an",
            str(target),
        ],
        check=True,
    )
    return target


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name in sys.argv[1:] or CLIPS:
            target = build(name, CLIPS[name], Path(tmp))
            print(f"{target.relative_to(ROOT)}  {target.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
