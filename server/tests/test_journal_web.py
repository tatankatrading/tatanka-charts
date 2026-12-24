"""The Journal's page code (web/journal.js) in node: the whole file in a page of stand-ins (journal_web.js), a clock run by
hand and a server the test answers for. The words and the pictures' geometry, when the page asks, the two sources' own
periods and accounts, tags and notes saved in order, the CSV rows."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
HARNESS = Path(__file__).with_name("journal_web.js")


def run(js: str):
    """Runs js (the body of an async function) beside the harness; what it gives out() is the result."""
    src = f"""const {{ page, report, trade, group, SETTINGS }} = require({json.dumps(str(HARNESS))});
const out = (v) => console.log(JSON.stringify(v ?? null));
(async () => {{ {js} }})().catch((e) => {{ console.error(e); process.exit(1); }});"""
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


# ---- pictures and words -------------------------------------------------------------------------------------------------

def test_a_groups_bar_its_scale_and_its_whisker():
    """The scale ends at the largest average of the groups that are not few, or further for their intervals, up to twice it;
    what goes past is cut there and says so. A few group's bar has no whisker."""
    got = run("""
const p = page(), f = (js, ...a) => { p.c.a = a; return p.run(`${js}(...a)`); };
const g = [group({ n: 40, few: false, avg: 40, lo: 10, hi: 70, net: 1600, win_rate: 55 }), group({ n: 35, few: false, avg: -20, lo: -60, hi: 20, net: -700, win_rate: 40 }), group({ n: 3, avg: 300, net: 900, win_rate: 100 })];
out({ M: f('jrScale', g, 'avg'), wide: f('jrScale', [group({ n: 40, few: false, avg: 10, lo: -80, hi: 100 })], 'avg'), net: f('jrScale', g, 'net'), only_few: f('jrScale', [g[2]], 'avg'), empty: f('jrScale', [group()], 'avg'),
  a: f('jrBarOf', g[0], 'avg', 70), b: f('jrBarOf', g[1], 'avg', 40), few: f('jrBarOf', g[2], 'avg', 70), win: f('jrBarOf', g[1], 'win', 1), none: f('jrBarOf', group(), 'avg', 70) });""")
    assert (got["M"], got["wide"], got["net"], got["only_few"], got["empty"]) == (70, 20, 1600, 300, 1)
    a, b, few = got["a"], got["b"], got["few"]
    assert a["a"] == 50 and a["b"] == pytest.approx(50 + 50 * 40 / 70) and a["lo"] == pytest.approx(50 + 50 / 7) and a["hi"] == 100
    assert a["up"] and not a["cutA"] and not a["cutB"]
    assert (b["a"], b["b"], b["lo"], b["hi"], b["up"], b["cutA"], b["cutB"]) == (25, 50, 0, 75, False, True, False)
    assert (few["b"], few["lo"], few["cutB"]) == (100, None, True)
    assert (got["win"]["a"], got["win"]["b"], got["win"]["up"]) == (0, 40, False) and got["none"] is None


def test_what_a_difference_says():
    got = run("""
const p = page(), say = (d) => { p.c.d = d; return p.run("jrDiffText(d, 'At a level', 'at a level', 'not', 'trade')"); };
out([say({ a: 41, b: 12, why: 'few' }), say({ a: 41, b: 40, why: 'days', da: 3, db: 12 }), say({ d: 60, lo: 25, hi: 95, why: '' }), say({ d: -60, lo: -95, hi: -25, why: '' }), say({ d: 50, lo: -14, hi: 114, why: '' }), say({ d: 4.5, lo: 0, hi: 9, why: '' })]);""")
    assert got == ["Too few to compare yet: 41 at a level, 12 not (30 entries needed in each).",
                   "Too few days to compare yet: at a level 3, not 12 (5 needed in each).",
                   "At a level did better: +$60 a trade (95%: +$25 to +$95).", "At a level did worse: −$60 a trade (95%: −$95 to −$25).",
                   "No clear difference: +$50 a trade (95%: −$14 to +$114).", "No clear difference: +$4.50 a trade (95%: $0.00 to +$9.00)."]


def test_what_is_said_of_commissions():
    """NinjaTrader sends none for an account with no commission template: then no number is called "after commissions"."""
    got = run("""
const p = page();
out([[0, 46], [undefined, 46], [46, 46], [46, 1060]].map(([a, b]) => { p.c.s = { bare: a, trades: b }; return p.run('jrBare(s)'); }));""")
    assert got == ["Every number is after commissions.", "Every number is after commissions.",
                   "No commission came with these fills: every number is before commissions.",
                   "No commission came with the fills of 46 of these 1,060 trades: those are before commissions."]


def test_a_trades_level_in_words():
    got = run("""
const p = page(), t = (lv) => { p.c.t = trade(1, { lv }); return [p.run('jrLevelText(t)'), p.run('jrLevelLines(t).join(" ")')]; };
const T = Date.UTC(2026, 11, 18, 15, 35), known = { seen: Date.UTC(2026, 11, 18, 14, 15) };
out([t({ state: 'touch', name: 'S1', price: 6900, dist: 1.25, pct: 1.5625, act: 'fade', from: 'above', on: [['low', 0]], ...known }), t({ state: 'touch', name: 'R2', price: 6900, dist: -0.5, pct: 0.6, act: 'with', from: 'above', on: [], ...known }),
  t({ state: 'touch', name: 'S1', price: 6900, dist: 0, pct: 0, act: 'unclear', from: null, on: null }), t({ state: 'after', name: 'S1', price: 6900, dist: 2.5, pct: 3.125, act: 'fade', from: 'above', touched: T, on: [['high', 0], ['POC', 1], ['VAH', 0]] }),
  t({ state: 'after', name: 'S1', price: 6900, dist: -6.25, pct: 7.8, act: 'with', from: 'above', touched: T, on: [] }), t({ state: 'away', name: 'P', price: 6920.5, dist: 9.5, pct: 11.9 }), t({ state: 'none', why: 'early' })]);""")
    assert [a for a, _ in got] == ["S1 fade 1.25", "R2 with the break 0.50", "S1 unclear 0.00", "S1 reaction, fade 2.50", "S1 reaction, with the break 6.25", "not at a level (P, 9.50 away)", "no levels known"]
    full = [b for _, b in got]
    assert full[0] == "At the touch of S1 6900.00: 1.25 above, 1.6% of the average day. Price came from above: a fade. S1 sits on the prior day's low. Levels known since Dec 18 08:15."
    assert "0.50 below" in full[1] and "with the break" in full[1] and "R2 is on no level of the prior day." in full[1]
    assert "right at it" in full[2] and "Not clear which side price came from." in full[2] and "The prior day's levels are not known here." in full[2]
    assert "entry 2.50 above" in full[3] and "Price touched it at 09:35." in full[3] and "the prior day's high, POC and VAH." in full[3]
    assert full[5] == "Not at a level: the nearest is P 6920.50, 9.50 away."
    assert full[6] == "No levels known: that day's levels were not out yet."


