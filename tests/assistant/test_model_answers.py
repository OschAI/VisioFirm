"""What a language model answers is read for what a turn needs; nothing else in it stops the conversation."""

from __future__ import annotations

import errno
import json

import pytest

from tests.assistant.chatting import messages, say, wait_idle
from visiofirm.agent.chat import turn


def _answer(message: dict, **more: object) -> dict:
    return {"body": {"choices": [{"message": message}], **more}}


WHOLE = "tool_calls"  # the provider's word for a message that ends with its calls


def _called(arguments: object, name: str = "get_project", finish_reason: object = WHOLE) -> dict:
    message = {"tool_calls": [{"id": "a", "function": {"name": name, "arguments": arguments}}]}
    return {"body": {"choices": [{"message": message, "finish_reason": finish_reason}]}}


@pytest.mark.parametrize(
    "usage",
    [None, [], "12", 7, {}, {"prompt_tokens": 1.5, "completion_tokens": "3"}, {"prompt_tokens": [1]}]
    + [{"prompt_tokens": -4}, {"prompt_tokens": float("inf"), "completion_tokens": 10**30}],
    ids=repr,
)
def test_usage_of_any_shape_is_no_reason_to_lose_an_answer(client, project, llm, provider_id, usage):
    session_id, said = say(client, llm, provider_id, project, _answer({"content": "Hello."}, usage=usage))
    assert said[-1]["content"]["text"] == "Hello."
    assert client.get(f"/agent/sessions/{session_id}").json()["prompt_tokens"] in (0, 1)


