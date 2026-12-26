"""A dataset's or a model's class names, matched with the project's: COCO, VOC and near spellings."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.inference.class_names import model_classes
from visiofirm.services.imports.names import NameMatcher
from visiofirm.services.imports.project import import_annotations

# What RT-DETR's weights call some of COCO's classes.
RTDETR = ["person", "car", "motorbike", "aeroplane", "truck", "dog", "hot dog", "sofa", "pottedplant"]
RTDETR += ["diningtable", "tvmonitor", "cell phone", "sports ball", "traffic light"]


@pytest.mark.parametrize(
    ("theirs", "ours"),
    [
        ("motorbike", "motorcycle"),
        ("aeroplane", "airplane"),
        ("sofa", "couch"),
        ("tvmonitor", "tv"),
        ("diningtable", "dining table"),
        ("pottedplant", "Potted Plant"),
    ],
)
def test_coco_and_voc_names_are_one_class_both_ways(theirs: str, ours: str) -> None:
    assert NameMatcher(["car", ours]).match(theirs) == ours
    assert NameMatcher(["car", theirs]).match(ours) == theirs
    assert model_classes(RTDETR, [ours]) == {theirs: ours}


def test_an_exact_name_wins() -> None:
    matcher = NameMatcher(["sofa", "couch", "Couch"])
    assert [matcher.match(n) for n in ("couch", "Couch", "sofa")] == ["couch", "Couch", "sofa"]
    assert model_classes(RTDETR, ["couch", "sofa"]) == {"sofa": "sofa"}


def test_two_classes_of_a_source_never_become_one() -> None:
    matcher = NameMatcher(["couch", "class_10"])
    names = matcher.among(["sofa", "couch", "class_10", "class_11", None])
    found = [names.match(n) for n in ("couch", "sofa", "class_10", "class_11")]
    assert found == ["couch", None, "class_10", None]
    # Alone in its file, the synonym is the class.
    assert matcher.among(["sofa", "chair"]).match("sofa") == "couch"
    # A hot dog is no dog, and a car is neither of two kinds of car.
    assert model_classes(RTDETR, ["dog"]) == {"dog": "dog"}
    assert model_classes(RTDETR, ["red car", "blue car"]) == {}


def test_a_models_class_is_found_by_part_of_its_name() -> None:
    assert model_classes(RTDETR, ["phone", "ball", "cars", "delivery truck", "table"]) == {
        "cell phone": "phone",
        "sports ball": "ball",
        "car": "cars",
        "truck": "delivery truck",
        "diningtable": "table",
    }


def test_rtdetr_detects_under_the_projects_names() -> None:
    torch = pytest.importorskip("torch")
    from visiofirm.inference.device import DevicePolicy
    from visiofirm.inference.rtdetr import RTDetr

    class Processor:
        def __call__(self, **_: object) -> SimpleNamespace:
            return SimpleNamespace(to=lambda _device: {})

        def post_process_object_detection(self, *_: object, **__: object) -> list[dict[str, object]]:
            boxes = torch.tensor([[10.0 * i, 5.0, 10.0 * i + 8, 20.0] for i in range(3)])
            return [
                {"boxes": boxes, "scores": torch.tensor([0.9, 0.8, 0.7]), "labels": torch.tensor([2, 7, 5])}
            ]

    detector = RTDetr.__new__(RTDetr)
    detector.policy = DevicePolicy.resolve("cpu")
    detector.model_id = "fake"
    detector._processor = Processor()
    detector._model = lambda **_: None
    detector._names = dict(enumerate(RTDETR))
    found = detector.detect(Image.new("RGB", (100, 50)), ["motorcycle", "couch", "car"], 0.5)
    assert [d.label for d in found] == ["motorcycle", "couch"], "the dog is nobody's"


def _coco(*categories: str) -> str:
    return json.dumps(
        {
            "images": [{"id": 1, "file_name": "a.png", "width": 100, "height": 80}],
            "categories": [{"id": i, "name": name} for i, name in enumerate(categories, 1)],
            "annotations": [
                {"id": i, "image_id": 1, "category_id": i, "bbox": [10 * i, 10, 8, 8]}
                for i in range(1, len(categories) + 1)
            ],
        }
    )


def _labelme(*labels: str) -> str:
    shapes = [
        {"label": name, "shape_type": "rectangle", "points": [[10 * i, 10], [10 * i + 8, 18]]}
        for i, name in enumerate(labels, 1)
    ]
    return json.dumps({"shapes": shapes, "imagePath": "a.png", "imageHeight": 80, "imageWidth": 100})


@pytest.mark.parametrize(
    ("alone", "both"),
    [
        ({"a.json": _coco("sofa", "motorbike")}, {"a.json": _coco("sofa", "couch")}),
        ({"a.json": _labelme("sofa", "motorbike")}, {"a.json": _labelme("sofa", "couch")}),
        (
            {"data.yaml": "names: [sofa, motorbike]\n", "a.txt": "0 .5 .5 .1 .1\n1 .3 .3 .1 .1\n"},
            {"data.yaml": "names: [sofa, couch]\n", "a.txt": "0 .5 .5 .1 .1\n1 .3 .3 .1 .1\n"},
        ),
    ],
    ids=["coco", "labelme", "yolo"],
)
def test_an_import_takes_a_synonym_unless_the_class_is_there_too(
    tmp_path: Path, alone: dict[str, str], both: dict[str, str]
) -> None:
    def imported(files: dict[str, str]) -> list[str]:
        folder = f"names-{uuid.uuid4().hex[:8]}"
        repo = ProjectRepository.create(
            tmp_path / folder, name=folder, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
        )
        repo.classes.add(["couch", "motorcycle"])
        repo.images_dir.mkdir(parents=True, exist_ok=True)
        path = repo.images_dir / "a.png"
        Image.fromarray(np.zeros((80, 100, 3), dtype=np.uint8)).save(path)
        repo.images.add([(str(path.resolve()), 100, 80)])
        source = tmp_path / f"{folder}-files"
        source.mkdir()
        for filename, text in files.items():
            (source / filename).write_text(text)
        import_annotations(repo, source)
        [image] = repo.images.all()
        return sorted(a.label for a in repo.annotations.of_image(image.image_id))

    assert imported(alone) == ["couch", "motorcycle"]
    assert imported(both) == ["couch"]
