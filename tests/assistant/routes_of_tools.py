"""For each tool, a call of it and the request to the route that does the same.

What they name mostly does not exist: whether the caller may do it is settled first, and nothing has to be put
back. ``{project}`` and its like are filled in by the test; a case with ``spends`` gets its own each time.
"""

from __future__ import annotations

from dataclasses import dataclass, field

Json = dict[str, object]
PROJECT = "/projects/{project}"
IMAGE = f"{PROJECT}/images/none.png"
VIDEO = f"{PROJECT}/videos/0"
BOX: Json = {"cx": 0, "cy": 0, "cz": 3, "length": 1, "width": 1, "height": 1}
SCOPE: Json = {"images": ["none.png"]}
NO_SUGGESTIONS: Json = {"predictions": {"none.png": []}}
SHAPE: Json = {"label": "car", "bbox": [1, 1, 9, 9]}
COLUMN: Json = {"name": "Batch", "source": {"type": "meta", "meta": "batch"}}


@dataclass(frozen=True)
class Case:
    tool: str
    arguments: Json
    method: str
    path: str
    body: Json | None = None
    spends: bool = field(default=False, kw_only=True)
    # Why the tool may refuse some whom the route lets through.
    stricter: str = field(default="", kw_only=True)


def _of_project(
    tool: str, arguments: Json, method: str, path: str, *more: Json, spends: bool = False, stricter: str = ""
) -> Case:
    return Case(
        tool,
        {"project": "{project}", **arguments},
        method,
        PROJECT + path,
        *more,
        spends=spends,
        stricter=stricter,
    )


def _of_image(tool: str, arguments: Json, method: str, path: str, *more: Json) -> Case:
    named: Json = {"project": "{project}", "image": "none.png", **arguments}
    return Case(tool, named, method, IMAGE + path, *more)


def _of_video(tool: str, arguments: Json, method: str, path: str, *more: Json) -> Case:
    return Case(tool, {"project": "{project}", "video_id": 0, **arguments}, method, VIDEO + path, *more)


ANNOTATIONS = [
    _of_image("get_annotations", {}, "GET", "/annotations"),
    _of_project(
        "update_annotation", {"annotation_id": 0, "label": "bus"}, "PATCH", "/annotations/0", {"label": "bus"}
    ),
    _of_project("delete_annotation", {"annotation_id": 0}, "DELETE", "/annotations/0"),
    _of_project("delete_annotations", SCOPE, "POST", "/annotations/delete", SCOPE),
    _of_project(
        "relabel_annotations", {**SCOPE, "to": "bus"}, "POST", "/annotations/relabel", {**SCOPE, "to": "bus"}
    ),
    _of_project(
        "save_annotations",
        {"annotations": {"none.png": [SHAPE]}},
        "POST",
        "/annotations/batch",
        {"annotations": {"none.png": [SHAPE]}},
    ),
    _of_image("write_predictions", {"predictions": [SHAPE]}, "PUT", "/predictions", {"predictions": [SHAPE]}),
    _of_project("accept_predictions", SCOPE, "POST", "/predictions/accept", SCOPE),
    _of_project("discard_predictions", SCOPE, "DELETE", "/predictions?image=none.png"),
    _of_project(
        "classify_images", {"labels": {"none.png": "car"}}, "POST", "/annotations/batch", NO_SUGGESTIONS
    ),
    _of_project("run_preannotation", {"mode": "none"}, "POST", "/predictions", {"mode": "none"}),
    _of_project(
        "bulk_images", {**SCOPE, "action": "delete"}, "POST", "/images/bulk", {**SCOPE, "action": "delete"}
    ),
    _of_project("undo_my_session", {}, "POST", "/agent-sessions/none/undo", {}),
    _of_image("list_annotation_sets", {}, "GET", "/sets"),
    _of_image("compare_annotations", {}, "GET", "/compare"),
    _of_image("save_annotation_set", {"annotations": []}, "POST", "/sets", {}),
    _of_project("delete_annotation_set", {"set_id": 0}, "DELETE", "/sets/0"),
    _of_image(
        "set_reading_order", {"annotation_ids": [1]}, "POST", "/reading-order", {"annotation_ids": [1]}
    ),
]

