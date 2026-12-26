"""The installed version, in a module of its own so that every layer can read it."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from pkgutil import resolve_name


def _resolve_version() -> str:
    """The installed version, which comes from the git tag it was built at.

    Three sources, in order of how much they can be trusted:

    1. The installed distribution's metadata -- authoritative, because it is
       what was actually installed.
    2. `_version.py`, which setuptools_scm writes at build time. Present in a
       built tree that has not been installed.
    3. A placeholder, for running straight out of a git clone that has never
       been built or installed. Obviously wrong rather than plausibly wrong.

    Nothing here records a version by hand: the tag is the only source, so a
    release cannot disagree with the package it produced.
    """
    try:
        return version("visiofirm")
    except PackageNotFoundError:
        pass
    try:
        # By name: `lint-imports` takes an import of a file that is not there for one of the whole package.
        return str(resolve_name("visiofirm._version:version"))
    except ImportError:
        return "0.0.0+unknown"


__version__ = _resolve_version()
