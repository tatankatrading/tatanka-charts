"""The rules of the Headlines view (headlines.py does the reading and storing): clean text and links out of what a feed
sends, its times, the RSS and Atom reader, the trader's words, which headlines are about a chart, and an alert's text.
Nothing here opens a file or a connection.

Everything a feed sends is untrusted. Titles come out as plain text (the page sets them with textContent only), links
are http or https or none, and a feed can neither make the reader load anything nor make it work for long."""
import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_tz
from html.entities import name2codepoint
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit
from xml.parsers import expat
from zoneinfo import ZoneInfo

from . import ibkr_rule
from . import watchlists as wl
from .feeds.alpaca import ts_ms
from .sessions import CT

TITLE_MAX, URL_MAX, GUID_MAX, SUMMARY_MAX, NAME_MAX = 300, 2000, 500, 300, 80
ITEMS_MAX, TEXT_MAX, DEPTH_MAX = 200, 20_000, 40   # of a feed: headlines read, characters an element, nesting
MIN, HOUR, DAY = 60_000, 3_600_000, 86_400_000
NY = "America/New_York"


# ---- text and links ---------------------------------------------------------------------------------------------------
TAG = re.compile(r"</?[A-Za-z][^<>]{0,300}>")
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")   # control characters and line separators
# zero-width and text-direction characters (they can hide or reverse what a title says), and halves of a pair
HIDDEN = re.compile("[\u200b\u200e\u200f\u2060\ufeff\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def clean_text(s, most: int = TITLE_MAX) -> str:
    """A feed's text as one plain line of at most `most` characters: its HTML undone (twice: many feeds escape it
    twice), tags out, nothing in it that hides or turns the text round."""
    s = html.unescape(str(s or "")[:TEXT_MAX])
    s = html.unescape(TAG.sub(" ", s))
    s = HIDDEN.sub("", CONTROL.sub(" ", unicodedata.normalize("NFC", s)))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= most else s[:most - 1].rstrip() + "…"


def clean_url(u, base: str = "") -> str:
    """The address as an http or https one ("" when it is none): a relative one joined to the feed's own. None with a
    user name in it (https://www.federalreserve.gov@evil.example)."""
    u = str(u or "").strip()
    if not u or len(u) > URL_MAX or any(ord(c) < 33 or c in "\x7f\\" for c in u) or HIDDEN.search(u):
        return ""
    try:
        full = urljoin(base, u)
        p = urlsplit(full)
        p.port   # (a port that is no number raises here)
    except ValueError:
        return ""
    if p.scheme.lower() not in ("http", "https") or not p.hostname or p.username is not None or p.password is not None:
        return ""
    return full if len(full) <= URL_MAX else ""


def host_of(url: str) -> str:
    """A link's site, as the page shows it: benzinga.com."""
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")[:80]
    except ValueError:
        return ""


DROP = re.compile(r"^(utm_[a-z]+|fbclid|gclid|mc_cid|mc_eid|cmpid|ref|ref_src|src)$", re.I)   # where a click came from


def url_key(u: str) -> str:
    """What makes two links the same story: no scheme, www., tracking, order of the query or fragment."""
    if not u:
        return ""
    p = urlsplit(u)
    host = (p.hostname or "").removeprefix("www.")
    port = "" if p.port in (None, 80, 443) else f":{p.port}"
    q = urlencode(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not DROP.match(k)))
    return host + port + p.path.rstrip("/") + (f"?{q}" if q else "")


def title_key(t: str) -> str:
    """A title's letters and digits, to find the same one at another source; "" for a short one ("Oil rises 2%" is
    written every day)."""
    k = re.sub(r"[^0-9a-z]+", " ", unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()).strip()
    return k if len(k) >= 25 else ""


# ---- times --------------------------------------------------------------------------------------------------------------
ISO = re.compile(r"^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:[.,]\d+)?)?)?$", re.I)
# the zone at a date's end: an offset after the time of day, however written (-0500, -05:00, GMT-5, +0000 UTC,
# -0500 (Eastern Standard Time)), or a name alone
OFFSET = re.compile(r"(\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:\s*[ap]\.?m\.?)?)\s*(?:GMT|UTC?)?\s*([+-])(\d\d?)(?::?(\d\d))?"
                    r"(?:\s*(\([^()]*\)|[A-Za-z]{1,5}))?$", re.I)
ZONE_NAME = re.compile(r"\s*(?<![A-Za-z])\(?([A-Za-z]{1,5})\)?$")
EASTERN = {"ET", "EST", "EDT"}   # New York's own clock on that date: feeds write EST in July too
ZONES = {"Z": 0, "UT": 0, "UTC": 0, "GMT": 0, "AST": -4, "ADT": -3, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7}
AMPM = re.compile(r"\b(\d{1,2}):(\d\d)(?::(\d\d))?\s*([ap])\.?m\.?$", re.I)
ONLY_DATE = re.compile(r"^(?:[A-Za-z]{3,9},?\s+)?(\d{1,2}\s+[A-Za-z]{3}[a-z]*\s+\d{4}|[A-Za-z]{3}[a-z]*\s+\d{1,2},\s+\d{4})$")


