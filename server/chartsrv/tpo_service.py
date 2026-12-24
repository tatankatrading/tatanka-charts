"""Serves the Tatanka TPO Profile (chartsrv.tpo) for /api/tpo.

The chart's N-minute bars are rebuilt from stored 1-minute bars the way the chart builds them (aligned to the
17:00 CT open, the last one cut at the 16:00 close; on an RTH chart only the regular hours, aligned to the RTH open
and cut at the RTH close, as NinjaTrader on an RTH trading-hours template; a bar a holiday's halt or early close cuts
short ends there, as NinjaTrader ends a partial holiday's session) and stamped with their close time, as on
NinjaTrader. Each bar sees the daily ATR(10) of the completed sessions before its own, as the indicator's daily
series does (on an RTH chart, daily bars of the regular hours). Only closed bars are processed
(Calculate.OnBarClose). Results are recomputed per request: the chart asks again when one of its bars closes.

This app's own additions (the NinjaTrader TPO Profile has neither): each profile's high and low (the 50% line, at their
midpoint) and, for the profiles drawn with letters, its stats (window_stats): total volume, buy minus sell volume, the
number of trades, buy minus sell trades (from the stored trades' aggressor sides), over the minutes of the profile's own
bars. The developing profile's are through now, its forming bar included while it is in the session; between answers
the chart asks /api/tpo/live (TpoService.live) for them again."""
import asyncio
import threading
import time
from bisect import bisect_left
from collections import OrderedDict
from datetime import timedelta
from itertools import chain

from . import roll_shift, sessions, tpo
from .amt_runner import ct, epoch_ms
from .sessions import SessionClock, previous_session_start, session_start
from .store import connect, iter_bars_1m
from .studies import RthClock

EXTRA_SESSIONS = 3      # loaded beyond LetterDays + PolylineDays, so the oldest drawn day is complete
DAILY_DAYS = 300        # calendar days of daily bars behind the first request, so the ATR(10) has settled
DAILY_TTL_S = 900       # reread daily bars this often, so a backfill shows up without a restart
DAILY_SETTLED = 200     # bar replay: the kept daily bars do if they start this many calendar days before its day
STATS_SHARE = 0.95      # a stat some minutes lack the data for: shown "≈" while the others hold this share of the volume
SIDES_KEPT = 512        # windows whose trades' sides are kept counted (TpoService.sides)
LIVE_SPAN_MS = 26 * sessions.HOUR_MS   # /api/tpo/live: a window no longer than this (a Globex session is 23 hours)
# Each minute's buy-aggressor and sell-aggressor trades (side +1 and -1; a trade with no side, 0, is in neither).
SIDES_SQL = ("SELECT ts / 60000 * 60000, SUM(side > 0), SUM(side < 0) FROM ticks WHERE symbol=? AND ts>=? AND ts<? "
             "AND side != 0 GROUP BY 1")


def minute_row(m) -> tuple:
    """What the stats read of a 1-minute bar: (open ms, high, low, volume, buy volume, sell volume, trades). A buy and
    sell volume of None is Interactive Brokers' history (ib_history.py stores them NULL: no aggressor data)."""
    return (m.t, m.h, m.l, m.v or 0, m.bv, m.sv, m.n or 0)


def _kept(minute_bars, rows: list):
    """The minutes as they go by, each kept as a minute_row."""
    for m in minute_bars:
        rows.append(minute_row(m))
        yield m


def _shown(value: int, have: int, total: int) -> tuple:
    """A stat worked out from the minutes that have its data (have: their volume) of a session of `total` volume:
    (value, approximate). Every minute with volume has it: the value as it is. Some don't (minutes filled from
    NinjaTrader's history or imported as 1-minute bars, which have no aggressor sides or trade counts): while the ones
    that have it hold STATS_SHARE of the volume or more, the value scaled up to the whole volume, approximate; under
    that, or none has it: (None, False), n/a."""
    if total <= 0 or have <= 0:
        return None, False
    if have >= total:
        return int(value), False
    share = have / total
    if share < STATS_SHARE:
        return None, False
    return int(round(value / share)), True


