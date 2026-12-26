"""Annotation files as other programs write them, with entries that are broken in one way each.

By annotation type, medium and format: the text of every file of an upload. The pictures are those of
``pictures`` and the videos those of ``video_shapes``.
"""

from __future__ import annotations

import json

from formats.shapes import FORMULA, RESEARCH, SKELETONS, TWO_LINES, VALUES
from visiofirm.domain import Media

PLAIN, EMPTY, CLIP = "plain.png", "nothing drawn.png", "a & b, 'c'.mp4"
SIZE = {"width": 32, "height": 24}
_ALL_VALUES = VALUES | {"unknown": 1, "score": "2.5"}  # one the class has not, and a number as a text


def _coco(*annotations: object) -> str:
    """Two pictures, one that the project has not and one in a folder; two classes, and one it has not."""
    names = {7: RESEARCH.upper(), 9: "=2+3", 4: "zebra"}
    shown = {1: PLAIN, 2: EMPTY, 3: "elsewhere.png", 4: f"val/{EMPTY}"}
    document = {
        "images": [{"id": number, "file_name": name, **SIZE} for number, name in shown.items()],
        "categories": [{"id": number, "name": name} for number, name in names.items()],
        "annotations": [{"image_id": 1, "category_id": 7} | dict(a) if a else a for a in annotations],
    }
    return json.dumps(document)


_SQUARE = [2, 3, 12, 3, 12, 13, 2, 13]
_COCO_BOXES = _coco(
    {"bbox": [1, 2.5, 10, 7], "attributes": _ALL_VALUES},
    {"bbox": [0, 0, 32, 24], "category_id": 9, "image_id": 2, "segmentation": [_SQUARE]},
    {"bbox": [-4, 20, 10, 10]},  # partly outside
    {"bbox": [1, 2, 3]},
    {"bbox": [1, 2, 0, 5]},
    {"segmentation": [_SQUARE]},
    {"bbox": [1, 2, 3, 4], "category_id": 4},
    {"bbox": [1, 2, 3, 4], "image_id": 3},
    {"bbox": [1, 2, 3, 4], "image_id": 4},
    {"bbox": [1, 2, 3, 4], "category_id": None},
    {"bbox": [1, 2, 3, 4], "image_id": None},
    None,
)
_COCO_POLYGONS = _coco(
    {"segmentation": [_SQUARE, [20, 3, 30, 3, 25, 9]], "attributes": _ALL_VALUES},
    {"segmentation": _SQUARE, "category_id": 9, "image_id": 2},  # one ring, not in a list
    {"segmentation": [[1, 2, 3, 4]]},
    {"segmentation": [[1, 2, 3, 4, 5, 6, 7]]},
    {"segmentation": {"size": [24, 32], "counts": [0, 768]}, "bbox": [0, 0, 32, 24]},
)
_COCO_MASKS = _coco(
    {"segmentation": {"size": [24, 32], "counts": [24, 48, 696]}},
    {"segmentation": [_SQUARE], "category_id": 9},  # what the first one covers stays with that
    {"segmentation": [[20, 3, 30, 3, 25, 9]], "image_id": 4},
    {"segmentation": {"size": [24, 32], "counts": [24, 48, 6]}},
    {"segmentation": {"size": [32, 24], "counts": [24, 48, 696]}},
    {"segmentation": {"size": [24, 32], "counts": "abc"}},
)
_COCO_POSES = _coco(
    {"keypoints": [4, 5, 2, 6, 7, 1, 0, 0, 0], "bbox": [1, 2, 20, 20], "attributes": _ALL_VALUES},
    {"keypoints": [4, 5, 2, 6, 7, 2], "category_id": 9, "image_id": 2},
    {"keypoints": [4, 5, 2, 6, 7, 2]},  # a point too few for the skeleton
    {"keypoints": [4, 5, 2, 6]},
    {"bbox": [1, 2, 20, 20]},
)
_COCO_LINES = _coco(
    {"segmentation": [[2, 3, 14, 4.5, 12, 16]], "attributes": _ALL_VALUES},
    {"segmentation": [[2, 3, 14, 4]], "category_id": 9, "image_id": 2},
    {"segmentation": [[2, 3]]},
)
_COCO_POINTS = _coco(
    {"keypoints": [4, 5.5, 2], "attributes": _ALL_VALUES},
    {"keypoints": [4, 5, 1], "category_id": 9, "image_id": 2},
    {"keypoints": [4, 5]},
)
_COCO_TEXT = _coco(
    {"bbox": [1, 2, 10, 7], "utf8_string": "one\ntwo", "language": "de", "reading_order": 2},
    {"polygon": [2, 3, 12, 5, 11, 13], "text": "a triangle", "legibility": "partly", "reading_order": 2},
    {"polygon": _SQUARE, "utf8_string": "upright", "script": "handwritten", "granularity": "word"},
    {"segmentation": [[2, 3, 12, 5, 10, 13, 1, 11]], "utf8_string": "###", "category_id": 4, "image_id": 2},
    {"polygon": [[2, 3], [12, 5], [11, 13]], "utf8_string": "pairs", "image_id": 2},
    {"bbox": [1, 2, 10], "utf8_string": "no shape"},
    {"utf8_string": "elsewhere", "bbox": [1, 2, 3, 4], "image_id": 3},
    None,
)

