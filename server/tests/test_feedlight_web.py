"""The feed light's page part (web/feedlight.js) in node, through feedlight_web.js: what the dot, its words and the strip say
for every state, Connections' "Prices now", and the page's connection to the server second by second (a dead socket, a wake,
a clock that was set, the strip put away). In a browser: test_feedlight_page.py."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
HARNESS, WEB = Path(__file__).with_name("feedlight_web.js"), Path(__file__).resolve().parents[2] / "web"


def run(js: str):
    """Runs js beside the harness; what it gives out() is the result."""
    src = f"const {{ R, T, at, s, look, row, list, page }} = require({json.dumps(str(HARNESS))}); const out = (v) => console.log(JSON.stringify(v ?? null));\n{js}"
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


# ---- the table: the first row that fits -------------------------------------------------------------------------------------

STOP = "ES stopped 09:41:07 CT, 0:38 ago"
UNKNOWN = "Connected to the server. Whether prices arrive is not known"


@pytest.mark.parametrize("x, dot, text, strip, old", [
    ("{ lost: true, heard: 9000, since: T - 9000, s: s('ok') }", "red", "No answer from the server since 09:41:36 CT", "No answer from the server since 09:41:36 CT · trying again", True),
    ("{ lost: true, heard: 9000, since: T - 9000, replay: true }", "red", "No answer from the server since 09:41:36 CT", "No answer from the server since 09:41:36 CT · trying again", False),
    ("{ lost: true, heard: 2999, s: s('ok') }", "grey", "Checking the connection to the server", "", False),
    ("{ checking: true, s: s('gone', 38) }", "grey", "Checking the connection to the server", "", False),
    ("{ sym: '' }", "grey", "The chart is loading", "", False),
    ("{ replay: true, s: s('gone', 38) }", "replay", "Replay: stored bars, not the market now", "", False),
    ("{ loading: true, s: s('ok') }", "grey", "ES: the chart is loading", "", False),
    ("{ loading: true, unsure: true }", "grey", "ES: the chart is loading", "", False),
    ("{ unsure: true, s: s('ok') }", "slow", UNKNOWN, "", False),
    ("{ s: null }", "slow", UNKNOWN, "", False),
    ("{ s: s('ok') }", "ok", "ES: trades arriving (NinjaTrader)", "", False),
    ("{ s: s('closed', 3600, null, Date.parse('2026-12-22T23:00:00Z')) }", "grey", "ES: the market is closed, opens Tue 17:00 CT", "", False),
    ("{ s: s('closed', 3600, null, null) }", "grey", "ES: the market is closed", "", False),
    ("{ s: s('usual', 1320, null) }", "grey", "ES: no trades for 22:00", "", False),
    ("{ s: ['off', null, null, null, null] }", "grey", "ES: no futures feed is on", "", False),
    ("{ s: s('start') }", "grey", "ES: checking", "", False),
    ("{ s: s('start', 30) }", "grey", "ES: checking", "", True),   # an old price is grey before its first trade too...
    ("{ s: s('start', 901, null) }", "grey", "ES: checking", "", True), ("{ s: s('start', 899, null) }", "grey", "ES: checking", "", False),   # ...15 min without a limit
    ("{ s: ['start', 'ninjatrader', null, 15, null] }", "grey", "ES: checking", "", False),
    ("{ s: s('gone', 38) }", "red", f"{STOP}: NinjaTrader is not connected", f"{STOP} · NinjaTrader is not connected", True),
    ("{ s: s('nodata', 38) }", "red", f"{STOP}: NinjaTrader is connected but sends no prices", f"{STOP} · NinjaTrader sends no prices", True),
    ("{ s: s('back', 32000) }", "amber", "ES stopped 00:48:25 CT, 8 h 53 min ago: NinjaTrader is back, no trade yet", "ES stopped 00:48:25 CT, 8 h 53 min ago · NinjaTrader is back, no trade yet", True),
    ("{ s: s('stopped', 38) }", "amber", STOP, STOP, True),
    ("{ s: s('quiet', 125) }", "amber", "ES: no trades for 2:05", "ES: no trades for 2:05 · other markets are trading", True),
    ("{ s: s('silent', 72) }", "amber", "ES: no trades for 1:12", "ES: no trades for 1:12", True),
    ("{ s: s('behind', 192) }", "amber", "ES trades are 3:12 behind", "ES trades are 3:12 behind", True),
    ("{ s: s('gone', 89 * 3600 + 42 * 60) }", "red", "No ES trades since Fri 15:59 CT: NinjaTrader is not connected", "No ES trades since Fri 15:59 CT · NinjaTrader is not connected", True),   # not started today
    ("{ s: ['gone', 'ninjatrader', null, 15, null] }", "red", "No ES trades yet: NinjaTrader is not connected", "No ES trades yet · NinjaTrader is not connected", True),
    # no trade since the session's open (17:00:00), or since the server listens for it: counted from then, not over the hours it was shut
    ("{ s: s('quiet', 3600 * 24, 70, T - 70e3) }", "amber", "ES: no trades since 09:40 CT (1:10)", "ES: no trades since 09:40 CT (1:10) · other markets are trading", True),
    ("{ s: s('silent', 3600 * 49, 70, T - 70e3) }", "amber", "ES: no trades since 09:40 CT (1:10)", "ES: no trades since 09:40 CT (1:10)", True),
    ("{ s: s('usual', 3600 * 49, null, T - 3780e3) }", "grey", "ES: no trades since 08:38 CT (1 h 3 min)", "", False),
    ("{ s: ['quiet', 'ninjatrader', null, 30, T - 31e3] }", "amber", "No ES trades yet", "No ES trades yet · other markets are trading", True),   # one just added
    ("{ s: ['silent', 'ninjatrader', null, 30, T - 31e3] }", "amber", "No ES trades yet", "No ES trades yet", True),
    ("{ s: ['usual', 'ninjatrader', null, null, T - 71e3] }", "grey", "No ES trades yet", "", False),
    # the server's clock 10 s or more ahead of NinjaTrader's PC: a ring, for alerts on trades are dead
    ("{ s: s('ok'), clock: 14000 }", "slow", "ES: trades arriving (NinjaTrader), but alerts on trades do not fire: the server's clock is 14 s ahead of NinjaTrader's PC", "", False),
    ("{ s: s('ok'), clock: 9999 }", "ok", "ES: trades arriving (NinjaTrader)", "", False), ("{ s: s('ok'), clock: -14000 }", "ok", "ES: trades arriving (NinjaTrader)", "", False),
    ("{ s: ['ok', 'databento', T, 15, null], feed: 'Databento', clock: 14000 }", "ok", "ES: trades arriving (Databento)", "", False),
    ("{ strip: false, s: s('gone', 38) }", "red", f"{STOP}: NinjaTrader is not connected", "", True),   # the strip off: the price still goes grey
])
def test_the_dot_its_words_and_the_strip(x, dot, text, strip, old):
    assert run(f"out(row({x}))") == [dot, text, strip, old]


@pytest.mark.parametrize("ext, dot, text", [
    ("{ rt: 'live', bad: true, name: 'Alpaca (IEX)' }", "amber", "SPY: Alpaca (IEX) is not answering"),
    ("{ rt: 'closed', name: 'Yahoo' }", "grey", "SPY: not trading now"), ("{ rt: 'eod' }", "grey", "SPY: daily values"), ("{ rt: 'sim' }", "ok", "SPY: simulated prices"),
    ("{ rt: 'live', name: 'Alpaca (IEX)', ts: T - 5000 }", "ok", "SPY: prices arriving (Alpaca (IEX))"),
    ("{ rt: 'live', name: 'Alpaca (IEX)', ts: T - 1200e3 }", "slow", "SPY: last price 09:21:45 CT (Alpaca (IEX))"),
    ("{ rt: 'delayed', name: 'Yahoo', ts: T }", "slow", "SPY: delayed prices (Yahoo)"), ("{ rt: '', name: '', ts: 0 }", "slow", "SPY: prices asked for now and then"),
])
def test_a_free_data_chart_goes_by_its_sources_own_word(ext, dot, text):
    """Never amber by silence, and never a strip or a grey price."""
    assert run(f"out(row({{ sym: 'SPY', ext: {ext} }}))") == [dot, text, "", False]


def test_what_a_strip_is_about():
    """For its ✕: the feed's name (one ✕ holds for all of its markets), the one quiet market, or the server."""
    got = run("out([...['gone', 'nodata', 'stopped', 'back', 'quiet', 'silent', 'behind', 'ok', 'start'].map((c) => look({ s: s(c) }).why), look({ lost: true, heard: 9000 }).why])")
    assert got == ["ninjatrader"] * 4 + ["ES"] * 3 + ["", "", "server"]


