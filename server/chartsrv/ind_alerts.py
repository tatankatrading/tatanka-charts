"""Indicator alerts, as TradingView's: one series (an indicator's line on a minute, hour, daily, weekly or monthly
chart, or the price) crossing, crossing up, crossing down, above or below a value or another series; or against a
channel, its upper bound b and its lower bound c (each a series or a value): entering it (outside at the last closed
bar, inside now), exiting it, inside or outside it. On a bound is inside, as a price alert's channel; a bound may be
above the other (Ichimoku's spans swap places), the channel is between them.

The formulas are NinjaTrader 8's, the same as the chart's (ta.py, web/ta.js), so an alert fires on the value the chart
shows. Each (symbol, timeframe) with an indicator alert gets its own series, built from history as a chart's is, and
keeps running with no chart open: a 1W or 1M one is the chart's weekly or monthly bars (Monday to Friday trade dates,
calendar months; a holiday halt's session in the next day's), a week's or month's close checked when its last trading
day closes, the values of a copy on that timeframe (the higher-timeframe input), not a daily stand-in. Checked when a
bar closes (TradingView's "Once Per Bar Close"), or on every trade with the forming bar's value, at most once a bar
("Once Per Bar"); Once every N minutes adds a gap of N minutes from the last fire on top
(alerts.AlertEngine._ind_waits). A series is {ind, line, its settings} (any indicator in ta.IND; its settings: the
parameters, and its source, moving average types and their numbers where they are not the indicator's own, as the
chart's copy keeps them), or as saved before there were more: {ind: ema|sma, len}, {ind: rsi|rsi_avg, len, smooth},
{ind: macd|macd_avg|macd_diff, fast, slow, smooth}.

An alert's first look (after a restart, a gap fill, turning it on) steps its series through the closed bars, up to
3000. Long settings (Regression 1000, Ichimoku 500) make that seconds of work: whatever doesn't fit in a few
milliseconds on the event loop goes on in a worker process (workers.py), and the alert is checked once it is done. One
whose rest takes only a few more passes of the loop (Ichimoku at its defaults, HMA 100) is finished there instead."""
import asyncio
import itertools
import logging
import math
import sqlite3
import time
from dataclasses import replace
from datetime import timedelta

from . import sessions, ta, workers
from .bars import calendar_bucket, make_series, parse_spec
from .gapfill import filling
from .models import Bar, Tick
from .store import iter_bars_1m
from .ta import Ema, Macd, Rsi, Sma   # noqa: F401  (where they lived before ta.py)

log = logging.getLogger(__name__)
LINES = {"ema", "sma", "rsi", "rsi_avg", "macd", "macd_avg", "macd_diff"}   # the series saved before {ind, line}
CHANNELS = ("enter", "exit", "inside", "outside")   # against a channel: params b (its upper bound) and c (its lower)
DIRECTIONS = ("cross", "above", "below", "gt", "lt", *CHANNELS)
TWO_DECIMALS = {"rsi", "macd", "stoch", "stochrsi", "willr", "cci", "roc", "adx", "mfi", "rvol", "chop", "aroon"}   # else the price's decimals
VOLUME = {"obv", "volma", "adl"}
THREE_DECIMALS, FINE = {"bbw", "cmf"}, {"squeeze"}   # FINE: the price's decimals and two more, as the chart
ON_AT = "ind_alerts_on"   # the store's setting: [[alert id, when it was last turned on], ...] (IndicatorAlerts.on_at)
HALT_MS = 5 * 86_400_000   # a day's, week's or month's bar can hold a halted holiday's session, stamped that much before it at most
INLINE_S = 0.02   # CPU time a first look may replay history on the event loop, one at a time; the rest later:
LOOP_REST_S = 5 * INLINE_S   # one no longer than that on the loop's next passes (INLINE_S each), a longer one in a worker


class _Now:
    """The forming bar as of a trade: what an intrabar check steps on."""

    def __init__(self, bar, price: float):
        self.t, self.o, self.v = bar.t, bar.o, bar.v
        self.h, self.l, self.c = max(bar.h, price), min(bar.l, price), price


class Line:
    """One series of an alert: the price, a value, or an indicator line; group: the instrument's holiday group."""

    def __init__(self, d: dict, group: str | None = None):
        self.d, kind = d, d.get("ind")
        self.run, self.idx = None, 0
        if "line" in d:
            spec = ta.IND[kind]
            self.run = ta.runner(kind, {k: v for k, v in d.items() if k not in ("ind", "line")}, group)
            self.idx = spec["lines"].index(d["line"])
        elif kind in ("ema", "sma"):
            self.run = (Ema if kind == "ema" else Sma)(d["len"])
        elif kind in ("rsi", "rsi_avg"):
            self.run = Rsi(d["len"], d.get("smooth", 3))
        elif kind in ("macd", "macd_avg", "macd_diff"):
            self.run = Macd(d.get("fast", 12), d.get("slow", 26), d.get("smooth", 9))

    def step(self, bar, commit=True):
        kind = self.d.get("ind")
        if "value" in self.d:
            return self.d["value"]
        if kind == "price":
            return bar.c
        if "line" in self.d:
            return self.run.step(bar, commit)[self.idx]
        v = self.run.step(bar.c, commit)
        if kind in ("rsi", "rsi_avg"):
            return v[0 if kind == "rsi" else 1]
        if kind in ("macd", "macd_avg", "macd_diff"):
            return v[("macd", "macd_avg", "macd_diff").index(kind)]
        return v