def parse_when(s, zone: str) -> tuple[int | None, str]:
    """A feed's date text as (epoch ms, "time"), (that date's noon, "day") when it gives no time of day (or exactly
    midnight, which stands for none), or (None, ""). zone: the feed's, for a time written without one."""
    s, off = str(s or "").strip()[:80], None
    try:
        if m := OFFSET.search(s):   # the zone first, for every way a date is written; what is left is a date and a time
            off = timezone((1 if m[2] == "+" else -1) * timedelta(hours=int(m[3]), minutes=int(m[4] or 0)))
            s, zone = s[:m.end(1)], NY if (m[5] or "").strip("( )").upper() in EASTERN else zone
        elif not AMPM.search(s) and (m := ZONE_NAME.search(s)):
            s, name = s[:m.start()], m[1].upper()
            if name in EASTERN:
                zone = NY
            elif name in ZONES:
                off = timezone(timedelta(hours=ZONES[name]))   # (any other name is as good as none: the feed's zone)
        if m := AMPM.search(s):   # Python reads 02:00 PM as 02:00
            h = int(m[1]) % 12 + (12 if m[4] in "pP" else 0)
            s = f"{s[:m.start()]}{h:02}:{m[2]}:{m[3] or '00'}"
        if not s:
            return None, ""
        tz = ZoneInfo(zone)

        def at(y, mo, d, h=12, mi=0, se=0, off=tz):
            return int(datetime(y, mo, d, h, mi, se, tzinfo=off).timestamp() * 1000)
        if m := ISO.match(s):
            y, mo, d, h, mi, se = m.groups()
            if h is None or (h, mi, se or "00") == ("00", "00", "00"):
                return at(int(y), int(mo), int(d)), "day"
            return at(int(y), int(mo), int(d), int(h), int(mi), int(se or 0), off or tz), "time"
        d = ONLY_DATE.match(s)
        t = parsedate_tz(f"{d.group(1)} 00:00:00" if d else s)
        if not t:
            return None, ""
        if t[3:6] == (0, 0, 0):
            return at(*t[:3]), "day"
        if off is None and (t[9] or re.search(r"\b(?:GMT|UTC?)\b", s)):   # a zone in the middle: Wed Dec 09 14:00:00 UTC 2026
            off = timezone(timedelta(seconds=t[9] or 0))
        return at(*t[:6], off or tz), "time"
    except (ValueError, OverflowError, TypeError):
        return None, ""


GRACE = 3 * MIN


def shown_time(given: int | None, how: str, seen: int, prev_ok: int | None, every: int) -> tuple[int, str]:
    """When a headline came out, as kept with it: (t, how). `how` is "time" (the source's own, never later than when it
    was seen), "seen" (none given: when it was first seen here, by a feed read not long before) or "day" (only its date
    is known). prev_ok: the feed's last good read before this one; every: how often it is read (ms)."""
    if how == "time":
        return min(given, seen), "time"
    fresh = prev_ok is not None and seen - prev_ok <= 2 * every + GRACE
    if how == "day":
        return (seen, "seen") if fresh and abs(seen - given) <= 12 * HOUR else (min(given, seen), "day")
    return seen, "seen" if fresh else "day"


# ---- the feed reader ------------------------------------------------------------------------------------------------------
ATOM = "http://www.w3.org/2005/Atom"
ROOTS = {"rss": "rss", "feed": "atom", "RDF": "rdf"}
DATES = {"rss": ("pubDate", "date", "published", "updated"), "rdf": ("pubDate", "date", "published", "updated"),
         "atom": ("published", "issued", "updated", "modified")}   # the first of these an item has


class Bad(ValueError):
    """What was read is not a feed this reads; its text says why, for the trader."""


class _Done(Exception):
    pass


