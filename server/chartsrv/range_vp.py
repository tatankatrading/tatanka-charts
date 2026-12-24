"""The range volume profile: a drawing (drawings.py, "frvp"; web/drawtools.js) whose profile, POC, VAH and VAL are of
exactly the bars it was dragged over (GET /api/range-profile). TradingView's Fixed Range Volume Profile; one that goes
on with new bars is its Anchored Volume Profile.

Everything is vp.py's, in whole ticks: the same rows, POC and value area as the Session, Auto Anchored and Periodic
profiles beside it, so a range over a day equals that day's.

- The window is [start, end) in epoch ms, cut at the clock (now, or bar replay's minute): an end still to come is not
  reached yet, and nothing after a replay's clock counts. One over by the clock inside its minute (a tick or seconds
  chart's) has its trades to its very end. An RTH chart's: the instrument's regular hours in it.
- Trades (a future, up to TRADES_SESSIONS sessions): each session's part read as a Session Volume Profile's window is
  (vp_service.svp_job): up or down by the tick rule, and the 1-minute bar of each minute with no stored trade. Whole
  finished sessions are kept in vp_cache as that study keeps its own (its key and its form), so what looks after those
  (a gap fill, the daily upkeep) looks after these; finished parts of sessions in memory; the forming part grows with
  the trades stored since the last ask, and is counted once more SVP_SETTLE_MS after it ended.
- 1-minute bars (a longer range, or asked for; a stock with IBKR's history: its tiers, ib_history.py), or the chart's
  own bars (other free-data charts): vp.MinuteProfile, as AAVP and PVP.
- A contract roll inside or after the range: with Shift at roll the old contract's part moves up by the roll's spread
  (roll_shift.py), as the other profiles' Shift At Roll. Not for a range that began before the old contract did."""
import asyncio
import hashlib
import json
import logging
import math
import sqlite3
import time
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta

from . import sessions, vp, workers
from .ib_history import ny_day, tiered
from .models import Bar
from .roll_shift import label
from .sessions import CT
from .store import connect, iter_bars_1m
from .studies import RthClock, _sessions
from .vp_service import (DAY_MS, MINUTE, MINUTES_CATCH_UP, SVP_CATCH_UP, SVP_SETTLE_MS, MinuteSource, MinuteState,
                         NyMinuteSource, SvpState, build_minutes, build_tiered, svp_job, svp_upto)

log = logging.getLogger(__name__)
TRADES_SESSIONS = 10        # Auto counts trades in a range of up to this many sessions, 1-minute bars in a longer one
PARTS_KEPT = 64             # finished parts of sessions kept in memory (whole sessions are in vp_cache)
LIVE_KEPT = 32              # forming parts
BARS_KEPT = 24              # profiles of 1-minute bars
REPLAY_STEP_MS = 3_600_000  # a replay's forming part is carried forward this far at once (further: an estimate first)


class NoVolume(ValueError):
    """A chart with no volume to profile (a FRED series, a formula)."""


