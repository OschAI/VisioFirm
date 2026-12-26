"""Load Hugging Face models from the local cache first.

``from_pretrained`` asks the Hub whether a cached model is current before using
it. Where the network is slow or half-broken (an IPv6 route that never answers,
a proxy, an air-gapped site) that question takes minutes to time out, on every
load, for a model that is already on disk. Trying the cache first makes a
cached load instant and keeps the network for the first download only.
"""

from __future__ import annotations

import logging
import threading
from typing import Protocol, TypeVar

logger = logging.getLogger(__name__)

Loaded = TypeVar("Loaded", covariant=True)

# While it loads, transformers changes torch for the whole process: a model loaded meanwhile can come out empty.
_LOADING = threading.Lock()


class FromHub(Protocol[Loaded]):
    """A ``transformers`` class, as far as loading goes."""

    def from_pretrained(self, model_id: str, /, *, local_files_only: bool = ...) -> Loaded: ...


def pretrained(loader: FromHub[Loaded], model_id: str) -> Loaded:
    """``loader.from_pretrained(model_id)``, from the cache when it is there, one at a time.

    A model that is fetched does not keep the others waiting: that takes minutes.
    """
    local_files_only = True
    try:
        with _LOADING:
            return loader.from_pretrained(model_id, local_files_only=local_files_only)
    except (OSError, ValueError) as exc:  # not cached (or only partly): fetch it
        logger.info("Fetching %s from the Hugging Face Hub (%s)", model_id, type(exc).__name__)
        return loader.from_pretrained(model_id)


DEFAULT_SAM2 = "facebook/sam2.1-hiera-tiny"

# The Ultralytics names earlier versions stored and documented.
LEGACY_WEIGHTS = {
    "sam2.1_t.pt": "facebook/sam2.1-hiera-tiny",
    "sam2.1_s.pt": "facebook/sam2.1-hiera-small",
    "sam2.1_b.pt": "facebook/sam2.1-hiera-base-plus",
    "sam2.1_l.pt": "facebook/sam2.1-hiera-large",
    "sam2_t.pt": "facebook/sam2-hiera-tiny",
    "sam2_s.pt": "facebook/sam2-hiera-small",
    "sam2_b.pt": "facebook/sam2-hiera-base-plus",
    "sam2_l.pt": "facebook/sam2-hiera-large",
}


# The SAM 2.1 checkpoints clients are offered, smallest first.
SAM2_MODELS = (
    "facebook/sam2.1-hiera-tiny",
    "facebook/sam2.1-hiera-small",
    "facebook/sam2.1-hiera-base-plus",
    "facebook/sam2.1-hiera-large",
)

# What a request may name: anything else would make the server fetch an
# arbitrary repository or read an arbitrary folder.
SAM2_CHOICES = frozenset(LEGACY_WEIGHTS) | frozenset(LEGACY_WEIGHTS.values())


def sam2_checkpoint(weights: str) -> str:
    """The Hub checkpoint for ``weights``: a Hub id, a local folder, or a legacy name."""
    return LEGACY_WEIGHTS.get(weights, weights)
