"""The Tatanka volume profiles on D, W and M charts: AAVP and PVP draw there too (NinjaTrader's run on intraday charts,
AAVP on 1 Day as well), each across the bars its stretch falls in, edge to edge; SVP stays intraday (a session's
profile is narrower than one bar there) and says so."""
import json
import subprocess

from test_hunt_web_chart import WEB, needs_node, run_app

STUDIES = (WEB / "studies.js").read_text()


def part(name: str) -> str:
    start = STUDIES.index(f"function {name}(")
    return STUDIES[start:STUDIES.index("\n}\n", start) + 3]


DRAW_JS = """
/*STUDIES*/
// a trade date as the chart has it (CST): a bar opening at 17:00 CT trades on the next date
const sessionDay = (ms) => new Date(ms + 7 * 3600e3 - 6 * 3600e3).toISOString().slice(0, 10);
const ct = (s) => Date.parse(s + '-06:00'), D = 86400e3;
// a weekly chart: each bar opens Sunday 17:00 CT; 20 weeks, the last the week of Mon Nov 30 2026
const bars = [];
for (let k = 19; k >= 0; k--) bars.push({ t: ct('2026-11-29T17:00:00') - k * 7 * D, o: 7000, h: 7100, l: 6900, c: 7000 });
const n = bars.length, sp = 10;
const ts = { getVisibleLogicalRange: () => ({ from: 0, to: n - 1 }), logicalToCoordinate: (i) => i * sp,
             options: () => ({ barSpacing: sp }) };
const chart = { timeScale: () => ts }, series = { coordinateToPrice: (y) => 8000 - y, priceToCoordinate: (p) => 8000 - p };
const W = n * sp;
let drawn = [];
const vpBox = () => {}, vpLevel = () => {};
const vpMinuteRows = (ctx, p, tick, o, v, left, right, width) => { drawn.push({ left, right, width }); };
const v = vpView(chart, series, bars, 0, 1000);
const out = {};
const aavp = (first_td, last_td) => {
  drawn = [];
  drawAavp(null, W, 1000, v, { set: { WidthPercent: 100, PinToVisibleEdge: false, EdgePaddingPixels: 12, ShowProfile: true,
    Placement: 'Left' }, bars, periodMs: 0, cal: true, d: { first_td, last_td, profile: { start: 0, last: 0 } } });
  return drawn[0] || null;
};
out.quarter = aavp('2026-10-01', '2026-12-03');   // a Quarter from Thu Oct 1 (inside the week of Sep 27) to Thu Dec 3
out.year = aavp('2026-01-02', '2026-12-03');      // older than the first bar (week of Jul 19): from the first bar
out.before = aavp('2026-01-02', '2026-03-31');    // all before it: nothing
const prof = (start, last) => ({ start, last, rows: [[0, 1, 1, 1]], max: 2 });
drawn = [];
drawPvp(null, W, 1000, v, { set: { Placement: 'Left', WidthPercent: 100, ShowProfile: true }, bars, cal: true,
  d: { profiles: [prof(ct('2026-05-31T17:00:00'), ct('2026-06-30T15:59:00')),     // June: before the first bar
                  prof(ct('2026-09-30T17:00:00'), ct('2026-10-30T15:59:00')),     // October
                  prof(ct('2026-11-29T17:00:00'), ct('2026-12-03T10:00:00'))] } });   // December, forming
out.pvp = drawn;
out.first = sessionDay(bars[0].t);
out.sep27 = bars.findIndex((b) => sessionDay(b.t) === '2026-09-28');
console.log(JSON.stringify(out));
"""


@needs_node
def test_aavp_and_pvp_on_a_weekly_chart_run_across_the_weeks_their_days_fall_in():
    js = DRAW_JS.replace("/*STUDIES*/", "\n".join(part(f) for f in ("barIndexFrom", "barIndexTo", "logicalX", "vpView",
                                                                     "vpLayout", "vpCalBars", "vpHalfBar", "drawAavp",
                                                                     "drawPvp")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["first"] == "2026-07-20" and out["sep27"] == 10
    # the week holding Oct 1 (bar 10, center 100) to the week of Nov 30 (bar 19, center 190): edge to edge
    assert out["quarter"] == {"left": 95, "right": 195, "width": 100}
    assert out["year"] == {"left": -5, "right": 195, "width": 200}   # from the first bar's left edge
    assert out["before"] is None
    # PVP: June (before the first bar) left out; October from the week of Sep 27 (bar 10) to the week of Oct 25
    # (bar 14); December's in the last week, one bar wide
    assert out["pvp"] == [{"left": 95, "right": 145, "width": 50}, {"left": 185, "right": 195, "width": 10}]


GATE_JS = """
const S = { st: {}, vpErr: {}, vp: {}, vpSet: {}, bars: [{ t: 0 }], symbol: 'ES', spec: '1W', kind: 'time' };
const indReady = () => true, baseOf = (k) => k.split('_')[0], inst = () => ({ tick_size: 0.25 });
const isTime = () => true, calSpec = (spec = S.spec) => /^\\d+[DWM]$/.test(spec), specSeconds = () => 60;
const barCloseMs = () => 0, pxTick = (x) => x;
/*APP*/
const out = {};
for (const spec of ['30m', '1D', '2D', '1W', '1M', '3M']) {
  S.spec = spec;
  out[spec] = {};
  for (const k of ['aavp', 'pvp', 'prof']) {
    S.st[k] = true; S.vpSet[k] = {};
    const b = vpBase(k);
    out[spec][k] = b.error ? 'error' : b.cal ? 'cal' : b.daily ? 'daily' : 'intraday';
  }
}
console.log(JSON.stringify(out));
"""


@needs_node
def test_aavp_and_pvp_draw_on_d_w_and_m_charts_svp_says_to_use_an_intraday_one():
    out = run_app(["vpIntraday", "vpBase"], GATE_JS)
    assert out["30m"] == {"aavp": "intraday", "pvp": "intraday", "prof": "intraday"}
    for spec in ("1D", "2D", "1W", "1M", "3M"):
        assert out[spec] == {"aavp": "cal", "pvp": "cal", "prof": "error"}, spec
