"""Saving all the annotations of an image, or of a video's frame."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from contextlib import nullcontext
from functools import partial
from itertools import chain

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, Stage, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services import video_tracks, workflow
from visiofirm.services.annotating.locking import holding
from visiofirm.services.annotating.parsing import prepared
from visiofirm.services.annotation_checks import (
    carried,
    check_new,
    check_required,
)
from visiofirm.services.etags import check_etag, etag
from visiofirm.services.track_links import check_links, dropping_emptied

NAMED_FRAMES = 100  # an event of more frames has only how many there are, the first and the last


def save_annotations(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    mark_reviewed: bool = True,
    keep_predictions: bool = False,
    if_match: str | None = None,
    seen: Stage | None = None,
) -> tuple[int, str]:
    """Replace an image's annotations unless they changed since ``if_match``; how many, and their new tag."""
    ready = prepared(repo, image_id, annotations, reviewed=mark_reviewed)
    with holding(repo, [image_id]) as held:
        check_etag(repo, image_id, if_match)
        with dropping_emptied(repo, [image_id], ready):
            saved = store_each(
                repo,
                {image_id: ready},
                held=held,
                mark_reviewed=mark_reviewed,
                keep_predictions=keep_predictions,
                seen={} if seen is None else {image_id: seen},
            )
        return saved[image_id], etag(repo, image_id)


def store_each(
    repo: ProjectRepository,
    found: Mapping[int, Sequence[Annotation]],
    *,
    held: Collection[int],
    mark_reviewed: bool,
    keep_predictions: bool,
    seen: Mapping[int, Stage],
) -> dict[int, int]:
    """Replace the annotations of images with :func:`prepared` ones; how many each has.

    Within :func:`holding`, which gave ``held``, and :func:`dropping_emptied`. ``seen`` is for :func:`workflow.saved`.
    """
    who = current_actor()
    check_new(repo, found, draft=keep_predictions, there=partial(carried, repo))
    check_links(repo, found)
    saved = repo.annotations.replace_each(
        found,
        user_id=who.user_id,
        mark_reviewed=mark_reviewed,
        keep_predictions=keep_predictions,
        origin=who.origin,
        held=held,
    )
    going_on = set() if mark_reviewed else repo.saves.record_drafts(found.keys())
    told = {
        str(image_id): {"count": count, "reviewed": mark_reviewed, **_going_on(image_id in going_on)}
        for image_id, count in saved.items()
    }
    events.emit_each("annotations.saved", told, project_id=repo.project_id)
    workflow.saved(repo, found.keys(), who.user_id, submitted=mark_reviewed, seen=seen)
    if mark_reviewed:
        # An annotator's approval is a submission where a reviewer has the last word.
        done = repo.images.reviewed_among(found)
        repo.saves.record_many(done, "approved")
        repo.saves.record_many(found.keys() - done, "submitted")
    return saved


def _going_on(goes_on: bool) -> dict[str, bool]:
    """What the event of a draft says when it goes on from the same person's last one: an editor saves one after each edit."""
    return {"goes_on": True} if goes_on else {}


def save_frame(
    repo: ProjectRepository,
    video_id: int,
    frame_number: int,
    annotations: Sequence[Annotation],
    *,
    user_id: int,
    mark_reviewed: bool = True,
    draft: bool = False,
    if_match: str | None = None,
) -> tuple[int, str]:
    """:func:`save_annotations` for a video's frame: it becomes a keyframe, or with ``draft`` keeps its predictions.

    A draft also keeps a track that it leaves without an object: the page saves so as one works, and its undo
    sends the object again on that track.
    """
    video = repo.videos.get(video_id)
    images = images_of_frames(repo, video, [frame_number])
    image_id = images[frame_number]
    with holding(repo, [image_id]) as held:  # before its tracks, which the save may change
        check_etag(repo, image_id, if_match)
        with nullcontext() if draft else dropping_emptied(repo, [image_id], annotations):
            saved = store_frames(
                repo,
                video,
                {frame_number: annotations},
                images,
                held=held,
                user_id=user_id,
                reviewed=mark_reviewed,
                draft=draft,
            )
        return saved[image_id], etag(repo, image_id)


def images_of_frames(
    repo: ProjectRepository, video: VideoRecord, frame_numbers: Collection[int]
) -> dict[int, int]:
    """The images of frames about to be saved, refused where the video has no such frame."""
    for frame_number in frame_numbers:
        if frame_number < 0:
            raise ValidationFailed("frame_number must be non-negative", frame_number=frame_number)
        if video.frame_count and frame_number >= video.frame_count:
            raise ValidationFailed(
                "Frame number is beyond the video", frame_number=frame_number, frame_count=video.frame_count
            )
    return repo.videos.images_for(video.video_id, frame_numbers)


def store_frames(
    repo: ProjectRepository,
    video: VideoRecord,
    frames: Mapping[int, Sequence[Annotation]],
    images: Mapping[int, int],
    *,
    held: Collection[int],
    user_id: int | None,
    reviewed: bool,
    draft: bool,
) -> dict[int, int]:
    """Replace the annotations of frames, within :func:`holding`, which gave ``held``; how many each image has.

    Unlike an image a frame has no stage of work, and nothing shows its saves: only its last draft is logged.
    """
    accepted = reviewed and not draft
    there = partial(carried, repo)
    sent = {images[number]: annotations for number, annotations in frames.items()}
    check_new(repo, sent, draft=draft, there=there)
    prepared = video_tracks.prepare_frames(repo, video.video_id, sent, there=there)
    if accepted:
        check_required(repo, [*chain.from_iterable(prepared.values())])
    saved = repo.annotations.replace_each(
        prepared,
        user_id=user_id,
        mark_reviewed=accepted,
        keep_predictions=draft,
        origin=current_actor().origin,
        held=held,
    )
    goes_on = False
    if len(sent) == 1 and not accepted:
        goes_on = bool(repo.saves.record_drafts(sent.keys()))
    else:
        repo.saves.end_drafts(sent.keys())
    told = {number: images[number] for number in frames}
    _tell(repo, video.video_id, told, saved, reviewed=accepted, goes_on=goes_on)
    return saved


def _tell(
    repo: ProjectRepository,
    video_id: int,
    images: Mapping[int, int],
    saved: Mapping[int, int],
    *,
    reviewed: bool,
    goes_on: bool,
) -> None:
    """One event for one save: a frame saved alone is told as an image is, several as their video."""
    tell = partial(events.emit, "annotations.saved", project_id=repo.project_id)
    count = sum(saved[image_id] for image_id in images.values())
    if len(images) > 1:
        frames = _range(sorted(images))
        tell(target=str(video_id), count=count, reviewed=reviewed, video_id=video_id, frames=frames)
        return
    for number, image_id in images.items():
        of_frame = {"video_id": video_id, "frame_number": number, **_going_on(goes_on)}
        tell(target=str(image_id), count=count, reviewed=reviewed, **of_frame)


def _range(numbers: Sequence[int]) -> dict[str, object]:
    told: dict[str, object] = {"count": len(numbers), "first": numbers[0], "last": numbers[-1]}
    return {**told, "numbers": numbers} if len(numbers) <= NAMED_FRAMES else told
