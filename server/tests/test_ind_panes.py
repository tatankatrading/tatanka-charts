"""Indicator panes, as TradingView's: where each standard indicator copy draws (the price pane on its own scale or the
price's, an indicator pane alone or with others), the pane moves, the heights kept, all on the copy's record. web/app.js's
parts and web/ta.js run in node over a stand-in chart (ind_harness.py); the page itself is test_pane_page.py's."""
import json
import shutil
from pathlib import Path

import pytest

from ind_harness import COT, bars, draw_js, node, part, saved_main

ROOT = Path(__file__).resolve().parents[2]
TA, APP, LAYOUT = ((ROOT / "web" / f).read_text() for f in ("ta.js", "app.js", "layout.js"))
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

DRAW = ["IND_COLORS", "IND_SIGNAL", "indsFrom", "indNewId", "valPt", "indFormat", "indPf", "indColor", "indAlpha", "IND_LS", "indStyle",
        "indHistColor", "makeInd", "indParts", "indValueParts", "indFull", "indLagging", "indWindow", "IndLevelsPrimitive", "indLevelsState",
        "IndFillPrimitive", "indFillState", "IchimokuPrimitive", "ichimokuState", "cotRunner", "specSeconds"]
PANES = ["indHome", "indGroup", "indOwnScale", "indPanes", "indLib", "indPlaces", "indsMake"]
EDITS = PANES + ["indPaneEdit", "indPaneKeep", "indPaneOf", "indPaneMove", "pricePaneStep", "pricePaneMove", "indPaneMax", "paneMaxSet", "pricePaneMax", "indPaneFold", "indMoveTo", "indScaleSet", "indById", "indRemove",
                 "indPaneHeights"]
SETUP = f"""
var S = {{ bars: {json.dumps(bars())}, hoverIdx: -1, spec: '5m', symbol: 'ES', cot: {{ symbol: 'ES', rows: {json.dumps(COT)} }}, indCfg: [], inds: [] }};
"""


def run(names, body):
    return node(draw_js(TA, APP, names, SETUP + body))


# ---- a chart saved before draws as it did, through the pane layout ----------------------------------------------------

@needs_node
def test_saved_indicators_draw_through_the_pane_layout_as_main_did():
    """Records in main's format (no pane field) laid out by indPanes and made by indsMake, as indsBuild does now: every
    series is made as main made it (kind, pane, height, options, levels, scale, last points), in main's order, and
    the values read the same. ind_fixtures/main_draw.json is what main (0d0dc29) drew."""
    want = json.loads((Path(__file__).with_name("ind_fixtures") / "main_draw.json").read_text())
    got = run(DRAW + PANES, f"""
const LISTS = {json.dumps(saved_main())}, out = {{}};
for (const [name, list] of Object.entries(LISTS)) {{
  made.length = 0; nPanes = 1;
  const cfg = indsFrom(list), lay = indPanes(cfg), byCopy = indsMake(lay), inds = cfg.map((c) => byCopy.get(c));
  inds.forEach(indFull);
  // each copy's series in the order the chart made them, the copies in the list's order (main made them so)
  const series = inds.flatMap((x) => made.filter((s) => x.plots.some((p) => p.s === s)));
  out[name] = {{ series: series.map(dump), legend: inds.map((x) => (x.c.hidden ? null : indParts(x))), panes: nPanes, cfg }};
}}
console.log(JSON.stringify(out));""")
    assert set(got) == set(want)
    for name, w in want.items():
        g = got[name]
        assert len(g["series"]) == len(w["series"]), name
        for a, b in zip(w["series"], g["series"]):
            a, b = ({**x, "prims": [p for p in x["prims"] if p != "PaneLabelPrimitive"]} for x in (a, b))
            if any(x.get("color") == "rgba(0, 0, 0, 0)" for x in b["last"]):   # SuperTrend's side not drawn now (test_ind_style.py)
                b = {**b, "last": [{"time": x["time"]} for x in b["last"]], "o": {**b["o"], "lastValueVisible": True}}
            assert a == b, (name, a, b)
        for a, b in zip(w["legend"], g["legend"]):
            if b is not None:
                assert a == b, name
        assert g["panes"] == 1 + max(s["pane"] for s in w["series"]), name
        assert not any("pane" in c for c in g["cfg"]), name   # nothing written for them


# ---- where each copy draws ----------------------------------------------------------------------------------------------