class _Reader:
    """One pass of a feed through expat: the feed's title and its items, only an item's own children looked at, in the
    item's own namespace (never a media:title, or a picture's link). No entity of its own, no outside file, bounded in
    depth, items and text."""

    def __init__(self):
        self.kind, self.title, self.items, self.error = "", "", [], ""
        self.path: list[str] = []
        self.item, self.depth, self.ns = None, 0, ""   # the item being read, how deep it is, its namespace
        self.text: list[str] | None = None
        self.room = 0

    def start(self, n, a):
        ns, _, name = n.rpartition(" ")
        if not self.path:
            if name not in ROOTS:
                raise Bad("That address is a web page, not a feed" if name.lower() == "html" else f"not a feed (<{name[:40]}>)")
            self.kind = ROOTS[name]
        self.path.append(name)
        if len(self.path) > DEPTH_MAX:
            raise Bad("nested too deep")
        if name in ("item", "entry") and self.item is None:
            self.item = {"title": "", "link": "", "guid": "", "summary": "", "dates": {}, "perma": False}
            self.depth, self.ns = len(self.path), ns
        it = self.item
        if it is not None and len(self.path) > self.depth + 1:   # inside a child (an Atom title written as XHTML): its
            self.chars(" ")                                      # text goes on
            return
        if it is not None and len(self.path) == self.depth + 1:
            if name == "link" and (ns == ATOM or self.kind == "atom"):
                if a.get("rel", "alternate") == "alternate" and not it["link"]:   # never the feed's own (rel="self")
                    it["link"] = a.get("href", "").strip()
            elif name == "guid" and ns == self.ns:
                it["perma"] = a.get("isPermaLink", "true").lower() != "false"
        self.text, self.room = [], TEXT_MAX

    def chars(self, s):
        if self.text is not None and self.room > 0:
            self.text.append(s[:self.room])
            self.room -= len(s)

    def end(self, n):
        ns, _, name = n.rpartition(" ")
        it, at = self.item, len(self.path)
        self.path.pop()
        if it is not None and at > self.depth + 1:
            return
        s = "".join(self.text) if self.text is not None else ""
        self.text = None
        if it is None:
            if name == "title" and at <= 3 and not self.title:
                self.title = clean_text(s, NAME_MAX)
        elif at == self.depth + 1:
            if name in ("pubDate", "published", "updated", "date", "issued", "modified"):   # (dc:date is another's)
                it["dates"].setdefault(name, s.strip()[:80])
            elif ns != self.ns:
                pass
            elif name == "title" and not it["title"]:
                it["title"] = s
            elif name == "link" and self.kind != "atom" and not it["link"]:
                it["link"] = s.strip()
            elif name in ("guid", "id"):
                it["guid"] = s.strip()
            elif name in ("description", "summary") and not it["summary"]:
                it["summary"] = s
        else:
            self.item = None
            self.items.append(it)
            if len(self.items) >= ITEMS_MAX:
                raise _Done

    def doctype(self, name, sysid, pubid, internal):
        if internal:   # where a feed would declare entities: a few lines that unpack to gigabytes, or a file of this PC
            raise Bad("its document type declares its own entities")

    def entity(self, *a):
        raise Bad("its document type declares its own entities")

    def read(self, data: bytes) -> "_Reader":
        p = expat.ParserCreate(namespace_separator=" ")
        p.buffer_text = True
        p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = self.start, self.end, self.chars
        p.StartDoctypeDeclHandler, p.EntityDeclHandler = self.doctype, self.entity
        try:
            p.Parse(data, True)
        except _Done:
            pass
        except (expat.ExpatError, ValueError, LookupError) as e:   # ValueError, LookupError: an encoding Python hasn't
            if isinstance(e, Bad):
                raise
            if not self.kind:
                raise Bad("not a feed (no XML)") from None
            self.error = f"cut off or broken at line {getattr(e, 'lineno', 1)}"
        return self


HTML_MARK = re.compile(rb"<!doctype html|<html", re.I)
FEED_MARK = re.compile(rb"<(?:rss|feed|[A-Za-z]*:?RDF)[\s>]")
NAMED = re.compile(rb"&([A-Za-z][A-Za-z0-9]{1,30});")
BARE = re.compile(rb"&(?!#\d{1,7};|#x[0-9A-Fa-f]{1,6};|[A-Za-z][A-Za-z0-9]{1,30};)")
NUMBER = re.compile(rb"&#(?:x([0-9A-Fa-f]{1,6})|(\d{1,7}));")
ENCODING = re.compile(rb"""^<\?xml[^>]{0,200}?encoding\s*=\s*["']([\w.:-]+)""")
NOT_XML = bytes(c for c in range(32) if c not in b"\t\n\r")   # control characters XML does not allow
NOT_UTF8 = re.compile("[\udc80-\udcff]+")   # (bytes that are not UTF-8, as Python's surrogateescape reads them)


def repair(b: bytes) -> bytes:
    """What most broken feeds are broken by, put right: HTML's named characters (&nbsp;) as numbers, a bare & as &amp;,
    control characters out, and in a UTF-8 feed the bytes that are not UTF-8 read as Windows' (a quote pasted from Word)."""
    def one(m):
        n = m.group(1).decode()
        if n in ("amp", "lt", "gt", "quot", "apos"):
            return m.group(0)
        return b"&#%d;" % name2codepoint[n] if n in name2codepoint else b"&amp;" + m.group(1) + b";"

    def number(m):
        n = int(m[1], 16) if m[1] else int(m[2])
        return m[0] if n in (9, 10, 13) or 32 <= n < 0xD800 or 0xE000 <= n < 0xFFFE or 0x10000 <= n < 0x110000 else b" "
    if b[:2] not in (b"\xff\xfe", b"\xfe\xff"):   # (not UTF-16, where they are halves of characters)
        b, said = b.translate(None, NOT_XML), ENCODING.match(b)
        if said is None or said[1].lower() in (b"utf-8", b"utf8"):
            b = NOT_UTF8.sub(lambda m: m[0].encode("utf-8", "surrogateescape").decode("cp1252", "replace"), b.decode("utf-8", "surrogateescape")).encode()
    return BARE.sub(b"&amp;", NUMBER.sub(number, NAMED.sub(one, b)))