def test_the_line_about_the_accounts():
    got = run("""
const p = page(), a = (name, trades, on = true, seen = false, net = 0) => ({ name, trades, on, seen, net }), f = (list, src = 'live') => { p.c.l = list; p.c.s = src; return p.run('jrAcctLine(l, s)'); };
out([f([a('Live-1', 38), a('Sim101', 55), a('Algo-2', 0)]), f([a('Live-1', 38), a('Sim101', 0, false)]), f([a('Live-1', 38), a('Sim101', 55, false), a('Algo-2', 3, false)]), f([a('Live-1', 38)]),
  f([a('Practice', 4), a('Practice (seen)', 6, false, true, -110)], 'practice'), f([a('Practice', 4), a('Practice (seen)', 1, true, true, -110)], 'practice'),
  f(['A', 'B', 'C', 'D'].map((x) => a(x, 1))), f(['A', 'B', 'C', 'D', 'E'].map((x) => a(x, 1, x === 'E')))]);""")
    assert [x["text"] for x in got] == ["2 accounts together: Live-1 (38), Sim101 (55)", "", "Left out: Sim101 (55), Algo-2 (3)", "",
                                        "Left out: 6 trades on days already seen, −$110.00", "With 1 trade on days you had already seen",
                                        "4 accounts together", "Left out: 4 accounts"]                      # twelve names were six lines
    assert [x["gold"] for x in got] == [False] * 5 + [True, False, False]
    assert [x["title"] for x in got[-2:]] == ["4 accounts together: A (1), B (1), C (1), D (1)", "Left out: A (1), B (1), C (1), D (1)"]


def test_ticking_accounts():
    """All until one is left out; the last one out, or all of them in, is All again; days already seen are never in All."""
    got = run("""
const p = page(), l = ['A', 'B', 'C', 'C (seen)'].map((name) => ({ name, seen: name.endsWith(' (seen)') })), f = (chosen, name) => { Object.assign(p.c, { l, chosen, nm: name }); return p.run('jrTick(l, chosen, nm)'); };
out([f(null, 'B'), f(['A', 'C'], 'B'), f(['A'], 'A'), f(null, 'C (seen)'), f(['A', 'B', 'C', 'C (seen)'], 'C (seen)'), f(['gone', 'A'], 'B')]);""")
    assert got == [["A", "C"], None, None, ["A", "B", "C", "C (seen)"], None, ["A", "B"]]


def test_the_day_bars_are_days_until_they_are_too_thin():
    """A bar per day while each has 3 px; then a week's together, then a month's. What a click on one asks for."""
    got = run("""
const p = page(), days = Array.from({ length: 100 }, (_, i) => new Date(Date.UTC(2026, 6, 6) + i * 864e5)).filter((d) => d.getUTCDay() % 6).map((d) => ({ date: d.toISOString().slice(0, 10), net: 10, trades: 1, on: false }));
const f = (w, l = days) => { Object.assign(p.c, { l, w }); const g = p.run('jrDayGroups(l, w)'); return [g.unit, g.list.length, g.list[0].id, g.list[0].label, g.list[0].net, g.slot]; };
out([days.length, f(400), f(200), f(40), f(400, days.slice(0, 1))]);""")
    n, day, week, month, one = got
    assert n == 72 and day[:5] == ["day", 72, "2026-07-06", "Jul 6", 10] and day[5] >= 3
    assert week[:5] == ["week", 15, "2026-07-06..2026-07-10", "Jul 6 to 10", 50]
    assert month[:3] == ["month", 4, "2026-07-06..2026-07-31"] and one[:3] == ["day", 1, "2026-07-06"]


DRAW = """
const ink = (p) => {   // what a drawing puts on a canvas W wide, 200 high: the calls it makes
  p.run(`var calls = [], W = 1000; jrCanvas = () => ({ W, H: 200, ctx: new Proxy({}, { get: (t, k) => (k in t ? t[k] : k === 'measureText' ? (s) => ({ width: 6.6 * s.length }) : (...a) => calls.push([k, ...a, k === 'fillRect' ? t.fillStyle : null])), set: (t, k, v) => { t[k] = v; return true; } }) })`);
  return (js) => p.run(`calls = []; ${js}; calls`);
};
"""


def test_the_full_view_s_day_bars_stand_under_their_days_of_the_curve():
    """By day: a day's bar and its point have one x (bars of 20 px at most, close together at the right, stood under other
    days), and the day under the pointer is marked in both. The tab's bars stay close together."""
    got = run(DRAW + """
const days = [3, 4, 7, 8, 9].map((d, i) => ({ date: `2026-12-0${d}`, net: i % 2 ? -50 : 100, trades: 1, on: false })), p = page(), draw = ink(p);
p.c.days = days; p.c.data = report([], { days, day_curve: days.map((d) => [d.date, d.net, d.net, 100]) });
p.run("JR.data = data; JR.view.by = 'day'; JR.full = true"); p.$('#jr-f-days').id = 'jr-f-days'; p.$('#jr-f-curve').id = 'jr-f-curve';
const bars = (id) => { draw(`drawJournalDays($('${id}'), days)`); return p.run(`$('${id}').groups.list.map((d) => Math.round(d.x))`); };
const full = bars('#jr-f-days'), at = p.run("days.map((d, i) => Math.round(jrAtX(W - 62, days.length, i)))"), pick = p.run("$('#jr-f-days').pick(400).id"), tab = bars('#jr-days');
const line = (js) => { p.run(js); const c = draw("jrDrawCurve($('#jr-f-curve'), true)").filter((x) => x[0] === 'moveTo' && x[2] === 0); const lit = draw("drawJournalDays($('#jr-f-days'), days)").filter((x) => x[0] === 'fillRect' && x[4] === 200); return [c.map((x) => Math.floor(x[1])), lit.map((x) => Math.round(x[1] + x[3] / 2))]; };
out({ full, at, pick, tab, bar: line("JR.dayHover = $('#jr-f-days').groups.list[1]; JR.hover = null"), curve: line('JR.dayHover = null; JR.hover = 3'), none: line('JR.hover = null') });""")
    assert got["full"] == got["at"] and got["pick"] == "2026-12-04" and got["tab"] == [906, 926, 946, 966, 986]
    assert got["bar"] == [[got["at"][1]], [got["at"][1]]] and got["curve"] == [[got["at"][3]], [got["at"][3]]] and got["none"] == [[], []]


