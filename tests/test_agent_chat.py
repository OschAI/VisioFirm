"""The in-app assistant, the agents switch, access tokens and the MCP setup.

The chat loop runs against :class:`tests.fake_llm.FakeLLM`, a scripted
OpenAI-compatible server, so every path (tool calls, images in context,
approvals, rejections, errors, usage) is deterministic.
"""

from __future__ import annotations

import io
import json
import time

import numpy as np
import pytest
from fake_llm import FakeLLM
from PIL import Image


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Chat", "User", "chatuser", "chat@test.local", "pw", "acme")
    user_id = get_user_by_username("chatuser").id
    # The fake LLM listens on localhost, which only an administrator may add.
    before = admins()
    set_admins([*before, user_id])
    key = generate_api_key(user_id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c
    set_admins(before)


@pytest.fixture
def browser(client):
    """The same account signed in with a browser session: what issuing credentials needs."""
    from fastapi.testclient import TestClient

    with TestClient(client.app) as c:
        c.post("/auth/login", data={"identifier": "chatuser", "password": "pw"}, follow_redirects=False)
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client) -> str:
    name = client.post(
        "/projects", json={"name": "ChatPlay", "setup_type": "Bounding Box", "classes": ["car", "person"]}
    ).json()["name"]
    client.post(
        f"/projects/{name}/images", files=[("files", (f"c{i}.png", _png(i), "image/png")) for i in range(3)]
    )
    return name


@pytest.fixture(scope="module")
def llm():
    with FakeLLM() as fake:
        yield fake


def _wait_idle(client, session_id: str, timeout: float = 20) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        session = client.get(f"/agent/sessions/{session_id}").json()
        # A turn is busy from the moment it is accepted; its status only turns
        # "running" once the worker thread starts, so "idle" alone can be too early.
        if session["status"] in ("idle", "waiting") and not session["running"]:
            return session
        time.sleep(0.05)
    raise AssertionError("agent did not settle")


def _messages(client, session_id: str) -> list[dict]:
    return client.get(f"/agent/sessions/{session_id}/messages").json()["messages"]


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


def test_chat_runs_tools_and_sees_images(client, project, llm):
    provider_id = client.get("/agent/providers").json()[0]["id"]
    session = client.post("/agent/sessions", json={"project": project, "provider_id": provider_id}).json()
    llm.script[:] = [
        {"tools": [("list_images", {"project": project, "limit": 5})]},
        {
            "tools": [
                (
                    "write_predictions",
                    {
                        "project": project,
                        "image": "c0.png",
                        "predictions": [{"label": "car", "bbox": [5, 5, 40, 30], "confidence": 0.7}],
                    },
                )
            ]
        },
        {"tools": [("view_image", {"project": project, "image": "c0.png", "overlay": "predictions"})]},
        {"text": "I proposed one car on c0.png for review."},
    ]
    llm.requests.clear()
    sent = client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "label c0", "provider_id": provider_id}
    )
    assert sent.status_code == 202, sent.text
    assert _wait_idle(client, session["id"])["status"] == "idle"
    history = _messages(client, session["id"])
    roles = [m["role"] for m in history]
    assert roles == ["user", "assistant", "tool", "assistant", "tool", "assistant", "tool", "assistant"]
    assert history[-1]["content"]["text"].startswith("I proposed")
    # The request after view_image carried the rendered image as a user message.
    last = llm.requests[-1]
    assert last["messages"][0]["role"] == "system" and project in last["messages"][0]["content"]
    image_parts = [
        p
        for m in last["messages"]
        if isinstance(m.get("content"), list)
        for p in m["content"]
        if p.get("type") == "image_url"
    ]
    assert image_parts and image_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert {t["function"]["name"] for t in last["tools"]} >= {"view_image", "detect", "write_predictions"}
    # The agent's work is a prediction, by this session.
    rows = client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]
    assert rows[0]["origin"] == f"agent:{session['id']}"
    # Usage was recorded.
    usage = client.get("/agent/usage").json()
    assert usage["total"]["prompt_tokens"] >= 400


