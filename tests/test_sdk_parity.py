"""API, SDK, command line and MCP parity. Each of these fails here, unless an allow-list below says why:

- a route, or one of its options (query, body, form or ``If-Match``), without an SDK method;
- a method the blocking and async clients do not share, or one an answer's record lacks;
- an SDK method without an agent tool, or an argument the tool does not take;
- an SDK method the command line neither calls nor is excused from, and an argument it does not pass;
- a documented tool that does not exist.

The SDK names each route by the API's own template (``"GET",
"/projects/{name}/images/page"``), so the routes it calls are read straight
from its source, and each is checked against the OpenAPI document.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import re
import textwrap
from pathlib import Path

import pytest

import visiofirm.sdk
from visiofirm.schemas import Preferences
from visiofirm.sdk import Admin, Client, Job, Project, aio, aio_records, client, pages, records
from visiofirm.sdk._shared import Where
from visiofirm.sdk.client import Columns, Fields, Tasks, Webhooks
from visiofirm.sdk.me import MyShortcuts

ROOT = Path(__file__).resolve().parents[1]
CLASSES = (Client, MyShortcuts, Admin, Project, Tasks, Fields, Columns, Webhooks, Job)
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

CEREMONY = "a passkey is made by the browser's WebAuthn dialogue; the SDK lists, renames and removes them"
EDITOR = "keeps the click model warm while an editor is open; segment() loads it when called"

# Routes a script has no use for, and why.
NO_SDK_METHOD: dict[tuple[str, str], str] = {
    ("POST", "/me/passkeys"): CEREMONY,
    ("POST", "/me/passkeys/options"): CEREMONY,
    ("POST", "/projects/{name}/images/{filename}/segment/prepare"): EDITOR,
    ("POST", "/segment/heartbeat"): EDITOR,
    ("POST", "/segment/release"): EDITOR,
    (
        "GET",
        "/projects/{name}/exports/{token}/{filename}",
    ): "the link export_dataset gives an agent; export() streams",
    ("POST", "/client-errors"): "the browser's own error reporter",
}
# Options of a route its SDK method does not take, and why.
NO_SDK_OPTION: dict[tuple[str, str, str], str] = {
    (
        "POST",
        "/projects/{name}/images/archive",
        "dry_run",
    ): "shared with the deletion's body; a download changes nothing",
    ("POST", "/projects/{name}/images/{filename}/segment", "client"): EDITOR,
    (
        "POST",
        "/uploads/{upload_id}/files",
        "checksum",
    ): "each chunk's own request already fails when it is cut short, and a missing one is refused",
    ("GET", "/jobs/{job_id}", "wait"): "Job.wait and Job.events poll, so a lost connection loses nothing",
    **{
        ("GET", route, "sort"): "an earlier spelling of order, which images() takes"
        for route in ("/projects/{name}/images/page", "/projects/{name}/images/position")
    },
    **{
        ("GET", "/projects/{name}/images", option): "sample() draws at random; images() pages the rest"
        for option in ("after", "columns", "limit", "offset", "order", "sort")
    },
}

# Options a method sends without naming them: a Box3D's own fields, the project or
# organisation a webhooks object was opened for, and the keys a shortcuts method takes by action.
BUILT_ELSEWHERE = {
    *(
        ("POST", "/projects/{name}/scenes/{filename}/fit-box", option)
        for option in ("cx", "cy", "cz", "length", "width", "height", "yaw", "pitch", "roll")
    ),
    *(
        (method, route, option)
        for method, route in (("GET", "/webhooks"), ("POST", "/webhooks"), ("GET", "/deliveries"))
        for option in ("project", "org")
    ),
    *((method, "/me/shortcuts", "shortcuts") for method in ("PUT", "PATCH")),
}

LOCAL = "no request of its own"
CREDENTIAL = "a password, second factor, passkey, session, token or key: never for a language model"
ASSISTANT = "the assistant's own chats, model keys and MCP setup: a model does not configure itself"
VIEW = "how one person's browser lays out its page"
FILES = "moves files between the script's disk and the server; an agent has no disk there"
ADMIN_SWITCH = "an install setting an administrator decides, not an agent"

# Each public SDK method: the tool an agent uses for the same thing, or why there is none.
TOOL_FOR: dict[str, str | tuple[str, ...]] = {
    "Client.projects": "list_projects",
    "Client.project": "get_project",
    "Client.create_project": "create_project",
    "Client.tracking_options": "list_tracking_methods",
    "Client.annotation_types": "list_annotation_types",
    "Client.list_templates": "list_templates",
    "Client.get_template": "list_templates",
    "Client.create_template": "save_template",
    "Client.delete_template": "delete_template",
    "Client.create_project_from_template": "create_project_from_template",
    "Client.preferences": "get_preferences",
    "Client.set_preferences": "set_preferences",
    "MyShortcuts.get": "get_preferences",
    "MyShortcuts.set": "set_preferences",
    "MyShortcuts.reset": "set_preferences",
    "Client.jobs": "list_jobs",
    "Admin.overview": "admin_overview",
    "Admin.usage": "admin_overview",
    "Admin.live": "admin_overview",
    "Admin.storage": "admin_storage",
    "Admin.users": "admin_users",
    "Admin.orgs": "admin_orgs",
    "Admin.projects": "admin_projects",
    "Admin.audit": "admin_audit",
    "Admin.act": "admin_user_action",
    "Admin.set_signup": "admin_set_signup",
    "Admin.incidents": "list_incidents",
    "Admin.incidents_summary": "list_incidents",
    "Admin.incident": "get_incident",
    "Admin.incident_events": "get_incident",
    "Admin.set_incident_status": "set_incident_status",
    "Project.detail": "get_project",
    "Project.statistics": "get_project",
    "Project.classes": "get_project",
    "Project.class_schema": ("get_attributes", "set_attributes"),
    "Project.guide": "get_project",
    "Project.guide_status": "get_project",
    "Project.image_counts": "get_project",
    "Project.class_balance": "class_balance",
    "Project.tasks": "list_tasks",
    "Project.schema": "get_schema",
    "Project.set_schema": "set_schema",
    "Project.schema_versions": "get_schema",
    "Project.fields": "get_schema",
    "Project.columns": "get_schema",
    "Project.webhooks": "list_webhooks",
    "Client.org_webhooks": "list_webhooks",
    "Project.copy_schema_from": "set_schema",
    "Project.save_as_template": "save_template",
    "Project.items": "query_items",
    "Project.response": "get_response",
    "Project.respond": "write_response",
    "Project.validate_response": "write_response",
    "Project.set_meta": "set_meta",
    "Project.set_items_meta": "set_meta",
    "Project.add_classes": "add_classes",
    "Project.rename_class": "rename_class",
    "Project.merge_classes": "merge_classes",
    "Project.delete_class": "delete_class",
    "Project.reorder_classes": "reorder_classes",
    "Project.set_guide": "set_labeling_guide",
    "Project.images": "list_images",
    "Project.sample": "list_images",
    "Project.bulk": "bulk_images",
    "Project.analytics": "project_analytics",
    "Project.log_time": "log_time",
    "Project.videos": "list_videos",
    "Project.video_frames": "get_video_tracks",
    "Project.video_annotations": "get_video_tracks",
    "Project.save_frame_annotations": "set_frame_annotations",
    "Project.track": "track_video",
    "Project.track_keypoints": "track_video",
    "Project.tracks": "list_tracks",
    "Project.create_track": "create_track",
    "Project.update_track": "update_track",
    "Project.set_track_attribute": "set_track_attribute",
    "Project.annotations": "get_annotations",
    "Project.label_map": "get_annotations",
    "Project.render": "view_image",
    "Project.thumbnail": "view_image",
    "Project.import_upload": "import_upload",
    "Project.import_files": "import_upload",
    "Project.save_predictions": "write_predictions",
    "Project.delete_annotations": "delete_annotations",
    "Project.relabel": "relabel_annotations",
    "Project.update_annotation": "update_annotation",
    "Project.delete_annotation": "delete_annotation",
    "Project.delete_images": "delete_images",
    "Project.export": "export_dataset",
    "Project.annotation_sets": "list_annotation_sets",
    "Project.annotation_set": "list_annotation_sets",
    "Project.compare": "compare_annotations",
    "Project.comments": "list_comments",
    "Project.comment": "add_comment",
    "Project.assign": "assign_images",
    "Project.queue": "next_task",
    "Project.next_task": "next_task",
    "Project.claim": "claim_image",
    "Project.release": "claim_image",
    "Project.skip": "skip_image",
    "Project.review": "review_image",
    "Project.settings": "get_project_settings",
    "Project.update_settings": "update_project_settings",
    "Project.archive": "archive_project",
    "Project.unarchive": "archive_project",
    "Project.set_visibility": "set_project_visibility",
    "Project.transfer": "transfer_project",
    "Project.delete": "delete_project",
    "Project.preannotate": "run_preannotation",
    "Project.ocr": "run_preannotation",
    "Project.runs": "list_runs",
    "Project.run": "get_run",
    "Project.evaluate_run": "evaluate_run",
    "Project.evaluations": "list_evaluations",
    "Project.evaluation": "get_evaluation",
    "Project.uncertainty": "uncertain_images",
    "Project.read_text": ("read_text", "ocr_region"),
    "Project.set_reading_order": "set_reading_order",
    "Project.search_text": "search_text",
    "Project.accept_predictions": "accept_predictions",
    "Project.discard_predictions": "discard_predictions",
    "Project.detect": "detect",
    "Project.segment": "segment",
    "Project.depth": "estimate_depth",
    "Project.cached_depth": "estimate_depth",
    "Project.camera": "estimate_depth",
    "Project.lift_box3d": "lift_box3d",
    "Project.scene": "view_scene",
    "Project.click_box": "scene_box",
    "Project.fit_box": "fit_scene_box",
    "Project.flags": "list_flags",
    "Project.flag": "flag_for_review",
    "Project.resolve_flag": "resolve_flag",
    "Project.build_similarity_index": "build_similarity_index",
    "Project.similar": "find_similar",
    "Project.undo_agent_session": "undo_my_session",
    "Project.version_status": "list_commits",
    "Project.log": "list_commits",
    "Project.get_commit": "list_commits",
    "Project.refs": "list_commits",
    "Project.commit": "commit",
    "Project.tag": "create_tag",
    "Project.delete_tag": "delete_tag",
    "Project.diff": "diff_versions",
    "Job.status": "wait_job",
    "Job.wait": "wait_job",
    "Job.events": "wait_job",
    "Job.cancel": "cancel_job",
    "Client.health": "get_server_info",
    "Client.models": "get_server_info",
    "Client.devices": "get_server_info",
    "Client.me": "get_server_info",
    "Client.reset_preferences": "set_preferences",
    "Client.upload_status": "inspect_upload",
    "Client.inspect_upload": "inspect_upload",
    "Client.discard_upload": "discard_upload",
    "Client.orgs": "list_orgs",
    "Client.create_org": "create_org",
    "Client.members": "list_orgs",
    "Client.set_member": "set_member",
    "Client.remove_member": "remove_member",
    "Client.invite": "invite_member",
    "Client.invitations": "list_orgs",
    "Client.cancel_invitation": "cancel_invitation",
    "Client.suggest_project_name": "create_project",
    "Project.save_annotations": "save_annotations",
    "Project.set_label_map": "save_annotations",
    "Project.save_batch": "save_annotations",
    "Project.start_annotation_set": "save_annotation_set",
    "Project.save_annotation_set": "save_annotation_set",
    "Project.delete_annotation_set": "delete_annotation_set",
    "Project.estimate_depths": "estimate_depth",
    "Project.depth_models": "get_server_info",
    "Project.convert_scene": "convert_scene",
    "Project.set_scene_up": "set_scene_up",
    "Project.set_annotation_style": "update_project_settings",
    "Project.depth_preview": "estimate_depth",
    "Project.scene_points": "view_scene",
    "Tasks.list": "list_tasks",
    "Tasks.add": "add_task",
    "Tasks.update": "update_task",
    "Tasks.remove": "delete_task",
    "Fields.list": "get_schema",
    "Fields.add": "add_field",
    "Fields.remove": "delete_field",
    "Columns.list": "get_schema",
    "Columns.add": "add_column",
    "Columns.update": "update_column",
    "Columns.remove": "delete_column",
    "Webhooks.list": "list_webhooks",
    "Webhooks.get": "list_webhooks",
    "Webhooks.events": "list_webhooks",
    "Webhooks.create": "create_webhook",
    "Webhooks.update": "update_webhook",
    "Webhooks.delete": "delete_webhook",
    "Webhooks.deliveries": "list_webhook_deliveries",
    "Webhooks.test": "send_webhook",
    "Webhooks.redeliver": "send_webhook",
}
NO_TOOL: dict[str, str] = {
    "Client.sign_in": CREDENTIAL,
    "Client.create_token": CREDENTIAL,
    "Client.tokens": CREDENTIAL,
    "Client.revoke_token": CREDENTIAL,
    "Client.create_api_key": CREDENTIAL,
    "Client.change_password": CREDENTIAL,
    "Client.sessions": CREDENTIAL,
    "Client.sign_out": CREDENTIAL,
    "Client.sign_out_others": CREDENTIAL,
    "Client.two_factor": CREDENTIAL,
    "Client.enrol_two_factor": CREDENTIAL,
    "Client.confirm_two_factor": CREDENTIAL,
    "Client.new_recovery_codes": CREDENTIAL,
    "Client.disable_two_factor": CREDENTIAL,
    "Client.passkeys": CREDENTIAL,
    "Client.rename_passkey": CREDENTIAL,
    "Client.delete_passkey": CREDENTIAL,
    "Admin.create_token": CREDENTIAL,
    "Webhooks.rotate_secret": CREDENTIAL,
    "Client.admin": "groups the administrator's methods",
    "Client.assistant": ASSISTANT,
    "Project.grid_view": VIEW,
    "Project.set_grid_view": VIEW,
    "Client.from_env": LOCAL,
    "Client.close": LOCAL,
    "Client.job": LOCAL,
    "Client.request": "any endpoint, by path: the escape hatch, not a feature",
    "Client.tools": "the tool catalogue itself",
    "Client.call_tool": "calls a tool",
    "Client.upload": FILES,
    "Client.org_logo": FILES,
    "Client.set_org_logo": FILES,
    "Client.delete_org_logo": FILES,
    "Admin.settings": ADMIN_SWITCH,
    "Admin.set_admins": ADMIN_SWITCH,
    "Admin.set_agents": ADMIN_SWITCH,
    "Admin.set_agents_may_administer": ADMIN_SWITCH,
    "Admin.tokens": CREDENTIAL,
    "Admin.incident_settings": ADMIN_SWITCH,
    "Admin.set_incident_settings": ADMIN_SWITCH,
    "Admin.github_issue": "a report for a person to file; get_incident gives an agent the same facts",
    "Admin.support_bundle": FILES,
    "Admin.revoke_token": CREDENTIAL,
    "Project.upload": FILES,
    "Project.download_images": FILES,
    "Project.batch": "buffers writes for save_batch",
    "Project.image_position": "where a page of the image browser opens",
    "Project.point_cloud": "up to a million raw points, for a program to compute with: an agent gets the depth "
    "map as a picture and the camera from estimate_depth, and boxes measured in the cloud from lift_box3d",
    "Project.acknowledge_guide": "a person says they read it, for themselves",
    "Project.history": "the editor's log; list_annotation_sets and list_commits tell an agent where the image stands",
    "Project.resolve_comment": "a person closes the thread they asked",
    "Project.edit_comment": "a person's own words",
    "Project.delete_comment": "a person's own words",
}


# An SDK argument by another name in its tool: everywhere, or for one method.
ARGUMENT_AS: dict[str, str] = {
    "MyShortcuts.set.changes": "shortcuts",
    "MyShortcuts.reset.actions": "shortcuts",
    "filename": "image",
    "filenames": "images",
    "frame_number": "frame",
    "dry_run": "confirm",
    "incident_id": "incident",
    "from_date": "from",
    "to_date": "to",
    "fmt": "format",
    "user_id": "username",
    "username": "member",
    "n": "limit",
    "set_id": "set",
    "Project.compare.ai": "include_ai",
    "Project.comment.at": "x",
    "Project.diff.base": "from",
    "Project.diff.target": "to",
    "Project.delete_annotations.image": "images",
    "Project.delete_annotations.predictions": "kind",
    "Project.get_commit.sha": "ref",
    "Project.version_status.branch": "ref",
    "Project.convert_scene.up": "up_axis",
    "Project.set_annotation_style.style": "annotation_style",
    "Project.copy_schema_from.other": "document",
    "Project.set_label_map.png": "annotations",
    "Project.depth_preview.filename": "image",
    "Client.project.name": "project",
    "Client.create_project.files": "upload_id",
    "Client.create_project_from_template.files": "upload_id",
    "Project.save_annotations.filename": "annotations",
    "Project.set_label_map.filename": "annotations",
    **{
        f"Columns.add.{part}": "column"
        for part in ("key", "name", "source", "format", "position", "sortable", "filterable")
    },
    "Columns.add.show_in_editor": "column",
    "Columns.add.show_in_grid": "column",
    "Client.create_project.template": "tasks",
    "Project.import_files.sources": "upload_id",
    "Admin.incidents.project": "project_name",
    "Admin.incident_events.limit": "events",
    "Project.undo_agent_session.session_id": "project",
}
FILTERS = "an agent filters with query_items, which takes the same where, order and columns"
PAGES = "the tool answers one page, of limit from offset"
WAITS = "how often the client asks; the tool waits on the server"
BOTH = "the answer holds both"
WHOLE = "the answer holds every one"
LISTED = "the tool lists them all, each with its id"
OWN_PASS = "the tool acts on the caller's own pass, which it finds by the image"
DRAWN_BY_HAND = "the tool starts from the keyframes people saved: an agent does not invent the seeds"
# What a tool does not take of its SDK method, and why: everywhere, or for one method.
NO_TOOL_ARGUMENT: dict[str, str] = {
    "page_size": PAGES,
    "poll": WAITS,
    "progress": "draws on the script's terminal",
    "Project.scene.timeout": WAITS,
    "Project.images.where": FILTERS,
    "Project.images.order": FILTERS,
    "Project.images.columns": FILTERS,
    "Project.sample.where": FILTERS,
    "Project.image_counts.where": FILTERS,
    "Project.image_counts.annotated": BOTH,
    "Project.items.annotated": "the 1.6 spelling of where, which query_items takes",
    "Project.label_map.predictions": BOTH,
    "Project.classes.task": "list_tasks answers with every task's classes",
    "Project.refs.kind": BOTH,
    "Project.annotation_set.set_id": LISTED,
    "Project.save_annotation_set.set_id": OWN_PASS,
    "Webhooks.get.webhook_id": LISTED,
    "Project.render.numbered": "always: an agent names a box by its number",
    "Project.track.annotations": DRAWN_BY_HAND,
    "Project.track_keypoints.annotations": DRAWN_BY_HAND,
    "Project.delete_annotations.mine_only": "an agent's own work is undone as a whole, by undo_my_session",
    "Project.undo_agent_session.force": "throws away what people changed since; a person decides that",
    "Project.export.to": "an agent has no disk there: the tool answers with a link",
    "Project.export.splits": "split_ratios and split_choices say the same",
    "Admin.orgs.include_bytes": "the tool always measures them",
}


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
    **dict.fromkeys(
        (
            *(f"Project.{m}" for m in ("save_annotations", "save_batch", "save_predictions", "batch")),
            *(f"Project.{m}" for m in ("update_annotation", "delete_annotation", "delete_annotations")),
            *(f"Project.{m}" for m in ("relabel", "annotations", "save_frame_annotations", "label_map")),
            *(f"Project.{m}" for m in ("set_label_map", "start_annotation_set", "save_annotation_set")),
            *(f"Project.{m}" for m in ("annotation_set", "delete_annotation_set", "create_track")),
            *(f"Project.{m}" for m in ("update_track", "set_reading_order", "set_meta", "set_items_meta")),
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
        "`visiofirm projects` and `visiofirm orgs` do it on the server itself; the web page remotely",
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
            *(f"Project.{m}" for m in ("track_keypoints", "webhooks", "tasks", "fields", "columns")),
            "Job.cancel",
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
    "Project.video_annotations.task": "`visiofirm videos` and `track` count and follow every task's",
    "Project.comment.at": "a point on the image is clicked in the editor",
    "Project.save_as_template.key": "made from the name",
    "Client.create_template.key": "made from the name",
    "Client.create_template.project": "save_as_template sends it",
    "Client.create_project.tasks": "`visiofirm tasks` and `document` add them after",
    **dict.fromkeys(
        (f"Client.create_token.{a}" for a in ("scopes", "projects", "expires_in_days")),
        "`visiofirm login` makes its own full token; others are made on the account page",
    ),
    "Columns.add.**": IN_FILE,
    **dict.fromkeys((f"Admin.incidents.{a}" for a in ("since", "release", "project")), ADMIN_PAGE),
    "Admin.orgs.include_bytes": "the command always shows them",
}


def _operations() -> dict[tuple[str, str], dict]:
    import visiofirm

    document = visiofirm.create_app().openapi()
    return {
        (method.upper(), path.removeprefix("/api/v1")): operation
        for path, operations in document["paths"].items()
        if path.startswith("/api/v1/")
        for method, operation in operations.items()
    }


def _routes_in(tree: ast.AST) -> set[tuple[str, str]]:
    """Every (method, route) pair written as adjacent literals in a call."""
    found: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        values = [a.value if isinstance(a, ast.Constant) else None for a in node.args]
        for method, route in zip(values, values[1:]):
            if method in METHODS and isinstance(route, str) and route.startswith("/"):
                found.add((method, route))
    return found


def _sdk_routes() -> set[tuple[str, str]]:
    """Every route the SDK calls, anywhere in visiofirm/sdk."""
    sources = Path(visiofirm.sdk.__file__).parent.glob("*.py")
    return set().union(*(_routes_in(ast.parse(source.read_text(encoding="utf-8"))) for source in sources))


def test_every_route_has_an_sdk_method():
    operations, called = _operations(), _sdk_routes()
    missing = sorted(set(operations) - called - set(NO_SDK_METHOD))
    assert not missing, f"API routes with no SDK method (add one, or say why in NO_SDK_METHOD): {missing}"
    assert not sorted(called - set(operations)), "the SDK calls routes the API does not have"
    assert not sorted(set(NO_SDK_METHOD) - set(operations)), "NO_SDK_METHOD names routes that are gone"
    assert not sorted(set(NO_SDK_METHOD) & called), "NO_SDK_METHOD names routes the SDK now calls"


def _fields(schema: dict, schemas: dict) -> set[str]:
    """The properties of a request body, those of each alternative together."""
    if "$ref" in schema:
        return _fields(schemas[schema["$ref"].rsplit("/", 1)[-1]], schemas)
    if "anyOf" in schema:
        return set().union(*(_fields(option, schemas) for option in schema["anyOf"]))
    return set(schema.get("properties", {}))


# The helpers that build a request, and the options their typed mappings carry.
HELPERS = {
    node.name: node
    for node in ast.walk(
        ast.parse((Path(visiofirm.sdk.__file__).parent / "_shared.py").read_text(encoding="utf-8"))
    )
    if isinstance(node, ast.FunctionDef)
}


def _names(function: ast.AST, *, helpers: bool = True) -> set[str]:
    """Every name and string in a method, and in the helpers it builds its request with."""
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
        elif isinstance(node, ast.arg | ast.keyword) and node.arg is not None:
            found.add(node.arg)
        elif isinstance(node, ast.Name):
            found.add(node.id)
            if helpers and node.id in HELPERS:
                found |= _names(HELPERS[node.id], helpers=False)
    if "where_of" in found:
        found |= set(Where.__annotations__)
    return found


def _options(operation: dict, schemas: dict) -> set[str]:
    """What a route takes: its query, its ``If-Match``, and the fields of its JSON or form body."""
    named = {p["name"] for p in operation.get("parameters", ()) if p["in"] == "query"}
    if any(p["name"].lower() == "if-match" for p in operation.get("parameters", ())):
        named.add("If-Match")
    for body in operation.get("requestBody", {}).get("content", {}).values():
        named |= _fields(body["schema"], schemas)
    return named


def _sdk_functions() -> list[ast.FunctionDef]:
    """The blocking client's functions, wherever they are; the async one is its twin."""
    folder = Path(visiofirm.sdk.__file__).parent
    trees = [
        ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(folder.glob("*.py"))
        if not p.name.startswith("aio")
    ]
    return [node for tree in trees for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]


