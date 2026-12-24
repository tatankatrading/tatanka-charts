"""The standard indicators added in Dec 2026 (KAMA, MA cross, Squeeze, Choppiness, BandWidth, Aroon,
Chaikin Money Flow, Accumulation/Distribution, Delta, ADR, Swings, ZigZag, and Pivots' Fibonacci, Woodie and DeMark
formulas): each worked out by hand on a few bars, the chart's formulas (web/ta.js, in node) and the server's (ta.py) alike;
turns final only once the bars after them have closed; ADR on a day the chart's bars start inside of; and alerts on the
lines that move in steps. That the two sides agree on long walks with every setting is test_ta.py's."""
import asyncio
import json
import random
import shutil
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from chartsrv import ind_alerts as ia
from chartsrv import market as market_mod
from chartsrv import sessions, ta
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.sessions import CT
from ind_harness import node, part
from test_ind_alerts import _alert
from test_ind_channel_web import run as dialog
from test_ind_htf import ROOT, build, holidays, minutes, ms
from test_ind_htf import run as page
from test_ind_htf_free import EXCH, FREE, FREE_PARTS, NY, ms_ny, regroup, stock_minutes
from test_review_fixes import build_market
from test_ta import js_values

TA = (Path(__file__).resolve().parents[2] / "web" / "ta.js").read_text()
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def rows(*r, t0=0, step=60_000):
    return [{"t": t0 + i * step, "o": x[0], "h": x[1], "l": x[2], "c": x[3], "v": x[4] if len(x) > 4 else 100} for i, x in enumerate(r)]


def day(d, h):
    return int(datetime(2026, 10, d, h, tzinfo=CT).timestamp() * 1000)


A = rows((100, 102, 99, 101, 100), (101, 104, 100, 103, 200), (103, 105, 102, 102, 150), (102, 103, 98, 99, 300), (99, 101, 97, 100, 250),
         (100, 106, 100, 105, 400))
D = rows((100, 105, 95, 104), (106, 116, 104, 108), (108, 110, 98, 100), (99, 109, 93, 107), (110, 118, 106, 112))   # each a day
Z = rows((100, 101, 99, 100), (100, 103, 100, 103), (103, 106, 102, 105), (105, 106, 103, 104), (104, 104, 101, 102), (102, 103, 100, 101),
         (101, 102, 100, 102), (102, 105, 101, 104), (104, 108, 104, 107), (107, 107, 105, 106), (106, 106, 103, 103), (103, 104, 102, 103))
P = [{"t": day(20, 9), "o": 12, "h": 20, "l": 10, "c": 15, "v": 1}, {"t": day(21, 9), "o": 16, "h": 17, "l": 14, "c": 15, "v": 1}]
N = None
# indicator, bars, settings, the last bars' values (its lines)
CASES = [
    ("kama", A, {"len": 3}, [[102], [101.788954], [101.464597], [101.713307]]),
    ("macross", A, {"fast": 2, "slow": 4, "ma": {"type": "sma"}}, [[102.5, 102], [100.5, 101.25], [99.5, 101], [102.5, 101.5]]),
    ("squeeze", A, {"len": 4}, [[0.375, N], [-1.5875, 1], [-1.9, 1], [1.8125, 1]]),
    ("chop", A, {"len": 4}, [[N], [54.976784], [50], [50]]),
    ("bbw", A, {"len": 4, "dev": 2}, [[3.201947, N, N], [5.843042, 5.843042, 5.843042], [6.261936, 6.261936, 5.843042], [9.029706, 9.029706, 5.843042]]),
    ("aroon", A, {"len": 4}, [[100, 0], [66.666667, 100], [50, 100], [100, 75]]),
    ("cmf", A, {"len": 4}, [[-0.037037], [-0.262222], [-0.116667], [0.056061]]),
    ("adl", A, {}, [[-16.666667], [-196.666667], [-71.666667], [195]]),
    ("adr", D, {"len": 3}, [[116, 96, 111, 101, 10, 120], [119, 97, 113.5, 102.5, 11, 109.090909],
                            [110.333333, 87.666667, 104.666667, 93.333333, 11.333333, 141.176471], [123.333333, 96.666667, 116.666667, 103.333333, 13.333333, 90]]),
    ("adr", D, {"len": 3, "ma": {"from": "close"}}, [[120.333333, 93.666667, 113.666667, 100.333333, 13.333333, 90]]),
    ("adr", D, {"len": 3, "ma": {"from": "range"}}, [[119.333333, 104.666667, N, N, 13.333333, 90]]),
    ("swing", Z, {"len": 2}, [[N, N], [106, N], [106, N], [106, N], [106, 100], [106, 100], [106, 100], [108, 100], [108, 100]]),
    ("zigzag", Z, {"size": 4, "ma": {"by": "points"}}, [[N, 99], [106, 99], [106, 99], [106, 99], [106, 100], [106, 100], [106, 100], [108, 100], [108, 100]]),
    ("zigzag", Z, {"size": 1.5, "atrLen": 3}, [[106, 100], [106, 100], [106, 100], [106, 100], [108, 100]]),
    ("pivots", P, {"range": "Daily", "ma": {"kind": "fib"}}, [[15, 18.82, 21.18, 25, 11.18, 8.82, 5]]),
    ("pivots", P, {"range": "Daily", "ma": {"kind": "woodie"}}, [[15.5, 21, 25.5, 31, 11, 5.5, 1]]),
    ("pivots", P, {"range": "Daily", "ma": {"kind": "demark"}}, [[16.25, 22.5, N, N, 12.5, N, N]]),
]


def _near(a, b):
    return len(a) == len(b) and all((x is None and y is None) or (x is not None and y is not None and abs(x - y) < 1e-6) for x, y in zip(a, b))


@needs_node
def test_each_by_hand_on_both_sides(tmp_path):
    for kind, bars, p, want in CASES:
        r = ta.runner(kind, {**{k: dv for k, dv, *_ in ta.IND[kind]["params"]}, **p})
        py = [r.step(SimpleNamespace(**b)) for b in bars]
        js = [v[:len(ta.IND[kind]["lines"])] for v in js_values(tmp_path, bars, [{"type": kind, **p}])[0]]
        for got in (py, js):
            assert all(_near(a, b) for a, b in zip(got[-len(want):], want)), (kind, p, got[-len(want):])


@needs_node
def test_a_turn_is_final_once_its_bars_have_closed_and_never_before():
    """Swings and ZigZag on random walks, against the rule written another way: a swing appears as its last bar closes, on
    the bar it is about, never from the forming bar; ZigZag's turns alternate, each the extreme of its leg, final on the
    first closed bar that came back the reversal size."""
    out = node(TA + r"""
let r = 9; const rnd = () => { r = (r * 16807) % 2147483647; return r / 2147483647; }, max = (a) => Math.max(...a), min = (a) => Math.min(...a);
let checked = 0; const bad = [];
for (let s = 0; s < 12; s++) {
  const B = []; let p = 7000;
  for (let i = 0; i < 900; i++) { const o = p + (rnd() < 0.2 ? (rnd() < 0.5 ? -0.5 : 0.5) : 0), c = Math.round((o + (rnd() - 0.5) * 8) * 4) / 4;
    B.push({ t: i, o, h: Math.max(o, c) + Math.round(rnd() * 8) / 4, l: Math.min(o, c) - Math.round(rnd() * 8) / 4, c, v: 1 }); p = c; }
  for (const n of [1, 2, 5, 10]) {
    const run = indRunner(indClean({ type: 'swing', len: n })); let k = 0;
    B.forEach((b, i) => {
      run.step(b, false);
      if (run.turns.length !== k) bad.push(['forming', s, n, i]);
      run.step(b, true);
      const c = i - n, got = run.turns.slice(k); k = run.turns.length;
      const hi = c >= n && max(B.slice(c - n, c).map((x) => x.h)) < B[c].h && max(B.slice(c + 1, i + 1).map((x) => x.h)) <= B[c].h;
      const lo = c >= n && min(B.slice(c - n, c).map((x) => x.l)) > B[c].l && min(B.slice(c + 1, i + 1).map((x) => x.l)) >= B[c].l;
      if (got.filter((t) => t.side === 1).length !== +hi || got.filter((t) => t.side === -1).length !== +lo || got.some((t) => t.t !== c)) bad.push(['swing', s, n, i]);
      checked++;
    });
  }
  for (const [by, size] of [['points', 8], ['points', 20], ['percent', 0.3], ['atr', 3]]) {
    const run = indRunner(indClean({ type: 'zigzag', size, ma: { by } })), at = [];
    B.forEach((b, i) => { const k = run.turns.length; run.step(b, false); if (run.turns.length !== k) bad.push(['forming', s, by, i]); run.step(b, true); if (run.turns.length > k) at.push(i); });
    run.turns.forEach((t, k) => {
      const q = run.turns[k + 1];
      if (q) { const leg = B.slice(t.t + 1, q.t + 1); if (q.side === t.side || q.p !== (q.side === 1 ? max(leg.map((x) => x.h)) : min(leg.map((x) => x.l)))) bad.push(['leg', s, by, k]); }
      if (by === 'atr') return;
      const need = by === 'points' ? size : t.p * size / 100, back = B.slice(t.t + 1, at[k] + 1).map((x) => (t.side === 1 ? t.p - x.l : x.h - t.p));
      if (back.at(-1) < need || back.slice(0, -1).some((x) => x >= need)) bad.push(['size', s, by, k]);
      checked++;
    });
  }
}
console.log(JSON.stringify({ bad: bad.slice(0, 5), checked }));""")
    assert out["bad"] == [] and out["checked"] > 40_000


