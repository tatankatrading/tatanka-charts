"""The chart's VWAPs (session, RTH, weekly to yearly), as TradingView's VWAP: each its own bands and look, several on a
chart, the legend in each line's color, fills that stop where the VWAP starts over, the dialog's values, and a chart
saved before drawing exactly as it did (vwap_fixtures/main_draw.json: what main's code drew). The app.js parts run in
node with what they call stubbed; the page itself is test_vwap_page.py."""
import json
from pathlib import Path

from test_avwap import LIBS
from test_hunt_web_chart import needs_node, run_app

FIX = Path(__file__).with_name("vwap_fixtures")
BARS = json.loads((FIX / "bars.json").read_text())
MAIN = json.loads((FIX / "main_draw.json").read_text())

# the parts that draw the chart's VWAPs, in the order app.js declares them
DRAW = ["lineOpts", "LINE_DASH", "opHex", "lineLook", "VWAP_BAND", "AV_PLOTS", "hex6", "vwapLook", "VW_ANCHORS", "VW_RE", "VW_MORE",
        "VW_COLORS", "isVw", "vwKeys", "VW_PLAIN", "VW_FRESH", "vwStart", "vwClean", "vwSetClean", "vwOf", "vwName", "timeOf", "vwShown",
        "vwSeries", "vwDrop", "vwPeriod", "vwVal", "vwDrawn", "vwDraw", "vwRender", "vwLive", "vwPrim", "vwValues", "vwDataCells",
        "setStudyData", "updateStudyBar", "avPoint", "vwLegendRow"]
STUBS = LIBS + """
const L = { LineSeries: 'line', LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
const made = [];
const chart = { addSeries: (t, o) => { const s = { o: { ...o }, data: null, applyOptions(x) { Object.assign(this.o, x); }, setData(d) { this.data = d; },
  update(p) { const i = this.data.findIndex((q) => q.time === p.time); if (i >= 0) this.data[i] = p; else this.data.push(p); } }; made.push(s); return s; },
  removeSeries: (s) => { s.gone = true; } };
const S = { st: {}, bars: /*BARS*/, vwSet: {}, vwx: {}, stHidden: {}, ext: null, layersReady: false, hoverIdx: -1, priceFormat: null };
const isTime = () => true, priceOnlyLayout = () => {}, layerSeries = () => {}, drawAvwap = () => {}, px = (v) => v.toFixed(2), orRender = () => {}, orSchedule = () => {};   // (the opening ranges: not these tests')
const rgbPrefix = (hex) => `rgba(${parseInt(hex.slice(1, 3), 16)}, ${parseInt(hex.slice(3, 5), 16)}, ${parseInt(hex.slice(5, 7), 16)}, `;
const line = (s) => ({ color: s.o.color, width: s.o.lineWidth, style: s.o.lineStyle ?? 0, axis: !!s.o.lastValueVisible, visible: !!s.o.visible,
  points: s.o.visible ? s.data.map((p) => p.value ?? null) : null });
const lines = (k) => Object.fromEntries(AV_PLOTS.map(([p]) => [p, S.vwx[k] ? line(S.vwx[k].lines[p]) : { visible: false }]));   // never shown: none made
"""


def run(js, extra=()):
    return run_app([*DRAW, *extra], STUBS.replace("/*BARS*/", json.dumps(BARS)) + "/*APP*/\n" + js)


@needs_node
def test_a_chart_saved_before_draws_its_vwaps_as_it_did():
    """A chart from before (its studies on and off, the one set of 1σ 2σ 3σ switches, no VWAP settings): each line has
    main's color, width, style, no price on the scale, shows where it showed, at main's points; no fills."""
    for name, case in MAIN.items():
        out = run(f"""S.st = {json.dumps(case["st"])};
setStudyData();
console.log(JSON.stringify({{ ve: lines('ve'), vr: lines('vr'), fills: vwPrim.getState().map((x) => x.fills.length) }}));""")
        for key in ("ve", "vr"):
            for plot, want in case["lines"][key].items():
                got = out[key][plot]
                assert got["visible"] == want["visible"], (name, key, plot)
                if want["visible"]:
                    assert got == want, (name, key, plot)
        assert set(out["fills"]) <= {0}, name