def line_name(d: dict) -> str:
    if "value" in d:
        return f"{d['value']:.10g}"
    kind = d["ind"]
    if kind == "price":
        return "price"
    if "line" in d:   # "Bollinger(14,2) Upper", "ADX(14) +DI", "EMA(21)": the line's name when it isn't the indicator's
        label = _label(d)
        return f"{_ind_name(d)}{'' if label == ta.IND[kind]['name'] else ' ' + label}"
    return line_name(as_line(d))


def _plain(v: float) -> str:
    """A setting as the chart writes it: "3", "0.5", and "0.00003" (a ZigZag's points on a yen future), not "3e-05"."""
    s = f"{v:g}"
    return f"{v:.6f}".rstrip("0") if "e-" in s else s


def _ind_name(d: dict) -> str:
    """A line's indicator with its settings, "Bollinger(14,2)"; a source and moving average types not the indicator's own
    after them: "Keltner(20,2,close,EMA,ATR)"."""
    spec = ta.IND[d["ind"]]
    args = ",".join([*(_plain(d[k]) if isinstance(d[k], (int, float)) else str(d[k]) for k, *_ in spec["params"]),
                     *ta.calc_words(d["ind"], d)])
    return f"{spec['name']}{f'({args})' if args else ''}"


def _label(d: dict) -> str:
    """A line's own name: "Upper", "+DI", "EMA"."""
    return ta.LABELS[d["ind"]][ta.IND[d["ind"]]["lines"].index(d["line"])]


def as_line(d: dict) -> dict:
    """A series as saved before there were more indicators, as {ind, line, settings} (the chart's indLineNew)."""
    kind = d["ind"]
    if kind in ("ema", "sma"):
        return {"ind": kind, "line": "v", "len": d["len"]}
    if kind in ("rsi", "rsi_avg"):
        return {"ind": "rsi", "line": "rsi" if kind == "rsi" else "avg", "len": d["len"], "smooth": d.get("smooth", 3)}
    return {"ind": "macd", "line": {"macd": "macd", "macd_avg": "avg", "macd_diff": "diff"}[kind],
            "fast": d.get("fast", 12), "slow": d.get("slow", 26), "smooth": d.get("smooth", 9)}


def _int(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"{what}: a whole number {lo}-{hi}")
    return v


def clean_line(d, allow_value: bool) -> dict:
    if not isinstance(d, dict):
        raise ValueError("a series is {ind, line, its settings}, {ind: price} or {value}")
    if "line" in d:
        kind = d.get("ind")
        spec = ta.IND.get(kind) if isinstance(kind, str) else None
        if spec is None:
            raise ValueError(f"unknown indicator {kind!r}")
        if "no_alert" in spec:
            raise ValueError(f"{spec['name']} has no alerts: {spec['no_alert']}")
        if d["line"] not in spec["lines"]:
            raise ValueError(f"{spec['name']} has no line {d['line']!r}")
        out = {"ind": kind, "line": d["line"]}
        for k, dv, lo, hi, kd in spec["params"]:
            out[k] = ta.clean_value(kd, d.get(k, dv), lo, hi, f"{spec['name']} {k}")
        if kind == "macd" and out["fast"] >= out["slow"]:
            raise ValueError("MACD fast must be shorter than slow")
        out.update(ta.clean_calc(kind, d, spec["name"]))   # its source, moving average types and their numbers
        if not ta.line_on(kind, d["line"], out):   # RSI's bands with no SMA + Bollinger Bands: never a value
            label = ta.LABELS[kind][spec["lines"].index(d["line"])]
            raise ValueError(f"{spec['name']} has no {label} line with its smoothing set this way")
        return out
    if "value" in d:
        v = d["value"]
        if not allow_value or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError("value: a number (the second series only)")
        return {"value": float(v)}
    kind = d.get("ind")
    if kind == "price":
        return {"ind": "price"}
    if kind not in LINES:
        raise ValueError(f"unknown indicator {kind!r}")
    if kind in ("ema", "sma"):
        return {"ind": kind, "len": _int(d.get("len"), 1, 1000, "length")}
    if kind in ("rsi", "rsi_avg"):
        return {"ind": kind, "len": _int(d.get("len", 14), 2, 500, "RSI length"), "smooth": _int(d.get("smooth", 3), 1, 100, "RSI smooth")}
    fast, slow = _int(d.get("fast", 12), 1, 500, "MACD fast"), _int(d.get("slow", 26), 2, 500, "MACD slow")
    if fast >= slow:
        raise ValueError("MACD fast must be shorter than slow")
    return {"ind": kind, "fast": fast, "slow": slow, "smooth": _int(d.get("smooth", 9), 1, 500, "MACD smooth")}


