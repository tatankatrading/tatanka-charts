// web/practice.js in node, for test_practice_web.py: the page around it stubbed (a small DOM that makes any '#id' asked for,
// a chart whose prices are 1 px a tick, a server the test answers for), the replay's own functions as app.js has them
// and practice.js itself put in by the test at the lines APP and PRACTICE. The test's body runs at the line TEST and logs one
// JSON line.
'use strict';
const ids = new Map(), listeners = [];
class El {
  constructor(tag = 'div') { Object.assign(this, { tagName: tag.toUpperCase(), children: [], parentNode: null, dataset: {}, style: { setProperty(k, v) { this[k] = v; } }, attrs: {}, on: {}, id_: '', className: '', text_: '', title: '', value: '', defaultValue: '', checked: false, disabled: false, hidden: false }); }
  get id() { return this.id_; } set id(v) { this.id_ = v; if (v) ids.set(v, this); }
  get classList() {
    const e = this, all = () => new Set(e.className.split(/\s+/).filter(Boolean));
    const put = (s) => { e.className = [...s].join(' '); };
    return { contains: (c) => all().has(c), add: (c) => { const s = all(); s.add(c); put(s); }, remove: (c) => { const s = all(); s.delete(c); put(s); },
      toggle: (c, on) => { const s = all(); if (on ?? !s.has(c)) s.add(c); else s.delete(c); put(s); } };
  }
  get textContent() { return this.children.length ? this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join('') : this.text_; }
  set textContent(v) { this.children = []; this.text_ = String(v); }
  get isConnected() { let e = this; while (e.parentNode) e = e.parentNode; return e === document.body; }
  put_(kids, i) { for (const k of kids) if (k instanceof El) { k.remove(); k.parentNode = this; } this.children.splice(i, 0, ...kids.map((k) => (k instanceof El ? k : String(k)))); }
  append(...kids) { if (this.text_) { this.children.push(this.text_); this.text_ = ''; } this.put_(kids, this.children.length); }
  prepend(...kids) { this.put_(kids, 0); }
  after(...kids) { const p = this.parentNode || document.body; if (!this.parentNode) p.append(this); for (const k of kids) k.remove?.(); p.put_(kids, p.children.indexOf(this) + 1); }
  replaceChildren(...kids) { this.children = []; this.text_ = ''; this.append(...kids); }
  remove() { if (this.parentNode) { this.parentNode.children = this.parentNode.children.filter((c) => c !== this); this.parentNode = null; } }
  get previousElementSibling() { const c = this.parentNode?.children || [], i = c.indexOf(this); return i > 0 ? c[i - 1] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(t, fn) { (this.on[t] ||= []).push(fn); }
  focus() { document.activeElement = this; this.onfocus?.(); } blur() { if (document.activeElement === this) document.activeElement = document.body; } select() {} click() { if (!this.disabled) this.onclick?.({ target: this }); }
  closest(sel) { for (let e = this; e; e = e.parentNode) if (sel.split(',').some((s) => { s = s.trim(); return s[0] === '#' ? e.id === s.slice(1) : s[0] === '.' ? e.classList.contains(s.slice(1)) : s[0] === '[' ? s.slice(1, -1) in e.attrs : e.tagName === s.toUpperCase(); })) return e; return null; }
  querySelector() { return null; }
  getBoundingClientRect() { return { left: 0, top: 0, right: 1000, bottom: 600, width: 1000, height: 600 }; }
}
const find = (e, f, out = []) => { for (const c of e.children) if (c instanceof El) { if (f(c)) out.push(c); find(c, f, out); } return out; };
const document = { activeElement: null, body: new El('body'), createElement: (t) => new El(t),
  querySelector: (sel) => (sel.startsWith('.modal') ? find(document.body, (e) => (e.classList.contains('modal') || e.id === 'ctx') && !e.hidden)[0] || null : $(sel)) };
document.activeElement = document.body;
const $ = (sel) => { const id = sel.replace(/^#/, ''); if (!ids.has(id)) { const e = new El(); e.id = id; document.body.append(e); } return ids.get(id); };
for (const id of ['#ctx', '#amt-dash', '#amt-warn']) $(id).hidden = true;
$('#rp-pick').hidden = true;
const addEventListener = (t, fn, cap) => { listeners.push([t, fn, cap]); };
// An event through the window's own listeners; what is left of it (stopped, prevented)
const fire = (type, props) => {
  const e = { target: document.body, defaultPrevented: false, stopped: false, button: 0, isPrimary: true, pointerId: 1, pointerType: 'mouse', preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...props };
  for (const [t, fn] of listeners) if (t === type) fn(e);
  return e;
};
const pick = (o, ...k) => Object.fromEntries(k.map((x) => [x, o?.[x]]));

// ---- the page's own
const TK_MULTI = false, TK_CELL = null;
class ResizeObserver { observe() {} }
const innerHeight = 800;
const media = () => ({ matches: false, on: [], addEventListener(t, f) { this.on.push(f); } }), mq = media(), lowMq = media();   // a narrow window, a low one
const matchMedia = (q) => (q.includes('height') ? lowMq : mq);
const store = {}, local = { get: (k, d) => store[k] ?? d, set: (k, v) => { store[k] = v; } };
const T0 = Date.UTC(2026, 11, 10, 14, 30), MIN = 60000;   // Dec 10 2026, 08:30 CT
const ES = { symbol: 'ES', tick_size: 0.25, decimals: 2, point_value: 50, rth: ['08:30', '15:00'] }, NQ = { ...ES, symbol: 'NQ', point_value: 20 };
const S = { symbol: 'ES', spec: '1m', rth: false, ext: null, kind: 'time', instruments: { ES, NQ }, bars: [], st: { fills: true }, fills: [], fillTrades: [], replay: null, replayPick: false, loadedKey: 'ES 1m false' };
const viewKey = () => `${S.symbol} ${S.spec} ${S.rth}`;
const inst = () => S.instruments[S.symbol];
const px = (p) => Number(p).toFixed(2), fmtSym = (s, p) => px(p), num = (v) => parseFloat(v), snap = (p) => Math.round(p * 4) / 4;
const money = (v) => `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const z = { timeZone: 'America/Chicago' };
const ax = { hm: new Intl.DateTimeFormat('en-US', { ...z, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }), day: new Intl.DateTimeFormat('en-US', { ...z, month: 'short', day: 'numeric' }), input: { toInput: () => '' } };
const ctWall = (t) => t - 6 * 3600e3;
const css = (v) => v, C = { up: 'UP', down: 'DOWN' };
const calSpec = (s = S.spec) => /^\d+[DWM]$/.test(s), daysSpec = (s) => /^\d+D$/.test(s) && parseInt(s, 10) > 1, isTime = () => S.kind === 'time';
const specSeconds = (s) => parseInt(s, 10) * ({ m: 60, h: 3600, D: 86400 }[s.slice(-1)] || 0);
const barIndexTo = (bars, ms) => { let i = bars.length - 1; while (i >= 0 && bars[i].t > ms) i--; return i; };
const tradeBar = (t) => { const i = barIndexTo(S.bars, t); return i < 0 ? null : i; };
let view = { from: 0, to: 10 }, viewSubs = [];
const chart = { timeScale: () => ({ getVisibleLogicalRange: () => view, subscribeVisibleLogicalRangeChange: (f) => viewSubs.push(f), options: () => ({ barSpacing: 10 }) }) };
const prims = [];
const candles = { attachPrimitive: (p) => { prims.push(p); p.attached({ requestUpdate() {} }); }, priceToCoordinate: (p) => (6920 - p) * 4 + 100, coordinateToPrice: (y) => 6920 - (y - 100) / 4 };
const axisStack = { views: (o, l) => l, drop() {} };
const drawings = { state: { tool: 'select', creating: null, measure: null } };
const logicalX = (ts, l) => l * 10 + 50, ppTop = () => 0, legendBoxes = [], orAvoid = () => legendBoxes, ppSize = () => ({ width: 900, height: 600 }), PS = () => ({ width: () => 60 });
const toasts = [], toast = (m) => toasts.push(m), fail = (e) => toast(e.message);
let menuShown = null;
const showMenu = (x, y, items) => { menuShown = items; }, closeCtx = () => { $('#ctx').hidden = true; }, openCtx = (x, y, p) => { menuShown = { price: p }; };
let typed = null;
const ask = async () => typed;
const setSymbol = (s) => { S.symbol = s; };
let locked = 0;
const alLock = (on) => { locked += on ? 1 : -1; };
const fillPrim = { update() {} }, journalShown = [], journalShow = (t) => { journalShown.push(t); };
const REPLAY_OFF = {}, studiesChanged = () => {}, drawLevels = () => {}, replayClearStudies = () => {}, replayStudies = () => {};
let replayJumps = 0, replaySpeed = 1000;
const applyBars = (m) => { S.bars.push(...m.bars); }, applyHistory = (m) => { S.bars = [...m.bars]; S.loadedKey = viewKey(); }, replayMore = () => { asked.push('more'); };
const subscribe = () => { if (S.replay) replayLoad(); }, loadNote = () => {}, clearLoad = () => {};

// ---- the server: what was asked, and the test's answers
const asked = [];
const cfg = (more = {}) => ({ sessions: [{ id: 1, name: 'Practice', account: 'Practice', trades: 0, net: 0, seen_trades: 0 }], session: 1, random: null, limit: 'through', at_close: 'ask', open: [], ...more,
  sym: { commission: 2.87, commission_from: 'start', slip: 1, stop_slip: 1, qty: 1, stop: 20, target: 40, stop_on: true, target_on: false, unit: 'pts', ...more.sym } });
const err = (status, text) => Object.assign(new Error(text), { status });
// What it answers: a test puts its own functions here. act: an action's; bars: the stored minutes from 08:30
const srv = { cfg: () => cfg(), seen: () => ({ now: 0, until: null }), days: () => ({ levels: 3, any: 7, why: null }), act: () => { throw err(404, 'Not Found'); }, run: () => { throw err(404, 'Not Found'); }, bars: 60 };
const api = async (method, path, body) => {
  asked.push({ method, path, body: body && JSON.parse(JSON.stringify(body)) });
  const at = Number(/[?&]at=(\d+)/.exec(path)?.[1]);
  if (path.startsWith('/api/replay') && srv.replay) return srv.replay();
  if (path.startsWith('/api/replay')) return { kind: 'time', spec: S.spec, bars: bars(srv.bars), next_at: null, end_at: T0 + srv.bars * MIN };
  if (path === '/api/practice/act') return srv.act(body);
  if (path === '/api/practice/seen' && method === 'POST') return { ok: true };
  if (path.startsWith('/api/practice/seen?')) return srv.seen(at);
  if (path.startsWith('/api/practice/days?')) return srv.days();
  if (path.startsWith('/api/practice/runs/')) return srv.run(path);
  if (path.startsWith('/api/practice?')) return srv.cfg();
  if (method === 'PUT' && path === '/api/practice/settings') return { ok: true, sym: { ...srv.cfg().sym, ...body.set } };
  throw err(404, 'Not Found');
};
const fetch = async (path, o) => { asked.push({ method: o.method, path, body: JSON.parse(o.body), keepalive: o.keepalive }); return { ok: true }; };
const bookOf = (more = {}) => ({ qty: 0, avg: null, stop: null, target: null, last: 6903, open_pts: null, open_usd: null, seen: 0, tick: 0.25, pv: 50, orders: [], ...more });
const runOf = (clock, more = {}, b = {}) => ({ id: 1, session: 1, account: 'Practice', symbol: 'ES', started: T0, clock, opens: null, close_at: null, flat_at: null, ended: null, seen: { now: 0, until: null }, books: { ES: bookOf(b) }, nfills: 0, net: 0, ntrades: 0, seen_net: 0, nseen: 0, ...more });
const LONG = { qty: 2, avg: 6900.25, stop: 6896.25, target: null, last: 6903, open_pts: 2.75, open_usd: 275 };
const acts = () => asked.filter((x) => x.path === '/api/practice/act').map((x) => x.body);
const tick = (ms = 0) => new Promise((r) => { setTimeout(r, ms); });
const calm = async () => { for (let i = 0; i < 25; i++) await tick(); };

/*APP*/

/*PRACTICE*/

// Bar replay started at bar `idx`'s open (08:30 + idx minutes) and loaded, the practice bar on unless `on` is false
const bars = (n) => Array.from({ length: n }, (_, i) => ({ t: T0 + i * MIN, o: 6900, h: 6904, l: 6898, c: 6903, v: 1, seq: i }));
async function replay(idx = 10, on = true) {
  store.ptOn = on ? '1' : '0';
  if (typeof Practice !== 'undefined') Practice.state.on = on;
  replayStart(T0 + idx * MIN);
  await calm();
}
// The server's run with a position (LONG) or what `b` says, moved to each action's clock
const holds = (b = LONG, more = {}) => { srv.act = (a) => ({ run: runOf(a.at, more, b), fills: [], trades: [], said: [] }); };
const step = async () => { replayStep(); await calm(); };
// What the labels' primitive paints: every fillText as [text, x, y], and the boxes it can be taken by
const canvas = () => {
  const texts = [], c = new Proxy({ texts, measureText: (t) => ({ width: t.length * 6 }), fillText: (t, x, y) => { texts.push([t, x, y]); } },
    { get: (o, k) => (k in o ? o[k] : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
  return c;
};
const paint = (width = 900) => {
  const context = canvas();
  for (const p of prims) p.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: (f) => f({ context, mediaSize: { width, height: 600 } }) });
  return { texts: context.texts, boxes: typeof Practice === 'undefined' ? [] : Practice.boxes() };
};
const bar = () => $('#pt-bar').textContent, button = (text) => find(document.body, (e) => e.tagName === 'BUTTON' && !e.hidden && e.textContent.startsWith(text)).at(-1);
const question = () => { const d = find(document.body, (e) => e.id === 'pt-ask')[0]; return d ? { title: find(d, (e) => e.id === 'pt-ask-t')[0].textContent, text: find(d, (e) => e.tagName === 'P')[0].textContent, buttons: find(d, (e) => e.tagName === 'BUTTON').map((b) => b.textContent) } : null; };
const answerIt = async (text) => { await tick(420); button(text).click(); await calm(); };   // (its first 400 ms take no click)
(async () => {
/*TEST*/
})().catch((e) => { console.error(e.stack); process.exit(1); });
