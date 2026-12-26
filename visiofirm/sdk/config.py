"""Where a script finds its server and token, so headless code needs neither in it.

``VISIOFIRM_URL`` and ``VISIOFIRM_API_KEY`` first (the names ``visiofirm-mcp``
reads too), then what ``visiofirm login`` stored for that server.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Annotated, NoReturn

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DEFAULT_URL = "http://localhost:8000"


class ServerLogin(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    token: Annotated[str, StringConstraints(strip_whitespace=True)] = Field(repr=False)
    # Set when `login` made the token, so `logout` revokes it; a token passed
    # with --token is the user's to keep.
    token_id: int | None = None
    username: str | None = None

    def __reduce__(self) -> NoReturn:
        raise TypeError("A stored sign-in holds a token and cannot be pickled")


class Credentials(BaseModel):
    """``~/.config/visiofirm/credentials.json``: one access token per server, and the default server."""

    # The file holds tokens, and an error about it may be logged.
    model_config = ConfigDict(hide_input_in_errors=True)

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
        return cls.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else cls()

    def save(self) -> None:
        path = self.path().resolve()  # a link to it stays one
        path.parent.mkdir(parents=True, exist_ok=True)
        # Made new and for its owner alone, so no one else has it open or can read it at any moment.
        handle, made = tempfile.mkstemp(dir=path.parent, prefix=path.name)
        try:
            with open(handle, "w", encoding="utf-8") as tmp:
                tmp.write(self.model_dump_json(indent=2))
            Path(made).replace(path)
        finally:
            Path(made).unlink(missing_ok=True)  # already in its place when all went well


def normalise(url: str) -> str:
    url = url.strip().rstrip("/")
    return url if url.startswith(("http://", "https://")) else "http://" + url


def from_environment() -> tuple[str, str | None]:
    """The server URL and token a script should use, from the environment or the CLI's sign-in."""
    stored = Credentials.load()
    url = normalise(os.environ.get("VISIOFIRM_URL") or stored.default or DEFAULT_URL)
    login = stored.servers.get(url)
    token = (
        os.environ.get("VISIOFIRM_API_KEY", "").strip()
        or os.environ.get("VISIOFIRM_TOKEN", "").strip()
        or (login.token if login else None)
    )
    return url, token
