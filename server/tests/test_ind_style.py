"""The standard indicators' own style, kept per copy: a copy keeps the color it was given (removing another no longer
recolors it), a second copy starts at its own kind's next setting, each color box reaches the lines it stands for, a
list saved before all this draws as it did, study modes are each chart's, and a new indicator alert starts from the
chart's copy. web/app.js's parts and web/ta.js run in node over a stand-in chart (ind_harness.py)."""
import json
import re
import shutil
from pathlib import Path

import pytest

from ind_harness import COT, bars, draw_js, node, part, saved_main

ROOT = Path(__file__).resolve().parents[2]
TA, APP, STUDIES = ((ROOT / "web" / f).read_text() for f in ("ta.js", "app.js", "studies.js"))
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

DRAW = ["IND_COLORS", "IND_SIGNAL", "indsFrom", "indNewId", "valPt", "indFormat", "indPf", "indColor", "indAlpha", "IND_LS", "indStyle",
        "indHistColor", "makeInd", "indParts", "indValueParts", "indFull", "indLagging", "indWindow", "IndLevelsPrimitive", "indLevelsState",
        "IndFillPrimitive", "indFillState", "IchimokuPrimitive", "ichimokuState", "cotRunner", "specSeconds", "htfOf", "htfKind"]
SETUP = f"""
var S = {{ bars: {json.dumps(bars())}, hoverIdx: -1, spec: '5m', symbol: 'ES', instruments: {{ ES: {{}} }}, ext: null, cot: {{ symbol: 'ES', rows: {json.dumps(COT)} }}, indCfg: [] }};
"""


def run(names, body):
    return node(draw_js(TA, APP, names, SETUP + body))


# ---- a list saved before copies kept their style draws as it did ----------------------------------------------------

@needs_node
def test_saved_indicators_draw_as_they_did_before():
    """Records in main's format (type, color or none, settings, hidden) for all 33 indicators, two of some, one with a
    color picked and one hidden: every series is made as main made it (kind, pane, height, options with the library's
    defaults, levels as price lines, scale, last points), the pane values read the same in the same colors, the pivots'
    and the Ichimoku cloud's colors are the same, and no fill shows. Only the pane's name moved from the canvas to the
    header over it (paneHds). ind_fixtures/main_draw.json is what main (0d0dc29) drew (ind_harness.py)."""
    want = json.loads((Path(__file__).with_name("ind_fixtures") / "main_draw.json").read_text())
    got = run(DRAW, f"""
const LISTS = {json.dumps(saved_main())}, out = {{}};
for (const [name, list] of Object.entries(LISTS)) {{
  made.length = 0; nPanes = 1;
  const inds = indsFrom(list).map((c) => makeInd(c));
  inds.forEach(indFull);
  out[name] = {{ series: made.map(dump), legend: inds.map((x) => (x.c.hidden ? null : indParts(x))), fill: inds.map((x) => !!x.fill),
    levels: inds.map((x) => (x.c.type === 'pivots' || x.c.type === 'camarilla' ? indLevelsState(x).levels : null)),
    ichimoku: inds.map((x) => (x.c.type === 'ichimoku' ? ichimokuState(x) : null)), cfg: inds.map((x) => x.c) }};
}}
console.log(JSON.stringify(out));""")
    assert set(got) == set(want)
    for name, w in want.items():
        g = got[name]
        assert len(g["series"]) == len(w["series"]), name
        for a, b in zip(w["series"], g["series"]):
            a, b = ({**x, "prims": [p for p in x["prims"] if p != "PaneLabelPrimitive"]} for x in (a, b))   # (now paneHds)
            # SuperTrend's side not drawn now: its points are there, see-through (with none the library joins the line over
            # them), its price tag off
            if any(x.get("color") == "rgba(0, 0, 0, 0)" for x in b["last"]):
                assert name == "price2" and all("value" not in x or x.get("color") == "rgba(0, 0, 0, 0)" for x in b["last"]) and not b["o"]["lastValueVisible"]
                b = {**b, "last": [{"time": x["time"]} for x in b["last"]], "o": {**b["o"], "lastValueVisible": True}}
            assert a == b, (name, a, b)
        for i, (a, b) in enumerate(zip(w["legend"], g["legend"])):
            if b is not None:
                assert a == b, (name, i)
        assert not any(g["fill"]), name
        for a, b in zip(w["levels"], g["levels"]):
            assert (a is None) == (b is None) and all({k: x[k] for k in a[0]} == a[0] for x in [b[0]]) if a else True
            if a:
                assert [{k: x[k] for k in ("color", "i", "label", "width")} for x in b] == a and all(x["dash"] == "solid" for x in b)
        for a, b in zip(w["ichimoku"], g["ichimoku"]):
            if a:
                assert b["lineA"]["color"] == a["colorA"] and b["lineB"]["color"] == a["colorB"]
                assert (b["up"], b["down"]) == ("rgba(67, 160, 71, 0.18)", "rgba(239, 83, 80, 0.18)")   # main's cloud
    # each copy now keeps the color it showed, its levels as drawn (dim, dashed) and an id
    cfg = got["picked"]["cfg"]
    assert [c["color"] for c in cfg] == ["#ffb74d", "#ff00ff", "#aed581", "#00ff00", "#ff0000", "#ffd54f", "#4fc3f7"]
    assert [c["levels"] for c in cfg if c["type"] == "rsi"] == [[{"value": v, "color": "#8f978f", "dash": "dashed", "width": 1, "opacity": 100,
                                                                 "show": True} for v in (70, 30)]]
    assert all(c["v"] == 2 and re.fullmatch(r"n\d+", c["id"]) for c in cfg)


# ---- bug 3: a copy keeps its color; removing another doesn't recolor it ---------------------------------------------

