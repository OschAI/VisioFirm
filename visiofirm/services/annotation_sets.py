"""Several people annotating the same image, each on their own.

An image's final annotation (``annotation``) is what exports, versions and
every tool read. Beside it, each member of a shared project may keep their own
set of the image (``annotation_set``): independent passes that the Compare tab
matches against one another, and that a reviewer merges into the final set.

Blind mode, on by default, keeps the other sets' objects from a member until
they submit their own, so the passes stay independent. An owner of the
project's organisation -- who leads the work rather than doing a pass --
always sees every set. Merging into the final set needs the review
permission, as approving an image does.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from functools import partial
from itertools import combinations
from statistics import fmean

from visiofirm import events
from visiofirm.accounts.user import user_initials
from visiofirm.annotypes import AnnotationType, get_type
from visiofirm.annotypes.agreement import f1 as object_f1
from visiofirm.db.engine import after_commit, connection
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.project_schema import build_document
from visiofirm.db.records import AnnotationSetRecord, SetStatus
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.domain import Annotation, Media
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.annotations import AnnotationOut
from visiofirm.schemas.runs import PredictionRunOut
from visiofirm.schemas.sets import (
    AnnotationSetOut,
    AnnotationSets,
    CompareObject,
    CompareParticipant,
    Comparison,
    ImageHistory,
    PairAgreement,
    SavedAnnotation,
    SetStart,
    TaskAgreement,
)
from visiofirm.services import field_agreement, team, workflow
from visiofirm.services.agreement import Participant, compare
from visiofirm.services.annotation_checks import carried, check_new, check_required
from visiofirm.services.project_settings import annotator_settings


def _leads(repo: ProjectRepository, user_id: int) -> bool:
    accounts = get_organisation_store()
    record = accounts.project_record(repo.folder)
    return record is not None and accounts.role_in(record.org_id, user_id) is Role.OWNER


def _out(record: AnnotationSetRecord, user_id: int, *, hidden: bool) -> AnnotationSetOut:
    return AnnotationSetOut(
        id=record.set_id,
        owner_id=record.owner_id,
        owner=record.owner_name,
        initials=user_initials(record.owner_id),
        status=record.status,
        objects=record.objects,
        updated_at=record.updated_at.isoformat(),
        submitted_at=record.submitted_at.isoformat() if record.submitted_at else None,
        mine=record.owner_id == user_id,
        hidden=hidden,
    )


def list_sets(repo: ProjectRepository, image_id: int, user_id: int) -> AnnotationSets:
    records = repo.sets.of_image(image_id)
    blind = annotator_settings(repo).blind
    submitted = any(r.owner_id == user_id and r.status == "submitted" for r in records)
    sees_all = not blind or submitted or _leads(repo, user_id)
    return AnnotationSets(
        sets=[_out(r, user_id, hidden=not sees_all and r.owner_id != user_id) for r in records],
        blind=blind,
        can_review=team.can_review(repo, user_id),
    )


def _visible(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetOut:
    """The set, if the caller may see its objects; blind mode answers 404 otherwise."""
    record = repo.sets.get(set_id)
    listed = next(s for s in list_sets(repo, record.image_id, user_id).sets if s.id == set_id)
    if listed.hidden:
        raise NotFound("Annotation set not found", set_id=set_id)
    return listed


def supported(media: Media, kinds: Sequence[AnnotationType]) -> bool:
    """Whether several people may annotate each item of a project's tasks on their own, to be compared.

    Images only, and only when every task's objects can be matched one to one
    (boxes, polygons, an image's class). A label map, a video's frames and 3D
    boxes cannot, yet.
    """
    return media == "image" and bool(kinds) and all(kind.agreement for kind in kinds)


def supported_by(repo: ProjectRepository) -> bool:
    """:func:`supported`, for the project's own tasks."""
    return supported(repo.setup_type.media, [task.type for task in repo.tasks.all()])


def read_set(repo: ProjectRepository, set_id: int, user_id: int) -> tuple[AnnotationSetOut, list[Annotation]]:
    return _visible(repo, set_id, user_id), repo.sets.objects(set_id)


def create_set(repo: ProjectRepository, image_id: int, user_id: int, start: SetStart) -> AnnotationSetOut:
    """Start the caller's own set of an image: empty, from the predictions or from the final set."""
    if not supported_by(repo):
        raise ValidationFailed(
            "This kind of project keeps one annotation per image",
            setup_type=str(repo.setup_type),
        )
    with repo.project_scope.holding([image_id]):
        proposed = start == "predictions"
        seed = [] if start == "blank" else repo.annotations.of_image(image_id, predictions=proposed)
        record = repo.sets.create(image_id, user_id, seed)
        repo.saves.record(image_id, "started", record.objects, set_id=record.set_id)
    return _out(record, user_id, hidden=False)


def _owned(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetRecord:
    record = repo.sets.get(set_id)
    if record.owner_id != user_id:
        raise AuthorizationFailed("Only its annotator can change an annotation set", set_id=set_id)
    return record


def save_set(
    repo: ProjectRepository, set_id: int, user_id: int, annotations: list[Annotation], *, submit: bool
) -> AnnotationSetOut:
    image_id = _owned(repo, set_id, user_id).image_id
    status: SetStatus = "submitted" if submit else "draft"
    with repo.project_scope.holding([image_id]):
        before = repo.sets.get(set_id)
        check_new(repo, {image_id: annotations}, draft=False, there=partial(carried, repo))
        if submit:
            check_required(repo, annotations)
        record = repo.sets.replace(set_id, annotations, status=status)
        repo.saves.record(image_id, status, record.objects, set_id=set_id)
        refresh_agreement(repo, image_id)
        workflow.set_saved(repo, image_id, user_id, submitted=submit)
    if submit and before.status != "submitted":
        events.emit(
            "annotation_set.submitted",
            project_id=repo.project_id,
            image_id=image_id,
            set_id=set_id,
            objects=record.objects,
        )
    return _out(record, user_id, hidden=False)


def saves(repo: ProjectRepository, image_id: int, user_id: int, *, limit: int) -> ImageHistory:
    """The image's saves, newest first: of the final annotation and of every set."""
    sets = {s.id: s for s in list_sets(repo, image_id, user_id).sets}
    found = []
    for save in repo.saves.of_image(image_id, limit):
        own = sets.get(save.set_id) if save.set_id is not None else None
        found.append(
            SavedAnnotation(
                id=save.save_id,
                action=save.action,
                set_id=save.set_id,
                owner=own.owner if own else None,
                user=save.user_name,
                initials=user_initials(save.user_id),
                agent=(save.origin or "human") != "human",
                mine=save.user_id == user_id,
                hidden=own is not None and own.hidden,
                objects=save.objects,
                saved_at=save.saved_at.isoformat(),
            )
        )
    return ImageHistory(saves=found)


def deletable(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetRecord:
    """The set, if the caller may delete it: its annotator, or a reviewer."""
    record = repo.sets.get(set_id)
    if record.owner_id != user_id and not team.can_review(repo, user_id):
        raise AuthorizationFailed(
            "Only its annotator or a reviewer can delete an annotation set", set_id=set_id
        )
    return record


def delete_set(repo: ProjectRepository, set_id: int, user_id: int) -> None:
    image_id = deletable(repo, set_id, user_id).image_id
    with repo.project_scope.holding([image_id]):
        repo.sets.delete(set_id)
        refresh_agreement(repo, image_id)


# ---------------------------------------------------------------- comparison
FINAL = "final"
AI = "ai"
FINAL_SET = 0  # under which the final answers are kept, beside those of each set


def _participants(
    repo: ProjectRepository,
    image_id: int,
    records: list[AnnotationSetRecord],
    run_id: str | None = None,
) -> tuple[list[Participant], Participant | None]:
    """The submitted sets, and the predictions apart.

    The final annotation joins in when fewer than two people submitted: one
    pass checked against what was already approved is still worth a score.
    ``run_id`` narrows the model participant to one prediction run.
    """
    objects = repo.sets.objects_of_image(image_id)
    people = [
        Participant(f"set:{r.set_id}", objects.get(r.set_id, [])) for r in records if r.status == "submitted"
    ]
    final = repo.annotations.of_image(image_id, predictions=False)
    if len(people) < 2 and final:
        people.append(Participant(FINAL, final))
    predictions = repo.annotations.of_image(image_id, predictions=True)
    if run_id is not None:
        predictions = [p for p in predictions if p.run_id == run_id]
    return people, Participant(AI, predictions) if predictions else None


def _store_scores(
    repo: ProjectRepository, image_id: int, people: list[Participant], ai: Participant | None
) -> None:
    """The image's agreement, kept on it for the browser to show and filter on."""
    score_ai = compare([*people, ai]).agreement if ai and people else None
    repo.images.set_agreement(image_id, compare(people).agreement, score_ai)


def refresh_agreement(repo: ProjectRepository, image_id: int) -> None:
    """Work out again how far an image's sets agree, once nobody else is changing them."""
    with repo.project_scope.holding([image_id]):
        records = repo.sets.of_image(image_id)
        if records:
            _store_scores(repo, image_id, *_participants(repo, image_id, records))
        else:
            repo.images.forget_agreement([image_id])


def refresh_agreements(repo: ProjectRepository, image_ids: Collection[int]) -> None:
    """The same for many images that the caller holds.

    Few have sets, and comparing those is slow: that is done after the commit, one image at a time.
    """
    compared = repo.sets.images_with_any(image_ids)
    repo.images.forget_agreement(set(image_ids) - compared)

    def compare_again() -> None:
        for image_id in sorted(compared):
            refresh_agreement(repo, image_id)

    if compared:
        after_commit(compare_again)


def comparison(
    repo: ProjectRepository, image_id: int, user_id: int, *, with_ai: bool, run_id: str | None = None
) -> Comparison:
    """Every submitted set of the image, matched object by object. Blind mode
    keeps it from whoever may not see every set yet. ``run_id`` picks which
    prediction run counts as the model participant."""
    if any(s.hidden for s in list_sets(repo, image_id, user_id).sets):
        raise AuthorizationFailed("Submit your own annotation of this image to compare it", image_id=image_id)
    with repo.project_scope.holding([image_id]):
        records = repo.sets.of_image(image_id)
        _store_scores(repo, image_id, *_participants(repo, image_id, records))
    run = get_run(repo.project_scope, run_id) if run_id is not None else None
    people, ai = _participants(repo, image_id, records, run_id=run_id)
    shown = [*people, ai] if ai is not None and (with_ai or run is not None) else people
    result = compare(shown)
    stored = repo.browser.rows([image_id])[0]
    agreement_ai = stored.agreement_ai
    if run is not None:
        agreement_ai = _rounded(result.agreement) if ai is not None and people else None

    with connection() as conn:
        doc = build_document(conn, repo.project_scope)
        answers = repo.answers.by_set(conn, image_id)
    owners = {f"set:{record.set_id}": record for record in records}
    set_ids = {FINAL: FINAL_SET, **{key: record.set_id for key, record in owners.items()}}
    tasks = _task_agreements(repo, doc, shown)
    answered = {p.key: answers.get(set_ids[p.key], {}) for p in shown if p.key != AI}
    return Comparison(
        participants=[_described(participant.key, owners, run) for participant in shown],
        objects=[
            CompareObject(
                state=c.state(len(shown)),
                label=c.label(),
                iou=round(c.iou, 3),
                cer=c.transcription_cer(),
                members={key: AnnotationOut.from_domain(a) for key, a in c.members.items()},
                merged=AnnotationOut.from_domain(c.merged()),
            )
            for c in result.clusters
        ],
        pairwise=[PairAgreement(a=a, b=b, f1=round(f, 3)) for (a, b), f in result.pairwise.items()],
        agreement=stored.agreement,
        agreement_ai=agreement_ai,
        fields=field_agreement.compare_fields(doc.fields, answered, doc.field_weights),
        tasks=tasks,
    )


def _rounded(agreement: float | None) -> float | None:
    return None if agreement is None else round(agreement, 4)


def _described(
    key: str, owners: Mapping[str, AnnotationSetRecord], run: PredictionRunOut | None
) -> CompareParticipant:
    if key in owners:
        owner = owners[key]
        return CompareParticipant(key=key, name=owner.owner_name, initials=user_initials(owner.owner_id))
    if key == AI and run is not None:
        return CompareParticipant(key=key, name=f"Model · {run.model or run.kind}")
    return CompareParticipant(key=key, name="Final" if key == FINAL else "AI")


def _task_agreements(
    repo: ProjectRepository, doc: ProjectSchemaDocument, shown: Sequence[Participant]
) -> list[TaskAgreement]:
    """How far the participants agree on each task's objects, with what the document says of the task."""
    described = {task.key: task for task in doc.tasks}
    found = []
    for task in repo.tasks.all():
        about = described.get(task.key)
        found.append(
            TaskAgreement(
                task=task.key,
                metric=_metric_of(about.type) if about is not None else None,
                weight=about.agreement_weight if about is not None else 1.0,
                agreement=_task_agreement(task.task_id, shown),
            )
        )
    return found


def _metric_of(type_key: str) -> str | None:
    """The name of the measure a type of annotation is compared by; none of a type whose plugin is gone."""
    try:
        agreement = get_type(type_key).agreement
    except ValidationFailed:
        return None
    return agreement.name if agreement else None


def _task_agreement(task_id: int, shown: Sequence[Participant]) -> float | None:
    """The mean of every two participants; ``None`` with fewer, or when nobody drew anything."""
    drawn = [[a for a in participant.objects if a.task_id == task_id] for participant in shown]
    if len(drawn) < 2 or not any(drawn):
        return None
    return round(fmean(object_f1(one, other) for one, other in combinations(drawn, 2)), 4)
