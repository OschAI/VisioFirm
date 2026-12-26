"""The pictures and the clip the recordings show, and what is on them.

    python -m tools.tutorial.material <folder>

Fetches into ``<folder>`` what is not there yet: photographs of COCO's 2017 set that
their authors share under CC BY 2.0, and a clip of a car park from Intel's sample
videos (CC BY 4.0). Number plates, and faces that could be recognised, are blurred.
``pictures.json`` has the author of each and where its objects are, from COCO's
annotations (CC BY 4.0). ``credits.mjs`` makes the page of credits from it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import cv2
import httpx
import numpy as np

COCO = "http://images.cocodataset.org"
CLIP = "https://github.com/intel-iot-devkit/sample-videos/raw/master/car-detection.mp4"
KNOWN = json.loads((Path(__file__).resolve().parent / "pictures.json").read_text())

SETS: dict[str, list[str]] = KNOWN["sets"]

#: Where the number plates of the clip's two cars are: frame, x, y. In between they move evenly.
PLATES = [
    [
        (11, 209, 0),
        (12, 208, 7),
        (16, 202, 53),
        (20, 195, 103),
        (24, 187, 152),
        (28, 178, 212),
        (32, 169, 275),
        (36, 159, 356),
        (40, 149, 440),
    ],
    [
        (34, 414, 450),
        (36, 412, 416),
        (40, 406, 338),
        (44, 400, 273),
        (48, 394, 209),
        (52, 389, 159),
        (56, 382, 108),
        (60, 378, 66),
        (64, 372, 22),
        (67, 368, -5),
    ],
]


@dataclass(frozen=True)
class Thing:
    """One object of a photograph, in its pixels."""

    label: str
    x: float
    y: float
    width: float
    height: float
    click: tuple[float, float]  # the point deepest inside its outline
    outline: list[float]

    @property
    def bbox(self) -> list[float]:
        return [self.x, self.y, self.width, self.height]


@cache
def things(name: str, at_least: float = 0.0) -> tuple[Thing, ...]:
    """What is on a photograph, largest first, without what covers less than a share of it."""
    known = KNOWN["pictures"][name]
    width, height = known["size"]
    found = []
    for label, (x, y, w, h), outline in known["things"]:
        if w * h < at_least * width * height:
            continue
        mask = np.zeros((height, width), np.uint8)
        cv2.fillPoly(mask, [np.array(outline).reshape(-1, 2).astype(np.int32)], 1)
        distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
        down, across = np.unravel_index(int(np.argmax(distance)), distance.shape)
        found.append(Thing(label, x, y, w, h, (float(across), float(down)), outline))
    return tuple(sorted(found, key=lambda thing: -thing.width * thing.height))


def _blur(picture: np.ndarray, x: int, y: int, width: int, height: int) -> None:
    """Make what is in this rectangle unreadable, in place."""
    part = picture[max(y, 0) : max(y + height, 0), max(x, 0) : max(x + width, 0)]
    if part.size:
        part[:] = cv2.GaussianBlur(part, (0, 0), max(height / 3, 4))


def _clip(whole: Path, target: Path) -> None:
    """The seconds in which two cars pass each other, without their number plates."""
    cut = ["-ss", "13.6", "-t", "5.6", "-an"]
    small = target.with_name("cut.mp4")
    lossless = ["-c:v", "libx264", "-qp", "0"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", whole, *cut, *lossless, small], check=True)
    frames = cv2.VideoCapture(str(small))
    size = f"{int(frames.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(frames.get(cv2.CAP_PROP_FRAME_HEIGHT))}"
    raw = [
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        size,
        "-r",
        str(frames.get(cv2.CAP_PROP_FPS)),
        "-i",
        "-",
    ]
    encode = ["-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p"]
    with subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", *raw, *encode, target], stdin=subprocess.PIPE
    ) as made:
        number = 0
        while (read := frames.read())[0]:
            for path in PLATES:
                at, x, y = zip(*path, strict=True)
                if at[0] <= number <= at[-1]:
                    _blur(
                        read[1],
                        int(np.interp(number, at, x)) - 20,
                        int(np.interp(number, at, y)) - 10,
                        40,
                        20,
                    )
            made.stdin.write(read[1].tobytes())
            number += 1
    small.unlink()
    if made.returncode:
        raise RuntimeError("ffmpeg could not encode the clip")


def fetch(folder: Path) -> None:
    """Fill ``folder`` with the pictures and ``car-park.mp4``."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, known in KNOWN["pictures"].items():
        target = folder / name
        if target.exists():
            continue
        answer = httpx.get(f"{COCO}/{known['half']}/{name}", timeout=120).raise_for_status()
        picture = cv2.imdecode(np.frombuffer(answer.content, np.uint8), cv2.IMREAD_COLOR)
        for place in known["blur"]:
            _blur(picture, *place)
        cv2.imwrite(str(target), picture, [cv2.IMWRITE_JPEG_QUALITY, 93])
    clip = folder / "car-park.mp4"
    if not clip.exists():
        whole = folder / "car-detection.mp4"
        whole.write_bytes(httpx.get(CLIP, timeout=300, follow_redirects=True).raise_for_status().content)
        _clip(whole, clip)
        whole.unlink()


if __name__ == "__main__":
    fetch(Path(sys.argv[1]))
