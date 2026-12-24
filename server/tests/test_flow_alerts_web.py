"""Order flow alerts in the page (web/flowalerts.js), in node: the Create alert dialog and the Alerts tab as web/index.html
and web/app.js have them, on the small DOM of flow_dom.js. What each condition sends is what the server stores and what an
untouched edit still says; the starting sizes and deltas and how often they come; the words; where the tags go; that no tag
is lost; and that the page works without the file and with one whose every function throws. In Chrome, on a server:
test_flow_alerts_page.py."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from chartsrv.config import Instrument
from chartsrv.flow_alerts import clean
from ind_harness import part
from test_hunt_web_chart import app_lines, app_part

ROOT = Path(__file__).resolve().parents[2]
WEB = {f: (ROOT / "web" / f).read_text() for f in ("index.html", "ta.js", "studies.js", "drawings.js", "flowalerts.js")}
RIG = str(Path(__file__).with_name("flow_dom.js"))
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
RTH = ("08:30", "15:00")
ES = Instrument("ES", "E-mini S&P 500", 0.25, 50, rth=RTH)
NONE = Instrument("XX", "no regular hours", 0.25, 50)

# app.js's alert code whole, from its words to the end of its dialog, and what it and flowalerts.js use of the rest
PARTS = ["UNIT_ORDER", "SPEC_RE", "specLabel", "specKey", "bySpec", "specWords", "isTime", "specSeconds", "BIG_DEFAULT", "bigMins", "bigMin", "bigOn", "same", "barEnd", "daysSpec", "tradeBar"]
HAVE = r"""
const TZ_EXCHANGE = 'America/Chicago', hmIn = (timeZone) => new Intl.DateTimeFormat('en-US', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const ax = { short: 'CT', zone: TZ_EXCHANGE, hm: hmIn(TZ_EXCHANGE), full: { format: (ms) => new Date(ms).toISOString() }, input: { toInput: String, toMs: Number } }, zs = () => 'CT';
const ctWall = (t) => {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: TZ_EXCHANGE, year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric', hourCycle: 'h23' })
    .formatToParts(t).map((x) => [x.type, Number(x.value)]));
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
};
const fail = (e) => toast(e.message), closeCtx = () => {}, onMenuPress = () => {}, alertPrim = { update() {} }, symQuote = () => null, chartOwnIbkr = () => !!chartOwnIbkr.on;
const ixHere = () => false, ixFut = () => null, vwShown = () => [], orShown = () => [], ask = async () => null, setSymbol = () => {};
const inst = () => S.instruments[S.symbol] || { decimals: 2, tick_size: 0.01 }, openSt = () => {};
const rgbPrefix = (hex) => `rgba(${[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(', ')}, `;
const ppTop = () => 0, ppSize = () => ({ width: 800, height: 500 });
"""


# the Footprint panel's Settings… button, as app.js makes it
HTML = WEB["index.html"].replace("</body>", '<button type="button" id="fp-set">Settings…</button></body>')


def the_app() -> str:
    return "\n".join([WEB["studies.js"], WEB["ta.js"], part(WEB["drawings.js"], "drawingLinePrice"), *map(app_part, PARTS), HAVE,
                      app_lines("const OPS = {", "if (typeof flowInit")])


STATE = {"instruments": {"ES": {"symbol": "ES", "tick_size": 0.25, "decimals": 2, "rth": list(RTH), "calendar": "equity"},
                         "XX": {"symbol": "XX", "tick_size": 0.25, "decimals": 2, "rth": None, "calendar": "equity"}},
         "kind": "time", "levels": {"ES": {"lines": [["P", 6900.0]]}}}


def page(body: str, flow: str | None = WEB["flowalerts.js"], state: dict | None = None, globals: dict | None = None):
    """What `body` gives back (a value, or a promise of one), run beside a page `w` whose files are loaded."""
    js = """const { rig, El } = require(%s), D = %s;
const w = rig({ ...D, ...(D.flow === null ? { flow: null } : {}) }), { $ } = w;
const near = (a, b) => Math.abs(a - b) < 1e-9;
(async () => { const out = await (async () => {%s\n})(); console.log(JSON.stringify({ out: out === undefined ? null : out, errors: w.errors, toasts: w.toasts })); })()
  .catch((e) => { console.error(e.stack, w.errors); process.exit(1); });""" % (
        json.dumps(RIG), json.dumps({"html": HTML, "app": the_app(), "flow": flow, "state": {**STATE, **(state or {})}, "globals": globals or {}}), body)
    r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=False, timeout=120)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().split("\n")[-1])


def ok(body: str, **k):
    """`body`'s answer, from a page that had no error."""
    r = page(body, **k)
    assert r["errors"] == [], r["errors"]
    return r["out"]


# ---- 31: what a condition sends ------------------------------------------------------------------------------------------------

# a chart to make alerts on: regular-hours 5m bars, their deltas 100 to 4,000 (some of the night's, small)
BARS_JS = """
const DAY0 = Date.UTC(2026, 11, 14, 14, 30);   // Monday 08:30 CT
const bar = (t, d, v = 5000) => ({ t, o: 6900, h: 6901, l: 6899, c: 6900, v, d, seq: t / 1000 });
const day = Array.from({ length: 40 }, (_, i) => bar(DAY0 + i * 300e3, (i % 2 ? -1 : 1) * 100 * (i + 1)));
const night = Array.from({ length: 60 }, (_, i) => bar(DAY0 - (60 - i) * 300e3, 7));
w.S.bars = [...night, ...day, bar(DAY0 + 40 * 300e3, 99999)];
w.S.lastBar = w.S.bars.at(-1);
const dlg = w.get('dlg'), open = w.get('openAlertDialog'), body = w.get('dlgBody'), same = w.get('sameAlert');
const sizes = { symbol: 'ES', session: Date.UTC(2026, 11, 13, 23), more: false, trades: [[500, 1, 1], [400, -1, 1], [300, 0, 0], [150, 1, 1], [100, 1, 0]] };
w.answer = (m, path) => (path.startsWith('/api/flow/sizes') ? sizes : {});
"""

FORMS = [   # the condition, what is changed in its form
    ("big", []), ("big", [("type", "#al-fmin", "250"), ("press", "#al-fside", "sell")]),
    ("stack", []), ("stack", [("pick", "#al-frows", "4"), ("type", "#al-fratio", "400"), ("type", "#al-fdiff", "0"), ("type", "#al-fstack", "2"),
                              ("check", "#al-fempty", True), ("press", "#al-fside", "buy"), ("pick", "#al-fspec", "1m")]),
    ("zone", []), ("zone", [("pick", "#al-fextend", "touch"), ("press", "#al-fside", "sell"), ("pick", "#al-fspec", "2000t"), ("type", "#al-rearm", "20")]),
    ("delta", []), ("delta", [("pick", "#al-fop", "down"), ("type", "#al-fn", "1,250"), ("press", "#al-fon", "bar")]),
    ("delta", [("press", "#al-funit", "pct")]), ("delta", [("press", "#al-funit", "pct"), ("type", "#al-fn", "55"), ("type", "#al-fvol", "0")]),
    ("cvd", []), ("cvd", [("pick", "#al-fdir", "below"), ("pick", "#al-favg", "ema"), ("type", "#al-flen", "9"), ("press", "#al-fon", "bar")]),
    ("cvd", [("pick", "#al-fag", "value"), ("type", "#al-fval", "-2,000")]),
    ("div", []), ("div", [("press", "#al-fnew", "low"), ("type", "#al-fback", "1")]),
    ("vol", []), ("vol", [("type", "#al-fmult", "1.55"), ("type", "#al-fdays", "20"), ("press", "#al-fon", "close")]),
]


def test_what_each_condition_sends_is_what_the_server_stores_and_an_untouched_edit_still_says():
    """Each type from the dialog, as it starts and changed, with each Hours and Near choice: the server takes it, stores it
    in the page's own order (it compares them as JSON), and the stored alert opened again and saved untouched is the same
    alert (a PATCH: it keeps its place)."""
    sent = ok(BARS_JS + """
const out = [];
for (const [type, does] of %s) {
  for (const hours of ['all', 'tell', 'rth']) for (const near of ['any', 'level', 'price']) {
    if ((type === 'big' && hours === 'rth') || (['zone', 'cvd'].includes(type) && near !== 'any')) continue;
    open({ src: `f:${type}` });
    await w.wait();
    w.pick('#al-fhrs', hours);
    if (near !== 'any') { w.pick('#al-fnear', near); if (near === 'price') w.type('#al-fpx', '6912.3'); w.type('#al-fticks', near === 'price' ? '0' : '6'); }
    for (const [how, id, v] of does) if (how === 'check') { $(id).checked = v; $(id).fire('change'); } else w[how](id, v);
    out.push([type, hours, near, body()]);
  }
}
return out;""" % json.dumps(FORMS))
    assert len(sent) == sum({"big": 6, "zone": 3, "cvd": 3}.get(t, 9) for t, _ in FORMS)
    stored = []
    for kind, hours, near, b in sent:
        assert b and b["kind"] == "flow" and b["symbol"] == "ES", (kind, hours, near, b)
        p = clean(b["flow"], ES, b.get("rearm_ticks", 8))
        own = {k: v for k, v in p.items() if k not in ("levels", "rearm_ticks")}
        assert json.dumps(own) == json.dumps(b["flow"]) or own == b["flow"] and list(own) == list(b["flow"]), (own, b["flow"])
        assert ("rth" in p, "tell" in p) == (hours == "rth", hours == "tell")
        assert p.get("near") == {"any": None, "level": {"levels": "all", "ticks": 6}, "price": {"price": 6912.25, "ticks": 0}}[near]
        assert b["repeat"] is True and b.get("every_min") == (5 if kind == "big" else None)
        stored.append({"id": len(stored) + 1, "symbol": "ES", "kind": "flow", "enabled": True, "repeat": True, "note": "", "last_fired": None,
                       "params": {**p, **({"every_min": 5} if kind == "big" else {})}})
    again = ok(BARS_JS + """
return %s.map((a) => { open({ alert: a }); const b = body(); return [b && same(a, b), b?.every_min || 0, b?.rearm_ticks || 0]; });""" % json.dumps(stored))
    for a, (still, every, rearm) in zip(stored, again, strict=True):
        assert still, a
        assert every == a["params"].get("every_min", 0) and rearm == a["params"].get("rearm_ticks", 0)


