"""Order flow alerts on the server (alert kind "flow", rules in flow.py): big trades, stacked imbalances, price back in a
stacked zone, a bar's delta, cumulative delta, its divergence and the volume for the time of day. They run with no chart
open, on every trade, and use the alert engine's trigger, waits, log and delivery (alerts.AlertEngine.flow_fire).

- Each alert on is one run of its own (flow.RUNS), so one that breaks, loads or is edited touches no other. Its history
  loads in a worker process, one at a time whatever their number (`gate`: the "study" workers load the AMT Toolkit too);
  the trades that come meanwhile wait in its `pending` and go through the same path after.
- Market.on_tick hands over every trade, late ones too: the bars need them. A run that raises is logged once, shows its
  error in the Alerts tab and is made again after RETRY_S. Nothing here ever raises into the trade path.
- A bar with no later trade is judged by the feed's time (feed_now), never the server's clock: the PC that stamps the trades
  can be seconds behind, and its bars would be judged before their last trades came.
- What is never sent (_offer): a hit from before the alert's last fire (a restart), a bar that closed before the alert was
  made, edited or turned on (_Live.since), one while a gap is being filled, one over LATE_MS old (counted for the Alerts tab),
  one of a bar that took a catch-up's old trades (models.Marked).
- Each hit sent is a row of flow_hits, a table of this module's own: the tags the chart draws. A server from before it
  ignores both the kind and the table (params "levels": [] is there for that one's Alerts tab)."""
import asyncio
import logging
import math
import sqlite3
import time
from collections import deque

from . import flow, sessions, workers
from . import market as mk
from .alerts import AHEAD_MS, REPEAT_COOLDOWN_MS, Alert, every_ms
from .bars import parse_spec
from .gapfill import filling
from .models import Marked, Tick
from .replay import trading_session
from .store import big_trades, connect
from .studies import RthClock

log = logging.getLogger(__name__)
PASS_S = 0.5               # the loop: bars judged by the clock, levels taken up, messages gathered sent
LATE_PASS_S = 1.5          # a pass this long after the one before (the server was busy): trades wait in the socket, none judged
GATHER_MS = 3_000          # big trades, Every time: those in the 3 s after a message go as one
RETRY_S = 60               # a run that failed is made again after this
SLICE = 5_000              # trades that came while a run loaded, fed at a time between two passes of the event loop
MISSED_MS = 3_600_000      # "not sent: late" is said for this long
CHECK_S = 60               # a "Try it" gives up after this
SHOWN = 300                # ...and gives the newest this many of its hits
SIZES = 1_000              # the largest trades of a session that /api/flow/sizes gives
PER_SYMBOL, IN_ALL = 12, 40   # order flow alerts, on or off
KEEP_HITS, TRIM_EVERY = 20_000, 500
MESSAGE_HITS, ROW_HITS = 50, 200   # hits of one message in its broadcast, and kept in the table
STEADY = ("every_min", "rearm_ticks", "expires")   # params whose change lets the run go on as it is
TYPES = tuple(flow.RUNS)
NEAR = ("big", "stack", "delta", "div", "vol")   # the types that can be asked for near a price or a level

SCHEMA = """
CREATE TABLE IF NOT EXISTS flow_hits (
    id INTEGER PRIMARY KEY, alert_id INTEGER, event_id INTEGER, symbol TEXT NOT NULL, type TEXT NOT NULL,
    spec TEXT NOT NULL DEFAULT '', rth INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL, t INTEGER NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0, side INTEGER NOT NULL, price REAL, lo REAL, hi REAL, val REAL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_flow_hits_sym_at ON flow_hits(symbol, at);
"""
COLS = ("alert_id", "type", "spec", "rth", "at", "t", "closed", "side", "price", "lo", "hi", "val", "text")


# ---- what may be stored ------------------------------------------------------------------------------------------------------
def _whole(v, lo: int, hi: int, what: str) -> int:
    if type(v) is not int or not lo <= v <= hi:   # (not true, "5" or 5.0, as Once every N minutes)
        raise ValueError(f"{what}: a whole number from {lo:,} to {hi:,}")
    return v


def _number(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what}: a number")
    return float(v)


def _one_of(v, among: tuple, what: str):
    if not isinstance(v, str) or v not in among:
        raise ValueError(f"{what}: one of {', '.join(among)}")
    return v


def _spec(v, kind: str) -> str:
    if not isinstance(v, str):
        raise ValueError("bars: a timeframe such as 5m, 30s, 2000t, 5000v, 8r or 4k")
    sp = parse_spec(v)
    if kind == "vol":
        if sp.cal or not sp.from_minutes or sp.size > 14_400:
            raise ValueError("volume for the time of day runs on bars of 1 minute to 4 hours")
    elif sp.kind == "time":
        if sp.cal or not 5 <= sp.size <= 14_400:
            raise ValueError("order flow alerts run on bars of 5 seconds to 4 hours, and on tick, volume, range and Renko bars")
    elif not (10 if sp.kind in ("tick", "volume") else 2) <= sp.size <= 1_000_000:
        raise ValueError("tick and volume bars: 10 to 1,000,000; range and Renko bars: 2 to 1,000,000 ticks")
    return sp.text


def _near(v, inst) -> dict:
    if not isinstance(v, dict) or ("levels" in v) == ("price" in v):
        raise ValueError("near: a price, or the daily levels")
    ticks = _whole(v.get("ticks", 4), 0, 200, "within, in ticks")
    if "price" in v:
        x = _number(v["price"], "the price to be near")
        if abs(x) >= 1e12:
            raise ValueError("the price to be near is too large")
        return {"price": inst.round(x), "ticks": ticks}
    lv = v["levels"]
    if lv != "all" and not (isinstance(lv, list) and 1 <= len(lv) <= 40 and all(isinstance(n, str) and 1 <= len(n) <= 8 for n in lv)):
        raise ValueError("near: all the daily levels, or 1 to 40 of their names")
    return {"levels": lv if lv == "all" else list(dict.fromkeys(lv)), "ticks": ticks}


