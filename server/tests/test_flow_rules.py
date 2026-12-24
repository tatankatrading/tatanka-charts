"""The order flow alerts' rules (flow.py), fed made-up trades: the same bars, rows, stacks, zones, big trades, cumulative
delta and delta % as the chart draws (footprint.compute, store.big_trades, and web/ta.js and web/studies.js in node); the
same hits from history, live, and history then live; the clock that closes a quiet bar, a feed whose clock is off, a line
that stalls; a session's restart and a contract roll; the hours they are told in and how near a level. The numbers of the
examples are docs/ALERTS.md's."""
import json
import pickle
import random
from pathlib import Path

import pytest

from chartsrv import flow, sessions
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import Instrument, load_holidays
from chartsrv.flow import RUNS, Big, Cvd, Delta, Div, FlowBars, Return, Stack, Vol
from chartsrv.footprint import compute
from chartsrv.models import Marked, Tick
from chartsrv.store import Store, big_trades
from chartsrv.studies import RthClock
from test_footprint_imbalances import ct, js
from test_hunt_web_chart import needs_node

ES = Instrument("ES", "E-mini", 0.25, 50, rth=("08:30", "15:00"))
CL = Instrument("CL", "Crude", 0.01, 1000, rth=("08:00", "13:30"), calendar="energy")
GC = Instrument("GC", "Gold", 0.1, 100, rth=("07:20", "12:30"), calendar="metals")
D = "2026-12-15T"       # a Tuesday
P0 = 27600              # 6900.00 as a price index
RULES = {"rows": 1, "ratio": 300, "min_diff": 10, "empty": False, "stack": 3, "side": "any"}
LOOSE = {"rows": 1, "ratio": 150, "min_diff": 3, "empty": True, "stack": 3, "side": "any"}   # many zones


def T(ts: int, price: float, size: int, side: int, sym: str = "ES") -> Tick:
    return Tick(sym, ts, price, size, side)


def stream(seed: int, n: int, t0: int, rate: float = 5.0, sideless: float = 0.05, sweep: float = 0.15, p0: int = P0,
           sym: str = "ES", bias: float = 0.0, tick: float = 0.25) -> list[Tick]:
    """n made-up trades from t0 on, `rate` prints a second: some sweeps (several fills in one ms), sizes as ES has them,
    some with no side."""
    r, t, p, out = random.Random(seed), t0, p0, []
    while len(out) < n:
        t += int(r.expovariate(rate) * 1000)
        side = 1 if r.random() < 0.5 + bias else -1
        for _ in range(r.choice((2, 3, 5, 12)) if r.random() < sweep else 1):
            if r.random() < 0.35:
                p += side if r.random() < 0.75 else -side
            size = 1 if r.random() < 0.55 else r.randint(2, 9) if r.random() < 0.85 else r.randint(10, 120)
            out.append(Tick(sym, t, round(p * tick, 4), size, 0 if r.random() < sideless else side))
    return out[:n]


def fed(run, trades) -> list[dict]:
    return [h for tk in trades for h in run.trade(tk)]


def hm(t: int) -> str:
    return sessions.to_ct(t).strftime("%H:%M:%S")


def key(h: dict) -> tuple:
    return h["t"], h["at"], h["side"], round(h["val"], 6), h.get("lo"), h.get("hi"), str(h.get("near"))


# ---- 1 to 5: the same as the chart -------------------------------------------------------------------------------------

@pytest.mark.parametrize("spec", ["15s", "1m", "5m", "7m", "30m", "1h", "500t", "1000v", "8r", "4k"])
def test_a_bars_rows_are_the_footprints(spec):
    """Every closed bar's trades and rows, all hours and an RTH chart's, trades with no side among them: what
    /api/footprint works out for the chart, a print shared out over the bars it finishes too."""
    rth = ("08:30", "15:00")
    for seed in (0, 1):
        tks = stream(seed, 25_000, ct(D + "08:00"), rate=1.5, sideless=0.08)
        for rth_only in (False, True):
            fb = FlowBars(spec, ES, rth_only, True)
            full = make_series(parse_spec(spec), 0.25, 2, 100_000, rth, rth_only=rth_only)
            closed = []
            for tk in tks:
                closed += fb.feed(tk)
                full.on_tick(tk)
            bars, clock, timed = list(full.bars), RthClock(rth), parse_spec(spec).kind == "time"
            got = compute(tks, [b.t for b in bars], tks[-1].ts + 1, 0.25, None if timed else [b.v for b in bars],
                          0 if timed else bars[0].pre, None, (lambda t: clock.day(t) is not None) if rth_only else None)
            assert len(closed) == len(bars) - 1 >= 1
            for (b, rows), c, f in zip(closed, bars, got):
                assert (b.t, b.v, b.bv, b.sv, b.h, b.l, b.c) == (c.t, c.v, c.bv, c.sv, c.h, c.l, c.c)
                assert [[k, *v] for k, v in sorted(rows.items())] == f["rows"], (spec, rth_only, b.t)


@needs_node
def test_the_stacks_are_the_pages():
    r, cases = random.Random(5), []
    sizes = (0, 0, 1, 3, 5, 10, 20, 40, 90, 300)
    for _ in range(4000):
        n, base = r.randint(1, 60), r.randint(27000, 28000)
        rows = [[base + i, r.choice(sizes), r.choice(sizes)] for i in range(n) if r.random() > .08]
        rows = [x for x in rows if x[1] + x[2]]
        if rows:
            cases.append({"rows": rows, "s": {
                "rows": r.choice((1, 1, 1, 2, 4, 5, 10)), "ratio": r.choice((110, 150, 300, 400)),
                "min_diff": r.choice((0, 5, 10, 50)), "empty": r.random() < .4, "stack": r.choice((2, 3, 4, 5))}})
    mine = [[list(z) for z in flow.stacks({p: [b, a] for p, b, a in c["rows"]}, c["s"])] for c in cases]
    page = js(f"""const cases = {json.dumps(cases)};
console.log(JSON.stringify(cases.map(({{ rows, s }}) => fpZones([{{ seq: 1, l: 0, h: 1 }}], () => ({{ rows }}), 0, 0, s.rows,
  {{ ratio: s.ratio, minDiff: s.min_diff, empty: s.empty, stack: s.stack, extend: 'off', tick: .25 }}).map((z) => [z.side, z.lo, z.hi]))));""")
    assert page == mine
    assert sum(map(len, mine)) > 1500