PICTURES = [
    _of_project("list_images", {}, "GET", "/images"),
    _of_project("query_images", {}, "GET", "/images/page"),
    _of_project("query_items", {}, "GET", "/images/page"),
    _of_image("view_image", {}, "GET", "/render"),
    _of_project("delete_images", SCOPE, "DELETE", "/images", SCOPE),
    _of_project("find_similar", {"image": "none.png"}, "POST", "/similarity/search", {"image": "none.png"}),
    _of_project("build_similarity_index", {}, "POST", "/similarity/index"),
    _of_project("search_text", {"q": "a"}, "GET", "/text?q=a"),
    _of_image("read_text", {}, "POST", "/ocr", {}),
    _of_image("ocr_region", {"region": [0, 0, 9, 9]}, "POST", "/ocr", {"region": [0, 0, 9, 9]}),
    _of_image("detect", {"prompt": "car"}, "POST", "/detect", {"prompt": "car"}),
    _of_image("segment", {"points": [[1, 1]]}, "POST", "/segment", {"points": [[1, 1]]}),
    _of_image("estimate_depth", {}, "POST", "/depth", {}),
    _of_image(
        "lift_box3d", {"bbox": [1, 1, 9, 9]}, "POST", "/box3d", {"x": 1, "y": 1, "width": 9, "height": 9}
    ),
    _of_image("view_scene", {}, "GET", "/pointcloud"),
    Case(
        "scene_box",
        {"project": "{project}", "image": "none.png", "point": [0, 0, 0]},
        "POST",
        f"{PROJECT}/scenes/none.png/click-box",
        {"point": [0, 0, 0]},
    ),
    Case(
        "fit_scene_box",
        {"project": "{project}", "image": "none.png", "box3d": BOX},
        "POST",
        f"{PROJECT}/scenes/none.png/fit-box",
        BOX,
    ),
    Case(
        "convert_scene",
        {"project": "{project}", "image": "none.png"},
        "POST",
        f"{PROJECT}/scenes/none.png/convert",
        {},
    ),
    Case(
        "set_scene_up",
        {"project": "{project}", "image": "none.png", "up": [0, 0, 1]},
        "POST",
        f"{PROJECT}/scenes/none.png/up",
        {"up": [0, 0, 1]},
    ),
]

# Saving what a model proposes is a write, as it is over the API where the caller sends the proposal back.
SAVING = [
    _of_image(
        "detect", {"prompt": "car", "save_as_predictions": True}, "PUT", "/predictions", {"predictions": []}
    ),
    _of_image(
        "segment",
        {"points": [[1, 1]], "save_as_prediction": "car"},
        "PUT",
        "/predictions",
        {"predictions": []},
    ),
    _of_image(
        "lift_box3d",
        {"bbox": [1, 1, 9, 9], "save_as_prediction": "car"},
        "PUT",
        "/predictions",
        {"predictions": []},
    ),
    _of_image(
        "scene_box",
        {"point": [0, 0, 0], "save_as_prediction": "car"},
        "PUT",
        "/predictions",
        {"predictions": []},
    ),
    _of_image(
        "fit_scene_box",
        {"box3d": BOX, "save_as_prediction": "car"},
        "PUT",
        "/predictions",
        {"predictions": []},
    ),
    _of_project(
        "write_response",
        {"item_id": 0, "values": {}, "validate_only": True},
        "POST",
        "/items/0/response:validate",
        {"values": {}},
        stricter="the tool writes too, so a token that reads is refused it whole",
    ),
    _of_project(
        "bulk_images", {**SCOPE, "action": "accept_predictions"}, "POST", "/predictions/accept", SCOPE
    ),
    _of_project(
        "bulk_images",
        {**SCOPE, "action": "assign", "to": ["walkowner"]},
        "POST",
        "/assignments",
        {**SCOPE, "to": ["walkowner"]},
    ),
    _of_project(
        "set_class_style", {"class": "car", "hotkey": "c"}, "PUT", "/classes/car/schema", {"hotkey": "c"}
    ),
    _of_project("update_project_settings", {"workflow": {}}, "PATCH", "/settings", {"workflow": {}}),
    _of_project(
        "update_project_settings", {"labeling_guide": "x"}, "PATCH", "/settings", {"labeling_guide": "x"}
    ),
    _of_project(
        "estimate_depth",
        {"all_images": True},
        "POST",
        "/depth",
        {},
        stricter="an agent sets a whole project to work for those alone who may change it",
    ),
    Case(
        "create_webhook",
        {"org": "{org}", "url": "{receiver}"},
        "POST",
        "/webhooks",
        {"org": "{org}", "url": "{receiver}"},
        spends=True,
    ),
    Case("list_webhooks", {"org": "{org}"}, "GET", "/webhooks?org={org}"),
    Case("list_webhook_deliveries", {"org": "{org}"}, "GET", "/deliveries?org={org}"),
    Case(
        "save_template",
        {"name": "Copied", "project": "{project}"},
        "POST",
        "/templates",
        {"name": "Copied", "project": "{project}"},
    ),
]

