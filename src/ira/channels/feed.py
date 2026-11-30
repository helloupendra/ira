"""Your feed over HTTP: what the sender posts, and what its owner reads.

* ``POST /v1/feed/ingest``: the system that fills the feed (a trading desk, say) posts one
  item with ``Authorization: Bearer <the feed key>``. Only that key works here, never a
  person's credential, and the key works nowhere else.
* ``GET /v1/me/feed``, ``/v1/me/feed/categories`` and ``/v1/me/feed/sections``: the feed's
  owner reads it.

Until ira.yaml names the feed's owner, and for every account but that one (whatever its role
or credential), these answer 404 exactly as a route that does not exist.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from ira.accounts import Principal
from ira.channels.deps import get_principal, get_runtime
from ira.channels.limits import limit_body
from ira.channels.paging import HAS_MORE_HEADER, page
from ira.channels.schemas import (
    ErrorDetail,
    FeedAccepted,
    FeedCategoryView,
    FeedCounts,
    FeedIngest,
    FeedItemView,
    FeedReadRequest,
    FeedSectionView,
)
from ira.feed import Feed, FeedError, parse_time
from ira.runtime import Runtime

log = logging.getLogger("ira.feed")

router = APIRouter(tags=["feed"])

ABSENT = {"model": ErrorDetail, "description": "No feed here, or it is not yours"}


def _absent() -> HTTPException:
    return HTTPException(404, detail="Not Found")  # word for word what a missing route says


def _owners(runtime: Runtime, principal: Principal) -> tuple[Feed, int]:
    """The feed and its owner's id, when the caller is that owner; 404 for anyone else."""
    feed = runtime.feed
    if feed is None or not feed.is_owner(principal.user.id):
        raise _absent()
    if not principal.can("ask"):
        raise HTTPException(403, detail="this credential lacks 'ask'")
    return feed, principal.user.id


@router.post(
    "/v1/feed/ingest",
    status_code=202,
    response_model=FeedAccepted,
    summary="Post one item to the feed (the sender, with the feed key)",
    responses={
        200: {"model": FeedAccepted, "description": "This id came before: nothing new kept"},
        401: {"model": ErrorDetail, "description": "A wrong or missing feed key"},
        404: {"model": ErrorDetail, "description": "No feed on this server"},
        413: {"model": ErrorDetail, "description": "Too large"},
        429: {"model": ErrorDetail, "description": "Too many this minute; see Retry-After"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": FeedIngest.model_json_schema()}},
        }
    },
)
async def ingest(
    request: Request, response: Response, runtime: Runtime = Depends(get_runtime)
) -> FeedAccepted:
    # In this order: no feed, then the key, then the rate, then the body. Nobody without the
    # key learns anything from the answer, not even what a good body looks like.
    feed = runtime.feed
    owner = feed.owner_id() if feed is not None else None
    if feed is None or owner is None:
        raise _absent()
    header = request.headers.get("authorization", "")
    given = header[7:].strip() if header[:7].lower() == "bearer " else ""
    if not feed.key_matches(given):
        log.warning("the feed refused an item: a wrong or missing key")
        raise HTTPException(
            401, detail="a wrong or missing feed key", headers={"WWW-Authenticate": "Bearer"}
        )
    wait = feed.window.take()
    if wait is not None:
        raise HTTPException(
            429, detail="too many items this minute", headers={"Retry-After": str(int(wait) + 1)}
        )
    # Room for every character as a six-byte JSON escape, and the other fields.
    limit_body(request, feed.max_text * 6 + 4096, "the item is too large")
    raw = await request.body()
    try:
        body = FeedIngest.model_validate_json(raw)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
        raise RequestValidationError(errors) from None
    try:
        at = parse_time(body.ts) if body.ts else None
        item, new = await asyncio.to_thread(
            feed.add,
            owner,
            category=body.category,
            section=body.section,
            text=body.text,
            severity=body.severity,
            at=at,
            key=body.id,
        )
    except FeedError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    if not new:
        response.status_code = 200  # a retry of one already kept: done, and only once
        return FeedAccepted(id=item["id"], duplicate=True)
    await runtime.feed_added(owner, item)
    return FeedAccepted(id=item["id"], duplicate=False)


@router.get(
    "/v1/me/feed",
    response_model=list[FeedItemView],
    summary="Your feed's items, newest first (the feed's owner only)",
    responses={
        200: {"description": "One page, newest first", "headers": HAS_MORE_HEADER},
        404: ABSENT,
    },
)
def my_feed(
    response: Response,
    category: str | None = Query(None, max_length=80, description="Only this category."),
    section: str | None = Query(None, max_length=80, description="Only this section."),
    since: float | None = Query(None, description="Only items at or after this, Unix seconds."),
    q: str | None = Query(None, max_length=100, description="Words the text must contain."),
    before: float | None = Query(None, description="Page: the last row's at."),
    before_id: int | None = Query(None, description="With before: the last row's id."),
    limit: int = Query(50, ge=1, le=200),
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> list[FeedItemView]:
    feed, user_id = _owners(runtime, who)
    rows = feed.items(
        user_id,
        category=category,
        section=section,
        since=since,
        query=q,
        before=before,
        before_id=before_id,
        limit=limit + 1,
    )
    return [FeedItemView(**row) for row in page(rows, limit, response)]


@router.get(
    "/v1/me/feed/categories",
    response_model=list[FeedCategoryView],
    summary="Your feed's categories and their sections: counts, newest time and id",
    responses={404: ABSENT},
)
def my_feed_categories(
    who: Principal = Depends(get_principal), runtime: Runtime = Depends(get_runtime)
) -> list[FeedCategoryView]:
    feed, user_id = _owners(runtime, who)
    return [FeedCategoryView(**c) for c in feed.categories(user_id)]


@router.put(
    "/v1/me/feed/read",
    response_model=FeedCounts,
    summary="Mark a category (or a section) read up to an item, on every client of yours",
    responses={404: ABSENT},
)
async def mark_feed_read(
    body: FeedReadRequest,
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> FeedCounts:
    feed, user_id = _owners(runtime, who)
    try:
        category = await asyncio.to_thread(
            feed.mark_read, user_id, body.category, body.upto_id, body.section
        )
    except FeedError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    frame = await runtime.feed_changed(user_id, "feed_read", category)
    return FeedCounts(**{k: v for k, v in frame.items() if k != "type"})


@router.put(
    "/v1/me/feed/{item_id}/ack",
    response_model=FeedCounts,
    summary='Answer a high item ("Theek hai"): it stops counting as high, on every client',
    responses={404: ABSENT},
)
async def ack_feed_item(
    item_id: int,
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> FeedCounts:
    feed, user_id = _owners(runtime, who)
    item = await asyncio.to_thread(feed.ack, user_id, item_id)
    if item is None:
        raise _absent()
    frame = await runtime.feed_changed(user_id, "feed_ack", item["category"], item_id)
    return FeedCounts(**{k: v for k, v in frame.items() if k not in ("type", "id")})


@router.get(
    "/v1/me/feed/sections",
    response_model=list[FeedSectionView],
    summary="Your feed's sections: counts, newest time and id",
    responses={404: ABSENT},
)
def my_feed_sections(
    category: str | None = Query(None, max_length=80, description="Only this category."),
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> list[FeedSectionView]:
    feed, user_id = _owners(runtime, who)
    return [
        FeedSectionView(
            category=row["category"],
            name=row["section"],
            count=row["count"],
            last_at=row["last_at"],
            last_id=row["last_id"],
        )
        for row in feed.sections(user_id, category=category)
    ]