def window_stats(rows: list, start: int, end: int, sides: dict | None = None) -> dict:
    """The high and low (hl) and the stats of the minutes opening in [start, end) of rows (minute_row tuples in time
    order): v, the total volume; dv, buy minus sell volume (the minutes' aggressor split: Interactive Brokers' minutes
    and ones filled with no trade sides have none); n, the number of trades (the minutes' trade counts: imported 1-minute
    bars have none); dn, buy minus sell trades (sides: each minute's (buys, sells) of the stored trades, SIDES_SQL; a
    minute without them has no sides). dv, n and dn are None (n/a) or approximate (named in approx) as _shown says.
    No minutes: hl and stats None."""
    i, j = bisect_left(rows, (start,)), bisect_left(rows, (end,))
    if i >= j:
        return {"hl": None, "stats": None}
    hi, lo = rows[i][1], rows[i][2]
    vol = v_split = delta = v_count = trades = v_sides = d_trades = 0
    for t, h, low, v, bv, sv, n in rows[i:j]:
        if h > hi:
            hi = h
        if low < lo:
            lo = low
        if v <= 0:
            continue
        vol += v
        if bv is not None and sv is not None and bv + sv > 0:
            v_split += v
            delta += bv - sv
        if n > 0:
            v_count += v
            trades += n
        s = sides.get(t) if sides else None
        if s:
            v_sides += v
            d_trades += s[0] - s[1]
    stats, approx = {"v": vol}, []
    for k, value, have in (("dv", delta, v_split), ("n", trades, v_count), ("dn", d_trades, v_sides)):
        stats[k], near = _shown(value, have, vol)
        if near:
            approx.append(k)
    stats["approx"] = approx
    return {"hl": [hi, lo], "stats": stats}


def own_hours(s: dict, rth) -> dict:
    """The settings with Session Time, written for ES's 08:30-15:00 CT, at the instrument's own regular hours rth (CT
    "HH:MM" open and close) as a whole (sessions.move_window: CL's 0830-1500 is 0800-1330), while Use Instrument Hours
    is on (the default); off, as typed on every instrument. Only a Session Time the profile reads moves (ParseSession):
    one it doesn't ("0860-1500") filters nothing on every instrument. The NinjaTrader TPO Profile's RunSessionTime
    (v1.1.0) on Central time, as this app's chart time is."""
    move = sessions.rth_mover(rth) if s.get("UseInstrumentHours", True) else None
    ok, a, b = tpo.TpoProfile.ParseSession(s["SessionTime"])
    if not (move and ok):
        return s
    return {**s, "SessionTime": "-".join(f"{m // 60:02d}{m % 60:02d}" for m in sessions.move_window(a, b, move))}


def session_end(start_ms: int) -> int:
    """16:00 CT on the trading date of the session opening at start_ms."""
    return epoch_ms((ct(start_ms) + timedelta(days=1)).replace(hour=16, minute=0))


def rth_day(session_open: int, rth: tuple[str, str]) -> tuple[int, int]:
    """The RTH open and close (epoch ms) on the trade date of the Globex session opening at session_open."""
    return RthClock(rth).window(sessions.to_ct(session_open + 16 * sessions.HOUR_MS))


def bar_end(k: int, period: int, end: int, calendar: str | None = None) -> int:
    """Where a chart bar opening at k ends: a period later, cut at its session's end (end: 16:00 CT, or an RTH chart's
    RTH close), and given calendar (the instrument's holiday group) at a holiday's halt or early close inside it, as
    NinjaTrader ends a partial holiday's last bar there (CL's 13:00 1h bar at Thanksgiving's 13:30 halt)."""
    e = min(k + period, end)
    return sessions.first_closure(k + 1, e, calendar) if calendar else e