@needs_node
def test_each_vwaps_legend_row_is_in_its_lines_color():
    """Audit bug 4: the session VWAP's legend row was amber over a lavender line, and the RTH row had no color. Each row
    is now its line's color, the values of the bands that are on after it in theirs."""
    out = run("""S.st = { ve: true, vr: true };
S.vwSet = { vr: vwClean({ anchor: 'rth', bands: [{ on: true, m: 1 }] }, 'vr') };
setStudyData();
const stCat = () => [{ id: 've', key: 've', name: 'VWAP (session)' }, { id: 'vr', key: 'vr', name: 'VWAP (RTH)' }];
const stOn = (it) => !!S.st[it.key], avLegendRows = () => [], baseOf = (k) => k, VP_KINDS = [], TATANKA_SET = [];
S.inds = [];
/*ROWS*/
const rows = legendRows(S.bars.at(-1));
console.log(JSON.stringify({ rows: rows.map((r) => r.parts || [[r.text, r.color]]), colors: { ve: S.vwx.ve.lines.v.o.color, vr: S.vwx.vr.lines.v.o.color,
  vrUp: S.vwx.vr.lines.u1.o.color } }));""".replace("/*ROWS*/", ""), ["legendRows", "indLegendRows"])
    ve, vr = out["rows"]
    assert ve == [["VWAP (session) 6803.00", out["colors"]["ve"]]] and out["colors"]["ve"] == "#b39ddb"
    assert vr[0] == ["VWAP (RTH) 6804.25", "#4dd0e1"] and out["colors"]["vr"] == "#4dd0e1"
    # its band 1, in the band's color (the line itself is drawn see-through: 53% opaque)
    assert vr[1:] == [[" 6805.50", "#4dd0e1"], [" 6803.00", "#4dd0e1"]] and out["colors"]["vrUp"] == "#4dd0e187"


@needs_node
def test_each_vwap_has_bands_of_its_own():
    """Audit bug 6: one set of band switches drew bands on both VWAPs. The session VWAP's bands 1 and 2 at 1.5 and 2.5
    standard deviations, the RTH VWAP's none: only the session VWAP's are drawn, where its multipliers put them, and
    the switches from before no longer reach a VWAP with settings of its own."""
    out = run("""S.st = { ve: true, vr: true, b1: true, b2: true, b3: true };
S.vwSet = vwSetClean({ ve: { bands: [{ on: true, m: 1.5 }, { on: true, m: 2.5 }, { on: false, m: 3 }] }, vr: { anchor: 'rth' } });
setStudyData();
console.log(JSON.stringify({ ve: lines('ve'), vr: lines('vr') }));""")
    ve, vr = out["ve"], out["vr"]
    assert [ve[p]["visible"] for p in ("u1", "l1", "u2", "l2", "u3", "l3")] == [True, True, True, True, False, False]
    assert not any(vr[p]["visible"] for p in ("u1", "l1", "u2", "l2", "u3", "l3")) and vr["v"]["visible"]
    m, sd = BARS[-1]["st"][0], BARS[-1]["st"][1]
    assert ve["u1"]["points"][-1] == m + 1.5 * sd and ve["l2"]["points"][-1] == m - 2.5 * sd


@needs_node
def test_percentage_bands_and_any_multiplier():
    """TradingView's Percentage bands: a multiplier of 0.5 is 0.5% of the VWAP above and below; and the legend and data
    window name them so."""
    out = run("""S.st = { vw_2: true };
S.vwSet = vwSetClean({ vw_2: { anchor: 'week', mode: 'pct', bands: [{ on: true, m: 0.5 }, { on: false }, { on: true, m: 1.25 }] } });
setStudyData();
console.log(JSON.stringify({ l: lines('vw_2'), vals: vwValues('vw_2', 4).map(([k, v]) => [k, v]), cells: vwDataCells(4) }));""")
    m = BARS[-1]["st"][4]   # the week's VWAP
    assert out["l"]["v"]["points"][-1] == m
    assert abs(out["l"]["u1"]["points"][-1] - m * 1.005) < 1e-9 and abs(out["l"]["l3"]["points"][-1] - m * (1 - 0.0125)) < 1e-9
    assert [k for k, _ in out["vals"]] == ["VWAP", "+0.5%", "−0.5%", "+1.25%", "−1.25%"]
    assert out["cells"][0] == ["VWAP (week)", f"{m:.2f}"]


