"""Setting up the MCP server (the separate ``visiofirm-mcp`` package) from the web UI.

When someone turns MCP on in their settings, VisioFirm offers to do the rest:

* **Install the server** (``pip install visiofirm-mcp``) into VisioFirm's own
  environment -- an administrator, from the machine VisioFirm runs on.
* **Register it with their agents** -- Claude Code, Codex, Grok Build, Qwen
  Code, opencode, Hermes, Claude Desktop and the rest -- by running
  ``visiofirm-mcp install <client>``, which edits that agent's configuration.
  Each agent gets its own personal access token, so one can be revoked alone.

Both write to the machine VisioFirm runs on, so they are offered only when the
browser is on that same machine (a loopback request, no proxy in between).
Everyone else gets the same snippets to paste, with a fresh token filled in.
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import subprocess
import sys
from importlib.util import find_spec

from fastapi import Request
from pydantic import TypeAdapter

from visiofirm.accounts import tokens
from visiofirm.db import settings as settings_store
from visiofirm.errors import AuthorizationFailed, ValidationFailed
from visiofirm.schemas.agent import McpClientOut, McpConnected, McpDisconnected, McpInstalled

ENABLED = "mcp_enabled"
SOURCE_ENV = "VISIOFIRM_MCP_SOURCE"
PACKAGE = "visiofirm-mcp"
# Where pip and uvx get the server: the releases of this VisioFirm's own version line.
DEFAULT_SOURCE = f"{PACKAGE}~=2.0.0"
TIMEOUT = 300
# What visiofirm-mcp prints where a setup has the key.
KEY_NOT_SHOWN = "<API_KEY>"

_CLIENTS = TypeAdapter(list[McpClientOut])
_CONNECTED = TypeAdapter(list[McpConnected])


def is_local(request: Request) -> bool:
    """The browser runs on this machine: a loopback peer and no proxy headers."""
    if any(h in request.headers for h in ("x-forwarded-for", "x-real-ip", "forwarded")):
        return False
    host = request.client.host if request.client else ""
    if host in ("testclient", "localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def require_local(request: Request) -> None:
    if not is_local(request):
        raise AuthorizationFailed(
            "This changes files on the machine VisioFirm runs on, so it only works from a browser on that machine. "
            "Use the snippets instead."
        )


def enabled(user_id: int) -> bool:
    return bool(settings_store.get("user", user_id, ENABLED, False))


def set_enabled(user_id: int, value: bool) -> None:
    """Off blocks the tokens MCP clients were given, at once; on lets them back in.

    The tokens are kept, so switching MCP back on needs no reconnecting:
    only **Disconnect**, or revoking the token, ends one for good.
    """
    settings_store.put("user", user_id, ENABLED, value)


def require_switched_on(user_id: int, client_id: str | None) -> None:
    """Refuse a token given to an MCP client while its owner has MCP switched off."""
    if (client_id or "").startswith("mcp:") and not enabled(user_id):
        raise AuthorizationFailed("MCP is turned off in your VisioFirm settings", setting=ENABLED)


def _revoke_tokens(user_id: int, client_id: str | None = None, keep: int | None = None) -> int:
    """Revoke the user's live MCP tokens: one client's, or every client's, except
    ``keep``; returns how many."""
    live = [
        token
        for token in tokens.of_user(user_id, "pat")
        if token.revoked_at is None
        and token.id != keep
        and (
            token.client_id == f"mcp:{client_id}" if client_id else (token.client_id or "").startswith("mcp:")
        )
    ]
    for token in live:
        tokens.revoke(token.id)
    return len(live)


def source() -> str:
    """Where ``pip`` gets the server from: PyPI by default, or a path / URL."""
    return os.environ.get(SOURCE_ENV) or str(settings_store.install_get("mcp_source", DEFAULT_SOURCE))


def uvx_argv() -> list[str]:
    """The uvx command that fetches and runs the server: what a snippet for
    another machine should launch, since nothing is installed there yet."""
    origin = source()
    name = origin.split("==")[0].split("@")[0].strip()
    return ["uvx", origin] if name == PACKAGE else ["uvx", "--from", origin, PACKAGE]


def command() -> list[str] | None:
    """How to run ``visiofirm-mcp`` here, or None when it is not installed."""
    beside = os.path.join(os.path.dirname(sys.executable), "visiofirm-mcp")
    if os.path.exists(beside):
        return [beside]
    found = shutil.which("visiofirm-mcp")
    if found:
        return [found]
    if find_spec("visiofirm_mcp") is None:
        return None
    return [sys.executable, "-m", "visiofirm_mcp"]


def _run(
    argv: list[str], timeout: int = TIMEOUT, api_key: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if api_key is not None:
        env["VISIOFIRM_API_KEY"] = api_key  # not in argv, which other local users can read with ps
    # VISIOFIRM_MCP_HOME points the installers at another home directory
    # (tests, or a service account's), for file-based and CLI clients alike.
    if os.environ.get("VISIOFIRM_MCP_HOME"):
        env["HOME"] = os.environ["VISIOFIRM_MCP_HOME"]
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, check=False)


def version() -> str | None:
    found = command()
    if not found:
        return None
    done = _run([*found, "--version"], timeout=30)
    return done.stdout.strip() if done.returncode == 0 else None


def install_server() -> McpInstalled:
    """``pip install`` the server into this environment."""
    done = _run([sys.executable, "-m", "pip", "install", "--upgrade", source()])
    if done.returncode != 0:
        raise ValidationFailed("Installing visiofirm-mcp failed", output=(done.stderr or done.stdout)[-2000:])
    return McpInstalled(installed=True, version=version(), output=done.stdout[-2000:])


def clients(
    base_url: str, token: str = "<YOUR_TOKEN>", project: str | None = None, remote_url: str | None = None
) -> list[McpClientOut]:
    """Every known client, whether it is installed here, and its snippet."""
    found = command()
    if not found:
        return []
    argv = [*found, "clients", "--json", "--url", base_url, "--source", source()]
    if project:
        argv += ["--project", project]
    if remote_url:
        argv += ["--remote-url", remote_url]
    done = _run(argv, timeout=60, api_key=KEY_NOT_SHOWN)
    if done.returncode != 0:
        raise ValidationFailed("visiofirm-mcp could not list clients", output=done.stderr[-1000:])
    try:
        listed = _CLIENTS.validate_json(done.stdout)
    except ValueError as exc:
        raise ValidationFailed("visiofirm-mcp listed its clients in another form", output=str(exc)) from exc
    return [
        client.model_copy(update={"snippet": client.snippet and client.snippet.replace(KEY_NOT_SHOWN, token)})
        for client in listed
    ]


def connect(
    user_id: int, base_url: str, client_ids: list[str], project: str | None = None
) -> list[McpConnected]:
    """Register the server with each client, each with its own token."""
    found = command()
    if not found:
        raise ValidationFailed("Install visiofirm-mcp first")
    names = {client.id: client.name for client in clients(base_url)}
    options = ["--json", "--url", base_url, *(["--project", project] if project else [])]
    return [
        _connect(user_id, client_id, names[client_id], [*found, "install", client_id, *options])
        if client_id in names
        else McpConnected(client=client_id, ok=False, message="unknown client")
        for client_id in client_ids
    ]


def _connect(user_id: int, client_id: str, name: str, argv: list[str]) -> McpConnected:
    raw, token = tokens.create(user_id, f"MCP: {name}", client_id=f"mcp:{client_id}")
    done = _run(argv, api_key=raw)
    try:
        outcome = _CONNECTED.validate_json(done.stdout)[0]
    except (ValueError, IndexError):
        outcome = McpConnected(client=client_id, ok=False, message=(done.stderr or done.stdout)[-500:])
    if outcome.ok:
        # The agent now holds the new token: a reconnect must not leave the
        # one it replaced still working.
        _revoke_tokens(user_id, client_id, keep=token.id)
    else:
        tokens.revoke(token.id)
    return outcome.model_copy(update={"token_id": token.id})


def disconnect(user_id: int, client_id: str) -> McpDisconnected:
    """Remove the server from a client and revoke the tokens it was given."""
    found = command()
    message = "visiofirm-mcp is not installed"
    if found:
        done = _run([*found, "uninstall", client_id])
        message = (done.stdout or done.stderr).strip()[-500:]
    revoked = _revoke_tokens(user_id, client_id)
    return McpDisconnected(client=client_id, message=message, revoked_tokens=revoked)
