"""A status set on many images decides on none that a reviewer has to: as the review of one image."""

from __future__ import annotations

import pytest

from tests import workflow_fixtures
from tests.workflow_fixtures import _images, _ok, _save
from visiofirm.accounts.user import get_user_by_username
from visiofirm.plugins import Refused, registry

api = workflow_fixtures.api
project = workflow_fixtures.project


@pytest.fixture
def annotator(api, monkeypatch) -> dict[str, str]:
    """An editor whom a plugin does not let review."""
    annotates = get_user_by_username("wfann").id

    def no_reviewer(folder: str, user_id: int, write: bool, action: str | None) -> Refused | None:
        return Refused("Not a reviewer") if user_id == annotates and action == "review" else None

    monkeypatch.setattr(registry, "project_authorizers", [no_reviewer])
    return api[1]["wfann"]


def _sent(client, way: str, name: str, stage: str, headers, images=("i0.png",)) -> str:
    """What came of it: "refused", or the state the job ended in."""
    body = {"action": "status", "stage": stage, "images": list(images)}
    if way == "tool":
        arguments = {"arguments": {"project": name, **body}}
        answer = _ok(client.post("agent/tools/bulk_images", json=arguments, headers=headers))
        if answer["isError"]:
            assert "review" in str(answer), answer
            return "refused"
        job = answer["structuredContent"]["job_id"]
    else:
        response = client.post(f"projects/{name}/images/bulk", json=body, headers=headers)
        if response.status_code == 403:
            return "refused"
        job = _ok(response, 202)["id"]
    return _ok(client.get(f"jobs/{job}", params={"wait": 20}, headers=headers))["state"]


@pytest.mark.parametrize("way", ["route", "tool"])
def test_an_annotator_does_not_finish(api, project, annotator, way) -> None:
    client, keys, _ = api
    name, configure = project
    configure(review="all")
    _save(client, name, "i0.png", annotator)
    for image in ("i0.png", "i1.png"):  # one that waits for a reviewer, and one nobody opened
        assert _sent(client, way, name, "done", annotator, [image]) == "refused"
    assert _sent(client, way, name, "rework", annotator) == "refused"
    assert _images(client, name, annotator)["i0.png"]["stage"] == "submitted"
    assert _sent(client, way, name, "in_progress", annotator, ["i1.png"]) == "completed"

    assert _sent(client, way, name, "done", keys["wfmate"]) == "completed"
    assert _sent(client, way, name, "rework", annotator) == "refused"  # it was accepted
    assert _images(client, name, annotator)["i0.png"]["stage"] == "done"


def test_nobody_finishes_their_own_work_that_way(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    configure(review="all")
    _save(client, name, "i0.png", keys["wfmate"])
    assert _sent(client, "route", name, "done", keys["wfmate"]) == "refused"
    configure(self_review=True)
    assert _sent(client, "route", name, "done", keys["wfmate"]) == "completed"


def test_without_reviews_a_status_is_a_change_like_any_other(api, project, annotator) -> None:
    client, _, _ = api
    name, _ = project
    assert _sent(client, "route", name, "done", annotator, ["i0.png", "i1.png"]) == "completed"
    assert _sent(client, "route", name, "rework", annotator) == "completed"