def test_a_practice_curve_says_the_day_practiced():
    """Its points are in the order practiced, its drawdown, run and day bars by the day practiced: the market's dates alone
    under it ran back and forth."""
    got = run(DRAW + """
const p = page(), draw = ink(p), at = (d, h) => Date.UTC(2026, d, 6, h, 16);
p.c.data = report([], { curve: [[at(10, 15), 100, 100, 100, '2026-12-18'], [at(1, 15), -50, 50, 100, '2026-12-22']] });
p.run("JR.data = data; JR.src = 'practice'; JR.full = true; JR.hover = 0"); p.$('#jr-f-curve').id = 'jr-f-curve';
const read = p.run('jrReadout()'), dates = draw("jrDrawCurve($('#jr-f-curve'), true)").filter((x) => x[0] === 'fillText' && /[A-Z]/.test(x[1])).map((x) => x[1]);
p.c.data.curve.forEach((x) => x.pop()); out([read, dates, p.run('jrReadout()')]);""")
    assert got[0].startswith("practiced Dec 18 · Nov 6 09:16 · +$100.00") and got[1] == ["Dec 18", "Dec 22"] and got[2].startswith("Nov 6 09:16")


def test_large_dollars_fit_beside_the_curve():
    got = run("const p = page(); out([0, 95, -7800, 99999, 100000, -125000, 999999, 1250000, -12500000].map((v) => { p.c.v = v; return p.run('jrAxis(v)'); }));")
    assert got == ["$0", "+$95", "−$7,800", "+$99,999", "+$100k", "−$125k", "+$1M", "+$1.25M", "−$12.5M"]


def test_few_beside_thirty_or_more_says_the_entries():
    """45 trades on two accounts are 29 decisions: "few" beside 45 alone looked wrong."""
    got = run("""
const p = page(), f = (o) => { p.c.g = group(o); return p.run('jrCount(g).map((x) => (typeof x === "string" ? x : x.textContent))'); };
out([f({ n: 45, entries: 29 }), f({ n: 12, entries: 6 }), f({ n: 45, entries: 40, few: false }), f()]);""")
    assert got == [["45", "few", "29 entries"], ["12", "few"], ["45"], ["0"]]


def test_an_amount_keeps_its_sign():
    """A line may break between its words, never between − and $."""
    got = run("""
const p = page(), f = (s) => { p.c.s = s; return p.run('jrNb(s).map((x) => (typeof x === "string" ? x : [x.className, x.textContent]))'); };
out([f('−$2.01 now · at its high'), f('Dec 18 to −$4')]);""")
    assert [x for x in got[0] if x != " "] == [["nb", "−$2.01"], "now", "·", "at", "its", "high"]
    assert "".join(x if isinstance(x, str) else x[1] for x in got[1]) == "Dec 18 to −$4"


def test_an_open_trade_is_open_then_only_in_a_period_that_is_over():
    """The server says which: by the page's clock every open trade was "open then" two minutes after the last fill."""
    got = run("""
const t = trade(1, { open: true, net: null, exit: null, exit_ts: null }), p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([t], { end: p.clock.now + 60_000, past })) });
let past = false;
const said = () => { p.c.t = t; return [p.run('jrResult(t)'), p.$('#jr-list').children[0].children[1].textContent]; };
p.run('journalLoad()'); await p.settle(); await p.clock.tick(600_000); p.run('jrRender()'); const now = said();
past = true; p.run('journalLoad()'); await p.settle(); out([now, said()]);""")
    assert got == [["open", "open"], ["open then", "open then"]]


def test_round_dollars_beside_the_curve():
    got = run("const p = page(); out([[-7800, 5200], [0, 95], [-40, 0], [0, 0]].map(([lo, hi]) => { Object.assign(p.c, { lo, hi }); return p.run('jrTicks(lo, hi)'); }));")
    assert got[0] == [-5000, 0, 5000] and got[1] == [0, 25, 50, 75] and got[2] == [-40, -30, -20, -10, 0] and 0 in got[3]


# ---- when the page asks, and what for --------------------------------------------------------------------------------------

def test_fills_ask_at_most_every_five_seconds():
    """A fill every 100 ms for 12 seconds: asked at 0, 5, 10 and once after the last at 15, no more. This page's own save and
    the other source ask nothing; another page's tag does."""
    got = run("""
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([])) }), t0 = p.clock.now;
for (let i = 0; i < 120; i++) { p.run('journalSoon()'); await p.settle(); await p.clock.tick(100); }
await p.clock.tick(30_000);
const fills = p.reports().map((a) => a.at - t0), n = p.reports().length;
p.run("journalHeard({ type: 'journal', source: 'live', page: JR.page }); journalHeard({ type: 'journal', source: 'practice', page: 'x' })");
await p.clock.tick(10_000);
const own = p.reports().length - n;
p.run("journalHeard({ type: 'journal', source: null, page: 'x' })");
await p.clock.tick(10_000);
out({ fills, own, other: p.reports().length - n });""")
    assert got == {"fills": [0, 5000, 10000, 15000], "own": 0, "other": 1}


def test_a_closed_tab_asks_nothing():
    got = run("""
const p = page({ open: false, answer: () => report([]) });
p.run('journalSoon(); journalLoad()');
await p.clock.tick(20_000);
out(p.asked.length);""")
    assert got == 0


def test_live_and_practice_keep_their_own_period():
    """Live starts at 30 days, practice at All; a period picked for one leaves the other's, and both are there again after
    a reload. What was stored is checked: an unknown period or a custom one without its dates is the start."""
    got = run("""
const stored = {}, answer = (m, u) => (u.includes('settings') ? SETTINGS : report([]));
const p = page({ stored, answer }), range = (q) => new URL(q.url, 'http://x').searchParams.get('range') + ' ' + new URL(q.url, 'http://x').searchParams.get('source');
p.run('journalLoad()'); await p.settle();
p.run("JR.view.live.range = '90'; jrKeep(); jrGo()"); await p.settle();
p.run("jrSource('practice'); jrGo()"); await p.settle();
p.run("JR.view.practice.range = '7'; jrKeep(); jrGo()"); await p.settle();
const q = page({ stored, answer });
out({ asked: p.reports().map(range), again: q.run('JR.view'), bad: q.run(`[jrViewClean('{"live":{"range":"custom","from":"2026-12-01"},"practice":{"range":"tod"},"bar":"x"}'), jrViewClean('{"live":{"range":"custom","from":"2026-12-01","to":"2026-12-05"}}').live, jrViewClean('nonsense').live]`) });""")
    assert got["asked"] == ["30 live", "90 live", "all practice", "7 practice"]
    assert got["again"]["live"]["range"] == "90" and got["again"]["practice"]["range"] == "7"
    bad = got["bad"]
    assert bad[0]["live"]["range"] == "30" and bad[0]["practice"]["range"] == "all" and bad[0]["bar"] == "avg"
    assert bad[1] == {"range": "custom", "from": "2026-12-01", "to": "2026-12-05"} and bad[2]["range"] == "30"


