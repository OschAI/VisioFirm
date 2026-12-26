"""Pascal VOC 2007: an XML file per image, in JPEGImages, Annotations and ImageSets/Main."""

from __future__ import annotations

from xml.sax.saxutils import escape
from zipfile import ZipFile

from visiofirm.core.fields import load_values
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.exports.contents import Contents, outline
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text import value_text, xml_text


def write_images(contents: Contents, archive: ZipFile) -> None:
    project = contents.repo.project.info().name
    for split, records in contents.splits.items():
        listed = []
        for record in with_pictures(archive, "VOC2007/JPEGImages", records, contents.own_name):
            stem = contents.own_stem(record)
            listed.append(stem)
            lines = [line for a in contents.of(record) for line in _object(a, contents.shape)]
            document = "\n".join(
                [*_head(project, record, contents.own_name(record)), *lines, "</annotation>"]
            )
            archive.writestr(f"VOC2007/Annotations/{stem}.xml", xml_text(document))
        archive.writestr(f"VOC2007/ImageSets/Main/{split}.txt", "\n".join(listed))


def _head(project: str, record: ImageRecord, name: str) -> list[str]:
    return [
        "<annotation>",
        f"    <folder>{escape(project)}</folder>",
        f"    <filename>{escape(name)}</filename>",
        "    <size>",
        f"        <width>{record.width}</width>",
        f"        <height>{record.height}</height>",
        "        <depth>3</depth>",
        "    </size>",
    ]


def _corners(annotation: Annotation, shape: str) -> tuple[float, float, float, float] | None:
    if shape == "box" and annotation.box is not None:
        return annotation.box.xyxy
    flat = outline(annotation, shape)
    return (min(flat[0::2]), min(flat[1::2]), max(flat[0::2]), max(flat[1::2])) if flat else None


def _object(annotation: Annotation, shape: str) -> list[str]:
    corners = _corners(annotation, shape)
    if corners is None:
        return []
    x1, y1, x2, y2 = corners
    return [
        " <object>",
        f"        <name>{escape(annotation.label)}</name>",
        "        <bndbox>",
        f"            <xmin>{x1}</xmin>",
        f"            <ymin>{y1}</ymin>",
        f"            <xmax>{x2}</xmax>",
        f"            <ymax>{y2}</ymax>",
        "        </bndbox>",
        *_attributes(annotation),
        "    </object>",
    ]


def _attributes(annotation: Annotation) -> list[str]:
    values = load_values(annotation.attributes)
    if not values:
        return []
    lines = ["        <attributes>"]
    for key, value in values.items():
        lines += [
            "            <attribute>",
            f"                <name>{escape(key)}</name>",
            f"                <value>{escape(value_text(value))}</value>",
            "            </attribute>",
        ]
    return [*lines, "        </attributes>"]
