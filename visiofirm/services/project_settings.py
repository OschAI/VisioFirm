"""A project's settings and lifecycle, shared by the settings page, the API and the agent tools.

General settings, classes and the annotation layout need write access. The
lifecycle -- visibility, archive, transfer, delete -- needs an owner of the
project's organisation, and works on an archived project: that is how it is
unarchived, handed over or removed.
"""

from __future__ import annotations

from visiofirm import events
from visiofirm.accounts.access import authorise_project, project_root
from visiofirm.db import settings as settings_store
from visiofirm.db.class_guard import ClassEdit, ask
from visiofirm.db.organisations import Organisation, ProjectRecord, Role, Visibility, get_organisation_store
from visiofirm.db.records import ProjectInfo
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store
from visiofirm.errors import AuthorizationFailed, NotFound, StorageUnavailable, ValidationFailed
from visiofirm.schemas.base import changed
from visiofirm.schemas.projects import (
    AnnotationStyleConfig,
    ClassLockOut,
    ClassStyle,
    PreannotationDefaults,
    ProjectSettings,
    ProjectSettingsUpdate,
    ProjectTransfer,
)
from visiofirm.schemas.workflow import AnnotatorSettings
from visiofirm.services import guide, workflow
from visiofirm.services.class_policy import ClassLock, class_lock
from visiofirm.services.project_removal import FolderLeft, removal_of

PREANNOTATION_KEY = "preannotation_defaults"
ANNOTATORS_KEY = "annotators"


def preannotation_defaults(repo: ProjectRepository) -> PreannotationDefaults:
    stored = settings_store.get("project", repo.project_id, PREANNOTATION_KEY)
    return PreannotationDefaults.model_validate(stored) if stored else PreannotationDefaults()


def annotator_settings(repo: ProjectRepository) -> AnnotatorSettings:
    return AnnotatorSettings.model_validate(
        settings_store.get("project", repo.project_id, ANNOTATORS_KEY, {})
    )


def read(repo: ProjectRepository, user_id: int) -> ProjectSettings:
    accounts = get_organisation_store()
    record = accounts.authorise(repo.folder, user_id)
    org = accounts.organisation(record.org_id)
    info = repo.project.info()
    return ProjectSettings(
        project=repo.folder,
        name=info.name,
        description=info.description,
        labeling_guide=repo.project.guide(),
        setup_type=info.setup_type,
        media=info.setup_type.media,
        classes=repo.classes.names(),
        class_lock=_lock_out(class_lock(repo, user_id)),
        class_add_lock=_lock_out(class_lock(repo, user_id, "add")),
        annotation_style=_style(info) if info.annotation_style else None,
        preannotation=preannotation_defaults(repo),
        annotators=annotator_settings(repo),
        workflow=workflow.settings(repo),
        org=org.slug,
        org_name=org.name,
        personal=org.personal,
        role=str(accounts.role_in(record.org_id, user_id)),
        visibility=record.visibility,
        archived=record.archived,
    )


def _lock_out(lock: ClassLock | None) -> ClassLockOut | None:
    if lock is None:
        return None
    return ClassLockOut(reason=lock.reason, can_ask=lock.ask is not None, decided_by=lock.decided_by)


def update(repo: ProjectRepository, user_id: int, changes: ProjectSettingsUpdate) -> None:
    """Apply what ``changes`` sets. ``repo`` was opened for writing."""
    with repo.project_scope.changing():  # what is left out stays as it is by now
        if changes.labeling_guide is not None:
            guide.write(repo, user_id, changes.labeling_guide)
        if changes.name is not None or changes.description is not None:
            name = changes.name.strip() if changes.name is not None else None
            if name == "":
                raise ValidationFailed("A project needs a name")
            repo.project.update(name=name, description=changes.description)
        if changes.annotation_style is not None:
            set_style(repo, changes.annotation_style)
        if changes.preannotation is not None:
            preannotation = changed(preannotation_defaults(repo), changes.preannotation)
            settings_store.put("project", repo.project_id, PREANNOTATION_KEY, preannotation.model_dump())
        if changes.annotators is not None:
            annotators = changed(annotator_settings(repo), changes.annotators)
            settings_store.put("project", repo.project_id, ANNOTATORS_KEY, annotators.model_dump())
        if changes.workflow is not None:
            # Imported here: annotation sets read the annotator settings from this module.
            from visiofirm.services.annotation_sets import supported_by

            rules = changed(workflow.settings(repo), changes.workflow)
            if rules.overlap > 1 and not supported_by(repo):
                raise ValidationFailed(
                    "This kind of project keeps one annotation per image",
                    setup_type=str(repo.setup_type),
                )
            settings_store.put("project", repo.project_id, workflow.WORKFLOW_KEY, rules.model_dump())


def set_style(repo: ProjectRepository, changes: AnnotationStyleConfig) -> None:
    """Change the parts of the annotation layout that ``changes`` carries, each as a whole."""
    with repo.project_scope.changing():
        before = _style(repo.project.info())
        _store_style(repo, before, changed(before, changes))


