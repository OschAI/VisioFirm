"""Regenerate the 3D bounding box clip on the project setup card.

    python tools/make_setup_clip.py                  # straight to static/img
    python tools/make_setup_clip.py --preview out/   # frames only, to look at

The card has to say what the setup type does in four and a half silent
seconds: here is a photograph, here is the depth a model estimated for it,
here are metric boxes standing in the point cloud that depth unprojects to.
So the clip is those three stages, with the last one orbiting -- parallax is
the only thing that shows a viewer the cloud has depth at all.

Which is why this is a script rather than a screen recording. The previous
clip was made when depth came from the YOLO26 heads, and those saturate near
51 m: the highway it showed collapsed into a flat crust with the horizon
piled against a wall. The geometry in the clip is only as good as the backend
that produced it, so the clip needs to be reproducible when the backend
changes.
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from visiofirm.domain import Box3D  # noqa: E402
from visiofirm.inference.depth import DepthMap, Intrinsics, estimate  # noqa: E402

DEFAULT_IMAGE = ROOT / "tools" / "tutorial" / "samples" / "road_01.jpg"
DEFAULT_OUTPUT = ROOT / "visiofirm" / "static" / "img" / "box3d_logo.mp4"

WIDTH, HEIGHT = 480, 270
FPS = 16

# Stage lengths in frames: photo, fade, depth, fade, orbit. 72 frames at 16 fps.
HOLD_PHOTO, FADE, HOLD_DEPTH, ORBIT = 14, 6, 14, 32

# COCO classes worth a 3D box on a road scene, and what each one is, roughly,
# in metres: length along the view direction, width, height.
VEHICLES = {
    "car": (4.4, 1.8, 1.5),
    "truck": (9.0, 2.5, 3.2),
    "bus": (11.0, 2.55, 3.2),
    "motorcycle": (2.1, 0.8, 1.4),
}

INK = (11, 15, 25)
BOX_COLOUR = (122, 231, 160)
MIN_DEPTH_FOR_A_BOX = 2.0
# Two detections of one lorry -- the cab as a truck, the trailer as another --
# lift to two boxes in the same cubic metre. Keep the larger.
SAME_OBJECT_METRES = 3.0


@dataclass(frozen=True, slots=True)
class Scene:
    """Everything the renderer needs, derived once."""

    colours: np.ndarray  # (H, W, 3) uint8
    depth: DepthMap
    intrinsics: Intrinsics
    points: np.ndarray  # (N, 3) float32 metres
    point_colours: np.ndarray  # (N, 3) uint8
    boxes: tuple[Box3D, ...]


# --------------------------------------------------------------------- scene
def _detect(image: np.ndarray) -> list[tuple[str, tuple[float, float, float, float]]]:
    """2D boxes for the vehicles, so the 3D ones land on real objects."""
    from ultralytics import YOLO

    from visiofirm.utils.downloader import get_or_download_model

    result = YOLO(get_or_download_model("yolo11m.pt")).predict(image, verbose=False, conf=0.45)[0]
    found = []
    for box in result.boxes:
        label = result.names[int(box.cls)]
        if label in VEHICLES:
            x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
            found.append((label, (x1, y1, x2, y2)))
    return found


def _lift(
    label: str,
    rect: tuple[float, float, float, float],
    depth: DepthMap,
    intrinsics: Intrinsics,
) -> Box3D | None:
    """Put a standard-sized vehicle where the depth map says that vehicle is.

    The median of the valid depths inside the 2D box, rather than the mean:
    a box always catches some road behind the vehicle and some sky through its
    windows, and the median ignores both.
    """
    x1, y1, x2, y2 = rect
    patch = depth.data[int(y1) : int(y2), int(x1) : int(x2)]
    usable = patch[np.isfinite(patch) & (patch > 0)]
    if usable.size < 16:
        return None
    distance = float(np.median(usable))
    if distance < MIN_DEPTH_FOR_A_BOX:
        return None

    length, width, height = VEHICLES[label]
    # The 2D box's centre column and its base, carried out to that distance.
    cx = ((x1 + x2) / 2 - intrinsics.cx) * distance / intrinsics.fx
    base = (y2 - intrinsics.cy) * distance / intrinsics.fy
    return Box3D(cx=cx, cy=base - height / 2, cz=distance, length=length, width=width, height=height)


def _deduplicate(boxes: list[Box3D]) -> tuple[Box3D, ...]:
    """One box per object, largest first."""
    kept: list[Box3D] = []
    for box in sorted(boxes, key=lambda b: -b.length * b.width * b.height):
        here = np.array([box.cx, box.cy, box.cz])
        if any(np.linalg.norm(here - np.array([k.cx, k.cy, k.cz])) < SAME_OBJECT_METRES for k in kept):
            continue
        kept.append(box)
    return tuple(kept)


def build(image_path: Path, model: str) -> Scene:
    colours = np.asarray(Image.open(image_path).convert("RGB"))
    print(f"  depth: {model} on {image_path.name} {colours.shape[1]}x{colours.shape[0]}")
    depth = estimate(colours, model=model)

    intrinsics = depth.intrinsics or Intrinsics.assumed(depth.width, depth.height)
    low, high = depth.range
    print(
        f"  range: {low:.1f}-{high:.1f} m, "
        f"{depth.valid.mean() * 100:.0f}% valid, "
        f"{'inferred' if depth.intrinsics else 'assumed'} "
        f"{intrinsics.hfov_degrees:.0f} degree lens"
    )

    lifted = [_lift(label, rect, depth, intrinsics) for label, rect in _detect(colours)]
    kept = _deduplicate([box for box in lifted if box is not None])

    middle = float(np.median([box.cz for box in kept])) if kept else 30.0
    horizon = float(np.clip(middle * HORIZON_PAST_MEDIAN_BOX, *HORIZON_LIMITS))
    kept = tuple(box for box in kept if box.cz < horizon)
    points, point_colours = depth.unproject(colours, intrinsics, stride=2, max_depth=horizon)
    print(f"  cloud: {len(points)} points inside {horizon:.0f} m, {len(kept)} boxes kept")
    return Scene(
        colours=colours,
        depth=depth,
        intrinsics=intrinsics,
        points=points,
        point_colours=point_colours,
        boxes=kept,
    )


# ------------------------------------------------------------------- panels
def photo_panel(scene: Scene) -> Image.Image:
    return Image.fromarray(scene.colours).resize((WIDTH, HEIGHT), Image.LANCZOS)


def depth_panel(scene: Scene) -> Image.Image:
    """Depth, coloured exactly as the editor's Depth view colours it.

    Shared with the product rather than reimplemented here, so the card cannot
    end up advertising a rendering the application does not actually produce.
    """
    from visiofirm.services.depth import colourise

    return Image.fromarray(colourise(scene.depth)).resize((WIDTH, HEIGHT), Image.LANCZOS)


# The orbit: a full sine of yaw so the last frame meets the first, and a fixed
# downward tilt. Tilt is what sells the depth -- seen from the original camera
# height a road is fifteen metres tall and two hundred long, which reads as a
# sliver however far it actually recedes.
SWING_DEGREES = 18.0
TILT_DEGREES = -14.0
# How much of the frame the boxes should fill. Slightly over one, so the
# cloud bleeds off the edges the way it does in the real viewer rather than
# floating in the middle of a black card.
FILL = 1.04
# Where to cut the cloud off. The depth map runs to the horizon, but a
# kilometre of road seen from the side is a line: contain all of it and the
# vehicles shrink to nothing. Cutting at a little past the middle of the
# traffic keeps the near vehicles big enough to read, which is what the card
# has to show. Measured from the boxes, so it adapts to the photograph.
HORIZON_PAST_MEDIAN_BOX = 1.4
HORIZON_LIMITS = (30.0, 65.0)


@dataclass(frozen=True, slots=True)
class Framing:
    """A camera that holds the whole cloud in frame for every step of the orbit."""

    centre: np.ndarray  # (3,) the point the orbit turns about
    push: float  # metres back along +z, after rotating
    focal: float  # pixels


def _rotation(phase: float) -> np.ndarray:
    """The orbit's orientation at `phase`, one turn of the sine over [0, 1)."""
    swing = math.radians(SWING_DEGREES) * math.sin(phase * 2 * math.pi)
    tilt = math.radians(TILT_DEGREES)
    cos_y, sin_y = math.cos(swing), math.sin(swing)
    cos_x, sin_x = math.cos(tilt), math.sin(tilt)
    yaw = np.array([[cos_y, 0, sin_y], [0, 1, 0], [-sin_y, 0, cos_y]], dtype=np.float32)
    pitch = np.array([[1, 0, 0], [0, cos_x, -sin_x], [0, sin_x, cos_x]], dtype=np.float32)
    return pitch @ yaw


