"""News headlines for the Calendar tab's Headlines view, the marks on the chart and the word alerts: Alpaca's news (with
the keys saved in Connections), the US agencies' own feeds, and any RSS or Atom feed added by hand. Free sources only,
each read as it asks to be: one request at a time, no more often than its interval, only what changed (ETag,
Last-Modified), longer waits when it fails, and a refusal is never answered with another name or another way in.

What a source sends is untrusted (headline_rules.py cleans it); a feed's address must be a public one, so a feed can't
make this server read something on the PC's own network. Headlines are for the reader of this app: a word alert goes to
the app notifications, and to the Discord channels marked private when asked to, nowhere else (Notifier.send_private).

The table is written through the server's own database connection, on the event loop, a few rows at a time, with no wait
inside a transaction: a commit by any other connection would restart the server (app.watch_db). Reading it for the page
is done in a thread.

    python -m chartsrv.headlines check     # reads every source once and prints what it found; writes nothing"""
import argparse
import asyncio
import hashlib
import ipaddress
import json
import logging
import random
import re
import socket
import sqlite3
import sys
import time
import zlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from . import headline_rules as hr
from . import stopping, workers
from .feeds.alpaca import is_stock
from .headline_rules import ALPACA, DAY, HOUR, MIN, SOURCES
from .sessions import CT
from .store import connect

log = logging.getLogger(__name__)
SETTING, STATE = "headlines_cfg", "headlines_state"
SCHEMA = """
CREATE TABLE IF NOT EXISTS headlines (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, guid TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', t INTEGER NOT NULL, how TEXT NOT NULL,
    seen INTEGER NOT NULL, updated INTEGER NOT NULL DEFAULT 0, url_key TEXT NOT NULL DEFAULT '',
    title_key TEXT NOT NULL DEFAULT '', also TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS ix_headlines_t ON headlines(t, id);
CREATE INDEX IF NOT EXISTS ix_headlines_guid ON headlines(source, guid);
CREATE INDEX IF NOT EXISTS ix_headlines_url ON headlines(url_key);
CREATE INDEX IF NOT EXISTS ix_headlines_title ON headlines(title_key, t);
"""   # t, how: hr.shown_time's; seen: when it was first read here; also: the other sources that carried it (ids). No
# unique key on (source, guid): the BLS links one page every month, so two months' CPI can share both

PASS_S, FIRST_S = 5, 10      # the loop's pass, and its wait after the start
AT_ONCE = 3                  # sources read at one time
REQUEST_S = 30               # a request in all
MAX_BYTES = 2_000_000        # of a feed, unpacked
BIG_BYTES = 64_000           # a feed over this is parsed in a worker process
BATCH = 25                   # rows a transaction: under 2 ms of the event loop
MAX_ROWS = 20_000
SLICE = 250                  # rows pruned a transaction
FEEDS_MAX = 20
ALPACA_PAGES, ALPACA_BACK = 10, 72 * HOUR
AGENT = "tatanka-charts (personal feed reader{})"
KEYS_AT = "Connections > Quotes > Alpaca"

DEFAULTS = {"on": True, "sources": {}, "feeds": [], "words": ["Fed", "FOMC", "CPI", "payrolls", "tariff", "OPEC"],
            "quiet_words": [], "alert": False, "discord": False, "from": "06:00", "to": "16:00", "hide": [], "charts": {}, "keep_days": 7,
            "contact": "", "last_feed": 0}
EVERY = (5, 15, 30, 60)      # minutes, of a feed added by hand
KEEP = (3, 7, 14, 30)        # days
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_CHART = re.compile(r"^[A-Za-z0-9$.+ ]{1,200}$")


def now_ms() -> int:
    return int(time.time() * 1000)


# ---- settings -----------------------------------------------------------------------------------------------------------
def clean_settings(d: dict, cfg: dict) -> dict:
    """The settings with d's values in them; ValueError with what is wrong. The feeds added by hand have their own
    routes. sources and charts hold only what differs from the start, and take one source or chart at a time."""
    if not isinstance(d, dict):
        raise ValueError("expected the settings to change")
    out = {**cfg}
    for k in ("on", "alert", "discord"):
        if k in d:
            out[k] = bool(d[k])
    if "sources" in d:
        v = d["sources"]
        if not isinstance(v, dict) or not set(v) <= set(SOURCES):
            raise ValueError("sources: which of the built-in ones are on")
        got = {**cfg["sources"], **{k: bool(x) for k, x in v.items()}}
        out["sources"] = {k: x for k, x in got.items() if x != SOURCES[k].on}
    if "words" in d:
        out["words"] = hr.clean_terms(d["words"])
    if "quiet_words" in d or "words" in d:
        v = d.get("quiet_words", cfg["quiet_words"])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise ValueError("quiet_words: the words with no alert")
        low = {x.lower() for x in v}
        out["quiet_words"] = [w for w in out["words"] if w.lower() in low]
    if "hide" in d:
        out["hide"] = hr.clean_terms(d["hide"])
    for k in ("from", "to"):
        if k in d:
            if not isinstance(d[k], str) or not _HM.match(d[k]):
                raise ValueError(f"{k}: a time of day, like 06:00")
            out[k] = d[k]
    if "keep_days" in d:
        if isinstance(d["keep_days"], bool) or d["keep_days"] not in KEEP:
            raise ValueError(f"keep_days: {', '.join(map(str, KEEP))}")
        out["keep_days"] = d["keep_days"]
    if "contact" in d:
        v = d["contact"].strip() if isinstance(d["contact"], str) else None
        if v is None or not re.fullmatch(r"[ -~]{0,100}", v) or set(v) & set("();"):
            raise ValueError("contact: an address or a name in plain letters, 100 at most, without ( ) or ;")
        out["contact"] = v
    if "charts" in d:
        v = d["charts"]
        if not isinstance(v, dict) or not all(isinstance(k, str) and _CHART.match(k) and isinstance(x, (dict, type(None))) for k, x in v.items()):
            raise ValueError("charts: {chart: {words, big}}")
        out["charts"] = {**cfg["charts"]}
        for k, x in v.items():
            mine = {**out["charts"].get(k, {})} if x is not None else {}
            if x and "words" in x:
                mine["words"] = hr.clean_terms(x["words"])
                if not mine["words"] or (k in hr.TOPICS and mine["words"] == list(hr.TOPICS[k][0])):   # the starting ones again
                    del mine["words"]
            if x and "big" in x:
                mine["big"] = False
                if x["big"]:
                    del mine["big"]
            out["charts"].pop(k, None)
            if mine:
                out["charts"][k] = mine
        if len(out["charts"]) > 200:
            raise ValueError("200 charts at most with words of their own")
    return out


def _clean_feed(f: dict) -> dict:
    """A saved feed of the trader's own, or ValueError."""
    if not isinstance(f, dict) or not re.fullmatch(r"u\d{1,6}", str(f.get("id"))) or not hr.clean_url(f.get("url")) \
            or f.get("every") not in EVERY:
        raise ValueError("a feed")
    return {"id": f["id"], "name": hr.clean_text(f.get("name"), 40) or hr.host_of(f["url"]), "url": f["url"], "every": f["every"],
            "on": bool(f.get("on", True))}


