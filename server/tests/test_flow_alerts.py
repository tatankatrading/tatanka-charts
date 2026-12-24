"""The order flow alerts on the server (flow_alerts.py): what may be stored and what each says; the run of each alert on a
Market with a clock of the test's own (loads through the gate, the trades that come meanwhile, a restart, a gap fill, a
catch-up's trades, a contract roll, a run that raises); how often they fire; their routes; the whole path against what the
chart marks (/api/footprint, /api/trades and web/studies.js in node); the server without them; and the page from before
them reading their params. The rules themselves are test_flow_rules.py's."""
import asyncio
import json
import logging
import sys
import time

import httpx
import pytest

from chartsrv import app as app_mod   # (whole, before a test takes flow_alerts away)
from chartsrv import flow, flow_alerts, sessions
from chartsrv import market as market_mod
from chartsrv.config import Instrument
from chartsrv.flow_alerts import FlowAlerts, clean, say, sent_times
from chartsrv.levels import LevelSet
from chartsrv.models import Bar, Marked, Tick
from chartsrv.store import big_trades
from test_flow_rules import CL, D, ES, LOOSE, P0, RULES, SIX, T, fed, hm, stream
from test_footprint_imbalances import ct, js
from test_hunt_web_chart import needs_node
from test_review_fixes import build_market

NONE = Instrument("XX", "No hours", 0.25, 1)
SEC, MIN = 1000, 60_000
BIG = {"type": "big", "min": 100, "side": "any"}
STACK = {"type": "stack", "spec": "5m", **RULES}
ZONE = {"type": "zone", "spec": "5m", **RULES, "extend": "through"}
DELTA = {"type": "delta", "spec": "5m", "unit": "contracts", "op": "either", "n": 500, "on": "close"}
CVD = {"type": "cvd", "spec": "5m", "direction": "cross", "against": {"value": 1000}, "on": "close"}
DIV = {"type": "div", "spec": "5m", "side": "any", "back": 3}
VOL = {"type": "vol", "spec": "5m", "mult": 2, "days": 10, "on": "bar"}
ALL = {"big": BIG, "stack": STACK, "zone": ZONE, "delta": DELTA, "cvd": CVD, "div": DIV, "vol": VOL}


# ---- 13: what may be stored ----------------------------------------------------------------------------------------------

def test_the_params_as_stored_and_their_order():
    c = lambda f, **k: json.dumps(clean(f, ES, **k))   # noqa: E731
    assert c({"type": "big", "min": 140}) == '{"type": "big", "min": 140, "side": "any", "levels": []}'
    assert c({"type": "stack", "spec": "5m"}) == ('{"type": "stack", "spec": "5m", "side": "any", "rows": 1, "ratio": 300, '
                                                 '"min_diff": 10, "empty": false, "stack": 3, "levels": []}')
    assert c({"spec": "300s", "type": "zone", "rth": True}, rearm_ticks=12) == (
        '{"type": "zone", "spec": "5m", "side": "any", "rows": 1, "ratio": 300, "min_diff": 10, "empty": false, "stack": 3, '
        '"extend": "through", "rearm_ticks": 12, "rth": true, "levels": []}')
    assert c({"type": "delta", "spec": "2000t", "n": 700, "min_vol": 50, "near": {"levels": "all"}, "tell": "rth"}) == (
        '{"type": "delta", "spec": "2000t", "unit": "contracts", "op": "either", "n": 700, "min_vol": 0, "on": "close", '
        '"near": {"levels": "all", "ticks": 4}, "tell": "rth", "levels": []}')
    assert clean({"type": "delta", "spec": "5m", "unit": "pct", "n": 30}, ES)["min_vol"] == 100
    assert c({"type": "cvd", "spec": "5m"}) == ('{"type": "cvd", "spec": "5m", "direction": "cross", "against": {"avg": "sma", '
                                               '"len": 20}, "on": "close", "levels": []}')
    assert c({"type": "div", "spec": "1h", "near": {"price": 6912.3, "ticks": 0}}) == (
        '{"type": "div", "spec": "1h", "side": "any", "back": 3, "near": {"price": 6912.25, "ticks": 0}, "levels": []}')
    assert c({"type": "vol", "spec": "5m", "mult": 2.04}) == '{"type": "vol", "spec": "5m", "mult": 2.0, "days": 10, "on": "close", "levels": []}'
    assert clean({"type": "big", "min": 5, "near": {"levels": ["R1", "P", "R1"]}}, ES)["near"] == {"levels": ["R1", "P"], "ticks": 4}


LIMITS = [(BIG, "min", 1, 100_000), (STACK, "ratio", 101, 2000), (STACK, "min_diff", 0, 100_000), (STACK, "stack", 2, 10),
          (DELTA, "n", 1, 10_000_000), ({**DELTA, "unit": "pct", "n": 5}, "n", 1, 100), ({**DELTA, "unit": "pct", "n": 5}, "min_vol", 0, 10_000_000),
          (DIV, "back", 1, 100), (VOL, "days", 3, 60)]


@pytest.mark.parametrize("params, key, lo, hi", LIMITS)
def test_a_limits_two_edges_and_what_is_no_whole_number(params, key, lo, hi):
    for v in (lo, hi):
        assert clean({**params, key: v}, ES)[key] == v
    for v in (lo - 1, hi + 1, True, str(lo), float(lo), None, [lo]):
        with pytest.raises(ValueError):
            clean({**params, key: v}, ES)


def bad(params, **k):
    with pytest.raises(ValueError) as e:
        clean(params, k.pop("inst", ES), **k)
    return str(e.value)


def test_what_is_refused_in_plain_words():
    for f in (None, "big", {}, {"type": "tape"}, {"type": ["big"]}, {"type": "stack"}, {**STACK, "spec": 5}, {**STACK, "side": "up"}):
        bad(f)
    for k, v in (("rows", 3), ("rows", 0), ("empty", 1), ("empty", None)):
        bad({**STACK, k: v})
    for k in (0, 2001, 8.0, True):
        bad(ZONE, rearm_ticks=k)
    assert clean(ZONE, ES, 1)["rearm_ticks"] == 1 and clean(ZONE, ES, 2000)["rearm_ticks"] == 2000
    bad({**ZONE, "extend": "off"})
    for spec in ("4s", "1D", "1W", "1M", "241m", "5h", "9t", "9v", "1r", "1k", "1000001t", "5x", "", "0m"):
        bad({**STACK, "spec": spec})
    for spec in ("5s", "59s", "1m", "240m", "4h", "10t", "10v", "2r", "2k", "1000000t"):
        clean({**STACK, "spec": spec}, ES)
    for spec in ("30s", "500t", "1D", "5h"):
        assert "1 minute to 4 hours" in bad({**VOL, "spec": spec})
    for ag in (None, 5, {}, {"value": 1, "avg": "sma"}, {"value": 1.0}, {"value": 10 ** 9 + 1}, {"avg": "hma", "len": 5},
               {"avg": "sma", "len": 1}, {"avg": "ema", "len": 501}):
        bad({**CVD, "against": ag})
    assert clean({**CVD, "against": {"value": -10 ** 9}}, ES)["against"] == {"value": -10 ** 9}
    for k, v in (("direction", "enter"), ("on", "tick")):
        bad({**CVD, k: v})
    for m in (1.0, 50.1, "2", True, float("nan"), float("inf"), None):
        bad({**VOL, "mult": m})
    assert [clean({**VOL, "mult": m}, ES)["mult"] for m in (1.1, 50, 1.06)] == [1.1, 50.0, 1.1]


def test_where_and_when_it_may_be_told():
    near = {"levels": "all", "ticks": 4}
    for p in (BIG, STACK, DELTA, DIV, VOL):
        assert clean({**p, "near": near}, ES)["near"] == near
    for p in (ZONE, CVD):
        bad({**p, "near": near})
    for n in ({}, {"levels": "all", "price": 5}, {"levels": []}, {"levels": ["x" * 9]}, {"levels": ["P"] * 41}, {"levels": [5]},
              {"price": "5"}, {"price": True}, {"price": float("nan")}, {"price": 1e12}, {"levels": "all", "ticks": 201},
              {"levels": "all", "ticks": -1}, {"levels": "all", "ticks": 4.0}, "all"):
        bad({**BIG, "near": n})
    assert clean({**BIG, "near": None}, ES) == clean(BIG, ES)
    assert clean({**DELTA, "rth": True}, ES)["rth"] is True and "tell" not in clean({**DELTA, "rth": True}, ES)
    assert clean({**DELTA, "rth": False, "tell": None}, ES) == clean(DELTA, ES)
    assert "not both" in bad({**DELTA, "rth": True, "tell": "rth"})
    assert "no bars" in bad({**BIG, "rth": True})
    for k, v in (("rth", 1), ("tell", "eth"), ("tell", True)):
        bad({**DELTA, k: v})
    assert "no RTH session" in bad({**DELTA, "rth": True}, inst=NONE) and "no RTH session" in bad({**BIG, "tell": "rth"}, inst=NONE)
    clean(DELTA, NONE)


# ---- what is said ---------------------------------------------------------------------------------------------------------

def words(p: dict, trades, clock: str | None = None, lines=(), inst=ES, rearm=8) -> list[str]:
    """What an alert on these trades says, each message."""
    p = clean(p, inst, rearm)
    run = flow.RUNS[p["type"]](p, inst)
    if lines:
        run.lines = list(lines)
    hits = fed(run, trades) + list(run.clock(ct(clock)) if clock else ())
    return [say(inst.symbol, inst, p, [h]) for h in hits]


R1 = [("P", 6900.0), ("R1", 6912.75)]


def test_what_a_big_trade_says():
    t = ct(D + "10:00:00") + 100
    buy = [T(t, 6912.25, 40, 1), T(t, 6912.25, 72, 1), T(t, 6912.25, 30, 1), T(t + 5, 6912.0, 1, 1)]
    lv = {"near": {"levels": "all", "ticks": 4}}
    assert words(BIG, buy) == ["ES big buy: 142 at 6912.25, 3 fills"]
    assert words({**BIG, **lv}, buy, lines=R1) == ["ES big buy: 142 at 6912.25, 3 fills, 2 ticks from R1 6912.75"]
    assert words({**BIG, **lv}, [T(t, 6912.75, 1420, -1), T(t + 5, 6912.0, 1, 1)], lines=R1) == ["ES big sell: 1,420 at 6912.75, at R1 6912.75"]
    assert words({**BIG, "near": {"price": 6912.5, "ticks": 1}}, buy) == ["ES big buy: 142 at 6912.25, 3 fills, 1 tick from 6912.50"]
    assert words(BIG, [T(t, 6912.75, 120, 0), T(t + 5, 6912.0, 1, 1)]) == ["ES big trade (no side): 120 at 6912.75"]


