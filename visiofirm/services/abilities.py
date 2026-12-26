"""What a job can use: what the workers have, where the jobs go to workers, and else what this process has.

A job may land on any worker of its pool, so it can count on what all of them have.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TypeVar

from visiofirm.inference.registry import OCR_PREFERENCE
from visiofirm.schemas.predictions import BackendInfo, DeviceInfo, ModelCatalog, OcrEngineInfo
from visiofirm.services import server_info
from visiofirm.services.jobs import JobBackend
from visiofirm.services.scenes.support import missing_modules
from visiofirm.services.worker_roster import Abilities

NO_WORKER = "no worker is running"

Info = TypeVar("Info", BackendInfo, OcrEngineInfo)


def of_this_process() -> Abilities:
    return Abilities(
        models=server_info.models(), devices=server_info.devices(), scenes_missing=missing_modules()
    )


def models(jobs: JobBackend | None) -> ModelCatalog:
    """The models that a pre-annotation can use."""
    workers = _workers(jobs, "preannotate")
    if workers is None:
        return server_info.models()
    all_of_them = [worker.models for worker in workers]
    if not all_of_them:
        return _none_of(server_info.models())
    first = all_of_them[0]
    return ModelCatalog(
        segmenters=[_shared(one, [each.segmenters for each in all_of_them]) for one in first.segmenters],
        detectors={
            task: _in_all([each.detectors.get(task, []) for each in all_of_them]) for task in first.detectors
        },
        open_vocabulary=_in_all([each.open_vocabulary for each in all_of_them]),
        ocr=[_shared(one, [each.ocr for each in all_of_them]) for one in first.ocr],
        device=_told(each.device for each in all_of_them),
        workers=len(all_of_them),
    )


def devices(jobs: JobBackend | None) -> DeviceInfo:
    """What a pre-annotation can run on."""
    workers = _workers(jobs, "preannotate")
    if workers is None:
        return server_info.devices()
    all_of_them = [worker.devices for worker in workers]
    gpus = {each.gpu for each in all_of_them}
    gpu = gpus.pop() if len(gpus) == 1 else None
    return DeviceInfo(
        device=_told(each.device for each in all_of_them) if all_of_them else NO_WORKER,
        cuda_available=gpu == "cuda",
        gpu=gpu,
        inference_installed=bool(all_of_them) and all(each.inference_installed for each in all_of_them),
        workers=len(all_of_them),
    )


def ocr_installed(jobs: JobBackend) -> list[str]:
    """The OCR engines that a job can use, the preferred first."""
    available = {engine.name for engine in models(jobs).ocr if engine.available}
    return [name for name in OCR_PREFERENCE if name in available]


def missing_for_scenes(jobs: JobBackend | None) -> list[str]:
    """What the conversion of a 3D scene lacks. Without a worker nothing is known to: it waits for one."""
    workers = _workers(jobs, "scene")
    if workers is None:
        return missing_modules()
    return sorted({name for worker in workers for name in worker.scenes_missing})


def _workers(jobs: JobBackend | None, kind: str) -> list[Abilities] | None:
    return None if jobs is None else jobs.workers(kind)


def _in_all(lists: Sequence[Sequence[str]]) -> list[str]:
    return [name for name in lists[0] if all(name in each for each in lists)]


def _shared(one: Info, lists: Sequence[Sequence[Info]]) -> Info:
    """This backend as all workers have it: what any lacks is missing."""
    same = [other for each in lists for other in each if other.name == one.name]
    return one.model_copy(
        update={
            "available": len(same) == len(lists) and all(other.available for other in same),
            "missing": sorted({name for other in same for name in other.missing}),
        }
    )


def _told(devices: Iterable[str]) -> str:
    return ", ".join(dict.fromkeys(devices))


def _none_of(catalog: ModelCatalog) -> ModelCatalog:
    """The same backends, and none can run: not for a package, but as nobody is there."""
    nothing = {"available": False, "missing": []}
    return ModelCatalog(
        segmenters=[one.model_copy(update=nothing) for one in catalog.segmenters],
        detectors={task: [] for task in catalog.detectors},
        open_vocabulary=[],
        ocr=[one.model_copy(update=nothing) for one in catalog.ocr],
        device=NO_WORKER,
        workers=0,
    )
