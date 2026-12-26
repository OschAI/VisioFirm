"""The team workflow: assignments, your queue, claims, skips and review decisions."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from visiofirm.api.deps import CurrentUser, Projects
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.domain import QueueKind
from visiofirm.schemas.workflow import (
    AssignmentCreate,
    AssignmentResult,
    ImageTask,
    NextTask,
    QueueOut,
    ReviewDecision,
    SkipRequest,
)
from visiofirm.services import workflow

router = APIRouter(prefix="/projects/{name}", tags=["workflow"])

KindQuery = Query(default="annotate", description="annotate, or review.")


@router.post("/assignments", response_model=AssignmentResult, summary="Assign images")
def assign_images(name: str, body: AssignmentCreate, user: CurrentUser, repo: Projects) -> AssignmentResult:
    """Give images to people to annotate or review, replacing their open tasks of that kind;
    ``to: []`` returns them to the pool. ``split`` shares them evenly. Needs the review permission."""
    return workflow.assign(repo, user.id, body)


@router.get("/queue", response_model=QueueOut, summary="Your queue")
def my_queue(name: str, user: CurrentUser, repo: Projects, kind: QueueKind = KindQuery) -> QueueOut:
    """How many images your queue holds, how many are assigned to you by name, and the
    project's task limit. While images are assigned to you to annotate, your queue is those, what you have
    begun and what came back to you; the pool, assigned to nobody, follows once they are done. The same
    queue is behind `/queue/next`, `/images?queue=annotate` and a bulk action's `queue`."""
    return workflow.queue(repo, user.id, kind)


@router.post("/queue/next", response_model=NextTask, summary="Take the next task")
def next_task(
    name: str,
    user: CurrentUser,
    repo: Projects,
    kind: QueueKind = KindQuery,
    order: str = Query(
        default="default",
        description="default (image order), least_confident, margin or no_predictions_above.",
    ),
    threshold: float = Query(
        default=0.5, ge=0.0, le=1.0, description="Confidence floor for no_predictions_above."
    ),
    task: str | None = Query(
        default=None, description="Task whose suggestions rank uncertainty; all when omitted."
    ),
    run_id: str | None = Query(default=None, description="Rank only this model run's suggestions."),
) -> NextTask:
    """The next image of your queue, claimed for you: what is assigned to you first, then
    rework and what you have begun, and once nothing is assigned to you, the pool. ``image`` is null
    when the queue is empty or you reached the limit. ``order`` picks by uncertainty instead (active
    learning lite): what is assigned to you and rework still come first, and what you have begun is
    ranked among the rest."""
    return workflow.next_task(repo, user.id, kind, order=order, threshold=threshold, task=task, run_id=run_id)


@router.post("/images/{filename}/claim", response_model=ImageTask, summary="Claim an image")
def claim_image(name: str, filename: str, user: CurrentUser, repo: Projects) -> ImageTask:
    """Say you have the image open, and renew that every few minutes: a claim lapses ten
    minutes after the last one. Others see it; it never blocks anyone's save."""
    return workflow.claim(repo, image_id_of(repo, name, filename), user.id)


@router.post("/images/{filename}/release", status_code=status.HTTP_204_NO_CONTENT, summary="Release an image")
def release_image(name: str, filename: str, user: CurrentUser, repo: Projects) -> Response:
    workflow.release(repo, image_id_of(repo, name, filename), user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/images/{filename}/skip", response_model=ImageTask, summary="Skip an image")
def skip_image(name: str, filename: str, body: SkipRequest, user: CurrentUser, repo: Projects) -> ImageTask:
    """Leave the image for now; the project decides whether it comes back to you. A reason
    is posted as a comment, and the project may require one."""
    return workflow.skip(repo, image_id_of(repo, name, filename), user.id, body)


@router.post("/images/{filename}/review", response_model=ImageTask, summary="Accept or reject an image")
def review_image(
    name: str, filename: str, body: ReviewDecision, user: CurrentUser, repo: Projects
) -> ImageTask:
    """Accept a submitted image, or reject it with a comment, which becomes an issue on it; the
    image goes back for rework as the project's rule says, or to ``assignee``."""
    return workflow.review(repo, image_id_of(repo, name, filename), user.id, body)
