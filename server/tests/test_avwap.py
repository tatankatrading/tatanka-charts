"""The anchored VWAP, as TradingView's: its math (each source, standard deviation and percentage bands) against a
hand computation, the lines the chart draws from it, the quick anchors, and the old one-anchor-per-symbol key moving to
one chart. web/ta.js, web/studies.js and the app.js parts run in node with what they call stubbed; the page itself, on
a sim server in Chrome, is test_avwap_page.py."""
import json
import math
import subprocess
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

from test_hunt_web_chart import WEB, app_lines, app_part, needs_node, run_app

# web/ta.js and web/studies.js as the page loads them: scripts whose declarations every later one sees
LIBS = f"""const vm = require('vm'), fs = require('fs');
for (const f of ['ta.js', 'studies.js']) vm.runInThisContext(fs.readFileSync({json.dumps(str(WEB))} + '/' + f, 'utf8'));
"""
CT = ZoneInfo("America/Chicago")


def ct(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=CT).timestamp() * 1000)


# ---- the math against a hand computation --------------------------------------------------------------------------

# o, h, l, c, v: four 5-minute bars; the anchor in the second one's minutes
BARS = [(100, 104, 99, 103, 10), (103, 106, 102, 105, 20), (105, 105, 100, 101, 30), (101, 103, 98, 102, 15)]
SOURCES = {"hlc3": lambda o, h, l, c: Fraction(h + l + c, 3), "close": lambda o, h, l, c: Fraction(c),
           "ohlc4": lambda o, h, l, c: Fraction(o + h + l + c, 4), "hl2": lambda o, h, l, c: Fraction(h + l, 2)}


def node(src: str):
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


def by_hand(bars, src):
    """Each bar's VWAP from the anchor bar and the volume-weighted standard deviation of the source about it, as of
    that bar (sum v (p - VWAP)^2 / sum v), worked out exactly."""
    out, pts = [], []
    for o, h, l, c, v in bars:
        pts.append((SOURCES[src](o, h, l, c), Fraction(v)))
        vol = sum(w for _, w in pts)
        m = sum(p * w for p, w in pts) / vol
        out.append((m, math.sqrt(sum(w * (p - m) ** 2 for p, w in pts) / vol)))
    return out


MATH_JS = LIBS + """
const t0 = Date.UTC(2026, 10, 16, 15), bars = /*BARS*/.map(([o, h, l, c, v], i) => ({ t: t0 + i * 300e3, o, h, l, c, v }));
const out = {};
for (const src of ['hlc3', 'close', 'ohlc4', 'hl2']) {
  out[src] = anchoredVwap(bars, t0 + 300e3 + 120e3, (b) => b.t, 300e3, src).map((p) => [p.time, p.value, p.sd]);
}
const es = /*ES*/.map(([o, h, l, c, v], i) => ({ t: t0 + i * 60e3, o, h, l, c, v }));
out.es = anchoredVwap(es, t0, (b) => b.t, 60e3).map((p) => [p.value, p.sd]);
out.pct = [vwapBand(6800, vwapBasis(6800, 3, true), 1.5), vwapBand(6800, vwapBasis(6800, 3, true), -2), vwapBand(6800, vwapBasis(6800, 3, false), -2)];
// a bar that ends just as the anchor comes, the next one later (a session break): the next one
out.atClose = [anchoredStart([{ t: t0 }, { t: t0 + 1800e3 }], t0 + 300e3, 300e3), anchoredStart([{ t: t0 }, { t: t0 + 1800e3 }], t0 + 299e3, 300e3)];
out.dry = anchoredVwap([{ t: t0, o: 1, h: 2, l: 0, c: 1, v: 0 }, { t: t0 + 60e3, o: 1, h: 3, l: 1, c: 2, v: 5 }], t0, (b) => b.t, 60e3);
console.log(JSON.stringify(out));"""

# ES at 6,800 a quarter apart: the variance sits in the last digits of a square of the price
ES_BARS = [(6800, 6800.5, 6799.75, 6800.25, 120), (6800.25, 6800.75, 6800, 6800.5, 80), (6800.5, 6800.5, 6799.5, 6799.75, 300),
           (6799.75, 6800.25, 6799.5, 6800, 40), (6800, 6801, 6799.75, 6800.75, 500)]


