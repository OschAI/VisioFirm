"""Project persistence.

Every read and write for one project, expressed in SQLAlchemy Core so the same
statements run on SQLite and PostgreSQL. A repository is a project id plus the
folder its media lives in: cheap to construct, safe to hold per request.
"""

from __future__ import annotations

from collections.abc import Collection
from contextlib import AbstractContextManager, suppress
from copy import copy
from pathlib import Path
from typing import Self

from sqlalchemy import delete, insert, select, update
from sqlalchemy.sql import ColumnElement

from visiofirm.annotypes import ProjectTask
from visiofirm.db import settings as settings_store
from visiofirm.db.activity import Activity
from visiofirm.db.annotation_sets import AnnotationSets
from visiofirm.db.annotations import Annotations
from visiofirm.db.answers import Answers
from visiofirm.db.blobs import Blobs
from visiofirm.db.class_tallies import ClassTallies
from visiofirm.db.classes import Classes
from visiofirm.db.comments import Comments
from visiofirm.db.commits import Commits
from visiofirm.db.depth import DepthMaps
from visiofirm.db.embeddings import Embeddings
from visiofirm.db.engine import connection, is_sqlite, transaction
from visiofirm.db.evaluations import Evaluations
from visiofirm.db.flags import Flags
from visiofirm.db.image_browser import ImageBrowser
from visiofirm.db.images import Images
from visiofirm.db.ocr_text import OcrText
from visiofirm.db.predictions import Predictions
from visiofirm.db.projects import ProjectDetails
from visiofirm.db.records import ProjectInfo, project_info
from visiofirm.db.refs import Refs
from visiofirm.db.saves import Saves
from visiofirm.db.scope import AnyTable, ProjectScope
from visiofirm.db.statistics import Statistics
from visiofirm.db.tables import agent_session, project
from visiofirm.db.tasks import Tasks, insert_preset_task
from visiofirm.db.tokens import forget_project
from visiofirm.db.tracks import Tracks
from visiofirm.db.uncertainty import Uncertain
from visiofirm.db.videos import Videos
from visiofirm.domain import SetupType
from visiofirm.errors import AlreadyStored, Conflict, NotFound, ValidationFailed

OWNER_FILE = ".visiofirm-project"  # in a project's folder: whose it is


