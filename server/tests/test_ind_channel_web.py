"""The Alerts dialog's channel conditions for an indicator (Entering, Exiting, Inside, Outside Channel) and "Add alert…"
from every standard indicator's copy on the chart. web/app.js's parts and web/ta.js in node (ind_harness.py): what a
channel starts with for each indicator, what Save sends, the server's check of it and back through an edit, the list's
text and the hint. Then the page in Chrome through Playwright (chan_page.js) on a sim server, at 1400 wide and at phone
widths (360 and 390). CHAN_PAGE_SHOTS: where its screenshots go (default: the test's temp dir)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from chartsrv import ind_alerts as ia
from ind_harness import draw_js, node, part
from test_plus_price import _playwright, _sim_server

ROOT = Path(__file__).resolve().parents[2]
TA, APP = (ROOT / "web" / "ta.js").read_text(), (ROOT / "web" / "app.js").read_text()
PARSE32 = part((ROOT / "web" / "studies.js").read_text(), "parse32")   # what the dialog reads a number with (app.js num)
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

PARTS = ["IND_SPECS", "IND_SPEC_WORDS", "indSpecOk", "alSpecs", "IND_AGAINST", "indAgainstOf", "indIsPrice", "indVsList", "indLineNote", "indNotes", "indLinePicked", "IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indDlgBuild",
         "indDlgSetting", "indDlgLines", "indDlgDefaults", "indAgainst", "IND_CHAN_PAIR", "indChanDefaults", "OPS", "CHANNEL", "IND_CHANNEL",
         "indAlertSpec", "specWords", "indSpecNote", "specSeconds", "indDlgBody", "indChanBody", "indLineName", "indLineNew", "indRun",
         "indDlgFill", "indDlgSync", "indChanHint", "indChanName", "same", "sameAlert", "indBase"]
# the dialog's fields as objects (a select's options: what replaceChildren put in); the fields indDlgBuild makes are
# found by their id
DLG = r"""
var S = { bars: [], spec: '5m', symbol: 'ES', rth: false, instruments: { ES: {} }, indCfg: [] };
const els = {}, toasts = [];
$ = (q) => (els[q] ||= { value: '', hidden: false, textContent: '', options: [], replaceChildren(...k) { this.options = k; }, setAttribute() {},
  focus() {} });
const document = { createElement: (t) => { const e = { tag: t, setAttribute() {}, append() {} };
  return new Proxy(e, { set(o, k, v) { o[k] = v; if (k === 'id') els[`#${v}`] = o; return true; } }); } };
class Option { constructor(t, v) { this.textContent = t; this.value = v; } }
const dlg = { on: 'close' }, toast = (m) => toasts.push(m), num = (v) => parse32(v), setOn = (v) => { dlg.on = v; };
const look = () => ({ cw: $('#al-cw').value, u: $('#al-cu').value, uv: String($('#al-cuv').value), l: $('#al-cl').value, lv: String($('#al-clv').value),
  cws: $('#al-cw').options.map((o) => o.value), bounds: $('#al-cu').options.map((o) => o.value) });
// a new alert from a copy (Add alert… in its menu), the operator picked: what Save sends, or the toast
const make = (copy, op, set = {}) => {
  S.indCfg = [copy];
  $('#al-src').value = `i:${copy.type}`;
  indDlgDefaults(copy.type, copy);
  $('#al-op').value = op;
  for (const [k, v] of Object.entries(set)) $(k).value = v;
  dlg.edit = null;
  return indDlgBody({ symbol: 'ES' }, copy.type) || toasts.splice(0);
};
"""


def run(body: str):
    return node(draw_js(TA, APP, PARTS, PARSE32 + DLG + body))


def same_order(x, y) -> bool:
    """Equal (2 and 2.0 alike), with the keys in the same order all the way down: as the dialog's JSON compares them."""
    if isinstance(x, dict) and isinstance(y, dict):
        return list(x) == list(y) and all(same_order(x[k], y[k]) for k in x)
    return x == y


# ---- what a channel starts with ---------------------------------------------------------------------------------------

