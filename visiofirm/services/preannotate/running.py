"""Pre-annotating a project: its pictures one after the other, stored as predictions of one run."""

from __future__ import annotations

import collections
import logging
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from pydantic import JsonValue

from visiofirm import events
from visiofirm.annotypes import AnnotationType
from visiofirm.core import actor
from visiofirm.core.frame_address import is_frame
from visiofirm.core.pictures import read_rgb
from visiofirm.core.scratch import disk_is_full
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import NO_FILES, NO_MODEL, InferenceFailed, ValidationFailed, VisioFirmError
from visiofirm.inference import depth
from visiofirm.inference.detection import Found
from visiofirm.inference.registry import resolve_ocr
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import abilities, runs
from visiofirm.services.annotating import rejecting
from visiofirm.services.depth.lifting import lift_object
from visiofirm.services.jobs import Job, JobBackend, JobHandle, Right
from visiofirm.services.preannotate.choosing import Lift, Look, choose, looking, weight_origin
from visiofirm.services.preannotate.prompting import prompting
from visiofirm.services.preannotate.results import fitting_schema
from visiofirm.services.queue import QueueUnavailable
from visiofirm.services.scenes.support import require_photographs
from visiofirm.services.skipping import NAMED, Skipped
from visiofirm.storage import BorrowedFiles

logger = logging.getLogger(__name__)


def pending_images(repo: ProjectRepository) -> list[tuple[int, str]]:
    """Images with neither human annotations nor predictions yet.

    Virtual video-frame paths (``clip.mp4#12``) are excluded: they are database
    rows, not files on disk.
    """
    statuses = {s.image_id: s for s in repo.browser.statuses()}
    return [
        (image.image_id, image.path)
        for image in repo.images.all()
        if not is_frame(image.path)
        and (s := statuses.get(image.image_id)) is not None
        and not s.annotated
        and not s.predicted
    ]


def scoped_images(repo: ProjectRepository, filenames: Sequence[str]) -> list[tuple[int, str]]:
    """The named images, in the order given; unknown names are an error."""
    by_name = {Path(r.path).name: r for r in repo.images.all() if not is_frame(r.path)}
    missing = [n for n in filenames if n not in by_name]
    if missing:
        raise ValidationFailed("Images not in project", images=missing[:20], count=len(missing))
    return [(by_name[n].image_id, by_name[n].path) for n in dict.fromkeys(filenames)]


def run_parameters(request: PreannotateRequest) -> dict[str, JsonValue]:
    """What a pre-annotation run was asked to do, with the image list counted rather than stored."""
    data: dict[str, JsonValue] = request.model_dump(mode="json", exclude_none=True, exclude={"images"})
    if request.images:
        data["images"] = len(request.images)
    return data


def _with_engine(request: PreannotateRequest, jobs: JobBackend) -> PreannotateRequest:
    """The request with the OCR engine it reads with, if all workers have one: each would choose by its own."""
    if request.engine != "auto" or jobs.workers("preannotate") is None:
        return request
    shared = abilities.ocr_installed(jobs)
    return request.model_copy(update={"engine": shared[0]}) if shared else request


def _origin(request: PreannotateRequest, kind: AnnotationType, jobs: JobBackend) -> str | None:
    """What the run's suggestions are told by, without loading its model; None while only a worker can say."""
    if kind.key == "text_region":
        if request.engine == "auto" and jobs.workers("preannotate") is not None:
            return None
        return f"model:{resolve_ocr(request.engine)}"
    if kind.kind is AnnotationKind.MASK and request.model.endswith(".pt"):
        return weight_origin(request.model)  # `choose` would load the weight to know its kind
    return choose(request, kind).origin


def _require_right_to_replace(repo: ProjectRepository, image_ids: Sequence[int], origin: str | None) -> Right:
    """Emptying what other models suggested on more than one image is a reviewer's; returns the right it took.

    Where the model is not known, all suggestions count as another's.
    """
    there = repo.predictions.matching(AnnotationScope(image_ids=image_ids))
    losing = {one.image_id for one in there if one.origin != origin}
    reviews = rejecting.require_right(repo, losing, otherwise="Run the model on one image at a time")
    return "review" if reviews else "write"