@needs_node
def test_delta_is_blank_where_no_side_is_known():
    """A backfilled minute has volume and no buys and sells (models.py: nd): no value, not a balanced 0; a bar with some of
    its trades known has theirs. On a higher timeframe the same, of the bars in it. A free-data chart has none."""
    out = node(TA + r"""
const d = (o) => indRunner(indClean({ type: 'delta' })).step({ t: 0, o: 1, h: 1, l: 1, c: 1, v: 5, ...o })[0], M = 60e3;
const bars = [[1, 0], [1, 0], [0, -7], [0, 7], [1, 0], [0, 3]].map(([nd, x], i) => ({ t: i * M, o: 1, h: 1, l: 1, c: 1, v: 5, d: x, ...(nd ? { nd } : {}) }));
const e = new IndHtf(() => indRunner(indClean({ type: 'delta' })), false), h = [0, 3].map((k) => ({ t: k * M, o: 1, h: 1, l: 1, c: 1, v: 15, d: k ? 10 : -7 }));
console.log(JSON.stringify({ one: [{ nd: 1, d: 0 }, { d: 0 }, { d: -40 }, { nd: 1, d: 9 }, {}].map(d), htf: bars.map((b, i) => e.at(b, b.t + M, h, [3 * M, 6 * M], i < 5)[0]) }));""")
    assert out == {"one": [N, 0, -40, 9, N], "htf": [N, N, -7, 7, 7, 10]}


@needs_node
def test_bars_that_do_not_move_make_no_turn_and_no_range(tmp_path):
    """A FRED chart's bars have one price each, a quiet seconds chart's many of them: a reversal size of 0 turns nothing, in
    average true ranges nothing starts before the ATR has its bars, and ADR has no lines (its legend says why). Prices in
    0.01 steps: exactly the size counts, however 70.30 - 70.20 rounds."""
    flat, step = [rows(*[(v, v, v, v, 0) for v in x]) for x in ([5.25] * 100, [5.25] * 60 + [5.5] * 30 + [5.0] * 30)]
    zz = [{"type": "zigzag"}, {"type": "zigzag", "size": 5, "ma": {"by": "percent"}}, {"type": "zigzag", "size": 0.25, "ma": {"by": "points"}}]
    # 5.25 to 5.5 is under 5 percent, 5.5 to 5 over it; both are 0.25 points or more
    for bars, want in ((flat, [[N, N]] * 3), (step, [[5.5, N], [5.5, N], [5.5, 5.25]])):
        for c, js, last in zip(zz, js_values(tmp_path, bars, zz), want):
            r = ta.runner("zigzag", {"size": 3, **{k: v for k, v in c.items() if k != "type"}})
            py = [r.step(SimpleNamespace(**b)) for b in bars]
            assert py == [v[:2] for v in js] and py[-1] == last, c
    zero = rows(*[(0, 0, 0, 0, 0)] * 50)
    assert js_values(tmp_path, zero, [zz[1]])[0][-1][:2] == [N, N]
    r = ta.runner("adr", {"len": 14})
    assert [r.step(SimpleNamespace(**b)) for b in flat][-1] == [N, N, N, N, 0, N] == js_values(tmp_path, flat, [{"type": "adr"}])[0][-1][:6]
    out = node(TA + r"""
const D = 864e5, up = [], turns = (bars, c) => { const r = indRunner(indClean({ type: 'zigzag', ...c })); bars.forEach((b) => r.step(b)); return r.turns.length; };
let bad = 0;
for (let k = 0; k < 2000; k++) for (const [size, dec] of [[0.1, 2], [0.2, 2], [0.5, 1]]) {   // up from p, then back by exactly the size, on CL's and GC's prices
  const p = Number((70 + k / 100).toFixed(dec)), top = Number((p + 1).toFixed(dec)), back = Number((top - size).toFixed(dec)), short = Number((back + 10 ** -dec).toFixed(dec));
  const bars = (lo) => [[p, p], [top, p], [lo, lo]].map(([h, l], t) => ({ t, o: h, h, l, c: l, v: 1 })), c = { size, ma: { by: 'points' } };
  if (turns(bars(back), c) !== 2 || turns(bars(short), c) !== 1) bad++;
}
// quiet seconds: most bars of one price
let r = 5, early = 0; const rnd = () => { r = (r * 16807) % 2147483647; return r / 2147483647; };
for (let s = 0; s < 200; s++) {
  let p = 7000; const bars = [];
  for (let t = 0; t < 14; t++) { const q = rnd() < 0.8 ? p : p + (rnd() < 0.5 ? -0.25 : 0.25); bars.push({ t, o: p, h: Math.max(p, q), l: Math.min(p, q), c: q, v: 1 }); p = q; }
  early += turns(bars, {});
}
console.log(JSON.stringify({ bad, early, why: IND_DEFS.adr.why([null, null, null, null, 0, null, 14]) }));""")
    assert out == {"bad": 0, "early": 0, "why": "Its bars have one price each: no range to average"}


@needs_node
def test_adr_on_a_day_the_charts_bars_start_inside_of():
    """A seconds or tick chart's bars can start hours into the day: the lines still stand on the day's open (it is in the
    day's own bar), how much is used shows only on the forming bar, from the day's high and low as of now; in bar replay
    not at all, as that bar holds the whole day."""
    out = node(TA + r"""
const D = 864e5, d = (k, o, h, l, c) => ({ t: k * D, o, h, l, c, v: 1 }), H = 36e5;
const h = [d(0, 100, 105, 95, 100), d(1, 100, 110, 90, 100), d(2, 100, 115, 85, 100), d(3, 100, 112, 95, 104)], hEnd = h.map((b) => b.t + D);
const bars = [[6, 104, 106, 103, 105], [12, 105, 108, 104, 107], [18, 107, 107, 104, 104]].map(([k, o, hi, l, c]) => ({ t: 3 * D + k * H, o, h: hi, l, c, v: 1 }));
const go = (from, part) => { const c = indClean({ type: 'adr', ma: { from } }), e = new IndHtf(() => indRunner(c), false); e.part = part;
  return bars.map((b, i) => e.at(b, b.t + 6 * H, h, hEnd, i < 2, 3 * D + 20 * H)); };
const c = indClean({ type: 'adr', tf: '5m', wait: true });
console.log(JSON.stringify({ live: go('open', 'live').map((v) => v.slice(0, 6)), days: go('open', 'live')[0][6], replay: go('open', 'open').map((v) => v.slice(0, 6)), range: go('range', 'live').map((v) => v.slice(0, 6)), tf: [c.tf, c.wait], title: indTitle(c),
  week: indTitle(indClean({ type: 'adr', tf: '1W' })), below: indTfOf(c, '1W', 'time').why }));""")
    lines = [120, 80, 110, 90, 20]   # the open 100 and the mean of 10, 20 and 30
    assert out["live"] == [[*lines, None], [*lines, None], [*lines, 85]]   # 112 - 95 of 20
    assert out["replay"] == [[*lines, None]] * 3 and out["days"] == 3   # (of 14: the legend says so)
    assert out["range"][1][:2] == [None, None] and out["range"][2] == [115, 92, None, None, 20, 85]
    assert out["tf"] == ["1D", False] and out["title"] == "ADR 14 · 1D" and out["week"] == "ADR 14 · 1W"
    assert out["below"] == "1D is below this chart's 1W: pick 1W or higher"


# ---- the chart's side of it, over bars as the server builds them (test_ind_htf.py's harness) -----------------------------

def thanksgiving():
    """CME's holidays, and ES's minutes from Nov 17 to Dec 2, 2026: Thursday the 26th's halt at 12:00 CT counts toward
    Friday, whose 1D bar is stamped at Thursday's 17:00 and opened on Wednesday's."""
    sessions.set_calendar(load_holidays(ROOT / "config", today=date(2026, 11, 20)))
    return minutes(ms(2026, 11, 16, 17), ms(2026, 12, 2, 16))


def _day_open(mins, day):
    """A trade date's first bar, a halted session's counted toward the next one."""
    return next(m for m in mins if sessions.fold_trade_date(sessions.to_ct(m.t + 7 * 3_600_000).date(), "equity") == day)


@needs_node
def test_adr_on_a_chart_that_starts_inside_a_halted_holiday_session(tmp_path):
    """The day after Thanksgiving opened on Wednesday evening, a day before its 1D bar's stamp: a chart whose bars start on
    Thursday morning has the day's own open and, live, its own high and low, as one that goes back a week; how much is used
    is blank where that day's start is not known (in replay). One that starts at the day's open is whole."""
    mins = thanksgiving()
    at = ms(2026, 11, 27, 10)
    upto = [m for m in mins if m.t < at]
    ones, days, week = build("1m", upto), build("1D", upto), build("5m", upto)
    first, op = ms(2026, 11, 26, 1, 29), _day_open(upto, date(2026, 11, 27))
    assert op.t == ms(2026, 11, 25, 17) and days[-1]["t"] == ms(2026, 11, 26, 17) and days[-1]["o"] == op.o
    starts = {"week": (week, "5m"), "inside": ([b for b in ones if b["t"] >= first], "1m"), "whole": ([b for b in ones if b["t"] >= op.t], "1m"),
              "after": ([b for b in ones if b["t"] >= ms(2026, 11, 26, 18)], "1m")}
    jobs = [{"name": f"{k} {how}", "spec": spec, "bars": bars, "htf": {"1D": days}, **({"at": at} if how == "replay" else {"now": at - 1000})}
            for k, (bars, spec) in starts.items() for how in ("replay", "live")]
    out = page("const out = {}; for (const j of D.jobs) { load(j); const v = draw({ type: 'adr' }).vals; out[j.name] = [v[0], v.at(-2), v.at(-1)].map((x) => x.slice(0, 6)); }"
               "console.log(JSON.stringify(out));", {"holidays": holidays(), "jobs": jobs}, tmp_path)
    adr = sum(b["h"] - b["l"] for b in days[:-1]) / (len(days) - 1)
    lines = [op.o + adr, op.o - adr, op.o + adr / 2, op.o - adr / 2, adr]
    used = 100 * (days[-1]["h"] - days[-1]["l"]) / adr
    for name, v in out.items():
        assert _near(v[-1][:5], lines) and (name.startswith("week") or _near(v[0][:5], lines)), (name, v)
        cut = name.split()[0] in ("inside", "after")
        assert v[1][5] is None if cut else v[1][5] > 0, name
        assert v[2][5] is None if cut and "replay" in name else abs(v[2][5] - used) < 1e-6, name


