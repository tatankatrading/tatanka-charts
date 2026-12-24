"""Higher timeframes on the standard indicators, as TradingView's Timeframe and "Wait for timeframe closes": a copy
worked out on another timeframe's bars and shown on the chart's (web/ta.js IndHtf, web/app.js htfFull). The bars of both
come from the server's own builders (bars.py, as a chart of each timeframe is built) over dense 1-minute bars or trades,
around Thanksgiving 2026 (Thursday's halt at 12:00 CT, Friday's 12:15 close). web/app.js's
parts and web/ta.js run in node over a stand-in chart (ind_harness.py); the page itself is test_ind_htf_page.py's."""
import json
import math
import random
import shutil
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from ind_harness import DUMP, STUBS, node, part

from chartsrv import sessions, ta
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.sessions import CT

ROOT = Path(__file__).resolve().parents[2]
TA, APP = (ROOT / "web" / "ta.js").read_text(), (ROOT / "web" / "app.js").read_text()
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
RTH = ("08:30", "15:00")
MIN = 60_000

# app.js: drawing a copy, the higher timeframes' part, and the bar closes they use (with the holidays)
PARTS = ["IND_COLORS", "IND_SIGNAL", "indsFrom", "indNewId", "valPt", "indFormat", "indPf", "indColor", "indAlpha", "IND_LS", "indStyle", "indHistColor",
         "makeInd", "indParts", "indValueParts", "indFull", "indLive", "indsUpdate", "indLagging", "indWindow", "IndLevelsPrimitive",
         "indLevelsState", "IndFillPrimitive", "indFillState", "IchimokuPrimitive", "ichimokuState", "cotRunner", "specSeconds",
         "TZ_EXCHANGE", "inputClock", "dayCloseCt", "dayHalts", "barCloseMs",
         "HTF_WARM", "htfOwnId", "htfSeq", "htfKind", "htfKey", "htfOf", "htfOn", "htfDivides", "htfFine", "htfWant", "htfById", "htfBar",
         "htfUsers", "htfEnds", "htfChartEnd", "htfData", "htfFull", "htfStale", "htfStep", "htfWake", "htfWhy", "htfPositions", "extHours"]
SETUP = r"""
const D = JSON.parse(require('fs').readFileSync(DATA, 'utf8'));
var S = { bars: [], spec: '2m', kind: 'time', rth: false, symbol: 'ES', instruments: { ES: { calendar: 'equity', rth: ['08:30', '15:00'] } },
  holidays: D.holidays || {}, htf: {}, inds: [], indCfg: [], replay: null, hoverIdx: -1, cot: { symbol: 'ES', rows: D.cot || [] } };
setSessionHolidays(S.holidays, 'equity');
const { toInput: msToCtInput, toMs: ctInputToMs } = inputClock(TZ_EXCHANGE);
let NOW = Infinity;
Date.now = () => NOW;
const send = () => {}, legend = () => {}, htfOlder = () => {}, htfFeed = () => {};
// the chart's bars (spec, kind, rth) and each higher timeframe's, as its subscription has them; now: the clock (a live
// chart's forming bar), at: bar replay's clock
function load(job) {
  Object.assign(S, { bars: job.bars, spec: job.spec, kind: job.kind || 'time', rth: !!job.rth, replay: job.at != null ? { at: job.at } : null, htf: {} });
  for (const [tf, bars] of Object.entries(job.htf || {})) S.htf[tf] = { key: '', id: 5e6 + 1, ws: null, bars, ends: [], rev: 0, more: false, busy: false, error: '' };
  NOW = job.now ?? Infinity;
}
const copy = (c) => indClean({ id: 'x1', v: 2, color: '#123456', ...c });
function draw(c) { made.length = 0; nPanes = 1; const ind = makeInd(copy(c)); indFull(ind); return ind; }
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// how many bars of that timeframe each chart bar sees as closed (ta.js IndHtf with the app's bar closes)
function seen(tf) {
  const d = htfData({ c: copy({ type: 'sma', len: 1, tf }) }), n = S.bars.length, eng = new IndHtf(() => ({ step: () => [] }), true);
  return S.bars.map((b, i) => { eng.at(b, htfChartEnd(i), d.h, d.hEnd, i < n - 1, d.now); return eng.k; });
}
"""


def run(body: str, data: dict, tmp_path: Path, extra: list[str] = (), base: bool = True):
    """body in node after ta.js, the stand-in chart, these parts of app.js (and extra) and SETUP (base False: the
    body sets S up itself, as the alert dialog's harness does), with data as D."""
    f = tmp_path / "data.json"
    f.write_text(json.dumps(data))
    js = TA + "\n" + STUBS.replace("isTime = () => true", "isTime = () => S.kind === 'time'") \
        .replace("const inst = () => ({ decimals: 2, tick_size: 0.25, symbol: 'ES' });",
                 "const inst = () => ({ decimals: 2, tick_size: 0.25, symbol: 'ES', rth: ['08:30', '15:00'], calendar: 'equity' });") \
        + f"\nconst DATA = {json.dumps(str(f))};\n" + "\n".join(part(APP, n) for n in [*PARTS, *extra]) + "\n" + DUMP + "\n" \
        + (SETUP if base else "") + "\n" + body \
        + "\nprocess.stdout.write('', () => process.exit(0));"   # (its output written out, then no timers left waiting)
    return node(js)


@pytest.fixture(autouse=True)
def calendar():
    """CME's holidays (conftest.py empties the calendar for each test): Thanksgiving's halt, the 12:15 close after it."""
    sessions.set_calendar(load_holidays(ROOT / "config", today=date(2026, 11, 20)))
    yield


def holidays() -> dict:
    return {d.isoformat(): {k: v for k, v in h.items() if k != "name"} for d, h in sessions.holidays().items()}


def ms(y, mo, d, h=0, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=CT).timestamp() * 1000)


def minutes(start: int, end: int, seed: int = 3) -> list[Bar]:
    """ES's 1-minute bars, one in every minute the market is open (its holidays' halts and early closes too): a random
    walk on the tick with volume and delta."""
    rng, c, out, t = random.Random(seed), 6800.0, [], start
    while t < end:
        if sessions.is_open(t, "equity"):
            o = c
            c = o + rng.choice((-1, 1)) * rng.randint(0, 5) * 0.25
            v = rng.randint(20, 900)
            bv = rng.randint(0, v)
            out.append(Bar(t=t, o=o, h=max(o, c) + rng.randint(0, 3) * 0.25, l=min(o, c) - rng.randint(0, 3) * 0.25, c=c, v=v, bv=bv,
                           sv=v - bv, n=rng.randint(5, 60)))
        t += MIN
    return out


def build(spec: str, mins, rth: bool = False) -> list[dict]:
    """The bars of `spec` as the server builds a chart of it (bars.py), from the 1-minute bars or trades given."""
    s = make_series(parse_spec(spec), 0.25, 2, 200_000, RTH, studies=False, rth_only=rth, group="equity")
    for m in mins:
        if isinstance(m, Tick):
            s.on_tick(m)
        else:
            s.on_bar(m)
    return [b.to_dict() for b in s.bars]


