"""Drop links over HTTP: the owner makes, lists and revokes them; anyone with one sends.

* ``/v1/me/drop/links``: the owner's own links. For every other account these answer 404,
  word for word what a route that does not exist says.
* ``GET /d/{token}``: the page a link opens, with no sign-in. It never shows whose Drop it
  is, and an unknown, used, expired or revoked link all get the same page: "no longer works".
* ``POST /d/{token}/send``: what is coming (the sender's name, the text, each file's name and
  size). It claims the link's send, keeps the text, and returns the send's own token.
* ``POST /d/{token}/file``: one file of that send, with ``X-Ira-Send: <its token>``.

Nothing is ever read or listed through a link. Both posts need ``X-Ira-Request: 1`` and must
come from this server's own page (the checks every cookie write gets), and each address has
a limit of its own.
"""

from __future__ import annotations

import asyncio
import functools
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError

from ira.accounts import Principal
from ira.channels.deps import check_same_origin, client_ip, get_principal, get_runtime
from ira.channels.limits import limit_body
from ira.channels.schemas import ErrorDetail
from ira.drop import DropError, Item
from ira.droplinks import (
    EXPIRIES,
    MAX_FILES,
    MAX_TEXT,
    MAX_TOTAL_BYTES,
    MB,
    UNTIL_EXPIRY_SENDS,
    LinkClosed,
)
from ira.runtime import Runtime
from ira.web import DROP_LINK_PAGE

SEND_HEADER = "x-ira-send"
MULTIPART_ROOM = 64 * 1024
MAX_JSON_BYTES = 256 * 1024  # 20,000 characters as JSON escapes, and 20 files' names
# The link page: never in a search engine, and its address never sent on to another site.
PAGE_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

router = APIRouter(prefix="/v1/me/drop/links", tags=["drop"])
public = APIRouter(tags=["drop"])

CLOSED = {"model": ErrorDetail, "description": "Unknown, used, expired or revoked: all alike"}
SLOW = {"model": ErrorDetail, "description": "Too many tries from this address"}


# --- the owner's links ---------------------------------------------------------------


class DropLinkMake(BaseModel):
    label: str = Field(
        "",
        max_length=200,
        description="Who it is for, for you alone: the sender never sees it. Plain words, "
        "up to 40 characters.",
    )
    expires: str = Field("24h", description=f"One of {', '.join(EXPIRIES)}.")
    once: bool = Field(
        True,
        description=f"One send, then the link stops. false: it works until it expires, up "
        f"to {UNTIL_EXPIRY_SENDS} sends.",
    )


class DropLinkView(BaseModel):
    id: int
    label: str
    once: bool
    sends: int = Field(description="Sends made through it.")
    sends_left: int
    created_at: str
    expires_at: str


class DropLinkMade(DropLinkView):
    url: str = Field(description="The link to give. Shown this once: only its hash is kept.")


def owner(who: Principal = Depends(get_principal)) -> Principal:
    """The owner, with Drop. Any other account: 404, as if there were no such route."""
    if who.user.role != "owner":
        raise HTTPException(404, detail="Not Found")
    if not who.can("drop"):
        raise HTTPException(403, detail="this credential lacks 'drop'")
    return who


@router.post(
    "",
    status_code=201,
    response_model=DropLinkMade,
    summary="Make a drop link to give someone (the owner only)",
    responses={404: {"model": ErrorDetail, "description": "Not the owner"}},
)
def make_drop_link(
    body: DropLinkMake,
    request: Request,
    who: Principal = Depends(owner),
    runtime: Runtime = Depends(get_runtime),
) -> DropLinkMade:
    try:
        token, link = runtime.drop_links.make(
            who.user.id, label=body.label, expires=body.expires, once=body.once
        )
    except DropError as exc:
        raise HTTPException(exc.status, detail=str(exc)) from None
    base = runtime.public_url or str(request.base_url).rstrip("/")
    return DropLinkMade(**link.public(), url=f"{base}/d/{token}")


@router.get(
    "",
    response_model=list[DropLinkView],
    summary="Your drop links that still work, newest first (the owner only)",
    responses={404: {"model": ErrorDetail, "description": "Not the owner"}},
)
def list_drop_links(
    who: Principal = Depends(owner), runtime: Runtime = Depends(get_runtime)
) -> list[DropLinkView]:
    return [DropLinkView(**link.public()) for link in runtime.drop_links.open_links(who.user.id)]


@router.delete(
    "/{link_id}",
    status_code=204,
    summary="Revoke a drop link: it stops at once (the owner only)",
    responses={404: {"model": ErrorDetail, "description": "No such link, or not the owner"}},
)
def revoke_drop_link(
    link_id: int, who: Principal = Depends(owner), runtime: Runtime = Depends(get_runtime)
) -> Response:
    if not runtime.drop_links.revoke(who.user.id, link_id):
        raise HTTPException(404, detail="no such link")
    return Response(status_code=204)


# --- the page a link opens, and what is sent through it ---------------------------------


@functools.cache
def _template() -> str:
    return DROP_LINK_PAGE.read_text(encoding="utf-8")