def test_an_edit_that_watches_something_else_is_another_alert():
    a = {"id": 1, "symbol": "ES", "kind": "flow", "enabled": True, "repeat": True, "note": "", "params": clean({"type": "zone", "spec": "5m"}, ES, 12)}
    out = ok(BARS_JS + """
const a = %s, out = {}, edit = (k, f) => { open({ alert: a }); f(); const b = body(); out[k] = [same(a, b), b.rearm_ticks, b.every_min ?? 0]; };
edit('how often', () => w.pick('#al-trig', '15'));
edit('re-arm', () => w.type('#al-rearm', '30'));
edit('side', () => w.press('#al-fside', 'buy'));
edit('bars', () => w.pick('#al-fspec', '1m'));
edit('hours', () => w.pick('#al-fhrs', 'tell'));
edit('another', () => { w.pick('#al-src', 'f:stack'); });
return out;""" % json.dumps(a))
    assert out == {"how often": [True, 12, 15], "re-arm": [True, 30, 0], "side": [False, 12, 0], "bars": [False, 12, 0], "hours": [False, 12, 0],
                   "another": [False, None, 0]}
    # an alert's own choice of level names (made through the API) is kept
    a["params"] = clean({"type": "big", "min": 100, "near": {"levels": ["P", "R1"], "ticks": 2}}, ES)
    out = ok(BARS_JS + """const a = %s; open({ alert: a }); await w.wait(); const b = body(); return [same(a, b), b.flow, $('#al-fnear').options[1].textContent, $('#al-fmin').value];""" % json.dumps(a))
    assert out == [True, {k: v for k, v in a["params"].items() if k != "levels"}, "P, R1", "100"]


def test_near_a_price_read_off_interactive_brokers_data_says_so():
    """As the price form does: the server keeps such an alert to the app and private Discord. Not one near a level, on another
    symbol than the chart's, or on another feed's chart. The mark on a stored one makes it no other alert."""
    a = {"id": 1, "symbol": "ES", "kind": "flow", "enabled": True, "repeat": True, "note": "",
         "params": {**clean({"type": "big", "min": 50, "near": {"price": 6912.25, "ticks": 4}}, ES), "ibkr": True, "every_min": 5}}
    out = ok(BARS_JS + """
const own = w.get('chartOwnIbkr'), ask = (near, sym) => { open({ src: 'f:stack', ...(sym ? { sym } : {}) }); w.pick('#al-fnear', near); if (near === 'price') w.type('#al-fpx', '6912.25'); return body().ibkr ?? null; };
const out = [ask('price')]; own.on = true;
out.push(ask('price'), ask('level'), ask('any'), ask('price', 'XX'));
open({ alert: %s }); const b = body(); out.push([same(%s, b), b.ibkr]);
return out;""" % (json.dumps(a), json.dumps(a)))
    assert out == [None, True, None, None, None, [True, True]]


# ---- 32: starting values --------------------------------------------------------------------------------------------------------

def test_the_size_a_big_trade_starts_at():
    """The size a number of trades nearest to 10 reached; of two as near, the larger; regular hours' when only they count."""
    out = ok("""
const start = w.get('flowBigStart'), count = w.get('flowBigCount');
const t = (...n) => n.map((s, i) => [s, i % 2 ? -1 : 1, i % 3 ? 1 : 0]);
const one = t(500, 400, 300, 250, 200, 200, 150, 150, 150, 100, 100, 100, 100, 100, 90), two = [[310, 1, 1], ...Array.from({ length: 40 }, () => [100, -1, 1])];
const tie = t(...Array(8).fill(50), ...Array(4).fill(40));   // 8 reach 50, 12 reach 40
return { one: [start(one), count(one, false, 150), count(one, false, 100)], two: [start(two), count(two, false, 310), count(two, false, 100)], tie: start(tie),
  none: [start([]), count([], false, 5)], few: start(t(30, 20, 20)), rth: [start(one, 'tell'), one.filter((x) => x[2]).length],
  side: [count(one, false, 150, 'buy'), count(one, false, 150, 'sell'), count(one, false, 150, 'any', 'tell'), count([[9, 0, 1]], false, 5, 'buy')],
  cut: [count(one, true, 90), count(one, true, 89), count(one, false, 89)] };""")
    assert out["one"] == [150, {"n": 9, "over": False}, {"n": 14, "over": False}]
    assert out["two"] == [310, {"n": 1, "over": False}, {"n": 41, "over": False}]
    assert out["tie"] == 50 and out["none"] == [None, {"n": 0, "over": False}] and out["few"] == 20
    assert out["rth"] == [90, 10]   # 10 of them in regular hours, the smallest 90
    assert [x["n"] for x in out["side"]] == [5, 4, 6, 0]
    assert out["cut"] == [{"n": 15, "over": False}, {"n": 15, "over": True}, {"n": 15, "over": False}]


SAID = """
const said = w.get('flowBigSaid'), now = Date.UTC(2026, 11, 15, 20);   // Tuesday 14:00 CT
const d = { session: Date.UTC(2026, 11, 13, 23), more: false, trades: Array.from({ length: 60 }, (_, i) => [200 - i, i % 2 ? -1 : 1, i < 50 ? 1 : 0]) };
"""


def test_how_often_that_size_came_in_words():
    out = ok(SAID + """
return [said(d, 191, 'any', 'all', false, now), said(d, 191, 'buy', 'all', true, now), said(d, 191, 'any', 'tell', false, now), said(d, 500, 'any', 'all', false, now),
  said(d, 141, 'any', 'all', false, now), said({ ...d, more: true }, 100, 'any', 'all', false, now), said(d, 191, 'any', 'all', false, now + 6 * 86400e3),
  said(d, 191, 'any', 'tell', true, now + 6 * 86400e3), said({ session: null, trades: [] }, 100, 'any', 'all', false, now), said(null, 100, 'any', 'all', false, now), said(d, NaN, 'any', 'all', false, now)];""")
    assert out[:4] == [{"text": "10 that size in Monday's session.", "loud": False}, {"text": "5 that size in Monday's session, at any price.", "loud": False},
                       {"text": "10 that size in Monday's regular hours.", "loud": False}, {"text": "None that size in Monday's session.", "loud": False}]
    assert out[4] == {"text": "60 that size in Monday's session: a lot of messages.", "loud": True}
    assert out[5] == {"text": "Over 60 that size in Monday's session: a lot of messages.", "loud": True}
    assert out[6]["text"] == "10 that size on Dec 14." and out[7]["text"] == "10 that size in regular hours on Dec 14, at any price."
    assert out[8]["text"] == out[9]["text"] == "No full session stored yet to count from." and out[10] == {"text": "", "loud": False}


def test_the_size_box_while_it_counts_and_with_nothing_to_count():
    """counting…, the box empty; then the start; a typed number is never overwritten, nor an edited alert's; Hours moves the
    start until one is typed; nothing stored, or no answer: 4 times the bubbles' own size and why."""
    out = ok(BARS_JS + """
let let_ = null;
const wait = () => new Promise((r) => { let_ = r; });
const now = () => [$('#al-fmin').value, $('#al-fcount').textContent];
const out = {};
let hold = wait();
w.answer = () => hold;
open({ src: 'f:big' });
out.busy = now();
let_(sizes); await w.wait();
out.start = now();
w.pick('#al-fhrs', 'tell'); out.regular = now();
w.type('#al-fmin', '333'); w.pick('#al-fhrs', 'all'); out.typed = now();
out.asked = w.calls.filter((c) => c.path.startsWith('/api/flow/sizes')).length;
// typed while it counts, on another symbol
hold = wait();
open({ sym: 'NQ' }); w.S.instruments.NQ = { ...w.S.instruments.ES, symbol: 'NQ' };
open({ sym: 'NQ', src: 'f:big' }); w.type('#al-fmin', '77'); let_({ ...sizes, session: null, trades: [] }); await w.wait();
out.late = now();
open({ sym: 'NQ', src: 'f:big' }); out.none = now();
w.S.instruments.CL = { ...w.S.instruments.ES, symbol: 'CL' };
w.answer = () => new Error('no');
open({ sym: 'CL', src: 'f:big' }); await w.wait(); out.failed = now();
w.local.set('bigMin', '{"CL":35}');
open({ sym: 'CL', src: 'f:big' }); out.own = now();
return out;""")
    assert out["busy"] == ["", "counting…"]
    assert out["start"][0] == "100" and out["start"][1].startswith("5 that size ")
    assert out["regular"][0] == "150" and "regular hours" in out["regular"][1]
    assert out["typed"][0] == "333" and out["typed"][1].startswith("2 that size") and out["asked"] == 1
    nothing = "No full session stored yet to count from."
    assert out["late"] == ["77", nothing] and out["none"] == ["40", nothing] and out["failed"] == ["80", nothing] and out["own"] == ["140", nothing]


def test_the_delta_a_bar_starts_at():
    """What 1 regular-hours bar in 10 reached, up to 2 digits; any hour's when under 30 of the day's have a split; bars with none
    are left out; too few: none is guessed."""
    out = ok("""
const p90 = w.get('flowP90'), rth = ['08:30', '15:00'], T0 = Date.UTC(2026, 11, 14, 14, 30), M = 60e3;
const reg = (n, f) => Array.from({ length: n }, (_, i) => ({ t: T0 + i * M, v: 9999, d: f(i) })), night = (n, d) => Array.from({ length: n }, (_, i) => ({ t: T0 - (i + 1) * M, v: 99, d }));
return { day: p90([...night(400, 9), ...reg(30, (i) => (i % 2 ? -1 : 1) * (i + 1) * 10)], rth), few: p90([...night(400, 9), ...reg(29, () => 5000)], rth),
  up: p90(reg(40, () => 1234), rth), small: p90(reg(40, () => 7), rth), two: p90(reg(40, () => -41), rth), none: p90(reg(29, () => 5), rth), split: p90([...reg(29, () => 5), ...reg(200, () => 0)], rth),
  last: p90([...reg(100, () => 90000), ...reg(500, () => 100)], null), noRth: p90([...night(20, 9), ...reg(20, () => 9)], null) };""")
    assert out == {"day": 270, "few": 9, "up": 1300, "small": 7, "two": 41, "none": None, "split": None, "last": 100, "noRth": 9}