def ticks(start: int, end: int, seed: int = 11, wave: float = 0) -> list[Tick]:
    """Trades every 0.5 to 4 seconds while the market is open: a random walk on the tick (wave: plus a swing of that
    many points every 5 hours, so oscillators cross their middle)."""
    rng, p, out, t = random.Random(seed), 6800.0, [], start
    while t < end:
        t += rng.randint(500, 4000)
        if sessions.is_open(t, "equity"):
            p += rng.choice((-1, 0, 0, 1)) * 0.25 + (round((6800 - p) / 400 * 4) / 4 if wave and rng.random() < 0.05 else 0)
            px = p + round(wave * math.sin(2 * math.pi * t / 18_000_000) * 4) / 4
            out.append(Tick("ES", t, px, rng.randint(1, 20), rng.choice((-1, 1))))
    return out


# ---- the mapping by hand: 2-minute bars, 1-hour bars, an EMA of 2 --------------------------------------------------------

HAND = r"""
const M = 60e3, t0 = D.t0, bars = [], h = [], hEnd = [];
for (let i = 0; i < 90; i++) bars.push({ t: t0 + i * 2 * M, o: 100 + i, h: 101 + i, l: 99 + i, c: 100 + i, v: 10, d: 1 });
const ends = bars.map((b) => b.t + 2 * M);
for (let k = 0; k < 3; k++) {
  const p = bars.filter((b) => b.t >= t0 + k * 3600e3 && b.t < t0 + (k + 1) * 3600e3);
  h.push({ t: t0 + k * 3600e3, o: p[0].o, h: Math.max(...p.map((b) => b.h)), l: Math.min(...p.map((b) => b.l)), c: p.at(-1).c, v: 300, d: 30 });
  hEnd.push(t0 + (k + 1) * 3600e3);
}
const ema = (wait) => new IndHtf(() => indRunner(indClean({ type: 'ema', len: 2 })), wait);
const at = (wait, now) => indHtfAll(ema(wait), bars, ends, h, hEnd, now).map((v) => v[0] ?? null);
// the forming last bar (11:58) at 11:59 and at 12:00, and the forming 10:58 bar at 10:59 and at 11:00 (the hours
// opened by then: a live chart's)
const forming = (wait, n, now) => {
  const k = h.filter((x) => x.t < now).length;
  return indHtfAll(ema(wait), bars.slice(0, n), ends.slice(0, n), h.slice(0, k), hEnd.slice(0, k), now).at(-1)[0] ?? null;
};
console.log(JSON.stringify({ on: at(true, Infinity), off: at(false, Infinity),
  live: [forming(true, 90, t0 + 179 * M), forming(true, 90, t0 + 180 * M), forming(true, 60, t0 + 119 * M), forming(false, 60, t0 + 119 * M),
    forming(true, 60, t0 + 120 * M)] }));
"""


@needs_node
def test_by_hand_the_value_steps_at_the_chart_bar_that_ends_with_the_hour(tmp_path):
    """Wait for timeframe closes on: every 2-minute bar shows the EMA of the last hour closed by its own close, so the
    10:58 bar (ending at 11:00) shows the 10:00 hour's and the bars before it the 9:00 hour's; none before the first
    hour closes. Off: the forming hour's EMA as of each bar's close, from the 2-minute bars so far (the open of the
    first, the highest high, the lowest low, this bar's close), which at the hour's last bar is the closed hour's.
    Live, the forming 10:58 bar shows the 9:00 hour until 11:00, then the 10:00 hour."""
    t0 = ms(2026, 11, 17, 9)
    out = run(HAND, {"t0": t0}, tmp_path)
    on, off = out["on"], out["off"]
    k = 2 / 3   # EMA(2): x * 2/3 + previous / 3, from the first close
    h9, h10 = 129, 159 * k + 129 * (1 - k)
    h11 = 189 * k + h10 * (1 - k)
    assert on[:29] == [None] * 29 and on[29:59] == [h9] * 30 and on[59:89] == [pytest.approx(h10)] * 30 and on[89] == pytest.approx(h11)
    # off: the forming hour's EMA, the close so far stepped from the hour before
    assert off[0] == 100 and off[28] == 128 and off[29] == h9
    assert off[30] == pytest.approx(130 * k + h9 * (1 - k)) and off[58] == pytest.approx(158 * k + h9 * (1 - k)) and off[59] == pytest.approx(h10)
    assert off[89] == pytest.approx(h11)
    assert out["live"] == [pytest.approx(h10), pytest.approx(h11), h9, pytest.approx(159 * k + h9 * (1 - k)), pytest.approx(h10)]


# ---- what each chart bar sees: sessions, RTH, holidays, early closes, and none of the trades after its close ------------

def first_after(chart: list[dict], htf: list[dict], mins: list[Bar], spec: str, tf: str, rth: bool) -> list[int]:
    """For each chart bar, how many bars of tf hold only minutes it or the bars before it hold: from the data alone (a bar
    of tf is closed for a chart bar once the chart bar holding its last minute is complete)."""
    def last_minutes(spec_, bars):
        s = make_series(parse_spec(spec_), 0.25, 2, 200_000, RTH, studies=False, rth_only=rth, group="equity")
        last = {}
        for m in mins:
            got = s.on_bar(m)
            if got:
                last[got[-1].t] = m.t
        return [last[b["t"]] for b in bars]
    ch, hl = last_minutes(spec, chart), last_minutes(tf, htf)
    out, k = [], 0
    for lc in ch:
        while k < len(hl) and hl[k] <= lc:
            k += 1
        out.append(k)
    return out


SEEN = r"""
const out = {};
for (const job of D.jobs) { load(job); out[job.name] = seen(job.tf); }
console.log(JSON.stringify(out));
"""