class Ended(Return):
    """The zones, those over with the bar each ended on, as fpZoneEnd names it."""

    def __init__(self, *a):
        super().__init__(*a)
        self.dead = []

    def _drop(self, z):
        super()._drop(z)
        t = self.inst.tick_size
        past = (lambda b: round(b.l / t) < z.lo) if z.side > 0 else (lambda b: round(b.h / t) > z.hi)
        end = self._over(z) if self.p["extend"] == "touch" else next((b for b in self.fb.got if b.seq > z.seq and past(b)), self.b)
        self.dead.append([z.t, z.side, z.lo, z.hi, end.t])


@needs_node
@pytest.mark.parametrize("seed, spec, extend", [(1, "1m", "through"), (2, "1m", "touch"), (3, "5m", "through"), (4, "500t", "through"),
                                                (5, "3m", "touch"), (6, "8r", "through"), (7, "1000v", "touch")])
def test_zones_and_where_they_end_are_the_pages(seed, spec, extend):
    """...and skipping the prices between which nothing can change (Return.quiet) loses no return."""
    tks = stream(seed, 40_000, ct(D + "07:00"), rate=4)
    p = {"spec": spec, **LOOSE, "extend": extend, "rearm_ticks": 4}
    run, slow = Ended(p, ES), Return(p, ES)
    full, fb, rows, hits, all_hits = make_series(parse_spec(spec), .25, 2, 100_000, ES.rth), FlowBars(spec, ES, False, True), [], [], []
    for tk in tks:
        hits += [(h["at"], h["lo"], h["hi"], h["through"]) for h in run.trade(tk)]
        slow.quiet = None
        all_hits += [(h["at"], h["lo"], h["hi"], h["through"]) for h in slow.trade(tk)]
        full.on_tick(tk)
        rows += fb.feed(tk)
    assert hits == all_hits and len(hits) > 10
    fps = [[[k, *v] for k, v in sorted(r.items())] for _, r in rows]
    page = js(f"""const bars = {json.dumps([b.to_dict() for b in full.bars])}, fps = {json.dumps(fps)};
const z = fpZones(bars, (q) => fps[q - 1] && {{ rows: fps[q - 1] }}, 0, bars.length - 2, 1,
  {{ ratio: 150, minDiff: 3, empty: true, stack: 3, extend: '{extend}', tick: .25 }});
console.log(JSON.stringify(z.map((x) => [bars[x.i].t, x.side, x.lo, x.hi, x.end == null ? null : bars[x.end].t])));""")
    mine = [[z.t, z.side, z.lo, z.hi, None] for z in run.zones] + run.dead
    assert sorted(mine, key=str) == sorted(page, key=str)
    assert len(mine) > 40


def test_big_trades_are_the_stores(tmp_path):
    tks = stream(9, 60_000, ct(D + "08:00"), rate=30)
    st = Store(tmp_path / "x.db")
    st.write(tks, [])
    st.close()
    for least in (1, 25, 100):
        run = Big({"min": least, "side": "any"}, ES)
        got = [(h["at"], h["side"], h["val"], h["n"], h["price"]) for h in [*fed(run, tks), *run.clock(tks[-1].ts + 5000)]]
        want = [(ts, sd, s, n, ES.round(p)) for ts, p, s, sd, n in big_trades(tmp_path / "x.db", "ES", 0, 2 ** 60, least, 10 ** 9)]
        assert sorted(got) == sorted(want) and len(want) > 50, least


@needs_node
@pytest.mark.parametrize("spec", ["5m", "15m"])
def test_cumulative_delta_delta_percent_and_the_usual_volume_are_the_pages(spec):
    """CvdRun's sum at each close; the bars whose delta % the statistics row shows at 20% or more; the volume alert's bars
    are Rel. volume's at 1.5 or more, but those with too few days of that bar stored."""
    tks = []
    for d in range(14, 19):
        tks += stream(d, 9000, ct(f"2026-12-{d}T07:30"), rate=.4, bias=.02 * (d - 16))
    full = make_series(parse_spec(spec), .25, 2, 100_000, ES.rth)

    class Spy(Cvd):
        seen = []

        def commit(self, b, rows):
            super().commit(b, rows)
            self.seen.append([b.t, self.cum])
    cvd = Spy({"spec": spec, "against": {"avg": "sma", "len": 20}, "direction": "cross", "on": "close"}, ES)
    Spy.seen = []
    vol = Vol({"spec": spec, "mult": 1.5, "days": 3, "on": "close"}, ES)
    dl = Delta({"spec": spec, "unit": "pct", "n": 20, "op": "either", "min_vol": 0, "on": "close"}, ES)
    vh, dh = [], []
    for tk in tks:
        full.on_tick(tk)
        cvd.trade(tk)
        vh += vol.trade(tk)
        dh += dl.trade(tk)
    bars = [b.to_dict() for b in full.bars][:-1]
    page = js(f"""const D = {json.dumps(bars)}, c = new CvdRun('session'), r = new TaRelVolRun(3);
console.log(JSON.stringify({{ c: D.map((b) => [b.t, c.step(b)[1]]), r: D.map((b) => [b.t, r.step(b)[0]]),
  p: fpStatValues(D, () => null, 0, D.length - 1, ['dpct']).dpct }}));""")
    assert page["c"] == Spy.seen
    assert {h["t"] for h in dh} == {b["t"] for b, x in zip(bars, page["p"]) if x is not None and abs(x) >= 20} != set()
    first = min(sessions.session_start(b["t"]) for b in bars)
    rel = {t for t, x in page["r"] if x is not None and x >= 1.5}
    days = {t: sum(1 for b in bars if b["t"] < t and hm(b["t"]) == hm(t)) for t in rel}
    assert {h["t"] for h in vh} == {t for t in rel if days[t] >= 3}
    assert first and (spec != "5m" or vh)


