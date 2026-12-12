"""Model execution.

Only the registry is re-exported here.  Importing :mod:`visiofirm.inference`
must not pull torch -- the platform process lists and describes backends
without ever loading one.
"""

from visiofirm.inference.registry import BackendSpec, Segmenter, available, describe, load, resolve

__all__ = ["BackendSpec", "Segmenter", "available", "describe", "load", "resolve"]
