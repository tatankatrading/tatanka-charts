"""The rules of the order flow alerts: what each of the seven types watches, worked out from trades and stored 1-minute
bars exactly as the chart draws it. No server, no clock of its own and no database write in here: a run (RUNS: one for each
type) is fed trades and gives the hits they make. flow_alerts.py feeds it and sends them.

One run is used three ways, which is what makes them agree: its history load (hits dropped), live (hits sent) and "Try it
on recent trades" (hits shown).

- Bars are the chart's own (bars.Series), fed the same trades in the same order. Rows, imbalances, stacks and where a zone
  ends are twins of footprint.compute and of web/studies.js (fpGroups, fpIsImb, fpImbalances, fpRuns, fpZoneEnd), held to
  them by tests (test_flow_rules.py). Big trades are store.big_trades'.
- A bar is judged when a trade opens a later one, or by the clock when none comes: GRACE_MS after its end by the feed's own
  time (flow_alerts.feed_now), never the server's clock, which can be seconds ahead of the trades. The clock only judges:
  the bar stays the forming one until a trade opens the next, so a trade of it that comes after all is in it, and it is
  judged once more unless it was told. judge() changes nothing but `told`; commit() is the only place where a finished bar
  changes what the next ones are measured by.
- A trade with no side counts as neither side everywhere but in the footprint's rows, where it takes the tick rule, as the
  chart's footprint gives it one."""
import math
import time
from collections import deque

from . import sessions, ta
from .bars import make_series, parse_spec
from .footprint import tick_rule_start
from .ind_alerts import met
from .models import Bar, Marked
from .replay import hours_end
from .store import iter_bars_1m, iter_ticks_back, iter_ticks_range
from .studies import RthClock

GRACE_MS = 5_000       # a bar that is over with no later trade is judged by the clock this long after its end...
STALE_MS = 120_000     # ...unless the last trade is older than this at its end: the feed stopped, the bar lacks trades
PRINT_MS = 500         # a big trade's fills with no later trade are told after this...
SECOND_MS = 1_500      # ...those stamped on a whole second after this (a feed that stamps by the second goes on sending them)
LATE_MS = 30_000       # a hit older than this is not sent; a history load leaves a bar over for less to the live clock
UNSIDED = 0.25         # with more of the session's volume than this without a side, its cumulative delta is not used
MIN_DAYS = 5           # the usual volume needs this many days of that bar (all of them when fewer are asked)
MOST_HITS = 20_000     # what a "Try it" counts up to
HELD = "held"          # a zone whose wait held its alert back: it counts again from the next time price has left it
SIDES = {"any": (1, -1), "buy": (1,), "sell": (-1,)}


