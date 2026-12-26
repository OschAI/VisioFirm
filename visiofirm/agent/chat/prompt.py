"""What the model is told: its instructions, the project it works on, and the conversation so far."""

from __future__ import annotations

import json
from typing import Literal

from visiofirm.accounts.access import open_project
from visiofirm.accounts.user import User
from visiofirm.agent.chat_completions import (
    ChatMessage,
    FunctionCall,
    ImageAddress,
    ImagePart,
    TextPart,
    ToolCall,
)
from visiofirm.db.agent_sessions import Attached, Call, Content, Message, Session
from visiofirm.errors import VisioFirmError

IMAGES_IN_CONTEXT = 4

SYSTEM = """You are the labelling assistant inside VisioFirm, a computer-vision annotation tool.
You work through tools; you cannot see an image unless you call view_image.

How to work:
- Start with get_project and read the labelling guide and the class list.
- Never invent box coordinates. Get geometry from `detect` (open-vocabulary detector, any prompt) or
  `segment` (click a point or a rough box), then check it with `view_image`.
- Before a batch run, try `detect` on a few images, look at the results, tune the prompt (prompt_map lets a
  class be asked for with a better phrase) and box_threshold, then call `run_preannotation` and `wait_job`.
- Your work is stored as suggestions for a person to accept. Do not accept suggestions unless asked.
- When unsure, use `flag_for_review` with a short reason instead of guessing.
- Refer to annotations by their id (#id on the rendered image). Coordinates are always original image pixels.
- Destructive tools: call them with confirm=true. The user sees what would change and approves or
  rejects it before anything happens. confirm=false only previews.
- Changes to settings, the guide, classes or fields, and others that overwrite what Undo cannot bring back, are
  put to the user too: call the tool, they are asked for you. What only adds runs at once: suggestions, flags,
  comments, a new project, a batch run on the unlabelled images.
- Questions about the label distribution or balance: call `class_balance` and base advice on its numbers.
- Files the user attaches arrive as an upload_id in their message: pass it to `create_project` or
  `import_upload`. You never see the files themselves.
- Video: `view_frame`, `detect_frame` or `segment_frame` on a frame, `set_frame_annotations` to keep a
  keyframe, then `track_video`. 3D: `detect` for 2D boxes, then `lift_box3d`. Classification: `detect` (CLIP)
  or `classify_images`. Oriented boxes: `detect`, then `segment` with each box for the turned box.
- Be concise. Report what you did with counts, and what needs a person."""


def system_prompt(session: Session, user: User) -> str:
    parts = [SYSTEM]
    if session["project"]:
        parts += _about_project(session["project"], user)
    if session["ref"]:
        parts.append(f"\nWork on branch '{session['ref']}' (pass ref/branch where tools accept it).")
    return "\n".join(parts)


def _about_project(folder: str, user: User) -> list[str]:
    """The project's kind, its classes and its guide; nothing when it cannot be opened."""
    try:
        repo = open_project(folder, user, write=False)
        info = repo.project.info()
        about = (
            f"\nCurrent project: '{folder}' ({info.setup_type}). "
            f"Classes: {', '.join(repo.classes.names()) or 'none yet'}. Pass project='{folder}' to tools."
        )
        guide = repo.project.guide().strip()
    except VisioFirmError:
        return []
    return [about, f"\nLabelling guide:\n{guide[:4000]}"] if guide else [about]


def to_openai(history: list[Message], *, vision: bool) -> list[ChatMessage]:
    """Stored messages -> chat completion messages, keeping the last few images."""
    with_images = [m["seq"] for m in history if m["role"] == "tool" and m["content"].get("images")]
    shown = set(with_images[-IMAGES_IN_CONTEXT:]) if vision else set()
    out: list[ChatMessage] = []
    waiting: list[ImagePart] = []
    for message in history:
        role, content = message["role"], message["content"]
        if role == "event":  # not sent, and may come between two replies
            continue
        if role == "tool":
            is_shown = message["seq"] in shown
            out.append(_reply(content, _unseen(content, is_shown=is_shown, vision=vision)))
            if is_shown:
                waiting += [_image(jpeg) for jpeg in content["images"]]
            continue
        out += _pictures(waiting)
        waiting = []
        out.append(_said(role, content))
    return out + _pictures(waiting)


def _said(role: Literal["user", "assistant"], content: Content) -> ChatMessage:
    if role == "user":
        return ChatMessage(
            role=role, content=content.get("text", "") + _attachment_note(content.get("upload"))
        )
    said = ChatMessage(role=role, content=content.get("text") or "")
    if calls := content.get("tool_calls"):
        said["tool_calls"] = [_called(call) for call in calls]
    return said


def _called(call: Call) -> ToolCall:
    function = FunctionCall(name=call["name"], arguments=json.dumps(call.get("arguments") or {}))
    return ToolCall(id=call["id"], type="function", function=function)


def _reply(content: Content, unseen: str) -> ChatMessage:
    text = (content.get("text") or "") + unseen
    return ChatMessage(role="tool", tool_call_id=content["tool_call_id"], content=text[:20000])


def _unseen(content: Content, *, is_shown: bool, vision: bool) -> str:
    """What stands in a reply for the images left out of it."""
    images = content.get("images")
    if not images or is_shown:
        return ""
    return f"\n[{len(images)} image(s) not shown{'' if vision else ': this model has no vision'}]"


def _image(jpeg: str) -> ImagePart:
    return ImagePart(type="image_url", image_url=ImageAddress(url=f"data:image/jpeg;base64,{jpeg}"))


def _pictures(images: list[ImagePart]) -> list[ChatMessage]:
    """The images of the replies before, as a user's message: a reply carries text only."""
    if not images:
        return []
    heading = TextPart(type="text", text="Images returned by the tools above:")
    return [ChatMessage(role="user", content=[heading, *images])]


def _attachment_note(upload: Attached | None) -> str:
    """Files the user attached, as the model sees them: names and counts, never their bytes."""
    if not upload:
        return ""
    counts = {
        "images": upload["images"],
        "videos": upload["videos"],
        "archives": upload["archives"],
        "annotation files": upload["annotation_files"],
    }
    kinds = ", ".join(f"{count} {kind}" for kind, count in counts.items() if count)
    names = ", ".join(upload["names"]) + (" ..." if upload["files"] > len(upload["names"]) else "")
    return (
        f"\n\n[Attached: upload_id={upload['upload_id']}, {upload['files']} files ({kinds or 'none usable'}): "
        f"{names}. Pass upload_id to create_project or import_upload.]"
    )
