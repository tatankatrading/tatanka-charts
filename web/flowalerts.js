/* Order flow alerts in the page (the server's flow_alerts.py, rules in flow.py): the Order flow conditions in the Create
   alert dialog (a big trade, a stacked imbalance, price back in a stacked zone, a bar's delta, cumulative delta, its
   divergence, the volume for the time of day) with their starting values and what they mean on this chart's bars; "Try it on
   recent trades"; their words and what each is doing now in the Alerts tab; and, on the chart, a tag at each one that fired
   and the zones a zone alert is watching.
   Loaded before app.js, which calls it through flowOn() and flowSafe(): at load it only defines; flowInit(), called by app.js
   once its dialog is there, makes its own rows, buttons and drawing, and sets FLOW.ready as its last act. Without this file,
   or with it broken, the page works as before and offers none of it. What it draws and hears is guarded the same way
   (flowGuard): an error thrown inside a chart primitive would stop the chart being drawn. */
'use strict';

const FLOW = {
  ready: false,
  // each type's name in the Condition list, the letter of its tag, what the pill calls its hits, and what one hit is
  types: {
    big: { name: 'Big trade', tag: 'B', pill: 'big trades', one: 'trade' },
    stack: { name: 'Stacked imbalance', tag: 'S', pill: 'stacked imbalances', one: 'bar' },
    zone: { name: 'Price back in a stacked zone', tag: 'Z', pill: 'returns to a zone', one: 'return' },
    delta: { name: 'Delta of a bar', tag: 'Δ', pill: 'delta', one: 'bar' },
    cvd: { name: 'Cumulative delta', tag: 'C', pill: 'cumulative delta', one: 'bar' },
    div: { name: 'Delta divergence', tag: 'D', pill: 'divergences', one: 'bar' },
    vol: { name: 'Volume for the time of day', tag: 'V', pill: 'volume', one: 'bar' },
  },
  specs: ['15s', '30s', '1m', '2m', '3m', '5m', '10m', '15m', '30m', '1h', '2h', '4h', '500t', '1000t', '2000t', '5000v', '8r', '16r'],
  near: ['big', 'stack', 'delta', 'div', 'vol'],   // the types that can be asked for near a price or a level
  // ---- the dialog ----
  typed: false,        // the size or the delta was typed: no starting value goes over it
  five: false,         // a big trade's Once every 5 min is the dialog's own start, the Trigger not touched
  names: null,         // an alert's own choice of level names (made by the API), kept through an edit
  copyNone: false,     // opened from a Cumulative delta copy that never restarts
  sizes: {},           // symbol -> { at, busy, d }: the largest trades of its last full session (/api/flow/sizes)
  asked: 0,            // the "Try it" last asked: only its answer is said
  // ---- on the chart ----
  hits: new Map(),     // flowKey -> an alert's hit on the chart's symbol
  sym: '', from: Infinity,   // the symbol they are of, and since when they were asked for
  list: null, last: null,    // S.events as last walked, and the event it had first
  status: {}, statusAt: 0, statusBusy: false,
  fails: 0, askAt: 0,  // how often asking for them failed in a row, and when they may be asked for again
  tried: null,         // { sym, type, n, hits }: the marks of a "Try it"
  shown: null,         // those to draw, oldest first (flowShown), the bar of each, and their tags as last placed (flowPlaced)
  bars: null,
  placed: null,
  marks: [],           // the tags as drawn, for the pointer
  zoneNames: [],       // the zones' names, over the grid their bands lie under
  prim: null, tip: null, pill: null,
  said: new Set(),     // the errors logged, one of a kind
};

