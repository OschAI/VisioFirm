"""Item responses (item fields, timeline events and segments) and item metadata."""

from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject
from visiofirm.schemas import (
    ItemMetaOut,
    ItemMetaPatch,
    ItemResponseOut,
    ItemResponseSave,
    ItemsMetaIn,
    MetaApplied,
    ResponseValidation,
)
from visiofirm.services import responses as responses_service

router = APIRouter(prefix="/projects/{name}", tags=["responses"])


@router.patch("/items/{item_id}/meta", response_model=ItemMetaOut, summary="Change an item's metadata")
def patch_item_meta(
    name: str,
    item_id: int,
    body: ItemMetaPatch,
    user: CurrentUser,
    repo: Projects,
) -> ItemMetaOut:
    """Read-only item metadata (device, site, shift...). Merges keys; a null value removes one.
    ``replace=true`` replaces the whole metadata object."""
    return responses_service.patch_meta(repo, item_id, body)


@router.post("/items/meta", response_model=MetaApplied, summary="Set metadata on many items")
def post_items_meta(
    name: str,
    body: ItemsMetaIn,
    user: CurrentUser,
    repo: Projects,
) -> MetaApplied:
    """Set metadata by filename for many items at once, as a CSV/JSON sidecar does on upload."""
    return responses_service.bulk_meta(repo, body)


@router.get("/items/{item_id}/response", response_model=ItemResponseOut, summary="One item's response")
def get_item_response(
    name: str,
    item_id: int,
    user: CurrentUser,
    repo: ReadableProject,
    response: Response,
    set_id: int = Query(
        default=0, ge=0, alias="set", description="0 for the final answer; an annotation set id."
    ),
) -> ItemResponseOut:
    """The item's field values and, on video, its timeline events and segments. The ``ETag`` header
    fingerprints them; send it back as ``If-Match`` on a write to refuse a stale write."""
    found = responses_service.get_response(repo, item_id, set_id=set_id, user_id=user.id)
    if found.etag:
        response.headers["ETag"] = found.etag
    return found


@router.put("/items/{item_id}/response", response_model=ItemResponseOut, summary="Write an item's response")
def put_item_response(
    name: str,
    item_id: int,
    body: ItemResponseSave,
    user: CurrentUser,
    repo: Projects,
    response: Response,
    set_id: int = Query(
        default=0, ge=0, alias="set", description="0 for the final answer; an annotation set id."
    ),
    draft: bool = Query(default=False, description="Allow missing required fields and count mismatches."),
    if_match: str | None = Header(default=None),
) -> ItemResponseOut:
    """Replace the item's answers. Values are validated against the schema; blocking issues answer 400
    with ``context.issues``; warnings are returned in ``validation`` and column values are refreshed
    in the same transaction."""
    found = responses_service.save_response(
        repo, item_id, body, set_id=set_id, if_match=if_match, draft=draft, user_id=user.id
    )
    if found.etag:
        response.headers["ETag"] = found.etag
    return found


@router.post(
    "/items/{item_id}/response:validate",
    response_model=ResponseValidation,
    summary="Validate an item response without saving it",
)
def validate_item_response(
    name: str,
    item_id: int,
    body: ItemResponseSave,
    user: CurrentUser,
    repo: ReadableProject,
    set_id: int = Query(default=0, ge=0, alias="set"),
) -> ResponseValidation:
    """Inline field validation and the summary chip: blocking and warning issues against the schema."""
    return responses_service.validate_response(repo, item_id, body, set_id=set_id, user_id=user.id)
