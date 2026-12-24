"""Indicator alerts against a channel, as TradingView's Entering, Exiting, Inside and Outside Channel: a series (the price
or a line) and an upper and a lower bound, each a line of the indicator or a value. On a bound is inside. Checked on bar
close and intrabar (once a bar) for each band indicator, values as bounds, a value exactly on a bound, Once every N
minutes, a restart, a roll, a worker's replay, the API and the message; alerts saved before run as they did. The
dialog's part is in test_ind_channel_web.py."""
import asyncio
import pickle
import random
import time
from types import SimpleNamespace

import pytest

from chartsrv import ind_alerts as ia
from chartsrv import ta
from chartsrv.bars import make_series, parse_spec
from chartsrv.models import Tick
from test_ind_alerts import T0, _alert, _engine, _feed, _feed_at
from test_review_fixes import build_market

PRICE = {"ind": "price"}
SMA1 = {"ind": "sma", "line": "v", "len": 1}   # the close itself: exact numbers for the edges
BBU, BBL = {"ind": "boll", "line": "upper", "len": 20, "dev": 2}, {"ind": "boll", "line": "lower", "len": 20, "dev": 2}


def chan(a, b, c, direction, on="close", spec="1m", rth=False):
    return ia.clean_params(a, b, spec, on, direction, rth, c)


# ---- params: checked, kept in order, named ---------------------------------------------------------------------------

def test_a_channels_params_are_checked_kept_and_named():
    p = chan(PRICE, BBU, BBL, "enter")
    assert p == {"a": PRICE, "b": {**BBU, "dev": 2.0}, "c": {**BBL, "dev": 2.0}, "spec": "1m", "on": "close", "direction": "enter"}
    assert list(p) == ["a", "b", "c", "spec", "on", "direction"]   # the order the dialog compares an edit in (sameAlert)
    assert ia.describe(p) == "price entering channel Bollinger(20,2) Lower to Upper on 1m bar close"
    v = chan({"ind": "rsi", "line": "rsi"}, {"value": 30}, {"value": 70}, "inside", "bar", "5m", True)
    assert (v["b"], v["c"], v["rth"]) == ({"value": 70.0}, {"value": 30.0}, True)   # two values: the higher one the upper
    assert ia.describe(v) == "RSI(14,3) inside channel 30 to 70 on 5m RTH"
    cloud = chan(PRICE, {"ind": "ichimoku", "line": "spanA"}, {"ind": "ichimoku", "line": "spanB"}, "exit", spec="1h")
    assert ia.describe(cloud) == "price exiting channel Ichimoku(9,26,52,26) Span B to Span A on 1h bar close"
    mixed = chan(PRICE, BBU, {"value": 6800}, "outside")
    assert ia.describe(mixed) == "price outside channel 6800 to Bollinger(20,2) Upper on 1m bar close"
    kt = {"ind": "kelt", "len": 20, "mult": 2, "src": "close", "ma": {"basis": "ema", "bands": "atr"}}
    assert ia.channel_name(chan(PRICE, {**kt, "line": "upper"}, {**kt, "line": "lower"}, "enter")) == "Keltner(20,2,close,EMA,ATR) Lower to Upper"
    other = {**BBU, "len": 50}   # another copy's line: each by its whole name
    assert ia.channel_name(chan(PRICE, other, BBL, "enter")) == "Bollinger(20,2) Lower to Bollinger(50,2) Upper"
    bad = [
        (PRICE, BBU, None, "enter", "lower bound too"),
        (PRICE, BBU, BBL, "cross", "only a channel"),
        (PRICE, PRICE, BBL, "exit", "other series"),
        (BBU, BBU, {"value": 1}, "inside", "other series"),
        (SMA1, {"value": 1}, SMA1, "inside", "other series"),
        (PRICE, BBU, BBU, "outside", "must differ"),
        (SMA1, {"value": 5}, {"value": 5.0}, "inside", "must differ"),
        (PRICE, {"value": 1}, {"value": 2}, "enter", "needs a line"),
        (PRICE, BBU, {"ind": "boll", "line": "nope"}, "enter", "no line"),
        (PRICE, BBU, {"value": float("nan")}, "enter", "value"),
        (PRICE, BBU, {"value": True}, "enter", "value"),
        (PRICE, BBU, BBL, "into", "direction"),
        ({"value": 1}, BBU, BBL, "enter", "value"),
    ]
    for a, b, c, d, why in bad:
        with pytest.raises(ValueError, match=why):
            chan(a, b, c, d)