def _settled(
    jobs: JobBackend, repo: ProjectRepository, request: PreannotateRequest
) -> tuple[PreannotateRequest, Right]:
    """The request as it will run, and the right it takes, which its person must still have when the job starts."""
    try:
        repo = repo.for_task(request.task or repo.tasks.current())
        kind = repo.tasks.current().type
        if kind.key == "text_region":
            request = _with_engine(request, jobs)
        if not request.images:
            return request, "write"  # it only adds
        origin = _origin(request, kind, jobs)
        targets = scoped_images(repo, request.images)
    except QueueUnavailable:
        raise
    except VisioFirmError:
        return request, "write"  # the job says what is wrong with it
    return request, _require_right_to_replace(repo, [image_id for image_id, _ in targets], origin)


def start_preannotation(
    jobs: JobBackend, repo: ProjectRepository, request: PreannotateRequest, user_id: int
) -> Job:
    """Run the model over the project's images in the background, as whoever asked."""
    request, right = _settled(jobs, repo, request)
    who = actor.for_user(user_id)

    def work(handle: JobHandle) -> dict[str, JsonValue]:
        with actor.acting_as(who):
            return run_preannotation(repo, request, handle)

    return jobs.submit(
        "preannotate",
        f"preannotate:{repo.folder}",
        work,
        # Lets a worker process pick this up; a closure cannot cross a process
        # boundary, so services.tasks rebuilds the run from this payload.
        payload={
            "project": repo.folder,
            "request": request.model_dump(mode="json"),
            "user_id": who.user_id,
            "actor_kind": who.kind,
            "session_id": who.session_id,
            "channel": who.channel,
        },
        project=repo.folder,
        right=right,
    )


def run_preannotation(
    repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle
) -> dict[str, JsonValue]:
    """Annotate the pending (or the named) images and store the results.

    ``request.images`` limits the run to those files -- annotated or not, with
    their earlier predictions replaced -- and ``request.classes`` /
    ``request.prompt_map`` choose what is asked for and how.
    """
    # One task at a time: the one named, else the first, whose pending images are its own.
    repo = repo.for_task(request.task or repo.tasks.current())
    kind = repo.tasks.current().type
    if kind.key == "text_region":
        from visiofirm.services.preannotate.text import run_ocr

        return run_ocr(repo, request, handle)
    if request.mode == "ocr":
        raise ValidationFailed("OCR pre-annotation only fills a text region task", type=kind.key)
    return _run_model(repo, kind, request, handle)


def _run_model(
    repo: ProjectRepository, kind: AnnotationType, request: PreannotateRequest, handle: JobHandle
) -> dict[str, JsonValue]:
    require_photographs(repo)
    classes = repo.classes.names()
    if not classes:
        raise ValidationFailed("Project has no classes to detect", project=repo.project.info().name)
    plan = prompting(classes, only=request.classes, prompt_map=request.prompt_map)
    choice = choose(request, kind)
    targets = targets_of(repo, request)
    if not targets:
        return Tally().report()
    schemas = repo.classes.schemas()
    with (
        depth.staying(device=request.device) if kind.kind is AnnotationKind.BOX3D else nullcontext(),
        looking(choice, request, kind, plan, _lifting(repo, request.device)) as look,
    ):

        def fitted(image: Image.Image, path: str) -> tuple[list[Annotation], int]:
            found, lost = look(image, path)
            return fitting_schema(found, schemas), lost

        run = Run.start(repo, request, choice.origin, choice.model, targets)
        tally = run.over(targets, fitted, handle)
    events.emit(
        "preannotation.completed",
        project_id=repo.project_id,
        run_id=run.run_id,
        model=Path(choice.model).name,
        processed=tally.processed,
        skipped=len(tally.skipped.names),
        predictions=tally.stored,
    )
    return tally.report()


