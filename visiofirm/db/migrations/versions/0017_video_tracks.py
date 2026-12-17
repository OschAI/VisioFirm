"""Persistent video tracks: one row per object identity, annotations point at it.

Revision ID: 0017_video_tracks
Revises: 0016_ocr

``video_track`` holds a video's tracks (label, per-track attribute values) and
``annotation.track_id`` links each frame's object to one. Existing video
annotations are backfilled by chaining ``tracker.match`` across their frames,
the same pairing the tracker uses: same label, nearest centre, one-to-one.
"""

from __future__ import annotations

import json
from collections import namedtuple
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection, RowMapping

revision = "0017_video_tracks"
down_revision = "0016_ocr"
branch_labels = None
depends_on = None

CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}

_MD = sa.MetaData(naming_convention=CONVENTION)
_TRACKS = sa.Table(
    "video_track",
    _MD,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("video_id", sa.Integer, sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
    sa.Column("label", sa.String(255), nullable=False),
    sa.Column("attributes", sa.Text),
    sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_video_track_video", "video_id"),
)
_ANNOTATIONS = sa.Table(
    "annotation",
    _MD,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("track_id", sa.Integer),
)


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    op.create_table(
        "video_track",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("video_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("attributes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["video_id"], ["video.id"], name="fk_video_track_video_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_video_track_created_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_video_track"),
    )
    op.create_index("ix_video_track_video", "video_track", ["video_id"])
    if sqlite:
        # SQLite cannot add a foreign key in place: rebuild the table with the column.
        with op.batch_alter_table("annotation", recreate="always") as batch:
            batch.add_column(
                sa.Column(
                    "track_id",
                    sa.Integer(),
                    sa.ForeignKey("video_track.id", ondelete="SET NULL", name="fk_annotation_track_id"),
                    nullable=True,
                )
            )
            batch.create_index("ix_annotation_track", ["track_id"])
    else:
        op.add_column("annotation", sa.Column("track_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            "fk_annotation_track_id", "annotation", "video_track", ["track_id"], ["id"], ondelete="SET NULL"
        )
        op.create_index("ix_annotation_track", "annotation", ["track_id"])
    _backfill(op.get_bind())


_Seed = namedtuple("_Seed", ("label", "box"))  # only what tracker.match reads


def _box_of(row: RowMapping) -> Any:
    from visiofirm.domain import BBox
    from visiofirm.errors import ValidationFailed

    try:
        if row["width"] is not None and row["height"] is not None:
            return BBox(float(row["x"] or 0), float(row["y"] or 0), float(row["width"]), float(row["height"]))
        flat: list[float] = []
        if row["segmentation"]:
            stored = json.loads(row["segmentation"])
            if isinstance(stored, list) and len(stored) >= 6:
                flat = [float(v) for v in stored]
        if not flat and row["geometry"]:
            geometry = json.loads(row["geometry"])
            if isinstance(geometry, dict):
                bbox = geometry.get("bbox")
                if isinstance(bbox, list) and len(bbox) == 4:
                    return BBox(
                        float(bbox[0]), float(bbox[1]), max(1.0, float(bbox[2])), max(1.0, float(bbox[3]))
                    )
                points = geometry.get("points")
                if isinstance(points, list) and points:
                    flat = [float(v) for point in points for v in (point[0], point[1])]
                elif "x" in geometry and "y" in geometry:
                    return BBox(float(geometry["x"]), float(geometry["y"]), 1.0, 1.0)
        if len(flat) >= 4:
            xs, ys = flat[0::2], flat[1::2]
            return BBox(min(xs), min(ys), max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys)))
    except (TypeError, ValueError, KeyError, json.JSONDecodeError, ValidationFailed):
        pass
    return None


def _find(parent: dict[int, int], node: int) -> int:
    while parent.setdefault(node, node) != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def _union(parent: dict[int, int], a: int, b: int) -> None:
    root_a, root_b = _find(parent, a), _find(parent, b)
    if root_a != root_b:
        parent[root_b] = root_a