def chart_bars(minute_bars, minutes: int, rth: tuple[str, str] | None = None,
               calendar: str | None = None) -> list[list]:
    """[open ms, close ms, high, low, session open ms, open, close] per N-minute chart bar, bucketed like
    TimeSeries. rth: the instrument's regular hours, for an RTH chart's bars (TimeSeries with rth_only): only the
    minutes inside them, counted from each day's RTH open (the session open) and the last bar cut at its close.
    calendar: the instrument's holiday group, a bar cut short by a halt or early close ending there (bar_end)."""
    period = minutes * 60_000
    clock = SessionClock()
    hours = RthClock(rth) if rth else None
    day, window = None, (0, 0)
    out: list[list] = []
    cur = None
    s_end = (0, 0)
    for m in minute_bars:
        if hours:
            d = hours.day(m.t)
            if d is None:
                continue        # the night and the weekend: no RTH bar's
            if d != day:
                day, window = d, hours.window(sessions.to_ct(m.t))
            s = window[0]
        else:
            s = clock.locate(m.t)
        k = s + (m.t - s) // period * period
        if cur is not None and k == cur[0]:
            if m.h > cur[2]:
                cur[2] = m.h
            if m.l < cur[3]:
                cur[3] = m.l
            cur[6] = m.c
            continue
        if cur is not None and k < cur[0]:
            continue
        if s_end[0] != s:
            s_end = (s, window[1] if hours else session_end(s))
        cur = [k, bar_end(k, period, s_end[1], calendar), m.h, m.l, s, m.o, m.c]
        out.append(cur)
    return out


class BarBuilder:
    """chart_bars as the minutes come, a minute again as it forms: each minute's chart bar (its index, open, close time,
    open, high, low, close so far) as chart_bars has it, or None (outside an RTH chart's hours, or a minute already passed)."""

    def __init__(self, minutes: int, rth: tuple[str, str] | None = None, calendar: str | None = None):
        self.period = minutes * 60_000
        self.calendar = calendar
        self.clock = SessionClock()
        self.hours = RthClock(rth) if rth else None
        self.day, self.window, self.s_end = None, (0, 0), (0, 0)
        self.index, self.key, self.close = -1, None, 0
        self.mins: dict[int, tuple] = {}   # the forming bar's minutes, by their time
        self.last_t: int | None = None

    def add(self, m) -> tuple | None:
        if self.hours:
            d = self.hours.day(m.t)
            if d is None:
                return None
            if d != self.day:
                self.day, self.window = d, self.hours.window(sessions.to_ct(m.t))
            s = self.window[0]
        else:
            s = self.clock.locate(m.t)
        if self.last_t is not None and m.t < self.last_t:
            return None                     # a late print for a minute already passed
        self.last_t = m.t
        k = s + (m.t - s) // self.period * self.period
        if k != self.key:
            if self.key is not None and k < self.key:
                return None
            if self.s_end[0] != s:
                self.s_end = (s, self.window[1] if self.hours else session_end(s))
            self.index += 1
            self.key, self.close, self.mins = k, bar_end(k, self.period, self.s_end[1], self.calendar), {}
        self.mins[m.t] = (m.o, m.h, m.l, m.c)
        first = self.mins[min(self.mins)]
        last = self.mins[max(self.mins)]
        return (self.index, k, self.close, first[0], max(v[1] for v in self.mins.values()),
                min(v[2] for v in self.mins.values()), last[3])


