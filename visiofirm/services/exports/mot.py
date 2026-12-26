"""The MOT challenge's text: a line per box and frame, whose frames count from 1.

Rotation is dropped: MOT is axis-aligned.
"""

from __future__ import annotations

from zipfile import ZipFile

from visiofirm.services.exports.video_frames import VideoContents, add_videos


def write_videos(contents: VideoContents, archive: ZipFile) -> None:
    for export in contents.videos:
        lines = ["# frame, -1, left, top, width, height, 1.0, -1, -1, -1"]
        for frame in export.frames:
            contents.add_frame(archive, export, frame)
            for annotation in contents.of(frame):
                if (box := annotation.box) is None:
                    continue
                track = annotation.track_id if annotation.track_id is not None else -1
                lines.append(
                    f"{frame.frame_number + 1}, {track}, {box.x:.1f}, {box.y:.1f}, "
                    f"{box.width:.1f}, {box.height:.1f}, 1.0, -1, -1, -1"
                )
        archive.writestr(f"annotations/{export.name}.txt", "\n".join(lines))
    add_videos(archive, contents.videos)