def read_feed(body: bytes) -> _Reader:
    """A feed's items (its _Reader). One that breaks off keeps the items before the break, or is read once more
    repaired, whichever gives more (or all of it). Bad: it is no feed."""
    head = body[:2000]
    page, feed = HTML_MARK.search(head), FEED_MARK.search(head)
    if page and not (feed and feed.start() < page.start()):   # (a feed may quote a page in its first item)
        raise Bad("That address is a web page, not a feed")
    data = body if body[:2] in (b"\xff\xfe", b"\xfe\xff") else body.lstrip(b"\xef\xbb\xbf \t\r\n")   # UTF-16's mark stays
    first = _Reader().read(data)
    if first.error:
        try:
            again = _Reader().read(repair(data))
        except Bad:
            return first
        if len(again.items) + (not again.error) > len(first.items):
            return again
    return first


def item_guid(guid: str, url: str, title: str, twice: bool = False) -> str:
    """What a source calls an item: its guid, or its link and title when it has none (or gives two items one)."""
    g = HIDDEN.sub("", CONTROL.sub(" ", guid)).strip()
    if not g or twice:
        g = f"{url_key(url)}|{title}"
    return g if len(g) <= GUID_MAX else hashlib.sha1(g.encode()).hexdigest()


def feed_items(body: bytes, zone: str, base: str) -> dict:
    """A feed's body as {title, items, error}: each item {guid, title, url, summary, tags, given, how, when} (when: its
    own date text), as clean as the table keeps them. A top-level function of plain values: a worker process runs it for
    a big feed. Bad: it is no feed."""
    r = read_feed(body)
    out, count = [], {}
    for it in r.items:
        if it["guid"]:
            count[it["guid"]] = count.get(it["guid"], 0) + 1
    for it in r.items:
        summary = clean_text(it["summary"], SUMMARY_MAX)
        title = clean_text(it["title"]) or clean_text(it["summary"], 120)
        if not title:
            continue
        guid = it["guid"]
        url = clean_url(it["link"], base) or (clean_url(guid) if it["perma"] and guid.lower().startswith("http") else "")
        given, how, when = None, "", ""
        for k in DATES[r.kind]:
            if k in it["dates"]:
                when = when or it["dates"][k]
                given, how = parse_when(it["dates"][k], zone)
                if given is not None:
                    when = it["dates"][k]
                    break
        out.append({"guid": item_guid(guid, url, title, count.get(guid, 0) > 1), "title": title, "url": url,
                    "summary": "" if summary == title else summary, "tags": [], "given": given, "how": how, "when": when})
    err = f"{r.error}: {len(out)} headline{'' if len(out) == 1 else 's'} read" if r.error else ""
    return {"title": r.title, "items": out, "error": err}


def alpaca_items(doc) -> list[dict]:
    """Alpaca's news articles as feed_items' items, each with `updated` (ms) too."""
    out = []
    for a in (doc.get("news") if isinstance(doc, dict) else None) or []:
        if not isinstance(a, dict) or a.get("id") is None:
            continue
        summary = clean_text(a.get("summary"), SUMMARY_MAX)
        title = clean_text(a.get("headline")) or clean_text(a.get("summary"), 120)
        t = ts_ms(a.get("created_at"))
        if not title or t is None:
            continue
        out.append({"guid": item_guid(str(a["id"]), "", title), "title": title, "url": clean_url(a.get("url")),
                    "summary": "" if summary == title else summary, "tags": clean_tags(a.get("symbols")), "given": t, "how": "time",
                    "when": str(a["created_at"])[:80], "updated": ts_ms(a.get("updated_at")) or t})
    return out


TICKER = re.compile(r"^[A-Z][A-Z0-9.\-/]{0,11}$")


def clean_tags(v) -> list[str]:
    """The tickers a source tags a headline with: at most 30, each once."""
    return list(dict.fromkeys(t for t in v if isinstance(t, str) and TICKER.match(t)))[:30] if isinstance(v, list) else []


# ---- words ----------------------------------------------------------------------------------------------------------------
CAPS = re.compile(r"[A-Z]{2,3}")   # a word that counts only in capitals: US, AI, IT, CPI
DOTTED = re.compile(r"[A-Za-z](?:\.[A-Za-z]){1,2}\.?")   # U.S., as US
NORM = re.compile(r"[^0-9a-z]+")
# curly quotes as the keyboard's, for matching only: each one character for one, so what is found is where it was
QUOTES = {**dict.fromkeys(map(ord, "\u2018\u2019\u201b\u02bc"), "'"), **dict.fromkeys(map(ord, "\u201c\u201d\u201e"), '"')}


def plain(s: str) -> str:
    return s if s.isascii() else s.translate(QUOTES)