def clean_params(a, b, spec: str, on: str, direction: str, rth: bool = False, c=None) -> dict:
    """An alert's params as stored. A channel (CHANNELS): b its upper bound, c its lower, each a series or a value (two
    values: the higher one b, as a price alert's channel keeps its edges in order); one on the price needs a line for a
    bound, so the alert stays an indicator's (two prices: a price alert)."""
    sp = parse_spec(spec)
    if sp.kind != "time" or (sp.cal in ("W", "M") and sp.mult != 1) or sp.size < 60 or (not sp.cal and sp.size % 60):
        raise ValueError("indicator alerts run on minute, hour, daily, weekly (1W) or monthly (1M) bars")
    if on not in ("close", "bar"):
        raise ValueError("on: close (bar close) or bar (intrabar, once a bar)")
    if direction not in DIRECTIONS:
        raise ValueError(f"direction: one of {', '.join(DIRECTIONS)}")
    a, b = clean_line(a, False), clean_line(b, True)
    if direction in CHANNELS:
        if c is None:
            raise ValueError("a channel needs its lower bound too (c)")
        c = clean_line(c, True)
        if a in (b, c):
            raise ValueError("a channel's bounds must be other series than the one it watches")
        if b == c:
            raise ValueError("a channel's two bounds must differ")
        if a == {"ind": "price"} and "value" in b and "value" in c:
            raise ValueError("a channel on the price needs a line of the indicator for a bound (two prices: a price alert)")
        if "value" in b and "value" in c and b["value"] < c["value"]:
            b, c = c, b
    elif c is not None:
        raise ValueError(f"only a channel ({', '.join(CHANNELS)}) has a lower bound")
    elif a == {"ind": "price"} and b.get("ind") == "price":
        raise ValueError("price against price is always equal")
    out = {"a": a, "b": b, **({"c": c} if c is not None else {}), "spec": sp.text, "on": on, "direction": direction}
    if rth:
        out["rth"] = True
    return out


def _run_of(d: dict) -> dict | None:
    """A line's indicator and settings, its line left out (two lines of one copy have the same), else None."""
    return {k: v for k, v in d.items() if k != "line"} if "line" in d else None


def _copy(x: dict, y: dict) -> bool:
    """Whether two series are the same line of the same bars: BandWidth's own, however far back its highest looks."""
    return {k: v for k, v in x.items() if k != "look"} == {k: v for k, v in y.items() if k != "look"}


def channel_name(p: dict) -> str:
    """A channel's bounds as the alert list writes them (the chart's indChanName), lower to upper: "Bollinger(14,2)
    Lower to Upper" (two lines of one copy: its name once), "30 to 70", "7000 to Bollinger(14,2) Upper"."""
    b, c = p["b"], p["c"]
    if _run_of(b) is not None and _run_of(b) == _run_of(c):
        return f"{line_name(c)} to {_label(b)}"
    return f"{line_name(c)} to {line_name(b)}"


# two lines of one copy that are its channel, as traders name it: no line names needed ("the Bollinger(14,2) channel")
_BANDS = ({"upper", "lower"}, {"bbu", "bbl"}, {"spanA", "spanB"})


def _channel_words(p: dict) -> tuple[str, str]:
    """What a message calls the channel: a name ("Bollinger(14,2)", "Pivots(Daily) S1 to R1"; '' for one of values or
    of lines of different series) and 'channel', or 'cloud' for Ichimoku's spans."""
    b, c = p["b"], p["c"]
    if _run_of(b) is None or _run_of(b) != _run_of(c):
        return "", "channel"
    pair = {b["line"], c["line"]}
    name = _ind_name(b) if pair in _BANDS else f"{_ind_name(b)} {_label(c)} to {_label(b)}"
    return name, "cloud" if pair == {"spanA", "spanB"} else "channel"


def describe(p: dict) -> str:
    ops = {"cross": "crossing", "above": "crossing up", "below": "crossing down", "gt": "greater than", "lt": "less than",
           "enter": "entering channel", "exit": "exiting channel", "inside": "inside channel", "outside": "outside channel"}
    other = channel_name(p) if p["direction"] in CHANNELS else line_name(p["b"])
    return (f"{line_name(p['a'])} {ops[p['direction']]} {other} on {p['spec']}{' RTH' if p.get('rth') else ''}"
            f"{' bar close' if p['on'] == 'close' else ''}")


# ---- evaluation --------------------------------------------------------------------------------------------------
_GEN = itertools.count(1)   # watch versions: a rebuilt watch never matches an alert's state from before


def _key(a) -> tuple[str, str, bool]:
    """The bars an alert runs on: symbol, bar spec, regular hours only."""
    return a.symbol, a.params["spec"], bool(a.params.get("rth"))


def _by_day(p: dict) -> bool:
    """Whether one of an alert's series starts anew each day, week or month (ADR's: ta.IND period)."""
    return any("line" in p.get(k, ()) and ta.IND.get(p[k].get("ind"), {}).get("period") for k in ("a", "b", "c"))


def _in_last(series, t: int) -> bool:
    """Whether the time t is in a series' last bar, or after it (a halted holiday's session is in the next day's bar,
    stamped after it)."""
    last = series.bars[-1].t
    return t >= last or (series.in_hours(t) and series.bucket(t) >= last)


class _Watch:
    def __init__(self, series):
        self.series = series
        self.ready = asyncio.Event()
        self.pending: list[Tick] = []
        self.version = 0   # set when its history is loaded
        # alert id -> this bar as it stood when the alert was made or turned on in it (None: nothing had traded in it yet), for
        # the alerts on such a series alone (_by_day): IndicatorAlerts._as_of
        self.as_of: dict[int, Bar | None] = {}


