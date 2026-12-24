"""Practice trading's page part (web/practice.js) in node, with the page around it stubbed (practice_dom.js) and the replay's own
functions as web/app.js has them: what it asks the server and when, the questions, the keys, the texts, the labels."""
import json
import re
import subprocess
from pathlib import Path

from test_hunt_web_chart import WEB, app_part, needs_node

pytestmark = needs_node

HERE = Path(__file__).resolve().parent
PRACTICE = (WEB / "practice.js").read_text()
REPLAY = ["barEnd", "shownCount", "replayUi", "replayPicking", "replayStart", "replayLoad", "replayStep", "replayPlay", "replayPause", "replayExit"]


def page(js: str, practice: str = PRACTICE, parts=()) -> dict:
    """js in the page (practice_dom.js); what it logs last."""
    src = (HERE / "practice_dom.js").read_text().replace("/*APP*/", "\n".join(app_part(p) for p in [*REPLAY, *parts]))
    src = src.replace("/*PRACTICE*/", practice).replace("/*TEST*/", js)
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "practice:" not in r.stderr, r.stderr   # a fault that one of its catches took
    return json.loads(r.stdout.strip().split("\n")[-1])


# ---- when it asks the server ------------------------------------------------------------------------------------------------------

def test_stepping_with_nothing_at_stake_asks_nothing():
    out = page("""
await replay();
const n = asked.length;
for (let i = 0; i < 5; i++) await step();
console.log(JSON.stringify({ more: asked.length - n, idx: S.replay.idx, seen: asked.filter((x) => x.path.startsWith('/api/practice/seen?')).length, bar: bar() }));
""")
    assert out["more"] == 0 and out["idx"] == 15 and out["seen"] == 1   # (whether an order here would be marked: once, at the start)
    assert "Flat" in out["bar"]


def test_a_step_waits_for_the_answer_of_the_one_before():
    """With a trade on, each step moves the run on the server; the next bar is drawn only after its answer, and ⏭ pressed
    meanwhile is done then, once."""
    out = page("""
await replay();
holds();
button('Buy').click(); await calm();
let go; const wait = srv.act;
srv.act = (a) => new Promise((r) => { go = () => r(wait(a)); });
await step();
const first = S.replay.idx;
await step(); await step();   // ⏭ twice while the answer is out
const during = { idx: S.replay.idx, acts: acts().length };
srv.act = wait;
go(); await calm();
const o = acts();
console.log(JSON.stringify({ first, during, idx: S.replay.idx, ops: o.map((a) => [a.op, (a.at - T0) / MIN, a.run]), ids: new Set(o.map((a) => a.id)).size, clock: (Practice.state.run.clock - T0) / MIN }));
""")
    assert out["first"] == 11 and out["during"] == {"idx": 11, "acts": 2}
    assert out["idx"] == 12
    assert out["ops"] == [["order", 10, None], ["advance", 11, 1], ["advance", 12, 1]] and out["ids"] == 3 and out["clock"] == 12


def test_playing_never_runs_ahead_of_the_answers():
    out = page("""
await replay();
holds();
button('Buy').click(); await calm();
const now = srv.act;
let most = 0, out = 0;
srv.act = async (a) => { out++; most = Math.max(most, out); await tick(12); out--; return now(a); };
replayPlay();   // 1,000 bars a second
await tick(200);
replayPause();
await tick(30); await calm();
const ats = acts().slice(1).map((a) => (a.at - T0) / MIN);
console.log(JSON.stringify({ most, ats, idx: S.replay.idx }));
""")
    assert out["most"] == 1 and len(out["ats"]) > 3
    assert out["ats"] == list(range(11, 11 + len(out["ats"]))) and out["idx"] == out["ats"][-1]   # none skipped


def test_what_was_shown_is_stored_before_the_next_order():
    """The span the replay has shown goes through the same queue as the orders: an order never gets there before it."""
    out = page("""
view = { from: 2, to: 9 };
S.bars = bars(30);
await replay(10);
view = { from: 4, to: 10 };
await step();
holds();
replayPlay(); replayPause();   // a pause sends what was shown up to now
button('Buy').click(); await calm();
console.log(JSON.stringify(asked.filter((x) => x.method === 'POST').map((x) => [x.path.split('/').at(-1), x.body.op || [(x.body.lo - T0) / MIN, (x.body.hi - T0) / MIN]])));
""")
    assert out[0] == ["seen", [2, 10]]        # the live chart's bars in view when the replay started
    assert out[-1] == ["act", "order"]
    assert out[-2][0] == "seen" and out[-2][1][0] == 2   # from the left-most bar that was on the screen
    assert out[-2][1][1] >= 11


def test_the_left_most_bar_is_kept():
    """Scrolled back or a longer timeframe: from the earliest bar that was on the screen; zoomed in again it stays. On a chart of a
    day or more a bar: from the replay's start, its look-back tells nothing about how a day went."""
    out = page("""
view = { from: 8, to: 9 };
await replay(10);
const lo = () => (Practice.state.lo - T0) / MIN, got = [lo()];
view = { from: 3, to: 9 }; for (const f of viewSubs) f(); got.push(lo());
view = { from: 7, to: 9 }; for (const f of viewSubs) f(); await step(); got.push(lo());
replayExit(); await calm();
S.spec = '1D'; S.kind = 'time'; asked.length = 0;
await replay(10);
view = { from: 0, to: 9 }; for (const f of viewSubs) f();
got.push(lo());
replayExit(); await calm();
console.log(JSON.stringify({ got, day: asked.filter((x) => x.path.endsWith('/seen') && x.method === 'POST').map((x) => (x.body.lo - T0) / MIN) }));
""")
    assert out["got"] == [8, 3, 3, 10]
    assert all(lo == 10 for lo in out["day"])   # (and nothing for the bars in view before it)


def test_a_symbol_change_in_replay_begins_a_span_of_its_own_and_the_run_goes_on():
    out = page("""
await replay(10);
holds();
button('Buy').click(); await calm();
srv.act = (a) => ({ run: { ...runOf(a.at, {}, LONG), books: { ES: bookOf(LONG), NQ: bookOf() } }, fills: [], trades: [], said: [] });
S.symbol = 'NQ'; subscribe(); await calm();
const spans = asked.filter((x) => x.path.endsWith('/seen') && x.method === 'POST').map((x) => x.body.symbol);
console.log(JSON.stringify({ spans, ops: acts().map((a) => [a.op, a.symbol, a.run]), bar: bar() }));
""")
    assert "ES" in out["spans"]
    assert out["ops"] == [["order", "ES", None], ["advance", "NQ", 1]]
    assert "Also ES long 2 +$275.00" in out["bar"]


def test_a_replay_left_and_another_started_before_the_live_chart_is_back():
    """The replay's bars stay on the chart until the live ones are in: they are not the live chart's, with a last bar that goes on to
    now, and every day from the replay to now was not on the screen. Once the live ones are in, they count again."""
    out = page("""
const spans = () => asked.filter((x) => x.path.endsWith('/seen') && x.method === 'POST').map((x) => [(x.body.lo - T0) / MIN, x.body.hi >= began ? 'now' : (x.body.hi - T0) / MIN]);
const began = Date.now(), live = () => Array.from({ length: 5 }, (_, i) => ({ t: began - (30 - 3 * i) * MIN, o: 6900, h: 6901, l: 6899, c: 6900, v: 500, seq: i }));
S.spec = '500t'; S.kind = 'tick';
srv.replay = () => ({ kind: 'tick', spec: S.spec, bars: bars(60), next_at: null, end_at: T0 + 60 * MIN });
applyHistory({ bars: live() });
await replay(20); await step();
const first = spans();
asked.length = 0;
replayExit(); await calm();   // (S.bars: still the replay's, the live history is on its way)
const left = spans();
asked.length = 0;
await replay(40);
replayPlay(); replayPause(); await calm();   // (one bar on; a pause sends what was shown)
const again = spans();
replayExit(); await calm();
applyHistory({ bars: live() });
asked.length = 0;
await replay(50);
console.log(JSON.stringify({ first, left, again, back: spans() }));
""")
    assert len(out["first"]) == 2 and out["first"][0][1] == "now" and out["first"][1] == [0, 20]   # the live chart's bars, then the replay's
    assert out["left"] == [[0, 21]] and out["again"] == [[0, 41]]
    assert out["back"] == out["first"][:1]   # (the replay's own go ten seconds after the last)


def test_a_live_chart_that_ends_days_ago_shows_nothing_of_the_days_since():
    """The last bar of a tick chart has no known end. While it forms that is now; where no trade has come for days it is its session's
    end at most, or days that come in later (a gap fill) would count as seen."""
    out = page("""
S.spec = '500t'; S.kind = 'tick';
srv.replay = () => ({ kind: 'tick', spec: S.spec, bars: bars(60), next_at: null, end_at: T0 + 60 * MIN });
const D = 1440 * MIN, ago = Math.floor((Date.now() - T0) / D) - 9;   // 08:30 to 08:59 nine days ago or so
applyHistory({ bars: bars(30).map((b) => ({ ...b, t: b.t + ago * D })) });
view = { from: 0, to: 29 };
await replay(20);
const x = asked.find((a) => a.path.endsWith('/seen') && a.method === 'POST').body;
console.log(JSON.stringify([(x.lo - T0) / MIN - ago * 1440, (x.hi - T0) / MIN - ago * 1440]));
""")
    assert out[0] == 0 and 29 < out[1] <= 8.5 * 60   # 17:00 at the latest


