'use strict';
/* Chart drawing for Lightweight Charts (series primitives): the right-edge volume profile, anchored VWAP and the
   ports of the Tatanka NinjaTrader indicators' OnRender.
   Right-edge profiles arrive from the server in whole ticks: {kind, start, end, p0, tick, v:[...], d:[...], poc, val, vah}. */

const PROFILE_COLORS = {
  va: 'rgba(91, 156, 246, 0.30)',
  out: 'rgba(139, 150, 165, 0.16)',
  poc: 'rgba(255, 152, 0, 0.70)',
  pocLine: 'rgba(255, 152, 0, 0.90)',
  vaLine: 'rgba(91, 156, 246, 0.60)',
};
const MIN_ROW_PX = 3;   // rows are grouped so each is at least this tall
const NUM_FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';   // style.css --num: the app's numbers
// Treasury futures in 32nds, as CME, NinjaTrader and TradingView quote them: ZB 115'16 = 115 + 16/32, ZN 110'165 =
// 110 + 16.5/32, ZF 108'162 = 16.25/32, ZT 104'057 = 5.75/32 (the last digit: eighths of a 32nd, 0 1 2 3 5 6 7 8).
const BOND_TICK = { ZT: 1 / 256, ZF: 1 / 128, ZN: 1 / 64, TN: 1 / 64, ZB: 1 / 32, UB: 1 / 32, TWE: 1 / 32 };
const bondTick = (root) => BOND_TICK[String(root || '').toUpperCase()] || 0;
function bond32(p, tick) {
  if (p == null || !Number.isFinite(Number(p))) return '';
  p = Number(p);
  const per = Math.round(1 / tick), n = Math.round(Math.abs(p) / tick), whole = Math.floor(n / per);
  const x32 = (n - whole * per) * tick * 32, t = Math.floor(x32 + 1e-9);
  const tail = tick < 1 / 32 ? String(Math.floor((x32 - t) * 10 + 1e-9)) : '';
  return `${p < 0 && n ? '-' : ''}${whole}'${String(t).padStart(2, '0')}${tail}`;
}
// A typed price: 110'165, 110'16.5, 110'16 or 110-165 in 32nds, else a plain number (110.515625, 7,450.25).
function parse32(text, tick = 0) {
  const s = String(text ?? '').trim().replace(/,/g, '');
  const m = /^([+-]?)(\d+)['-](\d\d?)(?:\.?(\d))?$/.exec(s);
  if (!m) return parseFloat(s);
  const eighth = { 0: 0, 1: 0.125, 2: 0.25, 3: 0.375, 5: 0.5, 6: 0.625, 7: 0.75, 8: 0.875 }[m[4] ?? 0] ?? Number(m[4]) / 10;
  if (Number(m[3]) > 31) return NaN;
  const v = (m[1] === '-' ? -1 : 1) * (Number(m[2]) + (Number(m[3]) + eighth) / 32);
  return tick ? Math.round(v / tick) * tick : v;
}

// Price-axis tags from this app's primitives (drawn lines, alerts, the studies' price boxes) don't cover each other.
// The chart library spaces its own labels, not these, so two at one price showed only the last drawn. Every tag goes
// through here: once per paint, all of them are sorted by price and tags that would overlap are spread evenly around
// the middle of their prices, as TradingView stacks them. An owner hands over its whole list each time (an empty one
// too) and drops it when it leaves the chart.
const axisStack = {
  owners: new Map(),   // primitive -> its tags, each with its own price's coordinate as raw()
  pos: new Map(),      // tag -> where it is drawn
  laid: false,
  height: 19,          // a tag's height in px, for the axis font (app.js sets it)
  // The chart's own last-price label, and the countdown just under it: [its centre, the tags' heights it takes], or
  // null. Not this app's to move: the tags go around it (they were painted over it, the live price unreadable).
  anchor: null,
  views(owner, list) {
    const tags = list.map((v) => {
      const t = { ...v, raw: v.coordinate };
      t.coordinate = () => axisStack.at(t);
      return t;
    });
    this.owners.set(owner, tags);
    this.laid = false;
    return tags;
  },
  drop(owner) { if (this.owners.delete(owner)) this.laid = false; },
  at(t) {
    if (!this.laid) this.layout();
    return this.pos.has(t) ? this.pos.get(t) : t.raw();
  },
  layout() {
    this.laid = true;
    queueMicrotask(() => { this.laid = false; });   // good for this paint; prices move between paints
    this.pos.clear();
    const items = [];
    for (const tags of this.owners.values()) {
      for (const t of tags) {
        let y = null;
        try { y = (!t.visible || t.visible()) ? t.raw() : null; } catch { y = null; }
        if (y != null && Number.isFinite(y) && y > -50) items.push({ t, y, n: 1 });
      }
    }
    const h = this.height, groups = [];
    let fixed = null;
    try { fixed = this.anchor ? this.anchor() : null; } catch { fixed = null; }
    if (fixed && Number.isFinite(fixed[0]) && items.length) {   // one block of n slots, its first at the live price
      // sorted at the live price, not the block's middle: a tag priced just under it goes below (the countdown's too)
      items.push({ t: null, y: fixed[0], n: fixed[1], fixed: true });
    }
    items.sort((a, b) => a.y - b.y);
    const slots = (g) => g.items.reduce((n, x) => n + x.n, 0);
    const top = (g) => {   // a slot's centre: a group with the anchor stays where it is; others centre on their prices
      let before = 0;
      for (const x of g.items) {
        if (x.fixed) return x.y - before * h;
        before += x.n;
      }
      return g.sum / g.items.length - (slots(g) - 1) * h / 2;
    };
    for (const it of items) {
      groups.push({ items: [it], sum: it.y });
      while (groups.length > 1) {   // overlapping the group above: one group, centred on all their prices
        const g = groups[groups.length - 1], above = groups[groups.length - 2];
        if (top(above) + slots(above) * h <= top(g)) break;
        above.items.push(...g.items);
        above.sum += g.sum;
        groups.pop();
      }
    }
    for (const g of groups) {
      let y = top(g);
      for (const it of g.items) { if (it.t) this.pos.set(it.t, y); y += it.n * h; }
    }
  },
};

// Index of the first bar opening at or after ms, or -1.
function barIndexFrom(bars, ms) {
  let lo = 0, hi = bars.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (bars[m].t < ms) lo = m + 1; else hi = m; }
  return lo < bars.length ? lo : -1;
}
// Index of the last bar opening at or before ms, or -1.
function barIndexTo(bars, ms) {
  let lo = 0, hi = bars.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (bars[m].t <= ms) lo = m + 1; else hi = m; }
  return lo - 1;
}

function hline(ctx, y, x0, x1, color, dash) {
  if (y == null) return;
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1;
  ctx.setLineDash(dash);
  ctx.beginPath();
  ctx.moveTo(x0, Math.round(y) + 0.5);
  ctx.lineTo(x1, Math.round(y) + 0.5);
  ctx.stroke();
  ctx.restore();
}

// Draws one profile. dir +1 grows right from xBase (session profiles), -1 grows left (right-edge profile).
function drawProfile(ctx, p, rowTicks, priceY, xBase, maxLen, dir, lineX0, lineX1) {
  const tick = p.tick, base = Math.round(p.p0 / tick);
  const rows = new Map();
  for (let i = 0; i < p.v.length; i++) {
    if (!p.v[i]) continue;
    const r = Math.floor((base + i) / rowTicks);
    rows.set(r, (rows.get(r) || 0) + p.v[i]);
  }
  let max = 0;
  rows.forEach((v) => { if (v > max) max = v; });
  if (!max) return;
  const val = Math.round(p.val / tick), vah = Math.round(p.vah / tick);
  const pocRow = Math.floor(Math.round(p.poc / tick) / rowTicks);
  rows.forEach((v, r) => {
    const lo = r * rowTicks, hi = lo + rowTicks - 1;
    const yTop = priceY((hi + 0.5) * tick), yBot = priceY((lo - 0.5) * tick);
    if (yTop == null || yBot == null) return;
    const h = Math.max(1, yBot - yTop - (yBot - yTop > 3 ? 1 : 0));
    const len = (v / max) * maxLen;
    ctx.fillStyle = r === pocRow ? PROFILE_COLORS.poc : hi >= val && lo <= vah ? PROFILE_COLORS.va : PROFILE_COLORS.out;
    ctx.fillRect(dir > 0 ? xBase : xBase - len, yTop, len, h);
  });
  hline(ctx, priceY(p.poc), lineX0, lineX1, PROFILE_COLORS.pocLine, []);
  hline(ctx, priceY(p.vah), lineX0, lineX1, PROFILE_COLORS.vaLine, [4, 3]);
  hline(ctx, priceY(p.val), lineX0, lineX1, PROFILE_COLORS.vaLine, [4, 3]);
}

function drawProfiles(ctx, size, chart, series, s) {
  const bars = s.bars;
  if (!bars.length || (!s.sessions.length && !s.range)) return;
  const priceY = (p) => series.priceToCoordinate(p);
  const ref = bars[bars.length - 1].c, a = priceY(ref), b = priceY(ref + s.tick);
  if (a == null || b == null) return;
  const rowTicks = Math.max(1, Math.ceil(MIN_ROW_PX / Math.max(Math.abs(b - a), 1e-6)));
  const ts = chart.timeScale(), spacing = ts.options().barSpacing;
  for (const p of s.sessions) {
    const i0 = barIndexFrom(bars, p.start), i1 = barIndexTo(bars, p.end);
    if (i0 < 0 || i1 < i0) continue;
    const xa = ts.logicalToCoordinate(i0), xb = ts.logicalToCoordinate(i1);
    if (xa == null || xb == null) continue;
    // pinned to the left edge while the session's start is scrolled off but the rest is on screen
    const x0 = Math.max(xa - spacing / 2, 0), x1 = xb + spacing / 2;
    const maxLen = Math.min((x1 - x0) * 0.8, 260);
    if (x1 < 0 || x0 > size.width || maxLen < 8) continue;
    drawProfile(ctx, p, rowTicks, priceY, x0, maxLen, 1, x0, x1);
  }
  if (s.range) {
    const w = size.width, maxLen = Math.min(w * 0.22, 240);
    drawProfile(ctx, s.range, rowTicks, priceY, w - 1, maxLen, -1, w - maxLen, w);
  }
}

class ProfilePrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'bottom',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) =>
          drawProfiles(scope.context, scope.mediaSize, this.p.chart, this.p.series, this.getState())),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}

// Anchored VWAP, as TradingView's: the source x volume summed from the anchor bar on, over the volume, and with it the
// volume-weighted standard deviation of the source about that running VWAP (TradingView's ta.vwap, what its bands are
// made from), each bar's as of its close. The source is hlc3 (TradingView's default), close, ohlc4 or hl2. The sums
// are taken from the first bar's price, as the server's session VWAP takes them (studies.py Vwap): a square of ES's
// 6,800 holds the variance only in its last digits.
const AV_SOURCES = { hlc3: (b) => (b.h + b.l + b.c) / 3, close: (b) => b.c, ohlc4: (b) => (b.o + b.h + b.l + b.c) / 4, hl2: (b) => (b.h + b.l) / 2 };
class AnchoredVwapRun {
  constructor(src = 'hlc3') { this.f = AV_SOURCES[src] || AV_SOURCES.hlc3; this.ref = null; this.v = 0; this.pv = 0; this.p2v = 0; }
  step(b, commit = true) {   // [VWAP, standard deviation] as of this bar, or null before any volume
    const p = this.f(b), ref = this.ref ?? p, x = p - ref, v = this.v + b.v, pv = this.pv + x * b.v, p2v = this.p2v + x * x * b.v;
    if (commit) Object.assign(this, { ref, v, pv, p2v });
    if (!(v > 0)) return null;
    const m = pv / v;
    return [ref + m, Math.sqrt(Math.max(p2v / v - m * m, 0))];
  }
}
// A VWAP's band: k times its basis away (below for k < 0). The basis is the standard deviation, or for TradingView's
// Percentage bands 1% of the VWAP (a multiplier of 1 is 1%). The session and RTH VWAP's bands are the first kind.
const vwapBasis = (m, sd, pct) => (pct ? m / 100 : sd);
const vwapBand = (m, basis, k) => m + k * basis;
// The bar an anchor starts on. The anchor is a bar's open on any timeframe: on a longer one, the bar it falls in (time
// bars, periodMs long, or to periodMs(bar) when that is a function: where the bar really ends, an RTH chart's at the RTH
// close), not the next one; the next one when the bar before ended first (a session break, the night), or on bars of
// no fixed length. -1: no bar at or after it.
function anchoredStart(bars, anchorMs, periodMs = 0) {
  let i0 = barIndexTo(bars, anchorMs);
  const end = (b) => (typeof periodMs === 'function' ? periodMs(b) : b.t + periodMs);
  if (i0 < 0 || end(bars[i0]) <= anchorMs) i0 = barIndexFrom(bars, anchorMs);
  return i0;
}
// Its points from the anchor bar on: { time, value, sd } (just { time } before any volume).
function anchoredVwap(bars, anchorMs, timeOf, periodMs = 0, src = 'hlc3') {
  const i0 = anchoredStart(bars, anchorMs, periodMs), run = new AnchoredVwapRun(src), out = [];
  if (i0 < 0) return out;
  for (let i = i0; i < bars.length; i++) {
    const b = bars[i], x = run.step(b);
    out.push(x ? { time: timeOf(b), value: x[0], sd: x[1] } : { time: timeOf(b) });
  }
  return out;
}
// What a VWAP draws beside its lines: the fill between each band pair shown (behind everything else), and an anchored
// VWAP the ▲ under its anchor bar (a drag moves it: app.js) and its name right of the last bar. getState: [{ i0, vals
// ([VWAP, basis, its period] per bar from i0, or null), fills [{ k, color }], color, marker, name, bg: behind the name }],
// bar indexes on the chart's bars. A fill stops where there is no value (the RTH VWAP at night) and where the period
// changes (a session VWAP's next session): the VWAP starts over there.
class AnchoredVwapPrimitive {
  constructor(getState, lowAt) {
    this.getState = getState;
    this.lowAt = lowAt;   // a bar's low by index: where its ▲ goes
    this.p = null;
    const view = (z, draw) => ({ zOrder: () => z, renderer: () => (this.p ? { draw: (t) => t.useMediaCoordinateSpace((sc) => draw(sc.context, sc.mediaSize)) } : null) });
    this.views = [view('bottom', (ctx) => this.drawFills(ctx)), view('top', (ctx, size) => this.drawMarks(ctx, size))];
  }
  span(n) {   // the bars in view, one either side
    const r = this.p.chart.timeScale().getVisibleLogicalRange();
    return r ? [Math.max(0, Math.floor(r.from) - 1), Math.min(n - 1, Math.ceil(r.to) + 1)] : null;
  }
  drawFills(ctx) {
    const ts = this.p.chart.timeScale(), Y = (v) => this.p.series.priceToCoordinate(v);
    for (const a of this.getState() || []) {
      if (!a.fills.length || !a.vals.length) continue;
      const sp = this.span(a.i0 + a.vals.length);
      if (!sp) continue;
      const j0 = Math.max(a.i0, sp[0]), j1 = sp[1];
      for (const f of a.fills) {
        let up = [], dn = [], period;
        ctx.fillStyle = f.color;
        const flush = () => {   // the stretch so far as one shape
          if (up.length >= 2) {
            ctx.beginPath();
            up.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
            for (let i = dn.length - 1; i >= 0; i--) ctx.lineTo(dn[i][0], dn[i][1]);
            ctx.closePath();
            ctx.fill();
          }
          up = []; dn = [];
        };
        for (let i = j0; i <= j1; i++) {
          const v = a.vals[i - a.i0], x = ts.logicalToCoordinate(i);
          if (!v) { flush(); continue; }
          if (v[2] !== period) { flush(); period = v[2]; }
          if (x == null) continue;
          const yu = Y(vwapBand(v[0], v[1], f.k)), yd = Y(vwapBand(v[0], v[1], -f.k));
          if (yu == null || yd == null) continue;
          up.push([x, yu]); dn.push([x, yd]);
        }
        flush();
      }
    }
  }
  // The ▲'s tip, in the pane, or null (its bar not in view, the anchor before the bars loaded)
  markerAt(a) {
    if (!a.marker || !this.p) return null;
    const x = this.p.chart.timeScale().logicalToCoordinate(a.i0), y = this.p.series.priceToCoordinate(this.lowAt(a.i0));
    return x == null || y == null ? null : { x, y: y + 4 };
  }
  drawMarks(ctx, size) {
    const ts = this.p.chart.timeScale();
    ctx.save();
    ctx.font = `11px ${NUM_FONT}`;
    ctx.textBaseline = 'middle';
    for (const a of this.getState() || []) {
      const m = this.markerAt(a);
      if (m && m.x > -10 && m.x < size.width + 10) {
        ctx.fillStyle = a.color;
        ctx.strokeStyle = 'rgba(0, 0, 0, 0.6)';
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(m.x, m.y); ctx.lineTo(m.x - 5, m.y + 9); ctx.lineTo(m.x + 5, m.y + 9); ctx.closePath();
        ctx.fill(); ctx.stroke();
      }
      const v = a.vals.at(-1), x = ts.logicalToCoordinate(a.i0 + a.vals.length - 1), y = v && this.p.series.priceToCoordinate(v[0]);
      if (!a.name || x == null || y == null) continue;
      const w = ctx.measureText(a.name).width;   // right of the last bar; with no room there, over the line's end
      const [tx, ty] = x + 8 + w <= size.width - 2 ? [x + 8, y] : [Math.max(2, Math.min(x, size.width - 2) - w), y - 10];
      if (a.bg) { ctx.fillStyle = a.bg; ctx.fillRect(tx - 3, ty - 7, w + 6, 14); }   // the chart's background behind it: readable over the bars
      ctx.fillStyle = a.color;
      ctx.fillText(a.name, tx, ty);
    }
    ctx.restore();
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}

/* ---- Tatanka AMT Toolkit drawing: a port of the NinjaTrader OnRender (lines, zones, single prints,
   volume profiles, 80% Rule fill). The server sends the engine's frame; this only draws it. ---------- */
const argb = (c) => `rgba(${(c >>> 16) & 255}, ${(c >>> 8) & 255}, ${c & 255}, ${((c >>> 24) & 255) / 255})`;
const withAlpha = (c, transparency) => `rgba(${(c >>> 16) & 255}, ${(c >>> 8) & 255}, ${c & 255}, ${Math.floor(255 * (100 - transparency) / 100) / 255})`;
// FontSize(): tiny 10, small 12, large 18, huge 24, anything else (Normal, auto) 14, in Segoe UI.
const AMT_FONT = { tiny: 10, small: 12, large: 18, huge: 24 };
const amtFontPx = (size) => AMT_FONT[(size || '').toLowerCase()] || 14;
// Direct2D's own dash styles with flat caps, as the Toolkit makes them: Dash {2,2} and Dot {0,2} times the width.
// Zero-length dots with flat caps draw nothing in Direct2D, so a Dotted line is not seen on NinjaTrader either.
function amtDash(ctx, style, width) {
  ctx.lineCap = 'butt';
  if (style === 'Dotted') ctx.setLineDash([0, width * 2]);
  else if (style === 'Dashed') ctx.setLineDash([width * 2, width * 2]);
  else ctx.setLineDash([]);
}
// "Force on Top" names (IsTopLayer) for lines named otherwise.
const AMT_TOP_NAMES = { 'Profile POC': 'Developing POC', 'Profile VAH': 'Developing VAH', 'Profile VAL': 'Developing VAL',
  'Prev Day High': 'pdHigh', 'Prev Day Low': 'pdLow', 'Prev Month VAH': 'pmVAH', 'Prev Month VAL': 'pmVAL' };

// x of a logical (bar) position. Lightweight Charts' logicalToCoordinate takes whole bar indexes only (a
// fraction comes back as 0), so the part inside a bar is added from the bar spacing.
function logicalX(ts, l) {
  const i = Math.floor(l), x = ts.logicalToCoordinate(i);
  return x == null ? null : x + (l - i) * ts.options().barSpacing;
}

// x for an epoch-ms time on whatever bars the chart shows (time bars interpolate inside a bar).
function amtTimeX(ts, bars, ms, periodMs) {
  const n = bars.length;
  if (!n) return null;
  let logical;
  if (ms <= bars[0].t) logical = periodMs ? (ms - bars[0].t) / periodMs : 0;
  else if (ms >= bars[n - 1].t) logical = n - 1 + (periodMs ? (ms - bars[n - 1].t) / periodMs : 0);
  else {
    const i = barIndexTo(bars, ms);
    logical = i + (periodMs ? Math.min(1, (ms - bars[i].t) / periodMs) : 0);
  }
  return logicalX(ts, logical);
}

// NinjaTrader stamps a bar with its close, and GetXByTime(t) is the bar that closes at t: a start time lands on
// the bar before, the current bar's end on the current bar. Times with no bar closing there (after the 16:00-17:00
// break) take the first bar at or after them; past the last bar they run on by the bar period.
function amtCloseX(ts, bars, ms, periodMs) {
  if (!periodMs || !bars.length) return amtTimeX(ts, bars, ms, periodMs);
  const open = ms - periodMs, i = barIndexFrom(bars, open);
  if (i >= 0 && bars[i].t === open) return logicalX(ts, i);
  if (i >= 0) return logicalX(ts, barIndexFrom(bars, ms) >= 0 ? barIndexFrom(bars, ms) : i);
  return amtTimeX(ts, bars, open, periodMs);
}

function drawAmt(ctx, size, chart, series, s) {
  const d = s.amt;
  if (!d || !d.ready || !s.bars.length) return;
  const W = size.width, H = size.height, st = d.style || {};
  const ts = chart.timeScale(), spacing = Math.max(1, ts.options().barSpacing);
  const X = (ms) => amtCloseX(ts, s.bars, ms, s.periodMs);
  const XO = (ms) => amtTimeX(ts, s.bars, ms, s.periodMs);   // a bar's open time: the bar itself
  const Y = (p) => series.priceToCoordinate(p);
  const scale = W < 600 ? 0.8 : 1;   // phones only; NinjaTrader's sizes otherwise
  const xEnd = X(d.bar_end);

  // 80% Rule fill: the prior day's value area in each bar's own slot while the rule is active or confirmed
  if (st.show_fill) {
    for (const [s0, e0, vah, val, conf] of [...(d.samples || []), ...(d.fill ? [d.fill] : [])]) {   // fill: the forming bar's
      if (vah == null || val == null) continue;
      const xa0 = XO(s0), xb0 = XO(e0), ya = Y(vah), yb = Y(val);
      const xa = xa0 == null ? null : xa0 - spacing / 2, xb = xb0 == null ? null : xb0 - spacing / 2;
      if (xa == null || xb == null || ya == null || yb == null || xb < 0 || xa > W) continue;
      ctx.fillStyle = argb(conf ? st.fill_conf : st.fill_active);
      ctx.fillRect(xa, Math.min(ya, yb), Math.max(1, xb - xa), Math.abs(yb - ya));
    }
  }
  // zones: daily-level bands (full width) and single prints (from their start to past the last bar)
  for (const [top, bottom, start, color, bc, bw, bs] of d.zones || []) {
    const ya = Y(top), yb = Y(bottom);
    if (ya == null || yb == null || yb < 0 || ya > H) continue;
    const xa = start == null ? 0 : X(start), xb = start == null ? W : X(d.bar_end + 30 * 60000);
    if (xa == null || xb == null) continue;
    const x0 = Math.max(0, xa), w = Math.max(1, Math.min(W, xb) - x0);
    ctx.fillStyle = argb(color);
    ctx.fillRect(x0, ya, w, Math.max(1, yb - ya));
    if (bw > 0) { ctx.strokeStyle = argb(bc); ctx.lineWidth = bw; amtDash(ctx, bs, bw); ctx.strokeRect(x0, ya, w, yb - ya); }
  }
  // volume profiles: past ones end at their period's end; the developing one sits right of the last bar
  const profiles = [...(d.past || []), ...(d.profile ? [d.profile] : [])];
  for (const h of profiles) {
    if (!h || !h.v || !h.v.length) continue;
    let max = 0;
    for (const v of h.v) if (v > max) max = v;
    if (max <= 0) continue;
    const width = (st.profile_width ?? 50) * spacing;
    let anchor = X(h.end);
    if (anchor == null) continue;
    if (h.cur) anchor += ((st.profile_offset ?? 50) - (st.align_right ? 0 : (st.profile_width ?? 50))) * spacing;
    if (anchor + width < 0 || anchor - width > W) continue;
    for (let i = 0; i < h.v.length; i++) {
      if (!h.v[i]) continue;
      const price = h.p0 + i * h.step, ya = Y(price + h.step / 2), yb = Y(price - h.step / 2);
      if (ya == null || yb == null || yb < 0 || ya > H) continue;
      const w = h.v[i] / max * width, va = h.vah != null && price >= h.val && price <= h.vah;
      ctx.fillStyle = va ? withAlpha(st.c_va, st.va_transp) : withAlpha(st.c_out, st.out_transp);
      ctx.fillRect(st.align_right ? anchor - w : anchor, ya, Math.max(1, w), Math.max(1, yb - ya));
    }
  }
  // lines: past days first, then this frame; the chosen top layer (daily levels by default) last
  const pick = st.top_layer, want = AMT_TOP_NAMES[pick] || pick;
  const top = (l) => (pick === 'Daily Levels (All)' ? l[11] === 'Both' : pick === 'Spike Base' ? l[0].startsWith('Spike Base') : l[0] === want);
  const lines = [...(d.history || []), ...(d.lines || []).filter((l) => !top(l)), ...(d.lines || []).filter(top)];
  ctx.textBaseline = 'alphabetic';
  for (const [name, price, start, end, color, textColor, width, style, offset, fsize, label, extend] of lines) {
    let y = Y(price);
    if (y == null || y < -25 || y > H + 25) continue;
    const x1 = start == null || extend === 'Left' || extend === 'Both' ? 0 : X(start);
    const x2 = extend === 'Right' || extend === 'Both' ? W : (X(end) ?? W) + offset * spacing;
    if (width > 0 && x1 != null) {
      const w = Math.max(1, width), yy = w % 2 ? Math.round(y) + 0.5 : Math.round(y);
      ctx.strokeStyle = argb(color); ctx.lineWidth = w; amtDash(ctx, style, w);
      ctx.beginPath(); ctx.moveTo(Math.max(0, x1), yy); ctx.lineTo(Math.min(W, x2), yy); ctx.stroke();
    }
    if (!label || xEnd == null) continue;
    const px = amtFontPx(fsize) * scale;
    const text = `${name}: ${s.fmt(price)}`;
    ctx.font = `${px}px "Segoe UI", ${s.font}`;
    const est = Math.max(80 * scale, text.length * px * 0.56);   // the Toolkit's width estimate for the right-edge clamp
    let lx = name.startsWith('IB ') && st.ib_label_left && x1 != null ? x1 : xEnd + offset * spacing + 4;
    lx = Math.max(2, Math.min(lx, W - est - 4));
    if (extend === 'Both' && name && st.zones) {
      const z = (d.zones || []).find((q) => q[2] == null && Math.abs((q[0] + q[1]) / 2 - price) < s.tick * 0.01);
      if (z) y = Y(price - (z[0] - z[1]) / 4) ?? y;
    }
    ctx.fillStyle = argb(textColor || color);
    ctx.fillText(text, lx, y + 0.579 * px - 2);   // DirectWrite box top at y - size/2 - 2, Segoe UI's ascent
  }
  // RTH VWAP (7. RTH VWAP, off by default): over the lines, one segment per pair of bars within each day's window
  if (st.vwap && d.vwap) {
    const [col, w, sty] = st.vwap, pts = d.vwap_live ? [...d.vwap, d.vwap_live] : d.vwap;
    ctx.strokeStyle = argb(col); ctx.lineWidth = Math.max(1, w); amtDash(ctx, sty, w);
    let prev = null;
    for (const [t, v] of pts) {
      const x = XO(t), y = Y(v);
      if (x == null || y == null) { prev = null; continue; }
      if (prev != null && t - prev[0] <= 3 * 3600e3) { ctx.beginPath(); ctx.moveTo(prev[1], prev[2]); ctx.lineTo(x, y); ctx.stroke(); }
      prev = [t, x, y];
    }
  }
  ctx.setLineDash([]);
}
// A price marker's text: black on a light plot color, white on a dark one, as NinjaTrader picks it.
const amtTagText = (c) => ((((c >>> 16) & 255) * 299 + ((c >>> 8) & 255) * 587 + (c & 255) * 114) / 1000 > 150 ? '#000000' : '#ffffff');
const amtOpaque = (c) => `rgb(${(c >>> 16) & 255}, ${(c >>> 8) & 255}, ${c & 255})`;

// NinjaTrader's price markers: the Toolkit plots these lines' prices on the axis, each plot colored like its line
// (State.Configure sets the plot brushes from the settings).
const AMT_MARKERS = ['Developing POC', 'pmPOC', 'pmVAH', 'pmVAL', 'pmHigh', 'pmLow', 'pwHigh', 'pwLow', 'pdHigh', 'pdLow', 'IB High', 'IB Low'];

class AmtPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) =>
          drawAmt(scope.context, scope.mediaSize, this.p.chart, this.p.series, this.getState())),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  priceAxisViews() {
    const s = this.getState(), d = s && s.amt;
    if (!this.p || !d || !d.ready || !d.style?.price_tags) return axisStack.views(this, []);
    const Y = (p) => this.p.series.priceToCoordinate(p);
    return axisStack.views(this, (d.lines || []).filter((l) => AMT_MARKERS.includes(l[0])).map((l) => ({
      coordinate: () => Y(l[1]) ?? -100, text: () => s.fmt(l[1]), textColor: () => amtTagText(l[4]), backColor: () => amtOpaque(l[4]),
      visible: () => Y(l[1]) != null,
    })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}

/* ---- Tatanka TPO Profile drawing: a port of the NinjaTrader OnRender (letter boxes for recent days,
   outlines for older ones, POC and value area lines). The server sends the profiles; this only draws them.
   Letters sit one bar apart from the profile's first bar, as NinjaTrader draws them. ---------------------- */
const TPO_LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz';
const roundEven = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 ? r - 1 : r; };  // C# Math.Round
const hexRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) || 0);
const rgba = (c, a) => `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${a / 255})`;
const tpoLerp = (a, b, t) => { t = Math.max(0, Math.min(1, t)); return a.map((v, i) => roundEven(v + (b[i] - v) * t)); };

