'use strict';
/* Save data (CSV): the chart's bars with the lines its studies draw, the symbol's drawings, the fired alerts and the
   alert list, as files (docs/CHARTS.md, Save data). The page writes every file, with csv.js, so there is one format.

   A line's column is what the chart draws: read back from the series (series.data()), never worked out again, so the
   only bars with lines are the chart's own. Older bars come from the server (/api/export/bars, chartsrv/export.py) with
   the lines off, or with them on the chart itself loads back, as Go to date does.

   core: the parts that need no page, tested in node (tests/test_export_web.py). The rest uses app.js's globals (S,
   chart, api(), toast()...), called only once it has loaded; names, descriptions and lines come from its own functions, so
   what is added to the chart is in the file with nothing to do here. */

const chartExport = (() => {
  const MAX_ROWS = 1_000_000;   // a file's: a spreadsheet's sheet holds 1,048,576
  const SLICE = 2000;           // rows made at a time, so the page answers between them
  const DAY = 86_400_000;
  const COLUMNS = ['Trade date', 'Time (CT)', 'Time (UTC)', 'Open', 'High', 'Low', 'Close', 'Volume', 'Delta'];
  const BYTES = 92, BYTES_LINE = 12;   // a row's length, about: its bar, and each line's value

  // ==== core: no page =================================================================================================
  // A point there only to carry a line across a stretch where it is not drawn (its own color fully clear)
  const clear = (c) => c === 'transparent' || /^#[0-9a-f]{6}00$/i.test(c || '') || /^rgba\(.*,\s*0(\.0+)?\s*\)$/i.test(c || '');
  // A moment on a clock read as UTC (app.js ctWall, or the time itself) as "YYYY-MM-DD HH:MM:SS", fine: with the ms
  const when = (ms, fine = false) => { const s = new Date(Math.floor(ms)).toISOString(); return `${s.slice(0, 10)} ${s.slice(11, fine ? 23 : 19)}`; };
  // A value as drawn, less the noise of its last digits (6924.6867999999995); none: null
  const num = (v) => (typeof v !== 'number' || !Number.isFinite(v) ? null : Number.isInteger(v) ? v : +v.toPrecision(12));
  // A price on the exchange's decimals. free: a free-data chart's, six figures of it at least (as freeFmt, app.js): a much-split
  // stock's old bars are at 0.0416 on a chart of 2 decimals
  const price = (v, dec, free = false) => (typeof v !== 'number' || !Number.isFinite(v) ? null
    : +v.toFixed(free && v ? Math.min(100, Math.max(dec, 5 - Math.floor(Math.log10(Math.abs(v))))) : dec));
  const shiftDay = (day, n) => new Date(Date.parse(`${day}T12:00:00Z`) + n * DAY).toISOString().slice(0, 10);
  // The bars whose middle is on the screen: [first, last], or null for none. r: the time scale's visible logical range
  function inView(r, n) {
    if (!r) return null;
    const i0 = Math.max(0, Math.ceil(r.from - 0.5)), i1 = Math.min(n - 1, Math.floor(r.to + 0.5));
    return i0 > i1 ? null : [i0, i1];
  }
  // The open of the first session that counts toward trade date `from`: its own, or that of a holiday's halt before it,
  // over a weekend or a closed holiday too. c: dayOpen(day) in ms, tradeDay(ms), holidays (by date)
  function rangeStart(from, c) {
    let at = c.dayOpen(from);
    for (let k = 1; k <= 10; k++) {
      const d = shiftDay(from, -k), open = c.dayOpen(d);
      if (c.tradeDay(open + 3600e3) === from) { at = open; continue; }
      if (new Date(`${d}T12:00:00Z`).getUTCDay() % 6 && !c.holidays?.[d]?.closed) break;   // a day of its own
    }
    return at;
  }
  // A bar's nine cells. o: date(ms), its trade date; ctWall; times (false: stamped by the app, not by a market: none); fine
  // (milliseconds); free (price); volume, delta (false: this chart has none). nd: none of its contracts has a side known (models.py)
  const barCells = (b, dec, o, day = o.date(b.t)) => [day, o.times ? when(o.ctWall(b.t), o.fine) : null, o.times ? when(b.t, o.fine) : null,
    ...[b.o, b.h, b.l, b.c].map((v) => price(v, dec, o.free)), o.volume ? b.v : null, !o.delta || (b.nd && !b.d) ? null : b.d];
  // A line's value at each of `times` (ascending, as its points are): null where it has no point, or a clear one
  function align(points, times, pick = (p) => p.value) {
    const out = new Array(times.length).fill(null);
    let j = 0;
    for (let i = 0; i < times.length; i++) {
      while (j < points.length && points[j].time < times[i]) j += 1;
      if (j < points.length && points[j].time === times[i] && !clear(points[j].color)) out[i] = num(pick(points[j]));
    }
    return out;
  }
  // Headers, each its own: the second of a name gets " (2)"
  function uniq(heads) {
    const seen = new Set();
    return heads.map((h) => {
      let name = h;
      for (let k = 2; seen.has(name); k++) name = `${h} (${k})`;
      seen.add(name);
      return name;
    });
  }
  // About how many bars are in `back` ms before the loaded ones (n of them, from first to last): at their own pace, or
  // by the clock (minutes a day of a 5-day week; 0: not a chart by the clock), whichever is fewer
  function estimate({ back, n, first, last, barMs = 0, dayMinutes = 0 }) {
    const pace = n > 1 ? back * (n - 1) / Math.max(1, last - first) : Infinity;
    const clock = barMs && dayMinutes ? back / barMs * (dayMinutes / 1440) * (5 / 7) : Infinity;
    const est = Math.min(pace, clock);
    return Number.isFinite(est) ? Math.max(0, Math.round(est)) : 0;
  }
  // A month's timeframe is written 1mo: Windows and macOS take ES_1m_ and ES_1M_ for one name
  const barsName = ({ symbol, spec, rth, from, to }) => Csv.fileName(`${symbol}_${spec.replace(/M$/, 'mo')}${rth ? '_RTH' : ''}_${from}_${to}`);

  // A stream's lines, whatever its chunks cut (a line, or a letter of several bytes); on(line) may be async
  async function readLines(reader, on) {
    const dec = new TextDecoder();
    let rest = '';
    for (;;) {
      const { done, value } = await reader.read();
      rest += done ? dec.decode() : dec.decode(value, { stream: true });
      const lines = rest.split('\n');
      rest = lines.pop();
      for (const ln of lines) if (ln) await on(ln);
      if (done) break;
    }
    if (rest) await on(rest);
  }
  const ENDED = 'Not saved: the connection to the server ended early. Try again.';
  const refuse = (message) => Object.assign(new Error(message), { said: true });   // (said: a message for the user)
  // The server's older bars (export.py): on({ bars }) or on({ at }) for each line, then its last one, { end: true, rows, cut,
  // more, approx }. Never without it: an answer that failed half way ends as if it were whole.
  async function readBars(reader, on) {
    let end = null;
    await readLines(reader, async (ln) => {
      let d;
      try { d = JSON.parse(ln); } catch { throw refuse(ENDED); }   // cut in the middle of a line
      if (d.error) throw refuse(d.error);
      if (d.end) end = d; else await on(d);
    });
    if (!end) throw refuse(ENDED);
    return end;
  }

  // ---- the drawings, the fired alerts, the alert list. o.ctWall: Chicago's clock (app.js)
  const DRAW_COLUMNS = ['Type', 'Text', 'Points', 'Price 1', 'Time 1 (CT)', 'Price 2', 'Time 2 (CT)', 'Price 3', 'Time 3 (CT)', 'Color', 'Extend left',
    'Extend right', 'Alert', 'Hidden', 'Locked', 'This tab only', 'Changed (CT)', 'Id'];
  const POINT_COLUMNS = ['Id', 'Type', 'Text', 'Point', 'Time (CT)', 'Time (UTC)', 'Price'];
  const EVENT_COLUMNS = ['Time (CT)', 'Time (UTC)', 'Symbol', 'Message', 'Price', 'Sent to', 'Note', 'Alert id'];
  const ALERT_COLUMNS = ['Id', 'Symbol', 'Type', 'Condition', 'State', 'Price', 'Price 2', 'Trigger', 'Message', 'Expires (CT)', 'Created (CT)',
    'Last fired (CT)', 'Settings'];
  const NO_PRICE = new Set(['vline', 'drange', 'frvp']);   // their price is only where the pointer was
  const yes = (v) => (v ? 'yes' : null);
  const ctTime = (ms, o) => (typeof ms === 'number' && ms > 0 ? when(o.ctWall(Math.floor(ms))) : null);
  // How often a line's alert fires, and on what: "crossing, every 5 min"
  const lineAlert = (a) => (!a?.on ? null : `${a.direction === 'cross' ? 'crossing' : a.direction}, ${!a.repeat ? 'once' : a.every_min ? `every ${a.every_min} min` : 'every time'}`);
  // Each point as [price, time]: a price only where it is a level someone set, no time where it says nothing (a horizontal
  // line's; the end of a range volume profile that follows the last bar)
  const drawnPoints = (d, o) => d.pts.map((p, i) => [NO_PRICE.has(d.type) ? null : price(p.p, o.dec, o.free),
    d.type === 'hline' || (d.type === 'frvp' && i === 1 && d.style.follow) ? null : p.t]);
  // One row a drawing (its first three points), or one a point. o: byPoint, dec, free (price), nameOf(d), names (its points', by type),
  // ctWall. more: some have more points than their row holds
  function drawingRows(list, o) {
    const rows = [];
    let more = false;
    for (const d of list) {
      const pts = drawnPoints(d, o), name = o.nameOf(d), text = d.style.text || null;
      if (o.byPoint) {
        pts.forEach(([p, t], i) => rows.push([d.id, name, text, o.names?.[d.type]?.[i] || i + 1, ctTime(t, o), typeof t === 'number' ? when(t) : null, p]));
        continue;
      }
      more ||= pts.length > 3;
      rows.push([name, text, pts.length, ...[0, 1, 2].flatMap((i) => (pts[i] ? [pts[i][0], ctTime(pts[i][1], o)] : [null, null])), d.style.color || null,
        yes(d.style.extendLeft), yes(d.style.extendRight), lineAlert(d.alert), yes(d.style.hidden), yes(d.style.locked), yes(d.style.tab), ctTime(d.updated, o), d.id]);
    }
    return { header: o.byPoint ? POINT_COLUMNS : DRAW_COLUMNS, rows, more: more && !o.byPoint };
  }
  // ibkr: a row is on Interactive Brokers data, which stays on your own devices (no Share…)
  const eventRows = (events, o) => ({ header: EVENT_COLUMNS, ibkr: events.some((e) => /interactive brokers|ibkr/i.test(e.note || '')),
    rows: events.map((e) => [ctTime(e.ts, o), typeof e.ts === 'number' ? when(e.ts) : null, e.symbol, e.message, num(e.price), e.delivered, e.note, e.alert_id]) });
  // o: describe, state, trigger (app.js): an alert one of them throws on has that cell empty, not a file that fails
  function alertRows(list, o) {
    const safe = (fn) => { try { return fn(); } catch { return null; } };
    return { header: ALERT_COLUMNS, ibkr: list.some((a) => a.params?.ibkr), rows: list.map((a) => {
      const p = a.params || {}, said = safe(() => o.describe(a)[0]), lead = `${a.symbol} `;
      return [a.id, a.symbol, a.kind, said?.startsWith(lead) ? said.slice(lead.length) : said, safe(() => o.state(a)[0]), num(p.price), num(p.price2),
        safe(() => o.trigger(a)), a.note, ctTime(p.expires, o), ctTime(a.created, o), ctTime(a.last_fired, o), JSON.stringify(p)];
    }) };
  }

  // ---- numbers and dates as the dialog says them
  const count = (n) => Number(n).toLocaleString('en-US');
  const plural = (n, one, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;
  const about = (n) => { if (n < 1000) return count(n); const k = 10 ** (Math.floor(Math.log10(n)) - 1); return count(Math.round(n / k) * k); };   // 2 figures
  const bytes = (n) => (n < 1e5 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${n < 9.95e6 ? (n / 1e6).toFixed(1) : Math.round(n / 1e6)} MB`);
  const dayFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' });
  const dayYear = (day) => `${dayFmt.format(new Date(`${day}T12:00:00Z`))}, ${day.slice(0, 4)}`;   // "Dec 8, 2026"
  const dayText = (day, year) => (day.slice(0, 4) === year ? dayFmt.format(new Date(`${day}T12:00:00Z`)) : dayYear(day));   // this year's: "Dec 8"

  const core = { COLUMNS, clear, when, num, price, shiftDay, inView, rangeStart, barCells, align, uniq, estimate, barsName, readLines, readBars, drawingRows,
    alertRows, eventRows, about, bytes, dayText };
  if (typeof document === 'undefined') return { core };

  // ==== the page ======================================================================================================
  const q = (s) => document.querySelector(s);
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null)); return e; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const turn = () => new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = r; c.port2.postMessage(0); });   // the page answers; not held back in a hidden tab, as timers are
  const today = () => when(ctWall(Date.now())).slice(0, 10);   // CT
  const stopped = () => Object.assign(new Error('stopped'), { name: 'AbortError' });
  const live = () => !S.ext && !!S.instruments[S.symbol];   // a future of this app: older bars are stored
  const nameHere = () => `${S.symbol} · ${specLabel(S.spec)}${rthHere() ? ' RTH' : ''}`;
  const rthHere = () => !!S.rth && (!S.ext || !!exch().rth);   // as the legend says it
  const dateOf = (t) => (calSpec() ? sessionDay(t) : taTradeDay(t));   // a bar's trade date, as the chart's axis has it
  const tidy = (s) => String(s).replace(/ · /g, ' ');   // "RSI 14 3 · 1h" as a header

  // ---- the range of dates --------------------------------------------------------------------------------------------
  // The open of the session dated `day`: a future's, and every D, W or M bar's, 17:00 CT the evening before; a free-data
  // chart's on its exchange's clock.
  function dayOpen(day) {
    const x = exch(), before = shiftDay(day, -1);
    if (!S.ext || calSpec()) return ctInputToMs(`${before}T17:00`);
    return (extClocks[x.tz] ??= inputClock(x.tz)).toMs(`${x.day >= '12:00' ? before : day}T${x.day}`);
  }
  const startOf = (from) => rangeStart(from, { dayOpen, tradeDay: taTradeDay, holidays: S.holidays });
  const endOf = (to) => dayOpen(shiftDay(to, 1));
  // What a bar of this chart is built from goes back to: { t: ms or null, trades: only trades make it }
  const storedFrom = () => {
    const trades = /[st]$/.test(S.spec);
    return { t: known ? (trades ? known.trades : known.minutes) : undefined, trades };
  };
  const ready = () => S.bars.length > 0 && S.loadedKey === viewKey();
  const isForming = () => { try { return !S.replay && htfChartEnd(S.bars.length - 1) > Date.now(); } catch { return false; } };
  // The chart's bars a choice takes, from index lo up to hi (not in it; the last one left out while it forms, when asked);
  // forming: it is among them; older: a range of dates needs bars from before the chart's first
  function chosen(ch) {
    const n = S.bars.length, past = (day) => { let a = 0, b = n; while (a < b) { const m = (a + b) >> 1; if (dateOf(S.bars[m].t) <= day) a = m + 1; else b = m; } return a; };
    let lo = 0, hi = n, older = false;
    if (ch.which === 'view') { const r = inView(chart.timeScale().getVisibleLogicalRange(), n); [lo, hi] = r ? [r[0], r[1] + 1] : [0, 0]; }
    else if (ch.which === 'dates') { lo = past(shiftDay(ch.from, -1)); hi = Math.max(lo, past(ch.to)); older = startOf(ch.from) < S.bars[0].t; }
    const forming = hi === n && hi > lo && isForming();
    if (forming && !ch.forming) hi -= 1;
    return { lo, hi, older, forming };
  }
  // About how many bars a range has before the chart's first, and before the chart could hold them all with their lines
  function olderBars(ch) {
    const n = S.bars.length, first = S.bars[0].t, last = S.bars[n - 1].t, cal = calSpec(), from = Math.max(startOf(ch.from), storedFrom().t ?? 0);
    const r = S.rth && inst().rth, hm = (x) => +x.slice(0, 2) * 60 + +x.slice(3, 5);
    const day = cal ? 1440 : r ? (hm(r[1]) - hm(r[0]) + 1440) % 1440 || 1440 : 1380;
    const clock = isTime() && !S.spec.endsWith('s') ? { barMs: specSeconds(S.spec) * 1000, dayMinutes: day } : {};
    // the pace of all the bars, or of the older half where that is more: a gap among the newest (this PC off for days) says
    // nothing about the ones before
    const mid = n >> 1, get = (to) => Math.max(...[[n, last], [mid + 1, S.bars[mid].t]].map(([m, end]) => estimate({ back: Math.max(0, to - from), n: m, first, last: end, ...clock })));
    return { rows: get(Math.min(endOf(ch.to), first)), all: get(first), from };
  }

  // ---- the lines -----------------------------------------------------------------------------------------------------
  // Every study that draws a line here, in the order of the file's columns: { id, name, cols: [{ head, series, pick }] }, or for
  // the three that are functions of a bar's index { id, name, at(i): [[label, value], ...] }. What its eye hides is left out.
  function lineGroups() {
    const out = [], add = (id, name, x) => out.push({ id, name: tidy(name), ...x });
    const each = (fn) => { try { fn(); } catch (e) { console.warn('save data: a study', e); } };   // one that throws is left out
    const vwap = (id, name, a, lines, drawn) => {
      const unit = a.mode === 'pct' ? '%' : ' SD';
      const cols = AV_PLOTS.filter(([plot, , band]) => drawn(plot, band)).map(([plot, , band]) => ({ series: lines[plot],
        head: band ? `${name} ${plot[0] === 'l' ? '-' : '+'}${a.bands[band - 1].m}${unit}` : name }));
      if (cols.length) add(id, name, { cols });
    };
    for (const k of vwShown()) each(() => { const a = vwOf(k); if (S.vwx[k]) vwap(`vw:${k}`, vwName(k), a, S.vwx[k].lines, (plot, band) => vwDrawn(k, a, plot, band)); });
    for (const a of avShown()) each(() => { if (!a.hidden && S.avx[a.id]) vwap(`av:${a.id}`, avName(a), a, S.avx[a.id].lines, (plot, band) => avDrawn(a, plot, band)); });
    if (live()) {
      for (const k of instKeys('hema')) each(() => { if (S.st[k] && S.hx[k]) add(k, hemaTitle(k), { cols: [{ head: hemaTitle(k), series: S.hx[k].line }] }); });
      each(() => { if (S.st.dsma && S.dsmaSet) add('dsma', stItem('dsma')?.name || 'Daily SMA', { cols: dsmaPeriods().map((n, i) => ({ head: `Daily SMA ${n}`, series: dsmaLines[i] })) }); });
    }
    for (const k of orShown()) each(() => add(k, orName(k, true), { at: orColumns(k) }));
    for (const k of vpKeys()) {
      each(() => {
        const st = S.st[k] && !(k in S.stHidden) ? vpBase(k) : null;   // as the data window's (vpDataCells)
        if (!st || st.error || !st.d) return;
        const name = `${{ aavp: 'AAVP', pvp: 'PVP', prof: 'SVP' }[st.kind] || k}${k === baseOf(k) ? '' : ` ${instNo(k)}`}`;
        add(k, name, { at: (i) => { const v = vpBarValues(k, st, i); return ['POC', 'VAH', 'VAL'].map((x, j) => [`${name} ${x}`, v ? v[j] : null]); } });
      });
    }
    if (S.ext && S.st.lvidx) {
      each(() => {
        const set = S.ix.set, title = ixTitle();
        if (S.ix.x.days.some((d) => d.shown)) add('lvidx', title, { at: (i) => (ixDayAt(S.ix.x, i)?.lines || []).filter(([n]) => set[ixKind(n)].show).map(([n, , v]) => [`${title} ${ixName(n, set)}`, v]) });
      });
    }
    const lib = (x) => x.at.lib ?? x.at.pane;
    for (const ind of S.inds.filter((x) => x?.at && !x.c.hidden).sort((a, b) => lib(a) - lib(b) || a.at.k - b.at.k)) {
      each(() => {
        const plots = indPlots(ind), title = indTitle(ind.c), def = IND_DEFS[ind.c.type];
        if (plots.length) add(`ind:${ind.c.id}`, title, { cols: plots.map((p) => ({ head: plots.length > 1 ? `${title} ${indPlotLabel(def, p.pl)}` : title, series: p.s,
          pick: p.pl.text ? () => 1 : p.pl.kind === 'candle' ? (x) => x.close : (x) => x.value })) });   // (words: 1 where they are said)
      });
    }
    for (const c of cmpLines) add(`cmp:${c.sym}`, `${c.sym} (compared)`, { cols: [{ head: `${c.sym} (compared)`, series: c.series }] });
    if (altSeries?._style === 'ha') add('ha', 'Heikin Ashi', { cols: ['open', 'high', 'low', 'close'].map((f) => ({ head: `HA ${f}`, series: altSeries, pick: (x) => x[f] })) });
    return out;
  }
  // An indicator's plots with a value a bar: the ones shown, less marks and legs between bars (no index)
  const indPlots = (ind) => ind.plots.filter((p) => p.show && p.pl.i != null);
  // An opening range copy's values at a bar, its session levels by their names in the dialog ("Session high"), whatever
  // text the chart writes them with (two of one text: as written); the second copy's with its name in front
  function orColumns(k) {
    const levels = orOf(k).levels, on = OR_LEVELS.filter(([lk]) => levels[lk].on), n = Number(OR_RE.exec(k)?.[1] || 1), names = new Map(), twice = new Set();
    const wins = orOf(k).wins.map((w) => `${orWinName(w)} `);   // (a level written as a window's line: "OR 15 high", "Asia high")
    for (const [lk, name, text] of on) { const t = levels[lk].text || text; if (names.has(t) || wins.some((w) => t.startsWith(w))) twice.add(t); names.set(t, name); }
    twice.forEach((t) => names.delete(t));
    return (i) => orValues(k, i).map(([label, v]) => [`${n > 1 ? `Opening range ${n}: ` : ''}${names.get(label) || label || 'Level'}`, v]);
  }
  // How many columns a study gives. One that is a function of the index: the labels met on some of its bars, close together
  // near the last one and farther apart before (an opening range has no line before it is complete, the night after it none)
  function groupCols(g) {
    if (g.cols) return g.cols.length;
    const n = S.bars.length, at = new Set(), seen = new Set();
    for (let back = 1; back <= n; back = Math.ceil(back * 1.3)) at.add(n - back);
    try { for (const i of at) for (const [label] of g.at(i)) seen.add(label); } catch { /* as far as it got */ }
    return seen.size;
  }
  // What is on the chart and draws no line: named, so nobody looks for it in the file
  const drawsLines = (k) => VP_KINDS.includes(baseOf(k)) || isVw(k) || isOr(k) || baseOf(k) === 'hema' || k === 'dsma' || k === 'lvidx';
  function notLines() {
    const out = [];
    for (const it of stCat()) {
      if (it.cs || it.anchor || it.ind || !stOn(it) || stBlocked(it) || drawsLines(it.key)) continue;
      if (it.key === 'fills' && !S.fills.length) continue;   // on, but none here
      out.push(it.name);
    }
    for (const ind of S.inds) if (ind && !ind.c.hidden && !indPlots(ind).length) out.push(tidy(indTitle(ind.c)));
    return out;
  }
  // The studies still fetching what they draw (their older data once the chart loaded back), less those unticked (off)
  function pending(off) {
    const out = [], busy = (x) => !!x && (x.busy || (!x.bars.length && !x.error));
    const ask = (id, name, fn) => { if (!off.has(id)) try { if (fn()) out.push(tidy(name())); } catch { /* counts as loaded */ } };
    if (live()) {
      for (const k of instKeys('hema')) if (S.st[k]) ask(k, () => hemaTitle(k), () => { const h = S.hx[k]; return h.busy || h.again || (!h.data && !h.error); });
      if (S.st.dsma) ask('dsma', () => 'Daily SMA', () => dsmaBusy || dsmaAgain || (!S.dsma && !dsmaError));
    }
    for (const ind of S.inds) {
      if (!ind || ind.c.hidden) continue;
      ask(`ind:${ind.c.id}`, () => indTitle(ind.c), () => busy(ind.htf?.x) || busy(ind.htf?.fine?.x) || (ind.c.type === 'cot' && !S.cot?.error && !S.cot?.rows?.length));
    }
    for (const k of orShown()) ask(k, () => orName(k, true), () => S.orm.busy || S.orm.dailyBusy || !S.orm.bars.length);
    for (const c of cmpLines) ask(`cmp:${c.sym}`, () => c.sym, () => c.older || !c.bars.length);
    for (const k of vpKeys()) if (S.st[k]) ask(k, () => stItem(k)?.name || k, () => { const st = vpBase(k); return vpNoDev(k) || (!!st && !st.error && !st.d); });
    ask('lvidx', () => ixTitle(), () => ixHere() && !S.ix.ans && !S.ix.err);
    return out;
  }

  // ---- making a file -------------------------------------------------------------------------------------------------
  // run: { signal, say(text, done, count) }: Stop, and the progress. Every maker gives { name, blob, rows, columns, what, notes,
  // ibkr } or throws (said: a message for the user; AbortError: stopped).
  const step = async (run) => { await turn(); if (run.signal.aborted) throw stopped(); };
  const csvPart = (rows) => new Blob([`${rows.map(Csv.line).join('\r\n')}\r\n`]);
  const csvFile = (header, parts) => new Blob(['\ufeff', Csv.text(header, []), ...parts], { type: 'text/csv;charset=utf-8' });
  function small(name, { header, rows, ibkr = false }, what, notes = []) {   // a file of rows already made
    if (!rows.length) throw refuse(`No ${what} to save.`);
    return { name: Csv.fileName(name), blob: csvFile(header, [csvPart(rows)]), rows: rows.length, columns: header.length, what, notes, ibkr };
  }
  const CHANGED = 'The chart loaded again while the file was being made. Press Save CSV again.';
  const reloaded = () => Object.assign(refuse(CHANGED), { reloaded: true });

  // With lines, a range from before the chart's first bar: the chart itself loads back to it, as Go to date does, so every
  // line has the value it draws there. Why it stopped short of it: 'full' (the most bars a chart holds), 'sending'
  // (NinjaTrader is on its way with more), 'end' (none older stored), 'error'; '' when it got there.
  async function loadBack(start, from, run) {
    const o = S.older, was = S.bars[0].t, reached = () => S.bars[0].t <= start;
    let got = null, since = 0;
    const mine = () => S.older === o && o.until === reached;
    olderUntil(reached, () => { got = ''; }, () => { got = S.bars.length >= OLDER_MAX ? 'full' : !o.more && !o.waiting ? 'end' : o.waiting ? 'sending' : 'error'; });
    while (got === null) {
      await wait(200);
      if (run.signal.aborted) { if (mine()) o.until = o.done = o.fail = null; throw stopped(); }
      if (got !== null) break;
      if (!mine()) throw reloaded();   // its bars came anew, or another go to date took its place
      since = o.fetching ? since || Date.now() : 0;
      if (since && Date.now() - since > 10_000) { o.until = o.done = o.fail = null; got = 'sending'; break; }
      run.say(o.fetching ? 'NinjaTrader is sending older bars…' : `Loading the chart back to ${dayYear(from)}`, (was - S.bars[0].t) / Math.max(1, was - start), S.bars.length);
    }
    return got;
  }
  // The chart as it was before it loaded back for a file (was: its older history, first bar and most bars then): every trade
  // draws the studies again over all it holds, so one left with 60,000 bars is a slow one. The bars in view stay (trimBars).
  function letGo(was) {
    const n = S.older === was.older ? S.bars.indexOf(was.first) : -1;
    if (n < 0 || (!n && !was.older.busy)) return;   // its bars came anew meanwhile; or none older did
    olderReset();   // (an answer still on its way is dropped)
    S.older.approxTo = was.older.approxTo;
    if (S.loadNote === OLDER_NOTE || S.loadNote === OLDER_NT) loadNote('');
    if (n) { S.barCap = S.bars.length - n; trimBars(); }
    S.barCap = was.cap;
  }
  // Until no study chosen is still loading, twice in a row; after 20 s it goes on, and says which ones were.
  async function waitLines(off, run) {
    let left = pending(off);
    for (let k = 0, quiet = 0; k < 100 && quiet < 2; k++) {
      if (k || left.length) run.say('Waiting for the lines…');
      await wait(200);
      if (run.signal.aborted) throw stopped();
      left = pending(off);
      quiet = left.length ? 0 : quiet + 1;
    }
    return left;
  }
  // Drawn at most every 150 ms while trades come (an opening range, a higher timeframe's copies): what waits for its turn, now
  function redrawNow() {
    if (S.orRun.frame) orRender();
    if (Object.values(S.htf).some((x) => x.frame)) indsUpdate();
  }
  // One moment of the chart: its bars, the ones chosen, each ticked line's points and the last bar's values of the studies
  // that are functions of an index. Trades after it change nothing in the file.
  function snapshot(ch) {
    if (ch.lines) redrawNow();
    const { lo, hi, older } = chosen(ch), bars = S.bars.slice(lo, hi), points = new Map(), ext = S.ext;
    const picked = ch.lines ? lineGroups().filter((g) => !ch.off.has(g.id)) : [], read = (s) => points.get(s) || points.set(s, s.data()).get(s);
    const lines = picked.map((g) => (g.at ? { ...g, last: hi > lo ? g.at(hi - 1) : [] } : { ...g, cols: g.cols.map((c) => ({ ...c, points: read(c.series) })) }));
    return { all: S.bars, first: S.bars[0], second: S.bars[1], tied: S.bars.findIndex((b) => b.t !== S.bars[0].t), n: S.bars.length, lo, bars, older, lines,
      times: bars.map(timeOf), days: bars.map((b) => dateOf(b.t)), approx: S.older?.approxTo >= bars[0]?.t, dec: inst().decimals, ibkr: chartIbkr(), name: { symbol: S.symbol, spec: S.spec, rth: rthHere() },
      o: { date: dateOf, ctWall, times: !(ext && calSpec()), fine: !isTime(), free: !!ext, volume: !(ext && (extSeries() || ext.source === 'formula')), delta: !ext } };
  }
  // The lines' columns over the chosen bars: [{ head, vals }]. A study that is a function of the index is read bar by bar in
  // slices, its columns the last bar's list, then any label met only on older bars.
  async function lineColumns(snap, run) {
    const out = [];
    for (const g of snap.lines) {
      if (g.cols) { for (const c of g.cols) out.push({ head: tidy(c.head), vals: align(c.points, snap.times, c.pick) }); if (snap.times.length > SLICE) await step(run); continue; }
      const cols = [], byLabel = new Map(), m = snap.bars.length;   // label -> its columns (one twice in a bar's list: two)
      const put = (row, list) => {
        const nth = new Map();
        for (const [label, v] of list) {
          const k = nth.get(label) || 0, mine = byLabel.get(label) || byLabel.set(label, []).get(label);
          nth.set(label, k + 1);
          if (!mine[k]) cols.push(mine[k] = { head: tidy(label), vals: new Array(m).fill(null) });
          mine[k].vals[row] = num(v);
        }
      };
      if (m) put(m - 1, g.last);
      for (let row = 0; row < m - 1; row++) {
        if (row % SLICE === 0) { await step(run); if (S.bars !== snap.all || S.bars[0] !== snap.first) throw reloaded(); }
        put(row, g.at(snap.lo + row));
      }
      out.push(...(cols.length ? cols : [{ head: g.name, vals: [] }]));   // (nothing drawn on any of them: named as left out)
    }
    return out;
  }
  async function barsFile(ch, run) {
    try { return await barsOnce(ch, run); } catch (e) {
      if (!e.reloaded || viewKey() !== ch.key) throw e;
      return barsOnce(ch, run);   // the chart's bars came again: once more from the start
    }
  }
  async function barsOnce(ch, run) {
    if (viewKey() !== ch.key || !ready()) throw refuse(CHANGED);
    const notes = [], stored = live(), back = ch.which === 'dates' && startOf(ch.from) < S.bars[0].t && stored && !S.replay;
    const withLines = ch.lines && (lineGroups().some((g) => !ch.off.has(g.id)) || pending(ch.off).length > 0);
    const was = withLines && back ? { older: S.older, first: S.bars[0], cap: S.barCap } : null;
    let short = '', snap = null, columns = null;   // short: why the chart loaded back to less than From
    try {
      if (was) short = await loadBack(startOf(ch.from), ch.from, run);
      if (was || (withLines && pending(ch.off).length)) {
        const left = await waitLines(ch.off, run);
        if (left.length) notes.push(`Still loading, so parts may be empty: ${left.join(', ')}.`);
        if (viewKey() !== ch.key || !ready()) throw refuse(CHANGED);
      }
      snap = snapshot(ch);
      columns = await lineColumns(snap, run);
    } finally { if (was) letGo(was); }
    const { bars, days, dec, o } = snap, m = bars.length;
    const drawn = columns.filter((c) => c.vals.some((v) => v != null)), empty = columns.filter((c) => !drawn.includes(c));
    const heads = uniq([...COLUMNS, ...drawn.map((c) => c.head)]), parts = [];
    let from = 0, rows = m, first = days[0] || '', last = days.at(-1) || '', at = bars[0]?.t, end = null;   // at: the first row's open
    if (snap.older && !withLines && stored) {   // the older ones from the server, on to the chart's own
      // the chart's first bar can be only part of one (minutes before it stored since it loaded): asked for again with them
      const redo = isTime() && snap.n > 1 && endOf(ch.to) > snap.first.t, before = Math.min(endOf(ch.to), redo ? snap.second.t : snap.first.t);
      const got = await olderParts(ch, { before, have: isTime() || before < snap.first.t ? 0 : snap.tied < 0 ? snap.n : snap.tied, limit: MAX_ROWS - m, first: redo ? snap.first.t : null,
        cells: (b, day) => barCells(b, dec, o, day) }, run);
      end = got.end;
      parts.push(...got.parts);
      if (got.again && m && snap.lo === 0) from = 1;   // its bar came with them
      rows = got.rows + m - from;
      if (got.rows) { ({ first, at } = got); if (m - from < 1) last = got.last; }
    }
    if (!rows) {
      throw refuse(short === 'full' ? `No bars on those dates with lines: the chart holds ${count(OLDER_MAX)} bars, back to ${dayYear(dateOf(snap.first.t))}. Untick the lines.` : 'No bars on those dates.');
    }
    for (let a = from; a < m; a += SLICE) {
      if (a > from) { run.say(`Writing the file: ${count(a)} of ${plural(m, 'bar')}`, a / m); await step(run); }
      const slice = [];
      for (let i = a; i < Math.min(m, a + SLICE); i++) { const cells = barCells(bars[i], dec, o, days[i]); for (const c of drawn) cells.push(c.vals[i]); slice.push(cells); }
      parts.push(csvPart(slice));
    }
    if (ch.which === 'dates' && snap.older) notes.unshift(...whyShort(ch, { short, end, withLines, first, at, stored }));
    if (end?.approx || snap.approx) notes.push('Some of the older bars are built from 1-minute bars, as no trades are stored for those days: close to the real ones, not the same.');
    if (empty.length) notes.push(`Left out, as nothing is drawn on these bars: ${uniq(empty.map((c) => c.head)).join(', ')}.`);
    return { name: barsName({ ...snap.name, from: first, to: last }), blob: csvFile(heads, parts), rows, columns: heads.length, what: 'bars', notes, ibkr: snap.ibkr };
  }
  // The server's bars before the chart's (export.py), written as they come, the newest stretch first: each part goes in front
  // of the ones before. ask: before, have, limit; cells(bar, day); first: the chart's first bar's open, when its bar comes again
  async function olderParts(ch, ask, run) {
    const start = Math.max(0, startOf(ch.from)), out = { parts: [], rows: 0, first: '', last: '', at: 0, again: false, end: null };   // first, last: their dates; at: the first one's open
    if (start >= ask.before) return out;
    const stop = new AbortController(), drop = () => stop.abort();
    let timer = 0, quiet = false, seen = 0;
    const alive = () => { clearTimeout(timer); timer = setTimeout(() => { quiet = true; stop.abort(); }, 60_000); };   // 60 s with nothing: given up
    run.signal.addEventListener('abort', drop);
    const oldest = Math.max(start, storedFrom().t ?? start), say = (t) => run.say(`Reading the stored bars back to ${dayYear(ch.from)}`, (ask.before - t) / Math.max(1, ask.before - oldest), seen);
    try {
      say(ask.before);
      alive();
      const query = new URLSearchParams({ symbol: S.symbol, spec: S.spec, rth: S.rth, start, before: ask.before, have: ask.have, limit: ask.limit });
      const r = await fetch(`/api/export/bars?${query}`, { signal: stop.signal });
      if (r.status === 401) { authCheck(); throw refuse('Not saved: sign in, then press Save CSV again.'); }
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw refuse(r.status === 404 && (!d.detail || d.detail === 'Not Found') ? "This server can't send older bars: update it." : `Not saved: ${typeof d.detail === 'string' ? d.detail : r.statusText}`);
      }
      out.end = await readBars(r.body.getReader(), async (d) => {
        alive();
        if (run.signal.aborted) throw stopped();
        if (viewKey() !== ch.key) throw refuse(CHANGED);   // another chart: the dates are by its clock
        if (!d.bars) { say(d.at); return; }
        const rows = [];
        let at = 0;
        for (const [t, op, h, l, c, v, delta] of d.bars) {
          const day = dateOf(t);
          if (day < ch.from || day > ch.to) continue;
          at ||= t;
          rows.push(ask.cells({ t, o: op, h, l, c, v, d: delta }, day));
          if (t === ask.first) out.again = true;
        }
        if (rows.length) {
          out.last ||= rows.at(-1)[0];
          out.first = rows[0][0];
          out.at = at;
          out.rows += rows.length;
          out.parts.unshift(csvPart(rows));
        }
        seen += d.bars.length;
        say(d.bars[0][0]);
        await turn();
      });
      return out;
    } catch (e) {
      if (run.signal.aborted) throw stopped();
      if (e.said) throw e;
      throw refuse(quiet ? 'No answer from the server.' : ENDED);
    } finally {
      clearTimeout(timer);
      run.signal.removeEventListener('abort', drop);
      stop.abort();   // given up on the way: the server reads no more for it (read to its end: nothing)
    }
  }
  // Why a file of dates starts later than asked, in one sentence (or none: a weekend at its start is no reason)
  function whyShort(ch, x) {
    const at = dayYear(x.first), wall = when(ctWall(x.at)), unit = specLabel(S.spec), from = storedFrom();
    // cut at the most a chart or a file holds: said when that is inside the first day asked for too
    const cut = calSpec() ? at : `${dayYear(wall.slice(0, 10))} at ${wall.slice(11, 16)} CT`, part = x.first === ch.from ? ', part way into the first day' : '';
    if (x.short === 'full') return [`With lines a file holds the ${count(OLDER_MAX)} bars a chart does: it starts ${cut}${part}. Untick the lines for every bar from ${dayYear(ch.from)}.`];
    if (x.end?.cut) return [`The file has ${count(MAX_ROWS)} rows, the most one takes: it starts ${cut}${part || `, not ${dayYear(ch.from)}`}. Save ${part ? 'that day' : 'the earlier dates'} as another file.`];
    let day = ch.from;
    for (let k = 0; k < 10 && (!(new Date(`${day}T12:00:00Z`).getUTCDay() % 6) || S.holidays?.[day]?.closed); k++) day = shiftDay(day, 1);
    if (x.first <= (calSpec() ? shiftDay(day, Math.ceil(specSeconds(S.spec) / 86400) - 1) : day)) return [];   // (a week's bar is its Monday's)
    if (!x.stored) return [`${S.symbol}'s ${unit} bars here start ${at}: the source sends no more.`];
    if (x.withLines) {
      if (S.replay) return [`In replay the lines go back to the first bar loaded, ${at}. Untick the lines for the days before it.`];
      if (x.short === 'sending') return [`NinjaTrader is still sending older bars. The file starts ${at}; save it again later for more.`];
      if (x.short === 'error') return [`The older bars did not come from the server. The file starts ${at}; save it again in a minute for more.`];
      if (x.short !== 'end') return [];
    } else if (!x.end || x.end.more) return [];
    return [from.trades ? `The stored trades start ${at}: ${unit} bars go back no further.` : `The stored history starts ${at}.`];
  }

  const drawnHere = () => [...drawings.state.list.values()];   // the symbol's, as they were made
  function drawingsFile(ch) {
    const got = drawingRows(drawnHere(), { byPoint: ch.byPoint, dec: inst().decimals, free: !!S.ext, nameOf: drawings.nameOf, names: drawings.points, ctWall });
    return small(`${S.symbol}_drawings_${today()}`, got, ch.byPoint ? 'points' : 'drawings', got.more ? [MORE_POINTS] : []);
  }
  const MORE_POINTS = 'Some drawings have more points than fit a row: One per point has them all.';
  const alertList = () => [...S.alerts].sort((a, b) => b.enabled - a.enabled || b.id - a.id);   // as the Alerts tab has them
  const alertsFile = () => small(`alerts_${today()}`, alertRows(alertList(), { describe, state: alertState, trigger: trigText, ctWall }), 'alerts');
  function logQuery(ch) {
    const query = new URLSearchParams();
    if (ch.which === 'dates') { query.set('start', ctInputToMs(`${ch.from}T00:00`)); query.set('end', ctInputToMs(`${shiftDay(ch.to, 1)}T00:00`)); }   // days on Chicago's clock
    if (ch.only) query.set('symbol', S.symbol);
    return String(query);
  }
  const logDay = (ts) => when(ctWall(ts)).slice(0, 10), logName = (first, last) => `alert-log_${logDay(first)}_${logDay(last)}`;
  const noAlerts = (ch) => `No alerts fired${ch.only ? ` on ${S.symbol}` : ''}${ch.which === 'dates' ? ' on those dates' : ' yet'}.`;
  async function logFile(ch, run) {
    let ev;
    try { ev = (await api('GET', `/api/export/alert-events?${logQuery(ch)}`, undefined, { timeout: 60_000, signal: run.signal })).events; } catch (e) {
      if (run.signal.aborted) throw stopped();
      throw refuse(e.status === 404 ? "This server can't send the whole log: update it." : e.status ? `Not saved: ${e.message}` : 'Not saved: no answer from the server. Try again.');
    }
    if (!ev.length) throw refuse(noAlerts(ch));
    return small(logName(ev[0].ts, ev.at(-1).ts), eventRows(ev, { ctWall }), 'alerts');
  }
  // How many alerts a choice of the log takes, and when the first and last fired: { count, first, last }; null: on its way,
  // {}: no answer. Asked once each while the dialog is open.
  function logCount(ch) {
    const k = logQuery(ch);
    if (!logged.has(k)) {
      logged.set(k, null);
      const got = (d) => { logged.set(k, d); if (ui?.phase === 'choose') refresh(); };
      api('GET', `/api/export/alert-events?count=1&${k}`).then(got, () => got({}));
    }
    return logged.get(k);
  }

  // ---- the dialog ----------------------------------------------------------------------------------------------------
  const TABS = [['bars', 'Bars'], ['drawings', 'Drawings'], ['log', 'Alert log'], ['alerts', 'Alerts']];
  let dlg = null, ui = null, known = null, job = null, ticker = 0, later = 0;   // ui: the choices and what shows; job: a file being made
  const logged = new Map();   // the alert log's counts (logCount)
  const kept = (k, d) => local.get(k, d) === '1', keep = (k, on) => local.set(k, on ? '1' : '0');   // this device's own
  const tapped = () => matchMedia('(pointer: coarse)').matches;   // a phone or a tablet: its browser saves on a tap

  function build() {
    dlg = el('div', { id: 'csv-dlg', className: 'modal', hidden: true, role: 'dialog' });
    dlg.setAttribute('aria-modal', 'true');
    dlg.setAttribute('aria-labelledby', 'csv-title');
    const x = el('button', { type: 'button', className: 'ind-close', textContent: '✕', onclick: leave });
    x.setAttribute('aria-label', 'Close');
    const sheet = el('form', { className: 'sheet', noValidate: true, onsubmit: (e) => { e.preventDefault(); if (ui.phase === 'choose') save(); } },
      el('div', { className: 'sheet-hd' }, el('b', { id: 'csv-title', textContent: 'Save data (CSV)' }), x), el('div', { className: 'al-body' }), el('div', { className: 'sheet-ft' }));
    dlg.append(sheet);
    let down = false;
    dlg.addEventListener('pointerdown', (e) => { down = e.target === dlg; });
    dlg.addEventListener('click', (e) => { if (e.target === dlg && down && !job) close(); });
    document.addEventListener('keydown', keys, true);
    document.body.append(dlg);
  }
  // Esc closes (or stops), Tab stays inside, and no key reaches the chart behind the dialog (a 5 pressed on one of its
  // buttons would open the chart's symbol search); what a key does in the dialog itself, its browser does
  function keys(e) {
    if (!dlg || dlg.hidden) return;
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); leave(); return; }
    if (e.key === 'Tab') {
      const all = [...dlg.querySelectorAll('button, input')].filter((b) => !b.disabled && b.offsetParent), at = all.indexOf(document.activeElement);
      if (all.length && (at < 0 || (e.shiftKey ? at === 0 : at === all.length - 1))) { e.preventDefault(); all.at(e.shiftKey ? -1 : 0).focus(); }
    }
  }
  const leave = () => { if (job) job.abort(); else close(); };   // ✕, Cancel and Esc: stops the file being made, else closes
  function close() {
    if (!dlg || dlg.hidden) return;
    job?.abort();
    job = null;
    dlg.hidden = true;
    clearInterval(ticker);
    clearTimeout(later);
    if (dlg.contains(document.activeElement)) document.activeElement.blur();   // keys go to the chart again
    dlg.querySelector('.al-body').replaceChildren();
    ui = null;
  }
  function open(what = 'bars') {
    try {
      if (job) return;
      closeCtx();   // the menu it was opened from, or one open as its key was pressed
      if (!dlg) build();
      logged.clear();
      const tabs = TK_MULTI ? TABS.slice(2) : TABS, now = today();   // the page around a layout's charts has no chart
      ui = { phase: 'choose', tabs, what: tabs.some(([k]) => k === what) ? what : tabs[0][0], error: '', off: new Set(), unfold: false, file: null,
        bars: { which: 'all', from: '', to: '' }, log: { which: 'all', from: shiftDay(now, -29), to: now, only: false } };
      dlg.hidden = false;
      render();
      dlg.querySelector('.sheet-ft .primary')?.focus({ preventScroll: true });
      clearInterval(ticker);
      ticker = setInterval(() => { if (ui?.phase === 'choose' && !job) refresh(); }, 1000);   // the chart goes on under it
      const sym = S.symbol;
      known = null;
      api('GET', `/api/export/info?symbol=${encodeURIComponent(sym)}`).then((d) => { if (sym === S.symbol) { known = d; if (ui?.phase === 'choose') refresh(); } }).catch(() => {});
    } catch (e) {
      console.warn('save data', e);
      close();
      toast(`Save data (CSV): ${e.message}`);
    }
  }

  // on: how a phone has it: 'over' (the label over its values), 'inline', 'bare' (without it: what is there says it)
  const row = (label, on, ...kids) => {
    const val = el('div', { className: 'csv-val' }, ...kids);
    if (on === 'bare') { val.setAttribute('role', 'group'); val.setAttribute('aria-label', label); }
    return el('div', { className: `csv-row ${on}` }, el('span', { className: 'csv-lab', textContent: label }), val);
  };
  const changed = () => { ui.error = ''; refresh(); };   // another choice: what was said of the one before is gone
  const radio = (name, value, cur, text, on, ...more) => {
    const r = el('input', { type: 'radio', name, value, checked: cur === value, onchange: () => { on(value); changed(); } });
    return el('div', { className: 'csv-opt' }, el('label', {}, r, el('span', { textContent: text })), el('small', { className: 'csv-n' }), ...more);
  };
  const tick = (text, checked, on, ...more) => el('div', { className: 'csv-opt' }, el('label', {},
    el('input', { type: 'checkbox', checked, onchange: (e) => { on(e.target.checked); changed(); } }), el('span', { textContent: text })), el('small', { className: 'csv-n' }), ...more);
  // Two dates, both in. The other way round once both are left with From after To, not before: a later range is typed From
  // first, past the old To. Until then the counts, and the file, take them in order.
  const FIRST = '1800-01-01', LAST = '2099-12-31';   // a year half typed (0202) is no date yet: nothing is counted or saved for it
  const halfTyped = (o) => o?.which === 'dates' && [...dlg.querySelectorAll('.csv-dates input')].some((i) => i.value !== o[i.dataset.k]);
  const inOrder = (o) => (o.from > o.to ? { ...o, from: o.to, to: o.from } : o);
  function dates(o) {
    const box = (k, name) => {
      const i = el('input', { type: 'date', value: o[k], min: FIRST, max: LAST, required: true,
        oninput: () => { if (i.value >= FIRST && i.value <= LAST) o[k] = i.value; ui.error = ''; pick(); clearTimeout(later); later = setTimeout(refresh, 200); } });
      i.setAttribute('aria-label', name);
      i.dataset.k = k;
      return i;
    };
    const wrap = el('span', { className: 'csv-dates' }, box('from', 'From'), el('span', { textContent: 'to' }), box('to', 'To'));
    const sync = () => wrap.querySelectorAll('input').forEach((i) => { i.value = o[i.dataset.k]; });
    const pick = () => { if (o.which !== 'dates') { o.which = 'dates'; wrap.closest('.csv-opt').querySelector('input[type=radio]').checked = true; } };   // a date touched: Dates it is
    wrap.addEventListener('pointerdown', () => { pick(); changed(); });
    wrap.addEventListener('focusout', (e) => {
      if (document.activeElement === e.target) return;   // another window for a while
      if (!wrap.contains(e.relatedTarget)) Object.assign(o, inOrder(o));
      sync();   // (a date left half typed: the one it was)
      refresh();
    });
    wrap.sync = sync;
    return wrap;
  }

  function render() {   // the whole sheet, for the phase it is in
    const body = dlg.querySelector('.al-body'), ft = dlg.querySelector('.sheet-ft'), btn = (text, onclick, cls = '') => el('button', { type: 'button', textContent: text, className: cls, onclick });
    dlg.dataset.phase = ui.phase;
    body.setAttribute('aria-busy', String(ui.phase === 'work'));
    if (ui.phase === 'work') {
      const bar = el('div', { className: 'csv-bar', role: 'progressbar' }, el('i'));
      bar.setAttribute('aria-label', 'Progress');
      body.replaceChildren(el('p', { id: 'csv-say', role: 'status' }), el('div', { className: 'csv-prog' }, bar, el('small', { id: 'csv-count' })));
      ft.replaceChildren(el('span', { className: 'grow' }), btn('Stop', leave));
      ft.querySelector('button').focus({ preventScroll: true });
      return;
    }
    if (ui.phase === 'done') {   // the file is made: saved already, or waiting for the tap a phone's browser needs
      const f = ui.file, file = new File([f.blob], f.name, { type: 'text/csv' });
      let share = false;
      try { share = !f.ibkr && !!navigator.canShare?.({ files: [file] }); } catch { /* none */ }
      const put1 = btn('Save file', () => { put(f.name, f.blob); toast(savedText(f)); }, 'primary');
      const send = share && ui.tap ? btn('Share…', () => navigator.share({ files: [file] }).catch((e) => { if (e.name !== 'AbortError') toast(`Not shared: ${e.message}`); })) : null;
      body.replaceChildren(el('p', { className: 'csv-name', textContent: ui.tap ? f.name : `Saved ${f.name}` }), el('p', { className: 'dim', textContent: sizeText(f) }),
        ...f.notes.map((n) => el('p', { className: 'csv-note', textContent: n })), ...(ui.tap ? [el('div', { className: 'csv-take' }, put1, send)] : []),
        ...(send ? [el('p', { className: 'dim', textContent: 'Share… can put it in Files, Drive or a message.' })] : []));
      ft.replaceChildren(el('span', { className: 'grow' }), btn('Close', close, ui.tap ? '' : 'primary'));
      (ui.tap ? put1 : ft.querySelector('button')).focus({ preventScroll: true });
      return;
    }
    const seg = el('div', { className: 'seg', role: 'group' }, ...ui.tabs.map(([k, name]) => {
      const b = btn(name, () => { ui.what = k; ui.error = ''; render(); dlg.querySelector('.seg .on')?.focus({ preventScroll: true }); }, k === ui.what ? 'on' : '');
      b.setAttribute('aria-pressed', String(k === ui.what));
      return b;
    }));
    seg.setAttribute('aria-label', 'What to save');
    body.replaceChildren(row('What', 'over', seg), ...PANELS[ui.what](), el('p', { id: 'csv-err', role: 'alert', hidden: true }), el('p', { id: 'csv-file' }));
    ft.replaceChildren(el('span', { className: 'grow' }), btn('Cancel', leave), el('button', { type: 'submit', id: 'csv-go', className: 'primary', textContent: 'Save CSV' }));
    refresh();
  }

  // Each panel's rows; what they count is written by its refresh below
  const PANELS = {
    bars() {
      const o = ui.bars;
      if (!o.from && ready()) { o.from = dateOf(S.bars[0].t); o.to = dateOf(S.bars.at(-1).t); }
      const set = (v) => { o.which = v; }, when3 = dates(o), more = el('button', { type: 'button', className: 'link', id: 'csv-choose', onclick: () => { ui.unfold = !ui.unfold; refresh(); } });
      return [el('div', { className: 'csv-row inline' }, el('span', { className: 'csv-lab', textContent: 'Chart' }), el('div', { className: 'csv-val csv-chart' }, el('b', { id: 'csv-chart' }), el('small', { id: 'csv-long' }))),
        row('Which', 'bare', radio('csv-which', 'all', o.which, 'On the chart', set), radio('csv-which', 'view', o.which, 'In view', set), radio('csv-which', 'dates', o.which, 'Dates', set, when3), el('small', { id: 'csv-older', className: 'dim' })),
        Object.assign(row('Lines', 'bare', tick('The lines on the chart', kept('csvLines', '1'), (v) => keep('csvLines', v), more), el('div', { id: 'csv-groups', hidden: true })), { id: 'csv-lines' }),
        Object.assign(row('Last bar', 'bare', tick('The bar still forming', kept('csvForming', '1'), (v) => keep('csvForming', v))), { id: 'csv-last' }),
        el('p', { id: 'csv-cols', className: 'dim' }), el('p', { id: 'csv-ib', className: 'dim', hidden: true, textContent: 'Interactive Brokers data: the file is for your own use, on your own devices.' })];
    },
    drawings() {
      const by = kept('csvPoints', '0') ? 'point' : 'one', set = (v) => keep('csvPoints', v === 'point');
      return [row('Drawings', 'inline', el('span', { id: 'csv-drawn' })), row('Rows', 'bare', el('div', { className: 'csv-two' }, radio('csv-by', 'one', by, 'One per drawing', set), radio('csv-by', 'point', by, 'One per point', set))),
        el('p', { id: 'csv-more', className: 'dim', hidden: true, textContent: MORE_POINTS })];
    },
    log() {
      const o = ui.log, set = (v) => { o.which = v; };
      return [row('Which', 'bare', radio('csv-ev', 'all', o.which, 'All kept', set), radio('csv-ev', 'dates', o.which, 'Dates', set, dates(o)), el('small', { id: 'csv-older', className: 'dim' }), ...(TK_MULTI ? [] : [tick(`Only ${S.symbol}`, o.only, (v) => { o.only = v; })]))];
    },
    alerts() { return [row('Alerts', 'inline', el('span', { id: 'csv-alerts' }))]; },
  };
  const put1 = (id, text) => { const e = q(id); if (e && e.textContent !== text) e.textContent = text; };
  const show = (id, on) => { const e = q(id); if (e) e.hidden = !on; };
  // What the panel says now: counts, the name, about how big, whether it can be saved
  function refresh() {
    if (!ui || ui.phase !== 'choose' || dlg.hidden) return;
    let say = { file: 'Check the dates.', ok: false };
    try { if (halfTyped(ui[ui.what])) put1('#csv-older', ''); else say = REFRESH[ui.what](); } catch (e) {
      console.warn('save data', e);
      put1('#csv-older', '');
      if (ui[ui.what]?.which !== 'dates') say.file = 'This could not be read. Load the page again.';
    }
    put1('#csv-file', say.file);
    q('#csv-go').disabled = !say.ok || !!job;
    put1('#csv-err', ui.error);
    show('#csv-err', !!ui.error);
  }
  const year = () => today().slice(0, 4);
  const span = (a, b) => { const y = year(); return a === b ? dayText(a, y) : `${dayText(a, y)} to ${dayText(b, y)}`; };
  const REFRESH = {
    bars() {
      put1('#csv-chart', nameHere());
      put1('#csv-long', S.ext ? S.ext.name || '' : inst().name || '');
      show('#csv-ib', chartIbkr());
      const ok = ready(), opts = [...dlg.querySelectorAll('input[name=csv-which]')], said = opts.map((i) => i.closest('.csv-opt').querySelector('.csv-n'));
      opts.forEach((i) => { i.disabled = !ok; });
      if (!ok) {
        said.forEach((s) => { s.textContent = ''; });
        for (const id of ['#csv-lines', '#csv-last', '#csv-cols']) show(id, false);
        put1('#csv-older', '');
        const why = S.loadNote && !/^(loading|adding)/i.test(S.loadNote) ? S.loadNote : '';   // (loadNote, app.js: what it waits for, or why it has none)
        return { file: why ? `No bars on the chart: ${why}` : S.bars.length || S.loadNote ? 'The chart is loading.' : 'No bars on the chart.', ok: false };
      }
      const o = ui.bars;
      if (!o.from) { o.from = dateOf(S.bars[0].t); o.to = dateOf(S.bars.at(-1).t); dlg.querySelector('.csv-dates')?.sync(); }
      const n = S.bars.length, view = inView(chart.timeScale().getVisibleLogicalRange(), n), at = (i) => dateOf(S.bars[i].t), have = (x) => x.hi - x.lo;
      said[0].textContent = `${plural(n, 'bar')} · ${span(at(0), at(n - 1))}`;
      said[1].textContent = view ? `${plural(view[1] - view[0] + 1, 'bar')} · ${span(at(view[0]), at(view[1]))}` : 'No bars in view.';
      const ch = barsChoice(), sel = chosen(ch), groups = lineGroups(), on = groups.filter((g) => !ui.off.has(g.id)), cols = on.reduce((a, g) => a + groupCols(g), 0);
      // the lines: the first two by name, how many columns, and Choose
      show('#csv-lines', groups.length > 0);
      show('#csv-last', sel.forming);
      show('#csv-cols', true);
      const lines = ch.lines && on.length > 0, first = on.slice(0, on.length > 3 ? 2 : 3).map((g) => g.name), rest = on.length - first.length;
      q('#csv-lines .csv-n').textContent = !ch.lines ? '' : !on.length ? 'None ticked.' : `${rest ? `${first.join(', ')} and ${rest} more` : first.length > 1 ? `${first.slice(0, -1).join(', ')} and ${first.at(-1)}` : first[0]}: ${plural(cols, 'column')}`;
      const choose = q('#csv-choose');
      choose.hidden = !ch.lines;
      choose.textContent = `Choose ${ui.unfold ? '▴' : '▾'}`;
      choose.setAttribute('aria-expanded', String(ui.unfold));
      renderGroups(groups, ch.lines && ui.unfold);
      put1('#csv-cols', columnsText(lines));
      // a range of dates: how many, and where they come from
      let rows = have(sel), note = '', from = rows ? at(sel.lo) : '', to = rows ? at(sel.hi - 1) : '';
      if (ch.which === 'dates') ({ rows, note, from, to } = datesText(ch, sel, lines, from, to));
      put1('#csv-older', note);
      const size = rows * (BYTES + (lines ? BYTES_LINE * cols : 0));
      return { ok: rows > 0, file: rows ? `${barsName({ symbol: S.symbol, spec: S.spec, rth: rthHere(), from, to })} · about ${bytes(size)}`
        : ch.which === 'view' ? 'No bars in view.' : 'No bars on those dates.' };
    },
    drawings() {
      const list = drawnHere(), hidden = list.filter((d) => d.style.hidden).length, tab = S.tabs[S.tab]?.id, other = list.filter((d) => d.style.tab && d.style.tab !== tab).length;
      const some = [hidden ? `${hidden} hidden` : '', other ? `${other} on another tab only` : ''].filter(Boolean).join(', ');
      put1('#csv-drawn', `${list.length || 'None'} on ${S.symbol}${some ? ` (${some})` : ''}`);
      const by = kept('csvPoints', '0');
      show('#csv-more', !by && list.some((d) => d.pts.length > 3));
      return { ok: list.length > 0, file: list.length ? Csv.fileName(`${S.symbol}_drawings_${today()}`) : 'No drawings to save.' };
    },
    log() {
      const ch = inOrder(ui.log), all = logCount({ ...ch, which: 'all' }), n = ch.which === 'dates' ? logCount(ch) : all;
      dlg.querySelector('.csv-n').textContent = all?.count ? `${plural(all.count, 'alert')} since ${dayYear(logDay(all.first))}` : '';
      put1('#csv-older', ch.which === 'dates' && n?.count ? `${plural(n.count, 'alert')}.` : '');
      return { ok: n?.count !== 0, file: !n ? q('#csv-file').textContent : n.count == null ? 'alert-log.csv' : n.count ? Csv.fileName(logName(n.first, n.last)) : noAlerts(ch) };
    },
    alerts() {
      const n = S.alerts.length, act = S.alerts.filter((a) => a.enabled).length;
      put1('#csv-alerts', n ? `${count(n)} (${act} active), every symbol` : 'None');
      return { ok: n > 0, file: n ? Csv.fileName(`alerts_${today()}`) : 'No alerts to save.' };
    },
  };
  // Choose: a tick a study, and what is on the chart but draws no line
  function renderGroups(groups, on) {
    const box = q('#csv-groups'), not = on ? notLines() : [];
    box.hidden = !on;
    if (!on) { box.replaceChildren(); box.dataset.sig = ''; return; }
    const sig = JSON.stringify([groups.map((g) => [g.id, g.name, groupCols(g)]), not]);
    if (box.dataset.sig === sig) return;   // (the focus stays)
    box.dataset.sig = sig;
    const every = (text, on) => el('button', { type: 'button', textContent: text, onclick: () => {
      for (const g of groups) if (on) ui.off.delete(g.id); else ui.off.add(g.id);
      box.querySelectorAll('input').forEach((i) => { i.checked = on; });
      changed();
    } });
    box.replaceChildren(el('div', { className: 'csv-every' }, every('All', true), every('None', false)), ...groups.map((g) => {
      const t = tick(g.name, !ui.off.has(g.id), (v) => { if (v) ui.off.delete(g.id); else ui.off.add(g.id); });
      t.querySelector('.csv-n').textContent = plural(groupCols(g), 'column');
      return t;
    }), ...(not.length ? [el('p', { className: 'dim', textContent: `Not lines, so not in the file: ${not.join(', ')}.` })] : []));
  }
  function columnsText(lines) {
    const none = S.ext && (extSeries() || S.ext.source === 'formula'), clock = !(S.ext && calSpec());
    const gone = [...(clock ? [] : ['the times (these bars have a date only)']), ...(none ? ['volume'] : []), ...(S.ext ? ['delta'] : [])];
    return `Columns: trade date, time in CT and UTC (the bar's open), open, high, low, close, volume, delta${lines ? ', then the lines' : ''}.`
      + (gone.length ? ` Empty on this chart: ${gone.join(', ')}.` : '');
  }
  // A range of dates in words, about how many rows it gives, and its first and last date
  function datesText(ch, sel, lines, from, to) {
    const have = sel.hi - sel.lo, last = dateOf(S.bars.at(-1).t), first = dateOf(S.bars[0].t);
    const out = (rows, note, a = from, b = to) => ({ rows, note, from: a, to: b });
    if (!sel.older) return out(have, have ? `${plural(have, 'bar')}, all loaded.` : '');
    if (!live()) return out(have, `${S.symbol}'s ${specLabel(S.spec)} bars here start ${dayYear(first)}: the source sends no more.`);
    if (S.replay && lines) return out(have, `In replay the lines go back to the first bar loaded, ${dayYear(first)}. Untick the lines for the days before it.`);
    const est = olderBars(ch), stored = storedFrom(), rows = have + est.rows, end = ch.to < last ? ch.to : last;
    const start = stored.t && stored.t > startOf(ch.from) ? dateOf(stored.t) : ch.from;
    if (!have && stored.t && endOf(ch.to) <= stored.t) return out(0, `Nothing is stored on those dates: the ${stored.trades ? 'trades start' : 'history starts'} ${dayYear(dateOf(stored.t))}.`);
    if (stored.t === null || (stored.t && !est.all)) return out(have, `Nothing older than ${dayYear(first)} is stored.`);
    if (lines) {
      const room = OLDER_MAX - S.bars.length;
      if (est.all <= room) return out(rows, `About ${about(rows)} bars. The chart loads back to ${dayYear(start)} first, so each line has the value it draws.`, start, end);
      const t0 = S.bars[0].t, at = dateOf(t0 - (t0 - est.from) * room / est.all);
      return out(Math.min(rows, Math.max(0, OLDER_MAX - (S.bars.length - have))), `About ${about(rows)} bars. With lines a file holds ${count(OLDER_MAX)} at most, so it would start about ${dayYear(at)}. Untick the lines for all of them.`, at, end);
    }
    const since = stored.t ? ` (since ${dayYear(dateOf(stored.t))})` : '';
    return out(rows, `About ${about(rows)} bars, ${bytes(rows * BYTES)}: the older ones come from this app's stored history${since}.${rows > MAX_ROWS ? ` A file takes ${count(MAX_ROWS)}: the newest.` : ''}`, start, end);
  }

  // ---- Save CSV ------------------------------------------------------------------------------------------------------
  const barsChoice = () => ({ ...inOrder(ui.bars), key: viewKey(), lines: kept('csvLines', '1'), off: new Set(ui.off), forming: kept('csvForming', '1') });
  const sizeText = (f) => `${count(f.rows)} ${f.rows === 1 ? f.what.slice(0, -1) : f.what} · ${plural(f.columns, 'column')} · ${bytes(f.blob.size)}`;
  const savedText = (f) => `Saved ${f.name}: ${sizeText(f).replaceAll(' · ', ', ')}`;
  function put(name, blob) {   // a file already made (Csv.save takes rows)
    const a = el('a', { href: URL.createObjectURL(blob), download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60_000);
  }
  const MAKE = { bars: (run) => barsFile(barsChoice(), run), drawings: async () => drawingsFile({ byPoint: kept('csvPoints', '0') }), log: (run) => logFile({ ...inOrder(ui.log) }, run), alerts: async () => alertsFile() };
  async function save() {
    if (job || !ui || q('#csv-go')?.disabled) return;
    const stop = job = new AbortController(), mine = ui, t0 = Date.now(), o = ui.what === 'log' ? ui.log : ui.bars;
    if (o.from > o.to) { [o.from, o.to] = [o.to, o.from]; dlg.querySelector('.csv-dates')?.sync(); }
    let last = null, slow = 0;
    const draw = () => {   // after 300 ms: a file from the loaded bars is there before that
      if (job !== stop || ui !== mine || !last) return;
      if (ui.phase !== 'work') { ui.phase = 'work'; render(); }
      const [text, done, n] = last, bar = q('.csv-bar'), pct = done == null ? null : Math.round(Math.min(1, Math.max(0, done)) * 100);
      put1('#csv-say', text);
      put1('#csv-count', n ? plural(n, 'bar') : '');
      bar.classList.toggle('any', pct == null);
      bar.firstChild.style.width = pct == null ? '' : `${pct}%`;
      if (pct == null) bar.removeAttribute('aria-valuenow'); else bar.setAttribute('aria-valuenow', pct);
    };
    const run = { signal: stop.signal, say: (...a) => { last = a; if (Date.now() - t0 > 300) draw(); } };
    ui.error = '';
    refresh();
    run.say(ui.what === 'log' ? 'Reading the alert log…' : 'Reading the chart…');
    slow = setTimeout(draw, 320);
    let file = null, error = null;
    try {
      file = await MAKE[ui.what](run);
      if (stop.signal.aborted) throw stopped();   // (as it was done)
    } catch (e) { error = e; }
    clearTimeout(slow);
    if (job === stop) job = null;
    if (ui !== mine) return;   // closed meanwhile
    if (error) {   // nothing is saved: the choices are back, with why
      if (error.name !== 'AbortError' && !error.said) console.warn('save data', error);
      ui.error = error.name === 'AbortError' ? '' : error.said ? error.message
        : error instanceof RangeError || error.name === 'QuotaExceededError' || error.name === 'NotReadableError' ? 'Not saved: this device ran out of room for the file. Pick fewer days.' : `Not saved: ${error.message}`;
      ui.phase = 'choose';
      render();
      q('#csv-go')?.focus({ preventScroll: true });
      return;
    }
    ui.file = file;
    ui.tap = tapped() || navigator.userActivation?.isActive === false;   // (made too long after the click for the browser to save it by itself)
    if (!ui.tap) {
      put(file.name, file.blob);
      if (!file.notes.length) { close(); toast(savedText(file)); return; }
    }
    ui.phase = 'done';
    render();
  }

  // ---- ways in -------------------------------------------------------------------------------------------------------
  const menuItem = () => ({ label: 'Save data (CSV)…', fn: () => open('bars'), key: 'Alt+Shift+S' });   // the camera's menu and the chart's
  const treeButton = () => el('button', { type: 'button', className: 'dt-all', textContent: 'CSV', title: 'Save these drawings as a CSV file', onclick: () => open('drawings') });
  document.addEventListener('keydown', (e) => {   // by the key's place, as the chart's other Alt keys
    if (!e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey || e.code !== 'KeyS' || TK_MULTI) return;
    if (e.target.closest?.('input, textarea, select, [contenteditable]') || q('.modal:not([hidden]), #ind-dlg:not([hidden])')) return;
    e.preventDefault();
    e.stopPropagation();
    open('bars');
  });
  q('#al-clear')?.after(el('button', { type: 'button', id: 'al-csv', textContent: 'CSV…', title: 'Save the fired alerts, or this list, as a CSV file', onclick: () => open('log') }));
  [...document.querySelectorAll('#keys-dlg .k')].find((r) => r.querySelector('kbd')?.textContent === 'Alt+S')
    ?.after(el('div', { className: 'k' }, el('kbd', { textContent: 'Alt+Shift+S' }), el('span', { textContent: 'save data (CSV)' })));

  return { open, menuItem, treeButton, core };
})();
if (typeof module !== 'undefined') module.exports = chartExport.core;
