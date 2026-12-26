"""The moving pictures of the project types, for the pages where a project is created and exported.

    python -m tools.tutorial.previews <pictures>    # writes visiofirm/static/img/*_logo.mp4

``<pictures>`` is the folder that ``tools.tutorial.material`` fills. Each preview is one of
its photographs, then the labels of that type on it; ``pictures.json`` says which, with
author and licence. They begin with the labels, for whoever asked for less motion sees only
the first frame. The one with turned boxes is drawn here. ``scene3d_logo.mp4`` is not
made here. Needs ffmpeg, and VisioFirm's ``inference`` and ``depth`` extras.
"""

from __future__ import annotations

import argparse
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import cv2
import numpy as np

from tools.tutorial import material
from tools.tutorial.material import Thing

OUT = Path(__file__).resolve().parents[2] / "visiofirm" / "static" / "img"
SIZE = (720, 450)
FPS = 25
COLOURS = {
    "car": (235, 130, 40),
    "bus": (60, 60, 225),
    "truck": (60, 170, 240),
    "person": (190, 60, 170),
    "zebra": (70, 190, 90),
    "elephant": (70, 190, 90),
    "giraffe": (70, 190, 90),
}
#: What a scene model says, in its words, and the colour for it.
SCENE = {
    "road": (128, 64, 128),
    "sky": (235, 160, 90),
    "building": (80, 140, 170),
    "tree": (60, 150, 60),
    "sidewalk": (200, 130, 220),
    "car": COLOURS["car"],
    "bus": COLOURS["bus"],
    "person": COLOURS["person"],
}
#: The two cars of the clip, for a model that finds them: frame, then x, y, width, height.
TRACKS = [
    {
        16: [152, 0, 110, 62],
        20: [137, 0, 133, 114],
        24: [130, 0, 137, 162],
        28: [118, 0, 145, 222],
        32: [105, 12, 155, 272],
        36: [93, 62, 162, 302],
        40: [75, 115, 173, 317],
        44: [57, 172, 188, 260],
        48: [68, 238, 170, 194],
        52: [68, 303, 167, 129],
        56: [70, 380, 152, 52],
    },
    {
        20: [330, 366, 160, 66],
        24: [318, 308, 188, 124],
        28: [318, 246, 176, 186],
        32: [317, 195, 173, 237],
        36: [315, 143, 170, 289],
        40: [313, 95, 158, 270],
        44: [310, 55, 146, 245],
        48: [308, 18, 145, 220],
        52: [307, 0, 138, 187],
        56: [315, 0, 120, 137],
        60: [312, 0, 116, 92],
        64: [305, 0, 112, 50],
    },
]
#: The bus of the 3D picture as a box, top and bottom of its four edges, going round.
EDGES = [(118, 202, 262), (455, 176, 314), (541, 187, 299), (212, 196, 250)]
#: The drawn boats: centre, length and width, angle in degrees, colour of the deck.
BOATS = [
    (92, 128, 128, 46, 62, (196, 148, 92)),
    (196, 122, 150, 50, 62, (92, 110, 214)),
    (306, 132, 118, 42, 62, (150, 186, 206)),
    (408, 118, 160, 54, 62, (118, 168, 96)),
    (524, 128, 132, 46, 62, (196, 148, 92)),
    (640, 120, 148, 50, 62, (84, 176, 226)),
    (110, 336, 156, 52, -58, (118, 168, 96)),
    (232, 326, 126, 44, -58, (84, 176, 226)),
    (352, 338, 160, 54, -58, (196, 148, 92)),
    (556, 372, 176, 58, 12, (92, 110, 214)),
]


def _fit(picture: np.ndarray) -> np.ndarray:
    """Fill the frame, cutting what is too much at the edges."""
    scale = max(SIZE[0] / picture.shape[1], SIZE[1] / picture.shape[0])
    large = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    down, across = (large.shape[0] - SIZE[1]) // 2, (large.shape[1] - SIZE[0]) // 2
    return large[down : down + SIZE[1], across : across + SIZE[0]]


def _fill(picture: np.ndarray, corners: np.ndarray, colour: tuple[int, int, int]) -> None:
    corners = corners.astype(np.int32).reshape(-1, 1, 2)
    tinted = picture.copy()
    cv2.fillPoly(tinted, [corners], colour)
    cv2.addWeighted(tinted, 0.35, picture, 0.65, 0, picture)
    cv2.polylines(picture, [corners], True, colour, 2, cv2.LINE_AA)


def _corners(x: float, y: float, width: float, height: float) -> np.ndarray:
    return np.array([[x, y], [x + width, y], [x + width, y + height], [x, y + height]])


def _tag(
    picture: np.ndarray, text: str, at: tuple[int, int], colour: tuple[int, int, int], scale: float = 0.5
) -> None:
    (width, height), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = at[0], max(at[1], height + 8)
    cv2.rectangle(picture, (x, y - height - 8), (x + width + 8, y), colour, -1)
    cv2.putText(
        picture, text, (x + 4, y - 4), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA
    )