def page(runtime: Runtime, state: str, status: int, *, once: bool = True) -> HTMLResponse:
    """The link's page in one of its states: open, gone (no longer works) or slow."""
    html = _template()
    for key, value in {
        "state": state,
        "once": "1" if once else "0",
        "max_files": str(MAX_FILES),
        "max_file_mb": str(runtime.drop.max_file_bytes // MB),
        "max_total_mb": str(MAX_TOTAL_BYTES // MB),
        "max_text": str(MAX_TEXT),
    }.items():
        html = html.replace("{{" + key + "}}", value)
    return HTMLResponse(html, status_code=status, headers=PAGE_HEADERS)


def _gate(request: Request, runtime: Runtime) -> str:
    address = client_ip(request)
    if not runtime.drop_links.allow(address):
        raise HTTPException(429, detail="too many tries from this address; wait 15 minutes")
    return address


async def _announce(runtime: Runtime, item: Item) -> None:
    """A link's item reaches the owner's devices as any new Drop item does."""
    view = item.public()
    await runtime.drop_changed(item.user_id, {"type": "drop", "event": "new", "item": view})


@public.get("/d/{token}", include_in_schema=False)
def link_page(token: str, request: Request, runtime: Runtime = Depends(get_runtime)) -> Any:
    links = runtime.drop_links
    address = client_ip(request)
    if not links.allow(address):
        return page(runtime, "slow", 429)
    link = links.find(token)
    if link is None:
        links.missed(address)
        return page(runtime, "gone", 404)
    return page(runtime, "open", 200, once=link.once)


class SendFile(BaseModel):
    name: str = Field("", max_length=1000)
    size: int = Field(ge=0, description="In bytes.")


class SendStart(BaseModel):
    name: str = Field("", max_length=200, description="The sender's name, if they gave one.")
    text: str = Field("", max_length=1_000_000)
    files: list[SendFile] = Field(default_factory=list, max_length=1000)


class SendStarted(BaseModel):
    send: str | None = Field(
        description="This send's own token, for its files (X-Ira-Send); null when it is done."
    )
    done: bool


class FileKept(BaseModel):
    done: bool = Field(description="This was the send's last file.")


@public.post(
    "/d/{token}/send",
    status_code=201,
    response_model=SendStarted,
    summary="Public: start a send through a drop link (its text is kept now)",
    responses={404: CLOSED, 413: {"model": ErrorDetail, "description": "Too much"}, 429: SLOW},
)
async def start_send(
    token: str, request: Request, runtime: Runtime = Depends(get_runtime)
) -> SendStarted:
    address = _gate(request, runtime)
    check_same_origin(request)
    limit_body(request, MAX_JSON_BYTES, "that is too much text")
    try:
        body = SendStart.model_validate_json(await request.body())
    except ValidationError:
        raise HTTPException(400, detail='send JSON {"name", "text", "files"}') from None
    links = runtime.drop_links
    try:
        send_token, send, items = await asyncio.to_thread(
            links.start,
            token,
            sender=body.name,
            text=body.text,
            files=[(f.name, f.size) for f in body.files],
        )
    except LinkClosed as exc:
        links.missed(address)
        raise HTTPException(exc.status, detail=str(exc)) from None
    except DropError as exc:
        raise HTTPException(exc.status, detail=str(exc)) from None
    for item in items:
        await _announce(runtime, item)
    if send.done:
        await runtime.drop_link_sent(send)
        return SendStarted(send=None, done=True)
    return SendStarted(send=send_token, done=False)


@public.post(
    "/d/{token}/file",
    status_code=201,
    response_model=FileKept,
    summary="Public: one file of a send through a drop link (multipart field 'file')",
    responses={404: CLOSED, 409: {"model": ErrorDetail}, 413: {"model": ErrorDetail}, 429: SLOW},
)
async def send_file(
    token: str, request: Request, runtime: Runtime = Depends(get_runtime)
) -> FileKept:
    address = _gate(request, runtime)
    check_same_origin(request)
    links = runtime.drop_links
    send_token = request.headers.get(SEND_HEADER, "")
    try:
        # Before the body is read: a closed link or a finished send takes no upload at all.
        await asyncio.to_thread(links.sending, token, send_token)
    except LinkClosed as exc:
        links.missed(address)
        raise HTTPException(exc.status, detail=str(exc)) from None
    limit_body(
        request,
        runtime.drop.max_file_bytes + MULTIPART_ROOM,
        f"a file is limited to {runtime.drop.max_file_bytes // MB} MB",
    )
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != (
        "multipart/form-data"
    ):
        raise HTTPException(400, detail="send the file as the multipart field 'file'")
    form = await request.form(max_files=1, max_fields=1)
    try:
        upload = form.get("file")
        if upload is None or isinstance(upload, str):
            raise HTTPException(400, detail="send the file as the multipart field 'file'")
        source = upload.file
        source.seek(0, os.SEEK_END)
        size = source.tell()
        source.seek(0)
        try:
            item, done = await asyncio.to_thread(
                links.receive, token, send_token, source, upload.filename, size
            )
        except LinkClosed as exc:
            raise HTTPException(exc.status, detail=str(exc)) from None
        except DropError as exc:
            raise HTTPException(exc.status, detail=str(exc)) from None
    finally:
        await form.close()
    await _announce(runtime, item)
    if done is not None:
        await runtime.drop_link_sent(done)
    return FileKept(done=done is not None)