function tpoLine(ctx, x1, x2, y, color, width, dashed) {
  if (x1 == null || x2 == null || y == null) return;
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dashed ? [2 * width, 2 * width] : []);
  ctx.moveTo(x1, y);
  ctx.lineTo(x2, y);
  ctx.stroke();
  ctx.setLineDash([]);
}

// This app's width settings (the NinjaTrader TPO Profile has none), drawing only: [min, max, default] as nt_schema.json.
// One out of range or missing (an older server's schema) draws as its default: one bar a letter, as NinjaTrader.
const TPO_WIDTH = { LetterWidthBars: [0.1, 50, 1], ProfileWidthPercent: [10, 300, 100], BlockMinutes: [5, 240, 30] };
// Chart bars per letter column. Bars: Letter Width (Bars). Percent: a letter is that percent of its own block's time
// (d.block, the Block Size the letters were made with), so at 100 a row of every letter of the session spans the session.
function tpoBarsPerLetter(o, d) {
  const num = (n, v) => { const [lo, hi, def] = TPO_WIDTH[n]; return typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi ? v : def; };
  if (o.WidthMode !== 'Percent') return num('LetterWidthBars', o.LetterWidthBars);
  return num('ProfileWidthPercent', o.ProfileWidthPercent) / 100 * num('BlockMinutes', d.block ?? o.BlockMinutes) * 60_000 / d.col;
}

// ---- the stats under a profile and its 50% line: this app's own (the NinjaTrader TPO Profile has neither) ----------
// The stats lines: [setting, label, the answer's stat]; Δ HL is the high minus the low (tpoHl), in points and ticks.
const TPO_STATS = [['StatsVolume', 'Σ Vol', 'v'], ['StatsDeltaVolume', 'Δ Vol', 'dv'], ['StatsTrades', 'Σ NT', 'n'],
  ['StatsDeltaTrades', 'Δ NT', 'dn'], ['StatsRange', 'Δ HL', 'hl']];
const TPO_HB = { color: '#ffa500', width: [1, 4, 1], label: 'HB 50%' };   // the 50% line's defaults, as nt_schema.json
const tpoStatsOn = (o) => !!o && o.ShowStats !== false && TPO_STATS.some(([k]) => o[k] !== false);
// 438K, -3.7K, 1.23M: three significant digits, at most one decimal in thousands and two in millions
const tpoSig = (x, most) => Number(x.toFixed(Math.max(0, Math.min(most, 2 - Math.floor(Math.log10(x))))));
function tpoAbbr(n) {
  const a = Math.abs(Math.round(n)), sign = n < 0 && a ? '-' : '';
  if (a < 1000) return `${sign}${a}`;
  const k = tpoSig(a / 1e3, 1);
  return k < 1000 ? `${sign}${k}K` : `${sign}${tpoSig(a / 1e6, 2)}M`;
}
// The poll's answer for the developing profile (/api/tpo/live: s.live), when it is of this profile's window and no
// older than the answer the profile is from; else null.
const tpoLiveOf = (s, p) => (p.live && p.win && s.live?.win && s.live.win[0] === p.win[0] && s.live.win[1] === p.win[1]
  && (s.live.at ?? 0) >= (s.tpo?.at ?? 0) ? s.live : null);
// A profile's high and low, [high, low] (null: the answer has none, as an older server's). The developing profile's
// move as it trades: the newer poll's, and the chart's own bars in its window (its forming bar's high and low now).
function tpoHl(s, p) {
  const hl = tpoLiveOf(s, p)?.hl ?? p.hl;
  if (!hl || !p.live || !p.win || !s.bars?.length) return hl ?? null;
  let [hi, lo] = hl;
  for (let i = s.bars.length - 1; i >= 0 && s.bars[i].t >= p.win[0]; i--) {
    const b = s.bars[i];
    if (b.t < p.win[1]) { if (b.h > hi) hi = b.h; if (b.l < lo) lo = b.l; }
  }
  return [hi, lo];
}
// The stats block's lines, [text, color], in order: the ones switched on of the profile's stats (the developing
// profile's: the newer poll's). Δ lines in the chart's up and down colors by their sign (s.up, s.down), the others in
// text: n/a where the data isn't there, ≈ where it is approximate (tpo_service.window_stats).
function tpoStatLines(s, p, o, text) {
  const st = tpoLiveOf(s, p)?.stats ?? p.stats;
  if (!st || !tpoStatsOn(o)) return [];
  const up = s.up || '#00b4ff', down = s.down || '#ff5252', out = [];
  for (const [k, label, key] of TPO_STATS) {
    if (o[k] === false) continue;
    if (key === 'hl') {
      const hl = tpoHl(s, p);
      if (!hl) continue;
      const r = hl[0] - hl[1];
      out.push([`${label}: ${s.fmt ? s.fmt(r) : r}${s.tick ? ` (${Math.round(r / s.tick)})` : ''}`, text]);
      continue;
    }
    const v = st[key];
    const shown = v == null ? 'n/a' : `${st.approx?.includes(key) ? '≈' : ''}${tpoAbbr(v)}`;
    out.push([`${label}: ${shown}`, label[0] === 'Δ' && v ? (v > 0 ? up : down) : text]);
  }
  return out;
}
// The 50% line's width and dash (Solid, Dashed or Dotted, as Gap Analysis draws them); out of range: the defaults.
function tpoHbStroke(o) {
  const [lo, hi, def] = TPO_HB.width, w = Number.isInteger(o.HalfbackWidth) && o.HalfbackWidth >= lo && o.HalfbackWidth <= hi ? o.HalfbackWidth : def;
  return { w, dash: o.HalfbackStyle === 'Solid' ? [] : o.HalfbackStyle === 'Dotted' ? [w, 2 * w] : [2 * w, 2 * w] };
}
const tpoHbColor = (o) => (/^#[0-9a-f]{6}$/i.test(o.HalfbackColor || '') ? o.HalfbackColor : TPO_HB.color);

function drawTpo(ctx, size, chart, series, s) {
  const d = s.tpo;
  if (!d || !d.profiles.length || !s.bars.length) return;
  // a letter column is colMs wide: col (one chart bar) times the width settings' bars; X Offset is in x0, whole bars
  const W = size.width, H = size.height, o = s.set, colMs = d.col * tpoBarsPerLetter(o, d);
  const ts = chart.timeScale();
  // NinjaTrader's GetXByTime and GetYByValue return whole pixels: boxes abut without seams
  const X = (ms) => { const x = amtTimeX(ts, s.bars, ms, s.periodMs); return x == null ? null : Math.round(x); };
  const Y = (p) => { const y = series.priceToCoordinate(p); return y == null ? null : Math.round(y); };
  const cStart = hexRgb(o.StartColor), cEnd = hexRgb(o.EndColor), cTxt = hexRgb(o.TextColor);
  const poc = rgba(hexRgb(o.PocColor), 255), va = rgba(hexRgb(o.VaColor), 255), cPoly = hexRgb(o.PolyColor);
  const boxAlpha = Math.max(0, Math.min(255, roundEven((100 - o.BoxTransparency) * 2.55)));
  const fills = [];
  ctx.save();
  ctx.font = '10px Arial, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (const p of d.profiles) {
    const xs = [];
    const cx = (j) => xs[j] ?? (xs[j] = X(p.x0 + j * colMs));
    // the POC line runs cols columns (the value area too); an extended one (poc_ext; an older server's has none) to the
    // server's end, never short of the letters. Extend VAH/VAL (this app's own, drawing only): the value area lines to
    // where the server ends a line carried on through the next session (ext_end: an extended POC's poc_end)
    const end = p.x0 + p.cols * colMs, pocEnd = p.poc_ext ? Math.max(end, p.poc_end) : end;
    const vaEnd = p.va && o.ExtendVa === true && p.ext_end != null ? Math.max(end, p.ext_end) : end;
    // the 50% line (this app's own): as far as the POC's own line, with Extend 50% Line to where an extension ends
    const hl = o.ShowHalfback !== false ? tpoHl(s, p) : null;
    const hbEnd = hl && o.ExtendHalfback === true && p.ext_end != null ? Math.max(end, p.ext_end) : end;
    const xL = cx(0), xEnd = X(Math.max(pocEnd, vaEnd, hbEnd));
    if (xL == null || (xL > W && xEnd > W) || (xL < 0 && xEnd < 0)) continue;
    const half = p.step / 2;
    if (p.mode === 'P') {
      if (p.rows.length < 2) continue;
      ctx.beginPath();
      for (const [price, count] of p.rows) {
        const x = cx(count);
        ctx.lineTo(x, Y(price - half));
        ctx.lineTo(x, Y(price + half));
      }
      for (let i = p.rows.length - 1; i >= 0; i--) {
        ctx.lineTo(xL, Y(p.rows[i][0] + half));
        ctx.lineTo(xL, Y(p.rows[i][0] - half));
      }
      ctx.closePath();
      ctx.fillStyle = rgba(cPoly, 80);
      ctx.fill();
      ctx.strokeStyle = rgba(cPoly, 180);
      ctx.lineWidth = 1;
      ctx.stroke();
      tpoLine(ctx, xL, X(pocEnd), Y(p.poc), poc, 1, true);
    } else {
      for (const [price, letters] of p.rows) {
        let yTop = Y(price + half), yBot = Y(price - half);
        if (yTop == null || yBot == null) continue;
        if (yBot < yTop) [yTop, yBot] = [yBot, yTop];
        const h = yBot - yTop;
        if (h < 0.5 || yBot < 0 || yTop > H) continue;
        const isPoc = Math.abs(price - p.poc) < 1e-10;
        for (let j = 0; j < letters.length; j++) {
          let x1 = cx(j), x2 = cx(j + 1);
          if (x2 < x1) [x1, x2] = [x2, x1];
          const w = x2 - x1;
          if (w < 0.5 || x1 > W || x2 < 0) continue;
          const tIdx = letters[j];
          ctx.fillStyle = fills[tIdx] ?? (fills[tIdx] = rgba(tpoLerp(cStart, cEnd, tIdx / 20), boxAlpha));
          ctx.fillRect(x1, yTop, w, h);
          if (isPoc) {
            ctx.strokeStyle = poc;
            ctx.lineWidth = 1.2;
            ctx.strokeRect(x1, yTop, w, h);
          }
          if (w >= 6 && h >= 7) {
            ctx.fillStyle = rgba(cTxt, 230);
            ctx.fillText(TPO_LETTERS[tIdx] ?? '?', x1 + w / 2, yTop + h / 2);
          }
        }
      }
      tpoLine(ctx, xL, X(pocEnd), Y(p.poc), poc, 2, false);
    }
    if (p.va) {
      const xVa = X(vaEnd);
      tpoLine(ctx, xL, xVa, Y(p.va[0]), va, 1, true);
      tpoLine(ctx, xL, xVa, Y(p.va[1]), va, 1, true);
    }
    if (hl && !(p.mode === 'P' && p.rows.length < 2)) tpoHalfback(ctx, o, xL, X(hbEnd), Y((hl[0] + hl[1]) / 2), W, s.bg);
    if (p.mode === 'L' && p.rows.length) {
      const lines = tpoStatLines(s, p, o, rgba(cTxt, 230)), y0 = Y(p.rows[0][0] - half);
      if (lines.length && y0 != null && y0 < H) {
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        if (s.bg) {   // on the chart's background, a little see-through: readable over the candles and volume under it
          ctx.fillStyle = s.bg;
          ctx.fillRect(xL - 2, y0 + 2, Math.max(...lines.map(([t]) => ctx.measureText(t).width)) + 4, lines.length * 12 + 2);
        }
        lines.forEach(([t, c], i) => { ctx.fillStyle = c; ctx.fillText(t, xL, y0 + 4 + i * 12); });
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
      }
    }
  }
  ctx.restore();
}
// The 50% line from x1 to x2 at y, in its color, width and dash, labelled HB 50% at its right end in the TPO's text font
// (kept inside the pane, W wide: at the latest bar it would run under the price axis), on bg (the stats' backing).
function tpoHalfback(ctx, o, x1, x2, y, W, bg) {
  if (x1 == null || x2 == null || y == null) return;
  const color = rgba(hexRgb(tpoHbColor(o)), 255), { w, dash } = tpoHbStroke(o);
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = w;
  ctx.lineCap = 'butt';
  ctx.setLineDash(dash);
  ctx.moveTo(x1, y);
  ctx.lineTo(x2, y);
  ctx.stroke();
  ctx.setLineDash([]);
  const tw = ctx.measureText(TPO_HB.label).width, x = Math.max(x1, Math.min(x2 + 4, W - tw - 2));
  if (bg) {
    ctx.fillStyle = bg;
    ctx.fillRect(x - 1, y - 6, tw + 2, 12);
  }
  ctx.fillStyle = color;
  ctx.textAlign = 'left';
  ctx.fillText(TPO_HB.label, x, y);
  ctx.textAlign = 'center';
}