@needs_node
def test_a_copy_keeps_its_color_when_another_is_removed():
    """Colors went by place among the copies of a kind: removing the first EMA made the second take its color. The
    color is now the copy's: kept from when it was added (the first of its kind's colors no copy has) or, for a list
    saved before, the one it showed; a list saved again keeps them."""
    out = run(DRAW + ["indAdd", "indRemove", "indSet"], """
let saved = null;
const indsChanged = () => { saved = JSON.parse(JSON.stringify(S.indCfg)); }, toast = () => {};
S.indCfg = indsFrom([{ type: 'ema', len: 9, color: null }, { type: 'ema', len: 21, color: null }, { type: 'ema', len: 50, color: null }]);
const before = S.indCfg.map((c) => c.color);
indRemove(S.indCfg[0].id);
const reloaded = indsFrom(saved).map((c) => [c.len, c.color]);
const added = indAdd('ema');   // the first of EMA's colors no copy has: the one the removed EMA 9 had
S.indCfg = [];
const fresh = [indAdd('sma'), indAdd('sma'), indAdd('sma')].map((c) => c.color);
console.log(JSON.stringify({ before, reloaded, added: added.color, fresh }));""")
    assert out["before"] == ["#ffb74d", "#4fc3f7", "#aed581"]
    assert out["reloaded"] == [[21, "#4fc3f7"], [50, "#aed581"]]   # not orange and blue
    assert out["added"] == "#ffb74d"
    assert out["fresh"] == ["#ce93d8", "#fff176", "#80cbc4"]


# ---- bug 8: another copy's setting is its own kind's next one, within its limits ------------------------------------

@needs_node
def test_another_copy_starts_at_its_kinds_next_setting_within_its_limits():
    """A second copy's period came from 9, 20, 50, 100, 200 whatever the indicator (a fifth relative volume stored 200
    days, past its 100), and only for one named len. Now each kind has its own (EMA 21 then 9, a Weekly pivot after the
    Daily, Bollinger at 3 deviations), every one cleaned to its limits; once they are all taken, its default."""
    out = run(DRAW + ["indAdd"], """
const indsChanged = () => {}, toast = () => {};
const out = {};
for (const t of Object.keys(IND_DEFS)) {
  S.indCfg = [];
  const got = [];
  for (let i = 0; i < 6; i++) got.push(indAdd(t));
  out[t] = got.map((c) => Object.fromEntries(IND_DEFS[t].params.map(([k]) => [k, c[k]])));
}
console.log(JSON.stringify({ out, defs: Object.fromEntries(Object.entries(IND_DEFS).map(([t, d]) => [t, d.params])) }));""")
    got, defs = out["out"], out["defs"]
    for t, copies in got.items():
        for c in copies:   # within the limits
            for k, _, d, lo, hi, *o in defs[t]:
                assert (c[k] in o[0]["choices"]) if o and "choices" in o[0] else lo <= c[k] <= hi, (t, c)
    assert [c["len"] for c in got["ema"]] == [21, 9, 50, 200, 100, 21]
    assert [c["len"] for c in got["sma"]] == [50, 20, 100, 200, 9, 50]
    assert [c["len"] for c in got["rvol"]] == [10, 5, 20, 50, 100, 10]   # never past 100 days
    assert [c["range"] for c in got["pivots"][:3]] == ["Daily", "Weekly", "Monthly"]
    assert [c["dev"] for c in got["boll"][:3]] == [2, 3, 1] and {c["len"] for c in got["boll"]} == {14}
    assert [c["len"] for c in got["hma"][:2]] == [21, 9] and [c["len"] for c in got["wma"][:2]] == [14, 9]
    assert len({json.dumps(c) for c in got["macd"]}) == 1   # nothing to vary: its defaults


# ---- bug 2: every color box reaches the lines it stands for --------------------------------------------------------

DOM = r"""
const el = (tag) => { const e = { tag, children: [], attrs: {}, style: {}, append(...k) { this.children.push(...k); }, setAttribute(k, v) { this.attrs[k] = v; },
  querySelector: () => null }; return e; };
const document = { createElement: el };
class Option { constructor(t, v) { this.textContent = t; this.value = v; } }
const onMenuPress = () => {}, showMenu = () => {}, toast = () => {}, indOpenSettings = () => {};
const boxes = (row) => row.children.filter((e) => e.tag === 'input' && e.type === 'color');
"""


@needs_node
def test_each_color_box_reaches_the_lines_it_stands_for():
    """The box did nothing on SuperTrend, Camarilla, Ichimoku and COT (their lines are the candle colors or fixed),
    and on ADX and floor pivots colored one line of several. Now one color stands for an indicator only where its
    lines are drawn in it (EMA, Bollinger's three, RSI's line), and the others have a box for each color they draw in
    (SuperTrend up and down, ADX and each DI, pivots PP, R and S, Camarilla R and S, Ichimoku's lines, COT's groups).
    Each picked color is the color its lines are drawn in, and every line drawn in it is drawn in it."""
    out = run(DRAW + ["indEditors", "indSwatches", "indSwatchColor", "indSwatchSet", "indSet", "indById"], DOM + r"""
let cfg = null;
const indsChanged = () => {};
const out = {};
for (const t of Object.keys(IND_DEFS)) {
  S.indCfg = indsFrom([{ type: t }]);
  const row = indEditors(t)[0], got = [];
  const picked = boxes(row).map((b, n) => {   // every box changed, one after the other (each from the copy as it is then)
    const color = `#${(0x102030 + n * 0x111111).toString(16)}`;
    b.value = color;
    b.onchange();
    return [b.attrs['aria-label'], color];
  });
  made.length = 0; nPanes = 1;
  S.spec = IND_DEFS[t].tfs ? '1D' : '5m';   // (ADR on its own bars)
  const ind = makeInd(S.indCfg[0]);
  indFull(ind);
  // each plot's color as drawn: the series' own, a level's (pivots), a sign-colored histogram's above zero
  const drawn = ind.plots.map((p, j) => (p.pl.kind === 'level' ? indLevelsState(ind).levels.find((x) => x.i === p.pl.i)?.color : p.pl.kind === 'candle' ? p.s.o.upColor
    : p.pl.kind === 'hist' && p.pl.color2 ? p.st.color : p.s.o.color)?.slice(0, 7));   // (none: ZigZag's levels, off to start with)
  for (const [label, color] of picked) got.push({ label, color, drawn });
  out[t] = got;
}
console.log(JSON.stringify(out));""")
    swatches = {"supertrend": [[0], [1]], "adx": [[0], [1], [2]], "pivots": [[0], [1, 2, 3], [4, 5, 6]], "camarilla": [[0, 1, 2, 3], [4, 5, 6, 7]],
                "ichimoku": [[0], [1], [2, 4], [3]], "cot": [[0], [1], [2]], "cvd": [],
                "delta": [], "squeeze": [[1], [2]], "aroon": [[0], [1]], "swing": [[0, 2], [1, 3]]}
    main = {"ema": [0], "boll": [0, 1, 2], "rsi": [0], "macd": [0], "stoch": [0], "linreg": [0, 1, 2], "psar": [0], "rvol": [0], "atr": [0],
            "adr": [0, 1, 2, 3, 4], "zigzag": [2, 3, 4]}
    for t, got in out.items():
        groups = swatches.get(t)
        if groups is None:   # one box: the copy's color, its main lines drawn in it
            assert len(got) == 1 and got[0]["label"].endswith(" color"), t
            for j in main.get(t, [0]):
                assert got[0]["drawn"][j] == got[0]["color"], (t, j)
            continue
        assert len(got) == len(groups), t
        for g, js in zip(got, groups):
            for j in js:
                assert g["drawn"][j] == g["color"], (t, g, j)
    assert out["camarilla"][0]["label"] == "Camarilla R levels color"


