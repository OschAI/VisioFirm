"""A turn of the conversation: the model is asked, its tools run, until it answers or needs the user."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import replace

from visiofirm import events
from visiofirm.accounts.user import User
from visiofirm.agent import llm, tools
from visiofirm.agent.chat import approvals, conversation, live
from visiofirm.agent.chat.prompt import system_prompt, to_openai
from visiofirm.agent.chat_completions import ChatMessage, FunctionOffered, ToolOffered
from visiofirm.agent.llm import Completion, Provider
from visiofirm.agent.tools.uploads import upload_summary
from visiofirm.core import actor
from visiofirm.core.fields import readable_text
from visiofirm.core.scratch import full_disk
from visiofirm.db import agent_journal, agent_sessions
from visiofirm.db.agent_sessions import Call, Message, Role, Session
from visiofirm.db.engine import atomic
from visiofirm.errors import NotFound, ValidationFailed, VisioFirmError
from visiofirm.observability.incidents import places, recording
from visiofirm.observability.redact import redact
from visiofirm.plugins import registry
from visiofirm.services.jobs import JobBackend

logger = logging.getLogger(__name__)

MAX_STEPS = 30
_executor = ThreadPoolExecutor(max_workers=32, thread_name_prefix="agent-chat")

_DECLINED = "The user declined this action. Do not retry it; ask what they want instead."
_UNREADABLE_ARGUMENTS = (
    "Nothing was run: the arguments were cut off, were not a JSON object, or held characters or numbers JSON has "
    "no form for. "
    "Send the call again with all of its arguments."
)
_LAPSED = (
    "This call was not run: it needed a person's approval, and nobody can give one here. Do not retry it."
)
_UNKNOWN_RESULT = (
    "No result was recorded for this call. It may have run: check what it changed "
    "before you try it again, and only do so if the user asks."
)


def send(
    session_id: str, user: User, provider: Provider, jobs: JobBackend, text: str, upload_id: str | None = None
) -> int:
    """Say something to the assistant, which starts a turn; returns the message's number."""
    conversation.get_session(session_id, user.id)
    with live.claimed(session_id):
        session = conversation.get_session(session_id)
        if approvals.waits(session) and not approvals.lapse():
            raise ValidationFailed("Answer the pending approval first")
        text = readable_text(text)
        message: dict[str, object] = {"text": text}
        if upload_id:
            # Described by the server from what arrived, not by the browser.
            message["upload"] = upload_summary(upload_id, user.id)
        if not session["title"]:
            agent_sessions.rename(session_id, text[:80])
        return _start(session, user, provider, jobs, message)


def decide(
    session_id: str, user: User, provider: Provider, jobs: JobBackend, tool_call_id: str, approve: bool
) -> None:
    """Answer the approval a turn stopped for, which starts the next one."""
    conversation.get_session(session_id, user.id)
    approvals.require_person()
    with live.claimed(session_id):
        session = conversation.get_session(session_id)
        answer = {"type": "approved" if approve else "rejected", "tool_call_id": tool_call_id}
        with atomic():
            # Looked at under the claim: another server may have heard an answer since.
            _claim(session)
            approvals.require_open(session_id, tool_call_id, session["status"])
            opening = _store(session, provider, "event", answer)
        _hand_over(session, user, provider, jobs, opening)
    events.emit("agent.approval", target=tool_call_id, approved=approve, session=session_id)


def stop(session_id: str, user_id: int) -> bool:
    """Stop the session's turn, or free a session whose server ended mid-turn; False when it has neither."""
    session = conversation.get_session(session_id, user_id)
    if live.stop(session_id):
        return True
    if session["status"] == "waiting" and not approvals.waits(session):
        return agent_sessions.free(session)
    if session["status"] not in agent_sessions.AT_WORK:
        return False
    told = agent_sessions.stop(session_id)  # for the server that runs it
    live.wake(session_id)
    return told


def _claim(session: Session) -> None:
    """Hold the session against the other servers; :mod:`live` does so among the requests of this one."""
    if not agent_sessions.claim(session):
        raise live.busy(stopping=session["status"] == "stopping")


def _store(session: Session, provider: Provider, role: Role, content: Mapping[str, object]) -> int:
    """The message that opens a turn; returns its number."""
    seq = conversation.store(session["id"], role, content)
    # "running" from here: a poll that comes before the worker must not see the old status.
    agent_sessions.change(session["id"], provider=provider.name, model=provider.model, status="running")
    return seq


def _start(
    session: Session, user: User, provider: Provider, jobs: JobBackend, message: Mapping[str, object]
) -> int:
    """Store what the user said and run the turn it opens; returns the message's number."""
    with atomic():
        _claim(session)
        _cancel_calls(session)
        seq = _store(session, provider, "user", message)
    _hand_over(session, user, provider, jobs, seq)
    return seq


