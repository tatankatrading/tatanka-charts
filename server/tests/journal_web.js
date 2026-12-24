// web/journal.js in node, for test_journal_web.py and the older tests of the Journal tab: the whole file, run top to bottom
// in a page of stand-ins (elements that take whatever the code builds, a clock run by hand, a server the test answers for).
// page(o) gives { run(js): a value from inside the page, asked: every request, clock, stored, els, toasts, ... }.
'use strict';
const vm = require('vm'), fs = require('fs'), path = require('path');
const WEB = path.join(__dirname, '..', '..', 'web');

function makeEl(tag = 'div', on = []) {
  const cls = new Set(on), memo = {}, attrs = {};
  let text = '';
  const say = (k) => (typeof k === 'string' ? k : k == null ? '' : k.textContent);
  const e = { tagName: tag.toUpperCase(), children: [], dataset: {}, style: { setProperty(k, v) { this[k] = v; } }, hidden: false, value: '', checked: false, disabled: false, title: '', lis: {},
    clientWidth: 0, clientHeight: 0, offsetHeight: 10, scrollTop: 0,
    get className() { return [...cls].join(' '); }, set className(v) { cls.clear(); String(v).split(' ').filter(Boolean).forEach((c) => cls.add(c)); },
    classList: { contains: (c) => cls.has(c), add: (...c) => c.forEach((x) => cls.add(x)), remove: (...c) => c.forEach((x) => cls.delete(x)), toggle: (c, f = !cls.has(c)) => { if (f) cls.add(c); else cls.delete(c); return f; } },
    get textContent() { return e.children.length ? e.children.map(say).join('') : text; }, set textContent(v) { e.children = []; text = String(v); },
    get firstChild() { return e.children[0] ?? null; }, get lastChild() { return e.children.at(-1) ?? null; },
    append(...k) { for (const x of k) { e.children.push(x); if (x && typeof x === 'object') x.parent = e; } }, replaceChildren(...k) { text = ''; e.children = []; e.append(...k); }, prepend(...k) { const had = e.children; e.children = []; e.append(...k); e.children.push(...had); },
    replaceWith() {}, remove() { const l = e.parent?.children, i = l ? l.indexOf(e) : -1; if (i >= 0) l.splice(i, 1); }, insertAdjacentHTML() {}, focus() { e.focused = true; e.doc.activeElement = e; }, scrollIntoView() {}, closest: () => null, contains: () => false,
    matches: (sel) => sel.split(',').some((s) => s.trim() === tag), getBoundingClientRect: () => ({ left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }),
    setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: (k) => attrs[k] ?? null, addEventListener: (t, f) => { (e.lis[t] ||= []).push(f); }, setPointerCapture() {},
    querySelector: (sel) => (memo[sel] ||= withDoc(makeEl())), querySelectorAll: () => [], getContext: () => null, click() { e.onclick?.({}); } };
  const withDoc = (x) => Object.assign(x, { doc: e.doc });
  return e;
}