LAYOUT_JS = """
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
S.indCfg = [c('rsi', 'r1'), c('stoch', 's1', { g: 'r1' }), c('macd', 'm1', { n: 0 }), c('atr', 'a1', { g: 'price' }), c('ema', 'e1', { g: 'k9', n: 2, h: 0.8 }),
  c('volma', 'v1'), c('volma', 'v2', { g: 'price', scale: 'own' }), c('cci', 'c1', { g: 'price', scale: 'price' }), c('sma', 'p1', { scale: 'own' }),
  c('obv', 'o1', { g: 'r1' })];
const lay = indPanes(), at = indPlaces(lay);
console.log(JSON.stringify({ price: lay.price.map((x) => x.id), panes: lay.panes.map((p) => [p.key, p.list.map((x) => x.id), p.h ?? null]),
  at: Object.fromEntries([...at].map(([x, a]) => [x.id, a])) }));"""


@needs_node
def test_where_each_copy_draws():
    """The price pane's copies, then the panes from the top: those with a place first (MACD, then the EMA moved to a
    pane of its own), then the others in the list's order (RSI's, with Stochastics and OBV merged into it). In a
    shared pane, the copy it was made for has the pane's scale and the first header row, each other one its own
    scale; on the price pane an oscillator's default is its own scale, an average's the price's (Volume MA's, the
    volume's), each as set."""
    out = run(DRAW + PANES, LAYOUT_JS)
    assert out["price"] == ["a1", "v1", "v2", "c1", "p1"]
    assert out["panes"] == [["m1", ["m1"], None], ["k9", ["e1"], 0.8], ["r1", ["r1", "s1", "o1"], None]]
    at = out["at"]
    assert at["m1"] == {"pane": 1, "lib": 1, "k": 0, "scale": "", "h": 0.5}   # (lib: the library's place, none above the price pane)
    assert at["e1"] == {"pane": 2, "lib": 2, "k": 0, "scale": "", "h": 0.8}
    assert at["r1"] == {"pane": 3, "lib": 3, "k": 0, "scale": "", "h": 0.5}
    # Stochastics on RSI's 0 to 100 keeps its values on the axis; OBV, scaled by its own, doesn't
    assert at["s1"] == {"pane": 3, "lib": 3, "k": 1, "scale": "i-s1"} and at["o1"] == {"pane": 3, "lib": 3, "k": 2, "scale": "i-o1", "tags": False}
    assert at["a1"]["scale"] == "i-a1" and at["c1"]["scale"] == "" and at["p1"]["scale"] == "i-p1"
    assert at["v1"]["scale"] == "vol" and at["v2"]["scale"] == "i-v2"
    assert [at[k].get("tags") for k in ("a1", "v1", "v2", "c1", "p1")] == [False, None, False, None, False]   # its own scale: none on the price axis
    assert all(at[k]["pane"] == 0 for k in ("a1", "v1", "v2", "c1", "p1"))


@needs_node
def test_merged_oscillators_keep_their_own_levels_fills_and_scale():
    """RSI and Stochastics in one pane, MACD merged in too: RSI on the pane's scale with its 70, 50, 30 and its fill,
    Stochastics and MACD each on a scale of its own with their own levels (80, 50, 20; MACD's zero) and fill; RSI and
    Stochastics keep their fixed 0 to 100 range (so their levels line up), MACD fits its own values."""
    out = run(DRAW + PANES, """
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
S.indCfg = [c('rsi', 'r1'), c('stoch', 's1', { g: 'r1' }), c('macd', 'm1', { g: 'r1' })];
const byCopy = indsMake(indPanes()), inds = S.indCfg.map((x) => byCopy.get(x));
inds.forEach(indFull);
console.log(JSON.stringify(inds.map((x) => ({ pane: x.at.pane, scales: [...new Set(x.plots.map((p) => p.s.o.priceScaleId ?? ''))],
  levels: x.plots.flatMap((p) => p.s.lines.map((l) => l.price)), fill: !!x.fill, range: x.plots[0].s.o.autoscaleInfoProvider?.() ?? null,
  tags: x.plots.some((p) => p.s.o.lastValueVisible) }))));""")
    rsi, stoch, macd = out
    assert {x["pane"] for x in out} == {1}
    assert rsi["scales"] == [""] and stoch["scales"] == ["i-s1"] and macd["scales"] == ["i-m1"]
    assert rsi["levels"] == [70, 50, 30] and stoch["levels"] == [80, 50, 20] and macd["levels"] == [0]
    assert rsi["fill"] and stoch["fill"]
    assert rsi["range"] == stoch["range"] == {"priceRange": {"minValue": 0, "maxValue": 100}} and macd["range"] is None
    assert rsi["tags"] and stoch["tags"] and not macd["tags"]   # MACD's values on RSI's axis would read as RSI's


# ---- the moves, kept on the records ------------------------------------------------------------------------------------

