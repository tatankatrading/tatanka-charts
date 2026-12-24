// web/feedlight.js in node, for test_feedlight_web.py. FeedRules (the page's table and its words) is asked as it is; page()
// runs the whole file in a page of stand-ins: a fake socket, a clock and a one-second timer turned by hand.
'use strict';
const vm = require('vm'), fs = require('fs'), path = require('path');
const FILE = path.join(__dirname, '..', '..', 'web', 'feedlight.js'), R = require(FILE), src = fs.readFileSync(FILE, 'utf8');

const T = Date.parse('2026-12-22T15:41:45Z');   // Tue Dec 22, 09:41:45 CT
const fmt = (o) => new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', hourCycle: 'h23', hour: '2-digit', minute: '2-digit', ...o });
const at = { clock: (ms) => `${fmt({ second: '2-digit' }).format(ms)} CT`, hm: (ms) => `${fmt({}).format(ms)} CT`, day: (ms) => `${fmt({ weekday: 'short' }).format(ms)} CT` };
// a future's state, its last trade `ago` seconds old
const s = (code, ago = 1, limit = 15, opens = null) => [code, 'ninjatrader', T - ago * 1000, limit, opens];
const look = (x) => R.look({ now: T, heard: 500, since: T - 500, sym: 'ES', feed: 'NinjaTrader', at, ...x });
const row = (x) => { const r = look(x); return [r.dot, r.text, r.strip, r.old]; };
const list = (o) => {
  const r = R.list({ names: { ninjatrader: 'NinjaTrader' }, s: Object.fromEntries(Object.entries(o).map(([k, v]) => [k, s(...v)])) }, T, at);
  return [r.sum, r.down, r.rows.map((x) => [x.dot, x.sym, x.words, x.side].join('|'))];
};

function page({ cell = null, parent = null } = {}) {
  let now = 1797954105000, tick = null;
  const on = {}, log = [], ids = {}, P = { tags: [], got: [] };
  class D extends Date { static now() { return now; } }
  const el = () => {
    const kids = [], cls = new Set(), e = { className: '', textContent: '', title: '', hidden: false, open: false, children: kids, style: { setProperty() {} }, dataset: {}, offsetTop: 0, offsetHeight: 0,
      classList: { toggle(c, f) { if (f) cls.add(c); else cls.delete(c); }, contains: (c) => cls.has(c) }, append(...k) { kids.push(...k); }, replaceChildren(...k) { kids.length = 0; kids.push(...k); }, before(b) { e.before.box = b; }, setAttribute() {},
      addEventListener() {}, querySelector: () => el(), querySelectorAll: () => [], getBoundingClientRect: () => ({ left: 900, right: 0, top: 0, bottom: 0, width: 0 }) };
    Object.defineProperties(e, { firstChild: { get: () => kids[0] }, lastChild: { get: () => kids.at(-1) } });
    return e;
  };
  const $ = (q) => (ids[q] ||= el());
  $('#cn-dlg').hidden = true;
  $('#wl-detail').querySelector = () => null;
  const sock = (readyState = 1) => ({ readyState, close() { this.readyState = 2; log.push('close'); }, onclose() { log.push('onclose'); c.feedLight.link(false); } });
  const S = { ws: sock(), symbol: 'ES', quotes: {}, instruments: {}, retry: 5 };
  const doc = { visibilityState: 'visible', body: el(), createElement: el, addEventListener: (k, f) => { on[k] = f; }, querySelectorAll: () => [] };
  const c = { Date: D, Object, Math, Set, Array, Number, JSON, console, document: doc, $, S, TK_CELL: cell, TK_MULTI: false, loginShown: false, ppTop: () => 0, ppSize: () => ({ height: 600, width: 1500 }),
    chart: { priceScale: () => ({ width: () => 64 }), timeScale: () => ({ width: () => 1500 }) }, priceLineLayout() { P.tags.push(S.tagOld || 'as it is'); }, countdown: { update() {} },
    ax: { short: 'CT', clock: { format: String }, hm: { format: String }, wkHm: { format: String }, md: { format: String } }, send: (m) => { log.push(m.op); P.asked = m.n; }, connect: () => log.push('connect'),
    setInterval: (f) => { tick = f; }, module: undefined, queueMicrotask: (f) => f(), onMessage: (m) => { P.got.push(m); c.feedLight.message(m); }, toast: (t) => log.push(`toast ${t}`), cnOpen() {}, api: () => Promise.reject(new Error('none')), symQuote: () => ({ src: 'coinbase', rt: 'live', ts: now }), wlIsFormula: () => false, wlKey: (k) => k, WL_SRC: { coinbase: 'Coinbase' }, extSeries: () => false };
  c.window = { addEventListener: (k, f) => { on[k] = f; }, parent };
  vm.createContext(c);
  vm.runInContext(src.replace('window.feedLight =', 'globalThis.feedLight = window.feedLight ='), c);
  const names = { ninjatrader: 'NinjaTrader' };
  Object.assign(P, { c, S, log, on, doc, sock, ids, light: c.feedLight, F: c.feedLight.state, now: () => now,
    dot: () => c.feedLight.now().dot, text: () => c.feedLight.now().text,
    sec(n = 1, f) { for (let i = 0; i < n; i++) { now += 1000; f?.(i); tick(); } },
    jump(ms) { now += ms; },
    open() { c.feedLight.link(true); c.feedLight.message({ type: 'hello' }); },
    socket() { S.ws = sock(); P.open(); },
    // the server's message: ES's code, its last trade a minute old (now, when ok); step: the server's clock less this one's
    say(code = 'ok', { step = 0, n, more = {}, ...o } = {}) { const t = now + step; c.feedLight.message({ type: 'feed', now: t, s: { ES: [code, 'ninjatrader', code === 'ok' ? t : t - 60000, 15, null], ...more }, bad: [], names, strip: true, n, ...o }); },
    other: () => c.feedLight.message({ type: 'bars' }),
    // a long message as the server sends it: its pieces, for the test to hand over one by one
    pieces: (m, n) => { const t = JSON.stringify(m), k = Math.ceil(t.length / n); return Array.from({ length: n }, (_, i) => () => c.onMessage({ type: 'piece', i, of: n, s: t.slice(i * k, (i + 1) * k) })); },
    every3: (f) => (i) => { if (i % 3 === 2) f(); },
    sleep(sec) { doc.visibilityState = 'hidden'; P.sec(sec); doc.visibilityState = 'visible'; on.visibilitychange(); },
    x: () => c.feedLight.hid.add(c.feedLight.now().why), hid: () => [...c.feedLight.hid].join(), shown: () => !ids['#chart-wrap'].children[0].hidden });
  log.length = 0;
  return P;
}
module.exports = { R, T, at, s, look, row, list, page };