const APP = fs.readFileSync(path.join(WEB, 'app.js'), 'utf8').split('\n');
function page({ stored = {}, answer = (m, u) => (u.includes('settings') ? SETTINGS : report()), phone = false, open = true, now = Date.UTC(2026, 11, 23, 16, 30), extra = {} } = {}) {
  const els = {}, asked = [], toasts = [], saved = [], asks = [], lis = {};
  const doc = { activeElement: null, hidden: false };
  const el = (tag, on) => Object.assign(makeEl(tag, on), { doc });
  const $ = (s) => (els[s] ||= Object.assign(el('div', s === '#tab-journal' && open ? ['on'] : []), { sel: s, id: s.slice(1) }));
  // a clock run by hand: tick(ms) goes on, running what falls due on the way
  const clock = { now, q: new Map(), n: 0, set(f, ms = 0) { clock.n += 1; clock.q.set(clock.n, { at: clock.now + (ms || 0), f }); return clock.n; }, clear(i) { clock.q.delete(i); },
    async tick(ms) {
      const end = clock.now + ms;
      for (;;) {
        const due = [...clock.q].filter(([, x]) => x.at <= end).sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0];
        if (!due) break;
        clock.now = Math.max(clock.now, due[1].at);
        clock.q.delete(due[0]);
        due[1].f();
        await settle();
      }
      clock.now = end;
      await settle();
    } };
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)); };
  class Clock extends Date { constructor(...a) { super(...(a.length ? a : [clock.now])); } static now() { return clock.now; } }
  const fmt = (o) => new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', hourCycle: 'h23', ...o });
  const money = (v) => `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const c = { console, Math, Number, Object, Array, JSON, Promise, Map, Set, Intl, URLSearchParams, Date: Clock, setTimeout: clock.set, clearTimeout: clock.clear, requestAnimationFrame: (f) => clock.set(f, 16),
    $, document: { createElement: (t) => el(t), body: el('body'), querySelector: () => ({ click: () => { $('#tab-journal').classList.add('on'); c.journalLoad?.(); } }), querySelectorAll: () => [], addEventListener: (t, f) => { (lis[t] ||= []).push(f); }, get activeElement() { return doc.activeElement; }, get hidden() { return doc.hidden; } },
    S: { symbol: 'ES', bars: [], replay: null, st: {}, cs: {}, instruments: {} }, local: { get: (k, d) => stored[k] ?? d, set: (k, v) => { stored[k] = v; } },
    api: async (method, url, body) => { asked.push({ method, url, body: body && JSON.parse(JSON.stringify(body)), at: clock.now }); const a = await answer(method, url, body); if (a instanceof Error) throw a; return JSON.parse(JSON.stringify(a)); },
    ask: async (o) => { asks.push(o); return c.askAnswer; }, askAnswer: null, toast: (m) => toasts.push(m), fail: (e) => toasts.push(e.message), money, css: () => '', C: {}, NT: {}, zs: () => 'CT',
    ax: { day: fmt({ month: 'short', day: 'numeric' }), hm: fmt({ hour: '2-digit', minute: '2-digit' }), clock: fmt({ hour: '2-digit', minute: '2-digit', second: '2-digit' }) },
    phoneLayout: () => phone, innerWidth: phone ? 390 : 1400, innerHeight: 800, devicePixelRatio: 1, setSide() {}, showMenu() {}, TK_CELL: null, TK_MULTI: false, workspaces: null, drawings: { state: { tool: 'select' } },
    candles: { attachPrimitive() {}, priceToCoordinate: () => 0 }, chart: { timeScale: () => ({ getVisibleLogicalRange: () => c.shows }) }, shows: { from: -5, to: 5 }, placeAmtDash() {}, AbortController, barIndexTo: () => 0, tradeBar: () => 0, logicalX: () => 0, matchMedia: () => ({ matches: false }), CSS: { escape: String },
    ResizeObserver: class { observe() {} }, Option: class { constructor(t, v) { this.textContent = t; this.value = v; } }, Csv: { save: (...a) => saved.push(a) }, journalShow: (t) => { c.shown = t; }, ...extra };
  c.window = c;
  c.globalThis = c;
  vm.createContext(c);
  vm.runInContext("const journalOpen = () => $('#tab-journal').classList.contains('on') && !$('main').classList.contains('side-off');", c);
  for (const name of ['fillSyms', 'tradeChart']) vm.runInContext(APP.find((x) => x.startsWith(`const ${name} = `)), c);   // which symbols' fills a chart shows
  if (!extra.bare) vm.runInContext(fs.readFileSync(path.join(WEB, 'journal.js'), 'utf8'), c);
  c.S.instruments = { ES: { decimals: 2 }, NQ: { decimals: 2 }, MES: { decimals: 2 } };   // (none before: the page is told hello later, so nothing is asked yet)
  return { c, run: (js) => vm.runInContext(js, c), $, els, asked, toasts, saved, asks, stored, clock, settle, doc, lis,
    reports: () => asked.filter((a) => a.url.startsWith('/api/journal/report')) };
}

const group = (o = {}) => ({ id: 'x', label: 'x', n: 0, entries: 0, wins: 0, losses: 0, scratch: 0, win_rate: null, net: 0, avg: null, lo: null, hi: null, why: 'few', few: true, on: false, ...o });
const SETTINGS = { accounts: { live: null, practice: null }, at: 3, react: 10, within: 15, near: 2, tags: [{ name: 'Planned', color: '#26a69a' }, { name: 'News', color: '#42a5f5' }], chosen: ['live'] };
const trade = (n, o = {}) => ({ account: 'Sim101', key: `e${n}`, ids: [`e${n}`], symbol: 'ES', contract: 'ES 03-27', side: 'long', qty: 1, traded: 1, entry_ts: Date.UTC(2026, 11, 18, 15, n), exit_ts: Date.UTC(2026, 11, 18, 15, n + 5), entry: 6900, exit: 6902,
  first_price: 6900, points: 2, gross: 100, net: 95.92, commission: 4.08, open: false, unseen_exit: false, from_position: false, fills: 2, mae: 1, mfe: 3, held: 300000, date: '2026-12-18', day: '2026-12-18', tags: [], note: '', pic: [0, 60000],
  lv: { state: 'none', why: 'none' }, ...o });
// An answer of the report: these trades, everything else empty
function report(trades = [], o = {}) {
  const g = { yes: group(), touch: group(), after: group(), no: group(), none: group() };
  return { source: 'live', from: '2026-11-24', to: '2026-12-23', start: 0, end: 9e15, unit: 'trade', summary: { trades: trades.length, entries: trades.length, open: 0, unseen: 0, wins: 0, losses: 0, scratch: 0, win_rate: null, net: trades.reduce((a, t) => a + (t.net || 0), 0),
    commission: 0, avg: null, lo: null, hi: null, why: 'few', few: true, of_loss: null, avg_win: null, avg_loss: null, profit_factor: null, largest_win: null, largest_loss: null,
    drawdown: { max: 0, from: null, to: null, back: null, now: 0, by_day: 0 }, run: { n: 0, net: 0, from: null } }, curve: [], day_curve: [], days: [], levels: { ...g, reasons: {}, diff: { a: 0, b: 0, why: 'few' }, act_diff: { a: 0, b: 0, why: 'few' } },
    accounts: [...new Set(trades.map((t) => t.account))].map((name) => ({ name, trades: trades.filter((t) => t.account === name).length, net: 0, on: true, seen: name.endsWith(' (seen)') })), symbols: ['ES'], tags: [], trades, total: trades.length, orphans: [],
    settings: SETTINGS, adr: { ES: 80 }, ...o };
}
module.exports = { page, report, trade, group, SETTINGS, makeEl, WEB };