# ---- 6: the examples of the docs ----------------------------------------------------------------------------------------

def test_example_a_a_big_trade_is_all_its_fills():
    t = ct(D + "10:00:00") + 100
    trades = [T(t, 6912.25, 40, 1), T(t, 6912.25, 35, 1), T(t, 6912.0, 20, -1), T(t, 6912.5, 30, 1), T(t + 3, 6913.0, 120, 0),
              T(t + 9, 6913.0, 1, 1)]

    def big(least, side="any", near=None):
        run = Big({"min": least, "side": side, **({"near": {"levels": "all", "ticks": near}} if near is not None else {})}, ES)
        run.lines = [("R1", 6912.75)]
        return [(h["at"] - t, h["side"], h["price"], h["val"], h["n"], h.get("near")) for h in fed(run, trades)]
    assert big(100) == [(0, 1, 6912.25, 105, 3, None), (3, 0, 6913.0, 120, 1, None)]   # (6912.3214 on the tick)
    assert big(100, "buy") == [(0, 1, 6912.25, 105, 3, None)]
    assert big(100, "sell") == []
    assert big(106) == [(3, 0, 6913.0, 120, 1, None)]
    assert big(105) == big(100) and big(121) == []
    assert big(100, "buy", 2) == [(0, 1, 6912.25, 105, 3, ["R1", 6912.75, 2])]
    assert big(100, "buy", 1) == []


def test_a_catch_ups_trades_and_late_ones_make_no_big_trade():
    t = ct(D + "10:00:00") + 100
    run = Big({"min": 50, "side": "any"}, ES)
    assert not run.trade(Marked("ES", t, 6900.0, 80, 1, at=t - 90_000, since=1))
    assert not run.trade(T(t + 1, 6900.0, 80, 1), live=False)
    assert not run.clock(t + 10_000)


# The six bars of test_footprint_page.py: (price indexes above P0, side, size), two seconds apart
BARS = {
    "09:00": [(0, -1, 2), (1, -1, 1), (2, -1, 1), (3, -1, 1), (4, -1, 1), (0, 1, 2), (1, 1, 40), (2, 1, 40), (3, 1, 40), (4, 1, 2)],
    "09:05": [x for k in range(3, 9) for x in ((k, 1, 5), (k, -1, 5))],
    "09:10": [x for k in range(6, 0, -1) for x in ((k, -1, 4), (k, 1, 4))],
    "09:15": [x for k in range(4, -1, -1) for x in ((k, -1, 3), (k, 1, 3))],
    "09:20": [(9, 1, 2), (9, -1, 2), (10, 1, 1), (10, -1, 40), (11, 1, 1), (11, -1, 40), (12, 1, 1), (12, -1, 40), (13, 1, 1), (13, -1, 2)],
    "09:25": [(4, 1, 3), (4, -1, 3), (6, 1, 50), (7, 1, 3), (7, -1, 3)],
}
SIX = [T(ct(D + at) + 2000 * j, (P0 + k) * .25, n, s) for at, bar in BARS.items() for j, (k, s, n) in enumerate(bar)]


def test_example_b_stacks():
    run = Stack({"spec": "5m", **RULES}, ES)
    got = fed(run, SIX) + run.clock(ct(D + "09:30:05"))
    assert [(hm(h["t"]), hm(h["at"]), h["side"], h["zones"], h["lo"], h["hi"], h["v"], h["unsided"], h["closed"]) for h in got] == [
        ("09:00:00", "09:05:00", 1, [(1, P0 + 1, P0 + 3)], 6900.25, 6900.75, 130, 0, True),
        ("09:20:00", "09:25:00", -1, [(-1, P0 + 10, P0 + 12)], 6902.5, 6903.0, 130, 0, True)]
    assert [len(fed(Stack({"spec": "5m", **RULES, "side": s}, ES), SIX)) for s in ("buy", "sell")] == [1, 1]
    assert fed(Stack({"spec": "5m", **RULES, "stack": 4}, ES), SIX) == []
    assert run.last == (ct(D + "09:20"), [(-1, P0 + 10, P0 + 12)])


@pytest.mark.parametrize("path, extend, fires, left", [
    ([5, 3, 6, 2, 11, 3, 0, 2], "through", [("09:05:01", 3, False), ("09:05:05", 3, False)], 0),
    ([5, 3, 6, 2, 11, 3, 0, 2], "touch", [("09:05:01", 3, False)], 0),
    ([2, 5, 11, 3], "through", [("09:05:03", 3, False)], 1),
    ([2, 5, 11, 3], "touch", [], 0),
    ([5, 0], "through", [("09:05:01", 0, True)], 0),
    ([5, 0], "touch", [("09:05:01", 0, True)], 0),
    ([5, 3, 10, 3], "through", [("09:05:01", 3, False)], 1),       # 7 ticks off its edge: not armed again
    ([5, 3, 11, 3], "through", [("09:05:01", 3, False), ("09:05:03", 3, False)], 1)])
def test_example_c_price_back_in_a_zone(path, extend, fires, left):
    run = Return({"spec": "5m", **RULES, "extend": extend, "rearm_ticks": 8}, ES)
    assert fed(run, SIX[:10]) == []
    got = []
    for i, k in enumerate(path):
        got += run.trade(T(ct(D + "09:05") + 1000 * i, (P0 + k) * .25, 1, 1))
    assert [(hm(h["at"]), round(h["val"] / .25) - P0, h["through"]) for h in got] == fires
    assert len(run.zones) == left