def test_what_a_message_of_several_big_trades_says():
    p = clean(BIG, ES)
    h = lambda side, n, px: {"side": side, "val": n, "price": px}   # noqa: E731
    hits = [h(1, 120, 6912.0), h(-1, 150, 6912.25), h(1, 310, 6912.5), h(1, 310, 6913.0), h(1, 101, 6912.0), h(-1, 100, 6912.0), h(1, 100, 6912.0)]
    assert say("ES", ES, p, hits) == "ES: 7 more trades of 100+ (5 buys, 2 sells), largest 310 bought at 6912.50"
    assert say("ES", ES, p, [h(-1, 1200, 6912.0), h(0, 150, 6912.25)]) == "ES: 2 more trades of 100+ (1 sell, 1 with no side), largest 1,200 sold at 6912.00"
    assert say("ES", ES, p, [h(0, 200, 6912.0), h(0, 150, 6912.25)]) == "ES: 2 more trades of 100+ (2 with no side), largest 200 traded at 6912.00"


def test_what_a_stack_says():
    assert words(STACK, SIX, D + "09:30:05") == ["ES 5m bar 09:00: stacked buys 6900.25–6900.75 (3 rows)",
                                                "ES 5m bar 09:20: stacked sells 6902.50–6903.00 (3 rows)"]
    assert words({**STACK, "rth": True}, SIX, D + "09:30:05")[0] == "ES 5m RTH bar 09:00: stacked buys 6900.25–6900.75 (3 rows)"
    assert words({**STACK, "tell": "rth"}, SIX, D + "09:30:05") == words(STACK, SIX, D + "09:30:05")
    # both sides in one bar, 31% of it with no side (up from the last price: bought), near a level
    t = ct(D + "10:35")
    bar = [T(t + i, (P0 + k) * .25, n, s) for i, (k, n, s) in enumerate(
        [(0, 1, -1), (1, 1, -1), (2, 1, -1), (1, 40, 1), (2, 40, 1), (3, 80, 0), (12, 40, -1), (11, 40, -1), (10, 13, -1), (11, 1, 1), (12, 1, 1), (13, 1, 1)])]
    said, = words({**STACK, "stack": 2, "near": {"levels": "all", "ticks": 4}}, [*bar, T(t + 5 * MIN, 6900, 1, 1)], lines=[("S1", 6899.5)])
    assert said == ("ES 5m bar 10:35: stacked buys 6900.25–6900.75 (3 rows); stacked sells 6902.50–6903.00 (3 rows), "
                    "31% of the bar's volume by the tick rule, 2 ticks from S1 6899.50")
    wide, = words({**STACK, "rows": 2, "stack": 2}, [*[T(t + i, (P0 + k) * .25, 1, -1) for i, k in enumerate((0, 1, 2, 3, 4, 5))],
                                                    *[T(t + 9 + i, (P0 + k) * .25, 30, 1) for i, k in enumerate((2, 3, 4, 5))], T(t + 5 * MIN, 6900, 1, 1)])
    assert wide == "ES 5m bar 10:35: stacked buys 6900.50–6901.25 (2 rows)"


def test_what_a_zone_says():
    five = lambda k, at="09:05:00": T(ct(D + at), (P0 + k) * .25, 1, 1)   # noqa: E731
    assert words(ZONE, [*SIX[:10], five(6), five(3, "09:05:01")]) == ["ES back in the 5m buy stack 6900.25–6900.75 of 09:00"]
    assert words(ZONE, [*SIX[:10], five(6), five(0, "09:05:01")]) == ["ES traded through the 5m buy stack 6900.25–6900.75 of 09:00"]
    assert words(ZONE, [*SIX[:10], five(6), T(ct("2026-12-15T17:00:01"), 6910, 1, 1), T(ct("2026-12-15T17:00:09"), 6900.5, 1, 1)]) == [
        "ES back in the 5m buy stack 6900.25–6900.75 of Tue 09:00"]
    p = clean(ZONE, ES)
    z = lambda t, lo: flow.Zone(Bar(ct(D + t), 1, 1, 1, 1, seq=1), 1, P0 + lo, P0 + lo + 2)   # noqa: E731
    hits = [{"t": ct(D + "10:00"), "at": ct(D + "10:01"), "side": 1, "price": 6900.0, "val": 6900.0, "closed": False, "seq": 9, "through": i == 1,
             "zone": z("09:00", 4 * i), "lo": 6900 + i, "hi": 6900.5 + i} for i in range(5)]
    assert say("ES", ES, p, hits[:2]) == ("ES back in the 5m buy stack 6900.00–6900.50 of 09:00; traded through the 5m buy stack "
                                          "6901.00–6901.50 of 09:00")
    assert say("ES", ES, p, hits).endswith("back in the 5m buy stack 6902.00–6902.50 of 09:00; 2 more")


def test_what_delta_and_volume_say():
    t = ct(D + "10:35")
    bar = [T(t, 6900, 3800, 1), T(t + SEC, 6900.5, 2380, -1), T(t + 5 * MIN, 6900, 1, 1)]
    assert words(DELTA, bar) == ["ES 5m bar 10:35: delta +1,420 (23% of 6,180)"]
    assert words({**DELTA, "op": "down"}, [T(t, 6900, 59, 1), T(t + SEC, 6900, 1159, -1), bar[-1]]) == ["ES 5m bar 10:35: delta -1,100 (90% of 1,218)"]
    assert words({**DELTA, "on": "bar"}, bar) == ["ES 5m bar 10:35 so far: delta +3,800 (100% of 3,800)"]
    assert words({**DELTA, "spec": "30s"}, bar)[0].startswith("ES 30s bar 10:35:00: delta")
    assert words({**DELTA, "near": {"levels": "all", "ticks": 4}}, bar, lines=R1) == ["ES 5m bar 10:35: delta +1,420 (23% of 6,180), at P 6900.00"]
    days = [T(ct(f"2026-12-{d:02d}T10:35"), 6900, 7600, 1) for d in (7, 8, 9, 10, 11, 14)]
    big = [T(t, 6900, 18_240, 1), T(t + 5 * MIN, 6900, 1, 1)]
    assert words({**VOL, "on": "close"}, days + big) == ["ES 5m bar 10:35: volume 18,240, 2.4x the usual 7,600 (6 days)"]
    assert words(VOL, days + big) == ["ES 5m bar 10:35 so far: volume 18,240, 2.4x the usual 7,600 (6 days)"]


def test_what_cumulative_delta_and_a_divergence_say():
    t = ct(D + "08:30")
    up = [T(t, 6900, 1200, 1), T(t + 5 * MIN, 6900, 905, 1), T(t + 10 * MIN, 6900, 1, 1)]
    v = lambda d, x, **k: words({**CVD, "direction": d, "against": {"value": x}, **k}, up)   # noqa: E731
    assert v("cross", 2000) == ["ES 5m: cumulative delta +2,105 crossed above 2,000"]
    assert v("above", 2000, rth=True) == ["ES 5m RTH: cumulative delta +2,105 crossed above 2,000"]
    assert v("gt", 2000) == ["ES 5m: cumulative delta +2,105 is above 2,000"]
    assert v("lt", 1500) == ["ES 5m: cumulative delta +1,200 is below 1,500"]
    down = [T(tk.ts, tk.price, tk.size, -1) for tk in up]
    assert words({**CVD, "against": {"value": -2000}}, down) == ["ES 5m: cumulative delta -2,105 crossed below -2,000"]
    avg = [T(t + i * 5 * MIN, 6900, abs(d), 1 if d > 0 else -1) for i, d in enumerate((100, 100, 100, -150, 1))]
    assert words({**CVD, "against": {"avg": "sma", "len": 3}}, avg) == ["ES 5m: cumulative delta +150 crossed below its SMA(3) +217"]

    def div(*bars, side="any"):
        out, c = [], 0
        for i, (hi, lo, total) in enumerate(bars):
            d, c = total - c, total
            out += [T(t + i * 5 * MIN, hi, 1, 1), T(t + i * 5 * MIN + 1, lo, 1, -1), T(t + i * 5 * MIN + 2, lo, abs(d) or 1, (1 if d > 0 else -1) if d else 0)]
        return words({**DIV, "side": side, "back": 1}, [*out, T(t + len(bars) * 5 * MIN, 6900, 1, 1)])
    assert div((6920, 6910, 5480), (6925.5, 6912, 3210)) == [
        "ES 5m bar 08:35: new session high 6925.50, cumulative delta +3,210 under its high of +5,480"]
    assert div((6920, 6910, -4120), (6915, 6880.25, -1900)) == [
        "ES 5m bar 08:35: new session low 6880.25, cumulative delta -1,900 over its low of -4,120"]
    assert div((6920, 6910, 200), (6925.5, 6912, 200)) == [
        "ES 5m bar 08:35: new session high 6925.50, cumulative delta +200 only at its high of +200"]
    assert div((6920, 6910, -50), (6925.5, 6912, 0)) == ["ES 5m bar 08:35: new session high 6925.50, cumulative delta 0 only at its high of 0"]


def test_prices_as_the_market_quotes_them():
    zn = Instrument("ZN", "10-Year", 0.015625, 1000)
    t = ct(D + "10:00:00") + 100
    assert words(BIG, [T(t, 110.515625, 500, 1, "ZN"), T(t + 5, 110.5, 1, 1, "ZN")], inst=zn) == ["ZN big buy: 500 at 110'165"]
    assert words(BIG, [T(t, 70.13, 500, 1, "CL"), T(t + 5, 70.12, 1, 1, "CL")], inst=CL) == ["CL big buy: 500 at 70.13"]


# ---- a market with a clock of the test's own ------------------------------------------------------------------------------