def test_how_long_ago():
    assert run("out([-5, 0, 59e3, 3599e3, 3660e3, 90000e3].map(R.ago))") == ["0:00", "0:00", "0:59", "59:59", "1 h 1 min", "1 d 1 h"]


def test_a_layouts_dot_is_the_worst_of_its_charts():
    got = run("""
const es = look({ s: s('ok') }), cl = look({ sym: 'CL', s: s('quiet', 125) }), nq = look({ sym: 'NQ', s: s('gone', 38) }), spy = look({ sym: 'SPY', ext: { rt: 'delayed', name: 'Yahoo' } });
out([[es, cl], [es, cl, nq], [spy, es], [look({ s: s('closed') }), look({ replay: true })], [cl, cl], []].map((l) => { const w = R.worst(l); return w && [w.dot, w.text, w.strip, w.old]; }));""")
    gone = "NQ stopped 09:41:07 CT, 0:38 ago: NinjaTrader is not connected"
    assert got == [["amber", "CL: no trades for 2:05", "", False], ["red", f"CL: no trades for 2:05\n{gone}", "", False], ["ok", "ES: trades arriving (NinjaTrader)", "", False],
                   ["replay", "Replay: stored bars, not the market now", "", False], ["amber", "CL: no trades for 2:05", "", False], None]


