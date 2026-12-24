"""web/export.js's parts that need no page (chartExport.core), run in node with the app's own clocks and descriptions: a
bar's cells, trade dates and ranges over the holidays, a line's values, the stream read whatever its chunks cut, names, the
drawings', alerts' and log's rows. What it writes is read back with Python's csv module, not with csv.js."""
import csv
import io
import json
from pathlib import Path

import pytest
from test_hunt13_ui import node
from test_hunt_web_chart import WEB, app_part, needs_node

pytestmark = needs_node
ROOT = Path(__file__).resolve().parents[2]
HOLIDAYS = {d["date"]: d for d in json.loads((ROOT / "config" / "holidays.json").read_text())["days"]}

# csv.js, the core, and the page's own clocks: Chicago's (wallClock, inputClock) and the trade dates (ta.js)
HEAD = """
const fs = require('fs'), vm = require('vm');
global.Csv = require(%(web)s + '/csv.js');
const core = require(%(web)s + '/export.js');
%(clocks)s
const ctWall = wallClock('America/Chicago'), { toMs: ctInputToMs } = inputClock('America/Chicago');
vm.runInThisContext(fs.readFileSync(%(web)s + '/ta.js', 'utf8'));
setSessionHolidays(%(holidays)s, 'equity');
const holidays = %(holidays)s;
const T = (s) => ctInputToMs(s);   // a moment on Chicago's clock
const dayOpen = (d) => T(`${core.shiftDay(d, -1)}T17:00`);
const O = { date: taTradeDay, ctWall, times: true, fine: false, volume: true, delta: true };
const row = (b, dec = 2, o = {}) => core.barCells(b, dec, { ...O, ...o });
"""


def run(js: str):
    head = HEAD % {"web": json.dumps(str(WEB)), "holidays": json.dumps(HOLIDAYS), "clocks": app_part("wallClock") + "\n" + app_part("inputClock")}
    return node(head + js)