def test_a_jump_whose_bars_do_not_come():
    """The chart still shows the bars it had: nothing between them and the time asked for is marked, no order is taken and the bar's
    clock is theirs. A step goes on from there; another jump is a jump from there."""
    out = page("""
srv.bars = 3000;
view = { from: 0, to: 9 };
await replay(10); await step(); await step();
asked.length = 0;
const good = srv.replay, posts = () => asked.filter((x) => x.method === 'POST').map((x) => (x.body.op ? [x.body.op, (x.body.since - T0) / MIN, (x.body.at - T0) / MIN] : [(x.body.lo - T0) / MIN, (x.body.hi - T0) / MIN]));
const fails = async (to) => { srv.replay = () => { throw err(502, 'Failed to fetch'); }; replayStart(T0 + to * MIN); await calm(); srv.replay = good; };
await fails(1500);
const failed = { toast: toasts.at(-1), buy: button('Buy').disabled, when: $('#rp-when').textContent, menu: practiceMenuItems(6897), bars: S.bars.length, pos: $('#pt-pos').textContent };
for (const f of viewSubs) f();   // scrolled meanwhile
fire('pagehide');
replayStart(T0 + 1400 * MIN); await calm();
const jumped = posts();
asked.length = 0;
// stepped on instead, after one that failed ahead and one that failed back
await fails(2000); await step();
const on = { at: (S.replay.at - T0) / MIN, buy: button('Buy').disabled, when: $('#rp-when').textContent, pos: $('#pt-pos').textContent };
await fails(5); await step();
holds({}); button('Buy').click(); await calm();
const stepped = posts();
asked.length = 0;
replayExit(); await calm();
console.log(JSON.stringify({ failed, jumped, on, stepped, left: posts() }));
""")
    assert out["failed"] == {"toast": "Failed to fetch", "buy": True, "when": "Dec 10 08:42", "menu": [], "bars": 12,
                             "pos": "Flat Jump again: no bars came"}
    assert out["jumped"] == [[0, 12]]   # what was on the screen as the first jump was made
    assert out["on"] == {"at": 1401, "buy": False, "when": "Dec 11 07:51", "pos": "Flat · No trades yet"}
    assert out["stepped"] == [[0, 1400], [0, 1401], ["order", 1402, 1402]] and out["left"] == [[0, 1402], ["end", 1402, 1402]]


def test_a_jump_that_fails_with_a_trade_open():
    """The run stays where the chart is: not moved to the time asked for, and the next jump's question is asked from there."""
    out = page("""
srv.bars = 3000;
await replay(20);
holds();
button('Buy').click(); await calm();
srv.replay = () => { throw err(502, 'Failed to fetch'); };
replayStart(T0 + 1500 * MIN); await calm(); await answerIt('Jump ahead');
const ats = [acts()[0].op, ...new Set(acts().map((a) => (a.at - T0) / MIN))];
srv.replay = null;
replayStart(T0 + 1000 * MIN); await calm();   // earlier than the one that failed, later than the chart
const ahead = question().title, pos = $('#pt-pos').textContent;
await answerIt('Stay');
replayStart(T0 + 5 * MIN); await calm();
const back = question().title;
srv.act = (a) => ({ run: runOf(a.at, { ended: 1 }), fills: [], trades: [], said: [] });
await answerIt('Close and go back');
const end = acts().filter((a) => a.op === 'end').map((a) => (a.at - T0) / MIN);
// Resume, and its bars do not come: the run waits at its own clock
srv.replay = () => { throw err(502, 'Failed to fetch'); };
srv.cfg = () => cfg({ open: [runOf(T0 + 30 * MIN, { id: 7 }, LONG)] });
srv.run = () => ({ run: runOf(T0 + 30 * MIN, { id: 7 }, LONG), fills: [], trades: [], said: [] });
replayExit(); await calm(); replayPicking(true); await calm();
asked.length = 0;
button('Resume').click(); await calm();
const still = acts().length;
replayStart(T0 + 25 * MIN); await calm();
const q = question().title;
await answerIt('Close and go back');
console.log(JSON.stringify({ ats, pos, ahead, back, end, still, q, then: acts().map((a) => [a.op, a.run, (a.at - T0) / MIN]) }));
""")
    assert out["ats"] == ["order", 20] and out["ahead"] == "Jump ahead to Dec 11 01:10?" and out["back"] == "Go back in time?"
    assert out["pos"] == "Long 2 @ 6900.25 +11 t +$275.00 Jump again: no bars came" and out["end"] == [20]
    assert out["still"] == 0 and out["q"] == "Go back in time?" and out["then"] == [["end", 7, 30]]


# ---- when the server does not answer, or says no --------------------------------------------------------------------------------------

def test_no_answer_pauses_and_the_same_action_goes_again():
    """The replay stops, nothing is drawn past the last answer, and the action goes again with its own id: never lost, never twice."""
    out = page("""
await replay();
holds();
button('Buy').click(); await calm();
const good = srv.act;
srv.act = () => { throw new TypeError('Failed to fetch'); };
replayPlay();
await calm();
const down = { playing: S.replay.playing, idx: S.replay.idx, toast: toasts.at(-1), pos: $('#pt-pos').textContent, buy: button('Buy').disabled };
srv.act = good;
replayPlay();   // ▶ tries again at once
await tick(20);
replayPause(); await calm();
const o = acts().filter((a) => a.op === 'advance');
console.log(JSON.stringify({ down, first: o.filter((a) => a.at === T0 + 11 * MIN).map((a) => a.id), lost: Practice.state.lost, idx: S.replay.idx, buy: button('Buy').disabled }));
""")
    assert out["down"] == {"playing": False, "idx": 11, "buy": True, "pos": "No answer from the server: ▶ tries again",
                           "toast": "Practice: no answer from the server. The replay is paused; press ▶ to go on."}
    assert len(out["first"]) >= 2 and len(set(out["first"])) == 1
    assert not out["lost"] and out["idx"] > 11 and not out["buy"]


def test_a_refusal_says_why_with_the_last_price():
    out = page("""
await replay();
holds();
button('Buy').click(); await calm();
const good = srv.act;
srv.act = (a) => { if (a.op === 'protect') throw err(400, "A long's stop goes below the last price."); return good(a); };
Practice.state.on = true;
menuShown = null;
const items = practiceMenuItems(6897);
items.find((x) => x.label?.includes('Stop')).fn(); await calm();
const no = toasts.at(-1);
srv.act = () => { throw err(503, "Nothing was recorded: the database can't be written right now."); };
replayPlay(); await calm();
const full = { toast: toasts.at(-1), playing: S.replay.playing };
srv.act = good; await step();
console.log(JSON.stringify({ no, full, last: acts().at(-1).op, clock: (Practice.state.run.clock - T0) / MIN, idx: S.replay.idx }));
""")
    assert out["no"] == "Practice: A long's stop goes below the last price. Last price: 6903.00."
    assert out["full"] == {"toast": "Practice: Nothing was recorded: the database can't be written right now.", "playing": False}
    assert out["last"] == "advance" and out["clock"] == out["idx"]   # the next step brings the run to the page's clock


def test_a_run_deleted_or_taken_further_elsewhere():
    out = page("""
await replay();
holds();
button('Buy').click(); await calm();
srv.act = () => { throw err(404, 'That practice run was deleted.'); };
await step();
const gone = { toast: toasts.at(-1), pos: $('#pt-pos').textContent, run: Practice.state.run };
holds();
button('Buy').click(); await calm();
srv.act = () => { throw err(409, 'This practice run has already gone past that time.'); };
srv.run = () => ({ run: runOf(T0 + 30 * MIN, {}, LONG), fills: [], trades: [], said: [] });
await step(); await tick(50); await calm();
console.log(JSON.stringify({ gone, asked: acts().length, at: (S.replay.at - T0) / MIN, toast: toasts.find((t) => t.includes('another device')) }));
""")
    assert out["gone"] == {"toast": "That practice run was deleted.", "pos": "Flat · No trades yet", "run": None}
    assert out["at"] == 30 and out["asked"] == 4   # it stays there: no asking after the other device
    assert out["toast"] == "This practice run went on on another device, to Dec 10 09:00: the replay goes there."


def test_a_server_without_it_and_a_page_without_it():
    """No button and no Random day where the server has no practice trading; and app.js runs on without this file at all."""
    out = page("""
srv.cfg = () => { throw err(404, 'Not Found'); };
replayPicking(true); await calm();
const pick = find(document.body, (e) => e.className === 'pt-split')[0].hidden;
await replay();
await step(); await step();
console.log(JSON.stringify({ pick, toggle: $('#rp-practice').hidden, bar: $('#pt-bar').hidden, idx: S.replay.idx, on: practiceOn(), menu: practiceMenuItems(6900) }));
""")
    assert out == {"pick": True, "toggle": True, "bar": True, "idx": 12, "on": False, "menu": []}
    plain = page("""
store.ptOn = '1'; replayStart(T0 + 10 * MIN); await calm();
await step(); await step();
const at = S.replay.at;
replayExit(); await calm();
console.log(JSON.stringify({ at: (at - T0) / MIN, live: S.replay, asked: asked.filter((x) => x.path.startsWith('/api/practice')).length }));
""", practice="")
    assert plain == {"at": 12, "live": None, "asked": 0}


def test_a_fault_in_it_leaves_the_replay_as_it_is():
    src = (HERE / "practice_dom.js").read_text().replace("/*APP*/", "\n".join(app_part(p) for p in REPLAY)).replace("/*PRACTICE*/", PRACTICE)
    src = src.replace("/*TEST*/", """
for (const k of ['ui', 'start', 'gate', 'menu', 'on', 'run']) Practice[k] = () => { throw new Error('broken'); };
replayStart(T0 + 10 * MIN); await calm();
await step();
console.log(JSON.stringify({ idx: S.replay.idx, on: practiceOn(), menu: practiceMenuItems(6900), run: practiceRun() }));
""")
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().split("\n")[-1]) == {"idx": 11, "on": False, "menu": [], "run": None}


# ---- the close ----------------------------------------------------------------------------------------------------------------------------

CLOSE = """
srv.bars = 500;
await replay(447);   // 15:57
srv.act = (a) => ({ run: runOf(a.at, { close_at: T0 + (a.at < T0 + 450 * MIN ? 450 : 452) * MIN }, LONG), fills: [], trades: [], said: [] });   // 16:00, then another
button('Buy').click(); await calm();
"""


def test_the_close_is_asked_once():
    out = page(CLOSE + """
await step(); await step();
const before = { q: question(), idx: S.replay.idx };
await step();   // the bar that ends at the close
const q = question(), idx = S.replay.idx;
await step();   // still open: nothing moves
const held = S.replay.idx;
await answerIt('Hold');
const after = { idx: S.replay.idx, q: question() };
await step(); await step();
const second = question().title;
await answerIt('Close at');
console.log(JSON.stringify({ before, q, idx, held, after, second, flat: acts().filter((a) => a.op === 'flat').map((a) => [a.on, (a.at - T0) / MIN]), end: S.replay.idx }));
""")
    assert out["before"] == {"q": None, "idx": 449}
    assert out["q"] == {"title": "The market closes at 16:00", "text": "You are long 2 ES from 6900.25.", "buttons": ["Hold", "Close at 15:59"]}
    assert out["idx"] == out["held"] == 449 and out["after"] == {"idx": 450, "q": None}
    assert out["second"] == "The market closes at 16:02" and out["flat"] == [[True, 451]] and out["end"] == 452


