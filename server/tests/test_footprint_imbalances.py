"""Footprint imbalances, stacked imbalance zones and the bar statistics rows (web/studies.js) in node: the imbalance
rules (Imbalance %, its edge, the minimum difference, a row against an empty one), stacks and how far their zones go,
the marks in Bid x Ask, Delta and Volume and where the numbers don't fit, the statistics' values (cumulative delta
restarting each session) and what the rows draw; and settings saved before these came loading as they were (web/app.js
fpFrom). drawFootprint draws on a canvas stand-in that records each call. The server's min and max delta are
test_footprint_stats.py's; the page, test_footprint_page.py."""
import json
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

from test_avwap import LIBS
from test_hunt_web_chart import app_part, needs_node, run_app

CT = ZoneInfo("America/Chicago")
UP, DOWN = "#00b4ff", "#ff5252"


def ct(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=CT).timestamp() * 1000)


def js(body: str):
    """Runs body after web/ta.js and web/studies.js; what it logs last is the result (JSON)."""
    r = subprocess.run(["node", "-"], input=LIBS + body, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


RULES = {"ratio": 300, "minDiff": 10, "empty": False}


def imb(rows, **over):
    """fpImbalances on 1-tick rows [price index, bid, ask]: (buy rows, sell rows)."""
    out = js(f"""const m = fpImbalances(fpGroups({json.dumps(rows)}, 1), {json.dumps({**RULES, **over})});
console.log(JSON.stringify([[...m.buy].sort(), [...m.sell].sort()]));""")
    return tuple(out)


# ---- the rules ------------------------------------------------------------------------------------------------------

@needs_node
def test_diagonal_buy_and_sell_imbalances():
    """Buyers at a row against the sellers one row down; sellers against the buyers one row up. Not the same row."""
    rows = [[100, 5, 1], [101, 2, 40], [102, 3, 45], [103, 30, 2], [104, 1, 1]]
    assert imb(rows) == ([101, 102], [103])   # 40 vs 5, 45 vs 2; 30 vs 1
    assert imb([[100, 1, 60], [101, 60, 1]]) == ([], [])   # 60 against 60 diagonally both ways: none (same row 60 x 1)


@needs_node
def test_the_imbalance_percent_edge_is_counted_in_whole_numbers():
    """At 300% exactly an imbalance, a contract less not. 110% of 10 is 11 (in floating point 1.1 x 10 is just over 11)."""
    assert imb([[100, 10, 0], [101, 0, 30]]) == ([101], [])
    assert imb([[100, 10, 0], [101, 0, 29]]) == ([], [])
    assert imb([[100, 100, 0], [101, 0, 110]], ratio=110) == ([101], [])
    assert imb([[100, 100, 0], [101, 0, 109]], ratio=110) == ([], [])
    assert imb([[100, 30, 0], [101, 0, 10]]) == ([], [100])   # sellers at 100 against buyers at 101: the same edge
    assert imb([[100, 29, 0], [101, 0, 10]]) == ([], [])


@needs_node
def test_the_minimum_difference():
    """10 by default: 15 against 5 is one, 12 against 4 (300% but 8 more) is not; with 0 it is."""
    assert imb([[100, 5, 0], [101, 0, 15]]) == ([101], [])
    assert imb([[100, 4, 0], [101, 0, 12]]) == ([], [])
    assert imb([[100, 4, 0], [101, 0, 12]], minDiff=0) == ([101], [])
    assert imb([[100, 30, 0], [101, 0, 9]], minDiff=21) == ([], [100])   # 30 against 9: 21 more, as asked
    assert imb([[100, 30, 0], [101, 0, 9]], minDiff=22) == ([], [])


@needs_node
def test_no_imbalance_against_an_empty_row_unless_asked():
    """One contract against nothing is not an imbalance, nor 50 against nothing, by default; nor a row where nothing
    traded inside the bar (a gap). With `empty` on, 50 against nothing is one, 5 against nothing still not (minimum
    difference 10); with the minimum at 0 too, 1 against nothing is one (the old behavior)."""
    one = [[100, 0, 3], [101, 0, 1]]          # 1 bought at 101, nothing sold at 100
    big = [[100, 0, 3], [101, 0, 50]]
    gap = [[100, 7, 3], [102, 0, 50]]         # 101 traded nothing: 102's buyers against an empty row
    assert imb(one) == imb(big) == ([], [])
    assert imb(gap) == ([], [])
    assert imb(big, empty=True) == ([101], [])
    assert imb([[100, 0, 3], [101, 0, 5]], empty=True) == ([], [])
    assert imb(one, empty=True, minDiff=0) == ([101], [])
    assert imb(gap, empty=True) == ([102], [])


@needs_node
def test_the_bars_lowest_row_has_no_buy_imbalance_and_its_highest_no_sell():
    """Nothing is below the lowest row or above the highest, empty rows on or off."""
    rows = [[100, 0, 80], [101, 90, 0]]
    assert imb(rows, empty=True) == ([], [])


# ---- stacks and their zones -----------------------------------------------------------------------------------------

def zones(bars, fps, k=1, **over):
    s = {**RULES, "stack": 3, "extend": "through", "tick": 0.25, **over}
    return js(f"""const bars = {json.dumps(bars)}, fps = new Map({json.dumps(fps)});
console.log(JSON.stringify(fpZones(bars, (q) => fps.get(q), 0, bars.length - 1, {k}, {json.dumps(s)})));""")


def stack_rows(lo: int, n: int, side: int = 1) -> list:
    """n rows from price index lo with buy (side 1) or sell imbalances on each one, a quiet row below and above."""
    if side > 0:
        return [[lo - 1, 2, 2]] + [[lo + j, 1, 40] for j in range(n)] + [[lo + n, 1, 2]]
    return [[lo - 1, 2, 1]] + [[lo + j, 40, 1] for j in range(n)] + [[lo + n, 2, 1]]


def bar(seq, lo, hi):
    return {"seq": seq, "t": seq * 60_000, "o": lo, "h": hi, "l": lo, "c": hi, "v": 100, "d": 0}


@needs_node
def test_stacked_imbalances_need_the_rows_in_a_row():
    """3 rows in a row by default; 2 are not a stack; a row without one in between breaks it; 2 set, 2 are."""
    assert js("console.log(JSON.stringify([fpRuns(new Set([1, 2, 3, 5, 6, 8, 9, 10, 11]), 3), fpRuns(new Set([1, 2]), 3), "
              "fpRuns(new Set([1, 2, 4, 5]), 2), fpRuns(new Set([1, 2, 3]), 0)]))") == [[[1, 3], [8, 11]], [], [[1, 2], [4, 5]], []]
    b = [bar(1, 6000.0, 6002.0)]
    assert [(z["side"], z["lo"], z["hi"]) for z in zones(b, [[1, {"rows": stack_rows(24001, 3)}]])] == [(1, 24001, 24003)]
    assert zones(b, [[1, {"rows": stack_rows(24001, 2)}]]) == []
    assert [(z["side"], z["lo"], z["hi"]) for z in zones(b, [[1, {"rows": stack_rows(24001, 4, -1)}]])] == [(-1, 24001, 24004)]
    assert zones(b, [[1, {"rows": stack_rows(24001, 5)}]], stack=0) == []


@needs_node
def test_a_buy_zone_goes_on_until_a_bar_trades_below_it():
    """A buy zone at 6000.25-6000.75 (price indexes 24001-24003): bars down to its top price, then to its lowest one,
    leave it on; the first bar to trade a tick below it ends it. With nothing below it yet it is still on (end null).
    With extend 'touch' the first bar trading at any of its prices ends it (its top price is one); with 'off' it stays
    in its bar."""
    fps = [[1, {"rows": stack_rows(24001, 3)}]]
    b = [bar(1, 6000.0, 6001.0), bar(2, 6001.0, 6002.0), bar(3, 6000.75, 6001.5), bar(4, 6000.25, 6001.0),
         bar(5, 6000.0, 6000.5), bar(6, 5999.0, 6000.0)]
    (z,) = zones(b, fps)
    assert (z["i"], z["end"]) == (0, 4)   # index 4: low 6000.00, a tick below 6000.25
    (z,) = zones(b[:4], fps)
    assert z["end"] is None
    (z,) = zones(b, fps, extend="touch")
    assert z["end"] == 2   # bar 3 trades down to 6000.75, its top
    (z,) = zones(b, fps, extend="off")
    assert z["end"] == 0


@needs_node
def test_a_sell_zone_goes_on_until_a_bar_trades_above_it():
    """A sell zone at 24001-24003 (6000.25-6000.75): a high at its lowest price touches it and it goes on; a high of
    6001.00 ends it. With extend 'touch', that first touch ends it."""
    fps = [[1, {"rows": stack_rows(24001, 3, -1)}]]
    b = [bar(1, 6000.0, 6001.0), bar(2, 5999.0, 6000.0), bar(3, 5999.5, 6000.25), bar(4, 5999.5, 6001.0)]
    (z,) = zones(b, fps)
    assert (z["side"], z["end"]) == (-1, 3)
    assert zones(b, fps, extend="touch")[0]["end"] == 2   # bar 2 stops a tick under it; bar 3 reaches 6000.25


@needs_node
def test_zones_on_rows_of_several_ticks_cover_the_rows_whole():
    """On 2-tick rows the zone is its rows' whole ticks: rows 12000-12002 are price indexes 24000 to 24005; a low at
    24000 is inside it, one at 23999 ends it."""
    rows = [[23998, 2, 2], [23999, 0, 0], [24000, 1, 20], [24001, 0, 20], [24002, 1, 20], [24003, 0, 20], [24004, 1, 20],
            [24005, 0, 20], [24006, 1, 1]]
    b = [bar(1, 5999.5, 6001.5), bar(2, 6000.0, 6001.0), bar(3, 5999.75, 6000.5)]
    (z,) = zones(b, [[1, {"rows": rows}]], k=2)
    assert (z["lo"], z["hi"], z["end"]) == (24000, 24005, 2)


# ---- what is drawn --------------------------------------------------------------------------------------------------

DRAW = """
function mockCtx() {
  return { calls: [], fillStyle: '', strokeStyle: '', font: '10px x', textAlign: '', textBaseline: '', lineWidth: 1, globalAlpha: 1,
    save() {}, restore() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
    fillRect(x, y, w, h) { this.calls.push(['rect', this.fillStyle, x, y, w, h]); },
    strokeRect(x, y, w, h) { this.calls.push(['box', this.strokeStyle, x, y, w, h]); },
    fillText(t, x, y) { this.calls.push(['text', this.fillStyle, t, x, y, this.font]); },
    measureText(t) { return { width: String(t).length * 6 }; } };
}
// 56 px a point: 14 px a tick, so rows on auto are one tick; bar i's middle at 100 + i * spacing
const PX = 56, P0 = 6010;
function draw(state, sp, range, size = { width: 800, height: 700 }) {
  const ctx = mockCtx();
  const chart = { timeScale: () => ({ getVisibleLogicalRange: () => range, options: () => ({ barSpacing: sp }), logicalToCoordinate: (i) => 100 + i * sp }) };
  const series = { priceToCoordinate: (p) => (P0 - p) * PX };
  drawFootprint(ctx, size, chart, series, state);
  return ctx.calls;
}
const Y = (p) => (P0 - p) * PX;
const base = (o) => ({ mode: 'bidask', tick: 0.25, rows: 'auto', ratio: 300, minDiff: 10, empty: false, marks: true, poc: true, stack: 3,
  extend: 'through', stats: [], up: '#00b4ff', down: '#ff5252', upRgb: 'rgba(0, 180, 255, ', downRgb: 'rgba(255, 82, 82, ', bg: '#222222', ...o });
// the marks of bar i's cells: [side, price index] for each 3 px bar at a cell's left (sell) or right (buy) edge
function cellMarks(calls, i, sp, k = 1) {
  const x = 100 + i * sp, left = x - sp / 2 + 1, cx0 = left + 8, cw = x + sp / 2 - 1 - cx0, out = [];
  for (const [kind, style, rx, ry, w] of calls) {
    if (kind !== 'rect' || w !== 3 || (rx !== cx0 + 1 && rx !== cx0 + cw - 4)) continue;
    const g = Math.round((P0 - (ry - 1.5) / PX) / 0.25 - k + 0.5) / k;   // the cell whose top is at ry - 1.5
    out.push([rx === cx0 + 1 ? 'sell' : 'buy', g, style]);
  }
  return out.sort();
}
"""
# Bar 0: buy imbalances at 24001 and 24002 (40 vs 5, 45 vs 2), a sell one at 24003 (30 vs 1)
ROWS = [[24000, 5, 1], [24001, 2, 40], [24002, 3, 45], [24003, 30, 2], [24004, 2, 1]]
BARS = [{"seq": 1, "t": ct("2026-11-16T09:00"), "o": 6000.0, "h": 6001.0, "l": 6000.0, "c": 6001.0, "v": 131, "d": 49}]


def drawn(mode: str, sp: float, rows=ROWS, **over):
    return js(DRAW + f"""
const bars = {json.dumps(BARS)}, fp = new Map([[1, {{ rows: {json.dumps(rows)}, dmin: -3, dmax: 52 }}]]);
const calls = draw(base({{ mode: {json.dumps(mode)}, bars, fp, ...{json.dumps(over)} }}), {sp}, {{ from: -2, to: 6 }});
console.log(JSON.stringify({{ marks: cellMarks(calls, 0, {sp}), texts: calls.filter((c) => c[0] === 'text').map((c) => [c[2], c[1], c[5]]),
  ticks: calls.filter((c) => c[0] === 'rect' && (c[1] === base({{}}).up || c[1] === base({{}}).down) && (c[2] > 100 || c[2] + c[4] < 100))   // beside the candle
    .map((c) => [c[1], c[2] - 100, c[3]]), all: calls.length }}));""")


@needs_node
def test_marks_in_every_mode_with_or_without_the_numbers():
    """A buy imbalance a bar of the up color on its cell's right edge, a sell one of the down color on its left: in
    Bid x Ask, Delta and Volume, with the numbers (80 px bars) and where they don't fit (38 px bars)."""
    want = [["buy", 24001, UP], ["buy", 24002, UP], ["sell", 24003, DOWN]]
    for mode in ("bidask", "delta", "volume"):
        for sp in (80, 38):
            assert drawn(mode, sp)["marks"] == want, (mode, sp)
    assert drawn("delta", 38)["texts"] == []   # no numbers at 38 px: the marks are all there is
    assert drawn("delta", 80, marks=False)["marks"] == []


@needs_node
def test_imbalanced_numbers_are_bold_in_bid_ask_and_delta():
    """Bid x Ask: the imbalanced side's number bold, in a light up or down color; Delta: the row's delta bold."""
    t = {x[0]: x for x in drawn("bidask", 80)["texts"]}
    assert t["40"][1] == t["45"][1] == "#73d6ff" and t["40"][2].startswith("600") and t["30"][1] == "#ffa0a0"
    assert not t["5"][2].startswith("600")
    d = {x[0]: x for x in drawn("delta", 80)["texts"]}
    assert d["38"][2].startswith("600") and d["-28"][2].startswith("600") and not d["-4"][2].startswith("600")


@needs_node
def test_zoomed_out_the_marks_are_ticks_beside_the_candle():
    """Bars 8 to 36 px wide: no cells, a narrower candle; buy imbalances a tick of the up color right of it, sell ones
    of the down color left of it, at their prices. Below 8 px: plain candles, nothing asked or marked."""
    out = drawn("bidask", 20)["ticks"]
    ys = {round((6010 - (y + 2) / 56) / 0.25) for _, _, y in out}   # each tick 4 px tall around its row's middle
    assert sorted((c, x > 0) for c, x, _ in out) == sorted([(DOWN, False), (UP, True), (UP, True)])
    assert ys == {24001, 24002, 24003}
    assert drawn("bidask", 6)["ticks"] == [] and drawn("bidask", 20, marks=False)["ticks"] == []


@needs_node
def test_on_auto_rows_imbalances_stay_on_one_tick_rows_as_the_cells_group():
    """Rows on auto at 7 px a tick draw 2-tick cells; the imbalances are still those of the 1-tick rows, each marked on
    the cell holding it (24001 in the 24000-24001 cell, 24002 and 24003 in the next)."""
    out = js(DRAW + f"""
const bars = {json.dumps(BARS)}, fp = new Map([[1, {{ rows: {json.dumps(ROWS)} }}]]);
const ctx = mockCtx(), sp = 80;
const chart = {{ timeScale: () => ({{ getVisibleLogicalRange: () => ({{ from: -2, to: 6 }}), options: () => ({{ barSpacing: sp }}), logicalToCoordinate: (i) => 100 + i * sp }}) }};
drawFootprint(ctx, {{ width: 800, height: 700 }}, chart, {{ priceToCoordinate: (p) => (6010 - p) * 28 }}, base({{ bars, fp }}));
const x = 100, cx0 = x - sp / 2 + 9, cw = x + sp / 2 - 1 - cx0;
console.log(JSON.stringify(ctx.calls.filter((c) => c[0] === 'rect' && c[4] === 3 && (c[2] === cx0 + 1 || c[2] === cx0 + cw - 4))
  .map((c) => [c[2] === cx0 + 1 ? 'sell' : 'buy', Math.round((6010 - (c[3] - 1.5) / 28) / 0.25 - 1.5)]).sort()));""")
    assert out == [["buy", 24000], ["buy", 24002], ["sell", 24002]]   # the cells by their lower price index


@needs_node
def test_a_zone_is_drawn_to_the_bar_ending_it_or_on_to_the_right_edge():
    """The stack's zone: a light fill from its bar's left edge to the middle of the bar trading through it; one still on
    runs to the pane's right edge."""
    out = js(DRAW + f"""
const rows = {json.dumps(stack_rows(24001, 3))};
const mk = (seq, l, h) => ({{ seq, t: seq * 60000, o: l, h, l, c: h, v: 10, d: 0 }});
const fp = new Map([[1, {{ rows }}]]);
const fills = (bars) => draw(base({{ bars, fp }}), 80, {{ from: -1, to: 6 }}).filter((c) => c[0] === 'rect' && c[1] === 'rgba(0, 180, 255, 0.14)')
  .map((c) => [c[2], c[2] + c[4], c[3], c[3] + c[5]]);
console.log(JSON.stringify({{ on: fills([mk(1, 6000, 6001), mk(2, 6000.25, 6002)]), ended: fills([mk(1, 6000, 6001), mk(2, 6000.5, 6002), mk(3, 6000, 6001)]) }}));""")
    (on,), (ended,) = out["on"], out["ended"]
    assert on[:2] == [100 - 40 + 1, 800] and ended[:2] == [100 - 40 + 1, 100 + 2 * 80]
    assert [round(v, 6) for v in on[2:]] == [(6010 - 6000.875) * 56, (6010 - 6000.125) * 56]   # 24001-24003, edge to edge


# ---- the bar statistics ---------------------------------------------------------------------------------------------

def stat_values(bars, fps, keys, i0=0, i1=None):
    return js(f"""const bars = {json.dumps(bars)}, fps = new Map({json.dumps(fps)});
console.log(JSON.stringify(fpStatValues(bars, (q) => fps.get(q) || null, {i0}, {len(bars) - 1 if i1 is None else i1}, {json.dumps(keys)})));""")


def b(seq, at, v, d):
    return {"seq": seq, "t": ct(at), "o": 1, "h": 1, "l": 1, "c": 1, "v": v, "d": d}


@needs_node
def test_the_statistics_values():
    """Volume and delta are the bar's own; delta % of the volume, rounded; min and max delta the server's (none until
    the footprint is in); delta change against the bar before."""
    bars = [b(1, "2026-11-16T09:00", 200, 50), b(2, "2026-11-16T09:05", 300, -30), b(3, "2026-11-16T09:10", 0, 0)]
    fps = [[1, {"rows": [], "dmin": -10, "dmax": 70}], [2, {"rows": [], "dmin": -45, "dmax": 5}]]
    out = stat_values(bars, fps, ["vol", "delta", "dpct", "dmin", "dmax", "dchg"])
    assert out == {"vol": [200, 300, 0], "delta": [50, -30, 0], "dpct": [25, -10, None], "dmin": [-10, -45, None],
                   "dmax": [70, 5, None], "dchg": [None, -80, 30]}


@needs_node
def test_cumulative_delta_restarts_each_session_at_17_00_ct_or_the_rth_open():
    """All hours: the 16:55 bar ends Monday's session, the 17:00 one starts Tuesday's from its own delta. An RTH chart's
    bars hold only regular hours: Tuesday's 08:30 bar starts over. Asked from the middle of a session, the bars before
    the view count."""
    eth = [b(1, "2026-11-16T16:50", 10, 5), b(2, "2026-11-16T16:55", 10, 7), b(3, "2026-11-16T17:00", 10, -4),
           b(4, "2026-11-16T17:05", 10, 6)]
    assert stat_values(eth, [], ["cum"])["cum"] == [5, 12, -4, 2]
    assert stat_values(eth, [], ["cum"], i0=3)["cum"] == [2]
    rth = [b(1, "2026-11-16T14:50", 10, 3), b(2, "2026-11-16T14:55", 10, 4), b(3, "2026-11-17T08:30", 10, 9),
           b(4, "2026-11-17T08:35", 10, -1)]
    assert stat_values(rth, [], ["cum"])["cum"] == [3, 7, 9, 8]


@needs_node
def test_the_statistics_rows_draw_the_rows_chosen_with_their_labels():
    """Volume, delta and cumulative delta (the default) along the bottom: their labels on the left, each bar's numbers
    in its column, in the order of the list whatever order they were picked in; none chosen, nothing drawn."""
    out = js(DRAW + f"""
const bars = {json.dumps([b(1, "2026-11-16T09:00", 1234, -56), b(2, "2026-11-16T09:05", 20000, 300)])}, fp = new Map();
const texts = (stats) => draw(base({{ mode: 'delta', bars, fp, stats }}), 80, {{ from: -1, to: 3 }}).filter((c) => c[0] === 'text').map((c) => [c[2], c[3], c[4]]);
console.log(JSON.stringify({{ def: texts(['cum', 'vol', 'delta']), none: texts([]) }}));""")
    rows = {}
    for t, x, y in out["def"]:
        rows.setdefault(y, []).append((x, t))
    lines = [[t for _, t in sorted(v)] for _, v in sorted(rows.items())]
    assert lines == [["Vol", "1234", "20000"], ["Δ", "-56", "300"], ["Cum Δ", "-56", "244"]]
    assert min(rows) == 700 - (3 * 14 + 3) + 2 + 7   # the first row's middle, the rows at the bottom
    assert out["none"] == []


@needs_node
def test_a_number_too_wide_for_its_column_is_shortened_or_left_out():
    """As it is, else in thousands (12.3k, then 12k), else nothing; a % as it is or nothing. (6 px a character here.)"""
    out = js("""const ctx = { measureText: (t) => ({ width: String(t).length * 6 }) };
console.log(JSON.stringify([fpFit(ctx, 1234, 40), fpFit(ctx, 12345, 31), fpFit(ctx, 1234, 25), fpFit(ctx, -12345, 20),
  fpFit(ctx, -1234, 29), fpFit(ctx, 45, 26, true), fpFit(ctx, -100, 20, true)]));""")
    assert out == ["1234", "12k", "1k", "", "-1k", "45%", ""]


# ---- settings: each tab's, and those saved before loading as they were ----------------------------------------------

FROM = """
/*APP*/
console.log(JSON.stringify({ old: fpFrom({ rows: '2', ratio: 250, poc: false, minVol: 0 }), none: fpFrom({}), nul: fpFrom(null),
  bad: fpFrom({ minDiff: -1, empty: 'yes', marks: 0, stack: 1, extend: 'far', stats: 'vol' }),
  some: fpFrom({ minDiff: 0, empty: true, marks: false, stack: 0, extend: 'touch', stats: ['cum', 'dmin', 'nope', 'vol'] }),
  again: fpFrom(JSON.parse(JSON.stringify(fpFrom({ rows: 4, ratio: 400, stats: ['dchg'] })))) }));
"""


@needs_node
def test_settings_saved_before_load_as_they_were_with_the_new_ones_at_their_defaults():
    """A tab saved before (rows, Imbalance % and POC, and the old minVol of 0, which had no control) keeps its rows,
    Imbalance % and POC; minVol goes; the rest start at their defaults: a minimum difference of 10, not against an empty
    row, marks on, stacks of 3 extended until traded through, volume, delta and cumulative delta under the bars. Bad
    values take the defaults; the rows chosen keep the list's order; a saved one loads the same again. fpFrom's list of
    rows is studies.js FP_STATS's."""
    out = run_app(["fpFrom"], FROM)
    new = {"minDiff": 10, "empty": False, "marks": True, "stack": 3, "extend": "through", "stats": ["vol", "delta", "cum"]}
    assert out["old"] == {"rows": "2", "ratio": 250, "poc": False, **new}
    assert list(out["old"]) == ["rows", "ratio", "poc", "minDiff", "empty", "marks", "stack", "extend", "stats"]
    assert out["none"] == out["nul"] == {"rows": "auto", "ratio": 300, "poc": True, **new}
    assert out["bad"] == out["none"]
    assert out["some"] == {"rows": "auto", "ratio": 300, "poc": True, "minDiff": 0, "empty": True, "marks": False, "stack": 0,
                           "extend": "touch", "stats": ["vol", "dmin", "cum"]}
    assert out["again"] == {"rows": 4, "ratio": 400, "poc": True, **new, "stats": ["dchg"]}
    keys = js("console.log(JSON.stringify(FP_STATS.map(([k]) => k)))")
    assert "const keys = [" + ", ".join(f"'{k}'" for k in keys) + "];" in app_part("fpFrom")


@needs_node
def test_with_zones_on_the_footprint_asks_for_the_bars_before_the_view_too():
    """A zone from a bar left of the view can reach into it, so with stacked zones on (fpBack, 120 bars) the request
    starts up to 120 bars earlier: as far as one request goes (under 390 bars, under 7 days to the last bar asked).
    With zones off, the bars in view as before."""
    from test_hunt_web_chart import FP_JS
    out = run_app(["fpBusy", "fpFetch"], FP_JS + """
const now = Date.now(), mk = (n, step) => Array.from({ length: n }, (_, k) => ({ t: now - (n - 1 - k) * step, seq: k + 1, v: 1 }));
const first = async (back, bars, from, to) => {
  S.bars = bars; S.fp = new Map(); range = { from, to }; bodies.length = 0; fpBack = back;
  await fpFetch();
  return [bars.findIndex((b) => b.t === bodies[0].starts[0]), bodies[0].starts.length];
};
(async () => {
  S.rth = false;
  const out = { off: await first(0, mk(200, 300000), 150, 160), on: await first(120, mk(200, 300000), 150, 160),
    near: await first(120, mk(200, 300000), 60, 70), week: await first(120, mk(200, 7200000), 150, 160),
    wide: await first(120, mk(800, 60000), 400, 700) };
  console.log(JSON.stringify(out));
})();""")
    assert out["off"] == [149, 13]
    assert out["on"] == [29, 133]            # 149 - 120
    assert out["near"] == [0, 72]            # the first bar: no more before it
    assert out["week"][0] == 78              # 2-hour bars: 166 hours to bar 161, under 7 days
    assert out["wide"] == [311, 391]         # 300 bars in view: 390 bars back from bar 701 at most
