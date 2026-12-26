"""What an OpenAI-compatible endpoint is sent, and what is read of its answer."""

from __future__ import annotations

import json
from typing import Annotated, Literal, NotRequired

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from typing_extensions import TypedDict

from visiofirm.core.fields import readable_text


class FunctionCall(TypedDict):
    name: str
    arguments: str  # a JSON object, as text


class ToolCall(TypedDict):
    id: str
    type: Literal["function"]
    function: FunctionCall


class TextPart(TypedDict):
    type: Literal["text"]
    text: str


class ImageAddress(TypedDict):
    url: str


class ImagePart(TypedDict):
    type: Literal["image_url"]
    image_url: ImageAddress


class ChatMessage(TypedDict):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[TextPart | ImagePart]
    tool_calls: NotRequired[list[ToolCall]]
    tool_call_id: NotRequired[str]


class FunctionOffered(TypedDict):
    name: str
    description: str
    parameters: dict[str, object]  # a JSON schema


class ToolOffered(TypedDict):
    type: Literal["function"]
    function: FunctionOffered


class ChatRequest(TypedDict):
    model: str
    messages: list[ChatMessage]
    tools: NotRequired[list[ToolOffered]]
    tool_choice: NotRequired[Literal["auto"]]


class _Read(BaseModel):
    """Endpoints differ in what else they send, and in what they leave out, send as null or in a form of their own.

    Only what a turn cannot go on without refuses an answer: that there is a message.
    """

    model_config = ConfigDict(extra="ignore")


def _text(given: object) -> str | None:
    """Text as it can be stored; a number is read as text, and any other thing as none."""
    if isinstance(given, (int, float)) and not isinstance(given, bool):
        return str(given)
    return readable_text(given) if isinstance(given, str) else None


def _content(given: object) -> str | None:
    """What was said, which some endpoints send in parts."""
    if isinstance(given, dict):
        return _text(given.get("text"))
    if isinstance(given, list):
        return "".join(_content(part) or "" for part in given)
    return _text(given)


def _count(given: object) -> int:
    """A number of tokens; 0 for what is none, or more than the database counts to."""
    if isinstance(given, bool) or not isinstance(given, (int, float, str)):
        return 0
    try:
        found = float(given)
    except (ValueError, OverflowError):
        return 0
    return int(found) if 0 <= found < 2**31 else 0


def _object(given: object) -> object:
    return given if isinstance(given, dict) else {}


def _objects(given: object) -> object:
    return [_object(item) for item in given] if isinstance(given, list) else []


def _first(given: object) -> object:
    return given[:1] if isinstance(given, list) else given


_Text = Annotated[str | None, BeforeValidator(_text)]
_Count = Annotated[int, BeforeValidator(_count)]


class CalledFunction(_Read):
    name: _Text = None
    arguments: object = None  # JSON as text by the specification; some send the object itself


class Called(_Read):
    id: _Text = None
    function: Annotated[CalledFunction, BeforeValidator(_object)] = Field(default_factory=CalledFunction)


class Reply(_Read):
    content: Annotated[str | None, BeforeValidator(_content)] = None
    tool_calls: Annotated[list[Called], BeforeValidator(_objects)] = Field(default_factory=list)


def _reason(given: object) -> str:
    return "" if given is None else str(given).strip().lower()


# What endpoints say of an answer that ended by itself: OpenAI and those like it, Anthropic, Cohere, and
# text-generation-inference.
_WHOLE = frozenset(
    {"stop", "tool_calls", "function_call"}
    | {"end_turn", "tool_use", "stop_sequence"}
    | {"complete", "tool_call"}
    | {"eos", "eos_token"}
)


class Choice(_Read):
    message: Reply
    finish_reason: Annotated[str, BeforeValidator(_reason)] = ""

    @property
    def is_cut(self) -> bool:
        """By the endpoint's own word something may be missing: it gives a reason, and none known as an end."""
        return bool(self.finish_reason) and not self.is_whole

    @property
    def is_whole(self) -> bool:
        """By the endpoint's own word nothing is; some give no reason."""
        return self.finish_reason in _WHOLE


class TokensUsed(_Read):
    prompt_tokens: _Count = 0
    completion_tokens: _Count = 0


class ChatAnswer(_Read):
    choices: Annotated[list[Choice], BeforeValidator(_first), Field(min_length=1)]
    usage: Annotated[TokensUsed, BeforeValidator(_object)] = Field(default_factory=TokensUsed)


class Model(_Read):
    id: _Text = None


class ModelList(_Read):
    data: Annotated[list[Model], BeforeValidator(_objects)] = Field(default_factory=list)


def read_json(content: bytes) -> object:
    """An endpoint's JSON. Raises ValueError for what is none; numbers and text are looked at where they are read."""
    try:
        found: object = json.loads(content.decode("utf-8-sig", errors="replace"))
    except RecursionError:
        raise ValueError("nested too deeply") from None
    return found
