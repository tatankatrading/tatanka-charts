"""HTTP + websocket server. Run: uvicorn chartsrv.app:app --host 127.0.0.1 --port 8800 --loop asyncio"""
import asyncio
import base64
import binascii
import json
import hashlib
import heapq
import hmac
import ipaddress
import logging
import math
import os
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette._utils import get_route_path   # the path the routes are found by (FastAPI's routing uses it too)
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field, StrictBool, StrictInt

from . import auth
from . import connections as conns
from . import ibkr_rule, packages, sessions, setup, workers
from . import watchlists as wl
from .alerts import EVERY_MIN_MAX, core_params
from .config import INSTRUMENTS_SETTING, Instrument, clean_instruments, futures_catalog, instruments_file, \
    instruments_state, load_holidays, load_instruments, load_settings, migrate_instruments
from .feeds import make_feeds, quote_feed_names
from .market import DAY_MS, Market, now_ms
from .notify import Notifier
from .feeds import sdk
from .plugins import BUILTIN_DIR as BUILTIN_PLUGINS, Plugins
from .sessions import previous_session_start, session_start
from .store import Store
from .study_alerts import VWAPS as study_vwaps

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # its INFO lines print request URLs: webhook secrets
log = logging.getLogger("chartsrv")
settings = load_settings()


def _web_version(web_dir) -> str:
    """The web app's version: a hash of its files. A page from another version reloads itself (hello's "version")."""
    h = hashlib.sha1()
    for p in sorted(web_dir.rglob("*")) if web_dir.is_dir() else []:
        if p.is_file():
            h.update(p.relative_to(web_dir).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


WEB_VERSION = _web_version(settings.web_dir)


DB_QUIET_S = 60


async def watch_db(store, every: float = 5, after: asyncio.Task | None = None):
    """Another program wrote the database (docker compose exec ... backfill or databento, a tool): once it has been
    quiet a minute, the server restarts, so charts and studies show what it wrote. Its own writes don't count, nor
    those of the start's clean-up on a connection of its own (after: watched from when it is done)."""
    if after is not None:
        await asyncio.wait([after])
    seen, since = store.data_version(), None
    while True:
        await asyncio.sleep(every)
        v = store.data_version()
        if v != seen:
            seen, since = v, time.monotonic()
        elif since is not None and time.monotonic() - since >= DB_QUIET_S:
            log.warning("another program changed the database: restarting so the charts load it")
            restart_server()
            return


def restart_server():
    """Stops the server cleanly and starts it again in the same process (no Docker needed for it): a saved instrument
    list, leaving the simulator. Every open page reconnects and, if anything it shows changed, reloads by itself."""
    app.state.reexec = os.environ.get("CHART_RESTART_EXEC", "1") != "0"   # tests: a plain stop
    # raised inside the process, so uvicorn's own handler stops it cleanly (os.kill would end it at once on Windows)
    asyncio.get_running_loop().call_later(0.5, signal.raise_signal, signal.SIGTERM)


def _local_token(s) -> str:
    """A token for `python -m chartsrv.check` on this PC: written next to the database, readable only there."""
    from .check import token_path
    token = secrets.token_urlsafe(24)
    p = token_path(s)
    try:
        p.write_text(token)
        p.chmod(0o600)
    except OSError as e:
        log.warning("check token not written (%s)", type(e).__name__)
    return token


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = load_settings()
    try:   # edited by hand before each holiday: a typo is logged, not a server that won't start
        sessions.set_calendar(load_holidays(s.config_dir))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        log.error("config/holidays.json not read (%s: %s): CME's usual holiday hours apply until it is fixed",
                  type(e).__name__, e)
        sessions.set_calendar(load_holidays(None))
    store = Store(s.db_path)
    app.state.fresh = setup.init(store)["fresh"]   # a fresh install: the setup guide, and other devices wait
    s = setup.leave_sim(store, s)                 # the simulator left in the setup guide: the real feeds
    migrate_instruments(store)
    instruments = load_instruments(s.config_dir, store)   # the file's, or the list edited in the app
    watchlists = wl.load(store, s.config_dir)
    http = httpx.AsyncClient(timeout=10)
    notifier = Notifier(http, s.discord_webhook, s.ntfy_url)
    packages.use_user_site()   # packages installed from Connections, after the app's own
    plugins = Plugins([BUILTIN_PLUGINS, s.feeds_dir], conns.builtin_ids())   # feed plugins: built in, then yours
    sdk.FEEDS_DIR = s.feeds_dir
    conns.register_plugins(plugins)
    market = Market(s, instruments, watchlists, store, notifier, http, plugins)
    workers.start()   # the worker processes import while the feeds connect
    await market.start(make_feeds(market.s, instruments, market.levels))   # .env, with what Connections saved over it
    app.state.market = market
    market.app_version = WEB_VERSION
    if os.environ.get("CHART_DB_WATCH", "1") != "0":   # tests: off
        market.tasks.append(asyncio.create_task(watch_db(store, after=market.cleaning)))
    app.state.local_token = _local_token(s)
    log.info("feeds=%s notify=%s db=%s", market.feed_names, notifier.channels, s.db_path)
    yield
    await market.stop()
    workers.shutdown(wait=getattr(app.state, "reexec", False))   # a restart: they end first, this process runs on
    await http.aclose()
    store.close()
    if getattr(app.state, "reexec", False):   # restart_server(): this same command again, as a fresh process
        log.warning("restarting")
        if os.name == "nt":   # Windows has no exec in place: a new process, and this one ends
            subprocess.Popen(sys.orig_argv)
        else:
            os.execv(sys.executable, sys.orig_argv)


# Every route is async so it runs on the event loop: the market and its SQLite connection are not thread-safe.
app = FastAPI(title="Tatanka Charts", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)   # the app's files and JSON over a phone's link


@app.exception_handler(RequestValidationError)
async def _invalid(request: Request, exc: RequestValidationError):
    """FastAPI's 422 without the rejected input echoed back (a NaN there made the answer itself fail, a 500)."""
    return JSONResponse(status_code=422, content={"detail": [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")),
                                                              "type": str(e.get("type", ""))} for e in exc.errors()]})


def M() -> Market:
    return app.state.market


# ---- login (auth.py): once a password is set, /api and /ws need a signed-in device -------------------------------------
OPEN = {("GET", "/api/auth"), ("POST", "/api/auth/login"), ("GET", "/api/branding"), ("GET", "/api/branding/logo")}   # the sign-in shows the name


def _who(request) -> str:
    """The address a login try came from: the last X-Forwarded-For entry, the one the proxy in front (tailscale
    serve) wrote; anything before it is whatever the client sent."""
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[-1].strip()[:64] or (request.client.host if request.client else "?")


def _page_scheme(request) -> str:
    """The scheme of the page the browser is on, where the request shows it: the X-Forwarded-Proto a proxy in front
    names (tailscale serve 1.44+, nginx as docs/PHONE.md has it), else the page's own address, which the browser sends
    (the Origin of a sign-in, the Referer of a page's GET: Apache and tailscale serve before 1.44 name no scheme) where
    it is the address the browser asked for, port included, and the browser doesn't say the request comes from another
    page (Sec-Fetch-Site, which it sends to https only). Another site's link sends that site's (http://evil.example/),
    a URL typed in none, and a page on this name's plain http (which an attacker on the network can answer) is another
    page to an https one: "" then, and the cookie is not renewed on such a request (_login, auth_status)."""
    scheme = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if scheme or request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return scheme
    address = request.headers.get("x-forwarded-host", "").split(",")[0].strip() or request.headers.get("host", "")
    fwd = request.headers.get("x-forwarded-port", "").split(",")[0].strip()   # an address with no port: on this one
    for page in (request.headers.get("origin", ""), request.headers.get("referer", "")):
        try:   # the browser's address: a proxy's X-Forwarded-Host first (Apache's defaults send the app's as the Host)
            u, a = urlsplit(page), urlsplit("//" + address)
            port = a.port or (int(fwd) if fwd.isdigit() else PORTS.get(u.scheme))   # as _same_origin reads it
            if u.scheme in ("http", "https") and u.hostname and u.hostname == a.hostname \
                    and (u.port or PORTS[u.scheme]) == port:   # an Origin "null": no address
                return u.scheme
        except ValueError:   # a broken address, a port that is no number
            pass
    return ""


def _secure(request) -> bool:
    """A Secure cookie on an https page, and on the PC itself (browsers take localhost as secure): one on a plain http
    page would never come back, and every sign-in would end at the login form again. The page's scheme where the
    request shows it (_page_scheme), else the request's own."""
    address = request.headers.get("x-forwarded-host", "").split(",")[0].strip() or request.headers.get("host", "")
    try:   # the browser's: a proxy's X-Forwarded-Host first (Apache's defaults send the app's own as the Host)
        host = (urlsplit("//" + address).hostname or "").lower()
    except ValueError:   # a broken [IPv6] address
        host = ""
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    return (_page_scheme(request) or request.url.scheme) == "https"


def _set_cookie(response, request, token: str):
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=_secure(request), path="/")


PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}   # the port an address with none is on


def _same_origin(headers, scheme: str) -> bool:
    """A browser says which page a request comes from (Origin). Another site's page, open in the same browser, may
    not use this app: its Origin must be this app's own address, port included (the Host, or the X-Forwarded-Host
    that tailscale serve passes on). A page on another port of the same name (another program on the PC, another
    tailscale serve port) is another site's too, though the browser sends it this app's cookie. An address with no
    port is on the one X-Forwarded-Port names (a proxy of yours whose Host has none, nginx's $host), else on its
    scheme's default: X-Forwarded-Proto's (tailscale serve's https). Without that, the PC's own address straight from
    its browser is on the scheme the request came in on (`scheme`: the app on port 80), and any other may have come
    through a proxy that names no scheme (tailscale serve before 1.44, Apache), so the page's is taken. Programs
    that aren't browsers send no Origin."""
    origin = headers.get("origin")
    if not origin:
        return True
    proto = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()   # tailscale serve's https
    port = headers.get("x-forwarded-port", "").split(",")[0].strip()   # nginx: proxy_set_header X-Forwarded-Port $server_port
    try:
        o = urlsplit(origin)
        page = ((o.hostname or "").lower(), o.port or PORTS.get(o.scheme))   # the page's name and port
        names = [(headers.get("host", ""), proto or (scheme if setup.is_local(headers, None) else o.scheme)),
                 *((h, proto or o.scheme) for h in headers.get("x-forwarded-host", "").split(","))]
        own = {((u.hostname or "").lower(), u.port or (int(port) if port else PORTS.get(s)))
               for u, s in ((urlsplit("//" + h.strip()), s) for h, s in names if h.strip())}
    except ValueError:   # a port that is no number, a broken [IPv6] address
        return False
    return bool(page[0]) and page in own


TS_NAMES_MAX = 8   # this PC's tailscale serve names kept (setup.TS_NAMES): a renamed PC or tailnet adds its new one


def _own_host(headers, m) -> bool:
    """The address the browser asked for (Host, which a page can't change) is one of this app's: the PC (localhost), an
    IP address, this PC's own tailscale serve name (_own_ts_name), or one in CHART_ALLOWED_HOSTS. Another site's page
    whose name was pointed at this PC (DNS rebinding) sends its own name, and an Origin that matches it, so without this
    it would pass as this app, password or not. A name with no dots counts as another site's too: whoever runs the
    network (a public Wi-Fi) answers for it, so the PC's own name goes in CHART_ALLOWED_HOSTS. A proxy may send the
    app's own address as the Host and the browser's in X-Forwarded-Host (Apache's defaults: 127.0.0.1:8800), which
    _same_origin takes as this app's: every name in it must be one of this app's too."""
    fwd = [h for h in headers.get("x-forwarded-host", "").split(",") if h.strip()]
    return all(_own_name(h, headers, m) for h in (headers.get("host", ""), *fwd))