def test_journal_view_opens_one_practice_account_for_this_look():
    """What practice trading's "Open in the Journal" calls: every period, that account only, as a chip; the saved choice of
    accounts is not changed, and Clear goes back to it."""
    got = run("""
const saved = { ...SETTINGS, accounts: { live: null, practice: ['Practice'] } };
const p = page({ stored: { jrView: '{"practice":{"range":"7"}}' }, answer: (m, u) => (u.includes('settings') ? saved : report([trade(1, { account: 'Practice: a' })], { settings: saved, accounts: [{ name: 'Practice', trades: 1, on: true }, { name: 'Practice: a', trades: 1, on: true }] })) });
p.run("journalView({ source: 'practice', account: 'Practice: a' })"); await p.settle();
const q = (a) => { const s = new URL(a.url, 'http://x').searchParams; return [s.get('source'), s.get('range'), s.getAll('only')]; };
const first = q(p.reports().at(-1)), chips = p.run('JR.only.map((x) => x.label)');
p.run('jrClear()'); await p.settle();
out({ first, chips, then: q(p.reports().at(-1)), writes: p.asked.filter((a) => a.method !== 'GET').length });""")
    assert got == {"first": ["practice", "all", ["account:Practice: a"]], "chips": ["Practice: a"], "then": ["practice", "all", ["account:Practice"]], "writes": 0}


def test_a_tag_s_chip_takes_the_capitals_the_tag_has_now():
    """The quick list gave "breakout" another capital while its chip was on: the chip follows, so the tag's row lets it go (it
    put a second chip beside it) and its box in the menu is ticked. "No tag" and a tag that is nowhere stay as they are."""
    got = run("""
let name = 'breakout', tags = SETTINGS.tags;
const p = page({ answer: (m, u) => (u.includes('settings') ? { ...SETTINGS, tags } : report([trade(1, { tags: [name] })], { tags: [name], settings: { ...SETTINGS, tags } })) });
p.run("jrPick('tag', 'breakout', 'breakout')"); await p.settle();
p.run("JR.only.push({ id: 'tag:', label: 'No tag' }, { id: 'tag:Gone', label: 'Gone' }, { id: 'side:long', label: 'Long' })");
name = 'Breakout'; tags = [...SETTINGS.tags, { name, color: '#112233' }]; p.run('journalLoad()'); await p.settle();
const chips = p.run('JR.only'), menu = p.run("(jrFilterMenu($('#b'), 'tag'), jrMenu.children.map((r) => [r.children[0].children[1].textContent, r.children[0].children[0].checked]))");
p.run("jrPick('tag', 'Breakout', 'Breakout')"); await p.settle();
out({ chips, menu, left: p.run('JR.only.map((x) => x.id)') });""")
    assert got["chips"] == [{"id": "tag:Breakout", "label": "Breakout"}, {"id": "tag:", "label": "No tag"}, {"id": "tag:Gone", "label": "Gone"}, {"id": "side:long", "label": "Long"}]
    assert got["menu"] == [["Planned", False], ["News", False], ["Breakout", True], ["No tag", True]] and got["left"] == ["tag:", "tag:Gone", "side:long"]


def test_the_account_chosen_before_moves_to_the_server_once():
    got = run("""
const saves = [];
const p = page({ stored: { jrAcct: 'Live-1' }, answer: (m, u, b) => { if (m === 'PUT') { saves.push(b.accounts); return { ...SETTINGS, accounts: { live: ['Live-1'], practice: null } }; } return u.includes('settings') ? { ...SETTINGS, chosen: [] } : report([trade(1, { account: 'Live-1' })], { settings: { ...SETTINGS, accounts: { live: ['Live-1'], practice: null } } }); } });
p.run('journalLoad()'); await p.settle(); p.run('journalLoad()'); await p.settle();
const q = page({ stored: { jrAcct: 'Live-1' }, answer: (m, u, b) => { if (m === 'PUT') saves.push(b.accounts); return u.includes('settings') ? SETTINGS : report([]); } });
q.run('journalLoad()'); await q.settle();
out({ saves, only: new URL(p.reports().at(-1).url, 'http://x').searchParams.getAll('only') });""")
    assert got == {"saves": [{"live": ["Live-1"]}], "only": ["account:Live-1"]}


def test_the_newest_answer_wins():
    """90 days asked, then Today: Today's answer first, then the 90 days' (slower): Today stays."""
    got = run("""
const wait = [];
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : new Promise((r) => wait.push(r))) });
p.run("JR.view.live.range = '90'; journalLoad()"); await p.settle();
p.run("JR.view.live.range = 'today'; journalLoad()"); await p.settle();
wait[1](report([trade(5, { net: 50 })])); await p.settle();
wait[0](report([trade(1), trade(2), trade(5)])); await p.settle();
out({ n: p.run('JR.data.trades.length'), rows: p.$('#jr-list').children.length, stats: p.$('#jr-stats').children[0].textContent });""")
    assert got == {"n": 1, "rows": 1, "stats": "Net P&L+$50.00"}


def test_rows_are_made_again_only_for_trades_that_changed():
    """A fill asks for the whole list again every few seconds: the rows of trades that are as they were stay the same ones, and
    a click on one opens the trade of the newest answer. A tag's new color makes them all again."""
    got = run("""
let list = [trade(1), trade(2)], settings = SETTINGS;
const p = page({ answer: (m, u) => (u.includes('settings') ? settings : u.includes('/bars') ? { step: 1, bars: [] } : report(list, { settings })) });
const rows = async () => { p.run('journalLoad()'); await p.settle(); return [...p.$('#jr-list').children]; };
const a = await rows(); list = [trade(3), trade(1), trade(2, { tags: ['News'] })]; const b = await rows();
b[1].children[3].onclick({ stopPropagation() {} }); await p.settle(); const at = p.$('#jr-t-at').textContent;
settings = { ...SETTINGS, tags: [{ name: 'News', color: '#000000' }] }; const c = await rows();
out([b[1] === a[0], b[2] === a[1], b.length, at, c[1] === b[1]]);""")
    assert got == [True, False, 3, "2 of 3", False]


def test_a_trades_account_in_the_side_list_and_the_whole_name_in_the_full_view():
    """Without its @connection, the whole name on the mouse; with it when two shown would read the same, and in the full view."""
    got = run("""
let list = [trade(1, { account: 'LIVE-1@Broker' }), trade(2)];
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report(list)) }), ac = (s) => [...p.$(s).children].map((r) => r.children[4].children.at(-1)).map((x) => [x.textContent, x.title, x.className]);
p.run('journalLoad()'); await p.settle(); const a = ac('#jr-list');
list = [trade(1, { account: 'LIVE-1@Broker' }), trade(2, { account: 'LIVE-1@Other' }), trade(3)]; p.run('journalLoad()'); await p.settle(); const b = ac('#jr-list').map((x) => x[0]);
list = [trade(1, { account: 'LIVE-1@Broker' })]; p.run('journalLoad()'); await p.settle();
out([a, b, p.run("JR.data.accounts = [{ name: 'LIVE-1@Broker', on: true }]; [jrAcct('LIVE-1@Broker'), jrAcct('@x'), jrAcct('Sim101')]"), p.$('#jr-list').children[0].children[4].children.length]);""")
    assert got == [[["LIVE-1", "LIVE-1@Broker", "ac"], ["Sim101", "Sim101", "ac"]], ["LIVE-1@Broker", "LIVE-1@Other", "Sim101"], ["LIVE-1", "@x", "Sim101"], 3]


