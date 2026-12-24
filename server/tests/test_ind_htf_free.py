"""Higher timeframes on free-data charts (stocks, indices, crypto, FRED and EIA series: no stored 1-minute bars here): a copy's timeframe works there too, on that timeframe's bars as its own chart gets them
from the same source (/api/ext/bars, ext.py's regroup), each closing on the exchange's clock (web/app.js extClose).
web/app.js's parts and web/ta.js in node over the stand-in chart of test_ind_htf.py; the bars from ext.py's builders.
These charts have no indicator alerts (only price alerts, free_alerts.py), so none are added for them."""
import random
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from test_ind_htf import calendar  # noqa: F401  (CME's holidays for each test, as there: NYSE's half day and Thanksgiving)
from test_ind_htf import COT, SAME, close_all, configs_all, holidays, needs_node, py_on, run

from chartsrv import ext, ta
from chartsrv.sessions import CT, day_open

NY = ZoneInfo("America/New_York")
EXCH = {"tz": "America/New_York", "rth": ["09:30", "16:00"], "day": "00:00"}
# a free-data chart: the parts these charts use, their source's answer (S.ext) and its exchange's clock
FREE = r"""
const loadBase = load;
function freeChart(job) {
  loadBase(job);
  Object.assign(S, { symbol: job.symbol || 'AAPL', instruments: {} });
  S.ext = { symbol: S.symbol, source: job.source || 'yahoo', custom: job.custom ?? true, specs: job.specs || ['1m', '5m', '15m', '1h', '1D', '1W', '1M'],
    exchange: job.exchange };
  setSessionClock(/^\d+[DWM]$/.test(job.spec) ? TZ_EXCHANGE : job.exchange.tz, /^\d+[DWM]$/.test(job.spec) ? '17:00' : job.exchange.day);
  setSessionHolidays(null);
}
"""
FREE_PARTS = ["exch", "calSpec", "specOk", "EXT_SPECS", "extClose", "extDayEnd", "extClocks", "nyseDay", "tradeDate", "htfNote", "specWords"]


def ms_ny(y, mo, d, h=0, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=NY).timestamp() * 1000)


def stock_minutes(start: date, end: date, seed=7, eth=False) -> list[dict]:
    """A US stock's 1-minute bars (as its source gives them), 09:30 to 16:00 New York on NYSE's days (Thanksgiving closed,
    the day after it to 13:00), with the pre- and post-market (04:00 to 20:00; 17:00 on the half day) when eth: a walk
    about 230."""
    rng, c, out, d = random.Random(seed), 230.0, [], start
    while d <= end:
        half = d == date(2026, 11, 27)
        if d.weekday() < 5 and d != date(2026, 11, 26):
            a = datetime(d.year, d.month, d.day, 4 if eth else 9, 0 if eth else 30, tzinfo=NY)
            b = datetime(d.year, d.month, d.day, (17 if eth else 13) if half else 20 if eth else 16, 0, tzinfo=NY)
            t = a
            while t < b:
                o = c
                c = round(o + rng.choice((-1, 1)) * rng.randint(0, 8) * 0.01, 2)
                out.append({"t": int(t.timestamp() * 1000), "o": o, "h": round(max(o, c) + rng.randint(0, 5) * 0.01, 2),
                            "l": round(min(o, c) - rng.randint(0, 5) * 0.01, 2), "c": c, "v": rng.randint(100, 5000)})
                t += timedelta(minutes=1)
        d += timedelta(days=1)
    return out


def regroup(mins: list[dict], spec: str, rth: bool = True, exch: dict = EXCH) -> list[dict]:
    """The bars of `spec` as /api/ext/bars builds them (ext.regroup from the source's bars): minutes and hours from the
    day's anchor; days stamped with the 17:00 CT open before them, weeks and months grouped from days."""
    if spec[-1] in "DWM":   # (Yahoo's 1d, 1wk and 1mo rows, stamped as parse_yahoo_chart stamps them; N of them regrouped)
        one = spec if spec in ("1D", "1W", "1M") else f"1{spec[-1]}"
        days: list[dict] = []
        for m in mins:
            if rth and not ("09:30" <= datetime.fromtimestamp(m["t"] / 1000, NY).strftime("%H:%M") < "16:00"):
                continue
            ext._add(days, day_open(ext._day_key(datetime.fromtimestamp(m["t"] / 1000, NY).date(), one)), m["o"], m["h"], m["l"], m["c"], m["v"])
        return days if spec == one else ext.regroup(days, spec, exch, rth)
    return ext.regroup([dict(m) for m in mins], spec, exch, rth)