@needs_node
def test_adr_is_the_same_on_every_kind_of_bar_over_a_weekend_gap(tmp_path):
    """Tick, volume, range and Renko bars restart with each session: Friday's last one is over at Friday's close, so
    Sunday's 40-point gap up is the new day's open on them too (its bar ran on to Sunday's open, and gave the day its own)."""
    thanksgiving()
    rnd, p, ticks = random.Random(5), 7000.0, []
    for a, b, gap in [(ms(2026, 12, 2, 17), ms(2026, 12, 3, 16), 0), (ms(2026, 12, 3, 17), ms(2026, 12, 4, 16), 0), (ms(2026, 12, 6, 17), ms(2026, 12, 7, 10), 40)]:
        p, t = p + gap, a + 50
        while t < b:
            p += rnd.choice((-1, 0, 0, 1)) * 0.25
            ticks.append(Tick("ES", t, p, rnd.randint(1, 9), 1))
            t += rnd.randint(4_000, 30_000)
    sunday = next(k.price for k in ticks if k.ts >= ms(2026, 12, 6, 17))
    days = build("1D", ticks)
    jobs = [{"spec": s, "kind": "time" if s == "5m" else "other", "bars": build(s, ticks), "htf": {"1D": days}, "now": ms(2026, 12, 7, 10)} for s in ("5m", "8r", "6k", "100t", "500v")]
    out = page("console.log(JSON.stringify(D.jobs.map((j) => { load(j); const x = draw({ type: 'adr' }), from = S.bars.findIndex((b) => b.t >= D.sunday);"
               "return [j.spec, x.vals.slice(from).map((v) => v.slice(0, 5)), x.vals.at(-1).slice(0, 6), draw({ type: 'ema', len: 1, tf: '1D', wait: false }).vals[from - 1]]; })));",
               {"holidays": holidays(), "jobs": jobs, "sunday": ms(2026, 12, 6, 17)}, tmp_path)
    adr = sum(b["h"] - b["l"] for b in days[:-1]) / 2
    friday = days[-2]["c"]
    assert abs(sunday - friday) >= 35
    for spec, vals, last, before in out:
        assert len(vals) > 20 and all(_near(v, [sunday + adr, sunday - adr, sunday + adr / 2, sunday - adr / 2, adr]) for v in vals), (spec, vals[0], sunday)
        assert abs(last[5] - 100 * (days[-1]["h"] - days[-1]["l"]) / adr) < 1e-6, spec
        assert before == [friday], spec   # Friday's last bar shows Friday


@needs_node
def test_delta_on_a_higher_timeframe_is_blank_where_no_side_is_known(tmp_path):
    """The server's bars of that timeframe carry the mark (nd) the page's copy of them keeps: no 0 over hours stored without
    buys and sells, with Wait for timeframe closes on or off."""
    mins = thanksgiving()[:1380]
    known = mins[700].t // 3_600_000 * 3_600_000
    mins = [Bar(t=m.t, o=m.o, h=m.h, l=m.l, c=m.c, v=m.v) if m.t < known else m for m in mins]
    out = page("load({ spec: '5m', bars: D.bars, now: D.now }); S.htf['1h'] = { key: '', id: 5e6 + 1, ws: null, ends: [], rev: 0 };"
               "htfHistory({ id: 5e6 + 1, bars: D.hours });"
               "console.log(JSON.stringify([true, false].map((wait) => { const x = draw({ type: 'delta', tf: '1h', wait }); return x.vals.map((v) => v[0] ?? null); })));process.exit(0);",
               {"holidays": holidays(), "bars": build("5m", mins), "hours": build("1h", mins), "now": mins[-1].t + 60_000}, tmp_path, extra=["htfHistory", "htfRedraw"])
    ts, hours = [b["t"] for b in build("5m", mins)], build("1h", mins)
    assert [h.get("nd") for h in hours].count(1) >= 10
    for wait, vals in zip((True, False), out):
        first = known + 3_600_000 - 300_000 if wait else known   # an hour known shows as it closes, or as it forms
        assert [t for t, v in zip(ts, vals) if v is not None] == [t for t in ts if t >= first], wait
        assert vals[-1] == hours[-1 if not wait else -2 if hours[-1]["t"] + 3_600_000 > mins[-1].t + 60_000 else -1]["d"]


@needs_node
def test_a_turn_is_marked_on_the_bar_that_made_it_when_bars_open_in_one_millisecond(tmp_path):
    """A sweep's prints, a tick apart in one ms, make several range and Renko bars that open together: a turn is on the one
    of them with its price, as the bars themselves say, not on the first."""
    thanksgiving()
    rnd, p, t, ticks = random.Random(4), 25000.0, ms(2026, 12, 2, 17), []
    while len(ticks) < 9000:
        t += rnd.randint(20, 900)
        sweep = rnd.random() < 0.02
        d = rnd.choice((-1, 1))
        for _ in range(rnd.randint(12, 40) if sweep else 1):
            p += 0.25 * (d if sweep else rnd.choice((-2, -1, -1, 0, 0, 0, 1, 1, 2)))
            ticks.append(Tick("ES", t, p, rnd.randint(1, 5), d))
    jobs = [{"spec": s, "kind": "other", "bars": build(s, ticks), "now": t + 1000, "htf": {"1m": build("1m", ticks)}} for s in ("4k", "6r")]
    out = page(r"""
const go = (c) => { const ind = draw(c); S.inds = [ind]; S.indCfg = [ind.c]; const st = indTurnsState(ind); return [st.turns.map((t) => [t.i, t.side, t.p]), st.last && [st.last.i, st.last.side, st.last.p], (ind.htf ? ind.htf.eng.run : ind.run).turns.length]; };
console.log(JSON.stringify(D.jobs.map((j) => { load(j); return [{ type: 'swing', len: 2 }, { type: 'zigzag' }, { type: 'swing', len: 2, tf: '1m' }, { type: 'zigzag', size: 1, tf: '1m' }].map(go); })));""",
               {"holidays": holidays(), "jobs": jobs}, tmp_path)
    shared = 0
    for job, (*own, hi1, hi2) in zip(jobs, out):
        bars = job["bars"]
        ties = {b["t"] for b, c in zip(bars, bars[1:]) if b["t"] == c["t"]}
        for turns, last, n in own:
            assert len(turns) == n > 20 and [i for i, *_ in turns] == sorted(i for i, *_ in turns)
            for i, side, price in [*turns, *([last] if last else [])]:
                assert bars[i]["h" if side == 1 else "l"] == price, (job["spec"], i, side, price)
                shared += bars[i]["t"] in ties
        swings = [(i - 2, side) for i in range(4, len(bars) - 1) for side, k, s in ((1, "h", 1), (-1, "l", -1))
                  if s * bars[i - 2][k] > max(s * b[k] for b in bars[i - 4:i - 2]) and s * bars[i - 2][k] >= max(s * b[k] for b in bars[i - 1:i + 1])]
        assert sorted(swings) == sorted((i, side) for i, side, _ in own[0][0])   # by the rule, by place
        for turns, last, n in (hi1, hi2):   # a minute's turn on a range bar: every one is somewhere on the chart
            assert len(turns) == n > 5 and (job["spec"] == "4k" or all(bars[i]["h"] >= q if side == 1 else bars[i]["l"] <= q for i, side, q in turns))
    assert shared > 20


@needs_node
def test_a_turn_made_in_a_halted_holiday_session_is_drawn(tmp_path):
    """Thanksgiving morning's high is in Friday's 1D bar, stamped that evening: its mark is on Thursday 09:00, and ZigZag's
    legs go through it. A turn that is on no bar of the chart ends the line: no leg is drawn from an older turn past it."""
    mins = thanksgiving()
    spike = ms(2026, 11, 26, 9)
    mins = [Bar(t=m.t, o=m.o, h=m.h + 200, l=m.l, c=m.c, v=m.v) if m.t == spike else m for m in mins]
    out = page(r"""
load(D.job);
const res = {};
for (const [k, c] of [['swing', { type: 'swing', len: 1, tf: '1D' }], ['zigzag', { type: 'zigzag', size: 100, ma: { by: 'points' }, tf: '1D' }]]) {
  const ind = draw(c); S.inds = [ind]; S.indCfg = [ind.c];
  const st = indTurnsState(ind); res[k] = { turns: st.turns.map((t) => [S.bars[t.i].t, t.side, t.p]), all: ind.htf.eng.run.turns.length, last: !!st.last };
}
// the legs drawn, as lines of points, with one turn taken off the chart
const ind = draw({ type: 'zigzag', size: 1 }); S.htf = {}; S.inds = [ind]; S.indCfg = [ind.c];
const st = indTurnsState(ind), lines = [], ctx = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === 'moveTo' ? (x) => lines.push([x]) : k === 'lineTo' ? (x) => lines.at(-1).push(x) : k === 'measureText' ? () => ({ width: 9 }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
const pick = st.turns.filter((t, i) => i !== 5), p = new IndTurnsPrimitive(() => ({ ...st, up: null, dn: null, turns: pick })), at = (t) => t.i * 6;
chart.timeScale = () => ({ getVisibleLogicalRange: () => ({ from: 0, to: 1e6 }), options: () => ({ barSpacing: 6 }), logicalToCoordinate: (i) => i * 6 });
p.attached({ series: made[0], requestUpdate() {} });
p.draw(ctx, { width: 1e6, height: 900 });
res.lines = lines.slice(0, 2); res.want = [pick.slice(0, 5).map(at), pick.slice(5).map(at)];
console.log(JSON.stringify(res));""", {"holidays": holidays(), "job": {"spec": "1h", "bars": build("1h", mins), "htf": {"1D": build("1D", mins)}, "now": mins[-1].t + 60_000}}, tmp_path)
    for k in ("swing", "zigzag"):
        assert out[k]["turns"] == sorted(out[k]["turns"], key=lambda x: x[0])   # (a day can be both a swing high and a low)
        assert len(out[k]["turns"]) == out[k]["all"] > 1 and [t for t, side, p in out[k]["turns"] if side == 1 and p == max(m.h for m in mins)] == [spike], out[k]
    assert out["lines"] == out["want"]


