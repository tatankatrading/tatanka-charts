"""The If/Then Bias Table's table (web/studies.js, drawIfThen), as NinjaTrader draws it: node runs it on a canvas that records
what is drawn."""
import json
import subprocess
from pathlib import Path

import pytest
from test_hunt_web_chart import WEB, needs_node

BLOCK = "\n".join(["D|5140|5150|Short the top\\nof the range", "P|5120|5130|Pivot", "U|5100|5106|Long the bottom", "", "# a comment of its own", "# 60 and another"])
DRAW = """
const vm = require('vm'), fs = require('fs'), c = vm.createContext({ console });
vm.runInContext(fs.readFileSync(FILE, 'utf8') + ';this.D = drawIfThen; this.P = biasParse;', c);
const texts = [], fills = [], frames = [], px = () => Number(/(\\d+)px/.exec(ctx.font)[1]);
const ctx = new Proxy({ font: '10px Arial' }, { get: (o, k) => ({
  measureText: (t) => ({ width: t.length * px() * 0.5 }), fillText: (t, x, y) => texts.push({ t, x, y }), fillRect: (x, y, w, h) => fills.push([x, y, w, h, o.fillStyle]),
  strokeRect: (x, y, w, h) => frames.push([x, y, w, h]) }[k] ?? (k in o ? o[k] : () => {})) });
const style = { TextSize: 'Normal', ShowLines: false, LineLabels: false, ShowZones: false, ShowTable: true, TablePosition: 'Middle Right', InstrumentLabel: 'ES',
  ActiveRowOpacity: 25, Background: [6, 6, 6, 1], Border: [6, 6, 6, 1], LineColorMode: 'Bias', WrapCharacters: 50, ...STYLE };
const hits = c.D(ctx, { width: 1400, height: 800 }, null, { priceToCoordinate: () => null }, { frame: { rows: c.P(BLOCK), price: 5125, atr: 100, active: 1 }, style, full: false });
console.log(JSON.stringify({ texts, fills, frame: frames[0] ?? null, hits: hits.length }));
"""


def draw(file: Path = WEB / "studies.js", style: dict | None = None) -> dict:
    js = DRAW.replace("FILE", json.dumps(str(file))).replace("BLOCK", json.dumps(BLOCK)).replace("...STYLE", f"...{json.dumps(style or {})}")
    r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_the_table_holds_the_price_the_label_and_every_row():
    d = draw()
    texts = [x["t"] for x in d["texts"] if x["t"]]
    assert texts[:2] == ["5125", "ES  if / then"] and any("Pivot" in t for t in texts) and any("Short the top" in t for t in texts) and any("Long the bottom" in t for t in texts)
    assert not any("comment" in t or "another" in t for t in texts)   # a comment line is no row
    x, y, w, h = d["frame"]
    assert x + w == 1400 and y + h / 2 == pytest.approx(400) and all(x <= t["x"] <= x + w and y <= t["y"] <= y + h for t in d["texts"])


@needs_node
@pytest.mark.parametrize("pos", ["Top Left", "Middle Left", "Bottom Left", "Top Right", "Middle Right", "Bottom Right"])
def test_the_table_is_in_the_picked_corner(pos):
    mid = draw(style={"TablePosition": "Middle Right"})["frame"]
    x, y, w, h = draw(style={"TablePosition": pos})["frame"]
    assert [w, h] == mid[2:]
    assert x == (1400 - w if pos.endswith("Right") else 0) and y == pytest.approx({"Top": 0, "Middle": (800 - h) / 2, "Bottom": 800 - h}[pos.split()[0]])


@needs_node
def test_show_table_off_draws_none():
    d = draw(style={"ShowTable": False})
    assert d["texts"] == [] and d["frame"] is None and d["hits"] == 0