def _any_keyword() -> dict[str, tuple[str, str]]:
    """The public methods that take any keyword (``**changes``), and the route each sends them to."""
    found = {}
    for cls in CLASSES:
        for name, member in _public(cls).items():
            if _arguments(member).get("**"):
                routes = _routes_in(ast.parse(textwrap.dedent(inspect.getsource(member))))
                found |= {f"{cls.__name__}.{name}": route for route in routes}
    return found


def _body_of(route: tuple[str, str]) -> dict:
    """The schema of a route's JSON body. The preferences' is plain JSON there: its service validates it."""
    import visiofirm

    if route == ("PATCH", "/me/preferences"):
        return Preferences.model_json_schema()
    body = _operations()[route]["requestBody"]["content"]["application/json"]["schema"]
    return visiofirm.create_app().openapi()["components"]["schemas"][body["$ref"].rsplit("/", 1)[-1]]


def test_every_option_of_a_route_is_in_its_sdk_method():
    """Each query parameter, header, body and form field has a keyword; a method taking any
    (``**changes``) sends what it is given, and its route then refuses what it does not know."""
    import visiofirm

    schemas = visiofirm.create_app().openapi()["components"]["schemas"]
    taken: dict[tuple[str, str], set[str]] = {}
    for function in _sdk_functions():
        for route in _routes_in(function):
            taken.setdefault(route, set()).update(_names(function))
    any_keyword = set(_any_keyword().values())
    missing = []
    for route, operation in _operations().items():
        if route in NO_SDK_METHOD:
            continue
        if route in any_keyword:
            assert _body_of(route).get("additionalProperties") is False, (
                f"{route} drops what it does not know"
            )
            continue
        missing += [(*route, option) for option in sorted(_options(operation, schemas) - taken[route])]
    excused = set(NO_SDK_OPTION) | BUILT_ELSEWHERE
    assert not sorted(set(missing) - excused), "options with no SDK keyword (add one, or explain it)"
    assert not sorted(excused - set(missing)), "NO_SDK_OPTION or BUILT_ELSEWHERE names options now taken"