_YAML = "names:\n  0: zebra\n  1: '=2+3'\n  5: 'r&d <X>, \"1\"'\n"


def _cvat(*shapes: str, picture: str = PLAIN) -> str:
    inside = "\n".join(shapes)
    return f"""<?xml version="1.0"?>
<annotations><version>1.1</version>
<image id="0" name="folder/{picture}" width="32" height="24">
{inside}
</image>
<image id="1" name="elsewhere.png"><box label="=2+3" xtl="1" ytl="1" xbr="2" ybr="2"/></image>
</annotations>"""


_LABEL = 'label="R&amp;D &lt;x&gt;, &quot;1&quot;"'
_CVAT_VALUES = """<attribute name="difficult">yes</attribute><attribute name="colour">a, "b"</attribute>
<attribute name="tags">x|y,=1</attribute><attribute name="score">3</attribute>
<attribute name="note"></attribute><attribute name="unknown">1</attribute>"""
_CVAT_SHAPES = _cvat(
    f'<box {_LABEL} xtl="12.5" ytl="3" xbr="2" ybr="10">{_CVAT_VALUES}</box>',
    '<box label="=2+3" xtl="1" ytl="x" xbr="2" ybr="2"/>',
    '<box label="zebra" xtl="1" ytl="1" xbr="2" ybr="2"/>',
    f'<polygon {_LABEL} points="2,3;12.5,3;12,13">{_CVAT_VALUES}</polygon>',
    '<polygon label="=2+3" points="2,3;12.5,3"/>',
    '<polygon label="=2+3" points="2,3;12.5;1,1"/>',
    f'<polyline {_LABEL} points="2,3;12.5,3;12,13">{_CVAT_VALUES}</polyline>',
    '<polyline label="=2+3" points="2,3"/>',
    f'<points {_LABEL} points="2,3;12.5,3">{_CVAT_VALUES}</points>',
    '<points label="=2+3" points=""/>',
    f"""<skeleton {_LABEL}><points label="=right 🚗" points="5,6"/>
<points label="top, &quot;1&quot;" occluded="1" points="1,2"/><points label="nose" points="9,9"/>
{_CVAT_VALUES}</skeleton>""",
    '<skeleton label="=2+3"><points label="b" outside="1" points="1,2"/></skeleton>',
    '<ellipse label="=2+3" cx="1" cy="2" rx="3" ry="4"/>',
)
_CVAT_TRACKS = f"""<annotations><meta><task><name>{CLIP.replace("&", "&amp;")}</name></task></meta>
<track id="0" {_LABEL}>
<box frame="7" xtl="4" ytl="5" xbr="14" ybr="25"><attribute name="score">4.5</attribute></box>
<box frame="2" xtl="1" ytl="2" xbr="11" ybr="22">{_CVAT_VALUES}</box>
<box frame="9" outside="1" xtl="1" ytl="2" xbr="11" ybr="22"/>
<box frame="60" xtl="1" ytl="2" xbr="11" ybr="22"/>
</track>
<track id="1" label="zebra"><box frame="1" xtl="1" ytl="2" xbr="11" ybr="22"/></track>
<track id="2" label="=2+3"><polygon frame="3" points="1,2;30,4;20,30"/></track>
<track id="3" label="=2+3"/>
</annotations>"""