# ---- bug 9: the docs say SuperTrend's colors as drawn ---------------------------------------------------------------

def test_the_docs_give_supertrends_colors_as_drawn():
    """CHARTS.md said "green up, red down"; SuperTrend draws in the chart's candle colors (NinjaTrader's blue and red)
    unless set otherwise."""
    charts = (ROOT / "docs" / "CHARTS.md").read_text()
    assert "green up" not in charts and "red down" not in charts
    line = next(x for x in charts.split("\n") if "SuperTrend" in x and "Parabolic SAR" in x)
    assert "candle colors" in line


# ---- bug 11: the mode a study turns back on with is the chart's ---------------------------------------------------

@needs_node
def test_a_study_turns_back_on_in_the_mode_it_had_on_that_chart():
    """The right-edge profile and the footprint turned back on in the mode last used on any chart of the browser
    (stMode.right in the browser). Each chart's studies now keep it: turned off on a 5-day composite here, it comes
    back as that here, while another chart's comes back as its own; a chart with none takes the browser's from
    before, else the first mode."""
    names = ["ST_MODES", "stModeOf", "studiesFrom", "studiesChanged"]
    src = draw_js(TA, APP, ["STUDY_DEFAULTS", "MULTI", "INST_MAX", "INST_RE", "baseOf", "instNo", "ST_PRESET"] + names, r"""
const store = { 'stMode.right': 'composite20' }, local = { get: (k, d) => store[k] ?? d, set: (k, v) => { store[k] = v; } };
const noop = () => {}, TK_MULTI = false, VP_KINDS = [], TATANKA_SET = [];
const [cellPost, renderStudiesMenu, fetchRange, applyStudyVisibility, legend, saveHidden] = Array(6).fill(noop);
const rangePrim = { update: noop };
const tabs = [studiesFrom({ _preset: 2 }), studiesFrom({ _preset: 2 })];
let open = 0;
const studyStore = (part, v) => { tabs[open] = JSON.parse(JSON.stringify(v)); return true; };
var S = { st: tabs[0], stHidden: {} };
const turn = (on) => { S.st.right = on ? stModeOf('right') : 'off'; studiesChanged('right'); };
const out = [];
out.push(stModeOf('right'));                       // none on this chart: the browser's from before
S.st.right = 'composite5'; studiesChanged('right'); turn(false);
open = 1; S.st = studiesFrom(tabs[1]);             // the other tab
turn(true); out.push(S.st.right);                  // not this chart's 5-day: the browser's
S.st.right = 'visible'; studiesChanged('right'); turn(false);
open = 0; S.st = studiesFrom(tabs[0]);
turn(true); out.push(S.st.right);
open = 1; S.st = studiesFrom(tabs[1]);
turn(true); out.push(S.st.right, store['stMode.right']);
out.push(JSON.stringify(studiesFrom({ _preset: 2, _modes: { right: 'off', fp: 'delta', x: 'y' } })._modes));
console.log(JSON.stringify(out));""", pre="const NT_CHART_SET = [];")
    out = node(src)
    assert out == ["composite20", "composite20", "composite5", "visible", "composite20", '{"fp":"delta"}']


# ---- bug 10: a new indicator alert starts from the chart's copy and says what it watches -----------------------------

ALERT = r"""
const els = {};
$ = (q) => (els[q] ||= { value: '', hidden: false, textContent: '', options: [], replaceChildren(...k) { this.kids = k; this.options = k; },
  setAttribute() {} });
const document = { createElement: (t) => ({ tag: t, setAttribute() {}, append() {} }) };
class Option { constructor(t, v) { this.textContent = t; this.value = v; } }
const dlg = {}, setOn = (v) => { dlg.on = v; };
"""


