"""The in-app chat: an agent loop on the server, over any OpenAI-compatible model.

A session is a conversation scoped to a project. Each user message starts a
run in a background thread: ask the model, execute the tools it calls (in this
process, as the user, marked as the agent for provenance), feed the results
back, repeat until it answers in plain text. The browser follows along by
long-polling the session's messages.

Two pauses are built in. A tool the policy marks ``approve`` (by default: every
destructive tool) stops the run and asks the user; the run resumes on their
answer. And a user can stop a run at any time.

Images a tool returns (``view_image``) are shown to a vision model as a user
message after the tool results -- the OpenAI tool role carries text only --
and only the most recent few are kept in context, since each costs tokens.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, insert, select, update

from visiofirm import actor, events
from visiofirm.agent import llm, tools
from visiofirm.agent.llm import Provider
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.tables import _now, agent_message, agent_session, llm_usage
from visiofirm.errors import Conflict, NotFound, ValidationFailed, VisioFirmError
from visiofirm.observability.incidents import Where, record_exception
from visiofirm.observability.redact import redact
from visiofirm.services import annotating

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import JsonValue

    from visiofirm.models.user import User
    from visiofirm.services.jobs import JobBackend

logger = logging.getLogger(__name__)

MAX_STEPS = 30
IMAGES_IN_CONTEXT = 4
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-chat")
_running: dict[str, threading.Event] = {}
_lock = threading.Lock()
_wakeups: dict[str, threading.Condition] = {}

# The session also stores undo journal rows (services.annotating), which are not conversation.
CONVERSATION_ROLES = ("user", "assistant", "tool", "event")


# ---------------------------------------------------------------------- storage
def create_session(
    user_id: int,
    *,
    project: str | None = None,
    title: str = "",
    channel: str = "chat",
    provider: Provider | None = None,
    ref: str | None = None,
) -> dict[str, Any]:
    project_id = None
    if project:
        from visiofirm.api.deps import project_root
        from visiofirm.db.repository import ProjectRepository

        project_id = ProjectRepository.open(project_root(project)).project_id
    session_id = str(uuid.uuid4())
    with transaction() as conn:
        conn.execute(
            insert(agent_session).values(
                id=session_id,
                project_id=project_id,
                user_id=user_id,
                title=title[:255],
                channel=channel,
                provider=provider.name if provider else None,
                model=provider.model if provider else None,
                ref=ref,
            )
        )
    events.emit("agent.session_started", project_id=project_id, target=session_id, channel=channel)
    return get_session(session_id)


def get_session(session_id: str, user_id: int | None = None) -> dict[str, Any]:
    """One session. With ``user_id`` it must be theirs, and of a project the caller's token reaches."""
    from visiofirm.db.tables import project

    with connection() as conn:
        row = conn.execute(
            select(agent_session, project.c.folder)
            .select_from(agent_session.outerjoin(project, project.c.id == agent_session.c.project_id))
            .where(agent_session.c.id == session_id)
        ).first()
    reach = actor.current().projects
    if row is None or (
        user_id is not None and (row.user_id != user_id or (reach is not None and row.folder not in reach))
    ):
        raise NotFound("Agent session not found", session_id=session_id)
    out = dict(row._mapping)
    out["project"] = out.pop("folder")
    for key in ("created_at", "updated_at"):
        if isinstance(out.get(key), datetime):
            out[key] = out[key].isoformat()
    out["running"] = session_id in _running
    return out