VIDEOS = [
    _of_project("list_videos", {}, "GET", "/videos"),
    _of_video("get_video_tracks", {}, "GET", "/tracks"),
    _of_video("list_tracks", {}, "GET", "/tracks"),
    _of_video("create_track", {"label": "car"}, "POST", "/tracks", {"label": "car"}),
    _of_project("update_track", {"track_id": 0, "label": "bus"}, "PATCH", "/tracks/0", {"label": "bus"}),
    _of_project("split_track", {"track_id": 0, "at_frame": 1}, "POST", "/tracks/0/split", {"at_frame": 1}),
    _of_project("merge_tracks", {"track_id": 0, "into": 1}, "POST", "/tracks/0/merge", {"into": 1}),
    _of_project("delete_track", {"track_id": 0}, "POST", "/tracks/0/delete", {}),
    _of_project(
        "set_track_attribute",
        {"track_id": 0, "key": "a", "value": 1},
        "PATCH",
        "/tracks/0/attributes",
        {"key": "a", "value": 1},
    ),
    _of_video(
        "track_video",
        {"start_frame": 0, "end_frame": 1},
        "POST",
        "/tracking",
        {"start_frame": 0, "end_frame": 1, "annotations": {}},
    ),
    _of_video("get_frame_annotations", {"frame": 0}, "GET", "/annotations"),
    _of_video(
        "set_frame_annotations",
        {"frame": 0, "annotations": []},
        "PUT",
        "/frames/0/annotations",
        {"annotations": []},
    ),
    _of_video("view_frame", {"frame": 0}, "GET", "/frames"),
    # No route finds things in a frame: these are held to the one for an image.
    _of_project(
        "detect_frame",
        {"video_id": 0, "frame": 0, "prompt": "car"},
        "POST",
        "/images/none.png/detect",
        {"prompt": "car"},
    ),
    _of_project(
        "segment_frame",
        {"video_id": 0, "frame": 0, "points": [[1, 1]]},
        "POST",
        "/images/none.png/segment",
        {"points": [[1, 1]]},
    ),
]

PROJECTS = [
    Case("list_projects", {}, "GET", "/projects"),
    _of_project("get_project", {}, "GET", ""),
    _of_project("get_project_settings", {}, "GET", "/settings"),
    _of_project("update_project_settings", {"description": "x"}, "PATCH", "/settings", {"description": "x"}),
    _of_project("set_labeling_guide", {"guide": "Look twice."}, "PUT", "/guide", {"guide": "Look twice."}),
    _of_project("archive_project", {}, "POST", "/archive", spends=True),
    _of_project(
        "set_project_visibility",
        {"visibility": "private"},
        "PUT",
        "/visibility",
        {"visibility": "private"},
        spends=True,
    ),
    _of_project(
        "transfer_project", {"user": "walkowner"}, "POST", "/transfer", {"user": "walkowner"}, spends=True
    ),
    _of_project("delete_project", {}, "DELETE", "", spends=True),
    Case(
        "create_project",
        {"name": "{new}", "setup_type": "Bounding Box", "classes": ["car"], "org": "{org}"},
        "POST",
        "/projects",
        {"name": "{new}", "setup_type": "Bounding Box", "classes": ["car"], "org": "{org}"},
        spends=True,
    ),
    Case("create_sample_project", {"org": "{org}"}, "POST", "/projects/sample", {"org": "{org}"}),
    _of_project("import_upload", {"upload_id": "none"}, "POST", "/imports", {"upload_id": "none"}),
    _of_project("export_dataset", {"format": "COCO"}, "POST", "/exports", {"format": "COCO"}),
    _of_project("class_balance", {}, "GET", "/class-balance"),
    _of_project("project_analytics", {}, "GET", "/analytics"),
    _of_project("list_runs", {}, "GET", "/runs"),
    _of_project("get_run", {"run_id": "none"}, "GET", "/runs/none"),
    _of_project("evaluate_run", {"run_id": "none"}, "POST", "/runs/none/evaluate", {}),
    _of_project("list_evaluations", {}, "GET", "/evaluations"),
    _of_project("get_evaluation", {"evaluation_id": 0}, "GET", "/evaluations/0"),
    _of_project("uncertain_images", {}, "GET", "/uncertainty"),
    _of_project("commit", {"message": "x"}, "POST", "/versions/commits", {"message": "x"}),
    _of_project("list_commits", {}, "GET", "/versions/commits"),
    _of_project("diff_versions", {}, "GET", "/versions/diff"),
    _of_project("create_tag", {"name": "a b"}, "POST", "/versions/tags", {"name": "a b"}),
    _of_project("delete_tag", {"name": "none"}, "DELETE", "/versions/tags/none"),
]