def _own_name(address: str, headers, m) -> bool:   # one address of _own_host's: the Host, or one X-Forwarded-Host
    try:
        host = (urlsplit("//" + address.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host or host == "localhost" or host in getattr(m.s, "allowed_hosts", ()):
        return True
    if host.endswith(".ts.net"):
        return _own_ts_name(headers, host, m.store)
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _own_ts_name(headers, host: str, store) -> bool:
    """A *.ts.net name is this PC's once a browser opened the app by it over https: tailscale serve holds a certificate
    for this PC's name only. Another name under ts.net pointed at this PC comes straight to the app's port, over plain
    http, and the page's own address says so: the Origin, or the Referer a GET sends instead, neither of which a page
    can change. Through tailscale serve the request has an X-Forwarded-For too: a page's own request can add one, but
    with its http:// address, and a link or a form on an https page can add none. A proxy of yours on plain http adds
    one for it, though, and many say nothing else (Apache, HAProxy, nginx with no X-Forwarded-Proto line), so the
    request must also say it came in over https, X-Forwarded-Proto, and name no other address in X-Forwarded-Host, as
    tailscale serve 1.44 and later does. An older one's name goes in CHART_ALLOWED_HOSTS (docs/PHONE.md). The name is
    kept, so a request that names no page gets in by it from then on (a program, /api/health typed into Safari)."""
    names = store.get_setting(setup.TS_NAMES, None) or []
    if host in names:
        return True
    proto = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()   # tailscale serve 1.44+: https
    fwd_host = headers.get("x-forwarded-host", headers.get("host", "")).strip().lower()   # tailscale serve's: the Host
    try:
        page = urlsplit(headers.get("origin") or headers.get("referer") or "")
        mine = page.scheme == "https" and (page.hostname or "").rstrip(".") == host and bool(headers.get("x-forwarded-for")) \
            and proto == "https" and fwd_host == headers.get("host", "").strip().lower()
    except ValueError:   # a broken address
        return False
    if mine:
        store.set_setting(setup.TS_NAMES, [*names, host][-TS_NAMES_MAX:])
        log.info("this PC's tailscale serve name: %s (the app opened by it over https)", host)
    return mine


OPEN_BODY_MAX = 16_384   # an open route's body (a sign-in: a password and a device name), read before any login
BODY_MAX = 16_000_000    # a signed-in one's: the largest is a chart picture for Discord (12 MB in base64)


async def _small_body(request, most: int = OPEN_BODY_MAX) -> bool:
    """Reads the body of a request no login guards, refusing it once it passes `most` bytes: anyone who reaches the
    port could otherwise have gigabytes held in memory. The route then reads it from here."""
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > most:
        return False
    body = b""
    async for chunk in request.stream():   # sent in chunks, with no length: counted as it comes
        body += chunk
        if len(body) > most:
            return False
    request._body = body   # where Starlette's own body() keeps it, which the route is given
    return True


@app.middleware("http")
async def _login(request: Request, call_next):
    path = get_route_path(request.scope)   # not request.url.path: an odd Host (Starlette < 1.1.0) or a --root-path changes it
    if path.startswith("/api") and not _own_host(request.headers, M()):
        log.warning("refused %s %s for another site's address: %s", request.method, path,   # a proxy's: and X-Forwarded-Host
                    " / ".join(filter(None, (request.headers.get("host"), request.headers.get("x-forwarded-host")))))
        return JSONResponse(status_code=403, content={"detail": "not this app's address (CHART_ALLOWED_HOSTS)",
                                                      "wrong_host": True})   # the page says so (app.js wrongHost)
    if path.startswith("/api") and request.method not in ("GET", "HEAD", "OPTIONS") \
            and not _same_origin(request.headers, request.scope.get("scheme", "http")):
        log.warning("refused %s %s from another site: %s (Host %s)", request.method, path, request.headers.get("origin"),
                    request.headers.get("host"))   # a proxy of yours: it passes on the port too (docs/PHONE.md)
        return JSONResponse(status_code=403, content={"detail": "not from this app"})
    if request.method == "POST" and (request.method, path.rstrip("/")) in OPEN and not await _small_body(request):
        return JSONResponse(status_code=413, content={"detail": "too big"})
    if not path.startswith("/api") or (request.method, path.rstrip("/")) in OPEN:
        return await call_next(request)
    a = M().auth
    if setup.locked(app.state.fresh, a.enabled, M().s) and not setup.is_local(request.headers, None):
        return JSONResponse(status_code=403, content={"detail": "Set a password on the PC first", "need_password": True})
    local = request.headers.get("x-local-token")
    if not a.enabled or (local and hmac.compare_digest(local.encode(), (getattr(app.state, "local_token", "") or "-").encode())):
        if request.method in ("POST", "PUT", "PATCH") and not await _small_body(request, BODY_MAX):
            return JSONResponse(status_code=413, content={"detail": "too big"})
        return await call_next(request)
    sess = a.session(request.cookies.get(auth.COOKIE), touch=bool(_page_scheme(request)))   # renewed from its page only
    if sess is None:
        return JSONResponse(status_code=401, content={"detail": "sign in"})
    request.state.session = sess
    if request.method in ("POST", "PUT", "PATCH") and not await _small_body(request, BODY_MAX):
        return JSONResponse(status_code=413, content={"detail": "too big"})
    response = await call_next(request)
    sets = any(c.startswith(f"{auth.COOKIE}=") for c in response.headers.getlist("set-cookie"))
    if sess["renew"] and not sets:   # a device in use stays signed in (not over a cookie the request itself set)
        _set_cookie(response, request, request.cookies[auth.COOKIE])
    return response


class LoginIn(BaseModel):
    password: str = Field(max_length=auth.MAX_LEN)
    label: str = Field("", max_length=60)


class PasswordIn(BaseModel):
    current: str = Field("", max_length=auth.MAX_LEN)
    new: str | None = Field(None, max_length=auth.MAX_LEN)   # None: login off
    label: str = Field("", max_length=60)                     # this device, which stays signed in
    push: str | None = Field(None, max_length=1000)           # its app notifications' endpoint: they stay with it


def _same_password(a, cfg: dict) -> bool:
    """The password is still the one a slow check (scrypt, in a thread) was given: a change made meanwhile, here or
    with `python -m chartsrv.auth set`, has signed every device out, and the old password must not sign one in."""
    return a.cfg().get("hash") == cfg.get("hash")


@app.get("/api/auth")
async def auth_status(request: Request, response: Response):
    a = M().auth
    sess = a.session(request.cookies.get(auth.COOKIE), touch=bool(_page_scheme(request))) if a.enabled else None
    if sess and sess["renew"]:   # a page load asks this first: the day's renewal reaches the cookie here
        _set_cookie(response, request, request.cookies[auth.COOKIE])
    out = {"enabled": a.enabled, "signed_in": not a.enabled or sess is not None,
           "label": sess["label"] if sess else "", "session": sess["id"] if sess else ""}
    if setup.locked(app.state.fresh, a.enabled, M().s) and not setup.is_local(request.headers, None):
        out.update(signed_in=False, need_password=True)   # a fresh install: set a password on the PC first
    return out


@app.post("/api/auth/login")
async def auth_login(body: LoginIn, request: Request):
    a, who = M().auth, _who(request)
    if not a.enabled:
        raise HTTPException(400, "no password is set")
    wait = a.attempt(who, every=not setup.is_local(request.headers, None))   # the PC: only its own limit
    if wait:
        raise HTTPException(429, f"too many wrong passwords: try again in {wait // 60 + 1} min")
    cfg = a.cfg()
    if not await asyncio.to_thread(auth.verify, body.password, cfg):
        log.warning("wrong password from %s", who)
        raise HTTPException(401, "wrong password")
    if not _same_password(a, cfg):   # changed while it was checked: the old one signs no device in
        raise HTTPException(401, "the password changed: sign in again")
    a.ok(who)
    response = JSONResponse({"ok": True})
    _set_cookie(response, request, a.start(body.label))
    return response


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
    token = request.cookies.get(auth.COOKIE)
    if token and M().auth.end(token):
        M().push.signed_out(auth.session_id(token))   # its app notifications too
        M().drop_clients()
    response = JSONResponse({"ok": True})
    response.delete_cookie(auth.COOKIE, path="/")
    return response


@app.put("/api/auth/password")
async def auth_password(body: PasswordIn, request: Request):
    """Sets, changes (the current one needed) or with new=null turns off the password. Setting it signs this device
    in and every other device out, and ends their app notifications; this device's stay (push: its page's endpoint,
    which the server can't tell otherwise when login was off)."""
    a, who = M().auth, _who(request)
    cfg = a.cfg()
    if a.enabled:   # a signed-in device, or the PC: someone guessing from many addresses doesn't lock it out
        mine = getattr(request.state, "session", None) is not None or setup.is_local(request.headers, None)
        wait = a.attempt(who, every=not mine)
        if wait:
            raise HTTPException(429, f"too many wrong passwords: try again in {wait // 60 + 1} min")
        if not await asyncio.to_thread(auth.verify, body.current, cfg):
            raise HTTPException(403, "the current password is wrong")
        a.ok(who)
    if body.new is None:
        if not a.enabled:
            raise HTTPException(400, "no password is set")
        if not _same_password(a, cfg):
            raise HTTPException(409, "the password changed meanwhile: try again")
        a.turn_off()
        M().drop_clients()
        response = JSONResponse({"enabled": False})
        response.delete_cookie(auth.COOKIE, path="/")
        return response
    try:
        new = await asyncio.to_thread(auth.make_hash, body.new)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if not _same_password(a, cfg):   # another device (or the CLI) changed it while this one was hashed: that one stays
        raise HTTPException(409, "the password changed meanwhile: try again")
    a.save(new)
    a.end_all()
    token = a.start(body.label)
    mine = getattr(request.state, "session", None)   # this device's app notifications stay, with its new sign-in:
    M().push.signed_out(keep=mine and mine["id"], now=auth.session_id(token), endpoint=body.push)   # every other's go
    M().drop_clients()
    response = JSONResponse({"enabled": True})
    _set_cookie(response, request, token)
    return response


@app.get("/api/auth/sessions")
async def auth_sessions(request: Request):
    sess = getattr(request.state, "session", None)
    return {"sessions": [{**s, "current": bool(sess and s["id"] == sess["id"])} for s in M().auth.sessions()]}


@app.delete("/api/auth/sessions/{sid}", status_code=204)
async def auth_session_end(sid: str):
    if not M().auth.end_id(sid):
        raise HTTPException(404, "no such session")
    M().push.signed_out(sid)   # its app notifications too: a lost phone signed out gets no more alerts
    M().drop_clients()


@app.post("/api/auth/sessions/end-others")
async def auth_end_others(request: Request):
    keep = request.cookies.get(auth.COOKIE)
    n = M().auth.end_all(keep=keep)
    M().push.signed_out(keep=keep and auth.session_id(keep))   # their app notifications too
    M().drop_clients()
    return {"ended": n}


# If/Then alerts: the rows chosen, each named by its LO and HI as written in the block (they hold through a new paste).
# Any finite number: the block takes any (a no-top HI written 99999999999999 is a row like any other), and these are
# only compared with the block's, never traded.
_IfPrice = Annotated[float, Field(allow_inf_nan=False)]
IfThenRows = Literal["all"] | Annotated[list[tuple[_IfPrice, _IfPrice]], Field(max_length=200)]


class AlertIn(BaseModel):
    symbol: str
    kind: Literal["price", "level", "study", "ind", "ifthen", "lvidx", "flow"]
    study: Literal["vwap", "rth_vwap", "vwap_week", "vwap_month", "vwap_quarter", "vwap_year", "poc", "vah", "val", "orng"] | None = None
    line: dict | None = None                        # orng: an opening range's or session level's line (orng.clean)
    band: float = Field(0, ge=-100, le=100, allow_inf_nan=False)   # VWAP band: its multiplier, signed; 0 = the VWAP itself
    mode: Literal["sd", "pct"] = "sd"               # ...in standard deviations, or percent of the VWAP (the chart copy's)
    profile: Literal["eth", "rth"] = "eth"          # POC/VAH/VAL of the ETH (17:00) or RTH session
    which: Literal["current", "previous"] = "current"
    price: float | None = Field(None, allow_inf_nan=False, gt=-1e12, lt=1e12)
    # a channel: enter, exit; an indicator alert's also inside, outside
    direction: Literal["cross", "above", "below", "gt", "lt", "enter", "exit", "inside", "outside"] = "cross"
    price2: float | None = Field(None, allow_inf_nan=False, gt=-1e12, lt=1e12)   # the channel's other edge (enter, exit)
    expires: int | None = Field(None, ge=0, le=4_102_444_800_000)   # epoch ms; the alert switches itself off then
    levels: list[str] | Literal["all"] = "all"
    rows: IfThenRows = "all"                        # If/Then alerts: every row of the plan, or these
    tolerance_ticks: int = Field(0, ge=0, le=200)
    rearm_ticks: int = Field(8, ge=1, le=2000)
    repeat: bool | None = None
    # Once every N minutes (repeats); 0/None: Every time. A whole number as JSON has it (not true, "5" or 5.0), as a
    # drawn line's (drawings.clean)
    every_min: StrictInt | None = Field(None, ge=0, le=EVERY_MIN_MAX)
    note: str = Field("", max_length=200)
    a: dict | None = None                           # indicator alerts: the series that crosses...
    b: dict | None = None                           # ...the one it crosses: a series or {value} (a channel's upper bound)
    c: dict | None = None                           # ...a channel's lower bound (enter, exit, inside, outside)
    spec: str = "5m"                                # ...on these bars
    on: Literal["close", "bar"] = "close"           # ...checked on bar close, or intrabar once a bar
    rth: bool = False                               # ...regular-hours bars only, as an RTH chart
    future: Literal["ES", "NQ"] | None = None       # lvidx (an index's ES levels on SPX lines): whose levels; None: the index's
    prov: bool = True                               # ...the provisional lines before 08:31 CT too, as the chart draws them
    flow: dict | None = None                        # what an order flow alert watches (flow_alerts.clean)
    replaces: int | None = Field(None, ge=1, le=2 ** 53)   # an edit: the alert this one takes the place of
    ibkr: bool = False                              # a price alert set on a chart showing Interactive Brokers data


class AlertPatch(BaseModel):
    enabled: bool | None = None
    repeat: bool | None = None
    every_min: StrictInt | None = Field(None, ge=0, le=EVERY_MIN_MAX)   # Once every N minutes; 0: Every time
    note: str | None = Field(None, max_length=200)
    price: float | None = Field(None, allow_inf_nan=False, gt=-1e12, lt=1e12)   # price alerts: moved (re-arms it)
    price2: float | None = Field(None, allow_inf_nan=False, gt=-1e12, lt=1e12)
    direction: Literal["cross", "above", "below", "gt", "lt", "enter", "exit"] | None = None
    expires: int | None = Field(None, ge=0, le=4_102_444_800_000)   # 0 = never
    tolerance_ticks: int | None = Field(None, ge=0, le=200)
    rearm_ticks: int | None = Field(None, ge=1, le=2000)   # level, study, If/Then and zone alerts: how far price goes to re-arm
    rows: IfThenRows | None = None                  # If/Then alerts: the rows it watches (it takes a first look again)
    ibkr: bool = False                              # moved on a chart showing Interactive Brokers data


def _ibkr_price(m, sym: str, free: bool, said: bool) -> bool:
    """A price alert (or an order flow alert near a price) set or moved now at a price that may be Interactive Brokers data
    (ibkr_rule.py): the page says its chart shows some (its bars or volume profiles), or the server's own record does (the symbol's latest chart's bars,
    its quote now; a future's trades). Kept with the alert (params "ibkr"): it then goes to the app notifications and
    the private Discord channels only, wherever its quotes come from later."""
    return said or bool(ibkr_rule.chart_why(m, sym) or (free and ibkr_rule.value_why(m, sym)))


def _ifthen_rows(rows) -> str | list:
    """An If/Then alert's row choice as kept: "all", or each row's [LO, HI] once."""
    if rows == "all":
        return "all"
    out = []
    for lo, hi in rows:
        if [lo, hi] not in out:
            out.append([lo, hi])
    if not out:
        raise HTTPException(400, "choose at least one If/Then row, or all rows")
    return out


def _price_params(inst, price: float, direction: str, price2: float | None) -> dict:
    """inst None: a stock's, a series' or a formula's alert (free_alerts), its prices as given."""
    from .free_alerts import free_round
    rnd = inst.round if inst else free_round
    if direction in ("inside", "outside"):
        raise HTTPException(400, "inside and outside a channel are for indicator alerts: a price alert enters or exits one")
    params = {"price": rnd(price), "direction": direction}
    if direction in ("enter", "exit"):
        if price2 is None:
            raise HTTPException(400, "a channel needs both edges")
        lo, hi = sorted((rnd(price), rnd(price2)))
        if lo == hi:
            raise HTTPException(400, "a channel's edges must differ")
        params.update(price=lo, price2=hi)
    return params


def _every(params: dict, every_min: int | None, repeat: bool | None) -> bool | None:
    """Once every N minutes into params (0: none, Every time), and the repeat that goes with it: N repeats, so it turns
    repeat on, and asking for Only once with it is an error. Returns the repeat to set (None: as it is)."""
    if every_min is None:
        return None
    if not every_min:
        params.pop("every_min", None)
        return None
    if repeat is False:
        raise HTTPException(400, "Once every N minutes repeats: it can't be Only once too")
    params["every_min"] = every_min
    return True


def _expiry(expires: int | None) -> int | None:
    if not expires:
        return None
    if expires <= int(time.time() * 1000):
        raise HTTPException(400, "the expiration is in the past")
    return expires


@app.get("/api/health")
async def health():
    return M().health()


@app.get("/api/instruments")
async def instruments():
    return {s: i.to_dict() for s, i in M().instruments.items()}


# ---- Connections > Instruments: the chartable futures; one added applies at once, other changes at a restart ---------
@app.get("/api/instruments/config")
async def instruments_config():
    """The list as edited (or config/instruments.json's), where it is from, and pending: it differs from what runs."""
    m = M()
    return _inst_state(m)


def _inst_state(m) -> dict:
    """The Instruments card's state, with the running list's version: a save made from an older view is refused."""
    return {**instruments_state(m.s.config_dir, m.store, m.instruments), "version": m.config_hash(saved=True),
            "contracts": dict(m.contracts)}   # the contract each is on now (NinjaTrader's C lines)


class InstrumentsIn(BaseModel):
    instruments: list[dict] = Field(..., max_length=60)
    version: str | None = Field(None, max_length=40)   # the list it was edited from (GET's version)


@app.put("/api/instruments/config")
async def instruments_put(body: InstrumentsIn):
    """Saves the list ([{symbol, name, tick_size, point_value, rth, calendar, sim_price, sim_follow}]); the
    file's own list saved again means the file applies. Restart (POST /api/server/restart) to use it."""
    m = M()
    if body.version is not None and body.version != m.config_hash(saved=True):
        raise HTTPException(409, "The list changed meanwhile (a future opened on another device?): reopen it and edit again")
    try:
        new = clean_instruments(body.instruments)
        file = clean_instruments([{"symbol": k, **v} for k, v in instruments_file(m.s.config_dir).items()])
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.store.set_setting(INSTRUMENTS_SETTING, None if new == file else new)
    await _apply_live(m)
    m.broadcast({"type": "connections", "notify": m.notifier.channels, "feeds": m.feed_names})
    return _inst_state(m)


async def _apply_live(m):
    """Futures added, or how they roll changed: live at once, no restart. Any other change or a removal still restarts
    the server (the page asks, as pending says), as does the simulator, which makes its trades for the list it
    started with."""
    want = load_instruments(m.s.config_dir, m.store)
    if m.s.feed == "sim" or not all(s in want and replace(want[s], contract=i.contract) == i for s, i in m.instruments.items()):
        return
    rolls = {s: want[s] for s, i in m.instruments.items() if want[s].contract != i.contract}
    if rolls:   # only how some roll: the add-on hears it at once
        m.instruments.update(rolls)
        m._owners_changed()
    added = {s: i for s, i in want.items() if s not in m.instruments}
    await m.add_instruments(added)
    if rolls and not added:   # other pages hear the new version (add_instruments says it otherwise)
        m.broadcast({"type": "instruments", "instruments": {s: i.to_dict() for s, i in m.instruments.items()},
                     "catalog": m.catalog(), "config": m.config_hash()})


class FutureIn(BaseModel):
    symbol: str = Field(..., max_length=8)


@app.post("/api/instruments/add")
async def instruments_add(body: FutureIn):
    """A future from the catalog opened in a chart: added for good and live at once, no restart."""
    try:
        return (await M().add_future(body.symbol.strip().upper())).to_dict()
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.delete("/api/instruments/config")
async def instruments_reset():
    """Back to config/instruments.json at the next start."""
    m = M()
    m.store.set_setting(INSTRUMENTS_SETTING, None)
    await _apply_live(m)
    m.broadcast({"type": "connections", "notify": m.notifier.channels, "feeds": m.feed_names})
    return _inst_state(m)


@app.get("/api/setup")
async def setup_get(request: Request):
    """The setup guide's state: done, the step it is on, the trade feed (sim: the simulator still runs), the watchlist's
    quote feeds, login, and whether this device is the PC itself (a password can be skipped only there)."""
    m = M()
    st = m.store.get_setting(setup.SETTING, None) or {"done": True, "step": 0}
    return {"done": bool(st.get("done")), "step": int(st.get("step", 0)), "feed": m.s.feed,
            "quotes": quote_feed_names(m.s), "login": m.auth.enabled, "local": setup.is_local(request.headers, None),
            "left_sim": m.store.get_setting(setup.LEAVE_SIM, None) == "done"}


class SetupIn(BaseModel):
    step: int = Field(0, ge=0, le=10)
    done: bool = False


@app.put("/api/setup")
async def setup_put(body: SetupIn):
    m = M()
    st = m.store.get_setting(setup.SETTING, None) or {}
    m.store.set_setting(setup.SETTING, {**st, "step": body.step, "done": body.done})
    return {"ok": True}


@app.post("/api/setup/leave-sim")
async def setup_leave_sim():
    """Off the simulator: its invented trades and bars go (a copy of the database is kept), then a restart on the real
    feeds. Only while the simulator runs."""
    m = M()
    if m.s.feed != "sim":
        raise HTTPException(400, "the simulator is not running")
    d = m.backups.disk()   # the restart copies the whole database first: room for it, and a little over
    if d["free"] < d["db"] * 1.1 + 50_000_000:
        raise HTTPException(507, f"Not enough free disk space to leave the simulator: the database ({d['db'] / 1e9:.1f} "
                                 f"GB) is copied first, and {d['free'] / 1e9:.1f} GB are free where it is. Free some "
                                 "space, then try again.")
    m.store.set_setting(setup.LEAVE_SIM, "pending")
    log.warning("leaving the simulator: market data is deleted at the restart")
    restart_server()
    return {"ok": True}


@app.post("/api/server/restart")
async def server_restart():
    """Stops the server cleanly and starts it again (restart_server)."""
    log.warning("restart asked from the app")
    restart_server()
    return {"ok": True}


@app.get("/api/levels/{symbol}")
async def levels(symbol: str, until: int | None = None):
    """The symbol's daily levels as the Daily levels study draws them (P, R1..., S1...). until: bar replay's clock,
    the levels shown then (Levels.as_of)."""
    m = M()
    replaying, until = until is not None, _until(until)
    ls = m.levels.get(symbol.upper()) if until is None else m.levels.as_of(symbol.upper(), until)
    if not ls:
        if replaying:   # none then: an answer, not an error (a replay asks every 15 minutes of its clock)
            return None
        raise HTTPException(404, f"no levels for {symbol}")
    return ls.to_dict()


@app.get("/api/index_levels/{future}")
async def index_levels(future: str, days: int = Query(10, ge=1, le=60), until: int | None = None):
    """The ES levels on SPX study (NQ on NDX): each of the last `days` trading days' levels, its basis (fixed at 08:31
    CT; provisional before) and the lines converted (index_levels.py). until: bar replay's clock."""
    from . import index_levels as il
    fut = future.upper()
    if fut not in il.PAIRS:
        raise HTTPException(404, f"no index for {future}: {', '.join(il.PAIRS)}")
    return await il.answer(M(), fut, days, _until(until), now_ms())


@app.get("/api/vp/{kind}")
async def volume_profile(kind: str, symbol: str, key: str = "", have: str = "", s: str = "", until: int | None = None,
                         rid: str = "", rth: bool = False, tz: str = "", nodev: str = ""):
    """The Session (prof), Auto Anchored (aavp) or Periodic (pvp) volume profile of a symbol, ported from the Tatanka
    NinjaTrader indicators, with their saved settings (/api/indicators). key and have: the build named by an earlier
    answer and the starts (epoch ms, comma-separated) of the finished profiles held from it, sent back without rows.
    s: the settings to use (JSON, as the chart shows them: a chart tab can have its own) instead of the saved ones.
    until: bar replay's clock (epoch ms): the profiles as they stood then; rid: the replaying chart (its own build).
    rth: an RTH chart's, from its regular hours' minutes or trades, as NinjaTrader's on its template. tz: the chart's time
    zone (an IANA name), the Session VP's window's with Session time zone on Chart. nodev: of the held sessions (have),
    those the chart has no per-bar values of yet (Session VP): sent with them once they are worked out."""
    from .vp_service import KINDS
    m = M()
    sym = symbol.upper()
    if kind not in KINDS:
        raise HTTPException(404, f"no volume profile {kind!r}")
    if sym not in m.instruments:   # a stock charted from IBKR: its history from there (ib_history.py)
        from .ext import chart_symbol
        try:
            sym = chart_symbol(symbol, m.instruments, m.symbols.only_futures)
        except ValueError:
            raise HTTPException(404, f"unknown symbol {symbol}") from None
        if not m.ibhist.can(sym):
            raise HTTPException(404, f"no 1-minute bars of {sym} here")
    try:
        held = {int(x) for x in have.split(",")[:200] if x}
        lack = {int(x) for x in nodev.split(",")[:200] if x}
    except ValueError:
        raise HTTPException(400, "have, nodev: epoch ms, comma-separated") from None
    settings = None
    if s:
        from .indicators import clean
        try:
            settings = clean(kind, json.loads(s[:20_000]))
        except (ValueError, TypeError) as e:
            raise HTTPException(400, f"s: {e}") from None
    zone = tz[:64] if re.fullmatch(r"[A-Za-z0-9_+\-/]{1,64}", tz) else ""
    return await m.vp.get(kind, sym, key[:64], held, settings, _until(until), rid[:40], rth, zone, lack & held)


@app.get("/api/profile")
async def profile(symbol: str, start: int | None = None, end: int | None = None, sessions: int | None = None,
                  rth: bool = False, until: int | None = None):
    """Volume profile for [start, end) in epoch ms (visible range), or for the last N sessions (composite); rth: their
    regular hours only (an RTH chart's bars). until: bar replay's clock: nothing traded after it counts."""
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    until = _until(until)
    if until is not None:
        until = until // 60_000 * 60_000   # to its minute, as the other studies: none of a minute's trades after it
    now = now_ms() if until is None else until - 1
    if sessions:
        start = previous_session_start(now + 1)   # the session trading now, or the last one (weekend, break)
        for _ in range(max(1, min(sessions, 60)) - 1):
            start = previous_session_start(start)
        end = now + 1
    if start is None:
        raise HTTPException(400, "give start (and end) or sessions")
    end = end or now + 1
    if until is not None:
        end = min(end, until)
    if end <= start or end - start > 90 * DAY_MS:
        raise HTTPException(400, "range must be positive and at most 90 days")
    return await m.range_profile(sym, start, end, rth) or {}


class AmtAlertsIn(BaseModel):
    on: bool
    minutes: int | None = Field(None, ge=1, le=30)   # the chart it is switched on from: its bars...
    set: dict | None = None                          # ...and its own settings: the alerts are on what it draws


@app.get("/api/amt")
async def amt_info():
    """The Toolkit's version, its settings (schema: groups, labels, choices and bounds as in NinjaTrader; defaults:
    NinjaTrader's), this server's changes from them: every chart's (overrides) and each symbol's alert settings
    (symbols; the names in per_symbol), and the per-symbol alert switches."""
    from . import amt
    from .amt_hub import DEFAULTS, PER_SYMBOL, SCHEMA, SHARED
    m = M()
    return {"version": amt.VERSION, "schema": SCHEMA, "defaults": DEFAULTS, "overrides": m.amt.overrides,
            "symbols": m.amt.per_symbol, "shared": sorted(SHARED), "per_symbol": sorted(PER_SYMBOL),
            "alerts": m.amt.alert_cfg, "runners": m.amt.health()}


def _amt_said(m):
    """Every page hears the AMT settings, each symbol's alert settings and the per-symbol alert switches as they are now
    (a layout's page, a chart not showing the Toolkit, another device), so none saves over them from an old copy, and
    a page shows each symbol's own: a change of NQ's leaves what an ES chart shows as it is."""
    m.broadcast({"type": "amt_settings", "overrides": m.amt.overrides, "symbols": m.amt.per_symbol, "alerts": m.amt.alert_cfg})


def _alert_symbol(m, symbol: str | None) -> str | None:
    """The symbol whose alert settings a change is for (None: every symbol's), the AMT Toolkit's or Gap Analysis'; 404
    if it is no instrument."""
    if symbol is None:
        return None
    if symbol.upper() not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    return symbol.upper()


@app.put("/api/amt/settings")
async def amt_settings(overrides: dict, symbol: str | None = None):
    """The settings, all of them: what is left out goes back to NinjaTrader's default. The alert settings (per_symbol in
    GET /api/amt) are the symbol's, every chart of it (?symbol=NQ), or with no symbol every symbol's; the rest every
    chart's."""
    m = M()
    sym = _alert_symbol(m, symbol)
    try:
        m.amt.set_overrides(overrides, sym)
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e).strip("'\""))
    _amt_said(m)
    return {"overrides": m.amt.overrides, "symbols": m.amt.per_symbol}


