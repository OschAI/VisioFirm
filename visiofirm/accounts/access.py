"""Who may open which project: membership, token restrictions and plugin policy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from werkzeug.utils import secure_filename

from visiofirm.accounts.user import User
from visiofirm.config import get_settings
from visiofirm.core.actor import current, require_scope
from visiofirm.core.filenames import MAX_NAME_BYTES
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, NotFound, ProjectArchived, ValidationFailed
from visiofirm.plugins import ProjectAction, Refused, registry


def project_root(name: str) -> Path:
    """Resolve a project name to a directory guaranteed to sit inside the root."""
    root = get_settings().projects_dir.resolve()
    safe = secure_filename(name)
    if not safe:
        raise ValidationFailed("Invalid project name", name=name[:80])
    if len(safe.encode("utf-8")) > MAX_NAME_BYTES:
        raise ValidationFailed("Project name is too long", limit_bytes=MAX_NAME_BYTES, given=len(safe))
    candidate = (root / safe).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ValidationFailed("Invalid project name", name=name) from None
    return candidate


def authorise_project(folder: str, user_id: int, *, write: bool, action: ProjectAction | None = None) -> None:
    """Membership, token restrictions and plugin policy for one project.

    ``action`` names a finer permission that a plugin with per-project roles can refuse even
    when reading, or ``write``, is allowed. "review" and "admin" are also token scopes, which the
    token must carry.
    """
    who = current()
    if who.projects is not None and folder not in who.projects:
        raise NotFound("Project not found", project=folder)
    if write:
        require_scope("write")
    if action in ("review", "admin"):
        require_scope(action)
    allowed, refusal = _plugins_say(folder, user_id, write, action)
    if refusal is not None:
        if not allowed:  # whoever may not see the project learns neither that it exists nor why
            get_organisation_store().authorise(folder, user_id)
        raise AuthorizationFailed(refusal.reason, action=action or "write")
    if allowed:
        return
    get_organisation_store().authorise(folder, user_id, write=write)


def _plugins_say(
    folder: str, user_id: int, write: bool, action: ProjectAction | None
) -> tuple[bool, Refused | None]:
    """Whether a plugin allows it, and the first refusal, one with a reason if there is.

    Every plugin is asked: any refusal wins over any permission, so one
    policy (say, a qualification quiz) cannot be bypassed by another (a role).
    """
    verdicts = [authorizer(folder, user_id, write, action) for authorizer in registry.project_authorizers]
    unexplained = [Refused("Your project role does not allow this")] if False in verdicts else []
    refusals = [verdict for verdict in verdicts if isinstance(verdict, Refused)] + unexplained
    return True in verdicts, refusals[0] if refusals else None


def may_take_out(folder: str, user_id: int) -> bool:
    """Whether somebody who sees the project may export it too: a page asks what to offer."""
    return _plugins_say(folder, user_id, False, "export")[1] is None


@dataclass(frozen=True, slots=True)
class Offers:
    """What a page offers somebody on a project: what the server will let them do, plugins included."""

    folder: str
    user_id: int
    role: Role | None  # in the project's organisation
    archived: bool

    def may(self, action: ProjectAction | None) -> bool:
        """``None`` is any other write, as adding a class is."""
        allowed, refusal = _plugins_say(self.folder, self.user_id, True, action)
        by_role = self.role is not None and self.role.can_write
        return not self.archived and refusal is None and (allowed or by_role)

    def why_not(self, action: ProjectAction) -> str | None:
        """The reason a plugin gives for refusing it."""
        refusal = None if self.archived else _plugins_say(self.folder, self.user_id, True, action)[1]
        return refusal.reason if refusal is not None else None


def offers(folder: str, user_id: int) -> Offers:
    accounts = get_organisation_store()
    record = accounts.project_record(folder)
    if record is None:
        raise NotFound("Project not found", project=folder)
    return Offers(folder, user_id, accounts.role_in(record.org_id, user_id), record.archived)


def may_work_on(folder: str, user_id: int, action: ProjectAction) -> bool:
    """Whether someone may change the project to do ``action``: their role and plugin policy.

    For a person other than the caller, such as someone a task is given to,
    so the caller's token plays no part.
    """
    allowed, refusal = _plugins_say(folder, user_id, True, action)
    if allowed or refusal is not None:
        return refusal is None
    try:
        get_organisation_store().authorise(folder, user_id, write=True)
    except (NotFound, AuthorizationFailed):
        return False
    return True


def open_project(
    name: str, user: User, *, write: bool, action: ProjectAction | None = None, annotates: bool = True
) -> ProjectRepository:
    """Open a project the user is entitled to, 404ing if they are not.

    Membership is checked before anything of the project is read, so an
    outsider cannot learn anything about a project beyond its name -- and a
    name they already had to guess. An archived project opens for reading only.
    ``annotates=False`` is for a write that sets the project up, its classes or settings say: it does not
    wait for the guide to be read.
    """
    root = project_root(name)
    authorise_project(root.name, user.id, write=write, action=action)
    if write:
        refuse_archived(root.name)
    repo = ProjectRepository.open(root)
    if write and annotates and action != "admin":
        _refuse_unread_guide(repo, user.id)
    return repo


def must_read_guide(folder: str, user_id: int) -> bool:
    """Whether a plugin has this person read the project's guide before they annotate."""
    return any(asks(folder, user_id) for asks in registry.guide_first)


def _refuse_unread_guide(repo: ProjectRepository, user_id: int) -> None:
    if not must_read_guide(repo.folder, user_id) or not repo.project.guide().strip():
        return
    reading = repo.project.guide_reading(user_id)
    if reading is not None and reading.acked_at is None:
        raise AuthorizationFailed(
            "Read the labelling guide first: open it in the editor, and confirm that you have read it",
            project=repo.folder,
            guide_version=reading.version,
        )


def refuse_archived(folder: str) -> None:
    record = get_organisation_store().project_record(folder)
    if record is not None and record.archived:
        raise ProjectArchived("This project is archived: unarchive it to make changes", project=folder)


def require_right_to_change(folder: str, action: ProjectAction | None = None) -> None:
    """Refuse whoever acts now what would change the project, where that shows only once it is about to happen.

    The server itself, which acts for nobody, may.
    """
    user_id = current().user_id
    if user_id is not None:
        authorise_project(folder, user_id, write=True, action=action)
        refuse_archived(folder)
