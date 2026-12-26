"""The language models a person adds, and what is sent to them and read of their answers."""

from __future__ import annotations

import json

import pytest

from tests.assistant.chatting import call_of, messages, wait_idle
from visiofirm.agent.chat import prompt


def test_panel_hidden_until_configured(client, llm):
    status = client.get("/agent/status").json()
    assert status["agents_enabled"] and not status["configured"] and not status["chat_available"]
    created = client.post(
        "/agent/providers",
        json={"name": "Fake", "base_url": llm.base_url, "model": "fake-vision", "api_key": "sk-secret"},
    )
    assert created.status_code == 201, created.text
    provider = created.json()
    assert "sk-secret" not in json.dumps(provider) and provider["has_key"] is True
    status = client.get("/agent/status").json()
    assert status["chat_available"] and status["providers"][0]["model"] == "fake-vision"


def test_provider_test_and_models(client, llm):
    provider = client.get("/agent/providers").json()[0]
    assert client.get(f"/agent/providers/{provider['id']}/models").json() == ["fake-vision"]
    tested = client.post(f"/agent/providers/{provider['id']}/test").json()
    assert tested["ok"] and tested["reply"] == "ready"
    assert llm.api_keys[-1] == "sk-secret"  # sent to the endpoint, never back to the browser
    client.patch(f"/agent/providers/{provider['id']}", json={"name": "Fake LLM"})
    assert client.get("/agent/providers").json()[0]["name"] == "Fake LLM"


def test_cloud_models_behind_a_local_gateway_are_not_local():
    from visiofirm.agent.llm import Provider

    def provider(url, model):
        return Provider(name="x", base_url=url, model=model)

    assert provider("http://localhost:11434/v1", "qwen2.5vl:7b").is_local
    assert provider("http://10.0.0.5:8000/v1", "llama").is_local
    assert not provider("http://localhost:11434/v1", "kimi-k2.7-code:cloud").is_local
    assert not provider("http://localhost:11434/v1", "gpt-oss:120b-cloud").is_local
    assert not provider("https://api.openai.com/v1", "gpt-5.2").is_local


def test_endpoints_cannot_point_the_server_at_its_own_network(client, llm):
    from fastapi.testclient import TestClient

    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username

    body = {"name": "Probe", "model": "m"}
    metadata = client.post("/agent/providers", json={**body, "base_url": "http://169.254.169.254/latest"})
    assert metadata.status_code == 400  # refused for everyone, administrators included

    create_user("Other", "User", "chatother", "other@test.local", "pw", "acme")
    other = TestClient(
        client.app,
        headers={"Authorization": f"Bearer {generate_api_key(get_user_by_username('chatother').id)}"},
    )
    local = other.post("/api/v1/agent/providers", json={**body, "base_url": llm.base_url})
    assert local.status_code == 403  # a local endpoint is the administrator's call
    # The administrator (the install's first account) keeps local endpoints such as Ollama.
    assert client.post("/agent/providers", json={**body, "base_url": llm.base_url}).status_code == 201


@pytest.mark.parametrize("event", ["stopped", "error", "approval_required", "approved", "rejected"])
def test_replies_stay_with_the_message_that_made_the_calls(event):
    """An image goes to the model as a user's message, which APIs refuse between two replies."""
    contents = [
        ("user", {"text": "look"}),
        ("assistant", {"text": "", "tool_calls": [call_of("a", "view_image"), call_of("b")]}),
        ("tool", {"tool_call_id": "a", "name": "view_image", "text": "shown", "images": ["AAAA"]}),
        ("event", {"type": event, "tool_call_id": "b"}),
        ("tool", {"tool_call_id": "b", "name": "discard_predictions", "text": "done"}),
        ("user", {"text": "thanks"}),
    ]
    history = [{"seq": n, "role": role, "content": content} for n, (role, content) in enumerate(contents, 1)]
    sent = prompt.to_openai(history, vision=True)
    assert [m["role"] for m in sent] == ["user", "assistant", "tool", "tool", "user", "user"]
    assert [m["tool_call_id"] for m in sent[2:4]] == ["a", "b"]
    assert sent[4]["content"][1]["type"] == "image_url"


def test_every_call_gets_an_id_of_its_own(client, project, llm, provider_id):
    """Some endpoints give none, or start again from call_0 in every answer."""
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    look = ("get_project", {"project": project})
    llm.script[:] = [
        {"tools": [look, look], "ids": [None, None]},
        {"tools": [look], "ids": [None]},
        {"tools": [look, look], "ids": ["call_0", "call_0"]},
        {"tools": [look], "ids": ["call_0"]},
        {"text": "Done."},
    ]
    client.post(f"/agent/sessions/{session_id}/messages", json={"text": "go", "provider_id": provider_id})
    wait_idle(client, session_id)
    history = messages(client, session_id)
    made = [c["id"] for m in history if m["role"] == "assistant" for c in m["content"]["tool_calls"]]
    assert len(made) == 6 == len(set(made)) and all(made) and "call_0" in made
    assert [m["content"]["tool_call_id"] for m in history if m["role"] == "tool"] == made


@pytest.mark.parametrize("arguments", [["c0.png"], "c0.png", 3, None])
def test_arguments_that_are_no_object_are_the_models_to_correct(client, project, llm, provider_id, arguments):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    llm.script[:] = [{"tools": [("discard_predictions", arguments)]}, {"text": "Sorry."}]
    client.post(f"/agent/sessions/{session_id}/messages", json={"text": "go", "provider_id": provider_id})
    wait_idle(client, session_id)
    history = messages(client, session_id)
    assert not [m for m in history if m["content"].get("type") == "error"]


@pytest.mark.parametrize(
    "body", [[], {}, {"choices": []}, {"choices": [None]}, {"choices": [{"message": None}]}]
)
def test_an_answer_of_another_shape_is_the_endpoints_fault(client, project, llm, provider_id, body):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    llm.script[:] = [{"body": body}]
    client.post(f"/agent/sessions/{session_id}/messages", json={"text": "go", "provider_id": provider_id})
    wait_idle(client, session_id)
    told = messages(client, session_id)[-1]["content"]
    assert told["type"] == "error" and told["text"].startswith("Unexpected response from the language model")
