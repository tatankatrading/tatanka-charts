"""The newer drawing tools on the page (web/drawtools.js beside drawings.js), in node: where a range volume profile ends
for each place it is let go, on the app's own sessions and holidays (app.js, studies.js); its place on 5m, 1h and D; the
press on it; what it asks the server and when; pitchforks, strokes, paths, rays; undo, clone, paste and templates of each
new type."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_hunt_web_chart import app_part

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

PARTS = ["calSpec", "isTime", "inst", "exch", "inputClock", "specSeconds", "dayCloseCt", "dayHalts", "barCloseMs", "barSession"]

# One chart: the page's own files and the parts of app.js that say when a bar and its session end, in a context of its own
# whose clock is NOW. chart(o) is {bars, spec, rth, kind, symbol, replay, now}. The bars are laid over a 1000 px wide pane
# (x(l): bar l's middle), price p at y = 1000 - p / p0, or lo to hi over its 1000 px of height. The server is `asked` (each request) and answer(q).
HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const text = (f) => fs.readFileSync(WEB + '/' + f, 'utf8').replace("'use strict';", '');
const SRC = `const TZ_EXCHANGE = 'America/Chicago';
const S = globalThis.S_ = { symbol: 'ES', spec: '5m', rth: false, ext: null, replay: null, bars: [], kind: 'time', holidays: HOLIDAYS,
  instruments: { ES: { symbol: 'ES', tick_size: 0.25, decimals: 2, rth: ['08:30', '15:00'] }, NQ: { symbol: 'NQ', tick_size: 0.25, decimals: 2, rth: ['08:30', '15:00'] },
    GC: { symbol: 'GC', tick_size: 0.1, decimals: 1, rth: ['07:20', '12:30'], calendar: 'metals' } } };
` + ['press.js', 'ta.js', 'studies.js', 'drawings.js', 'drawtools.js'].map(text).join(';\n') + `
${APP}
const { toInput: msToCtInput, toMs: ctInputToMs } = inputClock(TZ_EXCHANGE);
const z = { timeZone: TZ_EXCHANGE }, f = (o) => new Intl.DateTimeFormat('en-US', { ...z, ...o, hourCycle: 'h23' });
const ax = { zone: TZ_EXCHANGE, input: { toInput: msToCtInput, toMs: ctInputToMs }, hm: f({ hour: '2-digit', minute: '2-digit' }), day: f({ month: 'short', day: 'numeric' }),
  md: f({ month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }), wkHm: f({ weekday: 'short', hour: '2-digit', minute: '2-digit' }) };
const fmtDay = f({ month: 'short', day: 'numeric' });
globalThis.T = { createDrawings, make: createDrawTools, ct: ctInputToMs, input: msToCtInput, barSession, barCloseMs, isTime, calSpec, specSeconds, inst, setSessionHolidays, DrawTools, NUM_LIMITS, drawingLinePrice,
  wrap(f) { createDrawTools = f; } };`;
const J = (x) => JSON.parse(JSON.stringify(x));
function el(tag = 'div') {
  const ls = {}, kids = new Map(), cls = new Set();
  const e = { tag, style: {}, dataset: {}, hidden: false, textContent: '', value: '', checked: false, children: [], clientWidth: 1000, clientHeight: 500, scrollHeight: 400, attrs: {},
    classList: { toggle(c, on) { if (on ?? !cls.has(c)) cls.add(c); else cls.delete(c); }, add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    addEventListener(t, f, first) { (ls[t] ||= [])[first ? 'unshift' : 'push'](f); }, ls, fire(t, ev) { return Promise.all((ls[t] || []).map((f) => f(ev))); },
    querySelector(s) { if (!kids.has(s)) kids.set(s, el()); return kids.get(s); }, querySelectorAll: () => [], replaceChildren(...c) { e.children = c; }, append(...c) { e.children.push(...c); },
    before() {}, remove() {}, setAttribute(a, v) { e.attrs[a] = v; }, removeAttribute() {}, focus() {}, select() {}, contains: () => false, closest() { return e; },
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 1000, bottom: 1000, width: 1000, height: 1000 }) };
  return e;
}
const ticks = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
const server = {}, top_ = {};   // the drawings kept, by symbol; the page around the charts
const table = (s) => (server[s] ||= new Map());
function chart(o = {}) {
  const wl = {}, dl = {}, toasts = [], warned = [], asked = [], timers = [], alerts = [], store = o.store || {}, ui = { bar: el(), edit: el(), paste: el(), tree: Object.assign(el(), { hidden: true }) };
  let now = 0, opts = 0;
  class Clock extends Date { constructor(...a) { if (a.length) super(...a); else super(now); } static now() { return now; } }
  const ctx = { Date: Clock, Intl, URLSearchParams, structuredClone, setTimeout, clearTimeout, setInterval: (f, ms) => timers.push([f, ms]), requestAnimationFrame: (f) => setTimeout(f, 0), HOLIDAYS,
    localStorage: { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } }, getSelection: () => '', console: { ...console, warn: (...a) => warned.push(a.map((x) => x?.stack || String(x)).join(' ')) },
    window: { addEventListener(t, f) { (wl[t] ||= []).push(f); }, innerWidth: 1200, top: top_ }, innerWidth: 1200, innerHeight: 900, matchMedia: () => ({ matches: false }), ResizeObserver: class { observe() {} },
    document: { addEventListener(t, f) { (dl[t] ||= []).push(f); }, createElement: el, activeElement: null, body: el(), visibilityState: 'visible' },
    Option: function (text, value) { this.text = text; this.value = value; }, rollShift: { at: () => o.rolledAt ?? null, treeButton: () => null } };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  const { T } = ctx, S = ctx.S_, t = T.ct;
  Object.assign(S, { spec: o.spec || '5m', rth: !!o.rth, kind: o.kind || 'time', symbol: o.symbol || 'ES', ext: o.ext || null });
  now = typeof o.now === 'string' ? t(o.now) : o.now || 0;
  if (o.replay) S.replay = { at: t(o.replay), jumps: 1 };
  T.setSessionHolidays(S.holidays, T.inst().calendar || 'equity');
  S.bars = o.bars ? (typeof o.bars === 'function' ? o.bars(t, T) : o.bars) : [];
  const n0 = S.bars.length, sp = o.sp || 960 / (n0 + 4), from = o.from ?? -1, p0 = o.p0 || 10;
  const x = (l) => (l - from) * sp, y = (p) => 1000 - p / p0;
  const timeScale = { coordinateToLogical: (v) => v / sp + from, logicalToCoordinate: (l) => x(l), options: () => ({ barSpacing: sp }), getVisibleLogicalRange: () => ({ from, to: from + 1000 / sp }), setVisibleLogicalRange() {} };
  const chartEl = Object.assign(el(), { parentElement: el() }), pChart = { timeScale: () => timeScale, priceScale: () => ({ width: () => 0 }), options: () => ({ handleScroll: true, handleScale: true, layout: { background: { color: o.bg || '#222222' } } }), applyOptions() { opts += 1; }, paneSize: () => ({ height: 1000 }) };
  const series = { attachPrimitive(p) { p.attached({ requestUpdate() {} }); }, priceToCoordinate: (p) => (o.lo != null ? ((o.hi - p) * 1000) / (o.hi - o.lo) : y(p)), coordinateToPrice: (v) => (o.lo != null ? o.hi - (v * (o.hi - o.lo)) / 1000 : (1000 - v) * p0), priceScale: () => ({ getVisibleRange: () => ({ from: 0, to: 1000 * p0 }) }) };
  const answer = o.answer || (() => { throw new Error('nothing here'); });
  async function api(method, path, body) {
    const [p, qs] = path.split('?');
    if (p === '/api/range-profile') { const q = Object.fromEntries(new URLSearchParams(qs)); asked.push(q); return J(await answer(q, asked.length)); }
    const [, s, id] = /^\/api\/drawings\/([^/]+)(?:\/(.+))?$/.exec(p), m = table(decodeURIComponent(s));
    calls.push(`${method} ${decodeURIComponent(s)}`);
    if (method === 'GET') return { drawings: [...m.values()].map(J) };
    if (method === 'PUT') { const d = J({ ...body, id }); m.set(id, d); return J(d); }
    if (method === 'DELETE') { if (id) m.delete(id); else m.clear(); return {}; }
  }
  const calls = [];
  let more = null;
  T.wrap(o.mode === 'without' ? undefined : o.mode === 'throws' ? () => { throw new Error('broken'); } : (k) => (more = T.make0(k)));
  const D = T.createDrawings({ chart: pChart, series, el: chartEl, bars: () => S.bars, periodMs: () => (T.isTime() ? T.specSeconds(S.spec) * 1000 : 0), tick: () => T.inst().tick_size, fmt: (p) => Number(p).toFixed(2),
    symbol: () => S.symbol, api, toast: (m) => toasts.push(m), ask: async () => 'mine', alerts: () => [], ui, menu() {}, canAlert: () => !S.ext, templates: o.templates,
    market: () => (T.isTime() && !T.calSpec() && !(S.rth) ? { holidays: S.holidays, group: T.inst().calendar || 'equity' } : null), tab: () => o.tab || null, tabLocal: () => !!o.tab,
    session: T.barSession, barClose: (i) => (!T.isTime() ? T.barSession(i).end : T.barCloseMs(S.bars[i])), profileSet: () => o.pvp, alertAt: (p) => alerts.push(p),
    view: () => ({ rth: S.rth, replay: S.replay && { at: S.replay.at, jumps: S.replay.jumps, rid: 'r' }, ext: !!S.ext, minutes: false, spec: S.spec, cal: T.calSpec(), time: T.isTime(), volume: o.volume !== false }) });
  const ptr = (px, py, extra) => ({ clientX: px, clientY: py, button: 0, pointerType: 'mouse', pointerId: 1, isPrimary: true, target: el(), preventDefault() {}, stopImmediatePropagation() {}, stopPropagation() {}, ...extra });
  const each = (list, e) => { for (const f of list || []) f(e); };
  const said = [];
  const paint = () => {   // both passes; the texts drawn are kept in `said` (their outlines' colors in `inks`), the rectangles filled in `rects`
    said.length = 0; rects.length = 0; segs.length = 0; inks.length = 0;
    let pen = null;
    const c = new Proxy({ measureText: (s) => ({ width: 7 * s.length }), fillText: (s, a, b) => said.push([s, Math.round(a), Math.round(b), c.textAlign, c.fillStyle]), strokeText: (s) => inks.push([s, c.strokeStyle]), ellipse: (...a) => segs.push(a.slice(0, 4)), fillRect: (...a) => rects.push(a),
      moveTo: (a, b) => { pen = [a, b]; }, lineTo: (a, b) => { if (pen) segs.push([...pen, a, b]); pen = [a, b]; } }, { get: (o_, k) => (k in o_ ? o_[k] : () => {}), set: (o_, k, v) => { o_[k] = v; return true; } });
    D.prim.priceAxisViews();
    for (const v of [...D.prim.paneViews()].reverse()) v.renderer().draw({ useMediaCoordinateSpace: (f) => f({ context: c, mediaSize: { width: 1000, height: 1000 } }) });
  };
  const rects = [], segs = [], inks = [];
  const out = { D, T, S, ui, toasts, warned, asked, timers, alerts, calls, store, more, paint, said, rects, segs, inks, hint: () => { const m = chartEl.parentElement.children[0]; return m && !m.hidden ? m.querySelector('span').textContent : null; }, x, y, t, el: chartEl, locks: () => opts,
    get list() { return [...D.state.list.values()]; }, get last() { return [...D.state.list.values()].at(-1); }, now: (v) => { now = typeof v === 'string' ? t(v) : v ?? now; return now; },
    down: (px, py, e = {}) => { const v = ptr(px, py, e); each(wl.pointerdown, v); each(chartEl.ls.pointerdown, v); }, move: (px, py, e = {}) => each(wl.pointermove, ptr(px, py, e)), up: (px, py, e = {}) => each(wl.pointerup, ptr(px, py, e)),
    cancel: () => each(wl.pointercancel, {}), dbl: (px, py) => { let stopped = false; const e = ptr(px, py, { stopImmediatePropagation() { stopped = true; } }); for (const f of chartEl.ls.dblclick) if (!stopped) f(e); return stopped; },
    key: (code, extra = {}) => each(dl.keydown, { key: code, code, target: { closest: () => null }, preventDefault() {}, stopImmediatePropagation() {}, ...extra }),
    tool: (name) => D.setTool(name), open: async () => { await D.load(); await ticks(); } };
  out.drag = (a, b, e) => { out.down(a[0], a[1], e); out.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, e); out.move(b[0], b[1], e); out.up(b[0], b[1], e); };
  out.click = (px, py, e) => { out.down(px, py, e); out.up(px, py, e); };
  out.at = (s) => { const v = t(s); let k = -1; S.bars.forEach((b, i) => { if (b.t <= v) k = i; }); return k; };   // the bar holding a CT time
  return out;
}
// bars of `per` minutes over [from, to) stretches, CT
const every = (per, ...list) => (t) => { const out = []; for (const [a, b] of list) for (let v = t(a); v < t(b); v += per * 60e3) out.push({ t: v, o: 6850, h: 6851, l: 6849, c: 6850, v: 10 }); return out; };
const eth = (d0, d1, to) => [`${d0}T17:00`, `${d1}T${to}`];
"""


def run(scenario: str):
    """scenario: the body of an async function that returns what the test looks at."""
    days = json.loads((ROOT / "config/holidays.json").read_text())["days"]
    app = "\n".join(app_part(p) for p in PARTS)
    js = (f"const WEB = {json.dumps(str(WEB))}, HOLIDAYS = {json.dumps({d['date']: d for d in days})}, APP = {json.dumps(app)};\n"
          + HARNESS.replace("globalThis.T = {", "const make0_ = createDrawTools; globalThis.T = { make0: make0_,")
          + "\n(async () => { const out = await (async () => {" + scenario + "\n})(); console.log(JSON.stringify(out)); })().catch((e) => { console.error(e); process.exit(1); });")
    r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().split("\n")[-1])


