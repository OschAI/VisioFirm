"""Every SDK method has an agent tool that takes its arguments, or a reason below; the MCP guide lists the tools."""

from __future__ import annotations

import re

import pytest
from sdk_source import CLASSES, ROOT, WAITS, any_keyword_routes, arguments_of, body_of, public_members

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
    "Client.sample_project": "create_sample_project",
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
    **dict.fromkeys(("Admin.overview", "Admin.usage", "Admin.live"), "admin_overview"),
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
    "Project.request_class_change": "request_class_change",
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
    "Project.split_track": "split_track",
    "Project.merge_tracks": "merge_tracks",
    "Project.delete_track": "delete_track",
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
    "Project.export_contents": "export_dataset says it of the archive, in contents",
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
    "Project.save_video_annotations": "an agent corrects one frame at a time, by set_frame_annotations",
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
    **dict.fromkeys((f"Project.images.{a}" for a in ("where", "order", "columns")), FILTERS),
    "Project.sample.where": FILTERS,
    "Project.image_counts.where": FILTERS,
    "Client.models.on": BOTH,
    "Client.devices.on": BOTH,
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
    **dict.fromkeys(
        (f"Project.{m}.etags" for m in ("update_track", "split_track", "merge_tracks", "delete_track")),
        "an agent changes a track as it is at that moment: the tags of its frames would fill a conversation",
    ),
    "Project.undo_agent_session.force": "throws away what people changed since; a person decides that",
    "Project.export.to": "an agent has no disk there: the tool answers with a link",
    "Project.export.splits": "split_ratios and split_choices say the same",
    "Admin.orgs.include_bytes": "the tool always measures them",
}


def _tools() -> set[str]:
    """Every tool an MCP client can be served, administrator tools included."""
    from visiofirm.agent.tools import every_tool

    return {tool.name for tool in every_tool(None)}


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


def _tools_of(method: str) -> tuple[str, ...]:
    mapped = TOOL_FOR[method]
    return (mapped,) if isinstance(mapped, str) else mapped


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_every_sdk_method_has_a_tool_or_a_reason(cls):
    public = {f"{cls.__name__}.{name}" for name in public_members(cls)}
    mine = {key for key in (*TOOL_FOR, *NO_TOOL) if key.startswith(f"{cls.__name__}.")}
    assert not sorted(public - mine), "SDK methods to map to a tool in TOOL_FOR, or to explain in NO_TOOL"
    assert not sorted(mine - public), "TOOL_FOR or NO_TOOL names methods that are gone"
    assert not sorted(set(TOOL_FOR) & set(NO_TOOL))
    assert not sorted({t for m in TOOL_FOR for t in _tools_of(m)} - _tools()), (
        "TOOL_FOR names tools that are gone"
    )


def test_every_argument_of_an_sdk_method_is_one_of_its_tool():
    from visiofirm.agent.tools import every_tool

    takes = {tool.name: set(tool.schema()["properties"]) for tool in every_tool(None)}
    any_keyword = {
        method: set(body_of(route)["properties"]) for method, route in any_keyword_routes().items()
    }
    missing, used = [], set()
    for cls in CLASSES:
        for name, member in public_members(cls).items():
            method = f"{cls.__name__}.{name}"
            if method in NO_TOOL:
                continue
            offered = set().union(*(takes[tool] for tool in _tools_of(method)))
            arguments = arguments_of(member).keys() - {"**"} | any_keyword.get(method, set())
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
