"""Was a trade taken at one of the day's levels? Each trade's first fill against the version of that day's levels the app had
at that moment (levels_kept, daily_levels.py), on the stored 1-minute bars. Nothing later than the entry places a trade at a
level; the one later look, the minute after it, can only throw a trade out (another contract month's bars).

- at the touch ("touch"): entered within `at` % of the average day's range (ADR) of the nearest level.
- after the reaction ("after"): a level was touched within that distance in the last `within` minutes, and the trade goes
  away from it (long above it, short below), entered within `react` % of the ADR.
- not at a level ("away"): neither; its nearest level and the distance to it are given.
- "none": it can't be said, with the reason (`why`): the levels were not known then, or the bars are not stored.

A fade goes back the way price came to the level, with the break goes on through it: which side price came from is its last
close at least twice the touch's distance away, before the touch. A level is on a prior-day level when the last regular
session's high, low, close, POC, VAH or VAL is within `near` % of the ADR."""
import json
import logging
import sqlite3
from bisect import bisect_right
from datetime import date, datetime, timedelta

from . import amt, sessions, vp
from .daily_levels import KEPT_DAYS, Source, levels_root
from .journal_stats import trade_date
from .levels import level_set

log = logging.getLogger(__name__)
MIN = 60_000
ADR_DAYS, ADR_LEAST, ADR_BACK = 14, 5, 45   # full sessions averaged, the fewest that will do, calendar days looked back
WHOLE = 0.85                                # of the prior regular session's minutes stored, for its levels
OFF_TICKS = 4                               # a fill further outside its minute's bar is another contract month's (journal.excursions)
NONE = {"state": "none", "why": "", "name": None, "price": None, "dist": None, "pct": None, "touched": None, "from": None,
        "act": None, "on": None, "src": None, "seen": None, "date": None, "bars": None, "band": None}


def nearest(price: float, lines: list[tuple[str, float]]) -> tuple[str, float]:
    """The level nearest a price; of two as near, the first in the set's order (P, R1.., S1..)."""
    return min(lines, key=lambda x: round(abs(price - x[1]), 9))