@app.patch("/api/amt/settings")
async def amt_settings_change(changes: dict, symbol: str | None = None):
    """Only the settings that changed, over the server's as they are now (one at its default goes back to it): the
    alert settings the symbol's (?symbol=NQ: every NQ chart's; with no symbol every symbol's), the rest every chart's."""
    m = M()
    sym = _alert_symbol(m, symbol)
    try:
        m.amt.merge_overrides(changes, sym)
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e).strip("'\""))
    _amt_said(m)
    return {"overrides": m.amt.overrides, "symbols": m.amt.per_symbol}


@app.post("/api/amt/settings/check")
async def amt_settings_check(overrides: dict, symbol: str | None = None):
    """A chart's own AMT settings, checked as the Toolkit does, without saving them: the chart keeps them (with its
    symbol's alert settings, or with none given NinjaTrader's)."""
    m = M()
    sym = _alert_symbol(m, symbol)
    try:
        return {"overrides": m.amt.chart_settings(overrides, sym)[1]}
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e).strip("'\""))


class LevelsPasteIn(BaseModel):
    text: str = Field("", max_length=1_048_576)


@app.get("/api/amt/levels/{symbol}")
async def amt_levels(symbol: str):
    """Where the symbol's daily levels come from: the levels file or link, else its pasted line."""
    return M().daily.status(_ifthen_symbol(symbol))


@app.put("/api/amt/levels/{symbol}")
async def amt_levels_paste(symbol: str, body: LevelsPasteIn):
    """The symbol's "Paste Levels Here" line, as TradingView takes it (date, pivot, prices) or the labeled block."""
    m = M()
    sym = _ifthen_symbol(symbol)
    try:
        m.daily.set_paste(sym, body.text)
    except ValueError as e:
        raise HTTPException(400, f"Levels rejected: {e}") from None
    m.amt.levels_changed(sym)
    m.levels_changed()   # the Daily levels study's and level alerts' too
    status = m.daily.status(sym)
    m.broadcast({"type": "amt_levels", "symbol": sym, "status": status})
    return status


@app.put("/api/amt/alerts/{symbol}")
async def amt_alerts(symbol: str, body: AmtAlertsIn):
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        m.amt.set_alerts(sym, body.on, body.minutes, body.set)
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e).strip("'\""))
    _amt_said(m)
    return m.amt.alert_cfg[sym]


@app.get("/api/tpo")
async def tpo_profile(request: Request, symbol: str, spec: str, rth: bool = False, until: int | None = None):
    """Tatanka TPO Profile for a minute or hour chart. Any TPO setting can be added as a query parameter,
    e.g. &SessionTime=0800-1330&ShowLive=true. rth: an RTH-only chart's (its regular-hours bars and daily bars).
    until: bar replay's clock (epoch ms): the profile as it stood then."""
    from . import tpo
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    minutes = _time_chart(spec)
    overrides = {}
    for k, v in request.query_params.items():
        if k in ("symbol", "spec", "rth", "until"):
            continue
        d = tpo.DEFAULTS.get(k)
        if isinstance(d, bool):
            v = {"true": True, "false": False}.get(v.lower(), v)
        elif isinstance(d, int):
            try:
                v = int(v)
            except ValueError:
                pass
        overrides[k] = v
    try:
        s = tpo.settings(overrides)
    except ValueError as e:
        raise HTTPException(400, str(e))
    from .tpo_service import own_hours
    return await m.tpo.get(sym, minutes, own_hours(s, m.instruments[sym].rth), rth, _until(until))   # its own hours


@app.get("/api/tpo/live")
async def tpo_live(symbol: str, start: int = Query(ge=0, le=4_102_444_800_000), end: int = Query(ge=0, le=4_102_444_800_000),
                   until: int | None = None):
    """The developing TPO profile's high, low and stats now (a Tatanka Charts addition, for the stats under it and its
    50% line): of the minutes from start to end, the window (win) /api/tpo's answer gave it. The chart asks every few
    seconds between answers. until: bar replay's clock."""
    from .tpo_service import LIVE_SPAN_MS
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    if not 0 < end - start <= LIVE_SPAN_MS:
        raise HTTPException(400, "start must be before end, at most 26 hours")
    return await m.tpo.live(sym, start, end, _until(until))


class TpoAlertsIn(BaseModel):   # strict: true or false, a whole number (set_alerts says what a chart must be: 400)
    on: StrictBool
    minutes: StrictInt | None = None   # the chart it is switched on from: its bars (a minute or hour chart, to 24 hours),
    rth: StrictBool = False            # its hours (an RTH chart's: the regular hours only)...
    set: dict | None = None            # ...and its TPO settings (each one checked): the alert is on the POC it draws


@app.get("/api/tpo/alerts")
async def tpo_alerts_info(symbol: str | None = None):
    """The TPO Profile's prior POC alert of each instrument (a Tatanka Charts addition): its config (on, minutes, rth, set)
    and, while on, the POC it watches (poc; from and to: its session's first and last bar close; next: when the target
    next switches) or why none (why). ?symbol=NQ: NQ's only (an unknown one 404)."""
    m = M()
    alerts = m.tpo_alerts.shown()
    sym = _alert_symbol(m, symbol)
    return {"alerts": {k: v for k, v in alerts.items() if k == sym} if sym else alerts}


@app.put("/api/tpo/alerts/{symbol}")
async def tpo_alerts(symbol: str, body: TpoAlertsIn):
    """The symbol's prior POC alert on or off; switched on, on the bars, hours and TPO settings of the chart sending it.
    Every page hears it ("tpo_alerts")."""
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        m.tpo_alerts.set_alerts(sym, body.on, body.minutes, body.rth, body.set)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return m.tpo_alerts.shown().get(sym, {"on": False})


