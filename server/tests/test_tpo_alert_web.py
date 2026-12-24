"""The TPO prior POC alert's parts of web/app.js, run alone in node: the Studies panel's line (what it watches, paused
after a roll, and what a chart that can't switch it on says), the checks before switching it on (a minute or hour chart
up to 24 hours), and the hello drawing the box as the server has it. The whole page in Chrome: test_tpo_alert_page.py."""
import json
from datetime import datetime

from chartsrv.amt_runner import epoch_ms
from test_hunt_web_chart import needs_node, run_app
from test_hunt_web_ui import app_js, run_app_js

PARTS = ["tz", "fmtHM", "fmtDay", "TPO_ALERT_KEYS", "tpoSpecOk", "tpoMinutes", "TPO_ALERT_MAX", "tpoAlertOk", "tpoAlertRth",
         "tpoAlertHere", "tpoAlertText", "tpoAlertBody"]
SET = {"FilterByTime": True, "SessionTime": "0830-1500", "UseInstrumentHours": True, "BlockMinutes": 30, "AutoRowHeight": True,
       "TargetRows": 80, "RowHeightTicks": 8}
ALERT = {"on": True, "minutes": 30, "rth": False, "set": SET, "poc": 6934.0, "from": epoch_ms(datetime(2026, 12, 11, 9, 0)),
         "to": epoch_ms(datetime(2026, 12, 11, 15, 0)), "next": epoch_ms(datetime(2026, 12, 14, 15, 0)), "why": "",
         "paused": False, "session": "0830-1500"}
JS = """
const S = { symbol: 'ES', spec: '30m', rth: false, instruments: { ES: { rth: ['08:30', '15:00'] } }, tpoSet: %s };
const px = (p) => Number(p).toFixed(2), indReady = () => true;
/*APP*/
const alert = %s, out = {};
const text = (spec, a = alert, set = {}) => { S.spec = spec; S.tpoSet = { ...%s, ...set }; return tpoAlertText(a); };
const body = (spec, on = true, sym = 'ES') => { S.spec = spec; try { return tpoAlertBody(on, sym); } catch (e) { return e.message; } };
for (const spec of ['30m', '1D', '2000t', '16r', '30s', '48h', '2000m']) out[spec] = text(spec);
out.other = text('30m', alert, { BlockMinutes: 15 });
out.hour = text('1h');
out.paused = text('30m', { ...alert, poc: null, from: null, to: null, paused: true, why: 'paused' });
out.paused1D = text('1D', { ...alert, poc: null, paused: true });
out.none = text('30m', { ...alert, poc: null, why: 'no completed session in the stored 1-minute bars yet' });
out.bodies = Object.fromEntries(['30m', '24h', '1440m', '48h', '2000m', '1D', '2000t', '30s'].map((s) => [s, body(s)]));
out.off = body('1D', false);
out.notInst = body('30m', true, 'AAPL');
console.log(JSON.stringify(out));
"""


def _run():
    return run_app(PARTS, JS % (json.dumps(SET), json.dumps(ALERT), json.dumps(SET)))


@needs_node
def test_the_panel_line_says_what_it_watches_and_what_a_chart_that_cannot_run_it_runs_on():
    """On the 30m chart it was switched on from: the POC, its session and the next switch. On a chart with other TPO
    settings or bars that can run it (1h): switch it off and on there. On one that can't (1D, tick, range, seconds, over 24
    hours): never that, but which bars it runs on."""
    out = _run()
    base = "Alert on: watching the prior POC 6934.00 (Dec 11 session, 0830-1500 CT), 30-minute bars. Next: after 15:00 CT Dec 14."
    assert out["30m"] == base
    here = " It runs on another chart's bars or TPO settings: switch it off and on here for this chart's."
    assert out["other"] == base + here and out["hour"] == base + here
    for spec in ("1D", "2000t", "16r", "30s", "48h", "2000m"):
        assert out[spec] == base + " It runs on the 30-minute bars of the chart it was switched on from.", spec
        assert "switch it off and on" not in out[spec]
    assert out["none"] == "Alert on, no prior POC yet: no completed session in the stored 1-minute bars yet."


@needs_node
def test_after_a_roll_the_panel_says_paused_and_when_the_next_session_comes():
    out = _run()
    assert out["paused"] == ("Alert on, paused after the contract roll: the prior session's POC is the old contract's price. "
                             "It watches the next session's POC, from 15:00 CT Dec 14.")
    assert out["paused1D"].startswith("Alert on, paused after the contract roll") and \
        out["paused1D"].endswith("It runs on the 30-minute bars of the chart it was switched on from.")


@needs_node
def test_switching_on_needs_a_minute_or_hour_chart_up_to_24_hours():
    """A plain message for a chart over 24 hours (before: the server's 422 as raw JSON in a toast), and for one that is
    no minute or hour chart; off from any chart."""
    out = _run()
    b = out["bodies"]
    assert b["30m"] == {"on": True, "minutes": 30, "rth": False, "set": SET}
    assert b["24h"]["minutes"] == 1440 and b["1440m"]["minutes"] == 1440
    assert b["48h"] == "The TPO alert runs on minute and hour charts up to 24 hours (this one is 48h)"
    assert b["2000m"] == "The TPO alert runs on minute and hour charts up to 24 hours (this one is 2000m)"
    for spec in ("1D", "2000t", "30s"):
        assert b[spec] == "The TPO alert needs a minute or hour chart", spec
    assert out["off"] == {"on": False}
    assert out["notInst"] == "The TPO alert is each instrument's and AAPL is not one"


@needs_node
def test_the_hello_draws_the_box_as_the_server_has_it():
    """A reconnect's hello brings each symbol's alert: the box and line are drawn from it at once (before: only when
    the TPO Profile was asked for again)."""
    out = run_app_js(app_js("function onMessage("), """
const calls = [], noop = () => {};
for (const f of ['versionCheck', 'updateNote', 'tabSync', 'buildHeader', 'renderAlerts', 'renderEvents', 'onSymbolChanged',
  'loadAmtServer', 'loadGapAlerts', 'moveSharedOut', 'loadInd', 'calLoad', 'tplLoad', 'shareLoad', 'setupCheck', 'cellPost', 'notifyStatus',
  'pushHello', 'subscribe']) ctx[f] = noop;
Object.assign(ctx, { S: { st: {}, quotes: {}, spec: '5m', tpoAlerts: { ES: { on: false } } }, watch: { setDoc: noop }, chartSym: (s) => s,
  SPEC_RE: /^\\d+[mh]$/, drawings: { state: {} }, calOpen: () => false, journalOpen: () => false, TK_MULTI: false, tapeWant: '',
  workspaces: { start: noop, recheck: noop }, renderTpoInfo: () => calls.push(ctx.S.tpoAlerts.ES?.on ?? null) });
vm.runInContext(/*APP*/ + ';this.onMessage = onMessage;', ctx);
ctx.onMessage({ type: 'hello', instruments: { ES: {} }, quotes: [], watchlists: {}, levels: {}, alerts: [], events: [],
  tpo_alerts: { ES: { on: true, poc: 6934 } } });
ctx.onMessage({ type: 'hello', instruments: { ES: {} }, quotes: [], watchlists: {}, levels: {}, alerts: [], events: [] });
out([calls, ctx.S.tpoAlerts]);""")
    assert out == [[True, None], {}]   # drawn at each hello; an older server's (none in it): none on