def _ms(day: date, hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return int(datetime(day.year, day.month, day.day, h, m, tzinfo=sessions.CT).timestamp() * 1000)


class Matcher:
    """One report's matching, on its thread's own read-only connection: never DailyLevels.as_of or kept() here, which read
    the event loop's (sqlite raises, they catch it, and every trade would silently have no levels). What it works out for a
    day is kept for the next trade of that day."""

    def __init__(self, db: sqlite3.Connection, instruments: dict, rolls: dict[str, list[int]], settings: dict, daily=None):
        self.db, self.instruments, self.rolls, self.daily = db, instruments, rolls, daily
        self.at, self.react, self.near = settings["at"], settings["react"], settings["near"]
        self.window = int(settings["within"]) * MIN
        self._ranges: dict[tuple, float | None] = {}
        self._adr: dict[tuple, float | None] = {}
        self._prior: dict[tuple, tuple | None] = {}

    # --- the levels known at the entry -----------------------------------------------------------------------------------
    def known(self, sym: str, ts: int) -> tuple[dict | None, str]:
        """The day's levels as the app had them at ts: {"lines", "src", "seen", "date"}, or None with the reason: "none"
        kept that day, or "early" (that day's were not out yet: the chart showed an older day's)."""
        day = trade_date(ts)
        inst = self.instruments.get(sym) or self.instruments.get(levels_root(sym))
        last = sessions.fold_trade_date(day, inst.calendar if inst else None)   # a holiday halt's session: the next day's too
        row = next((r for s in dict.fromkeys((sym, levels_root(sym))) if (r := self._row(s, ts, day, last))), None)
        got, why = None, "none"
        if row is not None and (got := self._set(sym, row)) and got["date"] < day.isoformat():
            got, why = None, "early"
        return got, "" if got else why

    def _row(self, sym: str, ts: int, day: date, last: date):
        return self.db.execute(
            "SELECT date, seen, origin, source, levels FROM levels_kept WHERE symbol=? AND seen<=? AND date>=? AND date<=? "
            "ORDER BY seen DESC LIMIT 1", (sym, ts, (day - timedelta(days=KEPT_DAYS)).isoformat(), last.isoformat())).fetchone()

    @staticmethod
    def _set(sym: str, row) -> dict | None:
        """A kept version as a set; None for a row of none, or one without a pivot."""
        try:
            levels = [amt.Level(str(n), float(p), int(k)) for n, p, k in json.loads(row["levels"])]
            ls = level_set(sym, levels, datetime.strptime(row["date"], "%Y-%m-%d"), Source(origin=row["origin"], where=row["source"]))
        except (ValueError, TypeError):
            return None
        return ls and {"lines": ls.lines(), "src": row["origin"], "seen": row["seen"], "date": row["date"]}

    # --- the bars --------------------------------------------------------------------------------------------------------
    def bars_at(self, sym: str, ts: int, price: float) -> tuple[str | None, str]:
        """The symbol whose stored bars the entry is matched on: its own, else its parent's (MES: ES), with a bar in the
        entry's minute or the minute either side (a clock a second off). None with the reason: no "data", or another
        "contract" month's (the price is in none of them)."""
        minute = ts - ts % MIN
        for s in dict.fromkeys((sym, levels_root(sym))):
            inst = self.instruments.get(s)
            rows = inst and self.db.execute("SELECT l, h FROM bars_1m WHERE symbol=? AND t>=? AND t<=?", (s, minute - MIN, minute + MIN)).fetchall()
            if rows:
                off = OFF_TICKS * inst.tick_size
                return (s, "") if any(lo - off <= price <= hi + off for lo, hi in rows) else (None, "contract")
        return None, "data"

    def _rolled(self, sym: str, after: int, before: int, whole: bool = False) -> bool:
        """The bars switched contract month inside (after, before) (whole: `before` itself counts too)."""
        return any(after < r < before or (whole and r == before) for r in self.rolls.get(sym, ()))

    def _range(self, sym: str, day: date) -> float | None:
        """A full session's high less its low (17:00 to 16:00 CT, traded in its first hour and its last), else None: a halt,
        an early close, a hole, or a contract roll inside it."""
        key = (sym, day)
        if key not in self._ranges:
            a = sessions.day_open(day)
            b = a + sessions.SESSION_MS
            one = "SELECT 1 FROM bars_1m WHERE symbol=? AND t>=? AND t<? LIMIT 1"
            full = not self._rolled(sym, a, b) and all(self.db.execute(one, (sym, x, x + sessions.HOUR_MS)).fetchone()
                                                       for x in (a, b - sessions.HOUR_MS))
            hi, lo = self.db.execute("SELECT MAX(h), MIN(l) FROM bars_1m WHERE symbol=? AND t>=? AND t<?", (sym, a, b)).fetchone() if full else (None, None)
            self._ranges[key] = None if hi is None else hi - lo
        return self._ranges[key]

    def adr(self, sym: str, day: date) -> float | None:
        """The average day's range before `day`: of its last ADR_DAYS full sessions; None with fewer than ADR_LEAST."""
        key = (sym, day)
        if key not in self._adr:
            got = []
            for i in range(1, ADR_BACK + 1):
                d = day - timedelta(days=i)
                r = self._range(sym, d) if d.weekday() < 5 else None
                if r is not None:
                    got.append(r)
                    if len(got) == ADR_DAYS:
                        break
            self._adr[key] = sum(got) / len(got) if len(got) >= ADR_LEAST and sum(got) > 0 else None
        return self._adr[key]

    # --- the prior day's levels ----------------------------------------------------------------------------------------------
    def prior(self, sym: str, day: date) -> tuple[int, list[tuple[str, float]]] | None:
        """(its regular open, [(high, low, close, POC, VAH, VAL and their prices)]) of the last day before `day` with a
        settlement (an early close is one, a holiday halt is not, as daily bars fold it), over its regular hours; None
        without regular hours or with under WHOLE of its minutes stored."""
        key = (sym, day)
        if key not in self._prior:
            self._prior[key] = self._prior_day(sym, day)
        return self._prior[key]

    def _prior_day(self, sym: str, day: date):
        inst, off = self.instruments[sym], sessions.holidays()
        if not inst.rth:
            return None
        d = day - timedelta(days=1)
        while d.weekday() > 4 or off.get(d, {}).get("closed") or sessions.holiday_halt(d, inst.calendar):
            d -= timedelta(days=1)
        start = _ms(d, inst.rth[0])
        end = sessions.first_closure(start, _ms(d, inst.rth[1]), inst.calendar)
        rows = self.db.execute("SELECT t, o, h, l, c, v FROM bars_1m WHERE symbol=? AND t>=? AND t<? ORDER BY t", (sym, start, end)).fetchall()
        if not rows or len(rows) < WHOLE * (end - start) / MIN:
            return None
        p = vp.MinuteProfile((d, d), start, False, inst.tick_size, False, 1, 70.0, True)   # one-tick rows, the value area's 70%
        for i, (t, o, h, lo, c, v) in enumerate(rows):
            p.upsert(i, lo, h, v or 0, c >= o, t)
        s = p.snapshot()
        out = [("high", max(r["h"] for r in rows)), ("low", min(r["l"] for r in rows)), ("close", rows[-1]["c"])]
        if s.get("total"):
            out += [("POC", s["poc"]), ("VAH", s["vah"]), ("VAL", s["val"])]
        return start, out

    # --- one trade -------------------------------------------------------------------------------------------------------------
    def match(self, t: dict) -> dict:
        sym, ts, px = t["symbol"], t["entry_ts"], t["first_price"]
        if t["from_position"]:   # the app did not see the entry
            return {**NONE, "why": "position"}
        known, why = self.known(sym, ts)
        if known is None:
            return {**NONE, "why": why}
        had = {k: known[k] for k in ("src", "seen", "date")}
        bars, why = self.bars_at(sym, ts, px)
        adr = self.adr(bars, trade_date(ts)) if bars else None
        if adr is None:
            return {**NONE, **had, "bars": bars, "why": why or "range"}
        side, eps, lines = 1 if t["side"] == "long" else -1, 1e-9 * max(1.0, abs(px)), known["lines"]
        w = self.at / 100 * adr
        name, level = nearest(px, lines)
        state, touched = "away", None
        if abs(px - level) <= w + eps:
            state = "touch"
        elif self.react > 0:
            got = self._reaction(bars, ts, px, side, w, self.react / 100 * adr, eps, lines)
            if got:
                state, (name, level, touched) = "after", got
        out = {**NONE, **had, "bars": bars, "state": state, "name": name, "price": level, "dist": round(px - level, 10) + 0.0,
               "pct": round(100 * abs(px - level) / adr, 6), "touched": touched, "band": round(w, 6)}
        if state == "away":
            return out
        came = self._came_from(bars, ts, ts if touched is None else touched, level, 2 * w, eps)
        out["from"] = {1: "above", -1: "below"}.get(came)
        out["act"] = "unclear" if not came else "fade" if side == came else "with"
        prior = self.prior(bars, trade_date(ts))
        if prior and not self._rolled(bars, prior[0], ts, whole=True):   # else another contract's prices
            out["on"] = [[k, round(level - x, 10) + 0.0] for k, x in prior[1] if abs(level - x) <= self.near / 100 * adr + eps]
        return out

    def _reaction(self, sym: str, ts: int, px: float, side: int, w: float, reach: float, eps: float, lines) -> tuple | None:
        """The level a trade reacts from, (name, price, when it was touched): of the levels within reach that the trade goes
        away from, the one touched last (of two at once the nearer) in the window before the entry: in the entry minute's
        own trades before it, else in a finished 1-minute bar."""
        cand = [(n, x) for n, x in lines if abs(px - x) <= reach + eps and (px - x) * side > 0]
        if not cand:
            return None
        minute = ts - ts % MIN
        lo, hi = self.db.execute("SELECT MIN(price), MAX(price) FROM ticks WHERE symbol=? AND ts>=? AND ts<?", (sym, minute, ts)).fetchone()
        spans = [(minute, lo, hi)] if lo is not None else []
        spans += self.db.execute("SELECT t, l, h FROM bars_1m WHERE symbol=? AND t>=? AND t<=? ORDER BY t DESC", (sym, ts - self.window, ts - MIN)).fetchall()
        for t, lo, hi in spans:
            hit = [(n, x) for n, x in cand if lo <= x + w + eps and hi >= x - w - eps]
            if hit:
                return (*nearest(px, hit), t)
        return None

    def _came_from(self, sym: str, ts: int, at: int, level: float, far: float, eps: float) -> int:
        """The side of the level price came from by `at` (the touch): 1 above, -1 below, by its last close at least `far` away;
        0 with none back to the open of the session before the entry's, or the last contract roll."""
        rolls = self.rolls.get(sym, [])
        k = bisect_right(rolls, at)
        since = max(sessions.previous_session_start(sessions.session_start(ts)), rolls[k - 1] if k else 0)
        row = self.db.execute("SELECT c FROM bars_1m WHERE symbol=? AND t>=? AND t<=? AND (c>=? OR c<=?) ORDER BY t DESC LIMIT 1",
                              (sym, since, at - MIN, level + far - eps, level - far + eps)).fetchone()
        return 0 if row is None else 1 if row[0] > level else -1