def _hand_over(session: Session, user: User, provider: Provider, jobs: JobBackend, opening: int) -> None:
    """Give the turn that the message ``opening`` starts to a worker, in a claimed session."""
    session_id, before = session["id"], session["status"]
    live.wake(session_id)
    try:
        _executor.submit(run, session_id, user, provider, jobs, actor.current(), opening)
    except BaseException:
        # A server that ended mid-turn leaves "running" behind, which is not a status to go back to.
        conversation.set_status(session_id, "idle" if before in agent_sessions.AT_WORK else before)
        raise


def _cancel_calls(session: Session) -> None:
    """Answer the calls an earlier turn left behind, however it ended, or the next one would run them."""
    text = _LAPSED if approvals.waits(session) else _UNKNOWN_RESULT
    for call in approvals.pending_calls(conversation.messages(session["id"])):
        _reply(session["id"], call, text, is_error=True)


class _TakenOver(Exception):
    """The conversation went on without this run, whose server was silent for too long."""


def run(
    session_id: str, user: User, provider: Provider, jobs: JobBackend, caller: actor.Actor, opening: int
) -> None:
    """Drive the conversation until the model answers in text, needs approval, or is stopped.

    ``opening`` is the number of the message that started this run: a later one that starts a run takes over.
    """
    try:
        # The turn keeps the limits (scopes, projects) of the token that started it.
        with actor.acting_as(replace(caller, user_id=user.id, kind="agent", session_id=session_id)):
            with live.beating(session_id):
                status = _Turn(session_id, user, provider, jobs, opening).drive()
        if status != "waiting":  # stored with the question
            _end(session_id, opening, status)
    except _TakenOver:
        logger.warning("A run of session %s ended: another one has taken over", session_id)
    except VisioFirmError as exc:
        _fail(session_id, opening, exc.detail, context=exc.context)
    except Exception as exc:  # shown to the user rather than dying silently
        if full := full_disk(exc):
            _fail(session_id, opening, full.detail, context=full.context)
            return
        logger.exception("Agent run failed")
        at = places.Where(user_id=user.id, context={"agent_session": session_id, "provider": provider.name})
        incident = recording.record_exception("agent", exc, culprit="assistant", where=at)
        text = f"{type(exc).__name__}: {redact(str(exc))} (incident {incident})"
        _fail(session_id, opening, text, context={"incident": incident})
    finally:
        live.release(session_id)


def _is_taken_over(session_id: str, opening: int) -> bool:
    return any(
        message["role"] == "user" or message["content"].get("type") in ("approved", "rejected")
        for message in conversation.messages(session_id, after=opening)
    )


@contextmanager
def _still_its_own(session_id: str, opening: int) -> Iterator[None]:
    """Store what the block does only if the run still has the conversation, in one step on any number of servers.

    Raises _TakenOver otherwise. Whoever stops or claims the session meanwhile waits until the block has ended.
    """
    with atomic():
        agent_journal.hold_session(session_id)
        if _is_taken_over(session_id, opening):
            raise _TakenOver
        yield
    live.wake(session_id)


def _end(session_id: str, opening: int, status: str) -> None:
    with _still_its_own(session_id, opening):
        conversation.set_status(session_id, status)


def _fail(session_id: str, opening: int, text: str, **more: object) -> None:
    with suppress(_TakenOver), _still_its_own(session_id, opening):
        conversation.append(session_id, "event", {"type": "error", "text": text, **more})
        conversation.set_status(session_id, "idle")


def _reply(session_id: str, call: Call, text: str, **more: object) -> None:
    content = {"tool_call_id": call["id"], "name": call["name"], "text": text, **more}
    conversation.append(session_id, "tool", content)


