"""What this server can run on, and the models it can run."""

from __future__ import annotations

import importlib.util

from visiofirm.config import Gpu
from visiofirm.inference.depth import DEFAULT_MODEL, available_models
from visiofirm.inference.registry import DETECTORS, OCR_ENGINES, SEGMENTERS, SEMANTIC_MODELS
from visiofirm.inference.weights import catalogue
from visiofirm.schemas.predictions import BackendInfo, DeviceInfo, ModelCatalog, OcrEngineInfo
from visiofirm.schemas.scenes import DepthModelOut
from visiofirm.schemas.tracks import TrackingOptions


def _device_description() -> tuple[str, Gpu | None]:
    """Resolved device, and the GPU this server has.

    A platform-only install has no torch, so this answers rather than raising:
    the model page still has to render.
    """
    if importlib.util.find_spec("torch") is None:
        return "unavailable (install 'visiofirm[inference]' to run models)", None
    from visiofirm.inference.device import DevicePolicy, server_gpu

    return DevicePolicy.resolve().describe(), server_gpu()


def devices() -> DeviceInfo:
    description, gpu = _device_description()
    return DeviceInfo(
        device=description,
        cuda_available=gpu == "cuda",
        gpu=gpu,
        inference_installed=importlib.util.find_spec("torch") is not None,
    )


def tracking_options() -> TrackingOptions:
    from visiofirm.inference.hub import SAM2_MODELS
    from visiofirm.inference.opencv_build import repair_command
    from visiofirm.inference.tracking.methods import available_methods
    from visiofirm.inference.tracking.opencv import OPENCV_TRACKERS, missing_trackers

    methods = available_methods()
    missing = missing_trackers()
    _, gpu = _device_description()
    return TrackingOptions(
        methods=methods,
        opencv_trackers=list(OPENCV_TRACKERS),
        opencv_missing=missing,
        opencv_hint=repair_command() if missing else None,
        sam_models=list(SAM2_MODELS) if "sam2" in methods else [],
        cuda_available=gpu == "cuda",
        gpu=gpu,
    )


def models() -> ModelCatalog:
    description, _ = _device_description()
    transformers_ok = importlib.util.find_spec("transformers") is not None
    hub = {"detect": list(DETECTORS), "semantic": list(SEMANTIC_MODELS)} if transformers_ok else {}
    return ModelCatalog(
        segmenters=[
            BackendInfo(
                name=spec.name,
                available=spec.is_available,
                description=spec.description,
                missing=spec.missing,
            )
            for spec in SEGMENTERS
        ],
        # RT-DETRv2 and the Hub's semantic models need only transformers; the
        # rest are Ultralytics weights, listed when that extra is installed.
        detectors={
            task: [*hub.get(task, []), *catalogue(task)]
            for task in ("detect", "segment", "obb", "classify", "pose", "semantic")
        },
        # Grounding DINO is addressed by size, the rest by weight name.
        open_vocabulary=[*(("tiny", "base") if transformers_ok else ()), *catalogue("open_vocabulary")],
        ocr=[
            OcrEngineInfo(
                name=spec.name,
                label=spec.label,
                licence=spec.licence,
                runtime=spec.runtime,
                description=spec.description,
                available=spec.is_available,
                missing=spec.missing,
                default=spec.default,
            )
            for spec in OCR_ENGINES
        ],
        device=description,
    )


def depth_models() -> list[DepthModelOut]:
    """Every depth model this install can run, best first.

    The client needs more than the names: whether a model infers the camera
    decides whether the field-of-view control is worth showing at all.
    """
    return [
        DepthModelOut(
            name=spec.name,
            label=spec.label,
            backend=spec.backend,
            parameters_m=spec.parameters_m,
            predicts_intrinsics=spec.predicts_intrinsics,
            note=spec.note,
            default=spec.name == DEFAULT_MODEL,
        )
        for spec in available_models()
    ]
