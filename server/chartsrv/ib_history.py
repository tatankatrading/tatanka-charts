"""History from Interactive Brokers for the volume profiles (AAVP, PVP, SVP) of a stock charted from IBKR. The
profiles are built on the server from stored bars (vp_service.py); a future's 1-minute bars come from its futures
feed, a stock's (a free-data chart, ext.py) from here, in three tiers, newest first:

  1-minute bars   the last IBKR_MINUTES_DAYS (365 by default), in bars_1m as a future's are
  30-minute bars  the three years before that (THIRTY_DAYS), in bars_coarse
  daily bars      further back, as far as the profiles reach (at most IBKR_HISTORY_YEARS, 20 by default), in
                  bars_coarse; they also stand in, until the finer tiers have come, for days those have not reached

- When: only for a stock with a volume profile on: its chart asked for one (GET /api/vp: the chart open now), or did
  before. A symbol asked for stays wanted for WANT_DAYS (kept in the settings), so a saved chart's history goes on
  loading with the chart closed and after a restart. Never for the watchlists' symbols.
- How far: as far as the profiles on it read (reach_days: PVP's Profiles to keep periods, AAVP's anchor, SVP's
  Sessions to retain, and MARGIN_DAYS more), at most IBKR_HISTORY_YEARS (20; 0 turns it all off). A Yearly PVP
  keeping 10 periods reads about 10 years: 52 weeks of minutes, 36 months of 30-minute bars, the years before in
  daily bars. One whose reach is under the minute tier's (a Weekly PVP keeping 20) takes 1-minute bars only.
- Why 30-minute bars and not hourly or 4-hour ones: IBKR's table of durations lets one request cover a month of any of
  them (a year only from daily bars up), so 30-minute bars take no more requests, and they line up with a stock's
  09:30 open and 16:00 close (an hourly bar 09:00-10:00 holds both pre-market and regular trading), so an RTH chart
  reads the regular hours exactly, as the charts' own hourly bars come from 30-minute ones (ext.py).
- Fetching: on the app's IBKR connection (the IBKR quotes card, client 31: feeds/ibkr.py), in the background, one
  request at a time: a week of 1-minute bars (about 1,950 regular-hours minutes, 4,800 with the pre- and post-market),
  a month of 30-minute bars, up to 10 years of daily bars (as the stock's own D chart asks). Order: the newest week of
  minutes first (the recent periods draw first), then the daily bars (one or two requests: every period draws,
  coarsely), then the minutes and the 30-minute bars by turns, each tier newest first. Paced under IBKR's historical
  data limits (ibkr.HistPace), leaving the charts' own requests on that connection their room: its own in any 10
  minutes under 50 less the charts' rate, at least 9 seconds apart, none identical to one of the last 15 seconds,
  fewer than 4 of the stock in 2 seconds, none for 10 minutes after a "pacing violation". A year of minutes is 52
  requests (about 8 minutes beside a D chart; longer beside a 1-minute IBKR chart, which polls 40 times in 10
  minutes); ten years of history 52 + 36 + 1 (about 14 minutes).
- Resume: what IBKR was asked for is kept per symbol and tier (bars_source.spans), written with the bars in one
  transaction, so after a restart it goes on from what is stored. The coarse tiers are asked once; only the minutes
  are kept current.
- Storing: 1-minute bars in chart.db's bars_1m under the chart's symbol, in the same shape: every minute IBKR has,
  regular and extended hours (an RTH chart reads the regular hours by the clock, STOCK_RTH 08:30-15:00 CT, as for
  futures). Buy and sell volume unknown (NULL, which also marks the row as IBKR's): the profiles take each bar's
  volume up or down by its close, as for a minute with no stored trades. Never over another feed's minutes (only rows
  of its own are updated), never for an instrument (a futures feed's symbol), not for a symbol with another feed's
  minutes stored, and a symbol that becomes an instrument has its IBKR rows removed (purge). 30-minute and daily bars
  in bars_coarse (symbol, size, t), source "ibkr": never in bars_1m. Daily bars are of the regular hours (as the
  stock's D chart), the others of all hours.
- Which bars a profile counts (tiered): each New York day from the finest tier that covers it whole, so where two
  tiers hold the same day the finer one wins and the day is counted once. A coarse bar's volume is spread over its own
  range, as a minute's is (vp.MinuteProfile). SVP stays 1-minute: it reads bars_1m only (a session from daily bars
  says nothing at a price).
- Keeping current: while its chart is open (it asks every 3 seconds), the minutes since the newest stored one are
  asked again every TOPUP_S during a US stock's trading hours (03:00-19:00 CT on NYSE's days), the forming minute too,
  stored as it stands and overwritten by the next. The chart's own IBKR bars are not used for this: they are polled
  history of the chart's timeframe (a D chart's are days), not 1-minute bars.

status() says how a symbol's history stands, for the chart's notice ("Loading 1-minute history from Interactive
Brokers: 14 of 52 weeks", each tier's progress, or why not). Nothing new is sent anywhere: the bars stay in chart.db
and are drawn on the app's own charts.

Futures: the tiers, the coarse table and the reader are by symbol and know nothing of stocks but the New York day and
the contract (contract_for). Filling a future's charts past its stored minutes would need IBKR's expired contracts one
by one (its continuous future takes no end time, so it cannot be paged back), joined at the rolls the app records,
and the CME session as the day; not done."""
import asyncio
import bisect
import json
import logging
import math
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import exthours, sessions, vp, watchlists as wl
from .feeds import ibkr
from .models import Bar
from .store import connect