def _lifting(repo: ProjectRepository, device: str) -> Lift:
    def lift(path: str, one: Found) -> Annotation | None:
        """A metric box fitted to the depth inside the object's mask.

        An object with no usable depth -- too small, or on sky -- is dropped
        rather than failing the image, whose depth map is estimated once.
        """
        if one.mask is None or not one.mask.any():
            return None
        try:
            box3d = lift_object(repo, path, one.mask, device=device)
        except NO_MODEL:
            raise
        except (InferenceFailed, ValidationFailed) as exc:
            logger.debug("No 3D box for %r: %s", one.label, exc)
            return None
        return Annotation(one.label, AnnotationKind.BOX3D, box3d=box3d, confidence=one.score)

    return lift


def targets_of(repo: ProjectRepository, request: PreannotateRequest) -> list[tuple[int, str]]:
    return scoped_images(repo, request.images) if request.images else pending_images(repo)


@dataclass(slots=True)
class Tally:
    """What a run did, so a caller (an agent, say) can report it without reading back every prediction."""

    processed: int = 0
    stored: int = 0
    left_out: int = 0
    skipped: Skipped = field(default_factory=Skipped)
    by_class: collections.Counter[str] = field(default_factory=collections.Counter)

    def report(self) -> dict[str, JsonValue]:
        return {
            "processed": self.processed,
            "skipped": len(self.skipped.names),
            "skipped_images": [*self.skipped.names[:NAMED]],
            "skipped_reasons": dict(self.skipped.reasons.most_common()),
            "predictions": self.stored,
            "left_out": self.left_out,
            "by_class": dict(self.by_class.most_common()),
        }


@dataclass(frozen=True, slots=True)
class Run:
    """One recorded run: every prediction it stores carries its id."""

    repo: ProjectRepository
    origin: str
    run_id: str
    replaces: bool

    @classmethod
    def start(
        cls,
        repo: ProjectRepository,
        request: PreannotateRequest,
        origin: str,
        model: str,
        targets: Sequence[tuple[int, str]],
    ) -> Run:
        if request.images:  # another model may have come first while the job waited
            _require_right_to_replace(repo, [image_id for image_id, _ in targets], origin)
        made = runs.create_run(
            repo,
            kind="preannotate",
            model=model,
            parameters=run_parameters(request),
            origin=origin,
            task_id=repo.tasks.current().task_id,
            user_id=actor.current().user_id,
        )
        return cls(repo, origin, made.id, replaces=bool(request.images))

    def over(self, targets: Sequence[tuple[int, str]], look: Look, handle: JobHandle) -> Tally:
        """Each picture in turn; one that fails is skipped, unless the next would fail as well."""
        tally = Tally()
        with BorrowedFiles() as files:
            for index, (image_id, path) in enumerate(targets, start=1):
                handle.raise_if_cancelled()
                try:
                    image = read_rgb(files.path(path))
                    self._store(image_id, *look(image, path), tally)
                except (*NO_FILES, *NO_MODEL):
                    raise
                except Exception as exc:
                    if disk_is_full(exc):  # and the next image's boxes would find no room either
                        raise
                    logger.exception("Pre-annotation failed for %s", path)
                    tally.skipped.add(handle.job, Path(path).name, exc)
                handle.progress(
                    index / len(targets) * 100,
                    f"{index}/{len(targets)} images",
                    done=index,
                    total=len(targets),
                    items="images",
                )
        tally.skipped.tell(handle, len(targets))
        return tally

    def _store(self, image_id: int, found: list[Annotation], lost: int, tally: Tally) -> None:
        tally.stored += self.repo.predictions.put(
            {image_id: found}, origin=self.origin, run_id=self.run_id, replace=self.replaces
        )
        tally.by_class.update(a.label for a in found)
        tally.left_out += lost
        tally.processed += 1