@needs_node
def test_several_vwaps_each_from_its_period_with_its_own_name_and_color():
    """Session, weekly and monthly VWAPs on one chart: each line from its period's values on the bars (bar.st), named
    by its period; + Add another takes the next period and color the chart doesn't have, up to 8 VWAPs."""
    out = run("""const toast = (m) => { S.toast = m; }, studiesChanged = () => {}, setLayers = () => {}, vwSave = () => {};
const TK_MULTI = false, layersAt = [];
S.st = { ve: true, vr: false };
const added = [vwAdd(), vwAdd()];
setStudyData();
const more = [vwAdd(), vwAdd(), vwAdd(), vwAdd(), vwAdd()];
console.log(JSON.stringify({ added, more, toast: S.toast, keys: vwKeys(), names: vwKeys().map(vwName),
  anchors: vwKeys().map((k) => vwOf(k).anchor), colors: vwKeys().map((k) => vwOf(k).plots.v.color),
  v: ['ve', 'vw_2', 'vw_3'].map((k) => lines(k).v.points.at(-1)), u1: lines('vw_2').u1.visible, fills: vwPrim.getState().map((x) => x.fills.length) }));""",
              ["vwAdd"])
    assert out["added"] == ["vw_2", "vw_3"]
    assert out["anchors"][:4] == ["session", "rth", "week", "month"] and out["names"][:4] == ["VWAP (session)", "VWAP (RTH)", "VWAP (week)", "VWAP (month)"]
    st = BARS[-1]["st"]
    assert out["v"] == [st[0], st[4], st[6]]
    assert out["u1"] is True and out["fills"] == [0, 1, 1]   # a new one: band 1 and its fill, as TradingView's
    assert len(set(out["colors"])) == len(out["colors"])
    assert out["more"] == ["vw_4", "vw_5", "vw_6", "vw_7", None] and "Up to 8 VWAPs" in out["toast"]
    # then the RTH period (the RTH VWAP is off here), then weeks again, numbered
    assert out["anchors"][4:] == ["quarter", "year", "rth", "week"] and out["names"][6:] == ["VWAP (RTH)", "VWAP (week) 2"]


@needs_node
def test_a_fill_stops_where_its_vwap_starts_over():
    """The fill between a session VWAP's bands is drawn per session (and not over the RTH VWAP's nights): never one
    shape across the 17:00 CT open, where the VWAP starts again at the first trade's price."""
    out = run("""const t0 = Date.UTC(2026, 10, 16, 21);   // Monday 15:00 CT to its 16:00 close, then Tuesday's session from 17:00
S.bars = Array.from({ length: 24 }, (_, i) => ({ t: t0 + (i < 12 ? i : i + 12) * 300e3, seq: i + 1, st: [6800 + i, 2, null, null, 6800, 3, 6800, 3, 6800, 3, 6800, 3] }));
S.st = { ve: true };
S.vwSet = vwSetClean({ ve: { bands: [{ on: true, m: 1 }], fills: [{ on: true }] } });
setStudyData();
const shapes = [];
const ctx = { set fillStyle(c) {}, beginPath() { shapes.push(0); }, moveTo() { shapes[shapes.length - 1] += 1; }, lineTo() { shapes[shapes.length - 1] += 1; }, closePath() {}, fill() {} };
vwPrim.p = { chart: { timeScale: () => ({ getVisibleLogicalRange: () => ({ from: 0, to: 23 }), logicalToCoordinate: (i) => i * 10 }) },
  series: { priceToCoordinate: (v) => v } };
vwPrim.drawFills(ctx);
console.log(JSON.stringify({ shapes, periods: [...new Set(S.vwx.ve.vals.map((v) => v[2]))] }));""")
    assert out["periods"] == ["2026-11-16", "2026-11-17"]
    assert out["shapes"] == [2 * 12, 2 * 12]   # the 12 bars before 17:00 CT, the 12 after: each its own shape


