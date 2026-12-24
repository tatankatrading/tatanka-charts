"""The page's part of the headlines (web/headlines.js) in node, what it calls of app.js as written there and the rest
stubbed: which bar a headline's mark sits on, how marks near each other join and how high their row is, what is drawn
in a replay, a title's marked words and link, the time cell, the alert's sound, and that nothing of it can stop the
socket's messages or the chart's drawing."""
import json
import re
import shutil
import subprocess

import pytest

from test_hunt_web_chart import WEB, app_part

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
SRC = (WEB / "headlines.js").read_text()


def part(name: str) -> str:
    """A declaration of headlines.js as written there, a function or a const of the file's one function: its line, or to
    the bracket that closes it at its own indent."""
    m = re.search(rf"^  (?:async )?function {name}\(.*|^  const (?:.*?, )?{name} = .*", SRC, re.M)
    line = m.group(0)
    return line if re.search(r"(;|\})( *//.*)?$", line) else SRC[m.start():re.compile(r"^  \}[;)]*$", re.M).search(SRC, m.end()).end()]


def function(file: str, name: str) -> str:
    return re.search(rf"^function {name}\(.*?^}}", (WEB / file).read_text(), re.S | re.M).group(0)


def node(js: str, *names, app=()):
    src = js.replace("/*PARTS*/", "\n".join([*(app_part(a) for a in app), *(part(n) for n in names)]))
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


# ---- 2.8: the bar, the groups, the height --------------------------------------------------------------------------------

def test_the_bar_a_mark_sits_on():
    out = node(function("studies.js", "barIndexTo") + """
/*PARTS*/
const M5 = 300e3, at = (d, hm) => Date.parse(`2026-12-${d}T${hm}:00-06:00`), out = {};
const run = (d, a, b) => { const o = []; for (let t = at(d, a); t < at(d, b); t += M5) o.push({ t }); return o; };
const eth = [...run(18, '08:30', '16:00'), ...run(20, '17:00', '23:55'), ...run(21, '00:00', '16:00')], rth = [...run(18, '08:30', '15:00'), ...run(21, '08:30', '15:00')];
const hm = (b) => (b ? new Date(b.t - 6 * 3600e3).toISOString().slice(8, 16).replace('T', ' ') : 'right of the last bar');
const bar = (bars, t, kind = 'time', period = M5) => { const i = headBar(bars, t, kind, period); return i == null ? null : hm(bars[i]); };
out.inside = bar(eth, at(21, '10:41'));
out.opens = bar(eth, at(21, '10:40'));
out.break = bar(eth, at(21, '16:20'));
out.breakIndex = headBar(eth, at(21, '16:20'), 'time', M5) - eth.length;
out.afterBreak = bar([...eth, { t: at(21, '17:00') }], at(21, '16:20'));
out.saturday = bar(eth, at(19, '12:00'));
out.rthEarly = bar(rth, at(21, '07:30'));
out.first = bar(rth, at(18, '07:30'));
const ticks = [{ t: at(21, '10:30') }, { t: at(21, '10:39') }, { t: at(21, '10:44') }];
out.ticks = [bar(ticks, at(21, '10:41'), 'other', 0), bar(ticks, at(21, '12:00'), 'other', 0)];
out.missing = bar([{ t: at(21, '10:35') }, { t: at(21, '10:45') }], at(21, '10:41'));   // no trades in the 10:40 bar
console.log(JSON.stringify(out));
""", "headBar", app=["barEnd"])
    assert out == {"inside": "21 10:40", "opens": "21 10:40", "break": "right of the last bar", "breakIndex": 0, "afterBreak": "21 17:00",
                   "saturday": "20 17:00", "rthEarly": "21 08:30", "first": None, "ticks": ["21 10:39", "21 10:44"], "missing": "21 10:45"}


