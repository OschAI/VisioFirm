"""Shorten the stretches where a recording stands still, and move its captions to match.

Headless Chrome renders WebGL in software, so a drag over a large point cloud
advances a frame every second or two and the capture holds each one until the
next arrives. Those waits are the renderer's, not the viewer's: every frozen
stretch longer than ``HOLD`` seconds is cut down to it. A caption still stays
on screen long enough to read, so a cue that would end up shorter than its
reading time gets back the cuts made inside it, longest first.

    python tools/tutorial/trim_idle.py raw/scenes.webm raw/scenes.vtt out/scenes.vtt

writes the shifted captions (and ``<name>.chapters.vtt`` beside them when the
raw one exists) and prints the ffmpeg filter that keeps the matching frames,
for encode.sh to put in front of its own.
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HOLD = 0.5
NOISE = "-50dB"
SECONDS_PER_CHARACTER = 0.055
MIN_READING = 1.8


@dataclass
class Cut:
    start: float
    end: float

    @property
    def length(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def seconds(stamp: str) -> float:
    total = 0.0
    for part in stamp.split(":"):
        total = total * 60 + float(part)
    return total


def freezes(video: Path) -> list[tuple[float, float]]:
    """The stretches ffmpeg's freezedetect finds that last longer than HOLD."""
    log = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(video),
            "-vf",
            f"freezedetect=n={NOISE}:d={HOLD}",
            "-map",
            "0:v",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    starts = [float(v) for v in re.findall(r"freeze_start: ([\d.]+)", log)]
    ends = [float(v) for v in re.findall(r"freeze_end: ([\d.]+)", log)]
    return list(zip(starts, ends, strict=False))


def _vtt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def read_cues(vtt: Path) -> list[Cue]:
    cues = []
    for block in re.split(r"\n\n+", vtt.read_text().replace("\r", "")):
        lines = block.strip().split("\n")
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        start, end = (seconds(s.strip().split(" ")[0]) for s in lines[timing].split("-->"))
        cues.append(Cue(start, end, "\n".join(lines[timing + 1 :])))
    return cues


def reading_time(cue: Cue) -> float:
    plain = re.sub(r"<[^>]+>|&\w+;", "", cue.text)
    return max(MIN_READING, SECONDS_PER_CHARACTER * len(plain))


def plan(stretches: list[tuple[float, float]], cues: list[Cue]) -> list[Cut]:
    """What to cut: each stretch down to HOLD, then given back where a caption needs it."""
    # Split at every cue boundary, so each piece belongs to one caption or none.
    bounds = sorted({t for cue in cues for t in (cue.start, cue.end)})
    cuts = []
    for start, end in stretches:
        edges = [start + HOLD, *(t for t in bounds if start + HOLD < t < end), end]
        cuts += [Cut(a, b) for a, b in zip(edges, edges[1:], strict=False)]
    for cue in cues:
        inside = [c for c in cuts if c.start >= cue.start and c.end <= cue.end]
        short = reading_time(cue) - (cue.end - cue.start - sum(c.length for c in inside))
        for cut in sorted(inside, key=lambda c: c.length, reverse=True):
            if short <= 0:
                break
            back = min(short, cut.length)
            cut.end -= back
            short -= back
    return [c for c in cuts if c.length > 0.05]


def shifted(t: float, cuts: list[Cut]) -> float:
    """Where a moment of the original lands once the cuts are made."""
    return t - sum(min(c.end, t) - c.start for c in cuts if c.start < t)


def write_cues(cues: list[Cue], cuts: list[Cut], out: Path) -> None:
    blocks = [
        f"{_vtt_time(shifted(c.start, cuts))} --> {_vtt_time(shifted(c.end, cuts))}\n{c.text}" for c in cues
    ]
    out.write_text("WEBVTT\n\n" + "\n\n".join(blocks) + "\n")


def keep_filter(cuts: list[Cut]) -> str:
    """An ffmpeg select that drops the cut frames and closes the gaps."""
    if not cuts:
        return ""
    dropped = "+".join(f"between(t\\,{c.start:.3f}\\,{c.end:.3f})" for c in cuts)
    return f"select='not({dropped})',setpts=N/FRAME_RATE/TB,"


def main(video: Path, vtt: Path, out: Path) -> None:
    cues = read_cues(vtt)
    cuts = plan(freezes(video), cues)
    write_cues(cues, cuts, out)
    chapters = vtt.with_name(f"{video.stem}.chapters.vtt")
    if chapters.exists():
        write_cues(read_cues(chapters), cuts, out.with_name(chapters.name))
    print(keep_filter(cuts), end="")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