@needs_node
def test_vwap_and_standard_deviation_match_a_hand_computation_for_each_source():
    """From the bar holding the anchor (its 2nd minute of a 5-minute bar) on: each source's VWAP and the
    volume-weighted standard deviation about the running VWAP (TradingView's ta.vwap), to 1e-9 of the exact values;
    at ES's prices too, where E[p²] - VWAP² in doubles loses the variance's digits."""
    out = node(MATH_JS.replace("/*BARS*/", json.dumps(BARS)).replace("/*ES*/", json.dumps(ES_BARS)))
    for src in SOURCES:
        want = by_hand(BARS[1:], src)
        got = out[src]
        assert len(got) == 3, src   # the anchor bar and the two after it
        assert got[0][0] + 300_000 == got[1][0], src
        for (m, sd), (_, gm, gsd) in zip(want, got):
            assert abs(gm - float(m)) < 1e-9 and abs(gsd - sd) < 1e-9, (src, gm, float(m), gsd, sd)
    want = by_hand([tuple(Fraction(str(x)) for x in b) for b in ES_BARS], "hlc3")
    for (m, sd), (gm, gsd) in zip(want, out["es"]):
        assert abs(gm - float(m)) < 1e-9 and abs(gsd - sd) < 1e-9, (gm, float(m), gsd, sd)
    # hand-checked numbers for the record: the second bar's hlc3 VWAP and deviation
    assert abs(out["hlc3"][1][1] - (Fraction(313, 3) * 20 + Fraction(306, 3) * 30) / 50) < 1e-12   # (106+102+105)/3 x 20, (105+100+101)/3 x 30
    want = [6800 * (1 + 1.5 / 100), 6800 * (1 - 2 / 100), 6800 - 2 * 3]   # Percentage: VWAP x (1 ± m/100); SD: m x sd away
    assert all(abs(g - w) < 1e-9 for g, w in zip(out["pct"], want))
    assert out["atClose"] == [1, 0]   # at the first bar's close: the next; a second before it: the first
    assert out["dry"][0] == {"time": out["dry"][0]["time"]} and out["dry"][1]["value"] == 2 and out["dry"][1]["sd"] == 0   # no volume yet: no point


# ---- the lines the chart draws: each band where its multiplier puts it, the legend's and data window's values ---------

LINES_JS = LIBS + """
const L = { LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
const S = { kind: 'time', bars: /*BARS*/.map(([o, h, l, c, v], i) => ({ t: Date.UTC(2026, 10, 16, 15) + i * 300e3, seq: i + 1, o, h, l, c, v })), avx: {} };
const px = (v) => v.toFixed(4);
/*APP*/
const avShown = () => [S.cur];   // the one drawn: this chart's for its symbol
const out = {};
for (const [name, o] of Object.entries({
  sd: {}, sd3: { bands: [{ on: true, m: 1 }, { on: true, m: 2.5 }, { on: false, m: 3 }] },
  pct: { mode: 'pct', bands: [{ on: true, m: 0.5 }, { on: false, m: 2 }, { on: true, m: 1 }] }, close: { src: 'close' },
  lineOff: { plots: { v: { color: '#123456' }, l1: { on: false } } }, hidden: { hidden: true } })) {
  S.avx = {};
  const a = avClean({ sym: 'ES', t: S.bars[1].t, ...o });
  S.cur = a;
  const got = {};
  S.avx[a.id] = { lines: Object.fromEntries(AV_PLOTS.map(([k]) => [k, { setData: (d) => { got[k] = d.map((p) => p.value ?? null); } }])) };
  avFull(a, S.avx[a.id], 1);
  out[name] = { lines: got, cells: avDataCells(3), values: avValues(a, 3).map(([k, v]) => [k, v]), dflt: name === 'sd' ? a : undefined };
}
console.log(JSON.stringify(out));"""
LINE_PARTS = ["tz", "fmtHM", "fmtDay", "LINE_DASH", "opHex", "lineLook", "VWAP_BAND", "AV_MAX", "AV_COLORS", "AV_PLOTS", "hex6", "vwapLook", "VW_FRESH", "avId",
              "avClean", "avName", "avDrawn", "avVal", "avPoint", "avFull", "avAt", "avValues", "avDataCells", "isTime", "timeOf"]


