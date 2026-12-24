"""Runs the standard indicators' drawing code of web/app.js (and web/ta.js) in node over a stand-in chart that keeps what
each series was made with: its options, price lines, primitives and data. Used by test_ind_style.py; the same code over
main's files (before copies kept their style, 0d0dc29) made ind_fixtures/main_draw.json, what main drew for saved
records, so the upgrade can be held to it."""
import json
import random
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from chartsrv.sessions import CT

WEB = Path(__file__).resolve().parents[2] / "web"


def span(lines: list[str], name: str) -> tuple[int, int]:
    """Where a top-level declaration starts and ends (line indexes): to where its brackets close."""
    head = re.compile(rf"^(?:async )?(?:function|class) {re.escape(name)}\b|^(?:const|let) (?:.*?, )?{re.escape(name)} = ")
    start = next(i for i, line in enumerate(lines) if head.match(line))
    depth = 0
    for i in range(start, len(lines)):
        depth += sum(lines[i].count(c) for c in "({[") - sum(lines[i].count(c) for c in ")}]")
        if depth <= 0:
            return start, i
    raise AssertionError(f"{name}: no end")


def part(src: str, name: str) -> str:
    lines = src.split("\n")
    a, b = span(lines, name)
    return "\n".join(lines[a:b + 1])


def node(js: str):
    """Runs js in node from a file; what it logs last is the result (JSON)."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True, check=False)
    Path(f.name).unlink()
    assert r.returncode == 0, r.stderr[-4000:]
    return json.loads(r.stdout.strip().split("\n")[-1])


def bars(n=160, seed=5):
    """5-minute ES bars over two sessions (pivots need the day before), a seeded random walk with delta."""
    rnd, out, p = random.Random(seed), [], 6800.0
    t = int(datetime(2026, 11, 16, 17, tzinfo=CT).timestamp() * 1000) - 300 * 300_000
    for i in range(n * 2):
        o = p
        c = round((p + (rnd.random() - 0.5) * 6) * 4) / 4
        out.append({"t": t + i * 300_000, "o": o, "h": max(o, c) + 0.5, "l": min(o, c) - 0.5, "c": c, "v": rnd.randrange(50, 900),
                    "d": rnd.randrange(-80, 80), "seq": i + 1})
        p = c
    return out


# The stand-in chart and page: series keep their options, price lines, primitives (by class) and data.
STUBS = r"""
const L = { LineSeries: 'Line', HistogramSeries: 'Histogram', CandlestickSeries: 'Candlestick',
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2, LargeDashed: 3, SparseDotted: 4 }, LineType: { Simple: 0, WithSteps: 1, Curved: 2 } };
const made = [];
let nPanes = 1;
const paneApi = (i) => ({ i, setStretchFactor(f) { made.filter((s) => s.pane === i).forEach((s) => { s.stretch = f; }); }, attachPrimitive() {},
  detachPrimitive() {}, getHTMLElement: () => null });