def test_the_close_playing_and_the_other_rules():
    """While it plays the question pauses it and the answer plays on; Close it asks nothing; Hold does nothing; a chart of days has no
    close (the server gives none); a close that could not be written is asked again."""
    out = page(CLOSE.replace("452", "900") + """
replayPlay(); await tick(60); await calm();
const q = question()?.title, idx = S.replay.idx, playing = S.replay.playing;
await tick(420);
button('Hold').click(); await tick(30);
const on = S.replay.playing && S.replay.idx > 450;
replayPause(); await calm();
Practice.state.cfg.at_close = 'close';
holds(LONG, { close_at: S.replay.at + MIN }); Practice.state.advanced = ''; replayUi(); await calm();
let n = S.replay.idx;
await step();
const close = { q: question(), op: acts().filter((a) => a.op === 'flat').length, moved: S.replay.idx - n };
Practice.state.cfg.at_close = 'hold';
holds(LONG, { close_at: S.replay.at + MIN }); Practice.state.advanced = ''; replayUi(); await calm();
n = S.replay.idx;
await step();
const hold = { q: question(), op: acts().filter((a) => a.op === 'flat').length, moved: S.replay.idx - n };
Practice.state.cfg.at_close = 'close';
const next = S.replay.at + MIN;
holds(LONG, { close_at: next }); Practice.state.advanced = ''; replayUi(); await calm();
const good = srv.act;
srv.act = () => { throw err(503, "Nothing was recorded"); };
n = S.replay.idx;
await step();
const failed = S.replay.idx - n;
srv.act = good;
await step();
const again = { op: acts().filter((a) => a.op === 'flat').length, moved: S.replay.idx - n };
holds(LONG, { close_at: null }); Practice.state.cfg.at_close = 'ask'; await step();
console.log(JSON.stringify({ q, idx, playing, on, close, hold, failed, again, day: question() }));
""")
    assert out["q"] == "The market closes at 16:00" and out["idx"] == 449 and out["playing"] is False and out["on"]
    assert out["close"] == {"q": None, "op": 1, "moved": 1}
    assert out["hold"] == {"q": None, "op": 1, "moved": 1}
    assert out["failed"] == 0 and out["again"] == {"op": 3, "moved": 1}   # not stepped past a close that was not taken care of
    assert out["day"] is None


def test_a_close_chosen_for_orders_cancelled_since():
    """While it plays, by the rule Close it: the orders cancelled by hand before the last bar comes, then a new one. The rule is for that
    one too."""
    out = page(CLOSE + """
Practice.state.cfg.at_close = 'close';
const order = (n) => ({ id: n, side: 1, type: 'limit', qty: 1, price: 6890, exit: false, stop: null, target: null, name: 'Buy limit' });
let orders = [order(1)], flat = null;
srv.act = (a) => { if (a.op === 'close') { orders = []; flat = null; } if (a.op === 'order') orders = [order(2)]; if (a.op === 'flat') flat = T0 + 449 * MIN;
  return { run: runOf(a.at, { close_at: T0 + 450 * MIN, flat_at: flat }, { orders }), fills: [], trades: [], said: [] }; };
await step(); await step();
S.replay.playing = true;   // (its timer's next round is a second away)
replayStep(); await calm();
const chosen = { idx: S.replay.idx, flat: Practice.state.run.flat_at === flat };
button('Cancel orders').click(); await calm();
practiceMenuItems(6890).find((x) => x.label?.includes('limit')).fn(); await calm();
replayStep(); await calm(); replayStep(); await calm();
console.log(JSON.stringify({ chosen, idx: S.replay.idx, ops: acts().map((a) => a.op).filter((x) => x !== 'advance'), q: question() }));
""")
    assert out["chosen"] == {"idx": 449, "flat": True}
    assert out["ops"] == ["order", "flat", "close", "order", "flat"] and out["idx"] == 450 and out["q"] is None


# ---- going back, jumping, leaving, coming back ------------------------------------------------------------------------------------------------

def test_going_back_with_a_trade_open():
    out = page("""
await replay(20);
holds();
button('Buy').click(); await calm();
replayStart(T0 + 5 * MIN); await calm();
const q = question(), at = (S.replay.at - T0) / MIN;
await answerIt('Stay');
const stayed = { at: (S.replay.at - T0) / MIN, ended: acts().some((a) => a.op === 'end') };
replayStart(T0 + 5 * MIN); await calm();
srv.act = (a) => ({ run: runOf(a.at, a.op === 'end' ? { ended: 1 } : {}, a.op === 'end' ? {} : LONG), fills: [], trades: [], said: [] });
await answerIt('Close and go back');
console.log(JSON.stringify({ q, at, stayed, end: acts().filter((a) => a.op === 'end').map((a) => [a.why, (a.at - T0) / MIN]), now: (S.replay.at - T0) / MIN, run: Practice.state.run, seen: Practice.state.seen }));
""")
    assert out["q"]["title"] == "Go back in time?" and out["q"]["buttons"] == ["Stay", "Close and go back"]
    assert out["q"]["text"] == ("You are long 2 ES from 6900.25. Going back ends this run: the position closes at the last price shown "
                                "(6903.00, less slippage) and counts in your results. Orders are cancelled.")
    assert out["at"] == 20 and out["stayed"] == {"at": 20, "ended": False}
    assert out["end"] == [["back", 20]] and out["now"] == 5 and out["run"] is None
    assert out["seen"] is not None   # asked anew: what is ahead of this clock has been shown now


def test_going_back_says_where_the_trade_goes():
    out = page("""
await replay(20);
const says = async (books) => { srv.act = (a) => ({ run: { ...runOf(a.at), books }, fills: [], trades: [], said: [] }); if (!acts().length) button('Buy').click(); else await step(); await calm();
  replayStart(T0 + 5 * MIN); await calm(); const t = question().text; await answerIt('Stay'); return /shown (.*)$/.exec(t)[1]; };
const nq = bookOf({ ...LONG, last: 25000 });
console.log(JSON.stringify([await says({ ES: bookOf({ ...LONG, seen: 1 }) }), await says({ ES: bookOf({ ...LONG, seen: 2 }) }), await says({ ES: bookOf(LONG), NQ: nq }), await says({ ES: bookOf(LONG), NQ: { ...nq, seen: 1 } })]));
""")
    assert out == ["(6903.00, less slippage) and is kept apart from your results (seen before). Orders are cancelled.",
                   "(6903.00, less slippage) and is kept apart from your results (today's session). Orders are cancelled.",
                   "(6903.00, 25000.00, less slippage) and counts in your results. Orders are cancelled.",
                   "(6903.00, 25000.00, less slippage). ES counts in your results, NQ is kept apart from your results (seen before). Orders are cancelled."]


def test_since_when_the_chart_has_shown_its_symbol():
    """Sent with every action: what the server marks as shown begins there. A jump, back or ahead, and another symbol begin anew. A
    flat run ends where a jump goes to another day."""
    out = page("""
srv.bars = 3000;
await replay(10);
const sent = () => acts().map((a) => [a.op, (a.since - T0) / MIN, (a.at - T0) / MIN]);
holds({}); button('Buy').click(); await calm(); await step();
holds(); button('Buy').click(); await calm(); await step();
const first = sent();
asked.length = 0;
replayStart(T0 + 1500 * MIN); await calm(); await answerIt('Jump ahead');   // a trade open, over a day
await step();
const open = sent();
asked.length = 0;
holds({}); Practice.state.advanced = ''; await step();
replayStart(T0 + 1600 * MIN); await calm();   // flat, the same day: the run goes on
button('Buy').click(); await calm();
const same = [sent(), acts().at(-1).run];
asked.length = 0;
replayStart(T0 + 2940 * MIN); await calm();
const day = [sent(), Practice.state.run];
asked.length = 0;
holds(); button('Buy').click(); await calm();
srv.act = (a) => ({ run: { ...runOf(a.at, {}, LONG), books: { ES: bookOf(LONG), NQ: bookOf() } }, fills: [], trades: [], said: [] });
await step();
S.symbol = 'NQ'; subscribe(); await calm(); await step();
console.log(JSON.stringify({ first, open, same, day, nq: sent() }));
""")
    assert out["first"] == [["order", 10, 10], ["order", 10, 11], ["advance", 10, 12]]
    assert out["open"] == [["advance", 1500, 1500], ["advance", 1500, 1501]]
    assert out["same"] == [[["advance", 1500, 1502], ["order", 1600, 1600]], 1]
    assert [d[0] for d in out["day"][0]] == ["end"] and out["day"][1] is None
    assert out["nq"] == [["order", 2940, 2940], ["advance", 2940, 2941], ["advance", 2941, 2941], ["advance", 2941, 2942]]


def test_going_back_flat_and_jumping_ahead():
    out = page("""
await replay(20);
holds({});
button('Buy').click(); await calm();
replayStart(T0 + 5 * MIN); await calm();   // flat, nothing working: no question, that run is over
const flat = { q: question(), at: (S.replay.at - T0) / MIN, end: acts().filter((a) => a.op === 'end').length, run: Practice.state.run };
holds();
button('Buy').click(); await calm();
replayStart(T0 + 25 * MIN); await calm();
const q = question();
await answerIt('Jump ahead');
console.log(JSON.stringify({ flat, q, at: (S.replay.at - T0) / MIN, last: [acts().at(-1).op, (acts().at(-1).at - T0) / MIN] }));
""")
    assert out["flat"] == {"q": None, "at": 5, "end": 1, "run": None}
    assert out["q"] == {"title": "Jump ahead to Dec 10 08:55?", "buttons": ["Stay", "Jump ahead"],
                        "text": "You are long 2 ES from 6900.25. Your position and orders stay in the market on the way and can fill."}
    assert out["at"] == 25 and out["last"] == ["advance", 25]


