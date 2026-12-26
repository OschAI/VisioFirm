"""A project's videos: frames, tracks and tracking."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import JsonValue

from visiofirm.schemas.annotations import FrameAnnotations, SaveResult
from visiofirm.schemas.images import FrameOut
from visiofirm.schemas.tracks import (
    TrackAttributeOut,
    TrackChanged,
    TrackCreate,
    TrackPutBack,
    TrackUpdate,
    VideoSaved,
)
from visiofirm.sdk._async.jobs import AsyncJob
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._async.records import AsyncTrack, AsyncVideo
from visiofirm.sdk.models import AnnotationInput, Frames, annotation_json, many, one


class AsyncVideoCalls(AsyncProjectCalls):
    """A project's videos: frames, tracks and tracking."""

    async def videos(self) -> list[AsyncVideo]:
        """The project's videos. Item fields, events and metadata belong to a video, not to its
        frames: ``video.respond(values=...)``, ``video.set_meta(...)``."""
        found = await self.client._call("GET", "/projects/{name}/videos", self._path())
        return [video.bind(self._whole) for video in many(AsyncVideo, found)]

    async def video_frames(self, video_id: int) -> list[FrameOut]:
        """Every registered frame of a video: number, timestamp, and whether it is a sampled frame."""
        found = await self.client._call(
            "GET", "/projects/{name}/videos/{video_id}/frames", self._path(video_id=video_id)
        )
        return many(FrameOut, found)

    async def video_annotations(self, video_id: int, *, task: str | None = None) -> Frames:
        """Every frame that has something on it, by frame number: ``annotations`` (keyframes a
        person drew) and ``predictions`` (tracked boxes carry origin ``tracker:<method>``)."""
        found = await self.client._call(
            "GET",
            "/projects/{name}/videos/{video_id}/annotations",
            self._path(video_id=video_id),
            params={"task": task},
        )
        frames = found if isinstance(found, dict) else {}
        return Frames({int(number): one(FrameAnnotations, group) for number, group in frames.items()})

    async def save_frame_annotations(
        self,
        video_id: int,
        frame_number: int,
        annotations: Sequence[AnnotationInput],
        *,
        mark_reviewed: bool = True,
        draft: bool = False,
        if_match: str | None = None,
        task: str | None = None,
    ) -> SaveResult:
        """Replace one frame's annotations, e.g. to correct a tracked box; that frame becomes a keyframe,
        unless it is a ``draft``. ``if_match`` refuses it if someone changed the frame since you read its
        ``etag`` with :meth:`video_annotations`; a frame not in there has the video's ``empty_frame_etag``."""
        items = [annotation_json(a) for a in annotations]
        return one(
            SaveResult,
            await self.client._call(
                "PUT",
                "/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations",
                self._path(video_id=video_id, frame_number=frame_number),
                params={"task": task},
                json={"annotations": items, "mark_reviewed": mark_reviewed, "draft": draft},
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    async def save_video_annotations(
        self,
        video_id: int,
        frames: Mapping[int, Sequence[AnnotationInput]],
        *,
        etags: Mapping[int, str] | None = None,
        tracks: Sequence[TrackPutBack] = (),
        mark_reviewed: bool = True,
        draft: bool = False,
        task: str | None = None,
    ) -> VideoSaved:
        """:meth:`save_frame_annotations` for several frames, by number, all of them or none.

        ``etags`` has the tags you read, by frame number: where one is another by now, it raises
        :class:`~visiofirm.errors.FramesChanged` and stores nothing. ``tracks`` get their class and values in
        the same step; one whose ``was`` is None is made anew, for the objects that name its ``id``."""
        seen = etags or {}
        sent: dict[str, JsonValue] = {
            str(number): {"annotations": [annotation_json(a) for a in found], "etag": seen.get(number)}
            for number, found in frames.items()
        }
        found = await self.client._call(
            "PUT",
            "/projects/{name}/videos/{video_id}/annotations",
            self._path(video_id=video_id),
            params={"task": task},
            json={
                "frames": sent,
                "tracks": [track.model_dump(mode="json") for track in tracks],
                "mark_reviewed": mark_reviewed,
                "draft": draft,
            },
        )
        return one(VideoSaved, found)

    async def track(
        self,
        video_id: int,
        *,
        start_frame: int,
        end_frame: int,
        annotations: Sequence[AnnotationInput],
        method: Literal["cv2", "interpolate", "sam2", "flow", "pose"] = "cv2",
        kind: Literal["shape", "keypoints"] = "shape",
        tracker_type: str | None = None,
        use_keyframes: bool = False,
        output_type: Literal["bbox", "mask"] = "bbox",
        sam_model: str = "facebook/sam2.1-hiera-tiny",
        pose_model: str = "yolo26n-pose.pt",
        device: str = "auto",
        bbox_padding_px: int = 0,
    ) -> AsyncJob:
        """Track objects across ``start_frame``..``end_frame`` and return the job.

        Each annotation is a keyframe box with ``label``, ``bbox`` and ``keyframe_frame``
        (the frame it was drawn on), or a :class:`Keypoints` with ``kind="keypoints"``.
        ``interpolate`` blends boxes or joints between keyframes; ``cv2`` follows boxes
        with an OpenCV tracker, ``tracker_type`` or the best the server has (see
        :meth:`AsyncClient.tracking_options`); ``sam2`` with SAM 2.1; for keypoints,
        ``flow`` follows joints with Lucas-Kanade optical flow and ``pose`` runs a
        YOLO-pose model. Results land as suggestions.
        """
        body: dict[str, JsonValue] = {
            "method": method,
            "kind": kind,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "annotations": [annotation_json(a) for a in annotations],
            "use_keyframes": use_keyframes,
            "output_type": output_type,
            "sam_model": sam_model,
            "pose_model": pose_model,
            "device": device,
            "bbox_padding_px": bbox_padding_px,
        }
        if tracker_type is not None:  # a server of before 2.0 refuses null
            body["tracker_type"] = tracker_type
        return self._job(
            await self.client._call(
                "POST",
                "/projects/{name}/videos/{video_id}/tracking",
                self._path(video_id=video_id),
                json=body,
            )
        )

    async def track_keypoints(
        self,
        video_id: int,
        *,
        start_frame: int,
        end_frame: int,
        annotations: Sequence[AnnotationInput],
        method: Literal["interpolate", "flow", "pose"] = "flow",
        pose_model: str = "yolo26n-pose.pt",
        device: str = "auto",
    ) -> AsyncJob:
        """Track skeleton joints with interpolation, optical flow or a pose model."""
        return await self.track(
            video_id,
            start_frame=start_frame,
            end_frame=end_frame,
            annotations=annotations,
            method=method,
            kind="keypoints",
            pose_model=pose_model,
            device=device,
        )

    async def tracks(self, video_id: int) -> list[AsyncTrack]:
        """A video's persistent tracks: id, label and per-track attributes."""
        found = await self.client._call(
            "GET", "/projects/{name}/videos/{video_id}/tracks", self._path(video_id=video_id)
        )
        return [track.bind(self._whole) for track in many(AsyncTrack, found)]

    async def create_track(
        self, video_id: int, label: str, *, attributes: Mapping[str, JsonValue] | None = None
    ) -> AsyncTrack:
        """Start a persistent track on a video for one class."""
        body = TrackCreate(label=label, attributes=dict(attributes) if attributes is not None else None)
        found = await self.client._call(
            "POST",
            "/projects/{name}/videos/{video_id}/tracks",
            self._path(video_id=video_id),
            json=body.model_dump(mode="json", exclude_none=True),
        )
        return one(AsyncTrack, found).bind(self._whole)

    async def update_track(
        self,
        track_id: int,
        *,
        label: str | None = None,
        attributes: Mapping[str, JsonValue] | None = None,
        etags: Mapping[int, str] | None = None,
        task: str | None = None,
    ) -> AsyncTrack:
        """Change a track's label, which all its objects get, and/or its per-track attribute values.
        ``etags`` as in :meth:`split_track`."""
        payload: dict[str, object] = {}
        if label is not None:
            payload["label"] = label
        if attributes is not None:
            payload["attributes"] = dict(attributes)
        if etags is not None:
            payload["etags"] = dict(etags)
        body = TrackUpdate.model_validate(payload).model_dump(mode="json", exclude_unset=True)
        found = await self.client._call(
            "PATCH",
            "/projects/{name}/tracks/{track_id}",
            self._path(track_id=track_id),
            params={"task": task},
            json=body,
        )
        return one(AsyncTrack, found).bind(self._whole)

    async def split_track(
        self, track_id: int, at_frame: int, *, etags: Mapping[int, str] | None = None
    ) -> TrackChanged:
        """Put what a track has from ``at_frame`` on to a new track, which is the answer's ``track``.

        ``etags`` has the tag of each frame that the track is on, by number, as :meth:`video_annotations` gave
        them: where somebody saved one since, it raises :class:`~visiofirm.errors.FramesChanged` and changes
        nothing. The answer has the new tags."""
        found = await self.client._call(
            "POST",
            "/projects/{name}/tracks/{track_id}/split",
            self._path(track_id=track_id),
            json={"at_frame": at_frame, "etags": _by_frame(etags)},
        )
        return one(TrackChanged, found)

    async def merge_tracks(
        self, track_id: int, into: int, *, etags: Mapping[int, str] | None = None
    ) -> TrackChanged:
        """Put all of a track on another one of its class; the first is gone. Two that share a frame raise
        :class:`~visiofirm.errors.Conflict`, with the ``frames``. ``etags`` as in :meth:`split_track`, for the
        frames of both."""
        found = await self.client._call(
            "POST",
            "/projects/{name}/tracks/{track_id}/merge",
            self._path(track_id=track_id),
            json={"into": into, "etags": _by_frame(etags)},
        )
        return one(TrackChanged, found)

    async def delete_track(self, track_id: int, *, etags: Mapping[int, str] | None = None) -> TrackChanged:
        """Delete a track with all its objects, on every frame. ``etags`` as in :meth:`split_track`."""
        found = await self.client._call(
            "POST",
            "/projects/{name}/tracks/{track_id}/delete",
            self._path(track_id=track_id),
            json={"etags": _by_frame(etags)},
        )
        return one(TrackChanged, found)

    async def set_track_attribute(
        self,
        track_id: int,
        key: str,
        value: JsonValue = None,
        *,
        from_frame: int | None = None,
        until: Literal["next", "end", "frame"] = "next",
        task: str | None = None,
    ) -> TrackAttributeOut:
        """Set one attribute on a track; per-frame ones need ``from_frame`` and ``until``."""
        body: dict[str, JsonValue] = {"key": key, "value": value, "until": until}
        if from_frame is not None:
            body["from_frame"] = from_frame
        found = await self.client._call(
            "PATCH",
            "/projects/{name}/tracks/{track_id}/attributes",
            self._path(track_id=track_id),
            params={"task": task},
            json=body,
        )
        return one(TrackAttributeOut, found)


def _by_frame(etags: Mapping[int, str] | None) -> dict[str, str] | None:
    """Tags as JSON has them."""
    return None if etags is None else {str(number): tag for number, tag in etags.items()}