def _reveal(plain: np.ndarray, labelled: np.ndarray) -> Iterator[np.ndarray]:
    """The labels on the picture, then the picture alone, and the labels again."""
    for at in np.arange(0, 5, 1 / FPS):
        share = float(np.interp(at, [2.7, 3.4, 4.3, 5], [1, 0, 0, 1]))
        yield cv2.addWeighted(labelled, share, plain, 1 - share, 0)


Draw = Callable[[np.ndarray, tuple[Thing, ...]], None]


def _still(folder: Path, name: str, draw: Draw) -> Iterator[np.ndarray]:
    plain = cv2.imread(str(folder / name))
    labelled = plain.copy()
    draw(labelled, material.things(name, 0.008))
    return _reveal(_fit(plain), _fit(labelled))


def _boxes(picture: np.ndarray, things: tuple[Thing, ...]) -> None:
    for thing in things:
        if thing.label in COLOURS:
            _fill(picture, _corners(*thing.bbox), COLOURS[thing.label])


def _outlines(picture: np.ndarray, things: tuple[Thing, ...]) -> None:
    for thing in things:
        _fill(picture, np.array(thing.outline).reshape(-1, 2), COLOURS[thing.label])


def _cuboid(picture: np.ndarray) -> None:
    green = (120, 230, 120)
    for (x, top, bottom), (to_x, to_top, to_bottom) in zip(EDGES, EDGES[1:] + EDGES[:1], strict=True):
        cv2.line(picture, (x, top), (to_x, to_top), green, 2, cv2.LINE_AA)
        cv2.line(picture, (x, bottom), (to_x, to_bottom), green, 2, cv2.LINE_AA)
        cv2.line(picture, (x, top), (x, bottom), green, 2, cv2.LINE_AA)


def _depth(folder: Path, name: str) -> Iterator[np.ndarray]:
    """A box around the bus, the picture alone, and how far away everything in it is."""
    from visiofirm.inference.depth import estimate
    from visiofirm.services.depth.colours import colourise

    plain = cv2.imread(str(folder / name))
    colours = colourise(estimate(cv2.cvtColor(plain, cv2.COLOR_BGR2RGB)))
    labelled = plain.copy()
    _cuboid(labelled)
    stages = [_fit(one) for one in (labelled, plain, cv2.cvtColor(colours, cv2.COLOR_RGB2BGR), labelled)]
    for at in np.arange(0, 5, 1 / FPS):
        stage = float(np.interp(at, [2, 2.4, 3, 3.4, 4.6, 5], [0, 1, 1, 2, 2, 3]))
        before = min(int(stage), 2)
        share = stage - before
        yield cv2.addWeighted(stages[before + 1], share, stages[before], 1 - share, 0)


def _marina() -> Iterator[np.ndarray]:
    """A jetty from above, drawn, with boats that lie at an angle, and the turned box of each."""
    plain = np.full((SIZE[1], SIZE[0], 3), (138, 96, 42), np.uint8)
    for row in range(14, SIZE[1], 26):
        for across in range((row * 11) % 80, SIZE[0], 96):
            cv2.line(plain, (across, row), (across + 22, row), (156, 114, 58), 2, cv2.LINE_AA)
    cv2.rectangle(plain, (0, 205), (SIZE[0], 247), (120, 158, 182), -1)
    for across in range(0, SIZE[0], 14):
        cv2.line(plain, (across, 205), (across, 247), (98, 134, 158), 1)
    labelled = plain.copy()
    for x, y, length, width, angle, colour in BOATS:
        for picture in (plain, labelled):
            _boat(picture, (x, y), (length, width), angle, colour)
    for x, y, length, width, angle, _ in BOATS:
        _fill(labelled, cv2.boxPoints(((x, y), (length, width), angle)), (60, 170, 240))
    return _reveal(plain, labelled)


def _boat(
    picture: np.ndarray, at: tuple[int, int], size: tuple[int, int], angle: int, colour: tuple[int, int, int]
) -> None:
    along = np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))])
    across = np.array([-along[1], along[0]])

    def part(shape: list[tuple[float, float]], paint: tuple[int, int, int], shift: int = 0) -> None:
        """Shares of the boat, -0.5 to 0.5 both ways, the bow at 0.5."""
        corners = [np.array(at) + shift + along * a * size[0] + across * b * size[1] for a, b in shape]
        cv2.fillPoly(picture, [np.int32(corners)], paint, cv2.LINE_AA)

    bow = [
        (0.5 - 0.35 * (1 - np.cos(turn)), 0.5 * np.sin(turn))
        for turn in np.linspace(-np.pi / 2, np.pi / 2, 15)
    ]
    hull = [(-0.5, 0.42), (-0.5, -0.42), (-0.4, -0.5), *bow, (-0.4, 0.5)]
    part(hull, (96, 62, 24), 7)
    part(hull, (244, 246, 246))
    part([(a * 0.86, b * 0.74) for a, b in hull], colour)
    part([(-0.12, -0.3), (0.16, -0.26), (0.16, 0.26), (-0.12, 0.3)], (250, 250, 250))
    part([(0.08, -0.22), (0.16, -0.22), (0.16, 0.22), (0.08, 0.22)], (112, 84, 60))