def _studio(*regions: tuple[str, object], values: object = None) -> str:
    """One task with these regions, the first of them again as a model's, and tasks that are broken."""
    result = [{"type": kind, "value": value} for kind, value in regions]
    first = {**result[0], "meta": {"attributes": values or _ALL_VALUES}}
    guesses = [{**result[0], "score": 1.5}, result[0], {**result[0], "score": "high"}]
    task = {
        "data": {"image": f"https://host/a%20b/{PLAIN}?token=1"},
        "annotations": [{"result": [first, *result[1:], {"type": "brush"}, 5]}, "broken"],
        "predictions": [{"score": 0.25, "result": guesses}],
    }
    unknown = {"data": {"image": "elsewhere.png"}, "annotations": [{"result": result[:1]}]}
    escaped = {
        "data": {"image": "/data/local-files/?d=x/nothing%20drawn.png"},
        "annotations": [{"result": result[:1]}],
    }
    return json.dumps([task, unknown, escaped, "broken"])


_BOX = {"x": 25, "y": 50, "width": 12.5, "height": 25, "rotation": 30, "rectanglelabels": [RESEARCH]}
_CORNERS = [[0, 0], [50, 25], [25, 75]]


def _labelme(*shapes: object, picture: str = PLAIN, **more: object) -> str:
    return json.dumps({"version": "5.0", "imagePath": f"..\\\\{picture}", "shapes": shapes, **more})


def _labelme_shape(shape: str, points: object, label: str = RESEARCH, **more: object) -> object:
    return {"label": label, "shape_type": shape, "points": points, "group_id": None, **more}


_LABELME = {
    "plain.json": _labelme(
        _labelme_shape("rectangle", [[12, 3], [2, 13.5]], flags={"difficult": True, "unknown": True}),
        _labelme_shape("polygon", [[2, 3], [12, 3], [7, 13]], attributes=_ALL_VALUES),
        _labelme_shape("linestrip", [[2, 3], [12, 3], [7, 13]], attributes=_ALL_VALUES),
        _labelme_shape("point", [[2, 3.5]], attributes=_ALL_VALUES),
        _labelme_shape("circle", [[2, 3], [5, 5]]),
        _labelme_shape("rectangle", [[2, 3]], FORMULA),
        _labelme_shape("polygon", [[2, 3], [5]], FORMULA),
        _labelme_shape("rectangle", [[1, 1], [2, 2]], "zebra"),
        7,
    ),
    "nothing drawn.json": _labelme(
        _labelme_shape("rectangle", [[1, 1], [2, 2]], FORMULA), picture="renamed.png"
    ),
    "elsewhere.json": _labelme(_labelme_shape("point", [[1, 1]]), picture="elsewhere.png"),
}

_DOTA = """imagesource:GoogleEarth
gsd:0.15
2 3 12 3 12 13 2 13 r&d_<x>,_"1" 1
4 0 8 4 4 8 0 4 =2+3 2
2 3 12 3 12 13 2 13 zebra 0
2 3 12 3 12 13 2 =2+3 0
"""