// POC label on price axis (this app's own setting; the NinjaTrader TPO Profile has none): the POCs that get a tag, each
// { price, back, text }: the line's color as drawTpo draws it (POC Color, opaque) and black or white text on it. The
// developing profile's (Show Developing), and each POC line drawn on to the latest bar (Extend POC: the last completed
// session's, through the session after it), whose poc_end is past the last closed bar's open (the answer's through).
// One that stops at its own session's end, or the next one's, gets none. Off (PocAxisLabel false): none; a schema from
// before the setting: on.
function tpoAxisPocs(s) {
  const d = s && s.tpo, o = s && s.set;
  if (!d || !o || o.PocAxisLabel === false || !d.profiles?.length || !s.bars?.length) return [];
  const edge = d.through ?? s.bars.at(-1).t;
  const back = rgba(hexRgb(o.PocColor), 255), text = vpTagText(o.PocColor);
  return d.profiles.filter((p) => Number.isFinite(p.poc) && !(p.mode === 'P' && p.rows.length < 2)
    && (p.live || (p.poc_ext && p.poc_end > edge))).map((p) => ({ price: p.poc, back, text }));
}

// VAH/VAL labels on price axis (this app's own setting, as the POC's): the value area lines that get a tag, each
// { price, back, text }: the Value Area Color, opaque as drawTpo draws the lines, and black or white text on it. The
// developing profile's VAH and VAL (Show Developing), and each completed session's drawn on to the latest bar (Extend
// VAH/VAL: the last completed session's, through the session after it), whose ext_end is past the last closed bar's
// open. None without the lines (Show Value Area off: no va), with Extend VAH/VAL off for a completed session's, or for
// one that stops at its own session's end or the next one's. Off (VaAxisLabel false): none; a schema from before the
// settings: on, and Extend VAH/VAL off.
function tpoAxisVas(s) {
  const d = s && s.tpo, o = s && s.set;
  if (!d || !o || o.VaAxisLabel === false || !d.profiles?.length || !s.bars?.length) return [];
  const edge = d.through ?? s.bars.at(-1).t;
  const back = rgba(hexRgb(o.VaColor), 255), text = vpTagText(o.VaColor);
  return d.profiles.filter((p) => p.va && !(p.mode === 'P' && p.rows.length < 2)
    && (p.live || (o.ExtendVa === true && p.ext_end != null && p.ext_end > edge)))
    .flatMap((p) => p.va.filter(Number.isFinite).map((price) => ({ price, back, text })));
}

// The 50% lines that get a tag (this app's own, with Extend 50% Line), each { price, back, text } as the POC's: in the
// 50% line's color, opaque, with black or white text. Each one that runs on to the latest bar with Extend 50% Line on:
// the last completed session's, carried through the session after it (its ext_end past the last closed bar's open, the
// answer's through), and the developing profile's (its own line runs past it), which moves as it trades. None with Show
// 50% Line or Extend 50% Line off (the default), or for one that stops at the next session's end.
function tpoAxisHalfbacks(s) {
  const d = s && s.tpo, o = s && s.set;
  if (!d || !o || o.ShowHalfback === false || o.ExtendHalfback !== true || !d.profiles?.length || !s.bars?.length) return [];
  const edge = d.through ?? s.bars.at(-1).t, color = tpoHbColor(o);
  const back = rgba(hexRgb(color), 255), text = vpTagText(color);
  return d.profiles.filter((p) => !(p.mode === 'P' && p.rows.length < 2) && (p.live || (p.ext_end != null && p.ext_end > edge)))
    .map((p) => tpoHl(s, p)).filter(Boolean).map((hl) => ({ price: (hl[0] + hl[1]) / 2, back, text }));
}

class TpoPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) =>
          drawTpo(scope.context, scope.mediaSize, this.p.chart, this.p.series, this.getState())),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  // The POCs of tpoAxisPocs, then the VAHs and VALs of tpoAxisVas, then the 50% lines of tpoAxisHalfbacks, on the price
  // axis, the price to the tick, stacked with each other and the other tags (axisStack). Asked at every paint: a new
  // answer (a bar closed, the developing POC or value area moved) moves them, and the developing 50% as it trades.
  priceAxisViews() {
    const s = this.p && this.getState(), tags = s ? [...tpoAxisPocs(s), ...tpoAxisVas(s), ...tpoAxisHalfbacks(s)] : [];
    if (!tags.length) return axisStack.views(this, []);
    const Y = (x) => this.p.series.priceToCoordinate(x), fmt = s.fmt || String;
    return axisStack.views(this, tags.map((t) => ({ coordinate: () => Y(t.price) ?? -100, text: () => fmt(t.price),
      textColor: () => t.text, backColor: () => t.back, visible: () => Y(t.price) != null })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}

/* ---- Tatanka Gap Analysis: the chart side of the NinjaTrader indicator. The server runs the GapEngine over
   the chart's bars (forming bar included); here the live bar keeps filling gaps between server updates, and
   Snapshot / RenderGap / PaintZone / RenderTable are ported with bar indices replaced by bar open times. -- */
const GAP_COLORS = { white: [245, 245, 245], black: [0, 0, 0], warning: [218, 165, 32] };   // WhiteSmoke, Black, Goldenrod
const gapFilled = (g) => g.fb >= 0;
const gapPercent = (g) => (gapFilled(g) ? 100 : Math.min(100, Math.abs(g.open - g.edge) / Math.abs(g.open - g.settle) * 100));
// .NET "0.##" on .NET Framework: 15 significant digits, then 2 decimals rounded half away from zero.
function fmtPct(x) {
  if (Math.abs(x) >= 1e15) return x.toFixed(0);
  const s = Math.abs(x).toPrecision(15), [i, f = ''] = s.split('.');
  let n = BigInt(i + (f + '00').slice(0, 2));
  if ((f[2] || '0') >= '5') n += 1n;
  const t = n.toString().padStart(3, '0'), out = `${t.slice(0, -2)}.${t.slice(-2)}`.replace(/\.?0+$/, '');
  return (x < 0 && out !== '0' ? '-' : '') + out;
}
function gapEndT(g, curT, extend) {   // GapRecord.DrawingEndBar
  let end = gapFilled(g) ? g.ft : curT;
  if (!extend && g.nt != null) end = Math.min(end, g.nt);
  return Math.max(g.st, end);
}
// The live bar's part of GapEngine.Update: fills of the gaps still open. idx is its bar index on the server.
function gapLiveBar(d, b, idx) {
  for (const g of d.gaps) {
    if (gapFilled(g)) continue;
    g.edge = g.dir > 0 ? Math.max(g.settle, Math.min(g.edge, b.l)) : Math.min(g.settle, Math.max(g.edge, b.h));
    if (g.dir > 0 ? b.l <= g.settle : b.h >= g.settle) { g.edge = g.settle; g.fb = idx; g.ft = b.t; }
  }
  d.curBar = idx;
  d.curT = b.t;
}
function gapSnapshot(d, firstT, lastT, extend, hideFilled, maximumVisible) {   // GapEngine.Snapshot
  const candidates = hideFilled ? d.gaps.filter((g) => !gapFilled(g)) : d.gaps, visible = [];
  for (let i = candidates.length - 1; i >= 0; i--) {
    const g = candidates[i];
    if (g.st > lastT) continue;
    if (!((extend && !gapFilled(g)) || gapEndT(g, d.curT, extend) >= firstT)) continue;
    if (maximumVisible > 0 && visible.length >= maximumVisible) break;
    visible.push(g);
  }
  return visible.reverse();   // Newest zones are painted last.
}

function drawGaps(ctx, size, chart, series, s) {
  const W = size.width, H = size.height, o = s.set;
  if (W < 40 || H < 40) return;
  const k = W < 600 ? 0.8 : 1, labelPx = o.LabelFontSize * k, tablePx = o.TableFontSize * k;   // phones: 80% text
  const font = (px) => `${px}px "Segoe UI", system-ui, sans-serif`;
  const legend = s.legend || { right: 0, bottom: 0 };   // the symbol/OHLC legend over the top left
  if (s.error) {
    ctx.save();
    ctx.font = font(tablePx);
    ctx.fillStyle = rgba(GAP_COLORS.warning, 255);
    ctx.textBaseline = 'top';
    `Tatanka Gap Analysis\n${s.error}`.split('\n').forEach((line, i) => ctx.fillText(line, 12, legend.bottom + 4 + i * (tablePx + 5)));
    ctx.restore();
    return;
  }
  const d = s.gaps, bars = s.bars;
  if (!d || !bars.length) return;
  const ts = chart.timeScale(), range = ts.getVisibleLogicalRange();
  if (!range) return;
  const fromI = Math.max(0, Math.round(range.from)), toI = Math.min(bars.length - 1, Math.round(range.to));
  const firstT = bars[fromI].t, lastT = bars[toI].t;
  const visible = gapSnapshot(d, firstT, lastT, o.ExtendUnfilledRight, o.HideFilledGaps, o.MaximumGapsToShow);
  const X = (ms) => amtTimeX(ts, bars, ms, s.periodMs);
  const Y = (p) => series.priceToCoordinate(p);
  const half = Math.max(1, ts.options().barSpacing * 0.8 / 2);
  const barLeft = (t) => (t < firstT ? 0 : Math.max(0, X(t) - half));
  const barRight = (t) => (t > lastT ? W : Math.min(W, X(t) + half));
  const bull = hexRgb(o.BullGapBrush), bear = hexRgb(o.BearGapBrush), filled = hexRgb(o.FilledGapBrush);
  const col = (c, a) => `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${a})`;
  const stored = d.gaps.length;
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, W, H);
  ctx.clip();

  function paintZone(left, right, top, bottom, c, opacity, outline) {
    if (top <= bottom || right <= left) return;
    const y1 = Y(top), y2 = Y(bottom);
    if (y1 == null || y2 == null) return;
    const high = Math.max(0, Math.min(y1, y2)), low = Math.min(H, Math.max(y1, y2));
    if (low <= high) return;
    ctx.fillStyle = col(c, opacity);
    ctx.fillRect(left, high, right - left, low - high);
    if (outline) {
      ctx.strokeStyle = col(c, Math.min(0.7, opacity + 0.25));
      ctx.lineWidth = 1;
      ctx.strokeRect(left, high, right - left, low - high);
    }
  }

  if (o.ShowGapZones || o.ShowSettleLines || o.ShowGapLabels) {
    for (const g of visible) {
      const left = barLeft(g.st);
      const extendsRight = o.ExtendUnfilledRight && !gapFilled(g);
      const right = extendsRight ? W : barRight(gapEndT(g, d.curT, o.ExtendUnfilledRight));
      if (right <= left) continue;
      const direction = g.dir > 0 ? bull : bear, active = gapFilled(g) ? filled : direction;
      const fade = Math.max(0.4, 1 - Math.min(stored - 1 - g.n, 4) * 0.15);
      const top = Math.max(g.open, g.settle), bottom = Math.min(g.open, g.settle), pct = gapPercent(g);
      if (o.ShowGapZones) {
        if (gapFilled(g) || !o.ShrinkPartiallyFilledZones) {
          paintZone(left, right, top, bottom, active, (gapFilled(g) ? o.FilledOpacity : o.GapOpacity) / 100 * fade, true);
        } else {
          if (o.ShowTouchedArea && pct > 0) {
            const touchedRight = extendsRight ? barRight(d.curT) : right;
            paintZone(left, touchedRight, g.dir > 0 ? top : g.edge, g.dir > 0 ? g.edge : bottom, filled, o.FilledOpacity / 100 * fade, false);
          }
          paintZone(left, right, g.dir > 0 ? g.edge : top, g.dir > 0 ? bottom : g.edge, direction, o.GapOpacity / 100 * fade, true);
        }
      }
      const settleY = Y(g.settle);
      if (o.ShowSettleLines && settleY != null && settleY >= 0 && settleY <= H) {
        const w = o.SettleLineWidth;
        ctx.strokeStyle = col(active, 0.75 * fade);
        ctx.lineWidth = w;
        ctx.setLineDash(o.SettleLineStyle === 'Solid' ? [] : o.SettleLineStyle === 'Dotted' ? [w, 2 * w] : [2 * w, 2 * w]);
        ctx.beginPath();
        ctx.moveTo(left, settleY);
        ctx.lineTo(right, settleY);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      // Labels stay at the gap origin; old extended zones do not pile labels at the left edge.
      if (o.ShowGapLabels && g.st >= firstT && g.st <= lastT) {
        const anchorY = Y(g.open);
        if (anchorY != null && anchorY >= 0 && anchorY <= H) {
          const lines = [`${g.dir > 0 ? 'GAP UP' : 'GAP DOWN'}  ${s.fmt(Math.abs(g.open - g.settle))} pts`,
            gapFilled(g) ? 'FILLED' : `${fmtPct(pct)}% FILLED`];
          ctx.font = font(labelPx);
          const lh = Math.round(labelPx * 1.33), lw = Math.max(...lines.map((t) => ctx.measureText(t).width)), lhAll = lh * lines.length;
          let y = g.dir > 0 ? anchorY - lhAll - 5 : anchorY + 5;
          y = Math.max(0, Math.min(H - lhAll - 4, y));
          const x = Math.max(0, Math.min(left, W - lw - 8));
          ctx.fillStyle = col(GAP_COLORS.black, 0.7);
          ctx.fillRect(x, y, lw + 8, lhAll + 4);
          ctx.fillStyle = col(active, 1);
          ctx.textBaseline = 'alphabetic';   // DirectWrite: line top at y, Segoe UI's baseline 1.079 em below
          lines.forEach((t, i) => ctx.fillText(t, x + 4, y + 2 + i * lh + 1.079 * labelPx));
        }
      }
    }
  }

  if (o.ShowGapTable) {   // RenderTable
    const latest = d.gaps.at(-1), keys = ['TATANKA', 'HISTORY'], values = ['GAP ANALYSIS', `${stored} stored / ${visible.length} in view`];
    if (W < 520) {   // a phone: the latest gap in two rows instead of the whole table
      keys.length = values.length = 0;
      if (!latest) { keys.push('GAP'); values.push('none yet'); }
      else {
        keys.push(`GAP ${latest.dir > 0 ? 'UP' : 'DOWN'}`, 'STATUS');
        values.push(`${s.fmt(Math.abs(latest.open - latest.settle))} pts`, gapFilled(latest) ? `FILLED · ${latest.fb - latest.sb} bars` : `${fmtPct(gapPercent(latest))}% filled`);
      }
    } else if (!latest) { keys.push('STATUS'); values.push('Waiting for a qualifying RTH gap'); }
    else {
      keys.push('GAP', 'SIZE', 'STATUS', 'RTH CLOSE', 'BARS', 'CONSECUTIVE', 'EXHAUSTION');
      values.push(latest.dir > 0 ? 'UP' : 'DOWN', `${s.fmt(Math.abs(latest.open - latest.settle))} pts`,
        gapFilled(latest) ? 'FILLED' : `${fmtPct(gapPercent(latest))}% FILLED`, s.fmt(latest.settle),
        gapFilled(latest) ? `${latest.fb - latest.sb} to fill` : `${d.curBar - latest.sb} elapsed`,
        `${d.consecutive}${latest.dir > 0 ? ' bull' : ' bear'}`, d.consecutive >= 3 ? 'ELEVATED' : '---');
    }
    ctx.font = font(tablePx);
    const keyW = Math.max(...keys.map((k) => ctx.measureText(k).width)), valW = Math.max(...values.map((v) => ctx.measureText(v).width));
    const width = Math.min(W - 16, keyW + valW + 36), rowH = tablePx + 9, height = rowH * keys.length + 12;
    const pos = o.TablePosition, onLeft = pos.endsWith('Left'), onBottom = pos.startsWith('Bottom'), inMiddle = pos.startsWith('Middle');
    const x = onLeft ? 8 : W - width - 8;
    let y = onBottom ? H - height - 8 : inMiddle ? (H - height) / 2 : 20;   // where NinjaTrader puts it
    y = Math.max(2, y);
    ctx.fillStyle = col(GAP_COLORS.black, 0.83);
    ctx.fillRect(x, y, width, height);
    ctx.strokeStyle = col(filled, 0.6);
    ctx.lineWidth = 1;
    ctx.strokeRect(x, y, width, height);
    ctx.textBaseline = 'alphabetic';
    keys.forEach((k, row) => {
      const rowY = y + 6 + row * rowH + 1.079 * tablePx;
      let c = GAP_COLORS.white;
      if (latest && k.startsWith('GAP')) c = latest.dir > 0 ? bull : bear;
      if (latest && k === 'STATUS') c = gapFilled(latest) ? bull : gapPercent(latest) > 50 ? GAP_COLORS.warning : GAP_COLORS.white;
      if (k === 'EXHAUSTION' && d.consecutive >= 3) c = GAP_COLORS.warning;
      ctx.textAlign = 'left';
      ctx.fillStyle = col(GAP_COLORS.white, 1);
      ctx.fillText(k, x + 10, rowY);
      ctx.textAlign = 'right';
      ctx.fillStyle = col(c, 1);
      ctx.fillText(values[row], x + width - 10, rowY);
    });
  }
  ctx.restore();
}

class GapPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const s = this.getState();
          if (s) drawGaps(scope.context, scope.mediaSize, this.p.chart, this.p.series, s);
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}

/* ---- Tatanka 1hr 21 EMA (HTF EMA): the NinjaTrader OnBarUpdate, run over the chart's bars. The server sends
   NinjaTrader's EMA of each closed higher-timeframe bar (d.htf: [close ms, EMA or null until EmaLength bars])
   and, for time charts, the chart EMA up to the first bar (d.smooth). A chart bar sees the HTF bars that
   closed before it did; on a tie NinjaTrader runs the chart bar first. cal: 2D, 3D, week or month bars.
   after: when the bar after the last one opens, where known (bar replay's next bar; d.next once a calendar bar
   is over); without it the last bar is still forming. o (live charts, htfEmaLive): live, the values the bars that
   ran live keep (bar time -> value); call, the last call of the bar still taking them ({t, c, v, seen}); stamped,
   NinjaTrader's barsTimeStamped; drop: an HTF bar's close the last bar does not count yet (below). out.seen: the
   close of the newest HTF bar the last bar counts. ----------------------------------------------------------- */
function htfEmaValues(bars, d, periodMs, cal, after, o = {}) {
  const out = new Array(bars.length);
  const L = d.scaled, constant1 = 2.0 / (1 + L), constant2 = 1 - 2.0 / (1 + L), alpha = 2.0 / (d.len + 1.0);
  let n = d.smooth ? d.smooth.count : 0, v = d.smooth?.seed ?? 0;
  let h = 0, e = 0, htfSeen = false, htfEmaReady = false, lastClosedHtfEma = NaN;
  const take = (until) => {   // BarsInProgress == 1: the HTF bars closing before `until`; the last one's close
    let last = null;
    while (h < d.htf.length && d.htf[h][0] < until) {
      htfSeen = true;
      if (d.htf[h][1] != null) { lastClosedHtfEma = d.htf[h][1]; htfEmaReady = true; }
      last = d.htf[h++][0];
    }
    return last;
  };
  const plot = (c, currentBar) => {
    if (!htfSeen) return NaN;                             // CurrentBars[1] >= 0
    if (d.mode === 'ExactHTF') return htfEmaReady ? lastClosedHtfEma : NaN;
    if (d.mode === 'SmoothScaled') return currentBar >= L - 1 ? v : NaN;
    return htfEmaReady ? alpha * c + (1.0 - alpha) * lastClosedHtfEma : NaN;
  };
  out.seen = null;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i], next = i + 1 < bars.length ? bars[i + 1].t : after > b.t ? after : null;
    // NinjaTrader's bar time is its close: time bars one period on, cut at the 16:00 close; tick, volume and
    // range bars when the next bar opens (approximate: their last trade time is not kept).
    let close;
    if (cal) {
      // A bar of several sessions closes with its last one, as does that session's last HTF bar: the last HTF bar
      // to close before the next chart bar opens (it runs after this bar, as on a tie). The forming bar: all of them.
      close = Infinity;
      if (next != null) {
        let j = h;
        while (j < d.htf.length && d.htf[j][0] <= next) j++;
        close = j > h ? d.htf[j - 1][0] : next;
      }
    } else if (periodMs) {
      close = b.t + periodMs;
      while (e < d.ends.length && d.ends[e] <= b.t) e++;
      if (e < d.ends.length) close = Math.min(close, d.ends[e]);
    } else close = next ?? Infinity;
    v = n === 0 ? b.c : b.c * constant1 + constant2 * v;   // smoothEmaInd, EMA(Closes[0], scaledLen)
    const currentBar = n++;
    take(o.drop != null && i === bars.length - 1 ? Math.min(close, o.drop) : close);
    const seen = h ? d.htf[h - 1][0] : null;
    let val = plot(b.c, currentBar);
    // The bar's last call, at this price: an HTF bar it counts now that it did not then waits for its next call (it
    // shows what that call showed), but for one closing by its open where both series are time-stamped (Second or
    // Minute bars): NinjaTrader's first call of the bar counts that one (once the server's answer has it, here).
    const call = o.call && o.call.t === b.t && o.call.c === b.c ? o.call : null;
    if (call && seen !== call.seen && !(o.stamped && seen != null && seen <= b.t)) val = call.v;
    if (o.live?.has(b.t)) val = o.live.get(b.t);
    out[i] = val;
    if (i === bars.length - 1) out.seen = seen;
  }
  return out;
}
/* NinjaTrader's realtime bars (Exact and Live on a live chart): a chart bar that ran live keeps what its last call
   showed (Calculate.OnPriceChange: the update that opened it or brought a new price), as a Daily SMA x4 bar does, where
   a reload shows each bar as of its close. NinjaTrader runs the chart series first on the trade that opens a source
   bar, so a source bar closing inside a chart bar counts from the chart bar's next call: with no new price after that
   trade, from the next chart bar on (a reload counts it in the bar it closed in). One that closed by the chart bar's
   open counts at its first call where both series are Second or Minute bars (barsTimeStamped: stamped here), which
   the server's answer can bring a moment after that call; else (a Day or longer source; a tick, range, 1D or longer
   chart) from its next call too. k: one HTF EMA's (htfEmaKeep(the forming bar's time, stamped); a new one at each
   reload): live (bar time -> value) of the bars that closed live; call, the forming bar's last {t, c (its price then),
   v, seen (the newest source bar it counted)}; last, the forming bar at the last update. update: a bar update, a call
   where the forming bar is new or its price moved; else a redraw (the server's answer, settings, older bars). ----- */