@needs_node
def test_a_channel_starts_on_the_copys_bands_or_its_levels():
    """A band indicator: the price between the copy's upper and lower lines (Bollinger, Keltner, Donchian, regression;
    Ichimoku's cloud; Pivots' R1 and S1, Camarilla's R3 and S3). An oscillator: its line between its highest and lowest
    levels shown, as the copy has them (RSI 70 and 30, or its own 80 and 20), else its bands when drawn. Anything else:
    its line, or the price against it, and values to type. The price is offered only for an indicator drawn on it."""
    out = run(r"""
const out = {};
for (const t of Object.keys(IND_DEFS)) {
  if (!IND_DEFS[t].lines.length) continue;
  S.indCfg = [];
  $('#al-src').value = `i:${t}`;
  indDlgDefaults(t);
  out[t] = look();
}
const rsi = (x) => { const c = indClean({ type: 'rsi', id: 'r', v: 2, ...x }); S.indCfg = [c]; indDlgDefaults('rsi', c); return look(); };
out.rsiOwn = rsi({ levels: [{ value: 80 }, { value: 50 }, { value: 20 }, { value: 95, show: false }] });
out.rsiBands = rsi({ ma: { smooth: 'bb' }, levels: [{ value: 70, show: false }] });
console.log(JSON.stringify(out));""")
    band = lambda u, lo: {"cw": "price", "u": f"l:{u}", "uv": "", "l": f"l:{lo}", "lv": ""}   # noqa: E731
    vals = lambda w, hi, lo: {"cw": w, "u": "value", "uv": hi, "l": "value", "lv": lo}   # noqa: E731
    want = {
        **{t: band("upper", "lower") for t in ("boll", "kelt", "donch", "linreg")},
        "ichimoku": band("spanA", "spanB"), "pivots": band("r1", "s1"), "camarilla": band("r3", "s3"),
        **{t: {"cw": "price", "u": "l:v", "uv": "", "l": "value", "lv": ""} for t in ("ema", "sma", "wma", "hma", "vwma", "dema", "tema",
                                                                                      "smma", "psar", "supertrend")},
        "rsi": vals("rsi", "70", "30"), "stoch": vals("k", "80", "20"), "stochrsi": vals("v", "0.8", "0.2"), "willr": vals("v", "-20", "-80"),
        "cci": vals("v", "100", "-100"), "mfi": vals("v", "80", "20"),
        **{t: vals(w, "", "") for t, w in (("macd", "macd"), ("mom", "v"), ("roc", "v"), ("adx", "adx"), ("atr", "v"), ("obv", "v"),
                                           ("volma", "v"), ("rvol", "v"))},
        "rsiOwn": vals("rsi", "80", "20"), "rsiBands": {"cw": "rsi", "u": "l:bbu", "uv": "", "l": "l:bbl", "lv": ""},
    }
    for t, w in want.items():
        assert {k: out[t][k] for k in w} == w, t
    assert out["boll"]["cws"] == ["price", "upper", "middle", "lower"] and out["boll"]["bounds"] == ["l:upper", "l:middle", "l:lower", "value"]
    assert out["rsi"]["cws"] == ["rsi", "avg"] and out["stochrsi"]["cws"] == ["v"] and out["volma"]["cws"] == ["v"]   # no price off it
    assert out["rsiBands"]["cws"] == ["rsi", "avg", "bbu", "bbl"]


# ---- what Save sends, the server's check, and back through an edit ----------------------------------------------------

CASES = [   # [copy, operator, fields set after the defaults]
    [{"type": "boll", "len": 20, "dev": 2.5}, "enter", {}],
    [{"type": "kelt", "len": 20, "mult": 2, "src": "close", "ma": {"basis": "ema", "bands": "atr"}}, "exit", {}],
    [{"type": "ichimoku"}, "inside", {}],
    [{"type": "donch", "len": 20}, "outside", {"#al-cl": "value", "#al-clv": "6790.25"}],
    [{"type": "rsi", "len": 9, "smooth": 3}, "inside", {}],
    [{"type": "rsi", "len": 9}, "outside", {"#al-cuv": "30", "#al-clv": "70"}],   # typed the wrong way round: kept in order
    [{"type": "stoch"}, "enter", {"#al-cw": "d"}],
    [{"type": "cci", "ma": {"smooth": "bb"}}, "exit", {"#al-cu": "l:bbu", "#al-cl": "l:bbl"}],
    [{"type": "pivots", "range": "Weekly"}, "enter", {}],
    [{"type": "ema", "len": 50}, "inside", {"#al-clv": "6800"}],
]


