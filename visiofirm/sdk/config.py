"""Where a script finds its server and token, so headless code needs neither in it.

``VISIOFIRM_URL`` and ``VISIOFIRM_API_KEY`` first (the names ``visiofirm-mcp``
reads too), then what ``visiofirm login`` stored for that server.
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_URL = "http://localhost:8000"


class ServerLogin(BaseModel):
    token: str
    # Set when `login` made the token, so `logout` revokes it; a token passed
    # with --token is the user's to keep.
    token_id: int | None = None
    username: str | None = None


class Credentials(BaseModel):
    """``~/.config/visiofirm/credentials.json``: one access token per server, and the default server."""

    default: str | None = None
    servers: dict[str, ServerLogin] = Field(default_factory=dict)

    @classmethod
    def path(cls) -> Path:
        override = os.environ.get("VISIOFIRM_CREDENTIALS")
        if override:
            return Path(override)
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return base / "visiofirm" / "credentials.json"

    @classmethod
    def load(cls) -> Credentials:
        path = cls.path()
        return cls.model_validate_json(path.read_text()) if path.exists() else cls()

    def save(self) -> None:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.model_dump_json(indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(path)


def normalise(url: str) -> str:
    url = url.strip().rstrip("/")
    return url if url.startswith(("http://", "https://")) else "http://" + url


def from_environment() -> tuple[str, str | None]:
    """The server URL and token a script should use, from the environment or the CLI's sign-in."""
    stored = Credentials.load()
    url = normalise(os.environ.get("VISIOFIRM_URL") or stored.default or DEFAULT_URL)
    login = stored.servers.get(url)
    token = (
        os.environ.get("VISIOFIRM_API_KEY")
        or os.environ.get("VISIOFIRM_TOKEN")
        or (login.token if login else None)
    )
    return url, token