@needs_node
def test_the_chart_draws_each_band_its_multiplier_away_in_both_band_modes():
    """The lines from the anchor bar: the VWAP, each band that is on its multiplier of the standard deviation (or of 1%
    of the VWAP) above and below it, the ones off empty; a line switched off, or the whole one hidden, empty too. The
    data window and legend list the VWAP and each band shown at the bar. TradingView's defaults: hlc3, standard
    deviation, band 1 on (x1), bands 2 and 3 off (x2, x3), each fill on."""
    out = run_app(LINE_PARTS, LINES_JS.replace("/*BARS*/", json.dumps(BARS)))
    hand = by_hand(BARS[1:], "hlc3")
    m, sd = (float(x) for x in hand[-1])
    sd_ = out["sd"]["lines"]
    assert [round(v, 9) for v in sd_["v"]] == [round(float(x[0]), 9) for x in hand]
    assert abs(sd_["u1"][-1] - (m + sd)) < 1e-9 and abs(sd_["l1"][-1] - (m - sd)) < 1e-9
    assert sd_["u2"] == [] and sd_["l3"] == []                       # bands 2 and 3 off by default
    three = out["sd3"]["lines"]
    assert abs(three["u2"][-1] - (m + 2.5 * sd)) < 1e-9 and abs(three["l2"][-1] - (m - 2.5 * sd)) < 1e-9 and three["u3"] == []
    pct = out["pct"]["lines"]
    assert abs(pct["u1"][-1] - m * 1.005) < 1e-9 and abs(pct["l1"][-1] - m * 0.995) < 1e-9
    assert abs(pct["u3"][-1] - m * 1.01) < 1e-9 and abs(pct["l3"][-1] - m * 0.99) < 1e-9 and pct["u2"] == []
    close = by_hand(BARS[1:], "close")
    assert abs(out["close"]["lines"]["v"][-1] - float(close[-1][0])) < 1e-9
    assert out["lineOff"]["lines"]["l1"] == [] and len(out["lineOff"]["lines"]["u1"]) == 3
    assert all(v == [] for v in out["hidden"]["lines"].values())
    assert [k for k, _ in out["sd"]["values"]] == ["VWAP", "+1σ", "−1σ"]
    assert all(abs(v - x) < 1e-9 for (_, v), x in zip(out["sd"]["values"], (m, m + sd, m - sd)))
    assert [k for k, _ in out["pct"]["values"]] == ["VWAP", "+0.5%", "−0.5%", "+1%", "−1%"]
    cells = out["sd3"]["cells"]
    assert cells[0][0] == "AVWAP Nov 16 09:05" and cells[0][1] == f"{m:.4f}" and [c[0] for c in cells[1:]] == ["+1σ", "−1σ", "+2.5σ", "−2.5σ"]
    assert out["hidden"]["cells"] == []
    d = out["sd"]["dflt"]
    assert (d["src"], d["mode"], [b["on"] for b in d["bands"]], [b["m"] for b in d["bands"]]) == ("hlc3", "sd", [True, False, False], [1, 2, 3])
    assert [f["on"] for f in d["fills"]] == [True] * 3 and d["axis"] is True and d["label"] is True
    assert d["plots"]["v"]["width"] == 2 and d["plots"]["u1"]["style"] == "dashed" and d["plots"]["u1"]["op"] == 53


# ---- quick anchors, on the CME clock -------------------------------------------------------------------------------