def test_how_often_a_delta_comes_in_words():
    out = ok("""
const count = w.get('flowCount'), rth = ['08:30', '15:00'], T0 = Date.UTC(2026, 11, 14, 14, 30);
const reg = (n, k, d = 1300, v = 2600) => Array.from({ length: n }, (_, i) => ({ t: T0 + i, v, d: i < k ? d : 10 })), night = (n, k) => Array.from({ length: n }, (_, i) => ({ t: T0 - 1 - i, v: 100, d: i < k ? -1300 : 1 }));
const p = { unit: 'contracts', n: 1300, op: 'either', min_vol: 0, hours: 'all', near: false }, both = [...reg(500, 52), ...night(1100, 5)];
return [count(both, p, rth, 300), count(both, { ...p, op: 'up' }, rth, 300), count(both, { ...p, op: 'down' }, rth, 300), count(both, { ...p, hours: 'tell' }, rth, 300), count(both, { ...p, hours: 'rth', near: true }, rth, 300),
  count(reg(500, 1), { ...p }, rth, 300), count(reg(500, 50), p, rth, 0), count(reg(29, 5), p, rth, 300), count(reg(100, 0), p, rth, 0), count(reg(1000, 1), p, null, 3600),
  count(reg(100, 10), { ...p, unit: 'pct', n: 50 }, rth, 300), count(reg(100, 10), { ...p, unit: 'pct', n: 51 }, rth, 300), count(reg(100, 10), { ...p, unit: 'pct', n: 50, min_vol: 2601 }, rth, 300)];""")
    assert out[0] == "About 8 a day in regular hours, 1 outside them, on this chart's bars."
    assert out[1] == "About 8 a day in regular hours, none outside them, on this chart's bars."
    assert out[2] == "None in regular hours, 1 outside them, on this chart's bars."
    assert out[3] == "About 8 a day in regular hours, on this chart's bars." and out[4] == "About 8 a day in regular hours, at any price, on this chart's bars."
    assert out[5] == "Less than 1 a day in regular hours, on this chart's bars." and out[6] == "About 1 bar in 10 in regular hours, on this chart's bars."
    assert out[7] == "" and out[8] == "No bar in regular hours reached it, on this chart's bars." and out[9] == "Less than 1 a day, on this chart's bars."
    assert [o.split(" in ")[0] for o in out[10:]] == ["About 8 a day", "None", "None"]


def test_what_a_new_one_starts_as():
    """The chart's own bars and hours, its footprint's rules, the trigger; a chart it does not run on: 5 minutes, and why. The
    delta's start only for the chart's own bars, else empty: none is guessed, and Create says what is missing."""
    out = ok(BARS_JS + """
const out = {}, f = () => body()?.flow, note = () => $('#al-fnote').textContent, at = (spec, kind = 'time') => { w.S.spec = spec; w.S.kind = kind; };
w.S.fpSet = { rows: 'auto', ratio: 400, minDiff: 20, empty: true, stack: 0, extend: 'touch' };
at('3m'); open({ src: 'f:zone' }); out.zone = f(); out.note = note();
w.S.fpSet = { rows: '4', ratio: 300, minDiff: 10, empty: false, stack: 4, extend: 'off' };
w.S.rth = true; open({ src: 'f:zone' }); out.rth = f(); open({ src: 'f:big' }); await w.wait(); out.big = [f(), body().every_min, $('#al-fhrs').options.map((o) => o.textContent)];
w.S.rth = false;
at('1D'); open({ src: 'f:stack' }); out.day = [f().spec, note(), $('#al-fhrs').options.map((o) => o.textContent)];
open({ src: 'f:delta' }); out.guess = [$('#al-fn').value, body(), $('#al-fcount').textContent];
at('500t', 'tick'); open({ src: 'f:vol' }); out.vol = [f(), note()]; open({ src: 'f:delta' }); out.ticks = [f().spec, note(), $('#al-fcount').textContent];
at('5m'); open({ src: 'f:delta' }); out.delta = [f(), $('#al-fcount').textContent]; w.pick('#al-fspec', '15m'); out.other = [$('#al-fn').value, $('#al-fcount').textContent];
w.pick('#al-fspec', '5m'); w.press('#al-funit', 'pct'); out.pct = f();
w.S.lastBar = { c: 6901.25 }; open({ src: 'f:div' }); w.pick('#al-fnear', 'price'); out.price = f();
open({ sym: 'XX', src: 'f:div' }); out.noRth = [$('#al-fhrs-row').hidden, f(), $('#al-fcount').hidden];
open({ sym: 'SPX', src: 'f:big' }); out.index = [$('#al-src').value, $('#al-src').options.filter((o) => o.value.startsWith('f:')).every((o) => o.hidden && o.disabled)];
return out;""")
    rules = {"rows": 1, "ratio": 400, "min_diff": 20, "empty": True, "stack": 3}
    assert out["zone"] == {"type": "zone", "spec": "3m", "side": "any", **rules, "extend": "touch"} and out["note"] == ""
    assert out["rth"] == {"type": "zone", "spec": "3m", "side": "any", "rows": 4, "ratio": 300, "min_diff": 10, "empty": False, "stack": 4, "extend": "through", "rth": True}
    assert out["big"] == [{"type": "big", "min": 150, "side": "any", "tell": "rth"}, 5, ["All hours", "Regular 08:30-15:00"]]
    assert out["day"][0] == "5m" and out["day"][2] == ["All hours", "Tell me 08:30-15:00 only", "08:30-15:00 bars (RTH chart)"]
    assert out["day"][1] == ("This chart has 1-day bars. Order flow alerts run on bars of 5 seconds to 4 hours and on tick, volume, range and Renko bars, so this one "
                             "watches 5-minute bars, not the chart's.")
    assert out["guess"] == ["", None, ""]
    assert out["vol"][0] == {"type": "vol", "spec": "5m", "mult": 2, "days": 10, "on": "bar"} and "Volume for the time of day runs on bars of 1 minute to 4 hours, so" in out["vol"][1]
    assert out["ticks"][0] == "500t" and out["ticks"][1] == "" and out["ticks"][2].startswith("About 1 bar in ")
    assert out["delta"][0] == {"type": "delta", "spec": "5m", "unit": "contracts", "op": "either", "n": 3600, "min_vol": 0, "on": "close"}
    assert out["delta"][1] == "About 10 a day in regular hours, none outside them, on this chart's bars." and out["other"] == ["", ""]
    assert out["pct"] == {"type": "delta", "spec": "5m", "unit": "pct", "op": "either", "n": 30, "min_vol": 100, "on": "close"}
    assert out["price"]["near"] == {"price": 6901.25, "ticks": 4}
    assert out["noRth"] == [True, {"type": "div", "spec": "5m", "side": "any", "back": 3}, True]
    assert out["index"] == ["price", True]


def test_the_five_minutes_of_a_big_trade_are_no_wait_picked():
    """A big trade starts at Once every 5 min; another condition picked then goes back to Every time, a price to Only once;
    a Trigger picked stays."""
    out = ok(BARS_JS + """
const now = () => [$('#al-trig').value, dlg.every, $('#al-trig-hint').textContent], out = [];
open(); out.push(now());
w.pick('#al-src', 'f:big'); out.push(now()); w.pick('#al-src', 'f:stack'); out.push(now()); w.pick('#al-src', 'f:big'); out.push(now()); w.pick('#al-src', 'price'); out.push(now());
w.pick('#al-src', 'f:big'); w.pick('#al-trig', '15'); w.pick('#al-src', 'f:delta'); out.push(now()); w.pick('#al-src', 'f:big'); out.push(now());
w.pick('#al-trig', '5'); w.pick('#al-src', 'f:delta'); out.push(now());
return out.map((x) => x.slice(0, 2));""")
    assert out == [["once", 0], ["5", 5], ["repeat", 0], ["5", 5], ["once", 0], ["15", 15], ["15", 15], ["5", 5]]


# ---- 33: the words ----------------------------------------------------------------------------------------------------------------

def test_what_the_list_says():
    p = lambda **k: clean(k, ES, 8)   # noqa: E731
    lv, stack = {"levels": "all", "ticks": 4}, {"spec": "5m", "rows": 1}
    cases = [
        (p(type="big", min=1400), "big trades of 1,400+"), (p(type="big", min=140, side="buy", tell="rth"), "big buys of 140+, 08:30–15:00 only"),
        (p(type="big", min=140, side="sell", near=lv), "big sells of 140+ within 4 ticks of a daily level"),
        (p(type="stack", **stack), "stacked imbalance (3 rows, 300%) on 5m"), (p(type="stack", **stack, side="buy", rth=True), "stacked buys (3 rows, 300%) on 5m RTH"),
        (p(type="stack", **stack, side="sell", near={"price": 6912.25, "ticks": 1}), "stacked sells (3 rows, 300%) on 5m within 1 tick of 6912.25"),
        (p(type="zone", **stack), "back in a stacked zone (3 rows, 300%) on 5m"), (p(type="zone", **stack, side="buy"), "back in a stacked buy zone (3 rows, 300%) on 5m"),
        (p(type="delta", spec="5m", n=1300), "delta 1,300 or more either way on 5m bar close"), (p(type="delta", spec="5m", n=1300, op="up", on="bar"), "buying 1,300 or more on 5m"),
        (p(type="delta", spec="2000t", unit="pct", n=30, op="down"), "selling 30% or more on 2000t bar close"),
        (p(type="cvd", spec="5m"), "cumulative delta Crossing SMA(20) on 5m bar close"), (p(type="cvd", spec="5m", direction="above", against={"value": 2000}, on="bar"), "cumulative delta Crossing up 2,000 on 5m"),
        (p(type="cvd", spec="5m", direction="lt", against={"value": -2000}), "cumulative delta Less than -2,000 on 5m bar close"),
        (p(type="div", spec="5m"), "divergence at a new session high or low on 5m"), (p(type="div", spec="5m", side="low", near={"levels": ["P", "R1"], "ticks": 0}), "divergence at a new session low on 5m at P, R1"),
        (p(type="vol", spec="5m", mult=2), "volume 2x the usual or more on 5m bar close"), (p(type="vol", spec="5m", mult=2.5, on="bar"), "volume 2.5x the usual or more on 5m"),
    ]
    out = ok("return %s.map((params) => w.get('describe')({ symbol: 'ES', kind: 'flow', repeat: true, note: '', params }));" % json.dumps([c[0] for c in cases]))
    for (params, want), (cond, details) in zip(cases, out, strict=True):
        assert cond == f"ES {want}"
        assert details.split(" · ")[0] == ("Every time" if params["type"] in ("big", "zone") else "Once a bar")
        assert ("re-arms 8 ticks away" in details) == (params["type"] == "zone")
    more = ok("""const d = w.get('describe'), a = (params, repeat = true) => d({ symbol: 'ES', kind: 'flow', repeat, note: 'look', params })[1];
return [a({ type: 'zone', extend: 'touch', rows: 1, stack: 3, ratio: 300, spec: '5m', rearm_ticks: 8 }), a({ type: 'delta', spec: '5m', n: 1, every_min: 5 }), a({ type: 'big', min: 1, every_min: 5 }), a({ type: 'big', min: 1 }, false)];""")
    assert more == ["Every time · open-ended · look", "Once a bar, at most once every 5 min · open-ended · look", "Once every 5 min · open-ended · look", "Only once · open-ended · look"]


