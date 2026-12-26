"""What each tool of the assistant opens a project for, as the plugins are told: they may refuse it to a role."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest

from tests.webhooking import png
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import User, create_user, get_user_by_username, init_db
from visiofirm.agent.tools import catalogue
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.plugins import registry
from visiofirm.schemas.webhooks import WebhookCreate
from visiofirm.services.local_jobs import InProcessJobs
from visiofirm.services.webhooks import endpoints

# The name a call asks for; a tool that asks for none "reads" or "writes". A new tool needs a place here, under
# the right it is meant to have.
ASKS: dict[str, str] = {
    "no project": """
        list_projects create_project list_annotation_types list_templates delete_template
        create_project_from_template inspect_upload discard_upload wait_job list_jobs cancel_job
        get_preferences set_preferences list_orgs create_org set_member remove_member invite_member
        cancel_invitation list_tracking_methods get_server_info
    """,
    "reads": """
        get_project list_images view_image query_images get_annotations segment list_flags
        list_comments add_comment list_annotation_sets compare_annotations get_attributes list_tasks
        get_schema query_items get_response list_commits diff_versions list_videos get_video_tracks
        get_frame_annotations view_frame segment_frame list_tracks estimate_depth lift_box3d
        view_scene scene_box fit_scene_box read_text ocr_region search_text list_runs get_run
        list_evaluations get_evaluation uncertain_images class_balance project_analytics
        list_webhooks list_webhook_deliveries
    """,
    "writes": """
        create_sample_project find_similar build_similarity_index update_annotation
        delete_annotation delete_annotations relabel_annotations save_annotations run_preannotation
        write_predictions discard_predictions classify_images detect flag_for_review resolve_flag
        save_annotation_set delete_annotation_set add_classes request_class_change write_response set_meta save_template
        commit create_tag undo_my_session track_video set_frame_annotations detect_frame
        create_track update_track split_track merge_tracks delete_track set_track_attribute
        convert_scene set_scene_up set_reading_order evaluate_run next_task claim_image skip_image
        log_time
    """,
    "media": """
        import_upload delete_images bulk_images
    """,
    "export": """
        export_dataset
    """,
    "settings": """
        set_class_style delete_tag create_webhook update_webhook delete_webhook send_webhook
    """,
    # The answer says whether they may change the classes.
    "admin settings": """
        update_project_settings
    """,
    "review": """
        accept_predictions assign_images review_image
    """,
    "admin": """
        set_labeling_guide get_project_settings archive_project set_project_visibility
        transfer_project delete_project rename_class merge_classes delete_class reorder_classes
        set_attributes add_task update_task delete_task set_schema add_field
        delete_field add_column update_column delete_column
    """,
}

IMAGE = "a.png"
ANY = {"string": "x", "integer": 1, "number": 1.0, "boolean": False, "array": [], "object": {}}
# What gets a tool as far as the project, where the least that it needs does not.
NEEDS: dict[str, dict[str, object]] = {
    "bulk_images": {"action": "delete", "images": [IMAGE]},
    "save_annotations": {"annotations": {IMAGE: []}},
    "estimate_depth": {"image": "none"},
    "ocr_region": {"region": {"bbox": [1, 1, 9, 9]}},
    "set_project_visibility": {"visibility": "organisation"},
    "transfer_project": {"org": "nowhere"},
}


@pytest.fixture(scope="module")
def person() -> User:
    init_db()
    create_user("Tool", "Rights", "tool-rights", "tool@rights.test", "pw-long-enough", "acme")
    found = get_user_by_username("tool-rights")
    assert found is not None
    return found


@pytest.fixture
def ctx(person: User) -> Iterator[ToolContext]:
    """Somebody with a project of their own, which has a picture."""
    org = get_organisation_store().personal_organisation(person.id, person.username)
    root = project_root(f"Tools-{uuid.uuid4().hex[:10]}")
    repo = ProjectRepository.create(
        root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id
    )
    repo.images_dir.mkdir()
    (repo.images_dir / IMAGE).write_bytes(png())
    repo.images.add([(str(repo.images_dir / IMAGE), 32, 32)])
    jobs = InProcessJobs(max_workers=1)
    jobs.shutdown()  # what a call would start is not looked at here
    yield ToolContext(user=person, jobs=jobs, default_project=repo.folder, session_id="none")


def _arguments(tool: Tool, ctx: ToolContext) -> Arguments:
    required = tool.parameters.get("required", [])
    given = {key: ANY[str(tool.properties()[key].get("type", "string"))] for key in required}
    if "webhook_id" in given:
        repo = ProjectRepository.open(project_root(str(ctx.default_project)))
        body = WebhookCreate(url="http://127.0.0.1:9/hook")
        record = get_organisation_store().project_record(repo.folder)
        assert record is not None
        given["webhook_id"] = endpoints.create_webhook(
            body, org_id=record.org_id, project_id=repo.project_id
        ).id
    if "project" in tool.properties():
        given["project"] = ctx.default_project
    return Arguments(given | NEEDS.get(tool.name, {}))


def _asked(tool: Tool, ctx: ToolContext, args: Arguments, monkeypatch: pytest.MonkeyPatch) -> str:
    """The most that a call asks for."""
    asked: list[tuple[bool, str | None]] = []
    note = [lambda folder, user_id, write, action: asked.append((write, action))]
    with acting_as(Actor(user_id=ctx.user.id)), contextlib.suppress(Exception), monkeypatch.context() as here:
        here.setattr(registry, "project_authorizers", note)
        tool.handler(ctx, args)
    named = {action for _, action in asked if action}
    if named:
        return " ".join(sorted(named))
    return "writes" if any(write for write, _ in asked) else "reads" if asked else "no project"


ASKED = {name: right for right, names in ASKS.items() for name in names.split()}


def test_every_tool_is_listed_once() -> None:
    listed = [name for names in ASKS.values() for name in names.split()]
    assert sorted(listed) == sorted(tool.name for tool in catalogue())


@pytest.mark.parametrize("name", ASKED)
def test_a_tool_names_what_it_does(ctx: ToolContext, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    (tool,) = (tool for tool in catalogue() if tool.name == name)
    assert _asked(tool, ctx, _arguments(tool, ctx), monkeypatch) == ASKED[name]


@pytest.mark.parametrize(
    ("action", "right"),
    [
        ("delete", "media"),
        ("export", "export"),
        ("split", "settings"),
        ("flag", "writes"),
        ("assign", "review"),
    ],
)
def test_a_bulk_action_is_named_by_what_it_does(
    ctx: ToolContext, action: str, right: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tool,) = (tool for tool in catalogue() if tool.name == "bulk_images")
    more = {"export": {"format": "COCO"}, "split": {"split": "val"}}.get(action, {})
    args = Arguments({"project": ctx.default_project, "action": action, "images": [IMAGE], **more})
    assert _asked(tool, ctx, args, monkeypatch) == right
