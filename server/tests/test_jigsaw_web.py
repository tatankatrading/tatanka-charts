"""The page's part of Jigsaw's trades, in node: a micro's fills on its full-size contract's chart, the trade shown there, the
Journal's filter for the chart's symbol, its line and its foot (the card itself: test_jigsaw_page.py)."""
import json
from pathlib import Path

import pytest
from test_hunt_web_chart import needs_node, run_app
from test_journal_web import run
from test_redesign_journal_positions import DRAW_JS

JIGSAW = Path(__file__).resolve().parents[2] / "web" / "jigsaw.js"

SYMS_JS = """
const S = { symbol: 'ES', instruments: { ES: {}, NQ: {}, MNQ: {} }, ind: { share: { lines: { MES: 'ES', MNQ: 'NQ' } } } }, stored = {}, local = { get: (k, d) => stored[k] ?? d };
/*APP*/
const at = (symbol, tick = '1') => { S.symbol = symbol; stored.fillMicros = tick; return [fillSyms().join(), tradeChart('MES'), tradeChart('MNQ'), tradeChart('ES'), tradeChart('CL')]; };
const out = { es: at('ES'), nq: at('NQ'), off: at('NQ', '0'), mnq: at('MNQ') };
S.ind = {}; out.none = at('ES');
console.log(JSON.stringify(out));
"""


@needs_node
def test_which_symbols_fills_a_chart_shows_and_where_a_trade_is_shown():
    """MES is not charted here: always on ES. MNQ is: on NQ only while that is open with the micros on."""
    assert run_app(["fillSyms", "tradeChart"], SYMS_JS) == {
        "es": ["ES,MES", "ES", "MNQ", "ES", "CL"], "nq": ["NQ,MNQ", "ES", "NQ", "ES", "CL"], "off": ["NQ", "ES", "MNQ", "ES", "CL"],
        "mnq": ["MNQ", "ES", "MNQ", "ES", "CL"], "none": ["ES", "MES", "MNQ", "ES", "CL"]}


FETCH_JS = """
const T = 1_700_000_000_000, H = 3_600_000, asks = [], said = [], timers = [];
const setTimeout = (f) => { timers.push(f); return timers.length; }, clearTimeout = () => {};
const S = { symbol: 'ES', st: { fills: true }, bars: [{ t: T }], fills: [], fillTrades: [], fillsFor: '', ind: { share: { lines: { MES: 'ES' } } } }, stored = {};
const TK_MULTI = false, local = { get: (k, d) => stored[k] ?? d }, fillPrim = { update() {} };
local.set = (k, v) => { stored[k] = v; };
const menu = { replaceChildren(...o) { this.options = o.map((x) => x.value); }, value: '' }, $ = () => menu, Option = function (text, value) { this.value = value; };
const journalOpen = () => false, jigsawFills = (off) => said.push(off.map((f) => f.contract));
let accounts = ['A'];
const FILLS = { ES: [[1, 6900], [2, 6901]], MES: [[1.5, 6900.5], [3, 6902], [0.5, 6850, true]] };
const TRADES = { ES: [[1, 2]], MES: [[0.5, 0.6, true], [1.5, 3]] };
const api = async (method, url) => {
  const u = new URL(url, 'http://x'), q = u.searchParams, s = q.get('symbol'), from = Number(q.get('start'));
  asks.push(`${u.pathname.slice(5)} ${s} ${q.get('on')} ${(from - T) / H} ${q.get('flat')}${q.get('account') ? ` ${q.get('account')}` : ''}`);
  const off = (x) => (x ? { off: true } : {});
  return u.pathname.endsWith('fills') ? { accounts, fills: FILLS[s].map(([h, price, o]) => ({ symbol: s, contract: `${s} 03-27`, ts: T + h * H, price, ...off(o) })).filter((f) => f.ts >= from) }
    : { open_since: s === 'MES' ? T + 4 * H : null, trades: TRADES[s].map(([a, b, o]) => ({ symbol: s, entry_ts: T + a * H, exit_ts: T + b * H, ...off(o) })).filter((t) => t.exit_ts >= from) };
};
/*APP*/
const go = async () => { timers.splice(0).forEach((f) => f()); for (let i = 0; i < 9; i++) await null; await new Promise((r) => setImmediate(r)); return asks.splice(0); };
(async () => {
  const out = {};
  fillsSchedule(0); out.all = await go();
  out.fills = S.fills.map((f) => f.symbol); out.trades = S.fillTrades.map((t) => [t.symbol, (t.entry_ts - T) / H]); out.open = (S.fillsOpen - T) / H; out.said = said.at(-1);
  onFill({ fill: { symbol: 'MES', account: 'A', ts: T + 5 * H } }); out.part = await go();   // from where all of both were flat
  onFill({ fill: { symbol: 'NQ', account: 'A', ts: T + 5 * H } }); out.nq = await go();
  stored.fillMicros = '0'; fillsSchedule(0); out.off = await go(); out.left = S.fills.map((f) => f.symbol);
  onFill({ fill: { symbol: 'MES', account: 'A', ts: T + 5 * H } }); out.mes = await go();
  // the one account shown is A; then it is no longer there (switched off, or it has NinjaTrader's name now)
  stored.fillAcct = 'A'; fillsSchedule(0); out.one = [await go(), menu.value];
  accounts = ['B']; fillsSchedule(0); out.gone = [await go(), menu.value, menu.options, stored.fillAcct]; out.gone.push(await go(), await go());
  // Jigsaw's exit is drawn, and NinjaTrader reports it 0.4 s later: asked again from the trade's entry; 6 s later: another fill
  Object.assign(S, { fills: [{ exec_id: 'n1', ts: T }, { exec_id: 'jig:1', ts: T + H }], fillTrades: [{ entry_ts: T, exit_ts: T + H }], fillsOpen: null });
  out.from = [fillsFrom(T + H + 400), fillsFrom(T + H + 6000)].map((t) => t - T);
  S.fills[1].exec_id = 'n2'; out.from.push(fillsFrom(T + H + 400) - T);
  console.log(JSON.stringify(out));
})();
"""