def test_what_the_trigger_and_the_other_hints_say():
    out = ok(BARS_JS + """
const hint = (type, trig, extend) => { open({ src: `f:${type}` }); if (extend) w.pick('#al-fextend', extend); w.pick('#al-trig', trig); return $('#al-trig-hint').textContent; };
const out = { once: hint('big', 'once'), big: hint('big', 'repeat'), big5: hint('big', '5'), stack: hint('stack', 'repeat'), div: hint('div', '60'), delta: hint('delta', 'repeat'), vol: hint('vol', '15'),
  zone: hint('zone', 'repeat'), zone5: hint('zone', '5'), touch: hint('zone', 'repeat', 'touch') };
open({ src: 'f:zone' }); out.rearm = [$('#al-rearm-row').hidden, (w.pick('#al-fextend', 'touch'), $('#al-rearm-row').hidden), $('#al-tol-row').hidden];
w.pick('#al-fextend', 'through'); w.type('#al-rearm', '1'); out.one = $('#al-trig-hint').textContent; w.type('#al-rearm', ''); w.type('#al-rearm', '0'); out.zero = [$('#al-trig-hint').textContent, body()];
const quick = (type, spec, trig = 'repeat', extend) => { open({ src: `f:${type}` }); w.pick('#al-trig', trig); if (extend) w.pick('#al-fextend', extend); w.pick('#al-fspec', spec); return $('#al-trig-hint').textContent; };
out.quick = [quick('stack', '500t'), quick('delta', '30s'), quick('zone', '8r'), quick('zone', '5000v', 'repeat', 'touch'), quick('delta', '30s', '5'), quick('delta', '1m')];
// hours, for a chart of all hours and one of regular hours
const hrs = (type, v, copy) => { open({ src: `f:${type}`, ind: copy }); w.pick('#al-fhrs', v); return $('#al-fhrs-hint').textContent; };
out.hours = [hrs('cvd', 'all'), hrs('cvd', 'tell'), hrs('cvd', 'rth'), hrs('div', 'all'), hrs('div', 'rth'), hrs('zone', 'all'), hrs('zone', 'rth'), hrs('delta', 'rth'), hrs('cvd', 'all', { type: 'cvd', reset: 'none' })];
w.S.rth = true; out.onRth = [hrs('cvd', 'all'), hrs('cvd', 'rth'), hrs('zone', 'tell'), hrs('div', 'tell')]; w.S.rth = false;
out.type = ['stack', 'zone', 'cvd', 'div', 'vol', 'big', 'delta'].map((t) => { open({ src: `f:${t}` }); return $('#al-fhint').textContent; });
w.press('#al-fnew', 'low'); open({ src: 'f:div' }); w.press('#al-fnew', 'low'); out.low = $('#al-fhint').textContent;
// near
const nr = (type, v, t = '4', sym) => { open({ src: `f:${type}`, sym }); w.pick('#al-fnear', v); w.type('#al-fticks', t); return $('#al-fnear-hint').textContent; };
out.near = [nr('big', 'level'), nr('stack', 'level'), nr('stack', 'price', '1'), nr('big', 'price', '0'), nr('div', 'level', '4', 'XX'), nr('div', 'any')];
// the footprint's rules against the chart's
open({ src: 'f:stack' }); out.fp = [$('#al-ffp-t').textContent, $('#al-fuse').hidden]; w.S.fpSet = { ...w.S.fpSet, ratio: 400, stack: 4 }; w.type('#al-fdiff', '10');
out.fp.push($('#al-ffp-t').textContent, $('#al-fuse').hidden); w.press('#al-fuse'); out.fp.push($('#al-ffp-t').textContent, body().flow.ratio, body().flow.stack);
open({ src: 'f:stack', sym: 'XX' }); out.fp.push($('#al-ffp').hidden);
return out;""")
    assert out["once"] == "Fires once, then stops."
    assert out["big"] == "Fires on every trade that size. More within 3 seconds come as one message that counts them."
    assert out["big5"] == "Fires on a trade that size, at most once every 5 minutes." and out["stack"] == "Fires on each bar it happens on."
    assert out["div"] == "Fires on a bar it happens on, at most once an hour."
    assert out["delta"] == "Fires each bar the condition is met: on its close, or on the first trade that meets it (Intrabar)." and out["vol"].endswith("(Intrabar); at most once every 15 minutes.")
    assert out["zone"] == "Fires each time price comes back into a zone, again once it has been 8 ticks away."
    assert out["zone5"] == ("Each zone fires when price comes back into it, then waits: at most once every 5 minutes, and not before price has been 8 ticks away. "
                            "The other zones fire meanwhile.")
    assert out["touch"] == "Each zone fires once, on the first touch, and is over."
    assert out["rearm"] == [False, True, True] and "1 tick away" in out["one"] and out["zero"][1] is None and "whole number of ticks" in out["zero"][0]
    short = "at most once a minute on bars this short."
    assert out["quick"] == [f"Fires on a bar it happens on, {short}",
                            f"Fires each bar the condition is met: on its close, or on the first trade that meets it (Intrabar); {short}",
                            f"Fires each time price comes back into a zone, again once it has been 8 ticks away; {short}",
                            f"Each zone fires once, on the first touch, and is over; {short}",
                            "Fires each bar the condition is met: on its close, or on the first trade that meets it (Intrabar); at most once every 5 minutes.", out["delta"]]
    yours = " Your chart's starts at 17:00."
    assert out["hours"] == ["Starts at 0 at 17:00 each session.", "Starts at 0 at 17:00 each session.", "Starts at 0 at 08:30 each day." + yours, "High, low and delta from 17:00.",
                            "High, low and delta from 08:30." + yours, "", "Zones of 08:30-15:00 bars only." + yours, "",
                            "Starts at 0 at 17:00 each session. This chart's copy never restarts; the alert starts at 0 each session."]
    assert out["onRth"] == ["Starts at 0 at 17:00 each session. Your chart's starts at 08:30.", "Starts at 0 at 08:30 each day.", "Your chart's starts at 08:30.",
                            "High, low and delta from 17:00. Your chart's starts at 08:30."]
    assert out["type"] == ["Checked as each bar closes.", "Zones of this session and the one before.", "The average needs 20 bars of the session first.",
                           "Price makes a new session high and cumulative delta does not (or a new low).", "For the same bar of the day, as the Rel. volume indicator.",
                           "Fills in the same millisecond on the same side are one trade, as the chart's bubbles.", ""]
    assert out["low"] == "Price makes a new session low and cumulative delta does not."
    assert out["near"] == ["The trade's price is within 4 ticks of it.", "The bar trades within 4 ticks of it.", "The bar trades within 1 tick of that price.", "The trade's price is at that price.",
                           "No daily levels for XX now: it stays silent until there are.", ""]
    assert out["fp"] == ["As this chart's footprint.", True, "This chart's footprint has 400%, 4 in a row. ", False, "As this chart's footprint.", 400, 4, True]


def test_what_is_missing_is_said():
    """Nothing goes to the server with a field missing or wrong: a toast in plain words says which."""
    r = page(BARS_JS + """
const no = (type, ...does) => { open({ src: `f:${type}` }); for (const [id, v, how = 'type'] of does) w[how](id, v); w.toasts.length = 0; return [body(), w.toasts[0]]; };
await (open({ src: 'f:big' }), w.wait());
return [no('big', ['#al-fmin', '']), no('big', ['#al-fmin', '0']), no('big', ['#al-fmin', '12.5']), no('stack', ['#al-fratio', '100']), no('stack', ['#al-fdiff', '']), no('zone', ['#al-fstack', '1']),
  no('delta', ['#al-fn', '']), no('delta', ['pct', '', 'pct']), no('cvd', ['#al-fag', 'value', 'pick']), no('cvd', ['#al-fag', 'value', 'pick'], ['#al-fval', 'x']), no('cvd', ['#al-flen', '1']), no('div', ['#al-fback', '0']),
  no('vol', ['#al-fmult', '1']), no('vol', ['#al-fdays', '2']), no('big', ['#al-fnear', 'price', 'pick'], ['#al-fpx', '']), no('big', ['#al-fnear', 'level', 'pick'], ['#al-fticks', '201']),
  no('stack', ['#al-trig', 'custom', 'pick'])];
""".replace("no('delta', ['pct', '', 'pct'])", "(() => { open({ src: 'f:delta' }); w.press('#al-funit', 'pct'); w.type('#al-fn', '101'); w.toasts.length = 0; return [body(), w.toasts[0]]; })()"))
    assert r["errors"] == []
    out = r["out"]
    assert all(b is None and t for b, t in out), out
    said = [t for _, t in out]
    assert said[0] == "Type the size to alert at" and said[1] == said[2] == "At least: a whole number from 1 to 100,000" and said[3] == "Imbalance %: a whole number from 101 to 2,000"
    assert said[4].startswith("Difference:") and said[5].startswith("Rows in a row:") and said[6] == "Type the delta to alert at" and said[7] == "Delta %: a whole number from 1 to 100"
    assert said[8] == "Type the value of cumulative delta" and said[9].startswith("Value:") and said[10].startswith("The average's bars:") and said[11].startswith("Bars back:")
    assert said[12] == "Times the usual: a number from 1.1 to 50" and said[13].startswith("Days:") and said[14] == "Type the price to be near" and said[15].startswith("Within, in ticks:")
    assert said[16].startswith("Type the minutes between alerts")