log = logging.getLogger(__name__)
MINUTE, HOUR, DAY = 60_000, 3_600_000, 86_400_000
WEEK, YEAR = 7 * DAY, 365 * DAY
MONTH = YEAR // 12   # (progress counted in months: 36 for three years)
NY = ZoneInfo("America/New_York")
MINUTES_ENV, MINUTES_DEFAULT = "IBKR_MINUTES_DAYS", 365
YEARS_ENV, YEARS_DEFAULT, YEARS_MAX = "IBKR_HISTORY_YEARS", 20, 20
THIRTY_DAYS = 3 * 365  # the 30-minute tier: the three years before the minutes
TOPUP_S = 120          # an open chart's newest minutes asked again this often (its forming minute too)
OPEN_S = 60            # a chart that asked within this long is open (each asks every 3 seconds)
WANT_DAYS = 30         # a symbol stays wanted this long after a chart last asked for one of its profiles
MARGIN_DAYS = 7        # a week more than a profile reaches, so its oldest period is whole
RETRY_S = 60           # after a request that failed or went unanswered
REFUSED_S = 30 * 60    # after a refusal (no market data permission, no such contract)
FORGET_S = 15          # while older bars come in, the profiles are built again at most this often
IDLE_S = 30            # nothing due: looked at again this often (or at once when a chart asks)
PACED_NOTE_S = 30      # a pacing wait this long is said on the chart
STOCK_RTH = ("08:30", "15:00")   # a US stock's regular hours in CT (09:30-16:00 New York: both change together)
PRE, POST = "03:00", "19:00"     # its pre-market start and post-market end, CT (exthours)
DAY_FROM, DAY_TO = 4 * HOUR, 20 * HOUR   # a New York day's trading, 04:00-20:00 there: a tier covering it covers the day
REG_FROM, REG_TO = 9 * HOUR + 30 * MINUTE, 16 * HOUR   # its regular hours, 09:30-16:00 there (a daily bar's)
SOURCE = "ibkr"
SCHEMA = """
CREATE TABLE IF NOT EXISTS bars_source (
    symbol TEXT NOT NULL, size TEXT NOT NULL, source TEXT NOT NULL, spans TEXT NOT NULL DEFAULT '[]', oldest INTEGER,
    tick REAL, updated INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (symbol, size)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS bars_coarse (
    symbol TEXT NOT NULL, size TEXT NOT NULL, t INTEGER NOT NULL, o REAL, h REAL, l REAL, c REAL, v INTEGER,
    n INTEGER, source TEXT NOT NULL, PRIMARY KEY (symbol, size, t)
) WITHOUT ROWID;
"""
# bars_source: whose bars a symbol's are when not a futures feed's (source "ibkr"), by tier (size "1m": its rows in
# bars_1m; "30m", "1d": in bars_coarse): the stretches IBKR was asked for ([[from, to], ...] epoch ms, merged), where
# IBKR's history of that size starts when it was found (oldest), the tick the profiles take (a US stock's: 0.01,
# 0.0001 under $1). bars_coarse: IBKR's 30-minute bars at their start and daily bars at their New York date's midnight
# (t, epoch ms). Both market data: in no backup (backup.MARKET), wiped with bars_1m (wipe_market_data).
TABLES = ("bars_source", "bars_coarse")
WANTED = "ib_history_wanted"   # setting: {symbol: {"kinds": {kind: days}, "at": epoch ms}}
UPSERT_1M = """INSERT INTO bars_1m (symbol, t, o, h, l, c, v, bv, sv, n) VALUES (?,?,?,?,?,?,?,NULL,NULL,?)
ON CONFLICT(symbol, t) DO UPDATE SET o=excluded.o, h=excluded.h, l=excluded.l, c=excluded.c, v=excluded.v, n=excluded.n
WHERE bars_1m.bv IS NULL AND bars_1m.sv IS NULL"""
UPSERT_COARSE = """INSERT OR REPLACE INTO bars_coarse (symbol, size, t, o, h, l, c, v, n, source)
VALUES (?,?,?,?,?,?,?,?,?,?)"""
SOURCE_UP = """INSERT INTO bars_source (symbol, size, source, spans, oldest, tick, updated) VALUES (?,?,?,?,?,?,?)
ON CONFLICT(symbol, size) DO UPDATE SET spans=excluded.spans, oldest=excluded.oldest,
    tick=COALESCE(bars_source.tick, excluded.tick), updated=excluded.updated"""


@dataclass(frozen=True)
class Tier:
    size: str       # its name here (bars_source.size, bars_coarse.size)
    bar: str        # IBKR's bar size
    rth: bool       # IBKR's useRTH: daily bars of the regular hours (as the stock's D chart), the others of all hours
    unit: str       # what its progress is counted in ...
    unit_ms: int    # ... and how long that is
    step_ms: int    # a bar's length: less than this left uncovered is nothing to ask for
    empty_ms: int   # this long with no bars at all, going back: IBKR has nothing older of this size
    words: str      # how the chart names it