@app.get("/api/older")
async def older_bars(request: Request, symbol: str, spec: str, before: int = Query(ge=0, le=4_102_444_800_000),
                     count: int = 1000, rth: bool = False, have: int = 0):
    """Bars before `before` (a chart's first bar's open, epoch ms) for a chart scrolled or zoomed out past it: up to
    `count`, built as the chart's own are (older.py). more: older ones are stored still; approx: some were built from
    1-minute bars (volume, range and Renko bars where no trades are stored). Past the stored minutes, NinjaTrader is
    asked for older ones (gapfill.want_older, add-on 20+): fetching, and the page asks again; why, when there are no
    more: limit (NinjaTrader has none older), wait (it didn't answer: asked again in a few minutes) or stored."""
    from .bars import parse_spec
    from .older import CAL_DAYS, FALLBACK, MAX_COUNT
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        sp = parse_spec(spec)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if not 1 <= count <= MAX_COUNT:
        raise HTTPException(400, f"count: 1 to {MAX_COUNT}")
    inst = m.instruments[sym]
    rth = bool(rth and inst.rth)
    e = m.series.get((sym, sp.text + ("@rth" if rth else ""))) if hasattr(m, "series") else None   # the chart's own bars
    gate = getattr(m, "older_gate", None)
    if gate is None:
        gate = m.older_gate = asyncio.Semaphore(1)
    async with gate:   # one at a time for every chart: a chart's history (the same workers) never waits behind several
        if await request.is_disconnected():   # gone while it waited (scrolled on, another symbol): not built for none
            return {"bars": [], "more": True, "approx": False, "next": None}
        d = await workers.run("chart", workers.build_older, m.store.path, sym, sp, inst.tick_size, inst.decimals,
                              inst.rth, rth, inst.calendar, before, count, m.store.max_tick_rowid(),
                              max(0, min(have, MAX_COUNT)), getattr(e, "built", None))
    if not d["more"]:
        d["why"] = "stored"
        # only for a chart whose first bar is at the stored minutes' first (a D/W/M chart's older days can be the free
        # data's, from before anything stored: NinjaTrader's minutes would land after those, never shown)
        floor = m.gapfill.floor(sym) if hasattr(m, "gapfill") else None
        edge = floor is not None and before >= floor - (int(CAL_DAYS[sp.cal] * sp.mult * DAY_MS) if sp.cal
                                                       else sp.size * 1000 if sp.kind == "time" else DAY_MS)
        if edge and (sp.from_minutes or sp.kind in FALLBACK):   # (seconds and tick bars need trades: NinjaTrader sends minutes)
            # as far back as the chart wants, a month at least: a bar's span (a volume bar's: a month) times the count
            span = int(sp.size * 1000 * count * 1.5) if sp.kind == "time" else 0
            got = m.gapfill.want_older(sym, span) if hasattr(m, "gapfill") else "off"
            if got == "fetching":
                d.update(more=True, fetching=True, why=None)
            elif got in ("limit", "wait"):
                d["why"] = got
    return d


def _until(until: int | None) -> int | None:
    """Bar replay's clock, a study as it stood then: None (live) from the present on."""
    return None if until is None or until >= now_ms() else max(until, 0)


def _time_chart(spec: str):
    from .bars import parse_spec
    try:
        sp = parse_spec(spec)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if sp.kind != "time" or sp.cal or sp.size % 60:
        raise HTTPException(400, "use a minute or hour chart")
    return sp.size // 60


@app.get("/api/gaps")
async def gap_analysis(symbol: str, spec: str, RthStart: int = 83000, RthEnd: int = 150000,
                       MinimumGapPoints: float = 0.0, UseInstrumentHours: bool = True, days: int = 90, rth: bool = False,
                       until: int | None = None, start: int | None = Query(None, ge=0, le=4_102_444_800_000)):
    """Tatanka Gap Analysis over the last `days` of the chart's bars, forming bar included. rth: an RTH-only
    chart's bars (the gap opens at its first regular-hours bar). UseInstrumentHours: the RTH times at the instrument's
    own regular hours (the default), or as typed. until: bar replay's clock: the gaps as they stood then. A seconds
    chart (1s-59s, as NinjaTrader allows Second charts): over its own bars from `start` (its first bar's open; none:
    its last 3000 bars' time; in replay, the session before the clock's at the latest) on, built from the stored
    trades."""
    from . import gaps
    from .bars import parse_spec
    from .gaps_service import DAYS_MAX
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        sp = parse_spec(spec)
    except ValueError as e:
        raise HTTPException(400, str(e))
    seconds = sp.kind == "time" and not sp.cal and sp.size < 60
    if not seconds and (sp.kind != "time" or sp.cal or sp.size % 60):
        raise HTTPException(400, "use a minute, hour or second chart")   # NinjaTrader's Minute or Second
    minutes = None if seconds else sp.size // 60
    if not 1 <= days <= DAYS_MAX:
        raise HTTPException(400, f"days must be 1-{DAYS_MAX}")
    from .gaps_service import check_hours, own_hours
    try:
        s = gaps.settings({"RthStart": RthStart, "RthEnd": RthEnd, "MinimumGapPoints": MinimumGapPoints,
                           "UseInstrumentHours": UseInstrumentHours})
        check_hours(s, {sym: m.instruments[sym]})   # times its own hours make no session of
    except ValueError as e:
        raise HTTPException(400, str(e))
    if seconds:
        first = start if start is not None else (_until(until) or now_ms()) - 3000 * sp.size * 1000
        return await m.gaps.get_seconds(sym, sp, own_hours(s, m.instruments[sym].rth), first, rth, _until(until))
    return await m.gaps.get(sym, minutes, own_hours(s, m.instruments[sym].rth), days, rth, _until(until))


class GapSettingsIn(BaseModel):                     # what is left out stays as it is
    new: bool | None = None                         # the alert switches, the symbol's (its charts'): sent when changed
    fill: bool | None = None
    RthStart: int | None = None
    RthEnd: int | None = None
    MinimumGapPoints: float | None = Field(None, ge=0)
    UseInstrumentHours: bool | None = None


class GapAlertsIn(BaseModel):                       # the alert switches are the symbol's (PUT /api/gaps/alerts?symbol=)
    on: bool
    rth: bool = False                               # regular-hours minutes only, as the RTH chart it was switched on from
    minutes: int | None = Field(None, ge=1, le=1440)   # that chart's timeframe: its bars, as its Gap table (none: 1m)
    RthStart: int = 83000
    RthEnd: int = 150000
    MinimumGapPoints: float = Field(0.0, ge=0)
    UseInstrumentHours: bool = True                 # the RTH times at the instrument's own hours (off: as typed)


def _gaps_said(m):
    """Every page hears the gap alerts as they are now, each symbol's (its config, and its alert switches), as
    _amt_said: a page shows each symbol's own, so a change of NQ's leaves what an ES chart shows as it is."""
    m.broadcast({"type": "gap_alerts", "alerts": m.gaps.shown(), "switches": m.gaps.switches()})


@app.get("/api/gaps/alerts")
async def gap_alerts_info(symbol: str | None = None):
    """Each instrument's gap alerts (its config: on, rth, its RTH times and minimum gap size, its alert switches) and
    alert switches (symbol -> {new, fill}); ?symbol=NQ: NQ's only (an unknown one 404)."""
    m = M()
    alerts, switches = m.gaps.shown(), m.gaps.switches()
    sym = _alert_symbol(m, symbol)
    if sym:
        alerts, switches = {k: v for k, v in alerts.items() if k == sym}, {sym: switches[sym]}
    return {"alerts": alerts, "switches": switches, "watches": m.gaps.health(), "notice": m.gaps.notice}


@app.delete("/api/gaps/alerts/notice")
async def gap_alerts_told():
    """The alert switches the first start turned off, from each symbol's alerts as saved before they were every chart's:
    the page that asks first says so; any after gets none."""
    return {"notice": M().gaps.told()}


@app.put("/api/gaps/alerts")
async def gap_alerts_follow(body: GapSettingsIn, symbol: str | None = None):
    """A chart's Gap settings saved, for its symbol's alerts (?symbol=NQ: every NQ chart's switches, and NQ's alerts
    take the RTH times and minimum gap size), or with no symbol every symbol's, as before: each keeps its own on and rth
    (the page's copy of those is from its hello; another chart, tab or device may have switched them since)."""
    m = M()
    sym = _alert_symbol(m, symbol)
    try:
        m.gaps.follow({k: v for k, v in body.model_dump().items() if v is not None}, sym)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _gaps_said(m)
    return {"alerts": m.gaps.shown(), "switches": m.gaps.switches()}


@app.put("/api/gaps/alerts/{symbol}")
async def gap_alerts(symbol: str, body: GapAlertsIn):
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        m.gaps.set_alerts(sym, body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e))
    _gaps_said(m)
    return m.gaps.alert_cfg[sym]


@app.get("/api/htfema")
async def htf_ema(symbol: str, spec: str, start: int = Query(ge=0, le=4_102_444_800_000), HtfPeriodType: str = "Minute", HtfPeriod: int = 60,
                  EmaLength: int = 21, Mode: str = "SmoothScaled", rth: bool = False):
    """Tatanka 1hr 21 EMA: the higher-timeframe EMA and, for time charts, the chart EMA up to `start` (the
    chart's first bar, epoch ms; on seconds charts partly from stored trades). The browser computes the line from
    these and its own bars. rth: an RTH-only chart's (both from the regular hours, the sessions ending at the RTH
    close). Second sources come from the stored trades, Day, Week, Month and Year sources from the daily bars."""
    from itertools import chain

    from . import dsma, htfema
    from .bars import make_series, parse_spec
    from .store import iter_bars_1m, iter_closes_1m
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        sp = parse_spec(spec)
        s = htfema.settings({"HtfPeriodType": HtfPeriodType, "HtfPeriod": HtfPeriod, "EmaLength": EmaLength, "Mode": Mode})
    except ValueError as e:
        raise HTTPException(400, str(e))
    kind = htfema.source(s)[0]
    if kind == "second" and (sp.kind != "time" or sp.cal not in ("", "D") or sp.mult > 1):
        raise HTTPException(400, "A Second source works on seconds, minute, hour and 1D charts. On this chart each bar "
                                 "would need every source bar of its span sent; use a Minute or longer source here.")
    scaled = htfema.GetScaledLength(s, *htfema.chart_period_spec(sp))
    chart_minutes = sp.size // 60 if sp.kind == "time" and sp.cal not in ("W", "M") and sp.size >= 60 else None
    chart_seconds = sp.size if sp.kind == "time" and sp.size < 60 else None   # 1s-59s: bars built from trades
    now = now_ms()
    inst = m.instruments[sym]
    hours = inst.rth if rth else None   # an RTH chart: its regular hours only (none for an instrument without them)
    calendar_source = kind not in ("second", "minute")
    since = htfema.history_ms(s, chart_minutes, scaled, start, now, chart_seconds, hours, source_bars=not calendar_source)
    split, live = m.recent_minutes(sym)
    db = m.store.path
    bucket = make_series(sp, inst.tick_size, inst.decimals, 1, inst.rth, rth_only=bool(hours),
                         group=inst.calendar).bucket if sp.cal else None
    days = None
    if calendar_source:   # the daily bars, kept per symbol (Daily SMA x4's): years of them for a Month source
        _, ends, closes = await asyncio.to_thread(
            dsma.daily_bars, db, sym, inst.calendar, hours, htfema.calendar_history_ms(s, start, now), split,
            [(b.t, b.c) for b in live], iter_closes_1m)
        days = [(htfema.trade_date(e), c) for e, c in zip(ends, closes)]
    if kind == "second":
        # from stored trades, seconds of CPU: in a chart worker, once for frames and devices asking the same, and each
        # time from where the last answer for this chart stood (only the source bars since)
        key, whole = (sym, sp.text, bool(hours), start, *s.values()), getattr(m, "write_failed_at", None) is None
        d = await htfema.shared(key, now, lambda: htfema.resumed(key, lambda r: workers.run(
            "chart", htfema.source_job, db, sym, s, since, split, live, scaled, start, now, inst.calendar, chart_minutes,
            chart_seconds, hours, r if whole else None, whole)))
    elif chart_seconds and s["Mode"] == "SmoothScaled":
        # the seed from stored trades, seconds of CPU: in a chart worker, once for frames and devices asking the same
        d = await htfema.shared((sym, sp.text, bool(hours), start, *s.values()), now, lambda: workers.run(
            "chart", htfema.seconds_job, db, sym, s, since, split, live, scaled, start, now, inst.calendar, chart_seconds,
            hours))
    else:
        d = await asyncio.to_thread(lambda: htfema.compute(
            s, chain(iter_bars_1m(db, sym, since, split), live), chart_minutes, scaled, start, now, inst.calendar,
            bucket, chart_seconds, rth=hours, days=days))
    nxt = (htfema.next_open(bucket, now, hours)
           if sp.cal and sp.text != "1D" else None)   # 2D, 3D, W, M: the next bar's open, once the last is over
    return {**d, "next": nxt}   # a copy: a seconds chart's answer is shared


@app.get("/api/dsma")
async def daily_sma(symbol: str, start: int, length: int = 200, rth: bool = False):
    """Tatanka Daily SMA x4: the daily bars (open, close time, close) its SMAs of up to `length` days need for a
    chart starting at `start` (epoch ms), to the forming one. The browser computes the lines from these and the live
    price. rth: an RTH-only chart's (one bar per regular session)."""
    from . import dsma
    from .store import iter_closes_1m
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    if not 1 <= length <= dsma.MAX_DAYS:
        raise HTTPException(400, f"length must be 1-{dsma.MAX_DAYS}: NinjaTrader loads {dsma.MAX_DAYS} daily bars")
    i = m.instruments[sym]
    split, live = m.recent_minutes(sym)
    return await asyncio.to_thread(dsma.compute, m.store.path, sym, i.calendar, i.rth if rth else None, start, length,
                                   split, [(b.t, b.c) for b in live], now_ms(), iter_closes_1m)


class FootprintIn(BaseModel):
    symbol: str
    starts: list[int] = Field(min_length=1, max_length=400)
    end: int
    vols: list[float] | None = Field(None, max_length=400)   # tick, volume, range and Renko bars: each one's volume
    pre: int = Field(0, ge=0)   # and the first one's pre: the contracts at its open time that went to the bars before it
    rth: bool = False   # an RTH chart: only the trades in its regular hours, as its bars
    spec: str | None = Field(None, max_length=16)   # the chart's: a D chart's bars hold their trade dates' sessions


FOOTPRINT_MAX_MS = 8 * DAY_MS


@app.post("/api/footprint")
async def footprint(body: FootprintIn):
    """Bid and ask volume per price for the bars opening at `starts` (the last one runs to `end`), from the
    stored trades plus those not yet written."""
    from . import footprint as fp
    from .bars import make_series, parse_spec
    from .store import iter_ticks_back, iter_ticks_range
    from .studies import RthClock
    m = M()
    sym = body.symbol.upper()
    inst = m.instruments.get(sym)
    if not inst:
        raise HTTPException(404, f"unknown symbol {body.symbol}")
    s = body.starts
    if any(b < a for a, b in zip(s, s[1:])) or body.end <= s[-1]:   # bars can share an open time (their vols split it)
        raise HTTPException(400, "starts must not go back and end must come after the last one")
    if body.vols is not None and len(body.vols) != len(s):
        raise HTTPException(400, "vols: one for each start")
    if body.end - s[0] > FOOTPRINT_MAX_MS:   # every trade in the span is read
        raise HTTPException(400, "footprints cover at most 8 days of trades a request")
    # A D, W or M chart's bar holds the sessions of its trade dates, as the chart's bars are made: a holiday halt's
    # session (Thanksgiving's) is in the next day's bar, stamped at that one's open, after the trades.
    bucket, lo = None, s[0]
    try:
        spec = parse_spec(body.spec) if body.spec else None
    except ValueError as e:
        raise HTTPException(400, str(e))
    if spec and spec.kind == "time" and spec.cal:
        bucket = make_series(spec, inst.tick_size, inst.decimals, 1, inst.rth, studies=False, rth_only=bool(body.rth and inst.rth),
                             group=inst.calendar).bucket
        k = sessions.session_start(s[0])
        if (first := sessions.trade_key(k, inst.calendar)) != k:   # the first bar's: from the halt session before it
            lo = first
    # Same cut as chart history: rows written so far from the database, the rest from the write buffer.
    cutoff = m.store.max_tick_rowid()
    buf = [tk for tk in m.tick_buf if tk.symbol == sym and tk.ts < body.end]
    db = m.store.path
    ts = lambda tk: tk.ts   # noqa: E731

    def work():   # streamed in time order: a day of trades never sits in memory at once
        buf.sort(key=ts)
        # A trade with no side takes the tick rule from the trades before it: read from where they set it, so a bar
        # gets the same split whichever bars it is asked with (the chart keeps what each answer gave it).
        back = iter_ticks_back(db, sym, lo, cutoff)
        try:
            seed = fp.tick_rule_start(heapq.merge([tk for tk in reversed(buf) if tk.ts < lo], back, key=ts, reverse=True))
        finally:
            back.close()
        start = lo if seed is None else seed
        ticks = heapq.merge(iter_ticks_range(db, sym, start, body.end, cutoff), [tk for tk in buf if tk.ts >= start], key=ts)
        keep = None
        if body.rth and inst.rth:   # the night between two sessions is no bar's (the last one's would take it)
            clock = RthClock(inst.rth)
            keep = lambda t: clock.day(t) is not None   # noqa: E731
        return fp.compute(ticks, s, body.end, inst.tick_size, body.vols, body.pre, bucket, keep)
    return {"tick": inst.tick_size, "bars": await asyncio.to_thread(work)}


