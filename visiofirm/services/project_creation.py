"""Making a project: its organisation, its tasks and classes, and what an upload brings."""

from __future__ import annotations

import json

from pydantic import ValidationError

from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import User
from visiofirm.config import get_settings
from visiofirm.core.actor import require_every_project, require_scope
from visiofirm.core.fields import AttributeDef, parse_attribute_schema
from visiofirm.db.engine import at_one_moment, transaction
from visiofirm.db.organisations import Organisation, Role, get_organisation_store
from visiofirm.db.project_schema import store_initial_document
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import AuthorizationFailed, Conflict, ValidationFailed
from visiofirm.schemas.labels import SchemaUpdate, TemplateOut
from visiofirm.schemas.projects import AnnotationStyleConfig, ProjectCreate, ProjectDetail
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services import abilities, annotation_tasks, templates
from visiofirm.services.imports.upload import take_in
from visiofirm.services.jobs import JobBackend
from visiofirm.services.media import placing
from visiofirm.services.project_names import is_taken
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.scenes import support
from visiofirm.services.uploads import UploadArea


@at_one_moment()
def detail(repo: ProjectRepository, org: str, role: Role) -> ProjectDetail:
    """The project for somebody with this role in the organisation it belongs to."""
    info = repo.project.info()
    totals = repo.statistics.totals()
    style = info.annotation_style
    return ProjectDetail(
        name=info.name,
        description=info.description,
        setup_type=info.setup_type,
        created_at=info.created_at,
        image_count=totals.images,
        annotated_count=totals.annotated,
        classes=repo.classes.names() if repo.tasks.all() else [],
        tasks=annotation_tasks.list_tasks(repo),
        annotation_style=None if style is None else AnnotationStyleConfig.model_validate(style),
        org=org,
        role=str(role),
    )


def unique_name(base: str = "Project") -> str:
    taken = is_taken(get_settings().projects_dir)
    name, counter = base, 1
    while taken(name):
        name, counter = f"{base}_{counter}", counter + 1
    return name


# The preset whose only task is of this type.
_ONE_TASK = {
    "box": SetupType.BOUNDING_BOX,
    "obb": SetupType.ORIENTED_BOUNDING_BOX,
    "polygon": SetupType.SEGMENTATION,
    "classification": SetupType.CLASSIFICATION,
    "text_region": SetupType.OCR,
    "mask": SetupType.SEMANTIC_SEGMENTATION,
    "box3d": SetupType.BOUNDING_BOX_3D,
    "keypoints": SetupType.VIDEO_KEYPOINTS,
}
_ONE_VIDEO_TASK = {"polygon": SetupType.VIDEO_SEGMENTATION, "keypoints": SetupType.VIDEO_KEYPOINTS}


def _setup_of(template: TemplateOut) -> SetupType:
    """The project type a template makes, when the request names none."""
    if template.media == "scene":
        return SetupType.SCENE_3D
    tasks = template.document.tasks
    alike = len({task.type for task in tasks}) == 1
    if template.media == "video":
        detection = SetupType.VIDEO_DETECTION
        return _ONE_VIDEO_TASK.get(tasks[0].type, detection) if alike else detection
    return _ONE_TASK.get(tasks[0].type, SetupType.MULTI_TASK) if len(tasks) == 1 else SetupType.MULTI_TASK


def _setup_type(body: ProjectCreate, template: TemplateOut | None) -> SetupType:
    if template is None:
        if body.setup_type is None:
            raise ValidationFailed("Name a setup_type, or a template")
        return body.setup_type
    if body.setup_type is None:
        return _setup_of(template)
    if body.setup_type.media != template.media:
        raise ValidationFailed(
            "The template's media does not match the project type",
            template=body.template,
            media=template.media,
        )
    return body.setup_type