class _State:
    """An alert's two series (three: a channel's), moved on through the closed bars, and what it last saw. budget: that
    long (this thread's CPU time) stepping through them now, the rest left in `todo` for replay(); None: all of them."""

    def __init__(self, p: dict, w: _Watch, last_fired: int | None = None, ended: bool = False,
                 budget: float | None = None):
        self.a, self.b = Line(p["a"], w.series.group), Line(p["b"], w.series.group)
        self.c = Line(p["c"], w.series.group) if "c" in p else None   # a channel's lower bound
        self.version, self.done_t = w.version, None
        # the sides (0 a, 1 b, 2 c) whose level jumps (ta.IND final and opens), where something else moves against them: a
        # jump is no crossing, nor a way into or out of a channel (fair)
        spec = [ta.IND.get(p[k].get("ind"), {}) if "line" in p.get(k, ()) else {} for k in ("a", "b", "c")]
        jumps = [bool(x.get("final") or x.get("opens")) for x in spec]
        moves = p.get("direction") in ("cross", "above", "below", "enter", "exit") and any(
            "value" not in p[k] and not j for k, j in zip(("a", "b", "c"), jumps) if k in p)
        self.held, self.anew = ([i for i, x in enumerate(spec) if moves and x.get(f)] for f in ("final", "opens"))
        # ADR's lines start anew each day (ta.IND period): a crossing is from one trade to the next within the day, or as it
        # closes from its open, never from yesterday's close and yesterday's lines. For its first trade here (check), resume:
        # on since before this day, so from the day's open; as_of: made or turned on during it, before the app started: from
        # the day as it stood then; kept: (the roll then, last), from before its bars loaded again
        self.by_day, self.last = _by_day(p), None
        self.resume, self.as_of, self.kept, self.roll_seen = False, None, None, None
        # BandWidth against its own highest or lowest: the one of the bars before, which it can go past (the chart's takes
        # in the bar itself). side -> that line at the last closed bar
        self.prior = {i: None for i, k in enumerate(("a", "b", "c")) if (of := spec[i].get("of")) and p[k]["line"] in of[1]
                      and any(j != i and _copy(p.get(x, {}), {**p[k], "line": of[0]}) for j, x in enumerate(("a", "b", "c")))}
        self.pa = self.pb = self.pc = None     # at the last closed bar
        self.fired_t = None          # the bar it last fired in
        self.catch_up = False        # back from a worker: the bars that closed meanwhile checked, intrabar too
        self.rate = 0.0              # CPU time a bar as replay() last stopped short: what one of the rest takes
        bars = list(w.series.bars)
        self.todo = bars if ended else bars[:-1]   # the closed bars still to step through (ended: the last one too, _ended)
        self.replay(budget)
        # an intrabar alert that fired in the forming bar before a restart or a reload: still once a bar (a holiday
        # halt's fire is in the next day's bar, stamped after it)
        if (p["on"] == "bar" and bars and last_fired is not None and w.series.in_hours(last_fired)
                and w.series.bucket(last_fired) == bars[-1].t):
            self.fired_t = bars[-1].t

    def replay(self, budget: float | None = None) -> bool:
        """Steps on through the closed bars still to do, for up to `budget` seconds (None: to the end): whether it is
        done. The thread's own CPU time, so a busy PC pausing it doesn't count. Stopped short, it notes what a bar took
        in the second half of its time: about what the rest's bars take (not all of it: a long setting's first bars
        cost less, its windows still filling, Ichimoku's next to nothing)."""
        t0, todo, half = time.thread_time(), self.todo, None
        for i, bar in enumerate(todo):
            if budget is not None and i % 16 == 0:
                spent = time.thread_time() - t0
                if spent >= budget:
                    j, s = half or (0, 0.0)
                    self.todo, self.rate = todo[i:], (spent - s) / max(1, i - j)
                    return False
                if half is None and spent >= budget / 2:
                    half = i, spent
            self.close(bar, check=False)
        self.todo = []
        return True

    def __getstate__(self):
        # to a worker process: the bars still to do as plain tuples, several times quicker to pickle than Bars
        return {**self.__dict__, "todo": [(b.t, b.o, b.h, b.l, b.c, b.v) for b in self.todo]}

    def __setstate__(self, d: dict):
        self.__dict__.update(d, todo=[Bar(*x) for x in d["todo"]])

    def close(self, bar, check: bool = True) -> tuple:
        was = (self.pa, self.pb, self.pc)
        if check and self.by_day and self.pa is not None:   # the day as it opened (none after a roll)
            was = self.peek(Bar(bar.t, bar.o, bar.o, bar.o, bar.o, 0))
        now = [self.a.step(bar), self.b.step(bar), None if self.c is None else self.c.step(bar)]
        for i, v in self.prior.items():
            now[i], self.prior[i] = v, now[i]
        self.pa, self.pb, self.pc = now
        self.done_t = bar.t
        return self.fair(was, (self.pa, self.pb, self.pc))

    def fair(self, was: tuple, now: tuple) -> tuple:
        """What was before and is now, both against the same levels where a level jumps. A swing's or ZigZag's moves to a
        new turn as a bar closes: the bar counts against the level it traded under (else a new swing high over the price
        reads as a crossing that never was), the new one from the next bar on. Pivots move as a new period opens: its
        first bar counts against its own."""
        if self.held:
            now = tuple(was[i] if i in self.held else v for i, v in enumerate(now))
        if self.anew:
            was = tuple(now[i] if i in self.anew else v for i, v in enumerate(was))
        return was, now

    def peek(self, bar) -> tuple:
        """The series on the forming bar as of a trade (_Now), none of them moved on."""
        now = self.a.step(bar, False), self.b.step(bar, False), None if self.c is None else self.c.step(bar, False)
        return tuple(self.prior.get(i, v) for i, v in enumerate(now)) if self.prior else now


