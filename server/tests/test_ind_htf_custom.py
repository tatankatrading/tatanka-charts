"""Higher timeframes: a custom one typed in the Timeframe setting (45m, 3h, 2D), its
bars built as the app builds a chart of it and its alerts on it; and uneven ones (5m on a 2m chart), whose forming bar
with Wait for timeframe closes off is built from finer bars that divide both (the stored 1-minute bars) so its value is
exact, bar for bar as the server's intrabar alert sees it. web/app.js's parts and web/ta.js in node over the stand-in
chart of test_ind_htf.py; the server's builders (bars.py), formulas (ta.py) and alert engine (ind_alerts.py)."""
from datetime import datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace

import pytest
from test_ind_htf import (  # noqa: F401  (calendar: CME's holidays for each test, as there)
    COT,
    calendar,
    CUTS,
    SAME,
    SEEN,
    all_types,
    build,
    close_all,
    configs_all,
    cut_jobs,
    first_after,
    holidays,
    minutes,
    ms,
    needs_node,
    py_forming,
    py_on,
    py_params,
    run,
    ticks,
)

from chartsrv import ta
from chartsrv.bars import make_series, parse_spec
from chartsrv.sessions import CT

# ---- a timeframe typed in ----------------------------------------------------------------------------------------------

TYPED = r"""
const parse = ['45m', '45 min', '3h', '3 hours', '2D', '2 days', '2W', '3M', '3 months', '120m', '90m', '1440m', '0m', '1441m', '25h', '30s',
  '366D', '13M', '53W', 'abc', '', ' 45m '].map((x) => [x, indTfParse(x)]);
const kept = ['45m', '3h', '2D', '2W', '3M', '7m'].map((tf) => indClean({ type: 'rsi', tf, wait: false }).tf ?? null);
const dropped = ['1441m', '25h', '366D', '30s', '2000t', '0h'].map((tf) => indClean({ type: 'rsi', tf }).tf ?? null);
const tfs = [indTfOf({ type: 'rsi', tf: '45m' }, '5m', 'time'), indTfOf({ type: 'rsi', tf: '45m' }, '1h', 'time'), indTfOf({ type: 'rsi', tf: '2D' }, '1D', 'time'),
  indTfOf({ type: 'rsi', tf: '3h' }, '2000t', 'tick')];
// the dialog's Timeframe row: the list (with the chart's custom timeframes above it), its Custom… and its check
S.spec = '5m';
S.tfCustom = ['7m', '45m', '2D', '15s', '3m', '2000t'];
const row = indTfRows(indClean({ type: 'rsi', id: 'a1', v: 2, color: '#123456' }))[0];
const checks = ['45m', '3 hours', '4m', '5m', 'nonsense', '2D'].map((x) => row.custom.check(x));
S.spec = '1h';
const atHour = indTfRows(indClean({ type: 'rsi', id: 'a1', v: 2, color: '#123456', tf: '45m' }))[0];
const v = indStdValues(indClean({ type: 'rsi', id: 'a1', v: 2, color: '#123456', tf: '45m', wait: false }));
const back = indRecord(indClean({ type: 'rsi', id: 'a1', v: 2, color: '#123456' }), { ...v, tf: '3h' });
console.log(JSON.stringify({ parse, kept, dropped, tfs, choices: row.choices, custom: { label: row.custom.label, placeholder: row.custom.placeholder },
  checks, atHour: [atHour.choices, atHour.description], v: [v.tf, v.wait], back: [back.tf, back.wait ?? null], title: indTitle(indClean({ type: 'rsi', tf: '45m' })) }));
"""
DIALOG_PARTS = ["IND_SRC_NOTE", "IND_BB_NOTE", "IND_INPUT_NOTES", "IND_INPUT_LABELS", "indInputs", "indHasTags", "indSchema", "indStdValues", "indFresh",
                "indRecord", "IND_PREC", "IND_TF_NOTE", "IND_WAIT_NOTE", "indTfRows"]