# ---- "Try it on recent trades" ---------------------------------------------------------------------------------------------------------

def test_what_try_it_says():
    out = ok("""
const say = w.get('flowTriedText'), ct = (d, h, m) => Date.UTC(2026, 11, d, h + 6, m);
const d = { from: ct(13, 17, 0), session: ct(14, 17, 0), n: 13, today: 3, sent: 11, cut: false, last: ct(15, 10, 12), hits: [] };
return [say(d, 'big'), say({ ...d, n: 1, today: 0, sent: 1, last: ct(14, 9, 5) }, 'stack'), say({ ...d, n: 0, sent: 0, last: null }, 'zone'), say({ ...d, n: 20000, cut: true, sent: 280 }, 'big'), say({ ...d, n: 2 }, 'zone')];""")
    assert out == ["Since Sun 17:00 CT: 13 trades, 3 today. With this trigger: 11 alerts. Last 10:12.",
                   "Since Sun 17:00 CT: 1 bar, none today. With this trigger: 1 alert. Last Mon 09:05.", "Not once since Sun 17:00 CT.",
                   "Since Sun 17:00 CT: 20,000 or more trades, 3 today. With this trigger: 280 alerts. Last 10:12.",
                   "Since Sun 17:00 CT: 2 returns, 3 today. With this trigger: 11 alerts. Last 10:12."]


def test_try_it_asks_the_server_and_marks_the_chart():
    """The form as Create would send it, with its trigger; Checking…, the button off meanwhile; the line; the pill with its count
    on the chart's symbol, gone with ✕ and on another symbol; an error in the same line; a changed field clears the line, and an
    answer to the form as it was before is not said."""
    out = ok(BARS_JS + """
const out = {}, FLOW = w.get('FLOW'), tick = w.ticks.find(([, ms]) => ms === 1000)[0], line = () => [$('#al-ftried').textContent, $('#al-ftry').disabled, $('#al-ftry').textContent];
let give; const wait = () => new Promise((r) => { give = r; }); let hold = wait();
const hit = { alert_id: null, type: 'big', at: DAY0 + 1000, side: 1, price: 6900, closed: 0, text: 'x' };
const d = { symbol: 'ES', from: DAY0, session: DAY0, n: 13, today: 3, sent: 11, cut: false, last: DAY0, hits: [hit] };
w.answer = (m, path) => (path.startsWith('/api/flow/sizes') ? sizes : path === '/api/flow/check' ? hold : {});
open({ src: 'f:big' }); await w.wait();
w.press('#al-ftry'); out.busy = line(); out.sent = w.calls.filter((c) => c.path === '/api/flow/check').map((c) => c.body);
give(d); await w.wait(); out.said = line(); const pill = $('#flow-pill'); out.pill = [pill.hidden, pill.children[0].textContent, FLOW.tried.hits.length];
w.type('#al-fmin', '120'); out.changed = line(); out.stay = pill.hidden;
hold = wait(); w.press('#al-ftry'); w.type('#al-fmin', '130'); give(d); await w.wait(); out.old = line();
hold = Promise.resolve(new Error('Another check is running: try again in a moment')); w.answer = (m, path) => new Error('Another check is running: try again in a moment');
w.press('#al-ftry'); await w.wait(); out.error = line();
pill.children[1].onclick(); out.off = [pill.hidden, FLOW.tried];
w.answer = () => d; w.press('#al-ftry'); await w.wait(); out.again = pill.hidden; w.S.symbol = 'XX'; tick(); out.moved = [pill.hidden, FLOW.tried];
w.answer = () => ({ ...d, n: 0, hits: [], sent: 0, last: null }); w.press('#al-ftry'); await w.wait(); out.none = [line()[0], pill.hidden];
return out;""")
    assert out["busy"] == ["", True, "Checking…"]
    assert out["sent"] == [{"symbol": "ES", "flow": {"type": "big", "min": 100, "side": "any"}, "repeat": True, "every_min": 5}]
    assert out["said"][0].endswith("13 trades, 3 today. With this trigger: 11 alerts. Last 08:30.") and out["said"][1:] == [False, "Try it on recent trades"]
    assert out["pill"] == [False, "ES big trades: 13 would have fired (newest 1 marked)", 1]
    assert out["changed"] == ["", False, "Try it on recent trades"] and out["stay"] is False and out["old"] == ["", False, "Try it on recent trades"]
    assert out["error"] == ["Another check is running: try again in a moment", False, "Try it on recent trades"]
    assert out["off"] == [True, None] and out["again"] is False and out["moved"] == [True, None]
    assert out["none"][0].startswith("Not once since") and out["none"][1] is True


def test_try_it_in_a_layout_marks_the_chart_last_clicked():
    """The page around a layout's charts has none of its own: its marks go to the chart last clicked. A chart on another symbol
    than the alert's has none, and the line says so."""
    more = """
const hit = { alert_id: null, type: 'big', at: DAY0 + 1000, side: 1, price: 6900, closed: 0, text: 'x' }, d = { symbol: 'ES', from: DAY0, session: DAY0, n: 13, today: 3, sent: 11, cut: false, last: DAY0, hits: [hit] };
w.answer = (m, path) => (path.startsWith('/api/flow/sizes') ? sizes : path === '/api/flow/check' ? d : {});
const tryIt = async () => { open({ src: 'f:big', sym: 'ES' }); await w.wait(); w.press('#al-ftry'); await w.wait(); return $('#al-ftried').textContent.split(' alerts. ')[1]; };"""
    out = ok(BARS_JS + more + """
const sent = [], FLOW = w.get('FLOW'); w.workspaces = { toActive: (m) => sent.push(m) }; const said = await tryIt(), n = sent.length;
w.S.symbol = 'XX'; return { said, n, sent, tried: FLOW.tried, other: await tryIt(), still: sent.length };""", globals={"TK_MULTI": True})
    assert out["said"] == "Last 08:30." and out["n"] == out["still"] == 1 and out["tried"] is None
    assert out["other"] == "Last 08:30. Not marked: the chart shows XX."
    cell = ok(BARS_JS + """const FLOW = w.get('FLOW'), t = %s, hear = (data, origin = 'here') => { for (const f of w.heard.message) f({ data: { tk: true, ...data }, origin }); return FLOW.tried?.n ?? null; };
return [hear({ type: 'state' }), hear({ type: 'flowtried', t }, 'elsewhere'), hear({ type: 'flowtried', t: { ...t, sym: 'NQ' } }), hear({ type: 'flowtried', t }), $('#flow-pill').hidden];""" % json.dumps(out["sent"][0]["t"]),
              globals={"TK_CELL": 0})
    assert cell == [None, None, None, 13, False]


# ---- 34: where the tags go -----------------------------------------------------------------------------------------------------------

PLACE = """
const place = w.get('flowPlace'), at = (i) => (i >= 0 && i < 20 && i !== 13 ? i : null), bars = Array.from({ length: 20 }, (_, i) => ({ t: i * 60e3, h: 110, l: 90 }));   // 1m bars
const g = { bars, index: (x) => at(Math.floor((x.closed ? x.at - 1 : x.at) / 60e3)), x: (i) => 100 + 20 * i, y: (p) => 200 - p, sp: 20, W: 600, off: 8, half: () => 8, bubbles: [] };
const h = (type, at, side, closed = 1, more = {}) => ({ type, at, side, closed, price: 100, ...more }), m = 60e3;
const slim = (l) => l.map((o) => [o.x, o.y, o.letter, o.side, o.hits.length]), tags = (hits, o = {}) => slim(place(hits, { ...g, ...o }).filter((x) => !x.arrow)), arrows = (hits, o = {}) => slim(place(hits, { ...g, ...o }).filter((x) => x.arrow));
"""


