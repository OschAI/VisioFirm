"""What a bulk job needs of its person when it starts is what was asked when it was sent: tool and route."""

from __future__ import annotations

import pytest

from visiofirm.services.jobs import Job, JobBackend

ACTIONS = [
    ({"action": "assign", "to": ["{me}"]}, "review"),
    ({"action": "accept_predictions"}, "review"),
    ({"action": "discard_predictions"}, "review"),
    ({"action": "discard_predictions", "origin": "model:first"}, "write"),
    ({"action": "delete"}, "media"),
    ({"action": "split", "split": "val"}, "settings"),
    ({"action": "status", "stage": "done"}, "write"),  # no review in this project
    ({"action": "tag", "field": "site", "value": "x"}, "write"),
]


@pytest.mark.parametrize("way", ["tool", "route"])
@pytest.mark.parametrize(("body", "right"), ACTIONS, ids=lambda given: str(given)[:62])
def test_a_bulk_job_keeps_the_right_it_was_let_in_with(
    client, project, username, monkeypatch, way, body, right
) -> None:
    """Rejecting takes the right to review where suggestions on more than one image would go."""
    sent: list[str | None] = []
    for image, origin in (("c0.png", "model:first"), ("c1.png", "model:second")):
        proposed = {
            "project": project,
            "image": image,
            "replace": True,
            "origin": origin,
            "predictions": [{"label": "car", "bbox": [4, 4, 20, 20], "confidence": 0.8}],
        }
        written = client.post("/agent/tools/write_predictions", json={"arguments": proposed}).json()
        assert not written["isError"], written

    def submit(self, kind, key, *work, right="write", **how) -> Job:
        sent.append(right)
        return Job(id="none", kind=kind, key=key)

    monkeypatch.setattr(type(client.app.state.jobs), "submit", submit)
    assert isinstance(client.app.state.jobs, JobBackend)
    body = {**body, "images": ["c0.png", "c1.png"]}
    if "to" in body:
        body["to"] = [username]
    if way == "tool":
        arguments = {"project": project, "confirm": True, **body}
        answer = client.post("/agent/tools/bulk_images", json={"arguments": arguments}).json()
        assert not answer["isError"], answer
    else:
        answer = client.post(f"/projects/{project}/images/bulk", json=body)
        assert answer.status_code == 202, answer.text
    assert sent == [right]