def test_leaving_and_resuming():
    out = page("""
await replay(20);
holds();
button('Buy').click(); await calm();
srv.cfg = () => cfg({ open: [runOf(T0 + 20 * MIN, {}, LONG)] });
srv.run = () => ({ run: runOf(T0 + 20 * MIN, {}, LONG), fills: [], trades: [], said: [] });
replayExit(); await calm();
const left = { toast: toasts.at(-1), end: acts().some((a) => a.op === 'end'), bar: $('#pt-bar').hidden, edge: $('#chart-wrap').className };
replayPicking(true); await calm();
const b = button('Resume');
const text = b.textContent;
b.click(); await calm();
console.log(JSON.stringify({ left, text, at: (S.replay.at - T0) / MIN, q: question(), pos: $('#pt-pos').textContent }));
""")
    assert out["left"]["toast"] == "Practice paused at Dec 10 08:50 with long 2 ES. Replay, then Resume, to carry on."
    assert out["left"]["end"] is False and out["left"]["bar"] and "pt-on" not in out["left"]["edge"]
    assert out["text"] == "Resume: long 2 ES, Dec 10 08:50"
    assert out["at"] == 20 and out["q"] is None and out["pos"] == "Long 2 @ 6900.25 +11 t +$275.00"


def test_an_earlier_run_left_open_is_asked_about():
    out = page("""
srv.cfg = () => cfg({ open: [runOf(T0 + 3 * MIN, { id: 7 }, { qty: 1, avg: 6912.25, last: 6912 })] });
await replay(20);
const q = question();
srv.act = (a) => ({ run: runOf(a.at, { id: a.run, ended: 1 }), fills: [], trades: [], said: [] });
srv.cfg = () => cfg();
await answerIt('Close it there');
const e = acts().at(-1);
console.log(JSON.stringify({ q, e: [e.run, e.op, e.why, (e.at - T0) / MIN, e.symbol], toast: toasts.at(-1), left: question() }));
""")
    assert out["q"] == {"title": "You left a practice trade open", "text": "Long 1 ES from 6912.25, Dec 10 08:33.", "buttons": ["Resume it", "Close it there"]}
    assert out["e"] == [7, "end", "data", 3, "ES"] and out["toast"] == "Practice: long 1 ES is closed at the last price it had." and out["left"] is None


def test_the_goodbye_of_a_flat_run():
    out = page("""
await replay(20);
holds({}, { net: 340, ntrades: 5, nseen: 1, seen_net: -110 });
button('Buy').click(); await calm();
const run = $('#pt-run').textContent, title = $('#pt-run').title;
replayExit(); await calm();
console.log(JSON.stringify({ run, title, toast: toasts.at(-1), end: acts().at(-1).op }));
""")
    assert out["run"] == "Run +$340.00 · 5 trades · 1 seen apart"
    assert out["title"] == "Since you started at Dec 10 08:30, trades that are finished. Seen before, not in it: 1 trade, −$110.00. All of the session: Results."
    assert out["toast"].startswith("Practice: 5 trades, +$340.00 · 1 trade seen before kept apart, −$110.00. They are in ")
    assert out["end"] == "end"


# ---- the bar ----------------------------------------------------------------------------------------------------------------------------------------

def test_the_bar_flat_waiting_and_long():
    out = page("""
await replay(20);
const flat = $('#pt-pos').textContent, ring = () => $('#rp-step').classList.contains('pt-ring');
const market = { id: 1, side: 1, type: 'market', qty: 2, price: null, exit: false, stop: 16, target: null, name: 'Buy market' };
holds({ orders: [market] });
button('Buy').click(); await calm();
const wait = $('#pt-pos').textContent, r1 = ring();
srv.act = (a) => ({ run: runOf(a.at, { opens: T0 + 510 * MIN }, { orders: [market] }), fills: [], trades: [], said: [] });
await step();
const shut = $('#pt-pos').textContent;
holds(); await step();
const long = { pos: $('#pt-pos').textContent, ring: ring(), be: button('Break-even').disabled };
holds({ ...LONG, last: 6900.25, open_pts: 0, open_usd: 0 }); await step();
const even = { pos: $('#pt-pos').textContent, be: button('Break-even').disabled, why: button('Break-even').title };
holds({ ...LONG, qty: -1, last: 6901.5, open_pts: -1.25, open_usd: -62.5 }); await step();
const short = $('#pt-pos').textContent;
holds({}); await step();
console.log(JSON.stringify({ flat, wait, r1, shut, long, even, short, risk: $('#pt-risk').textContent, stop: $('#pt-stop').value }));
""")
    assert out["flat"] == "Flat · No trades yet"
    assert out["wait"].strip() == "Buy 2 at market: fills at the next trade. Press ▶ or ⏭" and out["r1"]
    assert out["shut"].strip() == "Buy 2 at market: fills when the market opens (17:00). Press ▶ or ⏭"
    assert out["long"] == {"pos": "Long 2 @ 6900.25 +11 t +$275.00", "ring": False, "be": False}
    assert out["even"] == {"pos": "Long 2 @ 6900.25 0 t $0.00", "be": True, "why": "The last price is not past your entry: a stop there would fill at once"}
    assert out["short"] == "Short 1 @ 6900.25 −5 t −$62.50"
    assert out["risk"] == "$250" and out["stop"] == "5.00"


def test_a_trade_that_will_be_marked_says_so():
    out = page("""
srv.seen = () => ({ now: 1, until: T0 + 150 * MIN });
await replay(20);
const a = $('#pt-seen').textContent;
srv.seen = () => ({ now: 1, until: null }); Practice.state.seen = null; await step();
const b = $('#pt-seen').textContent;
srv.seen = () => ({ now: 2, until: null }); Practice.state.seen = null; await step();
const c = $('#pt-seen').textContent, why = $('#pt-seen').title;
srv.seen = () => ({ now: 0, until: null }); Practice.state.seen = null; await step();
console.log(JSON.stringify({ a, b, c, why, none: $('#pt-seen').hidden }));
""")
    assert (out["a"], out["b"], out["c"], out["none"]) == ("Seen before until 11:00", "Seen before", "Today's session", True)
    assert "session trading right now" in out["why"]


def test_seen_is_asked_again_when_the_clock_passes_it():
    out = page("""
srv.seen = (at) => (at < T0 + 23 * MIN ? { now: 1, until: T0 + 23 * MIN } : { now: 0, until: null });
await replay(20);
const chips = [];
for (let i = 0; i < 6; i++) { chips.push($('#pt-seen').hidden ? '' : $('#pt-seen').textContent); await step(); }
console.log(JSON.stringify({ chips, n: asked.filter((x) => x.path.startsWith('/api/practice/seen?')).length }));
""")
    assert out == {"chips": ["Seen before until 08:53"] * 3 + [""] * 3, "n": 2}


def test_what_an_order_carries():
    """The size, the stop and the target of the bar, each symbol its own, saved a moment later in one request; points or ticks."""
    out = page("""
await replay(20);
holds({});
const type = (id, v) => { const i = $(id); i.focus(); i.value = v; i.onchange(); i.blur(); };
type('#pt-qty', '3'); button('+').click();
type('#pt-stop', '4'); type('#pt-target', '8.1'); type('#pt-stop', '3000');
const on = [$('#pt-stop-on').checked, $('#pt-target-on').checked], risk = $('#pt-risk').textContent;
button('pts').click();
const ticks = [$('#pt-stop').value, $('#pt-target').value];
type('#pt-stop', '10001'); type('#pt-stop', '0'); type('#pt-qty', '101'); type('#pt-qty', 'x');
await tick(450);
const saved = asked.filter((x) => x.path.endsWith('/settings')).map((x) => x.body);
button('Buy').click(); await calm();
$('#pt-stop-on').checked = false; $('#pt-stop-on').onchange();
button('Sell').click(); await calm();
const o = acts().filter((a) => a.op === 'order').map((a) => pick(a, 'side', 'type', 'qty', 'stop', 'target', 'tied', 'rth', 'daily', 'have'));
console.log(JSON.stringify({ on, risk, ticks, saved, o, stop: $('#pt-stop').value, qty: $('#pt-qty').value, toasts }));
""")
    assert out["on"] == [True, True] and out["risk"] == "$800 : $1,600"
    assert out["ticks"] == ["16", "32"]
    assert out["saved"] == [{"symbol": "ES", "set": {"qty": 4, "stop": 16, "stop_on": True, "target": 32, "target_on": True, "unit": "ticks"}}]
    same = {"type": "market", "qty": 4, "target": 32, "tied": False, "rth": False, "daily": False, "have": 0}
    assert out["o"] == [{"side": 1, "stop": 16, **same}, {"side": -1, "stop": None, **same}]
    assert out["stop"] == "16" and out["qty"] == "4"   # what can't be is put back, and said
    assert out["toasts"][:4] == ["Practice: at most 2,500 points.", "Practice: at most 10,000 ticks.", "Practice: at least one tick.", "Practice: 1 to 100 contracts."]


def test_closing_reversing_and_cancelling():
    out = page("""
await replay(20);
holds();
button('Buy').click(); await calm();
button('Break-even').click(); button('Reverse').click(); button('Close').click(); await calm();
holds({ orders: [{ id: 4, side: 1, type: 'limit', qty: 1, price: 6897, exit: false, stop: null, target: null, name: 'Buy limit' }] });
await step();
const b = button('Cancel orders').textContent;
button('Cancel orders').click(); await calm();
$('#rp-practice').click();   // Practice stays while an order works
const stays = [practiceOn(), toasts.at(-1)];
holds({}); await step();
$('#rp-practice').click();
console.log(JSON.stringify({ ops: acts().map((a) => pick(a, 'op', 'stop', 'qty')).filter((a) => a.op !== 'advance'), b, stays, off: practiceOn(), kept: store.ptOn }));
""")
    assert out["ops"][1:] == [{"op": "breakeven"}, {"op": "reverse", "stop": 20}, {"op": "close"}, {"op": "close"}]
    assert out["b"] == "Cancel orders"
    assert out["stays"] == [True, "You have 1 working order. The practice bar stays while a trade or an order is open."]
    assert out["off"] is False and out["kept"] == "0"


def test_the_last_bar_there_is():
    """No trade is left for a market order to fill on: Close ends the run at the last price, and says so."""
    out = page("""
srv.bars = 21;
await replay(20);
holds();
button('Buy').click(); await calm();
await step();
srv.act = (a) => ({ run: runOf(a.at, { ended: 1 }), fills: [], trades: [], said: [] });
button('Close').click(); await calm();
console.log(JSON.stringify({ last: pick(acts().at(-1), 'op', 'why'), toast: toasts.at(-1) }));
""")
    assert out == {"last": {"op": "end", "why": "data"}, "toast": "Practice: no more stored bars, so it closed at the last price, less slippage."}