QUICK_JS = LIBS + """
const L = { LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
let range = null;
const chart = { timeScale: () => ({ getVisibleLogicalRange: () => range }) };
const S = { symbol: 'ES', bars: [], holidays: { '2026-01-01': { closed: true }, '2026-11-26': { halt: { default: '12:00' } }, '2026-11-27': { close: { default: '12:15' } } } };
const inst = () => ({ rth: ['08:30', '15:00'] });
/*APP*/
const { toInput: msToCtInput, toMs: ctInputToMs } = inputClock('America/Chicago');
const at = (s) => ctInputToMs(s), show = (ms) => (ms == null ? null : msToCtInput(ms));
// ETH bars every step minutes from a to b (CT), none in the 16:00-17:00 break nor from Friday 16:00 to Sunday 17:00
function eth(a, b, step = 5) {
  const out = [];
  for (let t = at(a); t < at(b); t += step * 60e3) {
    const s = msToCtInput(t), wd = new Date(`${s.slice(0, 10)}T12:00:00Z`).getUTCDay(), hm = s.slice(11);
    if (hm >= '16:00' && hm < '17:00') continue;
    if (wd === 6 || (wd === 5 && hm >= '16:00') || (wd === 0 && hm < '17:00')) continue;
    out.push({ t, o: 6800, h: 6810, l: 6790, c: 6800, v: 100 });
  }
  return out;
}
const quick = (bars, kinds) => { S.bars = bars; return Object.fromEntries(kinds.map((k) => [k, show(avQuick(k))])); };
const start = (bars, ms, period) => { const i = anchoredStart(bars, ms, period); return i < 0 ? null : msToCtInput(bars[i].t); };
const out = {};
// Monday morning, Nov 23 2026: Thursday evening on, its Friday session with a high (twice) and a low
const week = eth('2026-11-19T17:00', '2026-11-23T10:00');
const set = (s, f) => { const b = week.find((x) => x.t === at(s)); f(b); };
set('2026-11-20T10:15', (b) => { b.h = 6900; }); set('2026-11-20T13:00', (b) => { b.h = 6900; }); set('2026-11-19T22:40', (b) => { b.l = 6700; });
set('2026-11-23T09:00', (b) => { b.h = 7000; b.l = 6600; });   // this session's: not the prior one's
out.monday = quick(week, ['session', 'rth', 'pdh', 'pdl', 'week', 'month', 'quarter', 'year']);
out.sundayBar = start(week, avQuick('session'), 300e3);   // the line starts on the Sunday 17:00 bar
out.overnight = quick(week.filter((b) => b.t <= at('2026-11-23T03:00')), ['session', 'rth', 'pdh']);   // before Monday's RTH open
out.sundayNight = quick(week.filter((b) => b.t <= at('2026-11-22T19:00')), ['session', 'rth', 'pdl']);
// the day after Thanksgiving, a half day (RTH 08:30, closes 12:15): its session opened Thursday 17:00
const half = eth('2026-11-26T17:00', '2026-11-27T12:15', 1);
out.halfDay = quick(half, ['session', 'rth']);
out.halfDayBar = start(half, avQuick('rth'), 60e3);
out.halfDayRth = start(half.filter((b) => b.t >= at('2026-11-27T08:30')), avQuick('rth'), 60e3);   // an RTH chart's bars
out.noPrior = quick(half, ['pdh', 'pdl']);   // one session loaded: none before it
// the first trade date of a month, quarter or year: its 17:00 open the evening before (Jan 1 2026 is closed)
out.newYear = quick(eth('2026-01-05T17:00', '2026-01-07T10:00'), ['week', 'month', 'quarter', 'year']);
out.y2027 = quick(eth('2027-01-04T17:00', '2027-01-05T10:00'), ['year', 'month']);   // Jan 1 2027 a Friday, not listed: a trade date
out.dec = quick(eth('2026-12-01T17:00', '2026-12-02T10:00'), ['month', 'quarter', 'week']);
// the highest high and lowest low of the bars in view
const vis = eth('2026-11-23T08:30', '2026-11-23T10:00');
vis[2].h = 6950; vis[3].l = 6650; vis[8].h = 6990; vis[8].l = 6500;
range = { from: 0.4, to: 7.6 };
out.inView = quick(vis, ['hi', 'lo']);
range = { from: 20, to: 30 };
out.noneInView = quick(vis, ['hi']);
console.log(JSON.stringify(out));"""


@needs_node
def test_quick_anchors_land_on_the_right_bar():
    """This session's open is 17:00 CT the evening before its trade date: a Monday's on Sunday, and the line starts
    on the Sunday 17:00 bar. The RTH open is the latest regular-hours open: Friday's before Monday's 08:30, 08:30 on
    the half day after Thanksgiving. The prior session's high and low bar: the first of two equal highs, not this
    session's. The week, month, quarter and year start at their first trade date's 17:00 open (a closed day is
    skipped). The highest high and lowest low of the bars in view."""
    out = run_app(["inputClock", "AV_QUICK", "avQuick"], QUICK_JS)
    assert out["monday"] == {"session": "2026-11-22T17:00", "rth": "2026-11-23T08:30", "pdh": "2026-11-20T10:15",
                             "pdl": "2026-11-19T22:40", "week": "2026-11-22T17:00", "month": "2026-11-01T17:00",
                             "quarter": "2026-09-30T17:00", "year": "2026-01-01T17:00"}
    assert out["sundayBar"] == "2026-11-22T17:00"
    assert out["overnight"] == {"session": "2026-11-22T17:00", "rth": "2026-11-20T08:30", "pdh": "2026-11-20T10:15"}
    assert out["sundayNight"] == {"session": "2026-11-22T17:00", "rth": "2026-11-20T08:30", "pdl": "2026-11-19T22:40"}
    assert out["halfDay"] == {"session": "2026-11-26T17:00", "rth": "2026-11-27T08:30"}
    assert out["halfDayBar"] == "2026-11-27T08:30" and out["halfDayRth"] == "2026-11-27T08:30"
    assert out["noPrior"] == {"pdh": None, "pdl": None}
    assert out["newYear"] == {"week": "2026-01-04T17:00", "month": "2026-01-01T17:00", "quarter": "2026-01-01T17:00", "year": "2026-01-01T17:00"}
    assert out["y2027"] == {"year": "2026-12-31T17:00", "month": "2026-12-31T17:00"}
    assert out["dec"] == {"month": "2026-11-30T17:00", "quarter": "2026-09-30T17:00", "week": "2026-11-29T17:00"}
    assert out["inView"] == {"hi": "2026-11-23T08:40", "lo": "2026-11-23T08:45"} and out["noneInView"] == {"hi": None}


