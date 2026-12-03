"""Notifications for a closed app, over HTTP: the browsers the feed's owner turned them on in.

* ``GET /v1/me/push``: the server's public key (what a browser subscribes with), whether warn
  items come too, and the browsers with notifications on.
* ``POST /v1/me/push/subscriptions``: a browser's subscription, after the person allowed
  notifications there. ``DELETE /v1/me/push/subscriptions/{id}`` forgets one.
* ``PATCH /v1/me/push``: warn items too, or not. ``POST /v1/me/push/test``: one test now.

What is pushed is the feed's, so these exist for the feed's owner alone: for every other
account, and on a server without a feed or with ``push.enabled: false``, they answer 404
exactly as a route that does not exist. They are a browser's settings, so they need a
signed-in session; an API or a device token gets 403.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ira.accounts import Principal
from ira.channels.deps import get_principal, get_runtime
from ira.channels.schemas import (
    ErrorDetail,
    PushChange,
    PushState,
    PushSubscribe,
    PushSubscriptionView,
    PushTestResult,
)
from ira.push import TooMany, WebPush
from ira.runtime import Runtime
from ira.useragent import device_label
from ira.webpush import PushError

router = APIRouter(tags=["push"])

ABSENT = {"model": ErrorDetail, "description": "No notifications here, or the feed is not yours"}
SESSION = {"model": ErrorDetail, "description": "Not a signed-in session"}


def _owners(runtime: Runtime, principal: Principal) -> tuple[WebPush, int]:
    push = runtime.web_push
    feed = runtime.feed
    if push is None or feed is None or not feed.is_owner(principal.user.id):
        raise HTTPException(404, detail="Not Found")  # word for word what a missing route says
    if principal.via != "session":
        raise HTTPException(403, detail="notifications are set from a signed-in browser")
    if not principal.can("ask"):
        raise HTTPException(403, detail="this credential lacks 'ask'")
    return push, principal.user.id


async def _state(push: WebPush, user_id: int) -> PushState:
    key = await push.key()
    rows = await asyncio.to_thread(push.subscriptions.list, user_id)
    return PushState(
        public_key=key.public_key,
        warn=await asyncio.to_thread(push.warn_on, user_id),
        subscriptions=[PushSubscriptionView(**row) for row in rows],
    )


@router.get(
    "/v1/me/push",
    response_model=PushState,
    summary="Notifications with the app closed: the server's key and your browsers",
    responses={403: SESSION, 404: ABSENT},
)
async def my_push(
    who: Principal = Depends(get_principal), runtime: Runtime = Depends(get_runtime)
) -> PushState:
    push, user_id = _owners(runtime, who)
    return await _state(push, user_id)


@router.patch(
    "/v1/me/push",
    response_model=PushState,
    summary="Push warn items too, or high items only",
    responses={403: SESSION, 404: ABSENT},
)
async def change_push(
    body: PushChange,
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> PushState:
    push, user_id = _owners(runtime, who)
    await asyncio.to_thread(push.set_warn, user_id, body.warn)
    return await _state(push, user_id)


@router.post(
    "/v1/me/push/subscriptions",
    status_code=201,
    response_model=PushSubscriptionView,
    summary="Turn notifications on in this browser: its push subscription",
    responses={
        200: {"model": PushSubscriptionView, "description": "This browser was on already"},
        403: SESSION,
        404: ABSENT,
        409: {"model": ErrorDetail, "description": "Too many browsers; remove one first"},
        422: {"model": ErrorDetail, "description": "Not a subscription Ira can send to"},
    },
)
async def add_push_subscription(
    body: PushSubscribe,
    request: Request,
    response: Response,
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> PushSubscriptionView:
    push, user_id = _owners(runtime, who)
    try:
        subscription = push.check(body.endpoint, body.keys.p256dh, body.keys.auth)
    except PushError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    label = body.label or device_label(request.headers.get("user-agent")) or "A browser"
    key = await push.key()
    try:
        view, new = await asyncio.to_thread(
            push.subscriptions.add, user_id, subscription, label=label, server_key=key.public_key
        )
    except TooMany as exc:
        raise HTTPException(409, detail=str(exc)) from None
    if not new:
        response.status_code = 200
    return PushSubscriptionView(**view)


@router.delete(
    "/v1/me/push/subscriptions/{subscription_id}",
    status_code=204,
    summary="Turn notifications off for one of your browsers",
    responses={403: SESSION, 404: ABSENT},
)
async def remove_push_subscription(
    subscription_id: int,
    who: Principal = Depends(get_principal),
    runtime: Runtime = Depends(get_runtime),
) -> Response:
    push, user_id = _owners(runtime, who)
    if not await asyncio.to_thread(push.subscriptions.remove, user_id, subscription_id):
        raise HTTPException(404, detail="Not Found")
    return Response(status_code=204)


@router.post(
    "/v1/me/push/test",
    response_model=PushTestResult,
    summary="Send a test notification to each of your browsers now",
    responses={403: SESSION, 404: ABSENT},
)
async def send_test_push(
    who: Principal = Depends(get_principal), runtime: Runtime = Depends(get_runtime)
) -> PushTestResult:
    push, user_id = _owners(runtime, who)
    sent = await push.test(user_id)
    return PushTestResult(sent=sent.sent, removed=sent.removed, failed=sent.failed)