def test_what_a_fill_says():
    out = page("""
await replay(20);
let n = 0;   // as the server makes them: no two in one millisecond, each with its order (a position's own stop and target: none)
const f = (name, side, qty, price, mark = '', order = '') => ({ exec_id: `P${++n}`, order_id: order, symbol: 'ES', ts: T0 + n, price, qty, side, name, basis: 'minute', seen: 0, mark, trade: 1 });
const say = async (...fills) => { srv.act = (a) => ({ run: runOf(a.at, { nfills: Practice.state.fills.length + fills.length }, LONG), fills, trades: [], said: [] }); await step(); return toasts.at(-1); };
button('Buy');
srv.act = (a) => ({ run: runOf(a.at, {}, LONG), fills: [], trades: [], said: [] }); button('Buy').click(); await calm();
const out = [await say(f('Buy market', 1, 2, 6900.25)), await say(f('Stop', -1, 2, 6908, 'stop assumed')), await say(f('Target', -1, 1, 6920)), await say(f('Sell limit', -1, 1, 6908)),
  await say(f('Sell market', -1, 2, 6913.75, '', '7'), f('Sell market', -1, 1, 6913.75, '', '7')),
  await say(f('Stop', -1, 1, 6908), f('Sell market', -1, 1, 6908, '', '8')), await say(f('Buy limit', 1, 1, 6900, '', '9'), f('Buy limit', 1, 1, 6900, '', '10'))];
srv.act = (a) => ({ run: runOf(a.at, { nfills: Practice.state.fills.length }, LONG), fills: [], trades: [], said: ['The contract rolled here: 1 working order cancelled.'] }); await step();
console.log(JSON.stringify([...out, toasts.at(-1)]));
""")
    assert out == ["Practice: bought 2 @ 6900.25.",
                   "Practice: stopped out, sold 2 @ 6908.00. The minute's trades are not stored: the stop was counted.",
                   "Practice: target reached, sold 1 @ 6920.00.", "Practice: sold 1 @ 6908.00 (limit).",
                   "Practice: sold 3 @ 6913.75.",
                   "Practice: stopped out, sold 1 @ 6908.00, then sold 1 @ 6908.00.",   # two orders: two trades said
                   "Practice: bought 1 @ 6900.00 (limit), then bought 1 @ 6900.00 (limit).", "Practice: the contract rolled here: 1 working order cancelled."]


def test_in_a_position_the_bar_shows_that_trades_stop_and_target():
    """Row two holds the next order's stop and target while flat. In a position they would be taken for the trade's: its own stand
    there instead, in price and dollars, to change, take away or set."""
    out = page("""
await replay(20);
const u = () => ({ next: ['#pt-stop', '#pt-target', '#pt-risk'].map((id) => { let e = $(id); while (e && !e.hidden && e.id !== 'pt-two') e = e.parentNode; return !e?.hidden; }), own: ['#pt-own-stop', '#pt-own-target'].map((id) => ($(id).hidden ? null : $(id).textContent)) });
const flat = u();
holds(); button('Buy').click(); await calm();
const long = u(), rev = button('Reverse').title;
$('#pt-own-stop').click();
const items = menuShown.map((x) => x.label);
menuShown.find((x) => x.label === 'Remove').fn(); await calm();
typed = '6908.25'; $('#pt-own-target').click(); await calm();
typed = '6897'; $('#pt-own-stop').click(); menuShown[0].fn(); await calm();
const sent = acts().slice(1).map((a) => pick(a, 'op', 'stop', 'target'));
mq.matches = true; holds({ ...LONG, qty: -1, target: 6890 }); await step();
const pad = u();
Practice.state.cfg.sym.stop_on = false; Practice.state.cfg.sym.target_on = true; await step();
console.log(JSON.stringify({ flat, long, rev, items, sent, pad, rev2: button('Reverse').title }));
""")
    assert out["flat"] == {"next": [True] * 3, "own": [None, None]}
    assert out["long"] == {"next": [False] * 3, "own": ["Stop 6896.25  −$400.00", "+ Target"]}
    assert out["items"] == ["Change price…", "Break-even", "Remove"]
    assert out["sent"] == [{"op": "protect", "stop": None}, {"op": "protect", "target": 6908.25}, {"op": "protect", "stop": 6897}]
    assert out["pad"]["own"] == ["Stop 6896.25  +$200", "Target 6890.00  +$513"]
    assert out["rev"] == "Practice: sell 4 at market, so long becomes short, with a stop 5.00 points away and no target"
    assert out["rev2"].endswith("so short becomes long, with no stop and a target 10.00 points away")


def test_the_clock_beside_the_replays_buttons():
    """With Practice on it is the time orders are placed at, as in every message; off, the last bar's own as ever."""
    out = page("""
await replay(20);
const at = () => $('#rp-when').textContent, on = at();
$('#rp-practice').click();
const off = at();
$('#rp-practice').click();
const again = at();
holds(); button('Buy').click(); await calm();
replayExit(); await calm();
console.log(JSON.stringify({ on, off, again, toast: toasts.at(-1) }));
""")
    assert out["on"] == out["again"] == "Dec 10 08:50" and out["off"] == "Dec 10 08:49"
    assert "paused at Dec 10 08:50" in out["toast"]


def test_a_low_window_keeps_the_rest_in_the_menu():
    """A phone on its side, a chart of a 2 x 2 layout: what its one row leaves out is in the ⋯ menu."""
    out = page("""
lowMq.matches = true;
await replay(20);
const items = () => { $('#pt-one').children.at(-1).onclick({}); return menuShown.filter((x) => x !== 'sep').map((x) => x.label + (x.disabled ? ' (off)' : '')); };
const flat = items();
typed = '7.5'; menuShown.find((x) => x.label.startsWith('Target with')).fn(); await calm();
typed = ''; items(); menuShown.find((x) => x.label.startsWith('Stop with')).fn(); await calm();
const set = pick(Practice.state.cfg.sym, 'stop_on', 'target', 'target_on');
holds(); button('Buy').click(); await calm();
const long = items(), pos = $('#pt-pos').textContent;
menuShown.find((x) => x.label === 'Reverse').fn(); await calm();
lowMq.matches = false; await step();
console.log(JSON.stringify({ flat, set, long, pos, op: acts().at(-2).op, else: items() }));
""")
    rest = ["Jump to another time…", "Practice off"]
    assert out["flat"][:4] == ["Stop with the next order: 5.00 points…", "Target with the next order: none…", *rest]
    assert out["set"] == {"stop_on": False, "target": 30, "target_on": True}
    assert out["long"][:6] == ["Stop 6896.25…", "Set a target…", "Break-even", "Reverse", *rest] and out["op"] == "reverse"
    assert not set(out["else"]) & {*rest, "Reverse"} and "Results…" in out["else"]


def test_a_finished_seen_trade_on_a_phone():
    """It has no hover: a trade kept apart is said in the bar, not shown as no trade at all."""
    out = page("""
mq.matches = true;
await replay(20);
const said = async (more) => { holds({}, more); if (!acts().length) button('Buy').click(); else { Practice.state.advanced = ''; Practice.state.run = runOf(S.replay.at, more, { orders: [1] }); replayUi(); } await calm(); return find($('#pt-pos'), (e) => /dim/.test(e.className))[0]?.textContent; };
console.log(JSON.stringify([await said({ nseen: 1, seen_net: -233.16 }), await said({ net: 66.84, ntrades: 1, nseen: 1, seen_net: -233.16 }), await said({ net: 66.84, ntrades: 1 })]));
""")
    assert out == [" · Seen: −$233.16 · 1 trade", " · +$66.84 · 1 trade · 1 seen", " · +$66.84 · 1 trade"]


def test_the_mark_of_the_open_trade_stays_and_comes_before_the_words_that_can_be_cut():
    out = page("""
mq.matches = true;
srv.seen = () => ({ now: 1, until: T0 + 21 * MIN });
await replay(20);
const market = { id: 1, side: 1, type: 'market', qty: 2, price: null, exit: false, stop: 16, target: null, name: 'Buy market' };
const chip = () => [$('#pt-seen').hidden ? '' : $('#pt-seen').textContent, find($('#pt-pos'), (e) => /pt-gold/.test(e.className)).map((e) => e.textContent).join()];
srv.act = (a) => ({ run: runOf(a.at, { seen: { now: 1, until: T0 + 21 * MIN } }, { orders: [market] }), fills: [], trades: [], said: [] });
button('Buy').click(); await calm();
const wait = $('#pt-pos').textContent;
holds({ ...LONG, seen: 1 }); await step(); await step();   // the clock is past what was seen; the trade stays marked
const long = chip(), why = $('#pt-seen').title;
holds({ ...LONG, seen: 2 }); await step();
const today = chip();
holds(LONG); await step();
console.log(JSON.stringify({ wait, long, why, today, clean: chip() }));
""")
    assert out["wait"] == " Seen Buy 2: next trade ⏭"
    assert out["long"] == ["Seen before", "Seen"] and out["why"] == "This trade is marked (seen before) and kept apart from your results."
    assert out["today"] == ["Today's session", "Today"] and out["clean"] == ["", ""]


def test_random_day_with_no_day_to_pick_and_the_switch_before_a_start():
    out = page("""
const why = 'No stored day to pick from yet: Random day needs a whole day older than the last 5 sessions.';
replayPicking(true); await calm();
const b = button('Random day'), state = () => [b.getAttribute('aria-disabled'), b.title.slice(0, 13)];
const some = state(), sw = [$('#rp-practice').hidden, $('#rp-practice').getAttribute('aria-pressed')];
$('#rp-practice').click();
sw.push($('#rp-practice').getAttribute('aria-pressed'), store.ptOn);
replayExit(); await calm();
srv.days = () => ({ levels: 0, any: 0, why });
replayPicking(true); await calm();
const none = state();
b.click(); await calm();
console.log(JSON.stringify({ some, sw, none, toast: toasts.at(-1) === why, asked: asked.filter((x) => x.path.startsWith('/api/practice/random')).length, live: S.replay }));
""")
    assert out["some"] == ["false", "Starts at the"] and out["none"] == ["true", "No stored day"]
    assert out["toast"] and out["asked"] == 0 and out["live"] is None
    assert out["sw"] == [False, "false", "true", "1"]