def test_destructive_call_waits_for_approval(client, project, llm):
    provider_id = client.get("/agent/providers").json()[0]["id"]
    session = client.post("/agent/sessions", json={"project": project}).json()
    llm.script[:] = [{"tools": [("discard_predictions", {"project": project, "images": ["c0.png"]})]}]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "discard", "provider_id": provider_id}
    )
    assert _wait_idle(client, session["id"])["status"] == "waiting"
    event = _messages(client, session["id"])[-1]["content"]
    assert event["type"] == "approval_required" and "would" in (event["preview"] or "").lower()
    # And as data, which the panel describes in words: how many, per class, where.
    data = event["preview_data"]
    assert (
        data["would_delete"] >= 1
        and data["images"] == ["c0.png"]
        and sum(data["by_class"].values()) == data["would_delete"]
    )
    assert client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]  # untouched
    # Sending while waiting is refused.
    assert client.post(f"/agent/sessions/{session['id']}/messages", json={"text": "x"}).status_code == 400
    # Reject: the model is told, nothing is deleted.
    llm.script[:] = [{"text": "Understood, I left them."}]
    client.post(
        f"/agent/sessions/{session['id']}/approvals",
        json={"tool_call_id": event["tool_call_id"], "approve": False, "provider_id": provider_id},
    )
    _wait_idle(client, session["id"])
    history = _messages(client, session["id"])
    assert any(m["role"] == "tool" and "declined" in m["content"]["text"] for m in history)
    assert client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]
    # Approve: it runs.
    llm.script[:] = [
        {"tools": [("discard_predictions", {"project": project, "images": ["c0.png"]})]},
        {"text": "Discarded."},
    ]
    client.post(
        f"/agent/sessions/{session['id']}/messages",
        json={"text": "really discard", "provider_id": provider_id},
    )
    _wait_idle(client, session["id"])
    pending = _messages(client, session["id"])[-1]["content"]
    client.post(
        f"/agent/sessions/{session['id']}/approvals",
        json={"tool_call_id": pending["tool_call_id"], "approve": True, "provider_id": provider_id},
    )
    _wait_idle(client, session["id"])
    assert not client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]


@pytest.fixture
def held(monkeypatch):
    """Turns that were started wait here until the test runs them."""
    from visiofirm.agent import chat

    turns: list = []
    monkeypatch.setattr(chat._executor, "submit", lambda run, *args: turns.append(lambda: run(*args)))
    return turns


def test_message_to_a_running_session_is_refused_and_not_kept(client, project, llm, held):
    provider_id = client.get("/agent/providers").json()[0]["id"]
    session = client.post("/agent/sessions", json={"project": project}).json()
    url = f"/agent/sessions/{session['id']}"
    first = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert first.status_code == 202 and first.json()["seq"] == 1
    assert client.get(url).json()["status"] == "running"
    second = client.post(f"{url}/messages", json={"text": "hello?", "provider_id": provider_id})
    assert second.status_code == 409
    llm.script[:] = [{"text": "Good morning."}]
    held[0]()
    assert len(held) == 1
    assert [m["content"]["text"] for m in _messages(client, session["id"])] == ["hi", "Good morning."]


def test_an_approval_is_answered_once(client, project, llm, held):
    from visiofirm.agent import chat

    provider_id = client.get("/agent/providers").json()[0]["id"]
    session = client.post("/agent/sessions", json={"project": project}).json()
    url = f"/agent/sessions/{session['id']}"
    chat.append(session["id"], "event", {"type": "approval_required", "tool_call_id": "call_1"})
    chat._set_status(session["id"], "waiting")
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}
    assert client.post(f"{url}/approvals", json={**answer, "approve": False}).status_code == 202
    # No longer waiting, though the turn has not begun.
    assert client.get(url).json()["status"] == "running"
    assert client.post(f"{url}/approvals", json={**answer, "approve": True}).status_code == 409
    kinds = [m["content"]["type"] for m in _messages(client, session["id"])]
    assert kinds == ["approval_required", "rejected"]
    llm.script[:] = [{"text": "Understood."}]
    held[0]()
    assert client.get(url).json()["status"] == "idle"


def test_messages_written_at_once_are_all_kept(client, project):
    from concurrent.futures import ThreadPoolExecutor

    from visiofirm.agent import chat
    from visiofirm.services import annotating

    session = client.post("/agent/sessions", json={"project": project}).json()

    def write(i: int) -> None:
        # The conversation and the undo journal number their rows together.
        append = chat.append if i % 2 else annotating._append
        append(session["id"], "user", {"text": str(i)})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    written = _messages(client, session["id"])
    assert [m["seq"] for m in written] == list(range(1, 41))
    assert {m["content"]["text"] for m in written} == {str(i) for i in range(40)}