# ---- the old key: one anchor per symbol (anchor:ES), on every chart of it, moves to one chart ---------------------------

MIGRATE_JS = LIBS + """
const L = { LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
const store = { 'anchor:ES': String(Date.UTC(2026, 10, 16, 15)), 'anchor:NQ': String(Date.UTC(2026, 10, 17, 15)), 'anchor:CL': '' };
const local = { get: (k, d) => store[k] ?? d, set: (k, v) => { store[k] = v; }, del: (k) => { delete store[k]; } };
let TK_MULTI = false, saved = 0;
const TK_CELL = null;
const S = { symbol: 'ES', av: [] }, avSave = () => { saved += 1; };
/*APP*/
const out = {};
avMigrate();
out.first = { av: S.av.map((a) => [a.sym, a.t, !!a.old]), keys: Object.keys(store).sort(), saved };
avMigrate();   // the next load: nothing left to take
out.again = { n: S.av.length, saved };
S.symbol = 'CL'; avMigrate();   // one cleared before: the key goes, nothing comes
out.cleared = { n: S.av.length, keys: Object.keys(store).sort() };
TK_MULTI = true; S.symbol = 'NQ'; avMigrate();   // a layout's page has no chart of its own: it leaves it to them
out.page = { n: S.av.length, keys: Object.keys(store).sort() };
TK_MULTI = false; avMigrate();
out.nq = S.av.map((a) => a.sym);
console.log(JSON.stringify(out));"""


@needs_node
def test_the_old_per_symbol_anchor_moves_to_the_first_chart_of_its_symbol_once():
    """anchor:ES becomes this chart's anchored VWAP (ES's, with that anchor), saved with the chart's studies, and the
    key goes: a second load finds nothing. NQ's waits for a chart of NQ; one cleared before ('') just goes; the
    layout's page, which has no chart, leaves it to its charts."""
    out = run_app(MIGRATE_PARTS, MIGRATE_JS)
    t = int(datetime(2026, 11, 16, 15).replace(tzinfo=ZoneInfo("UTC")).timestamp() * 1000)
    assert out["first"] == {"av": [["ES", t, True]], "keys": ["anchor:CL", "anchor:NQ"], "saved": 1}
    assert out["again"] == {"n": 1, "saved": 1}
    assert out["cleared"] == {"n": 1, "keys": ["anchor:NQ"]}
    assert out["page"] == {"n": 1, "keys": ["anchor:NQ"]}
    assert out["nq"] == ["ES", "NQ"]


# ---- in a layout: the first chart of the layout that shows the symbol takes it, whichever loads first ----------------

MIGRATE_PARTS = ["AV_MAX", "AV_COLORS", "AV_PLOTS", "LINE_DASH", "VWAP_BAND", "hex6", "vwapLook", "VW_FRESH", "avId", "avClean", "avNew",
                 "avMigrate", "avEarlierChart"]
LAYOUT_JS = (Path(__file__).resolve().parents[2] / "web" / "layout.js").read_text()


def layout_part(name: str) -> str:
    """A top-level function of web/layout.js, to its closing brace at the start of a line."""
    start = LAYOUT_JS.index(f"\nfunction {name}(") + 1
    return LAYOUT_JS[start:LAYOUT_JS.index("\n}\n", start) + 2]