def test_a_failed_ask_says_so_and_offers_again():
    """At the top, under the controls, in the tab and the full view; the numbers from before are faint until an answer
    comes: they are not of the period picked there now."""
    got = run("""
let fail = false;
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : fail ? new Error('no answer') : report([trade(1)])) });
const hosts = [p.$('#tab-journal'), p.$('#jr-full')], see = () => hosts.map((h) => { const b = h.querySelector('.jr-fail'); return [b.hidden, h.classList.contains('old'), b.textContent]; });
fail = true; p.run('journalLoad()'); await p.settle(); const first = see();
fail = false; p.run('journalLoad()'); await p.settle(); const good = see();
fail = true; p.run("JR.view.live.range = '7'; jrGo()"); await p.settle(); const then = see(), rows = p.$('#jr-list').children.length;
fail = false; hosts[0].querySelector('.jr-fail').children[1].onclick(); await p.settle();
out({ first, good, then, rows, again: see() });""")
    say = "The journal could not be read: no answer"
    assert got["first"] == [[False, True, say + "Try again"]] * 2
    assert got["then"] == [[False, True, say + "What is below is from before.Try again"]] * 2 and got["rows"] == 1
    assert got["good"] == got["again"] == [[True, False, ""]] * 2


def test_an_ask_the_next_one_replaces_is_dropped():
    """Quick filter clicks: the server makes one report at a time, so the asks before the last one only held it up."""
    got = run("""
const signals = [], p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([])) }), api = p.c.api;
p.c.api = (m, u, b, o) => { if (u.includes('/report')) signals.push(o?.signal); return api(m, u, b); };
p.run('journalLoad()'); await p.settle(); for (const d of ['side:long', 'tod:0900', 'dow:mon']) p.run(`jrPick('${d.split(':')[0]}', '${d.split(':')[1]}', 'x')`);
await p.settle();
out(signals.map((s) => s.aborted));""")
    assert got == [True, True, True, False]


def test_dates_out_of_order_are_said_and_not_asked():
    """From after To, or a year half typed: words under them, the period shown stays, and nothing bad is kept or asked."""
    got = run("""
const stored = {}, p = page({ stored, answer: (m, u) => (u.includes('settings') ? SETTINGS : report([])) }), host = p.$('#tab-journal'), [from, to] = ['.jr-from', '.jr-to'].map((q) => host.querySelector(q));
p.run('journalLoad()'); await p.settle();
p.c.e = { value: 'custom' };
p.run("Object.assign(JR.view.live, { range: 'custom', from: '2026-12-01', to: '2026-12-10' }); jrKeep(); jrGo()"); await p.settle();
const wired = {}; host.querySelectorAll = (q) => (q === '.jr-from, .jr-to' ? [wired] : []); p.run("jrWire($('#tab-journal'))");
const type = async (a, b) => { from.value = a; to.value = b; wired.onchange(); await p.settle(); return [host.querySelector('.jr-dwhy').textContent, host.querySelector('.jr-dates').classList.contains('bad'), from.value, p.run('JR.view.live.from'), p.reports().length]; };
const bad = await type('2026-12-22', '2026-12-10'); p.run('jrKeep()'); p.run('journalLoad()'); await p.settle();
const q = new URL(p.reports().at(-1).url, 'http://x').searchParams, asked = [q.get('from'), q.get('to')];
out({ bad, asked, kept: JSON.parse(stored.jrView).live, half: await type('0002-12-22', '2026-12-10'), one: await type('', '2026-12-10'), ok: await type('2026-12-05', '2026-12-10') });""")
    assert got["bad"] == ["From is after To: change one of them.", True, "2026-12-22", "2026-12-01", 2]
    assert got["asked"] == ["2026-12-01", "2026-12-10"] and got["kept"] == {"range": "custom", "from": "2026-12-01", "to": "2026-12-10"}
    assert got["half"][0] == got["one"][0] == "Pick both dates." and got["half"][3] == "2026-12-01"
    assert got["ok"] == ["", False, "2026-12-05", "2026-12-05", 4]


def test_a_tap_outside_a_menu_only_closes_it():
    """By finger: the click that follows is stopped, once; a mouse's goes on, as on any page."""
    got = run("""
const p = page(), fire = (t, e) => { for (const f of p.lis[t]) f(e); return e; }, stop = () => ({ target: {}, stopPropagation() { this.stopped = true; }, preventDefault() {} });
const go = (type) => { p.c.b = p.$('#b'); p.run("jrMenuOpen(b, 'x', () => [])"); fire('pointerdown', { target: {}, pointerType: type }); return [p.run('jrMenu.hidden'), !!fire('click', stop()).stopped, !!fire('click', stop()).stopped]; };
const touch = go('touch'), mouse = go('mouse');
p.run("jrMenuOpen(b, 'x', () => [])"); fire('pointerdown', { target: {}, pointerType: 'touch' }); fire('pointercancel', {});
out({ touch, mouse, scrolled: !!fire('click', stop()).stopped });""")
    assert got == {"touch": [True, True, False], "mouse": [True, False, False], "scrolled": False}


def test_the_full_view_with_no_trades_says_why_at_the_top():
    got = run("""
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([], { accounts: [{ name: 'A', trades: 0, on: true }], groups: [{ id: 'side', title: 'Side', groups: [group({ id: 'long' })] }, { id: 'tag', title: 'Tag', groups: [group({ id: 'News', label: 'News', n: 2, win_rate: 50, avg: 1 })] }], ...more })) });
let more = {};
p.run("JR.full = true; JR.only = [{ id: 'side:long', label: 'Long' }]; journalLoad()"); await p.settle();
const full = p.$('#jr-full'), see = () => [full.querySelector('.jr-body').classList.contains('none'), p.$('#jr-f-none').textContent, p.run('jrCards.map((c) => c.dataset.card)'), full.querySelector('[data-part="trades"]').hidden, p.$('#jr-f-trades').children.length];
const none = see(); more = { trades: [trade(1)], total: 1 }; p.run('journalLoad()'); await p.settle(); out([none, see()]);""")
    assert got[0] == [True, "No trades match these filters.Clear filters", ["tag"], True, 0]
    assert got[1] == [False, "", ["side", "tag"], False, 1]