def _ended(series, ts: int) -> bool:
    """Whether a series' last bar has closed by `ts`, a time no bar opens: for an RTH-only series a trade after its
    regular hours (until the next RTH open) or a holiday's halt or early close in them, for a Globex one a moment the
    market is shut (16:00-17:00 CT, a weekend, a holiday; the watchdog checks then, as no trade comes). Not one stamped
    later (a holiday's short session counts toward the next day's bar), nor one of several days that goes on into the
    next session that trades."""
    if ts < series.bars[-1].t or ((not series.rth_only or series.in_hours(ts)) and sessions.is_open(ts, series.group)):
        return False
    if not series.calendar or series.spec.text == "1D" or series.bucket(ts) > series.bars[-1].t:
        return True
    # several days: also once its last day's regular hours are over, when the next session that trades (past a
    # weekend or a closed day) starts another group
    start = series.clock.locate(ts)
    if series.rth_only and ts < sessions.first_closure(*series.rth_clock.window(sessions.to_ct(start) + timedelta(hours=7)),
                                                       series.group):   # its trade date's RTH to come (to an early close)
        return False
    t = sessions.next_session_start(start)
    for _ in range(10):
        if sessions.is_open(t + 60_000, series.group) and not sessions._no_session(t + 60_000):
            break
        t = sessions.next_session_start(t)
    return calendar_bucket(sessions.counts_toward(t, series.group), series.calendar, series.spec.mult) > series.bars[-1].t


def inside(a: float, b: float, c: float) -> bool:
    """Whether a is in the channel between b and c, a bound included (either may be the upper one)."""
    return min(b, c) <= a <= max(b, c)


def met(direction: str, was: tuple, now: tuple) -> str | None:
    """'above' or 'below' when the condition holds (crossed, or is past), else None; against a channel (was and now
    with its lower bound third) the direction itself: entered (outside at the last closed bar, inside now), exited,
    inside or outside now."""
    if direction in CHANNELS:
        if None in now:
            return None
        here = inside(*now)
        if direction in ("inside", "outside"):
            return direction if here == (direction == "inside") else None
        if None in was:
            return None
        return direction if here != inside(*was) and here == (direction == "enter") else None
    a, b = now[:2]
    if a is None or b is None:
        return None
    if direction in ("gt", "lt"):
        return ("above" if a > b else None) if direction == "gt" else ("below" if a < b else None)
    pa, pb = was[:2]
    if pa is None or pb is None:
        return None
    d0, d1 = pa - pb, a - b
    if d0 <= 0 < d1 and direction in ("cross", "above"):
        return "above"
    if d0 >= 0 > d1 and direction in ("cross", "below"):
        return "below"
    return None


