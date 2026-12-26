"""An answer's record has the methods of the project calls it stands for (both clients alike: test_sdk_twins.py)."""

from __future__ import annotations

import inspect

from sdk_source import arguments_of, public_members

from visiofirm.sdk import Admin, Project
from visiofirm.sdk._sync import records

# An answer's record, as ``image.skip()``: the call it stands for, and what it fills in itself.
RECORD_FOR: dict[str, tuple[str, tuple[str, ...]]] = {
    **{
        f"{record}.{method}": (f"Project.{method}", ("item_id",))
        for record in ("Image", "Video")
        for method in ("set_meta", "response", "respond", "validate_response")
    },
    **{
        f"Image.{method}": (f"Project.{method}", ("filename",))
        for method in (
            "annotations",
            "save_annotations",
            "save_predictions",
            "claim",
            "skip",
            "render",
            "read_text",
        )
    },
    "Image.track_time": ("Project.log_time", ("filename",)),
    "Image.reject": ("Project.review", ("filename", "decision", "comment")),
    "Video.frames": ("Project.video_frames", ("video_id",)),
    "Video.annotations": ("Project.video_annotations", ("video_id",)),
    "Video.tracks": ("Project.tracks", ("video_id",)),
    "Video.accept_predictions": ("Project.accept_predictions", ("video_id", "images", "annotation_ids")),
    "Track.update": ("Project.update_track", ("track_id",)),
    "Track.split": ("Project.split_track", ("track_id",)),
    "Track.merge": ("Project.merge_tracks", ("track_id",)),
    "Track.delete": ("Project.delete_track", ("track_id",)),
    "Track.set": ("Project.set_track_attribute", ("track_id", "key")),
    "Run.evaluate": ("Project.evaluate_run", ("run_id",)),
    "Incident.events": ("Admin.incident_events", ("incident_id",)),
    "Incident.github_issue": ("Admin.github_issue", ("incident_id",)),
}
# Those that choose an argument for you, or only read the record.
RECORD_OWN = {
    "Image.accept",
    "Image.text",
    "Queue.next",
    "Incident.resolve",
    "Incident.ignore",
    "Incident.reopen",
}
RECORD_BASES = ("ProjectRecord", "Item")


def test_a_record_has_the_methods_of_its_project_calls():
    """``image.skip(...)`` is ``project.skip(filename, ...)``: it takes every argument of it but the image."""
    made = {
        f"{name}.{method}": member
        for name, cls in vars(records).items()
        if inspect.isclass(cls) and cls.__module__ == records.__name__ and name not in RECORD_BASES
        for method, member in public_members(cls).items()
        if callable(member) and method != "bind"
    }
    assert not sorted(set(made) - set(RECORD_FOR) - set(RECORD_OWN)), "record methods to add to RECORD_FOR"
    assert not sorted({*RECORD_FOR, *RECORD_OWN} - set(made)), "records lack methods of RECORD_FOR"
    short = []
    for method, (call, given) in RECORD_FOR.items():
        cls, _, name = call.partition(".")
        wanted = arguments_of(public_members({"Project": Project, "Admin": Admin}[cls])[name]).keys() - set(
            given
        )
        short += [
            f"{method} lacks {argument}" for argument in sorted(wanted - arguments_of(made[method]).keys())
        ]
    assert not short
