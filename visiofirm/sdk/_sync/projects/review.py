# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/review.py: edit that file, then run the script again.
"""People working on a project together: queues, reviews, passes, comments and flags."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import JsonValue

from visiofirm.domain import QueueKind
from visiofirm.schemas.assists import FlagOut
from visiofirm.schemas.comments import CommentOut, IssueCategory
from visiofirm.schemas.sets import (
    AnnotationSetOut,
    AnnotationSetPage,
    AnnotationSets,
    Comparison,
    ImageHistory,
    SavedAnnotation,
)
from visiofirm.schemas.workflow import AssignmentResult, ImageTask, NextTask
from visiofirm.sdk._http import Json
from visiofirm.sdk._sync.projects.base import ProjectCalls
from visiofirm.sdk._sync.records import Queue
from visiofirm.sdk.models import AnnotationInput, annotation_json, many, one


class ReviewCalls(ProjectCalls):
    """People working on a project together: queues, reviews, passes, comments and flags."""

    def annotation_sets(self, filename: str) -> AnnotationSets:
        """Who annotated the image on their own, and each pass's state. In blind mode a
        pass is ``hidden`` from you until you submit your own."""
        return one(
            AnnotationSets,
            self.client._call(
                "GET", "/projects/{name}/images/{filename}/sets", self._path(filename=filename)
            ),
        )

    def history(self, filename: str, *, limit: int = 50) -> list[SavedAnnotation]:
        """The image's saves, newest first: who saved, submitted, approved or returned which annotation."""
        found = self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/history",
            self._path(filename=filename),
            params={"limit": limit},
        )
        return one(ImageHistory, found).saves

    def start_annotation_set(self, filename: str, *, start: str = "blank") -> AnnotationSetOut:
        """Start your own pass on an image: ``blank``, from the ``predictions`` or from the ``final`` one."""
        return one(
            AnnotationSetOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/sets",
                self._path(filename=filename),
                json={"start": start},
            ),
        )

    def annotation_set(self, set_id: int) -> AnnotationSetPage:
        """One pass and its objects."""
        return one(
            AnnotationSetPage,
            self.client._call("GET", "/projects/{name}/sets/{set_id}/annotations", self._path(set_id=set_id)),
        )

    def save_annotation_set(
        self, set_id: int, annotations: Sequence[AnnotationInput], *, submit: bool = False
    ) -> AnnotationSetOut:
        """Replace your pass's objects; ``submit`` marks it done, so it counts in the agreement."""
        body: dict[str, Json] = {"annotations": [annotation_json(a) for a in annotations], "submit": submit}
        return one(
            AnnotationSetOut,
            self.client._call(
                "PUT", "/projects/{name}/sets/{set_id}/annotations", self._path(set_id=set_id), json=body
            ),
        )

    def delete_annotation_set(self, set_id: int) -> None:
        self.client._call("DELETE", "/projects/{name}/sets/{set_id}", self._path(set_id=set_id))

    def compare(self, filename: str, *, ai: bool = False, run_id: str | None = None) -> Comparison:
        """The submitted passes matched object by object, with the image's agreement;
        ``ai`` counts the suggestions as one more participant, ``run_id`` picks one run."""
        return one(
            Comparison,
            self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/compare",
                self._path(filename=filename),
                params={"ai": ai, "run_id": run_id},
            ),
        )

    def comments(
        self,
        filename: str | None = None,
        *,
        unresolved: bool = False,
        mentions_me: bool = False,
        issues: bool = False,
    ) -> list[CommentOut]:
        """One image's comments, or the project's: ``unresolved`` ones, those that @mention you,
        or only the ``issues``."""
        if filename is not None:
            return many(
                CommentOut,
                self.client._call(
                    "GET", "/projects/{name}/images/{filename}/comments", self._path(filename=filename)
                ),
            )
        params = {
            "unresolved": unresolved,
            "mentions": "me" if mentions_me else None,
            "kind": "issue" if issues else None,
        }
        return many(
            CommentOut,
            self.client._call("GET", "/projects/{name}/comments", self._path(), params=params),
        )

    def comment(
        self,
        filename: str,
        body: str,
        *,
        parent_id: int | None = None,
        issue: IssueCategory | None = None,
        at: tuple[float, float] | None = None,
    ) -> CommentOut:
        """Comment on an image, or reply in a thread; ``@username`` asks a member. ``issue``
        files it as an issue under that category, and ``at`` pins it to a point, in pixels."""
        body_json: dict[str, JsonValue] = {"body": body, "parent_id": parent_id}
        if issue is not None:
            body_json.update(kind="issue", category=issue)
        if at is not None:
            body_json.update(x=at[0], y=at[1])
        return one(
            CommentOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/comments",
                self._path(filename=filename),
                json=body_json,
            ),
        )

    def resolve_comment(self, comment_id: int, *, resolved: bool = True) -> CommentOut:
        """Resolve a thread, or reopen it with ``resolved=False``."""
        return self.edit_comment(comment_id, resolved=resolved)

    def edit_comment(
        self, comment_id: int, *, body: str | None = None, resolved: bool | None = None
    ) -> CommentOut:
        """Change your comment's text, or resolve or reopen its thread."""
        changes = {k: v for k, v in (("body", body), ("resolved", resolved)) if v is not None}
        return one(
            CommentOut,
            self.client._call(
                "PATCH",
                "/projects/{name}/comments/{comment_id}",
                self._path(comment_id=comment_id),
                json=changes,
            ),
        )

    def delete_comment(self, comment_id: int) -> None:
        self.client._call(
            "DELETE", "/projects/{name}/comments/{comment_id}", self._path(comment_id=comment_id)
        )

    def assign(
        self,
        images: Iterable[str],
        to: Iterable[str] = (),
        *,
        kind: QueueKind = "annotate",
        split: bool = False,
    ) -> AssignmentResult:
        """Give images to people (usernames) to annotate or review; no one returns them to the
        pool. ``split`` shares them evenly instead of giving each person all of them."""
        body = {"images": list(images), "to": list(to), "kind": kind, "split": split}
        return one(
            AssignmentResult,
            self.client._call("POST", "/projects/{name}/assignments", self._path(), json=body),
        )

    def queue(self, kind: QueueKind = "annotate") -> Queue:
        """Your queue: ``project.queue().next()`` claims and returns your next image."""
        found = self.client._call("GET", "/projects/{name}/queue", self._path(), params={"kind": kind})
        return one(Queue, found).bind(self._whole)

    def next_task(
        self,
        kind: QueueKind = "annotate",
        *,
        order: str = "default",
        threshold: float = 0.5,
        task: str | None = None,
        run_id: str | None = None,
    ) -> NextTask:
        """Claim the next image of your queue; ``image`` is None when there is none for you.
        ``order`` picks it by uncertainty: least_confident, margin or no_predictions_above."""
        return one(
            NextTask,
            self.client._call(
                "POST",
                "/projects/{name}/queue/next",
                self._path(),
                params={
                    "kind": kind,
                    "order": order,
                    "threshold": threshold,
                    "task": task,
                    "run_id": run_id,
                },
            ),
        )

    def claim(self, filename: str) -> ImageTask:
        """Say you have the image open; renew it within ten minutes to keep it. It never blocks a save."""
        return one(
            ImageTask,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/claim", self._path(filename=filename)
            ),
        )

    def release(self, filename: str) -> None:
        self.client._call("POST", "/projects/{name}/images/{filename}/release", self._path(filename=filename))

    def skip(self, filename: str, reason: str = "", *, kind: QueueKind = "annotate") -> ImageTask:
        """Leave an image for now; the reason is posted as a comment."""
        return one(
            ImageTask,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/skip",
                self._path(filename=filename),
                json={"reason": reason, "kind": kind},
            ),
        )

    def review(
        self,
        filename: str,
        decision: Literal["accept", "reject"],
        comment: str = "",
        *,
        category: IssueCategory | None = None,
        assignee: str | None = None,
    ) -> ImageTask:
        """Accept a submitted image, or reject it: ``comment`` becomes an issue on it, and the
        rework goes where the project says, or to ``assignee``."""
        body = {"decision": decision, "comment": comment, "category": category, "assignee": assignee}
        return one(
            ImageTask,
            self.client._call(
                "POST", "/projects/{name}/images/{filename}/review", self._path(filename=filename), json=body
            ),
        )

    def flags(self, *, include_resolved: bool = False, image: str | None = None) -> list[FlagOut]:
        params = {"open": not include_resolved, "image": image}
        return many(FlagOut, self.client._call("GET", "/projects/{name}/flags", self._path(), params=params))

    def flag(self, filename: str, reason: str, *, annotation_id: int | None = None) -> FlagOut:
        """Ask a person to look at an image or one annotation."""
        return one(
            FlagOut,
            self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/flags",
                self._path(filename=filename),
                json={"reason": reason, "annotation_id": annotation_id},
            ),
        )

    def resolve_flag(self, flag_id: int, resolution: str = "") -> FlagOut:
        return one(
            FlagOut,
            self.client._call(
                "POST",
                "/projects/{name}/flags/{flag_id}/resolve",
                self._path(flag_id=flag_id),
                json={"resolution": resolution},
            ),
        )