SCHEMA = [
    _of_project(
        "add_classes",
        {"classes": ["car"]},
        "POST",
        "/classes",
        {"classes": ["car"]},
    ),
    _of_project(
        "rename_class", {"name": "none", "new_name": "b"}, "POST", "/classes/none/rename", {"new_name": "b"}
    ),
    _of_project(
        "merge_classes",
        {"sources": ["none"], "target": "car"},
        "POST",
        "/classes/merge",
        {"sources": ["none"], "target": "car"},
    ),
    _of_project("delete_class", {"name": "none"}, "DELETE", "/classes/none"),
    _of_project(
        "reorder_classes", {"classes": ["car", "bus"]}, "PUT", "/classes", {"classes": ["car", "bus"]}
    ),
    _of_project("set_class_style", {"stroke_width": 2}, "PUT", "/style", {"style": {}}),
    _of_project("get_attributes", {"class_name": "car"}, "GET", "/classes/car/schema"),
    _of_project(
        "set_attributes",
        {"class_name": "car", "attributes": []},
        "PUT",
        "/classes/car/schema",
        {"attributes": []},
    ),
    _of_project("get_schema", {}, "GET", "/schema"),
    _of_project("set_schema", {"document": {}}, "PUT", "/schema", {"document": {}}),
    _of_project(
        "set_schema", {"document": {}, "dry_run": True}, "PUT", "/schema", {"document": {}, "dry_run": True}
    ),
    _of_project("add_field", {"field": {}}, "PUT", "/schema", {"document": {}}),
    _of_project("delete_field", {"key": "none"}, "PUT", "/schema", {"document": {}}),
    _of_project("add_column", {"column": COLUMN}, "POST", "/columns", COLUMN),
    _of_project("update_column", {"key": "none", "name": "x"}, "PATCH", "/columns/none", {"name": "x"}),
    _of_project("delete_column", {"key": "none"}, "DELETE", "/columns/none"),
    _of_project("list_tasks", {}, "GET", "/tasks"),
    _of_project(
        "add_task", {"key": "more", "type": "none"}, "POST", "/tasks", {"key": "more", "type": "none"}
    ),
    _of_project(
        "request_class_change",
        {"change": {"action": "add", "classes": ["van"]}},
        "POST",
        "/classes/requests",
        {"action": "add", "classes": ["van"]},
    ),
    _of_project("update_task", {"key": "none", "name": "x"}, "PATCH", "/tasks/none", {"name": "x"}),
    _of_project("delete_task", {"key": "none"}, "DELETE", "/tasks/none"),
    _of_project("get_response", {"item_id": 0}, "GET", "/items/0/response"),
    _of_project("write_response", {"item_id": 0, "values": {}}, "PUT", "/items/0/response", {"values": {}}),
    _of_project("set_meta", {"item_id": 0, "meta": {}}, "PATCH", "/items/0/meta", {"meta": {}}),
    Case("list_templates", {}, "GET", "/templates"),
    Case(
        "save_template",
        {"name": "Mine", "document": {}},
        "POST",
        "/templates",
        {"name": "Mine", "document": {}},
    ),
    Case("delete_template", {"key": "{template}"}, "DELETE", "/templates/{template}", spends=True),
    Case(
        "create_project_from_template",
        {"template": "{template}", "name": "{new}", "org": "{org}"},
        "POST",
        "/projects",
        {"template": "{template}", "name": "{new}", "org": "{org}"},
        spends=True,
    ),
]

WORK = [
    _of_image("add_comment", {"body": "x"}, "POST", "/comments", {"body": "x"}),
    _of_project("list_comments", {}, "GET", "/comments"),
    _of_project("list_flags", {}, "GET", "/flags"),
    _of_image("flag_for_review", {"reason": "x"}, "POST", "/flags", {"reason": "x"}),
    _of_project("resolve_flag", {"flag_id": 0}, "POST", "/flags/0/resolve", {}),
    _of_project(
        "assign_images",
        {**SCOPE, "to": ["walkowner"]},
        "POST",
        "/assignments",
        {**SCOPE, "to": ["walkowner"]},
    ),
    _of_project("next_task", {}, "POST", "/queue/next"),
    _of_image("claim_image", {}, "POST", "/claim"),
    _of_image("skip_image", {}, "POST", "/skip", {}),
    # An image that exists: the route looks for it before it asks whether the caller may review.
    _of_project(
        "review_image",
        {"image": "i0.png", "decision": "accept"},
        "POST",
        "/images/i0.png/review",
        {"decision": "accept"},
    ),
    _of_image("log_time", {"seconds": 1}, "POST", "/time", {"seconds": 1}),
]

