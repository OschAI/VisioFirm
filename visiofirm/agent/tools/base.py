"""What a tool is: its context, its result, and how the catalogue describes it."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from visiofirm.accounts.access import open_project
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.errors import ValidationFailed
from visiofirm.plugins import ProjectAction

if TYPE_CHECKING:
    from visiofirm.accounts.user import User
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.jobs import JobBackend

# Tool arguments and schemas: JSON objects, as a model or an MCP client sends them.
JSON = dict[str, object]


@dataclass(slots=True)
class ToolResult:
    text: str = ""
    data: object = None  # anything json.dumps renders, with str() for the rest
    images: list[tuple[bytes, str]] = field(default_factory=list)
    is_error: bool = False

    def as_text(self) -> str:
        """What a model reads: the text, or else the data as JSON."""
        if self.text or self.data is None:
            return self.text
        return json.dumps(self.data, default=str)

    def encoded_images(self) -> list[str]:
        return [base64.b64encode(data).decode() for data, _ in self.images]

    def as_payload(self) -> JSON:
        text = self.as_text()
        content: list[JSON] = [{"type": "text", "text": text}] if text else []
        for (_, mime), encoded in zip(self.images, self.encoded_images(), strict=True):
            content.append({"type": "image", "data": encoded, "mimeType": mime})
        return {"content": content, "isError": self.is_error, "structuredContent": self.data}


@dataclass(slots=True)
class ToolContext:
    """What a tool call runs with: the caller, and where to submit jobs."""

    user: User
    jobs: JobBackend | None = None
    default_project: str | None = None
    session_id: str | None = None

    def project(
        self,
        args: Mapping[str, object],
        *,
        write: bool = False,
        action: ProjectAction | None = None,
        annotates: bool = True,
    ) -> ProjectRepository:
        from visiofirm.agent.switch import require_enabled
        from visiofirm.db.organisations import get_organisation_store

        name = args.get("project") or self.default_project
        if not name:
            raise ValidationFailed("Say which project (the 'project' argument)")
        repo = open_project(str(name), self.user, write=write, action=action, annotates=annotates)
        record = get_organisation_store().project_record(repo.folder)
        require_enabled(record.org_id if record else None)
        # A 'task' argument narrows every tool to that task's classes and annotations.
        return repo.for_task(str(args["task"])) if args.get("task") else repo

    def require_jobs(self) -> JobBackend:
        if self.jobs is None:
            raise ValidationFailed("No job runner available here")
        return self.jobs


_PROPERTIES = TypeAdapter[dict[str, Mapping[str, object]]](dict[str, Mapping[str, object]])
_CONFIRM = {
    "type": "boolean",
    "description": "Must be true to actually do it; otherwise a dry run is returned.",
}

Handler = Callable[[ToolContext, Arguments], ToolResult]


@dataclass(slots=True)
class Tool:
    name: str
    description: str
    parameters: JSON
    handler: Handler
    # "write" tools need the editor role; a "read" one stores at most what a call asks it to keep.
    scope: str = "read"
    # Deletes or replaces: a call without ``confirm: true`` is a dry run, and a person is always asked.
    destructive: bool = False
    feature: str | None = None
    # For a tool that changes something only when told ``confirm: true`` that it may delete or replace: says what
    # such a call would do. Left out by a destructive one, whose handler does so itself without the ``confirm``.
    preview: Handler | None = None
    # Install administration: listed and run only for a caller require_admin accepts.
    admin: bool = False
    # Earlier names that still call it; only ``name`` is listed.
    aliases: tuple[str, ...] = ()
    # Of any other that stores something: whether the chat runs it without asking. True only for one that adds or
    # books, or whose changes undo_my_session brings back; False, or left out by a writing tool, has a person asked.
    unasked: bool | None = None
    # The argument that, when true, makes a call store nothing.
    only_looks: str | None = None
    # The argument with which a call that runs unasked otherwise replaces what others stored, and is asked about.
    overwrites_with: str | None = None
    # The argument without which a "read" tool that can store something stores nothing.
    keeps_with: str | None = None

    def properties(self) -> dict[str, Mapping[str, object]]:
        """Each argument it takes, as a JSON schema."""
        declared = _PROPERTIES.validate_python(self.parameters.get("properties", {}))
        return declared | {"confirm": _CONFIRM} if self.destructive else declared

    def needs_a_person(self, args: Mapping[str, object]) -> bool:
        """Whether someone has to agree to this call: it takes away or overwrites what no undo
        brings back, or changes what holds for the whole project."""
        if self.destructive:
            return True
        if self.only_looks is not None and args.get(self.only_looks) is True:
            return False
        if self.unasked is None:
            return self.scope == "write" or ("confirm" in self.properties() and args.get("confirm") is True)
        return not self.unasked or (self.overwrites_with is not None and bool(args.get(self.overwrites_with)))

    def stores(self, args: Mapping[str, object]) -> bool:
        """Whether such a call changes what is stored, unless it fails: it does more than read, look or say
        what it would do."""
        if self.destructive and args.get("confirm") is not True:
            return False
        if self.only_looks is not None and args.get(self.only_looks) is True:
            return False
        if self.keeps_with is not None:
            return bool(args.get(self.keeps_with))
        return self.scope == "write" or self.unasked is not None

    def schema(self) -> JSON:
        declared: JSON = json.loads(json.dumps(self.parameters))
        return declared | {"properties": self.properties()} if self.destructive else declared

    def describe(self) -> JSON:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema(),
            "scope": self.scope,
            "destructive": self.destructive,
            "asks_first": self.needs_a_person({}),
            "feature": self.feature,
            "admin": self.admin,
        }