def load_cfg(saved) -> dict:
    """The saved settings over the starting ones: a value that no longer passes is left out, never the whole."""
    cfg = {**DEFAULTS}
    for k in DEFAULTS:
        if not isinstance(saved, dict) or k not in saved:
            continue
        try:
            if k == "feeds":
                cfg["feeds"] = [_clean_feed(f) for f in saved["feeds"]]
            elif k == "sources":   # (one no longer built in is let go)
                cfg = clean_settings({k: {i: v for i, v in saved[k].items() if i in SOURCES}}, cfg)
            elif k == "last_feed":
                cfg["last_feed"] = int(saved["last_feed"])
            else:
                cfg = clean_settings({k: saved[k]}, cfg)
        except (ValueError, TypeError, AttributeError) as e:
            log.warning("headlines: saved %s not used (%s)", k, e)
    return cfg


def sources_of(cfg: dict) -> dict[str, hr.Source]:
    """Every source, built in and added: id -> Source, `on` as set."""
    out = {k: hr.Source(s.id, s.name, s.url, s.every, cfg["sources"].get(k, s.on), s.official, s.zone) for k, s in SOURCES.items()}
    out.update({f["id"]: hr.Source(f["id"], f["name"], f["url"], f["every"], f["on"], False, "UTC") for f in cfg["feeds"]})
    return out


# ---- reading ----------------------------------------------------------------------------------------------------------------
class Failed(Exception):
    """A read that gave nothing: what to say, the HTTP status if there was one, and the wait it asked for (ms)."""

    def __init__(self, said: str, status: int = 0, wait: int | None = None):
        super().__init__(said)
        self.said, self.status, self.wait = said, status, wait


class Answer:
    def __init__(self, status: int, headers, body: bytes = b"", url: str = ""):
        self.status, self.headers, self.body, self.url = status, headers, body, url


def _retry_after(headers, now: int) -> int | None:
    """Retry-After (seconds, or a date) as a wait in ms, 60 s to a day."""
    v = (headers.get("retry-after") or "").strip()
    try:
        ms = int(v) * 1000 if v.isdigit() else int(parsedate_to_datetime(v).timestamp() * 1000) - now
    except (ValueError, TypeError, OverflowError):
        return None
    return min(max(ms, MIN), DAY)


def _same_site(a: str, b: str) -> bool:
    return a.split(".")[-2:] == b.split(".")[-2:]


