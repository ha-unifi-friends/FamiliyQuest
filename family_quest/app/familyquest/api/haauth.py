"""«Sign in with Home Assistant» in the app on the direct port (haauth.py): start, finish, and the parent settings."""
from __future__ import annotations

import asyncio
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from .. import haauth, loginlog
from .auth import Parent, app_of, kid_token, parent_token, profile_of_ha_user, via_ingress

router = APIRouter()


class StartIn(BaseModel):
    base: str                        # the address of the app in the browser (becomes the client_id)


class FinishIn(BaseModel):
    code: str
    state: str
    nonce: str


class TestIn(BaseModel):
    url: str = ""


def _off(fq, request: Request) -> None:
    """Only on the direct port and only when the parents switched it on (inside Home Assistant the trusted user headers
    are used instead) – otherwise it does not exist."""
    if via_ingress(request) or not haauth.available(fq):
        raise HTTPException(404, "Not Found")


@router.post("/api/ha-auth/start")
async def start(body: StartIn, request: Request) -> dict:
    fq = app_of(request)
    _off(fq, request)
    try:
        client_id = haauth.app_base(body.base, request.headers.get("host"))
    except ValueError:
        raise HTTPException(400, "Unknown address") from None
    if not await haauth.server_bases(fq):              # no trusted address to check the code at: refused right away
        raise HTTPException(409, haauth.NO_SERVER)
    ha = await haauth.browser_base(fq, client_id)
    state, nonce = haauth.make_state(fq, client_id, ha)
    return {"url": haauth.authorize_url(ha, client_id, state), "nonce": nonce}


@router.get("/ha-auth/callback", include_in_schema=False)
def callback(request: Request):
    """Home Assistant sends the browser back here – on to the app, which finishes the sign-in with its nonce."""
    _off(app_of(request), request)
    q = {k: request.query_params[k][:500] for k in ("code", "state", "error") if k in request.query_params}
    return RedirectResponse("../#/ha-auth?" + urlencode(q), status_code=303, headers={"Cache-Control": "no-store"})


@router.post("/api/ha-auth/finish")
async def finish(body: FinishIn, request: Request) -> dict:
    fq = app_of(request)
    _off(fq, request)
    key = "ha-auth:" + loginlog.client_ip(request)
    fq.throttle.check(key)
    try:
        st = haauth.read_state(fq, body.state, body.nonce)
        # never at the address in the state (st["h"]: built from the request – only the browser goes there)
        if not (bases := await haauth.server_bases(fq)):
            raise haauth.HAAuthError(haauth.NO_SERVER)
        user = await haauth.identify(bases, body.code, st["c"])
    except haauth.HAAuthError as e:
        await asyncio.to_thread(loginlog.record, fq, request, "profile", None, False)
        raise HTTPException(403, str(e)) from None
    return await asyncio.to_thread(_signed_in, fq, request, key, user)


def _signed_in(fq, request: Request, key: str, user: dict) -> dict:
    """The database part of the sign-in – in a worker thread (never a write on the event loop)."""
    p = profile_of_ha_user(fq, user["id"])
    if not p:
        loginlog.record(fq, request, "profile", None, False)
        raise HTTPException(403, "Your Home Assistant user is not linked with a profile – ask your parents")
    fq.throttle.ok(key)
    loginlog.record(fq, request, "profile", p["id"], True)
    out = {"token": kid_token(fq, p), "profile": fq.profile_public(p), "ha_user": user["name"]}
    # a parent: the same as a parent PIN login in the app – also the parent token unless the parent area is only
    # offered in Home Assistant (then the parent area stays closed on this port, as with the PIN)
    if p["role"] == "parent" and not fq.db.get_setting("parent_ha_only"):
        out["parent_token"] = parent_token(fq, p["id"], request)
    return out


# ---------------------------------------------------------------- parent settings
def _app_address(fq, request: Request) -> str:
    """The address of the app as this parent's browser sees it. Behind the NGINX app uvicorn knows nothing of the
    https in front (no proxy headers: request.url.scheme is http) – so through a trusted proxy, or when the Host is the
    one of the App URL, the App URL itself (https://ha.example.org/familyquest/ → browser_base https://ha.example.org)."""
    host = request.headers.get("host") or "homeassistant.local"
    pub = fq.db.get_setting("public_url") or ""
    if pub:
        ph = (urlsplit(pub).hostname or "").lower()
        hh = (urlsplit("//" + host).hostname or "").lower()
        if (not via_ingress(request) and loginlog.from_trusted_proxy(request)) or (ph and hh == ph):
            return pub
    return f"{request.url.scheme}://{host}/"


@router.get("/api/parent/ha-app-login")
async def settings(request: Request, me: dict = Parent) -> dict:
    fq = app_of(request)
    return {"on": bool(fq.db.get_setting("ha_app_login")), "url": fq.db.get_setting("ha_app_login_url") or "",
            "auto": await haauth.browser_base(fq, _app_address(fq, request)) if not fq.db.get_setting("ha_app_login_url")
            else None,
            "suggestions": await haauth.suggestions(fq),
            "server_known": bool(await haauth.server_bases(fq)),     # False: the address must be entered first
            "linked": [{"id": p["id"], "name": p["name"], "role": p["role"]} for p in haauth.linked_profiles(fq)]}


@router.post("/api/parent/ha-app-login/test")
async def test(body: TestIn, request: Request, me: dict = Parent) -> dict:
    """Can Family Quest itself reach Home Assistant at this address (and inside Home Assistant)? The browser checks its
    own way there (parent-settings.js haAppLoginBox)."""
    fq = app_of(request)
    try:
        url = haauth.clean_url(body.url) if body.url.strip() else await haauth.browser_base(fq, _app_address(fq, request))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    bases = list(dict.fromkeys([*await haauth.server_bases(fq), url]))
    return {"url": url, "server": any([await haauth.probe(b) for b in bases])}