# ---- 17: where a range ends -----------------------------------------------------------------------------------------------
WEEK = "eth('2026-12-14', '2026-12-15', '16:00'), eth('2026-12-15', '2026-12-16', '%s')"
DAY3 = "(t) => [1, 2, 3].map((k) => ({ t: t(`2026-12-${13 + k}T17:00`), o: 1, h: 1, l: 1, c: 1, v: 1 }))"
TICK = "(t, T) => every(5, %s)(t).map((b) => ({ ...b, t: b.t + 1234 }))"
E7 = [
    ("ETH 10:32, on the last bar", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-16T08:30", "last", "2026-12-16T15:00"),
    ("ETH 10:32, right of it", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-16T08:30", "right", "2026-12-16T15:00"),
    ("ETH 10:32, from the night", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-16T02:00", "last", "2026-12-16T16:00"),
    ("ETH 10:32, from the day before", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-15T08:30", "last", "on"),
    ("ETH 15:20", "every(5, %s)" % (WEEK % "15:25"), {"now": "2026-12-16T15:20"}, "2026-12-16T08:30", "last", "2026-12-16T16:00"),
    ("ETH 16:30, on the last bar", "every(5, %s)" % (WEEK % "16:00"), {"now": "2026-12-16T16:30"}, "2026-12-16T08:30", "last", "2026-12-16T16:00"),
    ("ETH 16:30, right of it", "every(5, %s)" % (WEEK % "16:00"), {"now": "2026-12-16T16:30"}, "2026-12-16T08:30", "right", "on"),
    ("ETH 17:00:00, no new bar yet", "every(5, %s)" % (WEEK % "16:00"), {"now": "2026-12-16T17:00"}, "2026-12-16T08:30", "last", "2026-12-16T16:00"),
    ("ETH, Saturday", "every(5, eth('2026-12-17', '2026-12-18', '16:00'))", {"now": "2026-12-19T11:00"}, "2026-12-18T08:30", "last", "2026-12-18T16:00"),
    ("RTH 15:10", "every(5, ['2026-12-15T08:30', '2026-12-15T15:00'], ['2026-12-16T08:30', '2026-12-16T15:00'])", {"now": "2026-12-16T15:10", "rth": True}, "2026-12-16T08:30", "last", "2026-12-16T15:00"),
    ("RTH 10:32", "every(5, ['2026-12-15T08:30', '2026-12-15T15:00'], ['2026-12-16T08:30', '2026-12-16T10:35'])", {"now": "2026-12-16T10:32", "rth": True}, "2026-12-16T08:30", "last", "2026-12-16T15:00"),
    ("1h ETH, the 08:00 bar", "every(60, eth('2026-12-15', '2026-12-16', '11:00'))", {"now": "2026-12-16T10:32", "spec": "1h"}, "2026-12-16T08:00", "last", "2026-12-16T15:00"),
    ("30m ETH, the 08:00 bar", "every(30, eth('2026-12-15', '2026-12-16', '11:00'))", {"now": "2026-12-16T10:32", "spec": "30m"}, "2026-12-16T08:00", "last", "2026-12-16T16:00"),
    ("replay at 10:35", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-22T14:00", "replay": "2026-12-16T10:35"}, "2026-12-16T08:30", "last", "2026-12-16T15:00"),
    ("D, today's bar twice", DAY3, {"now": "2026-12-17T10:32", "spec": "1D"}, "2026-12-16T17:00", "last", "2026-12-17T16:00"),
    ("D, two bars to today's", DAY3, {"now": "2026-12-17T10:32", "spec": "1D"}, "2026-12-15T17:00", "last", "on"),
    ("D 16:30", DAY3, {"now": "2026-12-17T16:30", "spec": "1D"}, "2026-12-15T17:00", "last", "2026-12-17T16:00"),
    ("the day after Thanksgiving", "every(5, eth('2026-11-26', '2026-11-27', '10:05'))", {"now": "2026-11-27T10:02"}, "2026-11-27T08:30", "last", "2026-11-27T12:15"),
    ("GC 10:02", "every(5, eth('2026-12-15', '2026-12-16', '10:05'))", {"now": "2026-12-16T10:02", "symbol": "GC"}, "2026-12-16T07:20", "last", "2026-12-16T12:30"),
    ("MLK Day 13:00", "every(5, eth('2027-01-17', '2027-01-18', '12:00'))", {"now": "2027-01-18T13:00"}, "2027-01-18T08:30", "last", "2027-01-18T12:00"),
    ("2000t 10:36", TICK % (WEEK % "10:35"), {"now": "2026-12-16T10:36", "spec": "2000t", "kind": "tick"}, "2026-12-16T08:31", "last", "2026-12-16T15:00"),
    ("2000t 16:30", TICK % (WEEK % "16:00"), {"now": "2026-12-16T16:30", "spec": "2000t", "kind": "tick"}, "2026-12-16T08:31", "last", "2026-12-16T16:00"),
    ("an older bar", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-16T08:30", "2026-12-16T09:00", "2026-12-16T09:05"),
    ("an older session's last bar", "every(5, %s)" % (WEEK % "10:35"), {"now": "2026-12-16T10:32"}, "2026-12-15T08:30", "2026-12-15T15:55", "2026-12-15T16:00"),
]


@pytest.mark.parametrize("how", ["drag", "click", "back"])
def test_e7_where_a_range_ends(how):
    """Every row of the spec's table, dragged, by two clicks, and dragged backwards; what it starts at, and whether it is
    open. A range from the day before goes on, one of today's stops at a close, one after the session is over is closed."""
    rows = json.dumps([[name, o, a, to] for name, _, o, a, to, _ in E7])
    got = run(f"""
const mk = [{', '.join(f'({b})' for _, b, *_ in E7)}], rows = {rows}, out = [];
for (let i = 0; i < rows.length; i++) {{
  const [name, o, from, to] = rows[i], c = chart({{ ...o, bars: (t, T) => mk[i](t, T) }});
  const n = c.S.bars.length, a = [c.x(c.at(from)), 300], z = [c.x(to === 'last' ? n - 1 : to === 'right' ? n + 1.6 : c.at(to)), 320];
  c.tool('frvp');
  if ({json.dumps(how)} === 'drag') c.drag(a, z); else if ({json.dumps(how)} === 'back') c.drag(z, a);
  else {{ c.click(...a); c.move(...z); c.click(...z); }}
  await ticks();
  const d = c.last;
  out.push([name, d.type, c.T.input(d.pts[0].t), d.style.follow ? 'on' : c.T.input(d.pts[1].t), c.D.state.tool, c.D.state.selected === d.id, c.warned, table(c.S.symbol).has(d.id), d.pts[0].t < d.pts[1].t]);
}}
return out;""")
    for (name, _, _, a, _, want), g in zip(E7, got):
        start = {"D, today's bar twice": "2026-12-16T16:00", "D, two bars to today's": "2026-12-15T16:00", "D 16:30": "2026-12-15T16:00"}.get(name, a)
        if g[1:4] != ["frvp", start, want] and name.startswith("2000t"):   # a tick chart's bars open 1.234 s into their minutes
            assert g[2][:16] == "2026-12-16T08:30" and g[3] == want
        else:
            assert g[1:4] == ["frvp", start, want], name
        assert g[4:] == ["select", True, [], True, True], name


def test_one_bar_and_a_holidays_daily_bar():
    """The same bar twice (a double-click: no settings sheet opens on it); E5: Tuesday Jan 19 2027's daily bar runs from
    Friday's close, on an RTH chart from Friday 15:00."""
    got = run("""
const c = chart({ now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) }), px = c.x(c.at('2026-12-16T09:00'));
c.tool('frvp'); c.click(px, 300); c.click(px, 300);
const stopped = c.dbl(px, 300);
const day = (rth) => chart({ now: '2027-01-21T10:00', spec: '1D', rth, bars: (t) => (rth ? ['2027-01-15T08:30', '2027-01-19T08:30', '2027-01-20T08:30'] : ['2027-01-14T17:00', '2027-01-18T17:00', '2027-01-19T17:00'])
  .map((s) => ({ t: t(s), o: 1, h: 1, l: 1, c: 1, v: 1 })) });
const out = [[c.last.pts.map((p) => c.T.input(p.t)), stopped, c.D.state.full, c.list.length]];
for (const rth of [false, true]) { const d = day(rth); d.tool('frvp'); d.click(d.x(1), 300); d.click(d.x(1), 300); out.push(d.last.pts.map((p) => d.T.input(p.t))); }
return out;""")
    assert got[0] == [["2026-12-16T09:00", "2026-12-16T09:05"], True, False, 1]
    assert got[1] == ["2027-01-15T16:00", "2027-01-19T16:00"] and got[2] == ["2027-01-15T15:00", "2027-01-19T15:00"]


def test_an_end_dragged_on_another_timeframe_keeps_the_other():
    """Drawn 08:30 to 15:00 on 5m, its end dragged on a 1h chart to the 11:00 bar: 08:30 stays 08:30. Its start past its
    end: they swap. To the last bar while the session trades: until its close; from there back: closed again."""
    got = run("""
const bars = every(60, eth('2026-12-14', '2026-12-15', '16:00'), eth('2026-12-15', '2026-12-16', '14:00')), out = [];
const range = (t, a, b) => ({ id: 'v', type: 'frvp', pts: [{ t: t(a), p: 6850 }, { t: t(b), p: 6850 }], style: { showPoc: true, follow: false }, alert: { on: false } });
const c = chart({ now: '2026-12-16T13:20', spec: '1h', bars, p0: 10 });
const go = async (a, b, part, to) => {
  table('ES').clear(); table('ES').set('v', range(c.t, a, b)); await c.open(); c.D.select('v');
  const box = c.more.box(c.D.state.list.get('v'), 1000), px = part ? box.x1 : box.x0;
  c.drag([px, 700], [c.x(to === 'last' ? c.S.bars.length - 1 : c.at(to)), 700]); await ticks();
  const d = J(table('ES').get('v')); out.push([...d.pts.map((p) => c.T.input(p.t)), d.style.follow]);
};
await go('2026-12-15T08:30', '2026-12-15T15:00', 1, '2026-12-15T11:00');
await go('2026-12-15T08:30', '2026-12-15T11:00', 0, '2026-12-15T13:00');
await go('2026-12-15T08:30', '2026-12-15T11:00', 1, '2026-12-15T07:00');
await go('2026-12-16T08:30', '2026-12-16T11:00', 1, 'last');
await go('2026-12-15T08:30', '2026-12-15T11:00', 1, 'last');
await go('2026-12-16T08:30', '2026-12-16T15:00', 1, '2026-12-16T09:00');
c.key('KeyZ', { ctrlKey: true }); await ticks();
return [out, c.warned, table('ES').get('v').pts.map((p) => c.T.input(p.t))];""")
    assert got[0] == [["2026-12-15T08:30", "2026-12-15T12:00", False], ["2026-12-15T11:00", "2026-12-15T14:00", False], ["2026-12-15T07:00", "2026-12-15T08:30", False],
                      ["2026-12-16T08:30", "2026-12-16T15:00", False], ["2026-12-15T08:30", got[0][4][1], True], ["2026-12-16T08:30", "2026-12-16T10:00", False]]
    assert got[1] == [] and got[2] == ["2026-12-16T08:30", "2026-12-16T15:00"]


def test_the_to_list_and_times_typed():
    got = run("""
const out = { lists: {} };
const range = (t, a, b, follow = false) => ({ id: 'v', type: 'frvp', pts: [{ t: t(a), p: 6850 }, { t: t(b), p: 6850 }], style: { follow }, alert: { on: false } });
const mk = async (now, last, r, o = {}) => { table('ES').clear(); const c = chart({ now, bars: every(5, eth('2026-12-15', '2026-12-16', last)), ...o }); table('ES').set('v', range(c.t, ...r)); await c.open(); c.D.select('v'); return c; };
const names = (c) => { const l = c.more.toList(c.D.state.list.get('v')); return [l.items.map((x) => x[1]), l.items.find((x) => x[0] === l.at)[1]]; };
const open = ['2026-12-16T08:30', '2026-12-16T15:00'], closed = ['2026-12-16T08:30', '2026-12-16T10:00'];
out.lists['10:32'] = names(await mk('2026-12-16T10:32', '10:35', open));
out.lists['10:32 closed'] = names(await mk('2026-12-16T10:32', '10:35', closed));
out.lists['15:20'] = names(await mk('2026-12-16T15:20', '15:25', ['2026-12-16T08:30', '2026-12-16T16:00']));
out.lists['16:30'] = names(await mk('2026-12-16T16:30', '16:00', ['2026-12-16T08:30', '2026-12-16T16:00']));
out.lists['on'] = names(await mk('2026-12-16T10:32', '10:35', [...closed, true]));
out.lists['D'] = names(await mk('2026-12-18T10:32', '10:35', ['2026-12-17T16:00', '2026-12-18T16:00'], { spec: '1D', bars: (t) => [{ t: t('2026-12-16T17:00'), o: 1, h: 1, l: 1, c: 1, v: 1 }, { t: t('2026-12-17T17:00'), o: 1, h: 1, l: 1, c: 1, v: 1 }] }));
const c = await mk('2026-12-16T10:32', '10:35', closed), D = () => c.D.state.list.get('v'), end = () => (D().style.follow ? 'on' : c.T.input(D().pts[1].t));
const pick = async (word) => { const it = c.more.toList(D()).items.find((x) => x[1].startsWith(word)); c.more.pickTo(D(), it[0]); await ticks(); return end(); };
out.picks = [await pick('Until 15:00'), await pick('Until 16:00'), await pick('Goes on'), await pick('Ends at the last bar')];
const undo = async () => { c.key('KeyZ', { ctrlKey: true }); await ticks(); return end(); };
out.undone = [await undo(), await undo(), await undo(), await undo()];
const type = async (which, s) => { const ok = c.more.typed(D(), which, c.t(s)); await ticks(); return [ok, c.T.input(D().pts[0].t), end()]; };
out.typed = [await type('from', '2026-12-16T08:47'), await type('to', '2026-12-16T09:58'), await type('to', '2026-12-16T14:03'), await type('from', '2026-12-16T11:00'), await type('to', '2026-12-16T08:00'),
  await type('from', '2026-11-02T08:30'), await type('from', '2026-12-16T14:10')];
out.toasts = c.toasts; out.warned = c.warned;
return out;""")
    assert got["lists"] == {
        "10:32": [["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends at the last bar"], "Until 15:00 (regular close)"],
        "10:32 closed": [["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends Dec 16 10:00"], "Ends Dec 16 10:00"],
        "15:20": [["Until 16:00 (session close)", "Goes on with new bars", "Ends at the last bar"], "Until 16:00 (session close)"],
        "16:30": [["Goes on with new bars", "Ends Dec 16 16:00"], "Ends Dec 16 16:00"],
        "on": [["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends at the last bar"], "Goes on with new bars"],
        "D": [["Until Fri 16:00 (this bar's close)", "Goes on with new bars", "Ends at the last bar"], "Until Fri 16:00 (this bar's close)"]}
    assert got["picks"] == ["2026-12-16T15:00", "2026-12-16T16:00", "on", "2026-12-16T10:35"]
    assert got["undone"] == ["on", "2026-12-16T16:00", "2026-12-16T15:00", "2026-12-16T10:00"]
    a = "2026-12-16T08:45"
    assert got["typed"] == [[True, a, "2026-12-16T10:00"], [True, a, "2026-12-16T10:00"], [True, a, "2026-12-16T14:03"], [False, a, "2026-12-16T14:03"], [False, a, "2026-12-16T14:03"],
                            [True, "2026-11-02T08:30", "2026-12-16T14:03"], [False, "2026-11-02T08:30", "2026-12-16T14:03"]]
    assert got["toasts"] == ["The range must start before it ends"] * 3 and got["warned"] == []


# ---- 18: its box on each timeframe --------------------------------------------------------------------------------------------
def test_its_box_is_over_its_bars_on_every_timeframe():
    """08:30 to 15:00: on 5m from the 08:30 bar's left edge to the 14:55 bar's right one, on 1h from the middle of the
    08:00 bar to the 14:00 bar's right edge, on D the day's whole bar. An open one ends with the last bar. A tick chart's
    to 16:00 stays at the session's last bar when the next evening's bars are there."""
    got = run("""
const range = (c, a, b, follow = false) => ({ id: 'v', type: 'frvp', pts: [{ t: c.t(a), p: 1 }, { t: c.t(b), p: 1 }], style: { follow, extendPoc: true } });
const place = (c, d) => { const b = c.more.box(d, 1e6); return [b.l0, b.l1, b.open]; };
const day = ['2026-12-16T08:30', '2026-12-16T15:00'], after = { now: '2026-12-17T12:00' }, out = {};
const two = [eth('2026-12-15', '2026-12-16', '16:00'), eth('2026-12-16', '2026-12-17', '12:00')];
let c = chart({ ...after, bars: every(5, ...two) }); const i = c.at(day[0]);
out.m5 = place(c, range(c, ...day)).slice(0, 2).map((x) => x - i);
c = chart({ ...after, spec: '1h', bars: every(60, ...two) });
out.h1 = place(c, range(c, ...day)).slice(0, 2).map((x) => x - c.at('2026-12-16T08:00'));
c = chart({ ...after, spec: '1D', bars: (t) => ['14', '15', '16'].map((d) => ({ t: t(`2026-12-${d}T17:00`), o: 1, h: 1, l: 1, c: 1, v: 1 })) });
out.d = place(c, range(c, ...day));
c = chart({ now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) });
out.open = [place(c, range(c, ...day))[1] - c.S.bars.length, place(c, range(c, day[0], '2026-12-16T09:00', true))[1] - c.S.bars.length];
const tk = (...l) => (t) => every(5, ...l)(t).map((b) => ({ ...b, t: b.t + 1234 }));
c = chart({ now: '2026-12-16T10:32', kind: 'tick', spec: '2000t', bars: tk(eth('2026-12-15', '2026-12-16', '10:35')) });
out.tickOpen = place(c, range(c, ...day))[1] - c.S.bars.length;
c = chart({ ...after, kind: 'tick', spec: '2000t', bars: tk(...two) });
out.tick = place(c, range(c, day[0], '2026-12-16T16:00'))[1] - c.at('2026-12-16T15:59');
c = chart({ ...after, bars: every(5, eth('2026-12-16', '2026-12-17', '12:00')) });
out.older = place(c, range(c, ...day));   // before the bars here: left of them, as wide as its hours
return out;""")
    assert got["m5"] == [-0.5, 77.5] and got["h1"] == [0, 6.5] and got["d"] == [0.5, 1.5, False]
    assert got["open"] == [-0.5, -0.5] and got["tickOpen"] == -0.5 and got["tick"] == 0.5
    assert got["older"][1] < 0 and got["older"][1] - got["older"][0] == pytest.approx(78)


# ---- 19: the press on it ----------------------------------------------------------------------------------------------------------
PROFILE = """
const tickOf = 27400, prof = (q, n = 40) => ({ symbol: 'ES', tick: 0.25, start: Number(q.start), end: q.end ? Number(q.end) : null, source: 'trades', exact: q.quick !== 'true', settled: true, minutes: 0, sessions: 1, over: false,
  rows: Array.from({ length: n }, (_, i) => [tickOf + i * 4, tickOf + i * 4 + 3, 10 + (i === 20 ? 90 : i), 5]), poc: 6870.25, vah: 6875, val: 6862, poc_i: 20, vah_i: 26, val_i: 12, low_edge: 6849.875, high_edge: 6889.875,
  max: 105, max_delta: 95, total: 2130, va_volume: 1400, tpr: 4, capped: false, touch: { poc: null, vah: null, val: null }, roll: null, two_contracts: false, from: null, sig: `s${q.start}${q.end}` });
const style = { ...{ volMode: 'total', rowsLayout: 'rows', rowSize: 200, vaPercent: 68, vaMethod: 'tv', data: 'auto', rollShift: true, follow: false, color: '#2962ff', outColor: '#505561', downColor: '#9c27b0', outDownColor: '#404551',
  fillOpacity: 60, profWidth: 40, side: 'left', behind: true, showPoc: true, pocColor: '#ff9800', showVa: true, vaColor: '#5b9cf6', width: 1, dash: 'solid', extendPoc: true, extendVa: true, extendTo: 'touch', labels: true, showPrice: true, text: '' } };
const vp = (c, a, b, st = {}, id = 'v') => ({ id, type: 'frvp', pts: [{ t: c.t(a), p: 6850 }, { t: c.t(b), p: 6850 }], style: { ...style, ...st }, alert: { on: false } });
const Y = (p) => (6900 - p) * 10;   // the pane shows 6800 to 6900
const with_ = async (list, o = {}) => { for (const k of Object.keys(server)) server[k].clear();
  const c = chart({ now: '2026-12-17T12:00', bars: every(5, eth('2026-12-15', '2026-12-16', '16:00')), answer: (q) => prof(q), ...o });
  for (const d of list(c)) table(c.S.symbol).set(d.id, d); await c.open(); await seen(c); return c; };
const down503 = () => Object.assign(new Error('the source is down'), { status: 503 });   // the server's own error, as app.js api() has it
const seen = async (c) => { for (let i = 0; i < 3; i++) { c.paint(); await ticks(); } c.paint(); };   // drawn, and what that asked for come
"""

@pytest.mark.parametrize("pointer", ["mouse", "touch"])
def test_a_press_on_a_profile_not_selected_is_the_charts(pointer):
    """A drag from its rows pans: nothing selected, moved, saved or locked. A click selects; the next drag from a row moves
    whole bars, the count kept. A line under its rows is picked first. Its edges and handles answer only while selected.
    A finger held half a second is no tap. Locked: selected, not moved, and the chart pans."""
    got = run(PROFILE + f"const e = {{ pointerType: {json.dumps(pointer)} }}, by = {{ lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']) }};" + """
const line = (c) => ({ id: 'a', type: 'hline', pts: [{ t: c.t('2026-12-16T08:30'), p: 6880 }], style: { color: '#2962ff' }, alert: { on: false } });
const out = {}, times = (c) => c.D.state.list.get('v').pts.map((p) => c.T.input(p.t));
let c = await with_((c) => [line(c), vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], by);
const S = c.D.state, px = c.x(c.at('2026-12-16T08:40')) + 4, py = Y(6865), far = px + 6 * (c.x(1) - c.x(0));
const locks = c.locks(), puts = () => c.calls.filter((x) => x.startsWith('PUT')).length;
c.drag([px, py], [far, py + 20], e);
out.pan = [S.selected, times(c), puts(), c.locks() - locks, !!S.drag];
c.down(px, py, e); c.now(c.now() + 600); c.up(px, py, e);
out.held = S.selected;
out.edgeStill = (() => { c.down(c.x(c.at('2026-12-16T08:30') - 0.5), 300, e); const r = [S.selected, !!S.drag]; c.up(c.x(c.at('2026-12-16T08:30') - 0.5), 300, e); return r; })();
c.click(px, py, e);
out.click = [S.selected, puts()];
c.drag([px, py], [far, py + 20], e); await ticks();
out.moved = [times(c), puts(), S.selected];
const empty = [c.x(c.at('2026-12-16T11:05')), 60];
c.down(...empty, e); out.empty = [S.selected, !!S.drag]; c.up(...empty, e);
S.selected = null;
c.down(px, Y(6880), e); out.under = S.drag?.id; c.up(px, Y(6880), e);
// locked
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00', { locked: true })], by);
c.click(px, py, e); const l0 = c.locks();
c.drag([px, py], [far, py], e); await ticks();
out.locked = [c.D.state.selected, times(c), c.locks() - l0, c.calls.filter((x) => x.startsWith('PUT')).length];
out.warned = c.warned;
return out;""")
    was, by = ["2026-12-16T08:30", "2026-12-16T11:00"], ["2026-12-16T09:00", "2026-12-16T11:30"]
    assert got["pan"] == [None, was, 0, 0, False] and got["held"] is None and got["edgeStill"] == [None, False]
    assert got["click"] == ["v", 0] and got["moved"] == [by, 1, "v"] and got["empty"] == [None, False] and got["under"] == "a"
    assert got["locked"] == ["v", was, 0, 0] and got["warned"] == []


def test_a_body_drag_stops_at_the_bars_and_a_cancelled_one_goes_back():
    """To the last bar: its end is that bar's; never further, and never made to go on. An open range moves by its start
    only. A drag back where it was saves nothing; one the system cancels puts the end and what it does back."""
    got = run(PROFILE + """
const by = { lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T16:00']) }, out = {}, S = (c) => c.D.state, d = (c) => S(c).list.get('v'), times = (c) => d(c).pts.map((p) => c.T.input(p.t));
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], by);
const at = (s) => c.x(c.at(s)) + 4, row = Y(6865);
c.D.select('v');
c.drag([at('2026-12-16T08:40'), row], [990, row]); await seen(c);
out.right = [times(c), d(c).style.follow];
c.drag([at('2026-12-16T13:40'), row], [-600, row]); await seen(c);
out.left = times(c);
const n = c.calls.length;
c.down(at('2026-12-16T07:10'), row); c.move(at('2026-12-16T08:10'), row); c.move(at('2026-12-16T07:10') + 1, row); c.up(at('2026-12-16T07:10') + 1, row); await ticks();
out.back = [times(c), c.calls.length - n];
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], { ...by, now: '2026-12-16T10:32', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']) });
c.D.select('v');
c.drag([c.x(c.at('2026-12-16T08:40')) + 4, row], [c.x(c.at('2026-12-16T09:40')) + 4, row]); await seen(c);
out.open = [times(c), d(c).style.follow];
const edge = c.more.box(d(c), 1000).x1;
c.down(edge, row); c.move(c.x(c.at('2026-12-16T10:00')), row);
out.dragging = [times(c), d(c).style.follow];
c.cancel(); await ticks();
out.cancelled = [times(c), d(c).style.follow];
out.warned = c.warned;
return out;""")
    assert got["right"] == [["2026-12-16T13:30", "2026-12-16T16:00"], False] and got["left"] == ["2026-12-16T07:00", "2026-12-16T09:30"]
    assert got["back"] == [["2026-12-16T07:00", "2026-12-16T09:30"], 0]
    assert got["open"] == [["2026-12-16T09:30", "2026-12-16T15:00"], False]
    assert got["dragging"] == [["2026-12-16T09:30", "2026-12-16T10:05"], False] and got["cancelled"] == [["2026-12-16T09:30", "2026-12-16T15:00"], False]
    assert got["warned"] == []


# ---- 20: pitchforks ----------------------------------------------------------------------------------------------------------------
def test_e6_the_three_forks():
    got = run("""
const c = chart({}), F = c.T.DrawTools.fn, A = { x: 100, y: 300 }, B = { x: 200, y: 100 }, C = { x: 300, y: 200 }, out = {};
for (const k of ['andrews', 'schiff', 'mschiff']) { const g = F.fork(A, B, C, k, [0.5, 1], 600, 900); out[k] = [g.mid[0], g.mid[1], g.sides.find((s) => s[0] === 1).slice(1).map((l) => l[1].y)]; }
out.half = F.fork(A, B, C, 'andrews', [0.5], 600, 900).sides[0].slice(1).map((l) => l[0]);
out.levels = [[0, -1, 1, 1], [2, 0.5], null].map((l) => F.fork(A, B, C, 'andrews', l, 600, 900).sides.map((s) => s[0]));
out.left = F.fork(C, A, B, 'andrews', [1], 600, 900).mid[1].x;               // it points left: to the left edge
out.up = F.fork({ x: 250, y: 500 }, B, C, 'andrews', [1], 600, 900).mid[1];     // straight up: to the top
out.none = F.fork({ x: 250, y: 150 }, B, C, 'andrews', [1], 600, 900);
return out;""")
    near = lambda v: pytest.approx(v, abs=0.01)   # noqa: E731
    for kind, o, mid, sides in (("andrews", (100, 300), -200, (-300, -100)), ("schiff", (100, 200), 33.33, (-33.33, 100)), ("mschiff", (150, 200), -25, (-100, 50))):
        assert (got[kind][0]["x"], got[kind][0]["y"]) == o and got[kind][1] == {"x": 600, "y": near(mid)} and got[kind][2] == near(list(sides)), kind
    assert got["half"] == [{"x": 225, "y": 125}, {"x": 275, "y": 175}] and got["levels"] == [[1], [0.5, 2], []]
    assert got["left"] == 0 and got["up"] == {"x": 250, "y": 0} and got["none"] is None


def test_a_callouts_pointer_leaves_its_box_toward_the_tip():
    got = run("""
const F = chart({}).T.DrawTools.fn, b = { x: 100, y: 100, w: 80, h: 40 };
return [[140, 300], [140, 20], [400, 120], [0, 118], [600, 160], [185, 400], [120, 110]].map(([x, y]) => F.calloutPointer(b, { x, y }));""")
    base = [p and [[p[0]["x"], p[0]["y"]], [p[1]["x"], p[1]["y"]]] for p in got]
    assert base[:4] == [[[134, 140], [146, 140]], [[134, 100], [146, 100]], [[180, 114], [180, 126]], [[100, pytest.approx(113.43, abs=0.01)], [100, pytest.approx(125.43, abs=0.01)]]]
    assert base[4][0][0] == 180 and 104 <= base[4][0][1] and base[4][1][1] <= 136 and base[5][1][0] <= 176   # kept inside that side
    assert got[6] is None                                                                                    # the tip inside the box: none


# ---- 21: strokes and paths --------------------------------------------------------------------------------------------------------------
def test_a_stroke_keeps_its_shape_in_at_most_400_points():
    got = run("""
const c = chart({ now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) }), F = c.T.DrawTools.fn, out = {};
await c.open();
// 5000 points of a scribble, through the page: a stroke of the brush
c.tool('brush');
const px = Array.from({ length: 5000 }, (_, i) => [500 + 400 * Math.sin(i / 90) * Math.cos(i / 1700), 500 + 350 * Math.sin(i / 53)]);
c.down(...px[0]); for (const p of px) c.move(...p); c.up(...px.at(-1)); await ticks();
const d = c.last, back = d.pts.map((p) => [c.x(c.D.timeToLogical(p.t)), c.y(p.p)]), seg = (p, a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy, k = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0; return Math.hypot(p[0] - a[0] - k * dx, p[1] - a[1] - k * dy); };
out.scribble = [d.type, d.pts.length, c.D.state.tool, c.D.state.selected];
// simplify alone: a smooth curve within its tolerance, its ends kept
const curve = Array.from({ length: 600 }, (_, i) => [i, 100 * Math.sin(i / 60)]), kept = F.simplify(curve);
let off = 0, k = 0;
curve.forEach((p, i) => { while (kept[k + 1] < i) k++; off = Math.max(off, seg(p, curve[kept[k]], curve[kept[k + 1]])); });
out.curve = [kept.length, off, kept[0], kept.at(-1)];
out.most = F.simplify(px, 0.75, 400).length;
// prices to a tenth of a tick, the tool still on; the next stroke; Ctrl+Z takes it back, the tool still on
out.tenths = d.pts.every((p) => Math.abs(p.p / 0.025 - Math.round(p.p / 0.025)) < 1e-6);
c.drag([100, 100], [200, 150]); await ticks();
out.two = c.list.length;
c.key('KeyZ', { ctrlKey: true }); await ticks();
out.undone = [c.list.length, c.D.state.tool];
c.down(100, 100); c.move(101, 101); c.up(101, 101); await ticks();                  // a dot of under 4 px: none
out.dot = c.list.length;
// a second finger is ignored, its lifting too
c.down(100, 100, { pointerType: 'touch', pointerId: 5 }); c.move(150, 150, { pointerType: 'touch', pointerId: 5 });
c.down(700, 700, { pointerType: 'touch', pointerId: 6, isPrimary: false }); c.move(900, 900, { pointerType: 'touch', pointerId: 6, isPrimary: false }); c.up(900, 900, { pointerType: 'touch', pointerId: 6, isPrimary: false });
c.move(200, 200, { pointerType: 'touch', pointerId: 5 }); c.up(200, 200, { pointerType: 'touch', pointerId: 5 }); await ticks();
out.finger = [c.list.length, Math.max(...c.last.pts.map((p) => c.x(c.D.timeToLogical(p.t))))];
c.key('Escape');
out.esc = [c.D.state.tool, c.list.length];
// it moves whole, by either end
c.D.select(c.last.id); const was = J(c.last.pts), sp = c.x(1) - c.x(0);
c.drag([100, 100], [100 + 10 * sp, 100]); await ticks();
out.moved = [c.last.pts.length === was.length, c.last.pts.every((p, i) => p.p === was[i].p && p.t > was[i].t)];
out.warned = c.warned;
return out;""")
    assert got["scribble"][0] == "brush" and got["scribble"][1] <= 400 and got["scribble"][2:] == ["brush", None] and got["most"] <= 400
    assert got["curve"][0] < 60 and got["curve"][1] <= 0.75 and got["curve"][2:] == [0, 599]
    assert got["tenths"] and got["two"] == 2 and got["undone"] == [1, "brush"] and got["dot"] == 1
    assert got["finger"][0] == 2 and got["finger"][1] == pytest.approx(200, abs=1) and got["esc"] == ["select", 2] and got["moved"] == [True, True]
    assert got["warned"] == []


def test_a_path_and_each_way_to_end_it():
    got = run("""
const mk = async () => { for (const k of Object.keys(server)) server[k].clear(); const c = chart({ now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) }); await c.open(); c.tool('path'); return c; };
const P = [[100, 100], [200, 300], [300, 150], [400, 400]], out = {};
const draw = (c, n = 4) => { for (const p of P.slice(0, n)) { c.now(c.now() + 1000); c.click(...p); } };
const end = async (c) => { await ticks(); return [c.list.map((d) => [d.type, d.pts.length]), c.D.state.tool, c.D.state.selected === c.last?.id, c.D.state.creating, c.D.state.full]; };
let c = await mk(); draw(c); c.now(c.now() + 150); c.click(402, 401); c.dbl(402, 401); out.double = await end(c);
c = await mk(); draw(c); c.now(c.now() + 700); c.click(402, 401); c.dbl(402, 401); out.slowDouble = await end(c);   // the system's own, slower
c = await mk(); draw(c); c.now(c.now() + 200); c.click(409, 405, { pointerType: 'touch' }); out.doubleTap = await end(c);
c = await mk(); draw(c); c.key('Enter'); out.enter = await end(c);
c = await mk(); draw(c); c.key('Escape'); out.esc = await end(c);
c = await mk(); draw(c, 1); c.key('Escape'); out.escOne = await end(c);
c = await mk(); draw(c); out.right = c.D.letGo(); out.rightClick = await end(c);
c = await mk(); draw(c); c.tool('trend'); out.otherTool = await end(c);
c = await mk(); draw(c); c.key('Backspace'); c.key('KeyZ', { ctrlKey: true }); c.now(c.now() + 1000); c.click(500, 500); c.key('Enter'); out.back = [await end(c), Math.round(c.x(c.D.timeToLogical(c.last.pts[2].t)))];
c = await mk(); draw(c, 2); c.key('Backspace'); c.key('Backspace'); c.key('Backspace'); out.gone = [await end(c)]; draw(c, 2); c.key('Enter'); out.gone.push(await end(c));
c = await mk(); draw(c); c.cancel(); c.now(c.now() + 1000); c.click(500, 500); c.key('Enter'); out.cancelled = await end(c);   // a touch the system took: its points stay
c = await mk(); for (let i = 0; i < 101; i++) { c.now(c.now() + 1000); c.click(50 + i * 8, i % 2 ? 200 : 300); } out.hundred = await end(c);
c = await mk(); c.drag(P[0], P[1]); c.now(c.now() + 1000); c.click(...P[2]); c.key('Enter'); out.dragged = await end(c);
const pts = J(c.last.pts); c.D.select(c.last.id); c.paint();
c.drag([c.x(c.D.timeToLogical(pts[1].t)), c.y(pts[1].p)], [250, 350]); await ticks();                             // a point of it moved on its own
out.point = c.last.pts.map((p, i) => p.t !== pts[i].t);
out.warned = c.warned;
return out;""")
    whole, one = [[["path", 4]], "select", True, None, False], [[], "select", False, None, False]
    for k in ("double", "slowDouble", "doubleTap", "enter", "esc", "rightClick"):
        assert got[k] == whole, k
    assert got["right"] is True and got["escOne"] == one and got["otherTool"] == [[["path", 4]], "trend", False, None, False]
    assert got["back"][0][0] == [["path", 3]] and got["back"][1] == 500
    assert got["gone"][0][:2] == [[], "path"] and got["gone"][1][0] == [["path", 2]] and got["cancelled"][0] == [["path", 5]]
    assert got["hundred"][0] == [["path", 100]] and got["dragged"][0] == [["path", 3]] and got["point"] == [False, True, False] and got["warned"] == []


# ---- 22: rays and extended lines -----------------------------------------------------------------------------------------------------------
def test_a_ray_either_way_its_alert_and_the_next_trend_line():
    from chartsrv import drawings
    got = run("""
const store = {}, c = chart({ now: '2026-12-16T10:32', store, bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) }), out = [];
await c.open();
for (const [tool, a, b] of [['ray', [200, 300], [400, 350]], ['ray', [400, 300], [200, 350]], ['xline', [200, 300], [400, 350]], ['trend', [200, 300], [400, 350]]]) {
  c.tool(tool); c.click(...a); c.move(...b); c.click(...b); await ticks();
  const d = c.last; out.push([d.type, !!d.style.extendLeft, !!d.style.extendRight, c.D.nameOf(d), J(d)]);
  if (tool !== 'trend') store['drawStyle.trend'] = JSON.stringify({ ...d.style, color: '#00ff00', width: 3 });   // as changing its color keeps it
}
out.push(c.last.style.color, c.warned);
return out;""")
    assert [g[:4] for g in got[:4]] == [["trend", False, True, "Ray"], ["trend", True, False, "Ray"], ["trend", True, True, "Extended line"], ["trend", False, False, "Trend line"]]
    assert got[4:] == ["#00ff00", []]           # its color is taken over, its extension is not
    for g in got[:4]:                           # the server extends its alert to the same sides
        d = drawings.clean({k: g[4][k] for k in ("type", "pts", "style")} | {"alert": {"on": True, "direction": "cross"}}, "r")
        a = drawings.alert_params(d)
        assert (a["left"], a["right"]) == (g[1], g[2]) and a["t1"] < a["t2"]


# ---- 23: the same for all of them -------------------------------------------------------------------------------------------------------------
def test_undo_clone_paste_lock_hide_tab_and_templates_of_each_new_type():
    from chartsrv import drawings
    got = run(PROFILE + """
const kinds = { frvp: [[300, 300], [600, 400]], brush: 0, highlight: 0, ellipse: [[300, 300], [600, 400]], callout: [[300, 300], [600, 400]], pitchfork: [[300, 500], [400, 300], [500, 400]], path: [[300, 300], [400, 400], [500, 300]] }, out = {};
for (const [kind, pts] of Object.entries(kinds)) {
  for (const k of Object.keys(server)) server[k].clear();
  const kept = {}, templates = { names: (k) => Object.keys(kept[k] || {}), data: (k, n) => kept[k][n], save: async (k, n, d) => { (kept[k] ||= {})[n] = J(d); }, del: async () => {} };
  const o = { now: '2026-12-16T16:30', bars: every(5, eth('2026-12-15', '2026-12-16', '16:00')), answer: (q) => prof(q), templates };
  const c = chart(o); await c.open(); c.tool(kind);
  if (!pts) { c.down(300, 300); for (let i = 0; i < 40; i++) c.move(300 + i * 6, 300 + 60 * Math.sin(i / 5)); c.up(534, 320); c.key('Escape'); }
  else { for (const p of pts) { c.now(c.now() + 900); c.move(...p); c.click(...p); } if (kind === 'path') c.key('Enter'); }
  await ticks();
  const d = J(c.last), r = (out[kind] = { d, name: c.D.nameOf(d) }), n = () => c.list.length, S = c.D.state;
  c.paint();
  c.key('KeyZ', { ctrlKey: true }); await ticks(); r.undo = n(); c.key('KeyY', { ctrlKey: true }); await ticks(); r.redo = [n(), JSON.stringify(c.last.pts) === JSON.stringify(d.pts)];
  c.D.select(d.id); c.key('KeyC', { ctrlKey: true }); c.key('KeyV', { ctrlKey: true }); await ticks(); r.paste = [n(), JSON.stringify(c.last.pts) === JSON.stringify(d.pts), c.last.id !== d.id];
  const nq = chart({ ...o, symbol: 'NQ' }); await nq.open(); nq.key('KeyV', { ctrlKey: true }); await ticks(); r.nq = [nq.last?.type, JSON.stringify(nq.last?.pts) === JSON.stringify(d.pts)];
  const lock = async () => { await c.ui.edit.querySelector('[data-act=lock]').onclick(); await ticks(); }, id = c.last.id;
  c.D.select(id); await lock(); const was = JSON.stringify(c.last.pts); await seen(c);
  const [hx, hy] = c.more.handles(c.last, 1000).at(-1); c.drag([hx, hy], [hx - 60, hy + 40]); await ticks(); r.locked = [c.last.style.locked, S.selected === id, JSON.stringify(c.last.pts) === was]; await lock(); r.unlocked = !c.last.style.locked;
  const tabbed = chart({ ...o, tab: 'tab1' }); await tabbed.open(); tabbed.key('KeyV', { ctrlKey: true }); await ticks(); r.tab = tabbed.last.style.tab;
  // hidden: not drawn, not picked up
  const h = c.last; c.D.select(null); h.style = { ...h.style, hidden: true, locked: false }; for (const x of c.list) if (x.id !== h.id) c.D.state.list.delete(x.id);
  c.paint(); r.hidden = [c.said.length, c.segs.length, c.rects.length];
  h.style.hidden = false; h.style.follow = false; await seen(c); r.shown = c.said.length + c.segs.length + c.rects.length;
  c.ui.edit.querySelector('[data-k=tpl]'); c.D.select(h.id);
  const list = c.ui.edit.querySelector('.tpls'); await list.fire('click', { target: { closest: () => ({ dataset: { act: 'tpl-save' } }) } }); await ticks();
  r.tpl = kept[`draw:${kind}`]; r.warned = [...c.warned, ...nq.warned, ...tabbed.warned];
}
return out;""")
    names = {"frvp": "Range volume profile", "brush": "Brush", "highlight": "Highlighter", "ellipse": "Ellipse", "callout": "Callout", "pitchfork": "Pitchfork", "path": "Path"}
    assert list(got) == list(names)
    for kind, r in got.items():
        d = drawings.clean({k: r["d"][k] for k in ("type", "pts", "style", "alert")}, "x")   # what the page made, the server takes as it is
        assert d["type"] == kind and d["pts"] == r["d"]["pts"] and r["name"] == names[kind], kind
        assert r["undo"] == 0 and r["redo"] == [1, True] and r["paste"] == [2, True, True] and r["nq"] == [kind, True] and r["tab"] == "tab1", kind
        assert r["locked"] == [True, True, True] and r["unlocked"] and r["hidden"] == [0, 0, 0] and r["shown"] > 0 and r["warned"] == [], (kind, r["warned"])


def test_the_first_profile_takes_the_periodic_profiles_rows_and_value_area():
    """Then the last one's look, never whether it goes on, nor Shift at roll."""
    got = run(PROFILE + """
const o = { now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')), answer: (q) => prof(q), pvp: { RowsLayout: 'TicksPerRow', RowSize: 4, ValueAreaPercent: 70.4, ValueAreaMethod: 'AtLeastTarget' } };
const go = async (o, a = 500, b = 700) => { const c = chart(o); await c.open(); c.tool('frvp'); c.drag([a, 300], [b, 300]); await ticks(); const s = c.last.style; return [s.rowsLayout, s.rowSize, s.vaPercent, s.vaMethod, s.color, s.follow, s.rollShift]; };
const before = chart(o).T.ct('2026-12-16T09:00');
return [await go(o), await go({ ...o, pvp: null }), await go({ ...o, store: { 'drawStyle.frvp': JSON.stringify({ rowsLayout: 'rows', rowSize: 50, vaPercent: 68, vaMethod: 'tv', color: '#00ff00' }) } }),
  await go({ ...o, rolledAt: chart(o).T.ct('2026-12-16T10:30') }), await go({ ...o, rolledAt: chart(o).T.ct('2026-12-16T00:30') })];""")
    assert got[0] == ["ticks", 4, 70, "least", "#2962ff", False, True] and got[1] == ["rows", 200, 68, "tv", "#2962ff", False, True]
    assert got[2] == ["rows", 50, 68, "tv", "#00ff00", False, True]
    assert got[3][-1] is False and got[4][-1] is True     # drawn after a roll on bars before it: as charted


# ---- 24: what it asks the server, and when ------------------------------------------------------------------------------------------------------
def test_what_a_profile_asks_and_when():
    got = run(PROFILE + """
const out = {}, short = (c) => c.asked.map((q) => [q.quick === 'true' ? 'quick' : q.have ? 'have' : 'exact', c.T.input(Number(q.start)).slice(11), q.end ? c.T.input(Number(q.end)).slice(11) : 'on']);
const cut = (c) => { const r = short(c); c.asked.length = 0; return r; }, tick = async (c, ms = 3000) => { c.now(c.now() + ms); for (const [f] of c.timers) f(); await seen(c); };
const by = { lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']) };
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], by), d = () => c.D.state.list.get('v');
out.first = cut(c);
await tick(c); await tick(c); out.idle = cut(c);                                                // closed and settled: nothing more
d().style = { ...d().style, color: '#ff0000', profWidth: 20, volMode: 'delta', extendTo: 'edge' }; await seen(c); out.look = cut(c);
d().style = { ...d().style, rowSize: 50 }; await seen(c); out.rows = cut(c);                    // its own numbers on screen: straight to the exact ones
// an edge dragged: estimates until it is let go
c.D.select('v'); const box = () => c.more.box(d(), 1000), sp = c.x(1) - c.x(0);
c.down(box().x1, 700); for (let i = 1; i <= 4; i++) { c.move(box().x1 + 0.7 * sp, 700); await seen(c); } out.dragging = cut(c);
c.up(box().x1, 700); await seen(c); out.letGo = cut(c);
// a failure: said, and asked again after 15 s
let fail = true;
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { ...by, answer: (q) => { if (fail) throw down503(); return prof(q); } });
out.failed = [cut(c).length, c.said.some(([t]) => t === 'profile: the source is down')];
await tick(c, 5000); out.wait = cut(c).length; fail = false; await tick(c, 11000); out.again = [cut(c)[0]?.[0], c.said.some(([t]) => t.startsWith('profile:'))];
// at most two at once; an answer that is no longer wanted is dropped
const held = [];
c = await with_((c) => [0, 1, 2, 3].map((i) => vp(c, `2026-12-16T0${7 + i}:30`, `2026-12-16T1${i % 3}:30`, {}, `v${i}`)).slice(0, 3), { ...by, answer: (q) => new Promise((r) => held.push([q, r])) });
out.atOnce = held.length;
const [q0, r0] = held[0], first = c.D.state.list.get('v0'); first.pts = [{ ...first.pts[0], t: first.pts[0].t + 300000 }, first.pts[1]];   // moved on another device meanwhile
r0(prof(q0)); await seen(c); out.stale = [c.more.box(first, 1000).ans, held.length, c.T.input(Number(held.at(-1)[0].start)).slice(11)];
out.warned = c.warned;
return out;""")
    whole = ["08:30", "11:00"]
    assert got["first"] == [["quick", *whole], ["exact", *whole]] and got["idle"] == [] and got["look"] == [] and got["rows"] == [["exact", *whole]]
    assert got["dragging"] == [["quick", "08:30", f"11:{m:02d}"] for m in (5, 10, 15, 20)] and got["letGo"] == [["exact", "08:30", "11:20"]]
    assert got["failed"] == [1, True] and got["wait"] == 0 and got["again"] == ["quick", False]
    assert got["atOnce"] == 2 and got["stale"][0] is None and got["stale"][1] == 3 and got["warned"] == []


def test_an_open_range_is_asked_every_three_seconds_then_settled():
    got = run(PROFILE + """
const out = {}, tick = async (c, ms = 3000) => { c.now(c.now() + ms); for (const [f] of c.timers) f(); await seen(c); }, n = (c) => { const k = c.asked.length; c.asked.length = 0; return k; };
const words = (c) => c.said.map((x) => x[0]).filter((t) => t.startsWith('to now'));
let end = 0;
const live = (q) => (q.have ? { same: true, sig: q.have } : { ...prof(q), settled: false });
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], { lo: 6800, hi: 6900, now: '2026-12-16T14:59:48', bars: every(5, ['2026-12-16T07:00', '2026-12-16T15:00']), answer: (q) => (end && c.now() >= end ? prof(q) : live(q)) });
c.now(c.t('2026-12-16T14:59') + 48000); end = c.t('2026-12-16T15:00') + 125000;
out.words = words(c); n(c);
const asks = []; for (let k = 0; k < 60; k++) { await tick(c); if (n(c)) asks.push((c.now() - c.t('2026-12-16T15:00')) / 1000); }
out.asks = asks; out.after = words(c);
// goes on: said so; hidden page: nothing asked
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T09:00', { follow: true })], { lo: 6800, hi: 6900, now: '2026-12-16T10:32', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']), answer: live });
out.on = [words(c), c.asked.every((q) => !('end' in q))];
// a range over a day later than the clock's
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-17T15:00')], { lo: 6800, hi: 6900, now: '2026-12-16T10:32', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']), answer: live });
out.day = words(c); out.warned = c.warned;
return out;""")
    assert got["words"] == ["to now, until 15:00"] and got["on"] == [["to now"], True] and got["day"] == ["to now, until Thu 15:00"]
    assert [a for a in got["asks"] if a < 0] == [-9, -6, -3] and [a for a in got["asks"] if 0 <= a < 60] in ([0, 3], [0]) and len([a for a in got["asks"] if a >= 60]) == 1
    assert 125 <= got["asks"][-1] <= 131 and got["after"] == [] and got["warned"] == []


def test_every_open_range_on_the_chart_is_asked_in_its_turn():
    """Two at a time, but not always the same two: with six on the chart, and a server that takes a second to answer, each
    one's numbers keep up. One whose ask failed is asked again after its 15 s, though its last answer was exact. With no
    answer from the server at all it says since when its numbers stand still, not the browser's words."""
    got = run(PROFILE + """
const out = {}, tick = async (c, ms = 3000) => { c.now(c.now() + ms); for (const [f] of c.timers) f(); await seen(c); };
const by = { lo: 6800, hi: 6900, now: '2026-12-16T10:32', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']) };
const six = (c) => [0, 1, 2, 3, 4, 5].map((i) => vp(c, `2026-12-16T0${7 + (i >> 1)}:${i % 2 ? 30 : '05'}`, '2026-12-16T15:00', {}, `v${i}`));
let sold = 1000;
const live = (q) => { const total = sold, sig = `t${total}`; return q.have === sig ? { same: true, sig } : { ...prof(q), settled: false, total, sig }; };
const count = (c) => { const n = {}; for (const q of c.asked) n[q.start] = (n[q.start] || 0) + 1; c.asked.length = 0; return Object.values(n); };
let c = await with_(six, { ...by, answer: live }); count(c);
for (let k = 0; k < 10; k++) { sold += 5; await tick(c); }
out.each = [count(c), c.list.map((d) => sold - c.more.box(d, 1000).ans.total)];
// a slow server: two answers a tick
const held = [];
let slow = false;
const c2 = await with_(six, { ...by, answer: async (q) => { if (slow) await new Promise((r) => held.push(r)); return live(q); } }); count(c2); slow = true;
for (let k = 0; k < 12; k++) { sold += 5; await tick(c2); held.splice(0).forEach((r) => r()); await ticks(); }
out.slow = count(c2);
// one failed ask of a range whose answer is exact
let fail = false;
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], { ...by, answer: (q) => { if (fail) throw down503(); return live(q); } }); count(c);
fail = true; await tick(c); out.failed = [count(c), c.said.some(([t]) => t.includes('the source is down'))];
fail = false; sold += 7; await tick(c, 5000); out.wait = count(c); await tick(c, 11000);
out.back = [count(c), c.said.some(([t]) => t.includes('the source is down')), sold - c.more.box(c.list[0], 1000).ans.total];
// no answer at all: said in words, with the time of the last one
const gone = () => { throw new TypeError('Failed to fetch'); };
let off = false;
const c3 = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], { ...by, answer: (q) => (off ? gone() : live(q)) }), words = (c) => c.said.map((x) => x[0]).filter((t) => /server/.test(t));
await tick(c3); off = true; await tick(c3); out.off = [words(c3), c3.more.box(c3.list[0], 1000).ans.poc]; off = false; await tick(c3, 16000); out.on = words(c3);
const c4 = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], { ...by, answer: gone }); out.never = words(c4);
out.warned = [...c.warned, ...c2.warned, ...c3.warned, ...c4.warned];
return out;""")
    assert got["off"] == [["to now, until 15:00 · not updated since 10:32, the server does not answer"], 6870.25] and got["on"] == [] and got["never"] == ["the server does not answer"]
    assert got["each"] == [[10] * 6, [0] * 6]
    assert len(got["slow"]) == 6 and min(got["slow"]) >= 3 and max(got["slow"]) - min(got["slow"]) <= 1
    assert got["failed"] == [[1], True] and got["wait"] == [] and got["back"] == [[1], False, 0] and got["warned"] == []


def test_a_closed_range_whose_history_comes_later():
    """A stock's history still on its way from Interactive Brokers when it was first counted: asked again until it is
    there, in a replay too. Older days filled in behind a settled range (the chart itself is not told: gapfill.py):
    within a minute or so, from what was stored since."""
    got = run(PROFILE + """
const out = {}, tick = async (c, ms = 3000) => { c.now(c.now() + ms); for (const [f] of c.timers) f(); await seen(c); }, n = (c) => { const k = c.asked.length; c.asked.length = 0; return k; };
const none = { rows: [], poc: null, vah: null, val: null, total: 0 }, words = (c) => c.said.map((x) => x[0]).filter((t) => !/^(POC|VA[HL]) /.test(t)), by = { lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']) };
for (const [name, o] of [['live', { now: '2026-12-17T12:00' }], ['replay', { now: '2026-12-22T14:00', replay: '2026-12-16T12:30' }]]) {
  let there = false;
  const c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { ...by, ...o, ext: { symbol: 'ES', minutes: 'ibkr' },
    answer: (q) => { const a = { ...prof(q), source: 'tiers', ibkr: true, ...(there ? { ib: { state: 'ready' } } : { ...none, ib: { state: 'loading' } }) }; a.sig = String(there); return q.have === a.sig ? { same: true, sig: a.sig } : a; } });
  const first = [n(c), words(c)];
  for (let k = 0; k < 10; k++) await tick(c);
  const loading = n(c);
  there = true; for (let k = 0; k < 4; k++) await tick(c);
  out[name] = [first, loading, words(c), c.more.box(c.list[0], 1000).ans.poc]; n(c);
  for (let k = 0; k < 10; k++) await tick(c);
  out[name].push(n(c), c.warned);
}
let total = 2130;
const c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { ...by, answer: (q) => { const sig = `s${total}`; return q.have === sig ? { same: true, sig } : { ...prof(q), total, sig }; } });
n(c); for (let k = 0; k < 60; k++) await tick(c);
out.quiet = n(c);                                    // three minutes: one a minute
total = 9000; for (let k = 0; k < 21; k++) await tick(c);
out.filled = [c.more.box(c.list[0], 1000).ans.total, c.warned];
return out;""")
    for name in ("live", "replay"):
        first, loading, said, poc, after, warned = got[name]
        assert first[1] == ["no volume stored in this range"] and 2 <= loading <= 4, name
        assert said == [] and poc == 6870.25 and after <= 1 and warned == [], name
    assert 2 <= got["quiet"] <= 3 and got["filled"] == [9000, []]


def test_a_range_from_interactive_brokers_says_so_while_it_is_drawn():
    """What is on screen decides (Post to Discord, an alert's mark), not what the chart's source is by now: from the
    answer drawn, being placed too, until another one takes its place. Hidden, deleted or with nothing in it: no."""
    got = run(PROFILE + """
const out = [], by = { lo: 6800, hi: 6900, now: '2026-12-17T12:00', bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']), ext: { symbol: 'ES', minutes: 'ibkr' } };
let ib = true, held = null;
const c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { ...by, answer: async (q) => { if (held) await new Promise((r) => held.push(r)); return { ...prof(q), source: ib ? 'tiers' : 'chart', ibkr: ib }; } });
out.push(['drawn', c.D.ibkr()]);
c.D.state.hidden = true; out.push(['hidden', c.D.ibkr()]); c.D.state.hidden = false;
c.S.ext.minutes = ''; ib = false; held = []; c.D.barsChanged(); await seen(c);
out.push(['still there while it is counted again', c.D.ibkr(), !!c.more.box(c.list[0], 1000).ans]);
held.splice(0).forEach((r) => r()); held = null; await seen(c);
out.push(['counted again', c.D.ibkr()]);
ib = true; c.S.ext = null; c.D.state.list.clear(); c.tool('frvp'); c.down(300, 300); c.move(500, 300); await seen(c);
out.push(['being placed', c.D.ibkr()]);
c.up(500, 300); await seen(c); out.push(['placed', c.D.ibkr()]);
c.D.state.list.clear(); out.push(['none', c.D.ibkr()]);
const none = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { ...by, answer: (q) => ({ ...prof(q), ibkr: true, rows: [], poc: null, vah: null, val: null }) });
out.push(['nothing in it', none.D.ibkr()]);
return [out, c.warned, chart({ mode: 'without' }).D.ibkr()];""")
    assert [x[1] for x in got[0]] == [True, False, True, False, True, True, False, False] and got[0][2][2] is True
    assert got[1] == [] and got[2] is False


def test_a_replay_asks_once_a_step_for_an_open_range_and_never_for_a_closed_one():
    got = run(PROFILE + """
const out = {}, by = { lo: 6800, hi: 6900, now: '2026-12-22T14:00', replay: '2026-12-16T10:35', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']), answer: (q) => prof(q) };
const more = every(5, ['2026-12-16T10:35', '2026-12-16T11:05']);
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00', {}, 'open'), vp(c, '2026-12-16T08:30', '2026-12-16T09:30', {}, 'closed'), vp(c, '2026-12-16T12:00', '2026-12-16T13:00', {}, 'later')], by);
const clocks = () => { const r = c.asked.map((q) => [c.T.input(Number(q.end)).slice(11), c.T.input(Number(q.until)).slice(11), q.quick === 'true', q.rid]); c.asked.length = 0; return r; };
out.first = clocks();
out.steps = [];
for (const b of more(c.t).slice(0, 3)) { c.S.bars.push(b); c.S.replay.at = b.t + 300000; c.D.replayed(); await seen(c); out.steps.push(clocks()); }
for (const [f] of c.timers) f(); await seen(c); out.paused = clocks();
c.S.replay.at = c.t('2026-12-16T09:00'); c.S.replay.jumps = 2; c.S.bars = c.S.bars.filter((b) => b.t < c.S.replay.at); c.D.barsChanged(); c.paint();
out.jumped = c.more.box(c.D.state.list.get('open'), 1000).ans;          // what was counted after this clock is gone at once
await seen(c); out.back = clocks();
out.said = c.said.map((x) => x[0]).filter((t) => t.startsWith('to now')); out.warned = c.warned;
return out;""")
    assert sorted(got["first"]) == sorted([["15:00", "10:35", True, "r"], ["15:00", "10:35", False, "r"], ["09:30", "10:35", True, "r"], ["09:30", "10:35", False, "r"]])
    assert got["steps"] == [[["15:00", t, False, "r"]] for t in ("10:40", "10:45", "10:50")] and got["paused"] == []
    assert got["jumped"] is None and {x[1] for x in got["back"]} == {"09:00"} and got["said"] == ["to now, until 15:00", "to now, until 09:30"] and got["warned"] == []


def test_a_replays_range_over_inside_the_clocks_minute_is_asked_again_when_that_is_over():
    """Four finished 15-second bars, 10:32:30 to 10:33:30, dragged over with the clock at 10:33:45: what a server says of it
    may not be the last of it yet (its minute's 1-minute bar is not over). Asked once more in the next minute, then never
    again. Before a bar opens past its end each step may bring where price came back, inside the bar it ends in."""
    got = run(PROFILE + """
const out = {}, S15 = (a, z) => every(0.25, [a, z]), at = (q) => [c.T.input(Number(q.end)).slice(11), new Date(Number(q.until)).toISOString().slice(14, 19), q.quick === 'true'], cut = () => { const r = c.asked.map(at); c.asked.length = 0; return r; };
let c = await with_(() => [], { lo: 6800, hi: 6900, spec: '15s', now: '2026-12-22T14:00', replay: '2026-12-16T10:33', bars: S15('2026-12-16T10:15', '2026-12-16T10:33') });
const step = async () => { const b = { ...c.S.bars.at(-1), t: c.S.bars.at(-1).t + 15000 }; c.S.bars.push(b); c.S.replay.at = b.t + 15000; c.D.replayed(); await seen(c); };
for (let i = 0; i < 3; i++) await step();                                   // 10:33:45
const n = c.S.bars.length; c.tool('frvp'); c.drag([c.x(n - 5), 300], [c.x(n - 2), 300]); await seen(c); await ticks();
const d = c.last; out.range = d.pts.map((p) => new Date(p.t).toISOString().slice(14, 19)); out.follow = d.style.follow; out.first = cut();
out.steps = []; for (let i = 0; i < 10; i++) { await step(); out.steps.push(cut()); }
for (let i = 0; i < 5; i++) { c.now(c.now() + 3000); for (const [f] of c.timers) f(); await seen(c); } out.idle = cut();
// on 4h, over at 11:00 in the 09:00 bar: once more when a bar has opened after it
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, spec: '4h', now: '2026-12-22T14:00', replay: '2026-12-16T13:00', bars: every(240, ['2026-12-15T17:00', '2026-12-16T13:00']) });
out.h4 = [cut()]; for (let i = 1; i < 4; i++) { c.S.bars.push({ ...c.S.bars.at(-1), t: c.t('2026-12-16T13:00') + (i - 1) * 4 * 3600e3 }); c.S.replay.at = c.t('2026-12-16T16:00') + (i - 1) * 5 * 3600e3; c.D.replayed(); await seen(c); out.h4.push(cut()); }
out.warned = c.warned;
return out;""")
    end = "10:33"
    assert got["range"] == ["32:30", "33:30"] and got["follow"] is False
    assert [x[:2] for x in got["first"]][-1] == [end, "33:45"] and got["first"][-1][2] is False
    assert got["steps"][0] == [[end, "34:00", False]] and got["steps"][1:] == [[]] * 9 and got["idle"] == []
    assert [x[2] for x in got["h4"][0]] == [True, False] and got["h4"][1] == [["11:00", "00:00", False]] and got["h4"][2:] == [[], []] and got["warned"] == []


def test_its_lines_end_where_price_came_back_and_its_words():
    """Closed on a chart with bars after it: the POC's line runs to the first bar that holds it, VAH's (never touched) to
    the edge with its tag on the axis. After a roll the old contract's bars are read on the new one's prices. What it
    says: selected, its bars, length, volume and where they are from; nothing stored; a chart with no volume."""
    got = run(PROFILE + """
const out = {}, day = every(5, ['2026-12-16T07:00', '2026-12-16T16:00']), flat = (t) => day(t).map((b) => ({ ...b, o: 6855, h: 6856, l: 6854, c: 6855 }));
const back = (t) => flat(t).map((b) => (b.t === t('2026-12-16T13:00') ? { ...b, h: 6871 } : b));
const ends = (c) => Object.fromEntries(c.more.box(c.list[0], 1000).lines.map((l) => [l.name, Math.round((l.end / (c.x(1) - c.x(0)) - 1) * 100) / 100])), tags = (c) => c.D.prim.priceAxisViews().map((v) => v.text());
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, bars: back });
out.touch = [ends(c), c.at('2026-12-16T13:00'), tags(c)];
c.D.select('v'); c.paint(); out.selected = [tags(c), c.said.map((x) => x[0])];
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00', { extendTo: 'edge', showVa: false, labels: false, showPrice: false })], { lo: 6800, hi: 6900, bars: back });
out.edge = [ends(c), tags(c), c.said];
const r = { spread: 15, since: 0, at: c.t('2026-12-16T12:00'), part: true, label: '12-26' };
const old = (t) => flat(t).map((b) => (b.t === t('2026-12-16T11:30') ? { ...b, l: 6855, h: 6856 } : { ...b, l: 6849, h: 6850 }));
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, bars: old, answer: (q) => ({ ...prof(q), roll: r, source: 'mixed', minutes: 12 }) });
c.D.select('v'); c.paint(); out.roll = [ends(c), c.at('2026-12-16T11:30'), c.said.map((x) => x[0]).filter((t) => t.includes('Vol'))];
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, answer: (q) => ({ ...prof(q), rows: [], poc: null, vah: null, val: null, total: 0 }) });
out.none = c.said.map((x) => x[0]);
c.click(c.said[0][1] + 20, 100); await ticks(); out.pick = c.D.state.selected;       // what it says can be clicked: there is nothing else of it
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, volume: false });
out.fred = [c.said.map((x) => x[0]), c.asked.length];
out.tree = [c.more.detail(c.list[0])];
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00', { text: 'balance' })], { lo: 6800, hi: 6900, now: '2026-12-16T10:32', bars: every(5, ['2026-12-16T07:00', '2026-12-16T10:35']) });
out.tree.push(c.more.detail(c.list[0])); out.warned = c.warned;
return out;""")
    ends, i, tags = got["touch"]
    assert ends["poc"] == ends["val"] == i < ends["vah"] and tags == ["6875.00"]     # (that bar goes through VAL too)
    assert sorted(got["selected"][0]) == ["6862.00", "6870.25", "6875.00"] and "30 bars · 2h 30m · Vol 2130 · from trades" in " ".join(got["selected"][1])
    assert list(got["edge"][0]) == ["poc"] and got["edge"][1] == [] and got["edge"][2] == []
    assert got["roll"][0]["poc"] == got["roll"][1] and "from trades, 12 minutes from 1-minute bars · 12-26's part +15.00 at the roll" in " ".join(got["roll"][2])
    assert got["none"] == ["no volume stored in this range"] and got["pick"] == "v" and got["fred"] == [["no volume on this chart"], 0]
    assert got["tree"] == ["Dec 16 08:30 → 11:00", "POC 6870.25 · Dec 16 08:30 → now, until 15:00 · balance"] and got["warned"] == []


# ---- 26: the tools that were there -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["with", "throws"])
def test_the_present_tools_are_as_they_were(how):
    """Each of the 14 drawn, picked up, moved and undone the same with drawtools.js as without it, and with one whose
    start fails."""
    got = run("const HOW = " + json.dumps(how) + """;
const tools = { hline: 1, hray: 1, vline: 1, text: 1, long: 1, short: 1, trend: 2, arrow: 2, rect: 2, fib: 2, prange: 2, drange: 2, channel: 3, fibext: 3 }, at = [[300, 300], [500, 420], [420, 520]];
const go = async (mode) => {
  for (const k of Object.keys(server)) server[k].clear();
  const c = chart({ now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')), mode }), out = [];
  await c.open();
  for (const [t, n] of Object.entries(tools)) {
    c.tool(t); for (const p of at.slice(0, n)) { c.move(...p); c.click(...p); } await ticks();
    const d = J(c.last); c.paint(); c.D.select(null);
    const g = t === 'fibext' ? [450, 520] : [300, 300];   // (its lines start at its last point)
    c.drag(g, [g[0] + 40, g[1] - 20]); await ticks();
    const moved = J(c.last); c.key('KeyZ', { ctrlKey: true }); await ticks();
    out.push([t, d.type, d.pts, d.style, moved.pts, c.list.map((x) => x.pts), c.D.state.tool]);
    for (const x of c.list) c.D.state.list.delete(x.id);
  }
  return [out, c.warned.length, !!c.more];
};
return [await go('without'), await go(HOW)];""")
    (was, w0, m0), (now, w1, m1) = got
    assert [r[0] for r in was] == [r[1] for r in was] and len(was) == 14 and all(r[4] != r[2] for r in was)
    assert m0 is False and m1 is (how == "with") and w0 == 0 and w1 == (how == "throws")
    for a, b in zip(was, now):
        assert a == b, a[0]


def test_price_back_in_the_rest_of_the_bar_a_range_ends_in():
    """08:30 to 15:00, the POC traded again at 15:20, VAL at 15:59, neither since; VAH an evening later. The 13:00 bar of a
    4h chart, the day's bar and the week's hold the range's end and what came after it: no later bar shows that, but the server's stored
    minutes do. The levels end there as on 5m, with no tag on the axis; VAH at the bar that holds it."""
    got = run(PROFILE + """
const back = { '2026-12-16T15:20': [6869, 6871], '2026-12-16T15:55': [6861, 6863], '2026-12-17T18:00': [6874, 6876] }, out = {};
const m5 = (t) => { const hit = Object.fromEntries(Object.entries(back).map(([k, v]) => [t(k), v])), r = [t('2026-12-16T08:30'), t('2026-12-16T15:00')];
  return every(5, eth('2026-12-15', '2026-12-16', '16:00'), eth('2026-12-16', '2026-12-17', '16:00'), eth('2026-12-17', '2026-12-18', '16:00'), eth('2026-12-20', '2026-12-21', '16:00'))(t).map((b) => { const [l, h] = hit[b.t] || (b.t >= r[0] && b.t < r[1] ? [6850, 6890] : [6893, 6894]); return { t: b.t, o: l, c: h, l, h, v: 10 }; }); };
const group = (open) => (t) => { const o = open(t), g = new Map(); for (const b of m5(t)) { const k = o.filter((x) => x <= b.t).at(-1), a = g.get(k); g.set(k, a ? { ...a, h: Math.max(a.h, b.h), l: Math.min(a.l, b.l), c: b.c, v: a.v + b.v } : { ...b, t: k }); } return [...g.values()]; };
const days = ['15', '16', '17', '20'], h4 = (t) => days.flatMap((d) => [0, 4, 8, 12, 16, 20].map((h) => t(`2026-12-${d}T17:00`) + h * 3600e3)), D = (t) => days.map((d) => t(`2026-12-${d}T17:00`)), W = (t) => ['13', '20'].map((d) => t(`2026-12-${d}T17:00`));
for (const [spec, bars] of Object.entries({ '5m': m5, '4h': group(h4), '1D': group(D), '1W': group(W) })) {
  const touch = (c) => ({ poc: c.t('2026-12-16T15:21'), val: c.t('2026-12-16T16:00'), vah: c.t('2026-12-17T18:01') });
  let c; c = await with_((k) => { c = k; return [vp(k, '2026-12-16T08:30', '2026-12-16T15:00')]; }, { lo: 6800, hi: 6900, now: '2026-12-22T12:00', spec, bars, answer: (q) => ({ ...prof(q), touch: touch(c) }) });
  const b = c.more.box(c.list[0], 1000), i = c.at('2026-12-16T15:00');
  out[spec] = [Object.fromEntries(b.lines.map((l) => [l.name, l.end >= 1000 ? 'edge' : l.end <= b.x1 ? 'range' : c.T.input(c.S.bars[Math.round(l.end / (c.x(1) - c.x(0)) - 1)].t)])), c.D.prim.priceAxisViews().map((v) => v.text()), c.warned];
}
// a free-data chart's touch is one of its own bars: the first after the range, not the one before
const c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], { lo: 6800, hi: 6900, ext: { symbol: 'ES' }, bars: (t) => every(5, ['2026-12-16T07:00', '2026-12-16T13:00'])(t).map((b) => (b.t === t('2026-12-16T11:00') ? { ...b, h: 6890 } : b)), answer: (q) => ({ ...prof(q), source: 'chart', touch: { poc: Number(q.end), vah: null, val: null } }) });
out.free = c.T.input(c.S.bars[Math.round(c.more.box(c.list[0], 1000).lines.find((l) => l.name === 'poc').end / (c.x(1) - c.x(0)) - 1)].t);
return out;""")
    assert got["5m"] == [{"poc": "2026-12-16T15:20", "val": "2026-12-16T15:55", "vah": "2026-12-17T18:00"}, [], []]
    assert got["4h"][0] == {"poc": "range", "val": "range", "vah": "2026-12-17T17:00"} and got["1D"][0] == {"poc": "range", "val": "range", "vah": "2026-12-17T17:00"}
    assert got["1W"][0] == dict.fromkeys(("poc", "val", "vah"), "range") and all(got[k][1:] == [[], []] for k in ("4h", "1D", "1W"))
    assert got["free"] == "2026-12-16T11:00"


def test_a_free_data_range_no_bar_of_the_chart_opens_in():
    """09:00 to 10:00 on a D chart of free data, counted from its own bars: none opens in it. That is said, not that no
    volume is stored. Bars without volume, or before what is stored, as before."""
    got = run(PROFILE + """
const none = { rows: [], poc: null, vah: null, val: null, total: 0, source: 'chart' }, out = [], day = (t) => ['14', '15', '16', '17'].map((d) => ({ t: t(`2026-12-${d}T08:30`), o: 1, h: 1, l: 1, c: 1, v: 1 }));
for (const [bars, from, more] of [[day, '2026-12-16T09:00', {}], [every(5, ['2026-12-16T08:30', '2026-12-16T15:00']), '2026-12-16T09:00', {}], [day, '2026-12-10T09:00', { from: chart({}).t('2026-12-14T08:30') }], [day, '2026-12-16T09:00', { source: 'bars' }]]) {
  const c = await with_((c) => [vp(c, from, from.replace('09', '10'))], { lo: 6800, hi: 6900, spec: bars === day ? '1D' : '5m', ext: { symbol: 'ES' }, bars, answer: (q) => ({ ...prof(q), ...none, ...more }) });
  out.push([c.said.map((x) => x[0]), c.warned]);
  if (bars === day) { c.D.select('v'); out.at(-1).push(c.ui.edit.querySelector('[data-f=vpNote]').textContent); }   // in the settings too
}
return out;""")
    says = ["no bar of this chart opens in this range", "no volume stored in this range", "no volume stored in this range: stored history starts Dec 14", "no volume stored in this range"]
    assert [x[2] for x in got if len(x) > 2] == [says[k] for k in (0, 2, 3)] and all(x[1] == [] for x in got)
    assert [x[0] for x in got] == [[says[0]], [says[1]], [], [says[3]]]      # (the third is left of the chart)


def test_a_line_beside_a_level_and_a_callouts_tag():
    """A ray of its own at the POC (the sheet's Line button): the profile's name steps left of the ray's, and the axis
    says the price once. A callout tags what it points at in its box's color (its text's is white)."""
    got = run(PROFILE + """
const out = {};
let c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00', { extendTo: 'edge' })], { lo: 6800, hi: 6900 });
const poc = () => c.said.filter((x) => x[0].startsWith('POC')), tags = () => c.D.prim.priceAxisViews().map((v) => [v.text(), v.backColor()]);
out.before = [poc(), tags().length];
c.D.state.list.set('r', { id: 'r', type: 'hray', pts: [{ t: c.t('2026-12-16T11:00'), p: 6870.25 }], style: { color: '#ff9800', width: 1, text: 'POC Dec 16' }, alert: { on: false } }); c.paint();
out.after = [poc(), tags().length];
c.D.state.list.clear();
c.D.state.list.set('k', { id: 'k', type: 'callout', pts: [{ t: c.t('2026-12-16T11:00'), p: 6860 }, { t: c.t('2026-12-16T12:00'), p: 6880 }], style: { ...c.T.DrawTools.defaults.callout }, alert: { on: false } }); c.D.select('k');
out.callout = tags(); out.warned = c.warned;
return out;""")
    (one,), n = got["before"]
    ours, theirs = sorted(got["after"][0], key=lambda x: x[0] != one[0])
    assert ours[0] == "POC 6870.25" and theirs[0] == "POC Dec 16" and ours[1] <= theirs[1] - 7 * len(theirs[0]) - 8 < one[1] and got["after"][1] == n == 3
    assert got["callout"] == [["6860.00", "#2962ff"]] and got["warned"] == []


def test_a_level_s_line_is_named_after_the_day_it_is_of():
    """The trade date of the range's first bar, not the day its start lies on: a daily bar's is the close of the one
    before (Monday's: Friday 16:00), a whole session's the evening before. From before the bars here: the server's."""
    got = run(PROFILE + """
const out = [], by = { lo: 6800, hi: 6900, answer: (q) => ({ ...prof(q), begun: chart({}).t('2026-12-13T17:00') }) }, D3 = (t) => ['10', '13', '14'].map((d) => ({ t: t(`2026-12-${d}T17:00`), o: 1, h: 1, l: 1, c: 1, v: 1 }));
const m5 = every(5, eth('2026-12-15', '2026-12-16', '16:00'));
for (const [a, b, o] of [['2026-12-11T16:00', '2026-12-14T16:00', { spec: '1D', bars: D3 }], ['2026-12-15T17:00', '2026-12-16T16:00', { bars: m5 }], ['2026-12-16T08:30', '2026-12-16T15:00', { bars: m5 }],
  ['2026-12-11T16:00', '2026-12-16T15:00', { bars: m5 }]]) {
  const c = await with_((c) => [vp(c, a, b)], { ...by, ...o }); c.D.select('v');
  await c.ui.edit.fire('click', { target: { closest: () => ({ dataset: { act: 'lv-line', lv: 'poc' } }) }, preventDefault() {} }); await ticks();
  out.push([c.last.type, c.last.style.text, c.toasts, c.warned]);
}
return out;""")
    for g, day in zip(got, ("Dec 14", "Dec 16", "Dec 16", "Dec 14")):
        assert g == ["hray", f"POC {day}", [f"Line added: POC {day}, 6870.25"], []]


def test_a_range_dragged_over_bars_before_a_roll_sits_on_them():
    """While it is dragged too, not only once it is let go: the estimate is asked for as the bars were charted. Dragged on
    over the roll, it is joined; an estimate of the other kind is not carried over."""
    got = run(PROFILE + """
const o = { now: '2026-12-18T10:32', lo: 6800, hi: 7000, bars: every(5, eth('2026-12-13', '2026-12-14', '16:00'), eth('2026-12-14', '2026-12-15', '16:00')), answer: (q) => { const by = q.roll === 'true' ? 60.25 : 0; return { ...prof(q), poc: 6870.25 + by }; } };
const c = chart({ ...o, rolledAt: chart(o).t('2026-12-14T17:00') }), at = (s) => c.x(c.at(s)), asked = () => { const r = c.asked.map((q) => [q.roll, q.quick === 'true']); c.asked.length = 0; return r; }, poc = () => c.more.box(c.D.state.creating || c.last, 1000).ans?.poc;
await c.open(); c.tool('frvp'); const out = {};
c.down(at('2026-12-14T08:30'), 300); c.move(at('2026-12-14T12:00'), 300); await seen(c); out.dragging = [asked(), poc()];
c.move(at('2026-12-15T09:00'), 300); await seen(c); out.over = [asked(), poc()];
c.move(at('2026-12-14T15:00'), 300); c.up(at('2026-12-14T15:00'), 300); out.letGo = [c.last.style.rollShift, c.more.box(c.last, 1000).ans]; await seen(c); out.then = [asked(), poc()];
out.warned = c.warned;
return out;""")
    assert got["dragging"] == [[["false", True]], 6870.25] and got["over"] == [[["true", True]], 6930.5]
    assert got["letGo"][0] is False and got["letGo"][1] is None and got["then"][0][-1] == ["false", False] and got["then"][1] == 6870.25 and got["warned"] == []


def test_in_a_replay_from_before_the_roll_a_range_sits_on_the_bars():
    """Last week's sessions replayed after a roll: every bar shown is the old contract's, so a range that goes on, one until a
    close still to come and one over start with the shift off, whatever their end. In a replay from after the roll, and live, one that
    goes on is joined."""
    got = run(PROFILE + """
const old = [eth('2026-12-08', '2026-12-09', '16:00'), eth('2026-12-09', '2026-12-10', '10:30')], wk = (t) => ['11-29', '12-06', '12-13'].map((d) => ({ t: t(`2026-${d}T17:00`), o: 6850, h: 6851, l: 6849, c: 6850, v: 10 })), at = '2026-12-14T17:00';
const out = [], cases = [['2026-12-10T10:30', '2026-12-09T08:30', { bars: every(5, ...old) }], ['2026-12-10T10:30', '2026-12-10T08:30', { bars: every(5, ...old) }], ['2026-12-10T10:30', '2026-12-10T08:30', { bars: every(5, ...old), to: '2026-12-10T09:30' }],
  ['2026-12-14T10:30', '2026-12-13T17:00', { bars: wk, spec: '1W' }], ['2026-12-16T10:30', '2026-12-14T08:30', { bars: every(5, eth('2026-12-13', '2026-12-14', '16:00'), eth('2026-12-14', '2026-12-15', '16:00'), eth('2026-12-15', '2026-12-16', '10:30')) }],
  [null, '2026-12-10T08:30', { now: '2026-12-15T10:30', bars: every(5, eth('2026-12-09', '2026-12-10', '16:00'), eth('2026-12-14', '2026-12-15', '10:30')) }]];
for (const [replay, from, o] of cases) {
  const c = await with_(() => [], { now: '2026-12-17T10:00', replay, rolledAt: chart({}).t(at), lo: 6800, hi: 7000, ...o });
  c.tool('frvp'); c.click(c.x(c.at(from)), 300); c.click(c.x(o.to ? c.at(o.to) : c.S.bars.length - 1), 300); await seen(c); await ticks();
  out.push([c.last.style.follow ? 'on' : c.T.input(c.last.pts[1].t), c.last.style.rollShift, [...new Set(c.asked.map((q) => q.roll))], c.warned]);
}
return out;""")
    assert [x[:2] for x in got] == [["on", False], ["2026-12-10T15:00", False], ["2026-12-10T09:35", False], ["2026-12-18T16:00", False], ["on", True], ["on", True]]
    assert all(x[2] == [str(x[1]).lower()] and x[3] == [] for x in got)


def test_a_day_on_a_daily_chart_can_be_seen_and_clicked():
    """A bar is a few pixels wide there: the histogram is as wide as on a range of 175 px, past the range's right edge,
    and picks up a click all over; its POC is named beside it (all three while selected). Days side by side: each keeps to
    its own room, 24 px at least, and a name that would lie on another's is left out. A wide range is as it was, and a width set smaller is kept to."""
    got = run(PROFILE + """
const days = (t) => [8, 9, 10, 13, 14, 15].map((d) => ({ t: t(`2026-12-${String(d).padStart(2, '0')}T17:00`), o: 6850, h: 6851, l: 6849, c: 6850, v: 10 })), out = {};
const by = { lo: 6800, hi: 6900, spec: '1D', now: '2026-12-22T12:00', bars: days, sp: 6, from: -20 }, names = (c) => c.said.map((x) => x[0]).filter((t) => /^(POC|VA[HL]) /.test(t));
const wide = (c, k = 0) => { const b = c.more.box(c.list[k], 1000), r = c.rects.filter((q) => q[0] >= b.x0 - 1 && q[3] < 30); return Math.round(Math.max(...r.map((q) => q[0] + q[2])) - b.x0); };
let c = await with_((c) => [vp(c, '2026-12-14T16:00', '2026-12-15T16:00', { extendPoc: false, extendVa: false })], by), b = c.more.box(c.list[0], 1000);
out.day = [Math.round(b.x1 - b.x0), wide(c), names(c), c.said.find((x) => x[0].startsWith('POC')).slice(1, 4)]; out.x = [b.x0, b.x1];
c.click(b.x0 + 60, Y(6870.25) + 1); await ticks(); out.picked = c.D.state.selected; c.paint(); out.selected = names(c).sort();
c = await with_((c) => [vp(c, '2026-12-14T16:00', '2026-12-15T16:00', { profWidth: 10, side: 'right' })], by); b = c.more.box(c.list[0], 1000);
out.ten = Math.round(b.x1 - Math.min(...c.rects.filter((q) => q[3] < 30).map((q) => q[0])));
c = await with_((c) => [vp(c, '2026-12-14T16:00', '2026-12-15T16:00', { extendPoc: false, extendVa: false })], { ...by, from: -160 }); b = c.more.box(c.list[0], 1000);
out.atEdge = [names(c), c.said.find((x) => x[0].startsWith('POC'))[1] + 7 * 11 <= b.x0];              // no room past it: in front of it
c = await with_((c) => ['10', '13', '14', '15'].map((d, i) => vp(c, `2026-12-${['09', '10', '14', '15'][i]}T16:00`, `2026-12-${['10', '14', '15', '16'][i]}T16:00`, { extendPoc: false, extendVa: false }, `v${i}`)), by);
out.beside = [names(c), c.list.map((_, k) => k).map((k) => { const b = c.more.box(c.list[k], 1000), r = c.rects.filter((q) => Math.abs(q[0] - b.x0) < 1 && q[3] < 30); return Math.round(Math.max(...r.map((q) => q[2]))); })];
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00', { extendPoc: false, extendVa: false })], { lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']) }); b = c.more.box(c.list[0], 1000);
out.usual = [wide(c), Math.round((b.x1 - b.x0) * 0.4), names(c).length]; out.warned = c.warned;
return out;""")
    w, drawn, names, at = got["day"]
    assert w == 6 and drawn == 70 and names == ["POC 6870.25"] and at[0] >= got["x"][0] + 70 and at[2] == "left"
    assert got["picked"] == "v" and got["selected"] == ["POC 6870.25", "VAH 6875.00", "VAL 6862.00"] and got["ten"] == 18
    assert got["atEdge"] == [["POC 6870.25"], True] and got["beside"] == [["POC 6870.25"], [24, 24, 24, 70]]
    assert got["usual"] == [got["usual"][1], got["usual"][1], 3] and got["usual"][1] > 70 and got["warned"] == []


def test_what_it_says_is_clear_of_its_names_over_a_phones_bar():
    """The small bar covers the profile's low end: its words, kept above the bar, go above the VAL's name, not onto it."""
    got = run(PROFILE + """
const out = [], by = { lo: 6855, hi: 6895, now: '2026-12-16T12:00', bars: every(5, ['2026-12-16T07:00', '2026-12-16T12:05']), sp: 15, from: -5.8 };   // the last bar at the pane's right edge, as on a phone
let c;
for (const start of ['08:30', '11:00']) for (const top of [900, 850, 846, 830, 800]) {
  c = await with_((c) => [vp(c, `2026-12-16T${start}`, '2026-12-16T15:00')], by); c.D.select('v');
  c.ui.edit.getBoundingClientRect = () => ({ left: 0, top, right: 1000, bottom: top + 80, width: 1000, height: 80 }); c.paint();
  const wide = (t) => 7 * t.length, box = ([t, x, y, al]) => { const l = al === 'right' ? x - wide(t) : x; return [t, l, l + wide(t), /^(POC|VAH) /.test(t) ? y - 12 : y, /^(POC|VAH) /.test(t) ? y : y + 12]; };
  const b = c.said.map(box), names = b.filter((q) => /^(POC|VA[HL]) /.test(q[0])), words = b.filter((q) => !names.includes(q));
  out.push([words.length, words.filter((w) => names.some((n) => w[1] < n[2] && n[1] < w[2] && w[3] < n[4] && n[3] < w[4])).map((w) => w[0]), Math.max(...words.map((w) => w[4])) <= top]);
}
return [out, c.warned];""")
    assert all(n >= 2 and on == [] and over for n, on, over in got[0]) and got[1] == []


def test_a_light_background_and_the_sides_of_a_split_volume():
    """Its words are outlined in a light color on a light chart. Up/down and delta: the rows outside the value area get
    dim forms of the two colors inside it, so a row's side can be told; with total they are grey again. Ones chosen stay."""
    got = run(PROFILE + """
const out = {}, one = (c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], by = { lo: 6800, hi: 6900 };
for (const [name, bg] of [['dark', '#222222'], ['light', '#ffffff'], ['cream', '#f5f0e1'], ['navy', '#131722']]) { const c = await with_(one, { ...by, bg }); c.D.select('v'); c.paint(); out[name] = [[...new Set(c.inks.map((x) => x[1]))], c.said.find((x) => x[0].includes('Vol'))[4]]; }
const c = await with_(one, by), d = c.list[0], colors = () => [d.style.outColor, d.style.outDownColor], to = (m) => { d.style = { ...d.style, volMode: m }; c.more.edited(d, 'volMode'); return colors(); };
out.modes = [colors(), to('delta'), to('updown'), to('total')];
d.style = { ...d.style, outColor: '#123456' }; out.own = [to('delta'), to('total')];
out.warned = c.warned;
return out;""")
    assert got["dark"] == got["navy"] == [["rgba(13, 17, 23, 0.8)"], "#d1d4dc"] and got["light"] == got["cream"] == [["rgba(255, 255, 255, 0.85)"], "#363a45"]
    grey, delta, split, back = got["modes"]
    assert grey == back == ["#505561", "#404551"] and delta == split
    for a, z in zip(delta, ("#2962ff", "#9c27b0")):      # a hue of its own, dimmer than the one inside
        rgb, inside = [[int(x[i:i + 2], 16) for i in (1, 3, 5)] for x in (a, z)]
        assert rgb.index(max(rgb)) == inside.index(max(inside)) and max(inside) - min(inside) > max(rgb) - min(rgb) >= 50
    assert got["own"] == [["#123456", "#404551"]] * 2 and got["warned"] == []


def test_the_hint_bar_says_where_it_ends_and_how_long_it_is():
    """Its bars and length while it is placed, and while an edge or the whole of it is dragged: over the chart's tables,
    not under them. Never "the last bar", which is something else here. By touch the pitchforks are named."""
    got = run(PROFILE + """
const out = {}, by = { lo: 6800, hi: 6900, bars: every(5, ['2026-12-16T07:00', '2026-12-16T13:00']) }, at = (c, s) => c.x(c.at(s));
let c = await with_(() => [], by); c.tool('frvp'); out.first = c.hint();
c.down(at(c, '2026-12-16T08:30'), 300); out.pressed = c.hint(); c.move(at(c, '2026-12-16T09:40'), 300); out.dragging = c.hint(); await seen(c); out.onChart = c.said.map((x) => x[0]).filter((t) => /bars/.test(t));
c.up(at(c, '2026-12-16T09:40'), 300); out.placed = c.hint(); await ticks();
c.tool('frvp'); c.click(at(c, '2026-12-16T10:00'), 300); c.move(at(c, '2026-12-16T10:25'), 300); out.between = c.hint(); c.key('Escape'); c.key('Escape'); out.gone = c.hint();
c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T11:00')], by); c.D.select('v'); await seen(c);
const b = c.more.box(c.list[0], 1000);
c.down(b.x1, 700); out.held = c.hint(); c.move(at(c, '2026-12-16T11:25'), 700); out.edge = c.hint(); c.up(at(c, '2026-12-16T11:25'), 700); out.let = c.hint(); await seen(c);
c.down(b.x0 + 40, Y(6870)); c.move(b.x0 + 90, Y(6870)); out.body = c.hint(); c.cancel(); out.cancelled = c.hint();
out.fork = [];
for (const e of [{ pointerType: 'mouse' }, { pointerType: 'touch' }]) for (const t of ['pitchfork', 'schiff', 'mschiff', 'channel']) { c.down(5, 995, e); c.up(5, 995, e); c.tool(t); out.fork.push(c.hint()); }
c.tool('select'); out.off = c.hint(); c.down(5, 995, { pointerType: 'touch' }); c.up(5, 995, { pointerType: 'touch' }); c.tool('frvp'); out.touch = c.hint();
out.titles = [c.T.DrawTools.tools.frvp[2]]; out.warned = c.warned;
return out;""")
    N = "Range volume profile: "
    assert got["first"] == N + "drag, or click where it starts and ends" and got["touch"] == N + "drag, or tap where it starts and ends"
    assert got["pressed"] == N + "let go where it ends (1 bar · 5m)" and got["dragging"] == N + "let go where it ends (15 bars · 1h 15m)" and got["onChart"] == []
    assert got["between"] == N + "click where it ends (6 bars · 30m)" and got["placed"] is None and got["gone"] is None
    assert got["held"] is None and got["edge"] == "36 bars · 3h 0m" and got["let"] is None and got["body"] == "36 bars · 3h 0m" and got["cancelled"] is None
    names = ["Pitchfork", "Schiff pitchfork", "Modified Schiff pitchfork"]
    assert got["fork"] == [None] * 4 + [f"{n}: tap three points" for n in names] + [None] and got["off"] is None
    assert "last" not in got["titles"][0] and got["warned"] == []


def test_the_sheets_prices_have_names_and_the_small_bars_list_short_words():
    got = run(PROFILE + """
const out = {}, by = { lo: 6800, hi: 6900, now: '2026-12-16T10:32', bars: every(5, eth('2026-12-15', '2026-12-16', '10:35')) };
const c = await with_((c) => [vp(c, '2026-12-16T08:30', '2026-12-16T15:00')], by), ed = c.ui.edit, list = () => ed.querySelector('[data-f=vpTo]').querySelector('select').children.map((o) => o.text);
c.D.select('v'); out.pc = list();
out.names = ['vpPoc', 'vpVah', 'vpVal'].map((f) => ed.querySelector(`[data-f=${f}]`).querySelector('output').textContent);
c.el.clientWidth = 390; c.D.select(null); c.D.select('v'); out.phone = list();
c.D.state.full = true; c.more.edit(c.list[0]); out.sheet = list(); c.D.state.full = false;
c.list[0].pts[1].t = c.t('2026-12-16T10:00'); c.more.edit(c.list[0]); out.over = list();
c.list[0].pts[0].t = c.t('2026-12-15T18:00'); c.list[0].pts[1].t = c.t('2026-12-15T22:00'); c.more.edit(c.list[0]); out.night = list().at(-1);
// a path being placed: its moving point still on the last one
c.D.select(null); c.D.state.list.clear(); c.tool('path'); const tags = () => c.D.prim.priceAxisViews().map((v) => v.text());
c.click(200, 300); out.tags = [tags()]; c.now(c.now() + 1000); c.click(300, 400); out.tags.push(tags()); c.move(400, 500); out.tags.push(tags());
out.warned = c.warned;
return out;""")
    assert got["names"] == ["POC 6870.25", "VAH 6875.00", "VAL 6862.00"]
    long = ["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends at the last bar"]
    assert got["pc"] == got["sheet"] == long and got["phone"] == ["Until 15:00", "Until 16:00", "With new bars", "At the last bar"]
    assert got["over"] == ["Until 15:00", "Until 16:00", "With new bars", "Ends 10:00"] and got["night"] == "Dec 15 22:00"
    a, b, c = got["tags"]
    assert len(a) == 1 and len(b) == 2 and b[0] == a[0] and len(c) == 3 and c[:2] == b and got["warned"] == []