def test_alerts_saved_before_are_as_they_were():
    """A crossing's params are as before (no lower bound) and an alert stored before, its series in the old form, runs
    with no lower bound: met takes its two values as before."""
    assert ia.clean_params({"ind": "ema", "len": 9}, PRICE, "5m", "close", "cross") == \
        {"a": {"ind": "ema", "len": 9}, "b": PRICE, "spec": "5m", "on": "close", "direction": "cross"}
    w = ia._Watch(make_series(parse_spec("1m"), 0.25, 2, studies=False))
    st = ia._State({"a": {"ind": "ema", "len": 3}, "b": PRICE, "spec": "1m", "on": "close", "direction": "cross"}, w)
    assert st.c is None and st.pc is None
    assert ia.met("cross", (1.0, 2.0, None), (3.0, 2.0, None)) == "above" and ia.met("lt", (None,) * 3, (1.0, 2.0, None)) == "below"
    assert ia.met("cross", (1.0, 2.0), (3.0, 2.0)) == "above"   # (two values, as before)


# ---- the conditions on exact numbers: values as bounds, on a bound -------------------------------------------------

# one-minute bars closing at these (4 trades each at the close), the SMA(1) between 100 and 101 on each
CLOSES = [99, 99.75, 100, 100.5, 101, 101.25, 101, 102, 99, 100.5, 100.5]
WANT = {"enter": [2, 6, 9], "exit": [5, 7], "inside": [2, 3, 4, 6, 9, 10], "outside": [0, 1, 5, 7, 8]}


