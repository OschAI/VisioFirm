"""The VisioFirm Python SDK: drive a VisioFirm server from a script, a notebook or CI.

    from visiofirm import Client, Box

    vf = Client.from_env()
    cars = vf.project("Cars")
    with cars.batch() as batch:
        batch.predict("a.jpg", Box("car", 10, 20, 80, 40, confidence=0.9))

:class:`Client` covers the whole API, and :class:`AsyncClient` is the same client
awaited. See ``docs/guides/python-sdk.md``.
"""

from visiofirm.schemas.annotations import AnnotationOut as Annotation
from visiofirm.schemas.annotations import AnnotationPage
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.projects import ProjectDetail
from visiofirm.sdk._async.admin import AsyncAdmin
from visiofirm.sdk._async.assistant import AsyncAssistant
from visiofirm.sdk._async.batch import AsyncBatch
from visiofirm.sdk._async.client import AsyncClient
from visiofirm.sdk._async.jobs import AsyncJob
from visiofirm.sdk._async.projects.project import AsyncProject
from visiofirm.sdk._async.records import (
    AsyncImage,
    AsyncIncident,
    AsyncQueue,
    AsyncRun,
    AsyncTrack,
    AsyncVideo,
)
from visiofirm.sdk._http import MissingFilesWarning
from visiofirm.sdk._shared import Where
from visiofirm.sdk._sync.admin import Admin
from visiofirm.sdk._sync.assistant import Assistant
from visiofirm.sdk._sync.batch import Batch
from visiofirm.sdk._sync.client import Client
from visiofirm.sdk._sync.jobs import Job
from visiofirm.sdk._sync.projects.project import Project
from visiofirm.sdk._sync.records import Image, Incident, Queue, Run, Track, Video
from visiofirm.sdk.clouds import PointCloud
from visiofirm.sdk.models import (
    Box,
    Frames,
    Keypoints,
    Point,
    Polygon,
    Polyline,
    Staged,
    TextRegion,
    Uploaded,
)
from visiofirm.sdk.pages import AsyncPage, Page

__all__ = [
    "Admin",
    "Annotation",
    "AnnotationPage",
    "Assistant",
    "AsyncAdmin",
    "AsyncAssistant",
    "AsyncBatch",
    "AsyncClient",
    "AsyncImage",
    "AsyncIncident",
    "AsyncJob",
    "AsyncPage",
    "AsyncProject",
    "AsyncQueue",
    "AsyncRun",
    "AsyncTrack",
    "AsyncVideo",
    "Batch",
    "Box",
    "Client",
    "Frames",
    "Image",
    "Incident",
    "Job",
    "JobStatus",
    "Keypoints",
    "MissingFilesWarning",
    "Page",
    "Point",
    "PointCloud",
    "Polygon",
    "Polyline",
    "Project",
    "ProjectDetail",
    "Queue",
    "Run",
    "Staged",
    "TextRegion",
    "Track",
    "Uploaded",
    "Video",
    "Where",
]