def test_marks_near_each_other_join_and_their_row_stays_above_the_bars_of_buttons():
    out = node("""
const NEAR = 18;
/*PARTS*/
const heights = [[700, []], [700, [[654, 696]]], [700, [[654, 696], [610, 652]]], [700, [[610, 652], [654, 696]]], [700, [[650, 694]]], [500, [[654, 696]]]];
console.log(JSON.stringify({ merged: merge([[100, 1], [106, 1], [112, 2], [118, 1], [130, 1]]), none: merge([]), base: heights.map(([b, bars]) => markBase(b, bars)) }));
""", "merge", "markBase")
    assert out == {"merged": [[100, 4], [118, 2]], "none": [], "base": [7, 57, 101, 101, 61, 7]}


DRAW_JS = """
const calls = [], ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : (...a) => { calls.push([k, ...a]); }), set: (t, k, v) => { t[k] = v; return true; } });
const T0 = 1797950000000 - 1797950000000 % 300e3, MIN = 60e3;
const S = { symbol: 'ES', spec: '5m', st: { heads: true }, replay: null, bars: Array.from({ length: 40 }, (_, i) => ({ t: T0 + i * 300e3 })) };
const view = { from: -5, bar: 20, asked: 0 };   // the time scale: the bar at the left edge, a bar's width; what is asked for between bars is 0 in the library
const ts = { logicalToCoordinate: (i) => { view.asked += 1; return Number.isInteger(i) ? (i - view.from) * view.bar : 0; }, coordinateToLogical: (x) => Math.ceil(x / view.bar + view.from),
  options: () => { throw new Error('the library copies all its options for this'); } };
const TK_MULTI = false, css = () => 'sans-serif', isTime = () => true, specSeconds = () => 300, chart = { timeScale: () => ts };
const calSpec = () => /^\\d+[DWM]$/.test(S.spec), follow = () => {};
const NEAR = 18, W = 16, HT = 13;
const h = (id, min) => ({ id, t: T0 + min * MIN, title: `title ${id}` });
const M = { items: [h(1, 1), h(2, 11), h(3, 12), h(4, 61), h(5, 600)], sym: 'ES', base: 7, groups: [], open: null };
"""


def test_what_is_drawn_no_title_among_it_and_nothing_past_a_replays_clock():
    out = node(function("studies.js", "barIndexTo") + DRAW_JS + """
/*PARTS*/
const shot = () => { calls.length = 0; draw(ctx, { width: 1200, height: 500 }); return { at: M.groups.map((g) => [g.x, g.items.map((x) => x.id)]), text: calls.filter((c) => c[0] === 'fillText').map((c) => c.slice(1)) }; };
const out = { live: shot() };
S.replay = { at: T0 + 12 * MIN };
out.replay = shot();
S.replay = null;
S.symbol = 'NQ';   // the chart moved on, its own headlines not here yet
out.other = shot();
S.symbol = 'ES';
S.spec = '1D';
out.daily = shot();
S.spec = '5m';
S.st.heads = false;
out.off = shot();
S.st.heads = true;
M.items = Array.from({ length: 12 }, (_, i) => h(i, i / 10));
out.many = shot().text;
console.log(JSON.stringify(out));
""", "marksOn", "headBar", "firstAt", "merge", "draw", app=["barEnd"])
    assert out["live"]["at"] == [[100, [1]], [140, [2, 3]], [340, [4]], [900, [5]]]   # (the last: one place right of the last bar)
    assert out["live"]["text"] == [["2", 140, 494]]   # the count of the pair; a single one has its three short lines
    assert out["replay"]["at"] == [[100, [1]], [140, [2, 3]]]
    assert out["other"]["at"] == out["daily"]["at"] == out["off"]["at"] == []
    assert out["many"] == [["9+", 100, 494]]


