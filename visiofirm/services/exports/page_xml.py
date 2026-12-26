"""PAGE-XML beside each picture: TextRegion, TextLine, Coords, TextEquiv/Unicode and ReadingOrder."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from zipfile import ZipFile

from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text import xml_text
from visiofirm.services.exports.text_regions import corners, in_order, meta_of, transcribed

PAGE_NS = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"


# What would end a value in ``custom``, which has no way to write it: as in an address, "%3B" for ";".
_ENDS = {character: f"%{ord(character):02X}" for character in "%;{}"}


def escaped(value: str) -> str:
    return value.translate(str.maketrans(_ENDS))


def unescaped(value: str) -> str:
    return re.sub("|".join(_ENDS.values()), lambda found: chr(int(found[0][1:], 16)), value)


def write_images(contents: Contents, archive: ZipFile) -> None:
    for split, records in contents.splits.items():
        for record in with_pictures(archive, split, records, contents.own_name):
            document = _page(record, contents.own_name(record), in_order(contents.of(record)))
            archive.writestr(f"{split}/{contents.own_stem(record)}.xml", document)


def _page(record: ImageRecord, name: str, regions: Sequence[Annotation]) -> bytes:
    schema = {"xmlns": PAGE_NS, "xmlns:xsi": XSI_NS, "xsi:schemaLocation": f"{PAGE_NS} pagecontent.xsd"}
    root = ET.Element("PcGts", schema)
    ET.SubElement(ET.SubElement(root, "Metadata"), "Creator").text = "VisioFirm"
    page = ET.SubElement(
        root,
        "Page",
        {
            "imageFilename": name,
            "imageWidth": str(record.width),
            "imageHeight": str(record.height),
        },
    )
    names = [f"r{region.annotation_id or place}" for place, region in enumerate(regions)]
    ordered = [name for name, region in zip(names, regions) if region.reading_order is not None]
    if ordered:
        group = ET.SubElement(ET.SubElement(page, "ReadingOrder"), "OrderedGroup", {"id": "ro1"})
        for place, name in enumerate(ordered):
            ET.SubElement(group, "RegionRefIndexed", {"index": str(place), "regionRef": name})
    for place, (name, region) in enumerate(zip(names, regions)):
        _add_region(page, name, place, region)
    ET.indent(root)
    document = xml_text(ET.tostring(root, encoding="unicode"))
    return f"<?xml version='1.0' encoding='utf-8'?>\n{document}".encode()


def _add_region(page: ET.Element, name: str, place: int, region: Annotation) -> None:
    meta = meta_of(region)
    custom = f"readingOrder {{index:{place};}}"
    for key, value in (*meta.items(), ("label", region.label)):
        if value and key in ("language", "script", "legibility", "granularity", "label"):
            custom += f" {key} {escaped(str(value))};"
    element = ET.SubElement(page, "TextRegion", {"id": name, "custom": custom})
    flat = corners(region)
    points = " ".join(f"{x:.2f},{y:.2f}" for x, y in zip(flat[0::2], flat[1::2]))
    ET.SubElement(element, "Coords", {"points": points})
    if meta["granularity"] in ("word", "line"):
        element = ET.SubElement(element, "TextLine", {"id": f"{name}_l1"})
        ET.SubElement(element, "Coords", {"points": points})
    ET.SubElement(ET.SubElement(element, "TextEquiv"), "Unicode").text = transcribed(region)