_PAGE = f"""<PcGts xmlns="http://schema.primaresearch.org/PAGE/gts/pagecontent/2019-07-15">
<Page imageFilename="{PLAIN}" imageWidth="32" imageHeight="24">
<ReadingOrder><OrderedGroup id="g"><RegionRefIndexed index="1" regionRef="a"/>
<RegionRefIndexed index="0" regionRef="b"/></OrderedGroup></ReadingOrder>
<TextRegion id="a" custom="language de; script handwritten; label =2+3;"><Coords points="1,2 11,2 11,9 1,9"/>
<TextLine id="a1"><Coords points="1,2 11,2 11,5 1,5"/><TextEquiv><Unicode> one </Unicode></TextEquiv></TextLine>
<TextLine id="a2"><Word id="w1"><TextEquiv><Unicode>two</Unicode></TextEquiv></Word>
<Word id="w2"><TextEquiv><Unicode>three</Unicode></TextEquiv></Word></TextLine></TextRegion>
<TextRegion id="b" custom="label zebra; legibility partly;"><Coords points="1,2 11,4 x,1 9,9"/>
<TextEquiv><Unicode>=block</Unicode></TextEquiv></TextRegion>
<TextRegion id="c"><Coords points="1,2 11,4"/></TextRegion>
<TextRegion id="d"/>
</Page></PcGts>"""

_PADDLE = f"""somewhere\\det\\{PLAIN}\t[{{"transcription": "tilted", "points": [[2, 3], [12, 5], [11, 13], [1, 11]]}}, 5]
{EMPTY}\t{{"text": "alone", "points": [[2, 3], [12, 3], [12, 13], [2, 13]]}}
elsewhere.png\t[]
{EMPTY}\t[broken
{PLAIN}\t[{{"transcription": "###", "points": [[1, 1], [5, 1], [5, 4], [1, 4]]}}, {{"points": 3}}]
"""

_POSE = " ".join(["0.5 0.5 0.25 0.5", "0.25 0.5 2", "0.75 0.125 1", "0 0 0"])