def read(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


BAR = "{ o: 6905.25, h: 6909.5, l: 6903.75, c: 6908, v: 18234, d: -412"


def test_a_bars_rows_letter_for_letter():
    """5m; the session that opened on Sunday (Monday's), no side known; Thanksgiving's halt session (Friday's); a tick
    chart in summer, to the millisecond; a Treasury in decimals."""
    got = run(f"""console.log(JSON.stringify([
      row({BAR}, t: 1797949800000 }}), row({BAR}, t: 1797807600000, d: 0, nd: 1 }}), row({BAR}, t: 1795708800000 }}),
      row({BAR}, t: 1782912600123 }}, 2, {{ fine: true }}),
      row({{ t: 1797949800000, o: 110.515625, h: 110.53125, l: 110.5, c: 110.515625, v: 900, d: 12 }}, 6)].map(Csv.line)));""")
    assert got == ["2026-12-22,2026-12-22 08:30:00,2026-12-22 14:30:00,6905.25,6909.5,6903.75,6908,18234,-412",
                   "2026-12-21,2026-12-20 17:00:00,2026-12-20 23:00:00,6905.25,6909.5,6903.75,6908,18234,",
                   "2026-11-27,2026-11-26 10:00:00,2026-11-26 16:00:00,6905.25,6909.5,6903.75,6908,18234,-412",
                   "2026-07-01,2026-07-01 08:30:00.123,2026-07-01 13:30:00.123,6905.25,6909.5,6903.75,6908,18234,-412",
                   "2026-12-22,2026-12-22 08:30:00,2026-12-22 14:30:00,110.515625,110.53125,110.5,110.515625,900,12"]
    header = run("console.log(JSON.stringify(core.COLUMNS));")
    assert header == ["Trade date", "Time (CT)", "Time (UTC)", "Open", "High", "Low", "Close", "Volume", "Delta"]
    cells = read(got[1])[0]
    assert len(cells) == 9 and cells[8] == "" and float(cells[4]) == 6909.5


def test_delta_is_empty_only_where_no_side_is_known():
    """nd: no contract of the bar has a side (models.py); a delta on such an object (a first bar sent again with more
    minutes is merged into the old one) is a delta."""
    got = run("console.log(JSON.stringify([{ nd: 1, d: 0 }, { nd: 1, d: -40 }, { d: 0 }, { d: null }].map((x) => row({ t: 0, o: 1, h: 1, l: 1, c: 1, v: 5, ...x })[8])));")
    assert got == [None, -40, 0, None]


def test_what_a_chart_has_none_of_is_empty():
    """A free-data chart: no delta; a ratio's: no volume either; its D, W and M bars: no time, the app stamped them."""
    got = run(f"console.log(JSON.stringify([{{ delta: false }}, {{ delta: false, volume: false }}, {{ delta: false, times: false }}].map((o) => row({BAR}, t: 1797949800000 }}, 2, o))));")
    assert got[0][1] and got[0][7:] == [18234, None] and got[1][7:] == [None, None] and got[2][:3] == ["2026-12-22", None, None]


def test_old_prices_of_a_much_split_stock_keep_their_figures():
    """A free-data chart's prices come divided by every split since: 0.0416 on a chart of 2 decimals. Six figures of them at
    least, less the noise of the source's short floats; a future's stay on the exchange's decimals."""
    old = "{ t: 1797949800000, o: 0.04160000011324883, h: 0.049321, l: 0.0009996, c: 0.041637, v: 9 }"
    now = "{ t: 1797949800000, o: 224.1300048828125, h: 1234.56005859375, l: 45000.12, c: 99.98999786376953, v: 9 }"
    got = run(f"""console.log(JSON.stringify([row({old}, 2, {{ free: true }}), row({now}, 2, {{ free: true }}), row({old}), row({{ t: 0, o: 0, h: 1.234567, l: -0.0123, c: 3, v: 1 }}, 4, {{ free: true }})].map((r) => r.slice(3, 7))));""")
    assert got == [[0.0416, 0.049321, 0.0009996, 0.041637], [224.13, 1234.56, 45000.12, 99.99], [0.04, 0.05, 0, 0.04], [0, 1.23457, -0.0123, 3]]


def test_a_range_starts_at_the_first_session_that_counts_toward_its_date():
    got = run("""const c = { dayOpen, tradeDay: taTradeDay, holidays };
      console.log(JSON.stringify(['2026-12-21', '2026-11-27', '2027-01-19', '2026-07-06', '2026-04-06'].map((d) => Csv.cell(core.when(ctWall(core.rangeStart(d, c)))))));""")
    assert got == ["2026-12-20 17:00:00",    # a plain Monday
                   "2026-11-25 17:00:00",    # Thanksgiving's halt session is Friday's
                   "2027-01-17 17:00:00",    # MLK Day's is Tuesday's
                   "2026-07-02 17:00:00",    # Friday Jul 3 halts, over a weekend
                   "2026-04-05 17:00:00"]    # Good Friday was closed: no session
    days = run("console.log(JSON.stringify(['2026-11-25T18:00', '2026-11-26T10:00', '2026-11-27T10:00', '2026-11-26T18:00', '2026-11-25T10:00'].map((s) => taTradeDay(T(s)))));")
    assert days == ["2026-11-27"] * 4 + ["2026-11-25"]


def test_the_hour_that_comes_twice_has_two_utc_times():
    got = run("setSessionClock('UTC', '00:00'); setSessionHolidays(null, null); console.log(JSON.stringify([6, 7].map((h) => row({ t: Date.UTC(2026, 10, 1, h, 30), o: 1, h: 1, l: 1, c: 1, v: 1 }))));")
    assert [r[:3] for r in got] == [["2026-11-01", "2026-11-01 01:30:00", "2026-11-01 06:30:00"], ["2026-11-01", "2026-11-01 01:30:00", "2026-11-01 07:30:00"]]


def test_in_view_is_the_bars_whose_middle_is_on_the_screen():
    got = run("console.log(JSON.stringify([[100, 150], [99.6, 150.4], [99.4, 150.6], [2990, 3040], [3005, 3100], [-20, -3]].map(([from, to]) => core.inView({ from, to }, 3000)).concat([core.inView(null, 5)])));")
    assert got == [[100, 150], [100, 150], [99, 151], [2990, 2999], None, None, None]


def test_numbers_are_as_drawn_less_the_noise():
    got = run("console.log(JSON.stringify([6924.6867999999995, 0.1 + 0.2, 1234567890123, NaN, null, undefined, Infinity, -0.5, 0].map(core.num).map(Csv.cell)));")
    assert got == ["6924.6868", "0.3", "1234567890123", "", "", "", "", "-0.5", "0"]   # (a negative number: no apostrophe)


CLEAR = ["rgba(0, 0, 0, 0)", "rgba(8,153,129,0.0)", "#26a69a00", "transparent"]
SHOWN = ["rgba(1, 2, 3, 0.05)", "rgba(1, 2, 3, 0.10)", "#26a69acc", "#26a600", "#000000", None]


def test_a_lines_values_are_its_points_where_it_draws_one():
    got = run("""const at = [10, 20, 30, 40, 50], P = (...x) => x.map(([time, value, color]) => ({ time, value, ...(color ? { color } : {}) }));
      console.log(JSON.stringify([core.align(P([30, 3], [40, 4], [50, 5]), at), core.align(P([10, 1], [30, 3], [50, 5]), at),
        core.align(P([0, 9], [5, 9], [10, 1], [20, 2], [30, 3], [40, 4], [50, 5], [60, 6]), at), core.align([], at),
        core.align(P([10, 1], [20, 2, 'rgba(0, 0, 0, 0)'], [30, 3]), at), core.align(P([20, 2]), [])]));""")
    assert got == [[None, None, 3, 4, 5], [1, None, 3, None, 5], [1, 2, 3, 4, 5], [None] * 5, [1, None, 3, None, None], []]
    colors = run(f"console.log(JSON.stringify({json.dumps(CLEAR + SHOWN)}.map((c) => core.clear(c ?? undefined))));")
    assert colors == [True] * 4 + [False] * 6


def test_two_sides_of_one_line_share_no_bar():
    """SuperTrend's: the side not drawn has the same value in a clear color, or no point at all. Either way each bar has
    exactly one."""
    got = run("""const at = [1, 2, 3, 4, 5, 6], up = [1, 1, 0, 0, 1, 0], off = 'rgba(0, 0, 0, 0)';
      const side = (on, blank) => at.map((time, i) => (up[i] === on ? { time, value: 100 + i } : blank ? null : { time, value: 100 + i, color: off })).filter(Boolean);
      console.log(JSON.stringify([false, true].map((blank) => [1, 0].map((on) => core.align(side(on, blank), at)))));""")
    assert got[0] == got[1] == [[100, 101, None, None, 104, None], [None, None, 102, 103, None, 105]]


def test_two_columns_never_have_one_name():
    got = run("console.log(JSON.stringify(core.uniq([...core.COLUMNS, 'Delta', 'EMA 21', 'EMA 21', 'EMA 21 (2)', 'EMA 21']).slice(9)));")
    assert got == ["Delta (2)", "EMA 21", "EMA 21 (2)", "EMA 21 (2) (2)", "EMA 21 (3)"]


def test_file_names():
    got = run("""const n = (symbol, spec, rth, from = '2026-12-01', to = '2026-12-22') => core.barsName({ symbol, spec, rth, from, to });
      console.log(JSON.stringify([n('ES', '5m', false), n('ES', '5m', true), n('VIXM/VIXY', '1D', false, '2021-01-04'), n('FRED:DGS10', '1D', false), n('ES', '1m', false), n('ES', '1M', false), n('ES', '12M', false)]));""")
    assert got == ["ES_5m_2026-12-01_2026-12-22.csv", "ES_5m_RTH_2026-12-01_2026-12-22.csv", "VIXM-VIXY_1D_2021-01-04_2026-12-22.csv",
                   "FRED-DGS10_1D_2026-12-01_2026-12-22.csv", "ES_1m_2026-12-01_2026-12-22.csv", "ES_1mo_2026-12-01_2026-12-22.csv", "ES_12mo_2026-12-01_2026-12-22.csv"]
    assert got[4].lower() != got[5].lower()   # Windows and macOS: 1m and 1M would be one file


def test_how_many_older_bars_about():
    """By the clock or at the loaded bars' pace, whichever is fewer; a tick chart has only its pace."""
    got = run("""const week = 7 * 864e5, base = { back: week, n: 3000, first: 0, barMs: 3e5, dayMinutes: 1380 };
      console.log(JSON.stringify([core.estimate({ ...base, last: 1 }), core.estimate({ ...base, last: week }), core.estimate({ back: week, n: 1001, first: 0, last: week / 2 }), core.estimate({ back: 0, n: 3000, first: 0, last: 1 }),
        [999, 1380, 96123, 345678].map(core.about), [60_000, 570_000, 9_400_000, 96_000_000].map(core.bytes), core.dayText('2026-12-08', '2026'), core.dayText('2025-12-08', '2026')]));""")
    assert got == [1380, 1380, 2000, 0, ["999", "1,400", "96,000", "350,000"], ["60 KB", "0.6 MB", "9.4 MB", "96 MB"], "Dec 8", "Dec 8, 2025"]


STREAM = ['{"bars":[[5,1,2,0,1,9,null]]}', '{"at":4,"note":"é ü 日"}', '{"bars":[[1,1,2,0,1,9,-3]]}', '{"end":true,"rows":2,"cut":false,"more":false,"approx":false}']


def test_the_stream_is_read_whatever_its_chunks_cut():
    """At every byte, one inside a letter of several bytes too, and in chunks of 1 to 7."""
    got = run(f"""const all = Buffer.from({json.dumps(STREAM)}.join('\\n') + '\\n');
      const of = (chunks) => {{ let i = 0; return {{ read: async () => (i < chunks.length ? {{ done: false, value: chunks[i++] }} : {{ done: true }}) }}; }};
      const lines = async (chunks) => {{ const out = []; const end = await core.readBars(of(chunks), (d) => {{ out.push(d); }}); return JSON.stringify([out, end]); }};
      (async () => {{
        const want = await lines([all]), seen = new Set();
        for (let k = 0; k <= all.length; k++) seen.add(await lines([all.subarray(0, k), all.subarray(k)]));
        for (let n = 1; n < 8; n++) {{ const c = []; for (let i = 0; i < all.length; i += n) c.push(all.subarray(i, i + n)); seen.add(await lines(c)); }}
        seen.add(await lines([all.subarray(0, all.length - 1)]));   // the last line with no line break
        console.log(JSON.stringify({{ n: seen.size, same: seen.has(want), want: JSON.parse(want) }}));
      }})();""")
    assert got["n"] == 1 and got["same"]
    assert got["want"][0][1]["note"] == "é ü 日" and got["want"][1]["rows"] == 2


@pytest.mark.parametrize("lines,says", [(STREAM[:3], "Not saved: the connection to the server ended early. Try again."), ([], "Not saved: the connection to the server ended early. Try again."),
                                        ([STREAM[0], '{"bars":[[1,1'], "Not saved: the connection to the server ended early. Try again."),
                                        ([STREAM[0], '{"error":"The stored bars could not be read. The server\'s log says why."}'], "The stored bars could not be read. The server's log says why.")])
def test_a_stream_without_its_end_is_refused(lines, says):
    got = run(f"""const chunks = [Buffer.from({json.dumps(chr(10).join(lines))})];
      core.readBars({{ read: async () => (chunks.length ? {{ done: false, value: chunks.pop() }} : {{ done: true }}) }}, () => {{}})
        .then(() => console.log('"read"'), (e) => console.log(JSON.stringify([e.message, e.said])));""")
    assert got == [says, True]


# ---- the drawings ------------------------------------------------------------------------------------------------------
DRAWN = """
const T0 = Date.parse('2026-12-16T14:30:00Z'), up = Date.parse('2026-12-16T21:05:12Z'), color = '#2962ff';
const D = (id, type, pts, style = {}, alert = { on: false }) => ({ id, type, pts: pts.map(([m, p]) => ({ t: T0 + m * 60e3, p })), style: { color, ...style }, alert, updated: up });
const names = { hline: 'Horizontal line', trend: 'Trend line', frvp: 'Range volume profile', fib: 'Fib retracement', long: 'Long position', vline: 'Vertical line', drange: 'Date range', brush: 'Brush' };
const PT = { hline: ['Price'], trend: ['Start', 'End'], fib: ['Start (100%)', 'End (0%)'], long: ['Entry', 'Target', 'Stop'] };
const rows = (list, byPoint, dec = 2) => core.drawingRows(list, { byPoint, dec, nameOf: (d) => names[d.type] || d.type, names: PT, ctWall });
const m2 = D('m2', 'trend', [[0, 6880.25], [210, 6901]], { extendRight: true, text: '=A1' });
m2.pts[0].t += 0.02;   // (hundredths of a millisecond, as the server keeps them)
const four = [D('m1', 'hline', [[0, 6912.5]], { text: 'Prior high' }, { on: true, direction: 'cross', repeat: true, every_min: 5 }), m2,
  D('m3', 'frvp', [[0, 6850.75], [390, 6871]], { text: '' }), D('m4', 'frvp', [[0, 6850.75], [390, 6871]], { text: '', follow: true })];
"""


def test_the_drawings_rows_letter_for_letter():
    got = run(DRAWN + "console.log(JSON.stringify([false, true].map((by) => { const r = rows(four, by); return [r.header.join(), ...r.rows.map(Csv.line)]; })));")
    assert got[0] == ["Type,Text,Points,Price 1,Time 1 (CT),Price 2,Time 2 (CT),Price 3,Time 3 (CT),Color,Extend left,Extend right,Alert,Hidden,Locked,This tab only,Changed (CT),Id",
                      'Horizontal line,Prior high,1,6912.5,,,,,,#2962ff,,,"crossing, every 5 min",,,,2026-12-16 15:05:12,m1',
                      "Trend line,'=A1,2,6880.25,2026-12-16 08:30:00,6901,2026-12-16 12:00:00,,,#2962ff,,yes,,,,,2026-12-16 15:05:12,m2",
                      "Range volume profile,,2,,2026-12-16 08:30:00,,2026-12-16 15:00:00,,,#2962ff,,,,,,,2026-12-16 15:05:12,m3",
                      "Range volume profile,,2,,2026-12-16 08:30:00,,,,,#2962ff,,,,,,,2026-12-16 15:05:12,m4"]
    assert got[1] == ["Id,Type,Text,Point,Time (CT),Time (UTC),Price",
                      "m1,Horizontal line,Prior high,Price,,,6912.5",
                      "m2,Trend line,'=A1,Start,2026-12-16 08:30:00,2026-12-16 14:30:00,6880.25",
                      "m2,Trend line,'=A1,End,2026-12-16 12:00:00,2026-12-16 18:00:00,6901",
                      "m3,Range volume profile,,1,2026-12-16 08:30:00,2026-12-16 14:30:00,",
                      "m3,Range volume profile,,2,2026-12-16 15:00:00,2026-12-16 21:00:00,",
                      "m4,Range volume profile,,1,2026-12-16 08:30:00,2026-12-16 14:30:00,",
                      "m4,Range volume profile,,2,,,"]


def test_every_kind_of_drawing():
    got = run(DRAWN + """
      const path = D('b', 'brush', Array.from({ length: 100 }, (_, i) => [i, 6900 + i / 4]));
      const list = [D('f', 'fib', [[0, 6800], [60, 6900]]), D('l', 'long', [[0, 6900], [0, 6910], [0, 6895]], { hidden: true, locked: true, tab: 't1' }), D('v', 'vline', [[0, 6850.5]]),
        D('d', 'drange', [[0, 6850.5], [60, 6860]]), path, D('n', 'newtool', [[0, 1], [1, 2]], { text: '=HYPERLINK("http://x")' }, { on: true, direction: 'above', repeat: false }),
        D('e', 'hline', [[0, 1]], {}, { on: true, direction: 'below', repeat: true })];
      const one = rows(list, false), by = rows(list, true), gc = rows([D('g', 'hline', [[0, 2000.1000000000001]])], false, 1).rows[0][3];
      console.log(JSON.stringify({ one: one.rows.map((r) => Csv.line(r)), more: one.more, by: by.rows, byMore: by.more, gc, few: rows(list.slice(0, 4), false).more }));""")
    one = {r[-1]: dict(zip(["Type", "Text", "Points", "P1", "T1", "P2", "T2", "P3", "T3", "Color", "L", "R", "Alert", "Hidden", "Locked", "Tab"], r)) for r in map(lambda x: read(x)[0], got["one"])}
    assert [one["f"][k] for k in ("P1", "P2", "P3")] == ["6800", "6900", ""]
    assert [one["l"][k] for k in ("P1", "P2", "P3", "Hidden", "Locked", "Tab")] == ["6900", "6910", "6895", "yes", "yes", "yes"]
    assert one["v"]["P1"] == "" and one["v"]["T1"] == "2026-12-16 08:30:00" and one["d"]["P2"] == "" and one["d"]["T2"] == "2026-12-16 09:30:00"
    assert one["b"]["Points"] == "100" and one["b"]["P3"] == "6900.5" and got["more"] and not got["few"] and not got["byMore"]
    assert one["n"]["Type"] == "newtool" and one["n"]["Text"].startswith("'=HYPERLINK") and one["n"]["Alert"] == "above, once" and one["e"]["Alert"] == "below, every time"
    assert sum(1 for r in got["by"] if r[0] == "b") == 100 and [r[3] for r in got["by"] if r[0] in "fl"] == ["Start (100%)", "End (0%)", "Entry", "Target", "Stop"]
    assert got["gc"] == 2000.1
    free = run(DRAWN + """const o = (free) => ({ byPoint: true, dec: 2, free, nameOf: (d) => d.type, names: PT, ctWall }), l = [D('s', 'trend', [[0, 0.0437], [9, 0.05125]])];
      console.log(JSON.stringify([true, false].map((f) => core.drawingRows(l, o(f)).rows.map((r) => r[6]))));""")
    assert free == [[0.0437, 0.05125], [0.04, 0.05]]   # on a much-split stock's old bars


# ---- the alert log and the alert list ------------------------------------------------------------------------------------
def test_the_logs_rows():
    ev = [{"id": 1, "alert_id": 7, "symbol": "ES", "ts": 1797949812345, "price": 6905.25, "message": 'ES crossed 6905.25, "go"', "delivered": "push", "note": "", "later": "x"},
          {"id": 2, "alert_id": None, "symbol": "ES", "ts": 1797949900000, "price": None, "message": "=1+1", "delivered": "", "note": "Interactive Brokers data stays off ntfy and public channels."}]
    got = run(f"const e = {json.dumps(ev)}, r = core.eventRows(e, {{ ctWall }}); console.log(JSON.stringify([[r.header, ...r.rows].map(Csv.line).join('\\r\\n'), r.ibkr, core.eventRows(e.slice(0, 1), {{ ctWall }}).ibkr]));")
    assert read(got[0]) == [["Time (CT)", "Time (UTC)", "Symbol", "Message", "Price", "Sent to", "Note", "Alert id"],
                            ["2026-12-22 08:30:12", "2026-12-22 14:30:12", "ES", 'ES crossed 6905.25, "go"', "6905.25", "push", "", "7"],
                            ["2026-12-22 08:31:40", "2026-12-22 14:31:40", "ES", "'=1+1", "", "", ev[1]["note"], ""]]
    assert got[1:] == [True, False]   # Share… stays off for a log with Interactive Brokers data in it


DESCRIBE = ["OPS", "CHANNEL", "IND_CHANNEL", "freeOwn", "symTick", "symDec", "freeFmt", "fmtSym", "ifAlertBand", "ifBandText", "ifRowsText", "indLineName", "indChanName",
            "indLineNew", "VW_STUDY_NAMES", "vwBandText", "orWinName", "orAlertName", "studyName", "describe", "REARMS", "ticksText", "everyText", "trigText", "alertState"]


def test_the_alert_lists_rows_have_the_apps_own_words():
    """One of every kind the list describes (describe(), as the Alerts tab writes it), one of a kind it does not know, and
    one it throws on: that one's Condition is empty, the others are whole."""
    alerts = [
        {"id": 1, "symbol": "ES", "kind": "price", "params": {"price": 6905.25, "direction": "cross"}, "enabled": True, "repeat": False, "note": "=x", "created": 1797949800000, "last_fired": None},
        {"id": 2, "symbol": "ZN", "kind": "price", "params": {"price": 110.515625, "price2": 110.5, "direction": "enter", "ibkr": True}, "enabled": True, "repeat": True},
        {"id": 3, "symbol": "ES", "kind": "ind", "params": {"a": {"ind": "ema", "line": "v", "len": 21}, "b": {"value": 6900}, "spec": "5m", "on": "close", "direction": "cross"}, "enabled": False, "repeat": True},
        {"id": 4, "symbol": "ES", "kind": "study", "params": {"study": "vwap", "tolerance_ticks": 2}, "enabled": True, "repeat": True},
        {"id": 11, "symbol": "ES", "kind": "study", "params": {"study": "orng", "or": {"start": "rth", "min": 15}, "line": "high"}, "enabled": True, "repeat": True},
        {"id": 5, "symbol": "ES", "kind": "ifthen", "params": {"rows": "all"}, "enabled": True, "repeat": True},
        {"id": 6, "symbol": "SPX", "kind": "lvidx", "params": {"future": "ES", "prov": False}, "enabled": True, "repeat": True},
        {"id": 7, "symbol": "ES", "kind": "level", "params": {"levels": "all"}, "enabled": True, "repeat": True},
        {"id": 8, "symbol": "ES", "kind": "line", "params": {"type": "hline", "direction": "above"}, "enabled": False, "repeat": False, "last_fired": 1797949812000},
        {"id": 9, "symbol": "ES", "kind": "somenewkind", "params": {"x": 1}, "enabled": True, "repeat": False},
        {"id": 10, "symbol": "ES", "kind": "price", "params": {"price": 1, "direction": "gt", "expires": 1797949800000}, "enabled": True, "repeat": False}]
    parts = "\n".join(app_part(p) for p in DESCRIBE)
    got = run(f"""
      vm.runInThisContext(fs.readFileSync({json.dumps(str(WEB / 'studies.js'))}, 'utf8'));
      const S = {{ symbol: 'ES', ext: null, holidays: {{}}, instruments: {{ ES: {{ tick_size: 0.25, decimals: 2 }}, ZN: {{ tick_size: 0.015625, decimals: 6 }} }} }};
      const ax = {{ full: {{ format: () => 'soon' }} }}, zs = () => 'CT', drawingLinePrice = () => 6900;
      {parts}
      const list = {json.dumps(alerts)}, r = core.alertRows(list, {{ describe: (a) => {{ if (a.id === 10) throw new Error('no'); return describe(a); }}, state: alertState, trigger: trigText, ctWall }});
      console.log(JSON.stringify([[r.header, ...r.rows].map(Csv.line).join('\\r\\n'), r.ibkr, core.alertRows(list.slice(0, 1), {{ describe, state: alertState, trigger: trigText, ctWall }}).ibkr, r.rows.map((x) => x[12])]));""")
    head, *rows = read(got[0])
    r = {int(x[0]): dict(zip(head, x)) for x in rows}
    assert head == ["Id", "Symbol", "Type", "Condition", "State", "Price", "Price 2", "Trigger", "Message", "Expires (CT)", "Created (CT)", "Last fired (CT)", "Settings"]
    assert r[1]["Condition"] == "Crossing 6905.25" and r[1]["Price"] == "6905.25" and r[1]["Message"] == "'=x" and r[1]["Created (CT)"] == "2026-12-22 08:30:00" and r[1]["Trigger"] == "Only once"
    assert r[2]["Condition"] == "Entering channel 110'165 – 110'160" and (r[2]["Price"], r[2]["Price 2"]) == ("110.515625", "110.5")   # decimals; the condition in 32nds
    assert r[3]["Condition"] == "EMA(21) Crossing 6900 on 5m bar close" and r[3]["Trigger"] == "Once a bar" and r[3]["State"] == "Paused"
    assert r[4]["Condition"].startswith("touches ") and "VWAP" in r[4]["Condition"] and r[4]["Condition"].endswith("±2t") and r[11]["Condition"] == "touches OR 15 high" and r[5]["Condition"] == "If/Then plan: all rows"
    assert r[6]["Condition"] == "touches ES levels on SPX from 08:31 CT" and r[7]["Condition"] == "touches Daily levels"
    assert r[8]["Condition"] == "Crossing up drawn line (now 6900.00)" and r[8]["State"] == "Triggered" and r[8]["Last fired (CT)"] == "2026-12-22 08:30:12"
    assert r[9]["Type"] == "somenewkind" and r[9]["Condition"] == "" and r[9]["State"] == "Active"   # (describe() has no words for it, and throws)
    assert r[10]["Condition"] == "" and r[10]["Trigger"] == "Only once" and r[10]["Expires (CT)"] == "2026-12-22 08:30:00"
    assert [json.loads(x) for x in got[3]] == [a["params"] for a in alerts] and json.loads(r[9]["Settings"]) == {"x": 1}
    assert got[1:3] == [True, False]


def test_loaded_by_the_page_and_kept_by_the_service_worker():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index('src="csv.js"') < html.index('src="export.js"') < html.index('src="app.js"') and "'export.js'" in (WEB / "sw.js").read_text(encoding="utf-8")
    for f in (WEB / "export.js", ROOT / "server" / "chartsrv" / "export.py"):
        assert "\u2014" not in f.read_text(encoding="utf-8"), f.name   # no em dash in what it says


def test_the_page_works_without_the_file():
    """Every place that uses it asks first whether it loaded."""
    for f in ("app.js", "drawings.js"):
        for line in (WEB / f).read_text(encoding="utf-8").split("\n"):
            if "chartExport" in line:
                assert "typeof chartExport" in line, line
