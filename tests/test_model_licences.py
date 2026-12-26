"""The default model stack is permissively licensed; Ultralytics stays opt-in."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from visiofirm.inference import registry

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_licences import offending  # noqa: E402


def test_the_licence_check_allows_ultralytics_only_under_its_own_extra() -> None:
    metadata = "\n".join(
        [
            "Metadata-Version: 2.1",
            "Name: visiofirm",
            'Requires-Dist: transformers>=5; extra == "inference"',
            'Requires-Dist: ultralytics>=8; extra == "ultralytics"',
            'Requires-Dist: ultralytics>=8; extra == "all"',
            "Requires-Dist: ultralytics>=8",
        ]
    )
    assert offending(metadata) == ['ultralytics>=8; extra == "all"', "ultralytics>=8"]


def test_the_default_segmenter_needs_no_ultralytics() -> None:
    sam2 = next(spec for spec in registry.SEGMENTERS if spec.name == "sam2")
    assert "ultralytics" not in sam2.requires
    assert all(name.startswith("rtdetr-v2-") for name in registry.DETECTORS)


@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="needs the inference extra")
def test_legacy_sam_weight_names_map_to_hub_checkpoints() -> None:
    from visiofirm.inference.hub import DEFAULT_SAM2, sam2_checkpoint

    assert sam2_checkpoint("sam2.1_t.pt") == DEFAULT_SAM2
    assert sam2_checkpoint("sam2_l.pt") == "facebook/sam2-hiera-large"
    assert sam2_checkpoint("/models/my-sam") == "/models/my-sam"


def test_yolo_depth_models_are_hidden_without_the_extra(monkeypatch) -> None:
    from visiofirm.inference import depth

    monkeypatch.setattr(depth, "ultralytics_installed", lambda: False)
    names = [spec.name for spec in depth.available_models()]
    assert names and all(name.startswith("moge-") for name in names)
    assert depth.DEFAULT_MODEL in names

    monkeypatch.setattr(depth, "ultralytics_installed", lambda: True)
    assert len(depth.available_models()) == len(depth.DEPTH_MODELS)


def test_the_ocr_engines_are_permissively_licensed_with_rapidocr_default() -> None:
    engines = {spec.name: spec for spec in registry.OCR_ENGINES}
    assert set(engines) == {"rapidocr", "doctr", "tesseract"}
    assert engines["rapidocr"].default and "rapidocr" in engines["rapidocr"].requires
    assert "onnxruntime" in engines["rapidocr"].requires
    for spec in engines.values():
        assert spec.licence.startswith("Apache-2.0"), spec
    assert engines["tesseract"].binary == "tesseract"
    # EasyOCR (CRAFT weights unlicensed) and Surya (OpenRAIL-M weights) are not shipped.
    assert not {"easyocr", "surya", "surya-ocr"} & set(engines)
    assert registry.resolve_ocr("rapidocr") == "rapidocr"
    from visiofirm.errors import ValidationFailed

    with pytest.raises(ValidationFailed):
        registry.resolve_ocr("surya")


@pytest.mark.parametrize(
    ("engine", "remedy"),
    [
        ("rapidocr", "pip install 'visiofirm[ocr]'"),
        ("doctr", "pip install 'visiofirm[doctr]'"),
        ("tesseract", "install tesseract (e.g. apt install tesseract-ocr)"),
    ],
)
def test_an_ocr_engine_that_is_not_there_names_what_installs_it(
    engine: str, remedy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = next(spec for spec in registry.OCR_ENGINES if spec.name == engine)
    monkeypatch.setattr(registry.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(registry.shutil, "which", lambda name: None)
    assert spec.hint() == remedy
    monkeypatch.setattr(registry.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(registry.shutil, "which", lambda name: name)
    assert spec.hint() is None


def test_the_model_catalogue_lists_the_ocr_engines() -> None:
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Ocr", "Lic", "ocrlic", "ocrlic@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("ocrlic").id)
    with TestClient(visiofirm.create_app()) as test:
        found = test.get("/api/v1/models", headers={"Authorization": f"Bearer {key}"})
        assert found.status_code == 200, found.text
        ocr = {item["name"]: item for item in found.json()["ocr"]}
        assert set(ocr) >= {"rapidocr", "doctr", "tesseract"}
        assert ocr["rapidocr"]["default"] is True and "Apache-2.0" in ocr["rapidocr"]["licence"]
        assert ocr["tesseract"]["runtime"] == "system binary"


def test_tracking_names_only_known_sam2_checkpoints():
    import pytest

    from visiofirm.errors import ValidationFailed
    from visiofirm.inference.tracking.methods import TrackSettings

    assert TrackSettings(method="sam2", sam_model="sam2.1_s.pt").sam_model == "sam2.1_s.pt"
    for unknown in ("someone/huge-model", "/srv/other/model"):
        with pytest.raises(ValidationFailed):
            TrackSettings(method="sam2", sam_model=unknown)