@app.get("/api/replay")
async def replay(symbol: str, spec: str, at: int, rth: bool = False):
    """Bars around a past moment for bar replay: about 1500 before it and 1500 after (tick, volume and range
    bars: at most to the end of its session), plus `next_at`, the moment to ask for to play on (null at the present),
    and `end_at`, where the last bar ends if not there (tick, volume and range bars: at the present the open of the one
    still forming, else where its hours end when no trade can join it: the RTH close on an RTH chart, the session's
    close). A tick, volume or range bar that the next one opens a session later than has `e`, where its hours end."""
    from . import replay as rp
    from .bars import parse_spec
    m = M()
    sym = symbol.upper()
    inst = m.instruments.get(sym)
    if not inst:
        raise HTTPException(404, f"unknown symbol {symbol}")
    try:
        bs = parse_spec(spec)
    except ValueError as e:
        raise HTTPException(400, str(e))
    now = now_ms()
    if not 0 < at < now:
        raise HTTPException(400, "at must be in the past")
    rth_only = bool(rth and inst.rth)
    bars, next_at, end_at = await asyncio.to_thread(rp.build, m.store.path, sym, inst, bs, at, now,
                                                    m.store.max_tick_rowid(), rth_only)
    out = [b.to_dict() for b in bars]
    for i, e in ({} if bs.from_minutes else rp.hours_ends(bars, inst, rth_only)).items():
        out[i]["e"] = e
    return {"symbol": sym, "spec": bs.text, "kind": bs.kind, "at": at, "next_at": next_at, "end_at": end_at,
            "bars": out}


@app.get("/api/fills")
async def fills(start: int = Query(ge=0, le=4_102_444_800_000), end: int = Query(ge=0, le=4_102_444_800_000),
                symbol: str | None = None, account: str | None = None, on: str | None = None):
    """Your fills for chart markers: NinjaTrader's, read from the add-on, and Jigsaw's, read from its logs (jigsaw.py); this
    route places no orders. on: the chart they are for (a micro's on its full-size contract's): one of another contract
    month than that chart's bars has `off` (roll_shift.other_month)."""
    m = M()
    off = _other_month(on)

    def work():
        db = m.store.fills_db()
        try:
            return m.store.fills(start, end, symbol.upper() if symbol else None, account or None, db)
        finally:
            db.close()
    out = await asyncio.to_thread(work)
    for f in out:
        if off is not None and off(f["contract"], f["ts"]):
            f["off"] = True
    return {"fills": out, "accounts": m.store.fill_accounts()}


def _other_month(chart: str | None):
    """Whether a fill (its contract, its time) is of another month than the bars of `chart` at that time; None: not asked."""
    if not chart:
        return None
    from .roll_shift import other_month
    m, sym = M(), chart.upper()
    now, rolled = m.contracts.get(sym), m._rolled_at(sym)
    return lambda contract, ts: other_month(contract, ts, now, rolled)


@app.get("/api/journal")
async def journal_get(start: int = Query(ge=0, le=4_102_444_800_000), end: int = Query(ge=0, le=4_102_444_800_000),
                      account: str | None = None, symbol: str | None = None, excursions: bool = True, flat: bool = False,
                      source: Literal["live", "practice"] = "live", on: str | None = None):
    """Your trades from start to end (ms), flat to flat, with P&L, MAE/MFE (excursions=false: without, as the
    chart's lines need) and daily totals, and `open_since`: the entry of the oldest trade still open (null: none).
    flat=true: every position was flat at `start` (the chart asking again from there after a new fill). NinjaTrader's
    own positions (add-on 13) put right a fill the app never got: from_position and unseen_exit on a trade.
    source=practice: the practice trades (bar replay) instead, by market time; those of days already seen only when
    `account` names them (journal_report.practice_trades). on: as in /api/fills, a trade's `off` by its entry or exit."""
    from . import journal
    from .gapfill import ROLLED
    m, off = M(), _other_month(on)
    sym = symbol.upper() if symbol else None
    ticks = {s: i.tick_size for s, i in m.instruments.items()}
    rolled = m.store.get_setting(ROLLED, {}) or {}   # each symbol's last contract roll
    rolled = rolled if isinstance(rolled, dict) else {}

    accounts = m.store.fill_accounts()

    def work():   # in one thread on one connection: every open chart asks again on each new fill
        db = m.store.fills_db()   # NinjaTrader's fills and Jigsaw's
        try:
            # a trade that began before `start` and closed inside it needs its earlier fills, back to where it was flat
            q = (start, end, sym, account or None)
            if source == "practice":
                from . import journal_report as jr
                accounts[:] = jr.practice_accounts(db)
                every = jr.practice_trades(jr.practice_rows(db, end, symbol=sym, account=account or None), seen=bool(account))
            else:
                fl, pos = (m.store.fills(*q, db=db), m.store.positions(*q, db=db)) if flat else m.store.from_flat(*q, db=db)
                every = journal.trades(fl, pos)
            # in the range: closed in it, or still open at its end (held through it, however long ago it began)
            trs = [t for t in every if t["open"] or (t["exit_ts"] or t["entry_ts"]) >= start]
            if excursions:
                for t in trs:
                    if source == "practice" and t["open"]:   # up to now they would show the market after the replay's clock
                        t["mae"] = t["mfe"] = None
                    elif t["symbol"] in ticks:
                        journal.excursions(m.store.path, t, ticks[t["symbol"]], db, end, int(rolled.get(t["symbol"], 0)))
            return trs, journal.stats(trs), min((t["entry_ts"] for t in every if t["open"]), default=None)
        finally:
            db.close()
    trs, stats, open_since = await asyncio.to_thread(work)
    for t in trs:   # the chart asks on every fill: not each trade's list of fills
        del t["ids"], t["every"]
        t.pop("last_ts", None)
        if off is not None and (off(t["contract"], t["entry_ts"]) or t["exit_ts"] and off(t["contract"], t["exit_ts"])):
            t["off"] = True
    return {"trades": trs, "stats": stats, "open_since": open_since, "accounts": accounts}


@app.get("/api/trades")
async def trades(symbol: str, start: int, end: int, min: int = 1, limit: int = 5000, newest: bool = False):
    """Stored trades for the tape and big-trade bubbles: fills at the same millisecond and side grouped into one
    (an order sweeping the book), of at least `min` contracts, over at most 3 days."""
    from .store import big_trades
    m = M()
    sym = symbol.upper()
    if sym not in m.instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    if not 0 <= end - start <= 3 * DAY_MS:
        raise HTTPException(400, "start..end must be 0 to 3 days")
    if not 1 <= min <= 100_000 or not 1 <= limit <= 20_000:
        raise HTTPException(400, "min 1-100000, limit 1-20000")
    m.flush_for_read()   # the last second's trades are in the database too
    rows = await asyncio.to_thread(big_trades, m.store.path, sym, start, end, min, limit, newest)
    tick = m.instruments[sym].tick_size
    return {"symbol": sym, "trades": [[t, round(round(p / tick) * tick, 10), s, sd, n] for t, p, s, sd, n in rows]}


class IfThenIn(BaseModel):
    rows: str = Field("", max_length=20_000)


def _ifthen_symbol(symbol: str) -> str:
    sym = symbol.upper()
    if sym not in M().instruments:
        raise HTTPException(404, f"unknown symbol {symbol}")
    return sym


@app.get("/api/ifthen/{symbol}")
async def ifthen_get(symbol: str, atr: int = 14, rth: bool = False, until: int | None = None):
    """The symbol's pasted If/Then block and the previous day's ATR(atr) for the Position colors and zones. rth: an
    RTH chart's, from its regular-hours days (NinjaTrader's daily series on the chart's template), as the Daily SMA.
    until: bar replay's clock, the ATR as it stood then (the days before it), and then: the block that stood then
    (plan_history.as_of), what the replayed chart shows; rows stays the block saved now, the one the Plan tab edits.
    today: today's trade date had traded (by then): the ATR is the last completed day's, else the day's before it."""
    from . import ifthen, plan_history
    m = M()
    sym = _ifthen_symbol(symbol)
    if not 1 <= atr <= 500:
        raise HTTPException(400, "atr must be 1-500")
    until = _until(until)
    rth_flag = bool(rth and m.instruments[sym].rth)
    if until is None:
        cur = session_start(now_ms())
        last = m.m1[sym].last
        today = bool(last and last.t >= sessions.trade_key(cur, m.instruments[sym].calendar))   # today's trade date
        hlc = (await asyncio.to_thread(m.tpo.daily_for, sym, cur, rth_flag)).hlc
    else:   # to its minute, as the other studies: none of a minute's trades after it
        clock = until // 60_000 * 60_000
        cur = session_start(clock)
        key = sessions.trade_key(cur, m.instruments[sym].calendar)
        m.flush_for_read()

        def asof():
            from .store import connect
            daily = m.tpo.daily_for(sym, cur, rth_flag, True)   # replay's can run past its day: only the ones before
            db = connect(m.store.path, readonly=True)
            try:   # today's trade date had traded by then
                traded = db.execute("SELECT 1 FROM bars_1m WHERE symbol=? AND t>=? AND t<? LIMIT 1",
                                    (sym, key, clock)).fetchone()
            finally:
                db.close()
            return daily.hlc[:daily.before(cur)], traded is not None
        hlc, today = await asyncio.to_thread(asof)
    block = m.store.get_setting("ifthen", {}).get(sym) or {}
    return {"version": ifthen.VERSION, "rows": block.get("rows", ""), "updated": block.get("updated"),
            "atr": ifthen.previous_atr(hlc, atr, today), "today": today,
            **({} if until is None else {"then": plan_history.as_of(m.store, sym, until)})}


@app.put("/api/ifthen/{symbol}")
async def ifthen_put(symbol: str, body: IfThenIn):
    """Saves the block for every device; open charts get it right away."""
    from . import plan_history
    m = M()
    sym = _ifthen_symbol(symbol)
    now = now_ms()
    plan_history.remember(m.store, sym, body.rows, now)   # the version before it too, if it was never kept
    all_blocks = m.store.get_setting("ifthen", {})
    all_blocks[sym] = {"rows": body.rows, "updated": now}
    m.store.set_setting("ifthen", all_blocks)
    m.alerts.ifthen_changed(sym, body.rows)   # its If/Then alerts follow the new plan, from where price is now
    m.broadcast({"type": "ifthen", "symbol": sym, **all_blocks[sym]})
    return all_blocks[sym]


@app.get("/api/ifthen/{symbol}/history")
async def ifthen_history(symbol: str, until: int | None = None):
    """The symbol's If/Then block version by version, oldest first, each with when it was saved (plan_history: the
    newest 90). until (epoch ms): only the versions saved by then, as the plan stood before a past session."""
    from . import plan_history
    m = M()
    sym = _ifthen_symbol(symbol)
    return {"symbol": sym, "versions": plan_history.versions(m.store, sym, until)}


def _drawing_symbol(symbol: str) -> str:
    """A live chart's symbol, or any one the app charts from free data (AAPL, FRED:DGS10), or a formula's ("VIXM/VIXY":
    its / comes as ~ in the URL, which no symbol has, as a %2F would split the path)."""
    from .ext import chart_symbol
    from .formula import canonical, is_formula
    from .watchlists import _clean_item
    symbol = symbol.replace("~", "/")
    sym = symbol.upper()
    if sym in M().instruments:
        return sym
    try:
        if is_formula(symbol):
            return canonical(_clean_item(symbol, M().symbols.only_futures), M().instruments)
        return chart_symbol(symbol, M().instruments, M().symbols.only_futures)
    except ValueError:
        raise HTTPException(404, f"unknown symbol {symbol}") from None


def _drawing_keys(m, sym: str) -> list[str]:
    """The symbols a chart's drawings are stored under, the chart's own first (sym: _drawing_symbol's, or an alert's).
    A root only a future has (ZB, NQ: no stock's ticker, the symbol database's only_futures) and that future (ZB1!)
    are one chart's, ZB's while it runs here and ZB1!'s on free data: it shows the lines drawn on an older list's bare
    ZB chart (stored as ZB), on its free-data chart and on it live, each left where it was stored, and a drawn line's
    alert (NQ's) still finds its line on the free-data chart once NQ is not live. A root a stock has too (NG,
    NovaGold's) is never one with its future: its chart is the stock's while the future is not live."""
    root = wl.future_root(sym) or sym
    if root not in m.symbols.only_futures:
        return [sym]
    return [root, f"{root}1!"] if root in m.instruments else [f"{root}1!", root]


def _drawings_of(m, keys: list[str]) -> list[dict]:
    """The chart's drawings (keys: _drawing_keys), in id order as one symbol's come; an id stored under both is the
    chart's own key's."""
    got = {}
    for k in reversed(keys):
        got.update((d["id"], d) for d in m.store.list_drawings(k))
    return [got[i] for i in sorted(got)]


def _find_drawing(m, keys: list[str], drawing_id: str) -> tuple[str, dict | None]:
    """Where one of the chart's drawings is stored, and it; the chart's own key and None for a new one."""
    for k in keys:
        d = next((x for x in m.store.list_drawings(k) if x["id"] == drawing_id), None)
        if d is not None:
            return k, d
    return keys[0], None


def _sync_drawing_alert(m, keys: list[str], d: dict | None, drawing_id: str):
    """Keep the drawing's `line` alert in step: created when switched on, moved (and re-armed) with the drawing,
    removed with it or when switched off. keys: the chart's (_drawing_keys). One is created on a live chart (alerts
    run on live trades), as its symbol's, or on the free-data chart of a future-only root (NQ1!, which has no alert
    box: a line put back there with Ctrl+Z after a delete) as the root's, NQ's, for when NQ is live again; one made
    while NQ ran here keeps its symbol, and follows its line on the free-data NQ1! chart too."""
    from . import drawings
    linked = [a for a in m.alerts.alerts.values()
              if a.kind == "line" and a.symbol in keys and a.params.get("drawing") == drawing_id]
    live = next((k for k in keys if k in m.instruments), None)
    own = live or (keys[-1] if len(keys) > 1 else None)   # the free-data chart of a future-only root: the root's

    # The line's prices on the tick grid trades come in on: the browser's round(p / tick) * tick is often a float
    # beside the level (2000.1000000000001 on GC), which a trade exactly at the line does not reach. A future not
    # live here now (taken off Instruments): on the tick the futures list gives it.
    def on_grid(p, sym):
        inst = m.instruments.get(sym) or next((Instrument(sym, r["name"], r["tick_size"], r["point_value"])
                                               for r in futures_catalog(m.s.config_dir) if r["symbol"] == sym), None)
        return {**p, "p1": inst.round(p["p1"]), "p2": inst.round(p["p2"])} if inst else p

    params = drawings.alert_params(d) if d else None
    note = ((d or {}).get("style", {}).get("text") or "")[:200]
    if params is None:
        for a in linked:
            m.store.delete_alert(a.id)
    elif not linked:
        if own is None:   # a line on a free-data chart
            return
        m.store.add_alert(own, "line", on_grid(params, own), d["alert"]["repeat"], note)
    else:
        a = linked[0]
        params = on_grid(params, a.symbol)
        changes = {"params": params, "repeat": d["alert"]["repeat"], "note": note}
        # moved (one saved off the grid before has not; how often it fires is no move), or how often it fires changed
        # on the line: either restarts a stopped one, as the Alerts dialog's Save does
        if core_params(on_grid(a.params, a.symbol)) != core_params(params) or d["alert"]["repeat"] != a.repeat \
                or params.get("every_min") != a.params.get("every_min"):
            changes["enabled"] = True
        m.store.update_alert(a.id, **changes)
        for extra in linked[1:]:
            m.store.delete_alert(extra.id)
    if linked or params is not None:
        m.alerts_changed()