def _loaded(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_blocking_client_is_the_one_its_source_makes():
    """``client.py`` and ``records.py`` are written from the async modules by tools/sync_sdk.py."""
    sync_sdk = _loaded("sync_sdk")

    def shape(source: str) -> tuple[list[str], str]:
        body = ast.parse(source).body
        imports = [n for n in body if isinstance(n, ast.Import | ast.ImportFrom)]
        names = sorted(f"{getattr(n, 'module', '')}.{a.name}" for n in imports for a in n.names)
        rest = ast.Module([n for n in body if n not in imports], [])
        return names, ast.dump(rest)

    for source, target in sync_sdk.PAIRS.items():
        written = (Path(visiofirm.sdk.__file__).parent / target).read_text(encoding="utf-8")
        assert shape(written) == shape(sync_sdk.generated(source)), (
            f"{target} is out of date: change {source}, then run python tools/sync_sdk.py"
        )


def _surface(cls: type) -> dict[str, str]:
    """A class's public methods and properties, each with its signature as both clients spell it."""
    found = {}
    for name, member in inspect.getmembers(cls):
        if name.startswith("_") or not (callable(member) or isinstance(member, property)):
            continue
        signature = "" if isinstance(member, property) else str(inspect.signature(member))
        found[name.removeprefix("a") if name == "aclose" else name] = signature.replace("Async", "")
    return found


@pytest.mark.parametrize(
    ("awaited", "blocking"),
    [
        pytest.param(cls, getattr(blocking, name.removeprefix("Async")), id=name.removeprefix("Async"))
        for module, blocking in ((aio, client), (aio_records, records), (pages, pages))
        for name, cls in vars(module).items()
        if inspect.isclass(cls) and cls.__module__ == module.__name__ and name.startswith("Async")
    ],
)
def test_the_blocking_and_async_clients_have_the_same_methods_and_arguments(awaited, blocking):
    ours, theirs = _surface(awaited), _surface(blocking)
    # A blocking page has a length; an awaited one is asked to count.
    ours.pop("count", None) if blocking is pages.Page else None
    assert ours == theirs


def test_operation_ids_are_the_function_names():
    ids = [operation["operationId"] for operation in _operations().values()]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in ids), [i for i in ids if not i.islower()]