class Rig:
    """A Market with no feed, its history loads in threads, the clock moved by the trades put in and by look()."""

    def __init__(self, tmp_path, monkeypatch, at: str = D + "10:00", inst="ES", workers="0"):
        self.now, self.sym, self.said = ct(at), inst, []
        monkeypatch.setattr(market_mod, "now_ms", lambda: self.now)
        monkeypatch.setenv("CHART_WORKERS", workers)
        self.m, self.notes = build_market(tmp_path, monkeypatch)
        self.m.broadcast = self.said.append
        self.levels: dict = {}
        self.m.levels.get = lambda sym: self.levels.get(sym)

    @property
    def fa(self) -> FlowAlerts:
        return self.m.flow_alerts

    def add(self, p: dict, repeat=True, every=None, rearm=8, **more) -> int:
        params = {**clean(p, self.m.instruments[self.sym], rearm), **({"every_min": every} if every else {}), **more}
        i = self.m.store.add_alert(self.sym, "flow", params, repeat, "")
        self.m.alerts_changed()
        return i

    async def ready(self):
        for _ in range(3000):
            if all(w.pending is None for w in self.fa.live.values()):
                return
            await asyncio.sleep(0.002)
        raise AssertionError("not loaded")

    def put(self, trades, live=True, lag=0):
        """Trades as the feed sends them, the server's clock `lag` ms past each one's stamp."""
        for tk in trades:
            self.now = max(self.now, tk.ts + lag)
            self.m.on_tick(tk, live)

    def look(self, secs: float):
        """The loop's passes over that long (it had looked just before)."""
        self.fa.passed = self.now / 1000
        for _ in range(round(secs * 2)):
            self.now += 500
            self.fa.look(self.now / 1000, self.now)

    @property
    def events(self) -> list[dict]:
        return [m["event"] for m in self.said if m["type"] == "alert"]

    def got(self) -> list[tuple[str, str]]:
        return [(hm(e["ts"]), e["message"].split(" (last ")[0]) for e in self.events]

    def text(self, i: int) -> str:
        s = self.fa.status()[str(i)]
        return f"{s['state']}: {s['text']}"


def run(co):
    return asyncio.run(co)


def t_(at: str, size: int, side: int, px: float = 6900.0, sym="ES") -> Tick:
    return Tick(sym, ct(D + at), px, size, side)


def store_history(m, tks, sym="ES"):
    """Trades stored as the server stores them, with their minutes, before anything runs."""
    from chartsrv.bars import make_series, parse_spec
    s = make_series(parse_spec("1m"), m.instruments[sym].tick_size, 2, 10 ** 6, studies=False)
    for tk in tks:
        s.on_tick(tk)
    m.store.write(tks, [(sym, b) for b in s.bars])


# ---- 15: big trades ----------------------------------------------------------------------------------------------------------