# ---- Connections: "Prices now" -------------------------------------------------------------------------------------------------

def test_prices_now_one_market_quiet():
    assert run("out(list({ ES: ['ok'], CL: ['quiet', 125, 48], RTY: ['usual', 200, null] }))") == [
        "Prices now: 1 of 2 arriving · 1 with few trades now", [],
        ["ok|ES|arriving|last 09:41:44 CT · amber after 0:15", "amber|CL|no trades for 2:05|last 09:39:40 CT · amber after 0:48", "grey|RTY|no trades for 3:20|last 09:38:25 CT"]]


def test_prices_now_a_feed_that_is_down_is_said_once():
    assert run("out(list({ ES: ['gone', 38], NQ: ['gone', 39], CL: ['gone', 60, 48], ZN: ['closed', 7200, null] }))") == [
        "Prices now: 0 of 3 arriving", ["NinjaTrader is not connected: nothing since 09:41:07 CT"],
        ["red|ES||last 09:41:07 CT", "red|NQ||last 09:41:06 CT", "red|CL||last 09:40:45 CT", "grey|ZN|closed|last 07:41:45 CT"]]
    assert run("out(list({ ES: ['nodata', 38], NQ: ['nodata', 38] })[1])") == ["NinjaTrader is connected but sends no prices: nothing since 09:41:07 CT"]
    assert run("out(list({ ES: ['gone', 324000], NQ: ['gone', 324000] })[1])") == ["NinjaTrader is not connected: nothing since Fri 15:41 CT"]
    assert run("out(list({ ES: ['gone', 38] }))") == ["Prices now: 0 of 1 arriving", [], ["red|ES|stopped 0:38 ago (NinjaTrader is not connected)|last 09:41:07 CT"]]


def test_prices_now_every_other_word():
    rows = lambda js: run(f"out(list({js})[2].map((r) => r.split('|').slice(0, 3).join('|')))")   # noqa: E731
    assert rows("{ ES: ['ok'], CL: ['back', 60, 48], GC: ['nodata', 60], NQ: ['stopped', 38], YM: ['behind', 192], ZN: ['start'], X: ['silent', 70] }") == [
        "ok|ES|arriving", "amber|CL|stopped 1:00 ago, NinjaTrader is back", "red|GC|stopped 1:00 ago (NinjaTrader sends no prices)", "amber|NQ|stopped 0:38 ago",
        "amber|YM|3:12 behind", "grey|ZN|checking", "amber|X|no trades for 1:10"]
    assert run("""const m = (code) => R.list({ names: {}, s: { ES: [code, 'ninjatrader', null, 15, null] } }, T, at).rows[0].words;
out(['gone', 'quiet', 'usual', 'back'].map(m))""") == ["no trades yet (ninjatrader is not connected)", "no trades yet", "no trades yet", "no trades yet, ninjatrader is back"]
    sums = [run(f"out(list({js})[0])") for js in ("{ ES: ['closed', 60], NQ: ['closed', 60] }", "{ ES: ['off'] }", "{ RTY: ['usual', 200, null] }", "{}")]
    assert sums == ["Prices now: the markets are closed", "Prices now: no futures feed is on", "Prices now: 1 with few trades now", "Prices now"]
    assert run("out(R.list(null, T, at))") == {"sum": "Prices now", "down": [], "rows": []}