const htfEmaKeep = (last = null, stamped = false) => ({ live: new Map(), call: null, last, stamped });
function htfEmaLive(k, bars, d, periodMs, cal, after, update) {
  const n = bars.length, b = bars[n - 1], call = update && n && (k.call?.t !== b.t || k.call.c !== b.c);
  // No source bar forming in the answer (d.due none): no trade after the newest one's close yet, the market was shut.
  // A call now is the trade that brings it, and the chart series runs first: not counted (but by NinjaTrader's catch-up).
  const shut = call && d.due == null && d.htf.length ? d.htf[d.htf.length - 1][0] : null;
  const drop = shut != null && !(k.stamped && shut <= b.t) ? shut : null;
  const vals = htfEmaValues(bars, d, periodMs, cal, after, drop == null ? k : { ...k, drop });
  if (!n) return vals;
  if (update) {
    // the bars that closed since the last update ran live: what they show now is theirs from here on
    for (let i = n - 2; i >= 0 && k.last != null && bars[i].t >= k.last; i--) k.live.set(bars[i].t, vals[i]);
    if (call) k.call = { t: b.t, c: b.c, v: vals[n - 1], seen: vals.seen };
    k.last = b.t;
    for (const t of k.live.keys()) { if (t >= bars[0].t) break; k.live.delete(t); }   // bars trimmed from the left
  }
  if (k.call?.t === b.t) k.call.v = vals[n - 1];
  return vals;
}

/* ---- Tatanka Daily SMA x4: the NinjaTrader OnBarUpdate run over the chart's bars. The server sends the daily bars
   (d.days: [open ms, close ms, close], the last one still forming while d.forming). NinjaTrader runs the chart bars
   and the daily bars in time order, each at its close (on a tie the chart bar first, then the daily bar refreshes
   it), so a chart bar shows the SMAs as of the last daily bar that closed by its own close. A bar that took live
   ticks keeps what it showed then (o.live: bar time -> values), as NinjaTrader's realtime bars do; the forming bar
   shows the developing day's, its close the live price. As Pine's ta.sma: nothing until a full window. -------- */
function dailySmaPrep(days, periods) {
  // NinjaTrader's SMA as a running sum: priorSum + Input[0] - Input[Period] (once CurrentBar >= Period)
  return periods.map((P) => {
    const sums = new Float64Array(days.length), vals = new Float64Array(days.length);
    let sum = 0;
    for (let j = 0; j < days.length; j++) {
      sum = sum + days[j][2] - (j >= P ? days[j - P][2] : 0);
      sums[j] = sum;
      vals[j] = j < P - 1 ? NaN : sum / (j < P ? j + 1 : P);   // Values[i].Reset() while CurrentBars < period - 1
    }
    return { P, sums, vals };
  });
}
// Day j's four SMAs; with `close`, as of that close (the developing day's live price).
function dailySmaAt(prep, days, j, close) {
  return prep.map(({ P, sums, vals }) => {
    if (j < P - 1) return NaN;
    if (close == null) return vals[j];
    return ((j ? sums[j - 1] : 0) + close - (j >= P ? days[j - P][2] : 0)) / (j < P ? j + 1 : P);
  });
}
// o: cal (calendar bars: D, W, M), periodMs (time bars; 0 for tick, volume and range bars), live, price (the live
// price), until (bar replay: its clock, the day it is in forming). Returns the four plots' values, NaN where none;
// developing: the last bar's are the forming day's.
function dailySmaValues(bars, d, prep, o) {
  const days = d.days, n = bars.length, out = prep.map(() => new Array(n).fill(NaN));
  let L = d.forming ? days.length - 1 : -1;   // the forming day
  if (o.until != null) { L = days.findIndex((x) => x[1] > o.until); if (L >= 0 && days[L][0] > o.until) L = -1; }
  const forming = L >= 0;
  let k = 0, e = 0, seenK = -1, seen = null;   // bars of one day share its values: worked out once
  for (let i = 0; i < n; i++) {
    const b = bars[i], next = i + 1 < n ? bars[i + 1].t : Infinity;
    // NinjaTrader's bar time is its close: a calendar bar's when the next one opens; a time bar's one period on,
    // cut at the day's close; a tick, volume or range bar's at its last trade, before the next bar and the close.
    let close = next;
    if (!o.cal) {
      while (e < days.length && days[e][1] <= b.t) e++;
      const end = e < days.length ? days[e][1] : Infinity;
      close = o.periodMs ? Math.min(b.t + o.periodMs, end) : Math.min(next, end) - 1;
    }
    if (i === n - 1 && o.until != null) close = Math.min(close, o.until);
    while (k < days.length && days[k][1] <= close) k++;   // the daily bars run before this bar's last update
    // The live price is the forming day's close only for a bar inside that day: after its close (16:00) the data
    // is stale until the next day's arrives, and a bar of the next session must not move the day before.
    const inDay = forming && b.t < days[L][1];
    let v = null;
    out.developing = i === n - 1 && inDay && (o.cal || b.t >= days[L][0]);
    if (out.developing) v = dailySmaAt(prep, days, L, o.price);
    else if (!(v = o.live?.get(b.t)) && k) {
      if (k - 1 === L && inDay) v = dailySmaAt(prep, days, k - 1, o.price);
      else { if (seenK !== k) { seenK = k; seen = dailySmaAt(prep, days, k - 1, null); } v = seen; }
    }
    if (v) for (let p = 0; p < v.length; p++) out[p][i] = v[p];
  }
  return out;
}
// OnRender: "{period} SMA - {price}" in each plot's color, LabelOffset bar spaces right of the last bar, centred on
// its price; only while the last bar is on screen. st: {x (the last bar's), spacing, vals, periods, colors, s, fmt}.
function drawDailySmaLabels(ctx, size, series, st) {
  const s = st.s, fontSize = s.LabelSize === 'Tiny' ? 10 : s.LabelSize === 'Small' ? 12 : s.LabelSize === 'Large' ? 18 : 14;
  const x = st.x + s.LabelOffset * st.spacing;
  if (x >= size.width) return;
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, size.width, size.height);
  ctx.clip();
  ctx.font = `${fontSize}px Arial, sans-serif`;
  ctx.textBaseline = 'alphabetic';
  const h = fontSize * 1.15, asc = 0.905 * fontSize;   // DirectWrite's line box for Arial; its baseline below the top
  st.vals.forEach((price, i) => {
    if (!Number.isFinite(price)) return;
    const y = series.priceToCoordinate(price);
    if (y == null) return;
    ctx.fillStyle = st.colors[i];
    ctx.fillText(`${st.periods[i]} SMA - ${st.fmt(price)}`, x, y - h / 2 + asc);
  });
  ctx.restore();
}

/* ---- Tatanka If/Then Bias Table: TatankaBiasLogic and TatankaBiasPainter from the NinjaTrader source, run on
   every tick. Rows are BIAS|LO|HI|TEXT; the server keeps each symbol's block and the previous day's ATR. ---- */
const BIAS_NUMBER = /^[\t\n\v\f\r ]*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?[\t\n\v\f\r ]*$/;   // NumberStyles.Float
function biasNumber(text) {
  const t = text.replace(/ /g, '');
  if (/^[+-]?\d+'\d/.test(t)) { const v = parse32(t); return Number.isFinite(v) ? v : null; }   // 32nds: 110'165
  if (!BIAS_NUMBER.test(t)) return null;
  const v = Number(t);
  return Number.isFinite(v) ? v : null;
}
function biasParse(block) {
  const result = [];
  // Normalize Windows line endings; do not trim bias/text or sort levels.
  for (const line of (block ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n')) {
    if (line.length === 0 || line[0] === '#') continue;
    const parts = line.split('|');
    if (parts.length < 4) continue;
    const lo = biasNumber(parts[1]), hi = biasNumber(parts[2]);
    if (lo == null || hi == null) continue;
    const c = parts[0].length ? parts[0][0] : '', u = c.toUpperCase();   // ToUpperInvariant keeps one char
    result.push({ Bias: c ? (u.length === 1 ? u : c) : 'N', Low: lo, High: hi, Text: parts.slice(3).join('|').replaceAll('\\n', '\n') });
  }
  return result;
}
function biasActiveRow(rows, price) {
  let active = -1, best = 1e18;
  for (let i = 0; i < rows.length; i++) {
    const distance = price > rows[i].High ? price - rows[i].High : price < rows[i].Low ? rows[i].Low - price : 0;
    if (distance < best) { best = distance; active = i; }
  }
  return active;
}
function biasFormat(value) {   // Math.Round(value, 2, AwayFromZero).ToString("0.##")
  if (!Number.isFinite(value)) return 'NaN';
  const p = value * 100;
  let w = Math.trunc(p);
  if (Math.abs(p - w) >= 0.5) w += Math.sign(p - w);
  return fmtPct(w / 100);
}
const biasRange = (row, f = biasFormat) => (row.High > 1000000 ? `${f(row.Low)}+` : row.Low <= 0 ? `<${f(row.High)}`
  : `${f(row.Low)}–${f(row.High)}`);
function biasWrap(text, maxChars) {
  // Intentional translation of the source's empty-line/space behavior.
  let output = '';
  for (const segment of text.replaceAll('\\n', '\n').split('\n')) {
    let segmentOutput = '';
    if (maxChars <= 0) segmentOutput = segment;
    else {
      let current = '';
      for (const word of segment.split(' ')) {
        if (current.length === 0) current = word;
        else if (current.length + word.length + 1 <= maxChars) current += ` ${word}`;
        else { segmentOutput += (segmentOutput.length > 0 ? '\n' : '') + current; current = word; }
      }
      segmentOutput += (segmentOutput.length > 0 ? '\n' : '') + current;
    }
    output += (output.length > 0 ? '\n' : '') + segmentOutput;
  }
  return output;
}
const BIAS_COLORS = { U: [99, 153, 34], V: [186, 117, 23], D: [168, 68, 64], P: [235, 208, 52] };
const biasColor = (bias) => [...(BIAS_COLORS[bias] || [136, 135, 128]), 1];
const biasAlpha = (c, opacity) => [c[0], c[1], c[2], opacity];
function biasLevelColor(row, price, atr, s) {
  if (row.Bias === 'P' || s.LineColorMode === 'Bias') return biasColor(row.Bias);
  const buffer = atr * s.AtrPercent / 100.0;
  // NaN comparisons are false, reproducing Pine's neutral fallback.
  return row.Low > price + buffer ? s.Above : row.Low < price - buffer ? s.Below : s.Within;
}
const css4 = (c) => `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${c[3]})`;

function drawIfThen(ctx, size, chart, series, st) {   // returns where its labels and table are, for taps
  const f = st.frame, s = st.style, hits = [], bfmt = s.fmt || biasFormat;   // Treasuries: 32nds
  if (!f) return hits;
  const W = size.width, H = size.height;
  const fontSize = s.TextSize === 'Tiny' ? 10 : s.TextSize === 'Small' ? 12 : s.TextSize === 'Large' ? 20 : 14;
  const lh = fontSize * 1.15;   // Arial's line height
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, W, H);
  ctx.clip();
  ctx.font = `${fontSize}px Arial, sans-serif`;
  ctx.textBaseline = 'alphabetic';
  const asc = 0.905 * fontSize;   // DirectWrite lays a line from its top; Arial's baseline is 0.905 em below
  const layout = (text) => {
    const lines = (text ?? '').split('\n');
    return { lines, width: Math.max(...lines.map((l) => ctx.measureText(l).width)), height: lines.length * lh };
  };
  // A phone-width chart: the paragraphs would cover it, so labels are one line each (… where cut) and the table is
  // its header and the active row, wrapped to fit. st.full (a tap on a label or the table): every word, wrapped to fit.
  // The Plan tab has the whole block.
  const narrow = W < 520, whole = narrow && st.full;
  const oneLine = (text, max) => {
    let t = (text ?? '').replace(/\s+/g, ' ').trim();
    if (ctx.measureText(t).width <= max) return t;
    while (t.length > 1 && ctx.measureText(`${t}…`).width > max) t = t.slice(0, -1);
    return `${t.trimEnd()}…`;
  };
  const wrapTo = (text, max, maxLines) => {
    const out = [];
    let line = '';
    for (const w of (text ?? '').replace(/\s+/g, ' ').trim().split(' ')) {
      const t = line ? `${line} ${w}` : w;
      if (line && ctx.measureText(t).width > max) { out.push(line); line = w; } else line = t;
    }
    if (line) out.push(line);
    if (out.length > maxLines) { out.length = maxLines; out[maxLines - 1] = oneLine(`${out[maxLines - 1]} …`, max); }
    return out.join('\n');
  };
  const y = (p) => series.priceToCoordinate(p);
  if (s.ShowLines || s.LineLabels || s.ShowZones) {
    // Pine garbage-collects the oldest shapes beyond its max_*_count = 100.
    let skip = Math.max(0, f.rows.filter((r) => r.Low > 0).length - 100);
    const levels = [];
    f.rows.forEach((r, i) => { if (r.Low > 0) { if (skip > 0) skip--; else levels.push(i); } });
    const band = Number.isFinite(f.atr) ? f.atr * s.ZonePercent / 100.0 : 0;
    if (s.ShowZones && band > 0) {
      for (const i of levels) {
        const a = y(f.rows[i].Low + band), b = y(f.rows[i].Low - band);
        if (a == null || b == null) continue;
        const top = Math.max(0, Math.min(a, b)), bottom = Math.min(H, Math.max(a, b));
        if (bottom <= top) continue;
        const transparency = i === f.active ? s.ZoneOpacity : Math.min(100, s.ZoneOpacity + 8);
        ctx.fillStyle = css4(biasAlpha(biasLevelColor(f.rows[i], f.price, f.atr, s), (100 - transparency) / 100.0));
        ctx.fillRect(0, top, W, bottom - top);
      }
    }
    if (s.ShowLines) {
      const w = s.LineWidth;
      ctx.lineWidth = w;
      ctx.lineCap = s.LineStyle === 'Dotted' ? 'round' : 'butt';
      ctx.setLineDash(s.LineStyle === 'Solid' ? [] : s.LineStyle === 'Dotted' ? [0, 2 * w] : [2 * w, 2 * w]);
      for (const i of levels) {
        const lineY = y(f.rows[i].Low);
        if (lineY == null || lineY < 0 || lineY > H) continue;
        ctx.strokeStyle = css4(biasAlpha(biasLevelColor(f.rows[i], f.price, f.atr, s), i === f.active ? 1 : 0.55));
        ctx.beginPath();
        ctx.moveTo(0, lineY);
        ctx.lineTo(W, lineY);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.lineCap = 'butt';
    }
    if (s.LineLabels) {
      ctx.textAlign = 'right';
      const lx = W - 4;   // at the chart's right edge: they stay put as you zoom or scroll (NinjaTrader: bars after the last)
      for (const i of levels) {
        const row = f.rows[i], ly = y(row.Low);
        if (ly == null) continue;
        const full = s.LabelContent === 'Price' ? bfmt(row.Low)
          : (s.LabelContent === 'Price + Text' ? `${bfmt(row.Low)} - ` : '') + (narrow ? row.Text : biasWrap(row.Text, s.WrapCharacters));
        const text = whole ? wrapTo(full, Math.min(W * 0.75, 320), 99) : narrow ? oneLine(full, Math.min(W * 0.6, 260)) : full;
        const t = layout(text), width = Math.max(1, t.width), top = ly - t.height - 4;
        const px = lx - width - 8, py = top - 2, pw = width + 8, ph = t.height + 4;
        if (px + pw < 0 || px > W || py + ph < 0 || py > H) continue;
        if (s.LabelBackground) { ctx.fillStyle = css4(s.Background); ctx.fillRect(px, py, pw, ph); }
        hits.push([px, py, pw, ph]);
        ctx.fillStyle = css4(biasAlpha(biasLevelColor(row, f.price, f.atr, s), i === f.active ? 1 : 0.70));
        t.lines.forEach((l, k) => ctx.fillText(l, lx - 3, top + k * lh + asc));
      }
    }
  }
  if (s.ShowTable) {
    const shown = narrow ? (f.active >= 0 ? [f.active] : []) : f.rows.map((_, i) => i);   // rows of f.rows, in order
    const count = shown.length + 1, cells = [], widths = [0, 0, 0], heights = [];
    const at = (row) => shown[row - 1];   // a table row's index in f.rows
    for (let row = 0; row < count; row++) {
      const text = row === 0 ? ['', bfmt(f.price), `${s.InstrumentLabel}  if / then`]
        : [at(row) === f.active ? '►' : '', biasRange(f.rows[at(row)], bfmt), narrow ? wrapTo(f.rows[at(row)].Text, W * 0.55, whole ? 99 : 4) : f.rows[at(row)].Text];
      cells.push(text.map(layout));
      heights.push(Math.max(...cells[row].map((c) => c.height + 8)));
      cells[row].forEach((c, col) => { widths[col] = Math.max(widths[col], c.width + 16); });
    }
    const totalW = widths[0] + widths[1] + widths[2], totalH = heights.reduce((a, b) => a + b, 0);
    const left = s.TablePosition.endsWith('Right') ? W - totalW : 0;
    let top = s.TablePosition.startsWith('Top') ? 0 : s.TablePosition.startsWith('Bottom') ? H - totalH : (H - totalH) / 2;
    const white = [255, 255, 255, 1];
    let cellY = top;
    for (let row = 0; row < count; row++) {
      const active = row > 0 && at(row) === f.active;
      const bias = row === 0 ? (f.active >= 0 ? biasColor(f.rows[f.active].Bias) : [128, 128, 128, 1]) : biasColor(f.rows[at(row)].Bias);
      const background = active ? biasAlpha(bias, s.ActiveRowOpacity / 100.0) : s.Background;
      let cellX = left;
      for (let col = 0; col < 3; col++) {
        ctx.fillStyle = css4(row === 0 && col === 1 ? bias : background);
        ctx.fillRect(cellX, cellY, widths[col], heights[row]);
        const c = cells[row][col], available = Math.max(1, widths[col] - 16);
        const align = col === 0 || (row === 0 && col === 1) ? 'center' : col === 1 ? 'right' : 'left';
        ctx.textAlign = align;
        const tx = cellX + 8 + (align === 'center' ? available / 2 : align === 'right' ? available : 0);
        ctx.fillStyle = css4(row === 0 ? white : col < 2 ? bias : active ? white : [192, 192, 192, 0.70]);
        c.lines.forEach((l, k) => ctx.fillText(l, tx, cellY + (heights[row] - c.height) / 2 + k * lh + asc));
        cellX += widths[col];
      }
      cellY += heights[row];
    }
    // Draw shared edges once so transparent borders are not doubled.
    ctx.strokeStyle = css4(s.Border);
    ctx.lineWidth = 1;
    ctx.strokeRect(left, top, totalW, totalH);
    ctx.beginPath();
    let x = left;
    for (let col = 0; col < 2; col++) { x += widths[col]; ctx.moveTo(x, top); ctx.lineTo(x, top + totalH); }
    let edgeY = top;
    for (let row = 0; row < count - 1; row++) { edgeY += heights[row]; ctx.moveTo(left, edgeY); ctx.lineTo(left + totalW, edgeY); }
    ctx.stroke();
    hits.push([left, top, totalW, totalH]);
  }
  ctx.restore();
  return narrow ? hits : [];   // taps only matter where text is cut
}

class IfThenPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const st = this.getState();
          this.hits = st ? drawIfThen(scope.context, scope.mediaSize, this.p.chart, this.p.series, st) : [];
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
  hit(x, y) { return (this.hits || []).some(([l, t, w, h]) => x >= l && x <= l + w && y >= t && y <= t + h); }
}

/* ---- Footprint: each bar's bid x ask volume per price (or delta, or volume), NinjaTrader style. The server
   splits stored trades by aggressor; this draws them inside each bar's slot, with a thin candle on its left.
   Zoomed out (or with no trades stored) it draws candles, as the candle series is hidden meanwhile: narrower ones with
   imbalance ticks beside them while the trades are still asked for (FP_MIN_SPACING). The bar statistics rows go along
   the bottom of the pane at every zoom. Imbalances and stacked imbalance zones are worked out here from the server's
   rows, in every mode, on rows of the Rows setting's ticks; with Rows on auto on 1-tick rows, so they stay put as the
   zoom groups the rows drawn (a cell of several ticks is marked for the imbalances inside it). ---- */
const FP_MIN_SPACING = 8;     // bars at least this wide: their trades are asked for (imbalance marks, stacked zones)
const FP_CELL_SPACING = 36;   // and from this wide drawn as cells, the numbers from about 40
const FP_ZONE_BACK = 120;     // bars before the view asked for too: their stacked zones can reach into it
// The bar statistics rows in the order they show: key, name, the label on the chart (web/app.js fpFrom keeps the keys).
const FP_STATS = [['vol', 'Volume', 'Vol'], ['delta', 'Delta', 'Δ'], ['dpct', 'Delta %', 'Δ%'], ['dmin', 'Minimum delta', 'Min Δ'],
  ['dmax', 'Maximum delta', 'Max Δ'], ['cum', 'Cumulative delta', 'Cum Δ'], ['dchg', 'Delta change', 'Δ chg']];
const FP_STAT_ROW = 14;   // px, a statistics row
const fpStatsHeight = (n) => (n ? n * FP_STAT_ROW + 3 : 0);   // the rows and their top line
const fpShort = (v) => (Math.abs(v) >= 10000 ? `${(v / 1000).toFixed(Math.abs(v) >= 100000 ? 0 : 1)}k` : String(v));

// The bar's rows of k ticks each, low to high: row number (price index / k, rounded down) -> [bid, ask].
function fpGroups(rows, k) {
  const groups = new Map();
  for (const [pi, bid, ask] of rows) {
    const g = Math.floor(pi / k), e = groups.get(g);
    if (e) { e[0] += bid; e[1] += ask; } else groups.set(g, [bid, ask]);
  }
  return groups;
}
// One side against the other: at least the Imbalance % of it (whole numbers, so 110% of 10 is 11) and at least minDiff
// contracts more (NinjaTrader's minimum delta for imbalance). Against 0 (an empty row, or one where only the other side
// traded) only with `empty` on, and then the minimum difference still holds.
const fpIsImb = (strong, weak, s) => strong > 0 && (weak > 0 || s.empty) && strong * 100 >= s.ratio * weak && strong - weak >= s.minDiff;
// Diagonal imbalances, as NinjaTrader's Volumetric bars and TradingView's footprint compare them: the buyers at a row
// against the sellers one row down (a buy imbalance), the sellers at a row against the buyers one row up (a sell
// imbalance). A row inside the bar where nothing traded is 0 on both sides; nothing is below the bar's lowest row or
// above its highest, so those have no buy or no sell imbalance.
function fpImbalances(groups, s) {
  const buy = new Set(), sell = new Set();
  let lo = Infinity, hi = -Infinity;
  for (const g of groups.keys()) { lo = Math.min(lo, g); hi = Math.max(hi, g); }
  const at = (g) => groups.get(g) || [0, 0];
  for (const [g, [bid, ask]] of groups) {
    if (g > lo && fpIsImb(ask, at(g - 1)[0], s)) buy.add(g);
    if (g < hi && fpIsImb(bid, at(g + 1)[1], s)) sell.add(g);
  }
  return { buy, sell };
}
// Stacked imbalances: n (2 or more) rows in a row with an imbalance on the same side. [[lowest row, highest row], ...]
function fpRuns(set, n) {
  const gs = [...set].sort((a, b) => a - b), out = [];
  if (!(n >= 2)) return out;
  for (let a = 0, b = 0; a < gs.length; a = b) {
    for (b = a + 1; b < gs.length && gs[b] === gs[b - 1] + 1; b++);
    if (b - a >= n) out.push([gs[a], gs[b - 1]]);
  }
  return out;
}
// A bar's rows and imbalances at the rows and rules drawn, kept with its footprint (a new answer is a new object).
const fpImbCache = new WeakMap();
function fpImbOf(f, k, s) {
  const key = `${k} ${s.ratio} ${s.minDiff} ${s.empty}`, c = fpImbCache.get(f);
  if (c?.key === key) return c;
  const groups = fpGroups(f.rows, k), out = { key, groups, ...fpImbalances(groups, s) };
  fpImbCache.set(f, out);
  return out;
}
// Where a stacked zone stops (TradingView projects them forward until later prices reach them): the first later bar
// that trades through it, a tick or more below its lowest price for a buy zone (the buyers' support), above its highest
// for a sell zone; with extend 'touch' the first that trades at any of its prices. Prices as tick indexes. null: none yet.
function fpZoneEnd(bars, i, z, tick, extend) {
  for (let j = i + 1; j < bars.length; j++) {
    const lo = Math.round(bars[j].l / tick), hi = Math.round(bars[j].h / tick);
    if (extend === 'touch' ? lo <= z.hi && hi >= z.lo : z.side > 0 ? lo < z.lo : hi > z.hi) return j;
  }
  return null;
}
// The stacked imbalance zones of bars[from..to] whose footprint is in: { i (its bar), side (1 buy, -1 sell), lo, hi (its
// lowest and highest price as tick indexes: the rows' whole k ticks), end (the bar it stops at, its own with extend
// 'off'; null: still on) }.
function fpZones(bars, fpOf, from, to, k, s) {
  const out = [];
  if (!(s.stack >= 2)) return out;
  for (let i = Math.max(0, from); i <= to && i < bars.length; i++) {
    const f = fpOf(bars[i].seq);
    if (!f?.rows?.length) continue;
    const m = fpImbOf(f, k, s);
    for (const [side, set] of [[1, m.buy], [-1, m.sell]]) {
      for (const [a, b] of fpRuns(set, s.stack)) {
        const z = { i, side, lo: a * k, hi: b * k + k - 1 };
        z.end = s.extend === 'off' ? i : fpZoneEnd(bars, i, z, s.tick, s.extend);
        out.push(z);
      }
    }
  }
  return out;
}
// The bar statistics of bars[i0..i1], NinjaTrader's rows: { key: [value or null, ...] }. Volume, delta, delta % and
// delta change are the bar's own (its volume; its delta from the trades with a side, as the Cumulative delta
// indicator's); min and max delta are the server's (the bar's delta trade by trade, fpOf: its footprint, null until
// in); cumulative delta adds the bars' delta from the session's first bar: sessionDay's, the 17:00 CT open, or on an RTH
// chart (its bars hold only regular hours) the regular-hours open.
function fpStatValues(bars, fpOf, i0, i1, keys) {
  const out = {}, d = (i) => bars[i].d || 0;
  for (const key of keys) out[key] = [];
  let cum = 0, day = null;
  if (keys.includes('cum') && i0 <= i1) {
    day = sessionDay(bars[i0].t);
    for (let j = i0 - 1; j >= 0 && sessionDay(bars[j].t) === day; j--) cum += d(j);
  }
  for (let i = i0; i <= i1; i++) {
    const b = bars[i], f = fpOf(b.seq);
    for (const key of keys) {
      let v = null;
      if (key === 'vol') v = b.v || 0;
      else if (key === 'delta') v = d(i);
      else if (key === 'dpct') v = b.v ? Math.round(100 * d(i) / b.v) : null;
      else if (key === 'dmin' || key === 'dmax') v = f?.[key] ?? null;
      else if (key === 'cum') {
        const now = sessionDay(b.t);
        if (now !== day) { day = now; cum = 0; }
        cum += d(i);
        v = cum;
      } else if (key === 'dchg') v = i > 0 ? d(i) - d(i - 1) : null;
      out[key].push(v);
    }
  }
  return out;
}

// A color halfway to white: numbers in the up or down color stay readable on cells shaded with it.
const fpLight = (hex) => `#${[1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) * 0.55 + 255 * 0.45).toString(16).padStart(2, '0')).join('')}`;

function fpCandle(ctx, x, w, b, color, Y) {
  const yh = Y(b.h), yl = Y(b.l), yo = Y(b.o), yc = Y(b.c);
  if ([yh, yl, yo, yc].includes(null)) return;
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x) - 0.5, yh, 1, Math.max(1, yl - yh));
  ctx.fillRect(x - w / 2, Math.min(yo, yc), w, Math.max(1, Math.abs(yc - yo)));
}