EDIT_JS = """
let saved = 0;
const indsChanged = () => { saved += 1; }, indsSave = () => { saved += 1; };
const c = (type, id) => indClean({ type, id, v: 2, color: '#123456' });
const recs = () => Object.fromEntries(S.indCfg.map((x) => [x.id, x.pane ?? null]));
const shape = () => { const lay = indPanes(); return [lay.price.map((x) => x.id), ...lay.panes.map((p) => p.list.map((x) => x.id))]; };
S.indCfg = [c('rsi', 'r1'), c('stoch', 's1'), c('macd', 'm1'), c('atr', 'a1'), c('ema', 'e1')];
const out = { start: shape() };
indMoveTo('s1', 'r1');                         // Stochastics into RSI's pane (Move to pane above)
out.merged = { shape: shape(), recs: recs() };
indPaneMove('m1', -1);                         // MACD's pane up
out.up = shape();
indPaneMax('m1', true);
out.max = recs();
indMoveTo('a1', 'price', 'own');               // ATR onto the price pane, its own scale (restores the maximized pane)
out.atr = { shape: shape(), recs: recs() };
indScaleSet('a1', 'price');
out.atrPrice = recs().a1;
indMoveTo('s1', 'new');                        // Stochastics out to a new pane right below RSI's
out.unmerged = { shape: shape(), recs: recs() };
indMoveTo('e1', 'new');                        // the EMA into a pane of its own (below the price pane), then back
out.emaPane = { shape: shape(), rec: recs().e1 };
indMoveTo('e1', 'price', 'price');
out.emaBack = { shape: shape(), rec: recs().e1 };
indMoveTo('a1', 'new');                        // ATR back into a pane: its own id is its pane's key again
out.atrBack = { shape: shape(), rec: recs().a1 };
indMoveTo('m1', 'r1'); indMoveTo('s1', 'r1');  // three in RSI's pane; RSI removed: the others stay; the last one: the pane goes
const panes = indPanes().panes.length;
indRemove('r1');
out.removed = { shape: shape(), panes: [panes, indPanes().panes.length] };
indRemove('m1'); indRemove('s1');
out.gone = { shape: shape(), panes: indPanes().panes.length };
out.saved = saved;
console.log(JSON.stringify(out));"""


@needs_node
def test_the_moves_are_kept_with_each_copy_and_only_what_is_not_its_default():
    out = run(DRAW + EDITS, EDIT_JS)
    assert out["start"] == [["e1"], ["r1"], ["s1"], ["m1"], ["a1"]]
    assert out["merged"]["shape"] == [["e1"], ["r1", "s1"], ["m1"], ["a1"]]
    assert out["merged"]["recs"] == {"r1": {"n": 0}, "s1": {"g": "r1", "n": 0}, "m1": {"n": 1}, "a1": {"n": 2}, "e1": None}   # the EMA: none
    assert out["up"] == [["e1"], ["m1"], ["r1", "s1"], ["a1"]]
    assert out["max"]["m1"] == {"n": 0, "max": True} and out["max"]["r1"] == {"n": 1}
    assert out["atr"]["shape"] == [["a1", "e1"], ["m1"], ["r1", "s1"]]   # (the price pane's in the list's order)
    assert out["atr"]["recs"]["a1"] == {"g": "price"} and out["atr"]["recs"]["m1"] == {"n": 0}   # (restored)
    assert out["atrPrice"] == {"g": "price", "scale": "price"}
    assert out["unmerged"]["shape"] == [["a1", "e1"], ["m1"], ["r1"], ["s1"]] and out["unmerged"]["recs"]["s1"] == {"n": 2}
    assert out["emaPane"]["shape"] == [["a1"], ["e1"], ["m1"], ["r1"], ["s1"]] and out["emaPane"]["rec"] == {"g": "e1", "n": 0}
    assert out["emaBack"]["shape"] == [["a1", "e1"], ["m1"], ["r1"], ["s1"]] and out["emaBack"]["rec"] is None   # as it was
    assert out["atrBack"]["shape"] == [["e1"], ["a1"], ["m1"], ["r1"], ["s1"]] and out["atrBack"]["rec"] == {"n": 0}
    assert out["removed"]["shape"] == [["e1"], ["a1"], ["s1", "m1"]] and out["removed"]["panes"] == [2, 2]
    assert out["gone"] == {"shape": [["e1"], ["a1"]], "panes": 1}


