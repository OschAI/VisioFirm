"""A plugin may have the labelling guide read first: nobody annotates before that, and setting a project up stays free."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping

import pytest

from tests.test_jobs import _settle
from tests.test_route_rights import ROUTES, Site, site
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import User, get_user_by_id
from visiofirm.agent import tools
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed
from visiofirm.plugins import registry
from visiofirm.sdk import Client
from visiofirm.services.jobs import JobState
from visiofirm.services.local_jobs import InProcessJobs

pytestmark = pytest.mark.slow
__all__ = ["site"]

READ_FIRST = "Read the labelling guide first"
# What a project is, not what is drawn in it: free to whoever has the right to it.
SETS_UP = {
    "DELETE /api/v1/projects/{name}/classes/{class_name}",
    "DELETE /api/v1/projects/{name}/columns/{key}",
    "DELETE /api/v1/projects/{name}/tasks/{key}",
    "DELETE /api/v1/webhooks/{webhook_id}",
    "PATCH /api/v1/projects/{name}/columns/{key}",
    "PATCH /api/v1/projects/{name}/settings",
    "PATCH /api/v1/projects/{name}/tasks/{key}",
    "PATCH /api/v1/webhooks/{webhook_id}",
    "POST /api/v1/projects/{name}/classes",
    "POST /api/v1/projects/{name}/classes/delete",
    "POST /api/v1/projects/{name}/classes/merge",
    "POST /api/v1/projects/{name}/classes/rename",
    "POST /api/v1/projects/{name}/classes/requests",
    "POST /api/v1/projects/{name}/classes/{class_name}/rename",
    "POST /api/v1/projects/{name}/columns",
    "POST /api/v1/projects/{name}/tasks",
    "POST /api/v1/templates",
    "POST /api/v1/webhooks",
    "POST /api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
    "POST /api/v1/webhooks/{webhook_id}/secret",
    "POST /api/v1/webhooks/{webhook_id}/test",
    "PUT /api/v1/projects/{name}/classes",
    "PUT /api/v1/projects/{name}/classes/{class_name}/schema",
    "PUT /api/v1/projects/{name}/guide",
    "PUT /api/v1/projects/{name}/schema",
    "PUT /api/v1/projects/{name}/style",
}
CHANGES = [route for route, right in ROUTES.items() if right in ("writes", "decides")]
FREE = [
    route
    for route, right in ROUTES.items()
    if right in ("reads", "reads, and says something of their own", "owns")
]


@pytest.fixture
def ruled(site: Site, monkeypatch) -> Callable[..., str]:
    """Makes a project whose guide nobody but its author has read, which a plugin wants everybody to."""
    monkeypatch.setattr(registry, "guide_first", [lambda folder, user_id: True])

    def make(folder: str = "") -> str:
        folder = folder or site.project(picture=True)
        ProjectRepository.open(project_root(folder)).project.set_guide("Box every car.", site.ids["admin"])
        return folder

    return make


def _asked(site: Site, ruled: Callable[..., str], route: str, caller: str) -> str:
    subjects = site.subjects(route.partition(" ")[2])
    ruled(str(subjects["{name}"]))
    return site.ask(caller, route, subjects).text


@pytest.mark.parametrize("route", CHANGES)
def test_annotating_waits_for_the_guide_and_setting_up_does_not(site, ruled, route) -> None:
    """The editor's request is a page's, with the cookie of a browser."""
    assert (READ_FIRST in _asked(site, ruled, route, "editor")) == (route not in SETS_UP)


@pytest.mark.parametrize("route", FREE)
def test_reading_talking_and_owning_wait_for_nothing(site, ruled, route) -> None:
    assert READ_FIRST not in _asked(site, ruled, route, "owner")


def test_the_sdk_sets_up_and_does_not_annotate(site, ruled, monkeypatch) -> None:
    client = Client("http://testserver", api_key=site.bearer["annotating"])
    monkeypatch.setattr(client, "_http", site.client)
    site.client.cookies.clear()
    monkeypatch.setitem(site.client.headers, "Authorization", f"Bearer {site.bearer['annotating']}")
    project = client.project(ruled())
    project.add_classes(["van"])
    project.update_settings(description="Cars")
    with pytest.raises(AuthorizationFailed, match=READ_FIRST):
        project.save_annotations("im0.png", [])
    project.acknowledge_guide()
    project.save_annotations("im0.png", [])


def test_a_whole_track_waits_for_the_guide(site, ruled, monkeypatch) -> None:
    client = Client("http://testserver", api_key=site.bearer["annotating"])
    monkeypatch.setattr(client, "_http", site.client)
    site.client.cookies.clear()
    monkeypatch.setitem(site.client.headers, "Authorization", f"Bearer {site.bearer['annotating']}")
    project = client.project(ruled())
    for change in (
        lambda: project.split_track(1, at_frame=1),
        lambda: project.merge_tracks(1, into=2),
        lambda: project.delete_track(1),
        lambda: project.update_track(1, label="car"),
        lambda: project.save_video_annotations(1, {0: []}),
    ):
        with pytest.raises(AuthorizationFailed, match=READ_FIRST):
            change()


SET_UP: dict[str, Mapping[str, object]] = {
    "add_classes": {"classes": ["van"]},
    "add_task": {"key": "more", "type": "box"},
    "rename_class": {"name": "car", "new_name": "van", "confirm": True},
    "set_class_style": {"class": "car", "stroke_color": "#ff0000"},
    "set_labeling_guide": {"guide": "Box every lorry."},
    "update_project_settings": {"description": "Cars"},
    "save_template": {"name": "Of a ruled one"},
}


def _tool(site: Site, name: str, folder: str, arguments: Mapping[str, object]) -> tools.ToolResult:
    account = get_user_by_id(site.ids["editor"])
    assert account is not None
    ctx = tools.ToolContext(user=User.of(account))
    with acting_as(Actor(user_id=ctx.user.id, kind="agent", scopes=None)):
        return tools.call(ctx, name, {"project": folder, **arguments})


@pytest.mark.parametrize("name", SET_UP)
def test_an_agent_sets_up(site, ruled, name) -> None:
    done = _tool(site, name, ruled(), SET_UP[name])
    assert not done.is_error, done.text


def test_an_agent_does_not_annotate(site, ruled) -> None:
    done = _tool(site, "claim_image", ruled(), {"image": "im0.png"})
    assert done.is_error and READ_FIRST in done.text


def test_a_job_that_waited_looks_at_the_guide_again(site, ruled) -> None:
    """What was asked for before the guide changed is not started after; what a new column holds is worked out."""
    folder = site.project(picture=True)
    jobs, go = InProcessJobs(max_workers=1), threading.Event()
    try:
        jobs.submit("test", "guide:busy", lambda handle: go.wait(20) and {})
        with acting_as(Actor(user_id=site.ids["editor"])):
            draws = jobs.submit("bulk", "guide:draws", lambda handle: {}, project=folder)
            sets_up = jobs.submit("columns", "guide:column", lambda handle: {}, project=folder, right=None)
        ruled(folder)
        go.set()
        refused = _settle(jobs, draws.id)
        assert refused.state is JobState.FAILED and READ_FIRST in (refused.detail or "")
        assert _settle(jobs, sets_up.id).state is JobState.COMPLETED
    finally:
        jobs.shutdown()


def test_the_guide_says_whether_it_is_required_and_a_new_version_is_read_again(site, ruled) -> None:
    folder = ruled()
    base = f"/api/v1/projects/{folder}"
    repo = ProjectRepository.open(project_root(folder))

    def saves() -> int:
        headers = site.headers("editor")
        return site.client.put(
            f"{base}/images/im0.png/annotations", json={"annotations": []}, headers=headers
        ).status_code

    site.client.cookies.clear()
    assert site.client.get(f"{base}/guide", headers=site.headers("editor")).json()["required"] is True
    assert saves() == 403
    read = site.client.post(f"{base}/guide/ack", json={}, headers=site.headers("editor"))
    assert read.json()["acknowledged"] is True and saves() == 200
    repo.project.set_guide("Box every car and lorry.", site.ids["admin"])
    assert saves() == 403
    repo.project.set_guide(" ", site.ids["admin"])  # there is nothing to read
    assert saves() == 200
    registry.guide_first[:] = [lambda name, user_id: False]
    assert site.client.get(f"{base}/guide", headers=site.headers("editor")).json()["required"] is False