# ---- the chart's menu, the labels -----------------------------------------------------------------------------------------------------------------------

def test_the_menus_items():
    out = page("""
await replay(20);
const labels = (p) => practiceMenuItems(p).filter((x) => x !== 'sep').map((x) => x.label);
const flat = [labels(6897), labels(6903), labels(6908)];
holds(); button('Buy').click(); await calm();
const long = [labels(6897), labels(6908)];
holds({ ...LONG, qty: -2 }); await step();
const short = [labels(6897), labels(6908)];
practiceMenuItems(6897.1).find((x) => x.label?.includes('limit')).fn(); await calm();
const o = pick(acts().at(-1), 'side', 'type', 'price');
$('#rp-practice'); Practice.state.on = false;
console.log(JSON.stringify({ flat, long, short, o, off: labels(6897) }));
""")
    buy, sell = "Practice: Buy limit 1 @ 6897.00", "Practice: Sell stop 1 @ 6897.00"
    above = ["Practice: Sell limit 1 @ 6908.00", "Practice: Buy stop 1 @ 6908.00"]
    assert out["flat"] == [[buy, sell], ["Practice: Buy limit 1 @ 6903.00", "Practice: Sell limit 1 @ 6903.00"], above]
    assert out["long"] == [[buy, sell, "Practice: Stop at 6897.00"], [*above, "Practice: Target at 6908.00"]]
    assert out["short"] == [[buy, sell, "Practice: Target at 6897.00"], [*above, "Practice: Stop at 6908.00"]]
    assert out["o"] == {"side": 1, "type": "limit", "price": 6897} and out["off"] == []


def test_the_last_price_inside_a_longer_bar():
    """Flat at 09:55 on a 1h chart: its last bar is 08:00's, and the market has moved since. The server is asked for the price; until
    it has answered no price order is offered. Once a bar ends at the clock its close is the price, and stepping asks nothing."""
    out = page("""
S.spec = '60m';
srv.replay = () => ({ kind: 'time', spec: S.spec, bars: Array.from({ length: 6 }, (_, i) => ({ t: T0 + (i * 60 - 90) * MIN, o: 6900, h: 6906, l: 6898, c: 6904.25, v: 1, seq: i })), next_at: null, end_at: T0 + 270 * MIN });
let go;
srv.seen = () => new Promise((r) => { go = () => r({ now: 0, until: null, last: 6903 }); });
await replay(85);
const labels = (p) => practiceMenuItems(p).filter((x) => x !== 'sep').map((x) => x.label), n = () => asked.filter((x) => x.path.startsWith('/api/practice/seen?')).length;
const before = labels(6903.25);
go(); await calm();
const after = [labels(6903.25), n()];
srv.act = () => { throw err(400, 'A sell stop goes below the last price.'); };
practiceMenuItems(6902).find((x) => x.label?.includes('Sell stop')).fn(); await calm();
await step(); await step();
console.log(JSON.stringify({ before, after, toast: toasts.at(-1), then: [labels(6904), n()], idx: S.replay.idx }));
""")
    above = ["Practice: Sell limit 1 @ 6903.25", "Practice: Buy stop 1 @ 6903.25"]
    assert out["before"] == [] and out["after"] == [above, 1]
    assert out["toast"] == "Practice: A sell stop goes below the last price. Last price: 6903.00."
    assert out["then"] == [["Practice: Buy limit 1 @ 6904.00", "Practice: Sell stop 1 @ 6904.00"], 1]


def test_the_last_price_past_regular_hours():
    """On a regular-hours chart a bar can end after its hours do: a 1h one at 15:30, a day's at 17:00. Its close is 15:00's price, and
    the market has moved since: the server is asked. A refusal says the server's price at its clock, whatever the chart's bar has."""
    out = page("""
S.spec = '60m'; S.rth = true;
const at = 420;   // 15:30
srv.replay = () => ({ kind: 'time', spec: S.spec, bars: Array.from({ length: 7 }, (_, i) => ({ t: T0 + i * 60 * MIN, o: 6900, h: 6906, l: 6898, c: 6904.25, v: 1, seq: i })), next_at: null, end_at: T0 + at * MIN });
srv.seen = (t) => ({ now: 0, until: null, last: t === T0 + at * MIN ? 6902.5 : 6904.25 });
await replay(300);
const labels = (p) => practiceMenuItems(p).filter((x) => x !== 'sep').map((x) => x.label), n = () => asked.filter((x) => x.path.startsWith('/api/practice/seen?')).length;
await step();
const inside = [labels(6903.5), n()];   // 14:30: the bar's close
await step();
const past = [labels(6903.5), n()];
S.spec = '1D'; subscribe(); await calm();
const day = labels(6903.5);
S.spec = '60m'; S.rth = false;
await replay(300);
const m = n();
await step(); await step();
const all = [labels(6903.5), n() - m];   // the same bars, the night with them: the last one's close is the last price
S.rth = true;
await replay(300); await step();
srv.seen = () => ({ now: 0, until: null, last: 6904 });
srv.act = () => { throw err(400, 'A sell stop goes below the last price.'); };
practiceMenuItems(6904).find((x) => x.label?.includes('Sell stop')).fn(); await calm();
console.log(JSON.stringify({ inside, past, day, all, toast: toasts.at(-1), then: labels(6904) }));
""")
    below, above = (["Practice: Buy limit 1 @ 6903.50", "Practice: Sell stop 1 @ 6903.50"], ["Practice: Sell limit 1 @ 6903.50", "Practice: Buy stop 1 @ 6903.50"])
    assert out["inside"] == [below, 1] and out["past"] == [above, 2] and out["day"] == above and out["all"] == [below, 0]
    assert out["toast"] == "Practice: A sell stop goes below the last price. Last price: 6904.00."
    assert out["then"] == ["Practice: Buy limit 1 @ 6904.00", "Practice: Sell limit 1 @ 6904.00"]   # and the menu goes by it too


def test_the_last_price_on_a_range_chart():
    """A range bar that price jumped out of closes at its limit, not at its last trade: the server is asked as each bar comes, and until
    it has answered the bar's close is near enough."""
    out = page("""
S.spec = '8r'; S.kind = 'range';
srv.replay = () => ({ kind: 'range', spec: S.spec, bars: bars(60), next_at: null, end_at: T0 + 60 * MIN });
srv.seen = () => ({ now: 0, until: null, last: 6902.5 });
await replay(20);
const n = () => asked.filter((x) => x.path.startsWith('/api/practice/seen?')).length, labels = () => practiceMenuItems(6902.75).filter((x) => x !== 'sep').map((x) => x.label), a = n();
replayStep();
const at_once = labels();   // (6903, the bar's close)
await calm();
const b = n();
replayUi(); await calm();
console.log(JSON.stringify({ at_once, then: labels(), asks: [a, b, n()] }));
""")
    assert out["at_once"] == ["Practice: Buy limit 1 @ 6902.75", "Practice: Sell stop 1 @ 6902.75"]
    assert out["then"] == ["Practice: Sell limit 1 @ 6902.75", "Practice: Buy stop 1 @ 6902.75"] and out["asks"] == [1, 2, 2]


def test_the_labels():
    """Every label starts with the word; the dollar amounts are the whole position's from its average, with their signs; chips only
    where one is missing; a phone's labels are shorter; two never overlap; the axis has a tag for each."""
    out = page("""
await replay(20);
const o = (id, side, type, price, more = {}) => ({ id, side, type, qty: 1, price, exit: false, stop: null, target: null, name: '', ...more });
holds({ ...LONG, target: 6908.25, orders: [o(5, 1, 'limit', 6897, { stop: 16, target: 32 }), o(6, 1, 'stop', 6908), o(7, -1, 'limit', 6908.5)] });
button('Buy').click(); await calm();
const wide = paint(), words = (p) => p.texts.map((t) => t[0]);
const labels = wide.boxes.filter((b) => b.kind === 'label').sort((a, b) => a.y - b.y);
const gaps = labels.slice(1).map((b, i) => b.y - labels[i].y - labels[i].h);
const phone = words(paint(390)), xs = wide.boxes.filter((b) => b.kind === 'x').length, axis = prims[0].priceAxisViews().map((v) => v.text());
holds({ ...LONG, qty: -2, stop: null }); await step();
const short = words(paint());
holds({ ...LONG, stop: 6896.25, target: 6908.25 }, {}); await step();
const none = paint().boxes.filter((b) => b.kind === 'chip').length;
Practice.state.on = false;
console.log(JSON.stringify({ wide: words(wide), gaps, phone, xs, axis, short, none, off: paint().texts }));
""")
    for t in ("PRACTICE LONG 2 @ 6900.25  +11 t  +$275.00", "PRACTICE STOP 2 @ 6896.25  −$400.00", "PRACTICE TARGET 2 @ 6908.25  +$800.00",
              "PRACTICE BUY LMT 1 @ 6897.00", "PRACTICE BUY STP 1 @ 6908.00", "PRACTICE SELL LMT 1 @ 6908.50", "stop", "target"):
        assert t in out["wide"], t
    assert all(g >= 1.9 for g in out["gaps"]) and len(out["gaps"]) == 5
    assert out["xs"] == 6 and sorted(out["axis"]) == ["6896.25", "6897.00", "6900.25", "6908.00", "6908.25", "6908.50"]
    # a small chart: short, the axis has the prices
    assert {"PRACTICE LONG 2  +$275", "PRACTICE STOP  −$400", "PRACTICE TARGET  +$800", "PRACTICE BUY LMT 1", "PRACTICE SELL LMT 1"} <= set(out["phone"])
    assert all(t.startswith("PRACTICE ") or t in ("stop", "target") for t in out["phone"])
    assert {"+ Stop", "+ Target", "PRACTICE SHORT 2 @ 6900.25  +11 t  +$275.00"} <= set(out["short"])
    assert out["none"] == 0 and out["off"] == []