CELLS_JS = LIBS + """
const L = { LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
// the browser's storage, shared by the layout's charts: each chart's open tab (the first chart's under the plain names)
const ls = new Map();
const localStorage = { getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, String(v)), removeItem: (k) => ls.delete(k) };
/*LAYOUT*/
// one chart of the layout (cell c) as its page runs: its own S and storage keys (layout.js tkCellKey), avMigrate at its hello
function cell(c, sym) {
  const TK_CELL = c, TK_MULTI = false, S = { symbol: sym, av: [] };
  const key = (k) => (c && !k.startsWith('anchor:') ? `c${c}.${k}` : k);   // the old anchors: every chart's
  const local = { get: (k, d) => localStorage.getItem(key(k)) ?? d, set: (k, v) => localStorage.setItem(key(k), v), del: (k) => localStorage.removeItem(key(k)) };
  const avSave = () => {};
  /*APP*/
  avMigrate();
  return S.av.map((a) => [a.sym, a.t, !!a.old]);
}
const out = [];
for (const [syms, order] of /*CASES*/) {
  ls.clear();
  syms.forEach((s, c) => localStorage.setItem(c ? `c${c}.chartTabs` : 'chartTabs', JSON.stringify([{ id: `t${c}`, sym: s, spec: '5m' }])));
  localStorage.setItem('anchor:ES', String(Date.UTC(2026, 10, 16, 15)));
  const got = syms.map(() => null);
  for (const c of order) got[c] = cell(c, syms[c]);   // the charts' hellos in this order
  for (const c of order) got[c] = got[c].concat(cell(c, syms[c]));   // and each loaded again: nothing more
  out.push({ got: got.map((x) => x.length), key: localStorage.getItem('anchor:ES') });
}
console.log(JSON.stringify(out));"""

CASES = [(["ES", "ES"], [0, 1]), (["ES", "ES"], [1, 0]),
         (["ES", "ES", "ES"], [0, 1, 2]), (["ES", "ES", "ES"], [2, 1, 0]), (["ES", "ES", "ES"], [1, 2, 0]),
         (["NQ", "ES", "ES"], [2, 0, 1]), (["NQ", "ES", "ES"], [1, 2, 0]), (["ES", "NQ", "ES"], [2, 1, 0])]


@needs_node
def test_in_a_layout_the_old_anchor_goes_to_the_first_chart_that_shows_its_symbol_whatever_loads_first():
    """Two and three charts of ES, their pages loading in every order: the anchor goes to chart 1 (the layout's first by
    its place), never to the one that loads first, and its key goes once chart 1 has it; loaded again, nothing more
    moves. Chart 1 on NQ: chart 2 takes ES's, not chart 3. A chart not opened yet counts as showing the first chart's
    symbol (it starts as a copy of it)."""
    src = CELLS_JS.replace("/*LAYOUT*/", layout_part("tkCellSym")).replace("/*CASES*/", json.dumps(CASES)) \
        .replace("/*APP*/", "\n".join(app_part(p) for p in MIGRATE_PARTS))
    out = node(src)
    want = [[1, 0], [1, 0], [1, 0, 0], [1, 0, 0], [1, 0, 0], [0, 1, 0], [0, 1, 0], [1, 0, 0]]
    assert [x["got"] for x in out] == want and all(x["key"] is None for x in out)
    # a chart opened for the first time (nothing of its own kept yet) reads as the first chart's symbol
    ls = node(LIBS + "const ls = new Map([['chartTabs', JSON.stringify([{ sym: 'es' }])], ['chartTab', '0']]);\n"
              "const localStorage = { getItem: (k) => (ls.has(k) ? ls.get(k) : null) };\n" + layout_part("tkCellSym")
              + "\nconsole.log(JSON.stringify([tkCellSym(0), tkCellSym(2)]));")
    assert ls == ["ES", "ES"]


SEED_JS = """
const ls = new Map(Object.entries(/*LS*/));
const localStorage = { getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, String(v)) };
const TK_CELL = 1, TK_PER_CHART = ['chartTabs', 'avwaps', 'seeded'], tkCellKey = (k) => `c1.${k}`;
/*SEED*/
console.log(JSON.stringify({ tabs: JSON.parse(ls.get('c1.chartTabs')), avwaps: JSON.parse(ls.get('c1.avwaps')), seeded: ls.get('c1.seeded') }));"""