def test_where_the_tags_go():
    """Over the bar (sells, no side) or under it (buys), 16 px apart, five and then a count; alike ones of a bar one tag that
    counts them; one made at a close on the bar that ended there, also on shorter bars; none where the chart has no bar. A big
    trade and a return have an arrow at their price too: a buy's at the bar's right, a sell's at its left."""
    out = ok(PLACE + """
const three = [h('big', 3 * m, 1, 0, { price: 105 }), h('zone', 3 * m + 5, -1, 0, { price: 95 }), h('big', 3 * m, 0, 0)];
const alike = [h('big', 3 * m, 1, 0), h('big', 3 * m + 9, 1, 0, { price: 106 }), h('big', 3 * m, 1, 0, { price: 109 }), h('big', 3 * m, -1, 0, { price: 100 }), h('big', 4 * m, 1, 0)];
const many = ['big', 'stack', 'zone', 'delta', 'cvd', 'div', 'delta'].map((t) => h(t, 5 * m, -1));
return { price: [tags(three), arrows(three)], alike: [tags(alike), arrows(alike)],
  closed: tags([h('stack', 10 * m, 1), h('delta', 10 * m, -1), h('delta', 10 * m, -1, 0), h('vol', 10 * m, 1), h('cvd', 10 * m, 1), h('div', 10 * m, -1)]),
  eight: tags(Array.from({ length: 8 }, () => h('delta', 5 * m, 1))), many: tags(many),
  tried: place([h('div', 5 * m, 1, 0, { tried: true }), h('div', 5 * m, 1, 0)], g).map((x) => [x.y, x.tried]),
  night: tags([h('delta', 14 * m, 1), h('big', 13 * m, 1, 0), h('delta', 99 * m, 1)]), off: tags([h('delta', 5 * m, 1)], { x: () => 700 }), y: place([h('big', 5 * m, 1, 0)], { ...g, y: () => null }) };""")
    assert out["price"] == [[[160, 75, "Z", -1, 1], [160, 59, "B", 0, 1], [160, 125, "B", 1, 1]],
                            [[172.5, 95, "", 1, 1], [147.5, 105, "", -1, 1], [147.5, 100, "", 0, 1]]]
    # the 3rd bar's three big buys and the 4th's, whose tag would lie on theirs: one tag for the four. Two of them 6 px apart: one arrow
    assert out["alike"] == [[[160, 75, "B", -1, 1], [166, 125, "B×4", 1, 4]],
                            [[172.5, 100, "", 1, 2], [172.5, 91, "", 1, 1], [147.5, 100, "", -1, 1], [192.5, 100, "", 1, 1]]]
    # the 9th bar for those made at its close (10:00 exactly), the 10th for the trade; volume has no side
    assert out["closed"] == [[280, 75, "Δ", -1, 1], [280, 59, "V", 0, 1], [280, 43, "D", -1, 1], [300, 75, "Δ", -1, 1],
                             [280, 125, "S", 1, 1], [280, 141, "C", 1, 1]]
    assert out["eight"] == [[180, 125, "Δ×8", 1, 8]]
    assert [x[1:] for x in out["many"]] == [[75, "B", -1, 1], [59, "S", -1, 1], [43, "Z", -1, 1], [27, "Δ×2", -1, 2], [11, "C", -1, 1], [-5, "+1", 0, 1]]
    assert out["tried"] == [[125, True], [141, False]]
    assert out["night"] == [] and out["off"] == [] and out["y"] == []


def test_a_days_returns_are_one_tag_and_no_arrows_on_a_daily_bar():
    """24 returns to a zone in one bar: 14 buys, 10 sells: a tag that counts each side's, not 24 on the candle."""
    out = ok(PLACE + """
const day = Array.from({ length: 24 }, (_, i) => h('zone', 5 * m + i, i < 14 ? 1 : -1, 0, { price: 90.5 + (i % 12) * 1.6 }));
return [tags(day, { y: (p) => 2000 - 10 * p }), arrows(day, { y: (p) => 2000 - 10 * p }), arrows(day.slice(0, 5), { y: (p) => 2000 - 10 * p }).length];""")
    assert [x[2:] for x in out[0]] == [["Z×10", -1, 10], ["Z×14", 1, 14]] and out[1] == [] and out[2] == 5


def test_tags_keep_clear_of_a_bubble_and_of_the_footprints_top_row():
    out = ok(PLACE + """
const b = [h('big', 5 * m, 1, 0, { price: 91, val: 900 }), h('big', 6 * m, -1, 0, { price: 109, val: 900 })];
const bubbles = b.map((o) => ({ x: g.x(g.index(o)), y: g.y(o.price), r: 30 }));
return [tags(b, { bubbles }), arrows(b, { bubbles }), tags([h('delta', 5 * m, -1)], { off: 8 + 18 }), tags([h('delta', 5 * m, 1), h('delta', 8 * m, 1)], { bubbles })];""")
    assert out[0] == [[220, 91 - 30 - 8 - 7, "B", -1, 1], [200, 109 + 30 + 8 + 7, "B", 1, 1]]          # past the bubble's edge, 30 px from its price
    assert out[1] == [[200 + 30 + 4.5, 109, "", 1, 1], [220 - 30 - 4.5, 91, "", -1, 1]]
    assert out[2] == [[180, 75 - 18, "Δ", -1, 1]]
    assert out[3] == [[180, 109 + 30 + 15, "Δ", 1, 1], [240, 91 + 30 + 15, "Δ", 1, 1]]   # another bar's bubble too


def test_at_any_zoom_every_tag_can_be_read():
    """From a phone's 1.95 px a bar to a footprint's 90: each tag has its letter, none lies on another or on a candle, and they
    stand for every hit in view. (Dots of 5 px in the candle's own color were all there was under 6 px a bar.)"""
    out = ok(PLACE + """
let x = 7; const rnd = () => (x = (x * 48271) % 2147483647) / 2147483647, W = 900, out = [];
for (const sp of [0.5, 1.95, 3.6, 4, 5.7, 8, 10, 14, 25, 40, 90]) for (const share of [0.05, 0.4, 1.5]) {
  let p = 500; const bs = Array.from({ length: Math.ceil(W / sp) }, (_, i) => { p += (rnd() - 0.5) * 30; const top = p + rnd() * 25, low = p - rnd() * 25; return { t: i, h: top, l: low }; });
  const kinds = ['big', 'stack', 'zone', 'delta', 'cvd', 'div', 'vol'], hits = [];
  bs.forEach((b, i) => { for (let n = rnd() * 2 * share; n > rnd(); n--) hits.push({ type: kinds[Math.floor(rnd() * 7)], at: i, side: rnd() < 0.5 ? 1 : -1, price: b.l + rnd() * (b.h - b.l) }); });
  const got = place(hits, { bars: bs, index: (h) => h.at, x: (i) => sp * (i + 0.5), y: (v) => 1000 - v, sp, W, off: 8, half: () => 0.4 * sp, bubbles: [] }), tg = got.filter((o) => !o.arrow);
  const over = (a, b) => Math.min(a.x + a.w / 2, b.x + b.w / 2) - Math.max(a.x - a.w / 2, b.x - b.w / 2) > 0.01 && Math.min(a.y + a.h / 2, b.y + b.h / 2) - Math.max(a.y - a.h / 2, b.y - b.h / 2) > 0.01;
  let on = 0, candle = 0;
  tg.forEach((a, i) => { for (const b of tg.slice(i + 1)) on += over(a, b); bs.forEach((b, k) => { candle += over(a, { x: sp * (k + 0.5), w: 0.8 * sp, y: 1000 - (b.h + b.l) / 2, h: b.h - b.l }); }); });
  out.push([sp, share, hits.length, new Set(tg.flatMap((o) => o.hits)).size, tg.length, on, candle, tg.filter((o) => !o.letter).length]);
}
return out;""")
    for sp, share, hits, shown, tags, on, candle, blank in out:
        assert shown == hits and bool(tags) == bool(hits) and (on, candle, blank) == (0, 0, 0), (sp, share, hits, shown, tags, on, candle, blank)


def test_a_bar_condition_is_marked_on_its_own_bar():
    """On the alert's own bars its tag is on the bar it was said of, by its open: an Intrabar one on range bars can be made in
    the very moment the next bar opens. On other bars, and for a trade at its price, the bar that holds its moment."""
    out = ok(BARS_JS + """
const where = w.get('flowBar'), S = w.S;
S.spec = '8r'; S.kind = 'range'; S.bars = [bar(DAY0, 1), bar(DAY0 + 4000, 1), bar(DAY0 + 8000, 1)];
const hit = (o) => ({ type: 'delta', spec: '8r', rth: 0, at: DAY0 + 4000, t: DAY0, closed: 0, ...o }), out = { own: where(hit()), closed: where(hit({ closed: 1 })), trade: where(hit({ type: 'big', t: DAY0 + 4000 })), zone: where(hit({ type: 'zone' })) };
out.gone = where(hit({ t: DAY0 + 500 })); S.spec = '16r'; out.other = where(hit()); S.spec = '8r'; S.rth = true; out.hours = where(hit());
return out;""")
    assert out == {"own": 0, "closed": 0, "trade": 1, "zone": 1, "gone": 1, "other": 1, "hours": 1}


# ---- 35: no tag is lost ---------------------------------------------------------------------------------------------------------------

def test_no_tag_is_lost():
    """Two alerts of one second, ten while the page was hidden, those sent while it was disconnected (a hello brings another
    list, without their hits), older bars, another symbol: all marked, none twice. The hits are asked for only then."""
    out = ok(BARS_JS + """
const FLOW = w.get('FLOW'), tick = w.ticks.find(([, ms]) => ms === 1000)[0], out = {}, asks = () => w.calls.filter((c) => c.path.startsWith('/api/flow/hits')).length;
const hit = (id, at, price = 6900) => ({ alert_id: id, type: 'delta', at, side: 1, price, lo: null, closed: 1, text: `t${id}` }), ev = (id, at, sym = 'ES') => ({ id, alert_id: id, symbol: sym, flow: [hit(id, at)] });
let stored = [hit(1, 1)];
w.answer = (m, path) => (path.startsWith('/api/flow/hits') ? { hits: stored } : {});
w.S.events = [{ id: 0, alert_id: 9, symbol: 'ES' }];
tick(); await w.wait(); out.start = [FLOW.hits.size, asks(), w.calls.at(-1).path.includes(`start=${w.S.bars[0].t}`)];
w.S.events.unshift(ev(2, 100)); w.S.events.unshift({ id: 50, alert_id: null, symbol: 'ES' }); w.S.events.unshift(ev(3, 100)); w.S.events.unshift(ev(4, 100, 'NQ'));
tick(); out.two = [FLOW.hits.size, asks()];
w.document.hidden = true;
for (let i = 10; i < 20; i++) { w.S.events.unshift(ev(i, 1000 + i)); tick(); }
out.hidden = FLOW.hits.size; w.document.hidden = false; w.document.fire('visibilitychange'); await w.wait(); out.back = [FLOW.hits.size, asks()];
tick(); tick(); out.quiet = asks();
stored = [hit(1, 1), hit(2, 100), hit(30, 5000), hit(31, 5000)]; w.S.events = [{ id: 31, alert_id: 31, symbol: 'ES' }, { id: 30, alert_id: 30, symbol: 'ES' }];
tick(); await w.wait(); out.again = [FLOW.hits.size, asks()];
w.S.bars = [bar(DAY0 - 1e9, 1), ...w.S.bars]; tick(); await w.wait(); out.older = asks(); tick(); out.settled = asks();
w.S.symbol = 'XX'; stored = [hit(77, 5)]; tick(); await w.wait(); out.other = [[...FLOW.hits.values()].map((h) => h.alert_id), asks()];
// an answer for the symbol before comes late: dropped
let give; w.answer = (m, path) => (path.startsWith('/api/flow/hits') ? new Promise((r) => { give = r; }) : {}); w.S.symbol = 'ES'; tick(); w.S.symbol = 'XX'; const g1 = give; tick(); g1({ hits: [hit(5, 5)] }); await w.wait(); out.late = FLOW.hits.size;
give({ hits: [] }); await w.wait(); w.S.symbol = 'ES';
const took = w.get('flowTook'); took(Array.from({ length: 2600 }, (_, i) => hit(1000 + i, i))); out.cap = [FLOW.hits.size, Math.min(...[...FLOW.hits.values()].map((h) => h.at))];
return out;""")
    assert out["start"] == [1, 1, True] and out["two"] == [3, 1]
    assert out["hidden"] == 3 and out["back"] == [13, 2] and out["quiet"] == 2
    assert out["again"] == [15, 3] and out["older"] == 4 == out["settled"]
    assert out["other"] == [[77], 5] and out["late"] == 0
    assert out["cap"] == [2000, 600]