class Reader:
    """The requests, for the server and for the check command: one page of Alpaca's news, or one feed. pool: a big feed
    is parsed in a worker process (the server's), not in a thread."""

    def __init__(self, http, pool: bool = True):
        self.http, self.pool = http, pool

    async def lookup(self, host: str, port: int) -> list[str]:
        got = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return [x[4][0] for x in got]

    async def public(self, url: str) -> bool:
        """Whether an address is on the public internet, by every address its name has: never this PC, its home network,
        Docker's own or the tailnet."""
        p = urlsplit(url)
        for a in await self.lookup(p.hostname, p.port or (443 if p.scheme.lower() == "https" else 80)):
            ip = ipaddress.ip_address(a.split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global or ip.is_multicast:
                return False
        return True

    async def _one(self, url: str, headers: dict, params: dict | None) -> Answer:
        """One request, its body cut at MAX_BYTES once unpacked. Read raw, so a small answer that unpacks to gigabytes
        stops there too."""
        t0 = time.monotonic()
        async with asyncio.timeout(REQUEST_S):
            async with self.http.stream("GET", url, params=params, headers=headers, follow_redirects=False, timeout=15) as r:
                if r.status_code != 200:
                    return Answer(r.status_code, r.headers, url=url)
                kind = (r.headers.get("content-encoding") or "identity").strip().lower()
                if kind not in ("identity", "gzip", "x-gzip"):
                    raise Failed(f"Packed in a way this does not read ({kind[:20]})")
                raw, size = [], 0
                async for part in r.aiter_raw():
                    raw.append(part)
                    size += len(part)
                    if size > MAX_BYTES or time.monotonic() - t0 > REQUEST_S:
                        break
        body = b"".join(raw)
        if kind != "identity":
            try:
                body = zlib.decompressobj(31).decompress(body, MAX_BYTES + 1)
            except zlib.error:
                raise Failed("Broken: what it sent does not unpack") from None
        return Answer(200, r.headers, body[:MAX_BYTES], url)

    async def get(self, url: str, headers: dict, params: dict | None = None, contact: str = "", mine: bool = False,
                  follow: bool = True) -> Answer:
        """The answer, up to 3 redirects followed, each address cleaned and looked up first. contact: named in the
        User-Agent to the site itself only (an official source's). mine: a feed of the trader's own, whose first
        address is looked up too."""
        first = urlsplit(url).hostname or ""
        for hop in range(4):
            if (mine or hop) and not await self.public(url):
                raise Failed("That address is not on the public internet")
            who = AGENT.format(f"; {contact}" if contact and _same_site(first, urlsplit(url).hostname or "") else "")
            r = await self._one(url, {**headers, "User-Agent": who, "Accept-Encoding": "gzip"}, params)
            stopping.check()   # a stop the request swallowed (stopping.py): not on to the database it closes
            if r.status not in (301, 302, 303, 307, 308) or not follow:
                return r
            url, params = hr.clean_url(r.headers.get("location"), url), None
            if not url:
                raise Failed("Sent on to an address that is none")
        raise Failed("Sent on too many times")

    async def feed(self, src: hr.Source, headers: dict | None = None, contact: str = "", mine: bool = False) -> tuple[Answer, dict | None]:
        """(the answer, what the feed holds: hr.feed_items'), None with a 304. hr.Bad: it is no feed."""
        r = await self.get(src.url, {"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.5",
                                     **(headers or {})}, contact=contact, mine=mine)
        if r.status == 304:
            return r, None
        raise_for(r)
        args = (r.body, src.zone, r.url)
        got = await (workers.run("study", hr.feed_items, *args) if self.pool and len(r.body) > BIG_BYTES else asyncio.to_thread(hr.feed_items, *args))
        return r, got

    async def alpaca(self, s, start: int, token: str = "") -> tuple[list[dict], str]:
        """A page of Alpaca's news since `start`, newest first, and the next page's token."""
        iso = datetime.fromtimestamp(start / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        r = await self.get(SOURCES[ALPACA].url, {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret,
                                                 "Accept": "application/json"},
                           {"limit": 50, "sort": "desc", "include_content": "false", "start": iso, **({"page_token": token} if token else {})},
                           follow=False)   # the keys go to Alpaca's own address only
        if r.status in (401, 403):
            raise Failed(f"Alpaca refused the keys ({KEYS_AT})", r.status, 30 * MIN)
        raise_for(r)

        def parse():
            doc = json.loads(r.body)
            return hr.alpaca_items(doc), str((doc.get("next_page_token") if isinstance(doc, dict) else "") or "")
        return await asyncio.to_thread(parse)


def raise_for(r: Answer):
    """Failed, with what to say and how long to wait, for an answer that is not a 200."""
    c, now = r.status, now_ms()
    if c == 200:
        return
    if c in (429, 503) and (wait := _retry_after(r.headers, now)) is not None:
        raise Failed("Asked to wait", c, wait)
    if c in (401, 403):
        raise Failed(f"Refused (HTTP {c})", c, 6 * HOUR)
    if c in (404, 410):
        raise Failed(f"Not found at its address (HTTP {c})", c, DAY)
    raise Failed("Asked to wait" if c == 429 else f"No answer (HTTP {c})", c)


NO_ANSWER = (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError, TimeoutError, OSError, UnicodeError)


def backoff(sid: str, every: int, n: int) -> int:
    """The wait after n failures in a row (ms): the interval doubled each time, 6 hours at most (Alpaca: 30 minutes)."""
    return min(every * MIN * 2 ** min(n, 12), 30 * MIN if sid == ALPACA else 6 * HOUR)


def _mark(url_key: str, title: str) -> str:
    return hashlib.sha1(f"{url_key}|{title}".encode()).hexdigest()[:12]


def _at(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:8]


# ---- the filters ------------------------------------------------------------------------------------------------------------
class View:
    """What a page asked for, over the settings as they are now: which rows it gets, and how each goes out. Made on the
    event loop, used in a thread."""

    def __init__(self, cfg: dict, topic: hr.Topic | None, chart=False, words=False, source="", q="", marks=""):
        self.sources = sources_of(cfg)
        self.shown = {k for k, s in self.sources.items() if s.on}   # a source turned off: its headlines are kept, not shown
        self.topic, self.chart, self.words, self.source, self.marks = topic, chart and topic is not None, words, source, marks
        self.mine, self.hide, self.parts = hr.Words(cfg["words"]), hr.Words(cfg["hide"]), hr.search_parts(q)

    def srcs(self, r) -> list[str]:
        """The sources that carried a headline and are on, the first one first."""
        ids = [r["source"]] + (json.loads(r["also"]) if r["also"] != "[]" else [])
        return [k for k in ids if k in self.shown]

    def takes(self, r) -> bool:
        srcs, title = self.srcs(r), r["title"]
        if not srcs or (self.source and not any(k in hr.OFFICIAL if self.source == "official" else k == self.source for k in srcs)):
            return False
        if self.words and not self.mine.any(title):
            return False
        tags = json.loads(r["tags"]) if r["tags"] != "[]" else []
        if self.chart and not self.topic.about(title, tags, srcs):
            return False
        if self.marks:
            if r["how"] == "day":
                return False
            if self.marks == "chart" and not (self.topic and self.topic.about(title, tags, srcs)):
                return False
            if self.marks == "key" and not ((self.topic and not self.topic.sources.isdisjoint(srcs)) or self.mine.any(title)):
                return False
        if self.parts and not hr.search_ok(self.parts, title, " ".join(self.sources[k].name for k in srcs), tags):
            return False
        return not self.hide.any(title)

    def out(self, r) -> dict:
        srcs = self.srcs(r)
        return {"id": r["id"], "t": r["t"], "how": r["how"], "seen": r["seen"], "title": r["title"], "url": r["url"], "host": hr.host_of(r["url"]),
                "source": srcs[0], "name": self.sources[srcs[0]].name, "also": [self.sources[k].name for k in srcs[1:]],
                "summary": r["summary"], "tags": json.loads(r["tags"]), "hits": hr.marked(r["title"], self.mine, self.parts)}


def rows(path, start: int = 0, end: int | None = None, before: tuple[int, int] | None = None, chunk: int = 500):
    """The kept headlines newest first, on a read-only connection of its own (a worker thread's). end: what was out by
    then: a headline with only its date known once that day is over."""
    db = connect(path, readonly=True)
    db.row_factory = sqlite3.Row
    at = (end + 1 if end is not None else 1 << 62, 0)
    at = min(at, before) if before else at
    try:
        while True:
            got = db.execute("SELECT id, source, title, url, summary, tags, t, how, seen, also FROM headlines WHERE (t, id) < (?, ?) "
                             "AND t >= ? ORDER BY t DESC, id DESC LIMIT ?", (*at, start, chunk)).fetchall()
            for r in got:
                if end is None or r["how"] != "day" or r["t"] + 12 * HOUR <= end:
                    yield r
            if len(got) < chunk:
                return
            at = (got[-1]["t"], got[-1]["id"])
    finally:
        db.close()


def listing(path, view: View, limit: int, **span) -> tuple[list[dict], bool]:
    """The newest `limit` headlines a view takes, and whether there are more."""
    out = []
    for r in rows(path, **span):
        if view.takes(r):
            if len(out) == limit:
                return out, True
            out.append(view.out(r))
    return out, False


def counts(path, view: View, now: int) -> dict:
    """The settings' two counts for a chart, over the last 24 hours: its headlines without and with those that are only
    about its biggest companies."""
    n = {"without": 0, "with": 0}
    for r in rows(path, start=now - DAY):
        if view.takes(r) and (why := view.topic.about(r["title"], json.loads(r["tags"]), view.srcs(r), big=True)):
            n["with"] += 1
            n["without"] += why != "big"
    return n


def kept(path) -> dict[str, int]:
    db = connect(path, readonly=True)
    try:
        return dict(db.execute("SELECT source, COUNT(*) FROM headlines GROUP BY source").fetchall())
    finally:
        db.close()


# ---- the service ------------------------------------------------------------------------------------------------------------
class Headlines:
    def __init__(self, market):
        self.m = market
        self.db: sqlite3.Connection = market.store.db
        self.db.executescript(SCHEMA)
        self.reader = Reader(market.http)
        self.cfg = load_cfg(market.store.get_setting(SETTING, {}))
        saved = market.store.get_setting(STATE, {})
        # source -> {at (its address, hashed), etag, modified, ok_at, fails, code, next_at, said, part, back, known}: ok_at,
        # the last good read; part, it broke off and gave only a part; back, where Alpaca's pages go on after one that
        # failed; known, the headlines a feed still lists that have no row (pruned, or another source's), those of them
        # whose time does not tell they are old
        self.state: dict[str, dict] = {k: v for k, v in saved.items() if isinstance(v, dict)} if isinstance(saved, dict) else {}
        self.changed = False              # the state, since it was last written
        self.since: int | None = None     # the oldest headline stored or changed that the pages have not heard of
        self.reading: set[str] = set()    # never two reads of one source at once
        self.refused_keys = None          # the Alpaca keys last refused
        self.newest: int | None = None    # the latest `updated` of an Alpaca headline (None: not looked up yet)
        self.waiting: list[dict] = []     # headlines to alert (one message a minute)
        self.sent: list[int] = []         # when the last messages went
        self.sending: set[asyncio.Task] = set()
        self.next_prune = 0
        self.topics: dict[str, hr.Topic | None] = {}

    # -- settings --
    def sources(self) -> dict[str, hr.Source]:
        return sources_of(self.cfg)

    def save(self, cfg: dict):
        self.m.store.set_setting(SETTING, cfg)
        old, self.cfg = self.cfg, cfg
        self.topics.clear()
        if cfg["keep_days"] != old["keep_days"]:
            self.next_prune = 0
        if cfg["contact"] != old["contact"]:   # a site that refused may answer a reader that names a contact
            for k, st in self.state.items():
                if k in hr.OFFICIAL and st.get("code") in (401, 403):
                    st["next_at"] = 0
        if not cfg["alert"]:
            self.waiting.clear()
        self.m.broadcast({"type": "headlines", "n": 0})

    def put_settings(self, d: dict):
        self.save(clean_settings(d, self.cfg))

    def topic(self, symbol: str) -> hr.Topic | None:
        if symbol not in self.topics:
            if len(self.topics) > 200:
                self.topics.clear()
            m = self.m
            self.topics[symbol] = hr.make_topic(symbol, self.cfg["charts"], m.instruments, m.symbols.only_futures, lambda k: is_stock(m, k))
        return self.topics[symbol]

    def view(self, symbol: str = "", **ask) -> View:
        return View(self.cfg, self.topic(symbol) if symbol else None, **ask)

    # -- the state of each source --
    def st(self, src: hr.Source) -> dict:
        """A source's state; a fresh one when its address is not the one it was kept for."""
        st = self.state.get(src.id)
        if st is None or st.get("at") != _at(src.url):
            st = self.state[src.id] = {"at": _at(src.url)}
        return st

    def keys(self) -> tuple | None:
        s = self.m.s
        return (s.alpaca_key_id, s.alpaca_secret) if s.alpaca_key_id and s.alpaca_secret else None

    def release_now(self, now: int) -> bool:
        """Within RELEASE_MIN minutes from the time of a big US release (the Calendar's high-impact USD events)."""
        return any(e["impact"] == "High" and e["country"] == "USD" and 0 <= now - e["t"] < hr.RELEASE_MIN * MIN for e in self.m.calendar.events)

    def due(self, now: int) -> list[str]:
        """The sources to read now, the longest waiting first."""
        if not self.cfg["on"]:
            return []
        out, release = [], None
        for sid, src in self.sources().items():
            if not src.on or sid in self.reading:
                continue
            st = self.st(src)
            at = st.get("next_at", 0)
            if sid == ALPACA:
                if (keys := self.keys()) is None:
                    continue
                if st.get("code") in (401, 403) and keys != self.refused_keys:   # other keys, or a restart: tried now
                    at = 0
            if sid in hr.RELEASE_IDS and not st.get("fails") and at > now >= st.get("ok_at", 0) + MIN:
                release = self.release_now(now) if release is None else release
                at = now if release else at
            if at <= now or at - now > 27 * HOUR:   # (longer than any wait: the PC's clock was set back)
                out.append((at, sid))
        return [sid for _, sid in sorted(out)]

    def _wait(self, ms: int) -> int:
        """A wait, moved by up to a tenth: feeds are not all asked at the same moment."""
        return int(ms * (1 + random.random() / 10))

    def _ok(self, src: hr.Source, now: int, said: str = ""):
        st = self.st(src)
        st.update(ok_at=now, fails=0, code=0, part=bool(said), next_at=now + self._wait(src.every * MIN),
                  said=f"read {hr.ct_hm(now)} CT" + (f"; {said}" if said else ""))
        self.changed = True

    def _failed(self, src: hr.Source, now: int, e: Failed):
        st = self.st(src)
        n = st.get("fails", 0) + 1
        at = now + self._wait(e.wait if e.wait is not None else backoff(src.id, src.every, n))
        said = e.said if e.status in (404, 410) or (src.id == ALPACA and e.status in (401, 403)) else f"{e.said}: next try {hr.ct_hm(at)} CT"
        if e.status in (401, 403) and src.official and not self.cfg["contact"]:
            said += ". This site may want a contact address (below)"
        st.update(fails=n, code=e.status, next_at=at, said=said)
        self.changed = True
        log.info("headlines: %s not read (%s)", src.id, e.said)   # never its address: it can hold a key

    # -- one read --
    async def read(self, sid: str) -> int:
        """Reads one source and stores what is new; how many are. A failure is this source's own: said on its row, tried
        again later."""
        src = self.sources().get(sid)
        if src is None or sid in self.reading:
            return 0
        self.reading.add(sid)
        n = 0
        try:
            n = await (self._read_alpaca(src) if sid == ALPACA else self._read_feed(src))
        except Failed as e:
            if sid == ALPACA and e.status in (401, 403):
                self.refused_keys = self.keys()
            self._failed(src, now_ms(), e)
        except hr.Bad as e:
            self._failed(src, now_ms(), Failed(str(e)[:1].upper() + str(e)[1:]))
        except NO_ANSWER as e:
            log.info("headlines: %s: %s", sid, type(e).__name__)
            self._failed(src, now_ms(), Failed("No answer"))
        except sqlite3.Error as e:   # a full disk: its ETag is not kept, so nothing is lost
            log.warning("headlines not stored: %s", e)
            self._failed(src, now_ms(), Failed("The database could not be written"))
        except ValueError:   # an answer that is not JSON
            self._failed(src, now_ms(), Failed("No answer that can be read"))
        finally:
            self.reading.discard(sid)
        return n

    async def _read_feed(self, src: hr.Source) -> int:
        st = self.st(src)
        ask = {}
        if self.db.execute("SELECT 1 FROM headlines WHERE source=? LIMIT 1", (src.id,)).fetchone():   # (none kept: all of it,
            ask = {h: st[k] for h, k in (("If-None-Match", "etag"), ("If-Modified-Since", "modified")) if st.get(k)}   # not a 304)
        r, got = await self.reader.feed(src, ask, self.cfg["contact"] if src.official else "", mine=not src.official)
        if self.sources().get(src.id) is None:   # removed meanwhile
            return 0
        seen = now_ms()
        if got is None:
            self._ok(src, seen)
            return 0
        n = await self.store(src, got["items"], seen)
        if self.sources().get(src.id) is None:
            return 0
        st = self.st(src)
        for k, h in (("etag", "etag"), ("modified", "last-modified")):   # only now that its headlines are stored; and not of
            v = "" if got["error"] else r.headers.get(h) or ""           # one that broke off: read whole again, not a 304
            st[k] = v if v.isascii() and v.isprintable() and len(v) <= 500 else ""
        self._ok(src, seen, got["error"])
        return n

    async def _read_alpaca(self, src: hr.Source) -> int:
        if self.keys() is None:
            return 0
        now, st, s = now_ms(), self.st(src), self.m.s
        if self.newest is None:
            self.newest = self.db.execute("SELECT MAX(updated) FROM headlines WHERE source=?", (ALPACA,)).fetchone()[0] or 0
        resume = bool(st.get("back"))
        start = st.get("back") or (self.newest - 2 * MIN if self.newest else now - DAY)
        start = min(start, min(now, st.get("ok_at") or now) - 2 * MIN)   # (one stamped ahead: from the last read all the same)
        start = max(start, now - ALPACA_BACK)
        n, token = 0, ""
        for _ in range(ALPACA_PAGES):
            items, token = await self.reader.alpaca(s, start, token)
            st["back"], seen = start, now_ms()   # back: until every page of it is in: a page that fails is asked for again
            for it in items:
                it["updated"] = min(it["updated"], seen)
            new, touched = await self.store(src, items, seen, count=True)
            n += new
            if not token or not (touched or resume):   # (going on after a failed page: its first ones are known)
                break
        st["back"] = 0
        self._ok(src, now_ms())
        return n

    # -- storing --
    async def store(self, src: hr.Source, items: list[dict], seen: int, count: bool = False):
        """Stores a read's headlines, oldest first, and puts the new ones in line for an alert; how many are new (count:
        and how many rows changed at all)."""
        st = self.st(src)
        prev, known = st.get("ok_at"), set(st.get("known") or ())
        cut, listed = self.cut(seen), set()
        items = sorted(reversed(items), key=lambda it: it["given"] if it["given"] is not None else seen)
        new = touched = 0
        for i in range(0, len(items), BATCH):
            got = []
            with self.db:
                for it in items[i:i + BATCH]:
                    mark = _mark(hr.url_key(it["url"]), it["title"])
                    listed.add(mark)
                    r = self._keep(src, it, seen, prev, cut, mark, known)
                    touched += r is not None
                    if isinstance(r, dict):
                        got.append(r)
            new += len(got)
            if src.id == ALPACA:
                self.newest = max(self.newest or 0, *(it["updated"] for it in items[i:i + BATCH]))
            for r in got:
                self._match(r, seen, first=prev is None)
            await asyncio.sleep(0)
            if self.sources().get(src.id) is None:   # its feed removed meanwhile: its rows go too
                self._forget(src.id)
                return (0, 0) if count else 0
        st["known"] = sorted(known & listed)[:hr.ITEMS_MAX]
        if new:   # from: no headline older than that is new or another than it was, so a page asks for the later ones only
            self.m.broadcast({"type": "headlines", "n": new, "from": self.since})
            self.since = None
        return (new, touched) if count else new

    def _heard(self, t: int):
        self.since = t if self.since is None else min(self.since, t)

    def _keep(self, src: hr.Source, it: dict, seen: int, prev: int | None, cut: int, mark: str, known: set):
        """One headline of a read, in the transaction around it: its new row (a dict), True when a stored one changed,
        None when there was nothing to do. known: added to when it has no row of its own but would look new next time."""
        db, given, title = self.db, it["given"], it["title"]
        if given is not None and given < cut + (12 * HOUR if it["how"] == "day" else 0):
            return None   # older than what is kept: not stored, to be taken out again within the hour
        # no date, or one still to come (a feed of scheduled dates): its time can't tell one month's from the last's
        loose = given is None or given - seen > 12 * HOUR
        if loose and mark in known:
            return None
        ukey, tkey, tags = hr.url_key(it["url"]), hr.title_key(title), json.dumps(it["tags"])

        def update(rid, t):
            db.execute("UPDATE headlines SET guid=?, title=?, url=?, summary=?, tags=?, updated=?, url_key=?, title_key=? WHERE id=?",
                       (it["guid"], title, it["url"], it["summary"], tags, it.get("updated") or seen, ukey, tkey, rid))
            self._heard(t)
            return True
        for r in db.execute("SELECT id, title, url, summary, tags, t, how, seen, updated FROM headlines WHERE source=? AND guid=? ORDER BY t DESC",
                            (src.id, it["guid"])).fetchall():
            put_off = r["how"] == "time" and r["t"] == r["seen"]   # its date was still to come when first seen
            if (r["title"] == title) if loose else (abs(given - r["t"]) <= 12 * HOUR or (put_off and r["title"] == title)):
                if (r["title"], r["url"], r["summary"], r["tags"]) == (title, it["url"], it["summary"], tags):
                    return None
                return update(r["id"], r["t"])
        near = "" if loose else " AND t BETWEEN ? AND ?"
        if db.execute(f"SELECT 1 FROM headlines WHERE source=? AND url_key=? AND title=?{near} LIMIT 1",
                      (src.id, ukey, title, *(() if loose else (given - 12 * HOUR, given + 12 * HOUR)))).fetchone():
            return None   # a feed that changes its guids
        t, how = hr.shown_time(given, it["how"], seen, prev, src.every * MIN)
        for col, key in (("url_key", ukey), ("title_key", tkey)):
            r = db.execute(f"SELECT id, source, t, also FROM headlines WHERE {col}=? AND (source<>? OR guid='') AND t BETWEEN ? AND ? ORDER BY t, id LIMIT 1",
                           (key, src.id, t - DAY, t + DAY)).fetchone() if key else None
            if r is None:
                continue
            if r["source"] == src.id:   # handed over from a source that is gone (_forget): from now on by this one's own name
                return update(r["id"], r["t"])
            if loose:
                known.add(mark)
            also = json.loads(r["also"])
            if src.id in also:
                return None
            db.execute("UPDATE headlines SET also=? WHERE id=?", (json.dumps([*also, src.id]), r["id"]))
            self._heard(r["t"])
            return True
        new = {"source": src.id, "guid": it["guid"], "title": title, "url": it["url"], "summary": it["summary"], "tags": tags, "t": t, "how": how,
               "seen": seen, "updated": it.get("updated") or 0, "url_key": ukey, "title_key": tkey}
        new["id"] = db.execute(f"INSERT INTO headlines ({', '.join(new)}) VALUES ({', '.join('?' * len(new))})", tuple(new.values())).lastrowid
        self._heard(t)
        return new

    def cut(self, now: int) -> int:
        """Headlines before this are not kept: the days set, or the oldest one there is once the table is full."""
        c = now - self.cfg["keep_days"] * DAY
        n = self.db.execute("SELECT COUNT(*) FROM headlines").fetchone()[0]
        return max(c, self.db.execute("SELECT MIN(t) FROM headlines").fetchone()[0]) if n >= MAX_ROWS * 0.98 else c

    async def prune(self, now: int):
        """Takes out what is older than the days kept, and the oldest over MAX_ROWS, a slice at a time; and the headlines
        of a feed there is no more (a restored backup's settings did not have it)."""
        cut, have = now - self.cfg["keep_days"] * DAY, self.sources()
        for sid in [r[0] for r in self.db.execute("SELECT DISTINCT source FROM headlines").fetchall()]:
            if sid not in have:
                self._forget(sid)
        while True:
            over = max(0, self.db.execute("SELECT COUNT(*) FROM headlines").fetchone()[0] - MAX_ROWS)
            old = self.db.execute("SELECT id, source, url_key, title, t, seen FROM headlines ORDER BY t, id LIMIT ?", (SLICE,)).fetchall()
            old = [r for i, r in enumerate(old) if r["t"] < cut or i < over]
            if not old:
                return
            for r in old:   # one whose time is when it was seen: still in its feed, it would come back as new
                if r["t"] == r["seen"] and r["source"] in self.state:
                    st = self.state[r["source"]]
                    st["known"] = [*(st.get("known") or []), _mark(r["url_key"], r["title"])][-hr.ITEMS_MAX:]
                    self.changed = True
            with self.db:
                self.db.executemany("DELETE FROM headlines WHERE id=?", [(r["id"],) for r in old])
            await asyncio.sleep(0)

    def _forget(self, sid: str):
        """A source there is no more: its state and its headlines go. One that another source carried too is that one's
        now (Alpaca is asked only for what is new, and a feed that did not change is not read: it would not come back);
        without a guid, for _keep to know it by its link or title once more."""
        have, now_of = self.sources(), {}
        with self.db:
            for r in self.db.execute("SELECT id, also FROM headlines WHERE source=? AND also<>'[]'", (sid,)).fetchall():
                rest = [k for k in json.loads(r["also"]) if k in have and k != sid]
                if rest:
                    now_of[r["id"]] = rest[0]
                    self.db.execute("UPDATE headlines SET source=?, also=?, guid='', updated=0 WHERE id=?", (rest[0], json.dumps(rest[1:]), r["id"]))
            self.db.execute("DELETE FROM headlines WHERE source=?", (sid,))
        self.state.pop(sid, None)
        self.waiting = [{**h, "source": now_of.get(h["id"], h["source"])} for h in self.waiting if h["source"] != sid or h["id"] in now_of]
        self.changed = True

    # -- a feed of the trader's own --
    async def add_feed(self, url: str, name: str = "", every: int = 15) -> dict:
        """Reads a feed once, then keeps it: {feed, kept, sample}. ValueError: why not."""
        url = re.sub(r"^feed:(//)?(?=\w)", "https://", str(url or "").strip(), flags=re.I)
        if re.match(r"[\w.-]+(:\d+)?(/|$)", url):   # typed without its scheme: example.com/feed
            url = f"https://{url}"
        url = hr.clean_url(url)
        host = hr.host_of(url)
        if not url:
            raise ValueError("Not an address (http or https)")
        if every not in EVERY:
            raise ValueError(f"every: {', '.join(map(str, EVERY))} minutes")

        def room():
            if any(hr.url_key(s.url) == hr.url_key(url) for s in self.sources().values()):
                raise ValueError("Already in the list")
            if len(self.cfg["feeds"]) >= FEEDS_MAX:
                raise ValueError(f"{FEEDS_MAX} feeds at most")
        room()
        src = hr.Source("", "", url, every, True, False, "UTC")
        try:
            r, got = await self.reader.feed(src, mine=True)
        except Failed as e:
            raise ValueError(e.said if "address" in e.said and not e.status else f"{host}: {e.said[:1].lower()}{e.said[1:]}") from None
        except hr.Bad as e:
            raise ValueError(str(e)[:1].upper() + str(e)[1:]) from None
        except NO_ANSWER:
            raise ValueError(f"No answer from {host}") from None
        if got is None:
            raise ValueError(f"No answer from {host}")
        room()   # (again: another device may have added it meanwhile)
        ids = [f["id"] for f in self.cfg["feeds"]] + [r[0] for r in self.db.execute("SELECT DISTINCT source FROM headlines")]
        n = max([self.cfg["last_feed"], *(int(i[1:]) for i in ids if i not in SOURCES)]) + 1   # never one a feed had before
        feed = {"id": f"u{n}", "name": hr.clean_text(name, 40) or hr.clean_text(got["title"], 40) or host[:40], "url": url, "every": every, "on": True}
        self.save({**self.cfg, "feeds": [*self.cfg["feeds"], feed], "last_feed": n})
        src, seen = self.sources()[feed["id"]], now_ms()
        try:
            await self.store(src, got["items"], seen)
            self._ok(src, seen, got["error"])
        except sqlite3.Error as e:   # kept all the same: read again by the loop
            log.warning("headlines not stored: %s", e)
        self.save_state()
        n = self.db.execute("SELECT COUNT(*) FROM headlines WHERE source=?", (feed["id"],)).fetchone()[0]
        return {"feed": feed, "kept": n, "found": len(got["items"]), "sample": [it["title"] for it in got["items"][:3]]}

    def put_feed(self, fid: str, d: dict) -> dict:
        feed = next((f for f in self.cfg["feeds"] if f["id"] == fid), None)
        if feed is None:
            raise KeyError(fid)
        new = {**feed}
        if "name" in d:
            new["name"] = hr.clean_text(d["name"], 40) if isinstance(d["name"], str) else ""
            if not new["name"]:
                raise ValueError("name: 1 to 40 characters")
        if "on" in d:
            new["on"] = bool(d["on"])
        if "every" in d:
            if isinstance(d["every"], bool) or d["every"] not in EVERY:
                raise ValueError(f"every: {', '.join(map(str, EVERY))} minutes")
            new["every"] = d["every"]
            if (st := self.state.get(fid)) and not st.get("fails") and st.get("ok_at"):   # from its last read
                st["next_at"] = st["ok_at"] + new["every"] * MIN
        self.save({**self.cfg, "feeds": [new if f["id"] == fid else f for f in self.cfg["feeds"]]})
        return new

    def remove_feed(self, fid: str):
        if not any(f["id"] == fid for f in self.cfg["feeds"]):
            raise KeyError(fid)
        self.save({**self.cfg, "feeds": [f for f in self.cfg["feeds"] if f["id"] != fid],
                   "last_feed": max(self.cfg["last_feed"], int(fid[1:]))})
        self._forget(fid)
        self.save_state()

    # -- word alerts --
    def _match(self, r: dict, now: int, first: bool):
        """Puts a new headline in line for an alert when the trader asked for one: never from a source's first read, one
        with only its date known, an old one, or outside the hours."""
        c = self.cfg
        if not c["alert"] or first or r["how"] == "day" or now - r["t"] > hr.ALERT_LATE:
            return
        ct = datetime.fromtimestamp(now / 1000, CT)
        if not hr.in_hours(ct.hour * 60 + ct.minute, c["from"], c["to"]):
            return
        quiet = set(c["quiet_words"])
        word = hr.Words([w for w in c["words"] if w not in quiet]).any(r["title"])
        if word and not hr.Words(c["hide"]).any(r["title"]):
            self.waiting.append({k: r[k] for k in ("id", "t", "how", "title", "source")} | {"word": word})

    def alerts(self, now: int):
        """One message for all that wait, unless one went under a minute ago or twelve within the hour. One that has
        waited until it is old is dropped: nothing is ever sent late."""
        self.waiting = [h for h in self.waiting if now - h["t"] <= hr.ALERT_LATE]
        self.sent = [t for t in self.sent if 0 <= now - t < HOUR]
        if not self.waiting or (self.sent and now - self.sent[-1] < hr.ALERT_GAP) or len(self.sent) >= hr.ALERT_HOUR:
            return
        names = self.sources()
        got, self.waiting = [{**h, "name": names[h["source"]].name} for h in self.waiting if h["source"] in names], []
        if got:
            self.sent.append(now)
            self._send(hr.alert_text(got), now)

    def _send(self, message: str, now: int):
        """An alert in the log and on the pages, then to the app notifications (and the private Discord channels, when
        asked to): never by Notifier.send or the market's own delivery, which go to every channel."""
        ev = {"alert_id": None, "symbol": "NEWS", "ts": now, "price": None, "message": message}
        try:
            ev["id"] = self.m.store.add_event(ev)
        except sqlite3.Error as e:   # the database can't be written (a full disk): sent all the same
            log.warning("headline alert not saved: %s", e)
            ev["id"] = None
        log.info("ALERT %s", message)
        self.m.broadcast({"type": "alert", "event": {**ev, "kind": "headline"}})
        task = asyncio.get_running_loop().create_task(self._deliver(ev))
        self.sending.add(task)
        task.add_done_callback(self.sending.discard)

    async def _deliver(self, ev: dict):
        both = self.cfg["discord"]
        try:
            took, failed = await self.m.notifier.send_private("Headline alert", hr.safe_note(ev["message"]), discord=both)
            delivered = ",".join(dict.fromkeys(n.rsplit("-", 1)[0] for n in took))   # discord-2 is Discord
            note = hr.alert_note(took, failed, both)
            if ev["id"] is not None:
                self.m.store.set_event_delivered(ev["id"], delivered, note)
            self.m.broadcast({"type": "alert_sent", "id": ev["id"], "ts": ev["ts"], "delivered": delivered, "note": note})
        except Exception:   # noqa: BLE001  its own trouble only
            log.exception("a headline alert not delivered")

    # -- the loop --
    def save_state(self):
        if self.changed:
            self.m.store.set_setting(STATE, {k: v for k, v in self.state.items() if k in SOURCES or k in self.sources()})
            self.changed = False

    async def upkeep(self, now: int):
        """What each pass does beside the reads: old rows out (hourly), the sources' state written, the alerts."""
        self.alerts(now)
        try:
            if now >= self.next_prune or self.next_prune - now > HOUR:
                self.next_prune = now + HOUR
                await self.prune(now)
            self.save_state()
        except sqlite3.Error as e:   # a full disk: at the next pass
            log.warning("headlines: the database could not be written: %s", e)

    async def one_pass(self) -> int:
        """The sources due now, read (three at a time), then the pass's own work. The loop does the same without waiting
        for a slow source."""
        n, due = 0, self.due(now_ms())
        for i in range(0, len(due), AT_ONCE):
            n += sum(await asyncio.gather(*(self.read(s) for s in due[i:i + AT_ONCE])))
        await self.upkeep(now_ms())
        return n

    async def _read_task(self, sid: str):
        try:
            await self.read(sid)
        except Exception as e:   # noqa: BLE001  contained: this source again later, the others go on
            log.exception("headlines: reading %s failed", sid)
            if (src := self.sources().get(sid)) is not None:
                self._failed(src, now_ms(), Failed(f"Not read ({type(e).__name__})"))

    async def run(self):
        if not getattr(self.m.s, "symbols_online", True):   # CHART_SYMBOLS_ONLINE=0: nothing is read online
            return
        await stopping.pause(FIRST_S)
        tasks: set[asyncio.Task] = set()
        try:
            while True:
                wait = PASS_S
                try:
                    for sid in self.due(now_ms())[:AT_ONCE - len(tasks)]:
                        t = asyncio.create_task(self._read_task(sid))
                        tasks.add(t)
                        t.add_done_callback(tasks.discard)
                    await self.upkeep(now_ms())
                except Exception:   # noqa: BLE001  contained: the next pass in a minute
                    log.exception("headlines: a pass failed")
                    wait = 60
                await stopping.pause(wait)   # not after a stop a request swallowed (stopping.py)
        finally:
            for t in tasks:
                t.cancel()
            if tasks:
                await asyncio.wait(tasks, timeout=2)

    # -- for the page --
    def asked(self) -> list[hr.Source]:
        """The sources that are on and can be read."""
        return [s for s in self.sources().values() if s.on and (s.id != ALPACA or self.keys())]

    def idle(self) -> str:
        """Why nothing is read at all: "offline" (CHART_SYMBOLS_ONLINE=0), "off" (the trader's choice), or ""."""
        return "offline" if not getattr(self.m.s, "symbols_online", True) else "" if self.cfg["on"] and self.asked() else "off"

    async def answer(self, symbol: str, limit: int, start: int = 0, end: int | None = None, before: tuple[int, int] | None = None, **ask) -> dict:
        view = self.view(symbol, **ask)
        items, more = await asyncio.to_thread(listing, self.m.store.path, view, limit, start=start, end=end, before=before)
        read = [self.state.get(s.id, {}) for s in self.asked()]
        return {"items": items, "more": more, "topic": view.topic.key if view.topic else None, "days": self.cfg["keep_days"], "idle": self.idle(),
                "read_at": max((st.get("ok_at") or 0 for st in read), default=0) or None, "failing": sum(1 for st in read if st.get("fails")),
                "keys": self.keys() is not None,
                "sources": [{"id": s.id, "name": s.name, "official": s.official} for s in self.sources().values() if s.on]}

    async def settings(self, symbol: str = "") -> dict:
        topic, path = self.topic(symbol) if symbol else None, self.m.store.path
        n = await asyncio.to_thread(kept, path)
        chart = None
        if topic is not None:
            chart = {"topic": topic.key, "words": topic.words, "big": topic.big, "start_words": topic.start,
                     "day": await asyncio.to_thread(counts, path, View(self.cfg, topic), now_ms())}
        out, mine, idle = [], {f["id"]: f for f in self.cfg["feeds"]}, self.idle()
        for sid, s in self.sources().items():
            st = self.st(s)
            state = "error" if st.get("fails") else "part" if st.get("part") else "ok" if st.get("ok_at") else "wait"
            said = st.get("said") or "not read yet"
            if sid == ALPACA and self.keys() is None:
                state, said = "keys", f"Needs Alpaca's keys ({KEYS_AT})"
            elif idle:   # none is read: no "next try", and no green dot
                state, said = "off", "not being read"
            elif sid == ALPACA and st.get("code") in (401, 403) and self.keys() != self.refused_keys:
                state, said = "wait", "not read yet with these keys"
            if not s.on:
                state, said = "off", "off"
            out.append({"id": sid, "name": s.name, "on": s.on, "official": s.official, "mine": sid in mine, "every": s.every, "state": state,
                        "said": said, "kept": n.get(sid, 0), **({"url": s.url} if sid in mine else {})})
        cfg, n = {k: v for k, v in self.cfg.items() if k not in ("feeds", "last_feed")}, self.m.notifier
        return {"settings": cfg, "sources": out, "chart": chart, "online": bool(getattr(self.m.s, "symbols_online", True)),
                "goes": {"app": bool(n.push is not None and n.push.count()), "discord": len(n.private_discord())}}   # where an alert can go now


# ---- the routes ---------------------------------------------------------------------------------------------------------------
def install(app, M):
    from typing import Literal

    from fastapi import Body, HTTPException, Query

    def hls() -> Headlines:
        x = getattr(M(), "headlines", None)
        if x is None:
            raise HTTPException(404, "Headlines are not loaded")
        return x

    @app.get("/api/headlines")
    async def headlines(symbol: str = Query("", max_length=200), chart: bool = False, words: bool = False,
                        source: str = Query("", max_length=20), q: str = Query("", max_length=100),
                        marks: Literal["", "key", "chart"] = "", start: int = Query(0, ge=0, le=1 << 50),
                        end: int | None = Query(None, ge=0, le=1 << 50), before_t: int | None = Query(None, ge=0, le=1 << 50),
                        before_id: int = Query(0, ge=0, le=1 << 50), limit: int = Query(100, ge=1, le=500)):
        """The kept headlines, newest first. symbol: the chart's; chart: only those about it; words: only those with one
        of the trader's words; source: "official", or one's id; q: the search box; marks: those the chart marks; start,
        end: from and to then (ms), as it was known then; before_t, before_id: the page after this one."""
        return await hls().answer(symbol.strip().upper(), limit, start, end, None if before_t is None else (before_t, before_id),
                                  chart=chart, words=words, source=source, q=q, marks=marks)

    @app.get("/api/headlines/settings")
    async def headlines_settings(symbol: str = Query("", max_length=200)):
        return await hls().settings(symbol.strip().upper())

    @app.put("/api/headlines/settings")
    async def headlines_settings_put(body: dict = Body(...), symbol: str = Query("", max_length=200)):
        x = hls()
        try:
            x.put_settings(body)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return await x.settings(symbol.strip().upper())

    @app.post("/api/headlines/feeds")
    async def headlines_feed_add(body: dict = Body(...)):
        every = body.get("every", 15)
        try:
            return await hls().add_feed(body.get("url"), str(body.get("name") or ""), every if type(every) is int else 0)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/headlines/feeds/{fid}")
    async def headlines_feed_put(fid: str, body: dict = Body(...)):
        try:
            return hls().put_feed(fid, body)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError:
            raise HTTPException(404, "no such feed") from None

    @app.delete("/api/headlines/feeds/{fid}")
    async def headlines_feed_delete(fid: str):
        try:
            hls().remove_feed(fid)
        except KeyError:
            raise HTTPException(404, "no such feed") from None
        return {"ok": True}


# ---- the check command --------------------------------------------------------------------------------------------------------
async def check(settings, http=None) -> str:
    """Every source read once, those that are off too, and what was found, with no key, address or contact in it. A
    program of its own beside the server: the database is opened read-only and nothing is written (a write by another
    program restarts the server)."""
    from . import connections, watchlists
    from .config import load_instruments
    db = connect(settings.db_path, readonly=True)
    db.row_factory = sqlite3.Row
    try:
        saved = {k: json.loads(v) for k, v in db.execute("SELECT key, value FROM settings WHERE key IN (?, ?)", (SETTING, connections.SETTING))}
    finally:
        db.close()
    try:
        s = connections.build(settings, saved.get(connections.SETTING) or {})
    except ValueError:   # .env's own mistake, which the server says
        s = settings
    cfg, now = load_cfg(saved.get(SETTING)), now_ms()
    out = [f"Tatanka Charts headlines check · {datetime.fromtimestamp(now / 1000, CT):%Y-%m-%d %H:%M} CT"]
    sources = sources_of(cfg)
    w = max(len(x.name) for x in sources.values())
    own = http is None
    http = http or httpx.AsyncClient(timeout=15)
    reader = Reader(http, pool=False)

    async def one(src: hr.Source) -> list[str]:
        head = f"{src.name:<{w}}"
        try:
            if src.id == ALPACA:
                if not (s.alpaca_key_id and s.alpaca_secret):
                    return [f"  off   {head}  needs Alpaca's keys ({KEYS_AT})"]
                items, _ = await reader.alpaca(s, now - DAY)
                extra, more = "", ""
            else:
                r, got = await reader.feed(src, contact=cfg["contact"] if src.official else "", mine=not src.official)
                items, more = got["items"], f"  ({got['error']})" if got["error"] else ""
                extra = f"   ETag: {'yes' if r.headers.get('etag') else 'no'}   Last-Modified: {'yes' if r.headers.get('last-modified') else 'no'}"
        except Failed as e:
            return [f"  FAIL  {head}  {e.said}"]
        except hr.Bad as e:
            return [f"  FAIL  {head}  {e}"]
        except (*NO_ANSWER, ValueError) as e:
            return [f"  FAIL  {head}  no answer ({type(e).__name__})"]
        lines = [f"  OK    {head}  {len(items):>3} headlines   time of day: {'yes' if any(i['how'] == 'time' for i in items) else 'no'}{extra}{more}"]
        if items:
            it = max(items, key=lambda i: i["given"] or 0)
            at = "not read as a time" if it["given"] is None else (f"read as {datetime.fromtimestamp(it['given'] / 1000, CT):%a %b %d %H:%M} CT"
                                                                  + (" (only its date)" if it["how"] == "day" else ""))
            lines.append(f"        newest: \"{it['when']}\" {at}  {it['title'][:70]}")
        return lines
    try:
        for src in sources.values():   # one after another: this is no hurry
            out += await one(src)
    finally:
        if own:
            await http.aclose()
    try:
        inst = load_instruments(s.config_dir)
        view = View(cfg, None)
        day = [r for r in rows(s.db_path, start=now - DAY) if view.takes(r)]

        def about(sym):
            topic = hr.make_topic(sym, cfg["charts"], inst, watchlists.ONLY_FUTURES)
            why = [topic.about(r["title"], json.loads(r["tags"]), view.srcs(r), big=True) for r in day]
            n = sum(1 for x in why if x)
            return f"{sym} {n:,}" + (f" ({sum(1 for x in why if x and x != 'big'):,} without its biggest companies)" if topic.members else "")
        out.append(f"Kept in the last 24 hours: {len(day):,}. About " + ", ".join(about(x) for x in ("ES", "NQ", "CL", "GC")) + ".")
    except sqlite3.Error:
        out.append("Kept: none yet (the server has not made its headlines table).")
    return "\n".join(out)


def main(argv=None) -> int:
    from .config import load_settings
    ap = argparse.ArgumentParser(prog="python -m chartsrv.headlines", description="Reads every headline source once and prints what "
                                 "it found. Nothing is written; no key, address or contact is printed.")
    ap.add_argument("what", choices=["check"])
    ap.parse_args(argv)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # its INFO lines print addresses
    s = load_settings()
    if not s.db_path.exists():
        print(f"no database at {s.db_path}: is the server set up here?")
        return 2
    print(asyncio.run(check(s)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