@needs_node
def test_adr_is_whole_from_the_first_trade_on_bars_made_of_trades(tmp_path):
    """A tick, volume, range or Renko chart whose bars start with a session's first trade, a moment after the day's stamp,
    knows that day from its start (its first session was blank): how much is used and the low and high so far are there from
    its first bar on, in regular hours and over a halted holiday too. One that starts later in the day is still blank there."""
    thanksgiving()
    rnd, p, ticks = random.Random(5), 7000.0, []
    for a, b in [(ms(2026, 11, 23, 17), ms(2026, 11, 24, 16)), (ms(2026, 11, 24, 17), ms(2026, 11, 25, 16)), (ms(2026, 11, 25, 17), ms(2026, 11, 27, 12, 15)), (ms(2026, 11, 29, 17), ms(2026, 11, 30, 10))]:
        t = a + 824
        while t < b:
            if sessions.is_open(t, "equity"):
                p += rnd.choice((-1, 0, 0, 1)) * 0.25
                ticks.append(Tick("ES", t, p, rnd.randint(1, 9), 1))
            t += rnd.randint(4_000, 30_000)
    now, jobs = ms(2026, 11, 30, 10), []
    for name, a, rth in [("eth", ms(2026, 11, 24, 17), False), ("holiday", ms(2026, 11, 25, 17), False), ("rth", ms(2026, 11, 25, 8, 30), True), ("late", ms(2026, 11, 24, 18), False),
                         ("within its first minute", ms(2026, 11, 24, 17, 0) + 30_000, False)]:
        own = [k for k in ticks if k.ts >= a]
        for spec in ("100t", "500v", "8r", "6k"):
            jobs.append({"name": f"{name} {spec}", "spec": spec, "kind": "other", "rth": rth, "bars": build(spec, own, rth), "htf": {"1D": build("1D", ticks, rth)}, "now": now})
    out = page("const out = {}; for (const j of D.jobs) { load(j); out[j.name] = ['open', 'range'].map((from) => draw({ type: 'adr', ma: { from } }).vals.map((v) => v.slice(0, 6))); }"
               "console.log(JSON.stringify(out));", {"holidays": holidays(), "jobs": jobs}, tmp_path)
    for j in jobs:
        bars, (lines, so_far) = j["bars"], out[j["name"]]
        days = j["htf"]["1D"]
        k = next(i for i, d in enumerate(days) if d["o"] == bars[0]["o"] and abs(d["t"] - bars[0]["t"]) <= 86_400_000) if not j["name"].startswith(("late", "within")) else None
        first = [i for i, b in enumerate(bars) if b["t"] < ms(2026, 11, 25, 16)] if k is None or not j["name"].startswith("holiday") else [i for i, b in enumerate(bars) if b["t"] < ms(2026, 11, 27, 12)]
        first = first[:-1]
        assert len(first) > 8, j["name"]
        if k is None:
            assert all(lines[i][5] is None and so_far[i][0] is None for i in first), j["name"]
            continue
        adr = sum(d["h"] - d["l"] for d in days[:k]) / k
        hi = lo = bars[0]["o"]
        for i in first:
            hi, lo = max(hi, bars[i]["h"]), min(lo, bars[i]["l"])
            assert abs(lines[i][5] - 100 * (hi - lo) / adr) < 1e-6 and _near(so_far[i][:2], [lo + adr, hi - adr]), (j["name"], i, lines[i])


# ---- a stock's chart with its pre- and post-market: its days are bars of the regular hours only --------------------------

def _regular(mins):
    """A New York stock's minutes in regular hours: 09:30 to 16:00, to 13:00 on the half day after Thanksgiving."""
    out = []
    for m in mins:
        t = datetime.fromtimestamp(m["t"] / 1000, NY)
        if "09:30" <= t.strftime("%H:%M") < ("13:00" if t.date() == date(2026, 11, 27) else "16:00"):
            out.append(m)
    return out


def _gap(mins, day, add=12.0):
    """The same minutes with results out at 07:00 New York that day: 8 higher in the pre-market, `add` higher from the open on."""
    a, b, out = ms_ny(*day, 7), ms_ny(*day, 9, 30), []
    for m in mins:
        up = 0 if m["t"] < a else 8.0 if m["t"] < b else add
        out.append({**m, **{k: round(m[k] + up, 2) for k in "ohlc"}})
    return out


LIVE_STOCK = r"""
const out = {};
for (const job of D.jobs) {
  const all = job.bars, days = job.htf['1D'], res = out[job.name] = {};
  for (const from of ['open', 'close', 'range']) {
    freeChart(job);
    const c = { type: 'adr', len: 5, ma: { from } }, reload = draw(c).vals.map((v) => v.slice(0, 6)), live = [];
    for (const [n, k, today] of job.steps) {   // the chart as it was a moment before bar n closed: its day's bar as of then
      freeChart({ ...job, bars: all.slice(0, n + 1), htf: { '1D': [...days.slice(0, k), ...(today ? [today] : [])] }, now: all[n].t + specSeconds(job.spec) * 1000 - 1 });
      live.push(draw(c).vals.at(-1).slice(0, 6));
    }
    res[from] = { reload: job.steps.map(([n]) => reload[n]), live };
  }
}
console.log(JSON.stringify(out));
"""


@needs_node
def test_adr_on_a_stocks_chart_with_the_pre_market_is_the_regular_hours_live_and_after_a_reload(tmp_path):
    """A stock's day is its regular hours. On a chart with the pre- and post-market its lines from the open start as it opens at
    09:30 New York, never sooner: after a reload the pre-market bars had the open still to come, 12 points away. How much is
    used and the low and high so far count the bars from the open to the close only (13:00 on a half day): all hours against an
    average of regular ones read 132% on a usual day. Live and after a reload each bar is alike, and from the previous close
    the lines are there all day. An hourly chart's 09:00 bar holds the open but the pre-market's high and low too: those of
    the day so far show on the forming bar only, from the day's own bar."""
    sessions.set_calendar(load_holidays(ROOT / "config", today=date(2026, 11, 20)))
    jobs, want = [], {}
    for name, day, spec in [("5m", (2026, 11, 24), "5m"), ("1h", (2026, 11, 24), "1h"), ("half", (2026, 11, 27), "5m")]:
        mins = _gap(stock_minutes(date(2026, 11, 9), date(*day), eth=True), day)
        bars, days, sofar, steps = regroup(mins, spec, False), regroup(_regular(mins), "1D", False), [], []
        length = 3_600_000 if spec == "1h" else 300_000
        for n, b in enumerate(bars):
            if b["t"] < ms_ny(*day, 4):
                continue
            seen = [m for m in _regular(mins) if m["t"] < b["t"] + length]
            today = regroup(seen, "1D", False)[-1] if seen[-1]["t"] >= ms_ny(*day, 4) else None
            steps.append([n, len(days) - 1, today])
            sofar.append([x for x in bars[:n + 1] if x["t"] + length > ms_ny(*day, 9, 30) and x["t"] < ms_ny(*day, 13 if name == "half" else 16)])
        jobs.append({"name": name, "bars": bars, "spec": spec, "rth": False, "htf": {"1D": days}, "exchange": EXCH, "now": mins[-1]["t"] + 60_000, "steps": steps})
        adr = sum(d["h"] - d["l"] for d in days[-6:-1]) / 5
        want[name] = (adr, days[-2]["c"], days[-1]["o"], sofar)
    out = page(FREE + LIVE_STOCK, {"holidays": holidays(), "jobs": jobs}, tmp_path, extra=FREE_PARTS)
    for job in jobs:
        adr, close, op, sofar = want[job["name"]]
        got = out[job["name"]]
        assert op > close + 8 and len(sofar) == (16 if job["name"] == "1h" else 156 if job["name"] == "half" else 192)
        for from_ in ("open", "close", "range"):
            r = got[from_]
            for i, day in enumerate(sofar[:-1]):   # (the last one ends with the day: the day's own bar)
                hi, lo = max((x["h"] for x in day), default=None), min((x["l"] for x in day), default=None)
                used = 100 * (hi - lo) / adr if day else None
                at = close if from_ == "close" else op if day else None
                lines = [None] * 4 if from_ == "range" or at is None else [at + adr, at - adr, at + adr / 2, at - adr / 2]
                if job["name"] == "1h":
                    today = job["steps"][i][2]
                    hi, lo, used = (today["h"], today["l"], 100 * (today["h"] - today["l"]) / adr) if today else (None, None, None)
                if from_ == "range" and day:
                    lines = [lo + adr, hi - adr, None, None]
                assert _near(r["live"][i], [*lines, adr, used]), (job["name"], from_, i, r["live"][i], [*lines, adr, used])
                if job["name"] == "1h":   # the 09:00 hour closes with the open known, its regular hours' high and low not
                    used, lines = None, [None] * 4 if from_ == "range" else lines
                assert _near(r["reload"][i], [*lines, adr, used]), (job["name"], from_, i, r["reload"][i], [*lines, adr, used])


@needs_node
def test_a_stock_charts_own_open_is_used_where_it_has_it(tmp_path):
    """The day's bar of a free-data chart can open later than the chart's day (Yahoo's currency days are UTC's, the chart's New
    York's from 17:00): the lines stand on the chart's own open, the day's only where the chart's bars start inside the day.
    In the pre-market the legend says from when the lines are there."""
    out = node(TA + r"""
const D = 864e5, H = 36e5, d = (k, o, h, l, c) => ({ t: k * D, o, h, l, c, v: 1 }), c = indClean({ type: 'adr' });
const h = [d(0, 100, 105, 95, 100), d(1, 100, 110, 90, 100), { ...d(2, 107, 112, 95, 104), t: 2 * D + 2 * H }], hEnd = [D, 2 * D, 3 * D];
const bars = [[0, 101], [6, 107], [12, 108]].map(([k, o]) => ({ t: 2 * D + k * H, o, h: o + 1, l: o - 1, c: o, v: 1 })), before = { t: 2 * D - 6 * H, o: 99, h: 100, l: 98, c: 99, v: 1 };
const go = (own, list) => { const e = new IndHtf(() => indRunner(c), false); Object.assign(e, { part: 'live', own }); return list.map((b, i) => e.at(b, b.t + 6 * H, h, hEnd, i < list.length - 1, 3 * D - H)); };
const tail = (o) => IND_DEFS.adr.plots[4].tail(indRunner(c).step(h[0]) && (() => { const r = indRunner(c); r.step(h[0]); return r.step({ ...h[1], o }, false); })(), c);
console.log(JSON.stringify({ own: go(true, [before, ...bars]).slice(1).map((v) => v[0]), app: go(false, [before, ...bars]).slice(1).map((v) => v[0]), cut: go(true, bars.slice(1)).map((v) => v[0]), tails: [tail(null), tail(100)] }));""")
    assert out["own"] == [116, 116, 116] and out["app"] == [122, 122, 122] and out["cut"] == [122, 122]   # the mean of 10 and 20 above 101, or 107
    assert out["tails"] == [" (1 of 14 days), lines from the regular open on", " (1 of 14 days)"]


