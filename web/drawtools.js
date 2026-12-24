'use strict';
/* The newer drawing tools, beside drawings.js's own: the range volume profile, brush, highlighter, ellipse, callout,
   pitchforks, path, and the ray and extended line (trend lines that start extended). And the tool column's two forms:
   every tool a button of its own where the column is tall enough, else one button a group (its list behind it).

   DrawTools: names, icons and groups, and fn, the rules that need no page (tests run them alone). createDrawTools(k) is
   called by createDrawings with what it hands over; what it returns are the hooks drawings.js calls (`more`). Each of
   them catches its own errors, so a fault here never stops the other tools or the chart.

   A range volume profile keeps two times, its start and its end (exclusive), so it is of the same bars on every
   timeframe. Its numbers are the server's (chartsrv/range_vp.py, GET /api/range-profile), asked for as it is drawn:
   an estimate from 1-minute bars first, then the trades counted. "Open": its end is still to come (it goes on with new
   bars, or until a close later today). "The clock": now, or in bar replay the replay's time. */

const DrawTools = (() => {
  const NAMES = { frvp: 'Range volume profile', brush: 'Brush', highlight: 'Highlighter', ellipse: 'Ellipse', callout: 'Callout',
    pitchfork: 'Pitchfork', path: 'Path' };
  // Tools that place another tool's drawing, starting this way
  const FORMS = {
    trend: { type: 'trend', style: { extendLeft: false, extendRight: false } },   // (never the last ray's extension)
    ray: { type: 'trend', style: { extendLeft: false, extendRight: true } },
    xline: { type: 'trend', style: { extendLeft: true, extendRight: true } },
    pitchfork: { type: 'pitchfork', style: { fork: 'andrews' } },
    schiff: { type: 'pitchfork', style: { fork: 'schiff' } },
    mschiff: { type: 'pitchfork', style: { fork: 'mschiff' } },
  };
  const FORKS = { andrews: 'Pitchfork', schiff: 'Schiff pitchfork', mschiff: 'Modified Schiff pitchfork' };
  const DEFAULTS = {
    frvp: { volMode: 'total', rowsLayout: 'rows', rowSize: 200, vaPercent: 68, vaMethod: 'tv', data: 'auto', rollShift: true, follow: false,
      color: '#2962ff', outColor: '#505561', downColor: '#9c27b0', outDownColor: '#404551', fillOpacity: 60, profWidth: 40, side: 'left', behind: true,
      showPoc: true, pocColor: '#ff9800', showVa: true, vaColor: '#5b9cf6', width: 1, dash: 'solid', extendPoc: true, extendVa: true, extendTo: 'touch',
      labels: true, showPrice: true, text: '' },
    brush: { color: '#2962ff', width: 2, dash: 'solid' },
    highlight: { color: '#f5d04a', thick: 14, fillOpacity: 35 },
    ellipse: { color: '#9c27b0', width: 1, dash: 'solid', fill: '#9c27b0', fillOpacity: 15, text: '' },
    callout: { color: '#ffffff', fill: '#2962ff', fillOpacity: 90, fontSize: 14, text: 'Text' },
    pitchfork: { color: '#2962ff', midColor: '#f23645', width: 1, dash: 'solid', levels: [0.5, 1], fillOpacity: 8, fork: 'andrews' },
    path: { color: '#2962ff', width: 2, dash: 'solid', arrowEnd: true, text: '' },
  };
  const PLACED = { ellipse: 2, callout: 2, pitchfork: 3, frvp: 2 };   // points (a stroke and a path: as many as are drawn)
  const LIMITS = { thick: [4, 60], rowSize: [1, 5000], vaPercent: [1, 100], profWidth: [1, 100] };   // chartsrv/drawings.py

  // Every tool of the column: its name, its key, and (the newer ones') its button's title and icon
  const TOOLS = {
    hline: ['Horizontal line', 'Alt+H'], hray: ['Horizontal ray', 'Alt+J'], vline: ['Vertical line', 'Alt+V'],
    trend: ['Trend line', 'Alt+T'],
    ray: ['Ray', '', 'Ray: click and click, or drag; it goes on past the second point', '<path d="M6.2 13.6l4-4M13 6.7L18 2.5"/><circle cx="4.8" cy="15" r="1.9"/><circle cx="11.6" cy="8.2" r="1.9"/>'],
    xline: ['Extended line', '', 'Extended line: click and click, or drag; it goes on both ways', '<path d="M1.5 17.5l3.2-2.8M7.6 12.1l4.8-4.2M15.3 5.3l3.2-2.8"/><circle cx="6.1" cy="13.4" r="1.9"/><circle cx="13.9" cy="6.6" r="1.9"/>'],
    arrow: ['Arrow', ''], channel: ['Parallel channel', ''],
    pitchfork: ['Pitchfork', '', 'Pitchfork: three clicks (start, then the high and the low)', '<path d="M2 10h16M8 4h10M8 16h10M8 4v12"/>'],
    schiff: ['Schiff pitchfork', '', 'Schiff pitchfork: three clicks; its middle line starts halfway up in price', '<path d="M2 15.5L8 10h10M8 4h10M8 16h10M8 4v12"/>'],
    mschiff: ['Modified Schiff pitchfork', '', 'Modified Schiff pitchfork: three clicks; its middle line starts halfway in time and price', '<path d="M5 13L8 10h10M8 4h10M8 16h10M8 4v12M2 15.7v.1"/>'],
    fib: ['Fib retracement', 'Alt+F'], fibext: ['Fib extension', ''],
    rect: ['Rectangle', 'Alt+Shift+R'],
    ellipse: ['Ellipse', '', 'Ellipse: corner to corner, click and click or drag', '<ellipse cx="10" cy="10" rx="8" ry="5.5"/>'],
    path: ['Path', '', 'Path: click each point, double-click to end', '<path d="M3 15.5L7.5 7l4.5 5.5L16.5 4M12.6 5.2L16.5 4l1 3.9"/>'],
    brush: ['Brush', '', 'Brush: draw freehand', '<path d="M17.5 2.5c-3 1.7-6.4 5-8.2 7.9l1.9 1.9c2.8-1.9 5.6-5.8 6.3-9.8zM8 12c-2.4-.5-3.6 1-3.8 2.7-.1 1.2-.7 1.9-1.9 2.2 2.6 1.3 6.6.8 7.4-2.6"/>'],
    highlight: ['Highlighter', '', 'Highlighter: draw freehand', '<path d="M4 13.5C6.5 6.5 9 6.5 10.5 10s4 3 5.5-3.5" stroke-width="5.5" opacity=".6"/>'],
    frvp: ['Range volume profile', 'Alt+P', 'Range volume profile (Alt+P): drag across the bars, or click where it starts and ends', '<path d="M3 2v16M3 5h6M3 8.3h11M3 11.6h8M3 14.9h4"/><path d="M17.5 2v16" stroke-dasharray="1.6 2.6"/>'],
    long: ['Long position', ''], short: ['Short position', ''],
    measure: ['Measure', 'Shift+drag'], prange: ['Price range', ''], drange: ['Date range', ''],
    text: ['Text', ''],
    callout: ['Callout', '', 'Callout: click what it points at, then where the text goes', '<path d="M3 3.5h14v9H9.5L5.5 17v-4.5H3zM6 6.7h8M6 9.4h5"/>'],
  };
  const GROUPS = [
    { id: 'levels', name: 'Horizontal and vertical lines', tools: ['hline', 'hray', 'vline'] },
    { id: 'lines', name: 'Trend lines', tools: ['trend', 'ray', 'xline', 'arrow', 'channel', 'pitchfork', 'schiff', 'mschiff'] },
    { id: 'fibs', name: 'Fibs', tools: ['fib', 'fibext'] },
    { id: 'shapes', name: 'Shapes', tools: ['rect', 'ellipse', 'path', 'brush', 'highlight'] },
    { id: 'frvp', name: 'Range volume profile', tools: ['frvp'] },
    { id: 'positions', name: 'Positions', tools: ['long', 'short'] },
    { id: 'measure', name: 'Measure', tools: ['measure', 'prange', 'drange'] },
    { id: 'text', name: 'Text', tools: ['text', 'callout'] },
  ];

  // ---- a range's times ------------------------------------------------------------------------------------------------
  // B, the chart as these rules read it: n bars; t(i) when bar i opens (bars that share a ms told apart, drawings.js);
  // close(i) when it is complete; session(i) {day, end, rth: [open, close] | null}; toL(ms) a time's place in bars;
  // cal (a D, W or M chart), time (its bars are of a length), clock.
  const at = (B, l) => Math.max(0, Math.min(B.n - 1, Math.round(l)));
  function endOf(B, i) {   // when bar i ends: the next one's open, or its own close if that comes first
    const end = Math.min(i + 1 < B.n ? B.t(i + 1) : Infinity, B.close(i));
    return end > B.t(i) ? end : i + 1 < B.n ? B.t(i + 1) : B.t(i) + 60e3;   // (a bar stamped past its session's close)
  }
  // A daily or longer bar is stamped at the open of the day it counts toward, after part of its own trades when a
  // holiday's short session is in it (MLK Day's in Tuesday's): from the close of the bar before, all of it is there.
  const startOf = (B, i) => (B.cal && i > 0 ? endOf(B, i - 1) : B.t(i));
  function ahead(B) {   // the closes still to come, soonest first: [the regular close, the session's]
    const z = B.n - 1;
    if (B.cal) { const end = B.close(z); return B.clock < end ? [end] : []; }
    const s = B.session(z);
    if (B.clock >= s.end) return [];   // over: asked of the session, not of the last bar (a quiet market, a replay's step)
    return s.rth && B.clock < s.rth[1] && s.rth[1] < s.end ? [s.rth[1], s.end] : [s.end];
  }
  // Where a range from `start` (in bar a; null: before the bars here) ends when it is let go at place l.
  function endAt(B, a, start, l) {
    const z = B.n - 1, i = Math.round(l), near = ahead(B);
    if (i < z) return { end: endOf(B, Math.max(0, i)), follow: false };
    if (!near.length && i === z) return { end: endOf(B, z), follow: false };
    const on = { end: Math.max(B.clock, start + 1), follow: true };
    if (!near.length || a == null) return on;
    if (B.cal) return a === z ? { end: near[0], follow: false } : on;
    const s = B.session(z);
    if (B.session(a).day !== s.day) return on;   // from an earlier session: it goes on
    const mid = (start + endOf(B, a)) / 2;       // begun in the regular hours: to their close
    return { end: s.rth && mid >= s.rth[0] && mid < s.rth[1] ? near[0] : near[near.length - 1], follow: false };
  }
  function rangeEnds(B, l0, l1) {   // placed from l0 to l1, either way round
    const a = at(B, Math.min(l0, l1)), start = startOf(B, a);
    return { start, ...endAt(B, a, start, Math.max(l0, l1)) };
  }
  function holding(B, t) {   // the bar a time is in, or null before the first one here (past the last: the last)
    if (!B.n || t < startOf(B, 0)) return null;
    let i = Math.min(B.n - 1, Math.max(0, Math.floor(B.toL(t) + 1e-9)));
    while (i > 0 && B.t(i) > t) i--;
    while (i < B.n - 1 && t >= endOf(B, i)) i++;
    return i;
  }
  // A time's place in bars as a range's edge: bar i is drawn from i - 0.5 to i + 0.5. right: its end (open: with the last bar).
  function edgeL(B, t, right = false, open = false) {
    if (right) {
      if (open) return B.n - 0.5;
      const l = B.toL(t), j = Math.min(B.n - 1, Math.ceil(l - 1e-9) - 1);
      return j < 0 ? l - 0.5 : B.cal || t >= endOf(B, j) ? j + 0.5 : Math.min(l, B.n) - 0.5;
    }
    const l = B.toL(t);
    if (l < 0) return l - 0.5;
    const j = Math.min(B.n - 1, Math.floor(l + 1e-9));
    return t >= endOf(B, j) ? j + 0.5 : B.cal ? j - 0.5 : l - 0.5;
  }

  // ---- shapes ------------------------------------------------------------------------------------------------------------
  // Ramer-Douglas-Peucker: which of the points [[x, y], ...] a line within tol px of all of them needs; the tolerance
  // raised until at most `most` are left. Gives their indexes.
  function simplify(px, tol = 0.75, most = 400) {
    for (;; tol *= 1.5) {
      const keep = new Uint8Array(px.length), stack = [[0, px.length - 1]];
      keep[0] = keep[px.length - 1] = 1;
      while (stack.length) {
        const [a, b] = stack.pop();
        let far = 0, k = -1;
        for (let i = a + 1; i < b; i++) {
          const d = segDist(px[i][0], px[i][1], px[a][0], px[a][1], px[b][0], px[b][1]);
          if (d > far) { far = d; k = i; }
        }
        if (far > tol) { keep[k] = 1; stack.push([a, k], [k, b]); }
      }
      const out = [];
      for (let i = 0; i < px.length; i++) if (keep[i]) out.push(i);
      if (out.length <= most) return out;
    }
  }
  // A pitchfork's lines on screen, from its three points {x, y}: {mid: [from, to], sides: [[k, [from, to], [from, to]], ...]}
  // (each level's line on B's side and on C's), to the edge of a W x H pane; null when it points nowhere.
  function fork(A, B, C, kind, levels, W, H) {
    const M = { x: (B.x + C.x) / 2, y: (B.y + C.y) / 2 };
    const O = kind === 'schiff' ? { x: A.x, y: (A.y + B.y) / 2 } : kind === 'mschiff' ? { x: (A.x + B.x) / 2, y: (A.y + B.y) / 2 } : A;
    const vx = M.x - O.x, vy = M.y - O.y;
    if (!vx && !vy) return null;
    const run = (p) => (vx ? { x: vx > 0 ? W : 0, y: p.y + (((vx > 0 ? W : 0) - p.x) / vx) * vy } : { x: p.x, y: vy > 0 ? H : 0 });
    const ks = [...new Set((levels || []).filter((k) => k > 0))].sort((a, b) => a - b);
    const from = (k, P) => { const p = { x: M.x + k * (P.x - M.x), y: M.y + k * (P.y - M.y) }; return [p, run(p)]; };
    return { mid: [O, run(M)], at: M, sides: ks.map((k) => [k, from(k, B), from(k, C)]) };
  }
  // A callout's pointer: a triangle from the box {x, y, w, h} to the tip, [base, base, tip]; null with the tip inside the box.
  function calloutPointer(b, tip) {
    if (tip.x >= b.x && tip.x <= b.x + b.w && tip.y >= b.y && tip.y <= b.y + b.h) return null;
    const cx = b.x + b.w / 2, cy = b.y + b.h / 2, dx = tip.x - cx, dy = tip.y - cy;
    const clamp = (v, lo, hi) => (hi < lo ? (lo + hi) / 2 : Math.max(lo, Math.min(hi, v)));
    if (Math.abs(dy) * b.w >= Math.abs(dx) * b.h) {   // through its top or bottom
      const y = dy > 0 ? b.y + b.h : b.y, x = clamp(cx + (dx * (b.h / 2)) / Math.abs(dy), b.x + 10, b.x + b.w - 10);
      return [{ x: x - 6, y }, { x: x + 6, y }, tip];
    }
    const x = dx > 0 ? b.x + b.w : b.x, y = clamp(cy + (dy * (b.w / 2)) / Math.abs(dx), b.y + 10, b.y + b.h - 10);
    return [{ x, y: y - 6 }, { x, y: y + 6 }, tip];
  }

  const icon = (t) => `<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${TOOLS[t][3]}</svg>`;
  return { names: NAMES, tools: TOOLS, forms: FORMS, forks: FORKS, defaults: DEFAULTS, groups: GROUPS, icon, placed: PLACED, limits: LIMITS,
    fn: { at, endOf, startOf, ahead, endAt, rangeEnds, holding, edgeL, simplify, fork, calloutPointer } };
})();
Object.assign(DRAW_DEFAULTS, DrawTools.defaults);
Object.assign(POINTS, DrawTools.placed);
Object.assign(NUM_LIMITS, DrawTools.limits);