def list_sessions(user_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    from visiofirm.db.tables import project

    mine = (
        select(agent_session.c.id)
        .where(agent_session.c.user_id == user_id)
        .order_by(agent_session.c.updated_at.desc())
        .limit(limit)
    )
    reach = actor.current().projects
    if reach is not None:
        mine = mine.where(
            agent_session.c.project_id.in_(select(project.c.id).where(project.c.folder.in_(sorted(reach))))
        )
    with connection() as conn:
        ids = conn.execute(mine).scalars().all()
    return [get_session(i) for i in ids]


def delete_session(session_id: str, user_id: int) -> None:
    get_session(session_id, user_id)
    with transaction() as conn:
        conn.execute(delete(agent_session).where(agent_session.c.id == session_id))


def append(session_id: str, role: str, content: dict[str, Any]) -> int:
    with atomic(), transaction() as conn:
        seq = annotating.append_entries(session_id, role, [content])
        conn.execute(update(agent_session).where(agent_session.c.id == session_id).values(updated_at=_now()))
    _wake(session_id)
    return seq


def messages(session_id: str, *, after: int = 0) -> list[dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute(
            select(
                agent_message.c.seq, agent_message.c.role, agent_message.c.content, agent_message.c.created_at
            )
            .where(
                agent_message.c.session_id == session_id,
                agent_message.c.seq > after,
                agent_message.c.role.in_(CONVERSATION_ROLES),
            )
            .order_by(agent_message.c.seq)
        ).all()
    return [
        {
            "seq": r.seq,
            "role": r.role,
            "content": json.loads(r.content),
            "created_at": r.created_at.isoformat()
            if isinstance(r.created_at, datetime)
            else str(r.created_at),
        }
        for r in rows
    ]


def _condition(session_id: str) -> threading.Condition:
    with _lock:
        return _wakeups.setdefault(session_id, threading.Condition())


def _wake(session_id: str) -> None:
    condition = _condition(session_id)
    with condition:
        condition.notify_all()


def wait_for_messages(
    session_id: str, after: int, timeout: float, seen: tuple[str, bool] | None = None
) -> list[dict[str, Any]]:
    """New messages, waiting up to ``timeout`` for one.

    ``seen`` is the (status, running) the caller started from. A change in
    either also ends the wait: the reply's last message, the session going
    idle and its worker finishing are three separate moments, and a caller
    that saw the first must not sit out the timeout waiting for a message that
    will never come.
    """
    condition = _condition(session_id)
    with condition:
        found = messages(session_id, after=after)
        if found or timeout <= 0 or (seen is not None and _state(session_id) != seen):
            return found
        condition.wait(timeout)
    return messages(session_id, after=after)


def _state(session_id: str) -> tuple[str, bool]:
    with connection() as conn:
        status = conn.execute(select(agent_session.c.status).where(agent_session.c.id == session_id)).scalar()
    return status, session_id in _running


def _set_status(session_id: str, status: str) -> None:
    with transaction() as conn:
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session_id)
            .values(status=status, updated_at=_now())
        )
    _wake(session_id)


# ---------------------------------------------------------------------- prompts
SYSTEM = """You are the labelling assistant inside VisioFirm, a computer-vision annotation tool.
You work through tools; you cannot see an image unless you call view_image.

How to work:
- Start with get_project and read the labelling guide and the class list.
- Never invent box coordinates. Get geometry from `detect` (open-vocabulary detector, any prompt) or
  `segment` (click a point or a rough box), then check it with `view_image`.
- Before a batch run, try `detect` on a few images, look at the results, tune the prompt (prompt_map lets a
  class be asked for with a better phrase) and box_threshold, then call `run_preannotation` and `wait_job`.
- Your work is stored as predictions for a person to accept. Do not accept predictions unless asked.
- When unsure, use `flag_for_review` with a short reason instead of guessing.
- Refer to annotations by their id (#id on the rendered image). Coordinates are always original image pixels.
- Destructive tools: call them with confirm=true. The user sees what would change and approves or
  rejects it before anything happens. confirm=false only previews.
- Questions about the label distribution or balance: call `class_balance` and base advice on its numbers.
- Files the user attaches arrive as an upload_id in their message: pass it to `create_project` or
  `import_upload`. You never see the files themselves.
- Video: `view_frame`, `detect_frame` or `segment_frame` on a frame, `set_frame_annotations` to keep a
  keyframe, then `track_video`. 3D: `detect` for 2D boxes, then `lift_box3d`. Classification: `detect` (CLIP)
  or `classify_images`. Oriented boxes: `detect`, then `segment` with each box for the turned box.
- Be concise. Report what you did with counts, and what needs a person."""


def system_prompt(session: dict[str, Any], user: User) -> str:
    parts = [SYSTEM]
    if session.get("project"):
        try:
            from visiofirm.api.deps import open_project

            repo = open_project(session["project"], user, write=False)
            info = repo.info()
            parts.append(
                f"\nCurrent project: '{session['project']}' ({info.setup_type}). "
                f"Classes: {', '.join(repo.classes()) or 'none yet'}. Pass project='{session['project']}' to tools."
            )
            guide = repo.labeling_guide().strip()
            if guide:
                parts.append(f"\nLabelling guide:\n{guide[:4000]}")
        except VisioFirmError:
            pass
    if session.get("ref"):
        parts.append(f"\nWork on branch '{session['ref']}' (pass ref/branch where tools accept it).")
    return "\n".join(parts)