def seen_by_data(chart_mins: list[dict], chart: list[dict], htf: list[dict]) -> list[int]:
    """For each chart bar, how many bars of the timeframe hold only minutes it or the bars before it hold."""
    def last_of(bars):
        out, k = [], 0
        for i, b in enumerate(bars):
            nxt = bars[i + 1]["t"] if i + 1 < len(bars) else float("inf")
            while k + 1 < len(chart_mins) and chart_mins[k + 1]["t"] < nxt:
                k += 1
            out.append(chart_mins[k]["t"])
        return out
    lc, lh = last_of(chart), last_of(htf)
    out, k = [], 0
    for x in lc:
        while k < len(lh) and lh[k] <= x:
            k += 1
        out.append(k)
    return out


SEEN_FREE = r"""
const out = {};
for (const job of D.jobs) { freeChart(job); out[job.name] = { seen: seen(job.tf), ends: S.bars.map((b, i) => htfChartEnd(i)), hEnd: htfEnds(S.htf[job.tf], job.tf) }; }
console.log(JSON.stringify(out));
"""


@needs_node
def test_a_stocks_bars_of_a_higher_timeframe_close_on_its_exchanges_clock(tmp_path):
    """AAPL on a 5-minute chart (regular hours) with 1h bars: the 09:30, 10:30 ... 15:30 hours (the last a half hour) close
    at 10:30 ... 16:00 New York, seen by the 5-minute bar ending then; on the half day after Thanksgiving the 12:30 hour
    ends at 13:00 with the day. 1D: each day closes with its last bar (16:00, 13:00 on the half day); 1W on a 1D chart
    with Friday's bar (Thanksgiving's Thursday closed). With the pre- and post-market (ETH, from 04:00) the hours count
    from 04:00 and the day ends at 20:00 (17:00 on the half day). Each chart bar sees exactly the bars closed by its
    close, as the data says."""
    rth_m, eth_m = stock_minutes(date(2026, 11, 16), date(2026, 11, 27)), stock_minutes(date(2026, 11, 16), date(2026, 11, 27), eth=True)
    jobs, want = [], {}
    for name, mins, spec, tf, rth in [("5m-1h", rth_m, "5m", "1h", True), ("5m-1D", rth_m, "5m", "1D", True), ("1D-1W", rth_m, "1D", "1W", True),
                                      ("2m-45m", rth_m, "2m", "45m", True), ("15m-4h-eth", eth_m, "15m", "4h", False), ("5m-1D-eth", eth_m, "5m", "1D", False)]:
        chart, htf = regroup(mins, spec, rth), regroup(mins, tf, rth)
        jobs.append({"name": name, "bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf}, "tf": tf, "exchange": EXCH})
        want[name] = seen_by_data(mins if spec[-1] not in "DWM" or rth else mins, chart, htf)
    out = run(FREE + SEEN_FREE, {"holidays": holidays(), "jobs": jobs}, tmp_path, extra=FREE_PARTS)
    for job in jobs:
        got = out[job["name"]]["seen"]
        if job["name"] == "5m-1D-eth":   # the day's bar is regular hours (Yahoo's daily), the ETH chart's day runs to 20:00
            continue
        bad = [(i, datetime.fromtimestamp(job["bars"][i]["t"] / 1000, NY).strftime("%a %d %H:%M"), g, w) for i, (g, w) in enumerate(zip(got, want[job["name"]]))
               if g != w]
        assert not bad, (job["name"], bad[:5])
    hour = {datetime.fromtimestamp(b["t"] / 1000, NY): e for b, e in zip(jobs[0]["htf"]["1h"], out["5m-1h"]["hEnd"])}
    ny = lambda *a: ms_ny(2026, 11, *a)   # noqa: E731
    assert hour[datetime(2026, 11, 25, 15, 30, tzinfo=NY)] == ny(25, 16) and hour[datetime(2026, 11, 25, 9, 30, tzinfo=NY)] == ny(25, 10, 30)
    assert hour[datetime(2026, 11, 27, 12, 30, tzinfo=NY)] == ny(27, 13)   # the half day
    day = {datetime.fromtimestamp(b["t"] / 1000, CT).date() + timedelta(days=1): e for b, e in zip(jobs[1]["htf"]["1D"], out["5m-1D"]["hEnd"])}
    assert day[date(2026, 11, 25)] == ny(25, 16) and day[date(2026, 11, 27)] == ny(27, 13)
    week = out["1D-1W"]["hEnd"]
    assert week == [ny(20, 16), ny(27, 13)]   # Friday's close (the half day's 13:00)
    assert out["1D-1W"]["ends"][-1] == ny(27, 13) and out["1D-1W"]["seen"][-1] == 2 and out["1D-1W"]["seen"][-2] == 1
    eth = {datetime.fromtimestamp(b["t"] / 1000, NY).strftime("%H:%M"): e for b, e in zip(jobs[4]["htf"]["4h"], out["15m-4h-eth"]["hEnd"])}
    assert sorted(eth) == ["04:00", "08:00", "12:00", "16:00"] and out["5m-1D-eth"]["hEnd"][-1] == ny(27, 17)   # its post-market ends at 17:00 on the half day


CLOSES = r"""
const out = {};
for (const [name, ex, spec, t, rth] of D.cases) {
  freeChart({ bars: [], spec, rth, exchange: ex, htf: {} });
  out[name] = extClose({ t }, spec);
}
// a future not live here (CME's clock): as a live chart's
freeChart({ bars: [], spec: '5m', rth: false, exchange: { tz: 'America/Chicago', rth: null, day: '17:00' }, htf: {} });
out.cme = [extClose({ t: D.cmeT }, '1h'), barCloseMs({ t: D.cmeT }, '1h')];
console.log(JSON.stringify(out));
"""


@needs_node
def test_crypto_currencies_fred_and_futures_close_on_their_own_clocks(tmp_path):
    """Bitcoin (UTC, every day): an hour at its length, a day at 00:00 UTC, a week on Monday 00:00 UTC (it trades on
    Sunday). A currency pair (New York's 17:00 roll): its day at 17:00 New York. A FRED series (dates only, New York):
    a day at the next midnight, a week with its Friday. A future from Yahoo (CME's clock): as a live chart's bars."""
    utc = {"tz": "UTC", "rth": None, "day": "00:00"}
    fx = {"tz": "America/New_York", "rth": None, "day": "17:00"}
    fred = {"tz": "America/New_York", "rth": None, "day": "00:00"}
    d = lambda y, mo, dd: day_open(date(y, mo, dd))   # noqa: E731
    utc_ms = lambda *a: int(datetime(*a, tzinfo=ZoneInfo("UTC")).timestamp() * 1000)   # noqa: E731
    cases = [["btc1h", utc, "1h", utc_ms(2026, 11, 22, 23), False], ["btc1D", utc, "1D", d(2026, 11, 22), False],
             ["btc1W", utc, "1W", d(2026, 11, 16), False], ["fx1h", fx, "1h", ms_ny(2026, 11, 24, 16, 30), False],
             ["fx1D", fx, "1D", d(2026, 11, 24), False], ["fred1D", fred, "1D", d(2026, 11, 24), False], ["fred1W", fred, "1W", d(2026, 11, 16), False],
             ["fredM", fred, "1M", d(2026, 10, 1), False]]
    cme_t = int(datetime(2026, 11, 25, 15, 0, tzinfo=CT).timestamp() * 1000)
    out = run(FREE + CLOSES, {"holidays": holidays(), "cases": cases, "cmeT": cme_t}, tmp_path, extra=FREE_PARTS)
    assert out["btc1h"] == utc_ms(2026, 11, 23, 0) and out["btc1D"] == utc_ms(2026, 11, 23) and out["btc1W"] == utc_ms(2026, 11, 23)
    assert out["fx1h"] == ms_ny(2026, 11, 24, 17) and out["fx1D"] == ms_ny(2026, 11, 24, 17)
    assert out["fred1D"] == ms_ny(2026, 11, 25) and out["fred1W"] == ms_ny(2026, 11, 21) and out["fredM"] == ms_ny(2026, 10, 31)
    assert out["cme"][0] == out["cme"][1] == int(datetime(2026, 11, 25, 16, 0, tzinfo=CT).timestamp() * 1000)


@needs_node
@pytest.mark.parametrize("spec,tf", [("5m", "1h"), ("15m", "1D"), ("1D", "1W")])
def test_every_indicator_on_a_stocks_higher_timeframe_is_that_timeframes_chart(tmp_path, spec, tf):
    """All 33 on AAPL's 1h over its 5-minute chart, its 1D over the 15-minute chart and its 1W over the daily chart: each
    bar shows what that timeframe's own chart shows (the same source's bars) at its last bar closed by then, Wait on,
    and at the bar that ends with one Wait off too; ta.py's values on those bars are the chart's."""
    mins = stock_minutes(date(2026, 9, 1), date(2026, 11, 27), seed=3)
    chart, htf = regroup(mins, spec), regroup(mins, tf)
    cfgs = configs_all()
    js = FREE + r"""
load = (job) => { loadBase(job); if (job.exchange) freeChart(job); };
""" + SAME.replace("load({ bars: D.htf, spec: D.tf, rth: D.rth });", "load({ bars: D.htf, spec: D.tf, rth: D.rth, exchange: D.exchange, htf: {} });")
    out = run(js, {"holidays": holidays(), "cot": COT, "chart": {"bars": chart, "spec": spec, "rth": True, "htf": {tf: htf}, "exchange": EXCH}, "htf": htf, "tf": tf,
                   "rth": True, "exchange": EXCH, "cfgs": cfgs, "probe": []}, tmp_path, extra=FREE_PARTS)
    assert not out["bad"], out["bad"][:3]
    assert out["checked"] > len(cfgs) * len(chart) and len(set(out["k"])) > 10
    for c in cfgs:
        if c["type"] in ta.IND:
            assert py_on(htf, c), c


WHY = r"""
const out = {};
for (const [name, job, c] of D.cases) { freeChart(job); out[name] = [htfOf(c).tf ?? null, htfOf(c).why ?? '', htfFine(c.tf), htfNote(c)]; }
console.log(JSON.stringify(out));
"""


@needs_node
def test_which_timeframes_a_free_data_chart_takes(tmp_path):
    """A stock's chart takes any minute or hour timeframe up to a day, days, weeks and months above its own (45m on a 2m
    chart too: built from its source's bars); a FRED series' 1D chart its 1W and 1M, not 2W (its source has days, weeks
    and months), each saying why. No finer bars here, so Wait off on a timeframe the chart's bars don't divide says in
    the tooltip that its forming bar is an estimate; one they divide says nothing."""
    stock = {"bars": [], "spec": "2m", "rth": True, "exchange": EXCH, "htf": {}}
    fred = {"bars": [], "spec": "1D", "rth": False, "exchange": {"tz": "America/New_York", "rth": None, "day": "00:00"}, "htf": {}, "symbol": "FRED:DGS10",
            "source": "fred", "custom": False, "specs": ["1D", "1W", "1M"]}
    cases = [["s1h", stock, {"type": "rsi", "tf": "1h", "wait": False}], ["s45", stock, {"type": "rsi", "tf": "45m"}],
             ["s5off", stock, {"type": "rsi", "tf": "5m", "wait": False}], ["s5on", stock, {"type": "rsi", "tf": "5m"}],
             ["f1W", fred, {"type": "rsi", "tf": "1W"}], ["f2W", fred, {"type": "rsi", "tf": "2W"}], ["f1h", fred, {"type": "rsi", "tf": "1h"}]]
    out = run(FREE + WHY, {"cases": cases}, tmp_path, extra=FREE_PARTS)
    assert out["s1h"] == ["1h", "", None, ""] and out["s45"][:2] == ["45m", ""] and out["s5on"] == ["5m", "", None, ""]
    assert out["s5off"][:3] == ["5m", "", None] and out["s5off"][3] == (
        "With Wait for timeframe closes off, the forming 5m bar is built from this chart's 2-minute bars, which don't divide 5m, and there are no "
        "1-minute bars of AAPL here, so a chart bar that spans a 5m close counts in the next 5m bar: the forming bar's value is an estimate (each "
        "closed bar's is exact).")
    assert out["f1W"] == ["1W", "", None, ""]
    assert out["f2W"][0] is None and out["f2W"][1] == "2W: FRED:DGS10's data has no 2W bars (1D, 1W, 1M)"
    assert out["f1h"][0] is None and "below this chart's 1D" in out["f1h"][1]


FEED = r"""
const D = JSON.parse(require('fs').readFileSync(DATA, 'utf8')), write = process.stdout.write.bind(process.stdout);
process.stdout.write = (x, cb) => (x === '' ? true : write(x, cb));   // (run()'s exit at the end waits for this one)
const wlSeries = (src) => src === 'fred' || src === 'eia' || src === 'data';
const calls = [], timers = [], send = (m) => { throw new Error(`no websocket here: ${JSON.stringify(m)}`); }, legend = () => {}, htfOlder = () => {};
let updates = 0;
const api = async (m, url) => { calls.push(url); const spec = new URL(url, 'http://x').searchParams.get('spec'); return D.answers[spec].shift(); };
setTimeout = (f, ms) => { timers.push([f, ms]); return timers.length; };
clearTimeout = () => {};
indsUpdate = () => { updates += 1; };
var S = { bars: D.bars, spec: '5m', kind: 'time', rth: true, symbol: 'AAPL', instruments: {}, holidays: {}, htf: {}, inds: [], indCfg: [], replay: null,
  ext: { symbol: 'AAPL', source: 'yahoo', custom: true, exchange: D.exchange } };
S.indCfg = [indClean({ type: 'rsi', id: 'a', tf: '1h' }), indClean({ type: 'ema', id: 'b', tf: '1h', wait: false }), indClean({ type: 'sma', id: 'c', tf: '1D' })];
S.inds = S.indCfg.map((c) => ({ c, htf: null }));
(async () => {
  htfFeed();
  htfFeed();   // asked once
  for (let i = 0; i < 4; i++) await new Promise((r) => r());
  const first = { calls: calls.splice(0), h: S.htf['1h'].bars.length, d: S.htf['1D'].bars.length, polls: timers.map(([, ms]) => ms).filter((ms) => ms > 1000),
    ws: Object.values(S.htf).map((x) => x.id) };
  const poll = timers.find(([f, ms]) => ms === 30e3)[0];   // the hour's next poll: its last bar again and a new one
  const rev = S.htf['1h'].rev;
  poll();
  for (let i = 0; i < 4; i++) await new Promise((r) => r());
  const second = { calls: calls.splice(0), h: S.htf['1h'].bars.length, last: S.htf['1h'].bars.at(-1), rev: S.htf['1h'].rev - rev };
  S.symbol = 'MSFT'; S.ext.symbol = 'MSFT';
  htfFeed();
  console.log(JSON.stringify({ first, second, keys: Object.values(S.htf).map((x) => x.key) }));
  process.exit(0);
})();
"""


@needs_node
def test_a_free_data_charts_higher_timeframe_bars_come_from_its_source_and_are_polled(tmp_path):
    """On AAPL's 5-minute chart, copies on 1h (two) and 1D: one request each to /api/ext/bars for that timeframe, as its
    chart asks (the session too), never a websocket subscription; each polled as its chart is (30 s, a day's 2 minutes),
    a poll joining the last bar again and any newer onto the bars. Another symbol asks anew."""
    mins = stock_minutes(date(2026, 11, 16), date(2026, 11, 25))
    h = regroup(mins, "1h")
    d = regroup(mins, "1D")
    newer = dict(h[-1], c=h[-1]["c"] + 1, h=max(h[-1]["h"], h[-1]["c"] + 1))
    nxt = {"t": h[-1]["t"] + 3_600_000, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 9}
    answers = {"1h": [{"spec": "1h", "source": "yahoo", "bars": h}, {"spec": "1h", "source": "yahoo", "bars": [newer, nxt]}],
               "1D": [{"spec": "1D", "source": "yahoo", "bars": d}]}
    out = run(FEED, {"holidays": holidays(), "answers": answers, "bars": regroup(mins, "5m"), "exchange": EXCH}, tmp_path,
              extra=FREE_PARTS + ["htfFeed", "htfExtLoad", "extEvery", "extSeries", "EXT_WAIT_MS", "htfRedraw", "htfBars"], base=False)
    f = out["first"]
    assert sorted(f["calls"]) == ["/api/ext/bars?symbol=AAPL&spec=1D&rth=1", "/api/ext/bars?symbol=AAPL&spec=1h&rth=1"]
    assert f["h"] == len(h) and f["d"] == len(d) and sorted(f["polls"]) == [30e3, 120e3] and f["ws"] == [0, 0]
    s = out["second"]
    assert s["calls"] == ["/api/ext/bars?symbol=AAPL&spec=1h&rth=1"] and s["h"] == len(h) + 1 and s["last"]["t"] == nxt["t"]
    assert s["rev"] == 0   # (the forming hour changed: drawn again, nothing a copy took as closed)
    assert out["keys"] == ["ext|MSFT|1|1h", "ext|MSFT|1|1D"] or sorted(out["keys"]) == ["ext|MSFT|1|1D", "ext|MSFT|1|1h"]


def test_the_free_charts_bars_are_ext_pys_own(tmp_path):
    """The bars these tests take as a stock's chart's are what the server's own builder makes of its source's bars:
    ext.regroup's 45m from 15-minute bars (Yahoo's base for 45m) are the 45m bars built from 1-minute ones, so a copy
    on 45m sees the same bars whichever the server built them from."""
    mins = stock_minutes(date(2026, 11, 16), date(2026, 11, 20))
    assert ext.yahoo_base("45m") == "15m"
    assert regroup(regroup(mins, "15m"), "45m") == regroup(mins, "45m") and close_all([1.0], [1.0])