TIERS = {"1m": Tier("1m", "1 min", False, "week", WEEK, MINUTE, 14 * DAY, "1-minute bars"),
         "30m": Tier("30m", "30 mins", False, "month", MONTH, 30 * MINUTE, 62 * DAY, "30-minute bars"),
         "1d": Tier("1d", "1 day", True, "year", YEAR, DAY, 1, "daily bars")}
ORDER = ("1m", "30m", "1d")   # finest first: the finest tier covering a day wins it
# A request's span of 1-minute bars: a week (IBKR's own table of durations lists a day for 1-minute bars and a week for
# 3 minutes up, as guidelines; TWS answers a week of them). Turned down with "Time length exceed max": a day.
MINUTE_CHUNKS = (("1 W", WEEK), ("1 D", DAY))
THIRTY_CHUNK = ("1 M", 28 * DAY)   # a month (at least 28 days: what an empty answer is taken to cover)
DAILY_MAX_YEARS = 10               # daily bars: up to 10 years a request, as the D chart asks (ext.IB_SPAN)


def _env_int(name: str, default: int, top: int) -> int:
    v = os.environ.get(name, "").strip()
    try:
        return max(0, min(top, int(v))) if v else default
    except ValueError:
        log.warning("%s=%r is not a whole number: %d", name, v, default)
        return default


def minutes_setting() -> int:
    """IBKR_MINUTES_DAYS: days of 1-minute history at most (365; 0: none, the coarser tiers only)."""
    return _env_int(MINUTES_ENV, MINUTES_DEFAULT, 3650)


def years_setting() -> int:
    """IBKR_HISTORY_YEARS: years of history at most, every tier (20, at most 20; 0: none at all)."""
    return _env_int(YEARS_ENV, YEARS_DEFAULT, YEARS_MAX)


def _wall_ms() -> int:
    from . import market   # its clock (tests set it); imported here: market imports this
    return market.now_ms()


def ny_day(t: int) -> date:
    """A stock's trading day: New York's date at epoch ms t."""
    return datetime.fromtimestamp(t / 1000, NY).date()


def ny_open(d: date) -> int:
    """Where a stock's trading day starts: midnight in New York, epoch ms."""
    return int(datetime(d.year, d.month, d.day, tzinfo=NY).timestamp() * 1000)


@dataclass(frozen=True)
class Stock:
    """A stock's stand-in for an instrument in the volume profiles (vp_service): its tick and regular hours, CT."""
    symbol: str
    tick_size: float
    rth: tuple = STOCK_RTH


class TierBar:
    """A 30-minute or daily bar in a profile's stream (tiered), read as a minute is (vp_service.MinuteSource) but with
    its own length (span, ms) and tier. A daily bar starts at the regular open (08:30 CT) and runs to the close."""
    __slots__ = ("t", "o", "h", "l", "c", "v", "span", "tier")

    def __init__(self, t, o, h, l, c, v, span, tier):   # noqa: E741
        self.t, self.o, self.h, self.l, self.c, self.v, self.span, self.tier = t, o, h, l, c, v, span, tier

    def __reduce__(self):
        return TierBar, (self.t, self.o, self.h, self.l, self.c, self.v, self.span, self.tier)


# ---- stretches: [[from, to], ...] epoch ms, sorted and merged ---------------------------------------------------------
def merge(spans) -> list[list[int]]:
    out: list[list[int]] = []
    for a, b in sorted([int(a), int(b)] for a, b in spans if b > a):
        if out and a <= out[-1][1] + MINUTE:   # touching (a minute apart): one
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def covered(spans, lo: int, hi: int) -> int:
    return sum(max(0, min(b, hi) - max(a, lo)) for a, b in spans)


def covers(spans, a: int, b: int) -> bool:
    """Whether one stretch of merged spans holds all of [a, b)."""
    i = bisect.bisect_right([x[0] for x in spans], a) - 1
    return i >= 0 and spans[i][1] >= b


def gaps(spans, lo: int, hi: int) -> list[tuple[int, int]]:
    """What of [lo, hi) no stretch covers, newest first."""
    out, at = [], hi
    for a, b in sorted(spans, key=lambda x: -x[1]):
        if b < at and at > lo:
            out.append((max(b, lo), at))
        at = min(at, a)
        if at <= lo:
            break
    if at > lo:
        out.append((lo, at))
    return [(a, b) for a, b in out if b > a]