@needs_node
def test_a_new_indicator_alert_starts_from_the_charts_copy_and_says_what_it_watches():
    """The dialog started at default settings (an RSI alert at RSI 14 on 5m whatever the chart showed) and, on a tick,
    range, volume or Renko chart, quietly on 5m. Now it starts from the chart's copy (the one its legend row or pane
    was opened from, else the first of its kind; none: the defaults) on the chart's timeframe, and where alerts can't
    run on the chart's bars (seconds, ticks, 2W, 3M) it takes the nearest time bars and says so in plain words; a custom
    one of whole minutes, hours or days (45m, 2D) is its own."""
    out = run(["IND_SPECS", "IND_SPEC_WORDS", "indSpecOk", "alSpecs", "IND_AGAINST", "indAgainstOf", "indIsPrice", "indVsList", "indLineNote", "indNotes", "indLinePicked", "IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indDlgBuild", "indDlgSetting", "indDlgLines",
               "indDlgDefaults", "indAgainst", "IND_CHAN_PAIR", "indChanDefaults", "IND_CHANNEL", "indAlertSpec", "specWords", "indSpecNote", "specSeconds"], ALERT + r"""
S.indCfg = [{ type: 'rsi', len: 7, smooth: 2, id: 'a' }, { type: 'rsi', len: 21, smooth: 5, id: 'b' }, { type: 'boll', len: 20, dev: 2.5, id: 'c' }];
const go = (spec, kind, c = null) => {
  S.spec = spec; $('#al-src').value = `i:${kind}`;
  indDlgDefaults(kind, c);
  const p = Object.fromEntries(IND_DEFS[kind].params.map(([k]) => [k, $(`#al-ip-${k}`).value]));
  return { p, spec: $('#al-ispec').value, note: $('#al-inote').hidden ? '' : $('#al-inote').textContent };
};
// the params' inputs are made by indDlgBuild: read them back by id
document.createElement = (t) => { const e = { tag: t, setAttribute() {}, append() {} }; return new Proxy(e, { set(o, k, v) { o[k] = v; if (k === 'id') els[`#${v}`] = o; return true; } }); };
console.log(JSON.stringify({
  first: go('5m', 'rsi'), picked: go('15m', 'rsi', S.indCfg[1]), boll: go('2000t', 'boll'), none: go('1h', 'macd'),
  range: go('16r', 'rsi').note, renko: go('8k', 'rsi').note, secs: go('15s', 'ema').spec, odd: go('45m', 'ema').spec, week: go('1W', 'ema').spec, twoWeeks: go('2W', 'ema').spec, quarter: go('3M', 'ema').spec, twoDays: go('2D', 'ema').spec,
}));""")
    assert out["first"] == {"p": {"len": 7, "smooth": 2}, "spec": "5m", "note": ""}
    assert out["picked"] == {"p": {"len": 21, "smooth": 5}, "spec": "15m", "note": ""}
    assert out["boll"]["p"] == {"len": 20, "dev": 2.5} and out["boll"]["spec"] == "5m"
    assert out["boll"]["note"] == ("This chart has 2000-tick bars. Indicator alerts run on time bars of whole minutes or hours up to a day, days, "
                                   "1 week and 1 month, so this one watches 5-minute bars, not the chart's.")
    assert out["none"] == {"p": {"fast": 12, "slow": 26, "smooth": 9}, "spec": "1h", "note": ""}
    assert "16-tick range bars" in out["range"] and "8-tick Renko bars" in out["renko"]
    # a 45-minute or 2-day chart and a weekly one: their own bars, as alerts run on them (custom minutes, hours and days)
    assert (out["secs"], out["odd"], out["week"], out["twoDays"]) == ("1m", "45m", "1W", "2D")
    assert (out["twoWeeks"], out["quarter"]) == ("1W", "1M")   # else the nearest shorter


# ---- the Indicators dialog: a copy's settings as the dialog shows them, and back ------------------------------------

@needs_node
def test_the_dialogs_values_are_the_copy_and_back_for_every_indicator():
    """For each of the 33: every row of its schema has a value; the values of a copy read back are the same copy (a
    new one, one saved before, and one with every style set), and the copy keeps only what differs from its defaults
    (a color left as the default keeps following the copy's color or the candle colors)."""
    out = run(DRAW + ["IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indHasTags", "indSchema", "indStdValues", "indFresh", "indRecord", "IND_PREC",
                      "IND_TV", "IND_TF_NOTE", "IND_WAIT_NOTE", "indTfRows"], r"""
const out = {};
for (const t of Object.keys(IND_DEFS)) {
  const fresh = indClean({ type: t, id: 'a1', v: 2, color: '#123456' });
  const old = indsFrom([{ type: t, color: null }])[0];
  const v = indStdValues(fresh), schema = indSchema(fresh);
  const set = { ...v };   // every style changed
  for (const k of Object.keys(set)) {
    if (/^p\d+$/.test(k)) set[k] = { ...set[k], show: false, color: '#abcdef', opacity: 40, width: 3, dash: 'dotted', ...(set[k].color2 ? { color2: '#fedcba' } : {}) };
    if (/^f\d+$/.test(k)) set[k] = { show: !set[k].show, color: '#00ff00', opacity: 33 };
  }
  if (set.levels) set.levels = [{ value: 12.5, color: '#ff0000', dash: 'dotted', width: 2, opacity: 70, show: false }];
  if ('four' in set) Object.assign(set, { four: true, c4_0: '#000001', c4_1: '#000002', c4_2: '#000003', c4_3: '#000004' });
  set.precision = '3';
  if ('label' in set) set.label = false;
  for (const x of schema) {   // every input off its default: a source, each average's last type, each xp number up one
    if (x.name === 'src') set.src = 'ohlc4';
    else if (x.name.startsWith('ma_')) set[x.name] = x.choices[x.choices.length - 1];
  }
  for (const [k, , d, , hi] of IND_DEFS[t].xp || []) set[k] = Math.min(hi, d + 1);
  const styled = indRecord(fresh, set);
  const tv = IND_TV[t] && { bad: Object.entries(IND_TV[t].v).filter(([k, x]) => { const r = schema.find((y) => y.name === k); return !r || (r.choices && !r.choices.includes(x)); }),
    rec: indRecord(fresh, { ...v, ...IND_TV[t].v }) };
  out[t] = { names: schema.map((x) => x.name), keys: Object.keys(v), fresh: indRecord(fresh, v), freshWas: fresh,
    old: indRecord(old, indStdValues(old)), oldWas: old, styledBack: indStdValues(styled), set, styled, tv };
}
console.log(JSON.stringify(out));""")
    for t, o in out.items():
        assert o["names"] == o["keys"], t   # one value per row, in its order
        assert o["fresh"] == o["freshWas"], t   # nothing set: nothing kept
        assert o["old"] == o["oldWas"], t   # one saved before: as it is (its levels and fills as drawn)
        assert o["styledBack"] == o["set"], t   # everything set: read back the same
    assert out["ema"]["styled"]["plots"] == [{"show": False, "color": "#abcdef", "opacity": 40, "width": 3, "dash": "dotted"}]
    assert out["macd"]["styled"]["plots"][2] == {"show": False, "color": "#abcdef", "color2": "#fedcba", "opacity": 40, "width": 3, "dash": "dotted",
                                                  "four": True, "c4": ["#000001", "#000002", "#000003", "#000004"]}
    assert out["rsi"]["styled"]["scale"] == {"label": False, "precision": 3}
    # the source, moving average types and their numbers, kept only when not the indicator's own
    assert {k: out["kelt"]["styled"].get(k) for k in ("src", "ma", "atrLen")} == {"src": "ohlc4", "ma": {"basis": "ema", "bands": "range"}, "atrLen": 11}
    assert {k: out["rsi"]["styled"].get(k) for k in ("src", "ma", "bbDev")} == {"src": "ohlc4", "ma": {"smooth": "vwma"}, "bbDev": 3}
    assert "ma" not in out["macd"]["styled"] and out["macd"]["styled"]["src"] == "ohlc4"   # (EMA, the last choice, is MACD's own)
    assert out["atr"]["styled"]["ma"] == {"smooth": "wma"} and "src" not in out["atr"]["styled"]
    assert out["cci"]["styled"]["src"] == "ohlc4" and out["donch"]["names"][:1] == ["len"] and "src" not in out["donch"]["names"]
    assert out["rsi"]["names"][:5] == ["len", "src", "ma_smooth", "smooth", "bbDev"]   # TradingView's order
    # TradingView's own settings (Presets ▾): rows the dialog has; Keltner's an EMA 20 of the close, 2 ATRs of 10
    tv = {t: o["tv"] for t, o in out.items() if o.get("tv")}
    assert set(tv) == {"kelt", "boll", "rsi", "cci", "stoch", "swing", "macd"} and not any(x["bad"] for x in tv.values())
    k = tv["kelt"]["rec"]
    assert {x: k.get(x) for x in ("len", "mult", "src", "ma", "atrLen")} == {"len": 20, "mult": 2, "src": "close", "ma": {"basis": "ema", "bands": "atr"},
                                                                              "atrLen": None}
    assert {x: tv["rsi"]["rec"].get(x) for x in ("len", "smooth", "ma")} == {"len": 14, "smooth": 14, "ma": {"smooth": "sma"}}
    assert {x: tv["boll"]["rec"].get(x) for x in ("len", "dev", "src", "ma")} == {"len": 20, "dev": 2, "src": None, "ma": None}