def test_only_the_headlines_in_sight_are_looked_at_and_the_marks_are_the_same():
    """Every repaint draws the marks: 2,000 held must cost no more than the few in sight."""
    out = node(function("studies.js", "barIndexTo") + DRAW_JS + """
/*PARTS*/
let seed = 7;
const rnd = (n) => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n; };
S.bars = [];
for (let t = T0; S.bars.length < 2000; t += (rnd(300) ? 1 : 60) * 300e3) S.bars.push({ t });   // with nights between them
const end = S.bars.at(-1).t + 3 * 3600e3, bad = [];
M.items = Array.from({ length: 2000 }, (_, i) => ({ id: i, t: T0 - 3600e3 + rnd(1e6) / 1e6 * (end - T0 + 3600e3) })).sort((a, b) => a.t - b.t);
let most = 0, marks = 0;
for (let i = 0; i < 400; i++) {
  Object.assign(view, { from: rnd(2200) - 100 + rnd(100) / 100, bar: [2, 6, 14, 40][i % 4], asked: 0 });
  S.replay = i % 5 ? null : { at: S.bars[rnd(2000)].t + 60e3 };
  const all = [];
  for (const h of M.items) {   // as it was: each one's place, then whether it is in sight
    if (h.t > (S.replay ? S.replay.at : Infinity)) break;
    const k = headBar(S.bars, h.t, 'time', 300e3), x = k == null ? null : (k - view.from) * view.bar;
    if (x != null && x > -NEAR && x < 1200 + NEAR) all.push([Math.round(x * 1e6), h.id]);
  }
  draw(ctx, { width: 1200, height: 500 });
  const got = M.groups.flatMap((g) => g.items.map((h) => h.id));
  if (JSON.stringify(got) !== JSON.stringify(all.map((a) => a[1]))) bad.push([i, got.length, all.length]);
  most = Math.max(most, view.asked - got.length);
  marks += got.length;
}
console.log(JSON.stringify({ bad, most, marks }));
""", "marksOn", "headBar", "firstAt", "merge", "draw", app=["barEnd"])
    assert out["bad"] == [] and out["marks"] > 5000
    assert out["most"] < 60   # (the ones of a few bars beside the chart)


# ---- the list's parts --------------------------------------------------------------------------------------------------------

EL_JS = """
const document = { createElement: (tag) => ({ tag, kids: [], append(...k) { this.kids.push(...k); }, setAttribute() {} }) };
const ax = { hm: { format: () => '10:41' }, calDay: { format: () => 'Tue, Dec 22' } }, zs = () => 'CT';
const S = { instruments: { ES: {}, NQ: {} }, onlyFutures: new Set(['ZC']) };
"""


def test_a_titles_marked_words_its_link_and_the_time_cell():
    out = node(EL_JS + """
/*PARTS*/
const t = 'Trump delays tariffs on Canada until March', show = (e) => e.kids.map((k) => (typeof k === 'string' ? k : `<${k.tag}>${k.textContent}`));
const urls = ['https://www.benzinga.com/1', 'javascript:alert(1)', ' javascript:alert(1)', 'data:text/html,x', '//evil.example', 'ftp://x.example/a', '', null];
console.log(JSON.stringify({
  mark: show(titleEl({ title: t, url: '', hits: [[13, 20]] })), two: titleParts({ title: 'Nvidia export curbs', hits: [[0, 6], [7, 13]] }).length,
  emoji: titleParts({ title: '\\u{1F4C8} Fed holds', hits: [[3, 6]] })[1].textContent, wrong: titleParts({ title: 'Fed', hits: [[0, 90], [2, 1]] }), none: titleParts({ title: 'Fed' }),
  html: titleParts({ title: '<img src=x onerror=alert(1)> Fed', hits: [[29, 32]] })[0],
  links: urls.map((url) => { const e = titleEl({ title: 'x', url, host: 'h' }); return [e.tag, e.href ?? null, e.rel ?? null]; }),
  times: ['time', 'seen', 'day'].map((how) => timeOf({ how, t: 0 })),
  tags: ['AAPL', 'BRK/B', 'BTC/USD', 'ES', 'ZC'].map(tagSym) }));
""", "el", "clock", "titleParts", "titleEl", "timeOf", "tagSym")
    assert out["mark"] == ["Trump delays ", "<mark>tariffs", " on Canada until March"]
    assert out["two"] == 4 and out["emoji"] == "Fed" and out["wrong"] == ["Fed"] and out["none"] == ["Fed"]
    assert out["html"] == "<img src=x onerror=alert(1)> "   # a string: append() makes a text node of it
    assert out["links"][0] == ["a", "https://www.benzinga.com/1", "noopener noreferrer"]
    assert out["links"][1:] == [["span", None, None]] * 7
    assert out["times"] == [["10:41", "10:41 CT"], ["~10:41", "The source gives no time: first seen here at 10:41 CT"],
                            ["day", "The source gives only the date: Tue, Dec 22"]]
    assert out["tags"] == ["AAPL", "BRK.B", "BTCUSD", None, None]   # ES and ZC here are futures, not Eversource and a stock