@needs_node
def test_a_days_turn_on_a_stocks_chart_is_marked_in_regular_hours(tmp_path):
    """A swing or a ZigZag turn of the day's bars, which are regular hours: its mark is on the bar in them that made the day's high
    or low, not on one before the open or after the close that traded past it (30 of 124 were). One of the hours' bars, which
    hold the pre- and post-market too, is where the hour's price was."""
    jobs = []
    for seed in range(4):
        mins = stock_minutes(date(2026, 10, 12), date(2026, 11, 20), seed=seed, eth=True)
        jobs.append({"bars": regroup(mins, "5m", False), "htf": {"1D": regroup(_regular(mins), "1D", False), "1h": regroup(mins, "1h", False)}, "now": mins[-1]["t"] + 60_000, "spec": "5m", "rth": False, "exchange": EXCH})
    out = page(FREE + "console.log(JSON.stringify(D.jobs.map((j) => { freeChart(j); return [['swing', '1D', { len: 1 }], ['zigzag', '1D', { size: 1 }], ['swing', '1h', { len: 2 }]]"
               ".map(([type, tf, p]) => { const x = draw({ type, tf, ...p }); return indTurns(x).map((t) => [t.i, t.side, t.p]); }); })));", {"holidays": holidays(), "jobs": jobs}, tmp_path, extra=FREE_PARTS)
    n, early = 0, 0
    for job, (days, zig, hours) in zip(jobs, out):
        for i, side, price in [*days, *zig]:
            b = job["bars"][i]
            assert b["h" if side == 1 else "l"] == price and "09:30" <= datetime.fromtimestamp(b["t"] / 1000, NY).strftime("%H:%M") < "16:00", (b, side, price)
        for i, side, price in hours:
            b = job["bars"][i]
            assert b["h" if side == 1 else "l"] == price
            early += datetime.fromtimestamp(b["t"] / 1000, NY).strftime("%H:%M") < "09:30"
        n += len(days) + len(zig)
    assert n > 60 and early > 20


@needs_node
def test_a_turns_mark_stays_on_its_bar_after_a_reload(tmp_path):
    """On a tick chart a slow bar can still be open long after the 5-minute bar it opened in has closed, and go past that one's high
    later: the mark is on the bar that had the price, live and after a reload alike."""
    t0, m = ms(2026, 12, 2, 18), 60_000
    five = [{"t": t0 + k * 5 * m, "o": 100, "h": h, "l": 95, "c": 100, "v": 9} for k, h in enumerate((103, 110, 104, 112, 106))]
    bar = lambda at, h: {"t": t0 + int(at * m), "o": 100, "h": h, "l": 95, "c": 100, "v": 100}   # noqa: E731
    live = {"bars": [bar(0, 110), bar(6, 105), bar(9, 104)], "htf": {"5m": five[:4]}, "now": t0 + 15 * m + 500}   # 110 traded at 18:05:30, in the first bar
    later = {"bars": [bar(0, 110), bar(6, 105), bar(9, 112), bar(22, 106)], "htf": {"5m": five}, "now": t0 + 23 * m}
    only = {"bars": [bar(0, 103), bar(6, 105), bar(9, 112), bar(22, 106)], "htf": {"5m": five}, "now": t0 + 23 * m}   # (no bar before has it: the one that runs on)
    out = page("console.log(JSON.stringify(D.jobs.map((j) => { load({ ...j, spec: '100t', kind: 'other' }); return indTurns(draw({ type: 'swing', len: 1, tf: '5m' })).map((t) => [t.i, t.side, t.p]); })));",
               {"holidays": holidays(), "jobs": [live, later, only]}, tmp_path)
    assert out == [[[0, 1, 110]], [[0, 1, 110]], [[2, 1, 110]]]


@needs_node
def test_zigzag_in_points_on_a_yen_future():
    """Its size follows the price: 0.00003 on yen futures at 0.0067 (0.01, the least it took, was more than the price itself and
    found no turn), kept as typed and written plainly, by the page and the server alike; the box's arrows go by 0.01 still."""
    out = node(TA + part((ROOT / "web" / "indmore.js").read_text(), "indUnitSize") + r"""
const S = { lastBar: null };
const d = IND_DEFS.zigzag, size = (c) => { S.lastBar = { c }; return indUnitSize(d, 'points'); }, sizes = [0.0067, 1.0843, 0.72, 4.52, 3.1, 62.4, 6900.25].map(size);
let p = 0.0067, r = 7; const bars = []; const rnd = () => { r = (r * 16807) % 2147483647; return r / 2147483647; };
for (let i = 0; i < 600; i++) { const o = p; p += Math.round((rnd() - 0.5) * 24) * 5e-7; bars.push({ t: i * 3e5, o, h: Math.max(o, p) + 5e-7, l: Math.min(o, p) - 5e-7, c: p, v: 1 }); }
const c = indClean({ type: 'zigzag', size: sizes[0], ma: { by: 'points' } }), run = indRunner(c); bars.forEach((b) => run.step(b));
console.log(JSON.stringify({ sizes, turns: run.turns.length, c, title: indTitle(c), typed: [0.0000304, 0.005, 3, 0.25].map((x) => indClean({ type: 'zigzag', size: x }).size), arrows: [indArrows(0.000001, d.params[0][5]), indArrows(1, undefined), indArrows(0.1, { step: 0.1 })] }));""")
    assert out["sizes"] == [0.00003, 0.005, 0.004, 0.02, 0.02, 0.3, 30] and out["turns"] > 5
    assert out["c"]["size"] == 0.00003 and "0.00003" in out["title"] and out["typed"] == [0.00003, 0.005, 3, 0.25]
    assert out["arrows"] == [{"min": 0, "step": 0.01}, {"min": 1, "step": 1}, {"min": 0.1, "step": 0.1}]
    (_, _, lo, hi, step), = ta.IND["zigzag"]["params"]
    assert [ta.clean_value(step, v, lo, hi, "Reversal") for v in (0.0000304, 0.005, 3, 0.25)] == out["typed"]
    name = lambda **d: ia.line_name({"ind": "zigzag", "line": "top", **d})   # noqa: E731
    assert name(size=0.00003, ma={"by": "points"}) == "ZigZag(0.00003,points) Last top" and name(size=3) == "ZigZag(3) Last top" and name(size=0.5, ma={"by": "percent"}) == "ZigZag(0.5,%) Last top"


# ---- alerts ------------------------------------------------------------------------------------------------------------

def _engine(tmp_path, monkeypatch, spec):
    m, _ = build_market(tmp_path, monkeypatch)
    ind = ia.IndicatorAlerts(m)
    w = ia._Watch(make_series(parse_spec(spec), 0.25, 2, studies=False, group="equity"))
    w.ready.set()
    w.version = 1
    ind.watches[("ES", spec, False)] = w
    return ind, w


def _run(ind, a, ticks):
    out = []
    for t, p in ticks:
        tk = Tick("ES", t, p, 1, 1)
        ind.on_tick(tk)
        msg = ind.check(a, tk)
        if msg:
            out.append((t, p, msg))
    return out


def _walk(seed=4, n=6000, step=0.25, p=7000.0):
    rnd, out, t = random.Random(seed), [], day(20, 17) + 60_000
    for i in range(n):
        p = round(p + rnd.choice((-step, 0, step)), 2)
        out.append((t + i * 7000, p))
    return out


def _went(w, side, levels, hit):
    """The bars (their open times) whose close went through the levels as they stood when it opened: the rule written
    another way. side: the moving line's values, levels: each bar's levels as it closed."""
    bars = list(w.series.bars)
    return [bars[i].t for i in range(1, len(bars) - 1) if side[i - 1] is not None and None not in levels[i - 1] and hit(side[i - 1], side[i], *levels[i - 1])]


def _values(w, kind, p, *lines):
    r = ta.runner(kind, {**{k: dv for k, dv, *_ in ta.IND[kind]["params"]}, **p})
    return [[v[ta.IND[kind]["lines"].index(x)] for x in lines] for v in (r.step(b) for b in w.series.bars)]