@needs_node
def test_the_fills_of_a_full_size_chart_and_its_micro():
    out = run_app(["fillAcct", "fillSyms", "fillAccounts", "fillTimer", "fillsSchedule", "fillsFrom", "fillsFetch", "jrTimer", "onFill"], FETCH_JS)
    assert out["all"] == ["fills ES null 0 null", "journal ES null 0 null", "fills MES ES 0 null", "journal MES ES 0 null"]
    assert out["fills"] == ["ES", "ES", "MES", "MES", "MES"] and out["said"] == ["MES 03-27"]
    assert out["trades"] == [["MES", .5], ["ES", 1], ["MES", 1.5]] and out["open"] == 4   # by entry: fillsFrom walks them newest first
    assert out["part"] == ["fills ES null 4 null", "journal ES null 4 true", "fills MES ES 4 null", "journal MES ES 4 true"]
    assert out["nq"] == [] and out["mes"] == []
    assert out["one"] == [["fills ES null 0 null A", "journal ES null 0 null A"], "A"]
    assert out["gone"] == [["fills ES null 0 null A", "journal ES null 0 null A"], "", ["", "B"], "", ["fills ES null 0 null", "journal ES null 0 null"], []]
    assert out["from"] == [0, 3_606_000, 3_600_400]
    assert out["off"] == ["fills ES null 0 null", "journal ES null 0 null"] and out["left"] == ["ES", "ES"]


@needs_node
def test_a_micros_trade_says_its_symbol_once_and_another_month_is_not_drawn():
    """At its result, or while it is open at its first fill. What would be written over another is beside it."""
    fills = [{"symbol": "ES", "ts": 60_000, "price": 5000, "qty": 1, "side": 1}, {"symbol": "MES", "ts": 120_000, "price": 5001, "qty": 5, "side": -1},
             {"symbol": "MES", "ts": 180_000, "price": 4950, "qty": 2, "side": 1, "off": True}, {"ts": 240_000, "price": 5000, "qty": 3, "side": 1},
             {"symbol": "MES", "ts": 660_000, "price": 5001, "qty": 5, "side": 1}, {"symbol": "MES", "ts": 1_200_000, "price": 5000, "qty": 2, "side": 1},
             {"symbol": "MES", "ts": 1_201_000, "price": 5000, "qty": 3, "side": 1}, {"symbol": "MES", "ts": 1_202_000, "price": 5000.5, "qty": 4, "side": 1}]
    trades = [{"symbol": "MES", "entry_ts": 60_000, "exit_ts": 600_000, "entry": 4950, "exit": 4951, "net": 5, "off": True},
              {"symbol": "MES", "entry_ts": 120_000, "exit_ts": 660_000, "entry": 5001, "exit": 5001, "net": -1.5},
              {"symbol": "ES", "entry_ts": 60_000, "exit_ts": 660_000, "entry": 5000, "exit": 5001, "net": 45.52}]
    js = DRAW_JS.replace("TRADES", json.dumps(trades)).replace("fills: []", f"symbol: 'ES', fillsOpen: 1200000, fills: {json.dumps(fills)}").replace("(ts, l) => l,", "(ts, l) => l * 40,")
    out = run_app(["money", "tradeBar", "drawFills"], js)
    text = [c[1:] for c in out if c[0] == "fillText"]
    assert [t[0] for t in text] == ["+1", "−5", "+3", "+5", "+2 MES", "+3", "+4", "−$1.50 MES", "+$45.52"]
    last, tags = text[4:7], text[-2:]
    assert tags[1][2] - tags[0][2] == 19 and [t[2] for t in last] == [500, 500, 499.95]   # one under the other; side by side at their price
    assert last[1][1] < last[0][1] - 6 * 6 and last[2][1] < last[1][1] - 2 * 6   # (right edges: 6 px a letter here)
    many = [{"symbol": "ES", "ts": 60_000 + i, "price": 5000, "qty": 1, "side": 1} for i in range(80)]
    out = run_app(["money", "tradeBar", "drawFills"], js.replace(json.dumps(fills), json.dumps(many)))
    assert not [c for c in out if c[0] == "fillText" and c[1] == "+1"]   # no room: the arrows only