def test_errors_and_long_poll(client, project, llm):
    provider_id = client.get("/agent/providers").json()[0]["id"]
    session = client.post("/agent/sessions", json={"project": project}).json()
    llm.script[:] = [{"error": "model overloaded", "status": 503}]
    client.post(f"/agent/sessions/{session['id']}/messages", json={"text": "hi", "provider_id": provider_id})
    _wait_idle(client, session["id"])
    last = _messages(client, session["id"])[-1]["content"]
    assert last["type"] == "error" and "overloaded" in last["text"]
    # Unknown tool names come back to the model as errors, not crashes.
    llm.script[:] = [{"tools": [("make_coffee", {})]}, {"text": "Sorry."}]
    after = _messages(client, session["id"])[-1]["seq"]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "coffee", "provider_id": provider_id}
    )
    polled = client.get(
        f"/agent/sessions/{session['id']}/messages", params={"after": after, "wait": 10}
    ).json()
    assert polled["messages"] and polled["messages"][0]["seq"] > after
    _wait_idle(client, session["id"])
    assert any(
        m["role"] == "tool" and "Unknown tool" in m["content"]["text"]
        for m in _messages(client, session["id"])
    )
    # A finished session answers a long poll at once, and reports itself idle:
    # the panel polls again after the last message, and must not be held
    # "Working..." for the whole wait.
    started = time.time()
    polled = client.get(
        f"/agent/sessions/{session['id']}/messages",
        params={"after": _messages(client, session["id"])[-1]["seq"], "wait": 20},
    ).json()
    assert time.time() - started < 5
    assert (
        polled["messages"] == []
        and polled["session"]["status"] == "idle"
        and not polled["session"]["running"]
    )
    # A poll already waiting when the run finishes is woken by the status change.
    llm.script[:] = [{"text": "Done."}]
    seq = _messages(client, session["id"])[-1]["seq"]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "again", "provider_id": provider_id}
    )
    deadline = time.time() + 10  # the run takes well under a second; a stuck poll waits 20
    last = None
    while time.time() < deadline:
        last = client.get(
            f"/agent/sessions/{session['id']}/messages", params={"after": seq, "wait": 20}
        ).json()
        if last["messages"]:
            seq = last["messages"][-1]["seq"]
        if last["session"]["status"] != "running" and not last["session"]["running"]:
            break
    assert time.time() < deadline, "a poll sat out its wait after the run finished"
    assert last["session"]["status"] == "idle"

    # Sessions list, and delete.
    assert any(s["id"] == session["id"] for s in client.get("/agent/sessions").json())
    assert client.delete(f"/agent/sessions/{session['id']}").status_code == 204
    assert client.get(f"/agent/sessions/{session['id']}").status_code == 404


def test_agents_switch_hides_everything(client, llm):
    from visiofirm.admin import set_admins
    from visiofirm.models.user import get_user_by_username

    set_admins([get_user_by_username("chatuser").id])
    assert client.put("/admin/settings/agents", json={"enabled": False}).status_code == 200
    try:
        status = client.get("/agent/status").json()
        assert not status["agents_enabled"] and not status["chat_available"]
        assert client.get("/agent/tools").status_code == 403
        assert client.post("/agent/sessions", json={}).status_code == 403
    finally:
        client.put("/admin/settings/agents", json={"enabled": True})
    assert client.get("/agent/tools").status_code == 200
    assert client.get("/admin/settings").json()["agents_enabled"] is True