@pytest.mark.parametrize("what, data, said, button", [
    ("", "report([])", "No fills yet: they arrive from the NinjaTrader add-on (Connections, NinjaTrader), or from Jigsaw's logs (Connections, Data).", None),
    ("jrSource('practice')", "report([])", "No practice trades yet. Turn on bar replay and trade there.", None),
    ("", "report([], { accounts: [{ name: 'A', trades: 0, on: true }] })", "No trades in this period.", "Show all"),
    ("JR.only = [{ id: 'side:long', label: 'Long' }]", "report([], { accounts: [{ name: 'A', trades: 0, on: true }] })", "No trades match these filters.", "Clear filters")])
def test_an_empty_list_says_why(what, data, said, button):
    got = run(f"""
const p = page({{ answer: (m, u) => (u.includes('settings') ? SETTINGS : {data}) }});
p.run({json.dumps(what)}); p.run('journalLoad()'); await p.settle();
const box = p.$('#jr-list').children[0];
const r = [box.children[0].textContent, box.children[1]?.textContent ?? null];
if (box.children[1]) {{ box.children[1].onclick(); await p.settle(); }}
out([...r, p.reports().at(-1).url.includes('range=all'), p.run('JR.only.length')]);""")
    assert got[:2] == [said, button] and got[3] == 0
    assert got[2] == (button == "Show all" or "practice" in what)


# ---- tags and notes ------------------------------------------------------------------------------------------------------------

SHEET = """
const puts = [], wait = [];
let hold = false, broken = '';
const p = page({ answer: async (m, u, b) => {
  if (u.includes('settings')) return SETTINGS;
  if (u.includes('/bars')) return { step: 1, bars: [] };
  if (m === 'PUT') { puts.push([b.key, b.tags, b.note]); if (hold) await new Promise((r) => wait.push(r)); if (broken) return new Error(broken); return { key: b.key, account: b.account, tags: b.tags, note: b.note, updated: 1 }; }
  return report([trade(1), trade(2), trade(3)]); } });
p.run('journalLoad()'); await p.settle();
const note = p.$('#jr-t-note');
p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle();
"""


def test_tag_taps_go_out_in_order_one_at_a_time():
    """Three taps while the first is on its way: one save out at a time, the newest state last, so the last tap stands."""
    got = run(SHEET + """
hold = true;
p.run("jrTagTap('Planned')"); await p.settle(); p.run("jrTagTap('News')"); p.run("jrTagTap('Planned')"); await p.settle();
const out1 = puts.length, shown = p.run('JR.data.trades[0].tags'), said = p.$('#jr-t-status').textContent;
hold = false; wait.shift()(); await p.settle();
out({ out1, shown, said, puts: puts.map((x) => x[1]), after: p.$('#jr-t-status').textContent, left: p.run('jrSaves.size') });""")
    assert got == {"out1": 1, "shown": ["News"], "said": "Saving…", "puts": [["Planned"], ["News"]], "after": "Saved", "left": 0}


def test_a_note_is_saved_a_second_after_the_last_key_and_on_the_way_out():
    got = run(SHEET + """
note.value = 'wai'; note.oninput(); await p.clock.tick(900); note.value = 'waited'; note.oninput(); await p.clock.tick(900);
const early = puts.length; await p.clock.tick(200); const saved = puts.length;
note.value = 'waited for it'; note.oninput(); await p.run('jrStep(1)'); await p.settle();
const at = p.run('JR.sheet.t.key'), empty = note.value; p.run("jrTagTap('News')"); await p.settle();
await p.run('jrStep(-1)'); await p.settle();
out({ early, saved, at, empty, puts, back: note.value, asks: p.asks.length });""")
    assert (got["early"], got["saved"], got["at"], got["empty"], got["asks"]) == (0, 1, "e2", "", 0)
    assert got["puts"] == [["e1", [], "waited"], ["e1", [], "waited for it"], ["e2", ["News"], ""]] and got["back"] == "waited for it"


def test_a_note_that_is_not_saved_stays_and_is_asked_about():
    """The server can't write: the text stays, the reason and Try again under it, and leaving asks. "Leave" drops it: the
    list shows what the server has."""
    got = run(SHEET + """
broken = 'Not saved: the database cannot be written now';
note.value = 'my text'; note.oninput(); await p.clock.tick(1100);
const said = p.$('#jr-t-status').children.map((x) => (typeof x === 'string' ? x : x.textContent));
p.c.askAnswer = null; const stay = await p.run('jrSheetClose()'); const kept = note.value, asked = p.asks.map((a) => a.title);
broken = ''; p.$('#jr-t-status').children[1].onclick(); await p.settle();
const ok = p.$('#jr-t-status').textContent, first = await p.run('jrSheetClose()');
p.run('jrSheetOpen(JR.data.trades[1])'); await p.settle(); broken = 'gone';
note.value = 'lost'; note.oninput(); await p.clock.tick(1100); p.c.askAnswer = '';
out({ said, stay, kept, asked, ok, first, leave: await p.run('jrSheetClose()'), list: p.run('JR.data.trades[1].note') });""")
    assert got["said"] == ["Not saved: the database cannot be written now ", "Try again"]
    assert (got["stay"], got["kept"], got["asked"]) == (False, "my text", ["The note is not saved. Leave anyway?"])
    assert (got["ok"], got["first"], got["leave"], got["list"]) == ("Saved", True, True, "")


def test_the_arrow_keys_are_the_notes_while_it_has_the_cursor():
    got = run(SHEET + """
const key = (k, tag, o = {}) => { p.c.e = { key: k, target: { matches: (s) => s.split(', ').includes(tag), closest: () => null }, preventDefault() { this.stopped = true; }, ...o }; p.run('jrKeys(e, jrDlg)'); };
key('ArrowRight', 'textarea'); await p.settle(); const typing = p.run('JR.sheet.t.key');
key('ArrowRight', 'div'); await p.settle(); const next = p.run('JR.sheet.t.key');
key('ArrowLeft', 'button'); await p.settle(); const back = p.run('JR.sheet.t.key');
key('ArrowLeft', 'div'); await p.settle();   // the first one: nothing before it
key('ArrowRight', 'div', { ctrlKey: true }); await p.settle();
out([typing, next, back, p.run('JR.sheet.t.key')]);""")
    assert got == ["e1", "e2", "e1", "e1"]


def test_the_arrows_fetch_the_lists_next_part():
    got = run("""
const all = Array.from({ length: 5 }, (_, i) => trade(i + 1));
const p = page({ answer: (m, u) => { if (u.includes('settings')) return SETTINGS; if (u.includes('/bars')) return { step: 1, bars: [] }; const q = new URL(u, 'http://x').searchParams, o = Number(q.get('offset') || 0); return report(all.slice(o, o + 2), { total: 5 }); } });
p.run('journalLoad()'); await p.settle(); p.run('jrSheetOpen(JR.data.trades[1])'); await p.settle();
await p.run('jrStep(1)'); await p.settle();
out([p.run('JR.sheet.t.key'), p.run('JR.data.trades.length'), p.$('#jr-t-at').textContent]);""")
    assert got == ["e3", 4, "3 of 5"]


