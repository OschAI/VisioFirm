"""Annotation writes with provenance, concurrency control and an undo journal.

The REST routes, the MCP tools and the chat agent all write through here, so
three rules hold everywhere:

* **Provenance.** Every row records who produced it (``origin``), taken from
  the current :mod:`visiofirm.actor`.
* **Optimistic concurrency.** :func:`etag` fingerprints an image's rows; a
  write that names a stale fingerprint is refused (412) instead of silently
  overwriting a colleague or an agent.
* **Undo.** The first time an agent session touches an image, the image's full
  state is journalled, so :func:`undo_session` can put everything back.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from sqlalchemy import Row, func, insert, select, update

from visiofirm import events
from visiofirm.actor import current as current_actor
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, agent_message, agent_session, annotation_flag, prediction_decision
from visiofirm.domain import Annotation
from visiofirm.errors import NotFound, PreconditionFailed, ValidationFailed
from visiofirm.services import semantic


# ------------------------------------------------------------------------- etags
def etag_of_rows(rows: Sequence[dict[str, Any]]) -> str:
    material = [
        {
            k: r.get(k)
            for k in (
                "id",
                "label",
                "kind",
                "x",
                "y",
                "width",
                "height",
                "rotation",
                "segmentation",
                "box3d",
                "confidence",
                "origin",
            )
        }
        for r in rows
    ]
    digest = hashlib.sha1(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f'"{digest}"'


def etag(repo: ProjectRepository, image_id: int) -> str:
    return etag_of_rows(repo.image_rows(image_id))


def check_etag(repo: ProjectRepository, image_id: int, if_match: str | None) -> None:
    if not if_match or if_match.strip() == "*":
        return
    now = etag(repo, image_id)
    wanted = {t.strip() for t in if_match.split(",")}
    if now not in wanted and now.strip('"') not in {t.strip('"') for t in wanted}:
        raise PreconditionFailed(
            "These annotations changed since you read them; reload and try again", current_etag=now
        )


# ---------------------------------------------------------------- undo journal
def _journal(repo: ProjectRepository, image_id: int) -> None:
    """Record an image's state before an agent session first changes it."""
    who = current_actor()
    if who.kind != "agent" or not who.session_id:
        return
    with connection() as conn:
        known = conn.execute(select(agent_session.c.id).where(agent_session.c.id == who.session_id)).first()
        if known is None:
            return
        rows = conn.execute(
            select(agent_message.c.content).where(
                agent_message.c.session_id == who.session_id, agent_message.c.role == "journal"
            )
        ).scalars()
        if any(json.loads(r).get("image_id") == image_id for r in rows):
            return
    state = repo.image_rows(image_id)
    _append(
        who.session_id,
        "journal",
        {
            "image_id": image_id,
            "project_id": repo.project_id,
            "reviewed": repo.is_reviewed(image_id),
            "rows": state,
        },
    )


def _append(session_id: str, role: str, content: dict[str, Any]) -> None:
    with transaction() as conn:
        # First, so that the session's rows are numbered one at a time (see agent.chat.append).
        conn.execute(update(agent_session).where(agent_session.c.id == session_id).values(updated_at=_now()))
        seq = conn.execute(
            select(func.coalesce(func.max(agent_message.c.seq), 0) + 1).where(
                agent_message.c.session_id == session_id
            )
        ).scalar_one()
        conn.execute(
            insert(agent_message).values(
                session_id=session_id, seq=seq, role=role, content=json.dumps(content)
            )
        )


def _after(repo: ProjectRepository, image_id: int) -> None:
    """Remember the state an agent left an image in, to detect later human edits."""
    who = current_actor()
    if who.kind == "agent" and who.session_id:
        _append(who.session_id, "journal_after", {"image_id": image_id, "etag": etag(repo, image_id)})


@contextmanager
def _journalled(repo: ProjectRepository, image_ids: Iterable[int | None]) -> Iterator[None]:
    """Journal each image before the block changes it, and its new state after."""
    ids = [i for i in set(image_ids) if i is not None]
    for image_id in ids:
        _journal(repo, image_id)
    yield
    for image_id in ids:
        _after(repo, image_id)


