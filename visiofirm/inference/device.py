"""Device and dtype selection for inference.

One place decides where tensors live and which autocast dtype, if any, is worth
enabling.

The previous code wrapped SAM in ``torch.autocast(device, dtype=torch.bfloat16)``
regardless of hardware.  ``torch.cuda.is_bf16_supported()`` returns True on
Turing consumer cards because it counts *emulated* bfloat16 -- measured on an
RTX 2080 Ti, a 4096-cube matmul runs in 2.46 ms under float16, 11.65 ms under
float32 and 18.48 ms under bfloat16.  The "optimisation" was slower than using
no autocast at all.  Only sm_80 and newer have native bfloat16; everything
below it wants float16.  CPU autocast is left off unless the chip advertises
AVX-512, for the same reason.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import torch

from visiofirm.config import DevicePreference, get_settings


def _mps_available() -> bool:
    backend = getattr(torch.backends, "mps", None)
    return bool(backend and backend.is_available())


def _has_native_bf16() -> bool:
    try:
        return torch.cuda.is_bf16_supported(including_emulation=False)
    except TypeError:  # torch < 2.6 has no such keyword
        return torch.cuda.get_device_capability()[0] >= 8


def _cuda_autocast() -> tuple[torch.dtype, str]:
    major, minor = torch.cuda.get_device_capability()
    if _has_native_bf16():
        return torch.bfloat16, f"sm_{major}{minor} has native bfloat16"
    return torch.float16, f"sm_{major}{minor} emulates bfloat16; float16 is the fast path"


def _cpu_autocast() -> tuple[torch.dtype | None, str]:
    try:
        capability = torch.backends.cpu.get_cpu_capability()
    except AttributeError:
        capability = "DEFAULT"
    if capability == "AVX512":
        return torch.bfloat16, "AVX-512 CPU: bfloat16 autocast pays off"
    return None, f"{capability} CPU: emulated bfloat16 would be slower than float32"


@dataclass(frozen=True, slots=True)
class DevicePolicy:
    """Resolved placement and precision for a run."""

    device: str
    autocast_dtype: torch.dtype | None
    reason: str

    @classmethod
    def resolve(cls, preference: DevicePreference | str = "auto") -> DevicePolicy:
        """Pick a device, falling back rather than failing when one is absent.

        ``"auto"`` means the server's ``VISIOFIRM_DEVICE``, so that one setting
        places every model; only when that is ``"auto"`` too is the hardware asked.
        ``VISIOFIRM_TORCH_THREADS`` is applied here for the same reason.
        """
        settings = get_settings()
        if settings.torch_threads > 0:
            torch.set_num_threads(settings.torch_threads)

        wanted = (preference or "auto").lower()
        if wanted == "auto":
            wanted = settings.device
        if wanted == "auto":
            wanted = "cuda" if torch.cuda.is_available() else "mps" if _mps_available() else "cpu"
        if wanted == "cuda" and not torch.cuda.is_available():
            wanted = "cpu"
        if wanted == "mps" and not _mps_available():
            wanted = "cpu"

        if wanted == "cuda":
            dtype, reason = _cuda_autocast()
        elif wanted == "cpu":
            dtype, reason = _cpu_autocast()
        else:
            dtype, reason = None, "autocast is not supported on MPS"
        return cls(device=wanted, autocast_dtype=dtype, reason=reason)

    @property
    def is_cuda(self) -> bool:
        return self.device == "cuda"

    @property
    def torch_device(self) -> torch.device:
        return torch.device(self.device)

    @contextmanager
    def inference(self) -> Iterator[None]:
        """Run a block under ``inference_mode`` plus the chosen autocast."""
        with torch.inference_mode():
            if self.autocast_dtype is None:
                yield
            else:
                with torch.autocast(self.device, dtype=self.autocast_dtype):
                    yield

    def release(self) -> None:
        """Hand cached blocks back to the driver after a long run."""
        if self.is_cuda:
            torch.cuda.empty_cache()

    def describe(self) -> str:
        precision = str(self.autocast_dtype).removeprefix("torch.") if self.autocast_dtype else "float32"
        return f"{self.device}/{precision} ({self.reason})"
