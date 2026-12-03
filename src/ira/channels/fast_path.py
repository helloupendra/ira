"""The fast path over HTTP: its switch, the built-in routes, and the learned ones.

Everything here is the caller's own (docs/fast-path.md). Switching the fast path or a
built-in route on or off, and forgetting a learned route, never need a PIN: none of it lets
Ira do anything she could not already do, since every route calls a read-only tool the model
may call too. What makes new routes is learning's ``conversation`` source, which does need
the PIN to switch on (channels/learning.py).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ira import changes
from ira.accounts import Principal
from ira.channels.deps import get_runtime, require, require_session
from ira.channels.schemas import (
    ERRORS,
    FastPathRoute,
    FastPathSeed,
    FastPathUpdate,
    FastPathView,
    OkResponse,
)
from ira.fastpath.service import SEEDS, SWITCH
from ira.runtime import Runtime

router = APIRouter(tags=["learning"], responses=ERRORS)
asker = require("ask")
your_session = require_session("ask")


def fast_path_view(runtime: Runtime, user_id: int) -> FastPathView:
    fast = runtime.fast_path
    offered = {name: tool for name, (tool, _) in runtime.assistant.fast_tools(user_id).items()}
    return FastPathView(
        on=fast.on_for(user_id),
        learning=fast.learns(user_id),
        seeds=[FastPathSeed(**seed) for seed in fast.seeds(user_id, offered)],
        routes=[FastPathRoute(**route) for route in fast.routes(user_id)],
    )


@router.get(
    "/v1/me/fast-path",
    response_model=FastPathView,
    summary="What Ira answers without a model: the built-in routes and the ones she learned",
)
def my_fast_path(
    who: Principal = Depends(asker), runtime: Runtime = Depends(get_runtime)
) -> FastPathView:
    return fast_path_view(runtime, who.user.id)


@router.patch(
    "/v1/me/fast-path",
    response_model=FastPathView,
    summary="Switch the fast path, or one of its built-in routes, on or off",
)
def update_my_fast_path(
    body: FastPathUpdate,
    who: Principal = Depends(your_session),
    runtime: Runtime = Depends(get_runtime),
) -> FastPathView:
    user_id = who.user.id
    unknown = sorted(set(body.seeds or {}) - {seed.id for seed in SEEDS})
    if unknown:
        raise HTTPException(400, detail=f"unknown built-in route(s): {', '.join(unknown)}")
    settings, fast = runtime.assistant.user_settings, runtime.fast_path
    before = (fast.on_for(user_id), sorted(fast.seeds_off(user_id)))
    if body.on is not None:
        settings.set(user_id, SWITCH, None if body.on else False)  # on is the default
    for seed_id, on in (body.seeds or {}).items():
        fast.set_seed(user_id, seed_id, on)
    after = (fast.on_for(user_id), sorted(fast.seeds_off(user_id)))
    if after != before:
        changes.record(
            runtime.store,
            who.actor,
            "fast_path.settings",
            who.user.email,
            channel=who.channel,
            before={"on": before[0], "seeds_off": before[1]},
            after={"on": after[0], "seeds_off": after[1]},
        )
    return fast_path_view(runtime, user_id)


@router.delete(
    "/v1/me/fast-path/routes/{route_id}",
    response_model=OkResponse,
    summary="Forget a route Ira learned",
)
def forget_my_route(
    route_id: str,
    who: Principal = Depends(your_session),
    runtime: Runtime = Depends(get_runtime),
) -> OkResponse:
    if not runtime.fast_path.remove(who.user.id, route_id):
        raise HTTPException(404, detail="no such route")
    return OkResponse()