@needs_node
def test_a_timeframe_typed_in_is_kept_and_checked(tmp_path):
    """Custom… in the Timeframe row takes a typed one: whole minutes up to a day, hours up to 24, days, weeks and months
    as the app charts them (45m, 3h, 2D, 2W, 3M), minutes in whole hours as hours (120m is 2h, so it is the 2h
    chart's bars); seconds, ticks and longer ones are refused, as one not above the chart's, each saying why. The
    copy keeps it ("RSI 14 3 · 45m"); one saved before with a timeframe the app can't build has none. The list adds
    the chart's own custom timeframes (the timeframe menu's Custom group) that are above the chart's."""
    out = run(TYPED, {}, tmp_path, extra=DIALOG_PARTS)
    parse = dict(out["parse"])
    assert {k: parse[k] for k in ("45m", "45 min", "3h", "3 hours", "2D", "2 days", "2W", "3M", "3 months", " 45m ")} == {
        "45m": "45m", "45 min": "45m", "3h": "3h", "3 hours": "3h", "2D": "2D", "2 days": "2D", "2W": "2W", "3M": "3M", "3 months": "3M", " 45m ": "45m"}
    assert (parse["120m"], parse["90m"], parse["1440m"]) == ("2h", "90m", "24h")
    assert all(parse[k] is None for k in ("0m", "1441m", "25h", "30s", "366D", "13M", "53W", "abc", ""))
    assert out["kept"] == ["45m", "3h", "2D", "2W", "3M", "7m"] and out["dropped"] == [None] * 6
    assert out["tfs"] == [{"tf": "45m"}, {"tf": None, "why": "45m is below this chart's 1h: pick 1h or higher, or Chart"}, {"tf": "2D"}, {"tf": "3h"}]
    assert out["choices"] == ["Chart", "7m", "10m", "15m", "30m", "45m", "1h", "2h", "4h", "1D", "2D", "1W", "1M"]
    assert out["custom"] == {"label": "Custom…", "placeholder": "e.g. 45m, 3h, 2D"}
    assert out["checks"][:2] == [{"value": "45m"}, {"value": "3h"}]
    assert out["checks"][2] == {"error": "Timeframe: 4m is not above this chart's 5m"} and out["checks"][3]["error"].endswith("5m is not above this chart's 5m")
    assert out["checks"][4]["error"].startswith("Timeframe: whole minutes") and out["checks"][5] == {"value": "2D"}
    choices, why = out["atHour"]
    assert choices[-1] == "45m" and "45m is below this chart's 1h" in why   # kept on the copy, said not to draw
    assert out["v"] == ["45m", False] and out["back"] == ["3h", False] and out["title"] == "RSI 14 3 · 45m"


# ---- a custom timeframe's bars and closes: as the app's own 45m, 3h and 2D charts ------------------------------------------

