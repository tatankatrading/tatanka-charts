// The Create alert dialog and the Alerts tab in node, for test_flow_alerts_web.py: a small DOM filled from web/index.html's own
// markup (elements, selects with their options, classes, events that bubble with their capture pass), and what web/app.js's
// alert code and web/flowalerts.js use around it. rig({ html, app, flow, state }) runs app.js's parts and flowalerts.js as one
// page would load them (flow: its text, null when it did not load) and gives back that page's window.
'use strict';
const vm = require('vm');

const VOID = new Set(['INPUT', 'IMG', 'BR', 'HR', 'META', 'LINK']);
class El {
  constructor(tag) {
    Object.assign(this, { tagName: tag.toUpperCase(), children: [], parentNode: null, dataset: {}, attrs: {}, style: {}, own: '', on: {}, _v: undefined, checked: false, disabled: false, hidden: false, title: '', type: '', placeholder: '' });
  }
  // text is a child of its own ('#TEXT'), so order holds
  get textContent() { return this.tagName === '#TEXT' ? this.own : this.children.map((k) => k.textContent).join(''); }
  set textContent(t) { if (this.tagName === '#TEXT') { this.own = String(t); return; } this.replaceChildren(...(t === '' ? [] : [String(t)])); }
  set innerHTML(t) { this.replaceChildren(); parse(t, this); }
  get id() { return this.attrs.id || ''; } set id(v) { this.attrs.id = String(v); }
  get className() { return this.attrs.class || ''; } set className(v) { this.attrs.class = String(v); }
  get classList() {
    const e = this, list = () => e.className.split(/\s+/).filter(Boolean);
    return { contains: (c) => list().includes(c), add(c) { if (!list().includes(c)) e.className = [...list(), c].join(' '); }, remove(c) { e.className = list().filter((x) => x !== c).join(' '); },
      toggle(c, on = !list().includes(c)) { if (on) this.add(c); else this.remove(c); return on; } };
  }
  get options() { return this.querySelectorAll('option'); }
  get value() {
    if (this.tagName === 'SELECT') { const o = this.options; return (o.find((x) => x.picked) || o[0])?.value ?? ''; }
    if (this.tagName === 'OPTION') return this.attrs.value ?? this.textContent;
    return this._v ?? this.attrs.value ?? '';
  }
  set value(v) {
    if (this.tagName === 'SELECT') { this.options.forEach((o) => { o.picked = false; }); const o = this.options.find((x) => x.value === String(v)); if (o) o.picked = true; else this.none = true; return; }
    if (this.tagName === 'OPTION') { this.attrs.value = String(v); return; }
    this._v = String(v ?? '');
  }
  get firstChild() { return this.children[0] || null; }
  get validity() { return { badInput: false }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith('data-')) this.dataset[k.slice(5)] = String(v); if (k === 'hidden') this.hidden = true; if (k === 'type' || k === 'title') this[k] = String(v); if (k === 'checked') this.checked = true; }
  getAttribute(k) { return k === 'label' && this.label !== undefined ? this.label : this.attrs[k] ?? null; }
  put(kids, at) { for (const k of kids) { const n = typeof k === 'string' ? Object.assign(new El('#text'), { own: k }) : k; n.remove(); n.parentNode = this; this.children.splice(at++, 0, n); } }
  append(...kids) { for (const k of kids) this.put([k], this.children.length); }
  before(...kids) { for (const k of kids) this.parentNode.put([k], this.parentNode.children.indexOf(this)); }
  after(...kids) { let a = this; for (const k of kids) { this.parentNode.put([k], this.parentNode.children.indexOf(a) + 1); a = this.parentNode.children[this.parentNode.children.indexOf(a) + 1]; } }
  insertBefore(n, ref) { if (ref) ref.before(n); else this.append(n); }
  replaceChildren(...kids) { for (const k of this.children) k.parentNode = null; this.children = []; this.append(...kids); }
  remove() { const p = this.parentNode; if (p) { p.children.splice(p.children.indexOf(this), 1); this.parentNode = null; } }
  is(sel) {   // a simple selector, taken apart once
    let t = El.sels.get(sel);
    if (!t) {
      const m = /^([a-z0-9*]*)((?:[#.][\w-]+|\[[^\]]+\]|:not\([^)]*\))*)$/i.exec(sel);
      if (!m) throw new Error(`flow_dom.js: selector ${sel}`);
      t = { tag: m[1] === '*' ? '' : m[1].toUpperCase(), parts: (m[2].match(/[#.][\w-]+|\[[^\]]+\]|:not\([^)]*\)/g) || []).map((p) => (p[0] === '#' ? (e) => e.attrs.id === p.slice(1)
        : p[0] === '.' ? (e) => e.classList.contains(p.slice(1)) : p[0] === ':' ? (e) => !e.is(p.slice(5, -1)) : El.attr(p))) };
      El.sels.set(sel, t);
    }
    return this.tagName !== '#TEXT' && (!t.tag || this.tagName === t.tag) && t.parts.every((f) => f(this));
  }
  static sels = new Map();
  static attr(p) {
    const [, k, op, v] = /^\[([\w-]+)(?:(\^?=)["']?([^"']*)["']?)?\]$/.exec(p);
    return (e) => {
      const have = k === 'type' ? e.type || null : k === 'value' ? e.value : k.startsWith('data-') ? e.dataset[k.slice(5)] ?? null : e.getAttribute(k);
      return have != null && (!op || (op === '=' ? have === v : have.startsWith(v)));
    };
  }
  matches(sel) {
    return sel.split(',').some((one) => {
      const parts = one.trim().split(/\s+/), at = (x, i) => { if (!x.is(parts[i])) return false; if (!i) return true; for (let p = x.parentNode; p; p = p.parentNode) if (at(p, i - 1)) return true; return false; };
      return at(this, parts.length - 1);
    });
  }
  closest(sel) { for (let p = this; p; p = p.parentNode) if (p.matches(sel)) return p; return null; }
  querySelectorAll(sel) { const out = [], walk = (e) => { for (const k of e.children) { if (k.tagName !== '#TEXT' && k.matches(sel)) out.push(k); walk(k); } }; walk(this); return out; }
  querySelector(sel) {   // the first; an id alone, asked for most, by a plain walk
    if (!/^#[\w-]+$/.test(sel)) return this.querySelectorAll(sel)[0] || null;
    const id = sel.slice(1), find = (e) => { for (const k of e.children) { if (k.attrs.id === id) return k; const x = k.children.length ? find(k) : null; if (x) return x; } return null; };
    return find(this);
  }
  addEventListener(t, fn, cap = false) { (this.on[t] ||= []).push([fn, !!cap]); }
  fire(type) {   // as the browser's: the capture pass down, the element's own, then up
    const path = [], e = { target: this, type, preventDefault() {}, stopPropagation() {} };
    for (let p = this; p; p = p.parentNode) path.push(p);
    for (const p of [...path].reverse()) for (const [fn, cap] of p.on[type] || []) if (cap) fn(e);
    for (const p of path) { p[`on${type}`]?.({ ...e, currentTarget: p }); for (const [fn, cap] of p.on[type] || []) if (!cap) fn(e); }
    return e;
  }
  focus() { El.focused = this.id; }
  select() {}
  getBoundingClientRect() { return this.box || { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
  get offsetHeight() { return this.box?.height || 0; }
  get offsetWidth() { return this.box?.width || 0; }
}
function parse(html, into) {
  let at = into;
  for (const m of html.matchAll(/<!--[\s\S]*?-->|<(\/?)([a-z][a-z0-9]*)((?:\s+[^\s=>/]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/gi)) {
    if (m[4]) { if (m[4].trim()) at.append(m[4]); continue; }
    if (!m[2]) continue;
    if (m[1]) { for (let p = at; p && p !== into.parentNode; p = p.parentNode) if (p.tagName === m[2].toUpperCase()) { at = p.parentNode || into; break; } continue; }
    const e = new El(m[2]);
    for (const a of m[3].matchAll(/([^\s=>/]+)(?:="([^"]*)")?/g)) e.setAttribute(a[1], a[2] ?? '');
    at.append(e);
    if (!VOID.has(e.tagName)) at = e;
  }
  return into;
}

function rig({ html, app, flow, state = {}, globals = {}, more = '' }) {
  const body = new El('body'), doc = { body, hidden: false, on: {}, createElement: (t) => new El(t), querySelector: (s) => body.querySelector(s), querySelectorAll: (s) => body.querySelectorAll(s),
    addEventListener(t, fn) { (doc.on[t] ||= []).push(fn); }, fire(t) { for (const fn of doc.on[t] || []) fn({}); } };
  parse(html, body);
  const ls = new Map(), errors = [], w = {
    document: doc, console: { log: console.log, warn() {}, error: (...a) => errors.push(a.map((x) => x?.message ?? String(x)).join(' ')) }, errors, toasts: [], calls: [], ticks: [], subs: {}, El,
    setInterval: (fn, ms) => { w.ticks.push([fn, ms]); return 1; }, clearTimeout() {}, setTimeout: () => 0, heard: {}, addEventListener(t, fn) { (w.heard[t] ||= []).push(fn); }, location: { origin: 'here' }, matchMedia: () => ({ matches: w.hover }), hover: true,
    Option: function (text, value) { const o = new El('option'); o.textContent = text; if (value !== undefined) o.value = value; return o; },
    $: (s) => doc.querySelector(s), toast: (m) => w.toasts.push(m), local: { get: (k, d) => (ls.has(k) ? ls.get(k) : d), set: (k, v) => ls.set(k, v) },
    api: async (method, path, sent) => { w.calls.push({ method, path, body: sent }); const a = w.answer?.(method, path, sent); if (a instanceof Error) throw a; return a; },
    S: { symbol: 'ES', spec: '5m', rth: false, ext: null, bars: [], instruments: {}, alerts: [], events: [], levels: {}, favs: [], fpSet: { rows: 'auto', ratio: 300, minDiff: 10, empty: false, stack: 3, extend: 'through' }, st: { fp: 'off' }, cs: { bg: '#222222' }, replay: null, holidays: [], ...state },
    prim: null, asked: 0,
    drawings: { state: { tool: 'select' }, timeToLogical: (t) => { const i = w.S.bars.findLastIndex((b) => b.t <= t); return i < 0 ? null : i + 0.5; } }, pp: () => 0, C: { up: '#00b4ff', down: '#ff5252' }, NUM_FONT: 'sans-serif', TK_MULTI: false, TK_CELL: null,
    ...globals,
  };
  w.candles = { attachPrimitive(p) { w.prim = p; p.attached({ requestUpdate() { w.asked += 1; } }); }, priceToCoordinate: (p) => 1000 - p };
  w.chart = { timeScale: () => ({ options: () => ({ barSpacing: w.sp ?? 10 }), logicalToCoordinate: (i) => 100 + (w.sp ?? 10) * i, getVisibleLogicalRange: () => w.view ?? { from: 0, to: w.S.bars.length } }), subscribeCrosshairMove: (f) => { w.subs.move = f; }, subscribeClick: (f) => { w.subs.click = f; }, priceScale: () => ({ width: () => 0 }) };
  w.window = w.globalThis = w;
  vm.createContext(w);
  if (flow !== null) { try { vm.runInContext(flow, w, { filename: 'flowalerts.js' }); } catch (e) { errors.push(`load: ${e.message}`); } }
  vm.runInContext(`${app}\n${more}`, w, { filename: 'app.js' });
  // a const of a script is not on its window: read by name
  w.get = (name) => vm.runInContext(name, w);
  w.pick = (id, v) => { const e = w.$(id); e.value = v; e.fire('change'); };
  w.type = (id, v) => { const e = w.$(id); e.value = v; e.fire('input'); };
  w.press = (id, v) => { const s = w.$(id), b = v === undefined ? s : s.querySelectorAll('button').find((x) => x.dataset.v === v); const e = { target: b, currentTarget: s, preventDefault() {}, stopPropagation() {} }; return (v === undefined ? b : s).onclick(e); };
  w.wait = async () => { for (let k = 0; k < 20; k++) await new Promise((r) => setImmediate(r)); };
  return w;
}
module.exports = { rig, parse, El };