@needs_node
def test_each_chart_bar_sees_the_bars_closed_by_its_close_on_eth_rth_and_holidays(tmp_path):
    """A bar of the higher timeframe counts from the chart bar holding its last minute: as the data says (the server's
    bars, built as each timeframe's chart). On Globex hours the 15:00 hour and the 13:00 4-hour bar close with the
    15:58 bar (the 16:00 close); Thanksgiving's halt (12:00 CT) closes the 11:00 hour and the day; Friday's 12:15
    close closes the 12:00 hour at the 12:14 bar, and the 1D bar holding Thursday's short session (Friday's, as CME's
    daily bars fold a halt's session) with it; the week with Friday. On an RTH chart the hours count from 08:30 and
    the day ends at 15:00 (12:15 on Friday). A 3-minute chart with 5-minute bars: a 3-minute bar holding a 5-minute
    close counts it."""
    mins = minutes(ms(2026, 11, 22, 17), ms(2026, 12, 4, 16))   # to a Friday close: the last week complete too
    jobs, want = [], {}
    for spec, tf, rth in [("2m", "1h", False), ("2m", "4h", False), ("2m", "1D", False), ("2m", "1W", False), ("2m", "15m", False),
                          ("2m", "1h", True), ("2m", "1D", True), ("3m", "5m", False), ("15m", "1h", True), ("1h", "1D", False)]:
        chart, htf = build(spec, mins, rth), build(tf, mins, rth)
        name = f"{spec}-{tf}-{'rth' if rth else 'eth'}"
        jobs.append({"name": name, "bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf}, "tf": tf})
        want[name] = first_after(chart, htf, mins, spec, tf, rth)
    out = run(SEEN, {"holidays": holidays(), "jobs": jobs}, tmp_path)
    for job in jobs:
        got, w = out[job["name"]], want[job["name"]]
        bad = [(i, datetime.fromtimestamp(job["bars"][i]["t"] / 1000, CT).strftime("%a %H:%M"), g, x) for i, (g, x) in enumerate(zip(got, w)) if g != x]
        assert not bad, (job["name"], bad[:6])
        assert len(set(got)) >= 3, job["name"]   # (two weeks: none, then each)
    # the cases named above, by time
    eth = {datetime.fromtimestamp(b["t"] / 1000, CT): k for b, k in zip(jobs[0]["bars"], out["2m-1h-eth"])}
    fri = date(2026, 11, 27)
    assert eth[datetime(2026, 11, 27, 12, 14, tzinfo=CT)] == eth[datetime(2026, 11, 27, 12, 12, tzinfo=CT)] + 1   # the 12:00 hour at 12:14
    assert eth[datetime(2026, 11, 26, 11, 58, tzinfo=CT)] == eth[datetime(2026, 11, 26, 11, 56, tzinfo=CT)] + 1   # Thursday's halt
    d1 = {datetime.fromtimestamp(b["t"] / 1000, CT): k for b, k in zip(jobs[2]["bars"], out["2m-1D-eth"])}
    assert d1[datetime(2026, 11, 27, 12, 14, tzinfo=CT)] == d1[datetime(2026, 11, 27, 12, 12, tzinfo=CT)] + 1   # Friday's day bar at 12:14
    assert d1[datetime(2026, 11, 26, 11, 58, tzinfo=CT)] == d1[datetime(2026, 11, 26, 11, 56, tzinfo=CT)]   # Thursday's: none (folded into Friday's)
    assert fri.weekday() == 4


# ---- no lookahead, no repaint: a chart bar's value as the live chart showed it, whatever comes after ----------------------

CUTS = r"""
// the copies on the whole history, then on the history up to each cut (a live chart then: its forming bar as of the
// clock), and in bar replay at that clock with every bar of the higher timeframe given: each bar the same as before
const out = { checked: 0, bad: [] };
const cfgs = D.cfgs;
load(D.full);
const full = cfgs.map((c) => draw(c).vals);
for (const cut of D.cuts) {
  for (const [mode, job] of [['live', cut.live], ['replay', { ...D.full, bars: cut.live.bars.slice(0, cut.n), at: cut.at, now: undefined }]]) {
    load(job);
    cfgs.forEach((c, j) => {
      const v = draw(c).vals, n = mode === 'live' ? cut.closed : cut.n;
      for (let i = 0; i < n; i++) {
        out.checked += 1;
        if (!same(v[i], full[j][i])) { out.bad.push([mode, cut.at, JSON.stringify(c), i, v[i], full[j][i]]); break; }
      }
    });
  }
}
console.log(JSON.stringify(out));
"""


def cut_jobs(spec, tf, mins_or_ticks, at_list, rth=False, kind="time", times=None):
    """The history up to each cut time: the chart's and the higher timeframe's bars built from the minutes (or trades)
    before it, the number of chart bars closed then (a time bar ending by it; a tick, volume or range bar that another
    followed), and the bars complete by it (for bar replay at that clock)."""
    full = {"bars": build(spec, mins_or_ticks, rth), "spec": spec, "kind": kind, "rth": rth, "htf": {tf: build(tf, mins_or_ticks, rth)}}
    step = parse_spec(spec).size * 1000
    cuts = []
    for at in at_list:
        before = [m for m in mins_or_ticks if (m.ts if isinstance(m, Tick) else m.t + MIN - 1) < at]
        bars = build(spec, before, rth)
        if kind == "time":
            closed = sum(1 for b in bars if b["t"] + step <= at)
            n = closed
        else:
            closed = max(0, len(bars) - 1)
            n = closed
        cuts.append({"at": at, "closed": closed, "n": n,
                     "live": {"bars": bars, "spec": spec, "kind": kind, "rth": rth, "htf": {tf: build(tf, before, rth)}, "now": at}})
    return {"full": full, "cuts": cuts}


def all_types():
    """Every standard indicator at its defaults, and a few with TradingView's inputs."""
    from test_ta import (
        calc_configs,  # noqa: F401  (the same settings the formula tests use)
    )
    out = [{"type": t} for t in ["ema", "sma", "wma", "hma", "vwma", "dema", "tema", "smma", "boll", "kelt", "donch", "rsi", "macd", "stoch",
                                 "stochrsi", "willr", "cci", "mom", "roc", "adx", "atr", "psar", "supertrend", "ichimoku", "obv", "mfi",
                                 "volma", "rvol", "cvd", "pivots", "camarilla", "linreg", "cot",
                                 "kama", "macross", "squeeze", "chop", "bbw", "aroon", "cmf", "adl", "delta", "swing", "zigzag"]]
    out += [{"type": "pivots", "ma": {"kind": k}} for k in ("fib", "woodie", "demark")]
    out += [{"type": "kelt", "len": 20, "mult": 2, "src": "close", "ma": {"basis": "ema", "bands": "atr"}},
            {"type": "rsi", "len": 14, "smooth": 14, "ma": {"smooth": "bb"}}, {"type": "ema", "len": 20, "src": "hl2"}]
    return out


@needs_node
@pytest.mark.parametrize("wait", [True, False])
def test_no_chart_bar_ever_sees_what_comes_after_its_close(tmp_path, wait):
    """Every indicator on 1-hour bars over a 2-minute chart: with only the history up to a moment (the chart live then,
    its last bar forming; and in bar replay at that clock, with every 1-hour bar the server has, those to come too),
    each chart bar shows what it shows with the whole history. Cuts on a bar's close, inside a bar, on the hour, at
    Friday's 12:15 close and in the first minutes of a session."""
    mins = minutes(ms(2026, 11, 23, 17), ms(2026, 11, 28, 0), seed=5)
    cuts = [ms(2026, 11, 24, 10, 0), ms(2026, 11, 24, 10, 58), ms(2026, 11, 24, 11, 5), ms(2026, 11, 25, 15, 59),
            ms(2026, 11, 25, 16, 0), ms(2026, 11, 25, 17, 3), ms(2026, 11, 27, 12, 15), ms(2026, 11, 26, 11, 31)]
    data = cut_jobs("2m", "1h", mins, cuts)
    data["cfgs"] = [{**c, "tf": "1h", "wait": wait} for c in all_types()]
    data["holidays"], data["cot"] = holidays(), COT
    out = run(CUTS, data, tmp_path)
    assert not out["bad"], out["bad"][:3]
    assert out["checked"] > 100_000


COT = [{"t": ms(2026, 11, 3, 14, 30), "comm": -120000, "large": 90000, "small": 30000},
       {"t": ms(2026, 11, 10, 14, 30), "comm": -110000, "large": 85000, "small": 25000},
       {"t": ms(2026, 11, 24, 14, 30), "comm": -100000, "large": 80000, "small": 20000}]


@needs_node
@pytest.mark.parametrize("spec,tf", [("150t", "15m"), ("4r", "1h"), ("1500v", "15m")])
def test_tick_range_and_volume_charts_map_by_time_with_no_lookahead(tmp_path, spec, tf):
    """A tick, range or volume bar closes when the next one opens: it sees the bars of tf closed by then, never one
    holding a trade after its own last trade (each counted one's last trade is before the next chart bar opens, and
    every one closed by then is counted). With only the trades up to a moment (the chart live then), each closed bar
    shows what it shows with every trade."""
    tk = ticks(ms(2026, 11, 24, 7), ms(2026, 11, 24, 13))
    chart, htf = build(spec, tk), build(tf, tk)
    kind = {"t": "tick", "r": "range", "v": "volume"}[spec[-1]]
    out = run(SEEN, {"holidays": holidays(), "jobs": [{"name": "x", "bars": chart, "spec": spec, "kind": kind, "htf": {tf: htf}, "tf": tf}]}, tmp_path)
    seen = out["x"]
    s = make_series(parse_spec(tf), 0.25, 2, 200_000, RTH, studies=False, group="equity")
    last = {}
    for t in tk:
        for b in s.on_tick(t):
            last[b.t] = t.ts
    hl = [last[b["t"]] for b in htf]
    ends = [b["t"] + parse_spec(tf).size * 1000 for b in htf]
    for i in range(len(chart) - 1):
        nxt = chart[i + 1]["t"]
        assert all(hl[k] < nxt for k in range(seen[i])), i   # nothing after it
        assert seen[i] == sum(1 for e in ends if e <= nxt), i   # every one closed by the next bar's open
    assert len(set(seen)) > 5
    data = cut_jobs(spec, tf, tk, [ms(2026, 11, 24, 9, 0) + 7_300, ms(2026, 11, 24, 10, 0), ms(2026, 11, 24, 11, 37) + 400], kind=kind)
    data["cfgs"] = [{"type": t, "tf": tf, "wait": w} for t in ("rsi", "ema", "boll", "atr", "vwma", "macd") for w in (True, False)]
    data["holidays"] = holidays()
    got = run(CUTS.replace("['replay', { ...D.full, bars: cut.live.bars.slice(0, cut.n), at: cut.at, now: undefined }]", ""), data, tmp_path)
    assert not got["bad"], got["bad"][:3]
    assert got["checked"] > 1000


# ---- every indicator on a higher timeframe is that timeframe's chart's ------------------------------------------------------

SAME = r"""
// each copy on that timeframe's own chart (its bars), and on the chart with that timeframe: at each chart bar, the value
// of the last bar of it closed by then (Wait on, and at the bar that ends with it Wait off too)
const out = { bad: [], checked: 0, partial: [] };
for (const c of D.cfgs) {
  load({ bars: D.htf, spec: D.tf, rth: D.rth });
  const own = draw(c).vals;
  load(D.chart);
  const k = seen(D.tf);
  for (const wait of [true, false]) {
    const v = draw({ ...c, tf: D.tf, wait }).vals;
    v.forEach((x, i) => {
      if (!wait && (i === 0 || k[i] === k[i - 1])) return;   // (off: the forming bar's between closes)
      const want = k[i] ? own[k[i] - 1] : IND_NONE;
      out.checked += 1;
      if (!same(x, want)) out.bad.push([JSON.stringify(c), wait, i, x, want]);
    });
    if (!wait) out.partial.push(D.probe.map((i) => v[i]));   // the forming bar's values (ta.py's, below)
  }
}
out.k = seen(D.tf);
console.log(JSON.stringify(out));
"""


def configs_all():
    return [c for c in all_types()]


@needs_node
@pytest.mark.parametrize("spec,tf,rth", [("2m", "1h", False), ("5m", "4h", False), ("3m", "15m", True), ("30m", "1D", False)])
def test_every_indicator_on_a_higher_timeframe_is_that_timeframes_charts(tmp_path, spec, tf, rth):
    """All 33 (and TradingView's Keltner, RSI with Bollinger Bands, an EMA of hl2): on a chart with a higher timeframe,
    each bar shows what that timeframe's own chart shows at its last bar closed by then, exactly (the same bars from the
    server, the same formulas), Wait on; at each bar that ends with one, Wait off too. And the server's formulas (ta.py,
    which indicator alerts run) on that timeframe's bars give the chart's values: at each close, and the forming bar's
    with Wait off (the bar built from the chart's bars so far, as an intrabar alert's forming bar)."""
    mins = minutes(ms(2026, 11, 16, 17), ms(2026, 11, 28, 0), seed=9)
    chart, htf = build(spec, mins, rth), build(tf, mins, rth)
    probe = list(range(len(chart) - 200, len(chart), 7))
    cfgs = configs_all()
    out = run(SAME, {"holidays": holidays(), "cot": COT, "chart": {"bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf}}, "htf": htf, "tf": tf,
                     "rth": rth, "cfgs": cfgs, "probe": probe}, tmp_path)
    assert not out["bad"], out["bad"][:3]
    assert out["checked"] > len(cfgs) * len(chart)
    # ta.py: the server's values on those bars (indicator alerts), at each close and for the forming bar
    k = out["k"]
    for c, part_vals in zip(cfgs, out["partial"]):
        if c["type"] not in ta.IND:
            continue   # cumulative delta and COT: no alerts
        own = py_on(htf, c)
        width = len(ta.IND[c["type"]]["lines"])
        for i, got in zip(probe, part_vals):
            want = py_forming(htf, chart, k, i, c)
            assert close_all(got[:width], want[:width]), (c, i, got, want)
        assert own, c


def py_params(c):
    params = {k: c.get(k, dv) for k, dv, *_ in ta.IND[c["type"]]["params"]}
    params.update(ta.clean_calc(c["type"], c, c["type"]))
    return params


def py_on(bars, c):
    r = ta.runner(c["type"], py_params(c), "equity")
    return [r.step(SimpleNamespace(**b), True) for b in bars]


def py_forming(htf, chart, k, i, c):
    """ta.py's value for chart bar i with Wait off: the closed bars of the higher timeframe it sees, then the forming one
    built from the chart's bars in it so far (after the one that ended the bar before), a step not kept: an intrabar
    alert's forming bar. At a bar that ends with one: that one's value."""
    r = ta.runner(c["type"], py_params(c), "equity")
    v = None
    for b in htf[:k[i]]:
        v = r.step(SimpleNamespace(**b), True)
    j = i
    while j > 0 and k[j - 1] == k[i]:
        j -= 1
    if j == i:   # it ends with one
        return v
    part = chart[j + 1:i + 1]
    bar = SimpleNamespace(t=htf[k[i]]["t"], o=part[0]["o"], h=max(b["h"] for b in part), l=min(b["l"] for b in part), c=part[-1]["c"],
                          v=sum(b["v"] for b in part), d=sum(b["d"] for b in part))
    return r.step(bar, False)


def close_all(a, b) -> bool:
    if len(a) != len(b):
        a, b = list(a) + [None] * (len(b) - len(a)), list(b) + [None] * (len(a) - len(b))
    for x, y in zip(a, b):
        if x is None or y is None:
            if not (x is None and y is None):
                return False
        elif abs(x - y) > 1e-9 * max(1, abs(x), abs(y)):
            return False
    return True


# ---- the copy's record: old ones load unchanged, the timeframe and wait kept, the name ----------------------------------------

RECORD = r"""
const old = indsFrom([{ type: 'rsi', color: null, len: 14, smooth: 3 }, { type: 'ema', color: '#ff00ff', len: 21 }]);
const kept = indClean({ type: 'rsi', len: 14, smooth: 3, tf: '1h', wait: false, id: 'a' });
const waitOn = indClean({ type: 'rsi', len: 14, smooth: 3, tf: '1h', wait: true });
const bad = [indClean({ type: 'rsi', tf: '30s' }), indClean({ type: 'rsi', tf: '1h', wait: 'no' }), indClean({ type: 'rsi', wait: false })];
console.log(JSON.stringify({ old, kept, waitOn, bad, titles: [indTitle(kept), indTitle(old[0])],
  tfs: [indTfOf(kept, '2m', 'time'), indTfOf(kept, '1h', 'time'), indTfOf(kept, '60m', 'time'), indTfOf(kept, '4h', 'time'), indTfOf(kept, '2000t', 'tick'),
    indTfOf({ type: 'rsi', tf: '1M' }, '1W', 'time'), indTfOf({ type: 'rsi', tf: '1W' }, '1D', 'time'), indTfOf({ type: 'rsi', tf: '1D' }, '2D', 'time')],
  choices: [indTfChoices('2m', 'time'), indTfChoices('4h', 'time'), indTfChoices('1D', 'time'), indTfChoices('1M', 'time'), indTfChoices('16r', 'range'),
    indTfChoices('30s', 'time')] }));
"""


@needs_node
def test_a_copys_record_keeps_its_timeframe_and_old_ones_load_unchanged(tmp_path):
    """A copy saved before has no timeframe: it loads as it was (the chart's bars; the drawing held to main's by
    test_ind_style.py). The timeframe is kept with Wait off only when off (on is the default); a timeframe the app
    can't build (seconds), or a wait with no timeframe, is dropped. Named "RSI 14 3 · 1h". The timeframe works above the chart's
    (any on tick, volume, range and Renko charts: by time), as the chart's own when it is the same, and is refused below
    it, saying why."""
    out = run(RECORD, {}, tmp_path)
    assert all("tf" not in c and "wait" not in c for c in out["old"])
    assert out["kept"]["tf"] == "1h" and out["kept"]["wait"] is False and "wait" not in out["waitOn"] and out["waitOn"]["tf"] == "1h"
    assert ["tf" in c or "wait" in c for c in out["bad"]] == [False, True, False] and "wait" not in out["bad"][1]
    assert out["titles"] == ["RSI 14 3 · 1h", "RSI 14 3"]
    assert out["tfs"][:5] == [{"tf": "1h"}, {"tf": None}, {"tf": None}, {"tf": None, "why": "1h is below this chart's 4h: pick 4h or higher, or Chart"},
                              {"tf": "1h"}]
    assert out["tfs"][5:] == [{"tf": "1M"}, {"tf": "1W"}, {"tf": None, "why": "1D is below this chart's 2D: pick 2D or higher, or Chart"}]
    assert out["choices"] == [["3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"], ["1D", "1W", "1M"], ["1W", "1M"], [],
                              ["1m", "2m", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"],
                              ["1m", "2m", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"]]


DRAWN = r"""
load(D.job);
const a = draw({ type: 'rsi', tf: '1h' }), b = draw({ type: 'rsi', tf: '1h', wait: false }), e = draw({ type: 'ema', len: 20, tf: '15m' });
const r4 = (() => { load({ ...D.job, spec: '4h' }); const x = draw({ type: 'rsi', tf: '1h' }); x.legend = indParts(x); return x; })();
load(D.job);
const lr = draw({ type: 'linreg', len: 10, tf: '1h' }), ich = draw({ type: 'ichimoku', tf: '1h' });
console.log(JSON.stringify({ steps: [a, b, e].map((x) => x.plots.map((p) => p.s.o.lineType ?? 0)), legend: [indParts(a), r4.legend].map((p) => p.map(([t]) => t)),
  r4: r4.vals.filter((v) => v.length).length, lrPts: lr.plots[0].s.data.length, lrLast: lr.plots[0].s.data.at(-1), lrFirst: lr.plots[0].s.data[0],
  ichLag: ich.plots.find((p) => p.lagging).s.data.length, ichState: (({ shift, ia, ib }) => ({ shift, ia, ib }))(ichimokuState(ich)),
  bars: S.bars.length, last: S.bars.at(-1).t }));
"""


@needs_node
def test_how_a_copy_on_a_higher_timeframe_draws(tmp_path):
    """Its lines as steps with Wait on (each bar holds the closed bar's value), plain lines with it off; its legend "RSI
    14 3 · 1h" with its values; on a 4h chart a 1h copy draws nothing and says why. The regression channel's line runs
    through its last 10 hours' closes (from the bar ending the first of them to the bar ending the last); Ichimoku
    draws its lines and cloud as of each bar, not ahead (its bars are hours) and no lagging line."""
    mins = minutes(ms(2026, 11, 23, 17), ms(2026, 11, 25, 12), seed=4)
    job = {"bars": build("2m", mins), "spec": "2m", "htf": {"1h": build("1h", mins), "15m": build("15m", mins)}}
    out = run(DRAWN, {"holidays": holidays(), "job": job}, tmp_path)
    assert out["steps"] == [[1, 1], [0, 0], [1]]   # RSI and its Avg (the lines its settings draw), the EMA
    assert out["legend"][0][0] == "RSI 14 3 · 1h" and len(out["legend"][0]) == 3
    assert out["legend"][1] == ["RSI 14 3 · 1h", "1h is below this chart's 4h: pick 4h or higher, or Chart"] and out["r4"] == 0
    # the regression channel: 10 hours of 2-minute bars (the last hour's bars after the last close not drawn with Wait on)
    assert 9 * 30 <= out["lrPts"] <= 10 * 30 + 1
    assert out["ichLag"] == 0 and out["ichState"] == {"shift": 0, "ia": 2, "ib": 3}


# ---- the Indicators dialog's Timeframe and Wait for timeframe closes -----------------------------------------------------

DIALOG = r"""
const fresh = indClean({ type: 'rsi', id: 'a1', v: 2, color: '#123456' }), on1h = indClean({ ...fresh, tf: '1h', wait: false });
const v = indStdValues(fresh), v1 = indStdValues(on1h), names = (c) => indSchema(c).map((x) => x.name);
const rows = (c) => indSchema(c).filter((x) => x.name === 'tf' || x.name === 'wait');
S.spec = '2m';
const at2m = rows(fresh);
S.spec = '4h';
const at4h = rows(on1h);
S.spec = '16r';
const atRange = rows(fresh)[0].choices;
S.spec = '2m';
console.log(JSON.stringify({ v: [v.tf, v.wait], v1: [v1.tf, v1.wait], names: names(fresh), keys: Object.keys(v),
  back: [indRecord(fresh, { ...v, tf: '15m', wait: false }), indRecord(fresh, { ...v, tf: '15m', wait: true }), indRecord(on1h, { ...v1, tf: 'Chart' }),
    indRecord(on1h, v1)],
  at2m, at4h, atRange }));
"""


@needs_node
def test_the_dialog_has_timeframe_and_wait_at_the_end_of_the_inputs(tmp_path):
    """Timeframe (Chart, or a timeframe above the chart's: any on a range chart) and Wait for timeframe closes (on), as
    TradingView's, after the inputs; read from the copy and back (wait kept only when off, Chart: none). On a 4h chart a
    copy on 1h still lists its 1h, and the row says why it draws nothing."""
    out = run(DIALOG, {}, tmp_path, extra=["IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indHasTags", "indSchema",
                                            "indStdValues", "indFresh", "indRecord", "IND_PREC", "IND_TF_NOTE", "IND_WAIT_NOTE", "indTfRows"])
    assert out["v"] == ["Chart", True] and out["v1"] == ["1h", False]
    assert out["names"] == out["keys"] and out["names"].index("tf") == out["names"].index("bbDev") + 1 and out["names"][out["names"].index("tf") + 1] == "wait"
    a, b, c, d = out["back"]
    assert (a["tf"], a["wait"]) == ("15m", False) and b["tf"] == "15m" and "wait" not in b and "tf" not in c and "wait" not in c
    assert (d["tf"], d["wait"]) == ("1h", False)
    tf, wait = out["at2m"]
    assert tf["choices"] == ["Chart", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"] and tf["group"] == "Inputs"
    assert wait["type"] == "bool" and wait["label"] == "Wait for timeframe closes"
    assert out["at4h"][0]["choices"] == ["Chart", "1D", "1W", "1M", "1h"] and "below this chart's 4h" in out["at4h"][0]["description"]
    assert out["atRange"][1:] == ["1m", "2m", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"]


# ---- an alert from a copy on a higher timeframe watches it -----------------------------------------------------------------

ALERT = r"""
const go = (c, spec = '2m') => {
  S.spec = spec; S.indCfg = [c]; $('#al-src').value = `i:${c.type}`; setOn('close'); dlg.edit = null;
  indDlgDefaults(c.type, c);
  return { spec: $('#al-ispec').value, on: dlg.on, note: dlg.inote };
};
const out = { on: go(indClean({ type: 'rsi', id: 'a', tf: '1h' })), off: go(indClean({ type: 'rsi', id: 'a', tf: '15m', wait: false })),
  week: go(indClean({ type: 'rsi', id: 'a', tf: '1W' })), chart: go(indClean({ type: 'rsi', id: 'a' })),
  month: go(indClean({ type: 'rsi', id: 'a', tf: '1M', wait: false }), '1D'), weekChart: go(indClean({ type: 'rsi', id: 'a' }), '1W'),
  twoWeeks: go(indClean({ type: 'rsi', id: 'a' }), '2W'),
  below: go(indClean({ type: 'rsi', id: 'a', tf: '1h' }), '4h'), tick: go(indClean({ type: 'rsi', id: 'a', tf: '1h' }), '2000t') };
$('#al-ispec').value = '15m'; indSpecNote(); out.moved = dlg.inote;
S.spec = '2m';
out.chan = make(indClean({ type: 'boll', id: 'b', len: 20, dev: 2, tf: '1h' }), 'enter');
out.chanOn = dlg.on;
out.chanOff = make(indClean({ type: 'boll', id: 'b', len: 20, dev: 2, tf: '1h', wait: false }), 'exit');
out.chanOffOn = dlg.on;
console.log(JSON.stringify(out));
"""


@needs_node
def test_add_alert_from_a_copy_on_a_higher_timeframe_watches_that_timeframe(tmp_path):
    """From an RSI on 1h with Wait for timeframe closes: the alert watches 1-hour bars on Bar close (when the chart's
    line steps) and says so; with it off, Intrabar (the forming bar's value with each trade, as the line moves). A
    copy on 1W: 1-week bars on Bar close, the copy's own (its 1M twin: 1-month bars, Intrabar with Wait off). On a 4h chart a 1h copy
    draws nothing, so its alert starts as the chart's. On a tick chart the copy's 1h. Entering and Exiting channel from
    a Bollinger copy on 1h: the price against its upper and lower lines on 1-hour bars, which the server keeps."""
    from test_ind_channel_web import DLG, PARSE32
    from test_ind_channel_web import PARTS as DLG_PARTS

    from chartsrv import ind_alerts
    out = run(PARSE32 + DLG + ALERT, {}, tmp_path, extra=[p for p in DLG_PARTS if p not in PARTS] + ["htfAlertNote"], base=False)
    assert out["on"]["spec"] == "1h" and out["on"]["on"] == "close"
    assert out["on"]["note"] == ("This copy is on 1-hour bars with Wait for timeframe closes on, so the alert watches 1-hour bars and starts on "
                                 "Bar close: it checks as each one closes, when the chart's line steps.")
    assert out["off"]["spec"] == "15m" and out["off"]["on"] == "bar" and "starts on Intrabar" in out["off"]["note"]
    assert out["week"] == {"spec": "1W", "on": "close", "note": ("This copy is on 1-week bars with Wait for timeframe closes on, so the alert watches "
                                                                 "1-week bars and starts on Bar close: it checks as each one closes, when the chart's line steps.")}
    assert out["month"]["spec"] == "1M" and out["month"]["on"] == "bar" and "watches 1-month bars and starts on Intrabar" in out["month"]["note"]
    assert out["weekChart"] == {"spec": "1W", "on": "close", "note": ""} and out["twoWeeks"]["spec"] == "1W" and "This chart has 2-week bars" in out["twoWeeks"]["note"]
    assert out["chart"] == {"spec": "2m", "on": "close", "note": ""}
    assert out["below"]["spec"] == "4h" and out["below"]["note"] == ""
    assert out["tick"]["spec"] == "1h" and out["tick"]["on"] == "close"
    assert out["moved"] == "This copy is on 1-hour bars with Wait for timeframe closes on. This alert watches 15-minute bars, not the copy's."
    ch, off = out["chan"], out["chanOff"]
    assert ch["spec"] == "1h" and out["chanOn"] == "close" and ch["a"] == {"ind": "price"} and ch["direction"] == "enter"
    assert ch["b"] == {"ind": "boll", "line": "upper", "len": 20, "dev": 2} and ch["c"] == {"ind": "boll", "line": "lower", "len": 20, "dev": 2}
    assert off["spec"] == "1h" and out["chanOffOn"] == "bar"
    for b in (ch, off):
        kept = ind_alerts.clean_params(b["a"], b["b"], b["spec"], b["on"], b["direction"], b.get("rth", False), b["c"])
        assert kept["spec"] == "1h" and kept["b"]["line"] == "upper" and kept["c"]["line"] == "lower"


# ---- the server's alert on that timeframe fires on the values the chart shows -------------------------------------------

ALERT_VALUES = r"""
load(D.chart);
const k = seen('1h'), rsi = (wait) => draw({ type: 'rsi', len: 14, smooth: 3, tf: '1h', wait }).vals.map((v) => v[0] ?? null);
const boll = draw({ type: 'boll', len: 20, dev: 2, tf: '1h' }).vals.map((v) => [v[0] ?? null, v[2] ?? null]);
console.log(JSON.stringify({ k, on: rsi(true), off: rsi(false), boll }));
"""


@needs_node
def test_an_alert_on_the_copys_timeframe_fires_on_the_values_the_chart_shows(tmp_path, monkeypatch):
    """RSI 14 on 1h over a 2-minute chart, and the server's alert on 1-hour bars (ind_alerts, ta.py), fed the same trades
    one by one: with Wait on, each hour's RSI at its close is the chart's at the bar ending with it, and an alert for RSI
    crossing 50 on Bar close fires at exactly the hours the chart's line crosses 50; with Wait off, the alert's
    intrabar value at each chart bar's last trade is the chart's value for that bar. Entering channel (the price into
    Bollinger(20,2) on 1h, Bar close) fires at the hours where the chart's price at the hour's close is inside its lines
    and was outside at the hour before."""
    from test_ind_alerts import _alert, _engine

    from chartsrv import ind_alerts as ia
    tk = ticks(ms(2026, 11, 23, 17), ms(2026, 11, 25, 16), seed=21, wave=12)
    chart, htf = build("2m", tk), build("1h", tk)
    out = run(ALERT_VALUES, {"holidays": holidays(), "chart": {"bars": chart, "spec": "2m", "htf": {"1h": htf}}}, tmp_path)
    k, on, off, boll = out["k"], out["on"], out["off"], out["boll"]
    ends = [i for i in range(1, len(chart)) if k[i] != k[i - 1]]   # the chart bars that end with an hour
    hour_rsi = {htf[k[i] - 1]["t"]: on[i] for i in ends}
    # Wait off: the alert's intrabar value at the last trade of each chart bar
    s, line, done, got = make_series(parse_spec("1h"), 0.25, 2, 10_000, studies=False, group="equity"), \
        ia.Line({"ind": "rsi", "line": "rsi", "len": 14, "smooth": 3}, "equity"), 0, {}
    bar_end = {b["t"] + 120_000: i for i, b in enumerate(chart)}
    nxt_end = iter(sorted(bar_end))
    end = next(nxt_end)
    for j, t in enumerate(tk):
        s.on_tick(t)
        nxt = tk[j + 1].ts if j + 1 < len(tk) else float("inf")
        while end is not None and t.ts < end <= nxt:   # this trade is the last before chart bar's close
            bars = list(s.bars)
            while done < len(bars) - 1:
                line.step(bars[done])
                done += 1
            got[bar_end[end]] = line.step(ia._Now(bars[-1], t.price), False)
            end = next(nxt_end, None)
    checked = [i for i in got if i < len(chart) - 1 and off[i] is not None]
    assert len(checked) > 900   # (RSI from its 14th hour on)
    bad = [(i, got[i], off[i]) for i in checked if abs(got[i] - off[i]) > 1e-9]
    assert not bad, bad[:5]
    # Bar close: RSI crossing 50, and the price entering the Bollinger channel, on the server's engine
    eng = _engine(tmp_path, monkeypatch, "1h")
    cross = _alert(ia.clean_params({"ind": "rsi", "line": "rsi", "len": 14, "smooth": 3}, {"value": 50}, "1h", "close", "cross"), i=1)
    enter = _alert(ia.clean_params({"ind": "price"}, {"ind": "boll", "line": "upper", "len": 20, "dev": 2}, "1h", "close", "enter", False,
                                   {"ind": "boll", "line": "lower", "len": 20, "dev": 2}), i=2)
    fired = {1: [], 2: []}
    for t in tk:
        eng.on_tick(t)
        for a in (cross, enter):
            if eng.check(a, t):
                fired[a.id].append(eng.states[a.id].done_t)
    hours = sorted(hour_rsi)
    want_cross = [h for a, h in pairwise(hours) if hour_rsi[a] is not None and hour_rsi[h] is not None
                  and ((hour_rsi[a] <= 50 < hour_rsi[h]) or (hour_rsi[a] >= 50 > hour_rsi[h]))]
    inside = {htf[k[i] - 1]["t"]: boll[i][1] <= chart[i]["c"] <= boll[i][0] for i in ends if None not in boll[i]}
    want_enter = [h for a, h in pairwise(hours) if a in inside and h in inside and inside[h] and not inside[a]]
    assert len(want_cross) >= 3 and len(want_enter) >= 2, (len(want_cross), len(want_enter))
    assert fired[1] == want_cross and fired[2] == want_enter


# ---- the subscriptions: one per timeframe, on the chart's symbol and session ------------------------------------------------

FEED_RUN = r"""
const sent = [], send = (m) => sent.push(m), legend = () => {}, htfOlder = () => {};
var S = { bars: [], spec: '2m', kind: 'time', rth: true, symbol: 'ES', instruments: { ES: { calendar: 'equity', rth: ['08:30', '15:00'] } },
  holidays: {}, htf: {}, inds: [], indCfg: [], replay: null, ws: { readyState: 1 } };
const copy = (c) => indClean({ id: 'x1', v: 2, ...c });
S.indCfg = [copy({ type: 'rsi', tf: '1h' }), indClean({ type: 'ema', id: 'e', tf: '15m' }), indClean({ type: 'macd', id: 'm', tf: '1h' }), indClean({ type: 'sma', id: 's' })];
htfFeed();
const first = sent.splice(0);
S.htf['1h'].bars = [{ t: 1 }];
htfFeed();
const again = sent.splice(0);
S.ws = { readyState: 1 };
htfFeed();
const reconnect = sent.splice(0), kept = S.htf['1h'].bars.length;
S.rth = false;
htfFeed();
const eth = sent.splice(0);
S.indCfg = S.indCfg.filter((c) => c.tf !== '15m');
htfFeed();
const dropped = sent.splice(0);
console.log(JSON.stringify({ first, again, reconnect, kept, eth, dropped, left: Object.keys(S.htf) }));
"""


@needs_node
def test_each_timeframe_is_one_subscription_on_the_charts_symbol_and_session(tmp_path):
    """The copies on 1h (two) and 15m: one subscription each, for the chart's symbol and session (RTH here), asked once;
    a new connection asks again keeping the bars until its history comes; the other session asks anew; a timeframe no
    copy is on any more is dropped."""
    out = run(FEED_RUN, {}, tmp_path, extra=["htfFeed"], base=False)
    subs = [m for m in out["first"] if m["op"] == "sub"]
    assert sorted((m["spec"], m["rth"], m["symbol"]) for m in subs) == [("15m", True, "ES"), ("1h", True, "ES")]
    assert out["again"] == [] and len(out["reconnect"]) == 2 and out["kept"] == 1
    assert {m["op"] for m in out["eth"]} == {"sub", "unsub"} and all(m["rth"] is False for m in out["eth"] if m["op"] == "sub")
    assert [m["op"] for m in out["dropped"]] == ["unsub"] and out["left"] == ["1h"]


# ---- 1W and 1M: the alert watches the weekly and monthly bars the copy shows ------------------------------------------------

def slow_ticks(start: int, end: int, every_s: int, swing_days: float, seed: int) -> list[Tick]:
    """A trade every `every_s` seconds or so while the market is open, months of them: a random walk on the tick plus a
    swing of about 150 points every `swing_days` days, so a weekly or monthly RSI crosses its middle."""
    rng, p, out, t = random.Random(seed), 6800.0, [], start
    while t < end:
        t += rng.randint(every_s * 500, every_s * 1500)
        if sessions.is_open(t, "equity"):
            p += rng.choice((-1, 0, 1)) * 0.25
            px = p + round(150 * math.sin(2 * math.pi * t / (swing_days * 86_400_000)) * 4) / 4
            out.append(Tick("ES", t, px, rng.randint(1, 20), rng.choice((-1, 1))))
    return out


HTF_ALERT = r"""
load(D.chart);
const tf = D.tf, k = seen(tf), rsi = (wait) => draw({ type: 'rsi', len: 3, smooth: 3, tf, wait }).vals.map((v) => v[0] ?? null);
const boll = draw({ type: 'boll', len: 5, dev: 1, tf }).vals.map((v) => [v[0] ?? null, v[2] ?? null]);
console.log(JSON.stringify({ k, on: rsi(true), off: rsi(false), boll }));
"""


@needs_node
@pytest.mark.parametrize("tf,start,end,every,swing,seed", [
    ("1W", (2026, 5, 3, 17), (2026, 11, 30, 16), 900, 45, 5),      # 30 weeks: Memorial Day, July 3, Labor Day, Thanksgiving
    ("1M", (2025, 5, 4, 17), (2026, 11, 30, 16), 1800, 150, 7)])   # 19 months
def test_an_alert_on_1w_or_1m_fires_on_the_weekly_or_monthly_values_the_chart_shows(tmp_path, monkeypatch, tf, start, end, every, swing, seed):
    """An RSI 3 copy on 1W (on 1M) over a daily chart, and the server's alert on that timeframe's bars (ind_alerts, its
    weekly or monthly series as ensure() makes it: the instrument's holidays, a halt's session in the next day's bar),
    fed the same trades: with Wait for timeframe closes on, an alert for RSI crossing 50 on Bar close fires at exactly
    the weeks (months) where the chart's stepped line crosses 50; with it off, the alert's intrabar value at each chart
    bar's last trade is the chart's value for that bar. On 1W, Entering channel (the price into Bollinger(5,1), Bar
    close) fires at the weeks where the chart's price at the week's close is inside its lines and was outside at the
    week before. Not a daily stand-in: the values are the copy's."""
    from test_ind_alerts import _alert
    from test_review_fixes import build_market

    from chartsrv import ind_alerts as ia
    tk = slow_ticks(ms(*start), ms(*end), every, swing, seed)
    chart, htf = build("1D", tk), build(tf, tk)
    out = run(HTF_ALERT, {"holidays": holidays(), "tf": tf, "chart": {"bars": chart, "spec": "1D", "htf": {tf: htf}}}, tmp_path)
    k, on, off, boll = out["k"], out["on"], out["off"], out["boll"]
    ends = [i for i in range(1, len(chart)) if k[i] != k[i - 1]]   # the chart bars that end with a week (month)
    shown = {htf[k[i] - 1]["t"]: on[i] for i in ends}
    assert len(shown) >= (25 if tf == "1W" else 16)
    # Wait off: the alert's intrabar value at each chart bar's last trade, the server's series and formulas
    s, line, done, got = make_series(parse_spec(tf), 0.25, 2, 10_000, studies=False, group="equity"), \
        ia.Line({"ind": "rsi", "line": "rsi", "len": 3, "smooth": 3}, "equity"), 0, {}
    day = make_series(parse_spec("1D"), 0.25, 2, 10_000, studies=False, group="equity")   # which chart bar a trade is in:
    at = {b["t"]: i for i, b in enumerate(chart)}   # its bucket (a halt's session in the next trade date's bar)
    bar_of = [at[day.bucket(t.ts)] for t in tk]
    for j, t in enumerate(tk):
        s.on_tick(t)
        i = bar_of[j]
        if j + 1 < len(tk) and bar_of[j + 1] == i:
            continue   # not this chart bar's last trade
        bars = list(s.bars)
        while done < len(bars) - 1:
            line.step(bars[done])
            done += 1
        got[i] = line.step(ia._Now(bars[-1], t.price), False)
    checked = [i for i in got if i < len(chart) - 1 and off[i] is not None]
    assert len(checked) > (100 if tf == "1W" else 250)
    bad = [(i, got[i], off[i]) for i in checked if abs(got[i] - off[i]) > 1e-9]
    assert not bad, bad[:5]
    # Bar close, on the engine as the server runs it: the watch ensure() makes for a 1W (1M) alert on ES
    m, _ = build_market(tmp_path, monkeypatch)
    eng = ia.IndicatorAlerts(m)
    w = ia._Watch(make_series(parse_spec(tf), 0.25, 2, 3000, studies=False, group="equity"))
    w.ready.set()
    w.version = 1
    eng.watches[("ES", tf, False)] = w
    cross = _alert(ia.clean_params({"ind": "rsi", "line": "rsi", "len": 3, "smooth": 3}, {"value": 50}, tf, "close", "cross"), i=1)
    enter = _alert(ia.clean_params({"ind": "price"}, {"ind": "boll", "line": "upper", "len": 5, "dev": 1}, tf, "close", "enter", False,
                                   {"ind": "boll", "line": "lower", "len": 5, "dev": 1}), i=2)
    fired = {1: [], 2: []}
    shut = Tick("ES", ms(*end) + MIN, tk[-1].price, 0, 0)   # after the last close: the watchdog's check (on_shut)
    for t in [*tk, shut]:
        if t is not shut:
            eng.on_tick(t)
        for a in (cross, enter):
            if eng.check(a, t):
                fired[a.id].append(eng.states[a.id].done_t)
    closes = sorted(shown)
    want_cross = [h for a, h in pairwise(closes) if shown[a] is not None and shown[h] is not None
                  and ((shown[a] <= 50 < shown[h]) or (shown[a] >= 50 > shown[h]))]
    assert len(want_cross) >= 3, len(want_cross)
    assert fired[1] == want_cross
    if tf == "1W":
        inside = {htf[k[i] - 1]["t"]: boll[i][1] <= chart[i]["c"] <= boll[i][0] for i in ends if None not in boll[i]}
        want_enter = [h for a, h in pairwise(closes) if a in inside and h in inside and inside[h] and not inside[a]]
        assert len(want_enter) >= 2, len(want_enter)
        assert fired[2] == want_enter
    assert set(fired[1]) <= {b["t"] for b in htf}   # its own bars: weeks (months), not days


def test_a_1w_and_a_1m_alert_load_the_charts_weekly_and_monthly_bars(tmp_path, monkeypatch):
    """Through the API and the server's own load (IndicatorAlerts.ensure, build_history, as after a start): an alert on
    1W and one on 1M (RTH too) are kept as asked, and each watches the very bars a chart of that timeframe and session
    gets (its subscription's history, what a copy on 1W or 1M is drawn from), bar for bar. 2W stays refused."""
    import asyncio

    from fastapi.testclient import TestClient

    from chartsrv import market as market_mod
    from chartsrv.app import app
    from chartsrv.ind_alerts import clean_params as ia_clean
    from test_review_fixes import Client, build_market, history
    mins = minutes(ms(2026, 9, 27, 17), ms(2026, 11, 27, 12, 15), seed=9)
    monkeypatch.setattr(market_mod, "now_ms", lambda: ms(2026, 11, 27, 13))
    m, _ = build_market(tmp_path, monkeypatch)
    m.store.insert_bars_if_missing("ES", mins)

    async def go():
        for spec, rth in (("1W", False), ("1M", False), ("1W", True)):
            params = ia_clean({"ind": "rsi", "len": 3}, {"value": 50}, spec, "bar", "cross", rth)
            m.store.add_alert("ES", "ind", params, True, "", None)
        m.alerts_changed()
        out = {}
        for key, w in m.ind_alerts.watches.items():
            await asyncio.wait_for(w.ready.wait(), 60)
            c = Client()
            got = await history(m, c, 1, "ES", key[1]) if not key[2] else await history_rth(m, c, key[1])
            out[key] = ([(b.t, b.o, b.h, b.l, b.c) for b in w.series.bars], [(b["t"], b["o"], b["h"], b["l"], b["c"]) for b in got["bars"]])
        return out

    async def history_rth(m, c, spec):
        await m.subscribe(c, 2, "ES", spec, rth=True)
        while True:
            msg = c.outbox.get_nowait()
            if msg["type"] == "history":
                return msg
    out = asyncio.run(go())
    assert set(out) == {("ES", "1W", False), ("ES", "1M", False), ("ES", "1W", True)}
    for key, (alert_bars, chart_bars) in out.items():
        assert len(alert_bars) >= (2 if key[1] == "1M" else 8) and alert_bars == chart_bars, key
    monkeypatch.setenv("CHART_DB", str(tmp_path / "api.db"))
    monkeypatch.setenv("CHART_FEED", "none")
    with TestClient(app) as c:
        body = {"symbol": "ES", "kind": "ind", "a": {"ind": "rsi", "line": "rsi", "len": 14}, "b": {"value": 50}, "on": "close", "direction": "cross"}
        for spec in ("1W", "1M"):
            r = c.post("/api/alerts", json={**body, "spec": spec})
            assert r.status_code == 201 and r.json()["params"]["spec"] == spec
        assert c.post("/api/alerts", json={**body, "spec": "2W"}).status_code == 400