def test_labels_near_the_panes_edges_stay_in_it():
    """And beside the legend, not under its rows (where there is room for the label there), and over the replay bar."""
    out = page("""
await replay(20);
const o = (id, price) => ({ id, side: 1, type: 'limit', qty: 1, price, exit: false, stop: null, target: null, name: '' });
holds({ orders: [o(1, 6944.9), o(2, 6944.8), o(3, 6795.2), o(4, 6795.1), o(5, 6795.3)] });
button('Buy').click(); await calm();
const b = paint().boxes.filter((x) => x.kind === 'label').sort((p, q) => p.y - q.y), left = b.map((x) => x.x);
legendBoxes.push({ x0: 8, x1: 180, y0: 6, y1: 22 }, { x0: 4, x1: 210, y0: 24, y1: 40 });   // the legend's rows, over the chart's top left
const past = paint().boxes.filter((x) => x.kind === 'label').sort((p, q) => p.y - q.y).map((x) => x.x);
const phone = paint(330).boxes.filter((x) => x.kind === 'label').sort((p, q) => p.y - q.y).map((x) => x.x);
const ends = (l, t) => { $('#replay-bar').getBoundingClientRect = () => ({ left: l, top: t, height: 44 }); return Math.max(...paint().boxes.map((x) => x.y + x.h)); };
const bar = [ends(100, 540), ends(700, 540)];   // the replay bar over their place, and beside it
console.log(JSON.stringify({ bar, left, past, phone, top: b[0].y, bottom: Math.max(...b.map((x) => x.y + x.h)), gaps: b.slice(1).map((x, i) => x.y - b[i].y - b[i].h) }));
""")
    assert out["left"] == [8] * 5 and out["past"] == [188, 218, 8, 8, 8] and out["phone"] == [8] * 5
    assert out["top"] >= 0 and out["bottom"] <= 600 and all(g >= 1.9 for g in out["gaps"])
    assert out["bar"][0] <= 540 and out["bar"][1] == out["bottom"]   # never under the replay bar: their X could not be reached


def test_labels_keep_clear_of_the_studys_dashboard_and_its_note():
    """On a phone the dashboard is a tab in the top corner, over which a target out of view would be pinned; its note stands at the foot."""
    out = page("""
await replay(20);
holds({ ...LONG, stop: 6780, target: 6960 });
button('Buy').click(); await calm();
const ys = (w) => paint(w).boxes.filter((b) => b.kind === 'label').sort((a, b) => a.y - b.y).map((b) => [b.key, b.y, b.y + b.h]);
const free = ys(390);
await tick(260);
const lay = (id, x0, x1, y0, y1) => { const e = $(id); e.hidden = false; e.textContent = 'x'; e.getBoundingClientRect = () => ({ left: x0, right: x1, top: y0, bottom: y1, width: x1 - x0, height: y1 - y0 }); };
lay('#amt-dash', 182, 312, 4, 25); lay('#amt-warn', 10, 380, 566, 598);
const phone = ys(390), wide = ys(900);
await tick(260);
lay('#amt-dash', 500, 890, 10, 210);   // a wide chart's: beside the labels, not over them
console.log(JSON.stringify({ free, phone, wide: ys(900) }));
""")
    assert [k for k, *_ in out["free"]] == ["target", "pos", "stop"] and out["free"][0][1] < 4 and out["free"][2][2] > 590
    assert out["phone"][0][1] >= 25 and out["phone"][2][2] <= 566 and out["phone"][1] == out["free"][1]
    assert out["wide"][0][1] < 4 and out["wide"][2][2] <= 566


DRAG = """
await replay(20);
holds();
button('Buy').click(); await calm();
paint();
const boxOf = (kind, key) => Practice.boxes().find((b) => b.kind === kind && b.key === key);
const chartEl = $('#chart'); chartEl.closest = (s) => (s === '#chart' ? chartEl : null);
const at = (b, more = {}) => ({ target: chartEl, clientX: b.x + 6, clientY: b.y + b.h / 2, ...more });
const n0 = acts().length, sent = () => acts().slice(n0).map((a) => pick(a, 'op', 'stop', 'target', 'order', 'price'));
"""


def test_a_label_whose_line_is_out_of_view():
    """It is pinned at the pane's edge with an arrow to its line, and a drag moves the order from its own price, not from the edge's."""
    out = page(DRAG + """
holds({ ...LONG, stop: 6780, target: 6960 }); await step();
const words = (w) => paint(w).texts.map((t) => t[0]).filter((t) => /STOP|TARGET/.test(t)), wide = words(900), phone = words(390);
paint();
const s = boxOf('label', 'target'), e = at(s);
fire('pointerdown', e);
fire('pointermove', { target: chartEl, clientX: e.clientX, clientY: e.clientY + 5 });
fire('pointerup', { target: chartEl, clientX: e.clientX, clientY: e.clientY + 5 }); await calm();
console.log(JSON.stringify({ wide, phone, y: s.y, sent: sent().filter((a) => a.op === 'protect') }));
""")
    assert out["wide"] == ["PRACTICE ▲ TARGET 2 @ 6960.00  +$5,975.00", "PRACTICE ▼ STOP 2 @ 6780.00  −$12,025.00"]
    assert out["phone"] == ["PRACTICE ▲ TARGET 6960.00  +$5,975", "PRACTICE ▼ STOP 6780.00  −$12,025"]
    assert out["y"] < 5 and out["sent"] == [{"op": "protect", "target": 6958.75}]   # 5 px down: 1.25 points


def test_dragging_a_stop_and_making_a_target():
    out = page(DRAG + """
const s = boxOf('label', 'stop');
const e = fire('pointerdown', at(s));
const y = s.y + s.h / 2 - 8;   // 8 px up: the line goes 2.00 up from its own price (the label stands a little off it here, under the position's)
fire('pointermove', { target: chartEl, clientX: 400, clientY: y });
const during = paint().texts.map((t) => t[0]).find((t) => t.includes('STOP')), lockedNow = locked;
fire('pointerup', { target: chartEl, clientX: 400, clientY: y }); await calm();
paint();
const c = boxOf('chip', 'target');
fire('pointerdown', at(c)); fire('pointermove', { target: chartEl, clientX: 300, clientY: 100 + (6920 - 6908) * 4 }); fire('pointerup', { target: chartEl, clientX: 300, clientY: 148 }); await calm();
console.log(JSON.stringify({ taken: [e.stopped, e.defaultPrevented], during, lockedNow, locked, sent: sent() }));
""")
    assert out["taken"] == [True, True] and out["lockedNow"] == 1 and out["locked"] == 0
    assert out["during"] == "PRACTICE STOP 2 @ 6898.25  −$200.00"
    assert out["sent"] == [{"op": "protect", "stop": 6898.25}, {"op": "protect", "target": 6908}]


def test_a_drag_that_ends_with_no_move():
    """Escape, the pointer off the chart, a second finger, the window left: nothing is sent; nothing is taken with a drawing tool on, with
    Shift or Alt down (the chart's own), or with the right button."""
    out = page(DRAG + """
const s = boxOf('label', 'stop'), move = (y, x = 400) => fire('pointermove', { target: chartEl, clientX: x, clientY: y });
const begin = () => { fire('pointerdown', at(s)); move(s.y - 20); };
begin(); const esc = fire('keydown', { key: 'Escape', code: 'Escape' }); fire('pointerup', { target: chartEl, clientX: 400, clientY: s.y - 20 });
begin(); move(s.y, 990); fire('pointerup', { target: chartEl, clientX: 990, clientY: s.y });   // over the price axis: off the chart
begin(); fire('pointerdown', { ...at(s), pointerId: 2 }); fire('pointerup', { target: chartEl, clientX: 400, clientY: s.y - 20 });
begin(); fire('pointercancel', {}); fire('pointerup', { target: chartEl, clientX: 400, clientY: s.y - 20 });
drawings.state.tool = 'trend';
const tool = fire('pointerdown', at(s)).stopped; drawings.state.tool = 'select';
const others = [{ shiftKey: true }, { altKey: true }, { button: 2 }].map((x) => fire('pointerdown', at(s, x)).stopped);
await calm();
console.log(JSON.stringify({ sent: sent(), locked, esc: esc.stopped, tool, others, toast: toasts.at(-1) }));
""")
    assert out["sent"] == [] and out["locked"] == 0 and out["esc"] and not out["tool"] and out["others"] == [False] * 3
    assert "nothing moved" in out["toast"]


def test_the_xs_and_the_label_menus():
    out = page(DRAG + """
const tap = async (b, up = {}) => { fire('pointerdown', at(b)); fire('pointerup', at(b, up)); await calm(); };
await tap(boxOf('x', 'stop')); paint();
await tap(boxOf('x', 'stop'), { clientY: 5 });   // let go somewhere else: nothing
paint(); menuShown = null;
await tap(boxOf('label', 'pos'));
const pos = menuShown.filter((x) => x !== 'sep').map((x) => x.label);
menuShown.find((x) => x.label?.startsWith('Close half')).fn(); await calm(); paint();
await tap(boxOf('label', 'stop'));
const stop = menuShown.map((x) => x.label);
typed = "6897.6"; menuShown[0].fn(); await calm(); paint();
typed = 'abc'; menuShown[0].fn(); await calm(); paint();
await tap(boxOf('x', 'pos'));
console.log(JSON.stringify({ sent: sent(), qty: acts().slice(n0).map((a) => a.qty ?? null), pos, stop, toast: toasts.at(-1) }));
""")
    assert out["pos"] == ["Close", "Close half (1)", "Break-even", "Reverse", "Stop…", "Target…"]
    assert out["stop"] == ["Change price…", "Break-even", "Remove"]
    assert out["sent"] == [{"op": "protect", "stop": None}, {"op": "close"}, {"op": "protect", "stop": 6897.5}, {"op": "close"}]
    assert out["qty"] == [None, 1, None, None] and out["toast"] == '"abc" is not a price'