def to_openai(history: list[dict[str, Any]], *, vision: bool) -> list[dict[str, Any]]:
    """Stored messages -> chat completion messages, keeping the last few images."""
    image_budget = IMAGES_IN_CONTEXT
    image_slots: dict[int, bool] = {}
    for message in reversed(history):
        if message["role"] == "tool" and message["content"].get("images"):
            image_slots[message["seq"]] = vision and image_budget > 0
            image_budget -= 1
    out: list[dict[str, Any]] = []
    pending_images: list[dict[str, Any]] = []

    def flush() -> None:
        if pending_images:
            out.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Images returned by the tools above:"},
                        *pending_images,
                    ],
                }
            )
            pending_images.clear()

    for message in history:
        role, content = message["role"], message["content"]
        if role in ("user", "assistant"):  # an event is not sent, and may come between two replies
            flush()
        if role == "user":
            out.append({"role": "user", "content": content.get("text", "") + _attachment_note(content)})
        elif role == "assistant":
            item: dict[str, Any] = {"role": "assistant", "content": content.get("text") or ""}
            if content.get("tool_calls"):
                item["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments") or {})},
                    }
                    for c in content["tool_calls"]
                ]
            out.append(item)
        elif role == "tool":
            text = content.get("text") or ""
            images = content.get("images") or []
            if images and not image_slots.get(message["seq"]):
                text += (
                    f"\n[{len(images)} image(s) not shown{'' if vision else ': this model has no vision'}]"
                )
            out.append({"role": "tool", "tool_call_id": content["tool_call_id"], "content": text[:20000]})
            if images and image_slots.get(message["seq"]):
                pending_images.extend(
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
                    for b64 in images
                )
    flush()
    return out


def _attachment_note(content: dict[str, Any]) -> str:
    """Files the user attached, as the model sees them: names and counts, never their bytes."""
    upload = content.get("upload")
    if not upload:
        return ""
    kinds = ", ".join(
        f"{upload[k]} {k.replace('_', ' ')}"
        for k in ("images", "videos", "archives", "annotation_files")
        if upload.get(k)
    )
    names = ", ".join(upload["names"]) + (" ..." if upload["files"] > len(upload["names"]) else "")
    return (
        f"\n\n[Attached: upload_id={upload['upload_id']}, {upload['files']} files ({kinds or 'none usable'}): "
        f"{names}. Pass upload_id to create_project or import_upload.]"
    )


# -------------------------------------------------------------------------- run
def _latest(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last assistant message and all after it: an id may name another call further back."""
    for index in reversed(range(len(history))):
        if history[index]["role"] == "assistant":
            return history[index:]
    return []


def pending_calls(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tool calls of the last assistant message that have no result yet."""
    latest = _latest(history)
    if not latest:
        return []
    answered = {m["content"].get("tool_call_id") for m in latest if m["role"] == "tool"}
    return [c for c in latest[0]["content"].get("tool_calls") or [] if c["id"] not in answered]


def decision_for(history: list[dict[str, Any]], call_id: str) -> str | None:
    """What the user answered about a call of the last assistant message."""
    for message in reversed(_latest(history)):
        content = message["content"]
        if (
            message["role"] == "event"
            and content.get("tool_call_id") == call_id
            and content.get("type") in ("approved", "rejected")
        ):
            return content["type"]
    return None


def _record_usage(session: dict[str, Any], provider: Provider, completion: llm.Completion) -> None:
    from visiofirm.db.tables import project

    org_id = None
    if session.get("project_id"):
        with connection() as conn:
            org_id = conn.execute(
                select(project.c.org_id).where(project.c.id == session["project_id"])
            ).scalar_one_or_none()
    with transaction() as conn:
        conn.execute(
            insert(llm_usage).values(
                user_id=session["user_id"],
                org_id=org_id,
                project_id=session.get("project_id"),
                session_id=session["id"],
                provider=provider.name,
                model=provider.model,
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
            )
        )
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session["id"])
            .values(
                prompt_tokens=agent_session.c.prompt_tokens + completion.prompt_tokens,
                completion_tokens=agent_session.c.completion_tokens + completion.completion_tokens,
            )
        )


def _tool_reply(session_id: str, call: dict[str, Any], text: str, **extra: object) -> None:
    append(session_id, "tool", {"tool_call_id": call["id"], "name": call["name"], "text": text, **extra})