def _backfill(conn: Connection) -> None:
    """Give every existing video annotation a track id, chaining match() across keyframes.

    Human keyframes are paired from one keyframe frame to the next with the
    tracker's own ``match`` (same label, nearest centre); each chain becomes a
    track. Predictions are then given the track of the nearest annotated frame
    with the same pairing, and any prediction chain no keyframe owns becomes a
    track of its own. A track with no human annotation keeps the user id of
    its first row.
    """
    from visiofirm.tracker import match

    rows = conn.execute(
        sa.text(
            "SELECT f.video_id, f.frame_number, a.id, a.label, a.x, a.y, a.width, a.height, "
            "a.segmentation, a.geometry, a.confidence, a.user_id "
            "FROM annotation a JOIN frame f ON f.image_id = a.image_id "
            "ORDER BY f.video_id, f.frame_number, a.id"
        )
    ).mappings()
    by_video: dict[int, dict[int, list[RowMapping]]] = {}
    for row in rows:
        by_video.setdefault(row["video_id"], {}).setdefault(row["frame_number"], []).append(row)
    if not by_video:
        return
    now = datetime.now(UTC)

    def seeds(group: list[RowMapping]) -> list[_Seed]:
        return [_Seed(row["label"], _box_of(row)) for row in group]

    def pairs_for(first: list[RowMapping], second: list[RowMapping]) -> list[tuple[int, int]]:
        usable_first = [i for i, row in enumerate(first) if _box_of(row) is not None]
        usable_second = [j for j, row in enumerate(second) if _box_of(row) is not None]
        if not usable_first or not usable_second:
            return []
        paired = match(
            [seeds([first[i]])[0] for i in usable_first],
            [seeds([second[j]])[0] for j in usable_second],
        )
        return [(usable_first[i], usable_second[j]) for i, j in paired]

    for video_id, frames in by_video.items():
        parent: dict[int, int] = {}

        human_frames = [
            frame for frame in sorted(frames) if any(row["confidence"] is None for row in frames[frame])
        ]
        for start, end in zip(human_frames, human_frames[1:]):
            first = [row for row in frames[start] if row["confidence"] is None]
            second = [row for row in frames[end] if row["confidence"] is None]
            for i, j in pairs_for(first, second):
                _union(parent, first[i]["id"], second[j]["id"])
        # A prediction on a keyframe frame pairs with that frame's human rows.
        for frame in human_frames:
            first = [row for row in frames[frame] if row["confidence"] is None]
            second = [row for row in frames[frame] if row["confidence"] is not None]
            for i, j in pairs_for(first, second):
                _union(parent, first[i]["id"], second[j]["id"])

        assigned: dict[int, int] = {}
        human_nodes = [
            row["id"] for frame in human_frames for row in frames[frame] if row["confidence"] is None
        ]
        components: dict[int, list[int]] = {}
        for node in human_nodes:
            components.setdefault(_find(parent, node), []).append(node)
        rows_by_id = {row["id"]: row for group in frames.values() for row in group}
        for members in components.values():
            members.sort()
            first_row = rows_by_id[members[0]]
            human = next(
                (rows_by_id[node] for node in members if rows_by_id[node]["user_id"] is not None), first_row
            )
            track_id = conn.execute(
                _TRACKS.insert().values(
                    video_id=video_id,
                    label=first_row["label"],
                    attributes=None,
                    created_by=human["user_id"],
                    created_at=now,
                )
            ).inserted_primary_key[0]
            for node in members:
                assigned[node] = track_id

        # Predictions inherit the track of the nearest annotated frame, using match().
        pending: list[tuple[int, RowMapping]] = []
        frame_numbers = sorted(frames)
        for position, frame in enumerate(frame_numbers):
            remaining = [row for row in frames[frame] if row["confidence"] is not None]
            if not remaining:
                continue
            candidates = [frame, *reversed(frame_numbers[:position]), *frame_numbers[position + 1 :]]
            for candidate in candidates:
                if not remaining:
                    break
                wanted_labels = {row["label"] for row in remaining}
                references = [
                    (row, assigned[row["id"]])
                    for row in frames[candidate]
                    if row["id"] in assigned and row["label"] in wanted_labels
                ]
                if not references:
                    continue
                paired = pairs_for([row for row, _ in references], remaining)
                paired_right = {j for _, j in paired}
                for i, j in paired:
                    assigned[remaining[j]["id"]] = references[i][1]
                remaining = [row for index, row in enumerate(remaining) if index not in paired_right]
            pending.extend((frame, row) for row in remaining)

        # Predictions no keyframe owns: chain them across frames into new tracks.
        if pending:
            leftover_frames: dict[int, list[RowMapping]] = {}
            for frame, row in pending:
                leftover_frames.setdefault(frame, []).append(row)
            for node in (row["id"] for group in leftover_frames.values() for row in group):
                parent.setdefault(node, node)
            ordered = sorted(leftover_frames)
            for start, end in zip(ordered, ordered[1:]):
                first, second = leftover_frames[start], leftover_frames[end]
                for i, j in pairs_for(first, second):
                    _union(parent, first[i]["id"], second[j]["id"])
            leftovers: dict[int, list[int]] = {}
            for group in leftover_frames.values():
                for row in group:
                    leftovers.setdefault(_find(parent, row["id"]), []).append(row["id"])
            for members in leftovers.values():
                members.sort()
                first_row = rows_by_id[members[0]]
                track_id = conn.execute(
                    _TRACKS.insert().values(
                        video_id=video_id,
                        label=first_row["label"],
                        attributes=None,
                        created_by=first_row["user_id"],
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                for node in members:
                    assigned[node] = track_id

        for row_id, track_id in assigned.items():
            conn.execute(_ANNOTATIONS.update().where(_ANNOTATIONS.c.id == row_id).values(track_id=track_id))


def downgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    if sqlite:
        with op.batch_alter_table("annotation", recreate="always") as batch:
            batch.drop_index("ix_annotation_track")
            batch.drop_column("track_id")
    else:
        op.drop_constraint("fk_annotation_track_id", "annotation", type_="foreignkey")
        op.drop_index("ix_annotation_track", table_name="annotation")
        op.drop_column("annotation", "track_id")
    op.drop_index("ix_video_track_video", table_name="video_track")
    op.drop_table("video_track")