def _pattern(term: str) -> re.Pattern:
    """One word or phrase as a pattern for a plain() title: whole words, any run of spaces and hyphens between them, an
    ending s, es or 's allowed, any ending at all after a *."""
    any_end = term.endswith("*")
    words = re.findall(r"[^\s\-]+", term.removesuffix("*"))
    body = r"[\s\-\u2010-\u2015]+".join(re.escape(w) for w in words)
    caps = len(words) == 1 and not any_end and CAPS.fullmatch(words[0])
    if caps:
        body = r"\.?".join(words[0]) + r"\.?"   # US finds U.S. too
    tail = r"\w*" if any_end else r"(?:es|s|'s)?"
    return re.compile(rf"(?<![0-9A-Za-z]){body}{tail}(?![0-9A-Za-z])", 0 if caps else re.I)


def _parts(term: str) -> list[str]:
    parts = [p.strip() for p in plain(term).split(" + ")]
    return [p.replace(".", "").upper() if DOTTED.fullmatch(p) else p for p in parts if p]


def hits(title: str, term: str) -> list[tuple[int, int]]:
    """Where a term is in a title ([] when it is not; every part of "a + b" must be there)."""
    out, title = [], plain(title)
    for p in _parts(term):
        got = [m.span() for m in _pattern(p).finditer(title)]
        if not got:
            return []
        out += got
    return sorted(set(out))


class Words:
    """A list of terms, and which of them are in a title. A plain look at the title's words comes first, the patterns
    only on a title that passes it: 20,000 titles against 44 terms take about 0.1 s."""

    def __init__(self, terms):
        self.terms = []
        for t in terms:
            need = []
            for p in _parts(t):
                n = NORM.sub(" ", p.lower()).strip()
                need.append([" " + n] + ([" " + " ".join(n)] if CAPS.fullmatch(p) else []))   # "us", and "u s" for U.S.
            self.terms.append((t, need, [_pattern(p) for p in _parts(t)]))
        first = sorted({re.escape(a[1:]) for _, need, _ in self.terms for a in need[0]})
        self.first = re.compile(" (?:" + "|".join(first) + ")") if first else None

    def _look(self, title: str):
        """The terms that may be in the title, each with its patterns."""
        if self.first is not None and self.first.search(h := " " + NORM.sub(" ", title.lower()) + " "):
            for t, need, pats in self.terms:
                if all(any(a in h for a in alts) for alts in need):
                    yield t, pats

    def any(self, title: str) -> str:
        """The first term of the list that is in the title, or ""."""
        title = plain(title)
        return next((t for t, pats in self._look(title) if all(p.search(title) for p in pats)), "")

    def spans(self, title: str) -> list[tuple[int, int]]:
        """Where the list's terms are in the title: hits() of each."""
        out, title = [], plain(title)
        for _, pats in self._look(title):
            got = [[m.span() for m in p.finditer(title)] for p in pats]
            if all(got):
                out += [s for g in got for s in g]
        return out


def clean_terms(v, most: int = 50) -> list[str]:
    """A list of words or phrases as typed, each once whatever its capitals (a comma parts two); ValueError with what is
    wrong."""
    if not isinstance(v, list) or not all(isinstance(t, str) for t in v):
        raise ValueError("words: a list of words or phrases")
    out, seen = [], set()
    for t in (x for t in v for x in t.split(",")):
        t = re.sub(r"\s+", " ", HIDDEN.sub("", CONTROL.sub(" ", t))).strip()
        t = re.sub(r"\s\*$", "*", t)
        if not t:
            continue
        if not 2 <= len(t) <= 40:
            raise ValueError(f"“{t[:40]}”: 2 to 40 characters")
        if "<" in t or ">" in t:
            raise ValueError(f"“{t}”: no < or >")
        if "*" in t[:-1] or t == "*":
            raise ValueError(f"“{t}”: a * only at the end")
        letters = [len(re.findall(r"[0-9A-Za-z]", p)) for p in t.split(" + ")]
        if min(letters) < 1 or max(letters) < 2:   # (S&P, U.S. and P&G have two)
            raise ValueError(f"“{t}”: use a word of 2 letters or more")
        if (k := plain(t).lower()) not in seen:
            seen.add(k)
            out.append(t)
    if len(out) > most:
        raise ValueError(f"{most} words at most")
    return out


SEARCH = re.compile(r'(-?)(?:"([^"]*)(?:"|$)|(\S+))')   # (a phrase still being typed has no closing quote yet)


def search_parts(q: str) -> list[tuple[bool, str]]:
    """What is typed in the search box: (leave out, text) of each part. fed cut: both; "rate cut": the phrase."""
    out = [(bool(neg), re.sub(r"\s+", " ", phrase or word)) for neg, phrase, word in SEARCH.findall(plain(str(q or "").lower()))]
    return [(neg, w) for neg, w in out if w.strip() and w != "-"]


def search_ok(parts: list[tuple[bool, str]], title: str, source: str, tags) -> bool:
    text = plain(f"{title} {source} {' '.join(tags)}".lower())
    return all((w in text) != neg for neg, w in parts)


