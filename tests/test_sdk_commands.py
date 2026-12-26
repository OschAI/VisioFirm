"""Every SDK method has a command that passes its arguments, or a reason below."""

from __future__ import annotations

import ast

from sdk_source import CLASSES, ROOT, WAITS, arguments_of, public_members

from visiofirm.sdk import Admin, Client, Job, Project
from visiofirm.sdk._sync.account import MyShortcuts
from visiofirm.sdk._sync.fields import Columns, Fields
from visiofirm.sdk._sync.tasks import Tasks
from visiofirm.sdk._sync.webhooks import Webhooks

# The command line: the SDK methods no command calls, by why.
EDITED = "drawn and corrected in the editor, or by a script through the SDK"
MODEL_NOW = "one image at a time, with a picture or a mask as its answer: the editor, or a script"
PERSON = "an account's own settings page, or `visiofirm login`"
ADMIN_PAGE = "the admin console's page"
PROGRAM = "for a program: the commands print what it answers where they need it"
NO_COMMAND: dict[str, str] = {
    "MyShortcuts.reset": "`prefs shortcuts ACTION=` puts an action back on its default, through set",
    "Project.guide_status": "the editor shows the guide, and asks for it to be acknowledged",
    "Project.acknowledge_guide": "the editor shows the guide, and asks for it to be acknowledged",
    "Project.history": "the editor's History pane",
    "Project.request_class_change": "a class list is edited, and a change of it asked for, on the settings page",
    **dict.fromkeys(
        (
            *(f"Project.{m}" for m in ("save_annotations", "save_batch", "save_predictions", "batch")),
            *(f"Project.{m}" for m in ("update_annotation", "delete_annotation", "delete_annotations")),
            *(f"Project.{m}" for m in ("relabel", "annotations", "save_frame_annotations", "label_map")),
            "Project.save_video_annotations",
            *(f"Project.{m}" for m in ("set_label_map", "start_annotation_set", "save_annotation_set")),
            *(f"Project.{m}" for m in ("annotation_set", "delete_annotation_set", "create_track")),
            *(f"Project.{m}" for m in ("set_reading_order", "set_meta", "set_items_meta")),
            *(f"Project.{m}" for m in ("edit_comment", "delete_comment", "undo_agent_session")),
            *(f"Project.{m}" for m in ("claim", "release", "skip", "review", "grid_view", "set_grid_view")),
            *(f"Project.{m}" for m in ("set_scene_up", "convert_scene")),
        ),
        EDITED,
    ),
    **dict.fromkeys(
        (
            *(f"Project.{m}" for m in ("detect", "segment", "lift_box3d", "camera", "cached_depth")),
            *(f"Project.{m}" for m in ("depth_preview", "point_cloud", "scene", "scene_points")),
            *(f"Project.{m}" for m in ("click_box", "fit_box", "render", "thumbnail")),
        ),
        MODEL_NOW,
    ),
    **dict.fromkeys(
        (
            *(f"Project.{m}" for m in ("add_classes", "rename_class", "merge_classes", "delete_class")),
            *(f"Project.{m}" for m in ("reorder_classes", "guide", "set_guide", "copy_schema_from")),
            *(f"Project.{m}" for m in ("settings", "update_settings", "set_annotation_style", "classes")),
        ),
        "one part of project.json, which `visiofirm document` prints and applies, or of the settings page",
    ),
    **dict.fromkeys(
        (
            *(f"Project.{m}" for m in ("archive", "unarchive", "delete", "transfer", "set_visibility")),
            *(f"Client.{m}" for m in ("create_org", "members", "set_member", "remove_member", "invite")),
            *(f"Client.{m}" for m in ("invitations", "cancel_invitation", "org_logo", "set_org_logo")),
            "Client.delete_org_logo",
            "Client.orgs",
            "Client.projects",
        ),
        "`visiofirm projects` and `visiofirm workspaces` do it on the server itself; the web page remotely",
    ),
    **dict.fromkeys(
        (
            *(f"Client.{m}" for m in ("change_password", "sessions", "sign_out", "sign_out_others")),
            *(f"Client.{m}" for m in ("two_factor", "enrol_two_factor", "confirm_two_factor")),
            *(f"Client.{m}" for m in ("new_recovery_codes", "disable_two_factor", "passkeys")),
            *(f"Client.{m}" for m in ("rename_passkey", "delete_passkey", "tokens", "create_api_key")),
        ),
        PERSON,
    ),
    **dict.fromkeys(
        (
            *(f"Admin.{m}" for m in ("act", "settings", "set_admins", "set_agents", "usage", "live")),
            *(f"Admin.{m}" for m in ("set_agents_may_administer", "tokens", "incident_settings")),
            *(f"Admin.{m}" for m in ("set_incident_settings", "incidents_summary", "incident_events")),
            "Admin.github_issue",
            "Admin.create_token",
            "Admin.revoke_token",
        ),
        ADMIN_PAGE,
    ),
    **dict.fromkeys(
        (
            *(f"Client.{m}" for m in ("assistant", "tools", "call_tool", "request", "from_env", "close")),
            *(f"Client.{m}" for m in ("job", "jobs", "health", "models", "devices", "admin")),
            *(f"Client.{m}" for m in ("annotation_types", "tracking_options", "suggest_project_name")),
            *(f"Client.{m}" for m in ("inspect_upload", "create_project_from_template", "project")),
            *(f"Project.{m}" for m in ("image_counts", "image_position", "images", "sample", "statistics")),
            *(f"Project.{m}" for m in ("video_frames", "download_images", "delete_images", "import_files")),
            "Project.export_contents",
            *(f"Project.{m}" for m in ("track_keypoints", "webhooks", "tasks", "fields", "columns")),
            "Job.events",
            "Webhooks.get",
            "Webhooks.events",
            "Columns.update",
            "Project.run",
            "Project.items",
        ),
        PROGRAM,
    ),
}
IN_FILE = "in the JSON file the command reads"
BY_FILTERS = "an annotation's id is not something the terminal shows; the other filters are"
# What a command does not pass to the method it calls, and why.
NO_COMMAND_OPTION: dict[str, str] = {
    "poll": WAITS,
    "timeout": WAITS,
    "set": "its other spelling, set_id, is passed",
    "annotation_ids": BY_FILTERS,
    **dict.fromkeys(
        (f"Project.respond.{a}" for a in ("confidence", "if_match", "origin", "run_id", "schema_version")),
        "for a program writing answers",
    ),
    **dict.fromkeys(
        (
            f"Project.export.{a}"
            for a in ("extract_frames", "images", "semantic", "splits", "tasks", "videos")
        ),
        "a clone is the whole dataset, so that a pull can refresh it; the export page and the SDK narrow one",
    ),
    "Project.export.format": "the first argument, fmt, is passed",
    "Project.version_status.branch": "`visiofirm status` is about main, which the editor writes",
    "Project.refs.kind": "`visiofirm tag` and `log` show both",
    "Project.upload.batch_size": "chosen for the connection, not by a person",
    "Project.ocr.images": "`visiofirm ocr IMAGE` reads one, --preannotate the rest",
    "Project.preannotate.engine": "`visiofirm ocr --preannotate` takes it",
    "Project.preannotate.granularity": "`visiofirm ocr --preannotate` takes it",
    "Project.preannotate.languages": "`visiofirm ocr --preannotate` takes it",
    **dict.fromkeys(
        (f"Project.{m}.etags" for m in ("update_track", "split_track", "merge_tracks", "delete_track")),
        "a command shows no tags: it changes what is there",
    ),
    "Project.update_track.attributes": "`visiofirm track-attr` sets one",
    "Project.video_annotations.task": "`visiofirm videos` and `track` count and follow every task's",
    "Project.comment.at": "a point on the image is clicked in the editor",
    "Project.save_as_template.key": "made from the name",
    "Client.create_template.key": "made from the name",
    "Client.create_template.project": "save_as_template sends it",
    "Client.create_project.attributes": "`visiofirm document` adds them after",
    "Client.create_project.tasks": "`visiofirm tasks` and `document` add them after",
    **dict.fromkeys(
        (f"Client.create_token.{a}" for a in ("scopes", "projects", "expires_in_days")),
        "`visiofirm login` makes its own full token; others are made on the account page",
    ),
    **dict.fromkeys((f"Project.class_schema.{a}" for a in ("attributes", "skeleton", "hotkey")), IN_FILE),
    "Columns.add.**": IN_FILE,
    **dict.fromkeys((f"Admin.incidents.{a}" for a in ("since", "release", "project")), ADMIN_PAGE),
    "Admin.orgs.include_bytes": "the command always shows them",
}


