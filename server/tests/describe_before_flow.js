// web/app.js describe() and trigText() as they were before order flow alerts came (e2fe305), word for word, on stand-ins
// for what they use: test_flow_alerts.py runs an order flow alert's params through them, as the page of a server gone
// back to that version would. Never change the part below the line.
const S = { symbol: 'ES', holidays: {}, instruments: {} };
const fmtSym = (s, v) => String(v), OPS = {}, CHANNEL = new Set(), IX_PAIRS = {}, ax = { full: { format: String } }, zs = () => 'CT';
const indLineName = String, indChanName = String, studyName = String, ifRowsText = String, drawingLinePrice = () => null;
// ---------------------------------------------------------------------------------------------------------------------------
function describe(a) {
  const p = a.params, f = (v) => fmtSym(a.symbol, v), tol = p.tolerance_ticks ? ` ±${p.tolerance_ticks}t` : '';
  let what;
  if (a.kind === 'ind') what = `${indLineName(p.a)} ${OPS[p.direction] || p.direction} ${p.c ? indChanName(p) : indLineName(p.b)} on ${p.spec}${p.rth ? ' RTH' : ''}${p.on === 'close' ? ' bar close' : ''}`;
  else if (a.kind === 'price') what = CHANNEL.has(p.direction) ? `${OPS[p.direction]} ${f(p.price)} – ${f(p.price2)}` : `${OPS[p.direction] || p.direction} ${f(p.price)}`;
  else if (a.kind === 'study') what = `touches ${studyName(p)}${tol}`;
  else if (a.kind === 'ifthen') what = `If/Then plan: ${ifRowsText(a.symbol, p.rows)}${tol}`;
  else if (a.kind === 'lvidx') what = `touches ${p.future} levels on ${IX_PAIRS[p.future]?.index || a.symbol}${p.prov === false ? ' from 08:31 CT' : ''}${tol}`;
  else if (a.kind === 'line') {
    const kind = { hline: 'line', hray: 'ray', trend: 'trend line' }[p.type] || 'line';
    const now = drawingLinePrice(p, Date.now(), S.holidays, S.instruments[a.symbol]?.calendar || 'equity');   // the server's level
    what = `${OPS[p.direction] || p.direction} drawn ${kind}${now != null ? ` (now ${f(now)})` : ''}`;
  } else what = `touches ${p.levels === 'all' ? 'Daily levels' : p.levels.join(', ')}${tol}`;
  const rearm = a.repeat && REARMS.has(a.kind) ? `re-arms ${ticksText(p.rearm_ticks ?? 8)} away` : '';
  const details = [trigText(a), rearm, p.expires ? `until ${ax.full.format(p.expires)} ${zs(p.expires)}` : 'open-ended', a.note,
    p.ibkr ? 'app notifications and private Discord only (set on Interactive Brokers data)' : ''].filter(Boolean);
  return [`${a.symbol} ${what}`, details.join(' · ')];
}
// How often an alert fires (Alert.repeat, params.every_min), as the Alerts tab writes it: Only once, Every time (Once a
// bar for an indicator), Once every 5 min.
const REARMS = new Set(['level', 'study', 'ifthen', 'lvidx']);   // the kinds that re-arm by distance (params.rearm_ticks)
const ticksText = (n) => `${n} tick${n === 1 ? '' : 's'}`;
const everyText = (n) => (n === 1 ? 'Once a minute' : n === 60 ? 'Once an hour' : n === 1440 ? 'Once a day' : `Once every ${n} min`);
function trigText(a) {
  const n = a.repeat ? a.params.every_min : 0;
  if (!a.repeat) return 'Only once';
  if (a.kind === 'ind') return n ? `Once a bar, at most ${everyText(n).toLowerCase()}` : 'Once a bar';
  return n ? everyText(n) : 'Every time';
}