class ProjectRepository:
    """Every read and write for a single project."""

    def __init__(self, project_id: int, root: str | Path) -> None:
        self.project_scope = ProjectScope(project_id, Path(root))

    @property
    def project_id(self) -> int:
        return self.project_scope.project_id

    @property
    def root(self) -> Path:
        return self.project_scope.root

    @property
    def folder(self) -> str:
        return self.root.name

    @property
    def bound_task(self) -> ProjectTask | None:
        """The task this repository is bound to, if any (see :class:`ProjectScope`)."""
        return self.project_scope.bound_task

    @property
    def setup_type(self) -> SetupType:
        return self.project_scope.setup_type

    # --------------------------------------------------------- its features
    @property
    def project(self) -> ProjectDetails:
        return ProjectDetails(self.project_scope)

    @property
    def tasks(self) -> Tasks:
        return Tasks(self.project_scope)

    @property
    def classes(self) -> Classes:
        return Classes(self.project_scope)

    @property
    def images(self) -> Images:
        return Images(self.project_scope)

    @property
    def browser(self) -> ImageBrowser:
        return ImageBrowser(self.project_scope)

    @property
    def depth(self) -> DepthMaps:
        return DepthMaps(self.project_scope)

    @property
    def embeddings(self) -> Embeddings:
        return Embeddings(self.project_scope)

    @property
    def annotations(self) -> Annotations:
        return Annotations(self.project_scope)

    @property
    def predictions(self) -> Predictions:
        return Predictions(self.project_scope)

    @property
    def sets(self) -> AnnotationSets:
        return AnnotationSets(self.project_scope)

    @property
    def text(self) -> OcrText:
        return OcrText(self.project_scope)

    @property
    def videos(self) -> Videos:
        return Videos(self.project_scope)

    @property
    def tracks(self) -> Tracks:
        return Tracks(self.project_scope)

    @property
    def answers(self) -> Answers:
        return Answers(self.project_scope)

    @property
    def saves(self) -> Saves:
        return Saves(self.project_scope)

    @property
    def flags(self) -> Flags:
        return Flags(self.project_scope)

    @property
    def comments(self) -> Comments:
        return Comments(self.project_scope)

    @property
    def commits(self) -> Commits:
        return Commits(self.project_scope)

    @property
    def refs(self) -> Refs:
        return Refs(self.project_scope)

    @property
    def blobs(self) -> Blobs:
        return Blobs(self.project_scope)

    @property
    def statistics(self) -> Statistics:
        return Statistics(self.project_scope)

    @property
    def evaluations(self) -> Evaluations:
        return Evaluations(self.project_scope)

    @property
    def class_tallies(self) -> ClassTallies:
        return ClassTallies(self.project_scope)

    @property
    def uncertain(self) -> Uncertain:
        return Uncertain(self.project_scope)

    @property
    def activity(self) -> Activity:
        return Activity(self.project_scope)

    @property
    def live(self) -> Self:
        """The project as it is today, which this is: see :class:`~visiofirm.annotypes.ExportSource`."""
        return self

    # ------------------------------------------------------------------ setup
    @classmethod
    def create(
        cls,
        root: str | Path,
        *,
        name: str,
        setup_type: SetupType,
        org_id: int,
        description: str = "",
        created_by: int | None = None,
    ) -> ProjectRepository:
        """Register a new project owned by ``org_id`` and create its folder.

        In this order: nobody would know of a folder without a row, and its name could not be taken again.
        """
        root = Path(root)
        said = {
            "folder": root.name,
            "name": name,
            "org_id": org_id,
            "created_by": created_by,
            "description": description,
            "setup_type": str(setup_type),
        }
        with transaction() as conn:
            unused = {"id": settings_store.unused_project_id()} if is_sqlite(conn) else {}
            new = insert(project).values(**said, **unused).returning(project.c.id)
            try:
                project_id: int = conn.execute(new).scalar_one()
            except AlreadyStored:
                raise Conflict("A project with that name already exists", project=name) from None
            if setup_type.preset_type is not None:
                insert_preset_task(conn, project_id, setup_type)
        made = cls(project_id, root)
        empty = False
        try:
            root.mkdir(parents=True, exist_ok=True)
            empty = not any(root.iterdir())
            if empty:  # else what is there may be somebody else's
                (root / OWNER_FILE).write_text(made._owner(), encoding="utf-8")
        except OSError:
            made.delete()
            if empty:
                with suppress(OSError):
                    (root / OWNER_FILE).unlink(missing_ok=True)
                    root.rmdir()
            raise
        return made

    def _owner(self) -> str:
        """The id alone may come again, in another database."""
        return f"{self.project_id} {self.project.info().created_at}"

    def made_its_folder(self) -> bool:
        """Whether the folder was made for this project, so that all in it is its own; older ones do not say."""
        try:
            return (self.root / OWNER_FILE).read_text(encoding="utf-8") == self._owner()
        except (OSError, UnicodeDecodeError):
            return False

    @classmethod
    def open(cls, root: str | Path) -> ProjectRepository:
        """Open the project stored in ``root``, by its folder name."""
        root = Path(root)
        with connection() as conn:
            row = conn.execute(select(project.c.id).where(project.c.folder == root.name)).first()
        if row is None:
            raise NotFound("Project not found", project=root.name)
        return cls(row[0], root)

    @classmethod
    def catalogue(cls) -> list[tuple[str, ProjectInfo]]:
        """Every project on the install, newest first.

        Unscoped by design: this serves local scripting and the dashboard,
        which filters by membership afterwards. API routes never call it.
        """
        newest_first = select(project).order_by(project.c.created_at.desc(), project.c.id.desc())
        with connection() as conn:
            rows = conn.execute(newest_first).mappings().all()
        return [(row["folder"], project_info(row, with_style=False)) for row in rows]

    @classmethod
    def of(cls, source: ProjectRepository | str | Path) -> ProjectRepository:
        """Accept a repository or the folder one lives in.

        The scripting helpers take "a project" loosely, and this is the one
        place that difference is resolved.
        """
        if isinstance(source, cls):
            return source
        if isinstance(source, (str, Path)):
            return cls.open(source)
        raise ValidationFailed("Expected a project or its folder", got=type(source).__name__)

    @property
    def images_dir(self) -> Path:
        return self.root / "images"

    @property
    def videos_dir(self) -> Path:
        return self.root / "videos"

    def delete(self) -> None:
        """Remove the project row and what names it without a foreign key; cascades take the rest.

        Whoever is saving something in it is waited for: they need the project's row until they are done.
        """
        with self.project_scope.changing_objects() as conn:
            self.project_scope.lock_videos(conn)
            # A conversation is its user's, not the project's: one that deletes the
            # project it was about must still be there to report it.
            about_it = agent_session.c.project_id == self.project_id
            conn.execute(update(agent_session).where(about_it).values(project_id=None))
            settings_store.forget_project_conn(conn, self.project_id)
            forget_project(conn, self.root.name)
            conn.execute(delete(project).where(project.c.id == self.project_id))

    def is_version(self) -> bool:
        """Whether this is the project as an earlier commit has it."""
        return False

    # ------------------------------------------------------------ scoping
    def in_scope(self, table: AnyTable) -> ColumnElement[bool]:
        """Rows of the bound task; unbound, of every task not archived."""
        return self.project_scope.in_scope(table)

    def columns_once(self) -> AbstractContextManager[None]:
        """Writes to many images: refresh their column values together at the end, not at each write."""
        return self.project_scope.columns_once()

    def mark_changed(self, image_ids: Collection[int]) -> None:
        """After a write to these images' annotations that did not go through this class."""
        self.project_scope.mark_changed(image_ids)

    def for_task(self, task: ProjectTask | str) -> Self:
        """The same project -- or the same snapshot of it -- bound to one task (by record or key)."""
        bound = copy(self)
        chosen = self.tasks.named(task) if isinstance(task, str) else task
        bound.project_scope = self.project_scope.for_task(chosen)
        return bound
