"""Cut the README's animated clips out of the films.

    python tools/tutorial/readme_clips.py <films>            # writes docs/media/*.webp
    python tools/tutorial/readme_clips.py <films> overview   # just the named clips

``<films>`` is a folder that ``record.mjs`` filled. A clip is one or more spans of a
film, sped up, with its captions drawn in, as an animated WebP: it plays inline on
GitHub and PyPI, which a <video> in a README does not, at a fraction of a GIF's size.
Needs ffmpeg and Pillow.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont
from trim_idle import seconds

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "media"
WIDTH, HEIGHT = 800, 450
FPS = 10
QUALITY = 55
FONT = ImageFont.load_default(17)


@dataclass(frozen=True)
class Span:
    """Seconds of one film."""

    film: str
    start: float
    end: float
    speed: float = 1.5


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


CLIPS: dict[str, list[Span]] = {
    "overview": [
        Span("annotate", 9.8, 21.4, 2.0),
        Span("assist", 17.6, 28.0, 2.0),
        Span("segment", 10.2, 17.9),
        Span("threeD", 6.8, 23.1, 2.0),
    ],
    "pre-annotation": [Span("assist", 2.2, 50.3, 2.0)],
    "one-click": [Span("segment", 6.2, 21.8)],
    "three-d": [Span("threeD", 2.2, 28.4)],
    "three-d-scenes": [Span("scenes", 2.2, 32.9, 1.75)],
    "semantic-segmentation": [Span("semantic", 15.0, 50.4, 2.0)],
    "tracking": [Span("video", 8.9, 44.0, 2.0)],
}


def _cues(captions: Path) -> list[Cue]:
    cues = []
    for block in re.split(r"\n\n+", captions.read_text().replace("\r", "")):
        lines = block.split("\n")
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        start, end = (seconds(part.strip().split(" ")[0]) for part in lines[timing].split("-->"))
        text = re.sub(r"<[^>]+>", "", " ".join(lines[timing + 1 :]))
        cues.append(Cue(start, end, text.replace("&nbsp;", " ").strip()))
    return cues


def _caption(frame: Image.Image, text: str) -> None:
    """The caption at the bottom, on a dark plate."""
    draw = ImageDraw.Draw(frame, "RGBA")
    middle, bottom = WIDTH // 2, HEIGHT - 20
    left, top, right, low = draw.textbbox((middle, bottom), text, font=FONT, anchor="mb")
    draw.rounded_rectangle((left - 12, top - 8, right + 12, low + 8), 6, fill=(8, 11, 16, 225))
    draw.text((middle, bottom), text, font=FONT, anchor="mb", fill=(233, 238, 243))


def _frames(films: Path, span: Span) -> Iterator[Image.Image]:
    cues = _cues(films / f"{span.film}.vtt")
    filters = f"setpts=PTS/{span.speed},fps={FPS},scale={WIDTH}:{HEIGHT}:flags=lanczos"
    cut = ["-ss", str(span.start), "-to", str(span.end), "-i", str(films / f"{span.film}.webm")]
    decode = ["ffmpeg", "-v", "error", *cut, "-vf", filters, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(decode, check=True, stdout=subprocess.PIPE).stdout
    size = WIDTH * HEIGHT * 3
    for number in range(len(raw) // size):
        frame = Image.frombytes("RGB", (WIDTH, HEIGHT), raw[number * size : (number + 1) * size])
        at = span.start + number * span.speed / FPS
        for cue in cues:
            if cue.start <= at < cue.end:
                _caption(frame, cue.text)
        yield frame


def _same(one: Image.Image, other: Image.Image) -> bool:
    """Whether two frames differ by no more than what the film's own compression does."""
    return max(high for _, high in ImageChops.difference(one, other).getextrema()) < 24


def build(films: Path, name: str) -> Path:
    shown: list[Image.Image] = []
    lengths: list[int] = []
    for span in CLIPS[name]:
        for frame in _frames(films, span):
            if shown and _same(shown[-1], frame):
                lengths[-1] += 1000 // FPS
            else:
                shown.append(frame)
                lengths.append(1000 // FPS)
    target = OUT / f"{name}.webp"
    shown[0].save(
        target, save_all=True, append_images=shown[1:], duration=lengths, loop=0, quality=QUALITY, method=6
    )
    return target


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    films, names = Path(sys.argv[1]), sys.argv[2:]
    for name in names or CLIPS:
        target = build(films, name)
        print(f"{target.relative_to(ROOT)}  {target.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