def _cancel_calls(session_id: str) -> None:
    """Answer the calls an earlier turn left behind, however it ended, or the next one would run them."""
    for call in pending_calls(messages(session_id)):
        unknown = (
            "No result was recorded for this call, and the user has sent a new message since. It may have run: "
            "check what it changed before you try it again, and only do so if the user asks."
        )
        _tool_reply(session_id, call, unknown, is_error=True)


def _ask_approval(session_id: str, ctx: tools.ToolContext, tool: tools.Tool, call: dict[str, Any]) -> None:
    preview = preview_data = None
    if tool.destructive:
        dry = tools.call(ctx, call["name"], {**call["arguments"], "confirm": False})
        preview = dry.text
        # The same, as data, for the panel to describe in words.
        preview_data = dry.data if isinstance(dry.data, dict) else None
    append(
        session_id,
        "event",
        {
            "type": "approval_required",
            "tool_call_id": call["id"],
            "name": call["name"],
            "arguments": call["arguments"],
            "preview": preview,
            "preview_data": preview_data,
        },
    )


def _answer_calls(
    session_id: str, ctx: tools.ToolContext, history: list[dict[str, Any]], stop: threading.Event
) -> bool:
    """Run the tool calls the model is waiting on; False when one needs the user's approval first."""
    for call in pending_calls(history):
        if stop.is_set():
            break
        try:
            tool = tools.find(call["name"], ctx)
        except NotFound:
            _tool_reply(session_id, call, f"Unknown tool {call['name']}", is_error=True)
            continue
        verdict = tools.policy_for(ctx, tool)
        decision = decision_for(history, call["id"])
        # A dry run the model asked for (confirm: false) changes nothing, so it needs no approval;
        # approving one would turn it into the real thing behind the model's back.
        dry_run = tool.destructive and call["arguments"].get("confirm") is False
        if verdict == "approve" and decision is None and not dry_run:
            _ask_approval(session_id, ctx, tool, call)
            return False
        if decision == "rejected":
            declined = "The user declined this action. Do not retry it; ask what they want instead."
            _tool_reply(session_id, call, declined, is_error=True)
            continue
        result = tools.call(ctx, call["name"], call["arguments"], approved=decision == "approved")
        content = result.as_payload()["content"]
        _tool_reply(
            session_id,
            call,
            "\n".join(c["text"] for c in content if c["type"] == "text"),
            is_error=result.is_error,
            images=[c["data"] for c in content if c["type"] == "image"],
        )
    return True


def run(session_id: str, user: User, provider: Provider, jobs: JobBackend, caller: actor.Actor) -> None:
    """Drive the conversation until the model answers in text, needs approval, or is stopped."""
    try:
        from visiofirm.plugins import registry

        stop = _running[session_id]
        # The turn keeps the limits (scopes, projects) of the token that started it.
        who = replace(caller, user_id=user.id, kind="agent", session_id=session_id)
        with actor.acting_as(who):
            session = get_session(session_id)
            ctx = tools.ToolContext(
                user=user, jobs=jobs, default_project=session.get("project"), session_id=session_id
            )
            schemas = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.schema()},
                }
                for t in tools.catalogue(ctx)
            ]
            for _step in range(MAX_STEPS):
                if stop.is_set():
                    append(session_id, "event", {"type": "stopped"})
                    _set_status(session_id, "idle")
                    return
                history = messages(session_id)
                if pending_calls(history):
                    if not _answer_calls(session_id, ctx, history, stop):
                        _set_status(session_id, "waiting")
                        return
                    continue
                for guard in registry.llm_guards:
                    guard(ctx, provider.public() | {"session": session})
                completion = llm.complete(
                    provider,
                    [
                        {"role": "system", "content": system_prompt(session, user)},
                        *to_openai(history, vision=provider.vision),
                    ],
                    schemas,
                )
                _record_usage(session, provider, completion)
                append(
                    session_id,
                    "assistant",
                    {
                        "text": completion.content,
                        "tool_calls": completion.tool_calls,
                        "usage": {
                            "prompt": completion.prompt_tokens,
                            "completion": completion.completion_tokens,
                        },
                    },
                )
                if not completion.tool_calls:
                    _set_status(session_id, "idle")
                    return
            append(session_id, "event", {"type": "error", "text": f"Stopped after {MAX_STEPS} steps."})
            _set_status(session_id, "idle")
    except VisioFirmError as exc:
        append(session_id, "event", {"type": "error", "text": exc.detail, "context": exc.context})
        _set_status(session_id, "idle")
    except Exception as exc:  # noqa: BLE001 - surface to the user rather than dying silently
        logger.exception("Agent run failed")
        where = Where(user_id=user.id, context={"agent_session": session_id, "provider": provider.name})
        incident = record_exception("agent", exc, culprit="assistant", where=where)
        text = f"{type(exc).__name__}: {redact(str(exc))} (incident {incident})"
        append(session_id, "event", {"type": "error", "text": text, "context": {"incident": incident}})
        _set_status(session_id, "idle")
    finally:
        _release(session_id)