def _stack(f: dict) -> dict:
    if not isinstance(f.get("empty", False), bool):
        raise ValueError("against an empty row: true or false")
    rows = _whole(f.get("rows", 1), 1, 10, "ticks a row")
    if rows not in (1, 2, 4, 5, 10):
        raise ValueError("ticks a row: 1, 2, 4, 5 or 10")
    return {"spec": _spec(f.get("spec"), "stack"), "side": _one_of(f.get("side", "any"), tuple(flow.SIDES), "side"), "rows": rows,
            "ratio": _whole(f.get("ratio", 300), 101, 2000, "imbalance %"),
            "min_diff": _whole(f.get("min_diff", 10), 0, 100_000, "minimum difference"),
            "empty": f.get("empty", False), "stack": _whole(f.get("stack", 3), 2, 10, "rows in a stack")}


def clean(f, inst, rearm_ticks: int = 8) -> dict:
    """An order flow alert's params as stored, from what the dialog sends; ValueError in plain words. The keys come in one
    order, the page's own (it compares them as JSON); `levels` is there for a server and page from before this kind, whose
    alert list reads it of any kind it does not know."""
    if not isinstance(f, dict):
        raise ValueError("an order flow alert needs what it watches")
    kind = _one_of(f.get("type"), TYPES, "type")
    out = {"type": kind}
    if kind == "big":
        out.update(min=_whole(f.get("min"), 1, 100_000, "contracts"), side=_one_of(f.get("side", "any"), tuple(flow.SIDES), "side"))
    elif kind in ("stack", "zone"):
        out.update(_stack(f))
        if kind == "zone":
            out.update(extend=_one_of(f.get("extend", "through"), ("through", "touch"), "a zone ends"),
                       rearm_ticks=_whole(rearm_ticks, 1, 2000, "re-arm after, in ticks"))
    elif kind == "delta":
        pct = _one_of(f.get("unit", "contracts"), ("contracts", "pct"), "delta in") == "pct"
        out.update(spec=_spec(f.get("spec"), kind), unit="pct" if pct else "contracts",
                   op=_one_of(f.get("op", "either"), ("either", "up", "down"), "delta reaches"),
                   n=_whole(f.get("n"), 1, 100 if pct else 10_000_000, "delta %" if pct else "delta, in contracts"),
                   min_vol=_whole(f.get("min_vol", 100), 0, 10_000_000, "volume at least") if pct else 0)
    elif kind == "cvd":
        ag = f.get("against", {"avg": "sma", "len": 20})
        if not isinstance(ag, dict) or ("value" in ag) == ("avg" in ag):
            raise ValueError("cumulative delta needs a value or its average to be held against")
        out.update(spec=_spec(f.get("spec"), kind),
                   direction=_one_of(f.get("direction", "cross"), ("cross", "above", "below", "gt", "lt"), "direction"),
                   against={"value": _whole(ag["value"], -10 ** 9, 10 ** 9, "the value")} if "value" in ag else
                   {"avg": _one_of(ag["avg"], ("sma", "ema"), "average"), "len": _whole(ag.get("len", 20), 2, 500, "the average's bars")})
    elif kind == "div":
        out.update(spec=_spec(f.get("spec"), kind), side=_one_of(f.get("side", "any"), ("any", "high", "low"), "at a new"),
                   back=_whole(f.get("back", 3), 1, 100, "bars back"))
    else:
        mult = round(_number(f.get("mult", 2), "times the usual"), 1)
        if not 1.1 <= mult <= 50:
            raise ValueError("times the usual: 1.1 to 50")
        out.update(spec=_spec(f.get("spec"), kind), mult=mult, days=_whole(f.get("days", 10), 3, 60, "days"))
    if kind in ("delta", "cvd", "vol"):
        out["on"] = _one_of(f.get("on", "close"), ("close", "bar"), "check")
    if f.get("near") is not None:
        if kind not in NEAR:
            raise ValueError("near: not for cumulative delta or a stacked zone")
        out["near"] = _near(f["near"], inst)
    rth, tell = f.get("rth", False), f.get("tell")
    if not isinstance(rth, bool) or tell not in (None, "rth"):
        raise ValueError('hours: "rth": true (an RTH chart\'s bars) or "tell": "rth" (told in regular hours only)')
    if rth and tell:
        raise ValueError("hours: an RTH chart's bars, or told in regular hours only, not both")
    if rth and kind == "big":
        raise ValueError("a big trade has no bars: told in regular hours only, or all hours")
    if (rth or tell) and not inst.rth:
        raise ValueError(f"{inst.symbol} has no RTH session configured")
    if rth:
        out["rth"] = True
    elif tell:
        out["tell"] = "rth"
    out["levels"] = []
    return out


def steady(p: dict) -> dict:
    """The params that make another alert when changed (STEADY: those that don't)."""
    return {k: v for k, v in p.items() if k not in STEADY}


def least(p: dict, repeat: bool, wait: int) -> int:
    """The ms between two of an alert's messages on Every time (wait 0) where a bar can last under a minute (seconds, tick,
    volume, range and Renko bars): a minute, as a price alert's. A bar each few seconds would take all the messages Discord
    lets through, and every other alert would wait behind them until it is given up on (notify.DEADLINE_S)."""
    return REPEAT_COOLDOWN_MS if repeat and not wait and "spec" in p and not parse_spec(p["spec"]).from_minutes else 0


# ---- what is said ------------------------------------------------------------------------------------------------------------
def signed(n) -> str:
    return f"{n:+,.0f}" if round(n) else "0"


def many(n: int, one: str, more: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else more or one + 's'}"


def span(inst, tick_lo: float, tick_hi: float) -> str:
    return f"{inst.fmt(inst.round(tick_lo))}–{inst.fmt(inst.round(tick_hi))}"


def when(t: int, now: int) -> str:
    """A bar's or a zone's time as a message names it: 09:35, or Mon 14:10 when it is another session's than `now`."""
    d = sessions.to_ct(t)
    return d.strftime("%H:%M" if sessions.session_start(t) == sessions.session_start(now) else "%a %H:%M")


