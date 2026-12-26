"""COCO JSON: images with boxes, outlines, masks, lines, points and poses, and the frames of videos."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from zipfile import ZipFile

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of, points_of
from visiofirm.core.fields import ClassSchema, load_values
from visiofirm.domain import Annotation, FrameRecord, Polygon
from visiofirm.services.exports.contents import Contents, about, bounds, outline
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.video_frames import VideoContents, VideoExport, add_videos

Entry = dict[str, object]
PLAIN_BOX = {"shape": "box"}  # beside the outline that is drawn around a box in a task of polygons
NOT_ANNOTATED = {"annotated": False}  # beside an image that is there although nobody looked for objects on it


def write_images(contents: Contents, archive: ZipFile) -> None:
    """Detection or segmentation JSON, one file per split."""
    numbers = _numbers(contents.schemas)
    info = about(contents.repo)
    for split, records in contents.splits.items():
        images: list[Entry] = []
        entries: list[Entry] = []
        for record in with_pictures(archive, f"images/{split}", records):
            picture: Entry = {
                "id": record.image_id,
                "file_name": Path(record.path).name,
                "width": record.width,
                "height": record.height,
            }
            images.append(picture | NOT_ANNOTATED if record.path in contents.unannotated else picture)
            for annotation in contents.of(record):
                entry = _entry(len(entries) + 1, record.image_id, numbers[annotation.label])
                entry |= _geometry(annotation, contents.shape)
                if annotation.attributes:
                    entry["attributes"] = load_values(annotation.attributes)
                entries.append(entry)
        document = _document(info, images, entries, _categories(contents.shape, contents.schemas))
        archive.writestr(f"annotations/instances_{split}.json", document)


def write_videos(contents: VideoContents, archive: ZipFile) -> None:
    """One file for every annotated frame, with track ids."""
    shape, schemas = contents.shape, contents.read_schemas()
    numbers = _numbers(schemas)
    images: list[Entry] = []
    entries: list[Entry] = []
    for export in contents.videos:
        tracks = contents.track_values(export)
        for frame in export.frames:
            image_id = export.frame_name(frame)
            picture = f"{image_id}.jpg" if contents.extract_frames else None
            if picture and not contents.add_frame(archive, export, frame):
                continue
            images.append(_frame_entry(export, frame, picture))
            for annotation in contents.of(frame):
                entry = _entry(len(entries) + 1, image_id, numbers[annotation.label])
                entry |= _geometry(annotation, shape)
                if annotation.track_id is not None:
                    entry["track_id"] = annotation.track_id
                values = tracks.get(annotation.track_id or 0, {}) | load_values(annotation.attributes)
                if values:
                    entry["attributes"] = values
                entries.append(entry)
    info = about(contents.repo) | {"description": "Video annotations in COCO format"}
    archive.writestr(
        "annotations/coco_video.json",
        _document(info, images, entries, _categories(shape, schemas)),
    )
    add_videos(archive, contents.videos)


def _numbers(schemas: Mapping[str, ClassSchema]) -> dict[str, int]:
    return {name: number for number, name in enumerate(schemas, start=1)}


def _frame_entry(export: VideoExport, frame: FrameRecord, picture: str | None) -> Entry:
    return {
        "id": export.frame_name(frame),
        "video_id": export.name,
        "frame_index": frame.frame_number,
        "file_name": picture,
        "width": export.video.width,
        "height": export.video.height,
    }


def _entry(number: int, image_id: int | str, category: int) -> Entry:
    return {"id": number, "image_id": image_id, "category_id": category, "iscrowd": 0, "area": 0}


def _geometry(annotation: Annotation, shape: str) -> Entry:
    box = annotation.box
    boxed: Entry = {"bbox": list(box.xywh), "area": box.area} if box is not None else {}
    if shape == "keypoints":
        points = points_of(annotation)
        flat = [value for point in points for value in point]
        return {"keypoints": flat, "num_keypoints": sum(1 for _, _, v in points if v > 0), **boxed}
    if shape == "point":
        x, y = point_of(annotation)
        return {"keypoints": [x, y, 2], "num_keypoints": 1, "bbox": [x, y, 0, 0]}
    if shape == "polyline":
        line = [value for point in polyline.points_of(annotation) for value in point]
        if not line:
            return {}
        x, y, width, height = bounds(line)
        return {"segmentation": [line], "bbox": [x, y, width, height], "area": width * height}
    if shape == "box" and boxed:
        return boxed
    if annotation.mask is not None and box is not None:  # COCO-Stuff's shape: one class's pixels as RLE
        return {
            "segmentation": annotation.mask.as_values(),
            "bbox": list(box.xywh),
            "area": annotation.mask.area,
        }
    if boxed and annotation.polygon is None and (corners := outline(annotation, shape)):
        return {"segmentation": [corners], **boxed, **PLAIN_BOX}
    if corners := outline(annotation, shape):
        area = Polygon.from_flat(corners).area
        return {"segmentation": [corners], "bbox": list(bounds(corners)), "area": area}
    return boxed


def _categories(shape: str, schemas: Mapping[str, ClassSchema]) -> list[Entry]:
    out: list[Entry] = []
    for number, (name, schema) in enumerate(schemas.items(), start=1):
        category: Entry = {"id": number, "name": name}
        if shape == "keypoints" and schema.skeleton is not None:
            category["keypoints"] = [point.name for point in schema.skeleton.points]
            # COCO's skeleton edges are 1-based.
            category["skeleton"] = [[left + 1, right + 1] for left, right in schema.skeleton.edges]
        elif shape == "point":
            category["keypoints"] = ["point"]
        out.append(category)
    return out


def _document(info: Entry, images: Sequence[Entry], entries: Sequence[Entry], categories: list[Entry]) -> str:
    coco = {
        "info": info,
        "licenses": [],  # nobody told VisioFirm under which one the images are
        "images": images,
        "annotations": entries,
        "categories": categories,
    }
    return json.dumps(coco, indent=2)
