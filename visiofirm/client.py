"""Where the Python client lived until 2.0: ``from visiofirm.client import Client`` keeps working.

The SDK is :mod:`visiofirm.sdk`; ``from visiofirm import Client`` is the short way in.
"""

from visiofirm.sdk import Admin, AsyncClient, Batch, Client, Job, Project
from visiofirm.sdk._shared import IMAGE_SUFFIXES, UPLOAD_BATCH_FILES, UPLOAD_CHUNK_BYTES

__all__ = [
    "IMAGE_SUFFIXES",
    "UPLOAD_BATCH_FILES",
    "UPLOAD_CHUNK_BYTES",
    "Admin",
    "AsyncClient",
    "Batch",
    "Client",
    "Job",
    "Project",
]
