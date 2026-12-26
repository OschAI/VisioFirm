"""The frames of a video as an export names them: by the places of their pictures in the file."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, VideoRecord
from visiofirm.services.exports.archive import file_if_there, note_missing
from visiofirm.services.media.frame_times import Clip, FrameTimes, Pictures, kept_times, measured_times


@dataclass(frozen=True, slots=True)
class FramesInFile:
    times: FrameTimes
    in_file: FrameTimes
    frame_count: int
    # A frame whose picture is that of a later one too, and that later one.
    same_picture: dict[int, int]
    # Those at the end that have none, which is noted.
    without_picture: frozenset[int]

    def place(self, number: int) -> int:
        return self.times.place(number, self.in_file)

    def frame_at(self, place: int) -> int:
        return self.times.frame_at(place, self.in_file)


def frames_in_file(repo: ProjectRepository, video: VideoRecord, numbers: Sequence[int]) -> FramesInFile:
    """The annotated frames ``numbers``, in their order; the last are noted if they have no picture."""
    times, kept = kept_times(repo, video)
    in_file = kept or times
    unread: Sequence[int] = ()
    if path := file_if_there(video.path):
        clip = Clip(path, times)
        in_file = kept or measured_times(repo, video, clip)
        unread = _note_unread(video.name, clip, numbers)
    last = {times.place(number, in_file): number for number in numbers}
    shared = {n: last[place] for n in numbers if last[place := times.place(n, in_file)] != n}
    return FramesInFile(
        times, in_file, len(in_file.of_pictures) or video.frame_count, shared, frozenset(unread)
    )


def _note_unread(name: str, clip: Clip, numbers: Sequence[int]) -> Sequence[int]:
    """Say which of the last frames have no picture, and why; and return them."""
    if not numbers:
        return ()
    pictures = Pictures(clip, numbers[-1])
    read, _ = pictures.read()
    pictures.release()
    if not pictures.opened or (read and not pictures.damaged):
        return ()
    unread = numbers[bisect_left(numbers, pictures.shown_until, key=clip.times.middle) :]
    past = bisect_left(unread, pictures.stored_until, key=clip.times.middle)
    for some, why in ((unread[:past], "damaged"), (unread[past:], "past its end")):
        if some:
            note_missing(f"{name}: pictures for frames {some[0]} to {some[-1]}, which are {why}")
    return unread


def join_same_pictures(name: str, held: dict[int, list[Annotation]], same_picture: dict[int, int]) -> None:
    """Put the objects of frames with one picture together; a track has one there, that of the latest frame."""
    left_out = 0
    for earlier, later in reversed(same_picture.items()):
        there = held.setdefault(later, [])
        tracks = {annotation.track_id for annotation in there} - {None}
        moved = held.pop(earlier, [])
        kept = [annotation for annotation in moved if annotation.track_id not in tracks]
        left_out += len(moved) - len(kept)
        there += kept
    if left_out:
        note_missing(
            f"{name}: {left_out} objects of tracks that have another, of a later frame, on the same picture"
        )