def test_the_newest_page_is_joined_only_to_rows_it_reaches():
    out = node("""
/*PARTS*/
const h = (id, t = id) => ({ id, t }), run = (a, b) => { const o = []; for (let i = a; i >= b; i--) o.push(h(i)); return o; };
const ids = (r) => [r.items.length, r.items[0]?.id, r.items.at(-1)?.id, r.more];
const page = (a) => ({ items: run(a, a - 99), more: true });
console.log(JSON.stringify({
  few: ids(joined(page(205), run(200, 1), false)), none: ids(joined(page(200), run(200, 101), true)),
  touches: ids(joined(page(300), run(201, 1), false)),   // its last is the newest of the old ones
  gap: ids(joined(page(400), run(200, 1), false)),       // 200 new: what lies between is not known, so Show older goes on from the page
  next: ids(joined(page(300), run(200, 1), false)),
  same_t: joined({ items: [h(5, 9), h(4, 9)], more: true }, [h(4, 9), h(3, 9), h(2, 8)], true).items.map((x) => x.id),
  all: ids(joined({ items: run(50, 1), more: false }, run(200, 1), true)), first: ids(joined(page(200), [], false)) }));
""", "below", "joined")
    assert out == {"few": [205, 205, 1, False], "none": [100, 200, 101, True], "touches": [300, 300, 1, False], "gap": [100, 400, 301, True], "next": [100, 300, 201, True],
                   "same_t": [5, 4, 3, 2], "all": [50, 50, 1, False], "first": [100, 200, 101, True]}


def test_whatever_comes_in_the_list_loaded_is_the_servers_without_a_gap():
    """A new or changed headline can stand anywhere: at the top, under the first page, between two rows read long ago."""
    out = node("""
const PAGE = 100, MOST = 500, WHOLE = 1, NOW = 2, AWAY = 'away', S = { symbol: 'ES' }, document = { hidden: false }, M = { from: Infinity }, D = {}, sorry = (e) => { throw e; };
const guard = (f) => f, inView = () => true, marksOn = () => false, soon = () => {}, replayAt = () => null, render = () => {}, status = () => {}, viewKey = () => 'k', loadSettings = () => {};
const ui = { list: { scrollTop: 0, classList: { add() {} } } }, log = [];
const V = { items: [], more: false, key: '', rat: null, gen: 0, wait: null, again: 0, from: Infinity, heard: 0 };
let base = [], id = 0;
const put = (...ts) => { for (const t of ts) base.push({ id: ++id, t }); return { type: 'headlines', n: ts.length, from: Math.min(...ts) }; };
const sorted = () => [...base].sort((a, b) => b.t - a.t || b.id - a.id);
async function page(p = {}) {
  log.push(p.limit || PAGE);
  const got = sorted().filter((h) => p.before_t == null || h.t < p.before_t || (h.t === p.before_t && h.id < p.before_id)), n = p.limit || PAGE;
  return { items: got.slice(0, n), more: got.length > n };
}
/*PARTS*/
const run = (a, n) => Array.from({ length: n }, (_, i) => a + i), out = {};
const step = async (name, m) => { log.length = 0; if (m) onMessage(m); ui.pill = ''; await load(); if (V.wait) ui.pill = V.wait.fresh + (V.wait.past ? '+' : ''); showWaiting(); out[name] = [V.items.length, log.join(' '), JSON.stringify(V.items) === JSON.stringify(sorted().slice(0, V.items.length)), V.more === V.items.length < base.length, ui.pill]; };
(async () => {
  put(...run(1000, 18));
  await step('few');
  await step('under_the_page', put(...run(500, 60), ...run(1100, 90)));   // the 18 were all there was
  await older();
  await step('top', put(1200));
  await step('between', put(...run(1190, 5), 1100.5, 700));               // under the page's last row
  ui.list.scrollTop = 500;   // (the pill's press goes back to the top)
  await step('read_further_down', put(1300, 400));
  ui.list.scrollTop = 500;
  await step('many', put(...run(2000, 250)));
  await step('quiet');
  await step('settings', { type: 'headlines', n: 0 });
  await step('changed_under_the_page', { type: 'headlines', n: 1, from: 900 });   // the list does not grow with each of these
  put(...run(3000, 90)); base = base.filter((h) => h.t !== 2100);
  await step('settings_again', { type: 'headlines', n: 0 });
  ui.list.scrollTop = 500;
  await step('very_many', put(...run(4000, 300), 2050.5));
  console.log(JSON.stringify(out));
})();
""", "again", "load", "below", "joined", "downTo", "showWaiting", "older", "onMessage")
    assert {k: v[2:4] for k, v in out.items()} == {k: [True, True] for k in out}
    assert {k: v[0] for k, v in out.items()} == {"few": 18, "under_the_page": 108, "top": 169, "between": 176, "read_further_down": 177, "many": 100, "quiet": 100,
                                                 "settings": 100, "changed_under_the_page": 100, "settings_again": 190, "very_many": 100}   # (300 new: Show older goes on from the page)
    assert out["read_further_down"][4] == "1" and out["many"][4] == "100+" and out["very_many"][4] == "100+"
    assert out["top"][1] == out["many"][1] == out["quiet"][1] == "100" and out["between"][1] == "100 269"   # the longer answer only when one stands under the page


