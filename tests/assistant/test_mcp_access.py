"""The switches of the assistant and of MCP, the tokens they give, and the MCP setup."""

from __future__ import annotations

import json
import shlex
import subprocess

import pytest


def test_agents_switch_hides_everything(client, llm, user_id):
    from visiofirm.accounts.administrators import set_admins

    set_admins([user_id])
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


def test_access_tokens(client, user_id, username):
    from visiofirm.accounts import tokens

    raw, token = tokens.create(user_id, "ci", expires_in_days=1)
    made = token.public().model_dump()
    assert raw.startswith("vfp_") and made["scopes"] == ["read", "write", "review", "admin"]
    me = client.get("/me", headers={"Authorization": f"Bearer {raw}"})
    assert me.status_code == 200 and me.json()["username"] == username
    listed = client.get("/me/tokens").json()
    assert any(t["id"] == made["id"] and t["last_used_at"] for t in listed)
    assert "token" not in json.dumps(listed).replace('"token_', "")  # never shown again
    client.delete(f"/me/tokens/{made['id']}")
    assert client.get("/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    # A token cannot mint more tokens: that needs a signed-in browser.
    assert client.post("/me/tokens", json={"name": "more"}).status_code == 401


@pytest.fixture
def agents_home(client, tmp_path, monkeypatch):
    """A home folder with two agents in it, for the installed visiofirm-mcp to set up."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VISIOFIRM_MCP_HOME", str(tmp_path))
    (tmp_path / ".qwen").mkdir()
    (tmp_path / ".hermes").mkdir()
    if not client.get("/agent/mcp").json()["installed"]:
        pytest.skip("visiofirm-mcp is not installed in this environment")
    return tmp_path


def _status_with(client, token: str) -> int:
    return client.get("/agent/tools", headers={"Authorization": f"Bearer {token}"}).status_code


def _qwen_servers(home) -> dict:
    return json.loads((home / ".qwen/settings.json").read_text())["mcpServers"]


def test_mcp_is_off_until_a_browser_turns_it_on(client, browser, agents_home):
    status = client.get("/agent/mcp").json()
    assert status["enabled"] is False and status["local"] is True
    ids = {c["id"] for c in status["clients"]}
    assert {"claude-code", "codex", "grok", "qwen-code", "opencode", "hermes", "claude-desktop"} <= ids
    detected = {c["id"] for c in status["clients"] if c["detected"]}
    assert {"qwen-code", "hermes"} <= detected
    asked = {"json": {"clients": ["qwen-code"]}}
    assert client.post("/agent/mcp/clients", **asked).status_code == 401  # tokens cannot
    assert browser.post("/agent/mcp/clients", **asked).status_code == 400
    # Switching MCP on, like connecting a client, needs the browser: a token is refused.
    assert client.put("/agent/mcp", json={"enabled": True}).status_code == 401
    assert client.get("/agent/status").json()["mcp_enabled"] is False
    assert browser.put("/agent/mcp", json={"enabled": True}).status_code == 200
    assert client.get("/agent/status").json()["mcp_enabled"] is True


def test_an_agent_is_connected_with_a_token_of_its_own(client, browser, project, agents_home):
    browser.put("/agent/mcp", json={"enabled": True})
    asked = {"clients": ["qwen-code", "hermes", "nope"], "project": project}
    by = {r["client"]: r for r in browser.post("/agent/mcp/clients", json=asked).json()}
    assert by["qwen-code"]["ok"] and by["hermes"]["ok"] and not by["nope"]["ok"]
    env = _qwen_servers(agents_home)["visiofirm"]["env"]
    first = env["VISIOFIRM_API_KEY"]
    assert first.startswith("vfp_") and env["VISIOFIRM_PROJECT"] == project
    # The token it wrote works, and is listed as connected.
    assert _status_with(client, first) == 200
    connected = client.get("/agent/mcp").json()["connected"]
    assert {t["client_id"] for t in connected} >= {"mcp:qwen-code", "mcp:hermes"}
    # Reconnecting hands the agent a new token and retires the one it replaced.
    browser.post("/agent/mcp/clients", json={"clients": ["qwen-code"], "project": project})
    second = _qwen_servers(agents_home)["visiofirm"]["env"]["VISIOFIRM_API_KEY"]
    assert second != first
    assert _status_with(client, first) == 401 and _status_with(client, second) == 200
    # Disconnect removes the entry and revokes the token.
    assert client.delete("/agent/mcp/clients/qwen-code").json()["revoked_tokens"] == 1
    assert "visiofirm" not in _qwen_servers(agents_home)
    assert _status_with(client, second) == 401


def test_snippets_carry_a_new_token_and_start_the_server_with_uvx(client, browser, agents_home, monkeypatch):
    from visiofirm.agent import mcp_setup

    browser.put("/agent/mcp", json={"enabled": True})
    snippets = browser.post("/agent/mcp/snippets", json={"remote_url": "https://mcp.example/mcp"}).json()
    assert snippets["token"].startswith("vfp_")
    qwen = next(c for c in snippets["clients"] if c["id"] == "qwen-code")
    assert "httpUrl" in qwen["snippet"] and snippets["token"] in qwen["snippet"]
    fetched = f"uvx --from {shlex.quote(mcp_setup.DEFAULT_SOURCE)} visiofirm-mcp"
    # From the configured source, so the machine they are pasted on needs nothing installed beforehand.
    snippets = browser.post("/agent/mcp/snippets", json={}).json()
    claude = next(c for c in snippets["clients"] if c["id"] == "claude-code")
    assert claude["snippet"].endswith(f"-- {fetched}")
    assert snippets["install"].startswith(fetched)
    monkeypatch.setenv("VISIOFIRM_MCP_SOURCE", "visiofirm-mcp")
    snippets = browser.post("/agent/mcp/snippets", json={}).json()
    claude = next(c for c in snippets["clients"] if c["id"] == "claude-code")
    assert claude["snippet"].endswith("-- uvx visiofirm-mcp")
    assert client.get("/agent/mcp").json()["source"] == "visiofirm-mcp"


def test_the_token_is_filled_in_here_and_not_given_to_the_other_program(monkeypatch):
    from visiofirm.agent import mcp_setup

    given = []

    def listed(argv, timeout, api_key):
        given.append(api_key)
        client = {"id": "a", "name": "A", "kind": "terminal", "detected": True, "snippet": "KEY='<API_KEY>'"}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps([client]))

    monkeypatch.setattr(mcp_setup, "command", lambda: ["visiofirm-mcp"])
    monkeypatch.setattr(mcp_setup, "_run", listed)
    (client,) = mcp_setup.clients("http://localhost:8000", "vfp_new")
    assert client.snippet == "KEY='vfp_new'" and given == ["<API_KEY>"]


def test_snippets_without_the_server_installed_are_of_any_client(browser, monkeypatch):
    from visiofirm.agent import mcp_setup

    monkeypatch.setattr(mcp_setup, "command", lambda: None)
    browser.put("/agent/mcp", json={"enabled": True})
    answer = browser.post("/agent/mcp/snippets", json={}).json()
    (any_client,) = answer["clients"]
    server = json.loads(any_client["snippet"])["mcpServers"]["visiofirm"]
    assert any_client["id"] == "any" and server["env"]["VISIOFIRM_API_KEY"] == answer["token"]


def test_only_a_browser_switches_mcp_access(client, browser, user_id):
    from visiofirm.accounts import tokens

    raw, _ = tokens.create(user_id, "mcp-ish")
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


def test_turning_mcp_off_pauses_its_tokens_and_on_resumes_them(client, browser, user_id):
    """Off stops MCP clients already connected, at once; on again, the same
    tokens work with no reconnecting. Other tokens are never affected."""
    from visiofirm.accounts import tokens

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


def test_mcp_tokens_reach_the_installer_by_environment_not_argv(client, monkeypatch, user_id):
    import subprocess

    from visiofirm.agent import mcp_setup

    seen: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs["env"]))
        reply = (
            '[{"id": "codex", "name": "Codex", "kind": "terminal", "detected": true}]'
            if "clients" in argv
            else '[{"client": "codex", "ok": true, "message": "added"}]'
        )
        return subprocess.CompletedProcess(argv, 0, reply, "")

    monkeypatch.setattr(mcp_setup, "command", lambda: ["visiofirm-mcp"])
    monkeypatch.setattr(mcp_setup.subprocess, "run", fake_run)
    mcp_setup.connect(user_id, "http://localhost:8000", ["codex"])
    install_argv, install_env = seen[-1]
    assert "install" in install_argv and "--api-key" not in install_argv
    assert install_env["VISIOFIRM_API_KEY"].startswith("vfp_")
    assert not any(arg.startswith("vfp_") for argv, _ in seen for arg in argv)
