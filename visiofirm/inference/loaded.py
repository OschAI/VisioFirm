"""Models in memory: one of each, shared by whoever uses it at the same time, and given back afterwards."""

from __future__ import annotations

import gc
import importlib.util
import logging
import sys
import threading
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from typing import Generic, Protocol, TypeVar

from visiofirm.inference.failures import loading

logger = logging.getLogger(__name__)

# How long a model stays after a single picture: loading takes seconds, and the next one is often near.
KEEP_FOR = 180.0


class Closes(Protocol):
    def close(self) -> None:
        """Let go of the weights, whoever still refers to the model."""


Model = TypeVar("Model", bound=Closes)


def free_memory() -> None:
    """Hand the memory of models nobody refers to any more back to the graphics card."""
    gc.collect()
    if "torch" not in sys.modules:
        return
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()


def placed(device: str) -> str:
    """The device that ``auto`` stands for here, so that a model is not loaded once under each name."""
    if importlib.util.find_spec("torch") is None:
        return device  # nothing will load; the loader says what is missing
    with loading("PyTorch"):
        from visiofirm.inference.device import DevicePolicy

        return DevicePolicy.resolve(device).device


_release: list[Callable[[], None]] = []


def release_all() -> None:
    """Drop every model nobody is using now."""
    for release in _release:
        release()


class _Held(Generic[Model]):
    def __init__(self) -> None:
        self.model: Model | None = None
        self.loading = threading.Lock()
        self.users = 0
        self.timer: threading.Timer | None = None

    def stop_timer(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None


class Shared(Generic[Model]):
    """The loaded models of one kind."""

    def __init__(self) -> None:
        _release.append(self.clear)
        self._lock = threading.Lock()
        self._held: dict[Hashable, _Held[Model]] = {}

    @contextmanager
    def borrow(self, key: Hashable, load: Callable[[], Model], *, keep: float = 0.0) -> Iterator[Model]:
        """The model of ``key``: loaded by the first to ask, dropped ``keep`` seconds after the last is done.

        Asking for another model drops those kept for nobody, before the new one is loaded; a run,
        which keeps nothing, drops those of every kind.
        """
        held = self._take(key)
        try:
            with held.loading:
                if held.model is None:
                    if not keep:
                        release_all()
                    held.model = load()
            yield held.model
        finally:
            self._give_back(key, held, keep)

    @contextmanager
    def staying(self, key: Hashable) -> Iterator[None]:
        """For a run: once loaded, the model of ``key`` stays until the block ends, and is dropped then."""
        release_all()
        held = self._take(key)
        try:
            yield
        finally:
            self._give_back(key, held, 0)

    def clear(self) -> None:
        """Drop the models nobody is using now."""
        self._drop_idle(lambda _: True)

    def _take(self, key: Hashable) -> _Held[Model]:
        self._drop_idle(lambda other: other != key)
        with self._lock:
            held = self._held.setdefault(key, _Held())
            held.users += 1
            held.stop_timer()
            return held

    def _give_back(self, key: Hashable, held: _Held[Model], keep: float) -> None:
        with self._lock:
            held.users -= 1
            if held.users:
                return
            if keep and held.model is not None:
                held.timer = threading.Timer(keep, self._drop_idle, [lambda other: other == key])
                held.timer.daemon = True
                held.timer.start()
                return
        self._drop_idle(lambda other: other == key)

    def _drop_idle(self, chosen: Callable[[Hashable], bool]) -> None:
        with self._lock:
            idle = [key for key, held in self._held.items() if not held.users and chosen(key)]
            for key in idle:
                held = self._held.pop(key)
                held.stop_timer()
                if held.model is not None:
                    held.model.close()
        if idle:
            logger.info("Dropped from memory: %s", ", ".join(map(str, idle)))
            free_memory()