def test_new_data_never_touches_the_note_being_typed():
    got = run("""
let server = trade(1, { note: 'as it was' });
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : u.includes('/bars') ? { step: 1, bars: [] } : report([server])) });
p.run('journalLoad()'); await p.settle(); p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle();
const note = p.$('#jr-t-note'); server = trade(1, { note: 'from the phone', tags: ['News'] });
p.run('journalLoad()'); await p.settle(); const heard = note.value;
note.value = 'typing'; server = trade(1, { note: 'from the phone again' }); p.run('journalLoad()'); await p.settle();
out([heard, note.value]);""")
    assert got == ["from the phone", "typing"]


SLOW = """
let list = [trade(1), trade(2), trade(3)], held = null, total = 3, holdPut = null;
const puts = [], p = page({ answer: async (m, u, b) => {
  if (u.includes('settings')) return SETTINGS;
  if (u.includes('/bars')) return { step: 1, bars: [] };
  if (m === 'PUT') { puts.push(b.tags); if (holdPut) await holdPut; list = list.map((t) => (t.key === b.key ? { ...t, tags: b.tags, note: b.note } : t)); return { key: b.key, tags: b.tags, note: b.note }; }
  const o = Number(new URL(u, 'http://x').searchParams.get('offset') || 0), was = JSON.parse(JSON.stringify(report(list.slice(o, o + 3), { total })));   // read now, sent when let go
  if (held) await held.p; return was; } });
const hold = () => { let go; const p = new Promise((r) => { go = r; }); return { p, go }; };
const tags = (i) => p.run(`JR.data.trades[${i}].tags`), sheet = () => p.run('JR.sheet.t.tags');
p.run('journalLoad()'); await p.settle(); p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle();
"""


def test_an_answer_read_before_a_save_takes_no_tag_off():
    """A fill asks for the list (half a second on a year), a tag is tapped meanwhile: the answer was read before it. The tag
    was gone from the sheet, and the next tap took it off the server too. An ask made after the save is believed again."""
    got = run(SLOW + """
held = hold(); p.run('journalLoad()'); await p.settle();
p.run("jrTagTap('Planned')"); await p.settle(); held.go(); held = null; await p.settle();
const kept = [sheet(), tags(0), p.$('#jr-t-tags').children.map((b) => b.className)];
p.run("jrTagTap('News')"); await p.settle();
list = list.map((t) => ({ ...t, tags: ['A+'] })); p.run('journalLoad()'); await p.settle();   // from the phone, after it
out({ kept, puts, then: [sheet(), tags(0)], left: p.run('[jrSaves.size, jrSaved.size]') });""")
    assert got["kept"] == [["Planned"], ["Planned"], ["jr-tagbtn on", "jr-tagbtn", ""]]
    assert got["puts"] == [["Planned"], ["Planned", "News"]] and got["then"] == [["A+"], ["A+"]] and got["left"] == [0, 0]


def test_an_answer_while_a_save_is_on_its_way():
    """...or read before a save that ends after it: the trade shown is the one saved, whichever answer it is from, also when
    the sheet has gone on to the next one, and in the list's next part."""
    got = run(SLOW + """
const put = hold(); holdPut = put.p; p.run("jrTagTap('Planned')"); await p.settle();
await p.run('jrStep(1)'); await p.settle();
p.run('journalLoad()'); await p.settle(); const during = tags(0);
holdPut = null; put.go(); await p.settle(); const after = tags(0);
p.run("jrTagTap('News')"); await p.settle();
const note = p.$('#jr-t-note'); list = [...list, trade(4)]; total = 4; p.run('journalLoad()'); await p.settle();
held = hold(); const more = p.run('jrMore()'); await p.settle();
p.c.four = trade(4); p.run("jrSave(four, ['Late'], '')"); await p.settle(); held.go(); held = null; await more; await p.settle();
out({ during, after, two: tags(1), four: tags(3), puts });""")
    assert got["during"] == got["after"] == ["Planned"] and got["two"] == ["News"] and got["four"] == ["Late"]


def test_new_data_leaves_the_tag_buttons_and_the_word_being_typed():
    """Every five seconds with an algorithm trading: the buttons were made anew under the finger and the cursor went out of
    the other-tag field. What was typed there and not entered does not go on to the next trade."""
    got = run(SLOW + """
const box = p.$('#jr-t-tags'), was = [...box.children], other = was.at(-1); other.value = 'half a w'; other.focus();
p.run('journalLoad()'); await p.settle(); const same = box.children.every((b, i) => b === was[i]) && box.children.length === was.length && !!was.length;
list = [{ ...list[0], tags: ['News', 'mine'] }, ...list.slice(1)]; p.run('journalLoad()'); await p.settle();
const now = box.children.map((b) => [b.dataset.tag ?? b.value, b.className]);
await p.run('jrStep(1)'); await p.settle(); out({ same, now, typed: other.value });""")
    assert got["same"] and got["now"] == [["Planned", "jr-tagbtn"], ["News", "jr-tagbtn on"], ["mine", "jr-tagbtn on"], ["half a w", ""]] and got["typed"] == ""


def test_a_trade_tagged_out_of_its_filter_keeps_its_place():
    """Filter No tag, tag the trade, a fill asks again: it is not in the list any more, and › goes to the one now in its
    place, ‹ to the one before it, also with new trades on top."""
    got = run(SLOW + """
const at = () => [p.$('#jr-t-at').textContent, p.$('#jr-t-prev').disabled, p.$('#jr-t-next').disabled], key = () => p.run('JR.sheet.t.key');
await p.run('jrStep(1)'); await p.settle(); const before = [key(), ...at()];
list = [trade(9), list[0], list[2]]; p.run('journalLoad()'); await p.settle(); const gone = [key(), ...at()];
p.run('journalLoad()'); await p.settle(); const still = at();
await p.run('jrStep(1)'); await p.settle(); const next = [key(), ...at()];
await p.run('jrStep(-1)'); await p.settle(); const back = key();
list = [trade(9), list[2]]; total = 2; p.run('journalLoad()'); await p.settle(); await p.run('jrStep(-1)'); await p.settle(); const prev = key();
list = []; total = 0; p.run('journalLoad()'); await p.settle();
out({ before, gone, still, next, back, prev, none: at() });""")
    assert got["before"] == ["e2", "2 of 3", False, False] and got["gone"] == ["e2", "3 in the list", False, False] and got["still"] == got["gone"][1:]
    assert got["next"] == ["e3", "3 of 3", False, True] and (got["back"], got["prev"]) == ("e1", "e9") and got["none"] == ["0 in the list", True, True]