def test_prices_now_counts_from_the_open_too():
    assert run("out(R.list({ names: {}, s: { CL: s('quiet', 3600 * 49, 70, T - 70e3), RTY: s('usual', 3600, null, T - 71e3) } }, T, at).rows.map((r) => r.words))") == [
        "no trades since 09:40 CT (1:10)", "no trades since 09:40 CT (1:11)"]


def test_prices_now_when_the_server_is_not_heard():
    """What the last message said is of before: no row is green, nothing is said to arrive, only each market's last trade."""
    got = run("""const m = { names: { ninjatrader: 'NinjaTrader' }, s: { ES: s('ok'), NQ: s('ok', 2), CL: s('gone', 60), RTY: ['usual', 'ninjatrader', null, null, null] } };
const r = R.list(m, T, at, false); out([r.sum, r.down, r.rows.map((x) => [x.sym, x.dot, x.words, x.side].join('|')), R.list(null, T, at, false)]);""")
    assert got == ["Prices now: not known", [], ["ES|grey||last 09:41:44 CT", "NQ|grey||last 09:41:43 CT", "CL|grey||last 09:40:45 CT", "RTY|grey||"], {"sum": "Prices now", "down": [], "rows": []}]


@pytest.mark.parametrize("known, times, says", [
    ({"ES": 0, "NQ": 4}, 1, "Not learned yet: amber after 0:30 in regular hours, 3:00 at other hours. It learns each day after the close."),
    ({"ES": 0, "NQ": 4}, 4, "Not learned yet: amber after 2:00 in regular hours, 12:00 at other hours. It learns each day after the close."),
    ({"ES": 17, "RTY": 0, "NQ": 18, "YM": 4}, 1, "Not learned yet: RTY, YM. The others: each market's own at this half hour, from 17 or more of its last 20 sessions."),
    ({"ES": 17, "NQ": 5}, 2, "Usual quiet spells: each market's own at this half hour, from 5 or more of its last 20 sessions."), ({}, 1, ""),
])
def test_where_the_limits_come_from(known, times, says):
    """The line under "Amber after": which markets are not learned yet, and with none learned what the starting limits are."""
    assert run(f"out(R.learned({{ learned: {json.dumps(known)}, need: 5, keep: 20, start: [30, 180], settings: {{ times: {times} }} }}))") == says


def test_the_words_the_light_never_uses():
    """"Arriving", never "live", "on time" or "real time" (the message's own field names aside)."""
    import re
    texts = " ".join(re.findall(r"'[^'\n]*'|`[^`\n]*`", (WEB / "feedlight.js").read_text(encoding="utf-8")))
    assert "arriving" in texts and not re.search(r"on time|real[- ]time|—", texts) and set(re.findall(r"\b[Ll]ive\b", texts)) <= {"live", "Live"}
    assert "is live" not in texts.lower()


def test_loaded_by_the_page_and_kept_by_the_service_worker():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index('src="app.js"') < html.index('src="feedlight.js"') and "'feedlight.js'" in (WEB / "sw.js").read_text(encoding="utf-8")


# ---- the page's connection to the server ------------------------------------------------------------------------------------------
# p.sec(n): n seconds pass; p.log: what went out ("feed": the page asked) and what was done to the socket ("close", "onclose")

def test_a_connection_that_dies_without_a_word():
    """8 s without any message: red. 15 s: closed and connected again by the page's own path; after each time in vain it waits
    twice as long, to a minute, and 15 s again after five good minutes."""
    assert run("""
const p = page(), got = []; const see = (o) => got.push([p.dot(), p.log.length, ...(o || [])]);
p.open(); see(); p.say(); see(); p.sec(7); see(); p.sec(1); see([p.text().startsWith('No answer from the server since ')]); p.sec(6); see(); p.sec(1); see(); got.push(p.log.slice(2));
const again = []; for (let i = 0; i < 4; i++) { p.socket(); p.say(); const n = p.log.length; let s = 0; while (!p.log.slice(n).includes('close')) { p.sec(); s++; } again.push(s); }
p.socket(); p.say(); p.sec(303, p.every3(() => p.say())); again.push(p.F.drop);
out([got, again]);""") == [
        [["grey", 1], ["ok", 1], ["ok", 1], ["red", 1, True], ["red", 2], ["red", 4], ["close", "onclose"]], [30, 60, 60, 60, 15]]