def marked(title: str, words: Words, search=()) -> list[list[int]]:
    """The spans of the trader's words and of the searched ones in a title, for the page to mark: in order, joined
    where they overlap, counted in UTF-16 units as JavaScript counts."""
    spans = words.spans(title)
    spans += [m.span() for neg, w in search if not neg for m in re.finditer(re.escape(w), plain(title), re.I)]
    out: list[list[int]] = []
    for a, b in sorted(spans):
        if out and a < out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return utf16(title, out)


def utf16(title: str, spans) -> list[list[int]]:
    if title.isascii():
        return [[a, b] for a, b in spans]

    def n(i):
        return len(title[:i].encode("utf-16-le")) // 2
    return [[n(a), n(b)] for a, b in spans]


# ---- the sources ------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    id: str
    name: str
    url: str
    every: int            # minutes between reads
    on: bool              # at the start
    official: bool = True
    zone: str = NY        # of a time its feed writes without one


ALPACA = "alpaca"
SOURCES = {s.id: s for s in (
    Source(ALPACA, "Alpaca (Benzinga)", "https://data.alpaca.markets/v1beta1/news", 1, True, official=False, zone="UTC"),
    Source("fed_press", "Fed press releases", "https://www.federalreserve.gov/feeds/press_all.xml", 5, True),
    Source("fed_speeches", "Fed speeches", "https://www.federalreserve.gov/feeds/speeches_and_testimony.xml", 15, True),
    Source("bls", "BLS latest numbers", "https://www.bls.gov/feed/bls_latest.rss", 5, True),
    Source("bea", "BEA releases", "https://apps.bea.gov/rss/rss.xml", 5, True),
    Source("eia_press", "EIA press releases", "https://www.eia.gov/rss/press_rss.xml", 30, True),
    Source("eia_today", "EIA Today in Energy", "https://www.eia.gov/rss/todayinenergy.xml", 60, False),
    Source("ust_auctions", "Treasury auction results", "https://www.treasurydirect.gov/TA_WS/securities/auctioned/rss", 15, False),
    Source("sec_press", "SEC press releases", "https://www.sec.gov/news/pressreleases.rss", 30, False))}
OFFICIAL = {s.id for s in SOURCES.values() if s.official}
RELEASE_IDS = ("fed_press", "bls", "bea")   # read every minute for RELEASE_MIN minutes from a big US release's time
RELEASE_MIN = 10


# ---- "about this chart" -------------------------------------------------------------------------------------------------
_MACRO = ("Fed", "FOMC", "CPI", "PCE", "PPI", "GDP", "inflation", "payrolls", "jobs report", "jobless claims", "unemployment",
          "rate cut", "rate hike", "interest rate", "Treasury yield", "tariff", "recession", "government shutdown", "debt ceiling")
_STOCKS = (*_MACRO, "stock market", "stock futures", "Wall Street", "VIX")
_OIL = ("oil", "crude", "WTI", "Brent", "OPEC", "petroleum", "refinery", "refineries", "Strait of Hormuz")
_FED, _EIA = ("fed_press", "fed_speeches", "bls", "bea"), ("eia_press", "eia_today")
_DOLLAR = ("Fed", "FOMC", "CPI", "dollar index")

# The indexes' biggest companies (ticker: names in a title). Kept by hand, as of December 2026: a list to find news by,
# not a statement of today's weights. V has no name here: "visa" is a word.
BIG = {"NVDA": ("Nvidia",), "AAPL": ("Apple",), "MSFT": ("Microsoft",), "AMZN": ("Amazon",), "GOOGL": ("Alphabet", "Google"),
       "GOOG": ("Alphabet", "Google"), "META": ("Meta Platforms",), "AVGO": ("Broadcom",), "TSLA": ("Tesla",),
       "BRK.B": ("Berkshire Hathaway",), "JPM": ("JPMorgan",), "LLY": ("Eli Lilly",), "V": (), "MA": ("Mastercard",),
       "WMT": ("Walmart",), "XOM": ("Exxon",), "UNH": ("UnitedHealth",), "ORCL": ("Oracle",), "COST": ("Costco",),
       "NFLX": ("Netflix",), "AMD": ("AMD",), "PLTR": ("Palantir",)}
_ES_BIG = tuple(k for k in BIG if k not in ("AMD", "PLTR"))
_NQ_BIG = tuple(k for k in BIG if k not in ("BRK.B", "JPM", "LLY", "V", "MA", "XOM", "UNH", "ORCL"))

