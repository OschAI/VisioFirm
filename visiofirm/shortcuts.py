"""The editors' actions and their keys: the one list everything else reads.

The keydown handlers, the shortcuts card, the command palette, the tooltips,
the Preferences page and the checks all work from :data:`ACTIONS`. The browser
is sent the list with a person's own keys applied, by
:mod:`visiofirm.services.shortcuts`, and maps each id to what it does; it never
names a key itself.

Keys are written as :mod:`visiofirm.core.keys` spells them, ``ctrl+shift+z``.

Where two actions share a key on purpose (R turns the selected rotated box,
else takes the rectangle tool), the earlier in the list wins while it applies.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from visiofirm.domain import Media
from visiofirm.shortcut_action import BOTH, IMAGE, VIDEO, Action, Editor

_ONE_OBJECT = "Select an object first"
_ONE_SUGGESTION = "Select a suggestion first"
_CLOSED = ("polygon", "mask", "text_region")
_POINTS = ("polygon", "polyline", "keypoints")

ACTIONS: tuple[Action, ...] = (
    # ------------------------------------------------------------- general
    Action("palette.open", "Command palette", "General", BOTH, ("ctrl+k",)),
    Action("help.open", "Keyboard shortcuts", "General", BOTH, ("?",)),
    Action("guide.open", "Labelling guide", "General", BOTH, ("shift+g",)),
    Action("image.save", "Save", "General", IMAGE, ("ctrl+s",), edits=True),
    Action("image.approve", "Approve the image", "General", IMAGE, ("ctrl+shift+s",), edits=True),
    Action("video.save", "Save", "General", VIDEO, ("ctrl+s",), edits=True),
    Action("classes.search", "Search the classes", "General", BOTH, ("/",)),
    Action("classes.digit", "Pick a class", "General", BOTH, gesture="1–9"),
    Action("tasks.digit", "Switch task", "General", IMAGE, gesture="Alt+1–9"),
    # ------------------------------------------------------------ navigate
    Action(
        "image.previous",
        "Previous image",
        "Navigate",
        IMAGE,
        ("left",),
        help="Previous / next image",
        needs="This is the first image",
    ),
    Action(
        "image.next",
        "Next image",
        "Navigate",
        IMAGE,
        ("right",),
        help="Previous / next image",
        needs="This is the last image",
    ),
    Action("image.browse", "Back to the image grid", "Navigate", IMAGE),
    Action("video.play", "Play / pause", "Navigate", VIDEO, ("space",)),
    Action(
        "video.frame_previous",
        "Previous frame",
        "Navigate",
        VIDEO,
        ("left",),
        help="Previous / next frame",
        needs="This is the first frame",
    ),
    Action(
        "video.frame_next",
        "Next frame",
        "Navigate",
        VIDEO,
        ("right",),
        help="Previous / next frame",
        needs="This is the last frame",
    ),
    Action(
        "video.keyframe_previous",
        "Previous keyframe",
        "Navigate",
        VIDEO,
        ("shift+left",),
        help="Previous / next keyframe",
    ),
    Action(
        "video.keyframe_next",
        "Next keyframe",
        "Navigate",
        VIDEO,
        ("shift+right",),
        help="Previous / next keyframe",
    ),
    Action(
        "video.first",
        "First frame",
        "Navigate",
        VIDEO,
        ("home",),
        help="First / last frame",
        needs="This is the first frame",
    ),
    Action(
        "video.last",
        "Last frame",
        "Navigate",
        VIDEO,
        ("end",),
        help="First / last frame",
        needs="This is the last frame",
    ),
    Action("video.loop", "Loop", "Navigate", VIDEO, ("l",)),
    Action("video.previous", "Previous video", "Navigate", VIDEO, needs="There is no other video"),
    Action("video.next", "Next video", "Navigate", VIDEO, needs="There is no other video"),
    # ----------------------------------------------------------- keypoints
    # Before the tools and the timeline: while a pose is placed, its keys win.
    Action(
        "keypoints.occluded",
        "Place the next point as occluded",
        "Keypoints",
        BOTH,
        ("o",),
        types=("keypoints",),
        edits=True,
        needs="Start placing a pose first",
    ),
    Action(
        "keypoints.skip",
        "Skip the next point (not labelled)",
        "Keypoints",
        BOTH,
        ("n",),
        types=("keypoints",),
        edits=True,
        needs="Start placing a pose first",
    ),
    Action("keypoints.tab", "Next point", "Keypoints", BOTH, types=("keypoints",), gesture="Tab"),
    Action("keypoints.finish", "Finish the pose", "Keypoints", BOTH, types=("keypoints",), gesture="Enter"),
    # ------------------------------------------------------------ timeline
    Action(
        "timeline.segment",
        "Mark a segment: hold from start to end",
        "Timeline",
        VIDEO,
        ("s",),
        types=("segment",),
        edits=True,
    ),
    Action(
        "timeline.event",
        "Mark an event at this frame",
        "Timeline",
        VIDEO,
        ("m",),
        types=("event",),
        edits=True,
    ),
    Action(
        "timeline.previous",
        "Previous event or segment",
        "Timeline",
        VIDEO,
        ("[",),
        types=("event", "segment"),
        help="Previous / next event or segment",
        needs="No other frame has an event or a segment",
    ),
    Action(
        "timeline.next",
        "Next event or segment",
        "Timeline",
        VIDEO,
        ("]",),
        types=("event", "segment"),
        help="Previous / next event or segment",
        needs="No other frame has an event or a segment",
    ),
    Action("range.start", "Range starts here", "Timeline", VIDEO, ("i",), help="Range starts / ends here"),
    Action("range.end", "Range ends here", "Timeline", VIDEO, ("o",), help="Range starts / ends here"),
    Action("range.clear", "Clear the range", "Timeline", VIDEO, needs="Mark a range first"),
    Action("range.drag", "Select a range on the timeline", "Timeline", VIDEO, gesture="Shift+Drag"),
    Action("video.track", "Track through the range", "Timeline", VIDEO, ("t",), edits=True),
    Action(
        "video.keyframe",
        "Make the selected tracked object a keyframe",
        "Timeline",
        VIDEO,
        ("k",),
        edits=True,
        needs="Select a tracked object first",
    ),
    Action(
        "timeline.zoom_in",
        "Zoom the timeline in",
        "Timeline",
        VIDEO,
        ("plus", "="),
        help="Zoom the timeline",
        needs="The timeline is zoomed in all the way",
    ),
    Action(
        "timeline.zoom_out",
        "Zoom the timeline out",
        "Timeline",
        VIDEO,
        ("-",),
        help="Zoom the timeline",
        needs="The whole timeline is in view",
    ),
    Action("timeline.wheel", "Zoom the timeline", "Timeline", VIDEO, gesture="Ctrl+Scroll"),
    # ---------------------------------------------------------------- edit
    Action("edit.undo", "Undo", "Edit", BOTH, ("ctrl+z",), edits=True, needs="Nothing to undo"),
    Action(
        "edit.redo", "Redo", "Edit", BOTH, ("ctrl+y", "ctrl+shift+z"), edits=True, needs="Nothing to redo"
    ),
    Action(
        "suggestion.accept",
        "Accept the selected suggestion",
        "Suggestions",
        IMAGE,
        ("y",),
        edits=True,
        needs=_ONE_SUGGESTION,
        help="Accept / reject the selected suggestion",
    ),
    Action(
        "suggestion.reject",
        "Reject the selected suggestion",
        "Suggestions",
        IMAGE,
        ("n",),
        edits=True,
        needs=_ONE_SUGGESTION,
        help="Accept / reject the selected suggestion",
    ),
    Action(
        "suggestion.next",
        "Select the next suggestion",
        "Suggestions",
        IMAGE,
        ("u",),
        not_types=("classification",),
        needs="No suggestion is waiting on this image",
    ),
    Action("history.open", "History of this image", "Edit", IMAGE, ("shift+h",)),
    Action(
        "edit.delete",
        "Delete selected",
        "Edit",
        BOTH,
        ("delete", "backspace"),
        not_types=("mask",),
        edits=True,
        needs=_ONE_OBJECT,
    ),
    Action(
        "edit.duplicate",
        "Duplicate selected",
        "Edit",
        BOTH,
        ("ctrl+d",),
        not_types=("mask",),
        edits=True,
        needs=_ONE_OBJECT,
    ),
    Action(
        "edit.copy",
        "Copy selected",
        "Edit",
        BOTH,
        ("ctrl+c",),
        not_types=("mask",),
        edits=True,
        needs=_ONE_OBJECT,
        help="Copy / paste",
    ),
    Action(
        "edit.paste", "Paste", "Edit", BOTH, ("ctrl+v",), not_types=("mask",), edits=True, help="Copy / paste"
    ),
    Action("edit.deselect", "Deselect", "Edit", BOTH, ("ctrl+a",), not_types=("mask",), needs=_ONE_OBJECT),
    Action(
        "attributes.mode",
        "Attribute mode: Tab through objects, digits set values",
        "Edit",
        BOTH,
        ("a",),
        not_types=("mask", "classification", "event", "segment"),
        edits=True,
        needs="There is no object to step through",
    ),
    Action("attributes.digit", "Set an attribute of the selected object", "Edit", BOTH, gesture="Alt+1–9"),
    Action("fields.digit", "Set an item field", "Edit", BOTH, gesture="Shift+1–9"),
    *(
        Action(
            f"object.nudge_{direction}",
            f"Nudge {direction}",
            "Edit",
            IMAGE,
            (f"ctrl+{direction}",),
            not_types=("mask", "classification"),
            edits=True,
            needs=_ONE_OBJECT,
            help="Nudge selected",
        )
        for direction in ("left", "right", "up", "down")
    ),
    Action(
        "object.rotate",
        "Rotate the selected box: hold and move",
        "Edit",
        IMAGE,
        ("r",),
        types=("obb", "text_region"),
        edits=True,
        needs="Select a box first",
    ),
    Action(
        "polygon.insert",
        "Add a point to the selected shape",
        "Edit",
        IMAGE,
        types=("polygon", "polyline", "text_region"),
        gesture="Ctrl+Click",
    ),
    Action(
        "polygon.remove",
        "Delete a point of the selected shape",
        "Edit",
        IMAGE,
        types=(*_POINTS, "text_region"),
        gesture="Alt+Click",
    ),
    Action("polygon.close", "Close the polygon", "Edit", BOTH, types=_CLOSED, gesture="Enter"),
    Action("polyline.finish", "Finish the polyline", "Edit", IMAGE, types=("polyline",), gesture="Enter"),
    Action(
        "draft.back",
        "Take back the last point of the shape being drawn",
        "Edit",
        BOTH,
        types=(*_POINTS, "mask", "text_region"),
        gesture="Backspace",
    ),
    Action(
        "draft.drop",
        "Drop the shape being drawn",
        "Edit",
        BOTH,
        types=(*_POINTS, "mask", "text_region"),
        gesture="Esc",
    ),
    # --------------------------------------------------------------- tools
    Action("tool.select", "Select", "Tools", BOTH, ("s",), not_types=("mask", "classification")),
    Action("tool.rect", "Rectangle", "Tools", BOTH, ("r",), types=("box", "obb"), edits=True),
    Action("tool.text_box", "Text box", "Tools", IMAGE, ("t", "r"), types=("text_region",), edits=True),
    Action("tool.polygon", "Polygon", "Tools", BOTH, ("p",), types=_CLOSED, edits=True),
    Action(
        "tool.magic",
        "One-click (SAM)",
        "Tools",
        IMAGE,
        ("m",),
        types=("polygon", "mask", "box3d"),
        edits=True,
    ),
    Action("tool.keypoints", "Keypoints", "Tools", IMAGE, ("k",), types=("keypoints",), edits=True),
    # K is the keyframe key of the video editor, so this one starts without a key there.
    Action("tool.video_keypoints", "Keypoints", "Tools", VIDEO, types=("keypoints",), edits=True),
    Action("tool.polyline", "Polyline", "Tools", IMAGE, ("l",), types=("polyline",), edits=True),
    Action("tool.point", "Point", "Tools", IMAGE, ("t",), types=("point",), edits=True),
    Action("tool.order", "Reading order", "Tools", IMAGE, ("o",), types=("text_region",), edits=True),
    Action("tool.brush", "Brush", "Tools", IMAGE, ("b",), types=("mask",), edits=True),
    Action(
        "tool.eraser", "Eraser (the picked class only)", "Tools", IMAGE, ("e",), types=("mask",), edits=True
    ),
    Action("tool.fill", "Fill an area", "Tools", IMAGE, ("f",), types=("mask",), edits=True),
    Action(
        "brush.smaller",
        "Smaller brush",
        "Tools",
        IMAGE,
        ("[",),
        types=("mask",),
        help="Smaller / larger brush",
    ),
    Action(
        "brush.larger", "Larger brush", "Tools", IMAGE, ("]",), types=("mask",), help="Smaller / larger brush"
    ),
    Action("brush.wheel", "Brush size", "Tools", IMAGE, types=("mask",), gesture="Ctrl+Scroll"),
    Action("tool.box3d", "3D box", "Tools", IMAGE, ("b",), types=("box3d",), edits=True),
    # ---------------------------------------------------------------- text
    *(
        Action(
            f"text.{name}",
            label,
            "Text",
            IMAGE,
            (f"alt+{direction}",),
            types=("text_region",),
            edits=True,
            needs=f"Select a line with another {beside} it",
            help="Move the line in reading order",
        )
        for name, label, direction, beside in (
            ("earlier", "Read the selected line earlier", "up", "before"),
            ("later", "Read the selected line later", "down", "after"),
        )
    ),
    Action(
        "text.enter", "Next line, in the text list", "Text", IMAGE, types=("text_region",), gesture="Enter"
    ),
    # ------------------------------------------------------------------ 3D
    *(
        Action(
            id_,
            label,
            "3D",
            IMAGE,
            (key,),
            types=("box3d",),
            edits=True,
            needs="Select a 3D box first",
            help=row,
        )
        for id_, label, key, row in (
            ("box3d.raise", "Raise the 3D box", "ctrl+shift+up", "Raise / lower the 3D box"),
            ("box3d.lower", "Lower the 3D box", "ctrl+shift+down", "Raise / lower the 3D box"),
            ("box3d.turn_left", "Turn the 3D box left by 1°", "z", "Turn the 3D box by 1°"),
            ("box3d.turn_right", "Turn the 3D box right by 1°", "x", "Turn the 3D box by 1°"),
            ("box3d.turn_left_5", "Turn the 3D box left by 5°", "shift+z", "Turn the 3D box by 5°"),
            ("box3d.turn_right_5", "Turn the 3D box right by 5°", "shift+x", "Turn the 3D box by 5°"),
        )
    ),
    Action("box3d.orbit", "Orbit the 3D view", "3D", IMAGE, types=("box3d",), gesture="Drag"),
    Action("box3d.pan", "Pan the 3D view", "3D", IMAGE, types=("box3d",), gesture="Right+Drag"),
    # ---------------------------------------------------------------- view
    Action("view.reset", "Reset the view", "View", IMAGE, ("space",)),
    Action("view.pan", "Move the picture", "View", IMAGE, gesture="Space+Drag"),
    Action("video.fit", "Fit the frame", "View", VIDEO, ("f",)),
    Action("view.grid", "Toggle the grid", "View", BOTH, ("g",)),
    Action("view.zoom_in", "Zoom in", "View", IMAGE, ("plus", "="), help="Zoom in / out"),
    Action("view.zoom_out", "Zoom out", "View", IMAGE, ("-",), help="Zoom in / out"),
    Action("video.zoom_in", "Zoom the frame in", "View", VIDEO),
    Action("video.zoom_out", "Zoom the frame out", "View", VIDEO),
    Action("panel.fold", "Fold or open the side panel", "View", IMAGE, ("]",), not_types=("mask",)),
    Action("panel.object", "Object panel", "View", IMAGE),
    Action("panel.info", "Info panel", "View", IMAGE),
    Action("panel.fields", "Item fields panel", "View", IMAGE, needs="This project has no item fields"),
    Action("panel.comments", "Comments panel", "View", IMAGE),
    Action("panel.text", "Text lines panel", "View", IMAGE, types=("text_region",)),
    Action("view.wheel", "Zoom", "View", BOTH, gesture="Scroll"),
    Action("view.wheel_fine", "Fine zoom", "View", IMAGE, gesture="Alt+Scroll"),
    Action("view.drag", "Pan", "View", BOTH, gesture="Shift+Drag"),
)

BY_ID: Mapping[str, Action] = {action.id: action for action in ACTIONS}


def taken_by(key: str, media: Media, types: Collection[str]) -> Action | None:
    """The action whose default key this is, in the editor with tasks of these types in hand."""
    editor: Editor = "video" if media == "video" else "image"
    return next((a for a in ACTIONS if key in a.keys and a.applies(editor, types)), None)
