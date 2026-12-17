"""The editors' actions and their keys: the one list everything else reads.

The keydown handlers, the shortcuts card, the command palette, the tooltips,
the Preferences page and the checks below all work from :data:`ACTIONS`. The
browser is sent the list with a person's own keys applied (:func:`resolve`)
and maps each id to what it does; it never names a key itself.

Keys are written as :mod:`visiofirm.keys` spells them, ``ctrl+shift+z``.

Where two actions share a key on purpose (R turns the selected rotated box,
else takes the rectangle tool), the earlier in the list wins while it applies.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal

from sqlalchemy import select

from visiofirm.db.engine import connection
from visiofirm.db.tables import project, project_class, project_task
from visiofirm.domain import Media
from visiofirm.errors import ValidationFailed
from visiofirm.keys import label, normalize
from visiofirm.schemas import ShortcutAction, Shortcuts, ShortcutWarning

Editor = Literal["image", "video"]
IMAGE: tuple[Editor, ...] = ("image",)
VIDEO: tuple[Editor, ...] = ("video",)
BOTH: tuple[Editor, ...] = ("image", "video")

GROUPS = ("General", "Navigate", "Tools", "Edit", "Keypoints", "Text", "3D", "Timeline", "View")
MAX_KEYS = 3


@dataclass(frozen=True)
class Action:
    """One thing an editor does. ``types`` limits it to tasks of those annotation types."""

    id: str
    label: str
    group: str
    editors: tuple[Editor, ...]
    keys: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    not_types: tuple[str, ...] = ()
    #: It changes annotations, so a read-only pass or archived project has no use for it.
    edits: bool = False
    #: What has to be there first, said where the action is offered but cannot run.
    needs: str = ""
    #: Rows of the shortcuts card with the same text are one row.
    help: str = ""
    #: A mouse gesture or a family of keys: listed in the card, never run or remapped from here.
    gesture: str = ""

    def applies(self, editor: Editor, types: Iterable[str]) -> bool:
        """Whether a task of one of these types has it."""
        if editor not in self.editors:
            return False
        found = set(types)
        return (not self.types or bool(found & set(self.types))) and not (
            self.not_types and found <= set(self.not_types)
        )


_ONE_OBJECT = "Select an object first"
_CLOSED = ("polygon", "mask", "text_region")

ACTIONS: tuple[Action, ...] = (
    # ------------------------------------------------------------- general
    Action("palette.open", "Command palette", "General", BOTH, ("ctrl+k",)),
    Action("help.open", "Keyboard shortcuts", "General", BOTH, ("?",)),
    Action("guide.open", "Labelling guide", "General", BOTH, ("shift+g",)),
    Action("image.approve", "Approve and save", "General", IMAGE, ("ctrl+s",), edits=True),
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
    Action("keypoints.finish", "Finish the pose", "Keypoints", BOTH, types=("keypoints",), gesture="Esc"),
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
    Action("polygon.close", "Close the polygon", "Edit", BOTH, types=_CLOSED, gesture="Esc"),
    Action("polyline.finish", "Finish the polyline", "Edit", IMAGE, types=("polyline",), gesture="Enter"),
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

# --------------------------------------------------------------- kept keys
# Combinations the browser or the system keeps: a page either never sees them or would break them.
_BROWSER = frozenset(
    "ctrl+w ctrl+t ctrl+n ctrl+q ctrl+r ctrl+l ctrl+p ctrl+f ctrl+j ctrl+h ctrl+u ctrl+tab ctrl+plus ctrl+- ctrl+= "
    "ctrl+shift+w ctrl+shift+t ctrl+shift+n ctrl+shift+r ctrl+shift+i ctrl+shift+j ctrl+shift+c ctrl+shift+tab "
    "ctrl+shift+delete alt+f4 alt+left alt+right alt+home alt+d alt+e alt+f alt+tab f1 f3 f5 f6 f7 f10 f11 f12".split()
)
# Keys whose meaning depends on what is in hand: they close, confirm and move the focus.
_KEPT = frozenset({"esc", "enter", "tab"})


# ----------------------------------------------------------------- conflicts
def _together(a: Action, b: Action) -> bool:
    """Whether one editor can have both at once. A video's tasks are all in hand at once."""
    if "video" in a.editors and "video" in b.editors:
        return True
    if not set(a.editors) & set(b.editors):
        return False
    from visiofirm.annotypes import all_types

    return any(a.applies("image", [kind.key]) and b.applies("image", [kind.key]) for kind in all_types())