const chart = {
  panes: () => Array.from({ length: nPanes }, (_, i) => paneApi(i)),
  addSeries(type, o, pane = 0) {
    if (pane >= nPanes) nPanes = pane + 1;
    const s = { type, o: { ...o }, pane, lines: [], prims: [], data: [], scale: null,
      createPriceLine(x) { this.lines.push(x); return x; }, attachPrimitive(p) { this.prims.push(p); p.attached?.({ series: this, requestUpdate() {} }); },
      priceScale() { return { applyOptions: (x) => { s.scale = x; } }; }, getPane: () => paneApi(pane), setData(d) { this.data = d; },
      update(p) { const d = this.data; if (d.length && d[d.length - 1].time === p.time) d[d.length - 1] = p; else d.push(p); },
      applyOptions(x) { Object.assign(this.o, x); }, priceToCoordinate: (v) => 1000 - v / 10, options() { return this.o; } };
    made.push(s);
    return s;
  },
  removeSeries(s) { made.splice(made.indexOf(s), 1); },
  timeScale: () => ({ getVisibleLogicalRange: () => ({ from: 0, to: 400 }), options: () => ({ barSpacing: 6 }), logicalToCoordinate: (i) => i * 6 }),
};
const C = { up: '#00b4ff', down: '#ff5252', dim: '#8f978f' };
const inst = () => ({ decimals: 2, tick_size: 0.25, symbol: 'ES' });
const timeOf = (b) => b.t / 1000, isTime = () => true, px = (v) => v.toFixed(2);
const hexRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) || 0);
var $ = () => ({ hidden: true }), paneHdQueue = () => {};
class PaneLabelPrimitive { constructor(f) { this.f = f; } update() {} }
class PaneProbe { constructor(f) { this.f = f; } }
const labelX = () => 6;
"""

# What indicators draw besides lines (loaded before app.js). app.js goes on when a function of it fails (indMore, tested in
# test_ind_more.py); here it fails the test.
STUBS = (WEB / "indmore.js").read_text() + "const indMore = (what, or, ...args) => globalThis.INDMORE[what](...args);\n" + STUBS

# What a series was made with, as the library would read it: its options with the library's defaults filled in (the
# autoscale as the range it gives), price lines, primitives, how tall its pane is, and its last points.
DUMP = r"""
const DEF = { visible: true, lastValueVisible: true, priceLineVisible: true, lineStyle: 0, lineVisible: true, pointMarkersVisible: false,
  lineType: 0, crosshairMarkerVisible: true, lineWidth: 3 };
function dump(s) {
  const o = { ...s.o };
  const full = s.type === 'Line' ? { ...DEF, ...o } : { visible: true, lastValueVisible: true, priceLineVisible: true, ...o };
  if (full.autoscaleInfoProvider) full.autoscaleInfoProvider = full.autoscaleInfoProvider();
  return { type: s.type, pane: s.pane, stretch: s.stretch ?? null, o: full, lines: s.lines, prims: s.prims.map((p) => p.constructor.name),
    scale: s.scale, last: s.data.slice(-4) };
}
"""


def draw_js(ta: str, app: str, names: list[str], body: str, pre: str = "") -> str:
    """ta.js whole, the stand-ins and pre, then the named parts of app.js, then body."""
    return ta + "\n" + STUBS + "\n" + pre + "\n" + "\n".join(part(app, n) for n in names) + "\n" + DUMP + "\n" + body


# Saved records as main kept them (indClean's: type, color or null, the settings, hidden): every indicator at its
# defaults, two of some (their colors went by place), one with a color picked and one hidden.
def saved_main() -> list:
    from chartsrv import ta
    out = []
    for kind in ["ema", "ema", "sma", "wma", "hma", "vwma", "dema", "tema", "smma", "boll", "kelt", "donch", "psar", "supertrend",
                 "ichimoku", "pivots", "camarilla", "linreg", "volma"]:
        out.append({"type": kind, "color": None})
    lists = {"price": out[:10], "price2": out[10:]}
    panes = []
    for kind in ["rsi", "macd", "stoch", "stochrsi", "willr", "cci", "mom", "roc", "adx", "atr", "obv", "mfi", "rvol", "cvd", "cot"]:
        panes.append({"type": kind, "color": None})
    lists["panes"], lists["panes2"] = panes[:8], panes[8:]
    lists["picked"] = [{"type": "ema", "color": None, "len": 9}, {"type": "ema", "color": "#ff00ff", "len": 50},
                       {"type": "ema", "color": None, "len": 200, "hidden": True}, {"type": "boll", "color": "#00ff00", "len": 20, "dev": 2.5},
                       {"type": "rsi", "color": "#ff0000", "len": 7, "smooth": 2}, {"type": "pivots", "color": None, "range": "Weekly"},
                       {"type": "cvd", "color": None, "reset": "none"}]
    for lst in lists.values():   # the settings as saved: every parameter at its default unless given
        for c in lst:
            d = {k: dv for k, dv, *_ in ta.IND[c["type"]]["params"]} if c["type"] in ta.IND else {}
            for k, v in d.items():
                c.setdefault(k, v)
    return lists


COT = [{"t": 0, "comm": -120000, "large": 90000, "small": 30000}]
