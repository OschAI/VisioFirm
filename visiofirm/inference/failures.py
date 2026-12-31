"""What a model that cannot load or run is answered with; no torch, whose errors are told by their names."""

from __future__ import annotations

import traceback
from collections.abc import Iterator
from contextlib import contextmanager

from visiofirm.errors import InferenceFailed, ModelUnavailable, NotInstalled, OutOfGpuMemory, VisioFirmError
from visiofirm.inference.registry import INFERENCE_HINT

# How torch, CUDA's libraries and Apple's Metal say that a card is full, where they have no class for it.
_FULL = (
    "out of memory",
    "outofmemory",
    "invalid buffer size",
    "insufficient memory",
    "status_alloc_failed",
)
_UNREACHED = ("huggingface.co", "localentrynotfound", "offline mode", "connection")
_DAMAGED = (
    "corrupt",
    "truncated",
    "invalid load key",
    "pytorchstreamreader",
    "deserializing header",
    "unpickling",
)


def _chain(exc: BaseException | None) -> Iterator[BaseException]:
    while exc is not None:
        yield exc
        exc = exc.__cause__ or exc.__context__


def _says(exc: BaseException, texts: tuple[str, ...]) -> bool:
    said = f"{type(exc).__name__}: {exc}".lower()
    return any(text in said for text in texts)


def out_of_gpu_memory(exc: BaseException | None) -> bool:
    """Whether a full graphics card is behind an error. Torch raises a ``RuntimeError`` for it, or one of its kinds."""
    return any(isinstance(one, RuntimeError) and _says(one, _FULL) for one in _chain(exc))


def _full(model: str, exc: Exception) -> OutOfGpuMemory:
    # What was computed so far hangs on the frames that failed, and would keep the card full.
    traceback.clear_frames(exc.__traceback__)
    return OutOfGpuMemory(f"The GPU ran out of memory with {model}.", model=model)


def _missing(model: str, exc: ModuleNotFoundError) -> NotInstalled:
    # A library may raise its own error for the one that names the package.
    name = next((one.name for one in _chain(exc) if isinstance(one, ImportError) and one.name), str(exc))
    return NotInstalled(
        f"{model} needs the package {name!r}, which is not installed: {INFERENCE_HINT}",
        model=model,
        missing=[name],
        hint=INFERENCE_HINT,
    )


def _not_loaded(model: str, exc: Exception) -> ModelUnavailable:
    """Why in a few words: the library's own have paths of this server in them, and are kept for the incident."""
    if any(_says(one, _DAMAGED) for one in _chain(exc)):
        why, hint = "its file is damaged or is no model", "fetch the file again, or choose another model"
    elif any(_says(one, _UNREACHED) for one in _chain(exc)):
        why = "it is not on this server and could not be downloaded"
        hint = "check the server's connection, or choose a model that is already here"
    else:
        why, hint = (
            type(exc).__name__,
            "choose another model; an administrator finds the cause under Incidents",
        )
    return ModelUnavailable(f"Could not load {model}: {why}", model=model, hint=hint)


@contextmanager
def loading(model: str) -> Iterator[None]:
    """Name the model, and what is missing, when it does not load."""
    try:
        yield
    except VisioFirmError:
        raise
    except ModuleNotFoundError as exc:
        raise _missing(model, exc) from exc
    except Exception as exc:
        raise (_full if out_of_gpu_memory(exc) else _not_loaded)(model, exc) from exc


@contextmanager
def running(model: str) -> Iterator[None]:
    """Name the model when it fails on a picture; the next one may well do."""
    try:
        yield
    except VisioFirmError:
        raise
    except ModuleNotFoundError as exc:  # imported at the first picture only
        raise _missing(model, exc) from exc
    except Exception as exc:
        if out_of_gpu_memory(exc):
            raise _full(model, exc) from exc
        raise InferenceFailed(f"{model} failed on this picture: {type(exc).__name__}", model=model) from exc