MARKS_JS = """
const DAY = 86400e3, MOST = 500, T0 = 1796842800000, MIN = 60e3, log = [];
const S = { symbol: 'ES', bars: [{ t: T0 }], st: { heads: true }, replay: null }, document = { hidden: false }, TK_MULTI = false, calSpec = () => false, mode = () => 'key';
const HOLD = 2000, prim = { update() {} }, panelInfo = () => {}, guard = (f) => f, inView = () => false, soon = () => {}, again = () => {}, D = {}, V = { items: [] }, PAGE = 100, NOW = 2, WHOLE = 1;
const M = { items: [], info: null, key: '', sym: '', until: 0, at: 0, gen: 0, failed: false, whole: false, from: Infinity, asked: null };
let base = Array.from({ length: 1200 }, (_, i) => ({ id: i + 1, t: T0 + i * MIN })), down = false, gate = null;
async function api(method, url) {
  const p = new URL(url, 'http://x').searchParams, n = (k) => Number(p.get(k)), end = p.has('end') ? n('end') : Infinity;
  log.push([p.get('symbol'), n('start'), p.has('before_t')]);
  let got = base.filter((h) => h.t >= n('start') && h.t <= end).sort((a, b) => b.t - a.t || b.id - a.id);
  if (p.has('before_t')) got = got.filter((h) => h.t < n('before_t') || (h.t === n('before_t') && h.id < n('before_id')));
  await gate;
  if (down) throw new Error('down');
  return { items: got.slice(0, n('limit')), more: got.length > n('limit') };
}
const right = () => JSON.stringify(M.items.map((h) => [h.id, h.title])) === JSON.stringify(base.filter((h) => h.t >= S.bars[0].t && h.t <= M.until).sort((a, b) => a.t - b.t || a.id - b.id).slice(-HOLD).map((h) => [h.id, h.title]));
const step = async (name, f) => { log.length = 0; await f(); out[name] = [log.length, right()]; }, out = {};
const put = (t, title) => { base.push({ id: base.length + 1, t, title }); return { type: 'headlines', n: 1, from: t }; };
"""