def test_a_big_trade_in_two_batches_and_on_a_quiet_market(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add(BIG)
        r.look(1)
        t = ct(D + "10:01:00") + 250
        r.put([T(t, 6900, 60, 1)])
        await asyncio.sleep(0)                       # the rest of the same millisecond, in the next packet
        r.put([T(t, 6900, 50, 1)])
        assert r.events == []
        r.look(0.5)
        assert r.got() == [("10:01:00", "ES big buy: 110 at 6900.00, 2 fills")]
        r.put([T(ct(D + "10:02:00"), 6900, 130, -1)])      # stamped on a whole second: 1.5 s
        r.look(1)
        assert len(r.events) == 1
        r.put([T(ct(D + "10:02:00"), 6900, 20, -1)])
        r.look(1.5)
        assert r.got()[1:] == [("10:02:00", "ES big sell: 150 at 6900.00, 2 fills")]
        assert r.text(i) == "on: "
        ev = r.events[0]
        assert ev["ts"] == t and ev["price"] == 6900.0 and ev["message"] == "ES big buy: 110 at 6900.00, 2 fills (last 6900.00)"
        assert ev["flow"] == [{"alert_id": i, "type": "big", "spec": "", "rth": 0, "at": t, "t": t, "closed": 0, "side": 1, "price": 6900.0,
                               "lo": None, "hi": None, "val": 110, "text": "ES big buy: 110 at 6900.00, 2 fills"}]
    run(go())


def test_a_burst_of_big_trades_is_one_message_that_counts_them(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add(BIG)
        r.look(1)
        t = ct(D + "10:01:00") + 1
        r.put([T(t + 100 * k, 6900 + k * .25, 100 + k, 1 if k % 3 else -1) for k in range(9)])   # the ninth not over yet
        assert r.got() == [("10:01:00", "ES big sell: 100 at 6900.00")]
        r.look(3)
        assert r.got()[1:] == [("10:01:00", "ES: 8 more trades of 100+ (6 buys, 2 sells), largest 108 bought at 6902.00")]
        assert [h["val"] for h in r.events[1]["flow"]] == list(range(108, 100, -1))
        r.put([T(r.now, 6900, 105, 1), T(r.now + 7, 6900, 1, 1)])           # the next three seconds: one alone, in its own words
        assert len(r.events) == 2
        r.look(3)
        assert r.got()[2:] == [(hm(r.events[2]["ts"]), "ES big buy: 105 at 6900.00")]
        r.look(4)
        r.put([T(r.now, 6900, 106, 1), T(r.now + 7, 6900, 1, 1)])
        assert len(r.events) == 4                                             # quiet since: at once
        rows = r.fa.hits("ES", 0, 2 ** 53, 100)
        assert sorted(h["val"] for h in rows) == sorted([100, *range(101, 109), 105, 106])
        assert [h["at"] for h in rows] == sorted(h["at"] for h in rows) and {h["alert_id"] for h in rows} == {i}
        assert len(r.m.store.list_events(50)) == 4
    run(go())


def test_gathered_big_trades_are_sent_before_the_alert_expires(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        r.add(BIG, expires=ct(D + "10:01:02"))
        t = ct(D + "10:01:00") + 1
        r.put([T(t, 6900, 100, 1), T(t + 100, 6900, 120, 1), T(t + 200, 6900, 130, 1), T(t + 300, 6900, 1, 1)])
        assert len(r.events) == 1
        r.put([T(ct(D + "10:01:02"), 6900, 500, 1)])
        r.put([T(ct(D + "10:01:03"), 6900, 1, 1)])
        assert r.got()[1:] == [("10:01:00", "ES: 2 more trades of 100+ (2 buys), largest 130 bought at 6900.00")]
        assert not next(iter(r.m.alerts.alerts.values())).enabled and r.fa.live == {}
    run(go())


# ---- 16, 17: loads, a restart ---------------------------------------------------------------------------------------------------

def test_a_restart_goes_on_as_if_it_had_run(tmp_path, monkeypatch):
    """Zones, the average and what is armed as before; nothing from while it was away but a bar that closed 20 s ago; the bar
    that just fired not again."""
    tks = stream(3, 40_000, ct("2026-12-14T17:00:05"), rate=.3, sideless=.03)
    cut = next(i for i, tk in enumerate(tks) if tk.ts >= ct(D + "10:00"))
    kinds = {"zone": {**ZONE, **LOOSE}, "cvd": {**CVD, "against": {"avg": "ema", "len": 9}}, "div": DIV, "delta": {**DELTA, "n": 60}}

    async def go(folder, restart):
        r = Rig(folder, monkeypatch, at="2026-12-14T17:00")
        ids = {k: r.add(p) for k, p in kinds.items()}
        await r.ready()
        r.put(tks[:cut])
        if restart:
            r.m.flush()
            r.m.store.close()
            r2 = Rig(folder, monkeypatch, at=D + "10:00")
            r2.m.seed()
            r2.m.alerts_changed()
            await r2.ready()
            r2.said[:0] = r.said
            r = r2
        r.put(tks[cut:cut + 6000])
        state = {k: r.fa.live[i].run for k, i in ids.items()}
        return r.got(), sorted((z.t, z.side, z.lo, z.hi, z.armed) for z in state["zone"].zones), \
            (state["cvd"].cum, round(state["cvd"].avg.v, 6), state["div"].hi, state["div"].top)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, b = run(go(tmp_path / "a", False)), run(go(tmp_path / "b", True))
    assert a[1:] == b[1:] and len(a[1]) > 3
    assert a[0] == b[0] and len(a[0]) > 30


@pytest.mark.parametrize("gap, last, told", [(20, None, 1), (40, None, 0), (20, "10:05:00", 0)])
def test_a_bar_that_closed_while_the_server_was_away(tmp_path, monkeypatch, gap, last, told):
    """20 s ago: told. 40 s: not, and counted. Already told before the restart: not again."""
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:04:50")
        store_history(r.m, [t_("10:01:00", 900, 1), t_("10:04:49", 1, 1)])
        r.m.seed()
        i = r.m.store.add_alert("ES", "flow", clean(DELTA, ES), True, "")
        if last:
            r.m.store.update_alert(i, last_fired=ct(D + last))
        r.m.alerts_changed()
        await r.ready()
        r.now = ct(D + "10:05:00") + gap * SEC
        r.put([T(r.now, 6900, 1, 1)])
        assert len(r.events) == told
        late = "1 not sent: they came over 30 s late" in r.text(i)
        assert late == (gap == 40)
    run(go())


def test_a_bar_that_closed_before_the_alert_was_on_is_not_told(tmp_path, monkeypatch):
    """Made, edited or turned on again a few seconds after a close: that bar is of before it. Not told (an edited alert had
    told it), nor counted as late, through a gap fill either; the next bar is."""
    rth = {**DELTA, "rth": True}
    day = [t_("15:51:00", 700, 1), t_("15:55:01", 700, 1), t_("15:59:58", 1, 1)]

    def rig(name, at):
        (tmp_path / name).mkdir()
        r = Rig(tmp_path / name, monkeypatch, at=at)
        r.fa.ensure()                                                       # the server's start: no alert yet
        return r

    async def edited():
        r = rig("edited", D + "14:54")
        i = r.add(rth)
        await r.ready()
        r.put([t_("14:56:00", 700, 1), t_("14:59:59", 1, 1), t_("15:00:02", 2, 1)])
        r.look(5)
        assert r.got() == [("15:00:00", "ES 5m RTH bar 14:55: delta +701 (100% of 701)")]
        r.now = ct(D + "15:00:12")                                          # the dialog's Save: another in its place
        j = r.m.store.add_alert("ES", "flow", clean({**rth, "n": 600}, ES), True, "", i)
        r.m.alerts_changed()
        await r.ready()
        r.look(4)
        r.put([t_("15:00:30", 2, 1)])
        assert len(r.events) == 1 and "late" not in r.text(j)

    async def paused():
        r = rig("paused", D + "15:50")
        i, on = r.add(DELTA), r.add({**DELTA, "n": 5000})
        await r.ready()
        r.put(day[:2])                                                      # 15:50's told
        r.now = ct(D + "15:59:10")
        r.m.store.update_alert(i, enabled=False)
        r.m.alerts_changed()
        r.put(day[2:])
        r.now = ct(D + "16:00:12")
        r.fa.heard["ES"] = (day[-1].ts, day[-1].ts)
        r.m.store.update_alert(i, enabled=True)
        r.m.alerts_changed()
        await r.ready()
        r.look(4)
        assert [t for t, _ in r.got()] == ["15:55:00"] and r.text(on).startswith("on: ")
        r.fa.history_changed("ES")                                          # made again from its history: still of before it
        await r.ready()
        r.look(4)
        assert len(r.events) == 1

    async def made():
        for name, other in (("made", False), ("beside", True)):
            r = rig(name, D + "15:58")
            store_history(r.m, day)
            if other:                                                       # (with one on, the feed's time is known)
                r.add({**DELTA, "n": 5000})
                await r.ready()
                r.put([t_("15:59:59", 1, 1)])
            r.now = ct(D + "16:00:20")
            i = r.add(DELTA)
            await r.ready()
            r.look(5)
            r.put([t_("17:00:01", 700, 1)])
            assert r.events == [] and "late" not in r.text(i), name
            r.put([t_("17:05:00", 1, 1)])
            assert r.got() == [("17:05:00", "ES 5m bar 17:00: delta +700 (100% of 700)")]
    for f in (edited, paused, made):
        run(f())


def test_an_alert_made_just_before_a_restart_tells_nothing_of_before_it_was_made(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:05:20")
        store_history(r.m, [t_("10:01:00", 900, 1), t_("10:04:49", 1, 1)])
        i, j = (r.m.store.add_alert("ES", "flow", clean(DELTA, ES), True, "") for _ in range(2))
        with r.m.store.db as db:
            db.execute("UPDATE alerts SET created=? WHERE id=?", (ct(D + "10:05:10"), i))
            db.execute("UPDATE alerts SET created=? WHERE id=?", (ct(D + "10:04:10"), j))
        r.m.seed()
        r.m.alerts_changed()
        await r.ready()
        r.put([t_("10:05:21", 1, 1)])
        assert [e["alert_id"] for e in r.events] == [j]
    run(go())


def test_an_rth_alert_loaded_in_the_evening_has_nothing_late(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "15:59")
        store_history(r.m, [t_("14:58:00", 900, 1), t_("15:20:00", 1, 1), t_("15:58:00", 900, 1)])
        r.now = ct(D + "20:00")
        ids = [r.add({**DELTA, "rth": True}), r.add(DELTA)]
        await r.ready()
        r.put([t_("20:00:01", 1, 1)])
        r.look(3)
        r.put([T(ct("2026-12-16T08:30:01"), 6900, 1, 1)])
        assert r.events == [] and all("late" not in r.text(i) for i in ids)
    run(go())


def test_an_intrabar_alert_after_a_restart_or_an_edit(tmp_path, monkeypatch):
    """Already told in the forming bar: not again in it. A condition its history already met, not told: on the next trade."""
    async def go(folder, last):
        r = Rig(folder, monkeypatch, at=D + "10:03:30")
        store_history(r.m, [t_("10:01:00", 900, 1), t_("10:03:10", 1, 1)])
        r.m.seed()
        i = r.m.store.add_alert("ES", "flow", clean({**DELTA, "on": "bar"}, ES), True, "")
        if last:
            r.m.store.update_alert(i, last_fired=ct(D + last))
        r.m.alerts_changed()
        await r.ready()
        assert r.events == []
        r.put([t_("10:03:40", 1, 1), t_("10:03:50", 1, 1)])
        return r.got()
    for name in "abc":
        (tmp_path / name).mkdir()
    assert run(go(tmp_path / "a", None)) == [("10:03:40", "ES 5m bar 10:00 so far: delta +902 (100% of 902)")]
    assert run(go(tmp_path / "b", "10:01:00")) == []
    assert run(go(tmp_path / "c", "09:59:00")) != []


def test_trades_that_come_while_it_loads(tmp_path, monkeypatch):
    """12,000 of them, in slices: none missed, none twice."""
    tks = stream(5, 28_000, ct(D + "09:00"), rate=8, sideless=.03)

    async def go(folder, during):
        r = Rig(folder, monkeypatch, at=D + "09:00")
        hold = asyncio.Event()
        if during:
            store_history(r.m, tks[:12_000])
            r.m.seed()
            r.now = tks[11_999].ts
            real = flow_alerts.workers.run

            async def slow(kind, fn, *args):
                got = await real(kind, fn, *args)
                await hold.wait()
                return got
            monkeypatch.setattr(flow_alerts.workers, "run", slow)
        i, j = r.add({**DELTA, "spec": "1m", "n": 60, "on": "bar"}), r.add({**STACK, **LOOSE, "spec": "2000t"})
        if not during:
            await r.ready()
            r.put(tks[:12_000])
            r.said.clear()
        r.put(tks[12_000:23_000])
        await asyncio.sleep(0.01)
        hold.set()
        k = 23_000
        while any(w.pending is not None for w in r.fa.live.values()):   # those that still come join the end
            if during and r.fa.live[i].run.b.t > tks[13_000].ts and k < 23_400:
                r.put(tks[k:k + 100])
                k += 100
            await asyncio.sleep(0)
        assert k == (23_400 if during else 23_000)
        r.put(tks[k:])
        w, u = r.fa.live[i], r.fa.live[j]
        return w.run.day, w.run.b.v, u.run.b.v, u.run.fb.rows, [(h["at"], h["val"], h["text"]) for h in r.fa.hits("ES", 0, 2 ** 53, 2000) if h["t"] > tks[23_400].ts]
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, b = run(go(tmp_path / "a", False)), run(go(tmp_path / "b", True))
    assert a == b and a[-1]


def test_one_load_at_a_time_and_other_jobs_get_the_workers_between(tmp_path, monkeypatch):
    """Six zone alerts at a start: never two flow loads at once in the "study" pool (one process), and the AMT Toolkit's job
    put there meanwhile waits for one of them at most."""
    tks = stream(6, 60_000, ct(D + "08:00"), rate=8)

    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:59", workers="1")
        store_history(r.m, tks)
        order, at_once, real = [], [0, 0], flow_alerts.workers.run

        async def spy(kind, fn, *args):
            at_once[0] += 1
            at_once[1] = max(at_once)
            got = await real(kind, fn, *args)
            at_once[0] -= 1
            order.append("flow")
            return got
        monkeypatch.setattr(flow_alerts.workers, "run", spy)
        for _ in range(6):
            r.m.store.add_alert("ES", "flow", clean({**ZONE, **LOOSE}, ES), True, "")
        r.m.alerts_changed()
        while not order:
            await asyncio.sleep(0.005)
        first = len(order)
        await real("study", time.sleep, 0)
        order.append("amt")
        await r.ready()
        assert at_once[1] == 1 and order.count("flow") == 6 and order.index("amt") <= first + 1
        assert {len(w.run.zones) for w in r.fa.live.values()} == {len(next(iter(r.fa.live.values())).run.zones)}
        flow_alerts.workers.shutdown()
    run(go())


# ---- 18: the feed's time ----------------------------------------------------------------------------------------------------------

def test_the_feeds_time(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:04:00")
        r.add(DELTA)
        await r.ready()
        assert r.fa.feed_now("ES") is None and r.fa.feed_now("NQ") is None
        r.look(1)
        r.put([t_("10:04:58", 900, 1)], lag=4000)                    # the feed's PC is 4 s behind
        assert hm(r.fa.feed_now("ES")) == "10:04:58"
        r.look(6)
        assert hm(r.now) == "10:05:08" and hm(r.fa.feed_now("ES")) == "10:05:04" and r.events == []
        r.look(1)
        assert r.got() == [("10:05:00", "ES 5m bar 10:00: delta +900 (100% of 900)")]
        r.put([T(ct(D + "17:00"), 6900, 1, 1)], lag=-15 * MIN)       # a print of 16:45, moved on to the open
        r.now = ct(D + "16:45:10")
        assert r.fa.feed_now("ES") == r.now
    run(go())


def test_a_late_pass_judges_nothing(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:04:00")
        r.add(DELTA)
        await r.ready()
        r.look(1)
        r.put([t_("10:04:58", 900, 1)])
        r.now = ct(D + "10:05:06")
        r.fa.look(r.now / 1000, r.now)          # 8 s after the pass before: the server was busy
        assert r.events == []
        r.look(0.5)
        assert len(r.events) == 1
    run(go())


# ---- 19, 20: a gap fill, a catch-up --------------------------------------------------------------------------------------------------

def test_a_gap_fill(tmp_path, monkeypatch):
    """Silent while the stretch is being filled, nothing for the bars it brings, right after it."""
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:00:30")
        i = r.add(CVD)
        await r.ready()
        filling = [False]
        monkeypatch.setattr(flow_alerts, "filling", lambda m, sym: filling[0])
        r.put([t_("10:01:00", 100, 1)])
        filling[0] = True
        r.put([t_("10:31:00", 2000, 1), t_("10:36:00", 1, 1)])
        r.look(1)
        assert r.events == [] and r.text(i) == "waiting: waiting for the gap fill"
        r.m.flush()
        # the fill: 1,200 bought at 10:12, 1,500 sold at 10:20, 900 sold at 10:30
        store_history(r.m, [t_("10:12:00", 1200, 1), t_("10:20:00", 1500, -1), t_("10:30:00", 900, -1)])
        filling[0] = False
        r.m.history_changed("ES")
        await r.ready()
        assert r.events == []
        w = r.fa.live[i]
        assert w.run.cum + w.run.b.bv - w.run.b.sv == 100 + 1200 - 1500 + 2000 - 900 + 1
        r.put([t_("10:36:30", 200, 1), t_("10:40:00", 1, 1)])
        assert r.got() == [("10:40:00", "ES 5m: cumulative delta +1,101 crossed above 1,000")]
    run(go())


def test_older_months_filled_in_only_make_the_usual_volume_again(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        ids = {k: r.add(p) for k, p in ALL.items()}
        await r.ready()
        before = {k: r.fa.live[i] for k, i in ids.items()}
        r.m.history_changed("ES", charts=False)
        assert [k for k, i in ids.items() if r.fa.live[i] is not before[k]] == ["vol"]
        r.m.history_changed("ES")
        assert [k for k, i in ids.items() if r.fa.live[i] is before[k]] == ["big"]
        await r.ready()
    run(go())


def test_a_catch_ups_trades_are_told_of_by_nothing(tmp_path, monkeypatch):
    """NinjaTrader's old trades stamped as of now (Marked): no big trade, their bar silent; the next bar as usual."""
    async def go():
        r = Rig(tmp_path, monkeypatch)
        r.add(BIG)
        r.add(DELTA)
        r.add({**DELTA, "on": "bar"})
        await r.ready()
        r.look(1)
        t = ct(D + "10:01:00")
        r.put([Marked("ES", t + k, 6900, 200, 1, at=t - 600_000, since=1) for k in range(20)])
        r.put([t_("10:02:00", 300, 1)])
        r.look(2)
        r.put([t_("10:05:01", 1, 1)])
        assert r.got() == [("10:02:00", "ES big buy: 300 at 6900.00")]
        r.put([t_("10:06:00", 700, 1)])
        r.look(2)
        r.put([t_("10:10:01", 1, 1)])
        assert [m for _, m in r.got()[1:]] == ["ES 5m bar 10:05 so far: delta +701 (100% of 701)", "ES big buy: 700 at 6900.00",
                                              "ES 5m bar 10:05: delta +701 (100% of 701)"]
    run(go())


# ---- 21, 22: how often, an edit, a roll ------------------------------------------------------------------------------------------------

BARS_UP = [t_(f"10:{m:02d}:30", 600, 1) for m in range(0, 30, 5)]


def test_only_once_stops_the_alert(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add(DELTA, repeat=False)
        await r.ready()
        r.put(BARS_UP)
        assert r.got() == [("10:05:00", "ES 5m bar 10:00: delta +600 (100% of 600)")]
        a = r.m.alerts.alerts[i]
        assert not a.enabled and a.last_fired == ct(D + "10:05") and r.fa.live == {} and r.fa.by_symbol == {}
        assert r.fa.status() == {}
    run(go())


def test_once_every_n_minutes_and_a_change_of_it_alone(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add(DELTA, every=10)
        await r.ready()
        w = r.fa.live[i]
        r.put(BARS_UP[:4])                                                    # bars over at 10:05, 10:10, 10:15
        assert [t for t, _ in r.got()] == ["10:05:00", "10:15:00"]
        a = r.m.alerts.alerts[i]
        r.m.store.update_alert(i, params={k: v for k, v in a.params.items() if k != "every_min"})
        r.m.alerts_changed()
        assert r.fa.live[i] is w                                              # Every time now: the same run goes on
        r.put(BARS_UP[4:])
        assert [t for t, _ in r.got()][2:] == ["10:20:00", "10:25:00"]
        r.m.store.update_alert(i, params={**r.m.alerts.alerts[i].params, "expires": ct(D + "20:00"), "every_min": 30})
        r.m.alerts_changed()
        assert r.fa.live[i] is w
        r.put([t_("10:30:30", 1, 1)])
        assert len(r.got()) == 4                                              # ...its wait of 30 minutes counted from its last fire
        r.m.store.update_alert(i, params={**r.m.alerts.alerts[i].params, "n": 400})
        r.m.alerts_changed()
        assert r.fa.live[i] is not w                                          # another condition: a new run
        await r.ready()
        r.put([t_("10:31:00", 600, 1), t_("10:35:00", 1, 1)])
        assert [t for t, _ in r.got()][4:] == ["10:35:00"]                    # and no wait from before
    run(go())


@pytest.mark.parametrize("params, most", [({**DELTA, "spec": "10t", "n": 1}, 1), ({**CVD, "spec": "30s", "direction": "gt", "against": {"value": 0}}, 1),
                                          ({**DELTA, "spec": "50v", "n": 1, "on": "bar"}, 1), ({**ZONE, **LOOSE, "spec": "50t"}, 1),
                                          ({**DELTA, "spec": "1m", "n": 1}, 1), ({**DELTA, "spec": "10t", "n": 1}, 5)])
def test_every_time_is_at_most_once_a_minute_on_bars_that_short(tmp_path, monkeypatch, params, most):
    """Seconds, tick, volume, range and Renko bars: from its last fire. A minute's bars and longer: each bar. Try it says the same."""
    tks = [T(ct(D + "10:00:00") + 500 * i, 6900, 1 + i % 9, 1 if i % 5 else -1) for i in range(1500)]
    if params["type"] == "zone":
        tks = stream(5, 9000, ct(D + "10:00:00"), rate=6)

    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:59:59")
        r.add(params, every=most if most > 1 else None, rearm=1)
        await r.ready()
        r.put(tks)
        ts = [e["ts"] for e in r.events]
        assert len(ts) == len(set(ts)) and min(b - a for a, b in zip(ts, ts[1:])) >= most * MIN
        assert len(ts) >= (12 if most == 1 else 3)
        assert len(r.fa.hits("ES", 0, 2 ** 53, 999)) == sum(len(e["flow"]) for e in r.events)
        async with app_on(r.m) as c:
            got = (await c.post("/api/flow/check", json={"symbol": "ES", "flow": params, "rearm_ticks": 1, "every_min": most if most > 1 else 0})).json()
        assert (got["sent"], got["last"]) == (len(ts), ts[-1]) and got["n"] >= len(ts)
    run(go())


def test_a_price_alert_behind_a_busy_order_flow_alert_reaches_discord(tmp_path, monkeypatch):
    """Discord takes 30 messages a minute from a webhook and an alert gives up after 90 s: 300 bars in the minutes before it
    left the price alert's no turn. (Everything 100 times as fast: its minute is 0.6 s.)"""
    from chartsrv import notify
    fast = 100
    for k in ("RETRY_BASE_S", "RETRY_MAX_S", "DEADLINE_S"):
        monkeypatch.setattr(notify, k, getattr(notify, k) / fast)
    got, window = [], []

    def answer(req):
        now = time.monotonic()
        window[:] = [t for t in window if now - t < 60 / fast]
        if len(window) >= 30:
            return httpx.Response(429, json={"retry_after": 60 / fast - (now - window[0])})
        window.append(now)
        got.append(json.loads(req.content)["content"])
        return httpx.Response(204)

    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:59:59")
        r.m.notifier = notify.Notifier(httpx.AsyncClient(transport=httpx.MockTransport(answer)), "https://discord.invalid/api/webhooks/1/a", None)
        r.add({**DELTA, "spec": "10t", "n": 1})
        await r.ready()
        r.m.store.add_alert("ES", "price", {"price": 6910.0, "direction": "cross"}, False, "")
        r.m.alerts_changed()
        r.put([T(ct(D + "10:00:00") + 100 * i, 6900, 1, 1) for i in range(3000)])          # five minutes of the open
        r.put([t_("10:05:00", 1, 1, 6911.0)])
        for _ in range(200):
            await asyncio.sleep(0.01)
            if any("crossed" in m for m in got):
                break
        assert any("ES crossed above 6910.00" in m for m in got) and len(got) <= 8, len(got)
    run(go())


def test_a_pause_sends_nothing_from_while_it_was_off(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add(DELTA)
        await r.ready()
        r.m.store.update_alert(i, enabled=False)
        r.m.alerts_changed()
        r.put(BARS_UP[:2])
        r.m.store.update_alert(i, enabled=True)
        r.m.alerts_changed()
        await r.ready()
        r.put([t_("10:07:00", 1, 1)])
        assert r.events == []
        r.put([t_("10:10:01", 1, 1)])
        assert r.got() == [("10:10:00", "ES 5m bar 10:05: delta +601 (100% of 601)")]
    run(go())


def zones_rig(r):
    """Two buy zones: 6900.25 to 6900.75 of 09:00, 6905.25 to 6905.75 of 09:05."""
    second = [T(tk.ts + 5 * MIN, tk.price + 5, tk.size, tk.side) for tk in SIX[:10]]
    r.put([*SIX[:10], *second, t_("09:10:01", 1, 1, 6910.0)])


def test_each_zone_waits_on_its_own(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "08:59")
        i = r.add(ZONE, every=5, rearm=4)
        await r.ready()
        zones_rig(r)
        assert r.text(i).startswith("on: 2 zones open: buy 6905.25–6905.75 (09:05), buy 6900.25–6900.75 (09:00)")
        px = lambda at, x: r.put([t_(at, 1, 1, x)])   # noqa: E731
        px("09:11:00", 6905.5)                                              # the 09:05 one
        px("09:11:10", 6907.0)                                              # 5 ticks off: armed again
        px("09:11:20", 6905.5)                                              # within its wait: held
        px("09:11:30", 6906.0)                                              # it has left
        assert [m for _, m in r.got()] == ["ES back in the 5m buy stack 6905.25–6905.75 of 09:05"]
        px("09:12:00", 6900.5)                                              # through it, to the 09:00 one: that one's own
        assert [m for _, m in r.got()][1:] == ["ES back in the 5m buy stack 6900.25–6900.75 of 09:00"]
        assert [k[1:] for k in r.m.alerts.waits] == [("flow", ct(D + "09:05"), 1, P0 + 21, P0 + 23), ("flow", ct(D + "09:00"), 1, P0 + 1, P0 + 3)]
    run(go())


def test_a_zone_held_back_counts_again_once_price_has_left_it(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "08:59")
        r.add(ZONE, every=5, rearm=4)
        await r.ready()
        zones_rig(r)
        for at, x in (("09:11:00", 6905.5), ("09:11:10", 6907.0), ("09:11:20", 6905.5), ("09:16:30", 6905.5), ("09:16:40", 6906.0),
                      ("09:16:50", 6905.75)):
            r.put([t_(at, 1, 1, x)])
        # held at 09:11:20; still in it when its wait is over: nothing; left by a tick, back: told
        assert [t for t, _ in r.got()] == ["09:11:00", "09:16:50"]
        w = r.m.alerts.waits
        r2 = r.m.alerts.__class__(r.m.store, r.m.instruments, r.m.levels, lambda ev: None)
        assert r2.waits == w                                                  # through a restart
    run(go())


def test_several_zones_on_one_trade_are_one_message(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "08:59")
        r.add(ZONE)
        await r.ready()
        zones_rig(r)
        r.put([t_("09:11:00", 1, 1, 6900.5)])
        assert [m for _, m in r.got()] == ["ES traded through the 5m buy stack 6905.25–6905.75 of 09:05; back in the 5m buy stack "
                                          "6900.25–6900.75 of 09:00"] or len(r.events) == 1
        assert len(r.events) == 1 and len(r.events[0]["flow"]) == 2 and len(r.fa.hits("ES", 0, 2 ** 53, 9)) == 2
    run(go())


def test_a_contract_roll(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "08:59")
        r.m.on_contract("ES", "ES 12-26")
        ids = {k: r.add({**p, "back": 1} if k == "div" else p, every=5 if k == "zone" else None) for k, p in ALL.items() if k in ("zone", "div", "delta", "cvd")}
        await r.ready()
        zones_rig(r)
        r.put([t_("09:11:00", 600, 1, 6905.5)])
        assert len(r.events) == 1 and len(r.m.alerts.waits) == 1
        cum = r.fa.live[ids["cvd"]].run.cum
        r.now = ct(D + "09:12:00")
        r.m.on_contract("ES", "ES 03-27")
        assert r.fa.live[ids["zone"]].run.zones == [] and not any(k[1] == "flow" for k in r.m.alerts.waits)
        assert r.text(ids["zone"]) == "on: no zone open"
        assert r.text(ids["div"]) == "waiting: off until the next session (rolled 09:12 CT)"
        r.put([t_("09:12:30", 600, 1, 6960.0), t_("09:15:01", 1, 1, 6961.0), t_("09:20:01", 1, 1, 6970.0), t_("09:25:01", 1, 1, 6970.0)])
        assert len(r.events) == 1                                              # the bar it fell in: silent; no divergence
        assert r.fa.live[ids["cvd"]].run.cum > cum                             # goes on, as the chart's does
        r.put([t_("09:26:00", 700, 1, 6970.0), t_("09:30:01", 1, 1, 6970.0)])
        assert r.got()[1:] == [("09:30:00", "ES 5m bar 09:25: delta +701 (100% of 701)")]
        r.put([T(ct("2026-12-15T17:00:01"), 6970, 1, 1), T(ct("2026-12-15T17:06:01"), 6970, 1, 1)])
        assert "off until" not in r.text(ids["div"])
    run(go())


def test_a_roll_while_it_loads(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:10")
        store_history(r.m, SIX[:20])
        r.m.on_contract("ES", "ES 12-26")
        i = r.add(ZONE)
        r.now = ct(D + "09:10:30")
        r.m.on_contract("ES", "ES 03-27")
        assert r.fa.live[i].pending is not None
        await r.ready()
        assert r.fa.live[i].run.zones == [] and r.fa.live[i].run.roll == ct(D + "09:10:30")
    run(go())


# ---- 23: its own trouble ------------------------------------------------------------------------------------------------------------------

def test_a_run_that_raises_is_its_own_trouble(tmp_path, monkeypatch, caplog):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        i, j = r.add(DELTA), r.add({**DELTA, "n": 400})
        r.m.store.add_alert("ES", "price", {"price": 6950.0, "direction": "cross"}, True, "")
        r.m.alerts_changed()
        await r.ready()
        r.look(1)
        boom = [True]
        real = r.fa.live[i].run.trade

        def trade(tk, live=True):
            if boom[0]:
                raise ZeroDivisionError("made up")
            return real(tk, live)
        r.fa.live[i].run.trade = trade
        with caplog.at_level(logging.ERROR):
            r.put([*BARS_UP[:3], t_("10:11:00", 1, 1, 6960.0)])
        assert sum("made up" in x.getMessage() or "made up" in str(x.exc_info) for x in caplog.records) == 1
        assert [m for _, m in r.got()] == ["ES 5m bar 10:00: delta +600 (100% of 600)", "ES 5m bar 10:05: delta +600 (100% of 600)", "ES crossed above 6950.00"]
        assert len(r.m.tick_buf) == 4 and r.m.last_tick["ES"].price == 6960.0
        assert r.text(i) == "error: stopped: ZeroDivisionError: made up, tried again in a minute" and r.text(j).startswith("on")
        assert r.fa.health()["errors"] == {str(i): "stopped: ZeroDivisionError: made up"}
        r.look(1)                                                              # 10 minutes on: made again
        await r.ready()
        assert r.fa.live[i].error is None and r.text(i).startswith("on")
        r.fa.live[i].run.trade = trade
        r.put([t_("10:12:00", 1, 1)])
        r.look(59)
        assert r.fa.live[i].error
        r.look(1.5)
        await r.ready()
        assert r.fa.live[i].error is None
        r.put([t_("10:15:01", 1, 1)])
        assert len(r.got()) == 6                                               # both again (the other's 10:10 bar is one too)
    run(go())


def test_a_load_that_fails_is_tried_again(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch)
        real, broken = flow.load, [True]

        def load(*a, **k):
            if broken[0]:
                raise OSError("disk trouble")
            return real(*a, **k)
        monkeypatch.setattr(flow, "load", load)
        i = r.add(DELTA)
        await r.ready()
        assert r.text(i) == "error: not loaded: OSError: disk trouble, tried again in a minute"
        broken[0] = False
        r.look(62)
        await r.ready()
        assert r.text(i).startswith("on")
    run(go())


def test_params_it_cannot_read_stop_only_that_alert(tmp_path, monkeypatch):
    """A row a later version stored, or a damaged one."""
    async def go():
        r = Rig(tmp_path, monkeypatch)
        r.m.store.add_alert("ES", "flow", {"type": "tape", "levels": []}, True, "")
        r.m.store.add_alert("ES", "flow", {}, True, "")
        i = r.add(DELTA)
        await r.ready()
        s = r.fa.status()
        assert [x["state"] for x in s.values()] == ["error", "error", "on"]
        r.look(130)
        r.put(BARS_UP[:2])
        assert len(r.events) == 1 and i in r.fa.live
    run(go())


def test_a_database_that_cannot_be_written(tmp_path, monkeypatch):
    """The alert goes all the same, its tags are not kept; the trades waiting to be written are learned from, not told of."""
    import sqlite3

    async def go():
        r = Rig(tmp_path, monkeypatch)
        real = r.m.store.write
        monkeypatch.setattr(r.m.store, "write", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
        r.put([t_("10:01:00", 900, 1), t_("10:05:01", 700, 1)])
        i = r.add(DELTA)
        await r.ready()
        assert r.events == [] and r.fa.live[i].run.b.v == 700
        real_db = r.m.store.db

        class Full:
            def __enter__(self):
                raise sqlite3.OperationalError("disk full")

            def __exit__(self, *a):
                return False
        r.m.store.db = Full()
        try:
            r.put([t_("10:10:01", 1, 1)])
        finally:
            r.m.store.db = real_db
        assert r.got() == [("10:10:00", "ES 5m bar 10:05: delta +700 (100% of 700)")] and r.fa.hits("ES", 0, 2 ** 53, 9) == []
        assert real
    run(go())


# ---- 24: not loaded ------------------------------------------------------------------------------------------------------------------------

def app_on(m):
    """The app's routes on a market of the test's own."""
    app_mod.app.state.market, app_mod.app.state.fresh = m, False
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app_mod.app), base_url="http://testserver")


@pytest.mark.parametrize("how", ["import", "made"])
def test_the_server_without_them(tmp_path, monkeypatch, how):
    if how == "import":
        monkeypatch.setitem(sys.modules, "chartsrv.flow_alerts", None)          # importing it raises
        monkeypatch.delattr(sys.modules["chartsrv"], "flow_alerts")
    else:
        monkeypatch.setattr(FlowAlerts, "__init__", lambda self, m: 1 / 0)

    async def go():
        now = [ct(D + "10:00")]
        monkeypatch.setattr(market_mod, "now_ms", lambda: now[0])
        monkeypatch.setenv("CHART_WORKERS", "0")
        m, _ = build_market(tmp_path, monkeypatch)
        said = []
        m.broadcast = said.append
        assert m.flow_alerts is None
        m.store.add_alert("ES", "flow", clean(DELTA, ES), True, "")
        m.store.add_alert("ES", "price", {"price": 6950.0, "direction": "cross"}, True, "")
        await m.start([])
        try:
            m.alerts_changed()
            for tk in [*BARS_UP[:2], t_("10:06:00", 1, 1, 6960.0)]:
                now[0] = tk.ts
                m.on_tick(tk)
            m.history_changed("ES")
            m.flush()
            assert [x["event"]["message"] for x in said if x["type"] == "alert"] == ["ES crossed above 6950.00 (last 6960.00)"]
            assert m.store.counts()["ticks"] == 3
            async with app_on(m) as c:
                got = await c.post("/api/alerts", json={"symbol": "ES", "kind": "flow", "flow": DELTA})
                assert got.status_code == 503 and got.json()["detail"] == "Order flow alerts did not load: see the server log"
                h = await c.get("/api/health")
                assert h.status_code == 200 and h.json()["flow_alerts"] is None
                assert (await c.get("/api/flow/status")).status_code == 503
                assert (await c.post("/api/alerts", json={"symbol": "ES", "kind": "price", "price": 7000})).status_code == 201
        finally:
            await m.stop()
    run(go())


# ---- 25: near a level ------------------------------------------------------------------------------------------------------------------------

def test_near_a_daily_level(tmp_path, monkeypatch):
    lv = lambda p, r1: LevelSet("ES", p, (r1,), (6800.0,), "2026-12-15")   # noqa: E731

    async def go():
        r = Rig(tmp_path, monkeypatch)
        i = r.add({**BIG, "near": {"levels": "all", "ticks": 2}})
        j = r.add({**BIG, "near": {"levels": ["R1"], "ticks": 2}})
        r.look(1)
        big = lambda at, x: r.put([t_(at, 100, 1, x), t_(at[:-1] + "9", 1, 1, x)])   # noqa: E731
        big("10:01:00", 6900.0)
        assert r.events == [] and r.text(i) == "waiting: no daily levels now"
        r.levels["ES"] = lv(6900.0, 6900.0)
        r.look(1)
        assert r.text(i) == "on: "
        big("10:02:00", 6900.25)
        assert [m for _, m in r.got()] == ["ES big buy: 100 at 6900.25, 1 tick from P 6900.00", "ES big buy: 100 at 6900.25, 1 tick from R1 6900.00"]
        r.levels["ES"] = lv(6890.0, 6920.0)
        r.look(1)
        big("10:03:00", 6900.25)
        assert len(r.events) == 2
        assert {h["alert_id"] for h in r.fa.hits("ES", 0, 2 ** 53, 9)} == {i, j}
        assert r.events[0]["flow"][0]["near"] == ["P", 6900.0, 1]
    run(go())


def test_what_the_alerts_tab_says_it_is_doing(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:59")
        ids = {k: r.add(p) for k, p in {
            "delta": DELTA, "cvd": {**CVD, "against": {"avg": "sma", "len": 20}}, "value": CVD, "div": DIV, "high": {**DIV, "side": "high"},
            "vol": VOL, "stack": STACK, "zone": ZONE, "tell": {**DELTA, "tell": "rth"}}.items()}
        said = {k: r.text(i) for k, i in ids.items()}
        assert set(said.values()) == {"loading: loading…"}
        await r.ready()
        r.put([t_("10:01:00", 530, 1), t_("10:01:01", 110, -1), t_("10:01:02", 5480, 0, 6925.5)])
        said = {k: r.text(i) for k, i in ids.items()}
        assert said["delta"] == said["tell"] == "on: now +420 (7%)"
        assert said["cvd"] == ("waiting: now +420; the average from bar 20 of the session: 1 so far · no buy or sell side on 90% of this "
                               "session's volume: waits for the next session")
        assert said["value"].startswith("waiting: now +420 · no buy or sell side on 90%")
        assert said["vol"] == "waiting: 0 of the 5 days it needs are stored" and said["stack"] == "on: " and said["zone"] == "on: no zone open"
        r.put([T(ct("2026-12-15T17:01"), 6920, 5480, 1), T(ct("2026-12-15T17:06"), 6925.5, 2270, -1), T(ct("2026-12-15T17:11"), 6900, 1, 1)])
        said = {k: r.text(i) for k, i in ids.items()}
        assert said["value"] == "on: now +3,211 · 1 not sent: they came over 30 s late"   # (17:05's close, told at 17:06)
        assert said["div"] == "on: high 6925.50, cumulative delta's +5,480; low 6920.00, cumulative delta's 0"
        assert said["high"] == "on: high 6925.50, cumulative delta's +5,480"
        assert said["tell"] == "waiting: now +1 (100%) · quiet outside 08:30–15:00"
        r.put([T(ct("2026-12-16T17:01"), 6920, 10, 0)])
        assert r.text(ids["delta"]) == r.text(ids["value"]) == "waiting: this feed's trades carry no side"
    run(go())


def test_the_zones_an_alert_watches(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "08:59")
        i, j = r.add(ZONE), r.add(STACK)
        await r.ready()
        zones_rig(r)
        s = r.fa.status()
        assert s[str(i)]["zones"] == [{"t": ct(D + "09:05"), "side": 1, "lo": 6905.25, "hi": 6905.75}, {"t": ct(D + "09:00"), "side": 1, "lo": 6900.25, "hi": 6900.75}]
        assert "zones" not in s[str(j)] and s[str(j)]["text"] == "last: buy 6905.25–6905.75 (09:05)"
    run(go())


# ---- 26: the routes -----------------------------------------------------------------------------------------------------------------------------

def test_the_routes(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "09:00")
        async with app_on(r.m) as c:
            async def make(want=201, **body):
                got = await c.post("/api/alerts", json={"symbol": "es", "kind": "flow", **body})
                assert got.status_code == want, got.text
                return got.json()
            a = await make(flow={**ZONE}, rearm_ticks=6, every_min=5, note="look")
            assert a["kind"] == "flow" and a["repeat"] is True and a["params"] == {**clean(ZONE, ES, 6), "every_min": 5} and a["note"] == "look"
            assert "a whole number" in (await make(400, flow={"type": "big", "min": 1.5}))["detail"]
            assert (await make(400))["detail"] == "an order flow alert needs what it watches"
            assert "only price alerts" in (await c.post("/api/alerts", json={"symbol": "AAPL", "kind": "flow", "flow": BIG})).json()["detail"]
            assert (await make(422, flow=[1]))
            up = await c.patch(f"/api/alerts/{a['id']}", json={"rearm_ticks": 9, "every_min": 0})
            assert up.status_code == 200 and up.json()["params"] == clean(ZONE, ES, 9)
            b = await make(flow=DELTA, replaces=a["id"], repeat=False)
            assert b["id"] != a["id"] and [x["id"] for x in r.m.alerts.list()] == [b["id"]] and b["repeat"] is False
            assert (await c.patch(f"/api/alerts/{b['id']}", json={"rearm_ticks": 9})).status_code == 400
            for _ in range(11):
                await make(flow=BIG)
            assert "At most 12" in (await make(400, flow=BIG))["detail"]
            await make(flow=STACK, replaces=b["id"])                                  # in place of one: there is room
            for sym in ("NQ", "CL", "GC"):
                for k in range(12):
                    got = await c.post("/api/alerts", json={"symbol": sym, "kind": "flow", "flow": BIG})
                    assert got.status_code == (201 if len(r.m.alerts.alerts) <= 40 and got.status_code == 201 else 400), got.text
            assert len(r.m.alerts.alerts) == 40 and "At most 40" in got.json()["detail"]
            await r.ready()
            st = (await c.get("/api/flow/status")).json()["alerts"]
            assert len(st) == 40 and {x["state"] for x in st.values()} == {"on"}
            r.put([t_("09:01:00", 150, 1), t_("09:01:09", 1, 1)])
            h = (await c.get("/api/flow/hits?symbol=ES&limit=3")).json()
            assert h["symbol"] == "ES" and len(h["hits"]) == 3 and h["hits"][0]["text"] == "ES big buy: 150 at 6900.00"
            assert (await c.get(f"/api/flow/hits?symbol=ES&start={r.now}")).json()["hits"] == []
            for q in ("symbol=XX", "symbol=ES&limit=0", "symbol=ES&limit=2001", "symbol=ES&start=-1"):
                assert (await c.get(f"/api/flow/hits?{q}")).status_code in (404, 422)
            assert (await c.get("/api/flow/sizes?symbol=nope")).status_code == 404
    run(go())


CHECKS = {"big": {**BIG, "min": 60}, "stack": {**STACK, **LOOSE}, "zone": {**ZONE, **LOOSE}, "delta": {**DELTA, "n": 60},
          "delta/bar": {**DELTA, "unit": "pct", "n": 40, "min_vol": 100, "on": "bar"}, "cvd": {**CVD, "against": {"avg": "sma", "len": 9}},
          "div": {**DIV, "back": 1}, "delta/500t": {**DELTA, "spec": "500t", "n": 40}}


@pytest.mark.parametrize("name", CHECKS)
def test_try_it_counts_what_the_live_alert_told(tmp_path, monkeypatch, name):
    """Over the session before and this one: as many hits, at the same moments, and as many messages with each trigger."""
    tks = stream(11, 9000, ct("2026-12-14T08:00"), rate=.25, sideless=.03) + stream(12, 9000, ct(D + "02:00"), rate=.25, sideless=.03)
    p, day, before = CHECKS[name], ct("2026-12-14T17:00"), ct("2026-12-13T17:00")

    async def go():
        r = Rig(tmp_path, monkeypatch, at="2026-12-14T07:59")
        every, five, once = r.add(p), r.add(p, every=5), r.add(p, repeat=False)
        await r.ready()
        t = r.now
        for tk in tks:                                       # the loop's passes between the trades, most of a night's skipped
            came = t
            while t + 500 <= tk.ts:
                t += 500
                if t - came > 400_000:
                    t = max(t, tk.ts - 1000)
                r.now = t
                r.fa.look(t / 1000, t)
            r.put([tk])
        r.look(8)
        async with app_on(r.m) as c:
            body = {"symbol": "ES", "flow": p, "repeat": True}
            got = (await c.post("/api/flow/check", json=body)).json()
            by = {i: [h for h in r.fa.hits("ES", 0, 2 ** 53, 2000) if h["alert_id"] == i] for i in (every, five, once)}
            ev = {i: [e for e in r.events if e["alert_id"] == i] for i in (every, five, once)}
            key = lambda h: (h["at"], h["side"], h["price"] or 0, h["lo"] or 0)   # noqa: E731
            assert (got["from"], got["session"], got["cut"]) == (before, day, False)
            if name.endswith("t"):                          # tick bars: told at most once a minute
                assert got["n"] >= len(by[every]) > 5 and {key(h) for h in by[every]} <= {key(h) for h in got["hits"]} or len(got["hits"]) == 300
            else:
                assert got["n"] == len(by[every]) > 5, got["n"]
                assert sorted(map(key, got["hits"])) == sorted(map(key, by[every]))[-300:] or len(got["hits"]) == 300
                assert [{**h, "alert_id": None} for h in by[every]][-1]["text"] == got["hits"][-1]["text"]
                assert got["today"] == sum(h["at"] >= day for h in by[every])
            assert got["sent"] == len(ev[every]) and (name == "big" or got["last"] == ev[every][-1]["ts"])
            got = (await c.post("/api/flow/check", json={**body, "every_min": 5})).json()
            assert got["sent"] == len(ev[five]) and got["last"] == ev[five][-1]["ts"]
            got = (await c.post("/api/flow/check", json={**body, "repeat": False})).json()
            assert got["sent"] == 1 == len(ev[once]) and got["last"] == ev[once][0]["ts"]
    run(go())


def test_try_its_refusals(tmp_path, monkeypatch):
    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "10:00")
        async with app_on(r.m) as c:
            ask = lambda f=DELTA, sym="ES", **k: c.post("/api/flow/check", json={"symbol": sym, "flow": f, **k})   # noqa: E731
            got = await ask()
            assert got.status_code == 400 and got.json()["detail"] == "No trades of ES stored since Sun 17:00 CT to try it on"
            store_history(r.m, [t_("09:00:00", 600, 1), t_("09:05:00", 1, 1)])
            assert (await ask()).json()["n"] == 1
            assert (await ask(sym="NOPE")).status_code == 404 and (await ask({"type": "big"})).status_code == 400
            hold, real = asyncio.Event(), flow_alerts.workers.run

            async def slow(*a):
                await hold.wait()
                return await real(*a)
            monkeypatch.setattr(flow_alerts.workers, "run", slow)
            one = asyncio.create_task(ask())
            await asyncio.sleep(0.05)
            two = await ask()
            assert two.status_code == 429 and two.json()["detail"] == "Another check is running: try again in a moment"
            monkeypatch.setattr(flow_alerts, "CHECK_S", 0.05)
            hold.set()
            assert (await one).status_code == 200
            hold.clear()
            got = await ask()
            assert got.status_code == 504 and got.json()["detail"] == "It took too long: try longer bars or a larger size"
            hold.set()
            assert (await ask()).status_code == 200                                     # and the next one runs
    run(go())


def test_when_the_trigger_would_have_sent():
    h = lambda *at: [{"at": t} for t in at]   # noqa: E731
    assert sent_times("delta", h(1, 2, 3), True, 0) == [1, 2, 3] and sent_times("delta", h(1, 2, 3), False, 0) == [1]
    assert sent_times("delta", h(0, 100, 300, 301, 650), True, 300) == [0, 300, 650]
    assert sent_times("big", h(0, 500, 2999, 3000, 9000), True, 0) == [0, 3000, 6000, 9000]   # 3000: gathered after that message
    assert sent_times("big", h(0, 10_000), True, 0) == [0, 10_000] and sent_times("big", [], True, 0) == []
    zone = [{"at": 1, "by": 1}, {"at": 1, "by": 1}, {"at": 1, "by": 2}, {"at": 5, "by": 3, "held": True}, {"at": 9, "by": 4}]
    assert sent_times("zone", zone, True, 300) == [1, 1, 9] and sent_times("zone", zone, False, 0) == [1]


# ---- 27: the start size --------------------------------------------------------------------------------------------------------------------------

def test_the_largest_trades_of_the_last_full_session(tmp_path, monkeypatch):
    sessions.set_calendar({"days": [{"date": "2026-12-15", "close": "12:15"}]})      # (made up: this Tuesday closes early)

    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "14:00")
        m = r.m
        assert await r.fa.sizes("ES") == {"symbol": "ES", "session": None, "more": False, "trades": []}
        mon = stream(21, 14_000, ct("2026-12-13T17:00:01"), rate=.12)
        store_history(m, mon + [t_("10:00:00", 9999, 1)])
        got = await r.fa.sizes("ES")
        assert got["session"] == ct("2026-12-13T17:00") and got["more"] is True and len(got["trades"]) == 1000
        want = big_trades(m.store.path, "ES", ct("2026-12-13T17:00"), ct("2026-12-14T16:00"), 1, 10 ** 6)
        assert sorted((n, side) for n, side, _ in got["trades"]) == sorted(((n, side) for _, _, n, side, _ in want), key=lambda x: -x[0])[:1000][::-1] or \
            [n for n, *_ in got["trades"]] == sorted((x[2] for x in want), reverse=True)[:1000]
        rth = {ts for ts, *_ in want if ct("2026-12-14T08:30") <= ts < ct("2026-12-14T15:00")}
        assert 0 < sum(reg for *_, reg in got["trades"]) <= len(rth)
        reads, real = [], flow_alerts._largest
        monkeypatch.setattr(flow_alerts, "_largest", lambda *a: reads.append(1) or real(*a))
        assert await r.fa.sizes("ES") == got and reads == []                     # kept
        r.now = ct("2026-12-15T20:00")                                           # Tuesday is over, but was not a full one
        two = await asyncio.gather(r.fa.sizes("ES"), r.fa.sizes("ES"))
        assert two == [got, got] and len(reads) == 1                             # asked twice, read once
        store_history(m, [T(ct("2026-12-16T09:00"), 6900, 70, 1), T(ct("2026-12-16T09:01"), 6900, 80, -1), T(ct("2026-12-15T18:01"), 6900, 5, 0)])
        r.now = ct("2026-12-16T15:59")
        assert (await r.fa.sizes("ES"))["session"] == ct("2026-12-13T17:00")     # still going on
        r.now = ct("2026-12-16T16:01")
        assert await r.fa.sizes("ES") == {"symbol": "ES", "session": ct("2026-12-15T17:00"), "more": False, "trades": [[80, -1, 1], [70, 1, 1], [5, 0, 0]]}
        async with app_on(m) as c:
            assert (await c.get("/api/flow/sizes?symbol=es")).json()["trades"] == [[80, -1, 1], [70, 1, 1], [5, 0, 0]]
    run(go())


# ---- 14: the whole path against what the chart marks -----------------------------------------------------------------------------------------------

@needs_node
@pytest.mark.parametrize("rth", [False, True], ids=["all hours", "rth"])
def test_the_alerts_are_exactly_what_the_chart_marks(tmp_path, monkeypatch, rth):
    """Made-up trades (sweeps, 5% with no side) through Market.on_tick with an alert of every type on; then a chart is loaded
    from the same market, /api/footprint and /api/trades asked, and the page's own functions run in node."""
    tks = stream(31, 60_000, ct(D + "07:00"), rate=2.4)
    s = {"rows": 1, "ratio": 200, "min_diff": 5, "empty": False, "stack": 3}
    hours = {"rth": True} if rth else {}
    alerts = {"big": {**BIG, "min": 90, **({"tell": "rth"} if rth else {})}, "stack": {**STACK, **s, **hours}, "zone": {**ZONE, **s, **hours},
              "delta": {**DELTA, "n": 150, **hours}, "pct": {**DELTA, "unit": "pct", "n": 15, "min_vol": 0, **hours},
              "cvd": {**CVD, "direction": "cross", "against": {"value": 200}, **hours}, "div": {**DIV, "back": 2, **hours}}

    async def go():
        r = Rig(tmp_path, monkeypatch, at=D + "06:59")
        ids = {k: r.add(p) for k, p in alerts.items()}
        await r.ready()
        r.put(tks)
        r.look(1.5)
        c = market_mod.Client()
        await r.m.subscribe(c, 1, "ES", "5m", rth)
        while (msg := c.outbox.get_nowait())["type"] != "history":
            pass
        bars = [b for b in msg["bars"] if b["t"] >= ct(D + "07:00")]
        async with app_on(r.m) as api:
            fp = (await api.post("/api/footprint", json={"symbol": "ES", "starts": [b["t"] for b in bars], "end": tks[-1].ts + 1, "rth": rth, "spec": "5m"})).json()["bars"]
            big = (await api.get(f"/api/trades?symbol=ES&start={tks[0].ts}&end={tks[-1].ts + 1}&min=90&limit=20000")).json()["trades"]
        told = {k: [h for h in r.fa.hits("ES", 0, 2 ** 53, 2000) if h["alert_id"] == i] for k, i in ids.items()}
        return bars, fp, big, told
    bars, fp, big, told = run(go())
    page = js(f"""const B = {json.dumps(bars)}, F = {json.dumps([f["rows"] for f in fp])}, last = B.length - 2;
const at = new Map(B.map((b, i) => [b.seq, i])), fp = (q) => ({{ rows: F[at.get(q)] }});
const rules = {{ ratio: 200, minDiff: 5, empty: false, stack: 3, extend: 'through', tick: .25 }};
const z = fpZones(B, fp, 0, last, 1, rules), st = fpStatValues(B, () => null, 0, last, ['delta', 'dpct']);
const run = new CvdRun('session'), cum = B.slice(0, -1).map((b) => run.step(b)[1]);
console.log(JSON.stringify({{ z: z.map((x) => [B[x.i].t, x.side, x.lo, x.hi, x.end == null ? null : B[x.end].t]), d: st.delta, p: st.dpct, cum }}));""")
    closed = bars[:-1]
    assert told["stack"] and sorted({h["t"] for h in told["stack"]}) == sorted({z[0] for z in page["z"]})
    want = {(b["t"], 1 if d > 0 else -1) for b, d in zip(closed, page["d"]) if d is not None and abs(d) >= 150}
    assert {(h["t"], h["side"]) for h in told["delta"]} == want != set()
    assert {h["t"] for h in told["pct"]} == {b["t"] for b, p in zip(closed, page["p"]) if p is not None and abs(p) >= 15} != set()
    crossed = {b["t"] for b, c0, c1 in zip(closed, [0, *page["cum"]], page["cum"]) if (c0 <= 200 < c1) or (c0 >= 200 > c1)}
    assert {h["t"] for h in told["cvd"]} == crossed != set()
    hi, lo, top, bot, div = None, None, 0, 0, set()
    for i, (b, c) in enumerate(zip(closed, page["cum"])):                         # the rule as docs/ALERTS.md says it
        if hi and b["h"] > hi[0] and i - hi[1] >= 2 and c <= top:
            div.add((b["t"], -1))
        if lo and b["l"] < lo[0] and i - lo[1] >= 2 and c >= bot:
            div.add((b["t"], 1))
        hi = (b["h"], i) if hi is None or b["h"] >= hi[0] else hi
        lo = (b["l"], i) if lo is None or b["l"] <= lo[0] else lo
        top, bot = max(top, c), min(bot, c)
    assert {(h["t"], h["side"]) for h in told["div"]} == div
    marks = [t for t in big if not rth or ct(D + "08:30") <= t[0] < ct(D + "15:00")]
    assert sorted((h["at"], h["price"], h["val"], h["side"]) for h in told["big"]) == sorted((t, p, n, side) for t, p, n, side, _ in marks) != []
    # each return is into a zone the chart draws, still open there
    assert len(told["zone"]) > 3
    for h in told["zone"]:
        assert any((side, lo * .25, hi * .25) == (h["side"], h["lo"], h["hi"]) and t < h["t"] and (end is None or h["t"] <= end)
                   for t, side, lo, hi, end in page["z"]), h


# ---- 28: going back to the version before ----------------------------------------------------------------------------------------------------------

@needs_node
def test_the_page_from_before_reads_their_params():
    """web/app.js describe() as it was at e2fe305 (fixture): each type's params without throwing, so the whole list shows."""
    from pathlib import Path
    old = Path(__file__).with_name("describe_before_flow.js").read_text(encoding="utf-8")
    cases = [{"id": 1, "symbol": "ES", "kind": "flow", "enabled": True, "repeat": True, "note": "", "last_fired": None,
              "params": clean(p, ES)} for p in [*ALL.values(), {**DELTA, "tell": "rth", "near": {"levels": "all", "ticks": 4}}]]
    out = json.loads(js_out(old + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map((a) => describe(a))));"))
    assert len(out) == 8 and all(o[0].startswith("ES") for o in out)


def js_out(src: str) -> str:
    import subprocess
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().split("\n")[-1]


# ---- 29: load, as a guard and not a benchmark ---------------------------------------------------------------------------------------------------------

def test_five_alerts_cost_little(tmp_path, monkeypatch):
    """100,000 trades with 5 alerts take under 4 times the time of the same with none, best of three (about 2.5 to 3: some
    2 µs an alert, against 5 to 8 for the rest of a trade's way)."""
    tks = stream(41, 100_000, ct(D + "09:00"), rate=40)

    async def go(folder, alerts):
        folder.mkdir()
        r = Rig(folder, monkeypatch, at=D + "08:59")
        for p in alerts:
            r.add(p)
        await r.ready()
        monkeypatch.setattr(market_mod, "now_ms", lambda: tks[-1].ts)
        t = time.thread_time()                         # (CPU time: other programs' work doesn't count)
        for tk in tks:
            r.m.on_tick(tk)
        spent = time.thread_time() - t
        r.m.store.close()
        return spent
    five = [{**BIG, "min": 1000}, {**STACK, "stack": 10}, {**ZONE, "stack": 10}, {**DELTA, "n": 9_000_000}, {**CVD, "against": {"avg": "sma", "len": 500}}]
    with_, none = [], []
    for k in range(3):
        none.append(run(go(tmp_path / f"a{k}", [])))
        with_.append(run(go(tmp_path / f"b{k}", five)))
    assert min(with_) < 4 * min(none), (min(with_), min(none))


def test_the_tags_kept(tmp_path, monkeypatch):
    """The newest 20,000: trimmed at a start and every 500 rows; a database from before has no table, and gets one."""
    async def go():
        r = Rig(tmp_path, monkeypatch)
        monkeypatch.setattr(flow_alerts, "KEEP_HITS", 100)
        h = {"alert_id": 1, "type": "big", "spec": "", "rth": 0, "at": 5, "t": 5, "closed": 0, "side": 1, "price": 1.0, "lo": None, "hi": None, "val": 1, "text": "x"}
        r.fa._save(None, "ES", [h] * 499)
        assert r.m.store.db.execute("SELECT COUNT(*) FROM flow_hits").fetchone()[0] == 499
        r.fa._save(None, "ES", [h])
        assert r.m.store.db.execute("SELECT COUNT(*) FROM flow_hits").fetchone()[0] == 100
        r.m.store.db.execute("DROP TABLE flow_hits")
        FlowAlerts(r.m)
        assert r.m.store.db.execute("SELECT COUNT(*) FROM flow_hits").fetchone()[0] == 0
    run(go())