def test_a_server_whose_light_is_not_working():
    """No beat ever, the bars and quotes come: after 10 s the page says it does not know, asks again every 30 s, and never cuts the connection."""
    assert run("""
const p = page(); p.open(); p.sec(9, p.other); const a = p.dot(); p.sec(1, p.other); const b = [p.dot(), p.text(), p.log.length]; p.sec(590, p.every3(p.other));
out([a, b, p.dot(), p.log.includes('close'), p.log.length]);""") == ["grey", ["slow", UNKNOWN, 2], "slow", False, 21]


@pytest.mark.parametrize("upto", ["p.open()", "p.light.link(true)", "(p.open(), p.say(), p.sec(3), p.light.link(false), p.S.ws = p.sock(), p.light.link(true))"])
def test_a_connection_that_dies_before_the_lights_first_answer(upto):
    """Right after the hello, before it, and the same on a later connection (what the one before had heard counts for nothing):
    red after 8 s without a word of any kind, given up after 15 s, then after 30 and 60: with a server that says nothing, one
    connection a minute at the most."""
    assert run(f"""
const p = page(); {upto}; const n = p.log.length, after = []; p.sec(7); const a = p.dot(); p.sec(1); const b = [p.dot(), p.text().startsWith('No answer from the server since ')]; p.sec(6); const c = p.log.includes('close'); p.sec(1); after.push(p.log.slice(n).join());
for (let i = 0; i < 3; i++) {{ p.S.ws = p.sock(); p.open(); const k = p.log.length; let s = 0; while (!p.log.slice(k).includes('close') && s < 99) {{ p.sec(); s++; }} after.push(s); }}
out([a, b, c, after]);""") == ["grey", ["red", True], False, ["feed,close,onclose", 30, 60, 60]]


def test_a_sleep_before_the_lights_first_answer():
    """The hello heard, the connection dead when the device wakes: asked with a number, given up after 4 s as any other."""
    assert run("const p = page(); p.open(); p.sleep(3600); const a = p.asked; p.sec(3); const b = p.log.includes('close'); p.sec(1); out([a, b, p.log]);") == [1, False, ["feed", "feed", "close", "onclose"]]


def test_a_history_that_takes_40_s_on_a_weak_line():
    """In pieces, one every 2 s or, at the worst, every 7: heard all the while, so no red, one connection, and app.js gets the
    message whole. The page shown again or the network changed meanwhile: the answer comes after it, and nothing is cut."""
    assert run("""
const got = []; for (const [every, wake] of [[2, null], [7, null], [2, 'online'], [3, 'sleep']]) {
  const p = page(), m = { type: 'history', id: 1, bars: Array.from({ length: 500 }, (_, i) => ({ t: i, c: 7400.25 })) }, w = p.pieces(m, 20), dots = new Set();
  p.open(); p.say(); p.S.liveWait = true;
  for (let i = 0; i < 20; i++) { p.sec(every, () => dots.add(p.dot())); w[i](); if (i === 5 && wake === 'online') p.on.online(); if (i === 5 && wake === 'sleep') p.sleep(20); }
  const whole = p.got.filter((x) => x.type === 'history'); p.S.liveWait = false; p.say('ok', { n: p.asked }); got.push([[...dots].sort(), p.log.includes('close'), whole.length, JSON.stringify(whole[0]) === JSON.stringify(m), p.dot()]);
}
out(got);""") == [[["grey", "ok"], False, 1, True, "ok"]] * 4


def test_a_connection_that_dies_in_the_middle_of_a_history():
    """The pieces end: said and given up as any silence, and what had come of it is forgotten with the connection."""
    assert run("""
const p = page(), m = { type: 'history', id: 1, bars: Array(300).fill(7400.25) }, w = p.pieces(m, 10);
p.open(); p.say(); for (let i = 0; i < 5; i++) { p.sec(); w[i](); } p.sec(8); const a = p.dot(); p.sec(7); const b = p.log.slice(-2), left = p.F.pieces.length;
p.socket(); p.say(); w.forEach((f) => f()); out([a, b, left, p.got.filter((x) => x.type === 'history').length, p.dot()]);""") == ["red", ["close", "onclose"], 0, 1, "ok"]


