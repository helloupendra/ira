"""A request body stopped at a limit as it arrives, rather than read whole and then measured."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# Every other body is a few kilobytes of JSON: the largest (Drop's text, a feed item) stay
# well under this.
MAX_BODY_BYTES = 2 * 1024 * 1024
TOO_LARGE = "the request is too large"

# Routes that take a file or audio and stop it at their own limit as it arrives, and the
# share fallback, which never reads its body.
_OWN_LIMIT = re.compile(r"/v1/me/drop|/v1/voice/transcribe|/d/[^/]+/file|/share")


class BodyLimit:
    """Stops every request body at ``limit`` before a route reads it, except on the routes that
    set their own. FastAPI reads a JSON body whole before checking its fields, so without this
    anyone could make the server hold a hundred megabytes per request, signed in or not."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (
            scope["method"] == "POST" and _OWN_LIMIT.fullmatch(scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.limit:
            await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)
            return
        seen = 0

        async def counted() -> Any:
            nonlocal seen
            message = await receive()
            if message.get("type") == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.limit:
                    raise HTTPException(413, detail=TOO_LARGE)
            return message

        await self.app(scope, counted, send)


def limit_body(request: Request, limit: int, too_big: str = "that is too large") -> None:
    """Refuse a declared length past `limit` now, and stop a chunked one when it gets there."""
    declared = request.headers.get("content-length") or ""
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, detail=too_big)
    receive = request.receive
    seen = 0

    async def counted() -> Any:
        nonlocal seen
        message = await receive()
        if message.get("type") == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise HTTPException(413, detail=too_big)
        return message

    request._receive = counted