def test_apply_to_all_charts_takes_the_copy_in_the_same_place():
    """layout.js tkIndsPut, which every tab's list, chart position and workspace goes through: the copy of the kind in
    the same place takes the settings, keeping its id and its eye; none there: the list as it was."""
    js = (ROOT / "web" / "layout.js").read_text()
    from ind_harness import part
    out = node(part(js, "tkIndsPut") + r"""
const rec = { type: 'rsi', len: 9, color: '#ff0000', v: 2 };
const list = [{ type: 'ema', len: 9 }, { type: 'rsi', len: 14, id: 'a', hidden: true }, { type: 'rsi', len: 21, id: 'b' }];
console.log(JSON.stringify({ first: tkIndsPut(list, { type: 'rsi', k: 0, rec }), second: tkIndsPut(list, { type: 'rsi', k: 1, rec })[2],
  none: tkIndsPut(list, { type: 'rsi', k: 2, rec }) === list, same: tkIndsPut([{ ...rec, id: 'z' }], { type: 'rsi', k: 0, rec }).length,
  notList: tkIndsPut(null, { type: 'rsi', k: 0, rec }) }));""")
    assert out["first"] == [{"type": "ema", "len": 9}, {"type": "rsi", "len": 9, "color": "#ff0000", "v": 2, "id": "a", "hidden": True},
                            {"type": "rsi", "len": 21, "id": "b"}]
    assert out["second"] == {"type": "rsi", "len": 9, "color": "#ff0000", "v": 2, "id": "b"}
    assert out["none"] is True and out["same"] == 1 and out["notList"] is None


# ---- an alert from the chart's copy computes what the chart shows ----------------------------------------------------

@needs_node
def test_an_alert_from_the_charts_copy_computes_what_the_chart_draws():
    """Each indicator with lines, as a chart copy with settings of its own and every style set (style never reaches the
    math), and each one that has a source or moving average types at every combination of them (their numbers off
    their defaults too): the alert dialog started from that copy shows them and sends settings the server takes as they
    are, named as the chart names them, and the server's runner (ta.py, what indicator alerts compute) gives every line
    the chart's values (ta.js) bar for bar."""
    from types import SimpleNamespace

    from chartsrv import ind_alerts, ta
    bs = bars()
    out = run(DRAW + ["IND_SPECS", "IND_SPEC_WORDS", "indSpecOk", "alSpecs", "IND_AGAINST", "indAgainstOf", "indIsPrice", "indVsList", "indLineNote", "indNotes", "indLinePicked", "IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indDlgBuild", "indDlgSetting", "indDlgLines",
                      "indDlgDefaults", "indAgainst", "IND_CHAN_PAIR", "indChanDefaults", "IND_CHANNEL", "indAlertSpec", "specWords", "indSpecNote", "htfAlertNote", "indDlgBody",
                      "indLineName", "indLineNew"],
              ALERT + r"""
document.createElement = (t) => { const e = { tag: t, setAttribute() {}, append() {} }; return new Proxy(e, { set(o, k, v) { o[k] = v; if (k === 'id') els[`#${v}`] = o; return true; } }); };
const toast = (m) => { throw new Error(m); }, num = Number;
S.rth = false; S.instruments = { ES: {} }; S.spec = '5m';
dlg.on = 'close';
const out = [];
// every combination of its source and moving average types, its xp numbers off their defaults
const combos = (def) => {
  let all = [{}];
  if (def.src) all = Object.keys(IND_SRC).map((src) => ({ src }));
  for (const [slot, [, choices]] of Object.entries(def.ma || {})) all = all.flatMap((x) => choices.map(([m]) => ({ ...x, ma: { ...x.ma, [slot]: m } })));
  return all.map((x) => ({ ...x, ...Object.fromEntries((def.xp || []).map(([k, , d, , hi, o]) => [k, Math.min(hi, o?.step ? +(d * 1.3).toFixed(1) : d + 2)])) }));
};
for (const [t, def] of Object.entries(IND_DEFS)) {
  if (!def.lines.length || def.alert === false) continue;
  // its own settings: each parameter moved off its default (a choice: the next one), every style set
  const params = Object.fromEntries(def.params.map(([k, , d, lo, hi, o]) => [k, o?.choices ? o.choices[1] : Math.min(hi, o?.step ? +(d * 1.3).toFixed(3) : d + 3)]));
  for (const calc of [{}, ...(def.src || def.ma ? combos(def) : [])]) {
    const copy = indClean({ type: t, id: 'x', v: 2, color: '#123456', ...params, ...calc, plots: def.plots.map(() => ({ width: 3, dash: 'dotted', opacity: 50 })),
      levels: def.levels ? [{ value: 1, color: '#ff0000', dash: 'solid', width: 2, opacity: 40, show: true }] : undefined,
      fills: def.fills ? def.fills.map(() => ({ show: true, opacity: 30 })) : undefined, scale: { label: false, precision: 4 }, hidden: true });
    S.indCfg = [copy];
    $('#al-src').value = `i:${t}`;
    indDlgDefaults(t);
    $('#al-op').value = 'cross';
    const shown = { src: def.src ? $('#al-ip-src').value : null, ma: Object.fromEntries(Object.keys(def.ma || {}).map((s) => [s, $(`#al-ip-ma_${s}`).value])),
      lines: $('#al-iline').options.map((o) => o.value) };
    const body = indDlgBody({ symbol: 'ES' }, t);
    const run = indRunner(indClean(copy)), vals = [];
    S.bars.forEach((b, i) => { run.step(b, false); vals.push(run.step(b, true)); });
    out.push({ t, copy, shown, a: body.a, name: indLineName(body.a), vals: vals.map((v) => v.slice(0, def.lines.length)), lines: def.lines.map(([k]) => k),
      drawn: indLinesOn(copy).map(([, k]) => k) });
  }
}
console.log(JSON.stringify(out));""")
    assert {o["t"] for o in out} == {k for k, x in ta.IND.items() if "no_alert" not in x} and len(out) > 380
    for o in out:
        kind, copy = o["t"], o["copy"]
        a = ind_alerts.clean_line(o["a"], False)
        assert {k: v for k, v in a.items() if k != "line"} == {k: v for k, v in o["a"].items() if k != "line"}, kind   # taken as sent
        assert ind_alerts.line_name(a) == o["name"], (o["name"], ind_alerts.line_name(a))   # named as the chart names it
        # the dialog shows the copy's source and types, and offers the lines it draws
        spec = ta.IND[kind]
        assert o["shown"]["src"] == (copy.get("src", spec["src"]) if "src" in spec else None), o["shown"]
        assert o["shown"]["ma"] == {slot: copy.get("ma", {}).get(slot, d) for slot, (d, _) in spec.get("ma", {}).items()}, o["shown"]
        assert o["shown"]["lines"] == o["drawn"] and a["line"] in o["drawn"]
        r = ta.runner(kind, {k: v for k, v in a.items() if k not in ("ind", "line")})
        for i, b in enumerate(bs):
            got = r.step(SimpleNamespace(**b), True)
            for j, line in enumerate(o["lines"]):
                x, y = got[j], o["vals"][i][j]
                assert (x is None and y is None) or abs(x - y) <= 1e-9 * max(1.0, abs(y)), (kind, copy, line, i, x, y)