def test_a_finger_held_still_opens_the_menu():
    out = page("""
await replay(20);
const chartEl = $('#chart'); chartEl.closest = (s) => (s === '#chart' ? chartEl : null);
const down = () => { const e = { target: chartEl, clientX: 300, clientY: 148, pointerType: 'touch', pointerId: 1, isPrimary: true, defaultPrevented: false }; fire('pointerdown', e); for (const f of chartEl.on.pointerdown) f(e); };
const up = (more = {}) => { fire('pointerup', { target: chartEl, clientX: 300, clientY: 148, pointerType: 'touch', ...more }); };
const got = [], run = async (ms, before = () => {}) => { menuShown = null; down(); await tick(ms); before(); up(); await tick(5); got.push(menuShown?.price ?? null); };
await run(60);                                                                          // a tap
await run(470);                                                                         // held still
await run(470, () => fire('pointermove', { target: chartEl, clientX: 330, clientY: 148, pointerType: 'touch' }));   // it panned
await run(470, () => fire('pointerdown', { target: chartEl, clientX: 330, clientY: 148, pointerType: 'touch', pointerId: 2 }));   // a pinch
await run(470, () => { $('#ctx').hidden = false; });                                    // another long press opened it already
console.log(JSON.stringify(got));
""")
    assert out == [None, 6908, None, None, None]


def test_the_real_fills_are_hidden_while_practice_is_on():
    js = """
S.bars = bars(30); S.fills = [{ ts: T0 + 3 * MIN, price: 6900, qty: 2, side: 1 }]; S.fillTrades = [];
const drawn = () => { const c = canvas(); drawFills(c); return c.texts.length; };
const live = drawn();
await replay(20);
S.st.fills = true;
const got = { live, on: typeof practiceOn === 'function' ? drawn() : null };
if (typeof Practice !== 'undefined') Practice.state.on = false;
got.off = drawn();
console.log(JSON.stringify(got));
"""
    assert page(js, parts=["drawFills"]) == {"live": 1, "on": 0, "off": 1}
    assert page(js, practice="", parts=["drawFills"]) == {"live": 1, "on": None, "off": 1}


def test_practice_fills_and_finished_trades_on_the_chart():
    out = page("""
await replay(20);
const f = (i, side, price, mark = '') => ({ exec_id: `P${i}`, symbol: 'ES', ts: T0 + i * MIN, price, qty: 2, side, name: '', basis: 'trade', seen: 0, mark, trade: 1 });
srv.act = (a) => ({ run: runOf(a.at, { nfills: 3 }, {}), fills: [f(5, 1, 6900.25), f(8, -1, 6904), f(40, 1, 6900)], trades: [{ symbol: 'ES', entry_ts: T0 + 5 * MIN, exit_ts: T0 + 8 * MIN, entry: 6900.25, exit: 6904, net: 363.52, mark: '' },
  { symbol: 'ES', entry_ts: T0 + 5 * MIN, exit_ts: T0 + 9 * MIN, entry: 6900.25, exit: 6900, net: -36.48, mark: 'stop assumed' }, { symbol: 'NQ', entry_ts: T0, exit_ts: T0, entry: 1, exit: 1, net: 9, mark: '' }], said: [] });
button('Buy').click(); await calm();
const near = paint(200).texts, right = near.find((t) => t[0] === '+$363.52');
const same = Practice.state.trades[1]; same.exit = 6903.5; const ys = paint(200).texts.filter((t) => t[0].includes('$')).map((t) => t[2]);   // two exits a tick or two apart
const back = paint(60).texts.filter((t) => t[0].includes('$')).length;   // scrolled back: both exits right of the view
console.log(JSON.stringify([paint().texts.map((t) => t[0]), right, 100 + (6920 - 6904) * 4, ys, back]));
""")
    out, right, y, ys, back = out
    assert abs(ys[0] - ys[1]) >= 19 and back == 0
    assert right[1] < 200 and abs(right[2] - y) > 9   # the price axis near: over or under the exit, whole
    assert out == ["P", "+2", "P", "−2", "+$363.52", "−$36.48*"]   # the nets on top (nothing from after the clock, nothing of another symbol)


# ---- the keys ------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_keys():
    """Shift+B, Shift+S and Shift+X act once each and stop the event. With any other key held (Alt+Shift+S saves a file), on a repeat, in
    a field, with a dialog or a menu open, or with the bar closed: nothing is sent and the event goes on."""
    out = page("""
await replay(20);
holds();
const key = async (code, more = {}) => { const n = acts().length, e = fire('keydown', { key: code.slice(3), code, shiftKey: true, altKey: false, ctrlKey: false, metaKey: false, repeat: false, ...more }); await calm();
  return [acts().slice(n).map((a) => `${a.op}${a.side ? ` ${a.side}` : ''}`).join(), e.stopped]; };
const acted = [await key('KeyB'), await key('KeyS'), await key('KeyX')], not = {};
not.alt = await key('KeyS', { altKey: true }); not.ctrl = await key('KeyS', { ctrlKey: true }); not.meta = await key('KeyB', { metaKey: true });
not.plain = await key('KeyB', { shiftKey: false }); not.other = await key('KeyA'); not.repeat = await key('KeyB', { repeat: true });
not.field = await key('KeyB', { target: new El('input') });
$('#ctx').hidden = false; not.menu = await key('KeyB'); $('#ctx').hidden = true;
const m = new El('div'); m.className = 'modal'; document.body.append(m); not.dialog = await key('KeyS'); m.remove();
holds({}); await step();
Practice.state.on = false; not.closed = await key('KeyB'); Practice.state.on = true;
replayExit(); await calm(); not.live = await key('KeyS');
console.log(JSON.stringify({ acted, not }));
""")
    assert out["acted"] == [["order 1", True], ["order -1", True], ["close", True]]
    assert out["not"] == dict.fromkeys(("alt", "ctrl", "meta", "plain", "other", "repeat", "field", "menu", "dialog", "closed", "live"), ["", False])


# ---- sessions, results, settings ------------------------------------------------------------------------------------------------------------------------------

def test_the_menu_counts_a_trade_that_just_finished():
    """And the answer it comes with never undoes a size typed a moment ago, not on the server yet: the next order has it."""
    out = page("""
await replay(20);
holds(); button('Buy').click(); await calm();
let trades = 0;
srv.cfg = () => cfg({ sessions: [{ id: 1, name: 'Practice', account: 'Practice', trades, net: 0, seen_trades: 0 }] });
const q = $('#pt-qty'); q.value = '7'; q.onchange();
trades = 3;
srv.act = (a) => ({ run: runOf(a.at, { nfills: Practice.state.fills.length + 1, ntrades: 3, net: 5 }, {}), fills: [{ exec_id: 'P9', symbol: 'ES', ts: a.at, price: 6900, qty: 2, side: -1, name: 'Close', basis: 'trade', seen: 0, mark: '', trade: 1 }],
  trades: [{ symbol: 'ES', side: 'long', entry_ts: T0, exit_ts: T0 + MIN, entry: 6900, exit: 6900, net: 5, mark: '' }], said: [] });
await step();
const kept = q.value;
$('#pt-session').click();
const menu = menuShown[0].label;
button('Buy').click(); await calm();
console.log(JSON.stringify({ kept, menu, sent: acts().at(-1).qty }));
""")
    assert out["kept"] == "7" and out["sent"] == 7 and "(3 trades)" in out["menu"]


def test_markup_in_a_name_stays_text():
    out = page("""
const name = '<img src=x onerror=alert(1)>';
srv.cfg = () => cfg({ sessions: [{ id: 1, name: 'Practice', account: 'Practice', trades: 0, net: 0, seen_trades: 0 }, { id: 2, name, account: `Practice: ${name}`, trades: 34, net: 1, seen_trades: 2 }], session: 2 });
await replay(20);
const b = $('#pt-session').textContent;
$('#pt-session').click();
console.log(JSON.stringify({ b, menu: menuShown.filter((x) => x !== 'sep').map((x) => [x.label, x.check ?? null, !!x.disabled]) }));
""")
    name = "<img src=x onerror=alert(1)>"
    assert out["b"] == f"Session: {name} ▾"
    assert out["menu"][:2] == [["Practice  (0 trades)", False, False], [f"{name}  (34 trades, 2 seen)", True, False]]
    assert [m[0] for m in out["menu"][2:]] == ["New session…", f'Rename "{name}"…', f'Delete "{name}"…', "Results…"]   # (no Journal without its page)
    assert "innerHTML" not in PRACTICE and "insertAdjacentHTML" not in PRACTICE


def test_deleting_a_session_asks_first():
    out = page("""
srv.cfg = () => cfg({ sessions: [{ id: 1, name: 'Practice', account: 'Practice', trades: 0, net: 0, seen_trades: 0 }, { id: 2, name: 'Opening drives', account: 'Practice: Opening drives', trades: 30, net: 1, seen_trades: 4 }], session: 2 });
await replay(20);
$('#pt-session').click(); await calm();
menuShown.find((x) => x.label?.startsWith('Delete')).fn(); await calm();
const q = question(), focus = document.activeElement.textContent;
button('Delete').click(); await calm();   // within 400 ms: a click meant for what was there before
const early = question() != null;
await tick(420);
find(document.body, (e) => e.id === 'pt-ask')[0].onkeydown({ key: 'Escape', stopPropagation() {} }); await calm();
const esc = asked.filter((x) => x.method === 'DELETE').length;
menuShown.find((x) => x.label?.startsWith('Delete')).fn(); await calm();
await answerIt('Delete');
console.log(JSON.stringify({ q, focus, early, esc, del: asked.filter((x) => x.method === 'DELETE').map((x) => x.path) }));
""")
    assert out["q"] == {"title": 'Delete "Opening drives" and its 34 practice trades?', "text": "This cannot be undone. Real trades are not touched.",
                        "buttons": ["Keep", "Delete"]}
    assert out["focus"] == "Keep" and out["early"] and out["esc"] == 0 and out["del"] == ["/api/practice/sessions/2"]


# ---- the words ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_words():
    """24 hours everywhere, the real bar's words left to it, no em dash; every path it asks is practice's own."""
    assert not re.search(r"\b[AP]M\b", PRACTICE)
    assert "—" not in PRACTICE and "—" not in (WEB / "practice.css").read_text()
    assert not re.search(r"flatten|cancel all", PRACTICE, re.IGNORECASE)
    asked = re.findall(r"(?:\bapi\('[A-Z]+', |\bfetch\()(.{6})", PRACTICE)
    assert len(asked) > 10 and set(asked) == {"`${API"} and "const API = '/api/practice'" in PRACTICE


def test_the_page_loads_it():
    html, sw = (WEB / "index.html").read_text(), (WEB / "sw.js").read_text()
    assert html.index('src="app.js"') < html.index('src="practice.js"') and 'href="practice.css"' in html
    assert "'practice.js'" in sw and "'practice.css'" in sw