def test_a_zones_wait_holds_it_until_price_has_left():
    run = Return({"spec": "5m", **RULES, "extend": "through", "rearm_ticks": 8}, ES)
    fed(run, SIX[:10])
    at = iter(range(ct(D + "09:05"), ct(D + "09:06"), 1000))
    go = lambda k: run.trade(T(next(at), (P0 + k) * .25, 1, 1))   # noqa: E731
    assert not go(5)
    (h,) = go(3)
    run.hold(h["zone"])
    assert not go(2) and not go(3)          # still in it
    assert not go(5)                        # left: two ticks off are enough
    assert len(go(3)) == 1


def bar_of(p: dict, trades, cls=Delta) -> list[tuple]:
    run = cls({"spec": "5m", "on": "close", "min_vol": 0, "op": "either", **p}, ES)
    fed(run, [T(ct(D + "10:00") + i * 1000, 6900, n, s) for i, (n, s) in enumerate(trades)])
    return [(h["val"], h["d"], h["v"], h["side"]) for h in run.trade(T(ct(D + "10:05") + 500, 6900, 1, 1))]


def test_examples_d_delta_and_percent():
    bar = [(900, 1), (350, -1), (50, 0)]
    assert bar_of({"unit": "contracts", "n": 550}, bar) == [(550, 550, 1300, 1)]
    assert bar_of({"unit": "contracts", "n": 551}, bar) == []
    assert bar_of({"unit": "contracts", "n": 550, "op": "down"}, bar) == []
    assert bar_of({"unit": "contracts", "n": 550, "op": "down"}, [(350, 1), (900, -1)]) == [(-550, -550, 1250, -1)]
    assert bar_of({"unit": "pct", "n": 42}, bar) == [(42, 550, 1300, 1)]
    assert bar_of({"unit": "pct", "n": 43}, bar) == []
    assert bar_of({"unit": "pct", "n": 30}, [(118, 1), (59, -1), (23, 0)]) == [(30, 59, 200, 1)]     # 29.5%: shown as 30
    assert bar_of({"unit": "pct", "n": 30}, [(59, 1), (118, -1), (23, 0)]) == []                     # -29.5%: as -29
    assert bar_of({"unit": "pct", "n": 30, "min_vol": 200}, [(118, 1), (59, -1), (23, 0)]) != []
    assert bar_of({"unit": "pct", "n": 30, "min_vol": 201}, [(118, 1), (59, -1), (23, 0)]) == []
    assert flow.pct_of(0, 0) is None


def cum(p: dict, deltas) -> list[tuple]:
    run, t0 = Cvd({"spec": "5m", "on": "close", "direction": "cross", **p}, ES), ct(D + "08:30")
    got = fed(run, [T(t0 + i * 300_000 + 1000, 6900, abs(d), 1 if d > 0 else -1) for i, d in enumerate(deltas)])
    got += run.trade(T(t0 + len(deltas) * 300_000 + 500, 6900, 1, 1))
    return [(hm(h["at"]), h["side"], h["val"], round(h["other"], 2)) for h in got]


def test_examples_e_and_f_cumulative_delta():
    v = {"against": {"value": 1000}}
    assert cum(v, [400, 600, 300]) == [("08:45:00", 1, 1300, 1000)]
    assert cum(v, [1200]) == [("08:35:00", 1, 1200, 1000)]
    assert cum({**v, "direction": "below"}, [400, 600, 300]) == []
    assert cum({**v, "direction": "gt"}, [400, 601, 300, -500]) == [("08:40:00", 1, 1001, 1000), ("08:45:00", 1, 1301, 1000)]
    assert cum({**v, "direction": "lt"}, [400, 601]) == [("08:35:00", -1, 400, 1000)]
    assert cum({"against": {"avg": "sma", "len": 3}}, [100, 100, 100, -150]) == [("08:50:00", -1, 150, 216.67)]
    assert cum({"against": {"avg": "sma", "len": 3}}, [100, 100, -150]) == []       # the average's first bar: no crossing yet


def test_cumulative_delta_is_not_used_with_too_much_of_the_volume_unsided():
    """Over 25% of the session's volume with no side: silent; at 25% it counts."""
    def go(unsided):
        run = Cvd({"spec": "5m", "on": "close", "direction": "above", "against": {"value": 500}}, ES)
        fed(run, [T(ct(D + "08:30"), 6900, 750, 1), T(ct(D + "08:31"), 6900, unsided, 0)])
        return len(run.trade(T(ct(D + "08:35:01"), 6900, 1, 1)))
    assert (go(250), go(251)) == (1, 0)


@pytest.mark.parametrize("on", ["bar", "close"])
def test_cumulative_delta_on_a_feed_without_sides_is_silent_from_the_first_trade(on):
    """Its sum stays 0: that is no "below 500" nor "above -500", in the session's first bar as in the later ones."""
    for d, x in (("lt", 500), ("gt", -500)):
        run = Cvd({"spec": "5m", "on": on, "direction": d, "against": {"value": x}}, ES)
        assert fed(run, [T(ct(D + "17:00:01") + i * 20_000, 6900, 3, 0) for i in range(40)]) == []
        # with sides from the next session on, it counts again
        got = fed(run, [T(ct("2026-12-16T17:00:01") + i * 20_000, 6900, 3, 1 if i % 2 else -1) for i in range(20)])
        assert [hm(h["at"]) for h in got][:1] == ["17:00:01" if on == "bar" else "17:05:00"]