# ---- what several copies write at one place ---------------------------------------------------------------------------

INK = """
const said = [], arrows = [], boxes = [];
const ctx = { measureText: (t) => ({ width: t.length * 5 }), fillText: (t, x, y) => { said.push([t, x, y]); }, beginPath() {}, moveTo(x, y) { this.at = [x, y]; }, lineTo() {},
  closePath() {}, stroke() {}, fill() { arrows.push(this.at); }, fillRect: (x, y, w, h) => { boxes.push([x, y, w, h, ctx.fillStyle, said.length]); }, save() {}, restore() {}, setLineDash() {} };
const size = { width: 3000, height: 1000 };
S.cs = { bg: '#0b1220' };
const put = (list) => { S.inds = indsFrom(list.map((x, i) => ({ v: 2, id: `n${i}`, ...x }))).map((c) => makeInd(c)); S.inds.forEach(indFull);
  for (const x of made) x.priceToCoordinate = (v) => 8000 - v; };   // (a pixel a point)
const names = () => { said.length = boxes.length = 0; S.inds.forEach((x) => indNamesDraw(ctx, size, x.c.id)); return said.slice(); };
const scale = (px, from = 0, to = 400) => { chart.timeScale = () => ({ getVisibleLogicalRange: () => ({ from, to }), options: () => ({ barSpacing: px }), logicalToCoordinate: (i) => i * px,
  setVisibleLogicalRange: (r) => { moved.push(r); } }); };
const moved = [];
"""


@needs_node
def test_names_of_levels_close_together_are_all_read():
    """The floor pivots twice (the same prices), Camarilla and Swings: no name is written over another, each stays by its line (just
    over it or just under it) right of the last bar while there is room there, on a background of its own; a hidden copy takes no
    room."""
    got = run(DRAW, INK + """
put([{ type: 'pivots' }]); const one = names();
put([{ type: 'pivots' }, { type: 'pivots' }]); const two = names(), back = boxes.slice();
put([{ type: 'pivots' }, { type: 'pivots' }, { type: 'camarilla' }, { type: 'swing' }]); const all = names();
put([{ type: 'pivots', hidden: true }, { type: 'pivots' }]); const seen = names();
console.log(JSON.stringify({ one, two, back, all, seen, last: S.bars.length - 1 }));""")
    right = got["last"] * 6 + 3 + 5
    assert len(got["one"]) == 7 and got["all"][:7] == got["one"] == got["seen"] == got["two"][:7] and len(got["all"]) > 20
    assert all(x == right for _, x, _ in got["two"])
    assert {y - b for (_, _, y), (_, _, b) in zip(got["two"][7:], got["one"])} <= {k * 12 + 3 * (k > 0) for k in range(-3, 6)}   # the second copy's: the nearest free row
    for (t, x, y), (bx, by, w, h, color, n) in zip(got["two"], got["back"]):   # each on its background, drawn first
        assert color == "#0b1220e6" and bx < x and bx + w > x + 5 * len(t) and by <= y - 10 and by + h >= y and got["two"][n] == [t, x, y]
    boxes = [(x, x + 5 * len(t), y) for t, x, y in got["all"]]
    for i, (a0, a1, ay) in enumerate(boxes):
        assert not [b for b in boxes[:i] if abs(b[2] - ay) < 10 and a0 < b[1] and b[0] < a1], got["all"][i]