@needs_node
def test_save_sends_a_channel_the_server_keeps_and_an_edit_shows_it_again():
    """Each case through Save: its series and bounds with the copy's settings; the server's clean_params takes it as
    sent (the order too, as an edit compares it), names it as the list does; the edit opens on it (indDlgFill) and,
    unchanged, sends it again and is the same alert (a PATCH: it keeps what it saw)."""
    bodies = run(f"console.log(JSON.stringify({json.dumps(CASES)}.map(([c, op, set]) => make(indClean({{ ...c, id: 'x', v: 2 }}), op, set))));")
    kept = []
    for (copy, op, _), b in zip(CASES, bodies):
        assert isinstance(b, dict), (copy, b)
        assert (b["kind"], b["direction"], b["spec"], b["on"], b["rth"]) == ("ind", op, "5m", "close", False)
        p = ia.clean_params(b["a"], b["b"], b["spec"], b["on"], b["direction"], b["rth"], b["c"])
        assert same_order({k: p[k] for k in ("a", "b", "c")}, {k: b[k] for k in ("a", "b", "c")}), (copy, p, b)
        kept.append({"kind": "ind", "params": {**p, "every_min": 5}})
    assert bodies[0]["a"] == {"ind": "price"} and bodies[0]["b"] == {"ind": "boll", "line": "upper", "len": 20, "dev": 2.5}
    assert bodies[5]["b"] == {"value": 70} and bodies[5]["c"] == {"value": 30}
    assert bodies[6]["a"]["line"] == "d" and bodies[3]["c"] == {"value": 6790.25}
    out = run(f"""
const kept = {json.dumps(kept)}, bodies = {json.dumps(bodies)};
console.log(JSON.stringify(kept.map((a, i) => {{
  dlg.edit = a;
  $('#al-src').value = `i:${{indBase(indRun(a.params).ind)}}`;
  indDlgFill(a.params);
  const shown = look(), b = indDlgBody({{ symbol: 'ES' }}, indRun(a.params).ind);
  return {{ src: $('#al-src').value, op: $('#al-op').value, shown, same: same(b, bodies[i]), patch: sameAlert(a, b), name: indChanName(a.params) }};
}})));""")
    for (copy, op, _), o, k in zip(CASES, out, kept):
        assert o["src"] == f"i:{copy['type']}" and o["op"] == op and o["same"] and o["patch"], (copy, o)
        assert o["name"] == ia.channel_name(k["params"]), (o["name"], ia.channel_name(k["params"]))
    assert [o["name"] for o in out[:6]] == ["Bollinger(20,2.5) Lower to Upper", "Keltner(20,2,close,EMA,ATR) Lower to Upper",
                                             "Ichimoku(9,26,52,26) Span B to Span A", "6790.25 to Donchian(20) Upper",
                                             "30 to 70", "30 to 70"]


@needs_node
def test_save_says_what_is_missing_or_wrong():
    out = run(r"""
const boll = indClean({ type: 'boll', id: 'b', v: 2 }), rsi = indClean({ type: 'rsi', id: 'r', v: 2 });
console.log(JSON.stringify([
  make(rsi, 'enter', { '#al-cuv': '' }), make(rsi, 'enter', { '#al-clv': 'x' }), make(rsi, 'inside', { '#al-cuv': '50', '#al-clv': '50' }),
  make(boll, 'exit', { '#al-cl': 'l:upper' }), make(boll, 'exit', { '#al-cw': 'upper' }), make(boll, 'exit', { '#al-cw': 'lower' }),
  make(boll, 'inside', { '#al-cu': 'value', '#al-cuv': '7000', '#al-cl': 'value', '#al-clv': '6900' }),
  make(rsi, 'cross'),   // a crossing as before: no c
]));""")
    assert out[:7] == [["Enter the upper bound"], ["Enter the lower bound"], ["Pick two different bounds"], ["Pick two different bounds"],
                       ["Pick bounds other than the line it watches"], ["Pick bounds other than the line it watches"],
                       ["Pick a line of the indicator for a bound (for two prices, make a Price alert)"]]
    assert "c" not in out[7] and out[7]["b"] == {"value": 70} and out[7]["direction"] == "cross"


@needs_node
def test_the_list_text_and_the_hint():
    """The Alerts tab names a channel lower bound to upper, as the server's describe; the hint says what fires and that
    on a bound is inside, and why a Donchian channel never sees the price leave."""
    out = run(r"""
const p = (a, b, c, d) => ({ a, b, c, spec: '5m', on: 'close', direction: d });
const bb = (line) => ({ ind: 'boll', line, len: 20, dev: 2 });
console.log(JSON.stringify({
  names: [indChanName(p({ ind: 'price' }, bb('upper'), bb('lower'))), indChanName(p({ ind: 'rsi', line: 'rsi', len: 14, smooth: 3 }, { value: 70 }, { value: 30 })),
    indChanName(p({ ind: 'price' }, bb('upper'), { value: 6800 })), indChanName(p({ ind: 'price' }, { ind: 'pivots', line: 'r1', range: 'Daily' }, { ind: 'pivots', line: 's1', range: 'Daily' }))],
  hints: [indChanHint('boll', 'enter', 'price'), indChanHint('rsi', 'exit', 'rsi'), indChanHint('stoch', 'inside', 'k'), indChanHint('donch', 'outside', 'price'),
    indChanHint('donch', 'inside', 'upper')],
}));""")
    assert out["names"] == ["Bollinger(20,2) Lower to Upper", "30 to 70", "6800 to Bollinger(20,2) Upper", "Pivots(Daily) S1 to R1"]
    assert out["hints"] == [
        "Fires when the price is inside the channel and was outside it at the previous bar's close. On a bound counts as inside.",
        "Fires when RSI is outside the channel and was inside it at the previous bar's close. On a bound counts as inside.",
        "Fires each bar %K is inside the channel. On a bound counts as inside.",
        "Fires each bar the price is outside the channel. On a bound counts as inside. The price never leaves a Donchian channel: "
        "its lines take in each bar's own high and low.",
        "Fires each bar Upper is inside the channel. On a bound counts as inside."]