class Daily:
    """Completed daily bars (one per Globex session, keyed by its open; rth: one per regular session, of its regular
    hours only, keyed by its RTH open) and NinjaTrader's ATR(10) over them."""

    def __init__(self, calendar: str = "equity", rth: tuple[str, str] | None = None):
        self.calendar = calendar           # holiday group: a holiday's no-settlement session joins the next day
        self.rth = rth
        self.keys: list[int] = []
        self.hlc: list[list[float]] = []
        self.atr = tpo.NtAtr()
        self.through = 0       # sessions before this open are complete and added
        self.since = 0         # the minutes were read from here on (what is stored from then)
        self.loaded = time.monotonic()

    def add_minutes(self, minute_bars, through: int):
        clock = SessionClock()
        hours = RthClock(self.rth) if self.rth else None
        cur_key, cur = None, None
        keys: dict[int, int] = {}
        for m in minute_bars:
            if hours and hours.day(m.t) is None:
                continue
            s = clock.locate(m.t)
            s = keys.get(s) or keys.setdefault(s, self.key(s))
            if s != cur_key:
                if cur is not None:
                    self._add(cur_key, cur)
                cur_key, cur = s, [m.h, m.l, m.c]
            else:
                cur[0], cur[1], cur[2] = max(cur[0], m.h), min(cur[1], m.l), m.c
        if cur is not None:
            self._add(cur_key, cur)
        self.through = through

    def _add(self, key: int, hlc: list[float]):
        if self.keys and key <= self.keys[-1]:
            return
        self.keys.append(key)
        self.hlc.append(hlc)
        self.atr.add(*hlc)

    def key(self, session: int) -> int:
        """The daily bar of the Globex session opening at `session`: the first session of its trade date, or on an RTH
        chart that date's RTH open (a holiday halt's short session joins the next day's in both, as on the 1D chart)."""
        k = sessions.trade_key(session, self.calendar)
        return rth_day(k, self.rth)[0] if self.rth else k

    def before(self, session_open: int) -> int:
        """How many daily bars close before this session (a Globex open, or on an RTH chart an RTH open) opens."""
        return bisect_left(self.keys, self.key(session_start(session_open) if self.rth else session_open))


def run(s: dict, tick: float, minutes: int, minute_bars, daily: Daily, now_ms: int, record: list | None = None,
        rth: tuple[str, str] | None = None, calendar: str | None = None, keep: dict | None = None):
    """Feeds closed chart bars to a TpoProfile (rth: an RTH chart's, its sessions the regular ones; calendar: the
    instrument's holiday group, a bar ending at a halt or early close). Returns the profile and each processed bar's
    open by close time. keep: filled with what the stats read (add_stats): rows, every minute read (minute_row);
    forming, the forming bar's (open, close, session open) or None; sess, the last closed bar's session open."""
    eng = tpo.TpoProfile(s, tick)
    if keep is not None:
        keep.update(rows=[], forming=None, sess=None)
        minute_bars = _kept(minute_bars, keep["rows"])
    bars = chart_bars(minute_bars, minutes, rth, calendar)
    open_of: dict = {}
    prev_sess = None
    shown = 0
    for i, (k, close, h, l, sess, *_) in enumerate(bars):
        if i == len(bars) - 1 and close > now_ms:
            if keep is not None:
                keep["forming"] = (k, close, sess)
            break       # the forming bar
        n = daily.before(sess)
        if record is not None:
            while shown < n:
                record.append(("D", *daily.hlc[shown]))
                shown += 1
            record.append(("B", ct(close), h, l, sess != prev_sess, ct(sess)))
        t = ct(close)
        eng.CurrentBars = [i, n - 1]
        eng.dailyAtr = daily.atr.values[n - 1] if n else None
        eng.Time0, eng.High0, eng.Low0 = t, h, l
        eng.IsFirstBarOfSession = sess != prev_sess
        eng.TemplateSessionOpen = ct(sess)
        prev_sess = sess
        eng.OnBarUpdate()
        open_of[t] = k
    if keep is not None:
        keep["sess"] = prev_sess
    return eng, open_of


def forming_in_session(eng: tpo.TpoProfile, keep: dict) -> int | None:
    """The forming bar's close when the developing profile takes it once it closes (its session's, as OnBarUpdate tells
    them: with Filter by Time inside the Session Time window that opened the developing profile, else in the same
    session as the last closed bar), else None."""
    f = keep.get("forming")
    if f is None or not (eng.hasLive and eng.liveInSession):
        return None
    _, close, sess = f
    if eng.FilterByTime:
        t = ct(close)
        return close if eng.IsInSession(t) and eng.GetSessionOpen(t) == eng.sessionStartTime else None
    return close if sess == keep.get("sess") else None