def test_every_route_documents_the_error_envelope():
    for (method, path), operation in _operations().items():
        for status in ("401", "404", "422"):
            schema = operation["responses"][status]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (method, path, status)


def _tools() -> set[str]:
    """Every tool an MCP client can be served, administrator tools included."""
    from visiofirm.agent.tools import _every_tool

    return {tool.name for tool in _every_tool(None)}


def _documented_tools() -> set[str]:
    """The tool names in the tables of the MCP guide's Tools section."""
    text = (ROOT / "docs" / "guides" / "mcp.md").read_text(encoding="utf-8")
    section = text.split("\n## Tools\n", 1)[1]
    section = re.split(r"\n#{2,3} ", section, maxsplit=1)[0]
    rows = (line.split("|")[1] for line in section.splitlines() if line.startswith("| `"))
    return {name for cell in rows for name in re.findall(r"`([a-z0-9_]+)`", cell)}


def test_the_mcp_guide_documents_exactly_the_tools():
    tools, documented = _tools(), _documented_tools()
    assert not sorted(documented - tools), "docs/guides/mcp.md documents tools that do not exist"
    assert not sorted(tools - documented), "tools missing from docs/guides/mcp.md"


def _public(cls: type) -> dict[str, object]:
    """A class's public methods and properties, without those pydantic gives an answer's record."""
    return {
        name: member
        for base in reversed(cls.__mro__)
        if base.__module__.startswith("visiofirm.sdk") and base.__module__ != "visiofirm.sdk.models"
        for name, member in vars(base).items()
        if not name.startswith(("_", "model_"))
        and (callable(member) or isinstance(member, property | classmethod))
    }