@needs_node
def test_a_layouts_new_chart_copies_the_first_charts_anchored_vwaps_but_not_the_one_moved_from_before():
    """A chart of a layout opening for the first time starts as a copy of the first chart (its studies, its anchored
    VWAPs too), but not the anchored VWAP the old per-symbol key became: that one stays on the one chart it went to."""
    seed = app_lines("if (TK_CELL) {   // a chart of a layout takes", "if (TK_MULTI)")
    seed = seed[:seed.rindex("\n")]
    tabs = [{"id": "a", "sym": "ES", "spec": "5m", "own": {"avwaps": [{"id": "x", "sym": "ES", "t": 1}, {"id": "y", "sym": "ES", "t": 2, "old": True}]}}]
    src = SEED_JS.replace("/*LS*/", json.dumps({"chartTabs": json.dumps(tabs), "avwaps": json.dumps([{"id": "z", "sym": "ES", "t": 3, "old": True}, {"id": "w", "sym": "NQ", "t": 4}])}))
    out = node(src.replace("/*SEED*/", seed))
    assert [a["id"] for a in out["tabs"][0]["own"]["avwaps"]] == ["x"]
    assert [a["id"] for a in out["avwaps"]] == ["w"] and out["seeded"] == "1"


# ---- live: the forming bar's ticks and a new bar give the lines a fresh draw gives ------------------------------------

LIVE_JS = LIBS + """
const L = { LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
const bar = (i, o, h, l, c, v) => ({ t: Date.UTC(2026, 10, 16, 15) + i * 60e3, seq: i + 1, o, h, l, c, v });
const S = { kind: 'time', bars: [bar(0, 10, 12, 9, 11, 5), bar(1, 11, 13, 10, 12, 8), bar(2, 12, 12, 10, 10, 3)], avx: {} };
/*APP*/
const stub = () => {   // a line: setData, and update as the library takes it (the last point again, or one more)
  const pts = [];
  return { pts, setData(d) { pts.length = 0; pts.push(...d); }, update(p) { if (pts.length && pts.at(-1).time === p.time) pts[pts.length - 1] = p; else pts.push(p); } };
};
const a = avClean({ sym: 'ES', t: S.bars[1].t, mode: 'sd', bands: [{ on: true, m: 1 }, { on: true, m: 2 }] });
const x = { lines: Object.fromEntries(AV_PLOTS.map(([k]) => [k, stub()])) };
avFull(a, x, 1);
const ticks = [[12, 14, 10, 13, 9], [12, 15, 10, 15, 14], [12, 15, 9, 9, 20]];
const live = [];
for (const [o, h, l, c, v] of ticks) { S.bars[2] = bar(2, o, h, l, c, v); live.push(avLive(a, x)); }   // the forming bar's trades
S.bars.push(bar(3, 9, 11, 8, 10, 6));   // it closed, a new one opened
live.push(avLive(a, x));
S.bars[3] = bar(3, 9, 12, 8, 12, 11);
live.push(avLive(a, x));
const y = { lines: Object.fromEntries(AV_PLOTS.map(([k]) => [k, stub()])) };
avFull(a, y, 1);
const pts = (z) => Object.fromEntries(Object.entries(z.lines).map(([k, s]) => [k, s.pts.map((p) => [p.time, p.value ?? null])]));
S.bars.splice(0, 1);   // the bars before it are others now (trimmed): not live, from the anchor again
const shifted = avLive(a, x);
console.log(JSON.stringify({ live, inc: pts(x), fresh: pts(y), vals: [x.vals, y.vals], shifted }));"""


@needs_node
def test_live_trades_on_the_forming_bar_and_a_new_bar_draw_what_a_fresh_draw_does():
    """As the indicators: the forming bar's trades update only the last points (the closed bars' sums kept, the forming
    bar's never added in), a bar closing adds the next; the lines and values are then those of a draw from the anchor.
    Bars before it changed (trimmed): not drawn live, but from the anchor again."""
    out = run_app(["LINE_DASH", "VWAP_BAND", "AV_COLORS", "AV_PLOTS", "hex6", "vwapLook", "VW_FRESH", "avId", "avClean", "avDrawn", "avVal", "avPoint", "avFull",
                   "avLive", "isTime", "timeOf"], LIVE_JS)
    assert out["live"] == [True] * 5 and out["shifted"] is False
    assert out["inc"] == out["fresh"] and out["vals"][0] == out["vals"][1]
    assert len(out["fresh"]["v"]) == 3 and len(out["fresh"]["u2"]) == 3
