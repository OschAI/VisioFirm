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

from collections.abc import Sequence

from sqlalchemy import select

from visiofirm import events
from visiofirm.annotypes import AnnotationType
from visiofirm.db.accounts import Role, get_account_store
from visiofirm.db.engine import connection
from visiofirm.db.repository import AnnotationSetRecord, ProjectRepository, SetStatus
from visiofirm.db.tables import annotation_save, as_utc, users
from visiofirm.domain import Annotation, Media
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.models.user import user_initials
from visiofirm.schemas import (
    AnnotationOut,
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
from visiofirm.services import field_agreement, history, workflow
from visiofirm.services.agreement import Participant, compare
from visiofirm.services.agreement import f1 as object_f1
from visiofirm.services.project_settings import annotator_settings


def _leads(repo: ProjectRepository, user_id: int) -> bool:
    accounts = get_account_store()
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
        updated_at=as_utc(record.updated_at).isoformat(),
        submitted_at=as_utc(record.submitted_at).isoformat() if record.submitted_at else None,
        mine=record.owner_id == user_id,
        hidden=hidden,
    )


def list_sets(repo: ProjectRepository, image_id: int, user_id: int) -> AnnotationSets:
    records = repo.annotation_sets(image_id)
    blind = annotator_settings(repo).blind
    submitted = any(r.owner_id == user_id and r.status == "submitted" for r in records)
    sees_all = not blind or submitted or _leads(repo, user_id)
    return AnnotationSets(
        sets=[_out(r, user_id, hidden=not sees_all and r.owner_id != user_id) for r in records],
        blind=blind,
        can_review=workflow.can_review(repo, user_id),
    )