@needs_node
def test_the_dialogs_values_and_back():
    """The Indicators dialog edits a VWAP as TradingView's Inputs and Style; its values back are the same settings,
    a new VWAP color goes to the lines and fills that had it, and its defaults keep its period and color."""
    out = run("""S.st = { vw_2: true };
S.vwSet = vwSetClean({ vw_2: { anchor: 'month', plots: { v: { color: '#64b5f6' }, u2: { color: '#ff0000' } } } });
const a = vwOf('vw_2'), v = vwDlgValues(a), same = vwDlgRecord('vw_2', v, a);
const moved = vwDlgRecord('vw_2', { ...v, p_v: { ...v.p_v, color: '#00ff00' }, m1: 1.5, mode: 'Percentage', anchor: 'Year' }, a);
console.log(JSON.stringify({ v, same: JSON.stringify(same) === JSON.stringify(a), moved, fresh: vwFresh('vw_2'), schema: vwSchema().map((x) => [x.group, x.label]) }));""",
              ["VW_MODES", "vwSchema", "vwDlgValues", "vwDlgRecord", "vwFresh"])
    assert out["same"]
    assert out["v"]["anchor"] == "Month" and out["v"]["mode"] == "Standard deviation" and out["v"]["b1"] is True and out["v"]["m1"] == 1
    assert out["v"]["p_u1"] == {"show": True, "color": "#64b5f6", "opacity": 53, "width": 1, "dash": "dashed"}
    mv = out["moved"]
    assert mv["anchor"] == "year" and mv["mode"] == "pct" and mv["bands"][0] == {"on": True, "m": 1.5}
    assert mv["plots"]["u1"]["color"] == "#00ff00" and mv["plots"]["u2"]["color"] == "#ff0000" and mv["fills"][0]["color"] == "#00ff00"
    assert out["fresh"]["anchor"] == "month" and out["fresh"]["plots"]["v"]["color"] == "#64b5f6" and out["fresh"]["bands"][0]["on"] is True
    assert ["Inputs", "Anchor period"] in out["schema"] and ["Inputs", "Band 2 multiplier"] in out["schema"]
    assert ["Style", "Lower band 3"] in out["schema"] and ["Style", "Fill 1"] in out["schema"] and ["Style", "Prices on the price scale"] in out["schema"]


@needs_node
def test_live_trades_move_the_lines_and_a_new_bar_adds_on():
    """The server's bars come with a trade: the forming bar's new values (a new object, as applyBars gets it) move its
    point on each line drawn, and a new bar adds one; the values the fills read follow. Then a whole redraw is the same."""
    out = run("""S.st = { ve: true, vw_2: true };
S.vwSet = vwSetClean({ ve: { bands: [{ on: true, m: 1 }] }, vw_2: { anchor: 'week', bands: [{ on: true, m: 2 }] } });
setStudyData();
const last = S.bars.at(-1), st = (d) => last.st.map((x, i) => (x == null ? x : x + d * (i % 2 ? 0.25 : 1)));
const forming = { ...last, c: last.c + 1, st: st(1) };   // the same bar, a trade later
updateStudyBar(forming); S.bars[S.bars.length - 1] = forming;
const next = { ...last, t: last.t + 300e3, seq: last.seq + 1, st: st(2) };   // the next bar opens
updateStudyBar(next); S.bars.push(next);
const live = { ve: lines('ve'), vw_2: lines('vw_2'), vals: S.vwx.ve.vals.length, val: S.vwx.vw_2.vals.at(-1) };
setStudyData();
console.log(JSON.stringify({ live, redraw: { ve: lines('ve'), vw_2: lines('vw_2') }, n: S.bars.length }));""")
    live, redraw = out["live"], out["redraw"]
    assert live["ve"] == redraw["ve"] and live["vw_2"] == redraw["vw_2"]
    assert live["vals"] == out["n"] == len(BARS) + 1 and len(live["ve"]["v"]["points"]) == len(BARS) + 1
    st = BARS[-1]["st"]
    assert live["ve"]["v"]["points"][-2:] == [st[0] + 1, st[0] + 2] and live["val"][:2] == [st[4] + 2, (st[5] + 0.5) * 1]