def test_the_beats_end_while_the_bars_go_on():
    """The server's looks ended (or raise): not known after 10 s, asked again, and right with the first new beat."""
    assert run("""
const p = page(); p.open(); p.say(); p.sec(9, p.other); const a = p.dot(); p.sec(1, p.other); const b = [p.dot(), p.log.length]; p.sec(600, p.other); const c = [p.dot(), p.log.includes('close')]; p.say();
const q = page(); q.open(); q.say('ok', { s: {} }); out([a, b, c, p.dot(), q.dot(), q.text()]);""") == ["ok", ["slow", 2], ["slow", False], "ok", "slow", UNKNOWN]


def test_a_hidden_page_counts_nothing():
    assert run("const p = page(); p.open(); p.say(); p.doc.visibilityState = 'hidden'; p.sec(3600); out([p.dot(), p.log]);") == ["ok", ["feed"]]


def test_a_wake_on_a_dead_connection():
    """Asked with a number at once, grey meanwhile; beats held back while the device slept prove nothing, whatever their time.
    No answer in 4 s: connected again, and red only 3 s after that."""
    assert run("""
const p = page(); p.open(); p.say(); p.sleep(3600); const a = [p.dot(), p.log.at(-1), p.asked];
p.say('ok', { step: -3500e3 }); p.say(); const b = p.dot(); p.sec(3); const c = [p.dot(), p.log.length]; p.sec(1); const d = [p.dot(), p.log.slice(2)]; p.sec(3); out([a, b, c, d, p.dot()]);""") == [
        ["grey", "feed", 1], "grey", ["grey", 2], ["grey", ["close", "onclose"]], "red"]


def test_a_wake_on_one_that_lives():
    """The answer with the number counts, at once. Others come and the answer does not: not known, and the connection is kept."""
    assert run("""
const p = page(); p.open(); p.say(); p.sleep(60); p.say(); const a = p.dot(); p.say('ok', { n: p.asked }); const b = p.dot(); p.say(); p.sec(6); const c = [p.dot(), p.log.slice()];
p.sleep(60); p.sec(5, p.other); const d = p.dot(); p.sec(1, p.other); const e = [p.dot(), p.log.includes('close')]; p.say(); out([a, b, c, d, e, p.dot()]);""") == [
        "grey", "ok", ["ok", ["feed", "feed"]], "grey", ["slow", False], "ok"]


def test_a_short_look_away_shows_nothing():
    """Hidden for 5 s: no grey while the answer comes; the network said to have changed: asked too."""
    assert run("""
const p = page(); p.open(); p.say(); p.sleep(5); const a = p.dot(); p.say('ok', { n: p.asked }); p.on.online(); const b = [p.dot(), p.asked]; p.say('ok', { n: p.asked });
p.on.pageshow({ persisted: false }); const c = p.asked; p.on.pageshow({ persisted: true }); out([a, b, c, p.asked, p.dot()]);""") == ["ok", ["ok", 2], 2, 3, "ok"]


def test_a_socket_closed_or_never_opening():
    """Closed: connected now, not at the next try (not at the sign-in); one still CONNECTING after 10 s is given up."""
    assert run("""
const p = page(); p.S.ws = p.sock(3); p.on.online(); const a = [p.log.slice(), p.S.retry]; p.c.loginShown = true; p.on.online(); const b = p.log.length;
const q = page(); q.S.ws = q.sock(0); q.sec(9); const c = q.log.slice(); q.sec(1); out([a, b, c, q.log]);""") == [[["connect"], 0], 1, [], ["close", "onclose"]]


@pytest.mark.parametrize("step", [-5000, -14000, 5000, -3600_000, 3600_000])
def test_the_servers_clock_set_under_an_open_connection(step):
    """No message is thrown away for its time: the dot follows the very next one, and "ago" is on the server's clock."""
    got = run(f"""
const p = page(); p.open(); p.say(); p.sec(30, p.every3(() => p.say())); const a = p.dot(); p.say('gone', {{ step: {step} }}); const b = [p.dot(), p.F.off, p.text().includes(', 1:00 ago')];
p.sec(60, p.every3(() => p.say('ok', {{ step: {step} }}))); out([a, b, p.dot(), p.log]);""")
    assert got == ["ok", ["red", step, True], "ok", ["feed"]]