def _view(points: np.ndarray, framing: Framing, phase: float) -> np.ndarray:
    """Camera-frame points as the orbit sees them at `phase`."""
    moved = (points - framing.centre) @ _rotation(phase).T
    moved[:, 2] += framing.push
    return moved


def frame_cloud(scene: Scene, steps: int) -> Framing:
    """Pick one camera that frames the cloud across the whole orbit.

    Solved once rather than per frame: fitting each frame separately would
    make the clip breathe in and out as the cloud turns.
    """
    focal = WIDTH / (2 * math.tan(math.radians(scene.intrinsics.hfov_degrees) / 2))
    # Turn about the traffic, not about the cloud: the median of a road scene
    # sits wherever the tarmac happens to be densest, which is not the subject.
    # The midpoint of the boxes' extent rather than their median, so the view
    # is centred on what is shown instead of on where the cars happen to crowd.
    if scene.boxes:
        corners = np.concatenate([np.asarray(box.corners(), dtype=np.float32) for box in scene.boxes])
        centre = ((corners.min(axis=0) + corners.max(axis=0)) / 2).astype(np.float32)
    else:
        centre = np.median(scene.points, axis=0)
    # Frame the boxes, not the cloud. The cloud is the context and is welcome
    # to run off the edges the way it does in the real viewer; the boxes are
    # the thing the card is advertising and have to be legible.
    subject = (
        np.concatenate([np.asarray(box.corners(), dtype=np.float32) for box in scene.boxes])
        if scene.boxes
        else scene.points[:: max(1, len(scene.points) // 20000)]
    )
    sample = scene.points[:: max(1, len(scene.points) // 20000)]

    push, nearest = 0.0, math.inf
    for step in range(steps):
        rotation = _rotation(step / steps)
        turned = (subject - centre) @ rotation.T
        reach = max(float(np.abs(turned[:, 0]).max()) * HEIGHT / WIDTH, float(np.abs(turned[:, 1]).max()))
        push = max(push, focal * reach / (FILL * HEIGHT / 2))
        # Clear the nearest point so nothing lands behind the camera mid-orbit.
        nearest = min(nearest, float(((sample - centre) @ rotation.T)[:, 2].min()))
    return Framing(centre=centre, push=max(push, -nearest + 2.0), focal=focal)


def _project(points: np.ndarray, focal: float) -> np.ndarray:
    """Camera-frame metres to pixels in the clip's own little viewport."""
    z = np.maximum(points[:, 2], 1e-3)
    u = points[:, 0] * focal / z + WIDTH / 2
    v = points[:, 1] * focal / z + HEIGHT / 2
    return np.stack((u, v, points[:, 2]), axis=-1)


def cloud_panel(scene: Scene, framing: Framing, phase: float) -> Image.Image:
    projected = _project(_view(scene.points, framing, phase), framing.focal)

    frame = np.full((HEIGHT, WIDTH, 3), INK, dtype=np.uint8)
    inside = (
        (projected[:, 2] > 0.2)
        & (projected[:, 0] >= 0)
        & (projected[:, 0] < WIDTH - 1)
        & (projected[:, 1] >= 0)
        & (projected[:, 1] < HEIGHT - 1)
    )
    visible, shade = projected[inside], scene.point_colours[inside]

    # Painter's algorithm: far first, so near points overwrite them. A real
    # z-buffer would be better and is not worth it for a 480-pixel panel.
    order = np.argsort(-visible[:, 2])
    rows = visible[order, 1].astype(np.int32)
    columns = visible[order, 0].astype(np.int32)
    sorted_shade = shade[order]
    frame[rows, columns] = sorted_shade
    # Nearer points get a second pixel, so the foreground gains some weight
    # and the cloud stops looking like static.
    near = visible[order, 2] < np.percentile(visible[:, 2], 50)
    frame[rows[near], np.minimum(columns[near] + 1, WIDTH - 1)] = sorted_shade[near]
    frame[np.minimum(rows[near] + 1, HEIGHT - 1), columns[near]] = sorted_shade[near]

    panel = Image.fromarray(frame)
    _draw_boxes(panel, scene, framing, phase)
    return panel


# Bottom face, top face, then the four uprights -- the order corners() returns.
EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))


def _draw_boxes(panel: Image.Image, scene: Scene, framing: Framing, phase: float) -> None:
    draw = ImageDraw.Draw(panel)
    for box in scene.boxes:
        corners = _view(np.asarray(box.corners(), dtype=np.float32), framing, phase)
        if (corners[:, 2] <= 0.2).any():
            continue
        flat = _project(corners, framing.focal)
        for start, end in EDGES:
            draw.line([tuple(flat[start, :2]), tuple(flat[end, :2])], fill=BOX_COLOUR, width=1)


# -------------------------------------------------------------------- timing
def frames(scene: Scene) -> list[Image.Image]:
    photo, depth = photo_panel(scene), depth_panel(scene)
    framing = frame_cloud(scene, ORBIT)
    orbit = [cloud_panel(scene, framing, step / ORBIT) for step in range(ORBIT)]

    sequence = [photo] * HOLD_PHOTO
    for step in range(FADE):
        sequence.append(Image.blend(photo, depth, (step + 1) / (FADE + 1)))
    sequence += [depth] * HOLD_DEPTH
    for step in range(FADE):
        sequence.append(Image.blend(depth, orbit[0], (step + 1) / (FADE + 1)))
    return sequence + orbit


def encode(sequence: list[Image.Image], output: Path) -> None:
    """One H.264 file. The card is a <video>, not an animated GIF: the same
    four seconds was 2.4 MB as a GIF and under 200 KB this way."""
    output.parent.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{WIDTH}x{HEIGHT}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryslow",
            "-crf",
            "26",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    )
    assert process.stdin is not None
    for frame in sequence:
        process.stdin.write(frame.convert("RGB").tobytes())
    process.stdin.close()
    if process.wait() != 0:
        raise SystemExit("ffmpeg failed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    parser.add_argument("--model", default="moge-2-vitl")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--preview", type=Path, help="write the frames as PNGs here instead of encoding")
    arguments = parser.parse_args()

    scene = build(arguments.image, arguments.model)
    sequence = frames(scene)

    if arguments.preview:
        arguments.preview.mkdir(parents=True, exist_ok=True)
        for index, frame in enumerate(sequence):
            frame.save(arguments.preview / f"{index:03d}.png")
        print(f"  wrote {len(sequence)} frames to {arguments.preview}")
        return 0

    encode(sequence, arguments.out)
    size = arguments.out.stat().st_size
    print(
        f"  {arguments.out.relative_to(ROOT)}: "
        f"{len(sequence)} frames, {len(sequence) / FPS:.1f}s, {size / 1024:.0f} KB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