FOREIGN: dict[tuple[str, Media, str], dict[str, str]] = {
    ("box", "image", "COCO"): {
        "instances.json": _COCO_BOXES,
        "captions.json": json.dumps({"annotations": [{"image_id": 1, "caption": "a cat"}]}),
        "list.json": "[]",
        "broken.json": '{"images": [',
    },
    ("box", "image", "YOLO"): {
        "data.yaml": _YAML,
        "labels/plain.txt": "1 0.5 0.5 0.25 0.5\n5 0.1 0.1 0.2 0.1 0.2 0.3 0.1 0.3\n0 0.5 0.5 0.1 0.1\n"
        "2 0.5 0.5 0.1 0.1\n1 0.5 0.5 0.1\nx 1 1 1 1\n1 0.5 0.5 a 0.1\n1 0.5 0.5 0 0.1\n",
        "labels/Nothing Drawn.TXT": "\n1 0.5 0.5 1 1\n",
        "readme.txt": "1 0.5 0.5 1 1\n",
    },
    ("box", "image", "YOLO-without-names"): {
        "data.yml": "nc: 3\n",
        "plain.txt": "0 0.5 0.5 0.25 0.5\n2 0.5 0.5 0.5 0.5\n4 0.5 0.5 0.5 0.5\n-1 0.5 0.5 0.5 0.5\n",
    },
    ("box", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES, "other.xml": "<a/>", "bad.xml": "<a>"},
    ("box", "image", "LABEL_STUDIO"): {"export.json": _studio(("rectanglelabels", _BOX))},
    ("box", "image", "LABELME"): _LABELME,
    ("box", "video", "CVAT_XML"): {
        "annotations.xml": _CVAT_TRACKS,
        "unknown.xml": "<annotations><meta><task><name>other.mp4</name></task></meta></annotations>",
    },
    ("obb", "image", "YOLO"): {
        "data.yaml": _YAML,
        "plain.txt": "1 0.125 0 0.25 0.166667 0.125 0.333333 0 0.166667\n5 0.5 0.5 0.25 0.5\n1 0.1 0.2 0.3 0.4 0.5\n",
    },
    ("obb", "image", "DOTA"): {"labelTxt/plain.txt": _DOTA, "labelTxt/elsewhere.txt": _DOTA},
    ("obb", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES},
    ("obb", "image", "LABEL_STUDIO"): {"export.json": _studio(("rectanglelabels", _BOX))},
    ("polygon", "image", "COCO"): {"instances.json": _COCO_POLYGONS},
    ("polygon", "image", "YOLO"): {
        "data.yaml": _YAML,
        "plain.txt": "1 0.125 0 0.25 0.2 0.125 0.3\n5 0.5 0.5 0.25 0.5\n1 0.1 0.2 0.3 0.4 0.5\n",
    },
    ("polygon", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES},
    ("polygon", "image", "LABEL_STUDIO"): {
        "export.json": _studio(
            ("polygonlabels", {"points": _CORNERS, "polygonlabels": [RESEARCH]}),
            ("polygonlabels", {"points": _CORNERS[:2], "polygonlabels": [FORMULA]}),
            ("polygonlabels", {"points": [[1]], "polygonlabels": [FORMULA]}),
            ("polygonlabels", {"points": _CORNERS, "polygonlabels": ["zebra"]}),
            ("rectanglelabels", _BOX),
        )
    },
    ("polygon", "image", "LABELME"): _LABELME,
    ("classification", "image", "LABEL_STUDIO"): {
        "export.json": _studio(
            ("choices", {"choices": [RESEARCH, FORMULA]}),
            ("choices", {"choices": []}),
            ("choices", {"choices": [TWO_LINES]}),
        )
    },
    ("mask", "image", "COCO"): {"instances.json": _COCO_MASKS},
    ("keypoints", "image", "COCO"): {"person_keypoints.json": _COCO_POSES},
    ("keypoints", "image", "YOLO"): {
        "data.yaml": _YAML,
        "plain.txt": f"5 {_POSE}\n1 0.5 0.5 0.25 0.5 0.25 0.5 0.5 0.75\n5 0.5 0.5 0.25 0.5 0.1\n",
    },
    ("keypoints", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES},
    ("polyline", "image", "COCO"): {"instances.json": _COCO_LINES},
    ("polyline", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES},
    ("polyline", "image", "LABEL_STUDIO"): {
        "export.json": _studio(
            ("polyline", {"points": _CORNERS, "polylinelabels": [RESEARCH]}),
            ("polyline", {"points": _CORNERS[:1], "polylinelabels": [FORMULA]}),
        )
    },
    ("polyline", "image", "LABELME"): _LABELME,
    ("point", "image", "COCO"): {"instances.json": _COCO_POINTS},
    ("point", "image", "CVAT_XML"): {"annotations.xml": _CVAT_SHAPES},
    ("point", "image", "LABEL_STUDIO"): {
        "export.json": _studio(("keypointlabels", {"x": 25, "y": 50, "keypointlabels": [RESEARCH]}))
    },
    ("point", "image", "LABELME"): _LABELME,
    ("text_region", "image", "COCO_TEXT"): {"coco_text.json": _COCO_TEXT, "list.json": "[]"},
    ("text_region", "image", "ICDAR"): {
        "plain.txt": "2,3,12,3,12,13,2,13,a, b\n2 3 12 5 11 13 1 11 with spaces\n1 2 11 9 four numbers\nbroken\n",
        "nothing drawn.txt": "nothing\n",
    },
    ("text_region", "image", "PAGE_XML"): {"plain.xml": _PAGE, "other.xml": "<a/>", "bad.xml": "<a>"},
    ("text_region", "image", "PADDLEOCR"): {"det_gt.txt": _PADDLE, "rec_gt.txt": f"{PLAIN}\tnot read\n"},
}
assert len(SKELETONS[RESEARCH].points) == 3  # as many as the poses above have