// The text of a statistics value that fits w px: as is, else shorter (1.2k, 12k), else none.
function fpFit(ctx, v, w, pct) {
  const a = Math.abs(v), tries = pct ? [`${v}%`] : [String(v), ...(a >= 1000 ? [`${(v / 1000).toFixed(1)}k`, `${Math.round(v / 1000)}k`] : [])];
  return tries.find((t) => ctx.measureText(t).width <= w - 2) ?? '';
}

// The bar statistics rows along the bottom of the pane, NinjaTrader's grid: each cell shaded by its value against the
// largest in view (the volume grey, the others the chart's up or down color), its number where it fits, the rows' labels
// on the left.
function drawFpStats(ctx, size, ts, bars, s, i0, i1, sp) {
  const keys = FP_STATS.map(([k]) => k).filter((k) => s.stats.includes(k));
  if (!keys.length || !bars.length) return;
  const H = fpStatsHeight(keys.length), top = size.height - H, W = size.width;
  if (top < 20) return;
  const vals = fpStatValues(bars, (seq) => s.fp.get(seq), i0, i1, keys);
  ctx.save();
  ctx.fillStyle = s.bg;
  ctx.globalAlpha = 0.94;
  ctx.fillRect(0, top, W, H);
  ctx.globalAlpha = 1;
  ctx.fillStyle = '#3a3a3a';
  ctx.fillRect(0, top, W, 1);
  ctx.font = `10px ${NUM_FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const names = keys.map((k) => FP_STATS.find(([x]) => x === k)[2]);
  const lw = Math.ceil(Math.max(...names.map((n) => ctx.measureText(n).width))) + 10;   // the labels' column
  const w = Math.max(1, sp - (sp >= 6 ? 2 : 1));
  keys.forEach((key, r) => {
    const y = top + 2 + r * FP_STAT_ROW, row = vals[key];
    let max = 0;
    for (const v of row) if (v != null) max = Math.max(max, Math.abs(v));
    for (let i = i0; i <= i1; i++) {
      const v = row[i - i0], x = logicalX(ts, i);
      if (v == null || x == null || x < -sp || x > W + sp) continue;
      const q = max ? Math.abs(v) / max : 0;
      ctx.fillStyle = key === 'vol' ? `rgba(139, 150, 165, ${(0.08 + 0.4 * q).toFixed(3)})`
        : `${v >= 0 ? s.upRgb : s.downRgb}${(0.06 + 0.5 * q).toFixed(3)})`;
      ctx.fillRect(x - w / 2, y, w, FP_STAT_ROW - 1);
      if (w < 24) continue;
      const t = fpFit(ctx, v, w, key === 'dpct');
      if (!t || x - ctx.measureText(t).width / 2 < lw + 2) continue;   // none half under the labels
      ctx.fillStyle = '#e6e6e6';
      ctx.fillText(t, x, y + FP_STAT_ROW / 2);
    }
  });
  // the labels, over the bars at the left edge
  ctx.fillStyle = s.bg;
  ctx.fillRect(0, top + 1, lw, H - 1);
  ctx.fillStyle = '#3a3a3a';
  ctx.fillRect(lw, top + 1, 1, H - 1);
  ctx.fillStyle = '#8b96a5';
  ctx.textAlign = 'left';
  names.forEach((n, r) => ctx.fillText(n, 5, top + 2 + r * FP_STAT_ROW + FP_STAT_ROW / 2));
  ctx.restore();
}

// The stacked imbalance zones: from their bar's left edge to the bar that ends them (its middle), or to the pane's
// right edge while still on; a light fill of the up (buy) or down (sell) color with its top and bottom edges drawn.
function drawFpZones(ctx, W, ts, zones, s, sp, Y) {
  for (const z of zones) {
    const xa = logicalX(ts, z.i), xe = z.end == null ? null : logicalX(ts, z.end);
    if (xa == null || (z.end != null && xe == null)) continue;
    const left = xa - sp / 2 + 1, right = z.end == null ? W : z.end === z.i ? xa + sp / 2 - 1 : xe;
    const yTop = Y((z.hi + 0.5) * s.tick), yBot = Y((z.lo - 0.5) * s.tick);
    if (right < 0 || left > W || yTop == null || yBot == null) continue;
    const rgb = z.side > 0 ? s.upRgb : s.downRgb;
    ctx.fillStyle = `${rgb}0.14)`;
    ctx.fillRect(left, yTop, right - left, yBot - yTop);
    ctx.fillStyle = `${rgb}0.75)`;
    ctx.fillRect(left, yTop, right - left, 1);
    ctx.fillRect(left, yBot - 1, right - left, 1);
  }
}

function drawFootprint(ctx, size, chart, series, s) {
  const ts = chart.timeScale(), range = ts.getVisibleLogicalRange(), bars = s.bars;
  if (!range || !bars.length) return;
  const W = size.width, sp = ts.options().barSpacing, Y = (p) => series.priceToCoordinate(p);
  const i0 = Math.max(0, Math.floor(range.from) - 1), i1 = Math.min(bars.length - 1, Math.ceil(range.to) + 1);
  const ref = bars[i1].c, pxTick = Math.abs((Y(ref) ?? 0) - (Y(ref + s.tick) ?? 0)) || 1e-6;
  const k = s.rows === 'auto' ? ([1, 2, 4, 5, 8, 10, 20, 25, 50, 100, 200, 500].find((n) => n * pxTick >= 13) || 1000) : s.rows;
  const ki = s.rows === 'auto' ? 1 : k;   // the rows imbalances are worked out on
  const rowH = k * pxTick, cells = sp >= FP_CELL_SPACING && rowH >= 5, data = sp >= FP_MIN_SPACING;
  const fs = Math.min(11, Math.floor(rowH - 2)), font = `${fs}px ${NUM_FONT}`;
  const bold = `600 ${fs}px ${NUM_FONT}`;
  const fpOf = (seq) => s.fp.get(seq), upText = fpLight(s.up), downText = fpLight(s.down);
  ctx.save();
  if (data && s.stack >= 2) drawFpZones(ctx, W, ts, fpZones(bars, fpOf, i0 - FP_ZONE_BACK, i1, ki, s), s, sp, Y);   // under the bars
  // Zoomed out with the trades in: narrower candles, a buy imbalance a tick of the up color on the right, a sell one of
  // the down color on the left, in the gaps between them.
  const narrow = data && !cells && s.marks, bw = Math.max(1, Math.floor(sp * (narrow ? 0.5 : 0.8)));
  const mw = Math.max(1, Math.floor((sp - bw) / 2) - 1), mh = Math.max(2, Math.min(4, Math.floor(ki * pxTick) - 1));
  for (let i = i0; i <= i1; i++) {
    const b = bars[i], x = logicalX(ts, i);
    if (x == null || x < -sp || x > W + sp) continue;
    const color = b.c >= b.o ? s.up : s.down, fp = data ? fpOf(b.seq) : null;
    if (!fp || !fp.rows.length || !cells) {
      fpCandle(ctx, x, bw, b, color, Y);
      if (!narrow || !fp?.rows.length) continue;
      const m = fpImbOf(fp, ki, s);
      for (const [set, rgb, mx] of [[m.buy, s.up, x + bw / 2 + 1], [m.sell, s.down, x - bw / 2 - 1 - mw]]) {
        ctx.fillStyle = rgb;
        for (const g of set) {
          const y = Y((g * ki + (ki - 1) / 2) * s.tick);
          if (y != null) ctx.fillRect(mx, y - mh / 2, mw, mh);
        }
      }
      continue;
    }
    const left = x - sp / 2 + 1, cx0 = left + 8, cw = x + sp / 2 - 1 - cx0;
    fpCandle(ctx, left + 3, 3, b, color, Y);
    const groups = fpGroups(fp.rows, k), m = fpImbOf(fp, ki, s);
    const buy = ki === k ? m.buy : new Set([...m.buy].map((r) => Math.floor(r / k)));   // the cells holding them
    const sell = ki === k ? m.sell : new Set([...m.sell].map((r) => Math.floor(r / k)));
    let maxVol = 0, maxDelta = 1, poc = null;
    for (const [g, [bid, ask]] of groups) {
      const v = bid + ask;
      if (v > maxVol) { maxVol = v; poc = g; }
      maxDelta = Math.max(maxDelta, Math.abs(ask - bid));
    }
    const text = fs >= 7 && cw >= 30;
    for (const [g, [bid, ask]] of groups) {
      const yTop = Y((g * k + k - 0.5) * s.tick), yBot = Y((g * k - 0.5) * s.tick);
      if (yTop == null || yBot == null) continue;
      const h = yBot - yTop, mid = yTop + h / 2, v = bid + ask, delta = ask - bid;
      ctx.fillStyle = s.mode === 'volume' ? `rgba(139, 150, 165, ${0.08 + 0.42 * v / maxVol})`
        : `${delta >= 0 ? s.upRgb : s.downRgb}${(0.08 + 0.5 * Math.abs(delta) / maxDelta).toFixed(3)})`;
      ctx.fillRect(cx0, yTop + 0.5, cw, h - 1);
      if (g === poc && s.poc) { ctx.strokeStyle = '#ffd600'; ctx.lineWidth = 1; ctx.strokeRect(cx0 + 0.5, yTop + 0.5, cw - 1, h - 1); }
      const buyImb = buy.has(g), sellImb = sell.has(g);
      // the imbalance marks, TradingView's: a bar of the up color on the cell's right edge (the ask side), of the down
      // color on its left (the bid side), in every mode and with or without the numbers
      if (s.marks && (buyImb || sellImb)) {
        const mh2 = Math.max(1, h - 3);
        if (sellImb) { ctx.fillStyle = s.down; ctx.fillRect(cx0 + 1, yTop + 1.5, 3, mh2); }
        if (buyImb) { ctx.fillStyle = s.up; ctx.fillRect(cx0 + cw - 4, yTop + 1.5, 3, mh2); }
      }
      if (!text) continue;
      ctx.textBaseline = 'middle';
      if (s.mode === 'bidask') {   // NinjaTrader's: an imbalanced side's number bold, in its color
        const c = cx0 + cw / 2;
        ctx.textAlign = 'right';
        ctx.font = sellImb ? bold : font;
        ctx.fillStyle = sellImb ? downText : '#c9d1d9';
        ctx.fillText(fpShort(bid), c - 4, mid);
        ctx.textAlign = 'center';
        ctx.font = font;
        ctx.fillStyle = '#6e7681';
        ctx.fillText('x', c, mid);
        ctx.textAlign = 'left';
        ctx.font = buyImb ? bold : font;
        ctx.fillStyle = buyImb ? upText : '#c9d1d9';
        ctx.fillText(fpShort(ask), c + 4, mid);
      } else {
        ctx.textAlign = 'center';
        ctx.font = buyImb || sellImb ? bold : font;
        ctx.fillStyle = s.mode === 'delta' ? (delta > 0 ? upText : delta < 0 ? downText : '#c9d1d9') : '#c9d1d9';
        ctx.fillText(fpShort(s.mode === 'delta' ? delta : v), cx0 + cw / 2, mid);
      }
    }
  }
  ctx.restore();
  drawFpStats(ctx, size, ts, bars, s, i0, i1, sp);
}

class FootprintPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'normal',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const st = this.getState();
          if (st) drawFootprint(scope.context, scope.mediaSize, this.p.chart, this.p.series, st);
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}

/* ---- Tatanka volume profiles: OnRender of the NinjaTrader indicators Auto Anchored (AAVP), Periodic (PVP) and
   Session (SVP) Volume Profile. The server runs their calculation cores (vp.py) on this app's 1-minute bars and
   trades and sends what OnRender reads; this draws it the way they do. Times are epoch ms; NinjaTrader stamps a
   bar at its end, these bars at their start. ------------------------------------------------------------------- */
const VP_FONT_PX = 11;   // SimpleFont("Segoe UI", 11)
const VP_FONT = `${VP_FONT_PX}px "Segoe UI", system-ui, sans-serif`;
const vpColor = (c) => (c && c !== 'transparent' ? c : null);
// "0" and "+0;-0;0": whole numbers, halves away from zero; a value that rounds to 0 prints 0.
const vpWhole = (v) => String(Math.sign(v) * Math.round(Math.abs(v)) || 0);
const vpSigned = (v) => { const r = Math.round(Math.abs(v)); return r ? `${v > 0 ? '+' : '-'}${r}` : '0'; };
const vpPct = (v) => String(Math.round(v * 10) / 10);   // "0.#"
// A text's lines in w px, word by word (vpText's; app.js stacks the notices by them)
function vpWrap(ctx, text, w) {
  const words = text.split(' '), lines = [];
  let line = '';
  for (const word of words) {
    const t = line ? `${line} ${word}` : word;
    if (line && ctx.measureText(t).width > w) { lines.push(line); line = word; } else line = t;
  }
  lines.push(line);
  return lines;
}
// DrawText into a box: word-wrapped to its width, the first line's top at y (up: the last line's, so a notice at the
// bottom that wraps on a narrow chart grows upward instead of off the panel).
function vpText(ctx, text, x, y, w, color, up = false) {
  if (!color) return;
  const lines = vpWrap(ctx, text, w);
  ctx.fillStyle = color;
  ctx.textBaseline = 'alphabetic';
  const top = up ? y - (lines.length - 1) * 1.33 * VP_FONT_PX : y;
  lines.forEach((l, i) => ctx.fillText(l, x, top + 1.079 * VP_FONT_PX + i * 1.33 * VP_FONT_PX));
}
function vpLine(ctx, x0, x1, y, color, width) {
  if (!color) return;
  const yy = width % 2 ? Math.round(y) + 0.5 : Math.round(y);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash([]);
  ctx.beginPath(); ctx.moveTo(x0, yy); ctx.lineTo(x1, yy); ctx.stroke();
}
function vpFill(ctx, x, y, w, h, color) {
  if (!color || !(w > 0) || !(h > 0)) return;
  ctx.fillStyle = color;
  ctx.fillRect(x, y, w, h);
}
// The chart as OnRender sees it: bar end times, the visible bars (FromIndex..ToIndex), the price range on screen, and
// GetXByTime as NinjaTrader's chart places a time (measured on its charts): with i the first bar whose close is at or
// after t, t inside bar i lies between the previous bar's center and bar i's by the time into it; in a gap before bar
// i (a session's open, a weekend) it is the previous bar's center. So a period's start is one bar left of its first
// bar, and a forming profile's last minute partway to the forming bar. barEnd(b): a time bar's close (a session's last
// bar closes with it), else its open plus the bar period. Time bars run on by the bar period before the first and after
// the last bar (this app can hold older profiles than bars); other bars: the bar holding t, the ends at the ends.
function vpView(chart, series, bars, periodMs, H, barEnd) {
  const ts = chart.timeScale(), n = bars.length, r = ts.getVisibleLogicalRange();
  if (!n || !r) return null;
  const P = periodMs;
  const endT = (i) => (P ? bars[i].t + P : i + 1 < n ? bars[i + 1].t : Math.max(bars[i].t, Date.now()));
  const closeT = (i) => (barEnd ? Math.min(barEnd(bars[i]), bars[i].t + P) : bars[i].t + P);
  const clamp = (i) => Math.min(n - 1, Math.max(0, i));
  const from = clamp(Math.round(r.from)), to = clamp(Math.round(r.to));
  const xOf = (t) => {
    if (P) {
      let i = barIndexFrom(bars, t - P);
      if (i >= 0 && closeT(i) < t) i = i + 1 < n ? i + 1 : -1;   // a session's last bar, closed before its period ends
      if (i < 0) return logicalX(ts, n - 1 + (t - endT(n - 1)) / P);
      if (i === 0) return logicalX(ts, (t - closeT(0)) / P);
      return logicalX(ts, i - Math.min(1, (closeT(i) - t) / P));
    }
    return ts.logicalToCoordinate(clamp(barIndexTo(bars, t)));
  };
  const a = series.coordinateToPrice(0), b = series.coordinateToPrice(H);
  if (a == null || b == null) return null;
  return { ts, n, from, to, endT, xOf, min: Math.min(a, b), max: Math.max(a, b), Y: (p) => series.priceToCoordinate(p) };
}
// TatankaAavpCore.ProfileLayout.Get
function vpLayout(anchorX, latestX, panelLeft, panelRight, widthPercent, pin, padding) {
  let left = anchorX, right = Math.max(anchorX + 2, latestX);
  if (pin) {
    const gap = Math.min(Math.max(0, padding), Math.max(0, (panelRight - panelLeft - 2) / 2));
    left = panelLeft + gap;
    right = Math.max(left + 1, panelRight - gap);
  }
  return { left, right, width: (right - left) * Math.max(1, Math.min(100, widthPercent)) / 100 };
}
// The AAVP / PVP histogram rows (the same code in both): rows [low tick, high tick, up, down].
function vpMinuteRows(ctx, p, tick, o, v, left, right, width, alignLeft) {
  const c = { up: vpColor(o.UpVolumeBrush), down: vpColor(o.DownVolumeBrush), vaUp: vpColor(o.ValueAreaUpBrush),
    vaDown: vpColor(o.ValueAreaDownBrush), text: vpColor(o.TextBrush) };
  for (let i = 0; i < p.rows.length; i++) {
    const [lt, ht, up, down] = p.rows[i], total = up + down;
    if (total <= 0) continue;
    const lo = (lt - 0.5) * tick, hi = (ht + 0.5) * tick;
    if (hi < v.min || lo > v.max) continue;
    const y1 = v.Y(hi), y2 = v.Y(lo);
    if (y1 == null || y2 == null) continue;
    const fullHeight = Math.abs(y2 - y1);
    const height = Math.max(0.15, fullHeight - Math.min(o.RowGapPixels, fullHeight * 0.35));
    const y = Math.min(y1, y2) + (fullHeight - height) / 2;
    const va = i >= p.val_i && i <= p.vah_i;
    let first = va ? c.vaUp : c.up;
    const second = va ? c.vaDown : c.down;
    let w1, w2 = 0, label;
    if (o.VolumeMode === 'UpDown') {
      w1 = width * up / p.max;
      w2 = width * down / p.max;
      label = `${vpWhole(up)} / ${vpWhole(down)}`;
    } else if (o.VolumeMode === 'Delta') {
      const delta = up - down;
      w1 = p.max_delta > 0 ? width * Math.abs(delta) / p.max_delta : 0;
      if (delta < 0) first = second;
      label = vpSigned(delta);
    } else {
      w1 = width * total / p.max;
      label = vpWhole(total);
    }
    const rowLeft = alignLeft ? left : right - w1 - w2;
    if (w1 > 0) vpFill(ctx, rowLeft, y, w1, height, first);
    if (w2 > 0) vpFill(ctx, rowLeft + w1, y, w2, height, second);
    if (o.ShowRowValues && fullHeight >= 12 && w1 + w2 >= 55) vpText(ctx, label, rowLeft + 3, y, w1 + w2 - 3, c.text);
  }
}
// Where a drawn AAVP or PVP profile is, for its hover text (app.js vpHover: which bars its period took): s.hits, when
// the caller keeps them.
function vpHit(s, p, v, left, right) {
  if (!s.hits) return;
  const top = v.Y(p.high_edge), bottom = v.Y(p.low_edge);
  if (top != null && bottom != null) s.hits.push({ left, right, top: Math.min(top, bottom), bottom: Math.max(top, bottom), p });
}
function vpBox(ctx, p, v, left, right, color) {
  const top = v.Y(p.high_edge), bottom = v.Y(p.low_edge);
  if (top != null && bottom != null) vpFill(ctx, left, Math.min(top, bottom), Math.max(1, right - left), Math.abs(bottom - top), vpColor(color));
}
// RenderLevel / DrawLevel: a level from left to `end`, inside the panel; its name and price at the right of the
// profile when labels are on.
function vpLevel(ctx, v, s, price, name, left, right, end, edge, color, label) {
  if (price < v.min || price > v.max) return;
  const y = v.Y(price), o = s.set;
  if (y == null) return;
  if (end >= 0 && left <= edge) vpLine(ctx, Math.max(0, left), Math.min(edge, end), y, vpColor(color), o.LineWidth);
  if (label != null) vpText(ctx, `${name} ${s.fmt(price)}`, label, y - 15, 110, vpColor(color));
}

// Whether a profile's answer has something to draw.
function vpHas(s) {
  const d = s.d;
  if (s.kind === 'aavp') { const p = d?.profile; return !!(p && p.rows.length && p.max > 0); }
  return !!(s.kind === 'pvp' ? d?.profiles?.length : d?.sessions?.length);
}
// What an indicator writes at the top of the panel instead of drawing (an error, or no data yet), or null. NinjaTrader's
// texts, naming this app's settings where they name its own (Days to load, Trading Hours): the history stored here
// (Backfill, docs/DATA.md) and the chart's ETH/RTH. A stock's (s.ext, its history from Interactive Brokers): nothing
// while its notice says how the history stands (s.ibNote), else s.extEmpty.
function vpMessage(s) {
  const d = s.d;
  if (s.ext && !s.error && !vpHas(s)) return s.ibNote ? null : `Tatanka ${{ aavp: 'AAVP', pvp: 'PVP', prof: 'SVP' }[s.kind]}: ${s.extEmpty}`;
  if (s.kind === 'aavp') {
    const p = d?.profile;
    return s.error || (!p || !p.rows.length || p.max <= 0 ? 'Tatanka AAVP: waiting for 1-minute history. Check the connection and the 1-minute history stored here (Backfill).' : null);
  }
  if (s.kind === 'pvp') return s.error || (!d?.profiles?.length ? 'Tatanka PVP: waiting for 1-minute history. Check the connection and the 1-minute history stored here (Backfill).' : null);
  return s.error || (!d?.sessions?.length ? 'Tatanka SVP: no ticks in the custom session. Check the trades and 1-minute history stored here, ETH/RTH, and session time zone.' : null);
}
// ... and at the bottom: the incomplete-history or row-cap notice, or null. A stock's (s.ext): how its history from
// Interactive Brokers stands and which bars its profiles took (s.ibNote), first.
function vpNotice(s) {
  if (vpMessage(s)) return null;
  const own = vpHas(s) ? vpOwnNotice(s) : null;
  return [s.ibNote, own].filter(Boolean).join(' ') || null;
}
function vpOwnNotice(s) {
  if (s.kind === 'prof' && s.ext) return 'SVP: from Interactive Brokers\' 1-minute bars (no trades are stored for this symbol): each bar\'s volume spread over its range, up or down by its close.';
  if (s.kind === 'prof') {   // this app's own: sessions with minutes when no trade feed ran here
    const n = s.d.sessions.filter((p) => p.approx).length;
    return n ? `SVP: ${n === s.d.sessions.length ? 'no' : `${n} of ${s.d.sessions.length} sessions have minutes with no`} trades stored here; those minutes use 1-minute bars (volume spread over each bar, up or down by its close).` : null;
  }
  const o = s.set, p = s.kind === 'aavp' ? s.d.profile : s.d.profiles.at(-1);
  if (o.ShowHistoryNotice && p.first) {
    return s.kind === 'aavp' ? `AAVP: load history from before ${p.window[0]} for the full ${o.AnchorPeriod} anchor. Missing history cannot be reconstructed.`
      : 'PVP: first loaded period may be incomplete. Load history from before its start.';
  }
  return p.capped ? `${s.kind.toUpperCase()}: row height increased to keep the profile within 20,000 rows.` : null;
}

// On D, W and M charts (app.js vpBase: cal): the bars a profile's trading days fall in, [first, last] (indexes), each the
// last bar whose trade date is on or before the day; the first bar when the profile starts before it, null when it
// ends before it. firstTd, lastTd: "YYYY-MM-DD".
function vpCalBars(bars, firstTd, lastTd) {
  let first = -1, last = -1;
  for (let i = 0; i < bars.length; i++) {
    const d = sessionDay(bars[i].t);
    if (d > lastTd) break;
    if (d <= firstTd) first = i;
    last = i;
  }
  return last < 0 ? null : [Math.max(0, first), last];
}
// Half a bar's width on screen (bar centers one spacing apart): a profile on D, W and M bars runs edge to edge.
function vpHalfBar(ts, bars) {
  const n = bars.length;
  const spacing = n > 1 ? Math.abs(ts.logicalToCoordinate(1) - ts.logicalToCoordinate(0)) : ts.options().barSpacing;
  return Math.max(1, spacing) / 2;
}
function drawAavp(ctx, W, H, v, s) {
  const o = s.set, d = s.d, p = d.profile;
  let g = null;
  if (s.daily) {   // TatankaAavpCore.DailyBarRange: the daily bars of the trading days with data
    const bars = s.bars;
    const first = bars.findIndex((b) => sessionDay(b.t) >= d.first_td);
    let last = -1;
    for (let i = bars.length - 1; i >= 0; i--) if (sessionDay(bars[i].t) <= d.last_td) { last = i; break; }
    if (first >= 0 && last >= first && first <= v.to && last >= v.from) {
      const firstX = v.ts.logicalToCoordinate(first), lastX = v.ts.logicalToCoordinate(last);
      let spacing = Math.max(2, v.ts.options().barSpacing * 0.8);
      if (bars.length > 1) spacing = Math.max(2, Math.abs(firstX - v.ts.logicalToCoordinate(first > 0 ? first - 1 : first + 1)));
      const half = Math.max(2, Math.abs(spacing)) / 2;
      g = vpLayout(firstX - half, lastX + half, 0, W, o.WidthPercent, o.PinToVisibleEdge, o.EdgePaddingPixels);
    }
  } else if (s.cal) {   // W, M, 2D...: from the bar its first trading day falls in to the one its last does
    const r = vpCalBars(s.bars, d.first_td, d.last_td);
    if (r && r[0] <= v.to && r[1] >= v.from) {
      const half = vpHalfBar(v.ts, s.bars);
      g = vpLayout(v.ts.logicalToCoordinate(r[0]) - half, v.ts.logicalToCoordinate(r[1]) + half, 0, W, o.WidthPercent,
        o.PinToVisibleEdge, o.EdgePaddingPixels);
    }
  } else if (!(p.start > v.endT(v.to) || p.last < v.endT(v.from))) {
    // NinjaTrader's minute series loads the chart's days, so its profile starts at the first loaded session's open: one
    // bar left of the first bar (GetXByTime). This one holds the anchor's whole stretch (a Year from Jan 1): from before
    // the first bar it starts where that bar opens, as there, not at a time counted back by the bar length over nights
    // and weekends, far off the chart's left.
    const anchorX = p.start < s.bars[0].t && !s.periodMs ? v.ts.logicalToCoordinate(0) : v.xOf(Math.max(p.start, s.bars[0].t));
    g = vpLayout(anchorX, v.xOf(p.last), 0, W, o.WidthPercent, o.PinToVisibleEdge, o.EdgePaddingPixels);
  }
  if (g) {
    if (s.hits) vpHit(s, p, v, g.left, g.right);
    vpBox(ctx, p, v, g.left, g.right, o.HistogramBackgroundBrush);
    if (o.ShowProfile) vpMinuteRows(ctx, p, s.tick, o, v, g.left, g.right, g.width, o.Placement === 'Left');
    const label = o.ShowLevelLabels ? Math.max(4, Math.min(g.right + 4, W - 110)) : null;
    if (o.ShowVah) vpLevel(ctx, v, s, p.vah, 'VAH', g.left, g.right, g.right, W, o.ValueAreaLineBrush, label);
    if (o.ShowVal) vpLevel(ctx, v, s, p.val, 'VAL', g.left, g.right, g.right, W, o.ValueAreaLineBrush, label);
    if (o.ShowPoc) vpLevel(ctx, v, s, p.poc, 'POC', g.left, g.right, g.right, W, o.PocLineBrush, label);
  }
}

// PVP's "until touched" ends: TatankaPeriodicVolumeProfile.ObserveTouches on the chart's own bars, as NinjaTrader
// checks them (v1.0.1): the first bar after a closed profile's last minute (opening at or after its end) whose low and
// high hold the level, a billionth of the level either way (Touches.Holds). bars: the chart's, stamped at their open;
// hl(i): bar i's [low, high] as the chart has it (Renko bricks, Heikin Ashi bars). A period that ended before the first
// bar keeps the server's touch from its 1-minute bars when that came before the first bar (the bars between are not
// here). Returns start -> {poc, vah, val}: {i} the touching bar, or {t} that time. memo (a Map, kept by the caller for
// the same bars, more appended at the end): each profile's touches found so far, by its levels; a touch found stays (as
// NinjaTrader's), the levels not touched yet are checked again only from the last bar checked (it was forming) on.
function pvpTouches(profiles, bars, hl, memo) {
  const out = new Map(), n = bars.length, first = n ? bars[0].t : Infinity;
  for (const p of profiles) {
    if (!p.closed || !p.rows?.length) continue;
    const sig = `${p.last}|${p.poc}|${p.vah}|${p.val}|${p.touch?.poc}|${p.touch?.vah}|${p.touch?.val}`;
    let e = memo?.get(p.start);
    if (!e || e.sig !== sig) e = { sig, t: {}, next: -1 };
    if (e.next < 0) e.next = barIndexFrom(bars, p.last);   // none yet: the bars after it may come
    for (const name of ['poc', 'vah', 'val']) {
      if (e.t[name]) continue;
      const lv = p[name], eps = 1e-9 * Math.max(1, Math.abs(lv)), srv = p.touch?.[name];
      if (p.last < first && srv != null && srv <= first) { e.t[name] = { t: srv }; continue; }
      for (let i = e.next < 0 ? n : e.next; i < n; i++) {
        const [lo, hi] = hl(i);
        if (lo <= lv + eps && hi >= lv - eps) { e.t[name] = { i }; break; }
      }
    }
    if (e.next >= 0) e.next = Math.max(e.next, n - 1);
    out.set(p.start, e.t);
    memo?.set(p.start, e);
  }
  return out;
}

function drawPvp(ctx, W, H, v, s) {
  const o = s.set, list = s.d.profiles;
  const pinned = o.Placement === 'ChartRightLatest';
  for (let n = 0; n < list.length; n++) {
    const p = list[n], latest = n === list.length - 1;
    if (!p.rows.length || p.max <= 0 || p.start > v.endT(v.to)) continue;
    if (pinned && !latest) continue;
    if (s.cal && !pinned && p.last < s.bars[0].t) continue;   // D, W, M: a period before the chart's first bar
    let left = v.xOf(p.start), right = v.xOf(p.last);
    if (s.cal) {   // from the left edge of the bar its first minute is in to the right edge of its last minute's
      const half = vpHalfBar(v.ts, s.bars);
      left -= half;
      right += half;
    }
    let width = Math.max(2, right - left) * o.WidthPercent / 100;
    if (pinned) {
      right = W - o.RightPaddingPixels;
      width = Math.max(1, W * o.WidthPercent / 100);
      left = right - width;
    }
    if (pinned || p.last >= v.endT(v.from)) {
      if (s.hits) vpHit(s, p, v, left, right);
      vpBox(ctx, p, v, left, right, o.HistogramBackgroundBrush);
      if (o.ShowProfile) vpMinuteRows(ctx, p, s.tick, o, v, left, right, width, o.Placement === 'Left');
    }
    const label = latest && o.ShowLevelLabels ? Math.max(4, Math.min(right + 4, W - 110)) : null;
    const at = (touch) => (touch.i != null ? v.ts.logicalToCoordinate(touch.i) : v.xOf(touch.t));
    const end = (extend, touch) => (!extend ? right : o.ExtensionBehavior === 'UntilTouched' && touch ? Math.max(right, at(touch) ?? W) : W);
    const t = s.touches?.get(p.start) || {};
    if (o.ShowVah) vpLevel(ctx, v, s, p.vah, 'VAH', left, right, end(o.ExtendVah, t.vah), W, o.ValueAreaLineBrush, label);
    if (o.ShowVal) vpLevel(ctx, v, s, p.val, 'VAL', left, right, end(o.ExtendVal, t.val), W, o.ValueAreaLineBrush, label);
    if (o.ShowPoc) vpLevel(ctx, v, s, p.poc, 'POC', left, right, end(o.ExtendPoc, t.poc), W, o.PocLineBrush, label);
  }
}

function drawSvp(ctx, W, H, v, s) {
  const o = s.set, list = s.d.sessions;
  const c = { up: vpColor(o.UpVolumeBrush), down: vpColor(o.DownVolumeBrush), vaUp: vpColor(o.ValueAreaUpBrush),
    vaDown: vpColor(o.ValueAreaDownBrush), text: vpColor(o.TextBrush) };
  const visibleFirst = v.endT(v.from), visibleLast = v.endT(v.to), lastLoaded = v.endT(v.n - 1), tick = s.tick;
  const pinned = o.Alignment === 'ChartRightLatest';
  for (let i = 0; i < list.length; i++) {
    const p = list[i], latest = i === list.length - 1;
    if (!p.rows.length) continue;
    if (pinned && !latest) continue;
    if (pinned && visibleLast < p.start) continue;   // not the latest profile on a scrolled-back date
    if (!pinned && (p.end < visibleFirst || p.start > visibleLast)) continue;
    // A forming session's right edge follows its latest tick; a finished one uses its scheduled end.
    let edgeTime = p.last < p.end ? p.last : p.end;
    if (lastLoaded >= p.end) edgeTime = p.end;
    const sessionLeft = v.xOf(p.start), sessionRight = v.xOf(edgeTime);
    const right = pinned ? W - o.RightPaddingPixels : sessionRight;
    const span = pinned ? W : Math.max(2, sessionRight - sessionLeft);
    const width = Math.max(1, span * o.WidthPercent / 100);
    const lineLeft = pinned ? Math.max(0, right - width) : sessionLeft;
    const boxTop = v.Y(p.high_edge), boxBottom = v.Y(p.low_edge);
    if (boxTop != null && boxBottom != null) {
      vpFill(ctx, pinned ? right - width : sessionLeft, Math.min(boxTop, boxBottom), pinned ? width : Math.max(1, right - sessionLeft),
        Math.abs(boxBottom - boxTop), vpColor(o.HistogramBackgroundBrush));
    }
    if (o.ShowProfile) {
      for (const [key, up, down] of p.rows) {
        const lowEdge = key * p.row_size - tick / 2, highEdge = lowEdge + p.row_size;
        if (highEdge < v.min || lowEdge > v.max) continue;
        const top = v.Y(highEdge), bottom = v.Y(lowEdge);
        if (top == null || bottom == null) continue;
        const fullHeight = Math.abs(bottom - top);
        // Keep subpixel rows subpixel; forcing every row to 1px inflates dense profiles.
        const height = Math.max(0.2, fullHeight - Math.min(o.RowGapPixels, fullHeight * 0.35));
        const y = Math.min(top, bottom) + (fullHeight - height) / 2;
        const upWidth = width * up / p.max, downWidth = width * down / p.max;
        const inVa = key >= p.val_key && key <= p.vah_key, left = right - upWidth - downWidth;
        if (upWidth > 0) vpFill(ctx, left, y, upWidth, height, inVa ? c.vaUp : c.up);
        if (downWidth > 0) vpFill(ctx, right - downWidth, y, downWidth, height, inVa ? c.vaDown : c.down);
        if (o.ShowRowVolumes && fullHeight >= 12 && upWidth + downWidth >= 60) vpText(ctx, `${vpWhole(up)} / ${vpWhole(down)}`, left + 3, y, upWidth + downWidth - 3, c.text);
      }
    }
    const label = o.ShowLevelLabels && latest ? Math.max(4, Math.min(right + 5, W - 110)) : null;
    if (o.ShowVah) vpLevel(ctx, v, s, p.vah, 'VAH', lineLeft, right, o.ExtendVahToChartEdge ? W : right, W, o.ValueAreaLineBrush, label);
    if (o.ShowVal) vpLevel(ctx, v, s, p.val, 'VAL', lineLeft, right, o.ExtendValToChartEdge ? W : right, W, o.ValueAreaLineBrush, label);
    if (o.ShowPoc) vpLevel(ctx, v, s, p.poc, 'POC', lineLeft, right, o.ExtendPocToChartEdge ? W : right, W, o.PocLineBrush, label);
  }
}

// s.textX, s.msgY, s.noticeY: where its texts go (NinjaTrader: 12 px in, 35 px from the top, 23 from the bottom), moved
// by the caller so the legend, the drawing tools and the other profiles' texts are not written over.
function drawVp(ctx, size, chart, series, s) {
  const W = size.width, H = size.height;
  ctx.save();
  ctx.font = VP_FONT;
  const text = vpColor(s.set.TextBrush), m = vpMessage(s);
  const x = s.textX ?? 12;
  if (m) vpText(ctx, m, x, s.msgY ?? 35, Math.max(100, W - x - 12), text);
  else {
    const v = vpView(chart, series, s.bars, s.periodMs, H, s.barEnd);
    if (v && vpHas(s)) {
      if (s.kind === 'aavp') drawAavp(ctx, W, H, v, s);
      else if (s.kind === 'pvp') drawPvp(ctx, W, H, v, s);
      else drawSvp(ctx, W, H, v, s);
    }
    const n = vpNotice(s);
    if (n) vpText(ctx, n, x, H - (s.noticeY ?? 23), Math.max(100, W - x - 12), text, true);
  }
  ctx.restore();
}
// SVP's POC, VAH and VAL plots at a chart bar closing at T, as NinjaTrader's PublishLevels sets them on each bar (its
// Data Box): the newest session started by then (its first minute), as of T to the minute (its dev: [minute end, POC,
// VAH, VAL] where they changed); a session's last values from its end until the next one starts; a forming session's
// latest past the minutes it has so far (dev_to). null before the first session kept, or while a session's are on
// their way.
function svpAt(sessions, T) {
  for (let s = sessions.length - 1; s >= 0; s--) {
    const p = sessions[s], dev = p.dev;
    if (!dev) { if (p.start <= T) return null; continue; }   // its values on their way
    if (!dev.length) { if (!p.done && T === Infinity) return [p.poc, p.vah, p.val]; continue; }   // in its first minute
    if (dev[0][0] > T) continue;
    if (!p.done && T > (p.dev_to ?? -Infinity)) return [p.poc, p.vah, p.val];
    let lo = 0, hi = dev.length - 1;   // the last at or before T
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (dev[m][0] <= T) lo = m; else hi = m - 1; }
    return dev[lo].slice(1);
  }
  return null;
}
// The latest profile's levels, as the indicators publish them to their POC / VAH / VAL plots.
function vpLatest(s) {
  const d = s && !s.error ? s.d : null;
  const p = !d ? null : s.kind === 'aavp' ? d.profile : (s.kind === 'pvp' ? d.profiles : d.sessions)?.at(-1);
  return p && p.rows.length ? p : null;
}
// DisplayName: "Tatanka AAVP (Year, Total, VA 68%, 200 NumberOfRows)  POC ...  VAH ...  VAL ..."; SVP's window is the one the
// server ran (its hours: moved to the instrument's own with Use Instrument Hours), as NinjaTrader's label since SVP 1.1.0
function vpTitle(s) {
  const o = s.set, pct = vpPct(o.ValueAreaPercent);
  let name = `Tatanka ${{ aavp: 'AAVP', pvp: 'PVP', prof: 'SVP' }[s.kind]}`;
  if (o.ShowInputsInLabel) {
    name += s.kind === 'aavp' ? ` (${o.AnchorPeriod}, ${o.VolumeMode}, VA ${pct}%, ${o.RowSize} ${o.RowsLayout})`
      : s.kind === 'pvp' ? ` (${o.PeriodMultiplier} ${o.Period}, ${o.VolumeMode}, VA ${pct}%, ${o.RowSize} ${o.RowsLayout})`
        : ` (${(!s.error && s.d?.hours) || `${o.SessionStart}-${o.SessionEnd}`}, ${o.SessionTimeZone}, VA ${pct}%, ${o.Alignment})`;   // the window it ran (Use Instrument Hours)
  }
  const p = vpLatest(s);
  if (o.ShowValuesInLabel && p) name += `  POC ${s.fmt(p.poc)}  VAH ${s.fmt(p.vah)}  VAL ${s.fmt(p.val)}`;
  return name;
}
// A price marker's text: black on a light plot color, white on a dark one.
const vpTagText = (hex) => { const [r, g, b] = hexRgb(hex); return (r * 299 + g * 587 + b * 114) / 1000 > 150 ? '#000000' : '#ffffff'; };

class VolumeProfilePrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const s = this.getState();
          if (s) drawVp(scope.context, scope.mediaSize, this.p.chart, this.p.series, s);
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  // PaintPriceMarkers with the POC / VAH / VAL plots (PlotStyle.PriceBox), a plot hidden when its level is off.
  priceAxisViews() {
    const s = this.p && this.getState(), p = vpLatest(s);
    if (!p) return axisStack.views(this, []);
    const o = s.set, Y = (x) => this.p.series.priceToCoordinate(x);
    return axisStack.views(this, [[o.ShowPoc, p.poc, o.PocLineBrush], [o.ShowVah, p.vah, o.ValueAreaLineBrush], [o.ShowVal, p.val, o.ValueAreaLineBrush]]
      .filter(([on, , c]) => on && vpColor(c)).map(([, price, c]) => ({
        coordinate: () => Y(price) ?? -100, text: () => s.fmt(price), textColor: () => vpTagText(c), backColor: () => c,
        visible: () => Y(price) != null,
      })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}

// Calls back after each paint of a pane, so what sits over it (an indicator's header: app.js paneHds) follows its place
// as panes come and go or are dragged to another height.
class PaneProbe {
  constructor(cb) {
    this.cb = cb;
    this.views = [{ zOrder: () => 'top', renderer: () => ({ draw: () => this.cb() }) }];
  }
  paneViews() { return this.views; }
}

/* ---- Tatanka Level Lines 1.1.1: a port of the NinjaTrader OnRender. A range (top, bottom, optional midpoint and
   shading) and any number of custom lines "price|label|color|style|width"; labels on the right edge above each line,
   price appended, pushed down instead of overlapping. ------------------------------------------------------------ */
const NT_DASH = {   // NinjaTrader's DashStyleHelper, in line widths
  Solid: [], Dash: [3, 3], Dot: [1, 2], DashDot: [3, 3, 1, 3], DashDotDot: [3, 3, 1, 3, 1, 3],
};
function ntDash(dash, width) { return (NT_DASH[dash] || []).map((k) => k * Math.max(1, width)); }
// WPF's named colors (System.Windows.Media.Colors), as ColorConverter takes them in any case: all are CSS names too,
// but not every CSS name is one of them (grey, rebeccapurple, system colors, inherit).
const WPF_NAMES = new Set(('aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown '
  + 'burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray '
  + 'darkgreen darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue '
  + 'darkslategray darkturquoise darkviolet deeppink deepskyblue dimgray dodgerblue firebrick floralwhite forestgreen fuchsia '
  + 'gainsboro ghostwhite gold goldenrod gray green greenyellow honeydew hotpink indianred indigo ivory khaki lavender '
  + 'lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightpink '
  + 'lightsalmon lightseagreen lightskyblue lightslategray lightsteelblue lightyellow lime limegreen linen magenta maroon '
  + 'mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise '
  + 'mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid '
  + 'palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple red rosybrown '
  + 'royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray snow springgreen '
  + 'steelblue tan teal thistle tomato transparent turquoise violet wheat white whitesmoke yellow yellowgreen').split(' '));
// WPF colors as ColorConverter reads them: a name, or hex #RGB, #ARGB, #RRGGBB, #AARRGGBB (alpha first; a short form
// doubles each digit: #F0F is #FF00FF, #8F0F is #88FF00FF); null when it is not one.
function wpfColor(text) {
  let t = (text || '').trim();
  if (/^#[0-9a-f]{3,4}$/i.test(t)) t = `#${[...t.slice(1)].map((c) => c + c).join('')}`;
  if (/^#[0-9a-f]{8}$/i.test(t)) {
    const n = parseInt(t.slice(1), 16);
    return `rgba(${(n >>> 16) & 255}, ${(n >>> 8) & 255}, ${n & 255}, ${((n >>> 24) & 255) / 255})`;
  }
  if (/^#[0-9a-f]{6}$/i.test(t)) return t.toLowerCase();
  return WPF_NAMES.has(t.toLowerCase()) ? t.toLowerCase() : null;
}
const LL_DASH_NAMES = { solid: 'Solid', dash: 'Dash', dashed: 'Dash', dot: 'Dot', dotted: 'Dot', dashdot: 'DashDot', dashdotdot: 'DashDotDot' };
// BuildCustomLines: separators , ; and new lines; price required (> 0), the rest falls back to the default line. The
// price is the whole field, as NinjaTrader's double.TryParse takes it, or in 32nds (110'16) as If/Then reads it.
function parseLevelLines(text, def) {
  const out = [];
  for (const raw of (text || '').split(/[,;\n\r]+/)) {
    if (!raw.trim()) continue;
    const f = raw.split('|'), price = biasNumber(f[0]);
    if (!(price > 0)) continue;
    const width = f.length > 4 && parseFloat(f[4]) > 0 ? parseFloat(f[4]) : def.width;
    out.push({ price, label: (f[1] || '').trim(), color: (f.length > 2 && wpfColor(f[2])) || def.color,
      dash: (f.length > 3 && LL_DASH_NAMES[f[3].replace(/\s/g, '').toLowerCase()]) || def.dash, width });
  }
  return out;
}
// s: the settings (nt_schema "lines") with this symbol's range and levels; fmt formats a price like the instrument.
function levelLinesOf(s) {
  const lines = [];
  if (s.RangeTop > 0) lines.push({ price: s.RangeTop, label: s.RangeTopLabel, ...s.RangeStroke });
  if (s.RangeBottom > 0) lines.push({ price: s.RangeBottom, label: s.RangeBottomLabel, ...s.RangeStroke });
  if (s.ShowRangeMid && s.RangeTop > 0 && s.RangeBottom > 0) lines.push({ price: (s.RangeTop + s.RangeBottom) / 2, label: s.RangeMidLabel, ...s.RangeMidStroke });
  return lines.concat(parseLevelLines(s.CustomLevels, s.DefaultStroke));
}
// NinjaTrader's label font (SimpleFont: family, size, Bold, Italic) as a canvas font.
const llFont = (f) => `${f.italic ? 'italic ' : ''}${f.bold ? 'bold ' : ''}${f.size}px ${f.family}, sans-serif`;
function drawLevelLines(ctx, size, series, s, fmt) {
  const x0 = 0, x1 = size.width, Y = (p) => series.priceToCoordinate(p);
  if (s.FillRange && s.RangeTop > 0 && s.RangeBottom > 0) {
    const yHi = Y(Math.max(s.RangeTop, s.RangeBottom)), yLo = Y(Math.min(s.RangeTop, s.RangeBottom));
    if (yHi != null && yLo != null) {
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(100, s.RangeFillOpacity)) / 100;
      ctx.fillStyle = s.RangeFillBrush;
      ctx.fillRect(x0, yHi, x1 - x0, yLo - yHi);
      ctx.restore();
    }
  }
  const labels = [];
  for (const l of levelLinesOf(s)) {
    const y = Y(l.price);
    if (y == null || y < 0 || y > size.height) continue;   // NinjaTrader skips lines outside the price scale
    // the stroke's opacity (Stroke.Opacity, on its BrushDX): its line and its label's text, over the color's own alpha
    const alpha = Math.max(0, Math.min(100, l.opacity ?? 100)) / 100;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = l.color;
    ctx.lineWidth = l.width;
    ctx.setLineDash(ntDash(l.dash, l.width));
    const yy = l.width % 2 ? Math.round(y) + 0.5 : Math.round(y);
    ctx.beginPath(); ctx.moveTo(x0, yy); ctx.lineTo(x1, yy); ctx.stroke();
    ctx.restore();
    const label = (l.label || '').trim(), text = s.ShowPriceInLabel ? (label ? `${label}  ${fmt(l.price)}` : fmt(l.price)) : label;
    if (text) labels.push({ y, text, color: l.color, width: l.width, alpha });
  }
  if (!labels.length) return;
  labels.sort((a, b) => a.y - b.y);   // top to bottom: one that would overlap the label above moves down
  const pad = 4, font = s.LabelFont || { family: 'Arial', size: 11 }, h = Math.ceil(font.size * 1.25);
  ctx.save();
  ctx.font = llFont(font);
  ctx.textBaseline = 'top';
  let lastBottom = -Infinity;
  for (const l of labels) {
    const w = ctx.measureText(l.text).width;
    let ty = s.LabelAboveLine ? l.y - h - l.width / 2 - 1 : l.y + l.width / 2 + 1;
    if (ty < lastBottom + 1) ty = lastBottom + 1;
    const tx = s.LabelsOnRight ? x1 - w - pad * 2 : x0 + pad;
    if (s.LabelBackground) { ctx.globalAlpha = 1; ctx.fillStyle = 'rgba(0, 0, 0, 0.6)'; ctx.fillRect(tx - pad, ty, w + pad * 2, h); }
    ctx.globalAlpha = l.alpha;
    ctx.fillStyle = l.color;
    ctx.fillText(l.text, tx, ty + 1);
    lastBottom = ty + h;
  }
  ctx.restore();
}
class LevelLinesPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const st = this.getState();
          if (st) drawLevelLines(scope.context, scope.mediaSize, this.p.series, st.s, st.fmt);
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}

