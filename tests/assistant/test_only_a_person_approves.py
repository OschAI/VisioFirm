"""In the chat a person approves; ``confirm: true`` from the model never does it for them."""

from __future__ import annotations

import pytest

from tests.assistant.chatting import messages, say, wait_idle
from tests.assistant.routes_of_tools import CASES
from visiofirm.agent import tools
from visiofirm.agent.chat import turn

ASKS = sorted(tool.name for tool in tools.every_tool(None) if "confirm" in tool.properties())
ARGUMENTS = {case.tool: case.arguments for case in reversed(CASES)}
FIELD = {"key": "weather", "type": "choice", "options": ["sun", "rain"]}


def test_every_tool_that_deletes_or_replaces_with_a_yes_is_here() -> None:
    destructive = {tool.name for tool in tools.every_tool(None) if tool.destructive}
    assert destructive < set(ASKS) and set(ASKS) - destructive == {"add_field", "set_schema"}


@pytest.fixture
def ran(monkeypatch) -> list[tuple[str, object]]:
    """The calls that were made, each with its ``confirm``; none is carried out."""
    made: list[tuple[str, object]] = []

    def note(ctx, name, args, *, approved=False) -> tools.ToolResult:
        made.append((name, approved or args.get("confirm")))
        return tools.ToolResult(text="noted")

    monkeypatch.setattr(turn.tools, "call", note)
    return made


@pytest.mark.parametrize("name", ASKS)
def test_the_models_yes_is_not_the_persons(client, project, llm, provider_id, ran, name) -> None:
    arguments = {**ARGUMENTS[name], "project": project, "confirm": True}
    session_id, said = say(client, llm, provider_id, project, {"tools": [(name, arguments)]})
    assert client.get(f"/agent/sessions/{session_id}").json()["status"] == "waiting"
    assert said[-1]["content"]["type"] == "approval_required" and said[-1]["content"]["name"] == name
    assert not [call for call in ran if call[1]]


def _schema(client, project: str) -> dict:
    return client.get(f"/projects/{project}/schema").json()


@pytest.mark.parametrize("approve", [False, True])
@pytest.mark.parametrize("tool", ["set_schema", "add_field"])
def test_a_schema_change_that_drops_something_waits(client, project, llm, provider_id, tool, approve) -> None:
    given = client.post("/agent/tools/add_field", json={"arguments": {"project": project, "field": FIELD}})
    assert not given.json()["isError"], given.text
    before = _schema(client, project)
    fields = {"fields": []} if tool == "set_schema" else {"field": {"key": "weather", "type": "number"}}
    if tool == "set_schema":
        document = before.get("document", before)
        fields = {"document": {**document, "fields": []}}
    call = (tool, {"project": project, **fields, "confirm": True, "strategy": "archive"})
    session_id, said = say(client, llm, provider_id, project, {"tools": [call]})
    question = said[-1]["content"]
    assert question["type"] == "approval_required", said[-1]
    assert question["preview_data"]["dry_run"] and "impact" in question["preview_data"]
    assert _schema(client, project) == before  # the question itself changed nothing
    llm.script[:] = [{"text": "Fine."}]
    answer = {"tool_call_id": question["tool_call_id"], "approve": approve, "provider_id": provider_id}
    assert client.post(f"/agent/sessions/{session_id}/approvals", json=answer).status_code == 202
    wait_idle(client, session_id)
    reply = next(m["content"] for m in messages(client, session_id) if m["role"] == "tool")
    assert reply["is_error"] is not approve, reply
    assert (_schema(client, project) == before) is not approve


def test_one_yes_is_enough_for_a_field_that_drops_values(client, project, llm, provider_id) -> None:
    """The question showed what goes, so the tool does not ask for a ``confirm`` once more."""
    first = {"key": "site", "type": "text"}
    given = client.post("/agent/tools/add_field", json={"arguments": {"project": project, "field": first}})
    assert not given.json()["isError"], given.text
    call = ("add_field", {"project": project, "field": {"key": "site", "type": "number"}})
    session_id, said = say(client, llm, provider_id, project, {"tools": [call]})
    assert said[-1]["content"]["preview_data"]["impact"]
    llm.script[:] = [{"text": "Fine."}]
    answer = {
        "tool_call_id": said[-1]["content"]["tool_call_id"],
        "approve": True,
        "provider_id": provider_id,
    }
    assert client.post(f"/agent/sessions/{session_id}/approvals", json=answer).status_code == 202
    wait_idle(client, session_id)
    fields = _schema(client, project)
    fields = fields.get("document", fields)["fields"]
    assert [f["type"] for f in fields if f["key"] == "site"] == ["number"]