def test_the_devices_clock_set():
    """4 s or more forward counts as a sleep: asked, answered. Back: the next message puts it right, and a server gone then is still said."""
    assert run("""
const p = page(); p.open(); p.say(); p.jump(5000); p.sec(1); const a = p.log.length; p.say('gone', { step: -5000, n: p.asked }); const b = p.dot();
const q = page(); q.open(); q.say(); q.jump(-5000); q.sec(1); q.say('gone', { step: 5000 }); const c = [q.dot(), q.F.off];
const r = page(); r.open(); r.say(); r.jump(-3600e3); r.sec(8); out([a, b, c, r.dot(), r.text()]);""")[:4] == [2, "red", ["red", 5000], "red"]


# ---- the strip put away, and the grey price ----------------------------------------------------------------------------------------

def test_put_away_for_the_feed_not_for_the_chart():
    """✕ on a stop: away on another tab and back, through the feed's return, until it sends again; the next stop shows."""
    assert run("""
const p = page(), got = [], see = () => got.push([p.hid(), p.shown()]);
p.open(); p.say('gone'); see(); p.x(); p.sec(); see();
p.S.symbol = 'BTCUSD'; p.S.ext = { source: 'coinbase' }; p.sec(2, () => p.say('gone')); const other = [p.dot(), p.text(), p.S.tagOld]; p.S.symbol = 'ES'; p.S.ext = null; p.sec(1, () => p.say('gone')); see();
p.say('back'); see(); p.say('back', { more: { CL: ['ok', 'ninjatrader', p.now(), 48, null] } }); see();   // one of its markets still stopped
p.say('ok'); see(); p.say('gone'); see(); out([got, other]);""") == [
        [["", True], ["ninjatrader", False], ["ninjatrader", False], ["ninjatrader", False], ["ninjatrader", False], ["", False], ["", True]],
        ["ok", "BTCUSD: prices arriving (Coinbase)", ""]]


def test_put_away_for_one_quiet_market():
    """It does not hide the end of the whole feed; and the server's own strip, put away, comes back after its next answer."""
    assert run("""
const p = page(); p.open(); p.say('quiet'); p.x(); p.sec(); const a = [p.hid(), p.shown()]; p.say('gone'); const b = p.shown(); p.say('ok'); const c = p.hid();
p.sec(9); const d = [p.dot(), p.shown()]; p.x(); p.sec(); const e = [p.hid(), p.shown()]; p.say('ok'); out([a, b, c, d, e, p.hid()]);""") == [
        ["ES", False], True, "", ["red", True], ["server", False], ""]


def test_one_x_for_all_the_charts_of_a_layout():
    assert run("""
const top = page(), a = page({ cell: 0, parent: top.c.window }), b = page({ cell: 1, parent: top.c.window });
for (const p of [top, a, b]) { p.open(); p.say('gone'); } const was = [a.shown(), b.shown()]; a.ids['#chart-wrap'].children[0].children[1].onclick(); b.sec(); const away = [a.shown(), b.shown(), top.hid()];
a.say('ok'); a.say('gone'); b.say('gone'); out([was, away, a.shown(), b.shown()]);""") == [[True, True], [False, False, "ninjatrader"], True, True]


def test_the_grey_price_is_set_once_and_goes_with_the_first_trade():
    """S.tagOld, which app.js draws the last price's tag, its line and the countdown by: drawn again only when it changes."""
    assert run("""
const p = page(); p.open(); p.say(); p.sec(2); p.say('nodata'); p.sec(3, () => p.say('nodata')); p.say('back'); p.say('ok'); const a = p.tags.slice();
p.S.replay = {}; p.say('gone'); const b = [p.dot(), p.S.tagOld]; p.S.replay = null; p.say('gone', { strip: false }); out([a, b, p.S.tagOld, p.shown()]);""") == [
        ["#454d50", "as it is"], ["replay", ""], "#454d50", False]


# ---- Connections' box ----------------------------------------------------------------------------------------------------------------

BOX = """
const p = page(), kids = () => p.ids['#cn-list'].before.box.children[0].children, line = () => { const [first, clock, box] = kids(), [sum, down, table] = box.children; return { say: first.lastChild.textContent, clock: clock.textContent, open: box.open, sum: sum.textContent, down: down.textContent, dots: table.children.map((r) => r.children[0].className), cards: p.ids['#cn-list'].classList.contains('fl-old') }; };
"""


