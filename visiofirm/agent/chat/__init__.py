"""The in-app chat: an agent loop on the server, over any OpenAI-compatible model.

A session is a conversation scoped to a project. Each user message starts a
run in a background thread: ask the model, execute the tools it calls (in this
process, as the user, marked as the agent for provenance), feed the results
back, repeat until it answers in plain text. The browser follows along by
long-polling the session's messages.

Two pauses are built in. A call the policy marks ``approve`` (by default: every
one that takes away or overwrites what no undo brings back, or changes what
holds for the whole project) stops the run and asks the user; the run resumes on
their answer. And a user can stop a run at any time.

Images a tool returns (``view_image``) are shown to a vision model as a user
message after the tool results -- the OpenAI tool role carries text only --
and only the most recent few are kept in context, since each costs tokens.
"""

from visiofirm.agent.chat.approvals import pending_calls, shown
from visiofirm.agent.chat.conversation import (
    append,
    create_session,
    delete_session,
    get_session,
    list_sessions,
    messages,
    wait_for_messages,
)
from visiofirm.agent.chat.live import is_running
from visiofirm.agent.chat.turn import decide, send, stop

__all__ = [
    "append",
    "create_session",
    "decide",
    "delete_session",
    "get_session",
    "is_running",
    "list_sessions",
    "messages",
    "pending_calls",
    "send",
    "shown",
    "stop",
    "wait_for_messages",
]