def reach_days(kind: str, s: dict, today: date) -> int:
    """How many days back from today (New York's date) a profile with settings s reads bars: PVP's Profiles to keep
    periods (a Daily one's are weekdays: no profile on a weekend), AAVP's anchor, SVP's Sessions to retain."""
    if kind == "aavp":
        start = vp.anchor_window(today, s.get("AnchorPeriod", "Year"))[0]
    elif kind == "pvp":
        period, mult = s.get("Period", "Weekly"), int(s.get("PeriodMultiplier", 1) or 1)
        keep = max(1, int(s.get("ProfilesToKeep", 20) or 1))
        w, n = vp.period_window(today, period, mult), 1
        for _ in range(4000):
            if n >= keep or (today - w[0]).days > YEARS_MAX * 366:
                break
            w = vp.period_window(w[0] - timedelta(days=1), period, mult)
            if any((w[0] + timedelta(days=i)).weekday() < 5 for i in range((w[1] - w[0]).days)):
                n += 1
        start = w[0]
    else:
        start = today - timedelta(days=int(s.get("SessionsToKeep", 20) or 1) * 7 // 5 + 4)
    return max(1, (today - start).days + 1)


def trades_between(a: int, b: int) -> bool:
    """Whether [a, b) holds any of a US stock's trading hours (03:00-19:00 CT on an NYSE day): new minutes to ask for."""
    if b - a > 10 * DAY:
        return True
    d, last = sessions.to_ct(a).date(), sessions.to_ct(b).date()
    while d <= last:
        if exthours.trading_day(d):
            lo, hi = exthours._ct_ms(d, PRE), exthours._ct_ms(d, POST)
            if lo < b and hi > a:
                return True
        d += timedelta(days=1)
    return False


def classify(err: tuple) -> str:
    """What TWS's error on a history request means here: pacing, empty (no bars there), offline, duration (the span
    turned down), permission, contract, retry (our own: details not read, an exception) or other."""
    code, text = err
    t = str(text).lower()
    if "pacing" in t:
        return "pacing"
    if "no data" in t:
        return "empty"
    if code in (502, 504, 1100, 1300) or "not connected" in t:
        return "offline"
    if "exceed" in t or (code in (162, 321) and "duration" in t):
        return "duration"
    if code in (354, 10089, 10090, 10168, 10197) or "permission" in t or "not subscribed" in t or "subscription" in t:
        return "permission"
    if code == 200 or "security definition" in t or "no single contract" in t:
        return "contract"
    if code == 0:
        return "retry"
    return "other"


# ---- reading: each day from the finest tier that covers it ---------------------------------------------------------------
def source_spans(db: sqlite3.Connection, sym: str) -> dict:
    """{size: (merged spans, their newest end or None, oldest)} of a symbol's tiers (none: {})."""
    try:
        rows = db.execute("SELECT size, spans, oldest FROM bars_source WHERE symbol=?", (sym,)).fetchall()
    except sqlite3.OperationalError:   # (a database no server of this version opened yet)
        return {}
    out = {}
    for size, spans, oldest in rows:
        sp = merge(json.loads(spans or "[]"))
        out[size] = (sp, sp[-1][1] if sp else None, oldest)
    return out


def tier_of(spans: dict, d: date) -> str | None:
    """The finest tier that covers New York day d whole (its trading, 04:00-20:00 there; the minutes' newest day up to
    where they were last asked for, as nothing newer is stored; a daily bar its regular hours), else None."""
    base = ny_open(d)
    for size in ("1m", "30m"):
        sp, hi, _ = spans.get(size) or ([], None, None)
        if hi is not None:
            a, b = base + DAY_FROM, base + DAY_TO if size != "1m" else min(base + DAY_TO, hi)
            if b > a and covers(sp, a, b):
                return size
    sp, hi, _ = spans.get("1d") or ([], None, None)
    if hi is not None and covers(sp, base + REG_FROM, base + REG_TO):
        return "1d"
    return None


def _daily_place(d: date) -> tuple[int, int]:
    """Where a daily bar of New York day d runs in a profile's stream: its regular open to its close, epoch ms."""
    close = exthours.close_time(d) or exthours.CLOSE
    return exthours._ct_ms(d, exthours.OPEN), exthours._ct_ms(d, close)


def tiered(path, sym: str, since: int, before: int, db: sqlite3.Connection | None = None):
    """A stock's bars in [since, before), oldest first, for its AAVP and PVP (vp_service): each New York day's from the
    finest tier that covers it (tier_of), so no day is counted from two. Minutes as stored (models.Bar), 30-minute and
    daily bars as TierBar. db: a connection already open on path (left open), else one of its own."""
    own = db is None
    db = connect(path, readonly=True) if own else db
    try:
        spans = source_spans(db, sym)
        if not spans or before <= since:
            return
        runs, d, last = [], ny_day(since), ny_day(before - 1)
        while d <= last:
            t = tier_of(spans, d)
            if runs and runs[-1][0] == t:
                runs[-1][2] = d
            else:
                runs.append([t, d, d])
            d += timedelta(days=1)
        for tier, d0, d1 in runs:
            a, b = max(since, ny_open(d0)), min(before, ny_open(d1 + timedelta(days=1)))
            if tier == "1m":
                for r in db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m WHERE symbol=? AND t>=? AND t<? ORDER BY t",
                                    (sym, a, b)):
                    yield Bar(*r)
            elif tier == "30m":
                for t, o, h, lo, c, v in db.execute("SELECT t,o,h,l,c,v FROM bars_coarse WHERE symbol=? AND size='30m' "
                                                    "AND t>=? AND t<? ORDER BY t", (sym, a, b)):
                    yield TierBar(t, o, h, lo, c, v, 30 * MINUTE, "30m")
            elif tier == "1d":
                for t, o, h, lo, c, v in db.execute("SELECT t,o,h,l,c,v FROM bars_coarse WHERE symbol=? AND size='1d' "
                                                    "AND t>=? AND t<? ORDER BY t", (sym, ny_open(d0), ny_open(d1 + timedelta(days=1)))):
                    start, end = _daily_place(ny_day(t))
                    if a <= start < b:
                        yield TierBar(start, o, h, lo, c, v, end - start, "1d")
    finally:
        if own:
            db.close()