@needs_node
def test_a_custom_timeframes_bars_close_as_its_own_chart_s_do(tmp_path):
    """45m on a 5m chart, on Globex hours (from the 17:00 CT open: 17:00, 17:45, ...; the last one of the day cut at
    16:00) and on an RTH chart (from 08:30: 08:30, 09:15, ... 14:15, cut at 15:00); 3h on a 15m chart (17:00, 20:00, ...
    14:00 to 16:00) and RTH; 2D on a 1h and a 1D chart (two sessions from a fixed start, a halt's short session in the
    next day's). Each chart bar sees exactly the bars of that timeframe closed by its own close, as the data says: the
    server's bars, built as each timeframe's chart, around Thanksgiving's halt and Friday's 12:15 close."""
    mins = minutes(ms(2026, 11, 22, 17), ms(2026, 12, 4, 16))
    jobs, want = [], {}
    for spec, tf, rth in [("5m", "45m", False), ("5m", "45m", True), ("15m", "3h", False), ("15m", "3h", True), ("1h", "2D", False),
                          ("1D", "2D", False), ("5m", "90m", False), ("2h", "4h", True)]:
        chart, htf = build(spec, mins, rth), build(tf, mins, rth)
        name = f"{spec}-{tf}-{'rth' if rth else 'eth'}"
        jobs.append({"name": name, "bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf}, "tf": tf})
        want[name] = first_after(chart, htf, mins, spec, tf, rth)
    out = run(SEEN, {"holidays": holidays(), "jobs": jobs}, tmp_path)
    for job in jobs:
        got, w = out[job["name"]], want[job["name"]]
        bad = [(i, datetime.fromtimestamp(job["bars"][i]["t"] / 1000, CT).strftime("%a %H:%M"), g, x) for i, (g, x) in enumerate(zip(got, w)) if g != x]
        assert not bad, (job["name"], bad[:6])
        assert len(set(got)) >= 3, job["name"]
    # the 45m bars as a 45m chart has them: from the session's open, the day's last one cut at the close
    eth = build("45m", mins)
    first = [datetime.fromtimestamp(b["t"] / 1000, CT).strftime("%H:%M") for b in eth[:3]]
    assert first == ["17:00", "17:45", "18:30"]
    rth = [datetime.fromtimestamp(b["t"] / 1000, CT).strftime("%H:%M") for b in build("45m", mins, True)[:9]]
    assert rth == ["08:30", "09:15", "10:00", "10:45", "11:30", "12:15", "13:00", "13:45", "14:30"]


@needs_node
@pytest.mark.parametrize("spec,tf,rth", [("5m", "45m", False), ("10m", "3h", True), ("1h", "2D", False)])
def test_every_indicator_on_a_custom_timeframe_is_that_timeframes_chart(tmp_path, spec, tf, rth):
    """All 33 on 45m over a 5m chart, on 3h over a 10m RTH chart and on 2D over a 1h chart: each bar shows what that
    timeframe's own chart shows at its last bar closed by then, Wait on, and at each bar that ends with one Wait off too;
    and ta.py's values (the alerts') on those bars are the chart's, at each close and for the forming bar."""
    mins = minutes(ms(2026, 11, 16, 17), ms(2026, 11, 28, 0), seed=9)
    chart, htf = build(spec, mins, rth), build(tf, mins, rth)
    probe = list(range(len(chart) - 120, len(chart), 7))
    cfgs = configs_all()
    out = run(SAME, {"holidays": holidays(), "cot": COT, "chart": {"bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf}}, "htf": htf, "tf": tf,
                     "rth": rth, "cfgs": cfgs, "probe": probe}, tmp_path)
    assert not out["bad"], out["bad"][:3]
    assert out["checked"] > len(cfgs) * len(chart)
    k = out["k"]
    for c, part_vals in zip(cfgs, out["partial"]):
        if c["type"] not in ta.IND:
            continue
        assert py_on(htf, c), c
        width = len(ta.IND[c["type"]]["lines"])
        for i, got in zip(probe, part_vals):
            assert close_all(got[:width], py_forming(htf, chart, k, i, c)[:width]), (c, i)


# ---- the alerts on a custom timeframe ------------------------------------------------------------------------------------------

ALERT_DLG = r"""
const go = (c, spec) => {
  S.spec = spec; S.indCfg = [c]; $('#al-src').value = `i:${c.type}`; setOn('close'); dlg.edit = null;
  indDlgDefaults(c.type, c);
  return { spec: $('#al-ispec').value, on: dlg.on, note: dlg.inote, opts: $('#al-ispec').options.map((o) => o.value) };
};
console.log(JSON.stringify({ m45: go(indClean({ type: 'rsi', id: 'a', tf: '45m' }), '5m'), h3: go(indClean({ type: 'rsi', id: 'a', tf: '3h', wait: false }), '15m'),
  d2: go(indClean({ type: 'rsi', id: 'a', tf: '2D' }), '1h'), w2: go(indClean({ type: 'rsi', id: 'a', tf: '2W' }), '1D'),
  chart7: go(indClean({ type: 'rsi', id: 'a' }), '7m'), ok: ['7m', '45m', '3h', '24h', '25h', '2D', '1W', '2W', '1M', '3M', '30s', '2000t'].map(indSpecOk) }));
"""


@needs_node
def test_add_alert_from_a_copy_on_a_custom_timeframe_watches_it(tmp_path):
    """From an RSI on 45m (on a 5m chart): the alert watches 45-minute bars on Bar close, its timeframe added to the
    dialog's list; on 3h with Wait off, 3-hour bars on Intrabar; on 2D, 2-day bars. The server keeps each. On 2W (alerts
    run on 1W and 1M, not 2W) it takes 1W and says so. A 7m chart's alert is on 7m bars, its own."""
    from test_ind_channel_web import DLG, PARSE32
    from test_ind_channel_web import PARTS as DLG_PARTS
    from test_ind_htf import PARTS

    from chartsrv import ind_alerts
    out = run(PARSE32 + DLG + ALERT_DLG, {}, tmp_path, extra=[p for p in DLG_PARTS if p not in PARTS] + ["htfAlertNote"], base=False)
    assert (out["m45"]["spec"], out["m45"]["on"]) == ("45m", "close") and "45m" in out["m45"]["opts"]
    assert out["m45"]["note"].startswith("This copy is on 45-minute bars with Wait for timeframe closes on, so the alert watches 45-minute bars")
    assert (out["h3"]["spec"], out["h3"]["on"]) == ("3h", "bar") and "watches 3-hour bars and starts on Intrabar" in out["h3"]["note"]
    assert out["d2"]["spec"] == "2D" and "watches 2-day bars" in out["d2"]["note"]
    assert out["w2"]["spec"] == "1W" and "so this one watches 1-week bars, not the copy's" in out["w2"]["note"]
    assert out["chart7"]["spec"] == "7m" and out["chart7"]["note"] == ""
    assert out["ok"] == [True, True, True, True, False, True, True, False, True, False, False, False]
    for spec in ("45m", "3h", "2D", "7m"):
        kept = ind_alerts.clean_params({"ind": "rsi", "line": "rsi", "len": 14}, {"value": 50}, spec, "close", "cross")
        assert kept["spec"] == spec
    for spec in ("2W", "3M", "30s"):
        with pytest.raises(ValueError):
            ind_alerts.clean_params({"ind": "rsi", "line": "rsi", "len": 14}, {"value": 50}, spec, "close", "cross")


ALERT_VALUES = r"""
load(D.chart);
const tf = D.tf, k = seen(tf), rsi = (wait) => draw({ type: 'rsi', len: 14, smooth: 3, tf, wait }).vals.map((v) => v[0] ?? null);
console.log(JSON.stringify({ k, on: rsi(true), off: rsi(false) }));
"""


def server_intrabar(tk, chart, tf, step_ms, series=None):
    """The server's intrabar value of a line (RSI(14,3) unless given) on tf (its series and formulas, ind_alerts.Line) at
    the last trade of each chart bar of step_ms: what an Intrabar alert sees at that bar's close."""
    from chartsrv import ind_alerts as ia
    s, line, done, got = make_series(parse_spec(tf), 0.25, 2, 10_000, studies=False, group="equity"), \
        ia.Line(series or {"ind": "rsi", "line": "rsi", "len": 14, "smooth": 3}, "equity"), 0, {}
    bar_end = {b["t"] + step_ms: i for i, b in enumerate(chart)}
    nxt_end = iter(sorted(bar_end))
    end = next(nxt_end)
    for j, t in enumerate(tk):
        s.on_tick(t)
        nxt = tk[j + 1].ts if j + 1 < len(tk) else float("inf")
        while end is not None and t.ts < end <= nxt:   # this trade is the last before the chart bar's close
            bars = list(s.bars)
            while done < len(bars) - 1:
                line.step(bars[done])
                done += 1
            got[bar_end[end]] = line.step(ia._Now(bars[-1], t.price), False)
            end = next(nxt_end, None)
    return got


@needs_node
def test_an_alert_on_45m_fires_on_the_values_the_chart_shows(tmp_path, monkeypatch):
    """RSI 14 on 45m over a 5m chart and the server's alert on 45-minute bars, fed the same trades: Wait on, an alert
    for RSI crossing 50 on Bar close fires at exactly the 45-minute bars where the chart's stepped line crosses 50; Wait
    off, the alert's intrabar value at each chart bar's last trade is the chart's value for that bar."""
    from test_ind_alerts import _alert, _engine

    from chartsrv import ind_alerts as ia
    tk = ticks(ms(2026, 11, 23, 17), ms(2026, 11, 25, 16), seed=23, wave=12)
    chart, htf = build("5m", tk), build("45m", tk)
    out = run(ALERT_VALUES, {"holidays": holidays(), "tf": "45m", "chart": {"bars": chart, "spec": "5m", "htf": {"45m": htf}}}, tmp_path)
    k, on, off = out["k"], out["on"], out["off"]
    got = server_intrabar(tk, chart, "45m", 300_000)
    checked = [i for i in got if i < len(chart) - 1 and off[i] is not None]
    assert len(checked) > 400
    bad = [(i, got[i], off[i]) for i in checked if abs(got[i] - off[i]) > 1e-9]
    assert not bad, bad[:5]
    ends = [i for i in range(1, len(chart)) if k[i] != k[i - 1]]
    shown = {htf[k[i] - 1]["t"]: on[i] for i in ends}
    eng = _engine(tmp_path, monkeypatch, "45m")
    cross = _alert(ia.clean_params({"ind": "rsi", "line": "rsi", "len": 14, "smooth": 3}, {"value": 50}, "45m", "close", "cross"), i=1)
    fired = []
    for t in tk:
        eng.on_tick(t)
        if eng.check(cross, t):
            fired.append(eng.states[cross.id].done_t)
    closes = sorted(shown)
    want = [h for a, h in pairwise(closes) if shown[a] is not None and shown[h] is not None and ((shown[a] <= 50 < shown[h]) or (shown[a] >= 50 > shown[h]))]
    assert len(want) >= 3 and fired == want


# ---- uneven: the chart's bars don't divide the timeframe ----------------------------------------------------------------------

FINE = r"""
const out = {};
for (const [spec, tf, kind] of D.pairs) {
  S.spec = spec; S.kind = kind || 'time';
  out[`${spec} ${tf}`] = [htfDivides(tf), htfFine(tf), htfNote(indClean({ type: 'rsi', tf, wait: false })), htfNote(indClean({ type: 'rsi', tf }))];
}
S.spec = '2m'; S.kind = 'time';
S.indCfg = [indClean({ type: 'rsi', id: 'a', tf: '5m', wait: false }), indClean({ type: 'ema', id: 'b', tf: '45m', wait: false }), indClean({ type: 'rsi', id: 'c', tf: '1h', wait: false }),
  indClean({ type: 'sma', id: 'd', tf: '3m' })];
out.want = [...htfWant()];
S.ext = { symbol: 'ES' };   // a free-data chart: none
out.free = htfFine('5m');
console.log(JSON.stringify(out));
"""


@needs_node
def test_which_timeframes_need_finer_bars_and_which_are_estimated(tmp_path):
    """5m on a 2m chart: the chart's bars don't divide it, so a Wait-off copy builds its forming bar from the stored
    1-minute bars; 45m on a 6m chart from 3-minute ones (the longest that divides both), 3h on a 2h chart from hours, a
    week on a 2D chart and a month on a 1W chart from days, 3W on a 2W chart from weeks. 1h on a 5m chart, a day on any
    intraday chart and a week on a 1D chart divide: none. Where there are none (seconds bars that don't divide a minute,
    tick charts), the legend's tooltip says the forming bar is an estimate; Wait on, never. The feed asks for the finer
    bars only for a Wait-off copy that needs them."""
    pairs = [["2m", "5m"], ["6m", "45m"], ["2h", "3h"], ["2D", "1W"], ["1W", "1M"], ["2W", "3W"], ["5m", "1h"], ["7m", "1D"], ["1D", "1W"], ["2D", "4D"],
             ["2D", "3D"], ["45s", "1m"], ["15s", "1m"], ["2000t", "5m", "tick"]]
    out = run(FINE, {"pairs": pairs}, tmp_path, extra=["htfNote", "specWords"])
    got = {k: v[:2] for k, v in out.items() if " " in k}
    assert got == {"2m 5m": [False, "1m"], "6m 45m": [False, "3m"], "2h 3h": [False, "1h"], "2D 1W": [False, "1D"], "1W 1M": [False, "1D"],
                   "2W 3W": [False, "1W"], "5m 1h": [True, None], "7m 1D": [True, None], "1D 1W": [True, None], "2D 4D": [True, None],
                   "2D 3D": [False, "1D"], "45s 1m": [False, None], "15s 1m": [True, None], "2000t 5m": [False, None]}
    notes = {k: v[2] for k, v in out.items() if " " in k}
    assert all(not notes[k] for k in notes if k not in ("45s 1m", "2000t 5m")) and all(not v[3] for k, v in out.items() if " " in k)
    assert notes["2000t 5m"] == ("With Wait for timeframe closes off, the forming 5m bar is built from this chart's 2000-tick bars, which close at any "
                                 "time, so a chart bar that spans a 5m close counts in the next 5m bar: the forming bar's value is an estimate (each "
                                 "closed bar's is exact).")
    assert "45-second bars, which don't divide 1m" in notes["45s 1m"]
    # (the 1-minute bars back to a 45-minute bar before the chart's first: the longest timeframe that needs them)
    assert dict(out["want"]) == {"5m": {"fine": 0}, "1m": {"fine": 2_700_000}, "45m": {"fine": 0}, "1h": {"fine": 0}, "3m": {"fine": 0}}
    assert out["free"] is None


UNEVEN = r"""
// each copy Wait off on tf over the chart, with the finer bars (as S.htf has them) and without (the chart's bars alone)
load(D.chart);
const out = { fine: [], est: [] };
for (const c of D.cfgs) out.fine.push(draw({ ...c, tf: D.tf, wait: false }).vals);
delete S.htf[D.f];
for (const c of D.cfgs) out.est.push(draw({ ...c, tf: D.tf, wait: false }).vals);
out.k = seen(D.tf);
console.log(JSON.stringify(out));
"""


def py_fine(htf, fine, chart_ends, k, i, c):
    """ta.py's value for chart bar i with Wait off from the finer bars: the closed bars of tf it sees (k[i]), then the
    forming one built from the finer bars opened in it before the chart bar's close; with none of them yet, the closed
    one's value."""
    r = ta.runner(c["type"], py_params(c), "equity")
    v = None
    for b in htf[:k[i]]:
        v = r.step(SimpleNamespace(**b), True)
    if k[i] >= len(htf):
        return v
    part = [m for m in fine if htf[k[i]]["t"] <= m["t"] < chart_ends[i]]
    if not part:
        return v
    bar = SimpleNamespace(t=htf[k[i]]["t"], o=part[0]["o"], h=max(m["h"] for m in part), l=min(m["l"] for m in part), c=part[-1]["c"],
                          v=sum(m["v"] for m in part), d=sum(m["d"] for m in part))
    return r.step(bar, False)


@needs_node
@pytest.mark.parametrize("spec,tf,f,rth", [("2m", "5m", "1m", False), ("6m", "45m", "3m", True), ("2h", "3h", "1h", False)])
def test_an_uneven_timeframes_forming_bar_is_exact_from_the_finer_bars(tmp_path, spec, tf, f, rth):
    """5m on a 2m chart (and 45m on a 6m RTH chart from 3-minute bars, 3h on a 2h chart from hours), Wait off: every
    chart bar, those that span a close too, shows ta.py's value on the closed bars of that timeframe and the forming one
    built from the finer bars opened in it before the chart bar's close, exactly, for every indicator. Built from the
    chart's bars instead (the estimate), the bars that span a close differ."""
    mins = minutes(ms(2026, 11, 23, 17), ms(2026, 11, 26, 0), seed=13)
    chart, htf, fine = build(spec, mins, rth), build(tf, mins, rth), build(f, mins, rth)
    cfgs = [c for c in all_types() if c["type"] in ta.IND] + [{"type": "ema", "len": 9, "src": "ohlc4"}]   # (one that reads the open)
    out = run(UNEVEN, {"holidays": holidays(), "cot": COT, "tf": tf, "f": f, "cfgs": cfgs,
                       "chart": {"bars": chart, "spec": spec, "rth": rth, "htf": {tf: htf, f: fine}}}, tmp_path)
    step = parse_spec(spec).size * 1000
    ends = []
    for b in chart:   # the chart bar's close: its length, cut at its session's close (16:00 CT; an RTH chart's 15:00)
        d = datetime.fromtimestamp(b["t"] / 1000, CT)
        day = d + timedelta(days=1) if d.hour >= 17 else d
        ends.append(min(b["t"] + step, int(day.replace(hour=15 if rth else 16, minute=0).timestamp() * 1000)))
    k, spans = out["k"], 0
    for c, vals, est in zip(cfgs, out["fine"], out["est"]):
        width = len(ta.IND[c["type"]]["lines"])
        for i in range(len(chart) - 1):
            want = py_fine(htf, fine, ends, k, i, c)
            got = vals[i]
            if want is None and not got:
                continue
            assert close_all((got or [])[:width], list(want)[:width]), (c, i, got, want)
        if c["type"] == "atr":   # (it reads the high and low: an RSI of the close alone gets the same close either way)
            spans = sum(1 for i in range(1, len(chart) - 1) if vals[i] and est[i] and None not in (vals[i][0], est[i][0])
                        and abs(vals[i][0] - est[i][0]) > 1e-9)
    assert spans >= 5   # the chart's own bars give another value where a bar spans a close


@needs_node
@pytest.mark.parametrize("kind,series", [("atr", {"ind": "atr", "line": "v", "len": 14}), ("rsi", {"ind": "rsi", "line": "rsi", "len": 14, "smooth": 3}),
                                         ("stoch", {"ind": "stoch", "line": "k", "k": 14, "smooth": 3, "d": 7})])
def test_an_uneven_timeframe_agrees_with_the_servers_intrabar_alert_bar_for_bar(tmp_path, kind, series):
    """ATR 14, RSI 14 and Stochastics on 5m over a 2m chart, Wait off, with the 1-minute bars: at every chart bar's last
    trade, the server's intrabar value on its 5-minute series (an Intrabar alert's) is the chart's, the bars that span a
    5-minute close included. From the chart's 2-minute bars alone, the ATR's (it reads the high and low) differs there."""
    tk = ticks(ms(2026, 11, 23, 17), ms(2026, 11, 25, 16), seed=29, wave=12)
    chart, htf, fine = build("2m", tk), build("5m", tk), build("1m", tk)
    js = r"""
load(D.chart);
const c = { type: D.kind, ...Object.fromEntries(Object.entries(D.series).filter(([k]) => !['ind', 'line'].includes(k))), tf: '5m', wait: false };
const line = () => draw(c).vals.map((v) => v[0] ?? null);
const off = line();
delete S.htf['1m'];
console.log(JSON.stringify({ off, est: line(), k: seen('5m') }));
"""
    out = run(js, {"holidays": holidays(), "kind": kind, "series": series, "chart": {"bars": chart, "spec": "2m", "htf": {"5m": htf, "1m": fine}}}, tmp_path)
    got = server_intrabar(tk, chart, "5m", 120_000, series)
    off, est, k = out["off"], out["est"], out["k"]
    checked = [i for i in got if i < len(chart) - 1 and off[i] is not None]
    assert len(checked) > 1000
    bad = [(i, got[i], off[i]) for i in checked if abs(got[i] - off[i]) > 1e-9]
    assert not bad, bad[:5]
    span = [i for i in checked if k[i] != k[i - 1] and (chart[i]["t"] // 60_000) % 5 == 4]   # 10:04-10:06: across 10:05
    assert len(span) > 200
    if kind == "atr":   # (an RSI reads the close alone: the chart bar's close is the same either way)
        assert sum(1 for i in span if est[i] is not None and abs(got[i] - est[i]) > 1e-9) > 100


@needs_node
def test_with_finer_bars_no_chart_bar_sees_what_comes_after_its_close(tmp_path):
    """Every indicator on 5m over a 2m chart, Wait off, its forming bar from the 1-minute bars: with only the history up
    to a moment (live, its last bar forming; and in bar replay at that clock with every bar to come given), each chart
    bar shows what it shows with the whole history."""
    mins = minutes(ms(2026, 11, 23, 17), ms(2026, 11, 26, 0), seed=17)
    cuts = [ms(2026, 11, 24, 10, 5), ms(2026, 11, 24, 10, 6), ms(2026, 11, 24, 10, 7), ms(2026, 11, 25, 15, 59), ms(2026, 11, 25, 17, 3)]
    data = cut_jobs("2m", "5m", mins, cuts)
    data["full"]["htf"]["1m"] = build("1m", mins)
    for cut, at in zip(data["cuts"], cuts):
        cut["live"]["htf"]["1m"] = build("1m", [m for m in mins if m.t + 60_000 - 1 < at])
    data["cfgs"] = [{**c, "tf": "5m", "wait": False} for c in all_types() if c["type"] not in ("cot",)]
    data["holidays"], data["cot"] = holidays(), COT
    out = run(CUTS, data, tmp_path)
    assert not out["bad"], out["bad"][:3]
    assert out["checked"] > 10_000


FEED = r"""
const sent = [], send = (m) => sent.push(m), legend = () => {}, htfOlder = () => {};
var S = { bars: [], spec: '2m', kind: 'time', rth: false, symbol: 'ES', instruments: { ES: { calendar: 'equity' } }, holidays: {}, htf: {}, inds: [], indCfg: [],
  replay: null, ws: { readyState: 1 } };
S.indCfg = [indClean({ type: 'rsi', id: 'a', tf: '5m' })];
htfFeed();
const on = sent.splice(0).map((m) => m.spec);
S.indCfg = [indClean({ type: 'rsi', id: 'a', tf: '5m', wait: false })];
htfFeed();
const off = sent.splice(0).map((m) => [m.op, m.spec]), fine = S.htf['1m'].fine, id = S.htf['1m'].id;
S.spec = '1m';
htfFeed();
const divides = sent.splice(0).map((m) => [m.op, m.id === id]);
console.log(JSON.stringify({ on, off, fine, divides, left: Object.keys(S.htf) }));
"""


@needs_node
def test_the_finer_bars_are_one_more_subscription_while_a_copy_needs_them(tmp_path):
    """A 5m copy on a 2m chart: Wait on, its 5m bars alone; Wait off, the 1-minute bars too, wanted back to a 5-minute
    bar before the chart's first; on a 1m chart (whose bars divide 5m) the 1-minute bars are dropped."""
    out = run(FEED, {}, tmp_path, extra=["htfFeed"], base=False)
    assert out["on"] == ["5m"] and out["off"] == [["sub", "1m"]] and out["fine"] == 300_000
    assert out["divides"] == [["unsub", True]] and out["left"] == ["5m"]
