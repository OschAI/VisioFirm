"""Wire contracts for predictions: running a model, storing and accepting suggestions, and what this host can run."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.config import DevicePreference, Gpu
from visiofirm.schemas.annotations import AnnotationIn, Granularity
from visiofirm.schemas.base import BOX_THRESHOLD, Confidence, Schema

# Whose models: those a job can use, or those the server itself has for a click or one image.
ModelsOn = Literal["jobs", "server"]


class PredictionsPut(Schema):
    predictions: list[AnnotationIn] = Field(default_factory=list)
    replace: bool = Field(default=True, description="Drop this image's earlier suggestions first.")
    origin: str | None = Field(
        default=None, max_length=120, description="Provenance to record; defaults to the caller."
    )
    run_id: str | None = Field(
        default=None,
        max_length=32,
        description="Attach these suggestions to an existing run; omitted, a new run is recorded for this write.",
    )


class PreannotateRequest(Schema):
    mode: Literal["zero-shot", "custom-model", "clip", "ocr"] = "zero-shot"
    engine: str = Field(
        default="auto",
        description="OCR mode only: 'auto' (RapidOCR when installed), 'rapidocr', 'doctr' or 'tesseract'.",
    )
    languages: list[str] | None = Field(
        default=None, description="OCR mode only: BCP-47 language codes; the task's default when omitted."
    )
    granularity: Granularity = Field(default="line", description="OCR mode only: word, line or block.")
    model: str = Field(
        default="tiny",
        max_length=4096,
        description="'tiny'/'base' for Grounding DINO, an RT-DETRv2 name ('rtdetr-v2-r18' …), on a Semantic "
        "Segmentation project a scene model ('eomt-small-coco', 'eomt-large-ade', 'upernet-convnext-tiny', "
        "'segformer-b0-ade'), or with the ultralytics extra a YOLO weight name or path.",
    )
    device: DevicePreference = "auto"
    box_threshold: Confidence = BOX_THRESHOLD
    segmenter: str = Field(
        default="auto", description="Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny."
    )
    images: list[str] | None = Field(
        default=None,
        max_length=10_000,
        description="Only these files (annotated or not; their earlier suggestions are replaced). "
        "Omit for every image with neither annotations nor suggestions.",
    )
    classes: list[str] | None = Field(default=None, description="Only these project classes.")
    prompt_map: dict[str, str] | None = Field(
        default=None, description="Detector phrase per class, e.g. {'worker': 'person wearing a hard hat'}."
    )
    task: str | None = Field(
        default=None,
        max_length=64,
        description="The task to fill (its key); the project's first when omitted.",
    )


class AcceptPredictionsRequest(Schema):
    min_confidence: Confidence | None = Field(
        default=None,
        description="Only suggestions this sure. 0.5 when left out; no limit when ``annotation_ids`` names them.",
    )
    video_id: int | None = None
    images: list[str] | None = Field(default=None, description="Only suggestions on these files.")
    annotation_ids: list[int] | None = Field(default=None, description="Only these suggestions.")
    origin: str | None = Field(
        default=None, description="Only suggestions from this origin; '*' is a wildcard."
    )
    classes: list[str] | None = Field(default=None, description="Only suggestions of these classes.")
    run_id: str | None = Field(default=None, description="Only suggestions from this run.")
    dry_run: bool = Field(default=False, description="Report what would be accepted and change nothing.")


class BackendInfo(Schema):
    name: str
    available: bool
    description: str
    missing: list[str] = Field(default_factory=list)


class OcrEngineInfo(Schema):
    """One local OCR engine: its licence, runtime and whether it can run here."""

    name: str
    label: str
    licence: str
    runtime: str
    description: str
    available: bool
    missing: list[str] = Field(default_factory=list)
    default: bool = False


class ModelCatalog(Schema):
    segmenters: list[BackendInfo]
    detectors: dict[str, list[str]] = Field(
        description="Published weights per task: detect, segment, obb, classify, semantic.",
    )
    open_vocabulary: list[str] = Field(
        default_factory=list,
        description="Zero-shot detectors addressed by name rather than a weight file.",
    )
    ocr: list[OcrEngineInfo] = Field(
        default_factory=list, description="Local OCR engines, default first: RapidOCR, docTR, Tesseract."
    )
    device: str = Field(description="Resolved device and precision for this host.")
    workers: int | None = Field(
        default=None,
        description="How many workers there are for this, where jobs go to workers: listed is what all of them "
        "have. 0: none is running. Null: the server runs the jobs itself, or was asked about itself.",
    )


class DeviceInfo(Schema):
    device: str = Field(description="Resolved device and precision for this host.")
    cuda_available: bool
    gpu: Gpu | None = Field(
        default=None, description="The GPU this host has: NVIDIA's (cuda), Apple's (mps) or none."
    )
    inference_installed: bool
    workers: int | None = Field(
        default=None,
        description="How many workers there are for this, where jobs go to workers: listed is what all of them "
        "have. 0: none is running. Null: the server runs the jobs itself, or was asked about itself.",
    )


class Accepted(Schema):
    accepted: int = Field(description="Suggestions accepted as annotations.")
    dry_run: bool = False
    would_accept: int | None = None