def _arguments(member: object) -> dict[str, bool]:
    """A method's arguments; ``**`` stands for any keyword. A property has none."""
    if isinstance(member, property):
        return {}
    function = member.__func__ if isinstance(member, classmethod) else member
    parameters = list(inspect.signature(function).parameters.values())[1:]  # not self, or cls
    return {"**" if p.kind is p.VAR_KEYWORD else p.name: True for p in parameters}


def _tools_of(method: str) -> tuple[str, ...]:
    mapped = TOOL_FOR[method]
    return (mapped,) if isinstance(mapped, str) else mapped


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_every_sdk_method_has_a_tool_or_a_reason(cls):
    public = {f"{cls.__name__}.{name}" for name in _public(cls)}
    mine = {key for key in (*TOOL_FOR, *NO_TOOL) if key.startswith(f"{cls.__name__}.")}
    assert not sorted(public - mine), "SDK methods to map to a tool in TOOL_FOR, or to explain in NO_TOOL"
    assert not sorted(mine - public), "TOOL_FOR or NO_TOOL names methods that are gone"
    assert not sorted(set(TOOL_FOR) & set(NO_TOOL))
    assert not sorted({t for m in TOOL_FOR for t in _tools_of(m)} - _tools()), (
        "TOOL_FOR names tools that are gone"
    )