def test_a_new_headline_costs_each_chart_one_small_question():
    out = node(MARKS_JS + """
/*PARTS*/
(async () => {
  await step('first', () => loadMarks());
  await step('quiet', () => loadMarks());                                       // nothing new: nothing asked
  await step('one', async () => { onMessage(put(T0 + 1300 * MIN)); await loadMarks(); });
  out.start = log[0][1] === T0 + 1300 * MIN;
  await step('older', async () => { onMessage(put(T0 + 600 * MIN + 1)); await loadMarks(); });   // one that came in late, and one that changed
  base[700] = { ...base[700], title: 'changed' };
  await step('changed', async () => { onMessage({ type: 'headlines', n: 1, from: base[700].t }); await loadMarks(); });
  await step('three', async () => { for (const m of [1310, 1305, 1320]) onMessage(put(T0 + m * MIN)); await loadMarks(); });
  // the server away, then two more: the next one asks for all that is missing
  down = true;
  await step('down', async () => { onMessage(put(T0 + 1330 * MIN)); await loadMarks(); });
  down = false;
  await step('back', async () => { onMessage(put(T0 + 1340 * MIN)); await loadMarks(); });
  // overtaken: the second question holds the first one's
  let open;
  gate = new Promise((r) => { open = r; });
  await step('overtaken', async () => { onMessage(put(T0 + 1350 * MIN)); const a = loadMarks(); onMessage(put(T0 + 1360 * MIN)); const b = loadMarks(); open(); await Promise.all([a, b]); });
  gate = null;
  base = base.filter((h) => h.id % 2);                                           // Never show was changed: all of them again
  await step('settings', async () => { onMessage({ type: 'headlines', n: 0 }); await loadMarks(); });
  await step('connected', async () => { base.push({ id: 5000, t: T0 + 5 * MIN }); reload(); await loadMarks(); });
  await step('symbol', async () => { S.symbol = 'NQ'; await loadMarks(); });
  S.replay = { at: T0 + 100 * MIN };
  M.key = '';
  await step('replay', () => loadMarks());
  await step('later', async () => { onMessage(put(T0 + 3000 * MIN)); await loadMarks(); });   // after all this replay holds
  await step('then', async () => { onMessage(put(T0 + 30 * MIN + 2)); await loadMarks(); });
  await step('ahead', async () => { S.replay.at = M.until + 1; await loadMarks(); });
  base = Array.from({ length: 4000 }, (_, i) => ({ id: i + 1, t: T0 + i * MIN }));
  S.replay = null;
  M.key = '';
  await step('many', () => loadMarks());
  await step('one_of_many', async () => { onMessage(put(T0 + 5000 * MIN)); await loadMarks(); });
  await step('flood', async () => { base.push(...Array.from({ length: 3000 }, (_, i) => ({ id: 5000 + i, t: T0 + (5001 + i) * MIN }))); onMessage({ type: 'headlines', n: 3000, from: T0 + 5001 * MIN }); await loadMarks(); });
  console.log(JSON.stringify(out));
})();
""", "marksOn", "marksKey", "loadMarks", "onMessage", "reload")
    assert out.pop("start")
    assert {k: v[1] for k, v in out.items() if not v[1]} == {"down": False}   # what is held is what the server has, each time
    assert {k: v[0] for k, v in out.items()} == {
        "first": 3, "quiet": 0, "one": 1, "older": 2, "changed": 2, "three": 1, "down": 1, "back": 1, "overtaken": 2, "settings": 2, "connected": 2, "symbol": 2,
        "replay": 2, "later": 0, "then": 2, "ahead": 2, "many": 4, "one_of_many": 1, "flood": 4}