@needs_node
def test_a_dragged_separator_is_kept_against_the_price_pane():
    """The library tells nothing when a separator is dragged: after a press ends, each indicator pane's height against
    the price pane's goes on its copies (every copy of a shared pane), once; nothing while one is maximized."""
    out = run(DRAW + EDITS, """
let saved = 0;
const indsSave = () => { saved += 1; };
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
S.indCfg = [c('rsi', 'r1'), c('stoch', 's1', { g: 'r1' }), c('macd', 'm1')];
S.inds = S.indCfg.map((x) => ({ c: x }));
let f = [1.2, 0.3, 0.75];
chart.panes = () => f.map((x) => ({ getStretchFactor: () => x }));
indPaneHeights();
const first = { recs: S.indCfg.map((x) => x.pane), saved, same: S.inds.every((x, i) => x.c === S.indCfg[i]) };
indPaneHeights();   // nothing moved since
const again = saved;
S.paneMax = true; f = [0.003, 1, 0.003];
indPaneHeights();
console.log(JSON.stringify({ first, again, maxed: saved }));""")
    assert out["first"]["recs"] == [{"n": 0, "h": 0.25}, {"g": "r1", "n": 0, "h": 0.25}, {"n": 1, "h": 0.625}]
    assert out["first"]["saved"] == 1 and out["first"]["same"]
    assert out["again"] == 1 and out["maxed"] == 1


@needs_node
def test_maximize_gives_one_pane_the_chart_and_restore_gives_back_the_heights():
    out = run(DRAW + PANES + ["indPaneSizes", "ppRestore"], """
var layoutControls = () => {};
const set = [], opts = { layout: { panes: { enableResize: true } } }, cls = {};
chart.panes = () => [0, 1, 2].map((i) => ({ getStretchFactor: () => -1, setStretchFactor: (f) => { set[i] = f; } }));
chart.options = () => opts;
chart.applyOptions = (o) => { opts.layout.panes.enableResize = o.layout.panes.enableResize; };
$ = () => ({ classList: { toggle: (k, on) => { cls[k] = on; } } });
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
S.indCfg = [c('rsi', 'r1', { n: 0, h: 0.8 }), c('macd', 'm1', { n: 1, max: true })];
indPaneSizes(indPanes());
const max = { set: [...set], resize: opts.layout.panes.enableResize, cls: cls['pane-max'], S: S.paneMax };
S.indCfg = [c('rsi', 'r1', { n: 0, h: 0.8 }), c('macd', 'm1', { n: 1 })];
indPaneSizes(indPanes());
console.log(JSON.stringify({ max, back: { set: [...set], resize: opts.layout.panes.enableResize, cls: cls['pane-max'], S: S.paneMax } }));""")
    assert out["max"] == {"set": [0.003, 0.003, 1], "resize": False, "cls": True, "S": True}
    assert out["back"] == {"set": [1, 0.8, 0.5], "resize": True, "cls": False, "S": False}


# ---- the record ---------------------------------------------------------------------------------------------------------

@needs_node
def test_the_pane_field_is_cleaned_and_only_kept_when_it_says_something():
    out = run([], """
const t = (pane) => indClean({ type: 'rsi', id: 'r1', pane }).pane ?? null;
console.log(JSON.stringify([t({ g: 'price', scale: 'own', n: 3, h: 0.66666, max: true }), t({ g: 'no spaces', scale: 'left', n: -1, h: 'x', max: 1 }),
  t({ h: 400 }), t({ h: 0 }), t({}), t(null), t({ n: 2.5, g: 'ab12' })]));""")
    assert out == [{"g": "price", "scale": "own", "n": 3, "h": 0.667, "max": True}, None, {"h": 50}, {"h": 0.02}, None, None, {"g": "ab12"}]


@needs_node
def test_the_dialog_and_apply_to_all_charts_keep_each_charts_panes():
    """Settings saved in the Indicators dialog keep where the copy draws. Apply to all charts sends the settings without
    the pane, and the copy on another chart keeps its own (as it keeps its id and eye)."""
    js = draw_js(TA, APP, DRAW + ["IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indHasTags", "indSchema", "indStdValues",
                                  "indFresh", "indRecord", "IND_PREC", "IND_TV", "indDlgTitle", "indStdAdapter", "indById"], SETUP + part(LAYOUT, "tkIndsPut") + """
const indsChanged = () => {}, setWhere = () => 'this chart', hideStudy = () => {};
S.indCfg = [indClean({ type: 'rsi', id: 'r1', v: 2, color: '#123456', pane: { g: 'price', scale: 'price' } })];
const ad = indStdAdapter('r1');
(async () => {
  const sent = await ad.applyAll({ ...ad.values?.() ?? {}, len: 21 });
  const kept = indById('r1');
  const other = [{ type: 'rsi', id: 'x1', len: 9, smooth: 1, color: null, pane: { g: 'm7', n: 1 } }, { type: 'macd', id: 'm7' }];
  const put = tkIndsPut(other, sent);
  console.log(JSON.stringify({ kept: kept.pane, len: kept.len, sent: sent.rec, put: put[0] }));
})();""")
    out = node(js)
    assert out["kept"] == {"g": "price", "scale": "price"} and out["len"] == 21
    assert "pane" not in out["sent"] and out["sent"]["len"] == 21
    assert out["put"]["pane"] == {"g": "m7", "n": 1} and out["put"]["len"] == 21 and out["put"]["id"] == "x1"
