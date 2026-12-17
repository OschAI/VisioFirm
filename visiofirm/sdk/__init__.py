"""The VisioFirm Python SDK: drive a VisioFirm server from a script, a notebook or CI.

    from visiofirm import Client, Box

    vf = Client.from_env()
    cars = vf.project("Cars")
    with cars.batch() as batch:
        batch.predict("a.jpg", Box("car", 10, 20, 80, 40, confidence=0.9))

:class:`Client` covers the whole API, and :class:`AsyncClient` is the same client
awaited. See ``docs/guides/python-sdk.md``.
"""

from visiofirm.schemas import AnnotationOut as Annotation
from visiofirm.schemas import AnnotationPage, JobStatus, ProjectDetail
from visiofirm.sdk._shared import Where
from visiofirm.sdk.aio import AsyncAdmin, AsyncAssistant, AsyncBatch, AsyncClient, AsyncJob, AsyncProject
from visiofirm.sdk.aio_records import AsyncImage, AsyncIncident, AsyncQueue, AsyncRun, AsyncTrack, AsyncVideo
from visiofirm.sdk.client import Admin, Assistant, Batch, Client, Job, Project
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
from visiofirm.sdk.records import Image, Incident, Queue, Run, Track, Video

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