def test_example_g_divergence():
    bars = [(27600, 27590, 50), (27604, 27595, 200), (27603, 27596, 150), (27602, 27595, 120), (27605, 27596, 180),
            (27606, 27600, 190), (27607, 27601, 260)]

    def div(back, bars, side="any"):
        run, got, c = Div({"spec": "5m", "side": side, "back": back}, ES), [], 0
        for i, (hi, lo, total) in enumerate(bars):
            t0, d, c = ct(D + "08:30") + i * 300_000, total - c, total
            got += fed(run, [T(t0, hi * .25, 1, 1), T(t0 + 1, lo * .25, 1, -1),
                             T(t0 + 2, lo * .25, abs(d) or 1, (1 if d > 0 else -1) if d else 0)])
        got += run.trade(T(ct(D + "08:30") + len(bars) * 300_000 + 500, 6900, 1, 1))
        return [(hm(h["t"]), h["side"], h["val"], h["d"], h["was"]) for h in got]
    assert div(3, bars) == [("08:50:00", -1, 6901.25, 180, 200)]
    assert div(1, bars) == [("08:50:00", -1, 6901.25, 180, 200), ("08:55:00", -1, 6901.5, 190, 200)]
    assert div(1, bars, "low") == []
    down = [(2 * 27600 - lo, 2 * 27600 - hi, -c) for hi, lo, c in bars]             # upside down: new lows
    assert div(3, down) == [("08:50:00", 1, 6898.75, -180, -200)]
    # an outside bar that makes a new high and a new low, cumulative delta neither: two hits of one bar
    both = [(27610, 27590, 100), (27605, 27595, -100), (27605, 27595, 0), (27605, 27595, 0), (27611, 27589, 0)]
    assert div(3, both) == [("08:50:00", -1, 6902.75, 0, 100), ("08:50:00", 1, 6897.25, 0, -100)]


