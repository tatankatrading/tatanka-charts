/* What the standard indicators draw that a line of the chart library can't (web/app.js makeInd): the marks at swing highs
   and lows (the Swings indicator) and at ZigZag's turns, with ZigZag's legs. A turn is drawn only once it is final (its
   runner keeps it, ta.js turns): the bars it needed after it have closed, and it never moves again. ZigZag's last leg, not
   final yet, goes to the extreme so far in its own style (dashed). And the names of level lines (pivots, ADR, swings): where
   they go and the room right of the last bar they need. Loaded before app.js, whose globals it uses when it draws (S,
   chart, timeOf). app.js calls it only through INDMORE (at the end of this file) and its own indMore, so that the chart
   goes on without this file. */
'use strict';

const IND_MARK_PX = 6, IND_MARK_GAP = 5, IND_TEXT_H = 11;   // a mark's size and its distance from the bar; a line of its letters

// Why a copy draws nothing, said in place of its values v: a stock's or an index's bars have no buys and sells, its
// timeframe's reason (app.js htfWhy), or its own (ADR on bars of one price, ta.js why).
const IND_NO_TRADES = "Needs this app's own futures trades", indTrades = (type) => type === 'cvd' || type === 'delta';
const indWhy = (ind, v) => (S.ext && indTrades(ind.c.type) ? IND_NO_TRADES : '') || (ind.c.tf ? htfWhy(ind.c) : '') || (v && IND_DEFS[ind.c.type].why?.(v)) || '';
// SuperTrend's two sides (a line plot with dir): the price tag of the side drawn now only (tag: whether it has one at all).
function indDirTags(ind) {
  const v = ind.vals[ind.vals.length - 1];
  for (const p of ind.plots) {
    if (p.tag == null) continue;
    const on = p.tag && v?.[1] === p.pl.dir;
    if (p.tagOn !== on) { p.tagOn = on; p.s.applyOptions({ lastValueVisible: on }); }
  }
}
// The chart bar a turn is on: its own (n: its place, as Renko and range bars can open in the same ms); for a copy on a
// higher timeframe the bar inside that timeframe's bar that made the price (its first), so the mark is where price was,
// not where the hour opened (on a stock's chart with its pre- and post-market, a day's inside regular hours: app.js
// extHours). -1: not on the chart (before its first bar).
function indTurnBar(ind, turn, bars = S.bars) {
  if (!ind.htf) return turn.n < bars.length ? turn.n : -1;
  const from = (a, t) => { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m].t < t) lo = m + 1; else hi = m; } return lo; };
  const x = ind.htf.x, k = from(x.bars, turn.t), end = x.ends[k] ?? Infinity;   // when that timeframe's bar closed
  // it began as the one before it closed: the day after a holiday halt is stamped at its own evening's open and holds the
  // halted session before it too (a free-data chart's days: at their stamp)
  const start = S.ext ? turn.t : Math.min(turn.t, x.ends[k - 1] ?? turn.t), i0 = from(bars, start);
  const at = (i) => (turn.side === 1 ? bars[i].h : -bars[i].l), p = turn.side * turn.p;
  const hours = extHours(ind.htf.tf);
  // may: the first with the price that has trades from outside it too: the chart bar it opened inside of (5m on a 2m
  // chart, range bars), one with pre-market minutes in it, or the one that runs on past its close, which can go to that
  // price only later (where the mark was then would not be where a reload puts it)
  let far = -1, may = -1;
  for (let i = i0 > 0 && htfChartEnd(i0 - 1) > start ? i0 - 1 : i0; i < bars.length && bars[i].t < end; i++) {
    const hrs = hours ? hours(bars[i], htfChartEnd(i)) : 1;
    if (!hrs) continue;
    if (at(i) >= p) {
      if (i >= i0 && hrs === 1 && htfChartEnd(i) <= end) return i;
      if (may < 0) may = i;
    }
    if (far < 0 || at(i) > at(far)) far = i;
  }
  return may >= 0 ? may : i0 > 0 ? far : -1;   // no bar there has the price (Renko bricks have no wicks): the one that came nearest
}
// The turns of a copy with the chart bar each is on, the new ones added as they become final (runner: a new one after a
// full pass, which starts the list again). k: its place among the copy's turns, so a leg is drawn between two that
// follow each other only; prev: the turn before it, on the chart or not.
function indTurns(ind) {
  const run = ind.htf ? ind.htf.eng?.run : ind.run;
  if (!run?.turns) return [];
  if (ind.turnsOf !== run) { ind.turnsOf = run; ind.turns = []; ind.turnsAt = 0; }
  for (; ind.turnsAt < run.turns.length; ind.turnsAt++) {
    const t = run.turns[ind.turnsAt], i = indTurnBar(ind, t);
    if (i < 0) continue;
    let j = ind.turns.length;   // in the bars' order (one bar of a higher timeframe can be a swing high and a low, the low first)
    while (j > 0 && ind.turns[j - 1].i > i) j--;
    ind.turns.splice(j, 0, { ...t, i, k: ind.turnsAt, prev: run.turns[ind.turnsAt - 1] });
  }
  return ind.turns;
}
// What a turn's mark says: a high above the high before it HH, below LH, a low HL or LL, at the same price EQ; ZigZag's
// (legs) with the points from the turn before it.
function indTurnText(t, before, legs, fmt) {
  const kind = t.was == null ? '' : t.p === t.was ? 'EQ' : t.side === 1 ? (t.p > t.was ? 'HH' : 'LH') : (t.p > t.was ? 'HL' : 'LL');
  if (!legs || !before) return kind;
  const d = t.p - before.p;
  return `${kind}${kind ? ' ' : ''}${d > 0 ? '+' : '−'}${fmt(Math.abs(d))}`;
}
// Whether another copy's turns (by their bars) have one on this bar and side.
function indHasTurn(turns, t) {
  let lo = 0, hi = turns.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (turns[m].i < t.i) lo = m + 1; else hi = m; }
  for (; lo < turns.length && turns[lo].i === t.i; lo++) if (turns[lo].side === t.side) return true;
  return false;
}
// A ZigZag with no turn in view (a big size, zoomed in): its last one, said in the legend, as nothing of it may be drawn.
function indAwayNote(ind) {
  if (!ind.marks || !S.bars.length || !ind.plots.some((p) => p.pl.kind === 'leg' && p.show)) return '';
  const turns = indTurns(ind), r = chart.timeScale().getVisibleLogicalRange(), last = turns.at(-1);
  if (!r || turns.some((t) => t.i >= r.from && t.i <= r.to)) return '';
  // (a day's bar is stamped at the evening before)
  return last ? `no turn in view, the last ${fmtDay.format(last.t + (calSpec() ? 7 * 3600e3 : 0))}, ${indFormat(ind.c, last.p)}` : 'no turn yet';
}
let indAwaySaid = '';
function indAwayCheck() {   // the chart was scrolled or zoomed
  const now = S.inds.map(indAwayNote).join('|');
  if (now === indAwaySaid) return;
  indAwaySaid = now;
  if (!S.hovering && S.lastBar) legend(S.lastBar);
}
// before: the copies made before it that mark their turns on the same scale too. At a turn they share, their arrow is there
// already, and its letters go where theirs leave room.
function indTurnsState(ind) {
  const before = [];
  for (const x of S.inds.slice(0, S.inds.indexOf(ind))) {
    if (x?.marks && x.at.pane === ind.at.pane && x.at.scale === ind.at.scale && x.plots.some((p) => p.pl.kind === 'mark' && p.show)) before.push(indTurnsLook(x, before.slice()));
  }
  return indTurnsLook(ind, before);
}
function indTurnsLook(ind, before) {
  const of = (kind, f = () => true) => ind.plots.find((p) => p.pl.kind === kind && f(p.pl) && p.show), col = (p) => (p ? indAlpha(p.color, p.st.opacity) : null);
  const both = of('mark', (pl) => pl.side === 0), up = both || of('mark', (pl) => pl.side === 1), dn = both || of('mark', (pl) => pl.side === -1);
  const line = (p) => (p ? { color: col(p), width: p.st.width, dash: p.st.dash } : null), v = ind.vals[ind.vals.length - 1];
  const legs = line(of('leg', (pl) => !pl.now)), now = line(of('leg', (pl) => pl.now));
  const turns = indTurns(ind), final = (ind.htf ? ind.htf.eng?.run : ind.run)?.turns;
  const last = now && v?.[2] && turns.length && turns.at(-1).k === final.length - 1 ? { side: v[2], p: v[3], i: indTurnBar(ind, { side: v[2], p: v[3], t: v[4], n: v[5] }) } : null;
  return { turns, before, y: (x) => ind.plots[0].s.priceToCoordinate(x), up: col(up), dn: col(dn), legs, now, last, sizes: !!both?.pl.legs, fmt: (x) => indFormat(ind.c, x) };
}
// The turns in view and one either side of them (their legs): the places of the first and the last in turns.
function indTurnsIn(turns, r) {
  let a = 0, b = turns.length - 1;
  while (a < b && turns[a + 1].i < r.from) a++;
  while (b > 0 && turns[b - 1].i > r.to) b--;
  return [a, b];
}
// The letters at the turns in view, turn -> {x, y, text}: from the newest back, each where it covers none put before it
// (this copy's or one's before it), else left out. What covers what decides, not how wide the bars are: a phone opens at
// under 2 px a bar, with room for nearly all of them.
function indTurnTexts(ctx, st, X, r) {
  const put = new Map(), COL = 80;   // the letters' boxes so far, by the 80 px column their middle is in (none is wider)
  let out = new Map();
  for (const x of [...st.before, st]) {
    out = new Map();
    if (!x.turns.length) continue;
    const [a, b] = indTurnsIn(x.turns, r);
    for (let k = b; k >= a; k--) {
      const t = x.turns[k], cx = X(t.i), at = x.y(t.p);
      if (!(t.side === 1 ? x.up : x.dn) || cx == null || at == null) continue;
      const text = indTurnText(t, t.prev, x.sizes, x.fmt);
      if (!text) continue;
      const over = x.before.filter((o) => indHasTurn(o.turns, t)).length;   // (the Swings' mark at a ZigZag turn: the letters past its)
      const y = at - t.side * (IND_MARK_GAP + IND_MARK_PX + 2 + over * IND_TEXT_H), mid = y - t.side * IND_TEXT_H / 2, w = ctx.measureText(text).width, col = Math.floor(cx / COL);
      if ([col - 1, col, col + 1].some((c) => put.get(c)?.some((p) => Math.abs(p.cx - cx) < (p.w + w) / 2 + 2 && Math.abs(p.mid - mid) < IND_TEXT_H))) continue;
      if (!put.has(col)) put.set(col, []);
      put.get(col).push({ cx, mid, w });
      out.set(t, { x: cx, y, text });
    }
  }
  return out;
}
class IndTurnsPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{ zOrder: () => 'top', renderer: () => (this.p ? { draw: (t) => t.useMediaCoordinateSpace((sc) => indMore('drawTurns', null, this, sc.context)) } : null) }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
  draw(ctx) {
    const st = this.getState(), { turns } = st;
    if (!turns.length) return;
    const ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
    if (!r) return;
    const X = (i) => ts.logicalToCoordinate(i), Y = (v) => this.p.series.priceToCoordinate(v), n = turns.length;
    const [a, b] = indTurnsIn(turns, r);
    const path = (ln, pts) => {
      if (!ln || pts.length < 2) return;
      ctx.strokeStyle = ln.color; ctx.lineWidth = ln.width;
      ctx.setLineDash(ln.dash === 'dashed' ? [4 * ln.width, 3 * ln.width] : ln.dash === 'dotted' ? [ln.width, 2 * ln.width] : []);
      ctx.beginPath();
      pts.forEach(([x, y], k) => (k ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.stroke();
    };
    ctx.lineJoin = 'round';
    for (let k = a, j; k <= b; k = j) {   // (a turn that is on no bar of the chart breaks the line: no leg past it)
      for (j = k + 1; j <= b && turns[j].k === turns[j - 1].k + 1; j++);
      path(st.legs, turns.slice(k, j).map((t) => [X(t.i), Y(t.p)]));
    }
    if (st.last && st.last.i >= 0) path(st.now, [turns[n - 1], st.last].map((t) => [X(t.i), Y(t.p)]));
    ctx.setLineDash([]);
    ctx.font = '10px system-ui, sans-serif';
    ctx.textAlign = 'center';
    const texts = indTurnTexts(ctx, st, X, r), h = IND_MARK_PX;
    for (let k = a; k <= b; k++) {
      const t = turns[k], color = t.side === 1 ? st.up : st.dn, y = Y(t.p), x = X(t.i);
      if (!color || y == null || x == null) continue;
      const s = -t.side, y0 = y + s * IND_MARK_GAP;   // above a high, below a low
      ctx.fillStyle = color;
      if (!st.before.some((o) => indHasTurn(o.turns, t))) {   // (the Swings' mark at a ZigZag turn: one arrow)
        ctx.beginPath(); ctx.moveTo(x, y0); ctx.lineTo(x - h / 2 - 1, y0 + s * h); ctx.lineTo(x + h / 2 + 1, y0 + s * h); ctx.closePath(); ctx.fill();
      }
      const said = texts.get(t);
      if (!said) continue;
      ctx.textBaseline = t.side === 1 ? 'bottom' : 'top';
      ctx.fillText(said.text, said.x, said.y);
    }
  }
}
// The names of the level lines (pivots, ADR, swings), each at its line's right end, on a dark background in front of all.
// Where they go, every copy's, as two lines can end at nearly one price: just over its line, or where that would cover
// another name (an opening range's too: app.js orNames) just under it, a row or more further either way, or left of the
// one in the way. How much they say follows the room right of the last bar, so they stay off the newest bars: the name,
// its price and its note ("54% used"), without the note, or the name alone (the legend has the price). Each: {id: the
// copy's, x, y, w, text, color}.
const IND_NAME_ROWS = [0, ...Array.from({ length: 10 }, (_, k) => [k + 1, -k - 1]).flat()];
const indLabelText = (st, lv, v) => `${lv.label} ${st.fmt(v)}${lv.note || ''}`;
function indNameSpots(ctx, width) {
  const ts = chart.timeScale(), half = ts.options().barSpacing / 2, r = ts.getVisibleLogicalRange(), out = [], H = IND_TEXT_H + 1;
  const others = typeof orNames === 'function' ? orNames().map((b) => ({ x: b.x0, w: b.x1 - b.x0, y: b.top + b.h, h: b.h })) : [];
  for (const ind of S.inds) {
    if (!(ind?.extra instanceof IndLevelsPrimitive)) continue;
    const st = indLevelsState(ind), n = st.vals.length, v = st.vals[n - 1], end = ts.logicalToCoordinate(n - 1);
    if (!v || end == null || !r || Math.ceil(r.to) + 1 < n - 1) continue;   // (scrolled back: the last bar out of view)
    for (const lv of st.levels) {
      const at = v[lv.i] == null ? null : ind.plots[0].s.priceToCoordinate(v[lv.i]);
      if (at == null) continue;
      const texts = [indLabelText(st, lv, v[lv.i]), `${lv.label} ${st.fmt(v[lv.i])}`, lv.label], from = end + half + 5;
      const text = texts.find((t) => ctx.measureText(t).width <= width - from - 4) ?? lv.label, w = ctx.measureText(text).width, y = Math.round(at) - 1;
      const pane = ind.at.pane, over = (p, x, y1) => p.y > y1 - H && y1 > p.y - (p.h ?? H) && x < p.x + p.w + 5 && p.x < x + w + 5;
      const hit = (x, y1) => out.find((p) => p.pane === pane && over(p, x, y1)) || (pane === 0 && others.find((p) => over(p, x, y1)));
      let x = Math.min(from, width - w - 4);
      const yy = IND_NAME_ROWS.map((k) => y + k * H + (k > 0 ? 3 : 0)).find((y1) => !hit(x, y1)) ?? y;
      for (let k = 0, o; k < 12 && (o = hit(x, yy)); k++) x = o.x - w - 7;
      out.push({ id: st.id, pane, x, y: yy, w, text, color: lv.color });
    }
  }
  return out;
}
function indNamesDraw(ctx, size, id) {
  ctx.font = '10px system-ui, sans-serif';
  ctx.textBaseline = 'bottom';
  for (const s of indNameSpots(ctx, size.width)) {
    if (s.id !== id) continue;
    ctx.fillStyle = `${S.cs.bg}${S.cs.bg.length === 7 ? 'e6' : ''}`;
    ctx.fillRect(s.x - 2, s.y - IND_TEXT_H, s.w + 4, IND_TEXT_H + 1);
    ctx.fillStyle = s.color;
    ctx.fillText(s.text, s.x, s.y);
  }
}
// The room they need right of the last bar (S.indRoom, px: app.js amtLayout), from their characters, so it holds still while
// prices tick. Worked out as copies and bars are loaded or changed, not live; a chart that has the room stays where it is.
function indNamesRoom() {
  let chars = 0;
  for (const ind of S.inds) {
    if (!(ind?.extra instanceof IndLevelsPrimitive)) continue;
    const st = indLevelsState(ind), v = st.vals[st.vals.length - 1];
    for (const lv of v ? st.levels : []) if (v[lv.i] != null) chars = Math.max(chars, indLabelText(st, lv, v[lv.i]).length);
  }
  const room = chars ? Math.ceil(chars * 5.6) + 12 : 0;
  if (room === (S.indRoom || 0)) return;
  S.indRoom = room;
  const ts = chart.timeScale(), lr = ts.getVisibleLogicalRange(), has = lr && lr.to - (S.bars.length - 1) >= room / ts.options().barSpacing;
  if (amtLayout() && has) ts.setVisibleLogicalRange(lr);
}
// A size that goes with its unit (ZigZag's Reversal in, ta.js unit): what it starts at in each: 3 average ranges, 0.5
// percent, or about half a percent of the last price in points, to one digit (ES 30, CL 0.3, 6J 0.00003). 3 percent would
// find no turn on a 5-minute chart and 3 points a hundred.
function indUnitSize(def, by) {
  const at = def.unit.at[by], c = S.lastBar?.c, [, , , lo, hi] = def.params.find(([k]) => k === def.unit.of);
  return at ?? (c > 0 ? Math.min(hi, Math.max(lo, Number((c * 0.005).toPrecision(1)))) : 20);
}
// The unit picked in a dialog, from was to now (their names there): the size goes along while it is still the old unit's.
function indUnitMove(def, now, was, size) {
  const by = (label) => def.ma[def.unit.by][1].find(([, l]) => l === label)?.[0];
  return size === indUnitSize(def, by(was)) ? { [def.unit.of]: indUnitSize(def, by(now)) } : null;
}
// The indicators that follow NinjaTrader 8's own (their Studies rows say so): not the ones it has none of or that take the
// usual definition here (ta.js), nor those with other formulas beside its one (the pivots).
const IND_NT = new Set(['ema', 'sma', 'wma', 'hma', 'vwma', 'dema', 'tema', 'kama', 'boll', 'kelt', 'donch', 'rsi', 'macd', 'stoch', 'stochrsi', 'willr', 'cci', 'mom', 'roc', 'adx', 'atr', 'psar', 'obv', 'mfi',
  'volma', 'camarilla']);

// What app.js calls (indMore). On the last line, so it is there only when all of this file loaded.
const indDrawn = (ctx, draw) => { ctx.save(); try { draw(); } finally { ctx.restore(); } };   // (the canvas is left as it was, also by a drawing that fails)
globalThis.INDMORE = { why: indWhy, awayNote: indAwayNote, away: indAwayCheck, dirTags: indDirTags, Turns: IndTurnsPrimitive, turnsState: indTurnsState,
  drawTurns: (marks, ctx) => indDrawn(ctx, () => marks.draw(ctx)), names: (ctx, size, id) => indDrawn(ctx, () => indNamesDraw(ctx, size, id)),
  room: indNamesRoom, unitMove: indUnitMove, NT: IND_NT };