def test_hits_that_can_not_be_had_are_asked_for_ever_less_often():
    """A server that answers with an error: again after 5 s, 15 s, then each minute, not each second for as long as the page is
    open; signed out or without order flow alerts, not until the socket is back. Another symbol is asked for at once."""
    out = ok(BARS_JS + """
const tick = w.ticks.find(([, ms]) => ms === 1000)[0], out = {}; let NOW = Date.now(); w.get('Date').now = () => NOW;
const T0 = NOW, asked = []; let err = Object.assign(new Error('no'), { status: 500 });
w.answer = (m, path) => { if (path.startsWith('/api/flow/hits')) { asked.push(Math.round((NOW - T0) / 1000)); return err; } return {}; };
const run = async (s) => { asked.length = 0; for (let i = 0; i < s; i++) { tick(); await w.wait(); NOW += 1000; } return [...asked]; };
out.failing = await run(200);
w.S.symbol = 'XX'; out.other = (await run(10)).length;
for (const status of [401, 503]) { w.S.events = []; err = Object.assign(new Error('no'), { status }); out[status] = (await run(120)).length; }
w.S.events = []; err = { hits: [] }; out.back = (await run(60)).length;
return out;""")
    assert out == {"failing": [0, 5, 20, 80, 140], "other": 2, "401": 1, "503": 1, "back": 1}


def test_what_is_drawn_and_what_a_replay_hides():
    """The marks sent and tried, and the zones watched as bands with their bars' name; the switch off: only the tried ones; in a bar
    replay none made after its clock, and no zone (it is of now); on an index, nothing. No zone the chart's own footprint draws.
    A deleted alert takes its marks along (the log keeps its messages), a paused one keeps them."""
    out = ok(BARS_JS + """
const FLOW = w.get('FLOW'), said = [], ctx = new Proxy({}, { get: (o, k) => (k === 'measureText' ? () => ({ width: 30 }) : k === 'fillText' ? (t) => said.push(t) : () => {}), set: () => true });
const hit = (type, i, at) => ({ alert_id: i, type, at, side: 1, price: 900, lo: null, closed: 0, text: 'x' }), at = (n) => DAY0 + n * 300e3 + 5;
const zone = { id: 7, kind: 'flow', symbol: 'ES', enabled: true, params: { type: 'zone', spec: '5m', side: 'any', rows: 1, ratio: 250, min_diff: 10, empty: false, stack: 3, extend: 'through', rearm_ticks: 8 } };
Object.assign(FLOW, { sym: 'ES', hits: new Map([1, 5, 9].map((n) => [n, hit('big', n, at(n))])), tried: { sym: 'ES', type: 'delta', n: 2, hits: [hit('delta', 0, at(3)), hit('delta', 0, at(7))] },
  status: { 7: { zones: [{ t: DAY0, side: 1, lo: 890, hi: 891 }] } } });
w.S.alerts = [zone, ...[1, 5, 9].map((id) => ({ id, kind: 'flow', symbol: 'ES', enabled: id !== 5, params: { type: 'big', min: 5 } }))]; w.S.fpSet = { ...w.S.fpSet, rows: '1', ratio: 300, minDiff: 10, empty: false, stack: 3, extend: 'through' };
const draw = () => { said.length = 0; for (const v of w.prim.paneViews()) v.renderer().draw({ useMediaCoordinateSpace: (f) => f({ context: ctx, mediaSize: { width: 2000, height: 800 } }) }); return [[...said].sort().join(' '), new Set(FLOW.marks.flatMap((m) => m.hits)).size]; };
const out = { all: draw() };
w.local.set('flowTags', '0'); out.off = draw(); w.local.set('flowTags', '1');
w.S.replay = { at: at(5) }; out.replay = draw(); w.S.replay = null;
w.S.st.fp = 'delta'; out.otherRules = draw()[0]; w.S.fpSet.ratio = 250; out.own = draw()[0]; w.S.st.fp = 'off';
zone.enabled = false; out.paused = draw()[0]; w.S.alerts = w.S.alerts.filter((a) => a.id !== 9); out.deleted = [...draw(), FLOW.hits.size]; w.S.ext = true; out.index = draw();
out.order = w.prim.paneViews().map((v) => v.zOrder());
return out;""")
    band = "5m ⏰"
    assert out["all"] == [f"{band} B B B Δ Δ", 5] and out["off"] == [f"{band} Δ Δ", 2] and out["replay"] == ["B B Δ", 3], out
    assert out["otherRules"].startswith(band) and out["own"] == out["paused"] == "B B B Δ Δ" and out["index"] == ["", 0], out
    assert out["deleted"] == ["B B Δ Δ", 4, 3] and out["order"] == ["bottom", "top"]   # the zones behind the candles


DRAWN = BARS_JS + """
const FLOW = w.get('FLOW'), did = [], set = {}, ctx = new Proxy(set, { get: (o, k) => (k in o ? o[k] : k === 'measureText' ? () => ({ width: 30 }) : (...a) => did.push([k, ...a, o.fillStyle])), set: (o, k, v) => { o[k] = v; return true; } });
const paint = (n) => { did.length = 0; w.prim.paneViews()[n].renderer().draw({ useMediaCoordinateSpace: (f) => f({ context: ctx, mediaSize: { width: 1200, height: 800 } }) }); return [...did]; };
const flowOf = (id, params) => ({ id, kind: 'flow', symbol: 'ES', enabled: true, params });
"""


def test_a_zones_band_starts_at_its_bar_and_is_named_only_in_free_space():
    """On an RTH chart, a zone made in the night starts at the next bar there is, not at the chart's left edge; one of before the
    first bar loaded starts at that; one after the last bar not yet. The name is after the last bar, where no line is drawn
    through it: none without room (a phone's chart, scrolled to the newest bar), and no box that hides bars either way."""
    out = ok(DRAWN + """
const five = (k) => DAY0 + k * 300e3; w.S.rth = true; w.S.kind = 'time';
w.S.bars = [...Array.from({ length: 78 }, (_, i) => bar(five(i), 1)), ...Array.from({ length: 10 }, (_, i) => bar(five(288 + i), 1))];   // two days: 100 to 970 px, 10 px a bar
w.S.alerts = [flowOf(7, { type: 'zone', spec: '5m' })];
const band = (t, side = 1) => { FLOW.status = { 7: { zones: [{ t, side, lo: 890, hi: 891 }] } }; const d = paint(0), top = paint(1); return [d.filter(([k]) => k === 'fillRect').map(([, x, , wide]) => [x, x + wide]), d.filter(([k]) => k === 'lineTo').map(([, x]) => x), top.filter(([k]) => k === 'fillText').map(([, s, x]) => [s, x])]; };
const out = { night: band(five(200)), day: band(five(30)), old: band(five(-50)), later: band(five(400)) };
w.S.bars.push(...Array.from({ length: 20 }, (_, i) => bar(five(298 + i), 1)));   // the last at 1170 px: no room
out.full = band(five(200));
// drawn while the dialog is open: neither has the other's names
open({ src: 'f:delta' }); await w.wait(); band(five(30)); w.type('#al-fn', '500'); w.pick('#al-fnear', 'level'); out.near = body().flow.near.levels; paint(1); return out;""")
    assert out["near"] == "all"
    name = [["5m ⏰", 1194]]
    assert out["night"] == [[[100 + 780, 1160]], [1160, 1160], name] and out["day"] == [[[400, 1160]], [1160, 1160], name]
    assert out["old"] == [[[100, 1160]], [1160, 1160], name] and out["later"] == [[], [], []]
    assert out["full"] == [[[880, 1200]], [1200, 1200], []]


def test_the_letters_can_be_read_on_any_color():
    """Dark on a white or a yellow candle's color, white on a blue or a red; a color that is the background's is ringed in grey."""
    out = ok(DRAWN + """
const inks = (up, bg) => { w.C.up = up; w.S.cs = { bg }; FLOW.shown = null; const d = paint(1), k = d.findIndex(([x]) => x === 'fillText'); return [d[k].at(-1), set.strokeStyle]; };
FLOW.sym = 'ES'; FLOW.hits = new Map([[1, { alert_id: 1, type: 'delta', at: DAY0 + 5, side: 1, closed: 0, text: 'x' }]]); w.S.alerts = [flowOf(1, { type: 'delta' })];
return ['#ffffff', '#ffe600', '#00b4ff', '#2962ff', '#ff5252', '#222222'].map((c) => inks(c, '#222222')).concat([inks('#ffffff', '#ffffff')]);""")
    dark, white, grey = "#10161a", "#ffffff", "#787b86"
    assert out == [[dark, "#222222"], [dark, "#222222"], [white, "#222222"], [white, "#222222"], [white, "#222222"], [white, grey], [dark, grey]]