class _Turn:
    """One run of the loop: ask the model, run the tools it calls, feed the results back."""

    def __init__(
        self, session_id: str, user: User, provider: Provider, jobs: JobBackend, opening: int
    ) -> None:
        self.session = conversation.get_session(session_id)
        self.opening = opening
        self.user = user
        self.provider = provider
        self.stopping: threading.Event = live.stop_flag(session_id)
        self.ctx = tools.ToolContext(
            user=user, jobs=jobs, default_project=self.session["project"], session_id=session_id
        )

    def _look_around(self) -> None:
        """What other servers did meanwhile: one may have stopped this run, or gone on without it."""
        if _is_taken_over(self.session["id"], self.opening):
            raise _TakenOver
        self._hear_a_stop()

    def _hear_a_stop(self) -> None:
        if agent_sessions.status_of(self.session["id"]) != "running":  # or freed, its server taken for gone
            self.stopping.set()

    def _result(self, call: Call, text: str, **more: object) -> None:
        """Store what a call came to, unless the conversation has gone on without it."""
        with _still_its_own(self.session["id"], self.opening):
            _reply(self.session["id"], call, text, **more)

    def _ask(self, call: Call) -> bool:
        """Put a call to the user, unless the run is stopped by the time its preview is there; whether it was."""
        session_id = self.session["id"]
        question = approvals.question(self.ctx, call)
        with _still_its_own(session_id, self.opening):
            self._hear_a_stop()
            if self.stopping.is_set():
                return False
            # With the status, so that an answer from another server finds the question and the status it answers.
            conversation.append(session_id, "event", question, status="waiting")
        return True

    def drive(self) -> str:
        """Take steps until one ends the turn; returns the session's status from then on."""
        session_id = self.session["id"]
        offered = _offered(self.ctx)
        for _step in range(MAX_STEPS):
            self._look_around()
            if self.stopping.is_set():
                conversation.append(session_id, "event", {"type": "stopped"})
                return "idle"
            history = conversation.messages(session_id)
            if approvals.pending_calls(history):
                if not self._answer_calls(history):
                    return "waiting"
            elif not self._ask_model(history, offered).tool_calls:
                if self.stopping.is_set():  # heard only now that the model has answered
                    conversation.append(session_id, "event", {"type": "stopped"})
                return "idle"
        conversation.append(
            session_id, "event", {"type": "error", "text": f"Stopped after {MAX_STEPS} steps."}
        )
        return "idle"

    def _ask_model(self, history: list[Message], offered: list[ToolOffered]) -> Completion:
        """The model's next message, which is stored with what it cost."""
        for guard in registry.llm_guards:
            guard(self.ctx, {**self.provider.public(), "session": self.session})
        instructions = ChatMessage(role="system", content=system_prompt(self.session, self.user))
        sent = to_openai(history, vision=self.provider.vision)
        answer = llm.complete(self.provider, [instructions, *sent], offered)
        agent_sessions.record_usage(
            self.session,
            provider=self.provider.name,
            model=self.provider.model,
            prompt_tokens=answer.prompt_tokens,
            completion_tokens=answer.completion_tokens,
        )
        usage = {"prompt": answer.prompt_tokens, "completion": answer.completion_tokens}
        said = {"text": answer.content, "tool_calls": answer.tool_calls, "usage": usage}
        with _still_its_own(self.session["id"], self.opening):
            conversation.append(self.session["id"], "assistant", said)
        return answer

    def _answer_calls(self, history: list[Message]) -> bool:
        """Run the tool calls the model is waiting on; False when one needs the user's approval first."""
        for call in approvals.pending_calls(history):
            self._look_around()
            if self.stopping.is_set():
                break
            if not self._answer(call, approvals.decision_for(history, call["id"])):
                return False
        return True

    def _answer(self, call: Call, decision: approvals.Decision | None) -> bool:
        """Run one call and store its result; False when the user has to be asked first, and now is."""
        session_id = self.session["id"]
        try:
            tool = tools.find(call["name"], self.ctx)
        except NotFound:
            self._result(call, f"Unknown tool {call['name']}", is_error=True)
            return True
        if llm.UNREADABLE in call["arguments"]:
            self._result(call, _UNREADABLE_ARGUMENTS, is_error=True)
            return True
        # A dry run the model asked for (confirm: false) changes nothing, so it needs no approval;
        # approving one would turn it into the real thing behind the model's back.
        dry_run = tool.destructive and call["arguments"].get("confirm") is False
        if (
            tools.policy_for(self.ctx, tool, call["arguments"]) == "approve"
            and decision is None
            and not dry_run
        ):
            return not self._ask(call)
        if decision == "rejected":
            self._result(call, _DECLINED, is_error=True)
            return True
        if decision == "approved" and not agent_sessions.take(session_id, call["id"]):
            self._result(call, _UNKNOWN_RESULT, is_error=True)
            return True
        approved = decision == "approved"
        result = tools.call(self.ctx, call["name"], {**call["arguments"]}, approved=approved)
        # For the page, which reads again what it shows.
        stores = tool.stores({**call["arguments"], "confirm": True} if approved else call["arguments"])
        self._result(
            call,
            result.as_text(),
            is_error=result.is_error,
            images=result.encoded_images(),
            changes=stores and not result.is_error,
        )
        return True


def _offered(ctx: tools.ToolContext) -> list[ToolOffered]:
    return [
        ToolOffered(
            type="function",
            function=FunctionOffered(name=t.name, description=t.description, parameters=t.schema()),
        )
        for t in tools.catalogue(ctx)
    ]