def set_class_style(repo: ProjectRepository, name: str | None, changes: ClassStyle) -> ClassStyle:
    """Change what ``changes`` sets of one class's layout, or without a name of every class's; the layout it has now."""
    with repo.project_scope.changing():
        stored = _style(repo.project.info())
        style = stored.model_copy(deep=True)
        before = style.classes.get(name, ClassStyle()) if name else style.defaults
        after = before.model_copy(update=changes.model_dump(exclude_none=True))
        if name:
            style.classes[name] = after
        else:
            style.defaults = after
        _store_style(repo, stored, style)
    return after


def _colours(style: ClassStyle) -> list[str]:
    """Its two colours, spelled one way: a page sends #f00 back as #ff0000."""
    spelled = [(colour or "").lower() for colour in (style.stroke_color, style.fill_color)]
    return ["#" + "".join(2 * digit for digit in c[1:]) if len(c) == 4 else c for c in spelled]


def _store_style(
    repo: ProjectRepository, before: AnnotationStyleConfig, after: AnnotationStyleConfig
) -> None:
    """The colour of a class belongs to the class list; how thick or filled it is drawn does not."""

    def edits() -> list[ClassEdit]:
        found = []
        for name in dict.fromkeys(name for names in repo.classes.names_by_task().values() for name in names):
            old, new = before.classes.get(name, ClassStyle()), after.classes.get(name, ClassStyle())
            if _colours(old) != _colours(new):
                colours = {"stroke_color": new.stroke_color, "fill_color": new.fill_color}
                found.append(ClassEdit("recolour", {"name": name, **colours}))
        return found

    ask(repo.project_scope, edits)
    repo.project.set_style(after.model_dump(exclude_none=True))


def _style(info: ProjectInfo) -> AnnotationStyleConfig:
    return AnnotationStyleConfig.model_validate(info.annotation_style or {})


def require_owner(name: str, user_id: int) -> ProjectRecord:
    """The project, if this caller owns its organisation and may write with this token."""
    folder = project_root(name).name
    authorise_project(folder, user_id, write=True, action="admin")
    accounts = get_organisation_store()
    record = accounts.authorise(folder, user_id)
    role = accounts.role_in(record.org_id, user_id)
    if role is not Role.OWNER:
        raise AuthorizationFailed("Only an owner of the project's workspace can do this", role=str(role))
    return record


def _project_id(name: str) -> int | None:
    try:
        return ProjectRepository.open(project_root(name)).project_id
    except NotFound:  # deleted a moment ago: the event still goes out
        return None


def set_archived(name: str, user_id: int, archived: bool) -> None:
    record = require_owner(name, user_id)
    project_id = _project_id(record.name)
    get_organisation_store().set_archived(record.name, archived)
    _tell("project.archived" if archived else "project.unarchived", record, project_id)


def _tell(action: str, record: ProjectRecord, project_id: int | None) -> None:
    events.emit(
        action,
        org_id=record.org_id,
        project_id=project_id,
        target=record.name,
        project_folder=record.name,
    )


def set_visibility(name: str, user_id: int, visibility: Visibility) -> None:
    record = require_owner(name, user_id)
    project_id = _project_id(record.name)
    get_organisation_store().set_visibility(record.name, visibility)
    events.emit(
        "project.visibility",
        org_id=record.org_id,
        project_id=project_id,
        target=record.name,
        project_folder=record.name,
        visibility=visibility,
    )


def transfer(name: str, user_id: int, target: ProjectTransfer) -> Organisation:
    """Move the project to an organisation the caller owns, or to a person's personal workspace."""
    record = require_owner(name, user_id)
    accounts = get_organisation_store()
    if target.org is not None:
        org = accounts.organisation_by_slug(target.org)
        role = accounts.role_in(org.org_id, user_id)
        if role is None:
            raise NotFound("Workspace not found", org=target.org)
        if role is not Role.OWNER:
            raise AuthorizationFailed("You can only transfer to a workspace you own", org=target.org)
    else:
        account = get_account_store().named(target.user or "")
        if account is None:
            raise NotFound("No such account", user=target.user)
        org = accounts.personal_organisation(account.id, account.username)
    if org.org_id == record.org_id:
        raise ValidationFailed("The project already belongs there", org=org.slug)
    project_id = _project_id(record.name)
    accounts.transfer_project(record.name, org.org_id)
    events.emit(
        "project.transferred",
        org_id=record.org_id,
        project_id=project_id,
        target=record.name,
        project_folder=record.name,
        to=org.slug,
    )
    return org


def delete(name: str, user_id: int) -> None:
    """Remove the project, its media and every annotation, for good."""
    record = require_owner(name, user_id)
    removal = removal_of(record.name)
    if name not in (record.name, removal.repo.project.info().name):  # found by a name that was cleaned
        raise NotFound("Project not found", project=name[:80])
    project_id = removal.repo.project_id
    left: FolderLeft | None = None
    try:
        removal.carry_out()
    except FolderLeft as exc:  # the project is gone all the same
        left = exc
    except StorageUnavailable:
        if not record.archived and removal.repo.project.is_archived():
            _tell("project.archived", record, project_id)
        raise
    _tell("project.deleted", record, project_id)
    if left is not None:
        raise left