@app.get("/api/drawings/{symbol}")
async def drawings_list(symbol: str):
    m = M()
    return {"drawings": _drawings_of(m, _drawing_keys(m, _drawing_symbol(symbol)))}


@app.put("/api/drawings/{symbol}/{drawing_id}")
async def drawing_put(symbol: str, drawing_id: str, body: dict):
    """Creates or replaces a drawing; every open chart of the symbol gets it."""
    from . import drawings
    m = M()
    sym = _drawing_symbol(symbol)
    keys = _drawing_keys(m, sym)
    try:
        d = drawings.clean(body, drawing_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    known = {x["id"] for x in _drawings_of(m, keys)}
    if drawing_id not in known and len(known) >= drawings.MAX_PER_SYMBOL:
        raise HTTPException(400, f"at most {drawings.MAX_PER_SYMBOL} drawings per symbol")
    m.store.put_drawing(_find_drawing(m, keys, drawing_id)[0], d)   # where it is stored already
    _sync_drawing_alert(m, keys, d, drawing_id)
    m.broadcast({"type": "drawing", "symbol": sym, "drawing": d})
    return d


@app.delete("/api/drawings/{symbol}/{drawing_id}", status_code=204)
async def drawing_delete(symbol: str, drawing_id: str):
    m = M()
    sym = _drawing_symbol(symbol)
    keys = _drawing_keys(m, sym)
    if not [k for k in keys if m.store.delete_drawing(k, drawing_id)]:   # an id stored under both: gone from both
        raise HTTPException(404, "no such drawing")
    _sync_drawing_alert(m, keys, None, drawing_id)
    m.broadcast({"type": "drawing_deleted", "symbol": sym, "ids": [drawing_id]})


@app.delete("/api/drawings/{symbol}")
async def drawings_clear(symbol: str, group: str | None = None):
    """Deletes all of the symbol's drawings, or those of one group (e.g. pasted levels)."""
    m = M()
    sym = _drawing_symbol(symbol)
    keys = _drawing_keys(m, sym)
    ids = [d["id"] for d in _drawings_of(m, keys) if group is None or d["style"].get("group") == group]
    for i in ids:
        for k in keys:
            m.store.delete_drawing(k, i)
        _sync_drawing_alert(m, keys, None, i)
    m.broadcast({"type": "drawing_deleted", "symbol": sym, "ids": ids})
    return {"deleted": len(ids)}


class RollShiftIn(BaseModel):
    ids: list[str] = Field(max_length=1000)
    method: Literal["full", "index"] = "full"
    spread: float = Field(ge=-1e6, le=1e6, allow_inf_nan=False)
    keep: StrictBool = True


def _roll_root(m, symbol: str) -> tuple[str, list[str], Instrument]:
    """A chart's future (its drawings' keys and instrument) for Roll shift: a future charted live here."""
    sym = _drawing_symbol(symbol)
    root = wl.future_root(sym) or sym
    inst = m.instruments.get(root)
    if inst is None:
        raise HTTPException(404, f"{symbol} is not a future charted live here")
    return root, _drawing_keys(m, root), inst


def _roll_writers(m, keys: list[str], root: str):
    """put(d) and delete(id) for Roll shift: as the drawings API writes them (alerts kept in step, charts told)."""
    from . import drawings

    def put(d: dict):
        d = drawings.clean({k: d[k] for k in ("type", "pts", "style", "alert")}, d["id"])
        m.store.put_drawing(_find_drawing(m, keys, d["id"])[0], d)
        _sync_drawing_alert(m, keys, d, d["id"])
        m.broadcast({"type": "drawing", "symbol": root, "drawing": d})

    def delete(drawing_id: str):
        for k in keys:
            m.store.delete_drawing(k, drawing_id)
        _sync_drawing_alert(m, keys, None, drawing_id)
        m.broadcast({"type": "drawing_deleted", "symbol": root, "ids": [drawing_id]})
    return put, delete


@app.get("/api/roll-shift/{symbol}")
async def roll_shift_get(symbol: str, method: Literal["full", "index"] = "full", spread: float | None = None):
    """The future's last roll and the drawn lines it can move, with their prices after the move (by the spread given,
    else the one found or typed before; none yet: no prices after). {"roll": null} for a future never rolled here."""
    from . import roll_shift as rs
    m = M()
    root, keys, inst = _roll_root(m, symbol)
    r = m.roll_shift.last(root)
    if r is None:
        return {"roll": None}
    if rs.wants_spread(r):
        m.roll_shift.ask(root)   # TWS asked again (it may have connected since): the dialog updates when it answers
    if spread is not None and not (abs(spread) <= 1e6):
        raise HTTPException(400, "the spread is a number")
    use = spread if spread is not None else (r.get("moved") or {}).get("spread", r.get("spread"))
    way = method if method == "full" or rs.index_way(r["from"], r["to"]) else "full"
    return {"roll": r, "symbol": root, "label": {"from": rs.label(r["from"]), "to": rs.label(r["to"])},
            "methods": ["full", "index"] if rs.index_way(r["from"], r["to"]) else ["full"], "method": way,
            "spread": use, "tick": inst.tick_size,
            "rows": rs.rows(_drawings_of(m, keys), r, way, use, inst.round)}


@app.post("/api/roll-shift/{symbol}")
async def roll_shift_apply(symbol: str, body: RollShiftIn):
    """Moves the drawn lines asked for by the roll's spread (or the index way), keeping the old ones faded if asked."""
    from . import drawings
    from . import roll_shift as rs
    m = M()
    root, keys, inst = _roll_root(m, symbol)
    if m.roll_shift.last(root) is None:
        raise HTTPException(404, f"no roll recorded for {root}")
    have = _drawings_of(m, keys)
    was = (rs.record_of(m.store, root) or {}).get("spread")
    if body.keep and len(have) + len(body.ids) > drawings.MAX_PER_SYMBOL:
        raise HTTPException(400, f"keeping the old lines would pass {drawings.MAX_PER_SYMBOL} drawings on {root}")
    put, delete = _roll_writers(m, keys, root)
    try:
        r = rs.apply(m.store, root, have, body.ids, body.method, inst.round(body.spread), body.keep, inst.round, put,
                     delete)
    except ValueError as e:
        raise HTTPException(400, str(e))
    m.broadcast({"type": "roll_shift", "symbol": root})
    if r.get("spread") != was:
        m.roll_shift.spread_changed(root)   # the profiles and TPO that move the old contract's bars use it
    return {"roll": r, "moved": len(r["moved"]["lines"]), "kept": len(r["moved"]["copies"])}


@app.post("/api/roll-shift/{symbol}/undo")
async def roll_shift_undo(symbol: str):
    """The last move of the roll's lines undone: the lines back where they were, the old lines kept deleted."""
    from . import roll_shift as rs
    m = M()
    root, keys, _ = _roll_root(m, symbol)
    put, delete = _roll_writers(m, keys, root)
    try:
        r = rs.undo(m.store, root, _drawings_of(m, keys), put, delete)
    except ValueError as e:
        raise HTTPException(400, str(e))
    m.broadcast({"type": "roll_shift", "symbol": root})
    return {"roll": r}


class RollSkipIn(BaseModel):
    spread: float | None = Field(default=None, ge=-1e6, le=1e6, allow_inf_nan=False)


@app.post("/api/roll-shift/{symbol}/skip")
async def roll_shift_skip(symbol: str, body: RollSkipIn | None = None):
    """This roll's lines stay where they are: the charts stop offering to move them. A spread sent is kept for the
    profiles and TPO that move the old contract's bars."""
    from . import roll_shift as rs
    m = M()
    root, _, inst = _roll_root(m, symbol)
    if m.roll_shift.last(root) is None:
        raise HTTPException(404, f"no roll recorded for {root}")
    was = (rs.record_of(m.store, root) or {}).get("spread")
    spread = inst.round(body.spread) if body is not None and body.spread is not None else None
    try:
        r = rs.skip(m.store, root, spread)
    except ValueError as e:
        raise HTTPException(400, str(e))
    m.broadcast({"type": "roll_shift", "symbol": root})
    if r.get("spread") != was:
        m.roll_shift.spread_changed(root)
    return {"roll": r}


@app.get("/api/alerts")
async def list_alerts():
    return M().alerts.list()


@app.post("/api/alerts", status_code=201)
async def create_alert(a: AlertIn):
    m = M()
    sym = a.symbol.upper()
    old = m.alerts.alerts.get(a.replaces) if a.replaces is not None else None
    if old is not None and old.kind == "line":   # a drawn line's alert is edited on the line (its drawing has it too)
        raise HTTPException(400, "a drawn line's alert is edited on the line")
    inst = m.instruments.get(sym)
    if not inst:   # a stock, a series or a formula: price alerts, on its quotes (free_alerts)
        from .free_alerts import free_symbol
        try:
            sym = free_symbol(a.symbol, m.instruments, m.symbols.only_futures)
        except ValueError as e:
            raise HTTPException(400, f"unknown symbol {a.symbol}: {e}") from None
        if a.kind not in ("price", "lvidx"):
            raise HTTPException(400, f"only price alerts run on {sym}: the others need a live future's trades")
    if a.kind == "lvidx":   # an index chart's ES levels on SPX (NQ on NDX): its converted lines, on its quotes
        from .index_levels import PAIRS, pair_of
        fut = a.future or pair_of(sym)
        if inst or fut is None or not pair_of(sym):
            raise HTTPException(400, f"ES levels on SPX alerts are set on a chart of {' or '.join(p['index'] for p in PAIRS.values())}")
        params = {"free": True, "future": fut, "tolerance_ticks": a.tolerance_ticks, "rearm_ticks": a.rearm_ticks,
                  **({} if a.prov else {"prov": False})}
        repeat = True if a.repeat is None else a.repeat
    elif a.kind == "price":
        if a.price is None:
            raise HTTPException(400, "price alerts need a price")
        params = _price_params(inst, a.price, a.direction, a.price2)
        if not inst:
            params["free"] = True
        if _ibkr_price(m, sym, not inst, a.ibkr) or (old is not None and old.params.get("ibkr")):
            params["ibkr"] = True   # (an edit of one set so: its price may still be the one IBKR's data showed)
        repeat = bool(a.repeat)
    elif a.kind == "ind":
        from .ind_alerts import clean_params
        if a.rth and not inst.rth:
            raise HTTPException(400, f"{sym} has no RTH session configured")
        try:
            params = clean_params(a.a, a.b, a.spec, a.on, a.direction, a.rth, a.c)
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None
        repeat = bool(a.repeat)
    elif a.kind == "study":
        if a.study is None:
            raise HTTPException(400, "study alerts need a study: vwap, rth_vwap, vwap_week, vwap_month, vwap_quarter, "
                                     "vwap_year, poc, vah, val or orng")
        if (a.study == "rth_vwap" or a.study in ("poc", "vah", "val") and a.profile == "rth") and not inst.rth:
            raise HTTPException(400, f"{sym} has no RTH session configured")
        params = {"study": a.study, "tolerance_ticks": a.tolerance_ticks, "rearm_ticks": a.rearm_ticks}
        if a.study in study_vwaps:
            params["band"] = int(a.band) if a.band == int(a.band) else round(a.band, 4)   # 2, not 2.0: as saved before
            if a.mode == "pct":
                params["mode"] = "pct"
        elif a.study == "orng":   # an opening range's line or a session level, on the chart's hours
            from .orng import clean as orng_line
            try:
                params.update(orng_line(a.line, a.rth and bool(inst.rth)))
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        else:
            params.update(profile=a.profile, which=a.which)
        repeat = True if a.repeat is None else a.repeat
    elif a.kind == "ifthen":   # the symbol's own plan, read as it is each time (none pasted yet: none fire until one is)
        params = {"rows": _ifthen_rows(a.rows), "tolerance_ticks": a.tolerance_ticks, "rearm_ticks": a.rearm_ticks}
        repeat = True if a.repeat is None else a.repeat
    elif a.kind == "flow":   # big trades, stacked imbalances, delta, volume: on every trade, as the chart draws them
        if m.flow_alerts is None:
            raise HTTPException(503, "Order flow alerts did not load: see the server log")
        from .flow_alerts import clean
        try:
            params = clean(a.flow, inst, a.rearm_ticks)
            m.flow_alerts.room(sym, a.replaces)
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None
        if "price" in params.get("near", {}) and (_ibkr_price(m, sym, False, a.ibkr) or (old is not None and old.params.get("ibkr"))):
            params["ibkr"] = True   # the price it is asked for near, as a price alert's
        repeat = True if a.repeat is None else a.repeat
    else:
        params = {"levels": a.levels, "tolerance_ticks": a.tolerance_ticks, "rearm_ticks": a.rearm_ticks}
        repeat = True if a.repeat is None else a.repeat
    if _expiry(a.expires):
        params["expires"] = a.expires
    if _every(params, a.every_min, a.repeat):
        repeat = True
    alert_id = m.store.add_alert(sym, a.kind, params, repeat, a.note, a.replaces)
    m.alerts_changed()
    return next(x for x in m.alerts.list() if x["id"] == alert_id)


@app.get("/api/indicators")
async def indicators_get():
    """Every Tatanka indicator's NinjaTrader settings (schema with defaults), what differs, and per-symbol values."""
    return M().ind.snapshot()


@app.put("/api/indicators/{key}")
async def indicators_put(key: str, overrides: dict):
    m = M()
    try:
        saved = m.ind.put(key, overrides)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "indicators", "key": key, "overrides": saved})
    return saved


def _share_symbol(key: str, symbol: str) -> str:
    """Whose per-symbol values of `key` a chart of `symbol` edits (indicators.share_symbol: a micro's Level Lines, its
    full-size contract's), 404 for a symbol not here. The full-size root itself is taken when only its micro is an
    instrument here (an MES chart opened on its own: ES's levels are what it shows)."""
    from .indicators import SHARE, share_symbol
    sym = symbol.upper()
    if sym not in M().instruments and any(full == sym and micro in M().instruments for micro, full in SHARE.get(key, {}).items()):
        return sym
    return share_symbol(key, _ifthen_symbol(symbol))


@app.put("/api/indicators/{key}/{symbol}")
async def indicators_put_symbol(key: str, symbol: str, values: dict):
    """A symbol's own values: the If/Then block and instrument label, Level Lines' range and levels (a micro's are
    its full-size contract's, as NinjaTrader's Sharing: saved and announced as those)."""
    m = M()
    sym = _share_symbol(key, symbol)
    try:
        saved = m.ind.put_symbol(key, sym, values, now_ms())
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "indicators", "key": key, "symbol": sym, "values": saved})
    if key == "ifthen" and "RowsBlock" in values:
        block = m.store.get_setting("ifthen", {})[sym]
        m.alerts.ifthen_changed(sym, block["rows"])   # as a paste on the Plan tab
        m.broadcast({"type": "ifthen", "symbol": sym, **block})
    return saved