def test_a_marks_card_says_the_day_the_number_and_all_there_are():
    out = node(EL_JS + """
const HM = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
Object.assign(ax, { hm: HM, calDay: new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', weekday: 'short', month: 'short', day: 'numeric' }) });
const at = (d, hm) => Date.parse(`2026-12-${d}T${hm}:00-06:00`), CARD = 300, guard = (f) => f, placeCard = () => {}, closeCard = () => {}, M = { open: null, pinned: false };
S.replay = { at: at(22, '16:00') };   // (its day, whatever day the test runs)
let card = { hidden: true, scrollTop: 0, replaceChildren(...k) { this.kids = k; this.scrollTop = 0; } };
/*PARTS*/
const h = (id, t, more = {}) => ({ id, t, how: 'time', title: `T${id}`, url: '', name: 'BLS', ...more });
const flat = (e) => (typeof e === 'string' ? e : e.textContent ?? (e.kids || []).map(flat).join(' ')), said = () => card.kids.filter((k) => k.className !== 'hl-x').map(flat);
const out = {}, two = { items: [h(1, at(21, '15:17')), h(2, at(22, '11:17'), { summary: '+0.3% in Nov 2026' }), h(3, at(22, '12:00'))] };
openCard(two, false); out.days = said();
openCard({ items: two.items.slice(1) }, false); out.today = said();
S.replay = { at: at(23, '09:00') };
openCard({ items: two.items.slice(1, 2) }, true); out.yesterday = said();
const many = (n) => ({ items: Array.from({ length: n }, (_, i) => h(10 + i, at(23, '08:30') + i)) }), n = () => card.kids.filter((k) => k.className === 'hl-c').length;
openCard(many(37), false); out.hover = [n(), said().at(-1)];
openCard(many(37), true); out.pinned = [n(), said().at(-1)];
card.scrollTop = 90;
openCard(many(38), true); out.more = [n(), card.scrollTop];
openCard(many(500), true); out.most = [n(), said().at(-1)];
openCard(two, true); out.other = card.scrollTop;
console.log(JSON.stringify(out));
""", "el", "n1", "clock", "titleParts", "titleEl", "timeOf", "openCard")
    assert out["days"] == ["Mon, Dec 21", "15:17 T1 BLS", "Tue, Dec 22", "11:17 T2 BLS +0.3% in Nov 2026", "12:00 T3 BLS"]
    assert out["today"] == ["11:17 T2 BLS +0.3% in Nov 2026", "12:00 T3 BLS"] and out["yesterday"] == ["Tue, Dec 22", "11:17 T2 BLS +0.3% in Nov 2026"]
    assert out["hover"] == [8, "29 more: click the mark to see all"] and out["pinned"] == [37, "08:30 T46 BLS"]
    assert out["more"] == [38, 90] and out["most"] == [300, "200 more: zoom in to see them"] and out["other"] == 0


def test_nothing_a_reader_sees_has_an_em_dash_and_no_markup_is_made_of_data():
    assert "—" not in SRC and "\\u2014" not in SRC
    assert SRC.count(".innerHTML") == 1 and "${" not in SRC.split("D.el.innerHTML = `")[1].split("`;")[0]   # the settings' own fixed text
    assert "insertAdjacentHTML" not in SRC and "outerHTML" not in SRC


def test_the_news_chime_is_the_headline_alerts_and_the_others_sound_as_before():
    out = node(function("app.js", "alertSound") + """
const S = { alerts: [{ id: 1, kind: 'price' }, { id: 2, kind: 'line' }, { id: 3, kind: 'level' }] };
console.log(JSON.stringify([{ alert_id: null, kind: 'headline', message: 'tariff: Trump delays tariffs (Alpaca (Benzinga), 10:41 CT)' },
  { alert_id: null, message: 'USD CPI m/m in 5 min (High impact)' }, { alert_id: null, message: 'ES gap up' }, { alert_id: null },
  { alert_id: 1 }, { alert_id: 2 }, { alert_id: 3 }, { alert_id: 9 }].map(alertSound)));
""")
    assert out == ["news", "news", "level", "level", "price", "price", "level", "price"]


# ---- nothing here stops the app ---------------------------------------------------------------------------------------------