def test_a_picture_is_kept_only_when_its_bars_are_all_there():
    """It runs to 15 minutes after the exit: looked at a minute after it, it was kept cut off for the whole day. And an open
    trade's, on the screen when its exit comes, is asked for again."""
    got = run("""
let t = trade(1); const asked = [], p = page({ answer: (m, u) => { if (u.includes('settings')) return SETTINGS; if (u.includes('/bars')) { asked.push(1); return { step: 1, bars: [] }; } return report([t]); } });
const look = async (o) => { t = trade(1, o); p.run('journalLoad()'); await p.settle(); p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle(); await p.run('jrSheetClose()'); const a = asked.length; p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle(); return asked.length - a; };
const now = p.clock.now, fresh = await look({ pic: [now - 3_600_000, now + 14 * 60_000] }), old = await look({ pic: [now - 7_200_000, now - 3_600_000] });
await p.run('jrSheetClose()');
t = trade(1, { open: true, exit: null, exit_ts: null, net: null, points: null, pic: [now - 3_600_000, now] }); p.run('journalLoad()'); await p.settle(); p.run('jrSheetOpen(JR.data.trades[0])'); await p.settle();
const a = asked.length; p.run('journalLoad()'); await p.settle(); const same = asked.length - a;
t = trade(1, { pic: [now - 3_600_000, now + 16 * 60_000] }); p.run('journalLoad()'); await p.settle();
out({ fresh, old, same, exit: asked.length - a });""")
    assert got == {"fresh": 1, "old": 0, "same": 0, "exit": 1}


def test_a_drawn_trade_out_of_view_is_gone_to_not_taken_off():
    """Another timeframe shows the newest bars: clicking the trade's row again went nowhere and took it off. It is taken off
    while its entry is in view; and a drawn trade in view stays in view through a change of the bars."""
    got = run("""
const p = page({ answer: () => report([]) }); p.c.t = trade(10); p.c.S.bars = [{ t: 1 }]; let gone = 0; p.c.journalShow = () => { gone += 1; };
const draw = () => { p.run('journalDraw(t)'); return [!!p.run('JR.mark'), gone]; };
const first = draw(); p.c.shows = { from: 100, to: 250 }; p.run('journalStay()'); const lost = p.c.S.goTo ?? null, again = draw();
p.c.shows = { from: -40, to: 60 }; p.run('journalStay()'); const stay = p.c.S.goTo; out({ first, lost, again, stay: [stay.sym, stay.ms === p.c.t.entry_ts], off: draw() });""")
    assert got == {"first": [True, 1], "lost": None, "again": [True, 2], "stay": ["ES", True], "off": [False, 2]}


def test_a_double_click_on_a_row_is_one():
    got = run("""
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([trade(1)])) }); p.c.S.bars = [{ t: 1 }];
p.run('journalLoad()'); await p.settle(); const row = p.$('#jr-list').children[0];
row.onclick({ detail: 1 }); row.onclick({ detail: 2 }); const twice = !!p.run('JR.mark'); row.onclick({ detail: 1 }); out([twice, !!p.run('JR.mark')]);""")
    assert got == [True, False]


def test_the_drawn_trade_and_the_replays_clock():
    """A trade at or after the replay's clock is not drawn, and nothing moves; its exit alone is held back by the drawing."""
    got = run("""
const p = page({ answer: () => report([]) });
p.c.t = trade(10, { lv: { state: 'after', name: 'S1', price: 6900, touched: 123, date: '2026-12-18' } });
p.c.S.replay = { at: p.c.t.entry_ts }; p.run('journalDraw(t)'); const late = [p.toasts.at(-1), p.run('JR.mark'), p.c.shown ?? null];
p.c.S.replay = { at: p.c.t.entry_ts + 1 }; p.run('journalDraw(t)'); const drawn = p.run('JR.mark'), row = p.run('jrMarkEl.firstChild.textContent');
p.c.S.replay = null; p.run('jrMarkRow()'); const whole = p.run('jrMarkEl.firstChild.textContent'); p.c.S.bars = [{ t: 1 }]; p.run('journalDraw(t)');
out({ late, drawn, row, whole, off: p.run('JR.mark'), shown: !!p.c.shown });""")
    assert got["late"] == ["That trade is later than the replay's clock.", None, None]
    assert got["drawn"]["level"] == {"name": "S1", "price": 6900, "from_ts": 123, "date": "2026-12-18"} and got["shown"] and got["off"] is None
    assert got["row"] == "Trade: long 1 · Dec 18 09:10" and got["whole"] == "Trade: long 1 · Dec 18 09:10 · +$95.92"


# ---- CSV ------------------------------------------------------------------------------------------------------------------------

def test_the_csv_has_every_trade_of_the_filters():
    """Every trade, not only those listed: asked in parts until they are all there; the columns in their order, times in CT
    and UTC, no level for one that has none, its reason; the file's name from the period."""
    got = run("""
const lv = { state: 'after', why: '', name: 'S1', price: 6900.25, dist: 2.5, pct: 3.125, touched: Date.UTC(2026, 11, 18, 15, 35), act: 'fade', from: 'above', on: [['low', 0], ['VAL', 0.5]] };
const all = [trade(1, { lv, tags: ['Planned', 'A+'], note: '=1+1' }), trade(2, { open: true, net: null, exit: null, exit_ts: null, points: null, gross: null, held: null, date: null, mae: null, mfe: null }), trade(3, { net: null, gross: null, exit: null, points: null, unseen_exit: true, lv: { state: 'none', why: 'early' } })];
const p = page({ answer: (m, u) => { if (u.includes('settings')) return SETTINGS; const o = Number(new URL(u, 'http://x').searchParams.get('offset') || 0); return report(all.slice(o, o + 2), { total: 3 }); } });
p.run('journalLoad()'); await p.settle(); await p.run('jrCsv()');
const [name, header, rows] = p.saved[0];
out({ name, n: header.length, w: rows.map((r) => r.length), rows: rows.map((r) => Object.fromEntries(header.map((h, i) => [h, r[i]]))), toast: p.toasts.at(-1) });""")
    assert got["name"] == "journal_2026-11-24_2026-12-23.csv" and got["n"] == 35 and got["w"] == [35] * 3 and got["toast"] == "Saved 3 trades"
    a, b, c = got["rows"]
    assert (a["Entry time CT"], a["Entry time UTC"], a["Status"], a["Net"], a["Held seconds"]) == ("2026-12-18 09:01:00", "2026-12-18 15:01:00", "closed", 95.92, 300)
    assert (a["Level match"], a["Level"], a["Level price"], a["Distance points"], a["Touched CT"], a["Fade or with"], a["Prior-day levels"], a["Tags"], a["Note"]) == (
        "after the reaction", "S1", 6900.25, 2.5, "2026-12-18 09:35:00", "fade", "low; VAL", "Planned; A+", "=1+1")
    assert (b["Status"], b["Exit"], b["Net"], b["Level match"], b["Why unknown"], b["Practiced CT"]) == ("open", "", "", "unknown", "no levels kept that day", "")
    assert (c["Status"], c["Why unknown"], c["Source"]) == ("exit unseen", "that day's levels were not out yet", "live")