# ---- the profile: one window, vp.py's rows, POC and value area ---------------------------------------------------------
def rows_of(ticks: dict, tick: float, by_rows: bool, size: int, percent: float, at_least: bool) -> dict:
    """A tick map {tick index: [up, down]} as rows from its lowest price (vp.MinuteProfile.snapshot's), and their POC and
    value area (vp.calculate). by_rows: size is how many rows, else the ticks in each."""
    if not ticks:
        return {"rows": []}
    low, high = min(ticks), max(ticks)
    span = high - low + 1
    tpr = vp.choose_ticks_per_row(span, size) if by_rows else size
    capped = math.ceil(span / tpr) > vp.MAX_ROWS
    if capped:
        tpr = math.ceil(span / vp.MAX_ROWS)
    rows = [[low + i * tpr, min(high, low + i * tpr + tpr - 1), 0.0, 0.0] for i in range(math.ceil(span / tpr))]
    for k, (up, down) in ticks.items():
        r = rows[(k - low) // tpr]
        r[2] += up
        r[3] += down
    out = vp.calculate(rows, tick, percent, at_least)
    out["ticks_per_row"], out["capped"] = tpr, capped
    return out


def add_ticks(into: dict, ticks: dict, n: int = 0):
    """A part's tick map added to the range's, n ticks higher (the old contract's, at a roll)."""
    for k, (up, down) in ticks.items():
        r = into.get(k + n)
        if r is None:
            into[k + n] = [up, down]
        else:
            r[0] += up
            r[1] += down


class RangeSeries(vp.AnchorSeries):
    """The one profile of a range: every bar fed goes into it, whatever its day."""

    def __init__(self, start: int, tick: float, by_rows: bool, size: int, percent: float, at_least: bool):
        super().__init__("Range", tick, by_rows, size, percent, at_least)
        self.current = vp.MinuteProfile((start, None), start, False, *self.args)

    def upsert(self, td, session_begin: int, index: int, low, high, volume, up: bool, time: int) -> bool:
        return self.current.upsert(index, low, high, volume, up, time)


class RangeState(MinuteState):
    """A range's profile of bars and how far it has been fed (vp_service.build_minutes and build_tiered feed it)."""

    def __init__(self, start: int, tick: float, rows: tuple, hours=None, roll=None, src: MinuteSource | None = None):
        super().__init__(RangeSeries(start, tick, *rows), hours, roll, src)

    def _on_old(self, t: int) -> bool:
        """The old contract's minutes move with the roll: a range is given one only when all of it is on the last two
        contracts (RangeProfiles._future)."""
        return True


def first_open(a: int, group: str, hours=None) -> int:
    """The first moment from `a` on that trades (hours: an RTH chart's, its regular hours). A daily bar's range starts at
    the close of the bar before (web/drawtools.js startOf), an hour, a night or a weekend before its first trade."""
    if hours is not None:
        spans = hours.windows(a, a + 10 * DAY_MS)
        return next((x for x, _ in spans if sessions.is_open(x, group)), a)
    t = a
    for _ in range(10):   # (closed days in a row: at most a holiday and a weekend)
        if sessions.is_open(t, group):
            return t
        t = sessions.next_session_start(sessions.session_start(t))
    return a


def on_minutes(roll):
    """A roll (roll_shift.BarShift) at the minute it came in: the new contract's first trade comes a moment into its
    first minute, whose bar is the new one's."""
    return roll and replace(roll, since=roll.since // MINUTE * MINUTE, at=roll.at // MINUTE * MINUTE)


# ---- worker jobs and reads -------------------------------------------------------------------------------------------------
def part_job(db_path, symbol: str, begin: int, end: int, max_rowid: int, tick: float, now: int | None, rth) -> SvpState:
    """Worker job: one part of a range, read as a Session Volume Profile's window is (svp_job). An end inside a minute (a
    tick chart's bar) leaves that minute's bar out when all its trades came after the end: it is theirs."""
    m = end // MINUTE * MINUTE
    stop = end
    if begin <= m < end:   # (m == begin: it ends in the part's first minute, and may hold nothing of it)
        db = connect(db_path, readonly=True)
        try:
            traded = [db.execute("SELECT 1 FROM ticks WHERE symbol=? AND ts>=? AND ts<? AND size>0 LIMIT 1", (symbol, a, b)).fetchone()
                      for a, b in ((m, end), (end, m + MINUTE))]
        finally:
            db.close()
        if traded[1] and not traded[0]:
            stop = m
    st, = svp_job(db_path, symbol, [(begin, stop)], max_rowid, tick, now, rth)
    st.end = end
    return st


def touches(db_path, symbol: str, end: int, levels: dict, until: int | None = None, rth=None, roll=None, tiers: bool = False) -> dict:
    """The end of the first stored minute from `end` on that holds each level (vp.holds), or None. until: bar replay's
    clock. roll: the levels are on the new contract's prices, so the old one's minutes are read that much higher."""
    out, hours = dict.fromkeys(levels), RthClock(rth) if rth else None
    stop = until if until is not None else 1 << 62
    db = connect(db_path, readonly=True)
    try:
        if tiers:   # a stock's stored bars, of whatever length
            for b in tiered(db_path, symbol, end, min(stop, int(time.time() * 1000) + DAY_MS), db):
                if hours is not None and hours.day(b.t) is None:
                    continue
                for name, level in levels.items():
                    if out[name] is None and vp.holds(b.l, b.h, level):
                        out[name] = b.t + getattr(b, "span", MINUTE)
                if None not in out.values():
                    break
            return out
        spans = [(end, stop, 0.0)]
        if roll is not None and end < roll.at:
            spans = [(end, min(roll.at, stop), roll.spread), (roll.at, stop, 0.0)]
        for name, level in levels.items():
            for a, b, up in spans:
                x = level - up
                e = 2e-9 * max(1.0, abs(level))   # a little wide of vp.holds, which decides
                hit = next((t for t, lo, hi in db.execute(
                    "SELECT t, l, h FROM bars_1m WHERE symbol=? AND t>=? AND t<? AND l<=? AND h>=? ORDER BY t", (symbol, a, b, x + e, x - e))
                    if (hours is None or hours.day(t) is not None) and vp.holds(lo + up, hi + up, level)), None)
                if hit is not None:
                    out[name] = hit + MINUTE
                    break
        return out
    finally:
        db.close()


class _LRU(OrderedDict):
    """The most recently used `keep` of what was built."""

    def __init__(self, keep: int):
        super().__init__()
        self.keep = keep

    def take(self, key, make=None):
        got = self.get(key)
        if got is None and make is not None:
            got = self[key] = make()
        if got is not None:
            self.move_to_end(key)
        while len(self) > self.keep:
            self.popitem(last=False)
        return got


class _Build:
    """A profile still growing: its state (SvpState or RangeState) and the lock its askers take turns by."""

    def __init__(self):
        self.state = None
        self.lock = asyncio.Lock()


class RangeProfiles:
    """GET /api/range-profile's work (get), and what it built (nothing of it is ever wrong when dropped: each key has the
    symbol's history generation, VpService.gen, so a gap fill or a roll's spread found makes new ones)."""

    def __init__(self, market):
        self.m = market
        self.parts = _LRU(PARTS_KEPT)    # (symbol, gen, tick, begin, end, hours) -> {"ticks", "approx"}
        self.live = _LRU(LIVE_KEPT)      # the same and the replaying chart -> _Build of an SvpState
        self.bars = _LRU(BARS_KEPT)      # a range and its settings -> _Build of a RangeState
        self.one = asyncio.Semaphore(1)  # one session's trades at a time for all range profiles: charts get the pool in between
        self.reach: dict[str, int] = {}  # a stock's: the farthest back (sessions) a range of it has been asked for

    async def _work(self, fn, *args):
        async with self.one:
            return await workers.run("chart", fn, *args)

    async def _count_part(self, key: tuple, max_rowid: int, own, keep) -> dict:
        """A finished part counted by a worker, and kept (keep(): it may be). Looked for once more when its turn comes:
        every page showing the range asks at once, and another's ask may have counted it while this one waited."""
        async with self.one:
            got = self._finished(key)
            if got is None:
                symbol, _, tick, x, y, _ = key
                st = await workers.run("chart", part_job, self.m.store.path, symbol, x, y, max_rowid, tick, None, own)
                got = {"ticks": st.ticks, "approx": st.approx}
                if keep():
                    self._keep(key, st, got)
            return got

    async def get(self, symbol: str, start: float, end: float | None = None, by_rows: bool = True, size: int = 200,
                  percent: float = 68.0, at_least: bool = False, data: str = "auto", rth: bool = False, roll: bool = True,
                  until: int | None = None, rid: str = "", spec: str = "", quick: bool = False, have: str = "") -> dict:
        """The answer (docs in app.py's route). symbol: an instrument, or a free-data chart's (chart_symbol). until: bar
        replay's clock. quick: at once, from 1-minute bars (exact: False) where the trades are not counted yet."""
        rows = (by_rows, size, float(percent), at_least)
        a, b = math.floor(start), None if end is None else math.ceil(end)
        if symbol in self.m.instruments:
            out = await self._future(symbol, a, b, rows, data, rth, roll, until, rid, quick)
        else:
            out = await self._free(symbol, a, b, rows, rth, until, rid, spec)
        sig = hashlib.sha1(json.dumps(out, sort_keys=True).encode()).hexdigest()[:12]
        return {"same": True, "sig": sig} if have and have == sig else {**out, "sig": sig}

    # --- a future: trades, or its 1-minute bars ---------------------------------------------------------------------------
    async def _future(self, symbol, a, b, rows, data, rth, shift, until, rid, quick) -> dict:
        m = self.m
        inst = m.instruments[symbol]
        tick, own = inst.tick_size, tuple(inst.rth) if rth and inst.rth else None
        hours = RthClock(own) if own else None
        wall = int(time.time() * 1000)
        now = wall if until is None else min(wall, until // MINUTE * MINUTE)
        inside = until is not None and b is not None and now < b <= min(wall, until)   # over by the replay's clock, inside its minute
        e = b if inside else now if b is None else min(b, now)
        n = self._count(a, e, inst.calendar, hours)
        by_trades = data == "auto" and n <= TRADES_SESSIONS
        if inside and by_trades:
            m.flush_for_read()
            if self._stored("ticks", symbol, now, b):
                now = b   # its trades, to its end. (That minute's bar holds what came after the clock too: it waits until the minute is over)
        e = min(e, now)
        at = self._rolled(symbol)
        by = on_minutes(m.vp.roll(symbol, {"ShiftAtRoll": shift}))
        begun = first_open(a, inst.calendar, hours)   # its first trade's side of a roll, not its start's
        if by is not None and not by.since <= begun < by.at:
            by = None   # it began before the old contract did (an older one is in it), or after the roll
        settled = b is not None and now >= b + (SVP_SETTLE_MS if until is None else 0)
        out = {"symbol": symbol, "tick": tick, "start": a, "begun": begun, "end": b, "source": "bars", "exact": True, "settled": settled,
               "minutes": 0, "sessions": n, "over": data == "auto" and n > TRADES_SESSIONS}
        p = None
        if by_trades and e > a:
            got = await self._trades(symbol, tick, a, b, now, wall, own, by, until, rid, quick)
            if got is None:
                out["exact"] = False
            else:
                p = rows_of(got["ticks"], tick, *rows)
                out["source"] = "bars" if got["bars_only"] else "mixed" if got["minutes"] else "trades"
                out["minutes"] = got["minutes"]
        if p is None:
            st = await self._minutes(symbol, tick, a, b, rows, hours, own, by, until, rid)
            p = st.series.current.snapshot()
        out.update(self._levels(p))
        lv = {k: out[k] for k in ("poc", "vah", "val")}
        out["touch"] = dict.fromkeys(lv)
        if settled and p["rows"]:
            out["touch"] = await asyncio.to_thread(touches, m.store.path, symbol, b, lv, None if until is None else now, own, by)
        out["roll"] = by and {"spread": by.spread, "since": by.since, "at": by.at, "part": e > by.at, "label": self._old(symbol)}
        out["two_contracts"] = by is None and at is not None and begun < at < e
        first = m.store.db.execute("SELECT MIN(t) FROM bars_1m WHERE symbol=?", (symbol,)).fetchone()[0]
        out["from"] = first if first is not None and first > a else None
        return out

    @staticmethod
    def _count(a: int, e: int, group: str, hours=None) -> int:
        """How many sessions that trade [a, e) has part of (hours: an RTH chart's, of their regular hours), up to one more
        than Auto counts the trades of."""
        n = 0
        while a < e and n <= TRADES_SESSIONS:
            z = sessions.next_session_start(sessions.session_start(a))
            n += any(sessions.is_open(x, group) for x, _ in hours.windows(a, min(z, e))) if hours else sessions.is_open(a + MINUTE, group)
            a = z
        return n

    def _rolled(self, symbol: str) -> int | None:
        """The minute of the future's last roll, whether or not its spread is known."""
        r = self.m.roll_shift.last(symbol)
        return int(r["at"]) // MINUTE * MINUTE if r else None

    def _old(self, symbol: str) -> str:
        r = self.m.roll_shift.last(symbol)
        return label(r["from"]) if r else ""

    @staticmethod
    def _levels(p: dict) -> dict:
        """vp.calculate's answer as the page takes it (as /api/vp's), or an empty one."""
        r4 = lambda x: round(x, 4)   # noqa: E731
        if not p["rows"] or p["total"] <= 0:
            return {"rows": [], "poc": None, "vah": None, "val": None, "total": 0.0, "va_volume": 0.0}
        return {"rows": [[r[0], r[1], r4(r[2]), r4(r[3])] for r in p["rows"]], "poc": p["poc"], "vah": p["vah"], "val": p["val"],
                "poc_i": p["poc_index"], "vah_i": p["vah_index"], "val_i": p["val_index"], "low_edge": p["low_edge"],
                "high_edge": p["high_edge"], "max": r4(p["max_volume"]), "max_delta": r4(p["max_abs_delta"]),
                "total": r4(p["total"]), "va_volume": r4(p["va_volume"]), "tpr": p["ticks_per_row"], "capped": p["capped"]}

    def _stored(self, table: str, symbol: str, a: int, b: int) -> bool:
        """Whether a trade (one with a size: the others don't count) or a 1-minute bar is stored in [a, b)."""
        where = "size>0 AND ts>=? AND ts<?" if table == "ticks" else "t>=? AND t<?"
        return self.m.store.db.execute(f"SELECT 1 FROM {table} WHERE symbol=? AND {where} LIMIT 1", (symbol, a, b)).fetchone() is not None

    def _cut(self, symbol: str, a: int, b: int, by) -> list[tuple[int, int]]:
        """[a, b) in parts: at each 17:00 open and 16:00 close (nothing trades between them, so a range to either has
        whole sessions), and at the roll that moves the parts before it: at a session's open that open, else the moment
        it came, or its minute when no trade is stored in that before (its bar is the new contract's)."""
        cuts = set()
        for x, y in _sessions(a, b):
            cuts.add(x)
            cuts.add(_close(x))
        if by is not None:
            real = int(self.m.roll_shift.last(symbol)["at"])
            opened = sessions.session_start(by.at) == by.at
            cuts.add(real if not opened and self._stored("ticks", symbol, by.at, real) else by.at)
        edges = [a, *sorted(c for c in cuts if a < c < b), b]
        return list(zip(edges, edges[1:]))

    async def _trades(self, symbol, tick, a, b, now, wall, own, by, until, rid, quick) -> dict | None:
        """The range's tick map from its sessions' trades, each part read once and kept while it can be; None: quick, and
        some of it is not counted yet."""
        m = self.m
        m.flush_for_read()
        gen, dv = m.vp.gen.get(symbol, 0), m.store.data_version()
        max_rowid = m.store.max_tick_rowid()
        hours = RthClock(own) if own else None
        tail = f"|rth{own[0]}-{own[1]}" if own else ""
        settle = SVP_SETTLE_MS if until is None else 0
        # as far as the session trading now goes: a part still forming keeps its own end, so what comes until then counts
        last = sessions.next_session_start(sessions.session_start(now))
        ticks, minutes = {}, 0
        jobs = []
        for x, y in self._cut(symbol, a, min(b, last) if b is not None else last, by):
            if x >= now:
                continue
            for u, w in (hours.windows(x, min(y, now)) if hours else [(x, min(y, now))]):   # nothing stored (a weekend): no part
                if self._stored("ticks", symbol, u, w) or self._stored("bars_1m", symbol, u - u % MINUTE, w):
                    jobs.append((x, y))
                    break
        if quick and not all(self._ready(symbol, gen, tick, x, y, now, settle, tail, rid, until, max_rowid) for x, y in jobs):
            return None
        kept = lambda: gen == m.vp.gen.get(symbol, 0) and m.store.data_version() == dv   # noqa: E731  (as VpService._svp)
        for x, y in reversed(jobs):   # newest first
            key = (symbol, gen, tick, x, y, tail)
            if y + settle > now:
                got = await self._forming(key, x, y, now, own, hours, until, rid, max_rowid)
            else:
                got = self._finished(key)
                if got is None:   # (kept unless a replay is close behind the market: its last trades may still come)
                    got = await self._count_part(key, max_rowid, own, lambda y=y: kept() and y + SVP_SETTLE_MS <= wall)
            old = by is not None and x < by.at
            add_ticks(ticks, got["ticks"], round(by.spread / tick) if old else 0)
            minutes += got["approx"]
        e = now if b is None else min(b, now)
        traded = any(self._stored("ticks", symbol, u, w) for u, w in (hours.windows(a, e) if hours else [(a, e)]))
        return {"ticks": ticks, "minutes": minutes, "bars_only": minutes > 0 and not traded}

    @staticmethod
    def _whole(x: int, y: int) -> bool:
        """A whole session, 17:00 to 16:00 CT: kept in vp_cache."""
        return sessions.session_start(x) == x and _close(x) == y

    def _finished(self, key: tuple) -> dict | None:
        symbol, _, tick, x, y, tail = key
        if self._whole(x, y):
            row = self.m.store.db.execute("SELECT data FROM vp_cache WHERE key=?", (f"svp2|{symbol}|{x}|{y}|{tick!r}{tail}",)).fetchone()
            if row:
                d = json.loads(row[0])
                return {"ticks": {int(k): v for k, v in d["ticks"]}, "approx": d.get("approx", 0)}
        return self.parts.take(key)

    def _keep(self, key: tuple, st: SvpState, got: dict):
        symbol, _, tick, x, y, tail = key
        if self._whole(x, y):
            row = json.dumps({"ticks": [[k, v] for k, v in st.ticks.items()], "last": st.last, "approx": st.approx})   # as VpService._svp
            try:
                with self.m.store.db:
                    self.m.store.db.execute("INSERT OR REPLACE INTO vp_cache VALUES (?, ?)", (f"svp2|{symbol}|{x}|{y}|{tick!r}{tail}", row))
                return
            except sqlite3.Error as ex:   # a full disk: in memory then
                log.warning("range profile %s: a session not kept (%s)", symbol, ex)
        self.parts.take(key, lambda: got)

    def _ready(self, symbol, gen, tick, x, y, now, settle, tail, rid, until, max_rowid) -> bool:
        """Whether a part's answer needs no worker's count."""
        key = (symbol, gen, tick, x, y, tail)
        if y + settle <= now:
            return self._finished(key) is not None
        e = self.live.get((*key, rid if until is not None else None))
        st = e and e.state
        if st is None:
            return False
        if until is not None:
            return st.upto <= now <= st.upto + REPLAY_STEP_MS
        return bool(st.trades) and max_rowid - st.rowid <= SVP_CATCH_UP

    async def _forming(self, key, x, y, now, own, hours, until, rid, max_rowid) -> dict:
        """A part still taking trades: grown from those stored since (as VpService._svp's forming session), in a replay
        read on to its clock."""
        m, (symbol, _, tick, *_) = self.m, key
        e = self.live.take((*key, rid if until is not None else None), _Build)
        async with e.lock:
            st = e.state
            if until is not None:
                if st is None or st.upto > now:   # the first ask, or the replay went back
                    st = SvpState(x, y, False)
                st = e.state = await self._work(svp_upto, m.store.path, symbol, st, now, max_rowid, tick, own)
                return {"ticks": st.ticks, "approx": st.approx}
            max_rowid = max(max_rowid, m.store.max_tick_rowid())   # (another ask may have gone further meanwhile)
            if st is None or not st.trades or max_rowid - st.rowid > SVP_CATCH_UP:
                st = e.state = await self._work(part_job, m.store.path, symbol, x, y, max_rowid, tick, now, own)
            elif st.rowid < max_rowid:
                for price, size, ts, sym in m.store.db.execute(
                        "SELECT price, size, ts, symbol FROM ticks WHERE rowid>? AND rowid<=? ORDER BY rowid", (st.rowid, max_rowid)):
                    if sym == symbol and x <= ts < y and (hours is None or hours.day(ts) is not None):
                        st.add(price, size, ts, tick)
                st.rowid = max_rowid
            return {"ticks": st.ticks, "approx": st.approx}

    async def _minutes(self, symbol, tick, a, b, rows, hours, own, by, until, rid, ext: bool = False) -> RangeState:
        """The range from its stored 1-minute bars (a stock's: its tiers) and the forming one."""
        m = self.m
        key = (symbol, m.vp.gen.get(symbol, 0), a, b, rows, own, by and by.key(), rid if until is not None else None)
        e = self.bars.take(key, _Build)
        make = lambda: RangeState(a, tick, rows, hours, by, NyMinuteSource() if ext else MinuteSource())   # noqa: E731
        async with e.lock:
            if ext:
                split, live = (until // MINUTE * MINUTE if until is not None else (m.ibhist.now() // MINUTE + 1) * MINUTE), []
            else:
                split, live = m.recent_minutes(symbol) if until is None else m.recent_minutes(symbol, until)
            if b is not None:
                split, live = min(split, b), [x for x in live if x.t < b]
            live = [x for x in live if x.t >= a]
            st = e.state
            if st is None or until is not None and st.pend_t is not None and until // MINUTE * MINUTE <= st.pend_t:   # it went back
                st = make()
            since = st.pend_t if st.pend_t is not None else a   # the last minute again: it may have been forming
            if split > since:
                if split - since > MINUTES_CATCH_UP * MINUTE:
                    # (not in turn with the trades: these are short, and the estimate shown while they are counted)
                    st = await workers.run("chart", build_tiered if ext else build_minutes, m.store.path, symbol, st, since, split)
                else:
                    st.feed(tiered(m.store.path, symbol, since, split) if ext else iter_bars_1m(m.store.path, symbol, since, split))
            st.feed(live)
            e.state = st
            return st

    # --- a free-data chart ------------------------------------------------------------------------------------------------
    async def _free(self, symbol, a, b, rows, rth, until, rid, spec) -> dict:
        """A stock whose history is stored from IBKR: from that, as its AAVP and PVP; any other: the chart's own bars.
        ibkr: whether these are Interactive Brokers' (the page keeps a chart that draws them private: ibkr_rule.py)."""
        from .feeds.fred import source_of
        m = self.m
        wall = int(time.time() * 1000)
        now = wall if until is None else min(wall, until // MINUTE * MINUTE)
        out = {"symbol": symbol, "start": a, "end": b, "exact": True, "minutes": 0, "sessions": 0, "over": False,
               "settled": b is not None and now >= b + (SVP_SETTLE_MS if until is None else 0)}
        if m.ibhist.can(symbol):
            back = (ny_day(m.ibhist.now()) - ny_day(a)).days + 1
            self.reach[symbol] = max(self.reach.get(symbol, 1), math.ceil(back * 5 / 7))   # in sessions, as ib_history.reach_days reads it;
            m.ibhist.asked(symbol, "range", {"SessionsToKeep": self.reach[symbol]})        # never less: each change is saved
            stock = m.ibhist.spec(symbol)
            own = tuple(stock.rth) if rth else None
            st = await self._minutes(symbol, stock.tick_size, a, b, rows, RthClock(own) if own else None, own, None, until, rid, True)
            out.update(tick=stock.tick_size, source="tiers", ibkr=True, **self._levels(st.series.current.snapshot()), ib=m.ibhist.status(symbol))
            first = min((x for t in ("bars_1m", "bars_coarse") for x in m.store.db.execute(f"SELECT MIN(t) FROM {t} WHERE symbol=?", (symbol,)).fetchone()
                         if x is not None), default=None)
            find = lambda lv: asyncio.to_thread(touches, m.store.path, symbol, b, lv, None if until is None else now, own, None, True)   # noqa: E731
        else:
            if source_of(m, symbol):
                raise NoVolume("no volume on this chart")
            d = await m.ext.bars(symbol, spec or "1D", rth)
            tick, st = d["tick"], None
            st = RangeState(a, tick, rows)
            bars = [Bar(x["t"], x["o"], x["h"], x["l"], x["c"], x["v"] or 0) for x in d["bars"] if x["t"] < now]
            st.feed(x for x in bars if x.t >= a and (b is None or x.t < b))
            out.update(tick=tick, source="chart", ibkr=bool(d.get("ibkr")), **self._levels(st.series.current.snapshot()))
            first = bars[0].t if bars else None

            async def find(lv):
                after = [x for x in bars if x.t >= b]
                return {k: next((x.t for x in after if vp.holds(x.l, x.h, v)), None) for k, v in lv.items()}
        lv = {k: out[k] for k in ("poc", "vah", "val")}
        out["touch"] = await find(lv) if out["settled"] and out["rows"] else dict.fromkeys(lv)
        out.update({"roll": None, "two_contracts": False, "from": first if first is not None and first > a else None})
        return out


def _close(x: int) -> int:
    """16:00 CT of the session holding x."""
    d = (sessions.to_ct(x) + timedelta(hours=7)).date()
    return int(datetime(d.year, d.month, d.day, sessions.CLOSE_HOUR, tzinfo=CT).timestamp() * 1000)