def _command_calls() -> dict[str, set[str]]:
    """Each SDK method the remote commands call, and the arguments they pass it."""
    groups = {"tasks": Tasks, "fields": Fields, "columns": Columns, "hooks": Webhooks, "webhooks": Webhooks}
    groups["shortcuts"] = MyShortcuts
    found: dict[str, set[str]] = {}
    sources = [path.read_text(encoding="utf-8") for path in (ROOT / "visiofirm" / "cli").glob("*.py")]
    for source in (text for text in sources if "cli.server" in text or "visiofirm.sdk" in text):
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            on = node.func.value
            on = on.func if isinstance(on, ast.Call) else on
            name = on.attr if isinstance(on, ast.Attribute) else getattr(on, "id", "")
            if name == "repo" or node.func.attr in ("request", "items"):  # not a method of the SDK
                continue
            of_name = [Admin] if name.endswith("admin") else [Client, Project, Job]
            for cls in [groups[name]] if name in groups else of_name:
                member = public_members(cls).get(node.func.attr)
                if member is not None:
                    names = list(arguments_of(member))
                    passed = {k.arg or "**" for k in node.keywords} | set(names[: len(node.args)])
                    found.setdefault(f"{cls.__name__}.{node.func.attr}", set()).update(passed)
    return found


def test_every_sdk_method_has_a_command_or_a_reason():
    called = _command_calls()
    public = {
        f"{cls.__name__}.{name}": member for cls in CLASSES for name, member in public_members(cls).items()
    }
    assert not sorted(set(public) - set(called) - set(NO_COMMAND)), (
        "SDK methods with no command and no reason"
    )
    assert not sorted(set(NO_COMMAND) & set(called)), "NO_COMMAND names methods a command calls"
    assert not sorted(set(NO_COMMAND) - set(public)), "NO_COMMAND names methods that are gone"
    missing, used = [], set()
    for method, passed in called.items():
        for argument in sorted(arguments_of(public[method]).keys() - passed):
            excuse = next((k for k in (f"{method}.{argument}", argument) if k in NO_COMMAND_OPTION), None)
            if excuse is None:
                missing.append(f"{method}.{argument}")
            else:
                used.add(excuse)
    assert not missing, "arguments no command passes (add an option, or explain it)"
    assert not sorted(set(NO_COMMAND_OPTION) - used), "NO_COMMAND_OPTION is out of date"