def _place(body: ProjectCreate, user: User) -> tuple[Organisation, Role]:
    """The organisation the project will belong to, and the caller's role there."""
    orgs = get_organisation_store()
    if not body.org:
        return orgs.personal_organisation(user.id, user.username), Role.OWNER
    org = orgs.organisation_by_slug(body.org)
    role = orgs.role_in(org.org_id, user.id)
    if role is None or not role.can_write:
        raise AuthorizationFailed("You cannot create projects here", org=body.org)
    return org, role


def _apply_template(repo: ProjectRepository, template: TemplateOut, user_id: int) -> None:
    """The template's tasks, in place of the empty one a preset starts with."""
    repo.tasks.clear()
    document = template.document.model_copy(update={"media": repo.setup_type.media, "setup_type": None})
    change = SchemaUpdate(document=document, confirm=True, strategy="archive")
    apply_schema(repo, change, user_id=user_id, jobs=None, initial=True)


def _set_language(repo: ProjectRepository, language: str | None) -> None:
    """The language an OCR project's text is in when nothing else says so."""
    from visiofirm.annotypes.ocr import TextRegionConfig

    try:
        options = TextRegionConfig(language=language or "en").model_dump()
    except ValidationError as exc:
        raise ValidationFailed("Not a valid BCP-47 language code", language=language) from exc
    repo.tasks.update(repo.tasks.current().key, config=json.dumps(options))


def _set_attributes(repo: ProjectRepository, name: str, attributes: list[AttributeDef]) -> None:
    made = repo.classes.schema(name)
    checked = parse_attribute_schema(attributes, media=repo.setup_type.media)
    repo.classes.set_schema(name, attributes=checked, skeleton=made.skeleton, hotkey=made.hotkey)


def _set_up(repo: ProjectRepository, body: ProjectCreate, template: TemplateOut | None, user_id: int) -> None:
    """The new project's tasks, classes, first schema version and folders."""
    if template is not None:
        _apply_template(repo, template, user_id)
    else:
        for task in body.tasks or []:
            annotation_tasks.add_task(repo, task)
        repo.classes.add(body.classes)
        for name, attributes in body.attributes.items():
            _set_attributes(repo, name, attributes)
        if repo.setup_type.is_ocr and repo.tasks.all():
            _set_language(repo, body.ocr_language)
    document = read_schema(repo)
    with transaction() as conn:
        store_initial_document(conn, repo.project_id, document, created_by=user_id)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    if repo.setup_type.is_video:
        repo.videos_dir.mkdir(parents=True, exist_ok=True)


def create_project(body: ProjectCreate, user: User, jobs: JobBackend) -> ProjectDetail:
    """A new project of this person's, with an upload imported into it when one is given."""
    require_scope("write")
    require_every_project("This token is limited to existing projects")
    template = templates.get_template(body.template, user_id=user.id) if body.template else None
    setup_type = _setup_type(body, template)
    org, role = _place(body, user)
    if setup_type.is_scene:
        support.require_support(abilities.missing_for_scenes(jobs))
    name = body.name or unique_name()
    root = project_root(name)
    # Both halves are checked: a folder can outlive its row after a failed
    # delete, and a row can outlive its folder if someone removes it by hand.
    if is_taken(root.parent)(root.name):
        raise Conflict("A project with that name already exists", project=name)

    repo = ProjectRepository.create(
        root,
        name=name,
        setup_type=setup_type,
        description=body.description,
        org_id=org.org_id,
        created_by=user.id,
    )
    rejected: list[RejectedFile] = []
    with placing.placing(repo, whole=True) as placed:
        _set_up(repo, body, template, user.id)
        area = UploadArea.open(body.upload_id, user.id) if body.upload_id else None
        if area:
            rejected = take_in(repo, area, placed, body.target_fps, up_axis=body.up_axis, jobs=jobs).rejected
    if area:
        area.discard()
    made = detail(repo, org.slug, role)
    if body.upload_id:
        made.rejected = rejected
    return made