@needs_node
def test_names_of_two_session_sets_and_of_the_levels_are_all_read():
    """The two ready-made session sets on one chart (two copies of the opening range) with the pivots: three windows' highs and
    lows close together, the overnight's at the same prices. No name was kept off another copy's: "Overnight mid" stood on
    "London mid". Now each goes around the ones before it, the pivots' too; a copy taken off leaves its room."""
    got = run([*DRAW, "orNames"], INK + "\n".join(part(STUDIES, n) for n in ("NUM_FONT", "barIndexTo", "orLogical", "orDash", "orLabelLayout", "drawOrLevels", "OrLevelsPrimitive")) + """
put([{ type: 'pivots' }]);
const P = S.inds[0].vals.at(-1).slice(0, 4), item = (label, price) => ({ k: 'line', t0: 0, t1: 9e15, price, color: '#ffffff', width: 1, label, right: true });
const sets = { a: ['Asia', 'London', 'New York'], b: ['Overnight', 'Night'] }, axis = { chart, series: { priceToCoordinate: (v) => 8000 - v } };
S.st = { a: true, b: true }; size.height = 3000;
var orPrims = {};
for (const [k, wins] of Object.entries(sets)) {
  const items = wins.flatMap((w, i) => P.map((p, j) => item(`${w} ${j}`, p + i * 3)));
  const p = new OrLevelsPrimitive(() => (S.st[k] ? { items, tags: [], bars: S.bars, periodMs: 60e3, labels: true, fmt: (v) => v.toFixed(2), font: 11, bg: '#0b1220e6', taken: orNames(k) } : null), 'labels');
  p.attached({ ...axis, requestUpdate() {} });
  orPrims[k] = { labels: p };
}
const paint = () => { said.length = boxes.length = 0; for (const k of Object.keys(orPrims)) orPrims[k].labels.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: (f) => f({ context: ctx, mediaSize: size }) }); indNamesDraw(ctx, size, 'n0'); return said.map(([t], i) => [t, ...boxes[i].slice(0, 4)]); };
const both = paint(); S.st.a = false; const one = paint(); S.st.b = false; const none = paint();
console.log(JSON.stringify({ both, one, none, plain: names().length }));""")
    assert len(got["both"]) == 4 * 5 + 7 and len(got["one"]) == 4 * 2 + 7 and len(got["none"]) == got["plain"] == 7
    for case in ("both", "one"):
        for i, (t, x, y, w, h) in enumerate(got[case]):
            assert not [q for q in got[case][:i] if x < q[1] + q[3] and q[1] < x + w and y < q[2] + q[4] - 1 and q[2] < y + h - 1], (t, y)
    low = {k: min(y for t, _, y, *_ in got[k] if t.startswith("Overnight 0")) for k in ("both", "one")}
    assert low["one"] < low["both"]   # back up by its line once the other set is off


@needs_node
def test_names_of_levels_keep_off_the_newest_bars():
    """Room is kept right of the last bar for the widest name, and only asked for when it changes, not with every trade; a chart that
    has it stays where it is. Where there is less (a phone, a chart scrolled), the note goes, then the price, before a name goes
    over the bars."""
    got = run(DRAW, INK + """
const htfFull = () => S.bars.map(() => [7101.5, 6901.5, 7051.5, 6951.5, 100, 54, 14]);   // (ADR's days are another file's)
const asks = []; let shift = true;
const amtLayout = () => { asks.push(S.indRoom); return shift; };
const n = S.bars.length;
put([{ type: 'adr', len: 1 }, { type: 'swing' }]);
const out = {}, last = (n - 1) * 6 + 3;
scale(6, n - 100, n + 5); indNamesRoom(); indNamesRoom(); out.asks = asks.slice(); out.moved = moved.length;   // too little room: moved to make it
put([]); scale(6, n - 100, n + 60); indNamesRoom();
put([{ type: 'adr', len: 1 }, { type: 'swing' }]); indNamesRoom(); out.kept = moved.length;   // it was there
size.width = 4000; out.wide = names().map((x) => x[0]);
for (const w of [125, 60, 20]) { size.width = last + w; out[w] = names().map(([t, x]) => [t, x - last, x + 5 * t.length - size.width]); }
console.log(JSON.stringify(out));""")
    wide = got["wide"]
    assert len(wide) == 6 and all("% used" in t for t in wide if t.startswith("ADR ") and "inner" not in t)
    assert len(got["asks"]) == 1 and got["asks"][0] >= 5 * max(map(len, wide)) + 10 and (got["moved"], got["kept"]) == (0, 2)
    assert [t for t, *_ in got["125"]] == [t.split(" · ")[0] for t in wide]   # without the note
    assert [t for t, *_ in got["60"]] == ["ADR high", "ADR low", "ADR inner high", "ADR inner low", "Swing high", "Swing low"]   # the name alone
    for w in ("125", "60"):
        assert all(past <= -4 for *_, past in got[w])
    assert all(x > 0 for t, x, _ in got["125"]) and all(x > 0 for t, x, _ in got["60"] if "inner" not in t)
    assert all(past == -4 for *_, past in got["20"])   # no room at all: at the edge


@needs_node
def test_two_kinds_of_marks_on_one_high_are_both_read():
    """Swings and ZigZag at one turn: one arrow, ZigZag's letters past the Swings' ones; at a turn of its own, and alone,
    ZigZag's are at their usual place; no letters cover others, of the copy or of the one before it."""
    got = run(DRAW, INK + """
const marks = (k) => { said.length = arrows.length = 0; S.inds[k].marks.draw(ctx); return [said.slice(), arrows.slice()]; };
const zig = { type: 'zigzag', size: 2 }, turns = (x) => indTurns(x).map((t) => [t.i, t.side]);
scale(60);
put([zig]); const alone = marks(0);
put([{ type: 'swing', len: 8 }, zig]); const first = marks(0), both = marks(1), of = S.inds.map(turns);
put([{ type: 'swing', len: 8, hidden: true }, zig]); const off = marks(1);
console.log(JSON.stringify({ alone, first, both, of, off }));""")
    (text, arrows), (text2, arrows2), (swings, turns) = got["alone"], got["both"], got["of"]
    assert got["off"] == got["alone"] and len(text) + 1 == len(turns) == len(arrows) > 5   # (nothing before the first to say it is higher or how far)
    shared = [t in swings for t in turns]
    assert 0 < sum(shared) < len(turns) and len(arrows2) == shared.count(False)
    usual, on = {x: (t, x, y) for t, x, y in text}, {i * 60: (side, s) for (i, side), s in zip(turns, shared)}
    assert len(text2) > len(turns) - 4
    for t, x, y in text2:
        side, s = on[x]
        assert (t, x, y + side * 11 * s) == usual[x]
    _apart(got["first"][0] + text2)


def _apart(said):
    boxes = [(x - 2.5 * len(t), x + 2.5 * len(t), y) for t, x, y in said]
    for i, (a0, a1, y) in enumerate(boxes):
        assert not [b for b in boxes[:i] if abs(b[2] - y) < 9 and a0 < b[1] and b[0] < a1], said[i]


