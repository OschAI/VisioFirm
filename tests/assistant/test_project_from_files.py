"""A conversation that makes a project from attached files, works on it, and deletes it in the end."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.assistant.chatting import messages, wait_idle
from tests.assistant.people import png

FILES = [("files", (f"s{i}.png", png(50 + i), "image/png")) for i in range(2)]


class Talk:
    """One conversation: what is said to the model, its scripted answers, and the person's yes."""

    def __init__(self, client, llm, provider_id: int, project: str | None = None) -> None:
        self.client, self.llm, self.provider = client, llm, {"provider_id": provider_id}
        self.id = client.post("/agent/sessions", json={"project": project}).json()["id"]

    def turn(self, *replies: dict, text: str = "go", **more: str) -> dict:
        self.llm.script[:] = replies
        sent = self.client.post(
            f"/agent/sessions/{self.id}/messages", json={"text": text, **self.provider, **more}
        )
        assert sent.status_code == 202, sent.text
        return wait_idle(self.client, self.id)

    def questions(self) -> list[dict]:
        events = [m["content"] for m in messages(self.client, self.id) if m["role"] == "event"]
        return [event for event in events if event["type"] == "approval_required"]

    def approve(self, name: str, text: str) -> dict:
        """Say yes to the call that waits, which is one of this tool; the model then answers ``text``."""
        question = self.questions()[-1]
        assert question["name"] == name
        self.llm.script[:] = [{"text": text}]
        answer = {"tool_call_id": question["tool_call_id"], "approve": True, **self.provider}
        assert self.client.post(f"/agent/sessions/{self.id}/approvals", json=answer).status_code == 202
        return wait_idle(self.client, self.id)


@pytest.fixture
def talk(client, llm, provider_id) -> Callable[..., Talk]:
    return lambda project=None: Talk(client, llm, provider_id, project)


@pytest.fixture
def made(client) -> str:
    """A project like the one the chat makes, with a car on one of its two images."""
    body = {"name": "ChatWorks", "setup_type": "Bounding Box", "classes": ["car", "truck"]}
    name = client.post("/projects", json=body).json()["name"]
    assert client.post(f"/projects/{name}/images", files=FILES).status_code == 201
    car = {"s0.png": [{"label": "car", "bbox": [3, 3, 40, 30]}]}
    saved = {"arguments": {"project": name, "annotations": car, "confirm": True}}
    assert not client.post("/agent/tools/save_annotations", json=saved).json()["isError"]
    return name


def test_a_project_made_from_attached_files(client, llm, talk) -> None:
    upload_id = client.post("/uploads").json()["upload_id"]
    assert client.post(f"/uploads/{upload_id}/batch", files=FILES).status_code == 200
    chat = talk()
    how = {"name": "ChatMade", "setup_type": "Bounding Box", "classes": ["car"], "upload_id": upload_id}
    call = {"tools": [("create_project", how)]}
    created = {"text": "Created ChatMade with 2 images."}
    chat.turn(call, created, text="Make a car project", upload_id=upload_id)
    assert not chat.questions()  # it only adds
    told = llm.requests[-2]["messages"][-1]["content"]
    assert f"upload_id={upload_id}" in told and "2 images" in told and "s0.png" in told
    assert client.get("/projects/ChatMade").json()["image_count"] == 2
    stored = messages(client, chat.id)[0]["content"]["upload"]
    assert (stored["files"], stored["images"]) == (2, 2)
    # The same conversation goes on with the project it made.
    chat.turn({"tools": [("add_classes", {"project": "ChatMade", "classes": ["truck"]})]})
    chat.approve("add_classes", "Added.")
    assert client.get("/projects/ChatMade/classes").json() == ["car", "truck"]
    red = {"project": "ChatMade", "class": "car", "stroke_color": "#dc2626", "fill_opacity": 0.3}
    chat.turn({"tools": [("set_class_style", red)]})
    chat.approve("set_class_style", "Cars are red now.")
    style = client.get("/projects/ChatMade/settings").json()["annotation_style"]
    assert style["classes"]["car"]["stroke_color"] == "#dc2626"


def test_the_work_on_it_and_its_end(client, llm, talk, made) -> None:
    chat = talk()
    chat.turn({"tools": [("class_balance", {"project": made})]}, {"text": "No: truck has no annotations."})
    answer = [r for r in llm.requests if r["messages"][-1]["role"] == "tool"][-1]["messages"][-1]["content"]
    assert "'truck' has no annotations yet" in answer

    # A preview the model asks for runs at once: it changes nothing, so there is nothing to approve.
    truck = {"project": made, "name": "truck"}
    looked = chat.turn({"tools": [("delete_class", {**truck, "confirm": False})]}, {"text": "It would go."})
    assert looked["status"] == "idle" and not chat.questions()
    waiting = chat.turn({"tools": [("delete_class", truck)]})
    assert waiting["status"] == "waiting"
    assert chat.questions()[-1]["preview_data"]["would_remove_class"] == "truck"
    assert "truck" in client.get(f"/projects/{made}/classes").json()  # nothing happens before the approval
    chat.approve("delete_class", "Removed truck.")
    assert client.get(f"/projects/{made}/classes").json() == ["car"]

    # Asked from the project's own page: the conversation is about the project it deletes.
    scoped = talk(made)
    scoped.turn({"tools": [("delete_project", {"project": made})]})
    preview = scoped.questions()[-1]["preview_data"]
    assert preview["would_delete_images"] == 2 and preview["by_class"] == {"car": 1}
    after = scoped.approve("delete_project", "Deleted.")
    assert client.get(f"/projects/{made}").status_code == 404
    # The conversation outlives the project, and the model gets to say so.
    assert after["project"] is None
    last = messages(client, scoped.id)[-1]
    assert last["role"] == "assistant" and last["content"]["text"] == "Deleted."


def test_an_upload_it_does_not_know_is_refused(client, talk) -> None:
    body = {"text": "hi", "upload_id": "f" * 32}
    assert client.post(f"/agent/sessions/{talk().id}/messages", json=body).status_code == 404