@app.delete("/api/indicators/{key}/{symbol}/left")
async def indicators_forget_left(key: str, symbol: str):
    """A micro's own Level Lines levels set aside when it began to share its full-size contract's (that one had its
    own): dismissed from its Plan tab."""
    m = M()
    if not m.ind.forget_left(key, symbol.upper()):
        raise HTTPException(404, f"no levels set aside for {symbol}")
    m.broadcast({"type": "indicators_left", "left": m.ind.left})
    return {"left": m.ind.left}


@app.get("/api/symbols/search")
async def symbols_search(q: str = "", type: str = "", limit: int = 50):
    """The symbol database: symbols whose ticker or name match q, best first; `type` narrows it (future, stock, etf,
    index, forex, crypto, economic). A search that finds little asks Yahoo (and FRED) once a day."""
    try:
        return {"results": await M().symbols.search(q, type, limit)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/symbols/status")
async def symbols_status():
    """What the search box knows: symbols per type, and each source (rows, last refresh, last error)."""
    m = M()
    return {"counts": m.symbols.count(), "refreshed": m.symbols.refreshed(), "online": m.symbols.online,
            "fred_search": bool(m.s.fred_api_key), "sources": m.symbols.status()}


@app.post("/api/symbols/refresh")
async def symbols_refresh():
    """Every source of the symbol list asked again now (in the background; Connections > Data > Symbol list)."""
    m = M()
    m.symbols.refresh_soon()
    return {"sources": list(m.symbols.sources())}


@app.get("/api/calendar")
async def calendar(days: int = 14):
    """Economic releases from a week back to `days` ahead (CT times are the browser's to show), and the warning
    settings."""
    c, er, now = M().calendar, M().earnings, now_ms()
    start, end = now - 7 * DAY_MS, now + max(1, min(days, 21)) * DAY_MS
    return {"events": c.between(start, end), "settings": c.cfg, "error": c.error, "fetched": int(c.fetched * 1000),
            "earnings": er.between(start, end), "earnings_settings": er.cfg, "earnings_error": er.error}


@app.put("/api/calendar/settings")
async def calendar_settings(body: dict):
    try:
        cfg = M().calendar.put_settings(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    M().broadcast({"type": "calendar"})
    return cfg


@app.put("/api/calendar/earnings")
async def earnings_settings(body: dict):
    """Major earnings: {on, min_cap_b (market cap floor, $ billions), symbols (tickers shown whatever their size)}."""
    try:
        cfg = M().earnings.put_settings(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    M().broadcast({"type": "calendar"})
    return cfg


@app.get("/api/cot")
async def cot(symbol: str):
    """CFTC Commitments of Traders (Legacy, futures only) for a futures symbol: weekly net positions of commercials,
    large speculators and small traders, stamped when each week was published."""
    try:
        return await M().cot.weeks(symbol)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/ext/bars")
async def ext_bars(symbol: str, spec: str = "1D", rth: bool = True):
    """Bars for a symbol with no live chart here: Alpaca (US stocks intraday, real time, with its keys), Yahoo
    (delayed), FRED or EIA; or for a formula of symbols ("VIXM/VIXY", formula.py). rth=false: with a stock's pre- and
    post-market."""
    from .ext import SourceDown, chart_symbol
    from .formula import canonical, formula_bars, is_formula
    from .watchlists import _clean_item
    m = M()
    try:
        if is_formula(symbol):   # "VIXM/VIXY": worked out from its parts' bars
            return await formula_bars(m, canonical(_clean_item(symbol, m.symbols.only_futures), m.instruments), spec, rth)
        return await m.ext.bars(chart_symbol(symbol, m.instruments, m.symbols.only_futures), spec, rth)
    except SourceDown as e:   # the source didn't answer this time: 503, asked again (a refusal stays 400, not asked again)
        raise HTTPException(503, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


class WorkspaceIn(BaseModel):
    name: str | None = None
    data: dict | None = None
    by: str = ""


@app.get("/api/workspaces")
async def workspaces_list(full: bool = False):
    """Saved workspaces: id, name, when and from which device last saved; full=true adds what each holds."""
    ws = M().workspaces
    return {"workspaces": ws.items if full else ws.summary()}


@app.get("/api/workspaces/{wid}")
async def workspace_get(wid: str):
    w = M().workspaces.get(wid)
    if w is None:
        raise HTTPException(404, "no such workspace")
    return w


@app.put("/api/workspaces/{wid}")
async def workspace_put(wid: str, body: WorkspaceIn):
    """Creates or replaces one; name or data left out keep theirs. Every open app hears of it."""
    m = M()
    try:
        w = m.workspaces.put(wid, body.name, body.data, body.by, now_ms())
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "workspaces", "workspaces": m.workspaces.summary(), "saved": wid, "by": w["by"]})
    return {k: w[k] for k in ("id", "name", "updated", "by")}


@app.delete("/api/workspaces/{wid}")
async def workspace_delete(wid: str):
    m = M()
    if not m.workspaces.delete(wid):
        raise HTTPException(404, "no such workspace")
    m.broadcast({"type": "workspaces", "workspaces": m.workspaces.summary()})
    return {"ok": True}


@app.get("/api/watchlists")
async def get_watchlists():
    return M().wl


@app.put("/api/watchlists")
async def put_watchlists(doc: dict):
    """The whole watchlist document (lists, sections, flags), as the app edits it, and base: the version it was
    edited on (GET's, a broadcast's). Another device's save since is a 409: the app merges its edits into the lists
    as they are now and saves again. Without base (an app from before versions) last write wins."""
    base = doc.pop("base", None)
    if base is not None and type(base) is not int:
        raise HTTPException(400, "base: the version the lists were edited on (a whole number)")
    try:
        return M().set_watchlists(doc, base)
    except wl.Stale as e:
        raise HTTPException(409, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.patch("/api/alerts/{alert_id}")
async def patch_alert(alert_id: int, p: AlertPatch):
    """Pause, arm, change the trigger or message; move a price alert or change its condition (it re-arms);
    set or clear (0) the expiration."""
    m = M()
    a = m.alerts.alerts.get(alert_id)
    if a is None:
        raise HTTPException(404, "no such alert")
    fields = {k: v for k, v in p.model_dump(exclude_none=True).items() if k in ("enabled", "repeat", "note")}
    params = dict(a.params)
    if p.price is not None or p.direction is not None or p.price2 is not None:
        if a.kind != "price":
            raise HTTPException(400, "only price alerts move")
        if a.symbol not in m.instruments and not params.get("free"):
            raise HTTPException(400, f"{a.symbol} is no longer an instrument: this alert can't fire, delete it")
        d = p.direction or params.get("direction", "cross")
        price2 = p.price2 if p.price2 is not None else params.get("price2")
        params.update(_price_params(m.instruments.get(a.symbol), p.price if p.price is not None else params["price"], d, price2))
        if d not in ("enter", "exit"):
            params.pop("price2", None)
        if _ibkr_price(m, a.symbol, bool(params.get("free")), p.ibkr):   # moved on IBKR's data: kept so for good
            params["ibkr"] = True
        fields.setdefault("enabled", True)
    if p.tolerance_ticks is not None and "tolerance_ticks" in params:
        params["tolerance_ticks"] = p.tolerance_ticks
    if p.rearm_ticks is not None:   # changed alone it re-arms nothing: one that just fired stays quiet (STEADY_PARAMS)
        if a.kind not in ("level", "study", "ifthen", "lvidx") and not (a.kind == "flow" and "rearm_ticks" in a.params):
            raise HTTPException(400, "only level, study, If/Then, ES levels on SPX and stacked zone alerts re-arm by distance")
        params["rearm_ticks"] = p.rearm_ticks
    if p.every_min is not None or p.repeat is not None:
        if a.kind == "line":   # the drawing has them (drawings.clean), saved there: the alert follows the line
            raise HTTPException(400, "a drawn line's alert is edited on the line")
        if _every(params, p.every_min, p.repeat):
            fields["repeat"] = True
        if not fields.get("repeat", a.repeat):   # Only once: no wait between fires
            params.pop("every_min", None)
    if p.rows is not None:
        if a.kind != "ifthen":
            raise HTTPException(400, "only If/Then alerts choose rows")
        params["rows"] = _ifthen_rows(p.rows)
    if p.expires is not None:
        if p.expires == 0:
            params.pop("expires", None)
        else:
            params["expires"] = _expiry(p.expires)
            fields.setdefault("enabled", True)
    if fields.get("enabled") and params.get("free") and (root := m.free_alerts.shadowed(a)):
        raise HTTPException(400, f"{root} is a live future here now, not the stock this alert was set on: delete it")
    if fields.get("enabled") and params.get("expires", float("inf")) <= int(time.time() * 1000):
        params.pop("expires")                       # restarting an expired alert: it no longer expires
    if params != a.params:
        fields["params"] = params
    if fields:
        m.store.update_alert(alert_id, **fields)
    m.alerts_changed()
    return next(x for x in m.alerts.list() if x["id"] == alert_id)


@app.delete("/api/alerts/{alert_id}", status_code=204)
async def delete_alert(alert_id: int):
    m = M()
    if not 0 < alert_id <= 2 ** 53:
        raise HTTPException(404, "no such alert")
    a = m.alerts.alerts.get(alert_id)
    if not m.store.delete_alert(alert_id):
        raise HTTPException(404, "no such alert")
    if a and a.kind == "line":   # a drawn line's: switched off on the line too, or its next edit would bring it back
        keys = _drawing_keys(m, a.symbol)   # NQ's line may be stored as NQ1!, and charted so while NQ is not live
        key, d = _find_drawing(m, keys, a.params.get("drawing"))
        if d and d["alert"]["on"]:
            d = {**d, "alert": {**d["alert"], "on": False}, "updated": int(time.time() * 1000)}
            m.store.put_drawing(key, d)
            m.broadcast({"type": "drawing", "symbol": keys[0], "drawing": d, "alert_deleted": True})   # nor an undo
    m.alerts_changed()


@app.get("/api/alert-events")
async def alert_events(limit: int = 50):
    return M().store.list_events(max(1, min(limit, 500)))


@app.get("/api/connections")
async def connections_list():
    """Every connection: its settings (secrets only as set or not, and where from), whether it is on, its state."""
    m = M()
    return {"connections": m.connections.public(m)}


@app.post("/api/connections/check")
async def connections_check():
    """Tries every connection in use at once (alert channels get a test message): the report to send along when
    something doesn't work. No keys or URLs in it."""
    m = M()
    return {"at": now_ms(), "feeds": m.feed_names, "results": await conns.check_all(m)}


@app.put("/api/connections/{cid}")
async def connections_put(cid: str, body: dict):
    """Saves one connection's fields ({field: value}; null goes back to .env, "" clears a secret) and applies it."""
    m = M()
    try:
        m.connections.put(cid, body)
    except LookupError:
        raise HTTPException(404, f"no connection {cid!r}") from None
    except ValueError as e:
        raise HTTPException(404 if not m.connections.known(cid) else 400, str(e)) from None
    await m.apply_connections(cid)
    return next(c for c in m.connections.public(m) if c["id"] == cid)


@app.post("/api/connections")
async def connections_add(body: dict):
    """Another channel of a kind: {type: discord | discord_charts | ntfy, name, <its URL field>}. Returns it."""
    m = M()
    try:
        cid = m.connections.add(str(body.get("type", "")), {k: v for k, v in body.items() if k != "type"})
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    await m.apply_connections(cid)
    return next(c for c in m.connections.public(m) if c["id"] == cid)


@app.delete("/api/connections/{cid}", status_code=204)
async def connections_remove(cid: str):
    """Off its list: another channel or a plugin's card is deleted; one that isn't a main connection is cleared and
    turned off."""
    m = M()
    try:
        m.connections.remove(cid)
    except LookupError:
        raise HTTPException(404, f"no connection {cid!r}") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    await m.apply_connections(cid)


@app.post("/api/connections/{cid}/test")
async def connections_test(cid: str, body: dict | None = None):
    """Tries the connection with the fields in the body over the saved ones, without saving them."""
    m = M()
    try:
        return await conns.test(m, cid, body or {})
    except ValueError as e:
        raise HTTPException(404 if not m.connections.known(cid) else 400, str(e)) from None


@app.get("/api/symbols/details")
async def symbol_details(symbol: str = ""):
    """The watchlist's details panel for one item: today's range, 52-week range, performance; a live future's contract,
    roll and nearest levels; a stock's next earnings."""
    from .details import details
    if not 1 <= len(symbol.strip()) <= 80:
        raise HTTPException(400, "symbol: 1-80 characters")
    return await details(M(), symbol.strip(), now_ms())


@app.get("/api/addon/TatankaChartFeed.cs")
def addon_file():
    """The NinjaTrader add-on this server expects, to download (Connections > NinjaTrader), with this server's token in
    it when one is set: put in by hand in place of the old one, it connects as that one did (update.cmd keeps it)."""
    m = M()
    path = m.s.web_dir.parent / "ninjatrader" / "TatankaChartFeed.cs"
    if not path.is_file():
        raise HTTPException(404, "the add-on file is not on this server")
    text = path.read_bytes()
    if m.s.nt_token:   # a C# string: its backslashes and quotes escaped
        lit = m.s.nt_token.replace("\\", "\\\\").replace('"', '\\"').encode()
        text = re.sub(rb'(private const string Token\s*=\s*)""', lambda g: g[1] + b'"' + lit + b'"', text, count=1)
    return Response(text, media_type="text/plain; charset=utf-8", headers={
        "Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="TatankaChartFeed.cs"'})


@app.post("/api/connections/{cid}/install")
async def connections_install(cid: str):
    """Installs the Python packages its plugin lists (REQUIRES) and doesn't have, in the background: its card shows
    Installing…, then the connection starts by itself."""
    m = M()
    if not m.connections.known(cid):
        raise HTTPException(404, "no such connection")
    try:
        return {"installing": await m.install_packages(cid)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


class ChartPostIn(BaseModel):
    caption: str = Field("", max_length=1800)
    image: str = Field(..., max_length=12_000_000)   # a PNG, base64 (a data: URL is fine)
    channel: str = Field("discord_charts", max_length=40)   # which chart-post channel (discord_charts-2, ...)
    # the chart's symbol and those compared on it, and whether the page sees Interactive Brokers data on it: a picture
    # of IBKR's data goes to a private chart-post channel only (ibkr_rule.py)
    symbols: list[Annotated[str, Field(max_length=200)]] = Field([], max_length=12)
    ibkr: bool = False


def _chart_channels(m) -> list[dict]:
    """The chart-post channels that are set: {id, name, private} (Connections.private: a picture of Interactive Brokers
    data may go there)."""
    return [{"id": c["id"], "name": c["name"] or ("Discord" if not c["extra"] else c["title"]), "private": m.connections.private(c["id"], m.s)}
            for c in m.connections.public(m) if c["type"] == "discord_charts" and c["state"] != "off"]


@app.get("/api/share/channels")
async def share_channels():
    """The chart-post channels that are set: [{id, name, private}] (never their URLs); the futures whose trades come from
    Interactive Brokers (their charts go to a private channel only: ibkr_rule.py), and what the button says on a chart
    of IBKR data: with no private channel why it is off (ibkr_off), else where it posts (ibkr_note)."""
    m = M()
    return {"channels": _chart_channels(m), "ibkr_futures": sorted(s for s in m.instruments if ibkr_rule.trades(m, s)),
            "ibkr_off": ibkr_rule.POST_OFF, "ibkr_note": ibkr_rule.POST_PRIVATE}


def _chart_ibkr(m, symbols: list[str]) -> str:
    """Why a chart of these symbols (the chart's, those compared on it) shows Interactive Brokers data, or ""."""
    from .free_alerts import free_symbol
    for raw in symbols:
        names = {raw.strip().upper()}
        try:
            names.add(free_symbol(raw, m.instruments, m.symbols.only_futures))
        except (ValueError, KeyError):
            pass
        for sym in names:
            if sym and (why := ibkr_rule.chart_why(m, sym)):
                return why
    return ""


@app.post("/api/share/discord")
async def share_discord(body: ChartPostIn):
    """Post to Discord: a chart picture and caption to a chart-posts webhook (Connections > Discord: chart posts)."""
    m = M()
    if conns.type_of(body.channel) != "discord_charts" or not m.connections.known(body.channel):
        raise HTTPException(400, "no such chart-post channel")
    if not m.connections.private(body.channel, m.s):   # Interactive Brokers data: a private channel only (ibkr_rule.py)
        why = "the page says so" if body.ibkr else _chart_ibkr(m, body.symbols)
        if why:
            log.info("Post to Discord refused (not a private channel): %s", why)
            raise HTTPException(403, ibkr_rule.POST_REFUSED)
    url = m.connections.url(body.channel, m.s)
    if not url:
        raise HTTPException(400, "Set the webhook first: Connections > Discord: chart posts")
    try:
        png = base64.b64decode(body.image.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "image: a base64 PNG") from None
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 8_000_000:
        raise HTTPException(400, "image: a PNG up to 8 MB")
    try:
        ok = await m.notifier.post_chart(url, body.caption.strip(), png, f"{m.branding.get()['name']} Charts", body.channel)
    except httpx.HTTPError as e:   # never the URL: it is the key
        raise HTTPException(502, f"Discord did not answer ({type(e).__name__})") from None
    if not ok:
        raise HTTPException(502, "Discord did not take it: check the webhook in Connections")
    return {"ok": True}


@app.get("/api/branding")
async def branding_get():
    """The Branding settings (the app's name, "Powered by" on chart pictures: branding.DEFAULTS), and whether it has a
    logo of its own (logo_v: its version). Open without signing in: the sign-in shows the name."""
    return M().branding.get()


@app.get("/api/branding/logo")
async def branding_logo():
    """The logo set in Connections > Branding (404 without one: the built-in icons/mark.png applies)."""
    logo = M().branding.logo()
    if not logo:
        raise HTTPException(404, "no logo of its own")
    return Response(logo[0], media_type=logo[1], headers={"Cache-Control": "public, max-age=31536000, immutable",
                                                          "X-Content-Type-Options": "nosniff"})


@app.put("/api/branding")
async def branding_put(body: dict):
    """Any of the Branding settings (branding.DEFAULTS: name, powered) and logo: a PNG, JPEG or WebP (base64 or a data:
    URL), null for the built-in one."""
    m = M()
    try:
        b = m.branding.put(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "branding", "branding": b})
    return b


@app.get("/api/backups")
async def backups_list():
    return M().backups.status()


@app.post("/api/backups")
async def backups_now():
    try:
        p = await M().backups.now()
    except (OSError, sqlite3.Error) as e:
        raise HTTPException(500, f"backup failed: {type(e).__name__}") from None
    return {"name": p.name, "size": p.stat().st_size}


class RetentionIn(BaseModel):
    years: int


@app.put("/api/backups/retention")
async def backups_retention(body: RetentionIn):
    """How long each trade is kept (1-minute bars always are): 1, 2, 3, 5 or 10 years, or 0 for always."""
    m = M()
    try:
        m.upkeep.set_years(body.years)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return m.backups.status()


@app.get("/api/backups/{name}")
async def backups_download(name: str):
    """One backup file, to keep elsewhere. It holds the keys saved in Connections."""
    from .backup import NAME_RE, files
    if not M().auth.enabled:   # keys are never handed to a browser that hasn't signed in
        raise HTTPException(403, "turn on Login first (Connections > Login): backups hold your keys")
    p = next((f for f in files(M().backups.folder) if f.name == name), None) if NAME_RE.match(name) else None
    if p is None:
        raise HTTPException(404, "no such backup")
    return FileResponse(p, media_type="application/vnd.sqlite3", filename=p.name)


@app.get("/api/templates")
async def templates_list():
    """Every saved template: {kind: {name: {data, updated}}}; kinds: chart, draw:<tool>, ind:<indicator>."""
    return {"templates": M().templates.all()}


class TemplateIn(BaseModel):
    data: dict


@app.put("/api/templates/{kind}/{name}")
async def templates_put(kind: str, name: str, body: TemplateIn):
    m = M()
    try:
        t = m.templates.put(kind, name, body.data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "templates"})
    return t


@app.delete("/api/templates/{kind}/{name}", status_code=204)
async def templates_delete(kind: str, name: str):
    m = M()
    if not m.templates.delete(kind, name):
        raise HTTPException(404, "no such template")
    m.broadcast({"type": "templates"})


@app.post("/api/push/subscribe")
async def push_subscribe(body: dict, request: Request):
    """This device's push subscription ({subscription, label}): alerts then reach it as notifications, until the
    device is signed out (its sign-in's, if login is on)."""
    m = M()
    sess = getattr(request.state, "session", None)
    try:
        did = m.push.subscribe(body.get("subscription"), body.get("label", ""), sess["id"] if sess else None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    m.broadcast({"type": "connections", "notify": m.notifier.channels, "feeds": m.feed_names})
    return {"id": did}


@app.post("/api/push/mine")
async def push_mine(body: dict, request: Request):
    """{endpoint}: this device's subscription's id, or null when the server no longer has it. The app asks once a
    page; signed in, the subscription goes with this sign-in from then on, so signing the device out ends it (one
    turned on with login off, before subscriptions had a sign-in, or before its sign-in ran out)."""
    endpoint = body.get("endpoint")
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        raise HTTPException(400, "expected this device's push endpoint")
    sess = getattr(request.state, "session", None)
    return {"id": M().push.mine(endpoint, sess["id"] if sess else None)}


@app.post("/api/push/unsubscribe")
async def push_unsubscribe(body: dict):
    m = M()
    endpoint = body.get("endpoint")
    if not isinstance(endpoint, str) or not m.push.remove(endpoint=endpoint):
        raise HTTPException(404, "this device is not subscribed")
    m.broadcast({"type": "connections", "notify": m.notifier.channels, "feeds": m.feed_names})


@app.delete("/api/push/devices/{did}", status_code=204)
async def push_device_delete(did: int):
    m = M()
    if not m.push.remove(id=did):
        raise HTTPException(404, "no such device")
    m.broadcast({"type": "connections", "notify": m.notifier.channels, "feeds": m.feed_names})


@app.post("/api/notify-test")
async def notify_test():
    m = M()
    if not m.notifier.channels:
        raise HTTPException(400, "no alert channels set: add Discord or ntfy under Connections")
    delivered = await m.notifier.send("Test", "Chart alerts are wired up.")
    return {"configured": m.notifier.channels, "delivered": delivered.split(",") if delivered else []}


@app.websocket("/ws")
async def ws(sock: WebSocket):
    if not _same_origin(sock.headers, sock.scope.get("scheme", "ws")) or not _own_host(sock.headers, M()):
        log.warning("refused a live connection from another site: %s (%s)", sock.headers.get("origin"), sock.headers.get("host"))
        await sock.close(code=1008)
        return
    await sock.accept()
    m = M()
    if m.auth.enabled and m.auth.session(sock.cookies.get(auth.COOKIE), touch=False) is None:
        await sock.close(code=4401)   # the app asks for the password
        return
    if setup.locked(app.state.fresh, m.auth.enabled, m.s) and not setup.is_local(sock.headers, None):
        await sock.close(code=4401)   # a fresh install: a password first
        return
    client = m.connect()

    async def writer():
        while not client.closed:
            msg = await client.outbox.get()
            if _feedlight is None:
                await sock.send_json(msg)
                continue
            for text in _feedlight.pieces(m, client, msg):   # (the same; a chart's history in pieces, so that a weak line is not silent)
                await sock.send_text(text)
        await sock.close()

    async def handle(msg: dict):
        op = msg.get("op")
        try:
            if op == "sub":
                await m.subscribe(client, int(msg["id"]), str(msg["symbol"]).upper(), str(msg["spec"]), bool(msg.get("rth")))
            elif op == "unsub":
                m.unsubscribe(client, int(msg["id"]))
            elif op == "amt":
                until = msg.get("until")
                await m.amt.subscribe(client, int(msg["id"]), str(msg["symbol"]).upper(), int(msg["minutes"]), msg.get("set"),
                                      None if until is None else int(until))
            elif op == "tape":
                m.set_tape(client, str(msg["symbol"]).upper() if msg.get("symbol") else None, int(msg.get("min", 1)))
            elif op == "amt_off":
                m.amt.unsubscribe(client, int(msg["id"]))
            elif op == "feed" and _feedlight is not None:   # the feed light (feedlight.py): is this connection alive, are trades arriving
                _feedlight.ask(m, client, msg.get("n"))
        except (ValueError, KeyError, RuntimeError) as e:
            client.put({"type": "error", "op": op, "id": msg.get("id"), "message": str(e)})
        except Exception:
            log.exception("websocket %s failed", op)
            client.put({"type": "error", "op": op, "id": msg.get("id"), "message": "server error; see the server log"})

    w = asyncio.create_task(writer())
    try:
        while True:
            msg = await sock.receive_json()
            asyncio.create_task(handle(msg))   # a slow history load must not block later messages
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        m.disconnect(client)
        w.cancel()


_BUILT: dict[str, str] = {}
# only the app itself may show its page in a frame (layout.js's charts): another site's page can't lay it under its own
# buttons, where its clicks would be the app's own requests (clickjacking)
NO_FRAMES = {"X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": "frame-ancestors 'self'"}
VERSIONED = re.compile(r'\b(src|href)="((?!https?:|/|data:)[^"?#]+\.(?:js|css))"')


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
async def index_page():
    """index.html with the app's version in it: a page kept from an older one (a phone's app, a tab left open)
    sees hello's version differ and reloads."""
    if "index" not in _BUILT:   # the files don't change while it runs (an update is a new start)
        html = (settings.web_dir / "index.html").read_text(encoding="utf-8")   # not the PC's own code page (Windows)
        html = VERSIONED.sub(rf'\1="\2?v={WEB_VERSION}"', html)   # app.js?v=<version>: cached for good, a new name each update
        _BUILT["index"] = html.replace("<head>", f'<head>\n  <meta name="app-version" content="{WEB_VERSION}">', 1)
    return HTMLResponse(_BUILT["index"], headers={"Cache-Control": "no-cache", **NO_FRAMES})


@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """sw.js with its cache named after the version: an update installs a new worker by itself."""
    if "sw" not in _BUILT:
        _BUILT["sw"] = re.sub(r"const CACHE = '[^']*';", f"const CACHE = 'charts-{WEB_VERSION}';", (settings.web_dir / "sw.js").read_text(encoding="utf-8"), count=1)
    return Response(_BUILT["sw"], media_type="application/javascript", headers={"Cache-Control": "no-cache"})


# The Journal's report, tags and notes (journal_report.py): its routes under /api/journal, behind the login like the rest. If
# it fails to load, the app runs exactly as it does without it (the chart's own /api/journal stays).
try:
    from . import journal_report as _journal
    _journal.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("the Journal's report not loaded (%s: %s): the app runs without it", type(_e).__name__, _e)
@app.get("/api/range-profile")
async def range_profile_drawing(symbol: str, start: float, end: float | None = None, layout: Literal["rows", "ticks"] = "rows",
                                size: int = Query(200, ge=1, le=5000), va: float = Query(68, ge=1, le=100),
                                method: Literal["tv", "least"] = "tv", data: Literal["auto", "bars"] = "auto", rth: bool = False,
                                roll: bool = True, until: int | None = None, rid: str = "", spec: str = "", quick: bool = False,
                                have: str = ""):
    """A drawn range volume profile (range_vp.py): the rows, POC, VAH and VAL of exactly [start, end), epoch ms (a fraction
    is a bar that shares its ms); no end: up to now; an end later than now: up to now, until it has passed.
    layout and size: that many rows, or ticks per row. va, method: the value area's percent, and whether it stops before a
    row that would pass it (tv) or takes it (least). data: auto counts the stored trades (a minute with none from its
    1-minute bar) in up to 10 sessions, bars the 1-minute bars only. rth: an RTH chart's. roll: Shift at roll. until, rid:
    bar replay's clock and chart. spec: a free-data chart's timeframe. quick: at once, from 1-minute bars (exact: false)
    while the trades are not counted yet. have: the sig of the answer held, {"same": true} when it still is that."""
    from .ext import SourceDown, chart_symbol
    from .formula import is_formula
    m = M()
    if getattr(m, "range_vp", None) is None:
        raise HTTPException(503, "range volume profiles are not loaded: the server's log says why")
    if not math.isfinite(start) or end is not None and not math.isfinite(end) or max(abs(start), abs(end or 0)) >= 4e12:
        raise HTTPException(400, "start and end are epoch ms")
    if end is not None and end <= start:
        raise HTTPException(400, "a range starts before it ends")
    if (min(end, now_ms()) if end is not None else now_ms()) - start > 10 * 366 * DAY_MS:
        raise HTTPException(400, "a range of at most 10 years")
    sym = symbol.upper()
    try:
        if sym not in m.instruments:   # a free-data chart's: its own bars, or a stock's history from IBKR
            if is_formula(symbol):
                raise HTTPException(400, "no volume on this chart")
            try:
                sym = chart_symbol(symbol, m.instruments, m.symbols.only_futures)
            except ValueError:
                raise HTTPException(404, f"unknown symbol {symbol}") from None
        return await m.range_vp.get(sym, start, end, layout == "rows", size, va, method == "least", data, rth, roll,
                                    _until(until), rid[:40], spec[:12], quick, have[:40])
    except SourceDown as e:   # the source didn't answer this time (as /api/ext/bars)
        raise HTTPException(503, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
# Save data (CSV): the older bars and the fired-alert log its files read (export.py), behind the login like the rest. If it
# fails to load, the app runs exactly as it does without it (the page saves what the chart has loaded).
try:
    from . import export as _export
    _export.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("the CSV files' routes not loaded (%s: %s): the app runs without them", type(_e).__name__, _e)
# News headlines (headlines.py): their routes under /api/headlines. If it fails to load, the app runs without them.
try:
    from . import headlines as _headlines
    _headlines.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("Headlines' routes not loaded (%s: %s): the app runs without them", type(_e).__name__, _e)
# Order flow alerts (flow_alerts.py): their routes under /api/flow, behind the login like the rest. If they fail to load,
# the app runs exactly as it does without them.
try:
    from . import flow_alerts as _flow_alerts
    _flow_alerts.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("order flow alerts' routes not loaded (%s: %s): the app runs without them", type(_e).__name__, _e)
# Practice trading in bar replay (practice_service.py): its routes under /api/practice, behind the login like the rest. If it
# fails to load, the app runs exactly as it does without it (the page hides its button).
try:
    from . import practice_service as _practice
    _practice.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("practice trading's routes not loaded (%s: %s): the app runs without them", type(_e).__name__, _e)
# The feed light (feedlight.py): whether trades are arriving, for the dot at the top right, behind the login like the rest.
# If it fails to load, the app runs exactly as it does without it (the dot then says it does not know).
_feedlight = None
try:
    from . import feedlight as _feedlight
    _feedlight.install(app, M)
except Exception as _e:   # noqa: BLE001
    _feedlight = None
    log.error("the feed light not loaded (%s: %s): the app runs without it", type(_e).__name__, _e)
# Trades placed in Jigsaw daytradr, from its logs (jigsaw.py): its card's routes. If they fail to load, the app runs without.
try:
    from . import jigsaw as _jigsaw
    _jigsaw.install(app, M)
except Exception as _e:   # noqa: BLE001
    log.error("Jigsaw's routes not loaded (%s: %s): the app runs without them", type(_e).__name__, _e)


class NoCacheStatic(StaticFiles):
    """A file named with this version (app.js?v=<version>, as the page asks for them) is kept for good: an update
    renames it. Anything else is checked every load (cheap 304s via ETag)."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        r = super().file_response(full_path, stat_result, scope, status_code)
        mine = f"v={WEB_VERSION}".encode() in scope.get("query_string", b"").split(b"&")
        r.headers["Cache-Control"] = "public, max-age=31536000, immutable" if mine else "no-cache"
        r.headers.update(NO_FRAMES)   # index.html by another path too (/index.html/, //index.html): the file as it is
        return r


app.mount("/", NoCacheStatic(directory=settings.web_dir, html=True), name="web")
