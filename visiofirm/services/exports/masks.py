"""Masks: the outlines filled, white on black for images, and by object or class for videos."""

from __future__ import annotations

import logging
import tempfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from io import BytesIO
from itertools import count
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw

from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, FrameRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.archive import export_file, note_missing
from visiofirm.services.exports.contents import Contents, outline
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.video_frames import VideoContents, VideoExport, add_videos
from visiofirm.services.media.frame_image import DAMAGED, jpeg
from visiofirm.services.media.frame_times import Clip, Pictures

logger = logging.getLogger(__name__)


def write_images(contents: Contents, archive: ZipFile) -> None:
    """Binary PNG masks: annotated polygons and boxes white, background black."""
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"{split}/images", records, contents.own_name):
            mask = Image.new("L", (record.width, record.height), 0)
            painter = ImageDraw.Draw(mask)
            for annotation in contents.of(record):
                flat = outline(annotation, contents.shape) or rotated_corners(annotation)
                if len(flat) >= 6:
                    painter.polygon(list(zip(flat[0::2], flat[1::2])), fill=255)
            archive.writestr(f"{split}/labels/{contents.own_stem(record)}.png", _png(mask))


def write_sequence(contents: VideoContents, archive: ZipFile) -> None:
    """One PNG mask per annotated frame.

    ``semantic`` fills with the class id; otherwise each object gets its own
    instance id within the video, the same in every frame that its track is on.
    """
    numbers = {name: number for number, name in enumerate(contents.read_schemas(), start=1)}
    for export in contents.videos:
        drawn = [[a for a in contents.of(frame) if outline(a, contents.shape)] for frame in export.frames]
        if contents.semantic:
            values = [[numbers[a.label] for a in held] for held in drawn]
        else:
            values = _objects(drawn)
        deep = max((value for of_frame in values for value in of_frame), default=0) > 255
        for frame, held, of_frame in zip(export.frames, drawn, values):
            contents.add_frame(archive, export, frame)
            mask = _black(export).astype(np.uint16)
            for annotation, value in zip(held, of_frame):
                _fill(mask, outline(annotation, contents.shape), value)
            archive.writestr(
                f"masks/{export.frame_name(frame)}.png",
                _png(Image.fromarray(mask if deep else mask.astype(np.uint8))),
            )
    add_videos(archive, contents.videos)


def _objects(frames: Sequence[Sequence[Annotation]]) -> list[list[int]]:
    """A number from 1 for every object of these frames; one without a track is an object of its own."""
    unused = count(1)
    tracks: defaultdict[int, int] = defaultdict(lambda: next(unused))
    return [[next(unused) if a.track_id is None else tracks[a.track_id] for a in held] for held in frames]


def write_mask_videos(contents: VideoContents, archive: ZipFile) -> None:
    """An MP4 of binary masks per video, holding each mask until the next one.

    Annotations are sparse, so the most recent mask is carried forward across
    unannotated frames; frames before the first annotation stay black.  Class
    ids would not survive the codec, so ``semantic`` is refused here and
    belongs to ``MASK_SEQUENCE``.
    """
    if contents.semantic:
        raise ValidationFailed(
            "Semantic masks cannot be written to video; export MASK_SEQUENCE instead", format="MASK_VIDEO"
        )
    for export in contents.videos:
        masked = f"masks/{export.name}_mask_video.mp4"
        pictures = _opened(export, masked)
        if pictures is None:
            continue
        masks = {frame.frame_number: _white(contents, export, frame) for frame in export.frames}
        with tempfile.TemporaryDirectory(prefix="visiofirm-mask-") as folder:
            path = Path(folder, "masks.mp4")
            try:
                _film(archive, export, pictures, masks, path, frames=contents.extract_frames)
            finally:
                pictures.release()
            archive.write(path, masked)
    add_videos(archive, contents.videos)


def _film(
    archive: ZipFile,
    export: VideoExport,
    pictures: Pictures,
    masks: Mapping[int, NDArray[np.uint8]],
    path: Path,
    *,
    frames: bool,
) -> None:
    """The masks as a video at ``path``, a frame for each of the source; with ``frames``, those too."""
    import cv2

    total = export.video.frame_count
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter.fourcc(*"mp4v"), export.video.fps or 30.0, export.size
    )
    try:
        carried = _black(export)
        for index in range(total):
            _read, picture = pictures.read()
            if picture is None:
                note_missing(f"masks/{export.name}_mask_video.mp4: frames {index} to {total - 1}")
                break
            if frames and pictures.damaged:
                note_missing(f"frames/{export.name}_{index:06d}.jpg: {DAMAGED}")
            elif frames:
                archive.writestr(f"frames/{export.name}_{index:06d}.jpg", jpeg(picture))
            carried = masks.get(index, carried)
            writer.write(cv2.cvtColor(carried, cv2.COLOR_GRAY2BGR))
    finally:
        writer.release()


def _opened(export: VideoExport, masked: str) -> Pictures | None:
    """The video's pictures; None, and noted, when no ``masked`` can be made of them."""
    path = export_file(export.video.path)
    if path is None:
        return None
    pictures = Pictures(Clip(path, export.times))
    if pictures.opened and export.video.frame_count > 0:
        return pictures
    pictures.release()
    logger.error("Cannot read the frames of %s for its masks", export.video.path)
    note_missing(masked)
    return None


def _white(contents: VideoContents, export: VideoExport, frame: FrameRecord) -> NDArray[np.uint8]:
    # Masks are binary white: a greyscale class id would be invisible
    # and lossy codecs smear intermediate values.
    mask = _black(export)
    for annotation in contents.of(frame):
        _fill(mask, outline(annotation, contents.shape), 255)
    return mask


def _black(export: VideoExport) -> NDArray[np.uint8]:
    return np.zeros((export.video.height, export.video.width), dtype=np.uint8)


def _fill(mask: NDArray[np.uint8] | NDArray[np.uint16], corners: Sequence[float], value: int) -> None:
    import cv2

    if corners:
        cv2.fillPoly(mask, [np.array(corners).reshape(-1, 2).astype(np.int32)], value)


def _png(mask: Image.Image) -> bytes:
    encoded = BytesIO()
    mask.save(encoded, format="PNG")
    return encoded.getvalue()