def add_stats(d: dict, rows: list, sides) -> dict:
    """Each profile of payload's answer d with its high and low (hl: [high, low], the 50% line's) and, drawn with
    letters, its stats (window_stats) over the minutes of its window (win). sides(start, end): the window's trades'
    sides (TpoService._sides)."""
    for p in d["profiles"]:
        a, b = p["win"]
        letters = p["mode"] == "L"
        st = window_stats(rows, a, b, sides(a, b) if letters else None)
        p["hl"] = st["hl"]
        p["stats"] = st["stats"] if letters else None
    return d


def payload(eng: tpo.TpoProfile, open_of: dict, minutes: int, forming: int | None = None) -> dict:
    """What the browser draws. x0 is the open of the profile's first bar plus the bar offset; letters sit one
    bar (col ms) apart from there, as NinjaTrader draws them one bar slot apart from the first bar (the browser's
    width settings widen or narrow that: TPO_DRAWING in web/app.js). poc_end is x0 plus cols bars, or with Extend POC
    where the extension ends (poc_ext); ext_end is where a line carried on through the next session ends, Extend POC
    on or off (the same as poc_end where poc_ext; null where it would not reach past the profile's own lines): Extend
    VAH/VAL, a drawing setting, draws the value area lines to it. block is the Block Size the letters were made with.
    win: the profile's own bars, from the first one's open to the last one's close (the developing profile's to the
    forming bar's close, given as forming: forming_in_session), what its high, low and stats are of (add_stats)."""
    col_s = minutes * 60
    col = col_s * 1000
    off = eng.XOffsetBars * col
    profiles = []
    if open_of:
        last_open = open_of[eng.Time0]
        for d in eng.Frame(col_s):
            p = d["profile"]
            x0 = open_of[p.TimeStart] + off
            ext = d["poc_end"]
            if ext is None:
                poc_end = x0 + d["poc_cols"] * col
            else:
                poc_end = open_of[ext] if ext in open_of else last_open + col
            nxt = d["ext_end"]
            ext_end = None if nxt is None else open_of[nxt] if nxt in open_of else last_open + col
            letters = d["mode"] == "L"
            end = forming if d["live"] and forming is not None else epoch_ms(p.TimeEnd)
            profiles.append({
                "mode": d["mode"], "live": d["live"], "x0": x0, "step": p.TickStep, "poc": p.PocPrice,
                "max": p.MaxCount, "cols": d["poc_cols"], "poc_end": poc_end, "poc_ext": ext is not None, "ext_end": ext_end,
                "va": list(d["va"]) if d["va"] else None,
                "rows": [[r.Price, r.Letters if letters else len(r.Letters)] for r in p.Rows],
                "win": [open_of[p.TimeStart], end],
            })
    return {"version": tpo.VERSION, "minutes": minutes, "col": col, "block": eng.BlockMinutes, "ready": True,
            "through": open_of[eng.Time0] if open_of else None, "step": eng.tickStep, "profiles": profiles}