# ---- the footprint's rules: the twins of web/studies.js fpGroups, fpIsImb, fpImbalances and fpRuns ------------------------
def grouped(rows: dict, k: int) -> dict:
    """A bar's rows {price index: [bid, ask]} in groups of k ticks, {index // k: [bid, ask]}."""
    out = {}
    for pi, r in rows.items():
        g = out.get(pi // k)
        if g is None:
            out[pi // k] = [r[0], r[1]]
        else:
            g[0] += r[0]
            g[1] += r[1]
    return out


def is_imb(strong, weak, s: dict) -> bool:
    return strong > 0 and (weak > 0 or s["empty"]) and strong * 100 >= s["ratio"] * weak and strong - weak >= s["min_diff"]


def imbalances(groups: dict, s: dict) -> tuple[set, set]:
    """The rows bought (their ask against the bid a row below) and sold (their bid against the ask a row above); a row with
    no trades is 0 and 0, the bar's lowest has none below it, its highest none above."""
    if not groups:
        return set(), set()
    lo, hi, none = min(groups), max(groups), (0, 0)
    buy, sell = set(), set()
    for g, (bid, ask) in groups.items():
        if g > lo and is_imb(ask, groups.get(g - 1, none)[0], s):
            buy.add(g)
        if g < hi and is_imb(bid, groups.get(g + 1, none)[1], s):
            sell.add(g)
    return buy, sell


def stretches(gs, n: int) -> list[tuple[int, int]]:
    """The stretches of n or more numbers in a row, each (first, last), lowest first."""
    gs, out, a = sorted(gs), [], 0
    while a < len(gs):
        b = a + 1
        while b < len(gs) and gs[b] == gs[b - 1] + 1:
            b += 1
        if b - a >= n:
            out.append((gs[a], gs[b - 1]))
        a = b
    return out


def stacks(rows: dict, s: dict) -> list[tuple[int, int, int]]:
    """[(side, lowest price index, highest price index)] of a bar's rows, as fpZones finds them."""
    k = s["rows"]
    buy, sell = imbalances(grouped(rows, k), s)
    return [(side, a * k, b * k + k - 1) for side, gs in ((1, buy), (-1, sell)) for a, b in stretches(gs, s["stack"])]


def pct_of(d, v) -> int | None:
    """Delta % as the footprint's statistics row writes it (JavaScript's Math.round: a half goes up)."""
    return math.floor(100 * d / v + 0.5) if v else None


# ---- where and when a run tells of a hit ----------------------------------------------------------------------------------
def nearest(lines, lo: float, hi: float, ticks: int, tick: float) -> list | None:
    """The line of [(name, price)] within `ticks` of lo..hi (a trade's price twice, or a bar's low and high) that is nearest
    to it, as [name, price, ticks away]; of two as near the first. None: none is."""
    best = None
    for name, x in lines:
        d = max(lo - x, x - hi, 0.0)
        if d <= ticks * tick + tick * 0.01 and (best is None or d < best[0] - tick * 0.01):
            best = (d, name, x)
    return None if best is None else [best[1], best[2], round(best[0] / tick)]


class Where:
    """What a run tells of: only in regular hours (params tell), only near a price or a daily level (near). `lines`: the
    levels as they are now, set by the server, for the bars and trades from `lines_from` on (before it they were another
    day's)."""

    def __init__(self, p: dict, inst):
        near = p.get("near")
        self.p, self.inst = p, inst
        self.lines, self.lines_from = ([(None, near["price"])] if near and "price" in near else []), 0
        self.hours = RthClock(inst.rth) if p.get("tell") == "rth" and inst.rth else None

    def take(self, p: dict):
        """Its params with another re-arm distance, expiry or how often: it goes on as it is."""
        self.p = p

    def told_at(self, ts: int) -> bool:
        return self.hours is None or self.hours.day(ts) is not None

    def near(self, t: int, lo: float, hi: float) -> dict | None:
        """{} with no such rule, {"near": [name, price, ticks away]}, or None: not near one."""
        near = self.p.get("near")
        if not near:
            return {}
        got = nearest(self.lines, lo, hi, near["ticks"], self.inst.tick_size) if t >= self.lines_from else None
        return None if got is None else {"near": got}


# ---- the chart's own bars, each with its footprint's rows ------------------------------------------------------------------
class FlowBars:
    """A chart's bars (bars.Series) with the forming one's rows, {price index: [bid, ask]}, as footprint.compute has them."""

    def __init__(self, spec: str, inst, rth_only: bool, rows: bool):
        self.series = make_series(parse_spec(spec), inst.tick_size, inst.decimals, 3, inst.rth, studies=False,
                                  rth_only=rth_only, group=inst.calendar)
        self.tick, self.want = inst.tick_size, rows
        self.cur, self.cur_v, self.rows = None, 0, {}   # the forming bar, its volume as last seen, its rows
        self.got = ()                                   # the bars the last trade went into (one print can finish several)
        self.px, self.side = None, 1                    # the tick rule: the last price and side

    def rule(self, tk) -> int:
        """The trade's side, or the tick rule's for one with none: for the rows only."""
        side = tk.side
        if not side:
            px = self.px
            side = 1 if px is None or tk.price > px else -1 if tk.price < px else self.side
        self.px, self.side = tk.price, side
        return side

    def feed(self, tk):
        """The bars this trade closed, [(bar, its rows)], oldest first (nearly always none)."""
        side = self.rule(tk) if self.want else 0
        got = self.got = self.series.on_tick(tk)
        if not got:
            return ()
        b = got[-1]
        if b is self.cur:
            if side:
                self.add(tk.price, side, tk.size)
            self.cur_v = b.v
            return ()
        out = []
        for b in got:
            if b is not self.cur:
                if self.cur is not None:
                    out.append((self.cur, self.rows))
                self.cur, self.cur_v, self.rows = b, 0, {}
            n = b.v - self.cur_v                        # what of the print this bar took
            if n and self.want:
                self.add(tk.price, side, n)
            self.cur_v = b.v
        return out

    def add(self, price: float, side: int, n: int):
        i = round(price / self.tick)
        r = self.rows.get(i)
        if r is None:
            r = self.rows[i] = [0, 0]
        r[0 if side < 0 else 1] += n


# ---- a run on bars -------------------------------------------------------------------------------------------------------
class BarRun(Where):
    """An alert on bars. A hit is a dict: `at` when it happened (its bar's end, or the trade's time), `t` its bar's open,
    `seq` its bar, `side` 1, -1 or 0, `val` the number that made it, `closed` made at a bar's close, and what its type adds."""
    ROWS = False   # it needs each bar's rows, so every trade of its history
    EACH = False   # it looks at each trade, not at closes only (as an intrabar one does)

    def __init__(self, p: dict, inst, roll: int = 0):
        super().__init__(p, inst)
        self.roll = roll                                # when the symbol last rolled to another contract (ms), or 0
        self.spec, self.rth = parse_spec(p["spec"]), bool(p.get("rth") and inst.rth)
        self.fb = FlowBars(p["spec"], inst, self.rth, self.ROWS)
        self.sessions = sessions.SessionClock()
        self.b = None                                   # the forming bar as of the trade looked at
        self.day = self.told = None                     # the session (its open); the last bar told (its seq)
        self.steps = self.EACH or p.get("on") == "bar"
        self.looked, self.last_ts = None, 0             # the bar the clock looked at (its seq, its volume); the last trade's time
        self._end = (None, 0)

    def end(self, b) -> int:
        """When the bar is over at the latest: a time bar's length, 16:00 CT, the RTH close, a holiday's early close."""
        if self._end[0] != b.t:
            e = hours_end(b.t, self.inst, self.rth)
            self._end = (b.t, min(e, b.t + self.spec.size * 1000) if self.spec.kind == "time" else e)
        return self._end[1]

    def minute(self, m: Bar, ticks=()) -> list[dict]:
        """History: a stored 1-minute bar and its trades (none given: the run needs none, or none are stored)."""
        out, fb = [], self.fb
        got = fb.series.on_bar(m)
        if not got:                                     # outside an RTH chart's hours: only the tick rule goes on
            for tk in ticks:
                fb.rule(tk)
            return out
        b = got[-1]
        if b is not fb.cur:
            if fb.cur is not None:
                out += self._closed(fb.cur, fb.rows, m.t)
            fb.cur, fb.rows = b, {}
            self._day(b)
            self.sofar = Bar(b.t, m.o, -math.inf, math.inf, m.o, seq=b.seq)
        self.b = self.sofar                             # on_bar put the whole minute in fb.cur: this one goes trade by trade
        fb.got = (self.b,)
        if not ticks:
            self.b.merge(m)
            self.gap(m)
        for tk in ticks:
            side = fb.rule(tk)
            self.b.add(tk.price, tk.size, tk.side)
            if self.ROWS:
                fb.add(tk.price, side, tk.size)
            out += self.step(tk)
        fb.cur_v, self.last_ts = b.v, m.t + 59_999
        return out

    def trade(self, tk, live: bool = True):
        fb = self.fb
        if self.rth and not fb.series.in_hours(tk.ts):  # in no bar (an RTH chart's night)
            fb.rule(tk)
            return ()
        self.last_ts, was = tk.ts, fb.cur
        closed = fb.feed(tk)
        if not closed and was is self.b and was is fb.cur and was is not None:   # nearly always: one more trade of its bar
            return self.step(tk) if self.steps else ()
        out = []
        for b, rows in closed:
            out += self._closed(b, rows, tk.ts)
        self.b = fb.cur
        if self.b is not None:
            if self.b is not was:
                self._day(self.b)
            out += self.step(tk)
        return out

    def clock(self, now: int) -> list[dict]:
        """Every half second, with the feed's time: a bar that is over with no later trade to close it (the 16:00 close, a
        quiet market) is judged as it stands, and again when a trade of it still comes, unless it was told."""
        b = self.fb.cur
        if b is None or self.looked == (b.seq, b.v) or now < (e := self.end(b)) + GRACE_MS or self.last_ts < e - STALE_MS:
            return []
        self.looked = (b.seq, b.v)
        return self.judge(b, self.fb.rows, e)

    def _closed(self, b, rows: dict, ts: int) -> list[dict]:
        """A later bar opened (at ts): the bar judged, and what the next ones are measured by carried on."""
        self._day(b)
        e = self.end(b)
        out = self.judge(b, rows, e if self.spec.kind == "time" else min(e, ts))
        self.commit(b, rows)
        return out

    def _day(self, b):
        day = self.sessions.locate(b.t)
        if day != self.day:
            self.day = day
            self.session()

    def hit(self, b, at: int, side: int, val, closed: bool = True, **more) -> list[dict]:
        """A bar's hit, once a bar, unless a roll falls in it (half one contract's, half the other's), it is outside the hours
        to tell in (a bar's close counts by its last moment) or not near a level. One of the last two leaves the bar untold:
        an intrabar run looks again on its next trade."""
        if self.told == b.seq or b.t < self.roll < at or not self.told_at(at - 1 if closed else at):
            return []
        near = self.near(b.t, b.l, b.h)
        if near is None:
            return []
        self.told = b.seq
        return [{"t": b.t, "at": at, "seq": b.seq, "side": side, "val": val, "closed": closed, **near, **more}]

    # What each run fills in: a session opens; a bar is over (at: when), judged with nothing changed but `told`; the bar is
    # done, carried on; a trade in the forming bar self.b; a stored minute with no trades; another contract from `ms` on
    def session(self): ...
    def judge(self, b, rows: dict, at: int): return []
    def commit(self, b, rows: dict): ...
    def step(self, tk): return ()
    def gap(self, m: Bar): ...

    def rolled(self, ms: int):
        self.roll = ms


class Stack(BarRun):
    """A stacked imbalance formed, at its bar's close. One hit a bar, with every zone of the sides asked."""
    ROWS = True
    last = None   # the last one found, (its bar's open, [(side, low, high)]): the Alerts tab's now line

    def judge(self, b, rows, at):
        if self.told == b.seq:
            return []
        z = [x for x in stacks(rows, self.p) if x[0] in SIDES[self.p["side"]]]
        if not z:
            return []
        t, sides = self.inst.tick_size, {x[0] for x in z}
        out = self.hit(b, at, sides.pop() if len(sides) == 1 else 0, len(z), lo=min(x[1] for x in z) * t,
                       hi=max(x[2] for x in z) * t, zones=z, v=b.v, unsided=b.v - b.bv - b.sv)
        if out:
            self.last = (b.t, z)
        return out


class Zone:
    """A stacked zone still open: its bar, its side, its lowest and highest price index, and whether price coming into it
    counts (armed: True, False, HELD, or None until the first trade after its bar)."""
    __slots__ = ("t", "seq", "side", "lo", "hi", "armed")

    def __init__(self, b, side: int, lo: int, hi: int):
        self.t, self.seq, self.side, self.lo, self.hi, self.armed = b.t, b.seq, side, lo, hi, None


class Return(BarRun):
    """Price back in a stacked zone still open: the zones of this session and the one before. A hit's `by` counts the trades
    that made any: several zones one trade came back to are one message."""
    ROWS = EACH = True
    by = 0

    def __init__(self, p, inst, roll=0):
        super().__init__(p, inst, roll)
        self.zones: list[Zone] = []
        self.prev = self.quiet = None                   # the last price (index); the prices between which nothing can change
        self.days = deque(maxlen=2)

    def session(self):
        self.days.append(self.day)
        self.zones = [z for z in self.zones if z.t >= self.days[0]]
        self.prev = self.quiet = None                   # a zone jumped over at the open is not one price came back to

    def commit(self, b, rows):
        if b.t >= self.roll:
            new = [Zone(b, *z) for z in stacks(rows, self.p) if z[0] in SIDES[self.p["side"]]]
            if new:
                self.zones, self.quiet = self.zones + new, None

    def rolled(self, ms):
        self.roll, self.zones, self.quiet = ms, [], None

    def take(self, p):
        self.p, self.quiet = p, None

    def hold(self, z: Zone):
        """The zone's wait (Once every N minutes) held its alert back: it counts again once price has left it."""
        z.armed, self.quiet = HELD, None

    def _over(self, z: Zone):
        """The first later bar the last trade is in whose range has the zone in it: where one that ends when touched ends."""
        t = self.inst.tick_size
        return next((b for b in self.fb.got if b.seq > z.seq and round(b.l / t) <= z.hi and round(b.h / t) >= z.lo), None)

    def _drop(self, z: Zone):
        self.zones.remove(z)

    def _back(self, tk, z: Zone, through: bool) -> list[dict]:
        if not self.told_at(tk.ts):
            return []
        t = self.inst.tick_size
        return [{"t": self.b.t, "at": tk.ts, "seq": self.b.seq, "side": z.side, "val": tk.price, "closed": False,
                 "price": tk.price, "lo": z.lo * t, "hi": z.hi * t, "zone": z, "through": through}]

    def gap(self, m):
        t = self.inst.tick_size
        lo, hi = round(m.l / t), round(m.h / t)
        for z in list(self.zones):
            if lo <= z.hi and hi >= z.lo:
                z.armed = False
            if self._over(z) if self.p["extend"] == "touch" else (lo < z.lo if z.side > 0 else hi > z.hi):
                self._drop(z)
        self.prev, self.quiet = round(m.c / t), None

    def step(self, tk):
        px, q = round(tk.price / self.inst.tick_size), self.quiet
        if q is not None and q[0] < px < q[1]:
            self.prev = px
            return ()
        prev, out, touch, rearm = self.prev, [], self.p["extend"] == "touch", self.p["rearm_ticks"]
        self.prev = px
        lo, hi = -math.inf, math.inf
        for z in list(self.zones):
            inside = z.lo <= px <= z.hi
            if touch:                                   # ends at the first later bar that trades at any of its prices
                if self._over(z):
                    if z.armed:
                        out += self._back(tk, z, not inside)
                    self._drop(z)
                    continue
                z.armed = True
            else:                                       # ends once price trades past its far side
                past = px < z.lo if z.side > 0 else px > z.hi
                if z.armed is None:                     # the first trade after its bar: only where price is
                    z.armed = not inside
                elif z.armed == HELD:
                    z.armed = HELD if inside else True
                elif z.armed:
                    if inside or (prev is not None and min(prev, px) < z.lo and max(prev, px) > z.hi):
                        z.armed = False
                        out += self._back(tk, z, past)
                elif (px - z.hi if z.side > 0 else z.lo - px) >= rearm:
                    z.armed = True
                if past:
                    self._drop(z)
                    continue
            # the open interval of prices around this one inside which this zone can't change; `quiet` is where they all meet
            if z.armed == HELD:
                a, c = px, px
            elif z.armed:
                a, c = (z.hi, math.inf) if px > z.hi else (-math.inf, z.lo)
            elif z.side > 0:
                a, c = z.lo - 1, z.hi + rearm
            else:
                a, c = z.lo - rearm, z.hi + 1
            lo, hi = max(lo, a), min(hi, c)
        self.quiet = (lo, hi)
        if out:
            self.by += 1
            for h in out:
                h["by"] = self.by
        return out


class CumRun(BarRun):
    """The session's cumulative delta at each bar's close, from 0 at its first bar (web/ta.js CvdRun, Each session)."""
    cum = vol = unsided = n = 0

    def session(self):
        self.cum = self.vol = self.unsided = self.n = 0

    def add(self, b):
        self.cum += b.bv - b.sv
        self.vol += b.v
        self.unsided += b.v - b.bv - b.sv
        self.n += 1

    def no_side(self, b=None) -> float:
        """The share of the session's volume so far that had no side, a bar's own with it (b)."""
        v, u = (b.v, b.v - b.bv - b.sv) if b is not None else (0, 0)
        return (self.unsided + u) / (self.vol + v) if self.vol + v else 0.0


class Delta(CumRun):
    """A bar's delta (buys less sells, trades with a side only) or delta % at or past a number. (The session's sums only say
    whether the feed sends sides.)"""

    def value(self, b):
        d = b.bv - b.sv
        return d if self.p["unit"] == "contracts" else pct_of(d, b.v) if b.v >= self.p["min_vol"] else None

    def check(self, b, at, closed):
        x, n, op = self.value(b), self.p["n"], self.p["op"]
        if x is None or not ((op != "down" and x >= n) or (op != "up" and x <= -n)):
            return []
        return self.hit(b, at, 1 if x > 0 else -1, x, closed, d=b.bv - b.sv, v=b.v)

    def judge(self, b, rows, at):
        return self.check(b, at, True)

    def commit(self, b, rows):
        self.add(b)

    def step(self, tk):
        return self.check(self.b, tk.ts, False) if self.p["on"] == "bar" else ()


class Cvd(CumRun):
    """Cumulative delta crossing, above or below a value or its own average of the session's bars."""
    was, avg = (0, None), None

    def session(self):
        super().session()
        a = self.p["against"]
        self.avg = None if "value" in a else (ta.Sma if a["avg"] == "sma" else ta.Ema)(a["len"])
        self.was = (0, a.get("value"))                  # it starts the session at 0

    def other(self, c, commit):
        """What it is held against at a bar's close: the value, or the average, from bar `len` of the session on."""
        a = self.p["against"]
        if self.avg is None:
            return a["value"]
        x = self.avg.step(c, commit)
        return x if self.n + (0 if commit else 1) >= a["len"] else None   # (self.n counts the bar once committed)

    def check(self, b, at, now, closed):
        side = met(self.p["direction"], self.was, now)
        if side is None or self.no_side(b) > UNSIDED:
            return []
        return self.hit(b, at, 1 if side == "above" else -1, now[0], closed, other=now[1])

    def judge(self, b, rows, at):
        c = self.cum + b.bv - b.sv
        return self.check(b, at, (c, self.other(c, False)), True)

    def commit(self, b, rows):
        self.add(b)
        self.was = (self.cum, self.other(self.cum, True))

    def step(self, tk):
        if self.p["on"] != "bar":
            return ()
        c = self.cum + self.b.bv - self.b.sv
        return self.check(self.b, tk.ts, (c, self.other(c, False)), False)


class Div(CumRun):
    """A new session high (low) with no new high (low) of cumulative delta, at the bar's close."""
    hi = lo = None
    top = bot = 0

    def session(self):
        super().session()
        self.hi = self.lo = None                        # (price index, that bar's number in the session)
        self.top = self.bot = 0                         # cumulative delta's own at the closes, from 0 at the open

    def judge(self, b, rows, at):
        if self.told == b.seq or self.hi is None or self.no_side(b) > UNSIDED or self.roll >= self.day:
            return []
        t, i, side, back = self.inst.tick_size, self.n, self.p["side"], self.p["back"]
        h, l, c, was = round(b.h / t), round(b.l / t), self.cum + b.bv - b.sv, self.told
        up = side != "low" and h > self.hi[0] and i - self.hi[1] >= back and c <= self.top
        dn = side != "high" and l < self.lo[0] and i - self.lo[1] >= back and c >= self.bot
        out = self.hit(b, at, -1, h * t, price=h * t, d=c, was=self.top) if up else []
        if dn:
            if out:                                     # an outside bar can do both: two hits of one bar
                self.told = was
            out += self.hit(b, at, 1, l * t, price=l * t, d=c, was=self.bot)
        return out

    def commit(self, b, rows):
        t, i = self.inst.tick_size, self.n
        h, l = round(b.h / t), round(b.l / t)
        self.add(b)
        if self.hi is None or h >= self.hi[0]:
            self.hi = (h, i)
        if self.lo is None or l <= self.lo[0]:
            self.lo = (l, i)
        self.top, self.bot = max(self.top, self.cum), min(self.bot, self.cum)


class Vol(BarRun):
    """A bar's volume at least `mult` times the usual for its time of day (ta.RelVol: the chart's Rel. volume)."""

    def __init__(self, p, inst, roll=0):
        super().__init__(p, inst, roll)
        self.rel, self.slot = ta.RelVol(p["days"]), (None, None)

    def usual(self, b) -> tuple[float, int]:
        """The mean volume of that bar of the day over the days stored, and how many those are."""
        if self.slot[0] != b.t:
            past = self.rel.seen.get(ta.clock_minute(b.t) * 60, [])
            self.slot = (b.t, (sum(past) / len(past) if past else 0, len(past)))
        return self.slot[1]

    def needs(self) -> int:
        return min(MIN_DAYS, self.p["days"])

    def check(self, b, at, closed):
        avg, n = self.usual(b)
        if n < self.needs() or not avg or b.v / avg < self.p["mult"]:
            return []
        return self.hit(b, at, 0, b.v / avg, closed, v=b.v, usual=avg, days=n)

    def judge(self, b, rows, at):
        return self.check(b, at, True)

    def commit(self, b, rows):
        self.rel.step(b)

    def step(self, tk):
        return self.check(self.b, tk.ts, False) if self.p["on"] == "bar" else ()


# ---- big trades: no bars ---------------------------------------------------------------------------------------------------
class Big(Where):
    """Fills in the same millisecond on the same side are one trade, as store.big_trades and the bubbles have them. Told at
    the first trade with another time, so with its whole size, or by the clock when none comes."""

    def __init__(self, p, inst, roll=0):
        super().__init__(p, inst)
        self.ts, self.open = 0, {}                      # the millisecond traded in; side -> [price x size, size, fills, told]

    def trade(self, tk, live: bool = True):
        if not live or type(tk) is Marked:              # sent late, or a catch-up's old trades stamped as of now
            return ()
        out = ()
        if tk.ts != self.ts:
            out = self.tell() if self.open else ()
            self.ts, self.open = tk.ts, {}
        g = self.open.get(tk.side)
        if g is None:
            self.open[tk.side] = [tk.price * tk.size, tk.size, 1, False]
        else:
            g[0] += tk.price * tk.size
            g[1] += tk.size
            g[2] += 1
        return out

    def clock(self, now: int):
        return self.tell() if self.open and now >= self.ts + (PRINT_MS if self.ts % 1000 else SECOND_MS) else ()

    def wanted(self, side: int, size: int) -> bool:
        return size >= self.p["min"] and (self.p["side"] == "any" or side in SIDES[self.p["side"]])

    def one(self, ts: int, side: int, px: float, size: int, fills: int) -> dict | None:
        """The hit of one whole trade, or None: another side, too small, outside the hours, not near a level."""
        if not self.wanted(side, size) or not self.told_at(ts):
            return None
        px = self.inst.round(px)
        near = self.near(ts, px, px)
        return None if near is None else {"t": ts, "at": ts, "seq": None, "side": side, "val": size, "closed": False,
                                          "price": px, "n": fills, **near}

    def tell(self) -> list[dict]:
        out = []
        for side, g in self.open.items():
            if not g[3] and g[1] and (h := self.one(self.ts, side, g[0] / g[1], g[1], g[2])) is not None:
                g[3] = True
                out.append(h)
        return out

    def rolled(self, ms: int): ...


RUNS = {"big": Big, "stack": Stack, "zone": Return, "delta": Delta, "cvd": Cvd, "div": Div, "vol": Vol}


# ---- a run's history: in a worker process (workers.run("study", flow.load, ...)) -------------------------------------------
def zone_key(z: Zone) -> tuple:
    """What names a zone through a restart: its bar's open, its side, its prices."""
    return z.t, z.side, z.lo, z.hi


def load(db_path, run: BarRun, symbol: str, since: int, split: int, cutoff: int, trades: int | None, now: int,
         keep: int | None = None, wait: int = 0, least: int = 0, limit_s: float | None = None) -> tuple[BarRun, list[dict], int]:
    """The stored 1-minute bars from `since` to `split` (the current minute), each with its trades from `trades` on (None: the
    run needs none), then every trade from split. Last the clock: a bar over for more than LATE_MS counts as judged here,
    one just over is left to the live clock, which sends it.
    keep ("Try it"): the hits from this time on are wanted, every bar that is over judged when the clock would have, and none
    that would have come over LATE_MS late (the feed had stopped); `wait`: the alert's Once every N minutes in ms, so a
    zone's returns within it are held as live (Return.hold), marked "held"; `least`: without one, the ms all its zones wait
    together (flow_alerts.least). limit_s: gives up (TimeoutError) after that long. Returns (run, the newest MOST_HITS hits,
    how many there were)."""
    hits, n, fired, t0 = deque(maxlen=MOST_HITS), 0, {}, time.monotonic()

    def took(got, ts=0):   # ts: when the trade that made them came
        nonlocal n
        for h in got:
            if ts - h["at"] > LATE_MS:
                continue
            z = h.get("zone")
            if z is not None and (wait or least):
                key = zone_key(z) if wait else None
                at, by = fired.get(key, (-math.inf, None))
                if h["at"] - at < (wait or least) and h["by"] != by:   # (the zones of one trade are one message)
                    run.hold(z)
                    h["held"] = True
                else:
                    fired[key] = h["at"], h["by"]
            if h["at"] >= keep:
                hits.append(h)
                n += 1

    def trade(tk):
        if keep is None:
            run.trade(tk)
            return
        if tk.ts - run.last_ts > GRACE_MS:
            took(run.clock(tk.ts))
        got = run.trade(tk)
        if got:
            took(got, tk.ts)

    def in_time():
        if limit_s is not None and time.monotonic() - t0 > limit_s:
            raise TimeoutError

    start = since if not run.spec.from_minutes else max(split, since) if trades is None else trades
    if run.ROWS:   # a trade with no side takes the tick rule from the trades before it, as /api/footprint reads it
        back = iter_ticks_back(db_path, symbol, start, cutoff)
        try:
            seed = tick_rule_start(back)
        finally:
            back.close()
        if seed is not None:
            for tk in iter_ticks_range(db_path, symbol, seed, start, cutoff):
                run.fb.rule(tk)
    it = iter_ticks_range(db_path, symbol, start, 2 ** 62, cutoff)
    if run.spec.from_minutes:                           # else seconds, tick, volume, range, Renko bars: from trades alone
        tk = next(it, None)
        for i, m in enumerate(iter_bars_1m(db_path, symbol, since, split)):
            if i % 64 == 0:
                in_time()
            mine = []
            while tk is not None and tk.ts < m.t + 60_000 and trades is not None:
                if tk.ts < m.t:                         # in a minute with no stored bar: only the tick rule
                    run.fb.rule(tk)
                else:
                    mine.append(tk)
                tk = next(it, None)
            if keep is not None:
                ts = mine[0].ts if mine else m.t
                took(run.clock(ts))
                took(run.minute(m, mine), ts)
            else:
                run.minute(m, mine)
        while tk is not None and tk.ts < split:
            run.fb.rule(tk)
            tk = next(it, None)
        if tk is not None:
            trade(tk)
    for i, tk in enumerate(it):
        if i % 8192 == 0:
            in_time()
        trade(tk)
    got = run.clock(now if keep is not None else now - LATE_MS)
    if keep is not None:
        took(got)
    return run, list(hits), n