function createDrawTools(k) {
  const { D, env, X, Y, ts, prim, FIELDS, TOOL_NAMES, PT_NAMES } = k, F = DrawTools.fn;
  const guard = (fn, other) => (...a) => { try { return fn(...a); } catch (e) { console.warn('drawtools', e); return other; } };
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const FONT = '12px system-ui, -apple-system, Segoe UI, sans-serif';
  const own = (type) => type in DrawTools.names;
  const lastStyle = (type) => ({ ...DrawTools.defaults[type], ...k.lastStyle(type) });
  Object.assign(TOOL_NAMES, DrawTools.names);
  Object.assign(PT_NAMES, { ellipse: ['First corner', 'Second corner'], callout: ['Points at', 'Text box'], pitchfork: ['Start', 'First side', 'Second side'] });
  Object.assign(FIELDS, {
    brush: ['color', 'width', 'dash'],
    highlight: ['color', 'thick', 'fillOpacity'],
    ellipse: ['color', 'width', 'dash', 'fill', 'fillOpacity', 'text'],
    callout: ['lines', 'color', 'fontSize', 'fill', 'fillOpacity'],
    pitchfork: ['fork', 'color', 'midColor', 'width', 'dash', 'levels', 'fillOpacity'],
    path: ['color', 'width', 'dash', 'arrowEnd', 'text'],
    // its own rows, in their own order (vpRows): not the ones the other tools share
    frvp: ['vpFrom', 'vpTo', 'vpToAt', 'vpH1', 'vpMode', 'vpHint', 'vpRows', 'vpVa', 'vpData', 'vpRoll', 'vpNote', 'vpH2', 'vpColor', 'vpOut', 'vpDown', 'vpDownOut', 'vpFill', 'vpWide',
      'vpSide', 'vpH3', 'vpPoc', 'vpVah', 'vpVal', 'vpExt', 'vpExtTo', 'vpLabels', 'vpLine', 'vpText'],
  });
  // The last press on the page: its pointer (a mouse or a finger), for what a click can't say in every browser
  const press = { type: 'mouse' };
  window.addEventListener('pointerdown', (e) => { press.type = e.pointerType || 'mouse'; }, true);

  // ---- the chart as DrawTools.fn reads it -------------------------------------------------------------------------------
  function now() {
    const bars = env.bars(), n = bars.length, v = env.view?.() || { time: true, volume: true };
    // (live: never before the last bar's open, on a device whose clock runs behind the server's)
    return { bars, n, v, cal: !!v.cal, time: v.time !== false, clock: v.replay ? v.replay.at : Math.max(Date.now(), n ? bars[n - 1].t : 0),
      t: (i) => (v.time === false ? k.logicalToTime(i) : bars[i].t), close: (i) => env.barClose?.(i) ?? Infinity,
      session: (i) => env.session?.(i) || { day: '', end: Infinity, rth: null }, toL: k.timeToLogical };
  }
  const isOpen = (d, B) => !!d.style.follow || d.pts[1].t > B.clock;
  const moving = (d) => D.creating === d || (D.drag?.id === d.id && D.drag.moved);   // being placed or dragged
  const endBar = (B, t) => Math.max(0, Math.min(B.n - 1, Math.ceil(B.toL(t) - 1e-9) - 1));   // the last bar of a range ending at t
  const lastEnd = (B) => (B.time ? F.endOf(B, B.n - 1) : B.clock);   // "at the last bar": whole on a time chart
  const paneW = () => env.el.clientWidth - (env.chart.priceScale('right').width() || 0);
  const sameDay = (a, b) => ax.day.format(a) === ax.day.format(b);
  const md = (t) => ax.md.format(t).replace(',', '');   // "Dec 18 08:30"
  const hm = (t, B) => (sameDay(t, B.clock) ? ax.hm : ax.wkHm).format(t);

  // ---- the range volume profile's answers (GET /api/range-profile) ----------------------------------------------------------
  // Asked for by drawing one on screen. An answer is for a key: the window, the settings, the history (epoch) and, in a
  // replay, the clock's minute while that can still change it (steps). `where` is the window alone: the answer held is
  // still drawn while only the clock or a setting moved on, never over another window (nor, after a replay's jump back,
  // from after its clock).
  const res = new Map();     // drawing id -> { ans, key, where, view, good, busy, asked, err, off, errKey, retry, lastBar }
  const queue = new Set();   // ids waiting to be asked, the longest waiting first
  let epoch = 0, out = 0, drawn = new Set();   // drawn: the ranges in the last paint
  let named = [];            // where this paint wrote the ranges' level names: {top, left, right}
  const memos = new Map();   // drawing id -> what its levels' touches were checked on (studies.js pvpTouches)
  const viewOf = (B) => `${env.symbol()}|${!!B.v.rth}|${B.v.replay ? B.v.replay.jumps : ''}|${B.v.ext ? B.v.spec : ''}`;
  const whereOf = (d, B) => `${viewOf(B)}|${d.pts[0].t}|${d.style.follow ? 'on' : d.pts[1].t}`;
  // Whether a replay's step can bring more to a range: an open one; one over inside the clock's minute (the server counts
  // that minute's 1-minute bar when it is over); one no bar opens after yet (price may be back in the rest of its last).
  const steps = (d, B) => isOpen(d, B) || Math.floor(B.clock / 60e3) * 60e3 < d.pts[1].t || B.bars[B.n - 1]?.t < d.pts[1].t;
  function keyOf(d, B) {
    const s = d.style;
    return [whereOf(d, B), s.rowsLayout, s.rowSize, s.vaPercent, s.vaMethod, s.data, s.rollShift !== false, epoch,
      B.v.replay && steps(d, B) ? Math.floor(B.clock / 60e3) : ''].join('|');
  }
  const drawing = (id) => (id === '_new' ? D.creating : D.list.get(id));
  // The answer to draw: this window's; while an edge is being dragged the last one that came, a bar or two behind it
  function answer(d, B) {
    const R = res.get(d.id);
    return R?.ans && (R.where === whereOf(d, B) || (moving(d) && R.view === viewOf(B))) ? R.ans : null;
  }
  function want(d, B) {
    if (!B.v.volume) return;   // a FRED series, a formula: nothing to ask for
    let R = res.get(d.id);
    if (!R) res.set(d.id, (R = {}));
    const key = keyOf(d, B);
    if (R.busy || (R.key === key && (R.ans.exact || moving(d))) || (R.errKey === key && Date.now() < R.retry)) return;
    queue.add(d.id);
    pump();
  }
  function pump() {   // at most two at once, one a drawing
    while (out < 2 && queue.size) {
      const id = queue.values().next().value, d = drawing(id);
      queue.delete(id);
      if (d?.type === 'frvp' && !res.get(id)?.busy) ask(id, d);
    }
  }
  async function ask(id, d) {
    const B = now(), s = d.style, key = keyOf(d, B), where = whereOf(d, B), view = viewOf(B);
    const R = res.get(id) || res.set(id, {}).get(id), again = !!R.ans?.exact && R.key === key;   // again: the same thing once more
    const q = new URLSearchParams({ symbol: env.symbol(), start: d.pts[0].t, layout: s.rowsLayout || 'rows', size: s.rowSize || 200, va: s.vaPercent || 68, method: s.vaMethod || 'tv',
      data: s.data || 'auto', rth: !!B.v.rth, roll: s.rollShift !== false });
    if (!s.follow) q.set('end', d.pts[1].t);
    if (B.v.replay) { q.set('until', Math.round(B.clock)); q.set('rid', B.v.replay.rid); }
    if (B.v.ext) q.set('spec', B.v.spec);
    if (again) q.set('have', R.ans.sig);
    // an estimate first, unless this window's own numbers are on screen already (or its estimate is: now the exact ones)
    else if (R.key !== key && !(R.ans?.exact && R.where === where)) q.set('quick', 'true');
    out += 1;
    R.busy = true;
    R.asked = Date.now();
    R.lastBar = B.bars[B.n - 1]?.t;
    let changed = true;
    try {
      const ans = await env.api('GET', `/api/range-profile?${q}`);
      const cur = drawing(id) || (id === '_new' ? null : undefined), C = now();
      if (cur && view === viewOf(C) && (keyOf(cur, C) === key || moving(cur))) {   // still what is wanted
        if (ans.same) changed = !!R.err;
        else Object.assign(R, { ans, key, where, view });
        R.err = R.errKey = null;
        R.good = Date.now();
      }
    } catch (e) {
      Object.assign(R, { err: e.message || 'no answer', off: e.status == null, errKey: key, retry: Date.now() + 15e3 });   // off: no answer at all
    } finally {
      out -= 1;
      R.busy = false;
      if (changed) prim.update();   // drawn again: asked again there when it is not (yet) the exact answer wanted
      pump();
    }
  }
  // Every 3 seconds, the ranges on screen that are due, each in its turn (pump): an open one (a free-data chart's every
  // 30 s and on a new bar); one that is over once its end has passed, 2 minutes after that, when its last trades are in and
  // its answer is settled, and from then on once a minute: older days can still come in behind it, and the server does not
  // tell the charts of those. While a stock's history is on its way from Interactive Brokers: every 9 s. In a replay the
  // steps ask, while they can bring more (keyOf). One that failed: again after its 15 s.
  const COMING = ['loading', 'slow', 'paced'];   // ib_history.status
  function tick() {
    if (document.visibilityState !== 'visible') return;
    for (const id of [...res.keys()]) if (id !== '_new' && !D.list.has(id)) { res.delete(id); memos.delete(id); }
    const B = now(), t = Date.now();
    for (const id of drawn) {
      const d = D.list.get(id), R = res.get(id);
      if (!d || !R || R.busy || (D.drag?.id === id && D.drag.moved)) continue;
      if (R.err) { if (t >= R.retry) queue.add(id); continue; }
      if (!R.ans?.exact || R.key !== keyOf(d, B)) continue;   // (asked for as it is drawn)
      const end = d.pts[1].t, since = t - R.asked;
      if ((R.ans.settled && since >= 60e3) || (COMING.includes(R.ans.ib?.state) && since >= 9e3) || (!B.v.replay && (isOpen(d, B)
        ? !B.v.ext || since >= 30e3 || R.lastBar !== B.bars[B.n - 1]?.t : !R.ans.settled && (R.asked < end || (t >= end + 125e3 && since >= 30e3))))) queue.add(id);
    }
    pump();
  }
  setInterval(guard(tick), 3000);

  // Whether a range drawn here was counted from Interactive Brokers' bars: the chart is then theirs to keep private (app.js
  // chartOwnIbkr), whatever its source is by now. By the answer drawn, until another one takes its place.
  function ibkr() {
    if (D.hidden) return false;
    const B = now(), its = (d) => { const a = d.type === 'frvp' && answer(d, B); return !!a && !!a.ibkr && a.rows.length > 0; };
    return (!!D.creating && its(D.creating)) || [...D.list.values()].some((d) => k.shown(d) && its(d));
  }

  // ---- where a range is on screen ----------------------------------------------------------------------------------------
  function touched(d, ans, B) {   // where price first came back to each level after a range that is over: {poc: {i} | {t}, ...}
    const end = d.pts[1].t, bars = B.bars;
    if (!B.v.replay && B.clock < end + 120e3) return {};
    let m = memos.get(d.id);
    if (!m || m.bars !== bars || m.first !== bars[0]?.t || B.n < m.n) memos.set(d.id, (m = { bars, first: bars[0]?.t, memo: new Map() }));
    m.n = B.n;
    const r = ans.roll, up = (i) => (r && bars[i].t >= r.since && bars[i].t < r.at ? r.spread : 0);   // the old contract's bars on the new one's prices, as the levels are
    const got = { ...pvpTouches([{ start: d.id, closed: true, last: end, rows: ans.rows, poc: ans.poc, vah: ans.vah, val: ans.val, touch: ans.touch }], bars,
      (i) => [bars[i].l + up(i), bars[i].h + up(i)], m.memo).get(d.id) };
    // Price back in the rest of the bar it ends in (08:30 to 15:00 on a 4h or D chart): no bar after it shows that, the
    // server's stored minutes do. (A free-data chart's touch is one of these same bars.)
    if (end > bars[0].t && ans.source !== 'chart') {
      const i = endBar(B, end), over = F.endOf(B, i);
      for (const name of ['poc', 'vah', 'val']) if (ans.touch?.[name] > end && ans.touch[name] <= over) got[name] = { i };
    }
    return got;
  }
  // {x0, x1: its box; open; ans; lines: [{name, price, color, end}]}, or null where nothing of it is on screen
  function box(d, W, B = now()) {
    const start = d.pts[0].t, s = d.style;
    if (!B.n || (B.v.replay ? start >= B.clock : start > B.clock)) return null;   // (a replay from before it)
    const open = isOpen(d, B), l0 = F.edgeL(B, start), l1 = F.edgeL(B, d.pts[1].t, true, open);
    const x0 = logicalX(ts(), l0), x1 = Math.max(x0 + 2, logicalX(ts(), l1)), ans = answer(d, B), lines = [];
    const poc = s.showPoc !== false, va = s.showVa !== false, extends_ = (poc && s.extendPoc) || (va && s.extendVa);
    if (ans?.rows.length) {
      const hit = !open && extends_ && s.extendTo !== 'edge' ? touched(d, ans, B) : {};
      const add = (name, color, extend) => {
        const h = hit[name], x = h && (h.i != null ? logicalX(ts(), h.i) : X(h.t));
        lines.push({ name, price: ans[name], color, end: !extend ? x1 : h ? Math.max(x1, x ?? W) : W });
      };
      if (va) { add('vah', s.vaColor || '#5b9cf6', s.extendVa); add('val', s.vaColor || '#5b9cf6', s.extendVa); }
      if (poc) add('poc', s.pocColor || '#ff9800', s.extendPoc);
    }
    if (x0 > W || (x1 < 0 && !lines.some((l) => l.end > 0) && (ans || !extends_))) return null;
    return { B, open, l0, l1, x0, x1, ans, lines };
  }
  function lengthOf(d, b) {   // "66 bars · 5h 30m"
    const n = Math.max(1, Math.ceil(b.l1 - b.l0 - 1e-6)), text = `${n} bar${n === 1 ? '' : 's'}`, first = b.B.bars[0].t;
    const end = b.open ? Math.max(d.pts[0].t, lastEnd(b.B)) : d.pts[1].t;
    return d.pts[0].t < first ? '' : b.B.cal ? text : `${text} · ${k.span(end - d.pts[0].t)}`;
  }
  // Where its numbers are from, and what is missing from them
  function notes(d, ans) {
    const from = !ans.exact ? 'estimate, the trades are being counted'
      : ans.source === 'mixed' ? `from trades, ${ans.minutes} minute${ans.minutes === 1 ? '' : 's'} from 1-minute bars`
      : ans.source === 'bars' ? `from 1-minute bars${ans.over ? ' (over 10 sessions)' : ''}`
      : ans.source === 'tiers' ? `from Interactive Brokers' bars${ans.ib?.state === 'loading' ? ', its history still loading' : ''}`
      : ans.source === 'chart' ? `from this chart's ${env.view?.().spec || ''} bars` : 'from trades';
    const r = ans.roll, up = r && `${r.spread >= 0 ? '+' : '−'}${env.fmt(Math.abs(r.spread))} at the roll`;
    return [from, r && (r.part ? `${r.label}'s part ${up}` : up), ans.two_contracts && 'two contracts, not joined',
      ans.from && `stored history starts ${ax.day.format(ans.from)}: nothing before it is counted`,
      ans.capped && 'rows made taller: 20,000 at most'].filter(Boolean);
  }
  const words = (d, b) => (d.style.follow ? 'to now' : `to now, until ${hm(d.pts[1].t, b.B)}`);
  const volume = (v) => k.kfmt(Math.round(v));

  // ---- drawing a range ------------------------------------------------------------------------------------------------------
  function prices(H) {   // the pane's price range, as studies.js's profile rows take it
    const a = env.series.coordinateToPrice(0), b = env.series.coordinateToPrice(H);
    return a == null || b == null ? null : { min: Math.min(a, b), max: Math.max(a, b), Y };
  }
  // How wide its longest row is: its percent of the range. A range narrower than 175 px (a day on a D chart is a few
  // pixels) counts as that wide and its rows run on past its end, but not over the next range's: 24 px of them at most.
  function wideOf(d, b) {
    const part = (d.style.profWidth || 40) / 100, own = b.x1 - b.x0, right = d.style.side === 'right';
    let room = 175 * part;
    if (own < 175) {
      for (const q of D.list.values()) {
        if (q === d || q.type !== 'frvp' || !k.shown(q)) continue;
        const gap = right ? b.x1 - logicalX(ts(), F.edgeL(b.B, q.pts[1].t, true, isOpen(q, b.B))) : logicalX(ts(), F.edgeL(b.B, q.pts[0].t)) - b.x0;
        if (gap > 1) room = Math.min(room, Math.max(24, gap - 2));
      }
    } else room = 0;
    return Math.max(2, own * part, room);
  }
  function histogram(ctx, d, b, H) {
    const s = d.style, v = prices(H), { ans, x0, x1 } = b;
    if (!ans?.rows.length || !v) return;
    const o = { VolumeMode: { updown: 'UpDown', delta: 'Delta' }[s.volMode] || 'Total', RowGapPixels: 1, ShowRowValues: false,
      UpVolumeBrush: s.outColor, DownVolumeBrush: s.outDownColor, ValueAreaUpBrush: s.color, ValueAreaDownBrush: s.downColor };
    ctx.save();
    ctx.globalAlpha = ((s.fillOpacity ?? 60) / 100) * (ans.exact && !moving(d) ? 1 : 0.6);   // an estimate, fainter
    vpMinuteRows(ctx, ans, ans.tick, o, v, x0, x1, wideOf(d, b), s.side !== 'right');
    ctx.restore();
  }
  // What a range says instead of a profile, always shown: no volume, or an error
  function trouble(d, b) {
    const R = res.get(d.id);
    if (!b.B.v.volume) return 'no volume on this chart';
    if (R?.err) return !R.off ? `profile: ${R.err}` : b.ans && R.good ? `not updated since ${(sameDay(R.good, Date.now()) ? ax.hm : ax.wkHm).format(R.good)}, the server does not answer` : 'the server does not answer';
    if (!b.ans || b.ans.rows.length) return '';
    if (b.ans.from) return `no volume stored in this range: stored history starts ${ax.day.format(b.ans.from)}`;
    const { bars } = b.B, i = barIndexFrom(bars, d.pts[0].t), none = i < 0 || (!d.style.follow && bars[i].t >= d.pts[1].t);
    return b.ans.source === 'chart' && none ? 'no bar of this chart opens in this range' : 'no volume stored in this range';   // (free data: counted from this chart's own bars)
  }
  const shaded = (d, b) => moving(d) || !b.ans?.rows.length;   // no profile there to see (yet): the range itself
  function shade(ctx, d, b, H) {
    ctx.fillStyle = rgbaHex(d.style.vaColor || '#5b9cf6', 0.1);
    ctx.fillRect(b.x0, 0, b.x1 - b.x0, H);
  }
  // Behind the bars: the first thing of every paint, so the ranges on screen are asked for here
  const under = {
    zOrder: () => 'bottom',
    renderer: () => (prim.p ? { draw: (target) => target.useMediaCoordinateSpace((sc) => guard(drawUnder)(sc.context, sc.mediaSize)) } : null),
  };
  function drawUnder(ctx, size) {
    if (D.creating?.tool === 'ray') aim(D.creating);
    const list = D.hidden ? [] : [...D.list.values(), ...(D.creating ? [D.creating] : [])].filter((d) => d.type === 'frvp' && (d === D.creating || k.shown(d)));
    drawn = new Set();
    named = [];
    if (!list.length) return;
    const W = size.width, H = size.height, B = now();
    ctx.save();
    ctx.beginPath(); ctx.rect(0, 0, W, H); ctx.clip();
    for (const d of list) guard(() => {
      const b = box(d, W, B);
      if (!b) return;
      drawn.add(d.id);
      want(d, B);
      if (shaded(d, b)) shade(ctx, d, b, H);
      if (d.style.behind !== false) histogram(ctx, d, b, H);
    })();
    ctx.restore();
  }
  function floorOf(H) {   // how far down a text can go: over the replay bar, a phone's row of tools and its small bar
    const { bar, edit: ed } = env.ui, top = env.el.getBoundingClientRect().top + (env.pane?.().top || 0);
    let y = H - 6;
    for (const e of [!bar.classList.contains('col') && bar, !ed.classList.contains('full') && ed, document.getElementById?.('replay-bar')]) {
      const r = e && !e.hidden && e.getBoundingClientRect();
      if (r && r.height && r.top - top > H / 2) y = Math.min(y, r.top - top - 6);
    }
    return y;
  }
  function light() {   // whether the chart's background is a light one
    const m = /^#(..)(..)(..)$/.exec(env.chart.options().layout?.background?.color || '');
    return !!m && [0.299, 0.587, 0.114].reduce((v, w, i) => v + w * parseInt(m[i + 1], 16), 0) > 140;
  }
  function say(ctx, text, x, y, color, align, base) {   // over the bars: outlined, or a blue name on a blue candle could not be read
    Object.assign(ctx, { font: FONT, textAlign: align, textBaseline: base, lineJoin: 'round', lineWidth: 3, strokeStyle: light() ? 'rgba(255, 255, 255, 0.85)' : 'rgba(13, 17, 23, 0.8)' });
    ctx.strokeText(text, x, y);
    k.label(ctx, text, x, y, color, align, base);
  }
  function textBox(ctx, text, x, y, color, W, center = false) {   // on a dark plate, kept inside the pane; its rectangle
    ctx.font = FONT;
    const w = ctx.measureText(text).width + 12, left = Math.max(4, Math.min(W - w - 4, center ? x - w / 2 : x));
    ctx.fillStyle = 'rgba(13, 17, 23, 0.85)';
    ctx.fillRect(left, y, w, 18);
    k.label(ctx, text, left + 6, y + 9, color, 'left', 'middle');
    return { x: left, y, w, h: 18 };
  }
  function drawRange(ctx, d, W, H) {
    const b = box(d, W);
    if (!b) return;
    const s = d.style, { ans, x0, x1, open, lines } = b, sel = D.selected === d.id, bad = trouble(d, b), bottom = floorOf(H), va = s.vaColor || '#5b9cf6';
    if (s.behind === false) histogram(ctx, d, b, H);
    if (sel || shaded(d, b)) {   // its edges
      ctx.strokeStyle = rgbaHex(va, 0.75);
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      for (const x of [x0, x1]) { ctx.moveTo(Math.round(x) + 0.5, 0); ctx.lineTo(Math.round(x) + 0.5, H); }
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (shaded(d, b)) {
      const mid = (Math.max(0, x0) + Math.min(W, x1)) / 2, y = Math.max(4, Math.min(92, H - 60));   // (under the hint bar, which says its length while it is placed or dragged)
      if (bad) D.boxes.set(d.id, textBox(ctx, bad, mid, y, va, W, true));
      else if (!moving(d)) textBox(ctx, lengthOf(d, b) || 'counting', mid, y, va, W, true);
    }
    if (!ans?.rows.length) return;
    ctx.font = FONT;
    const placed = levelLines().filter((q) => q.style.text).map((q) => ({ top: Y(q.pts[0].p) - 15, left: W - 6 - ctx.measureText(q.style.text).width, right: W - 6 }));   // a drawn line's name (Line, in its settings) at the same price
    for (const l of [...lines].reverse()) {   // the POC first: its name keeps its place
      const y = Y(l.price), w = (s.width || 1) + (l.name === 'poc' ? 1 : 0);
      if (y == null || y < -2 || y > H + 2 || l.end < 0) continue;
      const yy = w % 2 ? Math.round(y) + 0.5 : Math.round(y);
      k.stroke(ctx, { color: l.color, width: w, dash: s.dash });
      ctx.beginPath(); ctx.moveTo(Math.max(0, x0), yy); ctx.lineTo(Math.min(W, l.end), yy); ctx.stroke();
      ctx.setLineDash([]);
      if (s.labels === false) continue;
      const text = `${l.name.toUpperCase()} ${env.fmt(l.price)}`;
      ctx.font = FONT;
      const tw = ctx.measureText(text).width, below = l.name === 'val';
      if (l.end - Math.max(0, x0) < tw) {   // too short to write along: past its rows, or in front of it. Not selected, the POC's alone, where no other range's name is
        const w = wideOf(d, b), back = s.side === 'right', past = Math.max(l.end, back ? x1 : x0 + w) + 5, left = past + tw <= W - 2 ? past : (back ? Math.min(x0, x1 - w) : x0) - 5 - tw;
        const q = { top: y - 7, left, right: left + tw };
        if (left < 2 || (!sel && (l.name !== 'poc' || [...placed, ...named].some((p) => Math.abs(p.top - q.top) < 13 && q.right > p.left - 4 && q.left < p.right + 4)))) continue;
        placed.push(q); named.push(q);
        say(ctx, text, left, y, l.color, 'left', 'middle');
        continue;
      }
      const top = below ? y + 3 : y - 15;
      let right = Math.min(l.end, W - 6);
      for (const p of placed) if (Math.abs(p.top - top) < 13 && right > p.left - 8 && right - tw < p.right) right = p.left - 8;   // two levels close by: side by side
      placed.push({ top, left: right - tw, right });
      named.push(placed[placed.length - 1]);
      say(ctx, text, right, below ? y + 3 : y - 3, l.color, 'right', below ? 'top' : 'bottom');
    }
    // under its lowest row: what an open range says at its right end, and, selected, what it is made of
    const low = Math.max(Y(ans.low_edge) ?? H, Y(ans.high_edge) ?? 0), high = Math.min(Y(ans.low_edge) ?? H, Y(ans.high_edge) ?? 0);
    if (s.text) say(ctx, s.text, Math.max(4, x0 + 3), Math.max(14, high - 4), va, 'left', 'bottom');
    const until = [open && x1 > 0 ? words(d, b) : '', !shaded(d, b) && bad].filter(Boolean).join(' · ');
    const info = sel && !moving(d) ? [lengthOf(d, b), `Vol ${volume(ans.total)}`, ...notes(d, ans)].filter(Boolean).join(' · ') : '';
    ctx.font = FONT;
    const wide = (t) => ctx.measureText(t).width, left = Math.max(4, Math.min(x0, W - wide(info) - 8)), rows = info ? vpWrap(ctx, info, W - left - 6) : [];
    const sw = until ? wide(until) : 0, right = Math.max(sw + 4, Math.min(x1, W - 6)), beside = !until || !rows.length || left + Math.max(...rows.map(wide)) + 12 <= right - sw;
    const spans = [...(until ? [[right - sw, right]] : []), ...rows.map((r) => [left, left + wide(r)])];
    const tall = 15 * (rows.length + (until && (!beside || !rows.length) ? 1 : 0)), on = (y, h) => placed.filter((q) => q.top + 13 > y && q.top < y + h && spans.some(([a, z]) => a < q.right + 8 && z > q.left - 8));   // the level names it would lie on
    let y = low + 3;
    if (on(y, 13).length) y += 15;
    if (y > bottom - tall) {   // no room there (over a phone's bar): higher, above the names it would then lie on
      y = bottom - tall;
      for (let i = 0, q; i < 3 && (q = on(y, tall)).length; i++) y = Math.min(...q.map((p) => p.top)) - tall - 2;
      y = Math.max(2, y);
    }
    const pale = light(), off = !!bad && !!res.get(d.id)?.err;
    if (until) { say(ctx, until, right, y, off ? (pale ? '#b45309' : '#ffb74d') : va, 'right', 'top'); if (!beside) y += 15; }
    rows.forEach((r, i) => say(ctx, r, left, y + i * 15, pale ? '#363a45' : '#d1d4dc', 'left', 'top'));
  }
  const levelLines = () => [...D.list.values()].filter((q) => (q.type === 'hline' || q.type === 'hray') && k.shown(q));
  // A row of the histogram as it is drawn, or a level's line, within tol of the pointer
  function nearRange(d, x, y, tol, W) {
    const b = box(d, W), n = D.boxes.get(d.id), s = d.style;
    if (n && x >= n.x - tol && x <= n.x + n.w + tol && y >= n.y - tol && y <= n.y + n.h + tol) return true;   // what it says instead of a profile
    if (!b?.ans?.rows.length) return false;
    const { ans, x0, x1 } = b;
    if (b.lines.some((l) => { const ly = Y(l.price); return ly != null && Math.abs(ly - y) <= tol && x >= x0 - tol && x <= l.end + tol; })) return true;
    const p = [env.series.coordinateToPrice(y - tol), env.series.coordinateToPrice(y + tol)];
    if (p.includes(null)) return false;
    const row = (v) => Math.floor((v / ans.tick + 0.5 - ans.rows[0][0]) / ans.tpr), width = wideOf(d, b);
    for (let i = Math.max(0, row(Math.min(...p))); i <= Math.min(ans.rows.length - 1, row(Math.max(...p))); i++) {
      const [, , up, down] = ans.rows[i], w = s.volMode === 'delta' ? (ans.max_delta ? (width * Math.abs(up - down)) / ans.max_delta : 0) : (width * (up + down)) / ans.max;
      if (up + down > 0 && (s.side === 'right' ? x >= x1 - w - tol && x <= x1 + tol : x >= x0 - tol && x <= x0 + w + tol)) return true;
    }
    return false;
  }
  function handlesOf(d, W) {
    if (d === D.creating) {
      if (d.type === 'path') return d.pts.slice(0, d.placed).map((q) => [X(q.t), Y(q.p)]).filter((q) => !q.includes(null));
      if (d.type === 'frvp' || d.type === 'brush' || d.type === 'highlight') return [];
    }
    if (d.type === 'frvp') {   // on its edges, at the POC
      const b = box(d, W), H = env.chart.paneSize(env.pane?.().i ?? 0).height;
      if (!b) return [];
      const y = Math.max(12, Math.min(H - 12, Y(b.ans?.poc ?? d.pts[0].p) ?? H / 2));
      return [[b.x0, y], [b.x1, y]];
    }
    const pts = d.type === 'brush' || d.type === 'highlight' ? [d.pts[0], d.pts[d.pts.length - 1]] : d.pts;
    return pts.map((q) => [X(q.t), Y(q.p)]).filter(([x, y]) => x != null && y != null);
  }
  function edge(d, x, y, tol) {   // along a selected range's edges, their whole height
    if (d.type !== 'frvp') return null;
    const b = box(d, paneW());
    if (!b) return null;
    const a = Math.abs(x - b.x0), z = Math.abs(x - b.x1);
    return Math.min(a, z) > tol ? null : a < z ? 'e0' : 'e1';
  }

  // ---- moving a range: by whole bars, its ends where DrawTools.fn says ------------------------------------------------------
  let undoFollow = null;   // what a drag the system cancels puts back beside the points (drawings.js)
  function dragRange(d, g, x) {
    if (d.type !== 'frvp') return false;
    const l = ts().coordinateToLogical(x), B = now(), o = g.orig, s0 = o.pts[0].t, e0 = o.pts[1].t, follow = !!o.style.follow, open = isOpen(o, B);
    if (l == null || !B.n) return true;
    undoFollow = { id: d.id, follow };
    let r = { start: s0, end: e0, follow };
    if (g.part === 'body') {
      const a = F.holding(B, s0), b = open ? B.n - 1 : endBar(B, e0), dl = Math.round(l - g.l0);
      if (a != null && dl) {   // (an end before the bars here: only its ends move)
        const by = open ? Math.max(-a, Math.min(B.n - 1 - a, dl)) : Math.max(-a, Math.min(B.n - 1 - b, dl));
        if (by) r = { start: F.startOf(B, a + by), end: open ? e0 : b + by === B.n - 1 ? lastEnd(B) : F.endOf(B, b + by), follow };
      }
    } else if (g.part[1] === '0') {
      const start = F.startOf(B, F.at(B, l));
      r = open || start < e0 ? { start, end: e0, follow } : { start: e0, ...F.endAt(B, F.holding(B, e0), e0, l) };   // past its end: that is its start now
    } else {
      r = { start: s0, ...F.endAt(B, F.holding(B, s0), s0, l) };
      if (r.end <= s0) r = { start: F.startOf(B, F.at(B, l)), end: s0, follow: false };
    }
    if (r.follow) r.end = Math.max(B.clock, r.start + 1);
    const same = r.start === s0 && r.follow === follow && (r.follow || r.end === e0);
    d.pts = same ? o.pts.map((q) => ({ ...q })) : [{ ...o.pts[0], t: r.start }, { ...o.pts[1], t: r.end }];
    if (!!d.style.follow !== r.follow) d.style = { ...d.style, follow: r.follow };
    g.moved = !same;   // back where it was: nothing to save
    hint();
    return true;
  }
  // Its end from the list, or a time typed: one undo step, as a drag
  function setRange(d, r) {
    k.flushEdit();
    d = D.list.get(d.id);
    if (!d) return false;
    const before = clone(d), end = r.follow ? Math.max(now().clock, (r.start ?? d.pts[0].t) + 1) : r.end ?? d.pts[1].t, start = r.start ?? d.pts[0].t;
    if (start >= end) { env.toast('The range must start before it ends'); k.renderEdit(); return false; }
    d.pts = [{ ...d.pts[0], t: start }, { ...d.pts[1], t: end }];
    d.style = { ...d.style, follow: r.follow ?? !!d.style.follow };
    k.save(d, before);
    return true;
  }
  function toList(d, B = now()) {   // the To list: only what applies at the moment. {items: [[value, text, {end, follow}, short text]], at: the one it is}
    const near = B.n ? F.ahead(B) : [], end = d.pts[1].t, open = isOpen(d, B), s = B.n && !B.cal ? B.session(B.n - 1) : null, items = [];
    for (const t of near) items.push([`u${t}`, B.cal ? `Until ${ax.wkHm.format(t)} (this bar's close)` : `Until ${hm(t, B)} (${t === s.rth?.[1] ? 'regular' : 'session'} close)`, { end: t, follow: false }, `Until ${hm(t, B)}`]);
    if (open && !d.style.follow && !near.includes(end)) items.push(['own', `Until ${sameDay(end, B.clock) ? ax.hm.format(end) : md(end)}`, { end, follow: false }]);
    items.push(['on', 'Goes on with new bars', { follow: true }, 'With new bars']);
    if (open) { if (B.n) items.push(['last', 'Ends at the last bar', { end: lastEnd(B), follow: false }, 'At the last bar']); }
    else items.push(['own', `Ends ${md(end)}`, { end, follow: false }, sameDay(end, B.clock) ? `Ends ${ax.hm.format(end)}` : md(end)]);
    return { items, at: d.style.follow ? 'on' : near.includes(end) ? `u${end}` : 'own' };
  }
  function pickTo(d, v) {
    const it = toList(d).items.find((x) => x[0] === v);
    if (it) setRange(d, it[2]);
  }
  function typed(d, which, ms) {   // From or To typed: on the bars, to the minute past them
    const B = now(), z = B.n - 1;
    if (ms == null || !B.n) { k.renderEdit(); return false; }
    if (which === 'from') {
      if (ms >= F.endOf(B, z)) { env.toast('The range must start before it ends'); k.renderEdit(); return false; }
      const a = F.holding(B, ms);
      return setRange(d, { start: a == null ? ms : F.startOf(B, a) });
    }
    const b = ms > B.t(z) ? null : F.holding(B, ms - 1);
    return setRange(d, { end: b == null ? ms : F.endOf(B, b), follow: false });
  }

  // ---- strokes and paths, placed here ---------------------------------------------------------------------------------------
  const PLACES = new Set(['brush', 'highlight', 'path', 'frvp']);   // the tools this file places itself (the others: click by click in drawings.js)
  let path = null;        // the path being placed: kept here too, so a touch the system takes, or a reload of the list, doesn't lose it
  let quiet = 0;          // until when a double-click is the end of what was just placed, not one on it
  const alertOff = () => ({ on: false, direction: 'cross', repeat: false });
  function add(type, pts, style, pick = true) {
    const d = { id: k.newId(), type, pts, style: k.stamp(style), alert: alertOff() };
    k.save(d, null);
    if (pick) k.select(d.id);
    return d;
  }
  const raw = (x, y) => ({ t: k.logicalToTime(ts().coordinateToLogical(x)), p: env.series.coordinateToPrice(y) });
  const near2 = (e) => (e.pointerType === 'mouse' ? 4 : 14);   // px between the two presses of a double-click, or a double tap
  function down(e, x, y) {
    if (!PLACES.has(D.tool)) return false;
    e.preventDefault();
    if (e.isPrimary === false || (D.creating?.own && D.creating.pid != null)) return true;   // a second finger
    k.lockChart(true);
    if (D.tool === 'path') pathDown(e, x, y);
    else if (D.tool === 'frvp') rangeDown(e, x, y);
    else {
      const pt = raw(x, y);
      if (pt.t == null || pt.p == null) return true;
      D.creating = { id: '_new', own: true, kind: 'stroke', type: D.tool, tool: D.tool, pts: [pt], style: lastStyle(D.tool), pid: e.pointerId ?? 0, at: [x, y], len: 0 };
    }
    prim.update();
    return true;
  }
  const theirs = (c, e) => c.pid != null && e.pointerId != null && e.pointerId !== c.pid;   // another pointer's
  function move(e) {
    const c = D.creating;
    if (theirs(c, e)) return;
    if (c.kind === 'stroke') {
      for (const q of e.getCoalescedEvents?.().length ? e.getCoalescedEvents() : [e]) strokeTo(c, k.local(q));
    } else {
      const { x, y } = k.local(e);
      if (c.kind === 'range') { rangeTo(c, x, y); hint(); }
      else { const pt = k.pointAt(x, y); if (pt) c.pts[c.pts.length - 1] = pt; }   // the line to the next point follows the pointer
    }
    prim.update();
  }
  function up(e) {
    const c = D.creating;
    if (c.pid == null || theirs(c, e)) return;   // (not a press on the chart: a button of the hint bar)
    const { x, y } = k.local(e);
    c.pid = null;
    if (c.kind === 'stroke') strokeEnd(c, x, y);
    else if (c.kind === 'range') rangeUp(c, x, y);
    else pathUp(c, x, y);
  }
  function strokeTo(c, { x, y }) {
    const d = Math.hypot(x - c.at[0], y - c.at[1]);
    if (d < 2) return;
    const pt = raw(x, y);
    if (pt.t == null || pt.p == null) return;
    c.pts.push(pt);
    c.at = [x, y];
    c.len += d;
  }
  function strokeEnd(c, x, y) {   // the points a line within 0.75 px of the stroke needs; the tool stays on for the next
    strokeTo(c, { x, y });
    D.creating = null;
    k.lockChart(false);
    if (c.len >= 4) {
      const px = c.pts.map((q) => [X(q.t), Y(q.p)]), tenth = env.tick() / 10;
      add(c.type, F.simplify(px).map((i) => ({ t: c.pts[i].t, p: Number((Math.round(c.pts[i].p / tenth) * tenth).toPrecision(9)) })), c.style, false);
    } else prim.update();
  }
  const pathHere = () => (path && path.sym === env.symbol() ? path : null);
  function pathDown(e, x, y) {
    const pt = k.pointAt(x, y), t = Date.now();
    if (!pt) return;
    let c = pathHere();
    if (!c) c = path = { id: '_new', own: true, kind: 'path', type: 'path', tool: 'path', sym: env.symbol(), pts: [pt, { ...pt }], placed: 1, style: lastStyle('path') };
    else {
      const last = c.pts[c.placed - 1], lx = X(last.t), ly = Y(last.p);
      c.end = t - c.downAt < 400 && Math.hypot(x - c.x, y - c.y) <= near2(e) && c.placed > 1;   // a double-click, a double tap: it ends where the first one placed it
      if (!c.end && Math.hypot(x - lx, y - ly) > 4 && !(pt.t === last.t && pt.p === last.p)) pathAdd(c, pt);
    }
    Object.assign(c, { x, y, downAt: t, pid: e.pointerId ?? 0 });
    D.creating = c;
    hint();
  }
  function pathAdd(c, pt) {
    c.pts[c.placed] = pt;
    c.placed += 1;
    c.pts.push({ ...pt });   // the line to the next one
  }
  function pathUp(c, x, y) {
    const pt = k.pointAt(x, y);
    if (!c.end && pt && Math.hypot(x - c.x, y - c.y) > 6) pathAdd(c, pt);   // dragged: the next point where it is let go
    if (c.end || c.placed >= 100) pathEnd();
    else { hint(); prim.update(); }
  }
  // The path as far as it goes: kept from two points on, else dropped (false). off: the tool is put away too.
  function pathEnd(off = true) {
    const c = pathHere();
    path = null;
    if (D.creating?.kind === 'path') { D.creating = null; k.lockChart(false); }
    quiet = Date.now() + 600;
    if (off) k.setTool('select');
    if (!c || c.placed < 2) { prim.update(); return false; }
    add('path', c.pts.slice(0, c.placed), c.style, off);
    return true;
  }
  function pathBack() {   // the last point taken back
    const c = pathHere();
    if (!c) return;
    c.placed -= 1;
    c.pts.length = c.placed + 1;
    if (c.placed < 1) { path = null; if (D.creating === c) { D.creating = null; k.lockChart(false); } }
    else c.pts[c.placed] = { ...c.pts[c.placed - 1] };
    hint();
    prim.update();
  }

  // ---- placing a range: dragged, or its first bar clicked and its last ---------------------------------------------------------
  function firstStyle() {   // the first one: rows and value area as this device's Periodic Volume Profile has them, so their levels agree
    const s = lastStyle('frvp'), p = Object.keys(k.lastStyle('frvp')).length ? null : env.profileSet?.();
    if (p) {
      const size = Math.round(Number(p.RowSize)), pct = Math.round(Number(p.ValueAreaPercent));
      if (p.RowsLayout) s.rowsLayout = p.RowsLayout === 'TicksPerRow' ? 'ticks' : 'rows';
      if (size >= 1 && size <= 5000) s.rowSize = size;
      if (pct >= 1 && pct <= 100) s.vaPercent = pct;
      if (p.ValueAreaMethod) s.vaMethod = p.ValueAreaMethod === 'AtLeastTarget' ? 'least' : 'tv';
    }
    return { ...s, follow: false, rollShift: true };
  }
  function rangeDown(e, x, y) {
    let c = D.creating;
    if (c?.kind === 'range') c.second = true;
    else {
      const from = k.logicalToTime(Math.round(ts().coordinateToLogical(x)));   // (a time: older bars may come in front meanwhile)
      if (from == null) return;
      c = D.creating = { id: '_new', own: true, kind: 'range', type: 'frvp', tool: 'frvp', from, x, y, p0: priceAt(y), pts: [], style: firstStyle() };
      res.delete('_new');
    }
    c.pid = e.pointerId ?? 0;
    rangeTo(c, x, y);
    hint();
  }
  const priceAt = (y) => { const t = env.tick(); return Math.round((env.series.coordinateToPrice(y) ?? 0) / t) * t; };
  function rangeTo(c, x, y) {
    const l = ts().coordinateToLogical(x), B = now();
    if (l == null || !B.n) return;
    const r = F.rangeEnds(B, B.toL(c.from), l);
    c.pts = [{ t: r.start, p: c.p0 }, { t: r.end, p: priceAt(y) }];
    c.style.follow = r.follow;
    const at = typeof rollShift === 'undefined' ? null : rollShift.at?.(env.symbol());
    c.style.rollShift = !(at && Math.min(r.end, B.clock) <= at);   // after a roll on bars before it (in a replay of them too, wherever it ends): it sits on the bars dragged over
  }
  function rangeUp(c, x, y) {
    if (!c.second && Math.hypot(x - c.x, y - c.y) <= 6) { hint(); prim.update(); return; }   // a click: the next one ends it
    rangeTo(c, x, y);
    D.creating = null;
    k.lockChart(false);
    quiet = Date.now() + 600;   // (one bar: a double-click on it)
    k.setTool('select');
    const d = { id: k.newId(), type: 'frvp', pts: c.pts, style: k.stamp(c.style), alert: alertOff() }, R = res.get('_new');
    if (R?.ans && R.key === keyOf(d, now())) res.set(d.id, { ans: R.ans, key: R.key, where: R.where, view: R.view, asked: R.asked });   // its estimate goes on under its own name
    res.delete('_new');
    k.save(d, null);
    k.select(d.id);
  }

  // ---- a press on a range not selected: a click selects it, a drag is the chart's --------------------------------------------------
  let tapped = null;
  const still = (hit) => hit.part === 'body' && D.selected !== hit.id && D.list.get(hit.id)?.type === 'frvp';
  function tap(hit, e) {
    if (!still(hit)) return false;
    tapped = { id: hit.id, x: e.clientX, y: e.clientY, far: e.pointerType === 'mouse' ? 3 : 10, at: Date.now() };
    return true;
  }
  window.addEventListener('pointerup', (e) => {
    undoFollow = null;
    if (mini && D.tool === 'select') mini.hidden = true;   // (a range's length, while it was dragged)
    const g = tapped;
    tapped = null;
    if (g && Date.now() - g.at <= 400 && Math.hypot(e.clientX - g.x, e.clientY - g.y) <= g.far && D.tool === 'select') guard(k.select)(g.id);
  }, true);
  window.addEventListener('pointercancel', () => {   // the system took the touch (drawings.js put the points back, and let go of what was being placed)
    tapped = null;
    if (mini && D.tool === 'select') mini.hidden = true;
    const u = undoFollow, d = u && D.list.get(u.id);
    undoFollow = null;
    if (d) d.style = { ...d.style, follow: u.follow };
    const c = pathHere();
    if (c && D.tool === 'path') { c.pid = null; D.creating = c; }   // a path's points stay
    prim.update();
  }, true);
  env.el.addEventListener('dblclick', (e) => {   // the end of a path, or of what was just placed: not all settings of what lies there
    if (D.tool === 'path' && pathHere()) guard(pathEnd)();
    else if (Date.now() >= quiet && !PLACES.has(D.tool)) return;
    e.stopImmediatePropagation();
    e.preventDefault?.();
  }, true);
  function key(e) {
    const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); return true; };
    if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.code === 'KeyP') { k.setTool('frvp'); return stop(); }
    if (list && e.key === 'Escape') { closeList(); return stop(); }   // a group's list first; the tool stays
    if (D.tool !== 'path' || !pathHere()) return false;
    if (e.key === 'Enter' && !e.target.closest?.('button')) { pathEnd(); return stop(); }
    if (e.key === 'Backspace' || ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.code === 'KeyZ')) { pathBack(); return stop(); }
    return false;
  }
  // Esc, or a right-click on the chart (drawings.js letGo): a path of two points or more is kept. True: that is all it does.
  function finish() {
    const c = D.creating;
    if (c?.own && c.pid != null && press.type !== 'mouse' && typeof event !== 'undefined' && event?.type === 'contextmenu') return true;   // Android's long press, the finger still down: no right-click
    if (pathHere()?.placed > 1) return pathEnd();
    path = null;
    return false;
  }
  function aim(c) {   // a ray goes on past its second point, on whichever side that is
    const left = c.pts[1].t < c.pts[0].t;
    c.style = { ...c.style, extendLeft: left, extendRight: !left };
  }

  // ---- drawing the others ---------------------------------------------------------------------------------------------------------
  const spans = new WeakMap();   // a finished stroke's points -> its first and last time (a path's points move one by one, in place)
  function spanOf(d) {
    const pts = d.pts, keep = d !== D.creating && (d.type === 'brush' || d.type === 'highlight');
    let s = keep && spans.get(pts);
    if (!s) {
      s = { a: Infinity, z: -Infinity };
      for (const q of pts) { if (q.t < s.a) s.a = q.t; if (q.t > s.z) s.z = q.t; }
      if (keep) spans.set(pts, s);
    }
    return s;
  }
  const offScreen = (d, W, pad = 0) => { const s = spanOf(d); return (X(s.z) ?? 0) < -pad || (X(s.a) ?? 0) > W + pad; };   // before any point of it is worked out
  const screen = (d) => { const out = d.pts.map((q) => ({ x: X(q.t), y: Y(q.p) })); return out.some((q) => q.x == null || q.y == null) ? null : out; };
  const thick = (d) => (d.type === 'highlight' ? d.style.thick || 14 : d.style.width || 1);
  function drawStroke(ctx, d, W) {
    if (offScreen(d, W, thick(d))) return;
    const p = screen(d), s = d.style;
    if (!p) return;
    if (d.type === 'highlight') { ctx.strokeStyle = rgbaHex(s.color, (s.fillOpacity ?? 35) / 100); ctx.lineWidth = thick(d); ctx.setLineDash([]); } else k.stroke(ctx, s);
    ctx.lineCap = ctx.lineJoin = 'round';
    ctx.beginPath();   // one path: a highlighter does not darken where it crosses itself
    ctx.moveTo(p[0].x, p[0].y);
    for (let i = 1; i < p.length - 1; i++) ctx.quadraticCurveTo(p[i].x, p[i].y, (p[i].x + p[i + 1].x) / 2, (p[i].y + p[i + 1].y) / 2);
    ctx.lineTo(p[p.length - 1].x, p[p.length - 1].y);
    ctx.stroke();
  }
  function drawPath(ctx, d) {
    const p = screen(d), s = d.style;
    if (!p) return;
    k.stroke(ctx, s);
    ctx.lineJoin = 'round';
    ctx.beginPath();
    p.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y)));
    ctx.stroke();
    ctx.setLineDash([]);
    const b = p[p.length - 1], a = p.slice(0, -1).reverse().find((q) => Math.hypot(q.x - b.x, q.y - b.y) > 1);
    if (s.arrowEnd && a) {   // the Arrow tool's head
      const ang = Math.atan2(b.y - a.y, b.x - a.x), L = 8 + (s.width || 1) * 2;
      ctx.fillStyle = s.color;
      ctx.beginPath();
      ctx.moveTo(b.x, b.y);
      ctx.lineTo(b.x - L * Math.cos(ang - 0.45), b.y - L * Math.sin(ang - 0.45));
      ctx.lineTo(b.x - L * Math.cos(ang + 0.45), b.y - L * Math.sin(ang + 0.45));
      ctx.closePath();
      ctx.fill();
    }
    k.label(ctx, s.text, p[0].x, p[0].y + (p[0].y <= (p[1]?.y ?? 0) ? -4 : 14), s.color, 'center');
  }
  function drawEllipse(ctx, d) {
    const p = screen(d), s = d.style;
    if (!p) return;
    const cx = (p[0].x + p[1].x) / 2, cy = (p[0].y + p[1].y) / 2, rx = Math.abs(p[1].x - p[0].x) / 2, ry = Math.abs(p[1].y - p[0].y) / 2;
    ctx.beginPath();
    if (rx < 1 || ry < 1) { ctx.moveTo(p[0].x, p[0].y); ctx.lineTo(p[1].x, p[1].y); }
    else {
      ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
      if (s.fillOpacity) { ctx.fillStyle = rgbaHex(s.fill || s.color, s.fillOpacity / 100); ctx.fill(); }
    }
    k.stroke(ctx, s);
    ctx.stroke();
    ctx.setLineDash([]);
    k.label(ctx, s.text, cx, cy, s.color, 'center', 'middle');
  }
  const forkOf = (d, W, H) => { const p = screen(d); return p && F.fork(p[0], p[1], p[2], d.style.fork, d.style.levels || [0.5, 1], W, H); };
  function drawFork(ctx, d, W, H) {
    const g = forkOf(d, W, H), p = screen(d), s = d.style, color = s.color, seg = ([a, b]) => { ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); };
    if (!g) return;
    if (s.fillOpacity) {   // between neighbouring lines, each side of the middle one
      ctx.fillStyle = rgbaHex(color, s.fillOpacity / 100);
      for (const side of [1, 2]) {
        const lines = [[g.at, g.mid[1]], ...g.sides.map((l) => l[side])];
        for (let i = 0; i + 1 < lines.length; i++) {
          const [a, b] = lines[i], [c, e] = lines[i + 1];
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.lineTo(e.x, e.y); ctx.lineTo(c.x, c.y); ctx.closePath(); ctx.fill();
        }
      }
    }
    k.stroke(ctx, { ...s, color: s.midColor || color });
    seg(g.mid);
    k.stroke(ctx, s);
    for (const [, b, c] of g.sides) { seg(b); seg(c); }
    ctx.setLineDash([]);
    ctx.strokeStyle = rgbaHex(color, 0.6);   // the swing it stands on
    ctx.lineWidth = 1;
    seg([p[1], p[2]]);
  }
  function calloutBox(ctx, d, W) {
    const p = screen(d), s = d.style;
    if (!p) return null;
    const fs = s.fontSize || 14, lh = fs * 1.25;
    ctx.font = `${fs}px system-ui, -apple-system, Segoe UI, sans-serif`;
    const lines = (s.text || '').split('\n').flatMap((l) => vpWrap(ctx, l, (Math.min(260, 0.6 * W) * fs) / 14));
    const w = Math.max(24, ...lines.map((l) => ctx.measureText(l).width)) + 16;
    return { tip: p[0], x: p[1].x, y: p[1].y, w, h: lines.length * lh + 12, lines, lh };
  }
  function drawCallout(ctx, d, W) {
    const b = calloutBox(ctx, d, W), s = d.style;
    if (!b) return;
    const tri = F.calloutPointer(b, b.tip);
    ctx.fillStyle = rgbaHex(s.fill || '#2962ff', (s.fillOpacity ?? 90) / 100);
    ctx.beginPath();   // the box and its pointer as one shape: see-through, they do not darken where they meet
    if (ctx.roundRect) ctx.roundRect(b.x, b.y, b.w, b.h, 5); else ctx.rect(b.x, b.y, b.w, b.h);
    if (tri) { ctx.moveTo(tri[0].x, tri[0].y); ctx.lineTo(tri[2].x, tri[2].y); ctx.lineTo(tri[1].x, tri[1].y); ctx.closePath(); }
    ctx.fill();
    ctx.fillStyle = s.color;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    b.lines.forEach((l, i) => ctx.fillText(l, b.x + 8, b.y + 6 + i * b.lh + b.lh * 0.08));
    D.boxes.set(d.id, { x: b.x, y: b.y, w: b.w, h: b.h, tip: b.tip });
  }
  function draw(ctx, d, W, H) {
    ctx.save();
    try {
      if (d.type === 'frvp') drawRange(ctx, d, W, H);
      else if (d.type === 'path') drawPath(ctx, d);
      else if (d.type === 'ellipse') drawEllipse(ctx, d);
      else if (d.type === 'pitchfork') drawFork(ctx, d, W, H);
      else if (d.type === 'callout') drawCallout(ctx, d, W);
      else drawStroke(ctx, d, W);
    } finally { ctx.restore(); }
  }
  const along = (p, x, y, tol) => p.some((q, i) => i && segDist(x, y, p[i - 1].x, p[i - 1].y, q.x, q.y) <= tol);
  function near(d, x, y, tol, W) {
    if (d.type === 'frvp') return nearRange(d, x, y, tol, W);
    if (d.type === 'callout') {
      const b = D.boxes.get(d.id);
      if (!b) return false;
      if (x >= b.x - tol && x <= b.x + b.w + tol && y >= b.y - tol && y <= b.y + b.h + tol) return true;
      return segDist(x, y, b.x + b.w / 2, b.y + b.h / 2, b.tip.x, b.tip.y) <= Math.max(6, tol);   // its pointer
    }
    if (d.type === 'pitchfork') {
      const g = forkOf(d, W, env.chart.paneSize(env.pane?.().i ?? 0).height), p = screen(d);
      return !!g && [g.mid, [p[1], p[2]], ...g.sides.flatMap((l) => [l[1], l[2]])].some(([a, b]) => segDist(x, y, a.x, a.y, b.x, b.y) <= tol);
    }
    const wide = Math.max(tol, thick(d) / 2);
    if (offScreen(d, W, wide)) return false;
    const p = screen(d);
    if (!p) return false;
    if (d.type !== 'ellipse') return along(p, x, y, wide);
    const rx = Math.abs(p[1].x - p[0].x) / 2, ry = Math.abs(p[1].y - p[0].y) / 2;
    if (rx < 1 || ry < 1) return along(p, x, y, wide);
    const f = Math.hypot((x - (p[0].x + p[1].x) / 2) / rx, (y - (p[0].y + p[1].y) / 2) / ry);
    return (f < 1 && d.style.fillOpacity > 0) || Math.abs(f - 1) * Math.min(rx, ry) <= wide;
  }

  // ---- names, the object tree, the price axis -----------------------------------------------------------------------------------------
  function name(d) {
    if (d.type === 'pitchfork') return DrawTools.forks[d.style.fork] || null;
    if (d.type !== 'trend') return null;
    return d.style.extendLeft && d.style.extendRight ? 'Extended line' : d.style.extendLeft || d.style.extendRight ? 'Ray' : null;
  }
  function detail(d) {
    if (d.type === 'brush' || d.type === 'highlight') return md(d.pts[0].t);
    if (d.type !== 'frvp') return null;
    const B = now(), [a, b] = d.pts, ans = res.get(d.id)?.ans, text = (d.style.text || '').trim();
    const end = d.style.follow ? 'now' : isOpen(d, B) ? `now, until ${hm(b.t, B)}` : sameDay(a.t, b.t) ? ax.hm.format(b.t) : md(b.t);
    return [ans && answer(d, B) && ans.poc != null && `POC ${env.fmt(ans.poc)}`, `${md(a.t)} → ${end}`, text].filter(Boolean).join(' · ');   // (the POC first: the list cuts it off)
  }
  function axis(tag) {   // a level whose line reaches the axis, or a selected range's; and what a selected callout points at
    const c = D.list.get(D.selected) || D.creating;
    if (c?.type === 'callout') tag(c.pts[0].p, c.style.fill || '#2962ff');   // (not in its color, the text's: white on white)
    const list = [...D.list.values()].filter((d) => d.type === 'frvp' && d.style.showPrice !== false && k.shown(d));
    if (!list.length) return;
    const W = paneW(), B = now(), there = new Set(levelLines().filter((q) => q.style.showPrice !== false).map((q) => env.fmt(q.pts[0].p)));   // a drawn line's tag at that price says it already
    for (const d of list) {
      for (const l of box(d, W, B)?.lines || []) if ((l.end >= W || D.selected === d.id) && !there.has(env.fmt(l.price))) tag(l.price, l.color);
    }
  }
  const quietAxis = (d) => d.type === 'frvp' || d.type === 'callout' || d.type === 'brush' || d.type === 'highlight' || (d.type === 'path' && d.pts.length > 10);
  const points = (d) => (d.type === 'path' && d.pts.length <= 10 ? d.pts.map((_, i) => String(i + 1)) : null);

  // ---- the hint bar over the chart: while a tool that needs more than a click or two is on, for a finger the pitchforks' names
  // too (their icons are alike), and how long a range is while it is placed or dragged ------------------------------------------------------
  let mini = null;
  const long = (d) => { const b = d.pts.length && box(d, Infinity); return b ? lengthOf(d, b) : ''; };
  function hint(t = D.tool) {
    const wrap = env.el.parentElement;
    if (!wrap) return;
    const finger = press.type !== 'mouse' || matchMedia('(pointer: coarse)').matches, fork = finger && DrawTools.forms[t]?.type === 'pitchfork';
    const held = t === 'select' && D.drag?.moved ? D.list.get(D.drag.id) : null, dragged = held?.type === 'frvp' ? long(held) : '';
    if (!PLACES.has(t) && !fork && !dragged) { if (mini) mini.hidden = true; return; }
    if (!mini) {
      const btn = (act, text, fn) => { const b = el('button', { type: 'button', textContent: text }); b.dataset.act = act; b.onclick = guard(fn); return b; };
      mini = el('div', { id: 'dt-mini' }, el('span'), btn('back', 'Undo point', pathBack), btn('done', 'Done', () => { if (D.tool === 'path') pathEnd(); else k.setTool('select'); }));
      mini.setAttribute('role', 'status');
      wrap.append(mini);
    }
    const c = t === 'path' ? pathHere() : D.creating, tap = finger ? 'tap' : 'click', n = c?.kind === 'range' ? long(c) : '';
    mini.querySelector('span').textContent = dragged || (t === 'path' ? `Path: ${tap} each point, ${finger ? 'Done' : 'double-click'} to end`
      : fork ? `${DrawTools.tools[t][0]}: tap three points`
      : t !== 'frvp' ? `${DrawTools.names[t]}: draw. ${finger ? 'Done to stop' : 'Esc or Done to stop'}`
      : `Range volume profile: ${c?.kind !== 'range' ? `drag, or ${tap} where it starts and ends` : `${c.pid != null && !c.second ? 'let go' : tap} where it ends${n && ` (${n})`}`}`);
    const back = mini.querySelector('[data-act=back]'), done = mini.querySelector('[data-act=done]'), away = t === 'frvp' || fork;
    back.hidden = t !== 'path';
    back.disabled = !c;
    done.hidden = !!dragged;
    done.textContent = away ? '✕' : 'Done';
    done.title = away ? 'Put the tool away (Esc)' : '';
    mini.hidden = false;
  }

  // ---- the tool column: every tool a button, or one button a group ------------------------------------------------------------------------
  const bar = env.ui.bar, groupOf = (t) => DrawTools.groups.find((g) => g.tools.includes(t));
  let cur = {}, list = null;   // cur: group -> its tool on the button (the one used last here); list: the open group's {box, group, button}
  const grouped = () => bar.classList.contains('grouped');
  const button = (t) => bar.querySelector(`[data-tool="${t}"]`);
  function column() {
    try { cur = JSON.parse(localStorage.getItem('drawGroups') || '{}') || {}; } catch { cur = {}; }
    const rest = bar.querySelector('[data-act=paste]');
    for (const g of DrawTools.groups) {
      const box = el('div', { className: `dg${g.tools.length > 1 ? ' many' : ''}` });
      box.dataset.group = g.id;
      box.setAttribute('role', 'group');
      box.setAttribute('aria-label', g.name);
      for (const t of g.tools) {
        let b = button(t);
        if (!b) {
          b = el('button', { type: 'button', title: DrawTools.tools[t][2], innerHTML: DrawTools.icon(t) });
          b.dataset.tool = t;
        }
        box.append(b);
      }
      rest.before(box);
      if (!g.tools.includes(cur[g.id])) cur[g.id] = g.tools[0];
      button(cur[g.id]).classList.add('cur');
    }
    onMenuPress(bar, '#draw-bar.grouped .dg', guard((box) => openList(box.dataset.group)));   // a right-click, a long press
    bar.addEventListener('click', guard((e) => {
      const b = e.target.closest?.('.dg button.cur'), g = b && groupOf(b.dataset.tool);
      if (!g || !grouped() || g.tools.length < 2 || e.defaultPrevented) return;
      const r = b.getBoundingClientRect(), mouse = press.type === 'mouse';
      const corner = mouse && e.detail && e.clientX >= r.right - 12 && e.clientY >= r.bottom - 12;
      // the corner triangle; for a finger the button already on: the first tap picked the tool shown
      if (!corner && !(list?.group === g.id) && !(!mouse && e.detail && D.tool === b.dataset.tool)) return;
      e.preventDefault();
      e.stopPropagation();
      if (list?.group === g.id) closeList(); else openList(g.id);
    }), true);
    bar.addEventListener('keydown', guard((e) => {
      const b = e.target.closest?.('.dg button'), g = b && groupOf(b.dataset.tool);
      if (e.key !== 'ArrowRight' || !g || !grouped() || g.tools.length < 2) return;
      e.preventDefault();
      e.stopPropagation();   // not the chart's scroll
      openList(g.id, true);
    }));
    bar.addEventListener('scroll', () => closeList());
    window.addEventListener('resize', () => closeList());
    window.addEventListener('blur', () => closeList());
    document.addEventListener('pointerdown', (e) => { if (list && !e.target.closest?.('#dt-list') && e.target.closest?.('.dg')?.dataset.group !== list.group) closeList(); }, true);
    new ResizeObserver(guard(fit)).observe(bar);
    fit();
  }
  // Flat while every button fits the column's height, else grouped; always grouped in a phone's row
  function fit() {
    if (!bar.clientHeight) return;   // hidden
    const was = grouped();
    bar.classList.remove('grouped');
    const flat = bar.classList.contains('col') && bar.scrollHeight <= bar.clientHeight;
    bar.classList.toggle('grouped', !flat);
    for (const g of DrawTools.groups) if (g.tools.length > 1) for (const t of g.tools) { if (flat) button(t).removeAttribute('aria-haspopup'); else button(t).setAttribute('aria-haspopup', 'menu'); }
    if (was !== !flat) closeList();
  }
  function closeList(focus = false) {
    if (!list) return;
    const { box, opener } = list;
    list = null;
    box.remove();
    opener.setAttribute('aria-expanded', 'false');
    if (focus) opener.focus();
  }
  function openList(id, focus = false) {
    const g = DrawTools.groups.find((x) => x.id === id);
    closeList();
    if (!g || g.tools.length < 2) return;
    const opener = button(cur[id]), box = el('div', { id: 'dt-list' }), finger = press.type !== 'mouse';
    box.setAttribute('role', 'menu');
    box.setAttribute('aria-label', g.name);
    if (finger) box.classList.add('finger');
    for (const t of g.tools) {
      const [text, keys] = DrawTools.tools[t], b = el('button', { type: 'button' }), on = t === cur[id];
      b.innerHTML = button(t).innerHTML;   // its icon
      b.append(el('span', { textContent: text }), ...(keys && !finger ? [el('kbd', { textContent: keys })] : []), el('i', { className: 'ck', textContent: on ? '✓' : '' }));
      b.dataset.pick = t;
      b.setAttribute('role', 'menuitemradio');
      b.setAttribute('aria-checked', String(on));
      b.onclick = guard(() => { closeList(); k.setTool(t); });
      box.append(b);
    }
    box.addEventListener('keydown', (e) => {
      const items = [...box.children], i = items.indexOf(document.activeElement);
      const j = { ArrowDown: i + 1, ArrowUp: i < 0 ? -1 : i - 1, Home: 0, End: items.length - 1 }[e.key];
      if (e.key !== 'Tab' && e.key !== 'Enter' && e.key !== ' ') e.preventDefault();
      e.stopPropagation();   // keys here are not chart shortcuts
      if (e.key === 'Escape' || e.key === 'ArrowLeft' || e.key === 'Tab') closeList(e.key !== 'Tab');
      else if (j != null) items[(j + items.length) % items.length].focus();
    });
    document.body.append(box);   // on the page: the column scrolls, and would cut it off
    list = { box, group: id, opener };
    opener.setAttribute('aria-expanded', 'true');
    const r = opener.getBoundingClientRect(), m = box.getBoundingClientRect(), side = bar.classList.contains('col');
    const x = side ? r.right + 6 : r.left, y = side ? r.top - 4 : bar.getBoundingClientRect().top - m.height - 6;
    box.style.left = `${Math.max(4, Math.min(x, innerWidth - m.width - 4))}px`;
    box.style.top = `${Math.max(4, Math.min(y, innerHeight - m.height - 4))}px`;
    if (focus) (box.querySelector('[aria-checked=true]') || box.firstChild).focus();
  }
  function picked(t) {   // a tool picked, by whichever way: on its group's button; a path being placed is kept
    const c = pathHere();
    if (path && t !== 'path') {
      path = null;
      if (c?.placed > 1) add('path', c.pts.slice(0, c.placed), c.style, false);
    }
    closeList();
    hint(t);
    const g = groupOf(t);
    if (!g || !cur[g.id] || cur[g.id] === t) return;
    button(cur[g.id])?.classList.remove('cur');
    cur[g.id] = t;
    button(t)?.classList.add('cur');
    try { localStorage.setItem('drawGroups', JSON.stringify(cur)); } catch { /* private mode */ }
  }

  // ---- settings: rows of their own beside the other tools' (index.html #draw-edit), served by the same code (data-k: a style) ---------------------
  const ed = env.ui.edit;
  const LEVELS = { vpPoc: 'poc', vpVah: 'vah', vpVal: 'val' };
  function rows() {
    const opt = (list) => list.map(([v, t]) => `<option value="${v}">${t}</option>`).join('');
    const row = (f, label, html, cls = '') => `<label class="df ${cls}" data-f="${f}"><span class="lb">${label}</span>${html}</label>`;
    const color = (key, title) => `<input type="color" data-k="${key}" title="${title}" aria-label="${title}">`;
    const chk = (key, text) => `<label class="chk"><input type="checkbox" data-k="${key}"> <span class="l">${text}</span></label>`;
    const lv = (f, box, name) => `<div class="df dt-lv" data-f="${f}">${box}<output data-lv="${name}"></output><button type="button" data-act="lv-line" data-lv="${name}">Line</button><button type="button" data-act="lv-alert" data-lv="${name}">Alert</button></div>`;
    const html = `<label class="df" data-f="fork"><span class="lb">Type</span><select data-k="fork" aria-label="Type">${opt([['andrews', 'Andrews'], ['schiff', 'Schiff'], ['mschiff', 'Modified Schiff']])}</select></label>
      ${row('midColor', 'Middle line', color('midColor', 'Middle line'))}
      <label class="df" data-f="thick" title="Thickness"><span class="lb">Thickness</span><span class="s">thick</span><input type="number" data-k="thick" min="4" max="60"></label>
      <label class="df chk" data-f="arrowEnd"><input type="checkbox" data-k="arrowEnd"> <span class="s">arrow</span><span class="l">Arrow at the end</span></label>
      <label class="df dt-lines" data-f="lines"><span class="lb">Text</span><textarea data-k="text" rows="2" maxlength="500" placeholder="text" aria-label="Text"></textarea></label>
      ${row('vpFrom', 'From', '<input type="datetime-local" data-t="from" aria-label="From">')}
      <label class="df" data-f="vpTo" title="Where the range ends"><span class="lb">To</span><span class="s">to</span><select data-t="to" aria-label="To"></select></label>
      ${row('vpToAt', '', '<input type="datetime-local" data-t="at" aria-label="To, a time">')}
      <div class="df dt-h" data-f="vpH1">Volume</div>
      <label class="df" data-f="vpMode"><span class="lb">Show</span><select data-k="volMode" aria-label="Show" title="Total, up and down, or delta volume">${opt([['total', 'Total'], ['updown', 'Up / down'], ['delta', 'Delta']])}</select></label>
      <small class="df dt-note" data-f="vpHint">Up and down as the Session and Periodic profiles split them, not the footprint's bid and ask.</small>
      ${row('vpRows', 'Rows', `<select data-k="rowsLayout" aria-label="Rows">${opt([['rows', 'Number of rows'], ['ticks', 'Ticks per row']])}</select><input type="number" data-k="rowSize" min="1" max="5000" aria-label="How many">`)}
      ${row('vpVa', 'Value area', `<input type="number" data-k="vaPercent" min="1" max="100" aria-label="Value area percent"><span>%</span><select data-k="vaMethod" aria-label="Where the value area stops" title="Stops before a row that would pass the percent (TradingView's), or includes it">${opt([['tv', 'Stops before'], ['least', 'Includes the last row']])}</select>`)}
      ${row('vpData', 'Volume from', `<select data-k="data" aria-label="Volume from" title="Trades, as the Session Volume Profile counts; 1-minute bars, as the Periodic one does">${opt([['auto', 'Trades, else 1-minute bars'], ['bars', '1-minute bars']])}</select>`)}
      <div class="df" data-f="vpRoll" title="After a contract roll the part before it moves by the roll's spread, as the other profiles' Shift At Roll">${chk('rollShift', 'Shift at roll')}</div>
      <small class="df dt-note" data-f="vpNote"></small>
      <div class="df dt-h" data-f="vpH2">Look</div>
      <label class="df" data-f="vpColor" title="Value area color"><span class="lb">Value area</span>${color('color', 'Value area color')}</label>
      ${row('vpOut', 'Outside it', color('outColor', 'Outside the value area'))}
      ${row('vpDown', 'Down, inside', color('downColor', 'Down volume, value area'))}
      ${row('vpDownOut', 'Down, outside', color('outDownColor', 'Down volume, outside'))}
      ${row('vpFill', 'Fill opacity', '<input type="number" data-k="fillOpacity" min="0" max="100" step="5" aria-label="Fill opacity"><span>%</span>')}
      ${row('vpWide', 'Width', '<input type="number" data-k="profWidth" min="1" max="100" step="5" aria-label="Width, percent of the range"><span>% of the range</span>')}
      <div class="df" data-f="vpSide"><span class="lb">Side</span><select data-k="side" aria-label="Side">${opt([['left', 'Left'], ['right', 'Right']])}</select>${chk('behind', 'Behind the bars')}</div>
      <div class="df dt-h" data-f="vpH3">Levels</div>
      ${lv('vpPoc', `${chk('showPoc', 'POC')}${color('pocColor', 'POC color')}`, 'poc')}
      ${lv('vpVah', `${chk('showVa', 'VAH / VAL')}${color('vaColor', 'VAH and VAL color')}`, 'vah')}
      ${lv('vpVal', '<span class="dt-sp"></span>', 'val')}
      <div class="df" data-f="vpExt">${chk('extendPoc', 'Extend POC')}${chk('extendVa', 'Extend VAH / VAL')}</div>
      ${row('vpExtTo', 'They end', `<select data-k="extendTo" aria-label="Extended lines end">${opt([['touch', 'Where price touches them'], ['edge', "At the chart's edge"]])}</select>`)}
      <div class="df" data-f="vpLabels">${chk('labels', 'Names and prices')}${chk('showPrice', 'Price on the axis')}</div>
      <div class="df" data-f="vpLine"><span class="lb">Width</span><select data-k="width" aria-label="Line width">${[1, 2, 3, 4, 5, 6, 8].map((n) => `<option>${n}</option>`).join('')}</select><span class="dt-w">Line</span><select data-k="dash" aria-label="Line style">${opt([['solid', 'solid'], ['dashed', 'dashed'], ['dotted', 'dotted']])}</select></div>
      ${row('vpText', 'Text', '<input data-k="text" type="text" maxlength="500" placeholder="label" size="12" aria-label="Text">')}`;
    const t = el('template', { innerHTML: html });
    ed.querySelector('[data-f=tab]').before(t.content);
    const cur_ = () => { const d = D.list.get(D.selected); return d?.type === 'frvp' ? d : null; };
    ed.addEventListener('change', guard((e) => {   // From, To and the To list: no style, saved here as one step
      const which = e.target.dataset?.t, d = which && cur_();
      if (!d) return;
      if (which === 'to') pickTo(d, e.target.value);
      else typed(d, which === 'from' ? 'from' : 'to', ax.input.toMs(e.target.value));
    }));
    ed.addEventListener('click', guard((e) => {
      const b = e.target.closest?.('button[data-lv]'), d = b && cur_(), ans = d && answer(d, now());
      if (!ans || ans[b.dataset.lv] == null) return;
      if (b.dataset.act === 'lv-line') levelLine(d, b.dataset.lv, ans); else env.alertAt?.(ans[b.dataset.lv]);
    }));
  }
  function levelLine(d, lv, ans) {   // a horizontal ray of its own at the level, from the range's end, named after the trade date it starts on
    const B = now(), t = isOpen(d, B) ? B.t(B.n - 1) : d.pts[1].t, price = ans[lv], a = B.n ? F.holding(B, d.pts[0].t) : null;
    const day = a != null ? B.session(a).day : sessionDay(ans.begun ?? d.pts[0].t), label = `${lv.toUpperCase()} ${fmtDay.format(new Date(`${day}T12:00:00Z`))}`;
    add('hray', [{ t, p: price }], { ...DRAW_DEFAULTS.hray, ...k.lastStyle('hray'), color: lv === 'poc' ? d.style.pocColor : d.style.vaColor, text: label }, false);
    env.toast(`Line added: ${label}, ${env.fmt(price)}`);
  }
  const small = (type, wide) => ({ frvp: ['vpColor', 'vpMode', 'vpTo', ...(wide ? ['vpText'] : [])], callout: wide ? ['lines'] : [], pitchfork: ['fork'], highlight: ['thick', 'fillOpacity'] }[type]);
  function edit(d) {
    ed.dataset.type = d.type;
    const at = (f) => ed.querySelector(`[data-f=${f}]`), lv = at('levels');
    lv.title = d.type === 'pitchfork' ? 'Levels: each a pair of lines, 1 through the two points' : 'Fib levels';
    lv.querySelector('input').placeholder = d.type === 'pitchfork' ? '0.5, 1' : '0, 0.236, 0.382, 0.5, 0.618, 0.786, 1';
    if (d.type !== 'frvp') return;
    const room = env.el.clientWidth;   // on a narrow chart (a phone, a layout's, an iPad beside the panel) the small bar keeps to two rows: the rest is under ⚙
    ed.classList.toggle('tight', room < 740);
    for (const [f, px] of [['tab', 1000], ['tpl', 1000], ['vpText', 820]]) if (room < px) at(f).classList.remove('c');
    const B = now(), s = d.style, focus = document.activeElement, set = (e, v) => { if (e !== focus && e.value !== v) e.value = v; };
    const split = s.volMode === 'updown' || s.volMode === 'delta', ans = answer(d, B), to = at('vpTo').querySelector('select'), { items, at: here } = toList(d, B);
    for (const [f, on] of [['vpHint', split], ['vpDown', split], ['vpDownOut', split], ['vpToAt', !s.follow], ['vpData', !B.v.ext], ['vpRoll', !B.v.ext], ['vpExtTo', (s.extendPoc && s.showPoc) || (s.extendVa && s.showVa)]]) at(f).hidden = !on;
    set(at('vpFrom').querySelector('input'), ax.input.toInput(d.pts[0].t));
    set(at('vpToAt').querySelector('input'), ax.input.toInput(d.pts[1].t));
    if (to !== focus || to.dataset.at !== here) {
      to.replaceChildren(...items.map(([v, text, , short]) => new Option((!D.full && room < 740 && short) || text, v)));
      to.value = to.dataset.at = here;
    }
    at('vpNote').textContent = trouble(d, { B, ans }) || (ans ? notes(d, ans).join(' · ') : 'counting');
    for (const [f, name] of Object.entries(LEVELS)) {
      const box = at(f), price = ans?.[name];
      box.querySelector('output').textContent = `${name.toUpperCase()} ${price == null ? '–' : env.fmt(price)}`;
      for (const b of box.querySelectorAll('button')) {
        const alert = b.dataset.act === 'lv-alert';
        b.hidden = alert && env.canAlert?.() === false;
        b.disabled = price == null;
        b.title = !alert ? 'A horizontal line of its own at this price' : isOpen(d, B) ? "At today's price of the level. It does not move with the profile." : 'An alert at this price';
      }
    }
  }
  // Outside the value area a row is grey. Split into up and down, greys don't say which side it is: then dim forms of the
  // two colors inside it, and grey again with the total (unless they were chosen).
  const dim = (hex, grey) => `#${[1, 3, 5].map((i) => Math.round(0.45 * parseInt(hex.slice(i, i + 2), 16) + 0.55 * parseInt(grey.slice(i, i + 2), 16)).toString(16).padStart(2, '0')).join('')}`;
  function edited(d, key) {   // a style just changed in the settings
    if (d.type !== 'frvp') return;
    const s = d.style, { outColor, outDownColor } = DrawTools.defaults.frvp;
    if (key === 'rowsLayout') d.style = { ...s, rowSize: s.rowsLayout === 'ticks' ? 1 : 200 };
    if (key !== 'volMode') return;
    const greys = [outColor, outDownColor], dims = [dim(s.color, outColor), dim(s.downColor, outDownColor)], [from, to] = s.volMode === 'total' ? [dims, greys] : [greys, dims];
    if (s.outColor === from[0] && s.outDownColor === from[1]) d.style = { ...s, outColor: to[0], outDownColor: to[1] };
  }
  function saved(d) {   // a callout just placed: its text next
    if (d.type !== 'callout') return;
    if (window.innerWidth < 760) { D.full = true; k.renderEdit(); }
    setTimeout(() => { const t = ed.querySelector('[data-f=lines] textarea'); t?.focus(); t?.select(); }, 0);
  }

  guard(column)();
  guard(rows)();
  const G = (fn, other) => guard(fn, other);
  return {
    own, draw: G(draw), handles: G(handlesOf, []), near: G(near, false), edge: G(edge, null), still: G(still, false), tap: G(tap, false),
    grip: (d) => (d.type === 'brush' || d.type === 'highlight' ? 'body' : null),   // a stroke moves whole
    down: G(down, true), move: G(move), up: G(up), drag: G(dragRange, true), key: G(key, false), finish: G(finish, false), picked: G(picked),
    tool: (t) => DrawTools.forms[t] || null, placed: G((c) => { if (c.tool === 'ray') aim(c); }), saved: G(saved),
    name: G(name, null), detail: G(detail, null), points: G(points, null), quiet: G(quietAxis, false), axis: G(axis), under,
    small, edit: G(edit), edited: G(edited),
    stale: G(() => { epoch += 1; prim.update(); }), step: G(() => { if (drawn.size || res.size) prim.update(); }),
    ibkr: G(ibkr, true),
    box: (d, W = paneW()) => box(d, W), toList, pickTo, typed, tick,   // (the tests')
  };
}