// ---- Opening range and session levels (app.js: the study 'orng' and its copies) --------------------------------------
// Worked out from 1-minute bars of the chart's symbol and hours, so every timeframe and bar type (tick, volume, range,
// Renko) draws the same levels, and the server's twin (chartsrv/orng.py) gives alerts the same numbers. A session is a
// trade date, as the 1D chart's bars: from its 17:00 CT open to its close, a holiday halt's short session counted
// toward the next trade date (taTradeDay). Times are Chicago's; holidays are CME's for the chart's group
// (setSessionHolidays).
const orCtCache = new Map();
let orCtFmt = null;
// 'YYYY-MM-DD' and 'HH:MM' on Chicago's clock, as epoch ms.
function orCt(day, hhmm) {
  const key = `${day} ${hhmm}`;
  let v = orCtCache.get(key);
  if (v == null) {
    orCtFmt ??= new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', year: 'numeric', month: 'numeric', day: 'numeric',
      hour: 'numeric', minute: 'numeric', hourCycle: 'h23' });
    const [y, mo, d] = day.split('-').map(Number), [h, mi] = hhmm.split(':').map(Number), want = Date.UTC(y, mo - 1, d, h, mi);
    v = want + 6 * 3600e3;
    for (let k = 0; k < 3; k++) {
      const p = Object.fromEntries(orCtFmt.formatToParts(v).map((x) => [x.type, Number(x.value)]));
      v += want - Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute);
    }
    if (orCtCache.size > 20000) orCtCache.clear();
    orCtCache.set(key, v);
  }
  return v;
}
const orAddDays = (day, n) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
// CME's hours that day for the chart's holiday group: 'closed', a halt's or early close's 'HH:MM', or null.
function orHoliday(day) {
  const h = sessionHolidays[day];
  if (!h || !sessionGroup) return null;
  if (h.closed) return 'closed';
  const at = (v) => (v && typeof v === 'object' ? v[sessionGroup] ?? v.default : v);
  return at(h.halt) || at(h.close) || null;
}
// Where a trade date's lines end: glx the Globex close (16:00 CT), rth the regular-hours close (ES 15:00, CL 13:30,
// GC 12:30), each at a holiday's halt or early close when that comes first; end the session's (an RTH chart's: rth).
function orEnds(day, rth, rthOnly) {
  const hol = orHoliday(day), cut = hol && hol !== 'closed' ? orCt(day, hol) : Infinity;
  const glx = Math.min(orCt(day, '16:00'), cut), rthEnd = rth ? Math.min(orCt(day, rth[1]), cut) : glx;
  return { glx, rth: rthEnd, end: rthOnly ? rthEnd : glx };
}
// A window's start on trade date day: 'rth' the regular-hours open, 'globex' the 17:00 CT open the evening before (a
// Monday's: Sunday 17:00), 'london' London's 08:00, 'HH:MM' that time in the session (17:00 and later: the evening before).
function orWinStart(day, start, rth) {
  if (start === 'london') return orLondon(day);
  if (start === 'rth') return rth ? orCt(day, rth[0]) : null;
  if (start === 'globex') return orCt(orAddDays(day, -1), '17:00');
  return /^\d\d:\d\d$/.test(start) ? orCt(start >= '17:00' ? orAddDays(day, -1) : day, start) : null;
}
// A window's end where it follows the clock of the market it is on, not a number of minutes (w.to): 'rth' the regular-hours
// open (ES 08:30 CT, CL 08:00, GC 07:20), 'close' the regular-hours close, 'london' London's 08:00. ends: orEnds.
const orWinEnd = (day, to, ends, rth) => (to === 'london' ? orLondon(day) : !rth ? null : to === 'rth' ? orCt(day, rth[0]) : ends.rth);
// 08:00 in London on day, as epoch ms: 02:00 CT, and 03:00 CT for the weeks in March and October when only one of the two
// has moved its clocks.
let orLondonFmt = null;
function orLondon(day) {
  const t = Date.parse(`${day}T08:00:00Z`);
  orLondonFmt ??= new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', hourCycle: 'h23' });
  return Number(orLondonFmt.format(t)) === 9 ? t - 3600e3 : t;
}
// The first index in [lo, hi) of minutes whose t is at or after ms.
function orFrom(minutes, ms, lo = 0, hi = minutes.length) {
  while (lo < hi) { const m = (lo + hi) >> 1; if (minutes[m].t < ms) lo = m + 1; else hi = m; }
  return lo;
}
// The levels of each trade date in minutes ({t, o, h, l, c}, in time order). o: { rth: ['08:30', '15:00'] | null,
// rthOnly (an RTH chart: its minutes are the regular hours only), windows: [{ start, min, to (orWinEnd) }], days (how many of the
// latest to give), asOf (the time now, or the replay clock), cut (minutes from it on left out: replay) }. The first
// trade date in minutes is left out (it can start part way through), and so is the second: it is only the prior session
// of the third (whose prior must be whole). Each:
// { day, i0, i1 (its minutes), start, end, glx, rthEnd, open, hi, lo (so far), rthAt, rthOpen, prior: { hi, lo, close },
//   wins: [{ start, end, lineEnd, hi, lo, done } | null by window], dh, dl (the high and low as of each of its minutes) }.
// The prior close is the last trade before the prior session's regular-hours close (15:00 CT on ES): the close
// NinjaTrader's Prior Day OHLC takes on an RTH template, a tick or two from CME's settlement (an average of the last 30
// seconds).
function orCompute(minutes, o) {
  const groups = [], n = o.cut != null ? orFrom(minutes, o.cut) : minutes.length;
  let g = null;
  for (let i = 0; i < n; i++) {
    const m = minutes[i], day = taTradeDay(m.t);
    if (!g || g.day !== day) { g = { day, i0: i, i1: i, hi: m.h, lo: m.l }; groups.push(g); continue; }
    g.i1 = i;
    if (m.h > g.hi) g.hi = m.h;
    if (m.l < g.lo) g.lo = m.l;
  }
  const out = [], lastT = n ? minutes[n - 1].t : -Infinity, asOf = o.asOf ?? Infinity;
  for (let k = Math.max(2, groups.length - Math.max(1, o.days || 1)); k < groups.length; k++) {
    const d = groups[k], p = groups[k - 1], ends = orEnds(d.day, o.rth, o.rthOnly), pEnds = orEnds(p.day, o.rth, o.rthOnly);
    const pi = orFrom(minutes, pEnds.rth, p.i0, p.i1 + 1) - 1;
    const prior = { hi: p.hi, lo: p.lo, close: minutes[pi >= p.i0 ? pi : p.i1].c };
    let rthAt = null, rthOpen = null;
    if (o.rth) {
      const i = orFrom(minutes, orCt(d.day, o.rth[0]), d.i0, d.i1 + 1);
      if (i <= d.i1 && minutes[i].t < ends.rth) { rthAt = minutes[i].t; rthOpen = minutes[i].o; }
    }
    const wins = (o.windows || []).map((w) => {
      const s = orWinStart(d.day, w.start, o.rth);
      if (s == null) return null;
      const e = w.to ? orWinEnd(d.day, w.to, ends, o.rth) : s + w.min * 60e3;
      if (e == null || e <= s) return null;   // (one that ends before it starts on this market)
      let hi = -Infinity, lo = Infinity;
      for (let i = orFrom(minutes, s, d.i0, d.i1 + 1); i <= d.i1 && minutes[i].t < e; i++) {
        if (minutes[i].h > hi) hi = minutes[i].h;
        if (minutes[i].l < lo) lo = minutes[i].l;
      }
      if (hi === -Infinity) return null;   // nothing traded in it (a closed day, a halt, an RTH chart's night)
      const inRth = o.rth && s >= orCt(d.day, o.rth[0]) && s < ends.rth;
      // its lines: to the regular-hours close from a window in regular hours (one that lasts to it: on to the Globex close)
      return { start: s, end: e, lineEnd: o.rthOnly || (inRth && w.to !== 'close') ? ends.rth : ends.glx, hi, lo, done: asOf >= e || lastT >= e };
    });
    const len = d.i1 - d.i0 + 1, dh = new Float64Array(len), dl = new Float64Array(len);
    let hi = -Infinity, lo = Infinity;
    for (let i = 0; i < len; i++) {
      const m = minutes[d.i0 + i];
      if (m.h > hi) hi = m.h;
      if (m.l < lo) lo = m.l;
      dh[i] = hi;
      dl[i] = lo;
    }
    out.push({ day: d.day, i0: d.i0, i1: d.i1, start: minutes[d.i0].t, end: ends.end, glx: ends.glx, rthEnd: ends.rth, open: minutes[d.i0].o,
      hi: d.hi, lo: d.lo, rthAt, rthOpen, prior, wins, dh, dl });
  }
  return out;
}
// A day's high and low from its first minute to the last one opening before T, or null before its first.
function orDevAt(minutes, d, T) {
  const i = orFrom(minutes, T, d.i0, d.i1 + 1) - 1;
  return i < d.i0 ? null : [d.dh[i - d.i0], d.dl[i - d.i0]];
}
// The prior week's and month's high and low for trade date day, from the chart's 1D bars ({t, h, l}: the same hours):
// weeks Monday to Friday and months by trade date, as the W and M charts group them. null where the bars hold none.
const orWeekOf = (day) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7); return d.toISOString().slice(0, 10); };
function orPeriods(daily, day) {
  const wk = orWeekOf(day), mo = day.slice(0, 7), w = { key: '', hi: -Infinity, lo: Infinity }, m = { key: '', hi: -Infinity, lo: Infinity };
  for (const b of daily || []) {
    const td = taTradeDay(b.t), bw = orWeekOf(td), bm = td.slice(0, 7);
    for (const [p, k, cur] of [[w, bw, wk], [m, bm, mo]]) {
      if (k >= cur || k < p.key) continue;
      if (k > p.key) { p.key = k; p.hi = -Infinity; p.lo = Infinity; }
      if (b.h > p.hi) p.hi = b.h;
      if (b.l < p.lo) p.lo = b.l;
    }
  }
  const one = (p) => (p.key ? { key: p.key, hi: p.hi, lo: p.lo } : null);
  return { week: one(w), month: one(m) };
}
// Where a time falls on the chart's bars, as a logical index: inside the bar that holds it, part way through it (a
// time in a gap, a session break or a weekend: the end of the bar before); before the first bar, its left edge; after
// the last, time bars go on at their pace (the session's end ahead of now), other bars stop at the last one's edge.
function orLogical(bars, T, periodMs) {
  const n = bars.length;
  if (!n || !Number.isFinite(T)) return null;
  if (T <= bars[0].t) return -0.5;
  const i = barIndexTo(bars, T), b = bars[i], next = bars[i + 1];
  if (!next) return periodMs ? i - 0.5 + (T - b.t) / periodMs : i + 0.5;
  const span = periodMs ? Math.min(periodMs, next.t - b.t) : next.t - b.t;
  return i - 0.5 + Math.min(1, (T - b.t) / Math.max(1, span));
}
const orDash = (dash, w) => (dash === 'dashed' ? [4 * w, 3 * w] : dash === 'dotted' ? [w, 2 * w] : []);
// Lays labels out so none covers another: same price and place, one label ("OR 15 high, Prior high 6812.25"); else
// one that would overlap a label already placed beside it moves down below it. Each: { x, left (x its left end, else
// its right end), y, text, color }. taken: the other copies' ({ x0, x1, top, h }).
function orLabelLayout(ctx, labels, h, taken = []) {
  const merged = [];
  for (const l of labels.slice().sort((a, b) => a.y - b.y || a.x - b.x)) {
    const same = merged.find((m) => Math.abs(m.y - l.y) < 0.5 && Math.abs(m.x - l.x) < 2 && m.left === l.left && m.price === l.price);
    if (same) { same.names.push(l.name); continue; }
    merged.push({ ...l, names: [l.name] });
  }
  const placed = [];
  for (const l of merged) {
    l.text = `${l.names.join(', ')} ${l.priceText}`;
    l.w = ctx.measureText(l.text).width + 6;
    l.x0 = l.left ? Math.min(l.x, (l.right ?? Infinity) - l.w) : l.x - l.w;   // (one too long for the room: in from the edge)
    l.x1 = l.x0 + l.w;
    l.top = l.y - h - 1;
    for (let moved = true, k = 0; moved && k < 60; k++) {
      moved = false;
      for (const q of [...taken, ...placed]) {
        const qh = q.h ?? h;
        if (l.x0 >= q.x1 || q.x0 >= l.x1 || l.top >= q.top + qh || q.top >= l.top + h) continue;
        l.top = q.top + qh;
        moved = true;
      }
    }
    placed.push(l);
  }
  return placed;
}
// Draws the opening ranges and session levels: s.items, each a box (the window), a flat line between two times, or a
// step line (a session's high, low or mid as it developed) over a run of bars (part 'lines'); or their labels at their
// right ends and the boxes' names (part 'labels', in front of the bars: the candles drawn over them made them unreadable).
function drawOrLevels(ctx, size, chart, series, s, part = 'lines') {
  const draw = part === 'lines';
  const ts = chart.timeScale(), half = ts.options().barSpacing / 2, W = size.width;
  // (the library places whole logical indexes only: a part of a bar is that much of the bar spacing)
  const LX = (l) => { const i = Math.round(l), x = ts.logicalToCoordinate(i); return x == null ? null : x + (l - i) * half * 2; };
  const X = (T) => { const l = orLogical(s.bars, T, s.periodMs); return l == null ? null : LX(l); };
  const Y = (p) => series.priceToCoordinate(p);
  const labels = [], tags = [];
  // the latest day's lines that run on past the last bar: labelled in the room right of it (the right margin, which the
  // chart keeps for them: app.js amtLayout), not over the latest bars; scrolled back, at the chart's right edge
  const edgeX = (LX(s.bars.length - 1) ?? Infinity) + half + 4, edge = edgeX < W - 40;
  ctx.save();
  for (const it of s.items) {
    if (it.k === 'box') {
      const x0 = X(it.t0), x1 = it.live ? (LX(s.bars.length - 1) ?? 0) + half : X(it.t1), y0 = Y(it.hi), y1 = Y(it.lo);
      if (x0 == null || x1 == null || y0 == null || y1 == null || x1 < 0 || x0 > W) continue;
      if (draw) {
        ctx.fillStyle = it.fill;
        ctx.fillRect(x0, y0, Math.max(1, x1 - x0), Math.max(1, y1 - y0));
        if (it.edge) { ctx.strokeStyle = it.edge; ctx.lineWidth = 1; ctx.setLineDash([]); ctx.strokeRect(Math.round(x0) + 0.5, Math.round(y0) + 0.5, Math.max(1, Math.round(x1 - x0) - 1), Math.max(1, Math.round(y1 - y0) - 1)); }
      } else if (it.tag && s.labels && x1 - x0 >= 8 && y0 > s.font + 2) tags.push({ x: x0, y: y0, text: it.tag, color: it.color });
      continue;
    }
    ctx.strokeStyle = it.color;
    ctx.lineWidth = it.width;
    ctx.setLineDash(orDash(it.dash, it.width));
    const odd = it.width % 2 ? 0.5 : 0;
    let xEnd = null, yEnd = null;
    if (it.k === 'line') {
      const x0 = X(it.t0), x1 = it.right ? W : X(it.t1), y = Y(it.price);
      if (x0 == null || x1 == null || y == null || x1 < 0 || x0 > W || x1 <= x0) continue;
      const yy = Math.round(y) + odd;
      if (draw) { ctx.beginPath(); ctx.moveTo(Math.max(-2, x0), yy); ctx.lineTo(Math.min(W + 2, x1), yy); ctx.stroke(); }
      xEnd = Math.min(W, x1); yEnd = y;
    } else if (it.k === 'step') {   // each bar's value across the bar, joined bar to bar; the last one on to t1 or the edge
      const r = ts.getVisibleLogicalRange();
      if (!r) continue;
      const a = Math.max(it.j0, Math.floor(r.from) - 1), b = Math.min(it.j1, Math.ceil(r.to) + 1);
      ctx.beginPath();
      let pen = false, lastY = null;
      for (let j = a; j <= b; j++) {
        const v = it.vals[j - it.j0], y = v == null || Number.isNaN(v) ? null : Y(v);
        if (y == null) { pen = false; continue; }
        const x = LX(j), yy = Math.round(y) + odd;
        if (!pen) { ctx.moveTo(x - half, yy); pen = true; } else ctx.lineTo(x - half, yy);
        ctx.lineTo(x + half, yy);
        lastY = y;
      }
      if (b === it.j1 && lastY != null) {
        const xl = LX(it.j1) + half, x1 = it.right ? W : X(it.t1);
        if (x1 != null && x1 > xl) ctx.lineTo(Math.min(W + 2, x1), Math.round(lastY) + odd);
        xEnd = Math.min(W, Math.max(xl, x1 ?? xl)); yEnd = lastY;
      }
      if (draw) ctx.stroke();
    }
    if (!draw && it.label && s.labels && xEnd != null && xEnd > 20 && yEnd >= 0 && yEnd <= size.height) {   // (a line off the scale: none)
      const left = it.right && edge;
      labels.push({ x: left ? edgeX : xEnd - 2, left, right: W - 2, y: yEnd, name: it.label, price: it.lastPrice ?? it.price, priceText: s.fmt(it.lastPrice ?? it.price), color: it.textColor || it.color });
    }
  }
  ctx.setLineDash([]);
  ctx.font = `${s.font}px ${NUM_FONT}`;
  const h = s.font + 4, shown = [], under = (r) => (s.avoid || []).some((a) => r.x0 < a.x1 && a.x0 < r.x1 && r.top < a.y1 && a.y0 < r.top + h);
  ctx.textBaseline = 'middle';
  for (const l of labels.length ? orLabelLayout(ctx, labels, h, s.taken) : []) {
    if (under(l)) continue;   // under the legend or the data window
    shown.push(l);
    if (s.bg) { ctx.fillStyle = s.bg; ctx.fillRect(l.x0, l.top, l.w, h); }
    ctx.fillStyle = l.color;
    ctx.fillText(l.text, l.x0 + 3, l.top + h / 2 + 0.5);
  }
  // a window's name over its box's top left: one above the other where two start together (OR 15 and OR 30 at 08:30);
  // none where a label is
  for (const t of tags.sort((a, b) => a.y - b.y)) {
    const w = ctx.measureText(t.text).width + 4, r = { x0: t.x, x1: t.x + w, top: t.y - h - 1 };
    while ([...(s.taken || []), ...shown].some((q) => r.x0 < q.x1 && q.x0 < r.x1 && r.top < q.top + (q.h ?? h) && q.top < r.top + h)) r.top -= h;
    if (under(r) || r.top < 0) continue;
    shown.push(r);
    if (s.bg) { ctx.fillStyle = s.bg; ctx.fillRect(r.x0, r.top, w, h); }
    ctx.fillStyle = t.color;
    ctx.fillText(t.text, r.x0 + 2, r.top + h / 2 + 0.5);
  }
  ctx.restore();
  return shown.map((r) => ({ x0: r.x0, x1: r.x1, top: r.top, h }));
}
// One copy's lines and boxes (a layer of the chart: behind the bars, or in front), or (part 'labels') its labels and
// price-scale tags, always in front of the bars. shown: where its names are now (app.js orNames).
class OrLevelsPrimitive {
  constructor(getState, part = 'lines') {
    this.getState = getState;
    this.part = part;
    this.shown = [];
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const s = this.getState();
          this.shown = s && s.items.length ? drawOrLevels(scope.context, scope.mediaSize, this.p.chart, this.p.series, s, this.part) : [];
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  // Labels on the price scale (Price scale > Labels on the price scale): the latest day's lines, each in its color.
  priceAxisViews() {
    const s = this.p && this.part === 'labels' && this.getState();
    if (!s || !s.axis) return axisStack.views(this, []);
    const Y = (x) => this.p.series.priceToCoordinate(x);
    return axisStack.views(this, s.tags.map((t) => ({ coordinate: () => Y(t.price) ?? -100, text: () => s.fmt(t.price),
      textColor: () => vpTagText(t.color), backColor: () => t.color, visible: () => Y(t.price) != null })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}

// ---- ES levels on SPX (app.js: the study 'lvidx'): the future's daily levels converted to its cash index on a
// free-data chart of the index, each day with its own basis, fixed at 08:31 CT (the server's index_levels.py works the
// days out: GET /api/index_levels/{future}) -------------------------------------------------------------------------
const IX_PAIRS = { ES: { index: 'SPX', charts: ['SPX', '^GSPC'], yahoo: 'ES=F' }, NQ: { index: 'NDX', charts: ['NDX', '^NDX'], yahoo: 'NQ=F' } };
// The future whose levels a chart of its index takes ('ES' on SPX, 'NQ' on NDX), else null.
const ixPairOf = (sym) => Object.keys(IX_PAIRS).find((f) => IX_PAIRS[f].charts.includes(String(sym || '').toUpperCase())) || null;
// The Daily levels study's look to start with: P, R and S in the AMT Toolkit's level colors, P 2 px and the others 1;
// each line's label its name (text: the name before each line's number, R: R1, R2...) and price.
const IX_LOOK = { pivot: ['#eae857', 2, 'P'], res: ['#ff3333', 1, 'R'], sup: ['#00b300', 1, 'S'] };
const IX_LABELS = ['price', 'es', 'none'];   // name and index price; and the future's level beside it; no labels
// One chart's settings, as saved (what is missing or wrong: the default). pair: 'auto' (the chart's index: SPX takes
// ES's, NDX NQ's), 'ES' or 'NQ'; prov: the provisional lines before 08:31; axis: the latest day's prices on the price
// scale; pivot, res, sup: each kind's line (show, color, opacity, width, dash, text).
function ixClean(o) {
  const v = o && typeof o === 'object' ? o : {};
  const hex = (c, d) => (typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c) ? c.toLowerCase() : d);
  const int = (n, lo, hi, d) => (Number.isInteger(n) && n >= lo && n <= hi ? n : d);
  const line = (k) => {
    const x = v[k] && typeof v[k] === 'object' ? v[k] : {}, [color, width, text] = IX_LOOK[k];
    return { show: x.show !== false, color: hex(x.color, color), opacity: int(x.opacity, 0, 100, 100), width: int(x.width, 1, 4, width),
      dash: ['solid', 'dashed', 'dotted'].includes(x.dash) ? x.dash : 'solid', text: typeof x.text === 'string' ? x.text.trim().slice(0, 12) : text };
  };
  return { pair: ['auto', 'ES', 'NQ'].includes(v.pair) ? v.pair : 'auto', prov: v.prov !== false, labels: IX_LABELS.includes(v.labels) ? v.labels : 'price',
    axis: v.axis !== false, pivot: line('pivot'), res: line('res'), sup: line('sup') };
}
// The future a chart's copy takes: its pair, or by the chart (null: none for this chart).
const ixFutureOf = (set, sym) => (set.pair === 'auto' ? ixPairOf(sym) : set.pair);
const ixKind = (name) => (name === 'P' ? 'pivot' : name[0] === 'R' ? 'res' : 'sup');
// A line's name on the chart: its kind's text, then its number (R1: "R1", or "SPX R1" with text "SPX R").
const ixName = (name, set) => (name === 'P' ? set.pivot.text : `${set[ixKind(name)].text}${name.slice(1)}`);
// What it draws from the server's answer (ans.days, oldest first): each day with lines on the chart's bars, from its first
// bar to its close (j0, j1); the day still to open (no bars of it yet: before 08:30, the evening before) right of the
// last bar (ahead). A provisional day is dashed, and left out with provisional lines off. On a D, W or M chart (cal) the
// latest day only, from the last bar on. live: the clock is inside the latest day: its lines run on to the edge. Labels
// and price-scale tags on the latest day drawn.
function ixBuild(ans, bars, set, o = {}) {
  const x = { days: [], latest: null };
  if (!ans || !Array.isArray(ans.days) || !bars.length) return x;
  const last = bars[bars.length - 1];
  for (const d of ans.days) {
    const day = { ...d, j0: -1, j1: -1, ahead: false, shown: false, prov: d.basis?.kind === 'provisional' };
    x.days.push(day);
    if (!d.basis || !d.lines?.length || (day.prov && !set.prov)) continue;
    if (o.cal) { day.ahead = true; day.shown = true; continue; }
    const j0 = barIndexFrom(bars, d.open), j1 = barIndexTo(bars, d.close - 1);
    if (j0 >= 0 && j1 >= j0) { day.j0 = j0; day.j1 = j1; } else if (d.open > last.t) day.ahead = true; else continue;
    day.shown = true;
  }
  if (o.cal) for (const d of x.days.slice(0, -1)) if (d.shown && x.days.slice(x.days.indexOf(d) + 1).some((e) => e.shown)) d.shown = false;
  x.latest = [...x.days].reverse().find((d) => d.shown) || null;
  if (x.latest) x.latest.live = x.latest.ahead || (o.now ?? Infinity) < x.latest.close;
  return x;
}
// The words for a day's basis (or why it has none), as the legend says them: "basis 41.25 (08:31 CT, your ES feed and
// Yahoo)"; "provisional basis 38.50 (Wed 15:00 CT close, your ES feed and Yahoo) until 08:31".
function ixBasisText(d) {
  const b = d?.basis;
  if (!d) return '';
  if (!b) return d.why || 'no levels';
  const v = b.value.toFixed(2), from = `${b.es_name} and ${b.index_name}`;
  if (b.kind === 'provisional') {
    const day = new Date(`${b.from}T12:00:00Z`).toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
    return `provisional basis ${v} (${day} ${b.minute} CT close, ${from}) until 08:31`;
  }
  const first = b.minute !== '08:31' ? `, the first minute both had${b.coarse ? ' (5-minute bars)' : ''}` : '';
  return `basis ${v} (${b.minute} CT${first}, ${from}${b.note ? `; ${b.note}` : ''})`;
}
// The day of the answer at chart bar i (the latest day when i is past it or none holds it).
function ixDayAt(x, i) {
  return x.days.find((d) => d.shown && !d.ahead && d.j0 <= i && i <= d.j1) || null;
}
// Draws the lines (part 'lines') or their labels, the provisional caption and nothing else (part 'labels'). s: { x
// (ixBuild's), bars, set, fmt, font, bg, dim, avoid }.
function drawIxLevels(ctx, size, chart, series, s, part = 'lines') {
  const ts = chart.timeScale(), half = ts.options().barSpacing / 2, W = size.width, n = s.bars.length;
  const LX = (i) => ts.logicalToCoordinate(i), Y = (p) => series.priceToCoordinate(p), set = s.set;
  const lastX = LX(n - 1), edgeX = (lastX ?? Infinity) + half + 4, edge = edgeX < W - 40;
  const labels = [];
  ctx.save();
  for (const d of s.x.days) {
    if (!d.shown) continue;
    const latest = d === s.x.latest;
    let x0, x1;
    if (d.ahead) { if (lastX == null) continue; x0 = s.cal ? lastX - half : lastX + half; x1 = W; }
    else {
      const a = LX(d.j0), b = LX(d.j1);
      if (a == null || b == null) continue;
      x0 = a - half; x1 = latest && d.live ? W : b + half;
    }
    if (x1 < 0 || x0 > W || x1 <= x0) continue;
    let top = null;
    for (const [name, es, px] of d.lines) {
      const st = set[ixKind(name)], y = Y(px);
      if (!st.show || y == null) continue;
      if (part === 'lines') {
        ctx.strokeStyle = st.opacity >= 100 ? st.color : `${st.color}${Math.floor(st.opacity * 2.55).toString(16).padStart(2, '0')}`;
        ctx.lineWidth = st.width;
        ctx.setLineDash(orDash(d.prov ? 'dashed' : st.dash, st.width));
        const yy = Math.round(y) + (st.width % 2 ? 0.5 : 0);
        ctx.beginPath(); ctx.moveTo(Math.max(-2, x0), yy); ctx.lineTo(Math.min(W + 2, x1), yy); ctx.stroke();
      } else if (latest && set.labels !== 'none' && y >= 0 && y <= size.height) {
        const right = x1 >= W, left = right && edge;
        labels.push({ x: left ? edgeX : Math.min(W, x1) - 2, left, right: W - 2, y, name: ixName(name, set), price: px,
          priceText: set.labels === 'es' ? `${s.fmt(px)} (${s.future} ${s.fmt(es)})` : s.fmt(px), color: st.color });
      }
      if (latest && y >= 0 && (top == null || y < top)) top = y;
    }
    // a provisional day says so over its top line, whatever the labels
    if (part === 'labels' && latest && d.prov && top != null) {
      const right = x1 >= W, left = right && edge;
      labels.push({ x: left ? edgeX : Math.min(W, x1) - 2, left, right: W - 2, y: Math.max(s.font + 4, top - s.font - 6), name: 'provisional basis',
        price: -Infinity, priceText: `${d.basis.value.toFixed(2)} until 08:31`, color: s.dim });
    }
  }
  if (part === 'labels' && labels.length) {
    ctx.setLineDash([]);
    ctx.font = `${s.font}px ${NUM_FONT}`;
    ctx.textBaseline = 'middle';
    const h = s.font + 4, under = (r) => (s.avoid || []).some((a) => r.x0 < a.x1 && a.x0 < r.x1 && r.top < a.y1 && a.y0 < r.top + h);
    for (const l of orLabelLayout(ctx, labels, h)) {
      if (under(l)) continue;   // under the legend or the data window
      if (s.bg) { ctx.fillStyle = s.bg; ctx.fillRect(l.x0, l.top, l.w, h); }
      ctx.fillStyle = l.color;
      ctx.fillText(l.text, l.x0 + 3, l.top + h / 2 + 0.5);
    }
  }
  ctx.restore();
}
// Its lines (a layer of the chart), or (part 'labels') their labels and the latest day's price-scale tags, always in
// front of the bars.
class IxLevelsPrimitive {
  constructor(getState, part = 'lines') {
    this.getState = getState;
    this.part = part;
    this.p = null;
    this.views = [{
      zOrder: () => 'top',
      renderer: () => (this.p ? {
        draw: (target) => target.useMediaCoordinateSpace((scope) => {
          const s = this.getState();
          if (s && s.x.latest) drawIxLevels(scope.context, scope.mediaSize, this.p.chart, this.p.series, s, this.part);
        }),
      } : null),
    }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  priceAxisViews() {
    const s = this.p && this.part === 'labels' ? this.getState() : null, d = s ? s.x.latest : null;
    if (!s || !d || !s.set.axis) return axisStack.views(this, []);
    const Y = (x) => this.p.series.priceToCoordinate(x);
    const tags = d.lines.filter(([name]) => s.set[ixKind(name)].show).map(([name, , px]) => ({ px, color: s.set[ixKind(name)].color }));
    return axisStack.views(this, tags.map((t) => ({ coordinate: () => Y(t.px) ?? -100, text: () => s.fmt(t.px),
      textColor: () => vpTagText(t.color), backColor: () => t.color, visible: () => Y(t.px) != null })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}