def test_the_server_names_a_channel_as_the_list_does():
    """(The other side of the list's names above.)"""
    bb = lambda line: {"ind": "boll", "line": line, "len": 20, "dev": 2}   # noqa: E731
    pv = lambda line: {"ind": "pivots", "line": line, "range": "Daily"}   # noqa: E731
    names = [ia.channel_name(ia.clean_params(a, b, "5m", "close", "enter", c=c)) for a, b, c in [
        ({"ind": "price"}, bb("upper"), bb("lower")), ({"ind": "rsi", "line": "rsi"}, {"value": 70}, {"value": 30}),
        ({"ind": "price"}, bb("upper"), {"value": 6800}), ({"ind": "price"}, pv("r1"), pv("s1"))]]
    assert names == ["Bollinger(20,2) Lower to Upper", "30 to 70", "6800 to Bollinger(20,2) Upper", "Pivots(Daily) S1 to R1"]


# ---- the page in Chrome -----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (chan_page.js): what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("chan")
    shots = Path(os.environ.get("CHAN_PAGE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("chan_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def test_add_alert_from_every_indicators_legend_row_and_pane_header(page):
    """Every standard indicator with alerts, as a copy with its own settings on the price pane (its legend row) and in a
    pane of its own (its pane's header): Add alert… in its menu opens the dialog on that indicator with that copy's
    settings, its first line, the chart's timeframe; Create makes the alert, which the server takes."""
    seen = page["every"]
    assert len(seen) == 2 * 41 and [x["where"] for x in seen] == ["legend", "pane"] * 41
    for x in seen:
        assert x["src"] == f"i:{x['type']}" and x["spec"] == ("1D" if x["type"] == "adr" else "5m") and x["line"] == x["first"], x
        assert x["params"] == x["want"], x
        assert x["created"], x
    # what each line starts against (as before): an EMA's the price, RSI's 70, MACD's its signal; ATR, OBV and Volume
    # MA a value to type, as nothing else means much against them
    against = {x["type"]: x["against"] for x in seen}
    assert against["ema"] == "price" and against["rsi"] == "value" and against["macd"] == "l:avg" and against["stoch"] == "l:d"
    assert [t for t, v in against.items() if v == "value to type"] == ["atr", "bbw", "obv", "volma"]


def test_a_channel_alert_from_a_bollinger_copy(page):
    """Add alert… on a Bollinger copy, then Entering channel: the price before it, the copy's upper and lower lines as
    the bounds, what fires said under them; Create makes it, the Alerts tab names it; clicking it opens it as it was,
    and Save with nothing changed keeps it (the same alert); another condition replaces it."""
    c = page["chan"]
    assert c["rows"] == {"cw": True, "iline": False, "vs": False, "cu": True, "cl": True, "hint": True, "cuv": False, "clv": False}
    assert (c["cw"], c["cu"], c["cl"]) == ("price", "l:upper", "l:lower")
    assert c["ops"] == ["cross", "above", "below", "gt", "lt", "enter", "exit", "inside", "outside"]
    assert c["hint"].startswith("Fires when the price is inside the channel and was outside it")
    assert c["list"] == "ES price Entering channel Bollinger(20,2) Lower to Upper on 5m bar close"
    assert c["edit"] == {"op": "enter", "cw": "price", "cu": "l:upper", "cl": "l:lower", "len": "20", "dev": "2"}
    assert c["saved"] == {"same": True, "count": 1}
    assert c["replaced"]["direction"] == "inside" and c["replaced"]["count"] == 1 and c["replaced"]["other"]
    r = page["rsi"]
    assert (r["cw"], r["cu"], r["uv"], r["cl"], r["lv"]) == ("rsi", "value", "70", "value", "30")
    assert r["rows"]["cuv"] and r["rows"]["clv"] and r["rows"]["cw"]   # RSI and its smoothing line: which one it watches
    assert r["list"] == "ES RSI(14,3) Outside channel 30 to 70 on 5m bar close"
    assert page["priceOps"] == {"inside": [True, True], "outside": [True, True], "enter": [False, False]}


@pytest.mark.parametrize("width", [360, 390])
def test_the_channel_dialog_fits_a_phone(page, width):
    """At 360 and 390 wide: the dialog within the screen, every field of it within the dialog, nothing to scroll
    sideways."""
    f = page["phone"][str(width)]
    assert f["sheet"][0] >= 0 and f["sheet"][2] <= width, f
    assert f["outside"] == [] and f["scrollW"] <= width, f