def undo_session(
    repo: ProjectRepository, session_id: str, *, dry_run: bool = False, force: bool = False
) -> dict:
    """Restore every image an agent session changed in this project.

    Images a person edited after the agent are skipped unless ``force``,
    so undoing an agent never throws away human work silently.
    """
    with connection() as conn:
        rows = conn.execute(
            select(agent_message.c.role, agent_message.c.content)
            .where(
                agent_message.c.session_id == session_id,
                agent_message.c.role.in_(("journal", "journal_after")),
            )
            .order_by(agent_message.c.seq)
        ).all()
    before: dict[int, dict[str, Any]] = {}
    last_after: dict[int, str] = {}
    for role, content in rows:
        data = json.loads(content)
        if data.get("project_id", repo.project_id) != repo.project_id and role == "journal":
            continue
        if role == "journal":
            before.setdefault(data["image_id"], data)
        else:
            last_after[data["image_id"]] = data["etag"]
    restored, skipped = [], []
    for image_id, data in before.items():
        try:
            repo.require_image_by_id(image_id)  # deleted since: nothing to restore
        except NotFound:
            continue
        current = etag(repo, image_id)
        if image_id in last_after and current != last_after[image_id] and not force:
            skipped.append(image_id)
            continue
        restored.append(image_id)
        if not dry_run:
            repo.restore_image_rows(image_id, data["rows"])
            repo.set_reviewed(image_id, None, data.get("reviewed", False))
    if not dry_run:
        events.emit(
            "agent.undone",
            project_id=repo.project_id,
            target=session_id,
            restored=len(restored),
            skipped=len(skipped),
        )
    return {"dry_run": dry_run, "restored": restored, "skipped_human_edited": skipped}


# ------------------------------------------------------------------------ writes
def _settled(repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation]) -> list[Annotation]:
    """A semantic image's masks as one per class, none overlapping; other kinds as they are."""
    if not repo.setup_type.is_semantic:
        return list(annotations)
    record = repo.require_image_by_id(image_id)
    return semantic.disjoint(annotations, record.height, record.width)


def save_annotations(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    mark_reviewed: bool = True,
    keep_predictions: bool = False,
    if_match: str | None = None,
) -> tuple[int, str]:
    who = current_actor()
    check_etag(repo, image_id, if_match)
    annotations = _settled(repo, image_id, annotations)
    with _journalled(repo, [image_id]):
        saved = repo.replace_annotations(
            image_id,
            annotations,
            user_id=who.user_id,
            mark_reviewed=mark_reviewed,
            keep_predictions=keep_predictions,
            origin=who.origin,
        )
    events.emit(
        "annotations.saved",
        project_id=repo.project_id,
        target=str(image_id),
        count=saved,
        reviewed=mark_reviewed,
    )
    return saved, etag(repo, image_id)


def put_predictions(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    replace_existing: bool = True,
    if_match: str | None = None,
    origin: str | None = None,
) -> tuple[int, str]:
    """Write proposals for review; human annotations are never touched."""
    check_etag(repo, image_id, if_match)
    repo.require_image_by_id(image_id)
    origin = origin or current_actor().origin
    if origin == "human":
        origin = "model:manual"
    proposals = _settled(
        repo, image_id, [a if a.confidence is not None else replace(a, confidence=1.0) for a in annotations]
    )
    with _journalled(repo, [image_id]):
        if replace_existing:
            repo.discard_predictions(image_ids=[image_id])
        stored = repo.add_predictions(image_id, proposals, origin=origin)
    events.emit(
        "predictions.written", project_id=repo.project_id, target=str(image_id), count=stored, origin=origin
    )
    return stored, etag(repo, image_id)