def _map(picture: np.ndarray, things: tuple[Thing, ...]) -> None:
    """The classes alone, as an exported mask has them."""
    _scene(picture, things, 1.0)


def _scene(picture: np.ndarray, _: tuple[Thing, ...], share: float = 0.6) -> None:
    """Every pixel, by the scene model that the chapter about masks uses too."""
    import torch
    from transformers import AutoImageProcessor, UperNetForSemanticSegmentation

    source = "openmmlab/upernet-convnext-tiny"
    model = UperNetForSemanticSegmentation.from_pretrained(source).eval()
    prepare = AutoImageProcessor.from_pretrained(source)
    with torch.no_grad():
        found = model(**prepare(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB), return_tensors="pt"))
    classes = prepare.post_process_semantic_segmentation(found, [picture.shape[:2]])[0].numpy()
    for number, name in model.config.id2label.items():
        colour = SCENE.get(name.split(",")[0].strip())
        if colour:
            here = classes == number
            picture[here] = ((1 - share) * picture[here] + share * np.array(colour)).astype(np.uint8)


def _names(folder: Path, names: list[str]) -> Iterator[np.ndarray]:
    for name in names:
        shown = _fit(cv2.imread(str(folder / name)))
        _tag(shown, material.things(name)[0].label.upper(), (30, 420), (40, 40, 210), 1.2)
        yield from [shown] * int(1.6 * FPS)


def _cars(
    folder: Path, draw: Callable[[np.ndarray, np.ndarray, list[int], int], None]
) -> Iterator[np.ndarray]:
    frames = cv2.VideoCapture(str(folder / "car-park.mp4"))
    road = frames.read()[1]  # nobody is there yet
    number, made = 1, []
    while (read := frames.read())[0]:
        picture = read[1]
        for nth, track in enumerate(TRACKS, start=1):
            at = list(track)
            if at[0] <= number <= at[-1]:
                box = [int(np.interp(number, at, [track[one][side] for one in at])) for side in range(4)]
                draw(picture, road, box, nth)
        made += [_fit(picture)] * 2
        number += 1
    # It begins with both cars in the picture; the empty road is in the middle.
    yield from made[72:] + made[24:72]


def _track(picture: np.ndarray, _: np.ndarray, box: list[int], nth: int) -> None:
    x, y, width, height = box
    cv2.rectangle(picture, (x, y), (x + width, y + height), COLOURS["truck"], 2, cv2.LINE_AA)
    _tag(picture, f"car {nth}", (x, y), COLOURS["truck"])


def _mask(picture: np.ndarray, road: np.ndarray, box: list[int], nth: int) -> None:
    x, y, width, height = box
    inside = np.s_[y : y + height, x : x + width]
    other = (cv2.absdiff(picture[inside], road[inside]).max(axis=2) > 28).astype(np.uint8)
    shapes, _ = cv2.findContours(
        cv2.morphologyEx(other, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8)),
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if shapes:
        largest = cv2.convexHull(max(shapes, key=cv2.contourArea)).reshape(-1, 2) + (x, y)
        _fill(picture, largest, [COLOURS["car"], COLOURS["zebra"]][nth - 1])


def make(pictures: Path) -> None:
    """Write every preview into the product."""
    shown = material.KNOWN["previews"]
    clips = {
        "bb": lambda: _still(pictures, shown["bb"][0], _boxes),
        "obb": _marina,
        "seg": lambda: _still(pictures, shown["seg"][0], _outlines),
        "semseg": lambda: _still(pictures, shown["semseg"][0], _scene),
        "mask": lambda: _still(pictures, shown["mask"][0], _map),
        "box3d": lambda: _depth(pictures, shown["box3d"][0]),
        "classif": lambda: _names(pictures, shown["classif"]),
        "video_det": lambda: _cars(pictures, _track),
        "video_seg": lambda: _cars(pictures, _mask),
    }
    for name, frames in clips.items():
        raw = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{SIZE[0]}x{SIZE[1]}", "-r", str(FPS), "-i", "-"]
        encode = ["-c:v", "libx264", "-preset", "veryslow", "-crf", "27", "-pix_fmt", "yuv420p"]
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                *raw,
                *encode,
                "-movflags",
                "+faststart",
                OUT / f"{name}_logo.mp4",
            ],
            input=b"".join(frame.tobytes() for frame in frames()),
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("pictures", type=Path)
    make(parser.parse_args().pictures)