RATES = "Rates"
# topic: (words, its own tags, official sources, big companies)
TOPICS = {
    "ES": ((*_STOCKS, "S&P 500", "S&P futures"), ("SPY", "VOO", "IVV", "SPX"), _FED, _ES_BIG),
    # (never "Nasdaq" alone: it is in every "(NASDAQ:XYZ)")
    "NQ": ((*_STOCKS, "Nasdaq 100", "Nasdaq futures", "Nasdaq composite"), ("QQQ", "QQQM", "NDX"), _FED, _NQ_BIG),
    "YM": ((*_STOCKS, "Dow Jones"), ("DIA",), _FED, ()),
    "RTY": ((*_STOCKS, "Russell 2000", "small-cap"), ("IWM",), _FED, ()),
    "EMD": ((*_STOCKS, "S&P MidCap"), ("MDY",), _FED, ()),
    "NKD": ((*_STOCKS, "Nikkei", "Bank of Japan"), ("EWJ",), _FED, ()),
    "CL": (_OIL, ("USO", "BNO"), _EIA, ()),
    "RB": ((*_OIL, "gasoline"), ("USO", "BNO"), _EIA, ()),
    "HO": ((*_OIL, "diesel", "heating oil"), ("USO", "BNO"), _EIA, ()),
    "NG": (("natural gas", "LNG", "Henry Hub"), ("UNG",), _EIA, ()),
    "GC": (("gold", "bullion", "precious metal", "Fed", "FOMC", "CPI", "PCE", "rate cut", "rate hike", "Treasury yield",
            "dollar index"), ("GLD", "IAU"), _FED, ()),
    "SI": (("silver", "precious metal"), ("SLV",), _FED, ()),
    "HG": (("copper",), ("CPER",), _FED, ()),
    "PL": (("platinum", "precious metal"), ("PPLT",), _FED, ()),
    "PA": (("palladium", "precious metal"), ("PALL",), _FED, ()),
    RATES: ((*_MACRO, "Treasury", "Treasuries", "bond yield"), ("TLT", "IEF", "SHY"), (*_FED, "ust_auctions"), ()),
    "6E": ((*_DOLLAR, "euro", "ECB"), ("FXE",), _FED, ()),
    "6B": ((*_DOLLAR, "sterling", "Bank of England"), ("FXB",), _FED, ()),
    "6J": ((*_DOLLAR, "yen", "Bank of Japan", "BOJ"), ("FXY",), _FED, ()),
    "6A": ((*_DOLLAR, "Australian dollar", "RBA"), ("FXA",), _FED, ()),
    "6C": ((*_DOLLAR, "Canadian dollar", "Bank of Canada"), ("FXC",), _FED, ()),
    "6S": ((*_DOLLAR, "Swiss franc", "SNB"), ("FXF",), _FED, ()),
    "6N": ((*_DOLLAR, "New Zealand dollar", "RBNZ"), (), _FED, ()),
    "6M": ((*_DOLLAR, "Mexican peso", "Banxico"), (), _FED, ()),
    "DX": (_DOLLAR, ("UUP",), _FED, ()),
    "BTC": (("Bitcoin",), ("BTCUSD", "IBIT"), (), ()),
    "ETH": (("Ethereum", "Ether"), ("ETHUSD",), (), ()),
}
# a future's root: the topic it has (a micro its full-size one's)
_ROOTS = {**{k: k for k in TOPICS if k != RATES}, **dict.fromkeys(("ZT", "ZF", "ZN", "TN", "ZB", "UB", "SR3", "ZQ"), RATES),
          "MES": "ES", "MNQ": "NQ", "M2K": "RTY", "MYM": "YM", "MCL": "CL", "QM": "CL", "BZ": "CL", "QG": "NG", "MGC": "GC",
          "SIL": "SI", "MHG": "HG", "M6E": "6E", "MBT": "BTC", "MET": "ETH", "VX": "ES"}
# any other symbol: an index, or the fund that follows one
_OTHERS = {"SPX": "ES", "SPY": "ES", "VIX": "ES", "NDX": "NQ", "QQQ": "NQ", "DJI": "YM", "DIA": "YM", "RUT": "RTY", "IWM": "RTY",
           "BTCUSD": "BTC", "BTCUSDT": "BTC", "BTCUSDC": "BTC", "ETHUSD": "ETH", "ETHUSDT": "ETH", "ETHUSDC": "ETH"}


def topic_of(part: str, live=(), only=(), stock=lambda k: False) -> str | None:
    """The topic of one plain symbol, None when it has none (a grain, a currency pair). live: the chart futures running
    here, whose bare root is the future, as `only`'s (the roots no stock has for a ticker) is; stock: whether a key is a
    U.S. stock's or ETF's. A stock's topic is its ticker, "$SI" for one a future has too."""
    root = wl.future_root(part) or (part if part in live or part in only else None)
    if root is not None:
        return _ROOTS.get(root)
    if part.startswith("FRED:"):
        return RATES
    if part.startswith("EIA:"):
        return "NG" if part.startswith("EIA:NG.") else "CL"
    if part in _OTHERS:
        return _OTHERS[part]
    if stock(part):
        return f"${part}" if part in TOPICS else part
    return None