HOOKS_JS = """
const stub = new Proxy(function () {}, {
  get: (t, k) => (k === Symbol.toPrimitive ? () => 'stub' : k === 'then' || k === Symbol.unscopables ? undefined : stub),
  apply: () => stub, set: () => true });
const S = { symbol: 'ES', spec: '5m', st: {}, cs: {}, subId: 0, quotes: {}, instruments: {}, vp: {}, bars: [], alerts: [] };
const known = { S, local: { get: (k, d) => d, set() {} }, TK_MULTI: false, TK_CELL: null, said: [], subscribed: 0, subscribe: () => { known.subscribed += 1; }, isExtSym: () => false, chartSym: (s) => s };
const errors = [];
console.error = (...a) => errors.push(a.map(String).join(' '));
const world = (heads) => new Proxy(heads ? Object.assign(Object.create(known), { heads }) : known, {
  has: (t, k) => (k === 'heads' ? !!heads : k in t || !(k in globalThis)), get: (t, k) => (k in t ? t[k] : k === Symbol.unscopables ? undefined : stub),
  set: (t, k, v) => { t[k] = v; return true; } });
const hello = { type: 'hello', instruments: { ES: {} }, catalog: {}, levels: [], holidays: {}, only_futures: [], alerts: [], events: [], quotes: [], watchlists: {}, notify: {} };
/*PARTS*/
const boom = () => { throw new Error('boom'); }, late = async () => { throw new Error('late'); };
function run(heads) {
  known.subscribed = 0;
  const f = Function('w', `with (w) { ${ON} return onMessage; }`)(world(heads));
  let threw = '';
  try { f(hello); f({ type: 'headlines', n: 1 }); } catch (e) { threw = e.message; }
  return { subscribed: known.subscribed, threw };
}
(async () => {
  const out = { missing: run(null), bare: run({ reload: boom, onMessage: boom }) };
  out.guarded = run({ reload: guard(boom), onMessage: guard(late) });
  out.twice = run({ reload: guard(boom), onMessage: guard(late) });
  await new Promise((r) => setTimeout(r, 10));
  out.errors = errors;
  let drawn = 0;
  const draw = () => { drawn += 1; throw new Error('draw'); };
  /*PAINTER*/
  const target = { useMediaCoordinateSpace: (f) => f({ context: {}, mediaSize: { width: 1, height: 1 } }) };
  try { painter.draw(target); painter.draw(target); out.painted = 'went on'; } catch (e) { out.painted = e.message; }
  out.drawn = drawn;
  out.drawErrors = errors.filter((e) => e.includes('draw')).length;
  console.log(JSON.stringify(out));
})();
"""


def test_a_missing_or_failing_page_file_never_stops_the_sockets_messages_or_the_drawing():
    out = node(f"const ON = {json.dumps(app_part('onMessage'))};\n" + HOOKS_JS.replace("/*PAINTER*/", part("painter")), "said", "oops", "guard")
    assert out["missing"] == {"subscribed": 1, "threw": ""}
    assert out["bare"]["threw"] == "boom"   # what guard() is for
    assert out["guarded"] == out["twice"] == {"subscribed": 1, "threw": ""}
    assert sum("boom" in e for e in out["errors"]) == 1 and sum("late" in e for e in out["errors"]) == 1   # each said once
    assert out["painted"] == "went on" and out["drawn"] == 2 and out["drawErrors"] == 1


def test_a_file_that_throws_while_it_loads_leaves_no_heads_behind():
    out = node(f"const SRC = {json.dumps(SRC)};\n" + """
const vm = require('vm'), window = {}, TK_CELL = null, TK_MULTI = false;
const ctx = vm.createContext({ window, TK_CELL, TK_MULTI, console, document: { createElement() { throw new Error('no page'); } } });
let threw = '';
try { vm.runInContext(SRC, ctx); } catch (e) { threw = e.message; }
console.log(JSON.stringify({ threw, heads: typeof window.heads, inScripts: vm.runInContext('typeof heads', ctx) }));
""")
    assert out == {"threw": "no page", "heads": "undefined", "inScripts": "undefined"}


def test_everything_the_app_and_the_library_call_goes_through_guard():
    assert re.search(r"window\.heads = \{ onMessage: guard\(onMessage\), reload: guard\(reload\), study: guard\(study\) \};\n\}\)\(\);\s*$", SRC)
    for call in ("subscribeCrosshairMove(", "subscribeClick(", "setInterval(", "setTimeout(", "requestAnimationFrame("):
        assert all(x.startswith("guard(") for x in SRC.split(call)[1:]), call
    for on in re.findall(r"addEventListener\('[\w-]+', (\S{6})", SRC):
        assert on == "guard(", on
