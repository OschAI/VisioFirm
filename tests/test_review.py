"""Review: rejecting and accepting, sampling, overlap and its merge, and issues."""

from __future__ import annotations

import pytest
import workflow_fixtures
from workflow_fixtures import BOX, _assign, _images, _next, _ok, _save

api = workflow_fixtures.api
project = workflow_fixtures.project

pytestmark = pytest.mark.slow


def test_review_reject_rework_and_accept(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all")
    _save(client, name, "i0.png", ann)
    image = _images(client, name, ann)["i0.png"]
    assert (image["stage"], image["reviewed"]) == ("submitted", False)

    # Nobody reviews their own work, by default.
    assert _next(client, name, ann, "review") is None
    refused = client.post(f"projects/{name}/images/i0.png/review", json={"decision": "accept"}, headers=ann)
    assert refused.status_code == 403
    assert _next(client, name, lead, "review") == "i0.png"
    assert _images(client, name, lead)["i0.png"]["stage"] == "in_review"
    _ok(client.post(f"projects/{name}/images/i0.png/release", headers=lead), 204)
    assert _images(client, name, lead)["i0.png"]["stage"] == "submitted"

    review = f"projects/{name}/images/i0.png/review"
    assert client.post(review, json={"decision": "reject"}, headers=lead).status_code == 400
    task = _ok(
        client.post(
            review,
            json={"decision": "reject", "comment": "Box too loose", "category": "inaccurate_shape"},
            headers=lead,
        )
    )
    assert task["stage"] == "rework"
    issues = _ok(client.get(f"projects/{name}/comments", params={"kind": "issue"}, headers=ann))
    assert [(i["body"], i["category"]) for i in issues] == [("Box too loose", "inaccurate_shape")]
    assert _images(client, name, ann)["i0.png"]["open_issues"] == 1
    # Rework goes back to whoever submitted it.
    assert _next(client, name, ann) == "i0.png"
    assert "i0.png" not in _images(client, name, mate, queue="annotate")

    _save(client, name, "i0.png", ann)
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    # A reviewer's approval of the annotation accepts it.
    _save(client, name, "i0.png", lead)
    image = _images(client, name, lead)["i0.png"]
    assert (image["stage"], image["reviewed"], image["annotator"]) == ("done", True, "W.T")


def test_reject_to_others_and_to_a_named_person(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all", reject="others")
    _save(client, name, "i0.png", ann)
    reject = {"decision": "reject", "comment": "Missed a dog", "category": "missing_object"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    assert "i0.png" not in _images(client, name, ann, queue="annotate")
    assert _next(client, name, mate) == "i0.png"
    _save(client, name, "i0.png", mate)
    named = {**reject, "assignee": "wfann"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=named, headers=lead))
    assert _next(client, name, ann) == "i0.png"
    accepted = client.post(f"projects/{name}/images/i0.png/review", json={"decision": "accept"}, headers=lead)
    assert accepted.status_code == 409  # in rework: nothing to accept


def test_sampling_reviews_a_share(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    configure(review="sample", review_sample=50)
    for i in range(4):
        _save(client, name, f"i{i}.png", keys["wfann"])
    stages = [i["stage"] for i in _images(client, name, keys["wfann"]).values()]
    assert set(stages) <= {"submitted", "done"} and len(stages) == 4


def test_task_limit(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    ann = keys["wfann"]
    configure(task_limit=1)
    _save(client, name, "i0.png", ann)
    found = _ok(client.post(f"projects/{name}/queue/next", headers=ann))
    assert found["image"] is None
    assert (found["queue"]["submitted"], found["queue"]["limit_reached"]) == (1, True)


def test_overlap_each_person_passes_then_a_reviewer_merges(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(overlap=2)
    # Both get the same image: a claim is one person's on their own pass.
    assert _next(client, name, ann) == "i0.png"
    assert _next(client, name, mate) == "i0.png"
    for headers in (ann, mate):
        set_id = _ok(client.post(f"projects/{name}/images/i0.png/sets", json={}, headers=headers), 201)["id"]
        body = {"annotations": [BOX], "submit": True}
        _ok(client.put(f"projects/{name}/sets/{set_id}/annotations", json=body, headers=headers))
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    assert _next(client, name, lead) == "i1.png"  # two passes are in: not handed out again

    reject = {"decision": "reject", "comment": "Disagree on the car"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    sets = _ok(client.get(f"projects/{name}/images/i0.png/sets", headers=lead))["sets"]
    assert {s["status"] for s in sets} == {"draft"}
    assert _next(client, name, ann) == "i0.png"

    refused = client.patch(f"projects/{name}/settings", json={"workflow": {"overlap": 0}}, headers=lead)
    assert refused.status_code == 422


def test_one_head_per_place_with_overlap(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(overlap=2)
    _ok(_assign(client, name, lead, ["i0.png"], ["wfann"]))
    assert _next(client, name, ann) == "i0.png"
    # wfann has it open and was given it: one person, not two.
    assert _next(client, name, mate) == "i0.png"
    assert _next(client, name, lead) == "i1.png"


def test_a_pass_waits_for_a_reviewer_to_merge_it(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann = keys["wflead"], keys["wfann"]

    def submit_pass(filename: str) -> None:
        set_id = _ok(client.post(f"projects/{name}/images/{filename}/sets", json={}, headers=ann), 201)["id"]
        body = {"annotations": [BOX], "submit": True}
        _ok(client.put(f"projects/{name}/sets/{set_id}/annotations", json=body, headers=ann))

    submit_pass("i0.png")
    assert _images(client, name, ann)["i0.png"]["stage"] == "submitted"
    assert _next(client, name, ann) == "i1.png"

    # With several passes, approving the final annotation is a reviewer's merge:
    # not one of the passes, nor, under review, the work of someone who made one.
    configure(overlap=2, review="all")
    submit_pass("i2.png")
    _save(client, name, "i2.png", ann)
    image = _images(client, name, ann)["i2.png"]
    assert (image["stage"], image["reviewed"]) == ("in_progress", False)
    _save(client, name, "i2.png", lead)
    assert _images(client, name, lead)["i2.png"]["stage"] == "done"


def test_only_a_reviewer_approves_what_waits_for_one(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann = keys["wflead"], keys["wfann"]
    configure(review="all", reject="none")
    _save(client, name, "i0.png", ann)
    _save(client, name, "i0.png", ann)  # approving it again does not review it
    image = _images(client, name, ann)["i0.png"]
    assert (image["stage"], image["reviewed"]) == ("submitted", False)
    # Rejected with nobody to rework it, the reviewer's fix is the acceptance.
    reject = {"decision": "reject", "comment": "Fix the box"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    _save(client, name, "i0.png", lead)
    assert _images(client, name, lead)["i0.png"]["stage"] == "done"


def test_tasks_close_with_the_image_and_skips_keep_their_place(api, project) -> None:
    client, keys, _ = api
    name, configure = project
    lead, ann, mate = keys["wflead"], keys["wfann"], keys["wfmate"]
    configure(review="all")
    # Given to two people, the image is finished by whoever submits it first.
    _ok(_assign(client, name, lead, ["i0.png"], ["wfann", "wfmate"]))
    _save(client, name, "i0.png", ann)
    assert _images(client, name, lead)["i0.png"]["assignees"] == []
    # A reviewer who skips gives the image back to the other reviewers.
    assert _next(client, name, lead, "review") == "i0.png"
    _ok(client.post(f"projects/{name}/images/i0.png/skip", json={"kind": "review"}, headers=lead))
    assert _images(client, name, lead)["i0.png"]["stage"] == "submitted"
    # Rework skipped goes behind the rest of the queue.
    reject = {"decision": "reject", "comment": "Too loose"}
    _ok(client.post(f"projects/{name}/images/i0.png/review", json=reject, headers=lead))
    assert _next(client, name, ann) == "i0.png"
    _ok(client.post(f"projects/{name}/images/i0.png/skip", json={}, headers=ann))
    assert _next(client, name, ann) == "i1.png"
    # Splitting among nobody returns the images to the pool.
    assert _ok(_assign(client, name, lead, ["i1.png"], [], split=True, kind="review"))["tasks"] == 0
    del mate


def test_only_people_who_see_the_project_take_its_work(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    lead = keys["wflead"]
    _ok(client.put(f"projects/{name}/visibility", json={"visibility": "private"}, headers=lead))
    assert _assign(client, name, lead, ["i0.png"], ["wfann"]).status_code == 400
    _ok(_assign(client, name, lead, ["i0.png"], ["wflead"]))


def test_issues_open_threads_and_count_with_flags(api, project) -> None:
    client, keys, _ = api
    name, _configure = project
    ann = keys["wfann"]
    comments = f"projects/{name}/images/i1.png/comments"
    issue = _ok(
        client.post(comments, json={"body": "Wrong class", "kind": "issue", "x": 5, "y": 6}, headers=ann), 201
    )
    assert (issue["kind"], issue["category"], issue["x"]) == ("issue", "other", 5)
    reply = client.post(comments, json={"body": "no", "kind": "issue", "parent_id": issue["id"]}, headers=ann)
    assert reply.status_code == 400
    _ok(client.post(comments, json={"body": "just a note"}, headers=ann), 201)
    _ok(client.post(f"projects/{name}/images/i1.png/flags", json={"reason": "unsure"}, headers=ann), 201)
    image = _images(client, name, ann)["i1.png"]
    assert (image["open_issues"], image["open_comments"], image["open_flags"]) == (2, 2, 1)
    _ok(client.patch(f"projects/{name}/comments/{issue['id']}", json={"resolved": True}, headers=ann))
    assert _images(client, name, ann)["i1.png"]["open_issues"] == 1
