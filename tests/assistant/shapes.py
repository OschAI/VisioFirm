"""What a tool's answer is made of, without its values, and the recorder of a walk through every tool."""

from __future__ import annotations

from dataclasses import dataclass, field

from tests.assistant.people import Json, Person

# What these hold depends on how far a job is, on the machine, or on what other tests left on the install.
OPEN = set(
    "started_at eta_s progress detail result counts device jobs weights agents attention recent series".split()
)
OF_THE_INSTALL = ("admin_", "list_incidents")  # whose tools list what every other test made too


def shape(value: object) -> object:
    """Its keys and the kinds of its values: the lists that hold several kinds name each once."""
    if isinstance(value, dict):
        return {key: "?" if key in OPEN else shape(held) for key, held in value.items()}
    if isinstance(value, list):
        kinds: list[object] = []
        for held in map(shape, value):
            if held not in kinds:
                kinds.append(held)
        return kinds
    return "null" if value is None else type(value).__name__


def answer_shape(answer: dict) -> Json:
    """Of a whole answer, as an MCP client gets it."""
    parts = [part["type"] if part["type"] == "text" else part["mimeType"] for part in answer["content"]]
    return {"content": parts, "structuredContent": shape(answer["structuredContent"])}


def _first_only(value: object) -> object:
    """Without the kinds of the values, and of a list the first alone."""
    if isinstance(value, dict):
        return {key: _first_only(held) for key, held in value.items()}
    return [_first_only(value[0])] if isinstance(value, list) and value else "?"


@dataclass
class Recorder:
    """Calls tools as people do, and keeps the shape of each answer."""

    destructive: set[str]
    shapes: dict[str, Json] = field(default_factory=dict)

    def __call__(self, who: Person, tool: str, _case: str = "", /, **arguments: object) -> dict:
        """The answer of a tool; one that asks first is asked for its dry run, then told to go on."""
        name = f"{tool}: {_case}" if _case else tool
        if tool in self.destructive:
            self._keep(f"{name} (dry run)", who.answer(tool, **arguments))
            arguments["confirm"] = True
        return self._keep(name, who.answer(tool, **arguments))

    def _keep(self, name: str, answer: dict) -> dict:
        assert not answer["isError"], (name, answer["content"])
        assert name not in self.shapes, f"{name} is recorded already: give the call a case"
        found = answer_shape(answer)
        if name.startswith(OF_THE_INSTALL):
            found["structuredContent"] = _first_only(found["structuredContent"])
        self.shapes[name] = found
        return answer["structuredContent"]