@pytest.mark.parametrize(
    ("message", "text"),
    [
        ({"content": "Hello.", "tool_calls": {}}, "Hello."),
        ({"content": "Hello.", "tool_calls": None}, "Hello."),
        ({"content": "Hello.", "tool_calls": "none"}, "Hello."),
        ({"content": [{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo."}]}, "Hello."),
        ({"content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "Hello."}]}, "Hello."),
        ({"content": ["Hello."]}, "Hello."),
        ({"content": {"type": "text", "text": "Hello."}}, "Hello."),
        ({"content": "a\ud800b\0c"}, "abc"),
        ({"content": True}, ""),
        ({"role": 5, "refusal": {}}, ""),
    ],
    ids=repr,
)
def test_what_was_said_is_shown(client, project, llm, provider_id, message, text):
    _, said = say(client, llm, provider_id, project, _answer(message))
    assert said[-1]["role"] == "assistant" and said[-1]["content"]["text"] == text


@pytest.mark.parametrize("call", [None, {}, {"function": None}, {"id": 4, "function": {"name": 5}}], ids=repr)
def test_a_call_without_its_parts_is_an_unknown_tool(client, project, llm, provider_id, call):
    answers = _answer({"tool_calls": [call]}), {"text": "Sorry."}
    _, said = say(client, llm, provider_id, project, *answers)
    assert said[2]["role"] == "tool" and "Unknown tool" in said[2]["content"]["text"]
    assert said[-1]["content"]["text"] == "Sorry."


@pytest.mark.parametrize("data", [None, {}, "none", [None, {}, {"id": None}]], ids=repr)
def test_a_list_of_models_that_names_none_is_empty(client, provider_id, monkeypatch, data):
    import httpx

    from visiofirm.agent import llm as endpoint

    listed = httpx.Response(200, json={"data": data}, request=httpx.Request("GET", "http://model.test"))
    monkeypatch.setattr(endpoint, "_request", lambda *args, **how: listed)
    assert client.get(f"/agent/providers/{provider_id}/models").json() == []


def test_a_model_that_does_not_answer_is_said_so_with_the_reason(client, project, provider_id, monkeypatch):
    import httpx

    from visiofirm.agent import llm as endpoint

    for failure, told in (
        (httpx.ReadTimeout("timed out"), "did not answer within 180 seconds"),
        (httpx.ConnectError("Connection refused"), "Connection refused"),
    ):

        def fail(*args: object, failure: Exception = failure, **how: object) -> None:
            raise failure

        monkeypatch.setattr(endpoint, "_request", fail)
        session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
        client.post(f"/agent/sessions/{session_id}/messages", json={"text": "x", "provider_id": provider_id})
        wait_idle(client, session_id)
        assert told in messages(client, session_id)[-1]["content"]["text"]


BROKEN = [
    '{"project":"Res',
    "[1, 2]",
    '"c0.png"',
    "nonsense",
    ["c0.png"],
    3,
    '{"project": "a\\ud800b"}',
    '{"a\\u0000b": 1}',
    {"limit": float("nan")},
    "[" * 20000,
    '{"a":' * 200 + "1" + "}" * 200,
]


@pytest.mark.parametrize("arguments", BROKEN, ids=lambda given: str(given)[:20])
@pytest.mark.parametrize("tool", ["get_project", "discard_predictions"])
def test_arguments_that_cannot_be_read_run_nothing(
    client, project, llm, provider_id, monkeypatch, arguments, tool
):
    """With none at all, a tool would do to the whole project what was asked for a part of it."""
    ran: list[str] = []
    monkeypatch.setattr(turn.tools, "call", lambda ctx, name, *args, **how: ran.append(name))
    session_id, said = say(client, llm, provider_id, project, _called(arguments, tool), {"text": "Sorry."})
    assert not ran
    assert [m["role"] for m in said] == ["user", "assistant", "tool", "assistant"]  # nobody was asked either
    assert said[2]["content"]["is_error"] and "not a JSON object" in said[2]["content"]["text"]
    json.dumps(llm.requests[-1]).encode()


@pytest.mark.parametrize("arguments", ["", "  ", None, {}, "{}"], ids=repr)
def test_a_call_without_arguments_runs(client, project, llm, provider_id, arguments):
    _, said = say(client, llm, provider_id, project, _called(arguments), {"text": "Done."})
    assert not said[2]["content"]["is_error"], said[2]


@pytest.mark.parametrize(
    ("arguments", "finish_reason"),
    [
        *(("", cut) for cut in ("length", "max_tokens", "MAX_TOKENS", "content_filter")),
        ("{}", "length"),  # the model may have been about to say more, in another call too
        ('{"image": "c0.png"}', "length"),
        *((nothing, None) for nothing in ("", "  ", None)),  # nor does it say that this is all
        ("", "error"),
        *(
            ("{}", other)
            for other in ("abort", "error", "network_error", "insufficient_system_resource", "safety", "new")
        ),
        ("{}", {"odd": 1}),
        ("", {"odd": 1}),
    ],
    ids=repr,
)
def test_an_answer_that_was_cut_runs_nothing(
    client, project, llm, provider_id, monkeypatch, arguments, finish_reason
):
    ran: list[str] = []
    monkeypatch.setattr(turn.tools, "call", lambda ctx, name, *args, **how: ran.append(name))
    cut = _called(arguments, "detect", finish_reason)
    _, said = say(client, llm, provider_id, project, cut, {"text": "Sorry."})
    assert not ran and said[2]["content"]["is_error"] and "cut off" in said[2]["content"]["text"]
    assert said[-1]["content"]["text"] == "Sorry."


@pytest.mark.parametrize(
    "finish_reason",
    [
        "tool_calls",
        "stop",
        "function_call",
        "STOP",
        "tool_use",
        "COMPLETE",
        "TOOL_CALL",
        "eos_token",
        "",
        None,
    ],
)
def test_an_object_without_arguments_is_whole(client, project, llm, provider_id, finish_reason):
    """Some endpoints leave the reason out; the closing brace says that nothing is missing."""
    _, said = say(client, llm, provider_id, project, _called("{}", "get_project", finish_reason))
    assert not said[2]["content"]["is_error"], said[2]


def test_what_is_stored_is_clean(client, project, llm, provider_id, monkeypatch):
    """Not only what is read again: other programs read the table too."""
    from sqlalchemy import select

    from visiofirm.agent.tools import ToolResult
    from visiofirm.db.engine import connection
    from visiofirm.db.tables import agent_message

    monkeypatch.setattr(turn.tools, "call", lambda *args, **how: ToolResult(text="a\ud800b\0c"))
    session_id, _ = say(client, llm, provider_id, project, _called({}), {"text": "Done."})
    with connection() as conn:
        rows = conn.scalars(select(agent_message.c.content).where(agent_message.c.session_id == session_id))
        stored = [json.loads(row) for row in rows]
    assert "abc" in [message.get("text") for message in stored]


def test_what_a_tool_answers_can_be_read_again(client, project, llm, provider_id, monkeypatch):
    from visiofirm.agent.tools import ToolResult

    odd = ToolResult(text="a\ud800b\0c", data=None)
    monkeypatch.setattr(turn.tools, "call", lambda *args, **how: odd)
    _, said = say(client, llm, provider_id, project, _called({}), {"text": "Done."})
    assert said[2]["content"]["text"] == "abc"


def test_a_conversation_stored_before_opens_again(client, project, llm, provider_id):
    from sqlalchemy import insert

    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import agent_message

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    call = {"id": "a", "name": "get_project", "arguments": {"pro\ud800ject": "a\ud800b", "k": float("nan")}}
    reply = {"tool_call_id": "a", "name": "get_project", "text": "x\0y"}
    rows = [("user", {"text": "hi"}), ("assistant", {"text": "", "tool_calls": [call]}), ("tool", reply)]
    with transaction() as conn:
        for seq, (role, content) in enumerate(rows, 1):
            conn.execute(
                insert(agent_message).values(
                    session_id=session_id, seq=seq, role=role, content=json.dumps(content)
                )
            )
    found = client.get(f"/agent/sessions/{session_id}/messages")
    assert found.status_code == 200, found.text
    stored = found.json()["messages"]
    assert stored[1]["content"]["tool_calls"][0]["arguments"] == {"project": "ab", "k": None}
    assert stored[2]["content"]["text"] == "xy"
    llm.script[:] = [{"text": "Here."}]
    body = {"text": "go on", "provider_id": provider_id}
    assert client.post(f"/agent/sessions/{session_id}/messages", json=body).status_code == 202
    wait_idle(client, session_id)
    assert messages(client, session_id)[-1]["content"]["text"] == "Here."


def test_a_model_reads_the_first_20000_characters_of_an_answer(
    client, project, llm, provider_id, monkeypatch
):
    from visiofirm.agent.tools import ToolResult

    monkeypatch.setattr(turn.tools, "call", lambda *args, **how: ToolResult(text="x" * 30_000))
    _, said = say(client, llm, provider_id, project, _called({}), {"text": "Done."})
    assert len(said[2]["content"]["text"]) == 30_000  # the person has it all
    (sent,) = (m for m in llm.requests[-1]["messages"] if m["role"] == "tool")
    assert sent["content"] == "x" * 20_000


def test_a_full_disk_is_said_in_words(client, project, llm, provider_id, monkeypatch):
    def fail(*args: object, **how: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", "/srv/secret-place")

    monkeypatch.setattr(turn.tools, "call", fail)
    _, said = say(client, llm, provider_id, project, _called("{}"))
    assert "not enough disk space" in said[-1]["content"]["text"] and "/srv" not in json.dumps(said[-1])