class TpoService:
    def __init__(self, market):
        self.m = market
        self.lock = threading.Lock()
        self.daily: dict[str, dict[bool, Daily]] = {}   # symbol -> its daily bars: all hours' (False), the RTH's (True)
        self.replay_daily: dict[tuple[str, bool], Daily] = {}   # bar replay's, where the kept ones start too late
        # (symbol, a window's start) -> (counted up to, {minute: (buys, sells)}): the trades' sides counted (_sides)
        self.sides: OrderedDict[tuple[str, int], tuple[int, dict]] = OrderedDict()
        self.sides_lock = threading.Lock()

    async def get(self, sym: str, minutes: int, s: dict, rth: bool = False, until: int | None = None) -> dict:
        """rth: an RTH chart's profile (ignored for an instrument without regular hours). until: bar replay's clock,
        the profile as it stood then (the bars closed by then)."""
        split, live = self.m.recent_minutes(sym) if until is None else self.m.recent_minutes(sym, until)
        # replay: the clock is the replay's minute (split can be older: the newest minute held, the market quiet since)
        now = int(time.time() * 1000) if until is None else min(until // 60_000 * 60_000, int(time.time() * 1000))
        inst = self.m.instruments[sym]
        hours = inst.rth if rth else None
        roll = self.roll(sym, s, until)   # read here: the store is this thread's
        return await asyncio.to_thread(self._compute, sym, inst.tick_size, minutes, s, split, live, now, hours, until is not None,
                                       roll)

    async def engine(self, sym: str, minutes: int, s: dict, rth: bool = False, back: int | None = None):
        """The engine as /api/tpo runs it for a chart now (its closed bars, the same daily ATR), for the prior POC alert
        (tpo_alerts.py). back: the sessions loaded back from the current one (None: the chart's, Letter Days + Polyline
        Days + EXTRA_SESSIONS). (engine, open_of, now ms)."""
        split, live = self.m.recent_minutes(sym)
        now = int(time.time() * 1000)
        inst = self.m.instruments[sym]
        hours = inst.rth if rth else None
        roll = self.roll(sym, s)
        eng, open_of = await asyncio.to_thread(self._engine, sym, inst.tick_size, minutes, s, split, live, now, hours,
                                               False, back, roll)
        return eng, open_of, now

    def _engine(self, sym, tick, minutes, s, split, live, now, rth=None, replay=False, back=None, roll=None, keep=None):
        cur = session_start(now)
        start = cur
        for _ in range(s["LetterDays"] + s["PolylineDays"] + EXTRA_SESSIONS if back is None else back):
            start = previous_session_start(start)
        db = self.m.store.path
        daily = self.daily_for(sym, cur, bool(rth), replay)
        mins = chain(iter_bars_1m(db, sym, start, split), live)
        if roll is not None:   # Shift At Roll (self.roll): the old contract's sessions, up by the spread
            mins = roll.bars(mins)
        return run(s, tick, minutes, mins, daily, now, rth=rth, calendar=self.m.instruments[sym].calendar, keep=keep)

    def roll(self, sym: str, s: dict, until: int | None = None):
        """The symbol's last roll (roll_shift.BarShift) for a profile with Shift At Roll on, once its spread is known:
        the sessions charted on the old contract are moved up by the spread, so the days before a roll line up with
        the new contract's prices. None at bar replay's clock (until) before the roll: its bars are the old contract's
        own. The daily ATR (the row height) is the stored bars' either way."""
        if not s.get("ShiftAtRoll", True):
            return None
        rs = getattr(self.m, "roll_shift", None)
        if rs is not None:
            rs.last(sym)
        r = roll_shift.bar_shift(self.m.store, sym)
        return r if r is None or r.seen(until) else None

    def _compute(self, sym, tick, minutes, s, split, live, now, rth=None, replay=False, roll=None):
        keep: dict = {}
        eng, open_of = self._engine(sym, tick, minutes, s, split, live, now, rth, replay, roll=roll, keep=keep)
        d = payload(eng, open_of, minutes, forming_in_session(eng, keep))
        db = connect(self.m.store.path, readonly=True)
        try:   # the trades counted up to now (bar replay's: its minute)
            add_stats(d, keep["rows"], lambda a, b: self._sides(db, sym, a, min(b, now)))
        finally:
            db.close()
        # the Session Time it ran (own_hours: moved to the instrument's hours, or as typed), as the Studies panel says
        return {**d, "session": s["SessionTime"], "at": now}

    async def live(self, sym: str, start: int, end: int, until: int | None = None) -> dict:
        """The developing profile's high, low and stats (window_stats) now, for /api/tpo/live: of the minutes in [start,
        end), the window (win) the last answer gave it (its forming bar's close: the bars it takes). until: bar replay's
        clock. The chart asks every few seconds between answers, so they move as it trades."""
        split, live = self.m.recent_minutes(sym) if until is None else self.m.recent_minutes(sym, until)
        now = int(time.time() * 1000) if until is None else min(until // 60_000 * 60_000, int(time.time() * 1000))
        return await asyncio.to_thread(self._live, sym, start, end, split, live, now)

    def _live(self, sym, start, end, split, live, now):
        path = self.m.store.path
        rows = [minute_row(m) for m in chain(iter_bars_1m(path, sym, start, min(split, end)), live) if start <= m.t < end]
        db = connect(path, readonly=True)
        try:
            st = window_stats(rows, start, end, self._sides(db, sym, start, min(end, now)))
        finally:
            db.close()
        return {"win": [start, end], "at": now, **st}

    def _sides(self, db, sym: str, start: int, upto: int) -> dict:
        """Each minute's (buys, sells) of the stored trades from start to upto (SIDES_SQL), counted once: what a window
        starting at start had counted is kept (sides), and only its last minute, which may have traded on since, and
        what came after are counted again. Counted further than upto before (bar replay gone back): all again."""
        key = (sym, start)
        with self.sides_lock:
            got = self.sides.get(key)
        done, have = got if got is not None and got[0] <= upto else (start, {})
        lo = max(start, (done - 1) // 60_000 * 60_000) if done > start else start
        out = {k: v for k, v in have.items() if k < lo}
        if upto > lo:
            for k, buys, sells in db.execute(SIDES_SQL, (sym, lo, upto)):
                out[k] = (buys, sells)
        with self.sides_lock:
            self.sides[key] = (max(upto, start), out)
            self.sides.move_to_end(key)
            while len(self.sides) > SIDES_KEPT:
                self.sides.popitem(last=False)
        return out

    def forget(self, sym: str):
        """The symbol's history changed (a gap fill): its daily bars are read again, bar replay's too."""
        with self.lock:
            self.daily.pop(sym, None)
            for k in [k for k in self.replay_daily if k[0] == sym]:
                del self.replay_daily[k]
        with self.sides_lock:   # its trades too
            for k in [k for k in self.sides if k[0] == sym]:
                del self.sides[k]

    def daily_for(self, sym: str, cur: int, rth: bool = False, replay: bool = False) -> Daily:
        """The symbol's completed daily bars before the session opening at `cur` (blocking: call in a thread); rth:
        those of its regular hours, for an RTH chart. replay: `cur` is in the past (bar replay): the kept bars if they
        go back far enough before it for the ATR to have settled as it had then, else ones read for it (only the
        bars before it count: Daily.before)."""
        db = self.m.store.path
        calendar = self.m.instruments[sym].calendar
        hours = self.m.instruments[sym].rth if rth else None
        cut = sessions.trade_key(cur, calendar)     # after a holiday halt, today's trade date began a session earlier
        with self.lock:
            kept = self.daily.setdefault(sym, {})
            daily = kept.get(bool(hours))
            fresh = lambda d: d is not None and time.monotonic() - d.loaded <= DAILY_TTL_S   # noqa: E731
            if replay:   # read from far enough before it (what was stored from then: a short history is all there is)
                settled = cut - DAILY_SETTLED * 86_400_000
                if fresh(daily) and daily.since <= settled and daily.through >= cut:
                    return daily
                daily = self.replay_daily.get((sym, bool(hours)))
                if not fresh(daily) or daily.since > settled or daily.since < settled - 150 * 86_400_000:
                    daily = self.replay_daily[(sym, bool(hours))] = Daily(calendar, hours)
                    daily.since = cut - DAILY_DAYS * 86_400_000
                    daily.add_minutes(iter_bars_1m(db, sym, daily.since, cut), cut)
                elif daily.through < cut:
                    daily.add_minutes(iter_bars_1m(db, sym, daily.through, cut), cut)
                return daily
            if not fresh(daily):
                daily = kept[bool(hours)] = Daily(calendar, hours)
                daily.since = cur - DAILY_DAYS * 86_400_000
                daily.add_minutes(iter_bars_1m(db, sym, daily.since, cut), cut)
            elif daily.through < cut:
                daily.add_minutes(iter_bars_1m(db, sym, daily.through, cut), cut)
            return daily