@pytest.mark.parametrize("direction", ["enter", "exit", "inside", "outside"])
@pytest.mark.parametrize("on", ["close", "bar"])
def test_each_condition_with_values_and_a_value_exactly_on_a_bound(tmp_path, monkeypatch, direction, on):
    """On a bound is inside (100 and 101 both are): 99.75 to 100 enters, 101 to 101.25 exits, 101.25 to 101 enters again.
    102 to 99 leaps over the channel: neither entering nor exiting. Inside and Outside fire each bar they hold. Bar close
    fires on the first trade after the bar; intrabar on its first trade that meets it (each bar's trades are at its
    close here), but never on the very first trade (the first look)."""
    ind = _engine(tmp_path, monkeypatch)
    a = _alert(chan(SMA1, {"value": 100}, {"value": 101}, direction, on))
    got = _feed(ind, a, [float(c) for c in CLOSES for _ in range(4)])
    bars = [i // 4 - (1 if on == "close" else 0) for i, _ in got]
    assert bars == [b for b in WANT[direction] if b < len(CLOSES) - (1 if on == "close" else 0)]
    if on == "bar":   # on the bar's first trade: once a bar
        assert all(i % 4 == (1 if i < 4 else 0) for i, _ in got)


def test_intrabar_is_against_the_last_close_and_once_a_bar(tmp_path, monkeypatch):
    """As TradingView's: the forming bar's value now against the last closed bar's. In and out of the channel twice in
    one bar that closes outside: Entering once intrabar, never on bar close; Exiting intrabar from a close inside."""
    trades = [99.0] * 4 + [100.0, 99.0, 100.25, 99.0] + [100.5] * 4 + [100.5, 102.0, 100.5, 102.0] + [100.5] * 8
    want = {("enter", "bar"): [4, 8, 16], ("enter", "close"): [12, 20], ("exit", "bar"): [13], ("exit", "close"): [16]}
    for (direction, on), idx in want.items():
        (tmp_path / f"{direction}{on}").mkdir()
        ind = _engine(tmp_path / f"{direction}{on}", monkeypatch)
        a = _alert(chan(SMA1, {"value": 101}, {"value": 100}, direction, on))
        assert [i for i, _ in _feed(ind, a, trades)] == idx, (direction, on)


def test_a_bound_may_be_above_the_other():
    """Ichimoku's spans change places: the channel is between them whichever is higher, a bound included."""
    for b, c in ((101.0, 100.0), (100.0, 101.0)):
        assert ia.met("inside", (None,) * 3, (100.0, b, c)) == "inside" and ia.met("inside", (None,) * 3, (101.0, b, c)) == "inside"
        assert ia.met("outside", (None,) * 3, (101.25, b, c)) == "outside" and ia.met("outside", (None,) * 3, (100.0, b, c)) is None
        assert ia.met("enter", (99.0, b, c), (100.0, b, c)) == "enter" and ia.met("exit", (100.0, b, c), (99.75, b, c)) == "exit"
        assert ia.met("enter", (100.0, b, c), (100.5, b, c)) is None and ia.met("exit", (99.0, b, c), (102.0, b, c)) is None
    assert ia.met("enter", (None, 101.0, 100.0), (100.5, 101.0, 100.0)) is None   # nothing seen at the last close yet
    assert ia.met("inside", (99.0, 101.0, 100.0), (100.5, None, 100.0)) is None   # a bound still warming up


# ---- each band indicator, bar for bar against its lines --------------------------------------------------------------

def _walk(n=320, seed=11):
    """One-minute bars as trades: open, a high, a low (or the low first), close; a random walk on ES's tick with runs that
    break out of the bands and come back."""
    rnd, p, out = random.Random(seed), 6800.0, []
    for i in range(n):
        drift = 1.5 if (i // 40) % 3 == 0 else -1.5 if (i // 40) % 3 == 1 else 0
        c = round((p + drift + rnd.gauss(0, 2.5)) * 4) / 4
        h, lo = max(p, c) + rnd.randint(0, 6) * 0.25, min(p, c) - rnd.randint(0, 6) * 0.25
        out.append([p, h, lo, c] if rnd.random() < 0.5 else [p, lo, h, c])
        p = c
    return out


def _expected(walk, a, b, c, direction, on):
    """The bars a channel alert fires in, worked out here from ta.runner's lines: each closed bar (bar close), or each
    trade's forming bar as _Now has it (intrabar, the first that meets it in a bar), against the last closed bar."""
    runs = {}

    def run_of(d):
        if "line" not in d:
            return None
        key = repr(sorted((k, v) for k, v in d.items() if k != "line"))
        if key not in runs:
            runs[key] = (ta.runner(d["ind"], {k: v for k, v in d.items() if k not in ("ind", "line")}), {})
        return runs[key]

    series = [(d, run_of(d)) for d in (a, b, c)]

    def values(bar, commit):
        for r, memo in {id(r[0]): r for _, r in series if r}.values():
            memo["v"] = r.step(bar, commit)
        return tuple(bar.c if d.get("ind") == "price" else d["value"] if "value" in d
                     else r[1]["v"][ta.IND[d["ind"]]["lines"].index(d["line"])] for d, r in series)

    def cond(was, now):
        if None in now:
            return False
        here = min(now[1:]) <= now[0] <= max(now[1:])
        if direction in ("inside", "outside"):
            return here == (direction == "inside")
        return was is not None and None not in was and here != (min(was[1:]) <= was[0] <= max(was[1:])) and here == (direction == "enter")

    fired, was = [], None
    for k, trades in enumerate(walk):
        t = T0 + k * 60_000
        if on == "bar":
            for j, px in enumerate(trades):
                if k == 0 and j == 0:
                    continue   # the first look
                bar = SimpleNamespace(t=t, o=trades[0], h=max(trades[:j + 1]), l=min(trades[:j + 1]), c=px, v=j + 1)
                if cond(was, values(bar, False)):
                    fired.append(k)
                    break
        now = values(SimpleNamespace(t=t, o=trades[0], h=max(trades), l=min(trades), c=trades[-1], v=4), True)
        if on == "close" and cond(was, now) and k < len(walk) - 1:   # (the last bar: no trade after it closes it)
            fired.append(k)
        was = now
    return fired


BANDS = [
    ("Bollinger", PRICE, {"ind": "boll", "line": "upper", "len": 20, "dev": 1.5}, {"ind": "boll", "line": "lower", "len": 20, "dev": 1.5}),
    ("Keltner, NinjaTrader's", PRICE, {"ind": "kelt", "line": "upper"}, {"ind": "kelt", "line": "lower"}),
    ("Keltner, TradingView's", PRICE, {"ind": "kelt", "line": "upper", "len": 20, "mult": 1, "src": "close", "ma": {"basis": "ema", "bands": "atr"}},
     {"ind": "kelt", "line": "lower", "len": 20, "mult": 1, "src": "close", "ma": {"basis": "ema", "bands": "atr"}}),
    ("Donchian", PRICE, {"ind": "donch", "line": "upper", "len": 14}, {"ind": "donch", "line": "lower", "len": 14}),
    ("regression channel", PRICE, {"ind": "linreg", "line": "upper", "len": 35, "width": 1}, {"ind": "linreg", "line": "lower", "len": 35, "width": 1}),
    ("Ichimoku cloud", PRICE, {"ind": "ichimoku", "line": "spanA", "conv": 5, "base": 13, "span": 26, "disp": 13},
     {"ind": "ichimoku", "line": "spanB", "conv": 5, "base": 13, "span": 26, "disp": 13}),
    ("RSI in its bands", {"ind": "rsi", "line": "rsi", "len": 14, "smooth": 14, "ma": {"smooth": "bb"}, "bbDev": 1},
     {"ind": "rsi", "line": "bbu", "len": 14, "smooth": 14, "ma": {"smooth": "bb"}, "bbDev": 1},
     {"ind": "rsi", "line": "bbl", "len": 14, "smooth": 14, "ma": {"smooth": "bb"}, "bbDev": 1}),
    ("RSI between 40 and 60", {"ind": "rsi", "line": "rsi"}, {"value": 60}, {"value": 40}),
    ("Stochastics %K between 20 and 80", {"ind": "stoch", "line": "k"}, {"value": 80}, {"value": 20}),
    ("CCI in its bands", {"ind": "cci", "line": "v", "ma": {"smooth": "bb"}}, {"ind": "cci", "line": "bbu", "ma": {"smooth": "bb"}},
     {"ind": "cci", "line": "bbl", "ma": {"smooth": "bb"}}),
    ("price between Bollinger's upper and a value", PRICE, {"ind": "boll", "line": "upper"}, {"value": 6790}),
]


@pytest.mark.parametrize("name,a,b,c", BANDS, ids=[x[0] for x in BANDS])
def test_each_band_indicator_fires_where_its_lines_say(tmp_path, monkeypatch, name, a, b, c):
    """The price in Bollinger, Keltner (NinjaTrader's and TradingView's), Donchian, the regression channel and
    Ichimoku's cloud; RSI and CCI in their bands; RSI and Stochastics between values; the price between a line and a
    value: each condition, on bar close and intrabar, fires in the bars the lines say (worked out here from ta.runner on
    the watch's own bars). The price never leaves a Donchian channel (its lines take in the bar's own high and low)."""
    walk = _walk()
    for direction in ia.CHANNELS:
        for on in ("close", "bar"):
            sub = tmp_path / f"{direction}{on}"
            sub.mkdir()
            ind = _engine(sub, monkeypatch)
            p = chan(a, b, c, direction, on)
            got = _feed(ind, _alert(p), [px for trades in walk for px in trades])
            bars = [i // 4 - (1 if on == "close" else 0) for i, _ in got]
            want = _expected(walk, p["a"], p["b"], p["c"], direction, on)
            assert bars == want, (name, direction, on)
            if name == "Donchian" and a == PRICE:
                assert (direction in ("enter", "exit", "outside")) == (not bars), (direction, on)
            elif direction in ("enter", "exit"):
                assert bars, (name, direction, on)   # it does happen on this walk


# ---- how often, a restart, a roll, a worker ----------------------------------------------------------------------------

def _watch(m, spec="1m"):
    w = m.ind_alerts.watches[("ES", spec, False)] = ia._Watch(make_series(parse_spec(spec), 0.25, 2, studies=False))
    w.ready.set()
    w.version = 1
    return w


def test_once_every_n_minutes_and_a_restart(tmp_path, monkeypatch):
    """Inside Channel fires each bar it holds (Every time), at most once in N minutes with Once every N minutes; the last
    fire is stored, so the wait holds through a restart, and the alert's params come back as saved."""
    inside = chan(SMA1, {"value": 6000}, {"value": 8000}, "inside")
    fired = {}

    def run(m, minutes):
        for k in minutes:
            for j in range(4):
                tk = Tick("ES", T0 + k * 60_000 + j * 15_000, 7000.0, 1, 1)
                m.ind_alerts.on_tick(tk)
                m.alerts.on_tick(tk)

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        _watch(m)
        fired["every"] = m.store.add_alert("ES", "ind", inside, True, "")
        fired["five"] = m.store.add_alert("ES", "ind", {**inside, "every_min": 5}, True, "")
        m.alerts_changed()
        run(m, range(0, 7))
        m2, _ = build_market(tmp_path, monkeypatch)   # a restart, on the same database
        assert m2.alerts.alerts[fired["five"]].params == {**inside, "every_min": 5}
        _watch(m2)
        m2.alerts_changed()
        run(m2, range(7, 13))
        return [(e["alert_id"], (e["ts"] - T0) // 60_000) for e in reversed(m2.store.list_events(100))]
    events = asyncio.run(go())
    every = [t for i, t in events if i == fired["every"]]
    five = [t for i, t in events if i == fired["five"]]
    # each bar on the first trade after it (bar 0's at minute 1); the restart's first trade is a first look (minute 7)
    assert every == [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12]
    assert five == [1, 6, 11]


def test_intrabar_fires_once_a_bar_across_a_restart(tmp_path, monkeypatch):
    """An intrabar Entering Channel that fired in the forming bar, then a restart or a gap fill (its bars loaded again):
    not again in that bar, again in the next one that enters."""
    ind = _engine(tmp_path, monkeypatch)
    a = _alert(chan(SMA1, {"value": 101}, {"value": 100}, "enter", "bar"))
    trades = [(T0 + k * 15_000, px) for k, px in enumerate([99.0] * 4 + [100.5, 99.0, 100.5, 99.0])]   # in, out, in: once
    got = _feed_at(ind, a, trades)
    assert [ts for ts, _ in got] == [T0 + 60_000] and got[0][1] == "ES SMA(1) entered the 1m channel at 100.50 (100.00 to 101.00)"
    a.last_fired = got[0][0]   # as AlertEngine stores it
    w2 = ia._Watch(make_series(parse_spec("1m"), 0.25, 2, studies=False))
    for ts, px in trades:
        w2.series.on_tick(Tick("ES", ts, px, 1, 1))
    w2.ready.set()
    w2.version = ind.watches[("ES", "1m", False)].version + 1
    ind.watches[("ES", "1m", False)] = w2
    # in that bar: the first look, back in (not again), out at its close; the next bar comes in: again
    later = [(T0 + 119_000, 100.5), (T0 + 119_300, 100.75), (T0 + 119_600, 99.0), (T0 + 121_000, 100.5)]
    assert [ts for ts, _ in _feed_at(ind, a, later)] == [T0 + 121_000]


def test_a_roll_forgets_the_last_close(tmp_path, monkeypatch):
    """After a contract roll an Entering or Exiting Channel never compares a bar of the old contract with the new one's
    prices (the jump by the roll's spread enters nothing): what it saw is forgotten, all three series, until a bar of
    the new one closes."""
    prices = [5950.0] * 8 + [6005.0] * 8 + [5990.0] * 4 + [6005.0] * 4   # out (old), in (new), out, in
    trades = [(T0 + k * 15_000, px) for k, px in enumerate(prices)]
    for rolled, want in ((False, [8, 20]), (True, [20])):
        (tmp_path / str(rolled)).mkdir()
        ind = _engine(tmp_path / str(rolled), monkeypatch)
        a = _alert(chan(SMA1, {"value": 6010}, {"value": 6000}, "enter", "bar"))
        got = _feed_at(ind, a, trades[:8])
        if rolled:   # the new contract's first trade is next (market.on_contract)
            ind.rolled("ES", T0 + 2 * 60_000)
        got += _feed_at(ind, a, trades[8:])
        assert [(ts - T0) // 15_000 for ts, _ in got] == want, rolled


def test_a_channels_state_goes_to_a_worker_and_back():
    """A long first look goes on in a worker process (pickled): the lower bound's runner and value go with it."""
    w = ia._Watch(make_series(parse_spec("1m"), 0.25, 2, studies=False))
    for k, px in enumerate([px for trades in _walk(60) for px in trades]):
        w.series.on_tick(Tick("ES", T0 + k * 15_000, px, 1, 1))
    p = chan(PRICE, {"ind": "linreg", "line": "upper", "len": 20}, {"ind": "linreg", "line": "lower", "len": 20}, "exit")
    whole = ia._State(p, w)
    part = ia._State(p, w, budget=0.0)
    assert part.todo
    back = pickle.loads(pickle.dumps(part))
    assert back.c is not None and back.replay()
    assert (back.pa, back.pb, back.pc, back.done_t) == (whole.pa, whole.pb, whole.pc, whole.done_t) and whole.pc is not None


# ---- the message -----------------------------------------------------------------------------------------------------

def test_the_message_says_what_happened_with_the_numbers(tmp_path, monkeypatch):
    """In plain words with the numbers: what it watched, what it did, the channel and its bounds low to high, each in the
    decimals of what it is (the price's, an oscillator's two, a volume's none)."""
    m, _ = build_market(tmp_path, monkeypatch)
    ind = ia.IndicatorAlerts(m)

    def say(sym, p, side, now):
        return ind._message(SimpleNamespace(symbol=sym, params=p), side, now, None)
    assert say("ES", chan(PRICE, BBU, BBL, "enter", spec="5m"), "enter", (7210.25, 7230.0, 7198.5)) == \
        "ES entered the Bollinger(20,2) 5m channel at 7210.25 (7198.50 to 7230.00)"
    assert say("ES", chan(PRICE, BBU, BBL, "exit", spec="5m"), "exit", (7231.0, 7230.0, 7198.5)) == \
        "ES left the Bollinger(20,2) 5m channel at 7231.00 (7198.50 to 7230.00)"
    rsi = chan({"ind": "rsi", "line": "rsi"}, {"value": 70}, {"value": 30}, "outside", spec="15m")
    assert say("CL", rsi, "outside", (71.234, 70.0, 30.0)) == "CL RSI(14,3) is outside the 15m channel at 71.23 (30.00 to 70.00)"
    span = {"ind": "ichimoku", "conv": 9, "base": 26, "span": 52, "disp": 26}
    cloud = chan(PRICE, {**span, "line": "spanA"}, {**span, "line": "spanB"}, "inside", spec="1h")
    assert say("GC", cloud, "inside", (4012.3, 4001.2, 4020.0)) == "GC is inside the Ichimoku(9,26,52,26) 1h cloud at 4012.3 (4001.2 to 4020.0)"
    piv = chan(PRICE, {"ind": "pivots", "line": "r1"}, {"ind": "pivots", "line": "s1"}, "enter", spec="5m")
    assert say("CL", piv, "enter", (65.4, 66.1, 64.9)) == "CL entered the Pivots(Daily) S1 to R1 5m channel at 65.40 (64.90 to 66.10)"
    mixed = chan(PRICE, BBU, {"value": 7000}, "enter")
    assert say("ES", mixed, "enter", (7100.0, 7230.0, 7000.0)) == "ES entered the 1m channel at 7100.00 (7000.00 to 7230.00)"
    obv = chan({"ind": "obv", "line": "v"}, {"value": 2e6}, {"value": -5e5}, "inside")
    assert say("NQ", obv, "inside", (1234567.8, 2e6, -5e5)) == "NQ OBV is inside the 1m channel at 1234568 (-500000 to 2000000)"


def test_a_channel_alert_fires_and_is_sent_through_the_engine(tmp_path, monkeypatch):
    """Through the whole path (AlertEngine on each trade): the message as above, then the last price as for any alert."""
    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        _watch(m)
        m.store.add_alert("ES", "ind", chan(SMA1, {"value": 7000}, {"value": 7001}, "enter", "bar"), True, "note")
        m.alerts_changed()
        for k, px in enumerate([6999.0, 6999.0, 6999.0, 6999.0, 7000.5, 7000.75]):
            tk = Tick("ES", T0 + k * 15_000, px, 1, 1)
            m.ind_alerts.on_tick(tk)
            m.alerts.on_tick(tk)
        return [e["message"] for e in m.store.list_events(10)]
    assert asyncio.run(go()) == ["ES SMA(1) entered the 1m channel at 7000.50 (7000.00 to 7001.00) · note (last 7000.50)"]


# ---- the API ---------------------------------------------------------------------------------------------------------

def test_the_api_takes_a_channel_and_keeps_it_through_an_edit_and_a_restart(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from chartsrv.app import app
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    body = {"symbol": "ES", "kind": "ind", "a": PRICE, "b": BBU, "c": BBL, "spec": "5m", "on": "bar", "direction": "inside", "repeat": True}
    with TestClient(app) as cl:
        r = cl.post("/api/alerts", json=body)
        assert r.status_code == 201, r.text
        a = r.json()
        assert a["params"] == {"a": PRICE, "b": {**BBU, "dev": 2.0}, "c": {**BBL, "dev": 2.0}, "spec": "5m", "on": "bar", "direction": "inside"}
        vals = cl.post("/api/alerts", json={**body, "a": {"ind": "rsi", "line": "rsi"}, "b": {"value": 30}, "c": {"value": 70}, "direction": "exit"})
        assert vals.status_code == 201 and vals.json()["params"]["b"] == {"value": 70.0}
        for bad, why in [({"c": None}, "lower bound"), ({"direction": "cross"}, "only a channel"), ({"c": BBU}, "differ"),
                         ({"a": PRICE, "b": {"value": 1}, "c": {"value": 2}}, "needs a line")]:
            r = cl.post("/api/alerts", json={**body, **bad})
            assert r.status_code == 400 and why in r.json()["detail"], (bad, r.text)
        r = cl.post("/api/alerts", json={"symbol": "ES", "kind": "price", "price": 7000, "direction": "inside"})
        assert r.status_code == 400 and "indicator alerts" in r.json()["detail"]
        assert cl.post("/api/alerts", json={"symbol": "ES", "kind": "price", "price": 7000, "price2": 7010, "direction": "enter"}).status_code == 201
        # an edit of its trigger, message and expiry (the dialog's PATCH when the condition is as it was) keeps it
        future = int(time.time() * 1000) + 86_400_000
        e = cl.patch(f"/api/alerts/{a['id']}", json={"enabled": True, "repeat": True, "note": "n", "expires": future, "every_min": 15})
        assert e.status_code == 200 and e.json()["params"] == {**a["params"], "every_min": 15, "expires": future}
        # the dialog's replacement of one with another condition
        r = cl.post("/api/alerts", json={**body, "direction": "outside", "replaces": a["id"]})
        assert r.status_code == 201 and r.json()["params"]["direction"] == "outside"
        kept = {x["id"]: x["params"] for x in cl.get("/api/alerts").json()}
    with TestClient(app) as cl:   # a restart
        assert {x["id"]: x["params"] for x in cl.get("/api/alerts").json()} == kept
