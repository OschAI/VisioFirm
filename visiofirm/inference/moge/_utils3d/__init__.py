"""The slice of `utils3d` that the vendored MoGe-2 code calls.

MoGe imports `utils3d_moge`, a pinned git fork that is not on PyPI -- the
`utils3d` that *is* on PyPI is an unrelated project that would install
open3d and scikit-learn.  Rather than carry a direct-URL dependency the
wheel cannot have, this package supplies the five torch functions the
vendored forward pass actually reaches.

`tests/test_moge_vendor.py` checks every one of them against the real
`utils3d_moge` whenever it happens to be installed, so the two cannot drift
apart silently.  See ``../VENDOR.md``.
"""

from visiofirm.inference.moge._utils3d import pt

__all__ = ["pt"]