def test_every_argument_of_an_sdk_method_is_one_of_its_tool():
    from visiofirm.agent.tools import _every_tool

    takes = {tool.name: set(tool.schema()["properties"]) for tool in _every_tool(None)}
    any_keyword = {method: set(_body_of(route)["properties"]) for method, route in _any_keyword().items()}
    missing, used = [], set()
    for cls in CLASSES:
        for name, member in _public(cls).items():
            method = f"{cls.__name__}.{name}"
            if method in NO_TOOL:
                continue
            offered = set().union(*(takes[tool] for tool in _tools_of(method)))
            arguments = _arguments(member).keys() - {"**"} | any_keyword.get(method, set())
            for argument in sorted(arguments):
                # The method's own entry, else the general one, else the same name.
                key = next((k for k in (f"{method}.{argument}", argument) if k in ARGUMENT_AS), None)
                if argument in offered and key != f"{method}.{argument}":
                    continue
                if key is not None and ARGUMENT_AS[key] in offered:
                    used.add(key)
                    continue
                excuse = next((k for k in (f"{method}.{argument}", argument) if k in NO_TOOL_ARGUMENT), None)
                if excuse is None:
                    missing.append(f"{method}.{argument} (of {', '.join(_tools_of(method))})")
                else:
                    used.add(excuse)
    assert not missing, "arguments no tool takes: add each, name it in ARGUMENT_AS, or explain it"
    assert not sorted({*ARGUMENT_AS, *NO_TOOL_ARGUMENT} - used), (
        "ARGUMENT_AS or NO_TOOL_ARGUMENT is out of date"
    )
    assert all(NO_TOOL_ARGUMENT.values())