def test_the_tags_are_placed_once_for_a_view():
    """The crosshair repaints the chart with every move: 2,000 hits are not looked up again for it, nor their bars when the chart is
    moved or zoomed; a new bar, hit or price of the last bar is seen at once."""
    out = ok(DRAWN + """
const hits = new Map(Array.from({ length: 2000 }, (_, i) => [i, { alert_id: 1, type: i % 3 ? 'delta' : 'big', at: DAY0 + i * 5e3, side: i % 2 ? 1 : -1, price: 900, closed: 0, text: 'x' }]));
Object.assign(FLOW, { sym: 'ES', hits }); w.S.alerts = [flowOf(1, { type: 'delta' })];
let asked = 0, looked = 0; const y0 = w.candles.priceToCoordinate; w.candles.priceToCoordinate = (p) => { asked += 1; return y0(p); };
const bars = w.S.bars; w.S.bars = new Proxy(bars, { get: (o, k) => { looked += 1; return o[k]; } });
const cost = () => { asked = looked = 0; paint(1); const n = FLOW.marks.length; return [asked, looked, n]; }, out = { first: cost(), again: cost() };
w.view = { from: 60, to: 90 }; out.moved = cost(); bars.at(-1).h += 5; out.price = cost();
FLOW.hits.set(9999, { ...hits.get(5), side: 1, at: DAY0 + 39 * 300e3 + 7, type: 'vol' }); out.hit = cost()[2]; return out;""")
    assert out["first"][0] > 100 and out["first"][1] > 20000                         # each hit's bar looked for
    assert out["again"][0] < 10 and out["again"][1] < 30 and out["again"][2] == out["first"][2]
    assert out["moved"][0] > 100 and out["moved"][1] < 5000 and out["price"][0] > 100 and out["hit"] > out["first"][2]


def test_the_words_of_every_alert_under_the_pointer_and_their_times():
    """Two alerts' tags at one place are both said, the oldest first; the first time is the chart's own zone's, and on one that is
    not Chicago's the bar and zone a message names are said to be CT."""
    out = ok(DRAWN + """
const at = w.get('flowAt'), says = w.get('flowTexts'), hit = (text, at, more = {}) => ({ at: DAY0 + at, text, ...more });
const buy = hit('ES buy', 2000), sell = hit('ES sell', 1000);
FLOW.marks = [{ x: 100, y: 50, w: 16, h: 14, hits: [buy] }, { x: 104, y: 54, w: 16, h: 14, hits: [sell, buy] }, { x: 160, y: 50, w: 16, h: 14, hits: [hit('far', 0)] }];
const out = { both: says(at({ x: 102, y: 52 }, 3)), near: at({ x: 115, y: 50 }, 3).hits.length, none: at({ x: 130, y: 50 }, 10) };
const one = (text) => says({ hits: [hit(text, 0)] }), texts = ['ES delta +1,240 on the 5m bar 10:00: 3,100 at the ask, 1,860 at the bid', 'ES back in the 5m sell stack 6894.75 to 6896.00 of Mon 03:10', 'ES 250 bought at 6900.00', 'ES cumulative delta crossed 0 on the 15s bar 10:00:15'];
out.chicago = one(texts[0]); w.get('ax').zone = 'America/New_York'; w.get('ax').hm = w.get('hmIn')('America/New_York'); out.york = texts.map(one);
out.tried = [says({ hits: [hit('a', 0, { tried: true }), hit('b', 0, { tried: true })] }), says({ hits: [hit('a', 0, { tried: true }), hit('b', 0)] })];
out.many = says({ hits: Array.from({ length: 9 }, (_, i) => hit(`t${i}`, 0)) }).split('\\n').at(-1); return out;""")
    assert out["both"] == "08:30 ES sell\n08:30 ES buy" and out["near"] == 2 and out["none"] is None
    assert out["chicago"] == "08:30 ES delta +1,240 on the 5m bar 10:00: 3,100 at the ask, 1,860 at the bid"
    assert out["york"] == ["09:30 ES delta +1,240 on the 5m bar 10:00 CT: 3,100 at the ask, 1,860 at the bid", "09:30 ES back in the 5m sell stack 6894.75 to 6896.00 of Mon 03:10 CT",
                           "09:30 ES 250 bought at 6900.00", "09:30 ES cumulative delta crossed 0 on the 15s bar 10:00:15 CT"]
    assert out["tried"] == ["Would have fired: 09:30 a\n09:30 b", "Would have fired: 09:30 a\n09:30 b"] and out["many"] == "and 3 more"


def test_the_now_line_is_asked_for_only_while_it_shows():
    out = ok(BARS_JS + """
const tick = w.ticks.find(([, ms]) => ms === 1000)[0], asks = () => w.calls.filter((c) => c.path === '/api/flow/status').length, out = {};
let NOW = Date.now(); w.get('Date').now = () => NOW;
const a = (id, params, enabled = true) => ({ id, symbol: 'ES', kind: 'flow', enabled, repeat: true, note: '', params: { levels: [], ...params } });
const says = () => $('#alert-list').children.map((li) => li.querySelectorAll('small.now').map((s) => [s.textContent, s.className])), go = async () => { NOW += 5000; tick(); await w.wait(); };
w.answer = (m, path) => (path === '/api/flow/status' ? { alerts: { 1: { state: 'on', text: 'now +420 (6%)' }, 3: { state: 'waiting', text: 'no daily levels now' } } } : { hits: [] });
w.S.alerts = [a(1, { type: 'delta', spec: '5m', unit: 'contracts', op: 'either', n: 5, on: 'close' }), a(2, { type: 'big', min: 5, side: 'any' }, false), a(3, { type: 'big', min: 5, side: 'any' }), { id: 4, symbol: 'ES', kind: 'price', enabled: true, params: { price: 1, direction: 'cross' } }];
w.get('renderAlerts')(); await go(); out.closed = asks();
$('#tab-alerts').classList.add('on'); await go(); tick(); out.open = [asks(), says()];
w.get('renderAlerts')(); out.kept = says();
$('main').classList.add('side-off'); await go(); out.side = asks();
w.S.alerts.push(a(5, { type: 'zone', spec: '5m' })); await go(); out.zone = asks(); w.S.symbol = 'XX'; await go(); out.elsewhere = asks();
return out;""")
    lines = [[], [["no daily levels now", "now waiting"]], [["now +420 (6%)", "now on"]], []]   # the active ones first, the newest first
    assert out["closed"] == 0 and out["open"] == [1, lines] and out["kept"] == lines
    assert out["side"] == 1 and out["zone"] == 2 and out["elsewhere"] == 2


# ---- 36: its trouble is only its own ------------------------------------------------------------------------------------------------------

FLOW_ALERT = {"id": 1, "symbol": "ES", "kind": "flow", "enabled": True, "repeat": True, "note": "", "params": {"type": "big", "min": 5, "side": "any", "levels": []}}
WORKS = """
w.S.alerts = [%s, { id: 2, symbol: 'ES', kind: 'price', enabled: true, repeat: false, note: '', params: { price: 6900, direction: 'cross' } }];
w.get('renderAlerts')();
const list = $('#alert-list').children.map((li) => li.querySelector('b').textContent), out = { list };
w.get('openAlertDialog')({ price: 6901 }); out.price = [w.get('dlgBody')(), $('#al-trig-hint').textContent, $('#al-dlg').hidden];
out.offered = $('#al-src').options.some((o) => o.value.startsWith('f:'));
w.get('closeAlertDialog')(); $('#alert-list').children.find((li) => li.dataset.id === '1' || li.dataset.id === 1).onclick(); out.click = [$('#al-dlg').hidden, w.toasts.at(-1)];
return out;""" % json.dumps(FLOW_ALERT)
PRICE = [{"symbol": "ES", "repeat": False, "note": "", "kind": "price", "price": 6901, "direction": "cross"}, "Fires once, then stops.", False]


def test_the_page_without_the_file():
    r = page(WORKS, flow=None)
    assert all("is not defined" in e for e in r["errors"])   # (its words for the list)
    assert r["out"]["list"] == ["ES Crossing 6900.00", "ES order flow alert"]
    assert r["out"]["price"] == PRICE and r["out"]["offered"] is False
    assert r["out"]["click"] == [True, "Order flow alerts did not load: reload the page"]


@pytest.mark.parametrize("broken", ["throws at load", "every function throws", "every function throws once ready"])
def test_the_page_with_the_file_broken(broken):
    """The alerts are all listed, a price alert is made as ever, a click on an order flow alert says why, or opens the dialog."""
    src = WEB["flowalerts.js"]
    if broken == "throws at load":
        src = "const FLOW = { ready: false }; throw new Error('broken');"
    else:
        src = re.sub(r"^((?:async )?function flow\w+\(.*\) \{)", r"\1 throw new Error('broken');", src, flags=re.M)
        assert src.count("throw new Error('broken')") > 40
    r = page(("w.get('FLOW').ready = true;" if broken.endswith("ready") else "") + WORKS, flow=src)
    out = r["out"]
    assert out["list"] == ["ES Crossing 6900.00", "ES order flow alert"] and out["price"] == PRICE and out["offered"] is False
    assert any("broken" in e for e in r["errors"])
    if not broken.endswith("ready"):
        assert out["click"] == [True, "Order flow alerts did not load: reload the page"]


def test_a_pass_or_a_draw_that_throws_is_logged_once_and_goes_on():
    r = page(BARS_JS + """
const tick = w.ticks.find(([, ms]) => ms === 1000)[0];
w.S.alerts = null; tick(); tick(); w.S.alerts = []; tick();
let saved = 0, restored = 0; const ctx = new Proxy({}, { get: (o, k) => (k === 'save' ? () => { saved += 1; } : k === 'restore' ? () => { restored += 1; } : () => { throw new Error('no canvas'); }), set: () => true });
w.get('FLOW').tried = { sym: 'ES', type: 'big', n: 1, hits: [{ type: 'big', at: DAY0 + 5, side: 1, price: 900, closed: 0, text: 'x' }] };
const draw = w.prim.paneViews()[1].renderer(); for (let i = 0; i < 3; i++) draw.draw({ useMediaCoordinateSpace: (f) => f({ context: ctx, mediaSize: { width: 2000, height: 800 } }) });
return [saved, restored];""")
    assert r["out"] == [3, 3] and len([e for e in r["errors"] if "a pass" in e]) == 1 and len([e for e in r["errors"] if "drawing" in e]) == 1, r["errors"]