def test_access_tokens(client):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    raw, token = tokens.create(get_user_by_username("chatuser").id, "ci", expires_in_days=1)
    made = token.public().model_dump()
    assert raw.startswith("vfp_") and made["scopes"] == ["read", "write", "review", "admin"]
    me = client.get("/me", headers={"Authorization": f"Bearer {raw}"})
    assert me.status_code == 200 and me.json()["username"] == "chatuser"
    listed = client.get("/me/tokens").json()
    assert any(t["id"] == made["id"] and t["last_used_at"] for t in listed)
    assert "token" not in json.dumps(listed).replace('"token_', "")  # never shown again
    client.delete(f"/me/tokens/{made['id']}")
    assert client.get("/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    # A token cannot mint more tokens: that needs a signed-in browser.
    assert client.post("/me/tokens", json={"name": "more"}).status_code == 401


def test_mcp_setup_flow(client, browser, project, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VISIOFIRM_MCP_HOME", str(tmp_path))
    (tmp_path / ".qwen").mkdir()
    (tmp_path / ".hermes").mkdir()
    status = client.get("/agent/mcp").json()
    assert status["enabled"] is False and status["local"] is True
    if not status["installed"]:
        pytest.skip("visiofirm-mcp is not installed in this environment")
    ids = {c["id"] for c in status["clients"]}
    assert {"claude-code", "codex", "grok", "qwen-code", "opencode", "hermes", "claude-desktop"} <= ids
    detected = {c["id"] for c in status["clients"] if c["detected"]}
    assert {"qwen-code", "hermes"} <= detected
    # Off by default: nothing can be connected yet.
    assert (
        client.post("/agent/mcp/clients", json={"clients": ["qwen-code"]}).status_code == 401
    )  # tokens cannot
    assert browser.post("/agent/mcp/clients", json={"clients": ["qwen-code"]}).status_code == 400
    # Switching MCP on, like connecting a client, needs the browser: a token is refused.
    assert client.put("/agent/mcp", json={"enabled": True}).status_code == 401
    assert client.get("/agent/status").json()["mcp_enabled"] is False
    assert browser.put("/agent/mcp", json={"enabled": True}).status_code == 200
    assert client.get("/agent/status").json()["mcp_enabled"] is True
    done = browser.post(
        "/agent/mcp/clients", json={"clients": ["qwen-code", "hermes", "nope"], "project": project}
    ).json()
    by = {r["client"]: r for r in done}
    assert by["qwen-code"]["ok"] and by["hermes"]["ok"] and not by["nope"]["ok"]
    entry = json.loads((tmp_path / ".qwen/settings.json").read_text())["mcpServers"]["visiofirm"]
    token = entry["env"]["VISIOFIRM_API_KEY"]
    assert token.startswith("vfp_") and entry["env"]["VISIOFIRM_PROJECT"] == project
    # The token it wrote works, and is listed as connected.
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    connected = client.get("/agent/mcp").json()["connected"]
    assert {t["client_id"] for t in connected} >= {"mcp:qwen-code", "mcp:hermes"}
    # Reconnecting hands the agent a new token and retires the one it replaced.
    browser.post("/agent/mcp/clients", json={"clients": ["qwen-code"], "project": project})
    old_token = token
    entry = json.loads((tmp_path / ".qwen/settings.json").read_text())["mcpServers"]["visiofirm"]
    token = entry["env"]["VISIOFIRM_API_KEY"]
    assert token != old_token
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    # Disconnect removes the entry and revokes the token.
    gone = client.delete("/agent/mcp/clients/qwen-code").json()
    assert gone["revoked_tokens"] == 1
    assert "visiofirm" not in json.loads((tmp_path / ".qwen/settings.json").read_text())["mcpServers"]
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # Snippets for a remote setup carry a fresh token.
    snippets = browser.post("/agent/mcp/snippets", json={"remote_url": "https://mcp.example/mcp"}).json()
    assert snippets["token"].startswith("vfp_")
    qwen = next(c for c in snippets["clients"] if c["id"] == "qwen-code")
    assert "httpUrl" in qwen["snippet"] and snippets["token"] in qwen["snippet"]
    # Local snippets start the server with uvx, from the configured source, so
    # the machine they are pasted on needs nothing installed beforehand.
    from visiofirm.agent import mcp_setup

    snippets = browser.post("/agent/mcp/snippets", json={}).json()
    claude = next(c for c in snippets["clients"] if c["id"] == "claude-code")
    assert claude["snippet"].endswith(f"-- uvx --from {mcp_setup.DEFAULT_SOURCE} visiofirm-mcp")
    assert snippets["install"].startswith(f"uvx --from {mcp_setup.DEFAULT_SOURCE} visiofirm-mcp")
    monkeypatch.setenv("VISIOFIRM_MCP_SOURCE", "visiofirm-mcp")  # after the PyPI release
    snippets = browser.post("/agent/mcp/snippets", json={}).json()
    claude = next(c for c in snippets["clients"] if c["id"] == "claude-code")
    assert claude["snippet"].endswith("-- uvx visiofirm-mcp")
    assert client.get("/agent/mcp").json()["source"] == "visiofirm-mcp"


def test_only_a_browser_switches_mcp_access(client, browser):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username("chatuser").id, "mcp-ish")
    before = client.get("/agent/status").json()["mcp_enabled"]
    for credential in (client.headers["Authorization"], f"Bearer {raw}"):
        refused = client.put(
            "/agent/mcp", json={"enabled": not before}, headers={"Authorization": credential}
        )
        assert refused.status_code == 401
    assert client.get("/agent/status").json()["mcp_enabled"] is before
    assert browser.put("/agent/mcp", json={"enabled": not before}).json() == {"enabled": not before}
    assert client.get("/agent/status").json()["mcp_enabled"] is (not before)
    browser.put("/agent/mcp", json={"enabled": before})


def test_mcp_setup_refused_from_another_machine(client, browser):
    proxied = {"X-Forwarded-For": "203.0.113.9"}
    browser.put("/agent/mcp", json={"enabled": True})
    assert client.get("/agent/mcp", headers=proxied).json()["local"] is False
    assert (
        browser.post("/agent/mcp/clients", json={"clients": ["qwen-code"]}, headers=proxied).status_code
        == 403
    )
    assert client.post("/agent/mcp/server", headers=proxied).status_code == 403


def test_cloud_models_behind_a_local_gateway_are_not_local():
    from visiofirm.agent.llm import Provider

    def provider(url, model):
        return Provider(name="x", base_url=url, model=model)

    assert provider("http://localhost:11434/v1", "qwen2.5vl:7b").is_local
    assert provider("http://10.0.0.5:8000/v1", "llama").is_local
    assert not provider("http://localhost:11434/v1", "kimi-k2.7-code:cloud").is_local
    assert not provider("http://localhost:11434/v1", "gpt-oss:120b-cloud").is_local
    assert not provider("https://api.openai.com/v1", "gpt-5.2").is_local


def test_turning_mcp_off_pauses_its_tokens_and_on_resumes_them(client, browser):
    """Off stops MCP clients already connected, at once; on again, the same
    tokens work with no reconnecting. Other tokens are never affected."""
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    user_id = get_user_by_username("chatuser").id
    browser.put("/agent/mcp", json={"enabled": True})
    mcp, _ = tokens.create(user_id, "MCP: pasted", client_id="mcp:manual")
    script, _ = tokens.create(user_id, "a script")
    for raw in (mcp, script):
        assert client.get("/agent/tools", headers={"Authorization": f"Bearer {raw}"}).status_code == 200
    browser.put("/agent/mcp", json={"enabled": False})
    paused = client.get("/agent/tools", headers={"Authorization": f"Bearer {mcp}"})
    assert paused.status_code == 403 and "turned off" in paused.json()["detail"]
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {script}"}).status_code == 200
    browser.put("/agent/mcp", json={"enabled": True})
    assert client.get("/agent/tools", headers={"Authorization": f"Bearer {mcp}"}).status_code == 200


def test_a_turn_keeps_the_limits_of_the_token_that_started_it(client, project, llm):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username("chatuser").id, "read only", scopes=["read"])
    reader = {"Authorization": f"Bearer {raw}"}
    provider_id = client.post(
        "/agent/providers", json={"name": "Limits", "base_url": llm.base_url, "model": "fake-vision"}
    ).json()["id"]
    session = client.post(
        "/agent/sessions", json={"project": project, "provider_id": provider_id}, headers=reader
    ).json()
    box = [{"label": "car", "bbox": [1, 1, 9, 9], "confidence": 0.9}]
    llm.script[:] = [
        {"tools": [("write_predictions", {"project": project, "image": "c2.png", "predictions": box})]},
        {"text": "done"},
    ]
    sent = client.post(
        f"/agent/sessions/{session['id']}/messages",
        json={"text": "label c2", "provider_id": provider_id},
        headers=reader,
    )
    assert sent.status_code == 202, sent.text
    _wait_idle(client, session["id"])
    tool = next(m for m in _messages(client, session["id"]) if m["role"] == "tool")
    assert tool["content"]["is_error"], tool
    assert not client.get(f"/projects/{project}/images/c2.png/annotations").json()["predictions"]


def test_endpoints_cannot_point_the_server_at_its_own_network(client, llm):
    from fastapi.testclient import TestClient

    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username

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


def test_mcp_tokens_reach_the_installer_by_environment_not_argv(client, monkeypatch):
    import subprocess

    from visiofirm.agent import mcp_setup
    from visiofirm.models.user import get_user_by_username

    seen: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs["env"]))
        reply = (
            '[{"id": "codex", "name": "Codex"}]' if "clients" in argv else '[{"client": "codex", "ok": true}]'
        )
        return subprocess.CompletedProcess(argv, 0, reply, "")

    monkeypatch.setattr(mcp_setup, "command", lambda: ["visiofirm-mcp"])
    monkeypatch.setattr(mcp_setup.subprocess, "run", fake_run)
    mcp_setup.connect(get_user_by_username("chatuser").id, "http://localhost:8000", ["codex"])
    install_argv, install_env = seen[-1]
    assert "install" in install_argv and "--api-key" not in install_argv
    assert install_env["VISIOFIRM_API_KEY"].startswith("vfp_")
    assert not any(arg.startswith("vfp_") for argv, _ in seen for arg in argv)