class Topic:
    """What makes a headline be about a chart, compiled once and used for many. charts: the trader's own words and
    choice of big companies for the topics changed ({topic: {words, big}})."""

    def __init__(self, names: list[str], charts: dict | None = None):
        charts = charts or {}
        self.key = " + ".join(names)
        words, tags, sources, members, stocks = [], set(), set(), set(), []
        for n in names:
            if n in TOPICS:
                w, g, s, b = TOPICS[n]
            else:
                sym = n.removeprefix("$")
                w, g, s, b = BIG.get(sym, ()), (sym,), (), ()
                stocks.append(re.escape(sym))
            words += (charts.get(n) or {}).get("words") or w if len(names) > 1 else w   # a formula's: its parts' as set
            tags.update(g)
            sources.update(s)
            members.update(b)
        mine = charts.get(self.key) or {}
        self.start = list(dict.fromkeys(words))
        self.words = list(mine.get("words") or self.start)
        self.tags, self.sources, self.members = frozenset(tags), frozenset(sources), frozenset(members)
        self.big = bool(mine.get("big", True)) if members else None   # None: it has none, so nothing to choose
        self._words = Words(self.words)
        self._names = Words(dict.fromkeys(n for m in BIG if m in members for n in BIG[m]))
        # a stock's ticker as titles write it: (AAPL), (NASDAQ:AAPL), $AAPL
        self._ticker = re.compile(rf"[(:](?:{'|'.join(stocks)})\)|\$(?:{'|'.join(stocks)})(?![0-9A-Za-z])") if stocks else None

    def about(self, title: str, tags, sources, big: bool | None = None) -> str:
        """Why a headline is about this chart: "source" (one of its official ones), "word", "tag", "big" (only through
        its biggest companies), or "". sources: every source that carried it; big: count those companies or not,
        whatever the setting."""
        if not self.sources.isdisjoint(sources):
            return "source"
        if self._words.any(title) or (self._ticker is not None and self._ticker.search(title)):
            return "word"
        few = {t.replace("/", ".") for t in tags} if 1 <= len(tags) <= 10 else set()
        if few & self.tags:
            return "tag"
        # at least half its tags: "10 stocks with unusual options activity" is not about ES because one of them is big
        if (self.big if big is None else big) and ((few and 2 * len(few & self.members) >= len(few)) or self._names.any(title)):
            return "big"
        return ""


def make_topic(symbol: str, charts: dict | None = None, live=(), only=(), stock=lambda k: False) -> Topic | None:
    """A chart symbol's topic, a formula's of its parts' together; None when it has none."""
    names = dict.fromkeys(t for p in wl.symbols_in(symbol) if (t := topic_of(p, live, only, stock)) is not None)
    return Topic(list(names), charts) if names else None


# ---- word alerts ------------------------------------------------------------------------------------------------------------
ALERT_LATE = 15 * MIN     # a headline older than this is not alerted: nothing is ever sent late
ALERT_GAP = MIN           # one message a minute at most, everything waiting in it
ALERT_HOUR = 12           # ...and this many an hour
ALERT_TITLE = 160


def in_hours(now_min: int, frm: str, to: str) -> bool:
    """Whether a time of day (minutes) is in from <= now < to; over midnight when from is later, all day when equal."""
    a, b = (int(x[:2]) * 60 + int(x[3:]) for x in (frm, to))
    return True if a == b else a <= now_min < b if a < b else now_min >= a or now_min < b


def ct_hm(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, CT).strftime("%H:%M")


def _alert_line(h: dict) -> tuple[str, str]:
    t = h["title"]
    return ("~" if h["how"] == "seen" else "") + ct_hm(h["t"]), t if len(t) <= ALERT_TITLE else t[:ALERT_TITLE - 1].rstrip() + "…"


def alert_text(rows: list[dict]) -> str:
    """The message for the headlines waiting, newest first ({t, how, title, name (its source's), word})."""
    rows = sorted(rows, key=lambda h: (h["t"], h.get("id", 0)), reverse=True)
    if len(rows) == 1:
        at, title = _alert_line(rows[0])
        return f"{rows[0]['word']}: {title} ({rows[0]['name']}, {at} CT)"
    more = f" · and {len(rows) - 3} more in the Headlines list" if len(rows) > 3 else ""
    return f"{len(rows)} headlines: " + " · ".join(" ".join(_alert_line(h)) for h in rows[:3]) + more


def safe_note(s: str) -> str:
    """The message made safe for Discord, whose webhooks turn @everyone into a ping and [text](address) into a link that
    hides where it goes: a zero-width space breaks each."""
    return s.replace("@", "@\u200b").replace("](", "]\u200b(").replace("://", ":\u200b//")


STAYS = "Headlines go nowhere else."
NOWHERE = "Shown here only: turn on app notifications (Connections)."
NOWHERE_BOTH = "Shown here only: turn on app notifications, or mark a Discord channel private (Connections)."


def alert_note(took: list[str], failed: list[str], discord: bool = False) -> str:
    """The Alerts tab's note on a headline alert: where it went, in plain words (as ibkr_rule.note says it). discord:
    the private Discord channels were asked for too."""
    def count(names):
        return sum(1 for n in names if n == "app"), sum(1 for n in names if n != "app")
    ok, bad = ibkr_rule.where(*count(took)), ibkr_rule.where(*count(failed))
    if not ok and not bad:
        return NOWHERE_BOTH if discord else NOWHERE
    if not bad:
        return f"Sent to {ok}. {STAYS}"
    return f"Sent to {ok}; {bad} did not take it. {STAYS}" if ok else f"Not sent: {bad} did not take it."