@cache
def shared_defaults() -> frozenset[frozenset[str]]:
    """The pairs that share a key as shipped: the first in the list wins while it applies."""
    found = set()
    for index, a in enumerate(ACTIONS):
        for b in ACTIONS[index + 1 :]:
            if set(a.keys) & set(b.keys) and _together(a, b):
                found.add(frozenset((a.id, b.id)))
    return frozenset(found)


def _conflicts(action: Action, key: str, keys: Mapping[str, Sequence[str]]) -> list[Action]:
    """The other actions already on this key wherever ``action`` is offered."""
    return [
        other
        for other in ACTIONS
        if other.id != action.id
        and key in keys[other.id]
        and frozenset((action.id, other.id)) not in shared_defaults()
        and _together(action, other)
    ]


def check(overrides: Mapping[str, Sequence[str]], known: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """A person's own keys, in one spelling and without those equal to the default.

    Refused: an unknown or fixed action, a key the browser keeps, a digit
    (they pick classes, fields and tasks) and a key another action has.
    ``known`` are the keys already stored: an action a release adds later with
    one of them must not block every other change (:func:`resolve` takes it away).
    """
    own: dict[str, list[str]] = {}
    for action_id, combos in overrides.items():
        action = BY_ID.get(action_id)
        if action is None:
            raise ValidationFailed("No such action", action=action_id)
        if action.gesture:
            raise ValidationFailed(f"“{action.label}” has no key to change", action=action_id)
        if len(combos) > MAX_KEYS:
            raise ValidationFailed(f"An action takes at most {MAX_KEYS} shortcuts", action=action_id)
        keys = list(dict.fromkeys(normalize(combo) for combo in combos))
        for key in keys:
            _refuse_reserved(action, key)
        if keys != list(action.keys):
            own[action_id] = keys
    effective = {action.id: own.get(action.id, action.keys) for action in ACTIONS}
    for action in ACTIONS:
        if own.get(action.id) == known.get(action.id):
            continue
        for key in effective[action.id]:
            found = _conflicts(action, key, effective)
            if found:
                names = " and ".join(f"“{other.label}”" for other in found)
                raise ValidationFailed(
                    f"{label(key)} is already {names}",
                    action=action.id,
                    key=key,
                    conflicts=[other.id for other in found],
                )
    return own


def _refuse_reserved(action: Action, key: str) -> None:
    bare = key.rsplit("+", 1)[-1]
    if key in _BROWSER and key not in action.keys:
        raise ValidationFailed(f"{label(key)} belongs to the browser", action=action.id, key=key)
    if bare in _KEPT:
        raise ValidationFailed(
            f"{label(bare)} closes, confirms or moves the focus, so it cannot be changed",
            action=action.id,
            key=key,
        )
    if bare.isdigit():
        raise ValidationFailed(
            "Digits pick classes, fields and tasks, so a tool cannot use them", action=action.id, key=key
        )


def stored(overrides: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """Keys read back from the database: an action a later release dropped is ignored."""
    return {
        action_id: list(keys)
        for action_id, keys in overrides.items()
        if action_id in BY_ID and not BY_ID[action_id].gesture
    }


def resolve(overrides: Mapping[str, Sequence[str]]) -> list[ShortcutAction]:
    """Every action with the keys it answers to. A key someone chose is taken from any default that has it:
    a release that gives a new action the same one does not break theirs."""
    out: list[ShortcutAction] = []
    for action in ACTIONS:
        keys = list(overrides.get(action.id, action.keys))
        if action.id not in overrides:
            keys = [
                key
                for key in keys
                if not any(
                    key in taken
                    and frozenset((action.id, other)) not in shared_defaults()
                    and _together(action, BY_ID[other])
                    for other, taken in overrides.items()
                )
            ]
        out.append(
            ShortcutAction(
                id=action.id,
                label=action.label,
                group=action.group,
                editors=list(action.editors),
                types=list(action.types),
                not_types=list(action.not_types),
                keys=keys,
                default_keys=list(action.keys),
                edits=action.edits,
                needs=action.needs,
                help=action.help,
                gesture=action.gesture,
            )
        )
    return out


# ------------------------------------------------------------- class hotkeys
def taken_by(key: str, media: Media, types: Collection[str]) -> Action | None:
    """The action whose default key this is, in the editor with tasks of these types in hand."""
    editor: Editor = "video" if media == "video" else "image"
    return next((a for a in ACTIONS if key in a.keys and a.applies(editor, types)), None)


def view(user_id: int, overrides: Mapping[str, Sequence[str]]) -> Shortcuts:
    """What ``GET /me/shortcuts`` answers: the actions, the person's own keys and where a class hides one."""
    return Shortcuts(
        groups=list(GROUPS),
        actions=resolve(overrides),
        custom={key: list(value) for key, value in overrides.items()},
        warnings=_class_warnings(user_id, overrides),
    )


def _class_warnings(user_id: int, overrides: Mapping[str, Sequence[str]]) -> list[ShortcutWarning]:
    """Classes of the person's projects that use one of their own keys: the class wins in that project."""
    from visiofirm.db.accounts import get_account_store

    chosen = {key: BY_ID[action_id] for action_id, keys in overrides.items() for key in keys}
    if not chosen:
        return []
    folders = [record.name for record in get_account_store().projects_visible_to(user_id)]
    keyed = (
        select(
            project.c.folder,
            project.c.setup_type,
            project.c.id,
            project_task.c.id,
            project_class.c.name,
            project_class.c.hotkey,
        )
        .join(project_task, project_task.c.project_id == project.c.id)
        .join(project_class, project_class.c.task_id == project_task.c.id)
        .where(
            project.c.folder.in_(folders),
            project_task.c.archived_at.is_(None),
            project_class.c.hotkey.in_(list(chosen)),
        )
        .order_by(project.c.folder, project_class.c.position)
    )
    from visiofirm.annotypes import listed_task
    from visiofirm.domain import SetupType

    found = []
    tasks: dict[int, list[tuple[int, str]]] = {}
    with connection() as conn:
        rows = conn.execute(keyed).all()
        for project_id, task_id, type_key in conn.execute(
            select(project_task.c.project_id, project_task.c.id, project_task.c.type_key)
            .where(
                project_task.c.project_id.in_({row[2] for row in rows}), project_task.c.archived_at.is_(None)
            )
            .order_by(project_task.c.position, project_task.c.id)
        ):
            tasks.setdefault(project_id, []).append((task_id, type_key))
    for folder, setup_type, project_id, task_id, name, hotkey in rows:
        action = chosen[hotkey]
        editor: Editor = "video" if SetupType(setup_type).media == "video" else "image"
        types = [
            type_key for found_id, type_key in tasks[project_id] if editor == "video" or found_id == task_id
        ]
        if editor == "video" and tasks[project_id][listed_task(types)][0] != task_id:
            continue
        if action.applies(editor, types):
            found.append(
                ShortcutWarning(
                    action=action.id,
                    key=hotkey,
                    project=folder,
                    class_name=name,
                    message=f"{label(hotkey)} picks “{name}” in {folder}, so “{action.label}” "
                    "has no key while its classes are in hand",
                )
            )
    return found