def test_the_journals_filter_for_the_charts_symbol_takes_its_micros():
    got = run("""
const p = page({ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([trade(1), trade(2, { symbol: 'MES' })], { symbols: ['ES', 'MES', 'NQ'] })) });
p.c.S.ind = { share: { lines: { MES: 'ES', MNQ: 'NQ' } } }; p.$('#jr-sym').checked = true;
const only = () => new URL(p.reports().at(-1).url, 'http://x').searchParams.getAll('only');
p.run('journalLoad()'); await p.settle(); const both = only();
p.stored.fillMicros = '0'; p.run('journalLoad()'); await p.settle(); const one = only(); out({ both, one });""")
    assert got == {"both": ["symbol:ES", "symbol:MES"], "one": ["symbol:ES"]}


def test_a_micros_trade_is_drawn_on_the_full_size_chart_open():
    got = run("""
const p = page({ answer: () => report([]) }); p.c.S.bars = [{ t: 1 }]; p.c.S.ind = { share: { lines: { MES: 'ES' } } };
p.c.t = trade(10, { symbol: 'MES' }); p.run('journalDraw(t)'); const es = [!!p.run('jrMarkOn()'), p.c.shown.symbol];
p.c.S.symbol = 'NQ'; const nq = !!p.run('jrMarkOn()'); p.c.S.symbol = 'MES'; const mes = !!p.run('jrMarkOn()');
delete p.c.S.instruments.MES; p.c.S.symbol = 'ES'; p.stored.fillMicros = '0'; const none = [!!p.run('jrMayDraw(t)'), !!p.run('jrMarkOn()'), p.toasts.length];
out({ es, nq, mes, none });""")
    assert got == {"es": [True, "MES"], "nq": False, "mes": True, "none": [True, True, 0]}


@pytest.mark.parametrize("j, said", [
    ("null", []),
    ("{ line: null, last: Date.UTC(2026, 11, 23, 15, 41) }", [None, "and Jigsaw's log (last line 09:41); both read-only."]),
    ("{ line: null, last: Date.UTC(2026, 11, 22, 15, 41) }", [None, "and Jigsaw's log (last line Dec 22 09:41); both read-only."]),
    ("{ line: { kind: 'unread', text: \"since {t}: x\", ts: Date.UTC(2026, 11, 23, 15, 41), button: 'Open' }, last: null }", ["since 09:41: x", "Open", False]),
    ("{ line: { kind: 'choose', text: '<img onerror=1>', ts: null, button: 'Choose' }, last: null }", ["<img onerror=1>", "Choose", True]),
])
def test_the_journals_line_and_foot(j, said):
    """What is written in the tab and the full view: the line right after the accounts', the last line's time in the foot."""
    got = run(f"""
const src = require('fs').readFileSync({json.dumps(str(JIGSAW))}, 'utf8'), jig = src.slice(0, src.indexOf('// ---- the card')) + src.slice(src.indexOf('// ---- the Journal'), src.indexOf('// ---- Your fills'));
const p = page({{ answer: (m, u) => (u.includes('settings') ? SETTINGS : report([], {{ jigsaw: {j} }})) }}), placed = [];
p.c.TZ_CHOICES = []; p.c.jigsawOpen = () => {{}};
p.c.cnEl = (tag, props = {{}}, ...kids) => {{ const e = Object.assign(p.c.document.createElement(tag), props); e.append(...kids); return e; }};
p.run('journalLoad()'); await p.settle(); p.run(jig);
p.c.tab = {{ querySelector: (s) => (s === '.jg-line' ? placed[0] ?? null : s === '.jr-line' ? {{ after: (e) => placed.push(e) }} : p.c.note) }};
p.c.note = {{ textContent: 'From your NinjaTrader fills, sent by the add-on (read-only). A trade runs flat to flat.' }};
p.run('jigsawJournal(tab, JR.data.jigsaw)');
const e = placed[0]; out([e ? [e.firstChild.textContent, e.lastChild.textContent, e.classList.contains('calm')] : null, p.c.note.textContent]);""")
    line, foot = got
    if not said:
        assert line is None and foot == "From your NinjaTrader fills, sent by the add-on (read-only). A trade runs flat to flat."
    elif said[0] is None:
        assert line is None and foot == f"From your NinjaTrader fills, sent by the add-on, {said[1]} A trade runs flat to flat."
    else:
        assert line == said
