"""GET /v1/me/market: index prices for Market mode, from the configured feed."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ira.accounts import Principal
from ira.channels.deps import get_runtime, require
from ira.market import MarketError
from ira.runtime import Runtime

router = APIRouter(tags=["me"])


@router.get(
    "/v1/me/market",
    summary="Index prices for Market mode, as the configured feed sends them",
    responses={
        200: {"content": {"application/json": {"schema": {"type": "object"}}}},
        404: {"description": "No market feed is set up on this server."},
        502: {"description": "The feed did not answer."},
    },
)
async def my_market(
    _: Principal = Depends(require("ask")), runtime: Runtime = Depends(get_runtime)
) -> JSONResponse:
    if runtime.market is None:
        raise HTTPException(404, detail="market feed not set up")
    try:
        body = await runtime.market.get()
    except MarketError as exc:
        raise HTTPException(502, detail=str(exc)) from None
    return JSONResponse(body, headers={"Cache-Control": "no-store"})