def latest_before(db: sqlite3.Connection, sym: str, t: int) -> int | None:
    """The start of a stock's latest stored bar before t, of any tier (a daily bar's: its New York midnight)."""
    a = db.execute("SELECT MAX(t) FROM bars_1m WHERE symbol=? AND t<?", (sym, t)).fetchone()[0]
    try:
        b = db.execute("SELECT MAX(t) FROM bars_coarse WHERE symbol=? AND t<?", (sym, t)).fetchone()[0]
    except sqlite3.OperationalError:
        b = None
    return max((x for x in (a, b) if x is not None), default=None)


class IbHistory:
    def __init__(self, market, clock=time.monotonic, now=None, sleep=asyncio.sleep):
        self.m = market
        self.clock, self.now, self.sleep = clock, now or _wall_ms, sleep
        self.days = minutes_setting()
        self.years = years_setting()
        self.wake = asyncio.Event()
        self.open: dict[str, float] = {}       # symbol -> when (clock) a chart last asked for one of its profiles
        self.note: dict[tuple, dict] = {}      # (symbol, tier) -> its latest trouble: {"state", "why", "retry" (epoch ms)}
        self.foreign: dict[str, bool] = {}     # symbol -> another feed's minutes are stored under it (looked once)
        self.empty: dict[tuple, list] = {}     # (symbol, tier) -> [ms with no bars in a row going back, where that began]
        self.chunk = 0                         # MINUTE_CHUNKS: the span of minutes asked for (1 after "exceed max")
        self.turn: dict[str, int] = {}         # symbol -> minutes and 30-minute bars asked by turns
        self.stale: dict[str, float] = {}      # symbol -> older bars stored since its profiles were built (when)
        self.forgot: dict[str, float] = {}     # symbol -> when (clock) its profiles were last built again
        self.requests = 0                      # sent since the start (health)
        market.store.db.executescript(SCHEMA)
        self.wanted: dict[str, dict] = self._load_wanted()
        self.purge(set(market.instruments))    # one that became an instrument while the server was off

    # ---- which symbols ------------------------------------------------------------------------------------------------
    def _feed(self):
        return next((f for f in self.m.feed_objs if getattr(f, "name", "") == "ibkr" and hasattr(f, "paced_bars")), None)

    def can(self, sym: str) -> bool:
        """Whether a symbol's history comes from IBKR here: the setting on, the IBKR quotes connection on, a US stock or
        ETF IBKR can name (ibkr.contract_for: STK), no instrument of a futures feed."""
        if self.years <= 0 or not sym or sym in self.m.instruments or self._feed() is None:
            return False
        cf = ibkr.contract_for(wl.quote_key(sym))
        return bool(cf) and cf.get("secType") == "STK"

    def _is_open(self, sym: str) -> bool:
        return self.clock() - self.open.get(sym, -math.inf) < OPEN_S

    def _load_wanted(self) -> dict:
        got = self.m.store.get_setting(WANTED, {}) or {}
        return {s: {"kinds": {k: int(d) for k, d in (w.get("kinds") or {}).items()}, "at": int(w.get("at") or 0)}
                for s, w in got.items() if isinstance(w, dict)}

    def _save_wanted(self):
        try:
            self.m.store.set_setting(WANTED, self.wanted)
        except sqlite3.Error as e:   # kept in memory: written with the next change
            log.warning("IBKR history: the symbols wanted not saved (%s)", e)

    def asked(self, sym: str, kind: str, s: dict):
        """A chart asked for a profile of sym (vp_service.get, every 3 seconds while it is on): sym's history is
        wanted as far back as that profile reads (and no further than the setting), now; its chart is open."""
        if not self.can(sym):
            return
        now = self.now()
        days = min(self.years * 365, reach_days(kind, s, ny_day(now)) + MARGIN_DAYS)
        w = self.wanted.setdefault(sym, {"kinds": {}, "at": 0})
        changed = w["kinds"].get(kind) != days
        w["kinds"][kind] = days
        if changed or now - w["at"] > 3600_000:   # written when it changes, and once an hour while asked
            w["at"] = now
            self._save_wanted()
        was = self._is_open(sym)
        self.open[sym] = self.clock()
        if changed or not was:
            self.wake.set()

    def _expire(self, now: int):
        gone = [s for s, w in self.wanted.items() if now - w["at"] > WANT_DAYS * DAY and not self._is_open(s)]
        for s in gone:
            del self.wanted[s]
        if gone:
            self._save_wanted()

    def purge(self, symbols: set[str]):
        """Symbols now instruments (a futures feed's): their IBKR bars go (in bars_1m only IBKR's: bv and sv NULL), so
        the futures' own come in their place, and they are not wanted any more."""
        db = self.m.store.db
        had = {r[0] for r in db.execute("SELECT DISTINCT symbol FROM bars_source")} & set(symbols)
        for sym in sorted(had):
            with db:
                n = db.execute("DELETE FROM bars_1m WHERE symbol=? AND bv IS NULL AND sv IS NULL", (sym,)).rowcount
                n += db.execute("DELETE FROM bars_coarse WHERE symbol=?", (sym,)).rowcount
                db.execute("DELETE FROM bars_source WHERE symbol=?", (sym,))
            log.info("IBKR history: %s is an instrument now, its %d IBKR bars removed", sym, n)
            self.foreign.pop(sym, None)
            if n:
                self.m.vp.forget(sym)
        if set(symbols) & set(self.wanted):
            for sym in set(symbols) & set(self.wanted):
                del self.wanted[sym]
            self._save_wanted()

    # ---- what is stored --------------------------------------------------------------------------------------------
    def _rows(self, sym: str) -> dict:
        """{tier: {"spans", "oldest"}} of a symbol, every tier (none asked yet: no spans)."""
        got = source_spans(self.m.store.db, sym)
        return {size: {"spans": got.get(size, ([], None, None))[0], "oldest": got.get(size, ([], None, None))[2]}
                for size in ORDER}

    def spec(self, sym: str) -> Stock:
        """sym's stand-in for an instrument (vp_service): the tick its profiles take (0.01 until its first bars)."""
        r = self.m.store.db.execute("SELECT tick FROM bars_source WHERE symbol=? AND tick IS NOT NULL LIMIT 1",
                                    (sym,)).fetchone()
        return Stock(sym, r[0] if r else 0.01)

    def _reach(self, sym: str) -> int:
        """Days back sym is wanted: its profiles' farthest (asked), at most the setting."""
        w = self.wanted.get(sym)
        days = max(w["kinds"].values()) if w and w["kinds"] else self.days
        return max(1, min(days, self.years * 365))

    def targets(self, sym: str, now: int, rows: dict | None = None) -> dict:
        """{tier: (from, to)} epoch ms each tier is wanted over: the minutes back to IBKR_MINUTES_DAYS; when the profiles
        reach further, 30-minute bars for THIRTY_DAYS before that (to the end of the minutes' oldest day, which they
        hold whole) and daily bars over all of it (they stand in for the days the finer tiers have not reached yet).
        Each no older than its IBKR history (oldest)."""
        rows = rows or self._rows(sym)
        reach, mins = self._reach(sym), min(self._reach(sym), self.days)
        out = {}
        if mins > 0:
            out["1m"] = (now - mins * DAY, now)
        if reach > self.days:   # (the 30-minute bars to the end of the minutes' oldest day: that day whole from them)
            edge = ny_open(ny_day(now - self.days * DAY) + timedelta(days=1))
            out["30m"] = (now - min(reach, self.days + THIRTY_DAYS) * DAY, min(now, edge))
            out["1d"] = (now - reach * DAY, now)
        for size, (lo, hi) in list(out.items()):
            oldest = rows[size]["oldest"]
            out[size] = (min(hi, max(lo, oldest)) if oldest else lo, hi)
        return out

    def _foreign(self, sym: str) -> bool:
        if sym not in self.foreign:
            self.foreign[sym] = self.m.store.db.execute(
                "SELECT 1 FROM bars_1m WHERE symbol=? AND (bv IS NOT NULL OR sv IS NOT NULL) LIMIT 1", (sym,)).fetchone() is not None
            if self.foreign[sym]:
                log.warning("IBKR history: another feed's minutes are stored under %s; none stored from IBKR", sym)
        return self.foreign[sym]

    # ---- what to ask next ------------------------------------------------------------------------------------------
    def _tier_job(self, sym: str, size: str, now: int, target: tuple, spans: list):
        """The tier's next request, (symbol, tier, end, span, span ms, exact), or None: its newest stretch not asked for
        yet. The minutes of an open chart are asked again from the newest one every TOPUP_S while the stock trades; a
        coarse tier is asked once, back from where it was first asked to (never again for newer)."""
        lo, hi_t = target
        hi = max((b for _, b in spans), default=None)
        if size == "1m":
            top = now if hi is None or (self._is_open(sym) and now - hi >= TOPUP_S * 1000 and trades_between(hi, now)) else hi
        else:
            top = hi if hi is not None else hi_t
        tier = TIERS[size]
        for a, b in gaps(spans, lo, top):
            if b - a < tier.step_ms:
                continue
            if size == "1m":
                secs = math.ceil((b - a) / 1000) + 120   # (the forming minute again, and the one before it)
                if hi is not None and secs <= 86_400:
                    return sym, size, b, f"{secs} S", secs * 1000, True
                return (sym, size, b, *MINUTE_CHUNKS[self.chunk], False)
            if size == "30m":
                return (sym, size, b, *THIRTY_CHUNK, False)
            n = min(DAILY_MAX_YEARS, max(1, math.ceil((b - a) / YEAR)))
            return sym, size, b, f"{n} Y", n * YEAR - WEEK, False
        return None

    def _job(self, sym: str, now: int):
        """sym's next request: the newest week of minutes (and an open chart's newest minutes), then the daily bars,
        then the minutes and the 30-minute bars by turns."""
        rows = self._rows(sym)
        jobs = {size: self._tier_job(sym, size, now, target, rows[size]["spans"])
                for size, target in self.targets(sym, now, rows).items()
                if self.note.get((sym, size), {}).get("retry", 0) <= now}
        j1 = jobs.get("1m")
        if j1 is not None and (not rows["1m"]["spans"] or j1[2] >= now):
            return j1
        if jobs.get("1d") is not None:
            return jobs["1d"]
        both = [s for s in ("1m", "30m") if jobs.get(s) is not None]
        if not both:
            return None
        return jobs[both[self.turn.get(sym, 0) % len(both)]]

    def _next(self, now: int):
        """The next request, newest first: the open charts' (the one asked most recently first), then the others."""
        for sym in sorted(self.wanted, key=lambda s: (not self._is_open(s), -self.open.get(s, 0), s)):
            if not self.can(sym) or self._foreign(sym):
                continue
            job = self._job(sym, now)
            if job is not None:
                return job
        return None

    # ---- the loop ----------------------------------------------------------------------------------------------------
    async def run(self):
        """In the background, one request at a time (Market.start)."""
        while True:
            try:
                await self.step()
            except asyncio.CancelledError:
                raise
            except Exception:   # noqa: BLE001  whatever went wrong, the charts and feeds go on; tried again later
                log.exception("IBKR history: a pass failed")
                await self._idle(RETRY_S)

    async def _idle(self, seconds: float):
        """Waits `seconds`, or until a chart asks for something new."""
        if self.wake.is_set():
            self.wake.clear()
            return
        sleeper, waker = asyncio.ensure_future(self.sleep(seconds)), asyncio.ensure_future(self.wake.wait())
        try:
            await asyncio.wait({sleeper, waker}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            waker.cancel()
        self.wake.clear()

    async def step(self):
        """One request, or a wait: the next job's (_next), paced; its answer stored (_took)."""
        now = self.now()
        self._expire(now)
        self._forget()
        feed = self._feed()
        job = self._next(now) if feed is not None else None
        if job is None:
            self._forget(force=True)
            await self._idle(IDLE_S)
            return
        if not feed.connected():
            await self._idle(10)
            return
        sym, size, end, span, span_ms, exact = job
        tier = TIERS[size]
        res = await feed.paced_bars(wl.quote_key(sym), datetime.fromtimestamp(end / 1000, timezone.utc), span, tier.bar, tier.rth)
        if res is None:   # the connection went meanwhile
            await self._idle(10)
            return
        if "wait" in res:   # IBKR's pacing: nothing sent
            if res["wait"] >= PACED_NOTE_S:
                self.note[(sym, size)] = {"state": "paced", "retry": self.now() + int(res["wait"] * 1000)}
            await self._idle(min(res["wait"], IDLE_S))
            return
        self.requests += 1
        self._took(feed, job, res)

    def _took(self, feed, job: tuple, res: dict):
        sym, size, end, span, span_ms, exact = job
        now, key = self.now(), (sym, size)
        rows, err = res.get("rows") or [], res.get("error")
        what = classify(err) if err else ("timeout" if res.get("timeout") else "")
        if what == "empty":
            what = ""
        if what == "pacing":
            feed.pace.hold()
            self.note[key] = {"state": "paced", "retry": now + ibkr.PACE_HOLD_S * 1000}
            log.warning("IBKR answered %s's history with a pacing violation; none asked for %d min", sym, ibkr.PACE_HOLD_S // 60)
            return
        if what == "duration" and size == "1m" and span == MINUTE_CHUNKS[self.chunk][0] and self.chunk + 1 < len(MINUTE_CHUNKS):
            self.chunk += 1
            log.warning("IBKR turned down %s of 1-minute bars (%s); asking %s at a time", span, err[1], MINUTE_CHUNKS[self.chunk][0])
            return
        if what == "timeout":
            self.note[key] = {"state": "slow", "retry": now + RETRY_S * 1000}
            log.info("IBKR sent no %s of %s in %d s; asked again in %d s", TIERS[size].words, sym, ibkr.PACED_TIMEOUT_S, RETRY_S)
            return
        if what == "offline":
            self.note[key] = {"state": "offline", "retry": now + RETRY_S * 1000}
            return
        if what:
            code, text = err
            why = {"permission": f"no market data permission for {sym} (IBKR error {code})",
                   "contract": f"IBKR has no single stock contract for {sym}"}.get(what) or (
                f"IBKR error {code}: {str(text)[:160]}" if code else f"the request failed ({text})")
            wait = RETRY_S if what == "retry" else REFUSED_S
            self.note[key] = {"state": "refused", "why": why, "retry": now + wait * 1000}
            log.info("IBKR %s of %s: %s; asked again in %d min", TIERS[size].words, sym, why, wait // 60)
            return
        self.note.pop(key, None)
        if size != "1d":
            self.turn[sym] = self.turn.get(sym, 0) + 1
        self._store(sym, size, rows, end, span_ms, exact)

    def _store(self, sym: str, size: str, rows: list, end: int, span_ms: int, exact: bool) -> int:
        """IBKR's bars of one tier into their table (minutes never over another feed's), and the stretch asked for into
        bars_source, in one transaction. Returns the rows written."""
        if sym in self.m.instruments or self._foreign(sym):
            return 0
        out = []
        for d, o, h, lo, c, v, n in rows:
            px = [float(x) if isinstance(x, (int, float)) else math.nan for x in (o, h, lo, c)]
            if not all(math.isfinite(x) and x > 0 for x in px):
                continue
            o, h, lo, c = px
            v = float(v) if isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) > 0 else 0.0
            n = int(n) if isinstance(n, (int, float)) and math.isfinite(float(n)) and n > 0 else 0
            if isinstance(d, datetime):
                t = int(d.timestamp() * 1000) // MINUTE * MINUTE
            else:   # a daily bar's date: its New York midnight
                t = ny_open(d)
            out.append((t, o, max(h, o, c), min(lo, o, c), c, int(round(v)), n))
        db, key = self.m.store.db, (sym, size)
        row = self._rows(sym)[size]
        start = end - span_ms if exact or not out else min(min(r[0] for r in out), end)
        oldest, spans = row["oldest"], merge(row["spans"] + [[start, end]])
        if not exact:   # going back: this long with nothing at all, and IBKR's history of this size starts after it
            run = None if out else self.empty.setdefault(key, [0, end])
            if out:
                self.empty.pop(key, None)
            else:
                run[0] += span_ms
                if run[0] >= TIERS[size].empty_ms:
                    oldest = run[1]
                    spans = merge([[max(a, oldest), b] for a, b in spans if b > oldest])
                    self.empty.pop(key, None)
                    log.info("IBKR has no %s of %s before %s", TIERS[size].words, sym,
                             datetime.fromtimestamp(oldest / 1000, timezone.utc).date())
        tick = (0.01 if out[-1][4] >= 1 else 0.0001) if out else None   # a US stock's price increment (kept: the first)
        newest = db.execute("SELECT MAX(t) FROM bars_1m WHERE symbol=?", (sym,)).fetchone()[0] if size == "1m" else None
        with db:
            before = db.total_changes
            if size == "1m":
                db.executemany(UPSERT_1M, [(sym, *r) for r in out])
            else:
                db.executemany(UPSERT_COARSE, [(sym, size, *r, SOURCE) for r in out])
            n = db.total_changes - before
            db.execute(SOURCE_UP, (sym, size, SOURCE, json.dumps(spans), oldest, tick, self.now()))
        # profiles built before older bars (or a tier's start) came: built again, so the new ones count
        if (out and (size != "1m" or newest is None or min(r[0] for r in out) < newest)) or oldest != row["oldest"]:
            self.stale.setdefault(sym, self.clock())
        return n

    def _forget(self, force: bool = False):
        """Profiles built before older bars came in are built again (vp.forget), at most every FORGET_S while they
        come, so the profiles fill in as the history loads."""
        for sym in list(self.stale):
            if force or self.clock() - self.forgot.get(sym, -math.inf) >= FORGET_S:
                del self.stale[sym]
                self.forgot[sym] = self.clock()
                self.m.vp.forget(sym)

    # ---- how it stands ------------------------------------------------------------------------------------------------
    def status(self, sym: str) -> dict:
        """For the chart's notice: {"state": none (not from IBKR here), foreign (another feed's minutes under it),
        offline, refused ("why", "size"), paced, slow, loading or ready; "tiers": each tier wanted, coarsest first,
        {"size", "unit", "done", "total", "whole"} (done and total in its unit, back to how far it is wanted); "done"
        and "total": the minutes' weeks; "retry" (epoch ms) when it is asked again; "last": the newest stored minute's
        start; "minutes_from": the oldest stored minute's}."""
        if not self.can(sym):
            return {"state": "none"}
        if self._foreign(sym):
            return {"state": "foreign"}
        now, rows = self.now(), self._rows(sym)
        tiers = []
        for size, (lo, hi_t) in sorted(self.targets(sym, now, rows).items(), key=lambda x: -ORDER.index(x[0])):
            spans, tier = rows[size]["spans"], TIERS[size]
            hi = max((b for _, b in spans), default=None)
            top = hi_t if size == "1m" or hi is None else hi
            total = max(1, round((hi_t - lo) / tier.unit_ms))   # (365 days: 52 weeks)
            whole = hi is not None and not any(b - a >= tier.step_ms for a, b in gaps(spans, lo, top if size != "1m" else hi))
            done = total if whole else min(total - 1, covered(spans, lo, hi_t) // tier.unit_ms)
            tiers.append({"size": size, "unit": tier.unit, "done": done, "total": total, "whole": whole})
        db = self.m.store.db
        last, first = db.execute("SELECT MAX(t), MIN(t) FROM bars_1m WHERE symbol=?", (sym,)).fetchone()
        mins = next((x for x in tiers if x["size"] == "1m"), {"done": 0, "total": 0})
        base = {"tiers": tiers, "done": mins["done"], "total": mins["total"], "last": last, "minutes_from": first}
        feed = self._feed()
        if feed is not None and not feed.connected():
            return {"state": "offline", **base}
        notes = [(size, self.note.get((sym, size))) for size in ORDER]
        n = next(((size, x) for size, x in notes if x and x.get("retry", 0) > now), None)
        if n:
            return {**n[1], "size": n[0], **base}
        return {"state": "ready" if all(x["whole"] for x in tiers) else "loading", **base}

    def health(self) -> dict:
        return {"minutes_days": self.days, "years": self.years, "wanted": sorted(self.wanted), "requests": self.requests,
                "minute_span": MINUTE_CHUNKS[self.chunk][0]}
