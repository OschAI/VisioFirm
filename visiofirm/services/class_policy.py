"""Who may change a project's classes: the one place that decides, whatever changes them.

By default an editor changes classes freely. A class-governance plugin appends one function to
:data:`LOCKS`, which says that this person may not now, and whether they can ask for the change::

    def lock(repo: ProjectRepository, who: Actor) -> ClassLock | None:
        if not is_locked(repo.project_id) or owns(repo.folder, who.user_id):
            return None
        return ClassLock(
            "The class list is locked.",
            decided_by="the project's owners",
            ask=lambda edit: store_request(repo, who, edit.action, edit.payload, edit.task),
        )

    LOCKS.append(lock)

It is called often, and inside transactions that a refusal rolls back: it only answers. ``ask`` is called
when the person asks, and returns the id of what it stored. Whoever approves a request makes the change as
themselves, and the lock lets them.

:func:`visiofirm.db.class_guard.ask` leads every write of a class list here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from visiofirm.accounts.access import authorise_project
from visiofirm.core.actor import Actor, for_user
from visiofirm.core.actor import current as current_actor
from visiofirm.db import class_guard
from visiofirm.db.class_guard import ClassEdit, Edits
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.scope import ProjectScope
from visiofirm.errors import AuthorizationFailed, ClassesLocked, Conflict, NotFound, ValidationFailed
from visiofirm.plugins import ProjectAction
from visiofirm.schemas.classes import AskedChange, ClassRequestOut


@dataclass(frozen=True, slots=True)
class ClassLock:
    """That somebody may not change the classes of a project now."""

    reason: str
    """A sentence for them."""
    decided_by: str = "the project's owners"
    """Who decides on what they ask for, as in "… decide"."""
    ask: Callable[[ClassEdit], int | str] | None = None
    """Store a request for a change and return its id; None where nothing can be asked for."""


LOCKS: list[Callable[[ProjectRepository, Actor], ClassLock | None]] = []

# What a person must be allowed for a change; for the others it is "admin". Any who may write may add a class.
_ASKED_FOR: dict[str, ProjectAction | None] = {"add": None, "recolour": "settings"}
_ASKABLE = ("add", "rename", "merge", "delete", "reorder", "recolour")


def _lock(repo: ProjectRepository, who: Actor) -> ClassLock | None:
    return next((found for lock in LOCKS if (found := lock(repo, who))), None)


def class_lock(repo: ProjectRepository, user_id: int, change: str | None = None) -> ClassLock | None:
    """Why this person may not make this change of the project's classes now; None when they may.

    Their role counts, as it does for the routes that make the change. Without ``change`` it is about the
    classes there are.
    """
    try:
        authorise_project(repo.folder, user_id, write=True, action=_ASKED_FOR.get(change or "", "admin"))
    except AuthorizationFailed as refused:
        return ClassLock(str(refused))
    return _lock(repo, for_user(user_id))


def lock_now(repo: ProjectRepository) -> ClassLock | None:
    """The lock that whoever acts now meets."""
    return _lock(repo, current_actor())


def request_change(repo: ProjectRepository, user_id: int, change: AskedChange) -> ClassRequestOut:
    """Ask for a change that a lock refuses. Nothing of the project is changed."""
    task = None if change.action == "recolour" else (change.task or repo.tasks.current().key)
    edit = ClassEdit(change.action, change.model_dump(by_alias=True, exclude={"action", "task"}), task)
    if task:
        repo = repo.for_task(task)
    lock = class_lock(repo, user_id, change.action)
    if lock is None:
        raise Conflict("The class list is not locked for you: make the change itself", action=edit.action)
    if lock.ask is None:
        raise AuthorizationFailed(f"{lock.reason} Changes cannot be asked for here")
    _check_possible(repo, edit)
    return ClassRequestOut(id=lock.ask(edit), action=edit.action, decided_by=lock.decided_by)


def _check_possible(repo: ProjectRepository, edit: ClassEdit) -> None:
    """Refuse to ask for what nobody could approve: it names classes that are not there, or are already."""
    names = (
        repo.classes.names() if edit.task else [n for of in repo.classes.names_by_task().values() for n in of]
    )
    payload = edit.payload
    match edit.action:
        case "add":
            wanted = _names(payload["classes"])
            if not set(wanted) - set(names):
                raise ValidationFailed("These classes are in the list already", classes=wanted)
            return
        case "rename":
            if payload["to"] in names:
                raise ValidationFailed("That class already exists; merge instead", name=payload["to"])
            used = [str(payload["from"])]
        case "merge":
            used = _names(payload["sources"])
            if set(used) <= {payload["target"]}:
                raise ValidationFailed("Merge into another class", name=payload["target"])
        case "reorder":
            used = _names(payload["classes"])
            if sorted(used) != sorted(names):
                raise ValidationFailed("List every class exactly once", classes=names)
        case _:
            used = [str(payload["name"])]
    if missing := [name for name in used if name not in names]:
        raise NotFound("Class not found", names=missing)


def _names(value: object) -> list[str]:
    return [str(name) for name in value] if isinstance(value, list) else []


def _words(edit: ClassEdit) -> str:
    """The change as a sentence goes on after "This would"."""
    payload = edit.payload
    match edit.action:
        case "add":
            return f"add {', '.join(_names(payload['classes']))}"
        case "rename":
            return f"rename {payload['from']} to {payload['to']}"
        case "merge":
            return f"merge {', '.join(_names(payload['sources']))} into {payload['target']}"
        case "delete":
            return f"remove {payload['name']}"
        case "reorder":
            return "change the order of the classes"
        case "recolour":
            return f"change the colour of {payload['name']}"
        case "add_task":
            return f"add the task {edit.task} with classes"
        case "archive_task":
            return f"archive the task {edit.task} or bring it back, with its classes"
        case "delete_task":
            return f"delete the task {edit.task} with its classes"


def _decide(scope: ProjectScope, edits: Edits) -> None:
    if not LOCKS:
        return
    repo = ProjectRepository(scope.project_id, scope.root)
    lock = lock_now(repo)
    if lock is None or not (wanted := edits()):
        return
    raise _refusal(repo, lock, wanted)


def _refusal(repo: ProjectRepository, lock: ClassLock, wanted: Sequence[ClassEdit]) -> ClassesLocked:
    can_ask = lock.ask is not None and all(edit.action in _ASKABLE for edit in wanted)
    hint = f" You can ask for it: {lock.decided_by} decide." if can_ask else ""
    return ClassesLocked(
        f"{lock.reason} This would {', '.join(map(_words, wanted))}.{hint}",
        project=repo.folder,
        reason=lock.reason,
        can_ask=can_ask,
        decided_by=lock.decided_by,
        changes=[{"action": edit.action, "task": edit.task, **edit.payload} for edit in wanted],
    )


class_guard.deciders.append(_decide)