class IndicatorAlerts:
    def __init__(self, market):
        self.m = market
        self.watches: dict[tuple[str, str, bool], _Watch] = {}
        self.states: dict[int, _State] = {}
        self.replaying: dict[int, _State] = {}   # first looks whose history goes on later: not checked until done
        self._looked = None                      # the trade the last first look on the event loop was made on
        # first looks put off to the loop's next passes: alert id -> its trade, or the state of one a little short
        self._later: dict[int, Tick | _State] = {}
        self.roll_t: dict[str, int] = {}         # symbol -> when it last rolled to another contract
        # the ids on as of the last ensure() (None: not one yet), and those that came on since the start (made, edited or
        # turned on): what crossed before that is none of theirs
        self.live: set[int] | None = None
        self.afresh: set[int] = set()
        self.on_at: dict[int, int] = self._load_on()   # alert id -> when it was last turned on, kept for a restart (ON_AT)

    def _load_on(self) -> dict[int, int]:
        """on_at as saved; anything else in there is left out."""
        try:
            got = self.m.store.get_setting(ON_AT, []) or []
        except (sqlite3.Error, ValueError) as e:
            log.warning("when indicator alerts were turned on: not read: %s", e)
            return {}
        return {x[0]: x[1] for x in (got if isinstance(got, list) else ()) if isinstance(x, list) and len(x) == 2 and all(type(v) is int for v in x)}

    def _turned_on(self, ids: set[int], live: set[int]):
        """Those of `ids` came on now (made or turned back on); the ones no longer on are forgotten."""
        from .market import now_ms
        on_at = {i: t for i, t in self.on_at.items() if i in live} | dict.fromkeys(ids, now_ms())
        if on_at == self.on_at:
            return
        self.on_at = on_at
        try:
            self.m.store.set_setting(ON_AT, [[i, t] for i, t in on_at.items()])
        except sqlite3.Error as e:   # not written (a full disk): kept here all the same
            log.warning("when indicator alerts were turned on: not saved: %s", e)

    def _since(self, a) -> int:
        """When an alert was made or last turned on."""
        return max(a.created or 0, self.on_at.get(a.id, 0))

    def rolled(self, sym: str, ts: int):
        """`sym` moved to another contract: no alert compares a bar of the old one with the new one's prices (the
        jump by the roll's spread crosses nothing). Each forgets what it last saw once, from its next trade."""
        self.roll_t[sym] = ts

    def ensure(self):
        """Loads the series the enabled indicator alerts need (on the event loop, after alerts change)."""
        wanted = {_key(a) for a in self.m.alerts.alerts.values() if a.kind == "ind" and a.enabled}
        for key in wanted:
            if key in self.watches or key[0] not in self.m.instruments:
                continue
            inst = self.m.instruments[key[0]]
            w = self.watches[key] = _Watch(make_series(parse_spec(key[1]), inst.tick_size, inst.decimals, 3000, inst.rth,
                                                       studies=False, rth_only=key[2], group=inst.calendar))
            # the cut between stored rows and queued ticks, made now: a trade arriving before the load starts must
            # land on one side only
            from .market import now_ms
            m, sym = self.m, key[0]
            w.pending = m.flush_for_read(sym)
            cutoff = m.store.max_tick_rowid()
            last = m.m1[sym].last
            split = last.t if last and sym in m.m1_ticked else now_ms() // 60_000 * 60_000
            if w.pending:   # not written yet (a full disk): stored minutes are complete only before them
                split = min(split, min(tk.ts for tk in w.pending) // 60_000 * 60_000)
            asyncio.get_running_loop().create_task(self._load(key, w, cutoff, split))
        for key in list(self.watches):
            if key not in wanted:
                del self.watches[key]
        # an alert turned off, or fired and done, starts afresh when turned on: no crossing from while it was off
        live = {a.id for a in self.m.alerts.alerts.values() if a.kind == "ind" and a.enabled}
        came = live - self.live if self.live is not None else set()
        self.afresh = (self.afresh | came) & live
        self.live = live
        self._turned_on(came, live)
        self.states = {i: s for i, s in self.states.items() if i in live}
        self.replaying = {i: s for i, s in self.replaying.items() if i in live}   # what comes back for them is dropped

    async def _load(self, key, w: _Watch, cutoff: int, split: int):
        from .market import build_history, now_ms
        m, (sym, spec, _) = self.m, key
        try:
            t0 = time.perf_counter()
            await asyncio.to_thread(build_history, m.store.path, w.series, sym, parse_spec(spec), cutoff, split, now_ms())
            await m._older_days(sym, w.series, parse_spec(spec))   # little stored: daily bars from Yahoo, as the chart
            await self._as_of(key, w, split)
            for tk in w.pending:
                w.series.on_tick(tk)
            log.info("indicator alerts for %s %s ready in %.1fs", sym, spec, time.perf_counter() - t0)
        except Exception:
            log.exception("indicator alert history failed for %s %s", sym, spec)
        finally:
            w.pending = []
            w.version = next(_GEN)
            w.ready.set()

    async def _as_of(self, key, w: _Watch, split: int):
        """w.as_of for the alerts made or turned on in w's last bar before the app started: an ADR line crossed while the
        app was out is measured from there, not from the day's open (it may have been crossed before the alert was on).
        From the stored minutes, the one it came on in whole: a cross in that same minute stays quiet. A failure leaves
        them without one: they start at their first trade, as one made now does."""
        def missed(a) -> bool:
            return a.kind == "ind" and a.enabled and _key(a) == key and a.params.get("on") == "bar" and a.id not in self.afresh and _by_day(a.params)
        try:
            since = sorted((t, a.id) for a in self.m.alerts.alerts.values() if missed(a) and w.series.bars and _in_last(w.series, t := self._since(a)))
            if since:
                w.as_of = await asyncio.to_thread(self._bars_at, key, w.series, since, split)
        except Exception:
            log.exception("indicator alerts for %s %s: the day as they came on not read", *key[:2])

    def _bars_at(self, key, series, since: list[tuple[int, int]], split: int) -> dict[int, Bar | None]:
        """The last bar of `series` as it stood at each time of `since` ((time, alert id), in order), None before its first
        trade. split: stored minutes are complete before it."""
        inst, last, out, rest = self.m.instruments[key[0]], series.bars[-1], {}, list(since)
        own = make_series(parse_spec(key[1]), inst.tick_size, inst.decimals, 10, inst.rth, studies=False, rth_only=key[2], group=inst.calendar)
        now = lambda: replace(own.bars[-1]) if own.bars and own.bars[-1].t == last.t else None   # noqa: E731
        for b in iter_bars_1m(self.m.store.path, key[0], last.t - HALT_MS, split):
            while rest and rest[0][0] < b.t:
                out[rest.pop(0)[1]] = now()
            if not rest:
                break
            own.on_bar(b)
        for t, i in rest:   # in the minute the app started in: as it stands
            out[i] = now() if t < split else replace(last)
        return out

    def on_tick(self, tk: Tick):
        for (sym, *_), w in self.watches.items():
            if sym != tk.symbol:
                continue
            if w.ready.is_set():
                w.series.on_tick(tk)
            else:
                w.pending.append(tk)

    def check(self, a, tk: Tick) -> str | None:
        """The alert's message if it fires on this trade, else None."""
        p = a.params
        w = self.watches.get(_key(a))
        if w is None or not w.ready.is_set() or not w.series.bars or filling(self.m, a.symbol):
            return None
        st = self.states.get(a.id)
        ended = _ended(w.series, tk.ts)   # a session's last bar closes with its hours (an RTH chart's with its regular hours)
        if st is None or st.version != w.version:
            if (busy := self.replaying.get(a.id)) is not None and busy.version == w.version:
                return None   # its history still replays in a worker
            budget = self._budget(tk)
            if budget == 0:   # this trade made a first look already: this one right after it, with time of its own
                self._put_off(a, tk)
                return None
            old, st = st, _State(p, w, a.last_fired, ended, budget)
            # an ADR alert whose bars load again (a gap fill) goes on from the last trade it saw, one the app starts with from
            # the day's open, or from the day as it was when the alert was made or turned on in it: a line crossed since still
            # fires, once a day. One that came on while the app runs starts at its first trade
            st.kept = (old.roll_seen, old.last) if old is not None and old.last else None
            if st.by_day and a.id not in self.afresh:
                st.as_of = w.as_of.get(a.id) if _in_last(w.series, self._since(a)) else None
                st.resume = not _in_last(w.series, self._since(a)) or (a.id in w.as_of and st.as_of is None)
            self.replaying.pop(a.id, None)   # one of older bars (before a gap fill): dropped when it comes back
            if st.todo:   # not done in its time: the rest later, so ticks, pages and other alerts go on meanwhile
                self.states.pop(a.id, None)
                self.replaying[a.id] = st
                if st.rate * len(st.todo) <= LOOP_REST_S:   # a few passes more (Ichimoku at its defaults, HMA 100):
                    self._put_off(a, st)   # on the loop's next passes, not behind long replays
                else:   # long settings: in a worker
                    asyncio.get_running_loop().create_task(self._replay(a.id, st))
            else:
                self.states[a.id] = st
            return None   # the first look never fires
        bars, out = w.series.bars, None
        closed = []   # bars that closed since the last trade (normally none or one), from the newest back
        for i in range(len(bars) - (1 if ended else 2), -1, -1):
            if st.done_t is not None and bars[i].t <= st.done_t:
                break
            closed.append(bars[i])
        for bar in reversed(closed):
            was, now = st.close(bar)
            # right after a worker's replay an intrabar alert checks them too: no trade saw a crossing whose bar closed
            # while it replayed. Only those of this trade's session: not the last session's, an hour or a weekend late
            catch_up = st.catch_up and bar.t >= sessions.session_start(tk.ts)
            if (p["on"] == "close" or catch_up) and st.fired_t != bar.t and (side := met(p["direction"], was, now)):
                st.fired_t = bar.t
                out = self._message(a, side, now, bar)
        st.catch_up = False
        rt = self.roll_t.get(a.symbol)
        if rt is not None and st.roll_seen != rt:   # a roll since: from its first bar after it
            st.roll_seen = rt
            if st.done_t is None or st.done_t < rt:
                st.pa = st.pb = st.pc = st.last = st.as_of = None
                st.resume = False
        if st.kept is not None:   # the last trade seen before its bars loaded again, of the same contract
            if st.kept[0] == rt:
                st.last = st.kept[1]
            st.kept = None
        # the forming bar against the last closed one, as TradingView's crossover; an RTH chart's bars take no
        # overnight trade, so neither does its intrabar check. Not one checked as closed already (a print a moment after an
        # early close): stepped again on top of itself, it would count as the bar before too
        if p["on"] == "bar" and w.series.in_hours(tk.ts) and st.done_t != bars[-1].t:
            forming = bars[-1]
            now = st.peek(_Now(forming, tk.price))
            was = (st.pa, st.pb, st.pc)
            if st.by_day:   # against the trade before; the first one it sees of a day, against that day's open
                if st.last and st.last[0] == forming.t:
                    was = st.last[1]
                elif st.last or st.resume or (st.as_of and st.as_of.t < forming.t):
                    was = st.peek(Bar(forming.t, forming.o, forming.o, forming.o, forming.o, 0))
                else:   # (the day as the alert came on in it, before a restart)
                    was = st.peek(st.as_of) if st.as_of else (None, None, None)
                st.last = forming.t, now
            was, now = st.fair(was, now)
            if st.fired_t != forming.t and (side := met(p["direction"], was, now)):
                st.fired_t = forming.t
                out = self._message(a, side, now, forming)
        return out

    def _budget(self, tk: Tick) -> float | None:
        """How long a first look may replay history on the event loop now: INLINE_S for a trade's first, 0 for the
        others (AlertEngine checks every alert on the same trade): those are put off. None with no event loop (a
        script, a test calling check()): all of it, there and then."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return None
        if self._looked is tk:
            return 0.0
        self._looked = tk
        return INLINE_S

    def _put_off(self, a, item: Tick | _State):
        """A first look its trade had no time left for: made on the event loop's next passes, one a pass, each with
        the whole INLINE_S. So a symbol's first looks are all made right after its first trade (about 20 ms each),
        however far apart its trades are (none steps over the bars of the trades to come). Only one whose rest takes
        longer than LOOP_REST_S leaves it to a worker: one a little over (Stochastics on a busy PC, Ichimoku at its
        defaults, HMA 100) is queued again with its _State, its rest on the next passes, not seconds behind long
        replays there. Queued once, in its place."""
        if not self._later:
            asyncio.get_running_loop().call_soon(self._look_later)
        self._later[a.id] = item

    def _look_later(self):
        """The next first look put off, as on a trade of its own, or the rest of one a little short; the others on
        the passes after it. Only a first look, which never fires: one paused or deleted meanwhile, or made by a trade
        since, is passed over, and a rest whose bars loaded again too."""
        while self._later:
            aid, item = next(iter(self._later.items()))   # queued while it is made: one a little short stays first
            a = self.m.alerts.alerts.get(aid)   # paused or deleted meanwhile: none
            w = self.watches.get(_key(a)) if a is not None and a.kind == "ind" and a.enabled else None
            if isinstance(item, _State):   # the rest of one, with the whole INLINE_S again
                if w is None or self.replaying.get(aid) is not item or item.version != w.version:
                    del self._later[aid]
                    continue
                if item.replay(INLINE_S):   # done (else the rest on the next pass): checked from the next trade on,
                    del self._later[aid], self.replaying[aid]   # the bars that closed meanwhile too
                    item.catch_up = True
                    self.states[aid] = item
                break
            if w is None or any((s := d.get(aid)) is not None and s.version == w.version
                                for d in (self.states, self.replaying)):   # a trade made it since
                del self._later[aid]
                continue
            try:
                self.check(a, Tick(item.symbol, item.ts, item.price, 0, 0))   # a Tick of its own: the whole INLINE_S
            except Exception:   # one bad alert must not stop the others
                log.exception("alert %s failed", aid)
            if self._later.get(aid) is item:   # not a little short
                del self._later[aid]
            break
        if self._later:
            asyncio.get_running_loop().call_soon(self._look_later)

    async def _replay(self, aid: int, st: _State):
        """The rest of a first look's replay, in a worker process. Kept unless the alert was paused or deleted
        meanwhile, or a newer one started (its bars loaded again: a gap fill); bars that closed meanwhile are checked
        on the next trade, an intrabar alert's too (those of that trade's session)."""
        t0 = time.perf_counter()
        try:
            done = await workers.run("study", workers.replay_alert, st)
        except Exception:   # left as it is: tried again when its bars load again or it is turned on, not on every trade
            log.exception("indicator alert %s history failed", aid)
            return
        if self.replaying.get(aid) is st:
            del self.replaying[aid]
            done.catch_up = True
            self.states[aid] = done
            log.info("indicator alert %s ready in %.1fs", aid, time.perf_counter() - t0)

    def _message(self, a, side: str, now: tuple, bar) -> str:
        p, inst = a.params, self.m.instruments[a.symbol]

        def f(d, v):
            kind = d.get("ind", "")
            if kind in VOLUME or d.get("line") == "on":
                return f"{v:.0f}"
            if d.get("line") == "used":
                return f"{v:.0f}%"
            if kind in THREE_DECIMALS:
                return f"{v:.3f}"
            if kind in FINE:
                return f"{v:.{inst.decimals + 2}f}"
            # on the price scale: as the chart writes prices (a Treasury's in 32nds: 110'165)
            return f"{v:.2f}" if kind in TWO_DECIMALS or kind.startswith(("rsi", "macd")) else inst.fmt(v)

        def typed(d, v):   # a value as the series it is against is written, unless that would round it (used 62.5%, 38.25)
            x = f(d, v)
            try:
                return x if abs(float(x.rstrip("%")) - v) < 1e-9 else f"{v:.10g}{'%' if x.endswith('%') else ''}"
            except ValueError:   # (32nds)
                return x
        if p["direction"] in CHANNELS:
            # "ES entered the Bollinger(14,2) 5m channel at 7210.25 (7198.50 to 7230.00)", "ES RSI(14,3) is outside
            # the 5m channel at 71.20 (30.00 to 70.00)": a bound that is a value written as the series it bounds
            name, word = _channel_words(p)
            bounds = sorted((now[k], typed(p["a"], now[k]) if "value" in p[x] else f(p[x], now[k])) for k, x in ((1, "b"), (2, "c")))
            verb = {"enter": "entered", "exit": "left", "inside": "is inside", "outside": "is outside"}[side]
            who = "" if p["a"].get("ind") == "price" else f" {line_name(p['a'])}"
            return (f"{a.symbol}{who} {verb} the {name + ' ' if name else ''}{p['spec']} {word} at {f(p['a'], now[0])} "
                    f"({bounds[0][1]} to {bounds[1][1]})")
        if p["a"].get("line") == "on" and "value" in p["b"]:   # the squeeze is 1 (on) or 0: said in words
            fired = side == "below" and p["direction"] != "lt"
            return f"{a.symbol} {p['spec']}: {_ind_name(p['a'])} {'fired, the squeeze is off' if fired else 'is on' if now[0] else 'is off'}"
        verb = {"gt": "above", "lt": "below"}.get(p["direction"], f"crossed {side}")
        b = typed(p["a"], p["b"]["value"]) if "value" in p["b"] else line_name(p["b"])   # a value on the price scale as a price
        return (f"{a.symbol} {p['spec']}: {line_name(p['a'])} {f(p['a'], now[0])} {verb} {b}"
                f"{'' if 'value' in p['b'] or p['b'].get('ind') == 'price' else ' ' + f(p['b'], now[1])}")