ELSEWHERE = [
    Case("get_server_info", {}, "GET", "/models"),
    Case("list_tracking_methods", {}, "GET", "/tracking"),
    Case("list_annotation_types", {}, "GET", "/annotation-types"),
    Case("get_preferences", {}, "GET", "/me/preferences"),
    Case("set_preferences", {"handle_size": 8}, "PATCH", "/me/preferences", {"handle_size": 8}),
    Case("list_jobs", {}, "GET", "/jobs"),
    Case("wait_job", {"job_id": "{job}", "timeout": 0}, "GET", "/jobs/{job}"),
    Case("cancel_job", {"job_id": "{job}"}, "DELETE", "/jobs/{job}"),
    Case("inspect_upload", {"upload_id": "{upload}"}, "GET", "/uploads/{upload}/annotations"),
    Case("discard_upload", {"upload_id": "{upload}"}, "DELETE", "/uploads/{upload}", spends=True),
    Case("list_orgs", {}, "GET", "/orgs"),
    Case("list_orgs", {"org": "{org}"}, "GET", "/orgs/{org}/members"),
    Case("create_org", {"name": "{new}"}, "POST", "/orgs", {"name": "{new}"}, spends=True),
    Case(
        "set_member",
        {"org": "{org}", "member": "walkviewer", "role": "viewer"},
        "PUT",
        "/orgs/{org}/members",
        {"username": "walkviewer", "role": "viewer"},
    ),
    Case(
        "remove_member",
        {"org": "{org}", "member": "walkoutsider"},
        "DELETE",
        "/orgs/{org}/members/walkoutsider",
    ),
    Case(
        "invite_member",
        {"org": "{org}", "email": "walkviewer@walk.test"},
        "POST",
        "/orgs/{org}/invitations",
        {"email": "walkviewer@walk.test"},
    ),
    Case("cancel_invitation", {"org": "{org}", "invitation_id": 0}, "DELETE", "/orgs/{org}/invitations/0"),
    Case(
        "create_webhook",
        {"project": "{project}", "url": "{receiver}"},
        "POST",
        "/webhooks",
        {"project": "{project}", "url": "{receiver}"},
        spends=True,
    ),
    Case("list_webhooks", {"project": "{project}"}, "GET", "/webhooks?project={project}"),
    Case("list_webhook_deliveries", {"webhook_id": "{hook}"}, "GET", "/webhooks/{hook}/deliveries"),
    Case("update_webhook", {"webhook_id": "{hook}", "name": "x"}, "PATCH", "/webhooks/{hook}", {"name": "x"}),
    Case("send_webhook", {"webhook_id": "{hook}"}, "POST", "/webhooks/{hook}/test"),
    Case("delete_webhook", {"webhook_id": "{hook}"}, "DELETE", "/webhooks/{hook}", spends=True),
]

ADMINISTRATION = [
    Case("admin_overview", {}, "GET", "/admin/overview"),
    Case("admin_users", {}, "GET", "/admin/users"),
    Case("admin_orgs", {}, "GET", "/admin/orgs"),
    Case("admin_projects", {}, "GET", "/admin/projects"),
    Case("admin_storage", {}, "GET", "/admin/storage"),
    Case("admin_audit", {}, "GET", "/admin/audit"),
    Case("admin_set_signup", {"mode": "none"}, "PUT", "/admin/signup", {"mode": "none"}),
    Case(
        "admin_user_action",
        {"username": "none", "action": "none"},
        "POST",
        "/admin/users/0",
        {"action": "none"},
    ),
    Case("list_incidents", {}, "GET", "/admin/incidents"),
    Case("get_incident", {"incident": "none"}, "GET", "/admin/incidents/0"),
    Case(
        "set_incident_status",
        {"incident": "none", "status": "resolved"},
        "PATCH",
        "/admin/incidents/0",
        {"status": "resolved"},
    ),
]

CASES = [*ANNOTATIONS, *PICTURES, *SAVING, *VIDEOS, *PROJECTS, *SCHEMA, *WORK, *ELSEWHERE, *ADMINISTRATION]