def test_example_h_volume_for_the_time_of_day():
    def vol(past, v, on="close"):
        run, got, t0 = Vol({"spec": "5m", "mult": 2.0, "days": 10, "on": on}, ES), [], ct("2026-12-07T10:00")
        days = [t0 + i * 86_400_000 for i in range(14) if sessions.to_ct(t0 + i * 86_400_000).weekday() < 5]
        fed(run, [T(t, 6900, x, 1) for t, x in zip(days, past)])
        t = days[len(past)]
        got += fed(run, [T(t + i * 1000, 6900, 1000, 1) for i in range(v // 1000)] + ([T(t + 200_000, 6900, v % 1000, 1)] if v % 1000 else []))
        got += run.trade(T(t + 300_500, 6900, 1, 1))
        return [(hm(h["at"]), h["val"], h["v"], h["usual"], h["days"], h["closed"]) for h in got]
    past = [5000, 7000, 6000, 8000, 4000]
    assert vol(past, 12_000) == [("10:05:00", 2.0, 12_000, 6000.0, 5, True)]
    assert vol(past, 11_999) == []
    assert vol(past[:4], 30_000) == []                                              # four days: not enough
    assert vol(past, 14_000, "bar") == [("10:00:11", 2.0, 12_000, 6000.0, 5, False)]   # on the twelfth thousand


# ---- 12: when it is told, and near what ---------------------------------------------------------------------------------

def test_example_j_told_in_regular_hours_only_is_not_an_rth_charts_bars():
    def hours(**more):
        run = Cvd({"spec": "5m", "on": "close", "direction": "above", "against": {"value": 1000}, **more}, ES)
        day = [("2026-12-14T18:00", 1200), ("2026-12-14T19:00", -300), (D + "08:30", 400), (D + "08:35", 600), (D + "08:40", 300)]
        got = fed(run, [T(ct(t) + 1000, 6900, abs(d), 1 if d > 0 else -1) for t, d in day])
        return [(hm(h["at"]), h["val"]) for h in got + run.trade(T(ct(D + "08:45") + 500, 6900, 1, 1))]
    assert hours() == [("18:05:00", 1200), ("08:35:00", 1300)]
    assert hours(tell="rth") == [("08:35:00", 1300)]
    assert hours(rth=True) == [("08:45:00", 1300)]


def test_the_edges_of_the_hours_it_is_told_in():
    """A bar's close counts by its last moment, a trade by its own time."""
    def told(at, spec="5m", on="close", more=300_000):
        run = Delta({"spec": spec, "unit": "contracts", "n": 100, "op": "either", "min_vol": 0, "on": on, "tell": "rth"}, ES)
        t = ct(D + at)
        return [hm(h["at"]) for h in [*run.trade(T(t, 6900, 200, 1)), *run.trade(T(t + more, 6900, 1, 1))]]
    assert told("08:25:10") == [] and told("08:30:10") == ["08:35:00"]
    assert told("14:55:10") == ["15:00:00"] and told("15:00:10") == []
    assert told("08:00:10", "1h", more=3_600_000) == ["09:00:00"] and told("15:00:10", "1h", more=3_000_000) == []
    # an intrabar delta first met at 07:10 in the 05:00 bar of a 4h chart: told on the first trade from 08:30 on
    assert told("07:10:00", "4h", "bar", more=80 * 60_000) == ["08:30:00"]
    assert told("07:10:00", "4h", "bar", more=79 * 60_000) == []
    big = Big({"min": 100, "side": "any", "tell": "rth"}, ES)
    got = fed(big, [T(ct(D + t), 6900, 100, 1) for t in ("08:29:59", "08:30:00", "14:59:59", "15:00:00", "15:00:01")])
    assert [hm(h["at"]) for h in got] == ["08:30:00", "14:59:59"]


def test_example_k_near_a_level():
    def near(ticks, path, on="close", lines=(("P", 6900.0), ("R1", 6912.75))):
        run = Delta({"spec": "5m", "unit": "contracts", "n": 500, "op": "either", "min_vol": 0, "on": on,
                     "near": {"levels": "all", "ticks": ticks}}, ES)
        run.lines = list(lines)
        got = fed(run, [T(ct(D + "10:35") + i * 1000, px, n, 1) for i, (px, n) in enumerate(path)])
        return [(hm(h["at"]), h["val"], h["near"]) for h in got + run.trade(T(ct(D + "10:40") + 500, 6900, 1, 1))]
    path = [(6909.75, 600), (6911.0, 10), (6912.25, 10), (6911.0, 10)]
    assert near(2, path) == [("10:40:00", 630, ["R1", 6912.75, 2])]
    assert near(1, path) == []
    assert near(2, path, "bar") == [("10:35:02", 620, ["R1", 6912.75, 2])]     # not at 6909.75: once the bar is there
    assert near(0, [(6912.0, 300), (6913.0, 300)]) == [("10:40:00", 600, ["R1", 6912.75, 0])]
    assert near(4, path, lines=()) == []                                       # no levels: silent


def test_the_nearest_line():
    n = flow.nearest
    assert n([("R1", 6912.75), ("P", 6912.75), ("S1", 6910)], 6912.25, 6912.25, 4, .25) == ["R1", 6912.75, 2]   # two at one price
    assert n([("P", 6912.0), ("R1", 6912.5)], 6912.25, 6912.25, 4, .25)[0] == "P"                               # two as near
    assert n([(None, 6912.0)], 6912.25, 6912.25, 1, .25) == [None, 6912.0, 1]
    assert n([(None, 6912.0)], 6912.5, 6912.5, 1, .25) is None
    assert n([("R1", 70.129999)], 70.10, 70.10, 3, .01) == ["R1", 70.129999, 3]   # CL, a level with float noise
    assert n([("R1", 70.13)], 70.09, 70.09, 3, .01) is None
    assert n([("S1", 4312.4)], 4312.6, 4313.0, 2, .1) == ["S1", 4312.4, 2]        # GC
    assert n([("S1", 4312.4)], 4312.7, 4313.0, 2, .1) is None


def test_levels_are_of_the_day_they_were_set_for():
    """lines_from: a bar of an earlier session is near none of today's levels."""
    def go(since):
        run = Delta({"spec": "5m", "unit": "contracts", "n": 5, "op": "either", "min_vol": 0, "on": "close",
                     "near": {"levels": "all", "ticks": 4}}, ES)
        run.lines, run.lines_from = [("P", 6900.0)], since
        return len(fed(run, [T(ct(D + "10:35"), 6900, 9, 1), T(ct(D + "10:40"), 6900, 1, 1)]))
    assert (go(ct("2026-12-14T17:00")), go(ct(D + "17:00"))) == (1, 0)


# ---- 7 and 8: history, live, and history then live ------------------------------------------------------------------------

WAYS = {
    "stack": {"spec": "5m", **LOOSE, "stack": 2}, "zone": {"spec": "5m", **LOOSE, "extend": "through", "rearm_ticks": 8},
    "zone/touch": {"spec": "3m", **LOOSE, "extend": "touch", "rearm_ticks": 8},
    "delta": {"spec": "5m", "unit": "contracts", "n": 150, "op": "either", "min_vol": 0, "on": "close"},
    "delta/bar": {"spec": "5m", "unit": "pct", "n": 30, "op": "either", "min_vol": 50, "on": "bar"},
    "delta/50t": {"spec": "50t", "unit": "contracts", "n": 60, "op": "either", "min_vol": 0, "on": "close"},
    "cvd": {"spec": "5m", "against": {"value": 100}, "direction": "cross", "on": "close"},
    "cvd/bar": {"spec": "5m", "against": {"avg": "ema", "len": 4}, "direction": "cross", "on": "bar"},
    "div": {"spec": "5m", "side": "any", "back": 3}, "vol": {"spec": "5m", "mult": 1.3, "days": 3, "on": "close"},
    "vol/bar": {"spec": "5m", "mult": 1.3, "days": 3, "on": "bar"}}


@pytest.fixture(scope="module")
def week():
    """Five days of trades, their 1-minute bars, and each minute's trades."""
    tks = []
    for d in range(14, 19):
        tks += stream(d * 7, 9000, ct(f"2026-12-{d}T06:10"), rate=.5, bias=.01 * (d - 16))
    m1 = make_series(parse_spec("1m"), .25, 2, 10 ** 6, studies=False)
    for tk in tks:
        m1.on_tick(tk)
    by = {}
    for tk in tks:
        by.setdefault(tk.ts // 60_000 * 60_000, []).append(tk)
    return tks, list(m1.bars), by


@pytest.mark.parametrize("more", [{}, {"rth": True}, {"tell": "rth"}, {"near": {"levels": "all", "ticks": 8}},
                                  {"tell": "rth", "near": {"price": 1, "ticks": 20}}], ids=["all", "rth", "tell", "levels", "price"])
@pytest.mark.parametrize("name", WAYS)
def test_history_live_and_a_restart_give_the_same_hits(week, name, more):
    """Live with no clock, live with a clock pass every half second (a quiet market, so many bars end with no trade to close
    them), stored minutes with their trades, and stored minutes then trades from a restart on: the clock changes when a
    bar's hit is told, never which."""
    tks, mins, by = week
    kind = name.split("/")[0]
    if "near" in more and kind in ("zone", "cvd"):
        pytest.skip("no Near for it")
    cls, p, mid = RUNS[kind], {**WAYS[name], **more}, tks[len(tks) // 2].price
    if "price" in more.get("near", {}):
        p["near"] = {"price": mid, "ticks": 20}
    plain, clocked, hist, half = runs = [cls(p, ES) for _ in range(4)]
    for r in runs:
        if "levels" in more.get("near", {}):
            r.lines = [("P", mid - 10), ("R1", mid + 15), ("S1", mid - 30)]
    a, b, c, d = [], [], [], []
    now = tks[0].ts
    for tk in tks:
        now = max(now, tk.ts - 600_000)                 # (a night: its last ten minutes are enough)
        while now + 500 <= tk.ts:
            now += 500
            b += clocked.clock(now)
        a += plain.trade(tk)
        b += clocked.trade(tk)
    end = tks[-1].ts + 3 * 3_600_000
    a += plain.clock(end)
    b += clocked.clock(end)
    assert sorted(map(key, a)) == sorted(map(key, b))
    assert a or "near" in more or kind == "vol", name   # (the test looks at something)
    if name.endswith("t"):
        return                                          # a tick chart has no stored minutes
    need, cut = cls.ROWS or p.get("on") == "bar", mins[len(mins) * 2 // 3].t
    for m in mins:
        c += hist.minute(m, by[m.t] if need else ())
        if m.t < cut:
            d += half.minute(m, by[m.t] if need else ())
    for tk in tks:
        if tk.ts >= cut:
            d += half.trade(tk)
    c += hist.clock(end)
    d += half.clock(end)
    assert sorted(map(key, a)) == sorted(map(key, c)) == sorted(map(key, d))


@pytest.mark.parametrize("name", [*WAYS, "stack/500t"])
def test_a_load_from_the_database_and_on_from_a_worker(week, name, tmp_path_factory):
    """flow.load on what the server stores gives live's hits; pickled (as it goes to a worker process and comes back) the
    run goes on as the live one does."""
    tks, mins, _ = week
    folder = tmp_path_factory.getbasetemp() / "flow_week"
    if not folder.exists():
        folder.mkdir()
        st = Store(folder / "x.db")
        st.write(tks, [("ES", m) for m in mins])
        st.close()
    p = WAYS[name] if name in WAYS else {"spec": "500t", **LOOSE}
    cls, split, t0 = RUNS[name.split("/")[0]], tks[-1].ts // 60_000 * 60_000, sessions.session_start(tks[0].ts)
    live, hits = cls(p, ES), []
    for tk in tks:                                      # as the server: the clock on a quiet market, nothing over 30 s late
        hits += live.clock(tk.ts) if tk.ts - live.last_ts > flow.GRACE_MS else ()
        hits += [h for h in live.trade(tk) if tk.ts - h["at"] <= flow.LATE_MS]
    trades = t0 if cls.ROWS or p.get("on") == "bar" else None
    run, got, n = flow.load(folder / "x.db", cls(p, ES), "ES", t0, split, 2 ** 62, trades, tks[-1].ts, keep=0)
    assert sorted(map(key, got)) == sorted(map(key, hits)) and n == len(hits)
    dropped = flow.load(folder / "x.db", cls(p, ES), "ES", t0, split, 2 ** 62, trades, tks[-1].ts)
    assert dropped[1:] == ([], 0)
    back = pickle.loads(pickle.dumps(run))
    assert back.fb.cur is back.fb.series.last
    more = [T(tks[-1].ts + 1000 * i, tks[-1].price + i % 9 * .25, 30, 1) for i in range(1, 700)]
    assert [key(h) for h in fed(back, more)] == [key(h) for h in fed(live, more)]


def test_a_loads_tick_rule_starts_as_it_stood(tmp_path):
    """A feed that sends no sides: the first trades of a load take theirs from the trades before it, as the chart's
    footprint does, not as if nothing had traded."""
    t0 = ct(D + "09:00")
    before = [T(t0 - 5000, 6900.25, 1, 0), T(t0 - 4000, 6900.0, 1, 0), T(t0 - 3000, 6900.0, 1, 0)]     # down, then unchanged
    tks = [T(t0 + 1000 * i, 6900.0, 10, 0) for i in range(3)]
    st = Store(tmp_path / "x.db")
    st.write(before + tks, [])
    st.close()
    run, *_ = flow.load(tmp_path / "x.db", Stack({"spec": "5m", **RULES}, ES), "ES", t0, t0, 2 ** 62, t0, t0 + 5000)
    assert run.fb.rows == {P0: [30, 0]}


def test_a_load_gives_up_when_asked_to(tmp_path):
    tks = stream(1, 20_000, ct(D + "09:00"))
    st = Store(tmp_path / "x.db")
    st.write(tks, [])
    st.close()
    with pytest.raises(TimeoutError):
        flow.load(tmp_path / "x.db", Stack({"spec": "500t", **RULES}, ES), "ES", tks[0].ts, tks[-1].ts, 2 ** 62, tks[0].ts,
                  tks[-1].ts, keep=0, limit_s=-1)


# ---- 9: the clock ------------------------------------------------------------------------------------------------------------

def last(at: str, now: str, spec="5m", inst=ES, rth=False) -> list[tuple]:
    run = Delta({"spec": spec, "rth": rth, "unit": "contracts", "n": 1, "op": "either", "min_vol": 0, "on": "close"}, inst)
    run.trade(T(ct(at), 6900, 5, 1))
    return [(hm(h["t"]), hm(h["at"])) for h in run.clock(ct(now))]


def test_the_clock_closes_a_quiet_bar():
    assert last(D + "15:58:30", D + "16:00:04") == []
    assert last(D + "15:58:30", D + "16:00:05") == [("15:55:00", "16:00:00")]
    assert last(D + "14:59:59", D + "15:00:05", "2h", rth=True) == [("14:30:00", "15:00:00")]
    assert last(D + "15:59:59", D + "16:00:05", "4h") == [("13:00:00", "16:00:00")]
    assert last(D + "13:29:59", D + "13:30:05", "1h", CL, True) == [("13:00:00", "13:30:00")]
    assert last(D + "10:02:59", D + "10:05:05") == [] == last(D + "10:02:59", D + "10:30:00")   # the feed stopped 2 min before
    assert last(D + "10:03:00", D + "10:05:05") == [("10:00:00", "10:05:00")]


def test_the_clock_on_a_half_day():
    sessions.set_calendar(load_holidays(Path(__file__).resolve().parents[2] / "config"))
    assert last("2026-12-24T12:14:30", "2026-12-24T12:15:05", "1h") == [("12:00:00", "12:15:00")]
    assert last("2026-11-26T11:59:30", "2026-11-26T12:00:05", "4h") == [("09:00:00", "12:00:00")]


def test_example_3_a_trade_that_comes_after_the_clock_looked():
    run = Delta({"spec": "5m", "unit": "contracts", "n": 500, "op": "either", "min_vol": 0, "on": "close"}, ES)
    run.trade(T(ct(D + "15:58"), 6900, 480, 1))
    assert run.clock(ct(D + "16:00:05")) == []
    run.trade(T(ct(D + "16:00") - 1, 6900, 30, 1))
    (h,) = run.clock(ct(D + "16:00:05") + 500)
    assert (hm(h["at"]), h["val"]) == ("16:00:00", 510)
    run.trade(T(ct(D + "16:00") - 1, 6900, 9, 1))
    assert run.clock(ct(D + "16:00:10")) == []
    assert run.trade(T(ct(D + "17:00:01"), 6900, 1, 1)) == []


# ---- 10: a feed whose clock is off, a line that stalls ------------------------------------------------------------------------

def skewed(rate: float, skew: int, stall: int = 0, n: int = 60, mins: int = 240) -> dict:
    """1-minute delta alerts on trades that reach the server `skew` ms after their stamp, those around each minute's end held
    until `stall` ms after it; the clock by the feed's time (flow_alerts.feed_now)."""
    t0, P = ct("2026-12-16T09:00"), 60_000
    tr = [t for t in stream(7, int(rate * 60 * mins * 1.6), t0, rate=rate) if t.ts < t0 + mins * P]
    truth = {}
    for t in tr:
        truth[t.ts // P * P] = truth.get(t.ts // P * P, 0) + t.side * t.size
    end = tr[-1].ts // P * P
    want = {b for b, d in truth.items() if abs(d) >= n and b < end}
    run = Delta({"spec": "1m", "unit": "contracts", "op": "either", "n": n, "min_vol": 0, "on": "close"}, ES)
    got, now, heard, twice = {}, tr[0].ts + skew, None, 0
    for t in tr:
        a = t.ts + skew
        if stall and (P - t.ts % P <= 1000 or t.ts % P < stall):
            a = (t.ts + 1000) // P * P + skew + stall
        while now + 500 <= a:
            now += 500
            for h in run.clock(min(heard[0] + now - heard[1], now)) if heard else ():
                twice += h["t"] in got
                got[h["t"]] = h["val"]
        heard = (t.ts, max(a, now))
        for h in run.trade(t):
            twice += h["t"] in got
            got[h["t"]] = h["val"]
    got = {b: v for b, v in got.items() if b < end}
    return {"wanted": len(want), "wrong": sum(got[b] != truth[b] for b in got), "missed": len(want - set(got)),
            "false": len(set(got) - want), "twice": twice}


@pytest.mark.parametrize("rate, skew, stall, n", [(4, 0, 0, 60), (4, 2500, 0, 60), (4, 4000, 0, 60), (4, 9000, 0, 60),
                                                  (4, 0, 3000, 60), (0.2, 4000, 0, 10)])
def test_a_feed_behind_and_a_short_stall_change_nothing(rate, skew, stall, n):
    got = skewed(rate, skew, stall, n)
    assert got.pop("wanted") > 100
    assert got == {"wrong": 0, "missed": 0, "false": 0, "twice": 0}


def test_a_long_stall_misses_none_and_tells_none_twice():
    got = skewed(4, 0, 6000)
    assert got["missed"] == 0 and got["twice"] == 0


# ---- 11: a session's restart, a contract roll ---------------------------------------------------------------------------------

def test_a_sessions_restart_crosses_nothing():
    run = Cvd({"spec": "5m", "on": "close", "direction": "cross", "against": {"value": 500}}, ES)
    got = fed(run, [T(ct(D + "15:50"), 6900, 900, 1), T(ct(D + "15:56"), 6900, 1, 1), T(ct(D + "17:01"), 6900, 10, 1),
                    T(ct(D + "17:06"), 6900, 10, 1), T(ct(D + "17:11"), 6900, 10, 1)])
    assert [hm(h["at"]) for h in got] == ["15:55:00"]


def zone_then(at: str, k: int, **more) -> tuple[Return, list[dict]]:
    """The 09:00 buy zone (P0 + 1 to P0 + 3), price 20 ticks above it, then one trade at P0 + k."""
    run = Return({"spec": "5m", **RULES, "extend": "through", "rearm_ticks": 8, **more}, ES)
    fed(run, [*SIX[:10], T(ct(D + "09:06"), (P0 + 23) * .25, 1, 1), T(ct(D + "15:59"), (P0 + 23) * .25, 1, 1)])
    return run, run.trade(T(ct(at), (P0 + k) * .25, 1, 1))


def test_a_zone_at_a_sessions_open():
    run, got = zone_then(D + "17:00:01", 0)
    assert got == [] and run.zones == []                    # jumped over between two sessions: over, not a return
    run, got = zone_then(D + "17:00:01", 2)
    assert len(got) == 1 and not got[0]["through"]          # opened inside: price is back in it
    run, got = zone_then(D + "17:00:01", 20)
    assert got == [] and len(run.zones) == 1
    run.trade(T(ct("2026-12-16T17:00:01"), (P0 + 20) * .25, 1, 1))
    assert run.zones == []                                  # two sessions on: gone


def test_a_contract_roll():
    """The bar it falls in is silent, zones of before it are gone, a divergence waits for the next session."""
    d = Delta({"spec": "5m", "unit": "contracts", "n": 5, "op": "either", "min_vol": 0, "on": "close"}, ES)
    d.trade(T(ct(D + "10:01"), 6900, 9, 1))
    d.rolled(ct(D + "10:02"))
    assert d.trade(T(ct(D + "10:05:01"), 6950, 9, 1)) == []
    assert len(d.trade(T(ct(D + "10:10:01"), 6950, 9, 1))) == 1
    z, _ = zone_then(D + "15:59:30", 23)
    z.rolled(ct(D + "15:59:40"))
    assert z.zones == [] and z.trade(T(ct(D + "15:59:50"), (P0 + 2) * .25, 1, 1)) == []

    def div(roll):
        run = Div({"spec": "5m", "side": "high", "back": 1}, ES)
        fed(run, [T(ct(D + "09:01"), 6900, 9, 1), T(ct(D + "09:06"), 6899, 9, -1), T(ct(D + "09:11"), 6901, 1, 1)])
        if roll:
            run.rolled(ct(roll))
        return len(run.trade(T(ct(D + "09:15:01"), 6901, 1, 1)))
    assert (div(None), div(D + "09:12"), div("2026-12-14T16:30")) == (1, 0, 1)
