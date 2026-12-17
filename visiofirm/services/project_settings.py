"""A project's settings and lifecycle, shared by the settings page, the API and the agent tools.

General settings, classes and the annotation layout need write access. The
lifecycle -- visibility, archive, transfer, delete -- needs an owner of the
project's organisation, and works on an archived project: that is how it is
unarchived, handed over or removed.
"""

from __future__ import annotations

import shutil

from visiofirm import events, settings_store
from visiofirm.api.deps import authorise_project, project_root
from visiofirm.db.accounts import Organisation, ProjectRecord, Role, Visibility, get_account_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.schemas import (
    AnnotationStyleConfig,
    AnnotatorSettings,
    PreannotationDefaults,
    ProjectSettings,
    ProjectSettingsUpdate,
    ProjectTransfer,
    changed,
)
from visiofirm.services import guide, workflow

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
    accounts = get_account_store()
    record = accounts.authorise(repo.folder, user_id)
    org = accounts.organisation(record.org_id)
    info = repo.info()
    return ProjectSettings(
        project=repo.folder,
        name=info.name,
        description=info.description,
        labeling_guide=repo.labeling_guide(),
        setup_type=info.setup_type,
        media=info.setup_type.media,
        classes=repo.classes(),
        annotation_style=info.annotation_style,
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


def update(repo: ProjectRepository, user_id: int, changes: ProjectSettingsUpdate) -> None:
    """Apply what ``changes`` sets. ``repo`` was opened for writing."""
    if changes.labeling_guide is not None:
        guide.write(repo, user_id, changes.labeling_guide)
    if changes.name is not None or changes.description is not None:
        name = changes.name.strip() if changes.name is not None else None
        if name == "":
            raise ValidationFailed("A project needs a name")
        repo.set_details(name=name, description=changes.description)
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
                "This kind of project keeps one annotation per image", setup_type=str(repo.setup_type)
            )
        settings_store.put("project", repo.project_id, workflow.WORKFLOW_KEY, rules.model_dump())


def set_style(repo: ProjectRepository, changes: AnnotationStyleConfig) -> None:
    """Change the parts of the annotation layout that ``changes`` carries, each as a whole."""
    current = AnnotationStyleConfig.model_validate(repo.info().annotation_style or {})
    repo.set_annotation_style(changed(current, changes).model_dump(exclude_none=True))


def require_owner(name: str, user_id: int) -> ProjectRecord:
    """The project, if this caller owns its organisation and may write with this token."""
    folder = project_root(name).name
    authorise_project(folder, user_id, write=True, action="admin")
    accounts = get_account_store()
    record = accounts.authorise(folder, user_id)
    role = accounts.role_in(record.org_id, user_id)
    if role is not Role.OWNER:
        raise AuthorizationFailed("Only an owner of the project's organisation can do this", role=str(role))
    return record


def _project_id(name: str) -> int | None:
    try:
        return ProjectRepository.open(project_root(name)).project_id
    except Exception:  # noqa: BLE001 - the event still goes out without a project id
        return None


def set_archived(name: str, user_id: int, archived: bool) -> None:
    record = require_owner(name, user_id)
    project_id = _project_id(record.name)
    get_account_store().set_archived(record.name, archived)
    events.emit(
        "project.archived" if archived else "project.unarchived",
        org_id=record.org_id,
        project_id=project_id,
        target=record.name,
        project_folder=record.name,
    )


def set_visibility(name: str, user_id: int, visibility: Visibility) -> None:
    record = require_owner(name, user_id)
    project_id = _project_id(record.name)
    get_account_store().set_visibility(record.name, visibility)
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
    accounts = get_account_store()
    if target.org is not None:
        org = accounts.organisation_by_slug(target.org)
        role = accounts.role_in(org.org_id, user_id)
        if role is None:
            raise NotFound("Organisation not found", org=target.org)
        if role is not Role.OWNER:
            raise AuthorizationFailed("You can only transfer to an organisation you own", org=target.org)
    else:
        account = accounts.by_username(target.user) or accounts.by_email(target.user)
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
    root = project_root(record.name)
    repo = ProjectRepository.open(root)
    project_id = repo.project_id
    repo.delete()
    shutil.rmtree(root, ignore_errors=True)
    if root.exists():
        raise Conflict("Project folder is still in use", project=record.name)
    events.emit(
        "project.deleted",
        org_id=record.org_id,
        project_id=project_id,
        target=record.name,
        project_folder=record.name,
    )