def test_a_record_has_the_methods_of_its_project_calls():
    """``image.skip(...)`` is ``project.skip(filename, ...)``: it takes every argument of it but the image."""
    made = {
        f"{name}.{method}": member
        for name, cls in vars(records).items()
        if inspect.isclass(cls) and cls.__module__ == records.__name__ and name not in RECORD_BASES
        for method, member in _public(cls).items()
        if callable(member) and method != "bind"
    }
    assert not sorted(set(made) - set(RECORD_FOR) - set(RECORD_OWN)), "record methods to add to RECORD_FOR"
    assert not sorted({*RECORD_FOR, *RECORD_OWN} - set(made)), "records lack methods of RECORD_FOR"
    short = []
    for method, (call, given) in RECORD_FOR.items():
        cls, _, name = call.partition(".")
        wanted = _arguments(_public({"Project": Project, "Admin": Admin}[cls])[name]).keys() - set(given)
        short += [
            f"{method} lacks {argument}" for argument in sorted(wanted - _arguments(made[method]).keys())
        ]
    assert not short


def _command_calls() -> dict[str, set[str]]:
    """Each SDK method the remote commands call, and the arguments they pass it."""
    groups = {"tasks": Tasks, "fields": Fields, "columns": Columns, "hooks": Webhooks, "webhooks": Webhooks}
    groups["shortcuts"] = MyShortcuts
    found: dict[str, set[str]] = {}
    for source in ("remote.py", "work.py"):
        for node in ast.walk(ast.parse((ROOT / "visiofirm" / "cli" / source).read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr == "items" and not node.keywords:  # a dict's
                continue
            on = node.func.value
            on = on.func if isinstance(on, ast.Call) else on
            name = on.attr if isinstance(on, ast.Attribute) else getattr(on, "id", "")
            if name in groups:
                owners = [groups[name]]
            else:
                owners = [Admin] if name.endswith("admin") else [Client, Project, Job]
            for cls in owners:
                member = _public(cls).get(node.func.attr)
                if member is not None:
                    names = list(_arguments(member))
                    passed = {k.arg or "**" for k in node.keywords} | set(names[: len(node.args)])
                    found.setdefault(f"{cls.__name__}.{node.func.attr}", set()).update(passed)
    return found


def test_every_sdk_method_has_a_command_or_a_reason():
    called = _command_calls()
    public = {f"{cls.__name__}.{name}": member for cls in CLASSES for name, member in _public(cls).items()}
    assert not sorted(set(public) - set(called) - set(NO_COMMAND)), (
        "SDK methods with no command and no reason"
    )
    assert not sorted(set(NO_COMMAND) & set(called)), "NO_COMMAND names methods a command calls"
    assert not sorted(set(NO_COMMAND) - set(public)), "NO_COMMAND names methods that are gone"
    missing, used = [], set()
    for method, passed in called.items():
        for argument in sorted(_arguments(public[method]).keys() - passed):
            excuse = next((k for k in (f"{method}.{argument}", argument) if k in NO_COMMAND_OPTION), None)
            if excuse is None:
                missing.append(f"{method}.{argument}")
            else:
                used.add(excuse)
    assert not missing, "arguments no command passes (add an option, or explain it)"
    assert not sorted(set(NO_COMMAND_OPTION) - used), "NO_COMMAND_OPTION is out of date"