def _fired(w, got, minute=60_000):
    """The bar each bar-close alert was of: the one before the bar its trade is in."""
    opened = [b.t for b in w.series.bars]
    return [max(x for x in opened if x < t // minute * minute) for t, *_ in got]


CROSSED = lambda a, b, lv: a <= lv < b or a >= lv > b   # noqa: E731


def test_a_new_swing_level_is_not_a_cross(tmp_path, monkeypatch):
    """A swing high becomes final some bars later, above the price by then: the level jumps over the price as a bar
    closes. Only the price going through the level it traded under counts (with the level's jump counted too, 14 of 73
    alerts on this walk were for no cross at all). An average against it the same."""
    ind, w = _engine(tmp_path, monkeypatch, "1m")
    got = _run(ind, _alert(ia.clean_params({"ind": "price"}, {"ind": "swing", "line": "hi", "len": 3}, "1m", "close", "cross")), _walk())
    want = _went(w, [b.c for b in w.series.bars], _values(w, "swing", {"len": 3}, "hi"), CROSSED)
    assert _fired(w, got) == want and len(want) == 59
    assert "crossed below Swings(3) Swing high 6993.50" in got[0][2]
    (tmp_path / "b").mkdir()
    ind, w = _engine(tmp_path / "b", monkeypatch, "1m")
    got = _run(ind, _alert(ia.clean_params({"ind": "swing", "line": "hi", "len": 3}, {"ind": "ema", "line": "v", "len": 3}, "1m", "close", "cross")), _walk())
    want = _went(w, [v[0] for v in _values(w, "ema", {"len": 3}, "v")], _values(w, "swing", {"len": 3}, "hi"), CROSSED)
    assert _fired(w, got) == want and len(want) > 30   # (52 with the jumps counted)


@pytest.mark.parametrize("kind, p, lines, n", [("swing", {"len": 3}, ("hi", "lo"), 38), ("swing", {"len": 5}, ("hi", "lo"), 34), ("zigzag", {"size": 3}, ("top", "bot"), 20)])
def test_a_channel_of_turns_is_entered_by_the_price_only(tmp_path, monkeypatch, kind, p, lines, n):
    """The channel between the last swing high and low (the dialog's own for Swings and ZigZag): a new turn moves a bound
    over the price, which has gone nowhere. Entered and left only through a bound as it stood; on every trade alike."""
    for direction in ("enter", "exit"):
        for on in ("close", "bar"):
            (d := tmp_path / f"{direction}{on}").mkdir()
            ind, w = _engine(d, monkeypatch, "1m")
            up, low = ({"ind": kind, "line": x, **p} for x in lines)
            got = _run(ind, _alert(ia.clean_params({"ind": "price"}, up, "1m", on, direction, c=low)), _walk())
            at = lambda x, h, lo: lo <= x <= h   # noqa: E731
            hit = lambda a, b, h, lo: at(b, h, lo) == (direction == "enter") != at(a, h, lo)   # noqa: E731
            levels = _values(w, kind, p, *lines)
            if on == "close":
                want = _went(w, [b.c for b in w.series.bars], levels, hit)
                assert _fired(w, got) == want and len(want) >= n
            else:   # each trade against the levels as the bar it is in opened, and the close before it
                bars = list(w.series.bars)
                at_bar = {b.t: k for k, b in enumerate(bars)}
                for t, price, _ in got:
                    k = at_bar[t // 60_000 * 60_000]
                    assert hit(bars[k - 1].c, price, *levels[k - 1])
                assert len(got) >= n


def test_a_swing_level_against_a_price_typed_in(tmp_path, monkeypatch):
    """Nothing but the level moves there: the new swing high being over 7000 is what is asked."""
    ind, w = _engine(tmp_path, monkeypatch, "1m")
    got = _run(ind, _alert(ia.clean_params({"ind": "swing", "line": "hi", "len": 3}, {"value": 7000}, "1m", "close", "cross")), _walk())
    lv = [v[0] for v in _values(w, "swing", {"len": 3}, "hi")]
    want = [b.t for b, a, x in zip(list(w.series.bars)[1:-1], lv, lv[1:]) if a is not None and CROSSED(a, x, 7000)]
    assert _fired(w, got) == want and want


@pytest.mark.parametrize("on", ["close", "bar"])
@pytest.mark.parametrize("kind", ["floor", "fib", "woodie"])
def test_pivots_of_a_new_day_are_not_a_cross(tmp_path, monkeypatch, kind, on):
    """Pivots move at each day's open: its first bar counts against its own day's level, from the close before, not
    against the day before's (R1 jumping over the price read as a cross at the open)."""
    sessions.set_calendar({})
    ind, w = _engine(tmp_path, monkeypatch, "5m")
    rnd, p, ticks = random.Random(8), 7000.0, []
    for d in (5, 6, 7, 8, 9, 12, 13, 14, 15, 16):   # two weeks, a trade a minute, never far from 7000
        for i in range(23 * 60):
            p += round((rnd.choice((-1, 0, 1)) + (7000 - p) * 0.004) * 4) / 4
            ticks.append((day(d - 1, 17) + i * 60_000, p))
    got = _run(ind, _alert(ia.clean_params({"ind": "price"}, {"ind": "pivots", "line": "r1", "ma": {"kind": kind}}, "5m", on, "cross")), ticks)
    levels, bars = _values(w, "pivots", {"range": "Daily", "ma": {"kind": kind}}, "r1"), list(w.series.bars)
    if on == "close":
        want = [bars[i].t for i in range(1, len(bars) - 1) if levels[i][0] is not None and CROSSED(bars[i - 1].c, bars[i].c, levels[i][0])]
        assert _fired(w, got, 300_000) == want and len(want) >= 5
        jumps = [i for i in range(1, len(bars) - 1) if levels[i - 1][0] is not None and levels[i] != levels[i - 1]]
        assert [i for i in jumps if ((bars[i - 1].c - levels[i - 1][0] > 0) != (bars[i].c - levels[i][0] > 0)) and bars[i].t not in want]   # what the jump alone would have fired
    else:
        k = {b.t: i for i, b in enumerate(bars)}
        for t, price, _ in got:
            i = k[t // 300_000 * 300_000]
            assert CROSSED(bars[i - 1].c, price, levels[i][0])
        assert len(got) >= 5


def test_adr_alerts_go_from_trade_to_trade_within_the_day(tmp_path, monkeypatch):
    """ADR starts anew each day: a day's first trade is never measured against yesterday's close and lines (used would
    "cross below 100" at every open), and one that runs through a line fires on that trade, once a day."""
    sessions.set_calendar({})
    ind, _ = _engine(tmp_path, monkeypatch, "1D")
    base, ticks = 7000.0, []
    for d, xs in [*((d, (0, -20, -60, 0, 40, 10)) for d in range(12, 16)), (16, (0, 60, 85, -20, -40)), (19, (-10, 5, 100))]:
        ticks += [(day(d - 1, 17) + (5 + k * 60) * 60_000, base + x) for k, x in enumerate(xs)]
    got = _run(ind, _alert(ia.clean_params({"ind": "adr", "line": "used"}, {"value": 100}, "1D", "bar", "cross")), ticks)
    # four days of 100 points; the fifth reaches 105 at -20 (105%), the sixth 110 of 105 at 100
    assert [(p - base, m) for _, p, m in got] == [(-20, "ES 1D: ADR(14) ADR used 105% crossed above 100%"), (100, "ES 1D: ADR(14) ADR used 105% crossed above 100%")]
    (tmp_path / "b").mkdir()
    ind, _ = _engine(tmp_path / "b", monkeypatch, "1D")
    got = _run(ind, _alert(ia.clean_params({"ind": "price"}, {"ind": "adr", "line": "upper2"}, "1D", "bar", "above")), ticks)
    assert [p - base for _, p, _ in got] == [60, 100]   # past the open + 50, then past -10 + 52.5 (and not on the four days that stop at 40)


def test_adr_on_bar_close_judges_each_day_alone(tmp_path, monkeypatch):
    """As a day closes: did it close past the line it opened short of. Not from yesterday's close and lines ("used 34%
    crossed below 100%" after a big day), and a second big day counts too."""
    sessions.set_calendar({})
    base, ticks = 7000.0, []
    # four days of 100 points; one of 150 closing at its high (150% of 100), one of 150 again (145.5% of 110), a quiet one
    for d, xs in [*((d, (0, -50, 50, 0)) for d in range(12, 16)), (16, (0, -10, 140)), (19, (140, 130, 280)), (20, (280, 275, 315, 300)), (21, (300,))]:
        ticks += [(day(d - 1 if d != 19 else 18, 17) + (5 + k * 60) * 60_000, base + x) for k, x in enumerate(xs)]
    out = {}
    for name, a, b, how in (("used", {"ind": "adr", "line": "used"}, {"value": 100}, "cross"), ("high", {"ind": "price"}, {"ind": "adr", "line": "upper"}, "cross"),
                            ("low", {"ind": "price"}, {"ind": "adr", "line": "lower"}, "cross")):
        (tmp_path / name).mkdir()
        ind, w = _engine(tmp_path / name, monkeypatch, "1D")
        out[name] = [(datetime.fromtimestamp(t / 1000, CT).day, m) for t, _, m in _run(ind, _alert(ia.clean_params(a, b, "1D", "close", how)), ticks)]
    # each fires with the first trade after the day's close: the 16th's on Sunday the 18th, the 19th's that evening
    assert out["used"] == [(18, "ES 1D: ADR(14) ADR used 150% crossed above 100%"), (19, "ES 1D: ADR(14) ADR used 136% crossed above 100%")], out
    assert [x[0] for x in out["high"]] == [18, 19] and out["low"] == []


def _reload(ind, ticks, spec="1D"):
    """The bars loaded again (market.history_changed after a gap fill, or a start): a new watch with all of `ticks`."""
    w = ia._Watch(make_series(parse_spec(spec), 0.25, 2, studies=False, group="equity"))
    for t, p in ticks:
        w.series.on_tick(Tick("ES", t, p, 1, 1))
    w.version = 100 + next(ia._GEN)   # (never _engine's 1)
    w.ready.set()
    ind.watches[("ES", spec, False)] = w


@pytest.mark.parametrize("a, b, before, crossed", [
    ({"ind": "adr", "line": "used"}, {"value": 100}, 7040.0, [(7071.0, "ES 1D: ADR(14) ADR used 105% crossed above 100%")]),
    ({"ind": "price"}, {"ind": "adr", "line": "upper2"}, 7040.0, [(7071.0, "ES 1D: price 7071.00 crossed above ADR(14) ADR inner high 7050.00")]),
    ({"ind": "adr", "line": "used"}, {"value": 100}, 7095.0, []),   # (over it before the outage: said then)
])
def test_an_adr_line_crossed_while_the_app_was_out_still_fires_once(tmp_path, monkeypatch, a, b, before, crossed):
    """Trades missed over a gap fill (the bars load again) or a restart in the day: the line crossed meanwhile fires on the
    next trades (the second: the first look never fires), as every other indicator's does, once a day. An alert made or turned on after the cross stays quiet."""
    sessions.set_calendar({})
    hour, open_ = 3_600_000, day(15, 17)
    past = [(day(d - 1, 17) + (5 + k * 60) * 60_000, 7000.0 + x) for d in (12, 13, 14, 15) for k, x in enumerate((0, -50, 50, 0))]   # 100 points a day
    first = [(open_ + 60_000, 7000.0), (open_ + hour, 6990.0), (open_ + 2 * hour, before)]
    missed = [(open_ + 3 * hour, 7060.0), (open_ + 3 * hour + 60_000, 7095.0)]
    after = [(open_ + 4 * hour + k * 600_000, 7070.0 + k % 5) for k in range(60)]
    p = ia.clean_params(a, b, "1D", "bar", "above")
    today = lambda got: [(x, m) for t, x, m in got if t >= open_]   # noqa: E731

    def start(name, al, live=None):
        (tmp_path / name).mkdir()
        ind, _ = _engine(tmp_path / name, monkeypatch, "1D")
        if live is not None:   # the alerts on, as market.start and alerts_changed have them
            ind.m.alerts.alerts = dict(live)
            ind.ensure()
        return ind
    # a gap fill: the watch loaded again while the alert is on
    al = _alert(p)
    ind = start("gap", al)
    got = today(_run(ind, al, past + first))
    assert len(got) == (1 if before > 7090 else 0)
    al.last_fired = open_ + 2 * hour if got else None
    _reload(ind, past + first + missed)
    assert today(_run(ind, al, after)) == crossed
    # a restart: nothing kept but the alert as stored
    ind = start("restart", al, {1: al})
    _reload(ind, past + first + missed)
    assert today(_run(ind, al, after)) == crossed
    # one made two hours ago on a day already over the line, then a restart; and one turned on now
    al.created, al.last_fired = after[0][0] - hour // 2, None
    ind = start("made", al, {1: al})
    _reload(ind, past + first + missed)
    assert today(_run(ind, al, after)) == []
    al.created = 1
    ind = start("on", al, {})
    ind.m.alerts.alerts = {1: al}
    _reload(ind, past + first + missed)
    ind.ensure()
    assert today(_run(ind, al, after)) == []


def _app(m, monkeypatch, al, at, after, spec="1D", off_on=None):
    """The app started at `at` on m's store (its bars loaded as ever), then the trades of `after`: the messages. off_on: when
    the alert is turned off and on again meanwhile, the trades up to then checked first (the app then stops)."""
    clock = {"t": at}
    monkeypatch.setattr(market_mod, "now_ms", lambda: clock["t"])

    async def go():
        m.alerts.alerts = {al.id: al}
        ind = ia.IndicatorAlerts(m)
        ind.ensure()
        await asyncio.wait_for(ind.watches[("ES", spec, False)].ready.wait(), 30)
        out = _run(ind, al, after)
        if off_on is not None:
            clock["t"] = off_on
            al.enabled = False
            ind.ensure()
            al.enabled = True
            ind.ensure()
            await asyncio.wait_for(ind.watches[("ES", spec, False)].ready.wait(), 30)
        return out
    return asyncio.run(go())


def _stored(m, ticks):
    m.store.write([], [("ES", Bar(t=t // 60_000 * 60_000, o=p, h=p, l=p, c=p, v=1, n=1)) for t, p in ticks])


@pytest.mark.parametrize("a, b, words", [({"ind": "adr", "line": "used"}, {"value": 100}, "used 105% crossed above 100%"),
                                         ({"ind": "price"}, {"ind": "adr", "line": "upper2"}, "crossed above ADR(14) ADR inner high 7050.00")])
def test_an_adr_alert_after_a_restart_counts_from_when_it_came_on(tmp_path, monkeypatch, a, b, words):
    """The app starts again in the day (its bars from the store): a line crossed while the alert was paused stays quiet, as it does
    with no restart, one crossed since it was turned on, or made, still fires, once. Price going back and through it again is a
    cross like any other."""
    sessions.set_calendar({})
    hour, op = 3_600_000, day(15, 17)
    past = [(day(d - 1, 17) + (5 + k * 60) * 60_000, 7000.0 + x) for d in (12, 13, 14, 15) for k, x in enumerate((0, -50, 50, 0))]   # 100 points a day
    today = [(op + 60_000, 7000.0), (op + hour, 6990.0), (op + 3 * hour, 7060.0), (op + 3 * hour + 60_000, 7095.0), (op + 4 * hour, 7070.0)]   # over both lines at 20:00 and 20:01
    after = [(op + 5 * hour + k * 600_000, 7070.0 + k % 5) for k in range(20)]
    p = ia.clean_params(a, b, "1D", "bar", "above")
    m, _ = build_market(tmp_path, monkeypatch)
    _stored(m, past + today)
    back = [(op + 9 * hour, 7040.0), (op + 10 * hour, 7072.0)]
    msgs = lambda got: [x for *_, x in got]   # noqa: E731
    # made weeks ago, turned off before the cross and on after it; then the app starts again
    al = _alert(p)
    al.created = 1
    assert _app(m, monkeypatch, al, op + 2 * hour, [], off_on=op + 4 * hour + 30 * 60_000) == []
    got = _app(m, monkeypatch, al, op + 5 * hour - 60_000, after + back)
    assert msgs(got) == ([] if "used" in words else ["ES 1D: price 7072.00 " + words])   # (how much is used only rises)
    assert m.store.get_setting(ia.ON_AT) == [[1, op + 4 * hour + 30 * 60_000]]
    # turned on before the cross, the app out while it came
    _app(m, monkeypatch, al, op + hour, [], off_on=op + 2 * hour)
    got = _app(m, monkeypatch, al, op + 5 * hour - 60_000, after)
    assert len(got) == 1 and words in got[0][2] and got[0][0] == after[1][0]   # (the first trade is a first look)
    # made in the minute it starts in, or turned on there: the day as it stands
    al.created = op + 5 * hour - 30_000
    assert _app(m, monkeypatch, al, op + 5 * hour - 10_000, after) == []
    # on since before this day: from its open, as before
    al.created, m.alerts.alerts = 1, {}
    m.store.set_setting(ia.ON_AT, [[1, op - 12 * hour]])
    assert len(_app(m, monkeypatch, al, op + 5 * hour - 60_000, after)) == 1
    # what isn't a time by an id in there is left out, and the app starts
    for junk in ("x", [[1], ["1", 2], [1, 2.5], None, [7, 8]], {"1": 2}):
        m.store.set_setting(ia.ON_AT, junk)
        assert ia.IndicatorAlerts(m).on_at == ({7: 8} if isinstance(junk, list) else {})


def test_a_weekly_adr_alert_made_this_week_fires_for_a_cross_days_later_while_the_app_was_out(tmp_path, monkeypatch):
    """Made on Monday, the line crossed on Wednesday with the app off: it fires as the app is back (it waited for next week). One
    made on Thursday, past the cross, does not."""
    sessions.set_calendar({})
    hour, wk = 3_600_000, day(25, 17)
    past = [(day(d, 18) + k * hour, 7000.0 + x) for d in (4, 11, 18) for k, x in enumerate((0, -50, 50, 0))]   # three weeks of 100 points
    week = [(wk + 60_000, 7000.0), (wk + 20 * hour, 7010.0), (wk + 65 * hour, 7060.0), (wk + 65 * hour + 60_000, 7070.0)]   # Wednesday 10:00
    after = [(t, 7070.0 + k % 5) for k in range(60) if sessions.is_open(t := wk + 90 * hour + k * hour // 4, "equity")]
    p = ia.clean_params({"ind": "price"}, {"ind": "adr", "line": "upper2", "len": 3}, "1W", "bar", "above")
    m, _ = build_market(tmp_path, monkeypatch)
    _stored(m, past + week)
    al, said = _alert(p), []
    for made in (1, wk + 15 * hour, wk + 70 * hour):
        al.created = made
        said.append([x for *_, x in _app(m, monkeypatch, al, after[0][0] - 60_000, after, spec="1W")])
    fired = "ES 1W: price 7071.00 crossed above ADR(3) ADR inner high 7050.00"
    assert said == [[fired], [fired], []]


def test_a_print_just_after_an_early_close_fires_nothing(tmp_path, monkeypatch):
    """The half day after Thanksgiving ends at 12:15 CT at 97% of its average: a print stamped a moment later is that same
    closed day's, not another day on top of it (its range counted in its own average read as 118%)."""
    thanksgiving()
    ticks = [(ms(2026, 11, d, 17, 5 + k), 7000.0 + x) for d, xs in ((22, (0, -100, 100, 0)), (23, (0, -50, 50, 0)), (24, (0, -50, 50, 0)), (26, (0, -20, 110, 110))) for k, x in enumerate(xs)]
    ticks += [(ms(2026, 11, 27, 12, 15) - 2000, 7110.0), (ms(2026, 11, 27, 12, 15) + 50, 7110.0)]
    ind, w = _engine(tmp_path, monkeypatch, "1D")
    got = _run(ind, _alert(ia.clean_params({"ind": "adr", "line": "used", "len": 3}, {"value": 100}, "1D", "bar", "above")), ticks)
    assert got == [] and w.series.bars[-1].h - w.series.bars[-1].l == 130
    # the next session's trades are checked as ever
    got = _run(ind, _alert(ia.clean_params({"ind": "adr", "line": "used", "len": 3}, {"value": 100}, "1D", "bar", "above")),
               [(ms(2026, 11, 29, 17, 5), 7110.0), (ms(2026, 11, 29, 18), 7240.0)])
    assert [p for _, p, _ in got] == [7240.0]


@pytest.mark.parametrize("on", ["close", "bar"])
def test_bandwidth_goes_past_its_highest_and_lowest(tmp_path, monkeypatch, on):
    """Measured against the bars before: a new 60-bar low of BandWidth is under the lowest until then (the chart's Lowest
    takes in the bar itself, so nothing was ever under it: these alerts stood there and could not fire)."""
    line = lambda k: {"ind": "bbw", "line": k, "len": 20, "dev": 2, "look": 60}   # noqa: E731
    for key, direction, k, sign in (("lo", "below", 2, 1), ("hi", "above", 1, -1), ("lo", "lt", 2, 1), ("hi", "gt", 1, -1)):
        (d := tmp_path / f"{direction}").mkdir()
        ind, w = _engine(d, monkeypatch, "1m")
        got = _run(ind, _alert(ia.clean_params(line("v"), line(key), "1m", on, direction)), _walk())
        v, bars = _values(w, "bbw", {"look": 60}, "v", "hi", "lo"), list(w.series.bars)
        new = [i for i in range(1, len(bars) - 1) if v[i - 1][k] is not None and sign * v[i][0] < sign * v[i - 1][k]]   # a new extreme
        if direction in ("below", "above"):
            new = [i for i in new if i - 1 not in new and v[i - 2][k] is not None]   # going past it: not each further one in a row
        if on == "close":
            assert _fired(w, got) == [bars[i].t for i in new] and len(new) >= 8, direction
        else:   # on every trade: each of those bars at least, as it gets there
            assert {bars[i].t for i in new} <= {t // 60_000 * 60_000 for t, *_ in got} and len(got) == len({t // 60_000 for t, *_ in got})
    # a channel between them is left by a new extreme
    (tmp_path / "ch").mkdir()
    ind, w = _engine(tmp_path / "ch", monkeypatch, "1m")
    assert len(_run(ind, _alert(ia.clean_params(line("v"), line("hi"), "1m", on, "exit", c=line("lo"))), _walk())) >= 16
    # another indicator's own highest stays as the chart has it
    p = ia.clean_params(line("v"), {**line("lo"), "len": 10}, "1m", on, "below")
    assert ia._State(p, w).prior == {} and ia._State(ia.clean_params(line("v"), {**line("lo"), "look": 20}, "1m", on, "below"), w).prior


def test_an_adr_alert_does_not_fire_on_a_roll(tmp_path, monkeypatch):
    """The jump to another contract's price in the day, by the roll's spread, crosses nothing."""
    sessions.set_calendar({})
    for on in ("bar", "close"):
        (tmp_path / on).mkdir()
        ind, _ = _engine(tmp_path / on, monkeypatch, "1D")
        a = _alert(ia.clean_params({"ind": "price"}, {"ind": "adr", "line": "upper"}, "1D", on, "above"))
        got = _run(ind, a, [(day(d - 1, 17) + k * 3_600_000, 7000.0 + x) for d in range(13, 16) for k, x in enumerate((0, -10, 10))] + [(day(15, 17), 7000.0)])
        ind.rolled("ES", day(15, 18))
        got += _run(ind, a, [(day(15, 19) + k * 60_000, 7060.0 + k) for k in range(5)] + [(day(18, 17), 7060.0)])
        assert got == []
    # nor after the bars load again that day; a cross of the new contract's own after them fires
    past = [(day(d - 1, 17) + k * 3_600_000, 7000.0 + x) for d in range(13, 16) for k, x in enumerate((0, -10, 10))] + [(day(15, 17), 7000.0)]
    new = [(day(15, 19) + k * 60_000, 7060.0 + k) for k in range(5)]
    (tmp_path / "again").mkdir()
    ind, _ = _engine(tmp_path / "again", monkeypatch, "1D")
    a = _alert(ia.clean_params({"ind": "price"}, {"ind": "adr", "line": "upper"}, "1D", "bar", "cross"))
    assert _run(ind, a, past) == []
    ind.rolled("ES", day(15, 18))
    assert _run(ind, a, new[:2]) == []
    _reload(ind, past + new[:4])
    assert _run(ind, a, new[4:]) == [] and _run(ind, a, [(day(15, 20), 7059.0), (day(15, 20) + 1000, 6990.0)])[0][1] == 6990.0


def test_messages_write_each_line_as_the_chart_does():
    f = lambda d: ia.describe(ia.clean_params(d, {"value": 1}, "1D", "bar", "cross"))   # noqa: E731
    assert f({"ind": "adr", "line": "used"}) == "ADR(14) ADR used crossing 1 on 1D"
    assert f({"ind": "zigzag", "line": "top", "size": 0.5, "ma": {"by": "percent"}}) == "ZigZag(0.5,%) Last top crossing 1 on 1D"
    assert f({"ind": "pivots", "line": "r1", "range": "Weekly", "ma": {"kind": "woodie"}}) == "Pivots(Weekly,Woodie) R1 crossing 1 on 1D"
    with pytest.raises(ValueError, match="no R2 line"):   # DeMark has one resistance
        ia.clean_params({"ind": "pivots", "line": "r2", "ma": {"kind": "demark"}}, {"value": 1}, "5m", "close", "cross")
    assert json.dumps(ia.clean_params({"ind": "swing", "line": "hi"}, {"ind": "price"}, "5m", "close", "above"))
    with pytest.raises(ValueError, match="Accum/Dist has no alerts: its total starts at the first bar loaded"):
        ia.clean_params({"ind": "adl", "line": "v"}, {"value": 1}, "5m", "close", "cross")


def test_a_typed_value_is_written_as_typed_and_the_squeeze_in_words(tmp_path, monkeypatch):
    """Not rounded as its line is ("Squeeze(20) 0 crossed below 0" for 0.5, "62%" for 62.5)."""
    ind, _ = _engine(tmp_path, monkeypatch, "5m")

    def said(a, b, direction, side, now, c=None):
        return ind._message(_alert(ia.clean_params(a, b, "5m", "close", direction, c=c)), side, now, None)
    on, used = {"ind": "squeeze", "line": "on"}, {"ind": "adr", "line": "used"}
    assert said(on, {"value": 0.5}, "below", "below", (0, 0.5, None)) == "ES 5m: Squeeze(20) fired, the squeeze is off"
    assert said(on, {"value": 0.5}, "cross", "above", (1, 0.5, None)) == "ES 5m: Squeeze(20) is on"
    assert said(on, {"value": 0.5}, "lt", "below", (0, 0.5, None)) == "ES 5m: Squeeze(20) is off"
    assert said(used, {"value": 62.5}, "above", "above", (64.2, 62.5, None)) == "ES 5m: ADR(14) ADR used 64% crossed above 62.5%"
    assert said(used, {"value": 100}, "above", "above", (101.2, 100, None)).endswith("101% crossed above 100%")
    assert said({"ind": "rsi", "line": "rsi"}, {"value": 70}, "above", "above", (71.2, 70, None)).endswith("71.20 crossed above 70.00")
    assert said({"ind": "price"}, {"ind": "adr", "line": "upper"}, "above", "above", (7000, 6999.75, None)).endswith("price 7000.00 crossed above ADR(14) ADR high 6999.75")
    assert said({"ind": "rvol", "line": "v"}, {"value": 2.125}, "enter", "enter", (1.5, 2.125, 1.0), c={"value": 1}).endswith("at 1.50 (1.00 to 2.125)")


@needs_node
def test_a_new_alert_starts_as_one_that_can_fire(tmp_path, monkeypatch):
    """The dialog's start for each line: ADR used against 100 percent and the squeeze against 0.5, not the price or 0, and set
    again as another line is picked; the price and its averages offered only against a line that is a price; what a line's
    numbers are said under it. An alert saved against the price keeps it when it is opened. The squeeze's fires."""
    out = dialog(r"""
const at = () => ({ line: $('#al-iline').value, op: $('#al-op').value, vs: $('#al-vs').value, v: String($('#al-vsv').value), list: $('#al-vs').options.map((o) => o.value), note: $('#al-inote').hidden ? '' : $('#al-inote').textContent });
const open = (type) => { S.indCfg = []; dlg.edit = null; $('#al-op').value = 'cross'; $('#al-src').value = `i:${type}`; indDlgDefaults(type); indDlgSync(); return at(); };
const pick = (line) => { $('#al-iline').value = line; indLinePicked(); return at(); };
const out = { adr: [open('adr'), pick('used'), pick('adr'), pick('lower2')] };
out.squeeze = [open('squeeze'), pick('on')];
out.sent = indDlgBody({ symbol: 'ES' }, 'squeeze');
out.squeeze.push(pick('v'));
out.aroon = [open('aroon'), pick('down')]; out.macd = [open('macd'), pick('avg')]; out.macross = [open('macross'), pick('slow')];
open('rsi'); $('#al-vsv').value = '65'; out.kept = pick('avg');
out.bbw = [open('bbw'), ($('#al-vs').value = 'l:lo', indDlgSync(), at())];
out.obv = open('obv');
out.lists = Object.fromEntries(Object.keys(IND_DEFS).filter((t) => IND_DEFS[t].lines.length && IND_DEFS[t].alert !== false).map((t) => [t, [!!IND_DEFS[t].pane, open(t).list.filter((x) => !x.startsWith('l:'))]]));
dlg.edit = { kind: 'ind', params: { a: { ind: 'rsi', line: 'rsi', len: 14, smooth: 3 }, b: { ind: 'price' }, spec: '5m', on: 'close', direction: 'cross' } };   // (saved before the list left it out)
$('#al-src').value = 'i:rsi'; indDlgFill(dlg.edit.params); out.edit = [at(), sameAlert(dlg.edit, indDlgBody({ symbol: 'ES' }, 'rsi'))];
console.log(JSON.stringify(out));""")
    start = lambda x: (x["line"], x["op"], x["vs"], x["v"])   # noqa: E731
    assert [start(x) for x in out["adr"]] == [("upper", "cross", "price", ""), ("used", "above", "value", "100"), ("adr", "cross", "value", ""), ("lower2", "cross", "price", "")]
    assert "price" in out["adr"][0]["list"] and "price" not in out["adr"][1]["list"] and "only rises" in out["adr"][1]["note"] and "in points" in out["adr"][2]["note"]
    assert [start(x) for x in out["squeeze"]] == [("v", "cross", "value", "0"), ("on", "below", "value", "0.5"), ("v", "cross", "value", "0")]
    assert [x["note"] for x in out["squeeze"]] == ["", "1 while the squeeze is on, 0 while it is off. Crossing down 0.5: it fired.", ""]
    assert [x["vs"] for x in out["aroon"] + out["macd"] + out["macross"]] == ["l:down", "l:up", "l:avg", "l:macd", "l:slow", "l:fast"]
    assert start(out["kept"]) == ("avg", "cross", "value", "65")   # (what was typed, where the line starts alike)
    assert out["bbw"][0]["note"] == "" and "lowest of the bars before" in out["bbw"][1]["note"] and "does not fit" in out["obv"]["note"]
    for kind, (pane, offered) in out["lists"].items():
        assert offered == (["value"] if pane else ["price", "value", "ema", "sma"]), kind
    assert out["edit"][0]["vs"] == "price" and out["edit"][1] is True
    assert "adl" not in out["lists"]
    # what Save sends for the squeeze, on the server: it fires as the squeeze goes off
    b = out["sent"]
    assert b["on"] == "close"   # (ADR, picked before it, starts on Intrabar)
    ind, w = _engine(tmp_path, monkeypatch, "5m")
    got = _run(ind, _alert(ia.clean_params(b["a"], b["b"], b["spec"], b["on"], b["direction"])), _walk())
    on = [v[0] for v in _values(w, "squeeze", {}, "on")]
    assert _fired(w, got, 300_000) == [x.t for x, a, c in zip(list(w.series.bars)[1:-1], on, on[1:]) if (a, c) == (1, 0)] and len(got) > 3
    assert {m for *_, m in got} == {"ES 5m: Squeeze(20) fired, the squeeze is off"}
