"""The sample project: pictures to practise on, some already labelled, the others with suggestions stored.

Nothing here runs a model, so it works on an install without the model stack.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

from visiofirm import preferences
from visiofirm.accounts.access import open_project
from visiofirm.accounts.user import User
from visiofirm.core.actor import require_every_project
from visiofirm.db import settings as settings_store
from visiofirm.db.engine import atomic
from visiofirm.db.organisations import Organisation, get_organisation_store
from visiofirm.db.projects import folder_marked
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, SetupType
from visiofirm.errors import Conflict
from visiofirm.schemas.projects import ProjectCreate, SampleProject, SampleProjectCreate
from visiofirm.services import runs
from visiofirm.services.annotating import proposals, saving
from visiofirm.services.jobs import JobBackend
from visiofirm.services.media.placing import add_images, placing
from visiofirm.services.project_creation import create_project
from visiofirm.services.sample_images import CLASSES, SCENES, SIZE, Item, draw

NAME = "Sample project"
DESCRIPTION = "Drawings of a harbour to practise on. Delete it whenever you like."
# The project's own setting that says it is a sample: a name can be anybody's.
_MARK = "sample"


def one_at_a_time(user_id: int) -> None:
    """Make this person's other requests for a sample wait until the caller's transaction ends.

    On SQLite an ``atomic`` block is the only writer already.
    """
    get_account_store().hold([user_id])


def existing(user_id: int, org_id: int) -> str | None:
    """The folder of the sample project this person made in the workspace, unless they archived it."""
    return folder_marked(_MARK, made_by=user_id, org_id=org_id)


def is_sample(repo: ProjectRepository) -> bool:
    return settings_store.get("project", repo.project_id, _MARK) is True


def _annotation(item: Item) -> Annotation:
    return Annotation(label=item.label, kind=AnnotationKind.RECT, box=item.box, confidence=item.confidence)


def fill(repo: ProjectRepository) -> None:
    """Draw the pictures into a new project, with their annotations and suggestions, and mark it as a sample."""
    paths = {scene.filename: str((repo.images_dir / scene.filename).resolve()) for scene in SCENES}
    with placing(repo) as placed:
        for scene in SCENES:
            place = Path(paths[scene.filename])
            if placed.announce(place):
                placed.origins[place] = None
                draw(scene).save(place)
        add_images(repo, placed, [(path, *SIZE) for path in paths.values()])
    images = repo.images.by_path()
    run = runs.create_run(repo, kind="import", model="Sample suggestions", origin="import")
    for scene in SCENES:
        image_id = images[paths[scene.filename]].image_id
        found = [_annotation(item) for item in scene.items]
        if scene.done:
            saving.save_annotations(repo, image_id, [replace(a, confidence=None) for a in found])
        else:
            suggested = [a for a in found if a.confidence is not None]
            proposals.put_predictions(repo, image_id, suggested, run_id=run.id)
    # Its folder carries the person's number, to be theirs alone; the title need not.
    repo.project.update(name=NAME)
    settings_store.put("project", repo.project_id, _MARK, True)


def create_sample_project(body: SampleProjectCreate, user: User, jobs: JobBackend) -> SampleProject:
    """The sample of this person in the workspace; made unless they have it already."""
    require_every_project("This token is limited to existing projects")
    orgs = get_organisation_store()
    if body.org:
        org = orgs.organisation_by_slug(body.org)
    else:
        working_in = preferences.load(user.id).workspace
        mine = (org for org, _role in orgs.organisations_for(user.id) if org.slug == working_in)
        org = next(mine, None) or orgs.personal_organisation(user.id, user.username)
    made: ProjectRepository | None = None
    try:
        # Seen by the others only once it is filled, and gone whole if that fails.
        with atomic():
            one_at_a_time(user.id)
            folder = existing(user.id, org.org_id)
            if folder is not None:
                return SampleProject(project=folder, created=False)
            made = _create(user, org, jobs)
            fill(made)
    except Exception:
        if made is not None:
            shutil.rmtree(made.root, ignore_errors=True)
        raise
    return SampleProject(project=made.folder, created=True)


def _create(user: User, org: Organisation, jobs: JobBackend) -> ProjectRepository:
    """An empty project in the first free folder of this person's own."""
    first = f"{NAME} {user.id}"
    name, number = first, 1
    while True:
        wanted = ProjectCreate(
            name=name,
            description=DESCRIPTION,
            setup_type=SetupType.BOUNDING_BOX,
            classes=list(CLASSES),
            org=org.slug,
        )
        try:
            create_project(wanted, user, jobs)
        except Conflict:
            # One they archived, or another project, is there.
            number += 1
            name = f"{first} {number}"
        else:
            return open_project(name, user, write=True)