// ---- small helpers ----------------------------------------------------------------------------------------------------------
function flowEl(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids.filter((k) => k != null));
  return e;
}
// Its own trouble stays its own: fn's errors are logged, one of a kind.
function flowGuard(what, fn) {
  return (...a) => {
    try { return fn(...a); } catch (e) {
      const k = `${what}: ${e?.message}`;
      if (!FLOW.said.has(k)) { FLOW.said.add(k); console.error('flowalerts.js', what, e); }
      return undefined;
    }
  };
}
function flowNum(n) { return Math.round(n).toLocaleString('en-US'); }
function flowCt(ms, o) { return new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', ...o }).format(ms); }
function flowHm(ms, day = false) { return flowCt(ms, { ...(day ? { weekday: 'short' } : {}), hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).replace(',', ''); }
function flowRth(sym) { return S.instruments[sym]?.rth || null; }
function flowReg(t, rth) {   // whether a bar opening at t is in regular hours
  const sec = Math.floor(ctWall(t) / 1000) % 86400, [a, b] = rth.map((v) => Number(v.slice(0, 2)) * 3600 + Number(v.slice(3, 5)) * 60);
  return sec >= a && sec < b;
}
// The bars they run on (flow_alerts._spec): 5 seconds to 4 hours, tick, volume, range and Renko bars; the volume for the
// time of day 1 minute to 4 hours.
function flowSpecOk(spec, type) {
  const m = /^([1-9]\d*)([smhtvrk])$/.exec(spec || '');
  if (!m) return false;
  const n = Number(m[1]), sec = n * ({ s: 1, m: 60, h: 3600 }[m[2]] || 0);
  if (type === 'vol') return m[2] !== 's' && sec >= 60 && sec <= 14400;
  return sec ? sec >= 5 && sec <= 14400 && (m[2] !== 's' || n <= 59) : n >= (m[2] === 't' || m[2] === 'v' ? 10 : 2) && n <= 1000000;
}

// ---- in words: the Alerts tab, the Trigger's hint ------------------------------------------------------------------------------
// The condition line, after the symbol: "big buys of 140+ within 4 ticks of a daily level", "delta 1,300 or more either way
// on 5m bar close".
function flowText(a) {
  const p = a.params, on = ` on ${p.spec}${p.rth ? ' RTH' : ''}`, close = p.on === 'close' ? ' bar close' : '', rules = ` (${p.stack} rows, ${p.ratio}%)`;
  let what;
  if (p.type === 'big') what = `big ${{ buy: 'buys', sell: 'sells' }[p.side] || 'trades'} of ${flowNum(p.min)}+`;
  else if (p.type === 'stack') what = `stacked ${{ buy: 'buys', sell: 'sells' }[p.side] || 'imbalance'}${rules}${on}`;
  else if (p.type === 'zone') what = `back in a stacked ${{ buy: 'buy ', sell: 'sell ' }[p.side] || ''}zone${rules}${on}`;
  else if (p.type === 'delta') {
    const n = p.unit === 'pct' ? `${p.n}%` : flowNum(p.n);
    what = `${{ up: `buying ${n} or more`, down: `selling ${n} or more` }[p.op] || `delta ${n} or more either way`}${on}${close}`;
  } else if (p.type === 'cvd') {
    const g = p.against;
    what = `cumulative delta ${OPS[p.direction] || p.direction} ${'value' in g ? flowNum(g.value) : `${g.avg.toUpperCase()}(${g.len})`}${on}${close}`;
  } else if (p.type === 'div') what = `divergence at a new session ${{ high: 'high', low: 'low' }[p.side] || 'high or low'}${on}`;
  else if (p.type === 'vol') what = `volume ${p.mult}x the usual or more${on}${close}`;
  else return 'order flow alert';
  if (p.near) {
    const to = 'price' in p.near ? fmtSym(a.symbol, p.near.price) : p.near.levels === 'all' ? 'a daily level' : p.near.levels.join(', ');
    what += p.near.ticks ? ` within ${ticksText(p.near.ticks)} of ${to}` : ` at ${to}`;
  }
  const rth = flowRth(a.symbol);
  return p.tell === 'rth' ? `${what}, ${rth ? `${rth[0]}–${rth[1]}` : 'regular hours'} only` : what;
}
// What it is doing now, a third small line under the alert (filled in from /api/flow/status while the tab shows).
function flowNow(a) {
  if (!a.enabled) return [];
  const sm = flowEl('small', { className: 'now' });
  flowNowSay(sm, FLOW.status[a.id]);
  return [sm];
}
function flowNowSay(sm, s) {
  const text = s?.text || '', cls = `now ${s?.state || ''}`.trim();
  if (sm.textContent !== text) sm.textContent = text;
  if (sm.className !== cls) sm.className = cls;
}
// Bars that can last under a minute (seconds, tick, volume, range, Renko): Every time is at most once a minute on them
// (flow_alerts.least).
function flowQuick(spec) { return /[stvrk]$/.test(spec); }
function flowTrigHint(type, repeat, wait, away) {
  if (!repeat) return 'Fires once, then stops.';
  if (type === 'big') return wait ? `Fires on a trade that size, at most ${wait}.` : 'Fires on every trade that size. More within 3 seconds come as one message that counts them.';
  const least = !wait && flowQuick($('#al-fspec').value) ? 'at most once a minute on bars this short' : '';
  if (type === 'zone') {
    if ($('#al-fextend').value === 'touch') return `Each zone fires once, on the first touch, and is over${wait ? `; at most ${wait} for each` : least && `; ${least}`}.`;
    return wait ? `Each zone fires when price comes back into it, then waits: at most ${wait}, and not before price has been ${away}. The other zones fire meanwhile.`
      : `Fires each time price comes back into a zone, again once it has been ${away}${least && `; ${least}`}.`;
  }
  const most = wait ? `at most ${wait}` : least;
  if (type === 'stack' || type === 'div') return most ? `Fires on a bar it happens on, ${most}.` : 'Fires on each bar it happens on.';
  return `Fires each bar the condition is met: on its close, or on the first trade that meets it (Intrabar)${most && `; ${most}`}.`;
}

// ---- starting values and what they come to (pure: test_flow_alerts_web.py) ---------------------------------------------------
// The size of a big trade alert to start at, from a session's largest trades [size, side, in regular hours], largest first: of
// the sizes that occurred, the one that a number of trades nearest to 10 reached; of two as near, the larger.
function flowBigStart(trades, hours = 'all') {
  const sizes = trades.filter((t) => hours !== 'tell' || t[2]).map((t) => t[0]);
  let best = null;
  for (let i = 0; i < sizes.length; i++) {
    if (sizes[i + 1] === sizes[i]) continue;
    const off = Math.abs(i + 1 - 10);
    if (!best || off < best.off) best = { off, size: sizes[i] };
    if (i + 1 >= 10) break;
  }
  return best ? best.size : null;
}
// How many of them were that size: { n, over: true when the list was cut above it, so there were more }.
function flowBigCount(trades, more, min, side = 'any', hours = 'all') {
  const want = { buy: 1, sell: -1 }[side];
  const n = trades.filter(([s, sd, reg]) => s >= min && (!want || sd === want) && (hours !== 'tell' || reg)).length;
  return { n, over: !!more && trades.length > 0 && min < trades.at(-1)[0] };
}
// The delta a bar's delta alert starts at: what 1 regular-hours bar in 10 of these reached (of any hour when under 30 are),
// rounded up to 2 digits; null: too few bars. The night's bars left out: they are most of an all-hours chart, and small.
function flowP90(bars, rth) {
  const own = bars.filter((b) => b.d), reg = rth ? own.filter((b) => flowReg(b.t, rth)) : [];
  const use = (reg.length >= 30 ? reg : own).slice(-500).map((b) => Math.abs(b.d)).sort((a, b) => a - b);
  if (use.length < 30) return null;
  const v = use[Math.ceil(0.9 * use.length) - 1], step = 10 ** Math.max(0, Math.floor(Math.log10(v)) - 1);
  return Math.ceil(v / step) * step;
}
// How often these bars reach the delta alert's number, in words: "About 8 a day in regular hours, 1 outside them, on this
// chart's bars."; '' with too few bars. p: { unit, n, op, min_vol, hours, near }; sec: a time bar's length, 0 for other bars.
function flowCount(bars, p, rth, sec) {
  const own = bars.filter((b) => b.d), hit = (b) => {
    const x = p.unit === 'pct' ? (b.v >= p.min_vol ? Math.floor(100 * b.d / b.v + 0.5) : 0) : b.d;
    return (p.op !== 'down' && x >= p.n) || (p.op !== 'up' && x <= -p.n);
  };
  const share = (list) => (list.length ? list.filter(hit).length / list.length : 0);
  const reg = rth ? own.filter((b) => flowReg(b.t, rth)) : own, out = rth && p.hours === 'all' ? own.filter((b) => !flowReg(b.t, rth)) : [];
  if (reg.length < 30) return '';
  const end = `${p.near ? ', at any price' : ''}, on this chart's bars.`, where = rth ? ' in regular hours' : '';
  if (!sec) {
    const s = share(reg);
    return s ? `About 1 bar in ${flowNum(1 / s)}${where}${end}` : `No bar${where} reached it${end}`;
  }
  const mins = rth ? rth.map((v) => Number(v.slice(0, 2)) * 60 + Number(v.slice(3, 5))).reduce((a, b) => b - a) : 1380;
  const word = (x) => (!x ? 'none' : x < 0.5 ? 'less than 1' : flowNum(x));
  const a = word(share(reg) * mins * 60 / sec), b = out.length >= 30 ? word(share(out) * (1380 - mins) * 60 / sec) : '';
  const first = a === 'none' ? `None${where}` : a === 'less than 1' ? `Less than 1 a day${where}` : `About ${a} a day${where}`;
  return `${first}${b ? `, ${b} outside them` : ''}${end}`;
}
// The day a session traded, as the line under the size names it: "Monday", or "Dec 11" when it is over 6 days back.
function flowDay(session, now = Date.now()) {
  const d = session + 7 * 3600e3;   // a 17:00 open trades the next day
  return now - session > 6 * 86400e3 ? { on: `on ${flowCt(d, { month: 'short', day: 'numeric' })}` } : { day: flowCt(d, { weekday: 'long' }) };
}
// { text, loud } under a big trade's size: how many were that size in the last full session.
function flowBigSaid(d, min, side, hours, near, now = Date.now()) {
  if (!d?.session) return { text: 'No full session stored yet to count from.', loud: false };
  if (!(min >= 1)) return { text: '', loud: false };
  const { n, over } = flowBigCount(d.trades, d.more, min, side, hours), day = flowDay(d.session, now);
  const reg = hours === 'tell' ? 'regular hours' : 'session';
  const where = day.on ? `${hours === 'tell' ? 'in regular hours ' : ''}${day.on}` : `in ${day.day}'s ${reg}`;
  const loud = over || n >= 50;
  return { text: `${over ? `Over ${flowNum(Math.max(n, side === 'any' && hours !== 'tell' ? d.trades.length : n))}` : n || 'None'} that size ${where}${near ? ', at any price' : ''}${loud ? ': a lot of messages.' : '.'}`, loud };
}
// The footprint's stack rules on this chart, as the alert has them (auto works its zones out on 1 tick a row).
function flowFpRules() {
  const f = S.fpSet, rows = Number(f.rows);
  return { rows: [1, 2, 4, 5, 10].includes(rows) ? rows : 1, ratio: f.ratio, min_diff: f.minDiff, empty: !!f.empty, stack: f.stack || 3 };
}
// An alert's params but how often it fires, how far it re-arms, its expiry and the server's mark on one set on Interactive
// Brokers data: whether the form still says them.
function flowSame(p, flow) {
  const { every_min, rearm_ticks, expires, levels, ibkr, ...own } = p;   // eslint-disable-line no-unused-vars
  return JSON.stringify(own) === JSON.stringify(flow);
}

// ---- the dialog's rows ------------------------------------------------------------------------------------------------------------
function flowRows() {
  const row = (id, label, ...kids) => flowEl('div', { className: 'fld', id }, flowEl('span', { textContent: label }), kids.length === 1 ? kids[0] : flowEl('span', { className: 'pair' }, ...kids));
  const seg = (id, label, opts) => {
    const s = flowEl('span', { className: 'seg', id }, ...opts.map(([v, t, title]) => { const b = flowEl('button', { type: 'button', textContent: t, title: title || '' }); b.dataset.v = v; return b; }));
    s.setAttribute('role', 'group');
    s.setAttribute('aria-label', label);
    s.onclick = flowGuard('a choice', (e) => { const b = e.target.closest('button'); if (b) { flowSeg(id, b.dataset.v); flowEdited(id); } });
    return s;
  };
  const sel = (id, label, opts) => { const s = flowEl('select', { id }, ...opts.map(([v, t]) => new Option(t, v))); s.setAttribute('aria-label', label); return s; };
  const box = (id, label, min, max, step = 1) => { const i = flowEl('input', { id, type: 'number', min, max, step }); i.setAttribute('aria-label', label); return i; };
  const hint = (id) => flowEl('small', { className: 'hint', id });
  const side = [['any', 'Any'], ['buy', 'Buys'], ['sell', 'Sells']];
  const note = flowEl('p', { className: 'hint', id: 'al-fnote' });
  note.setAttribute('role', 'note');
  const px = flowEl('input', { id: 'al-fpx', inputMode: 'decimal' }), val = flowEl('input', { id: 'al-fval', inputMode: 'numeric', placeholder: 'value' });
  px.setAttribute('aria-label', 'The price to be near');
  val.setAttribute('aria-label', 'Value of cumulative delta');
  const use = flowEl('button', { type: 'button', id: 'al-fuse', className: 'link', textContent: 'Use them' });
  use.onclick = flowGuard('Use them', () => { flowFpFill(flowFpRules()); flowEdited('al-fuse'); });
  const tried = flowEl('button', { type: 'button', id: 'al-ftry', textContent: 'Try it on recent trades' });
  tried.onclick = flowGuard('Try it', flowTry);
  return [
    row('al-fspec-row', 'Bars', sel('al-fspec', 'Timeframe it runs on', [])), note,
    row('al-fmin-row', 'At least', box('al-fmin', 'Contracts, at least', 1, 100000), flowEl('span', { textContent: 'contracts' })),
    row('al-funit-row', 'Delta', seg('al-funit', 'Delta in', [['contracts', 'Contracts'], ['pct', '% of volume']])),
    row('al-fn-row', 'Reaches', sel('al-fop', 'Which way', [['either', 'Either way'], ['up', 'Buying'], ['down', 'Selling']]), box('al-fn', 'Delta it reaches', 1, 10000000)),
    hint('al-fcount'),
    row('al-fvol-row', 'Volume', flowEl('span', { textContent: 'at least' }), box('al-fvol', 'Volume of the bar, at least', 0, 10000000), flowEl('span', { textContent: 'contracts' })),
    row('al-fdir-row', 'Is', sel('al-fdir', 'Condition', ['cross', 'above', 'below', 'gt', 'lt'].map((k) => [k, OPS[k]]))),
    row('al-fag-row', 'Against', sel('al-fag', 'What it is held against', [['avg', 'Its average'], ['value', 'A value']]),
      sel('al-favg', 'Average', [['sma', 'SMA'], ['ema', 'EMA']]), box('al-flen', "The average's bars", 2, 500), val),
    row('al-fside-row', 'Side', seg('al-fside', 'Side', side)),
    row('al-fnew-row', 'At a new', seg('al-fnew', 'At a new', [['any', 'High or low'], ['high', 'High'], ['low', 'Low']])),
    row('al-fback-row', 'The last one', box('al-fback', 'Bars back, at least', 1, 100), flowEl('span', { textContent: 'or more bars back' })),
    row('al-fmult-row', 'At least', box('al-fmult', 'Times the usual', 1.1, 50, 0.1), flowEl('span', { textContent: 'times the usual' })),
    row('al-fdays-row', 'Usual', flowEl('span', { textContent: 'the last' }), box('al-fdays', 'Days', 3, 60), flowEl('span', { textContent: "days' average" })),
    row('al-fimb-row', 'Imbalance',
      flowEl('label', { className: 'al-ip' }, flowEl('small', { textContent: 'Ticks a row' }), sel('al-frows', 'Ticks a row', [1, 2, 4, 5, 10].map((n) => [String(n), String(n)]))),
      flowEl('label', { className: 'al-ip' }, flowEl('small', { textContent: 'At least %' }), box('al-fratio', 'Imbalance %', 101, 2000)),
      flowEl('label', { className: 'al-ip' }, flowEl('small', { textContent: 'Difference' }), box('al-fdiff', 'Minimum difference in contracts', 0, 100000)),
      flowEl('label', { className: 'al-ip' }, flowEl('small', { textContent: 'Rows in a row' }), box('al-fstack', 'Rows in a stack', 2, 10)),
      flowEl('label', { className: 'chk' }, flowEl('input', { type: 'checkbox', id: 'al-fempty' }), ' Against an empty row')),
    flowEl('small', { className: 'hint', id: 'al-ffp' }, flowEl('span', { id: 'al-ffp-t' }), use),
    row('al-fextend-row', 'A zone ends', sel('al-fextend', 'A zone ends', [['through', 'When traded through'], ['touch', 'When touched']])),
    hint('al-fhint'),
    row('al-fon-row', 'Check', seg('al-fon', 'Checked', [['close', 'Bar close', 'When the bar is over'], ['bar', 'Intrabar', 'On every trade, once a bar']])),
    row('al-fnear-row', 'Near', sel('al-fnear', 'Near', [['any', 'Any price'], ['level', 'A daily level'], ['price', 'A price']]), px,
      flowEl('span', { id: 'al-fticks-box' }, 'within ', box('al-fticks', 'Within, in ticks', 0, 200), ' ticks')),
    hint('al-fnear-hint'),
    row('al-fhrs-row', 'Hours', sel('al-fhrs', 'Hours', [])), hint('al-fhrs-hint'),
    flowEl('div', { className: 'fld', id: 'al-ftry-row' }, flowEl('span', { textContent: 'Try it' }), flowEl('span', {}, tried)),
    hint('al-ftried'),
  ];
}
function flowSeg(id, v) { const s = $(`#${id}`); s.dataset.v = v; s.querySelectorAll('button').forEach((b) => { b.classList.toggle('on', b.dataset.v === v); b.setAttribute('aria-pressed', String(b.dataset.v === v)); }); }
function flowFpFill(r) {
  $('#al-frows').value = String(r.rows);
  $('#al-fratio').value = r.ratio;
  $('#al-fdiff').value = r.min_diff;
  $('#al-fstack').value = r.stack;
  $('#al-fempty').checked = !!r.empty;
}
// The params a new alert of a type starts from, on the chart as it is.
function flowStart(type) {
  const rth = flowRth(dlg.sym), chartRth = !!(S.rth && rth && S.instruments[S.symbol]?.rth);
  const p = { type, ...(chartRth ? (type === 'big' ? { tell: 'rth' } : { rth: true }) : {}) };
  if (type !== 'big') p.spec = flowSpecOk(S.spec, type) && !S.ext ? S.spec : '5m';
  if (type === 'stack' || type === 'zone') Object.assign(p, flowFpRules(), { side: 'any' });
  if (type === 'zone') Object.assign(p, { extend: S.fpSet.extend === 'touch' ? 'touch' : 'through' });
  return p;
}
function flowDlgFill(p, type) {
  const v = (id, x) => { $(id).value = x ?? ''; };
  const specs = [...new Set([...FLOW.specs, ...S.favs || [], S.spec, p.spec])].filter((x) => x && flowSpecOk(x, type)).sort(bySpec);
  $('#al-fspec').replaceChildren(...specs.map((x) => new Option(specLabel(x), x)));
  v('#al-fspec', p.spec || '5m');
  v('#al-fmin', p.min);
  flowSeg('al-funit', p.unit || 'contracts');
  v('#al-fop', p.op || 'either');
  v('#al-fn', p.n);
  v('#al-fvol', p.unit === 'pct' ? p.min_vol : 100);
  v('#al-fdir', type === 'cvd' ? p.direction || 'cross' : 'cross');
  const g = p.against || { avg: 'sma', len: 20 };
  v('#al-fag', 'value' in g ? 'value' : 'avg');
  v('#al-favg', g.avg || 'sma');
  v('#al-flen', g.len || 20);
  v('#al-fval', g.value);
  flowSeg('al-fside', ['buy', 'sell'].includes(p.side) ? p.side : 'any');
  flowSeg('al-fnew', ['high', 'low'].includes(p.side) ? p.side : 'any');
  v('#al-fback', p.back || 3);
  v('#al-fmult', p.mult || 2);
  v('#al-fdays', p.days || 10);
  flowFpFill(p.ratio ? p : flowFpRules());
  v('#al-fextend', p.extend || 'through');
  flowSeg('al-fon', p.on || (type === 'vol' ? 'bar' : 'close'));
  FLOW.names = Array.isArray(p.near?.levels) ? p.near.levels : null;
  v('#al-fnear', !p.near ? 'any' : 'price' in p.near ? 'price' : 'level');
  $('#al-fnear').options[1].textContent = FLOW.names ? FLOW.names.join(', ') : 'A daily level';
  v('#al-fpx', p.near && 'price' in p.near ? fmtSym(dlg.sym, p.near.price) : $('#al-v1').value);   // (the price the dialog opened at)
  v('#al-fticks', p.near?.ticks ?? 4);
  const rth = flowRth(dlg.sym), span = rth ? `${rth[0]}-${rth[1]}` : '';
  $('#al-fhrs').replaceChildren(new Option('All hours', 'all'), ...(!rth ? [] : type === 'big' ? [new Option(`Regular ${span}`, 'tell')]
    : [new Option(`Tell me ${span} only`, 'tell'), new Option(`${span} bars (RTH chart)`, 'rth')]));
  v('#al-fhrs', p.rth && type !== 'big' ? 'rth' : p.tell ? 'tell' : 'all');
}
// A new condition picked, or the dialog opened on one: its starting values (an alert being edited: its own).
function flowDlgDefaults(type) {
  const own = dlg.edit?.kind === 'flow' && dlg.edit.params.type === type ? dlg.edit.params : null;
  flowDlgFill(own || flowStart(type), type);
  FLOW.typed = !!own;
  if (!own) $('#al-rearm').value = 8;
  if (!dlg.edit && type === 'big' && dlg.repeat && !dlg.every) { dlg.every = 5; FLOW.five = true; }
  flowUntry();
}
function flowDlgOpen(a, { ind = null } = {}) {
  FLOW.five = false;
  FLOW.copyNone = ind?.type === 'cvd' && ind.reset === 'none';
  flowDlgDefaults($('#al-src').value.slice(2));
}
// A field changed (its id): the starting size or delta typed over stays; what a "Try it" said is of the form as it was.
function flowEdited(id) {
  if (id === 'al-fmin' || id === 'al-fn') FLOW.typed = true;
  if (id === 'al-funit') { FLOW.typed = false; $('#al-fn').value = ''; }
  flowUntry();
  syncDlg();
}
function flowUntry() {
  FLOW.asked += 1;
  $('#al-ftried').textContent = '';
  $('#al-ftry').disabled = false;
  $('#al-ftry').textContent = 'Try it on recent trades';
}
// What of the form shows for a condition, and every line that says what it means. Called by app.js's syncDlg for every one.
function flowDlgSync(src) {
  const type = src.startsWith('f:') ? src.slice(2) : '', here = dlg.sym === S.symbol;
  $('#al-flow').hidden = !type;
  $('#al-flow-try').hidden = !type;
  if (!type) return;
  const show = (id, on) => { $(id).hidden = !on; }, is = (...t) => t.includes(type), val = (id) => $(id).value;
  const say = (id, text) => { const e = $(id); if (e.textContent !== text) e.textContent = text; e.hidden = !text; };
  const fp = is('stack', 'zone'), avg = val('#al-fag') === 'avg', pct = $('#al-funit').dataset.v === 'pct', near = is(...FLOW.near) ? val('#al-fnear') : 'any';
  const hours = val('#al-fhrs'), spec = val('#al-fspec'), rth = flowRth(dlg.sym), end = val('#al-fextend');
  show('#al-fspec-row', !is('big'));
  show('#al-fmin-row', is('big'));
  show('#al-funit-row', is('delta')); show('#al-fn-row', is('delta')); show('#al-fvol-row', is('delta') && pct);
  show('#al-fdir-row', is('cvd')); show('#al-fag-row', is('cvd')); show('#al-favg', avg); show('#al-flen', avg); show('#al-fval', !avg);
  show('#al-fside-row', fp || is('big'));
  show('#al-fnew-row', is('div')); show('#al-fback-row', is('div'));
  show('#al-fmult-row', is('vol')); show('#al-fdays-row', is('vol'));
  show('#al-fimb-row', fp); show('#al-fextend-row', is('zone'));
  show('#al-fon-row', is('delta', 'cvd', 'vol'));
  show('#al-fnear-row', is(...FLOW.near)); show('#al-fpx', near === 'price'); show('#al-fticks-box', near !== 'any');
  show('#al-fhrs-row', !!rth);
  // the chart's bars are not ones it runs on
  const off = here && !dlg.edit && !is('big') && !flowSpecOk(S.spec, type);
  say('#al-fnote', !off ? '' : `This chart has ${specWords(S.spec)}. ${type === 'vol' ? 'Volume for the time of day runs on bars of 1 minute to 4 hours'
    : 'Order flow alerts run on bars of 5 seconds to 4 hours and on tick, volume, range and Renko bars'}, so this one watches ${specWords(spec)}, not the chart's.`);
  // the size or the delta, and how often it comes
  let count = '', loud = false;
  if (is('big')) ({ text: count, loud } = flowDlgBig(near, hours));
  if (is('delta')) {
    const mine = here && spec === S.spec && !S.ext, bars = mine ? S.bars.slice(0, -1) : [];
    $('#al-fn').placeholder = pct ? '%' : 'contracts';
    $('#al-fn').max = pct ? 100 : 10000000;
    if (!FLOW.typed) $('#al-fn').value = pct ? 30 : flowP90(bars, rth) ?? '';
    const n = Number(val('#al-fn'));
    if (mine && n >= 1) count = flowCount(bars, { unit: pct ? 'pct' : 'contracts', n, op: val('#al-fop'), min_vol: Number(val('#al-fvol')) || 0, hours, near: near !== 'any' }, rth, isTime() ? specSeconds(spec) : 0);
  }
  say('#al-fcount', count);
  $('#al-fcount').classList.toggle('loud', loud);
  // the footprint's rules against the chart's own
  if (fp) flowDlgFp();
  show('#al-ffp', fp && here);
  const side = $('#al-fnew').dataset.v, len = Number(val('#al-flen'));
  say('#al-fhint', is('zone') ? 'Zones of this session and the one before.'
    : is('cvd') && avg && len > 1 ? `The average needs ${len} bars of the session first.`
      : is('div') ? (side === 'low' ? 'Price makes a new session low and cumulative delta does not.'
        : `Price makes a new session high and cumulative delta does not${side === 'high' ? '.' : ' (or a new low).'}`)
        : is('vol') ? 'For the same bar of the day, as the Rel. volume indicator.'
          : is('stack') ? 'Checked as each bar closes.' : !is('big') ? '' : "Fills in the same millisecond on the same side are one trade, as the chart's bubbles.");
  const t = Number(val('#al-fticks')), of = near === 'price' ? 'that price' : 'it', lv = near === 'level' && !S.levels?.[dlg.sym]?.lines?.length;
  say('#al-fnear-hint', near === 'any' ? '' : lv ? `No daily levels for ${dlg.sym} now: it stays silent until there are.`
    : `${is('big') ? "The trade's price is" : 'The bar trades'} ${t ? `within ${ticksText(t)} of` : 'at'} ${of}.`);
  const open = hours === 'rth' ? rth[0] : '17:00', mine = S.rth && S.instruments[S.symbol]?.rth ? S.instruments[S.symbol].rth[0] : '17:00';
  const starts = is('cvd') ? `Starts at 0 at ${open} each ${hours === 'rth' ? 'day' : 'session'}.` : is('div') ? `High, low and delta from ${open}.`
    : is('zone') && hours === 'rth' ? `Zones of ${rth[0]}-${rth[1]} bars only.` : '';
  say('#al-fhrs-hint', [starts, is('cvd', 'div', 'zone') && here && open !== mine ? `Your chart's starts at ${mine}.` : '',
    is('cvd') && FLOW.copyNone ? "This chart's copy never restarts; the alert starts at 0 each session." : ''].filter(Boolean).join(' '));
  $('#al-ftried').hidden = !$('#al-ftried').textContent;
  $('#al-fextend').title = end === 'touch' ? "As the footprint's Until touched" : "As the footprint's Until traded through";
}
// The big trade's size: a start from the symbol's last full session until one is typed; how often that size came in it.
function flowDlgBig(near, hours) {
  const c = FLOW.sizes[dlg.sym], box = $('#al-fmin');
  if (!c || (!c.busy && Date.now() - c.at > (c.d ? 3600e3 : 30e3))) { flowSizes(dlg.sym); return flowDlgBig(near, hours); }
  if (c.busy) {
    if (!FLOW.typed) { box.value = ''; box.placeholder = '…'; }
    return { text: 'counting…', loud: false };
  }
  box.placeholder = '';
  if (!FLOW.typed) box.value = (c.d?.session && flowBigStart(c.d.trades, hours)) || 4 * (bigMins()[dlg.sym] || BIG_DEFAULT[dlg.sym] || 20);
  return flowBigSaid(c.d, Number(box.value), $('#al-fside').dataset.v, hours, near !== 'any');
}
async function flowSizes(sym) {
  FLOW.sizes[sym] = { at: Date.now(), busy: true, d: null };
  let d = null;
  try { d = await api('GET', `/api/flow/sizes?symbol=${encodeURIComponent(sym)}`, null, { timeout: 60000 }); } catch { /* said: none to count from */ }
  FLOW.sizes[sym] = { at: Date.now(), busy: false, d };
  if (!$('#al-dlg').hidden && dlg.sym === sym && $('#al-src').value === 'f:big') flowSafe(() => flowDlgSync('f:big'));
}
// "As this chart's footprint.", or what the chart's has that the form does not, with a button that takes it.
function flowDlgFp() {
  const f = flowFpRules(), out = [];
  if (Number($('#al-frows').value) !== f.rows) out.push(`${ticksText(f.rows)} a row`);
  if (Number($('#al-fratio').value) !== f.ratio) out.push(`${f.ratio}%`);
  if (Number($('#al-fdiff').value) !== f.min_diff) out.push(`a difference of ${f.min_diff}`);
  if (Number($('#al-fstack').value) !== f.stack) out.push(`${f.stack} in a row`);
  if ($('#al-fempty').checked !== f.empty) out.push(f.empty ? 'against an empty row' : 'not against an empty row');
  $('#al-ffp-t').textContent = out.length ? `This chart's footprint has ${out.join(', ')}. ` : "As this chart's footprint.";
  $('#al-fuse').hidden = !out.length;
}

// ---- the form as the server takes it ------------------------------------------------------------------------------------------
function flowWhole(id, lo, hi, what) {   // a whole number, or NaN with a toast that says what is wrong
  const e = $(id), t = String(e.value ?? '').replace(/,/g, '').trim(), n = Number(t);
  if (!e.validity?.badInput && t !== '' && Number.isInteger(n) && n >= lo && n <= hi) return n;
  toast(`${what}: a whole number from ${flowNum(lo)} to ${flowNum(hi)}`);
  e.focus();
  return NaN;
}
// The dialog's order flow alert as an API body (b: its symbol, trigger, message, expiry), the params in the server's own
// order (flowSame compares them so); null and a toast when something is missing.
function flowDlgBody(b, type) {
  const f = { type }, val = (id) => $(id).value, seg = (id) => $(`#al-${id}`).dataset.v, bad = Number.isNaN;
  const refuse = (id, text) => { toast(text); $(id).focus(); return null; };
  if (type === 'big') {
    if (val('#al-fmin') === '' && !$('#al-fmin').validity?.badInput) return refuse('#al-fmin', 'Type the size to alert at');
    if (bad(f.min = flowWhole('#al-fmin', 1, 100000, 'At least'))) return null;
    f.side = seg('fside');
  } else f.spec = val('#al-fspec');
  if (type === 'stack' || type === 'zone') {
    f.side = seg('fside');
    f.rows = Number(val('#al-frows'));
    if (bad(f.ratio = flowWhole('#al-fratio', 101, 2000, 'Imbalance %'))) return null;
    if (bad(f.min_diff = flowWhole('#al-fdiff', 0, 100000, 'Difference'))) return null;
    f.empty = $('#al-fempty').checked;
    if (bad(f.stack = flowWhole('#al-fstack', 2, 10, 'Rows in a row'))) return null;
    if (type === 'zone') f.extend = val('#al-fextend');
  } else if (type === 'delta') {
    const pct = seg('funit') === 'pct';
    Object.assign(f, { unit: pct ? 'pct' : 'contracts', op: val('#al-fop') });
    if (val('#al-fn') === '' && !$('#al-fn').validity?.badInput) return refuse('#al-fn', 'Type the delta to alert at');
    if (bad(f.n = flowWhole('#al-fn', 1, pct ? 100 : 10000000, pct ? 'Delta %' : 'Delta'))) return null;
    f.min_vol = 0;
    if (pct && bad(f.min_vol = flowWhole('#al-fvol', 0, 10000000, 'Volume at least'))) return null;
    f.on = seg('fon');
  } else if (type === 'cvd') {
    f.direction = val('#al-fdir');
    if (val('#al-fag') === 'value') {
      if (val('#al-fval').trim() === '') return refuse('#al-fval', 'Type the value of cumulative delta');
      const v = flowWhole('#al-fval', -1e9, 1e9, 'Value');
      if (bad(v)) return null;
      f.against = { value: v };
    } else {
      const len = flowWhole('#al-flen', 2, 500, "The average's bars");
      if (bad(len)) return null;
      f.against = { avg: val('#al-favg'), len };
    }
    f.on = seg('fon');
  } else if (type === 'div') {
    f.side = seg('fnew');
    if (bad(f.back = flowWhole('#al-fback', 1, 100, 'Bars back'))) return null;
  } else if (type === 'vol') {
    const m = Math.round(Number(val('#al-fmult')) * 10) / 10;
    if (val('#al-fmult') === '' || !(m >= 1.1 && m <= 50)) return refuse('#al-fmult', 'Times the usual: a number from 1.1 to 50');
    f.mult = m;
    if (bad(f.days = flowWhole('#al-fdays', 3, 60, 'Days'))) return null;
    f.on = seg('fon');
  }
  const near = FLOW.near.includes(type) ? val('#al-fnear') : 'any';
  if (near !== 'any') {
    const x = near === 'price' ? num(val('#al-fpx')) : 0;
    if (!Number.isFinite(x)) return refuse('#al-fpx', 'Type the price to be near');
    const ticks = flowWhole('#al-fticks', 0, 200, 'Within, in ticks');
    if (bad(ticks)) return null;
    f.near = near === 'price' ? { price: snap(x, dlg.sym), ticks } : { levels: FLOW.names || 'all', ticks };
  }
  const hours = flowRth(dlg.sym) ? val('#al-fhrs') : 'all';
  if (hours === 'rth') f.rth = true; else if (hours === 'tell') f.tell = 'rth';
  const out = { ...b, kind: 'flow', flow: f };
  if (near === 'price' && dlg.sym === S.symbol && chartOwnIbkr()) out.ibkr = true;   // its price read off Interactive Brokers data, as a price alert's
  if (type === 'zone') {
    const r = dlgTicks('#al-rearm', 1, 2000, 8);
    if (Number.isNaN(r) && dlg.repeat && f.extend !== 'touch') return refuse('#al-rearm', 'Re-arm after: a whole number of ticks from 1 to 2000');
    out.rearm_ticks = Number.isNaN(r) ? dlg.edit?.params.rearm_ticks ?? 8 : r;
  }
  return out;
}

// ---- "Try it on recent trades" --------------------------------------------------------------------------------------------------
// What the server's answer comes to, in words: "Since Sun 17:00 CT: 13 trades, 3 today. With this trigger: 11 alerts. Last 10:12."
function flowTriedText(d, type) {
  const since = `since ${flowHm(d.from, true)} CT`, one = FLOW.types[type].one, many = (n, w) => `${flowNum(n)} ${w}${n === 1 ? '' : 's'}`;
  if (!d.n) return `Not once ${since}.`;
  const last = d.last ?? d.hits.at(-1)?.at, n = d.cut ? `${flowNum(d.n)} or more ${one}s` : many(d.n, one);
  return `${since[0].toUpperCase()}${since.slice(1)}: ${n}, ${d.today || 'none'} today. With this trigger: ${many(d.sent, 'alert')}.`
    + `${last ? ` Last ${flowHm(last, last < d.session)}.` : ''}`;
}
async function flowTry() {
  const src = $('#al-src').value, type = src.slice(2), sym = dlg.sym;
  if (Number.isNaN(dlg.every)) { toast('Type the minutes between alerts: a whole number from 1 to 1440'); $('#al-every').focus(); return; }
  const b = flowDlgBody({ symbol: sym }, type);
  if (!b) return;
  const ask = ++FLOW.asked, line = $('#al-ftried'), btn = $('#al-ftry');
  const say = (t) => { if (ask === FLOW.asked) { line.textContent = t; line.hidden = !t; } };
  btn.disabled = true;
  btn.textContent = 'Checking…';
  say('');
  try {
    const d = await api('POST', '/api/flow/check', { symbol: sym, flow: b.flow, ...(b.rearm_ticks ? { rearm_ticks: b.rearm_ticks } : {}),
      repeat: dlg.repeat, ...(dlg.every ? { every_min: dlg.every } : {}) }, { timeout: 90000 });
    const here = sym === S.symbol, t = { sym, type, n: d.n, cut: d.cut, hits: d.hits };   // (S.symbol, in a layout: the chart's last clicked)
    say(flowTriedText(d, type) + (d.n && !here ? ` Not marked: the chart shows ${S.symbol}.` : ''));
    if (here && TK_MULTI) workspaces.toActive({ type: 'flowtried', t });   // the page around a layout has no chart of its own
    else if (here) flowTried(t);
  } catch (e) { say(e.message); } finally {
    if (ask === FLOW.asked) { btn.disabled = false; btn.textContent = 'Try it on recent trades'; }
  }
}
function flowTried(t) {   // the marks of a "Try it" on the chart, and the pill that names them (null: gone)
  FLOW.tried = t && t.n ? t : null;
  if (FLOW.tried) {
    const n = t.hits.length < t.n ? ` (newest ${flowNum(t.hits.length)} marked)` : '';
    FLOW.pill.firstChild.textContent = `${t.sym} ${FLOW.types[t.type].pill}: ${flowNum(t.n)}${t.cut ? ' or more' : ''} would have fired${n}`;
  }
  flowPill();
  FLOW.prim?.update();
}
// The pill at the chart's bottom left, over whatever is there: the footprint's bar statistics rows, and on a phone the drawing
// row, its editor, the replay bar.
function flowPill() {
  const pill = FLOW.pill;
  if (!pill) return;
  pill.hidden = !FLOW.tried;
  if (pill.hidden) return;
  const wrap = $('#chart-wrap').getBoundingClientRect(), c = $('#chart').getBoundingClientRect(), h = pill.offsetHeight, w = pill.offsetWidth;
  const left = c.left - wrap.left + 8, up = (y) => wrap.bottom - y;   // (a distance from the wrap's bottom)
  let bottom = up(c.bottom) + 34;
  const over = ['#draw-bar', '#draw-edit', '#replay-bar'].map((id) => $(id)).filter((e) => e && !e.hidden).map((e) => e.getBoundingClientRect());
  const rows = S.st.fp !== 'off' && !S.ext ? fpStatsHeight(S.fpSet.stats.length) : 0, foot = c.top + ppTop() + ppSize().height;
  if (rows) over.push({ left: c.left, right: c.right, top: foot - rows, bottom: foot, width: c.width, height: rows });
  over.sort((a, b) => b.bottom - a.bottom);
  for (const r of over.filter((r) => r.width && r.height && r.left < wrap.left + left + w && r.right > wrap.left + left)) {
    if (up(r.bottom) < bottom + h && up(r.top) > bottom) bottom = up(r.top) + 6;   // it would lie on it: over it
  }
  pill.style.left = `${left}px`;
  pill.style.bottom = `${bottom}px`;
}

// ---- on the chart: a tag at each alert that fired, the zones watched ---------------------------------------------------------------
function flowKey(h) { return `${h.alert_id}|${h.at}|${h.side}|${h.price}|${h.lo}`; }
// A tag's words, its letter and how many it stands for ("S×3", not S3: that reads as a support), and how wide they are.
function flowLabel(letter, n) { return n > 1 ? `${letter}×${n}` : letter; }
function flowWide(label) { return Math.max(16, 10 + 6 * label.length); }
// Where the tags go (pure). hits: oldest first; g: { index(hit) -> bar or null, bars, x(i), y(price), sp, W, off: px from a bar's
// high or low to its first tag, half(side): px from a bar's middle to its edge, bubbles: the big trades drawn, [{ x, y, r }] }.
// All over the bar (sells, or neither side) or under it (buys), clear of the candles and of the big trades' bubbles, so that they
// cover no price, number or bubble, and a buy's never lies on a sell's. Those of one letter and side are one tag that counts
// them; zoomed out, the bars whose tags would lie on each other share one. 5 above each other at most, then "+n". A big trade
// and a return have a small arrow besides, beside their bar at their price (over 5 on a side of one bar: none).
// Returns [{ x, y, w, h, letter, side, tried, arrow, hits }].
function flowPlace(hits, g) {
  const lanes = [[], []], arrows = new Map(), out = [], here = (m) => { if (m.x + m.w / 2 > 0 && m.x - m.w / 2 < g.W) out.push(m); };
  const seen = (x) => x != null && x > -80 && x < g.W + 80;
  for (const h of hits) {
    const i = g.index(h);
    if (i == null || !g.bars[i]) continue;
    const side = h.type === 'vol' ? 0 : h.side, tried = !!h.tried, letter = FLOW.types[h.type]?.tag || '?', x = g.x(i);
    lanes[side > 0 ? 1 : 0].push({ i, h, letter, side, tried });
    const y = (h.type === 'big' || h.type === 'zone') && seen(x) ? g.y(h.price) : null;
    if (y == null) continue;
    const k = `${i}|${side}|${tried}`, far = Math.max(g.half(side), ...g.bubbles.filter((b) => b.x === x && Math.abs(b.y - y) < b.r).map((b) => b.r)), alike = arrows.get(k) || [], on = alike.find((o) => Math.abs(o.y - y) < 9);
    if (on) { on.hits.push(h); on.far = Math.max(on.far, far); } else arrows.set(k, [...alike, { x, y, far, side, tried, hits: [h] }]);
  }
  for (const list of arrows.values()) {
    if (list.length <= 5) for (const { x, y, far, side, tried, hits: of } of list) here({ x: x + (side > 0 ? 1 : -1) * (far + 4.5), y, w: 7, h: 9, letter: '', side, tried, arrow: true, hits: of });
  }
  for (const [down, lane] of lanes.entries()) {
    const cols = [];
    let c = null;
    for (const m of lane.sort((a, b) => a.i - b.i)) {   // a column of tags starts at its first bar and grows to the right
      if (!c || (m.i !== c.to && (m.i - c.from) * g.sp > c.wide + 1)) cols.push(c = { from: m.i, wide: 16, tags: new Map() });
      const k = `${m.letter}|${m.side}|${m.tried}`, t = c.tags.get(k) || { ...m, hits: [] };
      c.tags.set(k, t);
      t.hits.push(m.h);
      c.to = m.i;
      c.wide = Math.max(c.wide, flowWide(flowLabel(m.letter, t.hits.length)), c.tags.size > 5 ? 28 : 0);
    }
    cols.forEach((o, n) => {
      const x = g.x(o.from);
      if (!seen(x)) return;
      const list = [...o.tags.values()], prev = cols[n - 1], mid = o.from === o.to && !(prev && (o.from - prev.from) * g.sp < prev.wide - 7 + o.wide / 2);
      const left = mid ? x - o.wide / 2 : x - 8, b0 = Math.ceil(o.from - (x - left) / g.sp - 0.4), b1 = Math.max(o.to, Math.floor(o.from + (left + o.wide - x) / g.sp + 0.4));
      let edge = null;
      for (const b of g.bubbles) if (b.x + b.r > left && b.x - b.r < left + o.wide) edge = down ? Math.max(edge ?? -Infinity, b.y + b.r) : Math.min(edge ?? Infinity, b.y - b.r);
      for (let i = Math.max(0, b0); i <= Math.min(g.bars.length - 1, b1); i++) {   // past every bar it lies over or under
        const y = g.y(down ? g.bars[i].l : g.bars[i].h);
        if (y != null && (edge == null || (down ? y > edge : y < edge))) edge = y;
      }
      if (edge == null) return;
      const put = (t, k, letter) => { const w = flowWide(letter); here({ x: mid ? x : left + w / 2, y: down ? edge + g.off + 7 + 16 * k : edge - g.off - 7 - 16 * k, w, h: 14, letter, side: t.side, tried: t.tried, hits: t.hits }); };
      list.slice(0, 5).forEach((t, k) => put(t, k, flowLabel(t.letter, t.hits.length)));
      const rest = list.slice(5).flatMap((t) => t.hits);
      if (rest.length) put({ side: 0, tried: list[5].tried, hits: rest }, 5, `+${rest.length}`);
    });
  }
  return out;
}
function flowTags() { return local.get('flowTags', '1') === '1'; }
// The hits to draw, oldest first: those tried, and those sent whose alert is still in the list (the log keeps a deleted one's
// messages). Sorted once, until a hit comes or the alerts change.
function flowShown() {
  const now = [FLOW.hits, FLOW.hits.size, FLOW.tried, S.alerts, S.symbol, flowTags()], was = FLOW.shown;
  if (was && now.every((x, i) => x === was.of[i])) return was.hits;
  const there = new Set(S.alerts.map((a) => a.id)), fired = flowTags() && FLOW.sym === S.symbol ? [...FLOW.hits.values()].filter((h) => there.has(h.alert_id)) : [];
  const tried = FLOW.tried?.sym === S.symbol ? FLOW.tried.hits.map((h) => ({ ...h, tried: true })) : [];
  FLOW.shown = { of: now, hits: [...tried, ...fired].sort((a, b) => a.at - b.at) };
  return FLOW.shown.hits;
}
// The bar a hit is on. A bar's own (all but a big trade and a return) on the alert's own bars: that very bar, by its open (range
// and Renko bars can share a moment with the next). Else the one that holds its moment, a bar's close the one that ended there.
function flowBar(h) {
  if (h.t != null && h.type !== 'big' && h.type !== 'zone' && h.spec === S.spec && !!h.rth === !!S.rth) {
    const i = barIndexTo(S.bars, h.t);
    if (i >= 0 && S.bars[i].t === h.t) return i;
  }
  return tradeBar(h.closed ? h.at - 1 : h.at);
}
// The tags as they lie on the chart now, kept until the view, the bars, the hits or what else they keep clear of change (the
// crosshair alone repaints the chart with each move of the pointer), and each hit's bar until there are other bars or hits.
function flowPlaced(size) {
  const hits = flowShown(), ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), bars = S.bars, n = bars.length;
  if (!hits.length || !r) return [];
  const last = bars[n - 1], sp = ts.options().barSpacing, y = (p) => candles.priceToCoordinate(p), tick = inst().tick_size, cut = S.replay ? S.replay.at : Infinity;
  const big = bigOn() ? bigMin() : 0, px = Math.abs(y(last.o) - y(last.o + 100 * tick)) / 100, rows = S.st.fp === 'off' || sp < FP_CELL_SPACING ? 0
    : S.fpSet.rows === 'auto' ? [1, 2, 4, 5, 8, 10, 20, 25, 50, 100, 200, 500].find((k) => k * px >= 13) || 1000 : Number(S.fpSet.rows);   // (as drawFootprint)
  const now = [hits, bars, n, bars[0].t, last.t, last.h, last.l, r.from, r.to, sp, size.width, y(last.o), px, cut, big, big && S.big, big && S.big.length, rows, S.spec, S.rth], was = FLOW.placed;
  if (was && now.every((x, i) => x === was.of[i])) return was.marks;
  const by = [hits, bars, n, bars[0].t, S.spec, S.rth];
  if (!FLOW.bars || !by.every((x, i) => x === FLOW.bars.of[i])) FLOW.bars = { of: by, at: new Map(hits.map((h) => [h, flowBar(h)])) };
  const cells = rows > 0 && rows * px >= 5, bubbles = [], t0 = bars[Math.max(0, Math.min(n - 1, Math.floor(r.from) - 3))].t;
  for (const [t, p, sz] of big ? S.big : []) {   // (as drawBig)
    const i = t < t0 || t > cut || sz < big ? null : tradeBar(t), b = i == null ? null : { x: logicalX(ts, i), y: y(p), r: Math.min(30, 4 + 8 * Math.sqrt(sz / big)) };
    if (b && b.x != null && b.y != null) bubbles.push(b);
  }
  FLOW.placed = { of: now, marks: flowPlace(hits.filter((h) => h.at <= cut), { index: (h) => FLOW.bars.at.get(h), bars, x: (i) => logicalX(ts, i), y, sp, W: size.width,
    off: cells ? 8 + rows * px : 8, bubbles, half: (side) => (cells ? sp / 2 - (side > 0 ? 0 : 8) : 0.4 * sp) }) };   // (a cell has 8 px free at its left)
  return FLOW.placed.marks;
}
// How bright a color looks, 0 to 255: dark letters go on a bright one, and what would be lost on the background is ringed in grey.
function flowBright(hex) { return 0.299 * parseInt(hex.slice(1, 3), 16) + 0.587 * parseInt(hex.slice(3, 5), 16) + 0.114 * parseInt(hex.slice(5, 7), 16); }
function flowDraw(ctx, size) {
  FLOW.marks = [];
  if (TK_MULTI || S.ext || !S.bars.length || !S.instruments[S.symbol]) return;
  const bg = S.cs?.bg || '#222222', grey = '#787b86';
  ctx.save();
  try {
    FLOW.marks = flowPlaced(size);
    ctx.font = `bold 10px ${NUM_FONT}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const m of FLOW.marks) {
      const col = m.side > 0 ? C.up : m.side < 0 ? C.down : grey, lost = Math.abs(flowBright(col) - flowBright(bg)) < 40, line = lost ? grey : col;
      ctx.beginPath();
      if (m.arrow) {   // its point at the bar
        const d = m.side > 0 ? 1 : -1;
        ctx.moveTo(m.x - 3.5 * d, m.y);
        ctx.lineTo(m.x + 3.5 * d, m.y - 4.5);
        ctx.lineTo(m.x + 3.5 * d, m.y + 4.5);
        ctx.closePath();
      } else ctx.roundRect(m.x - m.w / 2, m.y - m.h / 2, m.w, m.h, 3);
      ctx.fillStyle = m.tried ? bg : col;
      ctx.fill();
      ctx.lineWidth = m.tried && !m.arrow ? 1.5 : 1;
      ctx.strokeStyle = m.tried ? line : lost ? grey : bg;
      ctx.stroke();
      if (m.letter) { ctx.fillStyle = m.tried ? line : flowBright(col) > 150 ? '#10161a' : '#ffffff'; ctx.fillText(m.letter, m.x, m.y + 0.5); }
    }
    ctx.font = `10px ${NUM_FONT}`;
    ctx.textAlign = 'right';
    for (const o of FLOW.zoneNames) { ctx.fillStyle = o.color; ctx.fillText(o.says, size.width - 6, o.y); }
  } finally { ctx.restore(); }
}
// The bar a zone's band starts at: its own, on a chart that does not have it (a zone of the night on an RTH chart) the next one;
// null: none yet.
function flowZoneBar(t) {
  const i = tradeBar(t), bars = S.bars;
  if (i != null) return i;
  const k = barIndexTo(bars, t - 1) + 1;
  return k < bars.length ? k : null;
}
// The zones each active "back in a stacked zone" alert on this symbol watches, a faint band from its bar to the right edge, behind
// the candles; its bars' name in the free space after the last bar, when there is some. Not when the chart's own footprint draws
// the same ones (the same bars and rules).
function flowDrawZones(ctx, size) {
  FLOW.zoneNames = [];
  if (TK_MULTI || S.ext || S.replay || !S.bars.length || !S.instruments[S.symbol]) return;
  const f = S.fpSet, own = S.st.fp !== 'off' && f.stack >= 2 && f.extend !== 'off' ? flowFpRules() : null, rules = ['rows', 'ratio', 'min_diff', 'empty', 'stack'];
  const ts = chart.timeScale(), half = S.instruments[S.symbol].tick_size / 2, free = (logicalX(ts, S.bars.length - 1) ?? Infinity) + ts.options().barSpacing / 2;
  ctx.save();
  try {
    for (const a of S.alerts) {
      const p = a.params;
      if (a.kind !== 'flow' || !a.enabled || p.type !== 'zone' || a.symbol !== S.symbol) continue;
      if (own && p.spec === S.spec && !!p.rth === !!S.rth && p.extend === f.extend && rules.every((k) => own[k] === p[k])) continue;
      for (const z of FLOW.status[a.id]?.zones || []) {
        const i = flowZoneBar(z.t), x = i == null ? null : logicalX(ts, i), left = Math.max(0, x ?? 0);
        const top = candles.priceToCoordinate(z.hi + half), bot = candles.priceToCoordinate(z.lo - half);
        if (x == null || top == null || bot == null || left > size.width) continue;
        ctx.font = `10px ${NUM_FONT}`;
        const says = `${p.spec} ⏰`, y = (top + bot) / 2, names = size.width - 10 - ctx.measureText(says).width, room = names >= free + 4, end = room ? names : size.width;   // (no line through a name)
        const rgb = rgbPrefix(z.side > 0 ? C.up : C.down);
        ctx.fillStyle = `${rgb}0.16)`;
        ctx.fillRect(left, top, end - left, bot - top);
        ctx.strokeStyle = `${rgb}0.6)`;
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        for (const y of [Math.round(top) + 0.5, Math.round(bot) - 0.5]) { ctx.moveTo(left, y); ctx.lineTo(end, y); }
        ctx.stroke();
        ctx.setLineDash([]);
        if (room && !FLOW.zoneNames.some((o) => Math.abs(o.y - y) < 12)) FLOW.zoneNames.push({ says, y, color: `${rgb}0.95)` });
      }
    }
  } finally { ctx.restore(); }
}
function flowPrim() {
  const view = (z, what, fn) => { const draw = flowGuard(what, fn); return { zOrder: () => z, renderer: () => ({ draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => draw(context, mediaSize)) }) }; };
  return {
    p: null,
    views: [view('bottom', 'drawing the zones', flowDrawZones), view('top', 'drawing', flowDraw)],
    attached(p) { this.p = p; },
    detached() { this.p = null; },
    paneViews() { return this.views; },
    update() { this.p?.requestUpdate(); },
  };
}
// The tags at a point of the price pane, those under it or else the nearest within `reach` (a finger's is wider): their hits
// oldest first in one, or null.
function flowAt(pt, reach) {
  const far = (m) => Math.max(0, Math.abs(m.x - pt.x) - m.w / 2, Math.abs(m.y - pt.y) - m.h / 2);
  const near = FLOW.marks.map((m) => ({ m, d: far(m) })).filter((o) => o.d <= reach), best = Math.min(...near.map((o) => o.d)), at = near.filter((o) => o.d === best).map((o) => o.m);
  return at.length ? { ...at[0], hits: [...new Set(at.flatMap((m) => m.hits))].sort((a, b) => a.at - b.at) } : null;
}
// An alert's words name a bar or a zone by its time in Chicago: said so on a chart in another zone.
function flowSay(text) { return ax.zone === TZ_EXCHANGE ? text : text.replace(/\b(bar|of) ((?:[A-Z][a-z]{2} )?\d\d:\d\d(?::\d\d)?)/g, '$1 $2 CT'); }
function flowTexts(m) {
  const would = 'Would have fired: ', all = m.hits.every((h) => h.tried);
  const t = m.hits.slice(0, 6).map((h) => `${h.tried && !all ? would : ''}${ax.hm.format(h.at)} ${flowSay(h.text)}`);
  return `${all ? would : ''}${[...t, ...(m.hits.length > 6 ? [`and ${m.hits.length - 6} more`] : [])].join('\n')}`;
}
function flowTip(p) {   // hovering one: its alert's own words beside it
  const tip = FLOW.tip, m = p?.point && (p.paneIndex ?? 0) === pp() && matchMedia('(hover: hover)').matches ? flowAt(p.point, 3) : null;
  if (!m) { tip.hidden = true; return; }
  tip.textContent = flowTexts(m);
  tip.hidden = false;
  const w = $('#chart-wrap').getBoundingClientRect(), c = $('#chart').getBoundingClientRect();
  const x0 = c.left - w.left + chart.priceScale('left').width(), x = x0 + m.x + m.w / 2 + 8, y = c.top - w.top + m.y;   // (not over the price axis)
  tip.style.left = `${Math.max(4, x + tip.offsetWidth > x0 + ppSize().width - 4 ? x - m.w - 16 - tip.offsetWidth : x)}px`;
  tip.style.top = `${Math.max(4, Math.min(y + 10, w.height - tip.offsetHeight - 8))}px`;
}
function flowTap(p) {   // a finger on one: the same words in a toast (not while a tap means something else)
  if (!p?.point || (p.paneIndex ?? 0) !== pp() || matchMedia('(hover: hover)').matches) return;
  if (S.replayPick || S.anchoring || S.placing || drawings.state.tool !== 'select') return;
  const m = flowAt(p.point, 10);
  if (m) toast(flowTexts(m).replaceAll('\n', ' · '), 8000);
}

// ---- what is heard and asked -----------------------------------------------------------------------------------------------------------
function flowTook(hits) {
  let more = false;
  for (const h of hits) { const k = flowKey(h); if (!FLOW.hits.has(k)) { FLOW.hits.set(k, h); more = true; } }
  if (FLOW.hits.size > 2500) FLOW.hits = new Map([...FLOW.hits].sort(([, a], [, b]) => b.at - a.at).slice(0, 2000));   // a page open for weeks
  if (more) FLOW.prim?.update();
}
async function flowAskHits() {
  const sym = S.symbol, from = S.bars[0]?.t ?? 0;
  FLOW.from = from;
  try {
    const d = await api('GET', `/api/flow/hits?symbol=${encodeURIComponent(sym)}&start=${Math.max(0, Math.floor(from))}`, null, { timeout: 20000 });
    if (sym === S.symbol && sym === FLOW.sym) { FLOW.fails = 0; flowTook(d.hits); }
  } catch (e) {   // asked again after 5 s, 15 s, then each minute; signed out, or a server without them: when the socket is back
    if (sym !== FLOW.sym) return;
    FLOW.fails += 1;
    Object.assign(FLOW, { from: Infinity, askAt: e.status === 401 || e.status === 503 ? Infinity : Date.now() + ([5e3, 15e3][FLOW.fails - 1] || 60e3) });
  }
}
async function flowAskStatus() {
  if (FLOW.statusBusy) return;
  FLOW.statusBusy = true;
  FLOW.statusAt = Date.now();
  try {
    FLOW.status = (await api('GET', '/api/flow/status', null, { timeout: 15000 })).alerts || {};
    for (const li of $('#alert-list').children) { const sm = li.querySelector('small.now'); if (sm) flowNowSay(sm, FLOW.status[li.dataset.id]); }
    FLOW.prim?.update();
  } catch { /* the next pass asks again */ } finally { FLOW.statusBusy = false; }
}
// Each second while the page shows, and at once when it does again. New alerts are put in front of S.events, so it walks from
// the front to the one it saw first last time: two in one second, or any number while the page was hidden, are all taken. A
// list that is another one (the socket connected again: the database's rows, without their hits) means the hits are asked for.
function flowTick(back = false) {
  if (document.hidden) return;
  const live = !!S.instruments[S.symbol] && !S.ext;
  for (const b of document.querySelectorAll('.flow-add')) b.hidden = !live;
  let ask = back === true;
  if (FLOW.sym !== S.symbol) {
    Object.assign(FLOW, { sym: S.symbol, hits: new Map(), from: Infinity, fails: 0 });
    if (FLOW.tried && FLOW.tried.sym !== S.symbol) flowTried(null);
    ask = true;
  }
  const fresh = FLOW.list !== S.events, heard = [];
  for (const ev of S.events) {
    if (!fresh && ev === FLOW.last) break;
    if (ev.flow && ev.symbol === S.symbol) heard.push(...ev.flow);
  }
  if (fresh && FLOW.list) ask = true;
  Object.assign(FLOW, { list: S.events, last: S.events[0] || null });
  if (heard.length) flowTook(heard);
  if (live && !TK_MULTI && S.bars.length && (ask || (S.bars[0].t < FLOW.from && Date.now() >= FLOW.askAt))) { FLOW.askAt = 0; flowAskHits(); }
  const mine = S.alerts.filter((a) => a.kind === 'flow' && a.enabled), tab = document.querySelector('#tab-alerts.on') && !$('main').classList.contains('side-off');
  if (mine.length && Date.now() - FLOW.statusAt >= 5000 && (tab || mine.some((a) => a.params.type === 'zone' && a.symbol === S.symbol))) flowAskStatus();
  if (FLOW.tried) flowPill();
}

// ---- made once, by app.js after its dialog's own code -----------------------------------------------------------------------------------
function flowInit() {
  const rows = flowRows(), at = rows.findIndex((r) => r.id === 'al-ftry-row');
  $('#al-op-row').after(flowEl('div', { id: 'al-flow', hidden: true }, ...rows.slice(0, at)));
  $('#al-trig-hint').after(flowEl('div', { id: 'al-flow-try', hidden: true }, ...rows.slice(at)));
  for (const id of ['#al-flow', '#al-flow-try']) {
    $(id).addEventListener('input', flowGuard('a field', (e) => { if (e.target.matches('input:not([type=checkbox])')) flowEdited(e.target.id); }));
    $(id).addEventListener('change', flowGuard('a field', (e) => { if (e.target.matches('select, input[type=checkbox]')) flowEdited(e.target.id); }));
  }
  // before the dialog's own handlers: its 5 minutes for a big trade is no wait picked, another condition starts without it
  $('#al-form').addEventListener('change', flowGuard('the condition', (e) => {
    if (e.target.id === 'al-trig') { FLOW.five = false; flowUntry(); }
    if (e.target.id === 'al-src' && FLOW.five) { FLOW.five = false; dlg.every = 0; }
  }), true);
  for (const id of ['#al-every', '#al-rearm']) $(id).addEventListener('input', flowGuard('the trigger', () => { FLOW.five = false; flowUntry(); }));
  // from the Studies menu's panels
  const add = (src) => { const b = flowEl('button', { type: 'button', className: 'flow-add', textContent: 'Add alert…' }); b.onclick = () => { openSt(false); openAlertDialog({ src }); }; return b; };
  $('#fp-set').before(add('f:stack'));
  document.querySelector('#st-panels .stp[data-p="big"] .row').append(flowEl('span', { className: 'grow' }), add('f:big'));
  // the switch at the foot of the Alerts tab
  const box = flowEl('input', { type: 'checkbox', id: 'flow-tags', checked: flowTags() });
  box.onchange = () => { local.set('flowTags', box.checked ? '1' : '0'); FLOW.prim.update(); };
  $('#tab-alerts').append(flowEl('label', { className: 'chk flow-tags' }, box, ' Mark order flow alerts on the chart'));
  // on the chart
  const x = flowEl('button', { type: 'button', textContent: '✕' });
  x.setAttribute('aria-label', 'Take these marks off the chart');
  x.onclick = () => flowTried(null);
  FLOW.pill = flowEl('div', { id: 'flow-pill', hidden: true }, flowEl('span'), x);
  FLOW.tip = flowEl('div', { id: 'flow-tip', hidden: true });
  $('#chart-wrap').append(FLOW.pill, FLOW.tip);
  FLOW.prim = flowPrim();
  candles.attachPrimitive(FLOW.prim);
  chart.subscribeCrosshairMove(flowGuard('the pointer', flowTip));
  chart.subscribeClick(flowGuard('a tap', flowTap));
  const tick = flowGuard('a pass', flowTick);
  setInterval(tick, 1000);
  document.addEventListener('visibilitychange', () => tick(true));
  window.addEventListener('resize', flowGuard('the pill', flowPill));
  if (TK_CELL !== null) window.addEventListener('message', flowGuard("a layout's Try it", (e) => {   // tried in the page around the charts, for the one last clicked
    if (e.origin === location.origin && e.data?.tk && e.data.type === 'flowtried' && e.data.t?.sym === S.symbol) flowTried(e.data.t);
  }));
  // the conditions, before the indicators' groups: last, so that none is offered when something above failed
  const group = flowEl('optgroup', { label: 'Order flow' }, ...Object.entries(FLOW.types).map(([k, t]) => new Option(t.name, `f:${k}`)));
  $('#al-src').insertBefore(group, $('#al-src').querySelector('optgroup[label^="Indicators"]'));
  FLOW.ready = true;
}
