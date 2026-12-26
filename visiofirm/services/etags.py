"""The tags that tell a writer whether an image's annotations, or a label schema, changed since they were read."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence

from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import FramesChanged, PreconditionFailed


def etag_of_rows(rows: Sequence[Mapping[str, object]]) -> str:
    # Another type's geometry counts only where there is one, so a row
    # written before tasks existed keeps the fingerprint it had.
    material = [
        {
            **({"geometry": r["geometry"]} if r.get("geometry") else {}),
            **({"attributes": r["attributes"]} if r.get("attributes") else {}),
            **({"text": r["text"]} if r.get("text") is not None else {}),
            **({"reading_order": r["reading_order"]} if r.get("reading_order") is not None else {}),
            **({"text_meta": r["text_meta"]} if r.get("text_meta") else {}),
            **({"run_id": r["run_id"]} if r.get("run_id") else {}),
            **{
                k: r.get(k)
                for k in (
                    "id",
                    "label",
                    "kind",
                    "x",
                    "y",
                    "width",
                    "height",
                    "rotation",
                    "segmentation",
                    "box3d",
                    "confidence",
                    "origin",
                    "track_id",
                )
            },
        }
        for r in rows
    ]
    digest = hashlib.sha1(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f'"{digest}"'


def etag(repo: ProjectRepository, image_id: int) -> str:
    return etag_of_rows(repo.annotations.rows(image_id))


# The tag of an image or a frame that has no annotation yet.
EMPTY = etag_of_rows([])


def frame_etags(repo: ProjectRepository, video_id: int, frames: Collection[int]) -> dict[int, str]:
    """The tag of each of these frames of a video."""
    images = repo.videos.images_of(video_id, frames)
    rows = repo.annotations.rows_by_image(list(images.values()))
    return {number: etag_of_rows(rows.get(images.get(number, 0), ())) for number in sorted(frames)}


def check_frames(
    repo: ProjectRepository, video_id: int, seen: Mapping[int, str], changing: Collection[int] = ()
) -> None:
    """Refuse a change of many frames where one is not as its sender read it, or was not read.

    ``seen`` has the tags the sender read, ``changing`` the frames that change. The caller holds them.
    """
    now = frame_etags(repo, video_id, seen.keys() | set(changing))
    if others := [number for number, tag in now.items() if tag != seen.get(number)]:
        raise FramesChanged(
            f"Somebody changed {named_frames(others)} since you read the video, so nothing was stored; "
            "read it again",
            frames=others,
        )


def named_frames(frames: Sequence[int]) -> str:
    """The first of these frames by their number, and how many more there are."""
    few = ", ".join(map(str, frames[:5]))
    more = f" and {len(frames) - 5} more" if len(frames) > 5 else ""
    return f"frame{'s' if len(frames) > 1 else ''} {few}{more}"


def schema_etag(version: int) -> str:
    """The tag of a project's label schema: every change of it makes a new version."""
    return f'"{version}"'


def check_etag(repo: ProjectRepository, image_id: int, if_match: str | None) -> None:
    """Refuse a write whose sender read something else. It holds the image, so what it finds stays."""
    if if_match:
        check_etags(repo, {image_id: if_match})


def check_etags(repo: ProjectRepository, seen: Mapping[int, str]) -> None:
    """:func:`check_etag` for several images, each with the tag it was read with."""
    rows = repo.annotations.rows_by_image(seen.keys()) if seen else {}
    for image_id, tag in seen.items():
        now = etag_of_rows(rows.get(image_id, ()))
        check_tag(now, tag, "These annotations changed since you read them")


def check_tag(current: str, if_match: str | None, changed: str) -> None:
    """Refuse a write whose ``If-Match`` names another tag than the current one; none, or ``*``, matches any."""
    if not if_match or if_match.strip() == "*":
        return
    # A proxy that compresses the answer marks its tag as weak, ``W/"20"``; it names the same state.
    wanted = {tag.strip().removeprefix("W/").strip('"') for tag in if_match.split(",")}
    if current.strip('"') not in wanted:
        raise PreconditionFailed(f"{changed}; reload and try again", current_etag=current)