def _release(session_id: str) -> None:
    with _lock:
        _running.pop(session_id, None)
    _wake(session_id)


@contextmanager
def _claimed(session_id: str) -> Iterator[None]:
    """Hold the session for the turn the block starts; a block that fails gives it back.

    What the block reads stays true until its turn runs, as no other request gets in.
    """
    with _lock:
        if session_id in _running:
            raise Conflict("This session is already running")
        _running[session_id] = threading.Event()
    try:
        yield
    except BaseException:
        _release(session_id)
        raise


def _start(
    session_id: str,
    user: User,
    provider: Provider,
    jobs: JobBackend,
    role: str,
    content: dict[str, JsonValue],
) -> int:
    """Store the message that opens a turn and run it, in a claimed session; returns the message's number."""
    before = get_session(session_id)["status"]
    with atomic(), transaction() as conn:
        if role == "user":
            _cancel_calls(session_id)
        seq = annotating.append_entries(session_id, role, [content])
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session_id)
            # "running" from here: a poll that comes before the worker must not see the old status.
            .values(provider=provider.name, model=provider.model, status="running", updated_at=_now())
        )
    _wake(session_id)
    try:
        _executor.submit(run, session_id, user, provider, jobs, actor.current())
    except BaseException:
        # A server that stopped mid-turn leaves "running" behind, which is not a status to go back to.
        _set_status(session_id, "idle" if before == "running" else before)
        raise
    return seq


def send(
    session_id: str, user: User, provider: Provider, jobs: JobBackend, text: str, upload_id: str | None = None
) -> int:
    get_session(session_id, user.id)
    with _claimed(session_id):
        session = get_session(session_id)
        if session["status"] == "waiting":
            raise ValidationFailed("Answer the pending approval first")
        message: dict[str, JsonValue] = {"text": text}
        if upload_id:
            # Described by the server from what arrived, not by the browser.
            message["upload"] = tools.upload_summary(upload_id, user.id)
        if not session["title"]:
            with transaction() as conn:
                conn.execute(
                    update(agent_session).where(agent_session.c.id == session_id).values(title=text[:80])
                )
        return _start(session_id, user, provider, jobs, "user", message)


def decide(
    session_id: str, user: User, provider: Provider, jobs: JobBackend, tool_call_id: str, approve: bool
) -> None:
    get_session(session_id, user.id)
    with _claimed(session_id):
        history = messages(session_id)
        asked = [
            m
            for m in history
            if m["role"] == "event"
            and m["content"].get("type") == "approval_required"
            and m["content"].get("tool_call_id") == tool_call_id
        ]
        if not asked:
            raise NotFound("No approval is pending for that call", tool_call_id=tool_call_id)
        pending = asked[-1] in _latest(history) and any(
            call["id"] == tool_call_id for call in pending_calls(history)
        )
        # An answer whose turn could not start is stored, but the session still waits for it.
        heard = decision_for(history, tool_call_id) and get_session(session_id)["status"] != "waiting"
        if not pending or heard:
            raise Conflict("That approval is already answered or cancelled", tool_call_id=tool_call_id)
        answer: dict[str, JsonValue] = {
            "type": "approved" if approve else "rejected",
            "tool_call_id": tool_call_id,
        }
        _start(session_id, user, provider, jobs, "event", answer)
    events.emit("agent.approval", target=tool_call_id, approved=approve, session=session_id)


def stop(session_id: str, user_id: int) -> bool:
    """Stop the session's turn, or free a session whose server was stopped mid-turn; False when it has neither."""
    session = get_session(session_id, user_id)
    with _lock:
        flag = _running.get(session_id)
        if flag is not None:
            flag.set()
            return True
        if session["status"] != "running":
            return False
        _running[session_id] = threading.Event()  # no turn starts while the session is freed
    try:
        if get_session(session_id)["status"] != "running":
            return False  # its turn ended in between
        _set_status(session_id, "idle")
        return True
    finally:
        _release(session_id)