def patch_annotation(
    repo: ProjectRepository, annotation_id: int, changes: dict[str, Any], *, if_match: str | None = None
) -> Annotation:
    """Relabel or move one annotation (or prediction), keeping its id."""
    from visiofirm.schemas import AnnotationIn

    current = repo.annotation_by_id(annotation_id)
    check_etag(repo, current.image_id, if_match)
    payload = {
        "label": current.label,
        "bbox": list(current.box.xywh) if current.box else None,
        "rotation": current.rotation,
        "segmentation": list(current.polygon.points) if current.polygon else None,
        "box3d": current.box3d.as_values() if current.box3d else None,
        "mask": current.mask.as_values() if current.mask else None,
        "confidence": current.confidence,
    }
    unknown = set(changes) - set(payload)
    if unknown:
        raise ValidationFailed("Unknown fields", fields=sorted(unknown))
    if repo.setup_type.is_semantic:
        # A label map is one mask per class, sized to the image, none
        # overlapping; only saving the image's annotations as a whole keeps it so.
        raise ValidationFailed(
            "A semantic mask is changed by saving the image's annotations, not one at a time",
            annotation_id=annotation_id,
        )
    payload.update(changes)
    updated = AnnotationIn.model_validate(payload).to_domain(repo.setup_type)
    # A prediction stays one: clearing its confidence would silently accept it.
    confidence = (
        current.confidence
        if current.is_prediction and payload["confidence"] is None
        else payload["confidence"]
    )
    updated = replace(updated, confidence=confidence)
    with _journalled(repo, [current.image_id]):
        result = repo.update_annotation(annotation_id, updated, user_id=current_actor().user_id)
    events.emit(
        "annotation.updated",
        project_id=repo.project_id,
        target=str(annotation_id),
        image_id=current.image_id,
        changes=sorted(changes),
    )
    return result


def delete_annotation(
    repo: ProjectRepository, annotation_id: int, *, if_match: str | None = None
) -> Annotation:
    current = repo.annotation_by_id(annotation_id)
    check_etag(repo, current.image_id, if_match)
    with _journalled(repo, [current.image_id]):
        removed = repo.delete_annotation(annotation_id)
        if removed.is_prediction:
            record_decisions(repo, [removed], accepted=False)
    events.emit(
        "annotation.deleted",
        project_id=repo.project_id,
        target=str(annotation_id),
        image_id=current.image_id,
        label=removed.label,
    )
    return removed


# --------------------------------------------------------- accept / discard
def record_decisions(repo: ProjectRepository, items: Sequence[Annotation], *, accepted: bool) -> None:
    if not items:
        return
    who = current_actor()
    with transaction() as conn:
        conn.execute(
            insert(prediction_decision),
            [
                {
                    "project_id": repo.project_id,
                    "origin": a.origin or "model",
                    "label": a.label,
                    "confidence": a.confidence,
                    "accepted": accepted,
                    "user_id": who.user_id,
                }
                for a in items
            ],
        )