def _near_words(inst, h: dict) -> str:
    if not h.get("near"):
        return ""
    name, x, ticks = h["near"]
    what = f"{name + ' ' if name else ''}{inst.fmt(x)}"
    return f", {many(ticks, 'tick')} from {what}" if ticks else f", at {what}"


def one(symbol: str, inst, p: dict, h: dict) -> str:
    """One hit in words, as its notification says it (before the alert's own message and the last price)."""
    kind = p["type"]
    if kind == "big":
        what = {1: "big buy", -1: "big sell"}.get(h["side"], "big trade (no side)")
        return (f"{symbol} {what}: {h['val']:,} at {inst.fmt(h['price'])}{', ' + many(h['n'], 'fill') if h['n'] > 1 else ''}"
                f"{_near_words(inst, h)}")
    bars = f"{p['spec']}{' RTH' if p.get('rth') else ''}"
    if kind == "zone":
        z = h["zone"]
        return (f"{symbol} {'traded through' if h['through'] else 'back in'} the {bars} {'buy' if h['side'] > 0 else 'sell'} stack "
                f"{span(inst, h['lo'], h['hi'])} of {when(z.t, h['at'])}")
    if kind == "cvd":
        ag, d = p["against"], p["direction"]
        verb = {"gt": "is above", "lt": "is below"}.get(d, f"crossed {'above' if h['side'] > 0 else 'below'}")
        to = f"{ag['value']:,}" if "value" in ag else f"its {ag['avg'].upper()}({ag['len']}) {signed(h['other'])}"
        return f"{symbol} {bars}: cumulative delta {signed(h['val'])} {verb} {to}"
    at = sessions.to_ct(h["t"]).strftime("%H:%M" if parse_spec(p["spec"]).from_minutes else "%H:%M:%S")
    head = f"{symbol} {bars} bar {at}{'' if h['closed'] else ' so far'}: "
    if kind == "stack":
        t, k = inst.tick_size, p["rows"]
        said = "; ".join(f"stacked {'buys' if side > 0 else 'sells'} {span(inst, lo * t, hi * t)} ({(hi - lo + 1) // k} rows)"
                         for side, lo, hi in h["zones"])
        rule = round(100 * h["unsided"] / h["v"]) if h["v"] else 0
        body = said + (f", {rule}% of the bar's volume by the tick rule" if rule >= 10 else "")
    elif kind == "delta":
        body = f"delta {signed(h['d'])} ({abs(flow.pct_of(h['d'], h['v']) or 0)}% of {h['v']:,})"
    elif kind == "div":
        up, c, was = h["side"] < 0, h["d"], h["was"]
        body = (f"new session {'high' if up else 'low'} {inst.fmt(h['price'])}, cumulative delta {signed(c)} "
                f"{'only at' if c == was else 'under' if up else 'over'} its {'high' if up else 'low'} of {signed(was)}")
    else:
        body = f"volume {h['v']:,}, {h['val']:.1f}x the usual {h['usual']:,.0f} ({many(h['days'], 'day')})"
    return head + body + _near_words(inst, h)


def say(symbol: str, inst, p: dict, hits: list[dict]) -> str:
    """One message for the hits it is about: nearly always one; several big trades within 3 seconds, or several zones one
    trade came back to."""
    if len(hits) == 1:
        return one(symbol, inst, p, hits[0])
    if p["type"] == "zone":
        said = [one(symbol, inst, p, h) for h in hits[:3]]
        rest = f"; {len(hits) - 3} more" if len(hits) > 3 else ""
        return "; ".join([said[0], *(s[len(symbol) + 1:] for s in said[1:])]) + rest
    top = max(hits, key=lambda h: h["val"])   # the earliest of equals
    n = {s: sum(1 for h in hits if h["side"] == s) for s in (1, -1, 0)}
    split = ", ".join(x for x in (many(n[1], "buy") if n[1] else "", many(n[-1], "sell") if n[-1] else "",
                                  f"{n[0]} with no side" if n[0] else "") if x)
    did = {1: "bought", -1: "sold"}.get(top["side"], "traded")
    return (f"{symbol}: {len(hits)} more trades of {p['min']:,}+ ({split}), largest {top['val']:,} {did} at "
            f"{inst.fmt(top['price'])}")


def public(a_id: int | None, symbol: str, inst, p: dict, h: dict) -> dict:
    """A hit as the page has it, and flow_hits stores it (but `near`, which its text says)."""
    px = lambda k: None if h.get(k) is None else inst.round(h[k])   # noqa: E731
    val = inst.round(h["price"]) if p["type"] in ("div", "zone") else round(h["val"], 4)
    return {"alert_id": a_id, "type": p["type"], "spec": p.get("spec", ""), "rth": int(bool(p.get("rth"))), "at": h["at"],
            "t": h["t"], "closed": int(h["closed"]), "side": h["side"], "price": px("price"), "lo": px("lo"), "hi": px("hi"),
            "val": val, "text": one(symbol, inst, p, h), **({"near": h["near"]} if h.get("near") else {})}


# ---- the hub -----------------------------------------------------------------------------------------------------------------
class Busy(Exception):
    """Another "Try it" is running."""


class _Live:
    """One alert that is on: its run, and what is kept beside it."""

    def __init__(self, a: Alert, since: int):
        self.id, self.symbol, self.params = a.id, a.symbol, a.params
        self.fired0 = a.last_fired             # its last fire when the run was made: nothing up to it is told again
        self.since = since                     # when it was made, edited or turned on: no bar that closed until then is told
        self.run = None
        self.pending: list[Tick] | None = []   # the trades that came while its history loads, else None
        self.tag = None                        # the bar (its seq) that last took a catch-up's old trades
        self.gathered: list[dict] = []         # big trades waiting for the message that counts them
        self.sent_at: int | None = None        # when its last message of big trades went (the server's clock)
        self.missed: deque[int] = deque(maxlen=1000)   # when a hit was left out as late
        self.roll = 0                          # a contract roll while its history loads, for the run once it is back
        self.error: str | None = None
        self.retry_at = 0