def _visible(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetOut:
    """The set, if the caller may see its objects; blind mode answers 404 otherwise."""
    record = repo.annotation_set(set_id)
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
    return supported(repo.setup_type.media, [task.type for task in repo.tasks()])


def read_set(repo: ProjectRepository, set_id: int, user_id: int) -> tuple[AnnotationSetOut, list[Annotation]]:
    return _visible(repo, set_id, user_id), repo.set_annotations(set_id)


def create_set(repo: ProjectRepository, image_id: int, user_id: int, start: SetStart) -> AnnotationSetOut:
    """Start the caller's own set of an image: empty, from the predictions or from the final set."""
    if not supported_by(repo):
        raise ValidationFailed(
            "This kind of project keeps one annotation per image", setup_type=str(repo.setup_type)
        )
    seed = [] if start == "blank" else repo.annotations(image_id, predictions=start == "predictions")
    record = repo.create_annotation_set(image_id, user_id, seed)
    history.record(repo, image_id, "started", record.objects, set_id=record.set_id)
    return _out(record, user_id, hidden=False)


def _owned(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetRecord:
    record = repo.annotation_set(set_id)
    if record.owner_id != user_id:
        raise AuthorizationFailed("Only its annotator can change an annotation set", set_id=set_id)
    return record


def save_set(
    repo: ProjectRepository, set_id: int, user_id: int, annotations: list[Annotation], *, submit: bool
) -> AnnotationSetOut:
    before = _owned(repo, set_id, user_id)
    if submit:
        from visiofirm.services.annotating import check_required

        check_required(repo, annotations)
    status: SetStatus = "submitted" if submit else "draft"
    record = repo.replace_set_annotations(set_id, annotations, status=status)
    history.record(repo, record.image_id, status, record.objects, set_id=set_id)
    refresh_agreement(repo, record.image_id)
    workflow.set_saved(repo, record.image_id, user_id, submitted=submit)
    if submit and before.status != "submitted":
        events.emit(
            "annotation_set.submitted",
            project_id=repo.project_id,
            image_id=record.image_id,
            set_id=set_id,
            objects=record.objects,
        )
    return _out(record, user_id, hidden=False)


def saves(repo: ProjectRepository, image_id: int, user_id: int, *, limit: int) -> ImageHistory:
    """The image's saves, newest first: of the final annotation and of every set."""
    sets = {s.id: s for s in list_sets(repo, image_id, user_id).sets}
    statement = (
        select(annotation_save, users.c.first_name, users.c.last_name)
        .outerjoin(users, users.c.id == annotation_save.c.user_id)
        .where(annotation_save.c.image_id == image_id)
        .order_by(annotation_save.c.id.desc())
        .limit(limit)
    )
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
    found = []
    for row in rows:
        own = sets.get(row["set_id"])
        found.append(
            SavedAnnotation(
                id=row["id"],
                action=row["action"],
                set_id=row["set_id"],
                owner=own.owner if own else None,
                user=f"{row['first_name']} {row['last_name']}".strip()
                if row["first_name"] is not None
                else None,
                initials=user_initials(row["user_id"]),
                agent=(row["origin"] or "human") != "human",
                mine=row["user_id"] == user_id,
                hidden=own is not None and own.hidden,
                objects=row["objects"],
                saved_at=as_utc(row["created_at"]).isoformat(),
            )
        )
    return ImageHistory(saves=found)


def deletable(repo: ProjectRepository, set_id: int, user_id: int) -> AnnotationSetRecord:
    """The set, if the caller may delete it: its annotator, or a reviewer."""
    record = repo.annotation_set(set_id)
    if record.owner_id != user_id and not workflow.can_review(repo, user_id):
        raise AuthorizationFailed(
            "Only its annotator or a reviewer can delete an annotation set", set_id=set_id
        )
    return record


def delete_set(repo: ProjectRepository, set_id: int, user_id: int) -> None:
    record = deletable(repo, set_id, user_id)
    repo.delete_annotation_set(set_id)
    refresh_agreement(repo, record.image_id)


# ---------------------------------------------------------------- comparison
FINAL = "final"
AI = "ai"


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
    objects = repo.sets_annotations(image_id)
    people = [
        Participant(f"set:{r.set_id}", objects.get(r.set_id, [])) for r in records if r.status == "submitted"
    ]
    final = repo.annotations(image_id, predictions=False)
    if len(people) < 2 and final:
        people.append(Participant(FINAL, final))
    predictions = repo.annotations(image_id, predictions=True)
    if run_id is not None:
        predictions = [p for p in predictions if p.run_id == run_id]
    return people, Participant(AI, predictions) if predictions else None


def _store_scores(
    repo: ProjectRepository, image_id: int, people: list[Participant], ai: Participant | None
) -> None:
    """The image's agreement, kept on it for the browser to show and filter on."""
    score_ai = compare([*people, ai]).agreement if ai and people else None
    repo.set_agreement(image_id, compare(people).agreement, score_ai)


def refresh_agreement(repo: ProjectRepository, image_id: int) -> None:
    records = repo.annotation_sets(image_id)
    if records:
        _store_scores(repo, image_id, *_participants(repo, image_id, records))
    else:
        repo.set_agreement(image_id, None, None)


def comparison(
    repo: ProjectRepository, image_id: int, user_id: int, *, with_ai: bool, run_id: str | None = None
) -> Comparison:
    """Every submitted set of the image, matched object by object. Blind mode
    keeps it from whoever may not see every set yet. ``run_id`` picks which
    prediction run counts as the model participant."""
    if any(s.hidden for s in list_sets(repo, image_id, user_id).sets):
        raise AuthorizationFailed("Submit your own annotation of this image to compare it", image_id=image_id)
    records = repo.annotation_sets(image_id)
    people, ai_all = _participants(repo, image_id, records)
    owners = {f"set:{r.set_id}": r for r in records}
    chosen_run = None
    if run_id is not None:
        from visiofirm.services import runs

        chosen_run = runs.get_run(repo, run_id)
    run_people, ai = _participants(repo, image_id, records, run_id=run_id)
    show_ai = (with_ai or run_id is not None) and ai is not None
    shown = [*run_people, ai] if show_ai and ai else run_people
    result = compare(shown)
    _store_scores(repo, image_id, people, ai_all)
    stored = repo.rows_by_id([image_id])[0]
    agreement_ai = stored.agreement_ai
    if run_id is not None:
        agreement_ai = (
            round(result.agreement, 4)
            if show_ai and len(shown) >= 2 and result.agreement is not None
            else None
        )

    def described(key: str) -> CompareParticipant:
        if key in owners:
            owner = owners[key]
            return CompareParticipant(key=key, name=owner.owner_name, initials=user_initials(owner.owner_id))
        if key == AI and chosen_run is not None:
            return CompareParticipant(key=key, name=f"Model · {chosen_run.model or chosen_run.kind}")
        return CompareParticipant(key=key, name="Final" if key == FINAL else "AI")

    from visiofirm.db.tables import item_response
    from visiofirm.fields import load_values
    from visiofirm.schema.service import build_document

    doc = build_document(repo)
    with connection() as conn:
        responses = {
            int(row["set_id"]): load_values(row["values"])
            for row in conn.execute(
                select(item_response.c.set_id, item_response.c["values"]).where(
                    item_response.c.image_id == image_id
                )
            ).mappings()
        }
    response_by_key: dict[str, dict] = {}
    for participant in shown:
        if participant.key == AI:
            continue
        if participant.key == FINAL:
            response_by_key[participant.key] = responses.get(0, {})
        elif participant.key.startswith("set:"):
            try:
                set_id = int(participant.key.split(":", 1)[1])
            except ValueError:
                set_id = -1
            response_by_key[participant.key] = responses.get(set_id, {})
        else:
            response_by_key[participant.key] = {}
    fields_table = field_agreement.compare_fields(doc.fields, response_by_key, doc.field_weights)

    task_rows = {task.key: task.task_id for task in repo.tasks()}
    doc_tasks = {task.key: task for task in doc.tasks}
    task_agreements: list[TaskAgreement] = []
    for key, task_id in task_rows.items():
        weights = doc_tasks[key].agreement_weight if key in doc_tasks else 1.0
        task_doc = doc_tasks.get(key)
        metric = task_doc.type if task_doc is not None else None
        try:
            from visiofirm.annotypes import get_type

            kind = get_type(metric) if metric else None
            metric_name = kind.agreement.name if kind is not None and kind.agreement else None
        except Exception:  # noqa: BLE001 - a missing plugin type just has no metric name
            metric_name = None
        subsets = [[a for a in participant.objects if a.task_id == task_id] for participant in shown]
        if len(subsets) < 2 or not any(subsets):
            score = None
        else:
            from itertools import combinations
            from statistics import fmean

            pairs = [object_f1(subsets[i], subsets[j]) for i, j in combinations(range(len(subsets)), 2)]
            score = round(fmean(pairs), 4) if pairs else None
        task_agreements.append(TaskAgreement(task=key, metric=metric_name, weight=weights, agreement=score))

    return Comparison(
        participants=[described(p.key) for p in shown],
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
        fields=fields_table,
        tasks=task_agreements,
    )