def accept(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    matching = repo.predictions_matching(**scope)
    if dry_run:
        return {"dry_run": True, "would_accept": len(matching), **_summary(repo, matching)}
    with _journalled(repo, (a.image_id for a in matching)):
        accepted = repo.accept_predictions(user_id=current_actor().user_id, **scope)
        record_decisions(repo, matching, accepted=True)
    events.emit(
        "predictions.accepted",
        project_id=repo.project_id,
        count=accepted,
        scope={k: v for k, v in scope.items() if v is not None},
    )
    return {"accepted": accepted}


def discard(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    matching = repo.predictions_matching(**scope)
    if dry_run:
        return {"dry_run": True, "would_delete": len(matching), **_summary(repo, matching)}
    with _journalled(repo, (a.image_id for a in matching)):
        deleted = repo.discard_predictions(**scope)
        record_decisions(repo, matching, accepted=False)
    events.emit("predictions.discarded", project_id=repo.project_id, count=deleted)
    return {"deleted": deleted}


# ------------------------------------------------------------ annotation sets
def _summary(repo: ProjectRepository, items: Sequence[Annotation]) -> dict[str, Any]:
    by_class: dict[str, int] = {}
    for a in items:
        by_class[a.label] = by_class.get(a.label, 0) + 1
    names = {}
    for image_id in {a.image_id for a in items}:
        record = repo.require_image_by_id(image_id)
        names[image_id] = record.path.replace("\\", "/").rsplit("/", 1)[-1]
    return {"by_class": by_class, "images": sorted(names.values())}


def delete_many(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    """Delete every annotation and/or prediction the scope matches (see
    ``ProjectRepository.annotations_matching``), in one undoable step."""
    matching = repo.annotations_matching(**scope)
    summary = _summary(repo, matching)
    if dry_run:
        return {"dry_run": True, "would_delete": len(matching), **summary}
    with _journalled(repo, (a.image_id for a in matching)):
        deleted = repo.delete_annotation_ids([a.annotation_id for a in matching])
        record_decisions(repo, [a for a in matching if a.is_prediction], accepted=False)
    events.emit(
        "annotations.deleted", project_id=repo.project_id, count=deleted, by_class=summary["by_class"]
    )
    return {"deleted": deleted, **summary}


def relabel_many(
    repo: ProjectRepository, label: str, *, dry_run: bool = False, **scope: Any
) -> dict[str, Any]:
    """Give every matching annotation and/or prediction the class ``label``."""
    if label not in repo.classes():
        raise ValidationFailed(
            "Not a class of this project: add it first", label=label, classes=repo.classes()
        )
    matching = [a for a in repo.annotations_matching(**scope) if a.label != label]
    summary = _summary(repo, matching)
    if dry_run:
        return {"dry_run": True, "would_relabel": len(matching), "to": label, **summary}
    with _journalled(repo, (a.image_id for a in matching)):
        changed = repo.relabel_annotation_ids([a.annotation_id for a in matching], label)
    events.emit("annotations.relabelled", project_id=repo.project_id, count=changed, to=label)
    return {"relabelled": changed, "to": label, **summary}


# --------------------------------------------------------------------- flags
def flag(
    repo: ProjectRepository, image_id: int, reason: str, annotation_id: int | None = None
) -> dict[str, Any]:
    repo.require_image_by_id(image_id)
    if annotation_id is not None:
        found = repo.annotation_by_id(annotation_id)
        if found.image_id != image_id:
            raise ValidationFailed("That annotation is on another image", annotation_id=annotation_id)
    who = current_actor()
    with transaction() as conn:
        flag_id = conn.execute(
            insert(annotation_flag).values(
                project_id=repo.project_id,
                image_id=image_id,
                annotation_id=annotation_id,
                reason=reason.strip()[:2000] or "Needs review",
                origin=who.origin,
                created_by=who.user_id,
            )
        ).inserted_primary_key[0]
    events.emit(
        "flag.raised", project_id=repo.project_id, target=str(image_id), reason=reason, flag_id=flag_id
    )
    return get_flag(repo, flag_id)


def _flag_row(row: Row) -> dict[str, Any]:
    out = dict(row._mapping)
    for key in ("created_at", "resolved_at"):
        if out.get(key) is not None:
            out[key] = out[key].isoformat()
    return out


def get_flag(repo: ProjectRepository, flag_id: int) -> dict[str, Any]:
    with connection() as conn:
        row = conn.execute(
            select(annotation_flag).where(
                annotation_flag.c.id == flag_id, annotation_flag.c.project_id == repo.project_id
            )
        ).first()
    if row is None:
        raise NotFound("Flag not found", flag_id=flag_id)
    return _flag_row(row)


def flags(
    repo: ProjectRepository, *, open_only: bool = True, image_id: int | None = None
) -> list[dict[str, Any]]:
    statement = select(annotation_flag).where(annotation_flag.c.project_id == repo.project_id)
    if open_only:
        statement = statement.where(annotation_flag.c.resolved_at.is_(None))
    if image_id is not None:
        statement = statement.where(annotation_flag.c.image_id == image_id)
    with connection() as conn:
        return [_flag_row(r) for r in conn.execute(statement.order_by(annotation_flag.c.id)).all()]


def resolve_flag(repo: ProjectRepository, flag_id: int, resolution: str = "") -> dict[str, Any]:
    get_flag(repo, flag_id)
    with transaction() as conn:
        conn.execute(
            update(annotation_flag)
            .where(annotation_flag.c.id == flag_id)
            .values(resolved_at=_now(), resolved_by=current_actor().user_id, resolution=resolution)
        )
    events.emit("flag.resolved", project_id=repo.project_id, target=str(flag_id))
    return get_flag(repo, flag_id)