def test_the_box_never_says_arriving_when_the_server_is_gone():
    """The sentence above and the rows below never contradict each other: with the server lost, being checked, or its light not
    answering, the rows are grey and the sum says so."""
    got = run(BOX + """
p.open(); p.say('ok', { more: { NQ: ['ok', 'ninjatrader', p.now(), 15, null] } }); p.ids['#cn-dlg'].hidden = false; p.sec(); const a = line();
p.sec(9); const b = line(); p.say(); const c = line(); p.sec(10, p.other); const d = line(); p.sleep(60); out([a, b, c, d, line()].map((x) => [x.say.split(' ').slice(0, 3).join(' '), x.sum, [...new Set(x.dots)], x.cards]));""")
    assert got == [["ES: trades arriving", "Prices now: 2 of 2 arriving", ["dot fl-ok"], False], ["No answer from", "Prices now: not known", ["dot fl-grey"], True],
                   ["ES: trades arriving", "Prices now: 1 of 1 arriving", ["dot fl-ok"], False], ["Connected to the", "Prices now: not known", ["dot fl-grey"], False],
                   ["Checking the connection", "Prices now: not known", ["dot fl-grey"], False]]


def test_the_clock_line_stands_outside_the_fold():
    """The server's clock ahead, so no alert on trades fires: right under the dot's sentence, with the list folded; the dot a ring."""
    got = run(BOX + "p.open(); p.ids['#cn-dlg'].hidden = false; p.say('ok', { clock: 14000 }); const a = line(), dot = p.dot(); p.say('closed', { clock: 14000 }); const b = line(); p.say('ok', { clock: 0 }); out([dot, a.say.slice(-82), a.open, a.clock, b.clock, line().clock, p.dot()]);")
    assert got == ["slow", "alerts on trades do not fire: the server's clock is 14 s ahead of NinjaTrader's PC", False, "Set the clocks right (restarting Docker Desktop does).",
                   "Alerts on trades do not fire: the server's clock is 14 s ahead of NinjaTrader's PC. Set the clocks right (restarting Docker Desktop does).", "", "ok"]   # (another market's trades arrive, the chart's own is closed)


def test_the_two_choices_stay_the_same_controls():
    """Made once, then only set: replaced after each change they would lose the keyboard's focus. The last change's answer counts."""
    got = run(BOX + """
(async () => {
  const cfg = { settings: { strip: true, times: 1 }, choices: [1, 2, 4], learned: { ES: 17 }, need: 5, keep: 20, start: [30, 180] }, asked = [], wait = () => new Promise((r) => setImmediate(r));
  p.c.api = (how, url, v) => (how === 'GET' ? Promise.resolve(cfg) : new Promise((ok, bad) => asked.push([v, ok, bad])));
  p.open(); p.ids['#cn-dlg'].hidden = false; p.say(); await wait();
  const set = kids()[2].children[3], on = set.children[0].children[0], times = set.children[1].children[1], see = () => [set.children[0].children[0] === on && set.children[1].children[1] === times, on.checked, times.value], got = [see()];
  on.checked = false; on.onchange(); on.checked = true; on.onchange();   // Space twice, before the first is answered
  asked[0][1]({ strip: false, times: 1 }); await wait(); got.push(see()); asked[1][1]({ strip: true, times: 1 }); await wait(); got.push(see());
  times.value = '4'; times.onchange(); asked[2][1]({ strip: true, times: 4 }); await wait(); got.push(see());
  on.checked = false; on.onchange(); asked[3][2](new Error('no')); await wait(); got.push(see(), asked.map((x) => x[0]), p.log.at(-1));
  p.ids['#cn-dlg'].hidden = true; p.sec(); p.c.api = (how) => (how === 'GET' ? Promise.reject(new Error('gone')) : Promise.resolve({ strip: false, times: 4 }));   // opened again, its settings not told: a change still holds
  p.ids['#cn-dlg'].hidden = false; p.sec(); await wait(); on.checked = false; on.onchange(); await wait(); got.push(see()); out(got);
})();""")
    assert got == [[True, True, 1], [True, True, 1], [True, True, 1], [True, True, 4], [True, True, 4], [{"strip": False}, {"strip": True}, {"times": 4}, {"strip": False}], "toast no", [True, False, 4]]