@needs_node
def test_marks_have_their_letters_where_there_is_room_however_narrow_the_bars():
    """A phone opens at under 2 px a bar: the Swings had their letters from 2 px on only, so none there. Now each mark has them
    unless they would cover a newer one's; the newest always does."""
    got = run(DRAW, INK + """
const marks = (px) => { scale(px); said.length = arrows.length = 0; S.inds[0].marks.draw(ctx); return [said.slice(), arrows.length]; };
put([{ type: 'swing' }]);
console.log(JSON.stringify([marks(1.95), marks(0.3), marks(12)]));""")
    (phone, n), (far, m), (near, k) = got
    assert n == m == k > 20 and len(near) == n - 2   # (the first high and the first low have nothing before them to be higher than)
    assert len(phone) > n * 0.8 and 3 < len(far) < len(phone)
    for x in got:
        _apart(x[0])
        assert x[0][-1][0] == near[-1][0]


# ---- what the price scale makes room for, and the settings that go together -------------------------------------------

@needs_node
def test_a_level_that_is_not_shown_makes_no_room_and_adr_has_its_own_scale():
    """ZigZag's last top and bottom are off to start with, a level each: they squeezed the candles to a strip. On the price's scale
    a level not shown now counts for nothing, as ADR's never do; on a scale of its own ADR has only its levels to go by (they
    went out of view), so there they count."""
    got = run(DRAW + ["priceOnlyLayout", "keepScale"], """
const candles = {}, vol = {}, altSeries = null, hemaLines = () => [], pp = () => 0, htfFull = () => S.bars.map(() => [7101.5, 6901.5, 7051.5, 6951.5, 100, 54, 14]);
chart.panes = () => [{ getSeries: () => made }];
const ranges = (list, at) => { made.length = 0; S.inds = indsFrom(list.map((x, i) => ({ v: 2, id: `n${i}`, ...x }))).map((c) => makeInd(c, at));
  const of = () => S.inds.map((x) => x.plots.filter((p) => p.pl.kind === 'level').map((p) => (p.s.o.autoscaleInfoProvider ? p.s.o.autoscaleInfoProvider(() => 'own') : 'own')));
  const out = [of()]; for (const on of [false, true]) { S.cs = { priceOnly: on }; priceOnlyLayout(); out.push(of()); } return out; };
const own = { pane: 0, lib: 0, k: 0, scale: 'i-n0', tags: false };
console.log(JSON.stringify({ zz: ranges([{ type: 'zigzag' }]), shown: ranges([{ type: 'zigzag', plots: [{ show: true }, {}, {}, {}, {}] }]), sw: ranges([{ type: 'swing' }]),
  adr: ranges([{ type: 'adr' }]), adrOwn: ranges([{ type: 'adr' }], own), zzOwn: ranges([{ type: 'zigzag' }], own) }));""")
    off, on = None, "own"
    assert got["zz"] == [[[off, off]]] * 3
    assert got["shown"] == [[[on, off]], [[on, off]], [[off, off]]]   # (Scale on price only: none)
    assert got["sw"] == [[[on, on]], [[on, on]], [[off, off]]]
    assert got["adr"] == [[[off] * 4]] * 3
    assert got["adrOwn"] == [[[on] * 4]] * 3 and got["zzOwn"] == [[[on, on]]] * 3


@needs_node
def test_zigzags_size_goes_with_its_unit():
    """3 average ranges, then Percent: 3 percent found no turn on a 5-minute chart and 3 points a hundred. The size goes to what the
    new unit starts at while it is still what the old one did; one typed in stays."""
    got = run([], """
const d = IND_DEFS.zigzag, out = {}, ATR = 'Average true ranges', go = (now, was, size) => indUnitMove(d, now, was, size);
for (const c of [6900.25, 62.4, 4210.3, 1.0843, 118000, 0]) { S.lastBar = c ? { c } : null; out[c] = go('Points', ATR, 3); }
S.lastBar = { c: 6900 };
console.log(JSON.stringify({ out, pct: go('Percent', ATR, 3), back: go(ATR, 'Percent', 0.5), on: go('Percent', 'Points', 30), typed: [go('Percent', ATR, 2.5), go(ATR, 'Points', 12)] }));""")
    assert [got["out"][k]["size"] for k in ("6900.25", "62.4", "4210.3", "1.0843", "118000", "0")] == [30, 0.3, 20, 0.005, 600, 20]
    assert (got["pct"], got["back"], got["on"], got["typed"]) == ({"size": 0.5}, {"size": 3}, {"size": 0.5}, [None, None])


@needs_node
def test_settings_that_would_do_nothing_are_not_offered():
    """A mark's letters and a value in the legend have no width and no line style; an indicator of levels and marks only shows no
    label on the price scale; Momentum's two colors are not used while its four are."""
    got = run(DRAW + ["IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indHasTags", "indSchema", "IND_PREC", "IND_TF_NOTE", "IND_WAIT_NOTE", "indTfRows"], """
const out = {};
for (const t of Object.keys(IND_DEFS)) {
  const rows = indSchema(indClean({ type: t, id: 'a', v: 2 })), grey = (on) => rows.filter((x) => x.greyed?.(() => on)).map((x) => x.name);
  out[t] = { tags: rows.some((x) => x.name === 'label'), plain: rows.filter((x) => x.noline).map((x) => x.label), four: grey(true), two: grey(false), redo: rows.find((x) => x.name === 'four')?.redo };
}
console.log(JSON.stringify(out));""")
    assert [t for t, o in got.items() if not o["tags"]] == ["squeeze", "psar", "volma", "rvol", "delta", "pivots", "camarilla", "adr", "swing", "zigzag"]
    assert {t: o["plain"] for t, o in got.items() if o["plain"]} == {
        "adr": ["Average", "Used"], "swing": ["Marks at the highs", "Marks at the lows"], "zigzag": ["Labels at the turns"]}
    c4 = [f"c4_{i}" for i in range(4)]
    assert {t: (o["four"], o["two"], o["redo"]) for t, o in got.items() if o.get("redo")} == {
        "macd": (["p2"], c4, ["p2", *c4]), "squeeze": (["p0"], c4, ["p0", *c4]), "delta": (["p0"], c4, ["p0", *c4])}
