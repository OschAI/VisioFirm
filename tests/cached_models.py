"""Which real models are on this machine: the suite fetches none (see ``conftest.py``)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from visiofirm.config import WEIGHTS_FOLDER

SAM2 = "facebook/sam2.1-hiera-tiny"


def is_cached(model: str) -> bool:
    """Whether the Hugging Face cache has ``model``, and ``transformers`` is there to run it."""
    if importlib.util.find_spec("transformers") is None:
        return False
    from huggingface_hub import try_to_load_from_cache

    weights = ("model.safetensors", "pytorch_model.bin")
    return any(isinstance(try_to_load_from_cache(model, name), str) for name in weights)


def moge_cached(name: str) -> bool:
    return any((Path(WEIGHTS_FOLDER) / "moge").glob(f"models--*--{name}/snapshots/*/model.pt"))


def needs_model(model: str) -> pytest.MarkDecorator:
    return pytest.mark.skipif(not is_cached(model), reason=f"{model} is not in the Hugging Face cache")