class FlowAlerts:
    def __init__(self, market):
        self.m = market
        self.live: dict[int, _Live] = {}
        self.by_symbol: dict[str, tuple[_Live, ...]] = {}   # what on_tick looks at: a symbol with no alert has no entry
        self.heard: dict[str, tuple[int, int]] = {}   # symbol -> its last trade's stamp, and the server's time when it came
        self.gate = asyncio.Semaphore(1)       # one history load or "Try it" at a time
        self.checking = False
        self.passed = -math.inf                # when the loop last looked (time.monotonic)
        self.begun = False                     # the alerts of the server's start are up: one that comes now is new or on again
        self.logged: dict[int, str] = {}       # alert id -> the error it last logged
        self.sized: dict[str, tuple[int, dict]] = {}         # symbol -> (the last session over, its largest trades)
        self.sizing: dict[str, tuple[int, asyncio.Task]] = {}
        self.tasks: set[asyncio.Task] = set()
        self.written = 0
        with market.store.db:
            market.store.db.executescript(SCHEMA)
        self._trim()

    # --- which alerts run -----------------------------------------------------------------------------------------
    def ensure(self):
        """A run for each alert that is on (on the event loop, after the alerts change): new and changed ones start, those
        gone or off stop, the others go on (how often they fire, how far they re-arm and their expiry are taken up). Those
        of the server's start only carry on, so a bar that closed while it was away is still theirs."""
        want = {a.id: a for a in self.m.alerts.alerts.values()
                if a.kind == "flow" and a.enabled and a.symbol in self.m.instruments}
        self.live = {i: w for i, w in self.live.items() if i in want}
        for i, a in want.items():
            w = self.live.get(i)
            if w is None or steady(w.params) != steady(a.params):
                now = mk.now_ms()
                self._start(a, (self.feed_now(a.symbol, now) or now) if self.begun else a.created if a.created <= now else 0)
            else:
                w.params = a.params
                if w.run is not None:
                    w.run.take(a.params)
        self.begun = True
        self._index()

    def _index(self):
        by: dict[str, list] = {}
        for w in self.live.values():
            by.setdefault(w.symbol, []).append(w)
        self.by_symbol = {s: tuple(ws) for s, ws in by.items()}
        self.heard = {s: x for s, x in self.heard.items() if s in by}
        self.logged = {i: e for i, e in self.logged.items() if i in self.live}

    def _on(self, w: _Live) -> bool:
        return self.live.get(w.id) is w

    def _start(self, a: Alert, since: int):
        w = self.live[a.id] = _Live(a, since)
        try:
            p, sym, now = a.params, a.symbol, mk.now_ms()
            w.run = flow.RUNS[p["type"]](p, self.m.instruments[sym], self.m._rolled_at(sym))
            self._levels(w, now)
            if p["type"] == "big":   # it has no history: a trade is told or it is not
                w.pending = None
                return
            unwritten, cutoff, split = self.m.study_sources._cut(sym)
            w.pending = unwritten
            self._task(self._load(w, now, cutoff, split, len(unwritten)))
        except Exception as e:   # noqa: BLE001  params this version can't read, a database that can't be: its own trouble
            self._failed(w, e, "not loaded")

    def _task(self, co) -> asyncio.Task:
        t = asyncio.get_running_loop().create_task(co)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    def _failed(self, w: _Live, e: Exception, what: str):
        said = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
        if self.logged.get(w.id) != said:   # once, not each minute it is tried again
            self.logged[w.id] = said
            log.error("order flow alert %s on %s %s", w.id, w.symbol, what, exc_info=e)
        w.run, w.pending, w.gathered = None, None, []
        w.error, w.retry_at = f"{what}: {said}"[:200], mk.now_ms() + RETRY_S * 1000

    def _span(self, run, p: dict, now: int) -> tuple[int, int | None]:
        """Where a run's history starts: its stored minutes, and its trades (None: it needs none of them)."""
        kind, inst, day = p["type"], run.inst, trading_session(now)
        before = sessions.previous_session_start(day)
        if kind == "vol":   # calendar days enough for `days` trading ones, a holiday or two among them
            return sessions.session_start(now - int((p["days"] * 1.6 + 6) * mk.DAY_MS)), None
        if kind == "zone":
            return before, before
        if not run.spec.from_minutes or kind in ("cvd", "div"):
            return day, day if run.ROWS or not run.spec.from_minutes else None
        # stack, delta: the bar forming, and one that ended less than LATE_MS ago (it may be told yet)
        t, s = now - flow.LATE_MS, run.fb.series
        if not sessions.is_open(t, inst.calendar) or not s.in_hours(t):
            t = now if sessions.is_open(now, inst.calendar) and s.in_hours(now) else None
        since = now if t is None else s.bucket(t)
        return since, since if run.ROWS else None

    async def _load(self, w: _Live, now: int, cutoff: int, split: int, old: int):
        """The run's history in a worker, then the trades that came meanwhile (`old`: the first of them, from before the
        alert: only learned from), a slice at a time, those that still come joining the end."""
        try:
            async with self.gate:
                if not self._on(w):
                    return
                since, trades = self._span(w.run, w.params, now)
                run, *_ = await workers.run("study", flow.load, self.m.store.path, w.run, w.symbol, since, split, cutoff,
                                            trades, now)
            if not self._on(w):
                return
            w.run = run
            run.take(w.params)
            self._levels(w, now)
            self._once_a_bar(w, now)
            i = 0
            while self._on(w) and w.pending is not None and i < len(w.pending):
                if w.roll:
                    run.rolled(w.roll)
                    w.roll = 0
                self._take(w, w.pending[i], True, mk.now_ms(), quiet=i < old)
                i += 1
                if i % SLICE == 0:
                    await asyncio.sleep(0)
            if w.pending is not None:   # (None: it failed on one of them)
                w.pending = None
                if w.roll:
                    run.rolled(w.roll)
        except Exception as e:   # noqa: BLE001
            if self._on(w):
                self._failed(w, e, "not loaded")

    def _once_a_bar(self, w: _Live, now: int):
        """An intrabar run just loaded: the forming bar counts as told when the alert fired in it before (a restart), else
        as not told: a condition its history already met fires on the next trade."""
        b = w.run.fb.cur
        if w.params.get("on") != "bar" or b is None:
            return
        if w.fired0 is not None and b.t <= w.fired0 < now + AHEAD_MS:
            w.run.told = b.seq
        elif w.run.told == b.seq and now < w.run.end(b):
            w.run.told = None

    def _lines(self, sym: str, p: dict) -> list[tuple]:
        """The symbol's daily levels as they are now, those the alert asks for."""
        ls = self.m.levels.get(sym)
        names = p["near"]["levels"]
        return [(n, x) for n, x in ls.lines() if names == "all" or n in names] if ls else []

    def _levels(self, w: _Live, now: int):
        if "levels" in (w.params.get("near") or {}):
            w.run.lines, w.run.lines_from = self._lines(w.symbol, w.params), trading_session(now)

    def history_changed(self, sym: str, charts: bool = True):
        """The symbol's stored history changed under them (a gap fill): made again from it. charts False: older months
        only, which none but the usual volume reads."""
        self.sized.pop(sym, None)
        for w in self.by_symbol.get(sym, ()):
            kind = w.params.get("type")
            a = self.m.alerts.alerts.get(w.id)
            if self._on(w) and a is not None and kind != "big" and (charts or kind == "vol"):
                self._start(a, w.since)
        self._index()

    def rolled(self, sym: str, ms: int):
        """The symbol moved to another contract at ms (Market.on_contract)."""
        for w in self.by_symbol.get(sym, ()):
            if w.pending is not None:
                w.roll = ms
            elif w.run is not None:
                w.run.rolled(ms)

    # --- the trades and the clock ----------------------------------------------------------------------------------
    def on_tick(self, tk: Tick, live: bool = True):
        """Every trade, from Market.on_tick (live False: it came late). Never raises."""
        runs = self.by_symbol.get(tk.symbol)
        if runs is None:
            return
        now = mk.now_ms()
        self.heard[tk.symbol] = (tk.ts, now)
        for w in runs:
            if w.pending is not None:
                w.pending.append(tk)
            elif w.run is not None:
                self._take(w, tk, live, now)

    def _take(self, w: _Live, tk: Tick, live: bool, now: int, quiet: bool = False):
        try:
            hits = w.run.trade(tk, live)
            if type(tk) is Marked:   # a catch-up's old trade, stamped as of now: the gap fill puts its bar right
                b = getattr(w.run, "b", None)
                w.tag, hits = b.seq if b is not None else None, ()
            if hits and not quiet:
                self._offer(w, hits, now)
            if w.gathered:
                self._due(w, now)
        except Exception as e:   # noqa: BLE001  one bad alert must not stop the others, nor the trades
            self._failed(w, e, "stopped")

    def feed_now(self, sym: str, now: int | None = None) -> int | None:
        """The feed's own time: the last trade's stamp and the time since it came, never past the server's clock (a print moved
        on to the 17:00 open). None before any trade was heard."""
        got = self.heard.get(sym)
        if got is None:
            return None
        now = mk.now_ms() if now is None else now
        return min(got[0] + now - got[1], now)

    async def loop(self):
        while True:
            await asyncio.sleep(PASS_S)
            try:
                self.look(time.monotonic(), mk.now_ms())
            except Exception:   # noqa: BLE001
                log.exception("order flow alerts: a pass failed")

    def look(self, t: float, now: int):
        """A pass of the loop at t (time.monotonic). One long after the one before only notes the time: the server was busy,
        so trades of a bar that looks over may still wait in the socket."""
        late, self.passed = t - self.passed > LATE_PASS_S, t
        if late:
            return
        again = []
        for sym, runs in list(self.by_symbol.items()):
            feed = self.feed_now(sym, now)
            for w in runs:
                if not self._on(w):
                    continue
                if w.error is not None:
                    if now >= w.retry_at and (a := self.m.alerts.alerts.get(w.id)) is not None:
                        again.append((a, w.since))
                    continue
                if w.pending is not None:
                    continue
                try:
                    if "levels" in (w.params.get("near") or {}) and (lines := self._lines(sym, w.params)) != w.run.lines:
                        w.run.lines = lines
                    if feed is not None and (hits := w.run.clock(feed)):
                        self._offer(w, hits, now)
                    if w.gathered:
                        self._due(w, now)
                except Exception as e:   # noqa: BLE001
                    self._failed(w, e, "stopped")
        for a, since in again:
            self._start(a, since)
        if again:
            self._index()

    # --- what is sent ---------------------------------------------------------------------------------------------------
    def _offer(self, w: _Live, hits: list[dict], now: int):
        """The hits just made: sent, but those that never are (the module's text), and as often as the alert's trigger says."""
        a = self.m.alerts.alerts.get(w.id)
        if a is None or not a.enabled or not self._on(w):
            return
        exp, go = a.params.get("expires"), []
        for h in hits:
            at = h["at"]
            if exp and at >= exp:
                continue
            if w.fired0 is not None and w.fired0 - AHEAD_MS < at <= w.fired0:   # (a last fire stamped far ahead holds nothing)
                continue
            if h["closed"] and at <= w.since:
                continue
            if filling(self.m, w.symbol):
                continue
            if now - at > flow.LATE_MS:
                w.missed.append(now)
                continue
            if h["seq"] is not None and h["seq"] == w.tag:
                continue
            go.append(h)
        if not go:
            return
        kind, gap = w.params["type"], least(w.params, a.repeat, every_ms(a))
        if kind == "zone":
            self._zones(w, a, go, gap)
        elif kind == "big" and a.repeat and not every_ms(a):
            for h in go:
                if w.sent_at is None or not (w.gathered or 0 <= now - w.sent_at < GATHER_MS):
                    w.sent_at = now
                    self._send(w, a, [h])
                else:
                    w.gathered.append(h)
        else:
            for h in go:
                if not self.m.alerts.flow_waits(a, h["at"], least=gap):
                    self._send(w, a, [h])

    def _zones(self, w: _Live, a: Alert, hits: list[dict], gap: int):
        """Zones price came back to on one trade: one message. Each has a wait of its own (Once every N minutes), on Every time
        with a `gap` (least) all of them one; a zone held back by it counts again once price has left it."""
        go, waits = [], []
        for h in hits:
            key = (a.id, "flow", *flow.zone_key(h["zone"]))
            if self.m.alerts.flow_waits(a, h["at"], None if gap else key, gap):
                w.run.hold(h["zone"])
            else:
                go.append(h)
                waits.append(key)
        if go:
            self._send(w, a, go, waits)

    def _due(self, w: _Live, now: int):
        """The big trades gathered since the last message, once its 3 seconds are over (or the alert expires): one message, and
        the next 3 seconds start."""
        a = self.m.alerts.alerts.get(w.id)
        if a is None or not self._on(w):
            return
        exp = a.params.get("expires")
        if 0 <= now - w.sent_at < GATHER_MS and not (exp and now >= exp):
            return
        hits, w.gathered, w.sent_at = w.gathered, [], now
        self._send(w, a, hits)

    def _send(self, w: _Live, a: Alert, hits: list[dict], waits: list[tuple] = ()):
        inst, sym, p = self.m.instruments[a.symbol], a.symbol, a.params
        tk = self.m.last_tick.get(sym)
        out = [public(a.id, sym, inst, p, h) for h in sorted(hits, key=lambda h: -h["val"])[:ROW_HITS]]
        ev = self.m.alerts.flow_fire(a, max(h["at"] for h in hits), tk.price if tk is not None else hits[-1].get("price") or 0.0,
                                     say(sym, inst, p, hits), out[:MESSAGE_HITS], waits)
        if ev is not None:
            self._save(ev.get("id"), sym, out)

    def _save(self, event_id: int | None, sym: str, hits: list[dict]):
        try:
            db = self.m.store.db
            with db:
                db.executemany(f"INSERT INTO flow_hits (event_id, symbol, {', '.join(COLS)}) VALUES (?,?{',?' * len(COLS)})",
                               [(event_id, sym, *(h[c] for c in COLS)) for h in hits])
        except sqlite3.Error as e:   # not written (a full disk): sent all the same
            log.warning("order flow alert's tags not saved: %s", e)
            return
        self.written += len(hits)
        if self.written >= TRIM_EVERY:
            self.written = 0
            self._trim()

    def _trim(self):
        try:
            with self.m.store.db as db:
                db.execute("DELETE FROM flow_hits WHERE id <= (SELECT MAX(id) FROM flow_hits) - ?", (KEEP_HITS,))
        except sqlite3.Error as e:
            log.warning("order flow alerts' old tags not removed: %s", e)

    # --- what the app asks -----------------------------------------------------------------------------------------------
    def room(self, sym: str, replaces: int | None = None):
        """ValueError when there is no room for one more on `sym` (in place of `replaces`)."""
        mine = [a for a in self.m.alerts.alerts.values() if a.kind == "flow" and a.id != replaces]
        if sum(a.symbol == sym for a in mine) >= PER_SYMBOL:
            raise ValueError(f"At most {PER_SYMBOL} order flow alerts on one symbol: delete one first")
        if len(mine) >= IN_ALL:
            raise ValueError(f"At most {IN_ALL} order flow alerts in all: delete one first")

    def hits(self, sym: str, start: int, end: int, limit: int) -> list[dict]:
        rows = self.m.store.db.execute(
            f"SELECT id, {', '.join(COLS)} FROM flow_hits WHERE symbol=? AND at>=? AND at<=? ORDER BY at DESC, id DESC LIMIT ?",
            (sym, start, end, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def status(self) -> dict:
        now, out = mk.now_ms(), {}
        for i, w in self.live.items():
            try:
                state, text = self._doing(w, now)
            except Exception as e:   # noqa: BLE001
                state, text = "error", f"{type(e).__name__}: {e}"[:200]
            out[str(i)] = {"state": state, "text": text}
            if w.params.get("type") == "zone":
                out[str(i)]["zones"] = [] if w.run is None or w.pending is not None else [
                    {"t": z.t, "side": z.side, "lo": w.run.inst.round(z.lo * w.run.inst.tick_size),
                     "hi": w.run.inst.round(z.hi * w.run.inst.tick_size)} for z in self._by_price(w)[:20]]
        return out

    def _by_price(self, w: _Live) -> list:
        """The run's open zones, the nearest to price first."""
        tk = self.m.last_tick.get(w.symbol)
        px = tk.price / w.run.inst.tick_size if tk is not None else 0
        return sorted(w.run.zones, key=lambda z: (max(z.lo - px, px - z.hi, 0), -z.t))

    def _doing(self, w: _Live, now: int) -> tuple[str, str]:
        """What an alert is doing now, for its line in the Alerts tab: (on, loading, waiting or error, the words)."""
        if w.error is not None:
            return "error", f"{w.error}, tried again in a minute"
        if w.pending is not None:
            return "loading", "loading…"
        if filling(self.m, w.symbol):
            return "waiting", "waiting for the gap fill"
        run, p, why = w.run, w.params, ""
        said = getattr(self, f"_now_{p['type']}")(w, run, now)
        b = getattr(run, "b", None)
        if p["type"] in ("delta", "cvd", "div") and b is not None and (share := run.no_side(b)) > flow.UNSIDED:
            if share == 1:
                why, said = "this feed's trades carry no side", ""
            elif p["type"] != "delta":
                why = f"no buy or sell side on {round(100 * share)}% of this session's volume: waits for the next session"
        if p["type"] == "div" and run.day is not None and run.roll >= run.day:
            why, said = f"off until the next session (rolled {sessions.to_ct(run.roll).strftime('%H:%M')} CT)", ""
        if p["type"] == "vol" and b is not None and (n := run.usual(b)[1]) < run.needs():
            why, said = f"{n} of the {run.needs()} days it needs are stored", ""
        if "levels" in (p.get("near") or {}) and not run.lines:
            why = why or "no daily levels now"
        if p.get("tell") == "rth" and not run.told_at(now):
            why = why or f"quiet outside {run.inst.rth[0]}–{run.inst.rth[1]}"
        while w.missed and now - w.missed[0] > MISSED_MS:
            w.missed.popleft()
        late = f"{len(w.missed)} not sent: they came over {flow.LATE_MS // 1000} s late" if w.missed else ""
        return "waiting" if why else "on", " · ".join(x for x in (said, why, late) if x)

    def _zone_words(self, run, z: tuple, t: int, now: int) -> str:
        side, lo, hi = z
        k = run.inst.tick_size
        return f"{'buy' if side > 0 else 'sell'} {span(run.inst, lo * k, hi * k)} ({when(t, now)})"

    def _now_big(self, w, run, now):
        return ""

    def _now_stack(self, w, run, now):
        return "last: " + ", ".join(self._zone_words(run, z, run.last[0], now) for z in run.last[1]) if run.last else ""

    def _now_zone(self, w, run, now):
        zones = self._by_price(w)
        if not zones:
            return "no zone open"
        said = ", ".join(self._zone_words(run, (z.side, z.lo, z.hi), z.t, now) for z in zones[:3])
        return f"{many(len(zones), 'zone')} open: {said}{', …' if len(zones) > 3 else ''}"

    def _now_delta(self, w, run, now):
        b = run.b
        return f"now {signed(b.bv - b.sv)} ({flow.pct_of(b.bv - b.sv, b.v) or 0}%)" if b is not None else ""

    def _now_cvd(self, w, run, now):
        b, ag = run.b, run.p["against"]
        if b is None:
            return ""
        c = run.cum + b.bv - b.sv
        if "value" in ag:
            return f"now {signed(c)}"
        x = run.other(c, False)
        if x is None:
            return f"now {signed(c)}; the average from bar {ag['len']} of the session: {run.n + 1} so far"
        return f"now {signed(c)}, {ag['avg'].upper()}({ag['len']}) {signed(x)}"

    def _now_div(self, w, run, now):
        if run.hi is None:
            return ""
        k, inst = run.inst.tick_size, run.inst
        hi = f"high {inst.fmt(run.hi[0] * k)}, cumulative delta's {signed(run.top)}"
        lo = f"low {inst.fmt(run.lo[0] * k)}, cumulative delta's {signed(run.bot)}"
        return hi if run.p["side"] == "high" else lo if run.p["side"] == "low" else f"{hi}; {lo}"

    def _now_vol(self, w, run, now):
        b = run.b
        if b is None:
            return ""
        avg, n = run.usual(b)
        return f"{b.v:,} now, usual {avg:,.0f} ({many(n, 'day')})"

    # --- the big trade box's start size: how big the largest trades of a whole session were ---------------------------------
    async def sizes(self, sym: str) -> dict:
        """The largest trades (all their fills) of the last session that is over and ran its full hours, [size, side, in
        regular hours], largest first. Read once a session; a second request meanwhile waits for the same read."""
        inst, now = self.m.instruments[sym], mk.now_ms()
        day = trading_session(now)
        if now < sessions.next_session_start(day) - sessions.HOUR_MS + flow.GRACE_MS:   # still going on
            day = sessions.previous_session_start(day)
        got = self.sized.get(sym)
        if got is not None and got[0] == day:
            return got[1]
        job = self.sizing.get(sym)
        if job is None or job[0] != day:
            self.m.flush_for_read(sym)
            job = self.sizing[sym] = (day, self._task(asyncio.to_thread(_largest, self.m.store.path, sym, inst, day)))
        try:
            out = {"symbol": sym, **await asyncio.shield(job[1])}
        finally:
            if job[1].done() and self.sizing.get(sym) is job:
                del self.sizing[sym]
        if out["session"] is not None:
            self.sized[sym] = (day, out)
        return out

    # --- "Try it on recent trades" -------------------------------------------------------------------------------------------
    async def check(self, sym: str, p: dict, repeat: bool, every_min: int) -> dict:
        """What exactly this alert would have done over the session before and this one so far. Busy: one runs already;
        TimeoutError: it took too long; ValueError: nothing stored to try it on."""
        if self.checking:
            raise Busy
        self.checking = True
        try:
            return await asyncio.wait_for(self._check(sym, p, repeat, every_min), CHECK_S)
        finally:
            self.checking = False

    async def _check(self, sym: str, p: dict, repeat: bool, every_min: int) -> dict:
        inst, now, path = self.m.instruments[sym], mk.now_ms(), self.m.store.path
        day = trading_session(now)
        start = sessions.previous_session_start(day)
        unwritten, cutoff, split = self.m.study_sources._cut(sym)
        run = flow.RUNS[p["type"]](p, inst, self.m._rolled_at(sym))
        wait = every_min * 60_000 if repeat else 0
        gap = least(p, repeat, wait)
        if "levels" in (p.get("near") or {}):
            run.lines, run.lines_from = self._lines(sym, p), day   # today's levels: nothing of before is near one
        if not await asyncio.to_thread(_any_trade, path, sym, start):
            raise ValueError(f"No trades of {sym} stored since {sessions.to_ct(start).strftime('%a %H:%M')} CT to try it on")
        async with self.gate:
            if p["type"] == "big":
                rows = await asyncio.to_thread(big_trades, path, sym, start, now + 1, p["min"], flow.MOST_HITS, True)
                hits = [h for ts, px, size, side, fills in reversed(rows) if (h := run.one(ts, side, px, size, fills)) is not None]
                n, cut = len(hits), len(rows) >= flow.MOST_HITS
            else:
                since = start
                if p["type"] == "vol":
                    since = min(start, self._span(run, p, start)[0])
                elif p["type"] == "zone":   # the zones that were still open when it starts
                    since = sessions.previous_session_start(start)
                every = run.ROWS or p.get("on") == "bar" or not run.spec.from_minutes
                run, hits, n = await workers.run("study", flow.load, path, run, sym, since, split, cutoff,
                                                 (start if p["type"] == "vol" else since) if every else None, now, start, wait,
                                                 gap, CHECK_S)
                n, cut = min(n, flow.MOST_HITS), n > flow.MOST_HITS
        went = sent_times(p["type"], hits, repeat, wait or gap)
        return {"symbol": sym, "from": start, "session": day, "n": n, "today": sum(h["at"] >= day for h in hits),
                "sent": len(went), "last": went[-1] if went else None, "cut": cut,
                "hits": [public(None, sym, inst, p, h) for h in hits[-SHOWN:]]}

    def health(self) -> dict:
        ws = list(self.live.values())
        return {"alerts": len(ws), "loading": sum(w.pending is not None for w in ws),
                "errors": {str(w.id): w.error for w in ws if w.error}, "late": sum(len(w.missed) for w in ws)}


def sent_times(kind: str, hits: list[dict], repeat: bool, wait: int) -> list[int]:
    """When the trigger would have sent an alert for these hits: Only once, the first; Once every N minutes or least (wait,
    ms), each that long after the last sent, a zone as the load marked it ("held": not); big trades every time, one message
    in 3 seconds; else each, several zones of one trade together."""
    out: list[int] = []
    if kind == "zone":
        last = None
        for h in hits:
            if not h.get("held") and h["by"] != last:
                last = h["by"]
                out.append(h["at"])
    elif kind == "big" and repeat and not wait:
        due = None                                      # when the message that gathers goes, once a trade waits for it
        for h in hits:
            if due is not None and h["at"] >= due:
                out.append(due)
                due = None
            if out and h["at"] < out[-1] + GATHER_MS:
                due = out[-1] + GATHER_MS
            else:
                out.append(h["at"])
        if due is not None:
            out.append(due)
    else:
        for h in hits:
            if not wait or not out or h["at"] - out[-1] >= wait:
                out.append(h["at"])
    return out if repeat else out[:1]


def _any_trade(path, sym: str, since: int) -> bool:
    db = connect(path, readonly=True)
    try:
        return db.execute("SELECT 1 FROM ticks WHERE symbol=? AND ts>=? LIMIT 1", (sym, since)).fetchone() is not None
    finally:
        db.close()


def _largest(path, sym: str, inst, day: int) -> dict:
    """The largest trades of the session opening at `day`, or of the newest of the six before it that ran its full hours (no
    holiday's early close or halt) and has trades stored. In a thread."""
    clock, db = RthClock(inst.rth), connect(path, readonly=True)
    try:
        for _ in range(7):
            close = sessions.next_session_start(day) - sessions.HOUR_MS
            if sessions.first_closure(day, close, inst.calendar) == close:
                rows = db.execute("SELECT SUM(size) n, side, ts FROM ticks WHERE symbol=? AND ts>=? AND ts<? GROUP BY ts, side "
                                  "ORDER BY n DESC, ts LIMIT ?", (sym, day, close, SIZES + 1)).fetchall()
                if rows:
                    return {"session": day, "more": len(rows) > SIZES,
                            "trades": [[n, side, int(bool(inst.rth) and clock.day(ts) is not None)] for n, side, ts in rows[:SIZES]]}
            day = sessions.previous_session_start(day)
        return {"session": None, "more": False, "trades": []}
    finally:
        db.close()


# ---- the routes ------------------------------------------------------------------------------------------------------------------
NOT_LOADED = "Order flow alerts did not load: see the server log"


def install(app, M):
    from fastapi import HTTPException, Query
    from pydantic import BaseModel, Field, StrictInt

    from .alerts import EVERY_MIN_MAX
    LAST = 4_102_444_800_000   # (2100)

    class FlowCheck(BaseModel):
        symbol: str = Field(max_length=20)
        flow: dict
        rearm_ticks: int = Field(8, ge=1, le=2000)
        repeat: bool = True
        every_min: StrictInt | None = Field(None, ge=0, le=EVERY_MIN_MAX)

    def fa() -> FlowAlerts:
        x = getattr(M(), "flow_alerts", None)
        if x is None:
            raise HTTPException(503, NOT_LOADED)
        return x

    def known(symbol: str) -> str:
        sym = symbol.upper()
        if sym not in M().instruments:
            raise HTTPException(404, f"unknown symbol {symbol}")
        return sym

    @app.get("/api/flow/hits")
    async def flow_hits(symbol: str, start: int = Query(0, ge=0, le=LAST), end: int = Query(LAST, ge=0, le=LAST),
                        limit: int = Query(500, ge=1, le=2000)):
        """The order flow alerts sent on a symbol (its chart's tags): the newest `limit`, oldest first."""
        x, sym = fa(), known(symbol)
        return {"symbol": sym, "hits": x.hits(sym, start, end, limit)}

    @app.get("/api/flow/status")
    async def flow_status():
        """What each order flow alert that is on is doing now, and the zones one watches."""
        return {"alerts": fa().status()}

    @app.get("/api/flow/sizes")
    async def flow_sizes(symbol: str):
        """The largest trades of the last full session: what a big trade alert's size starts from."""
        x, sym = fa(), known(symbol)
        return await x.sizes(sym)

    @app.post("/api/flow/check")
    async def flow_check(body: FlowCheck):
        """How often exactly this alert would have fired over the session before and this one so far."""
        x, sym = fa(), known(body.symbol)
        try:
            p = clean(body.flow, M().instruments[sym], body.rearm_ticks)
            return await x.check(sym, p, body.repeat, body.every_min or 0)
        except Busy:
            raise HTTPException(429, "Another check is running: try again in a moment") from None
        except TimeoutError:
            raise HTTPException(504, "It took too long: try longer bars or a larger size") from None
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None
