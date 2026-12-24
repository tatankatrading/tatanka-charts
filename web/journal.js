/* The Journal: your trades and what they say. Every number is the server's (server/chartsrv/journal_report.py); this file
   asks and draws. Three places: the Journal tab (the summary, the equity curve, a bar per day, the list), the full journal
   (a view filling the window: trades at levels, breakdowns, every trade) and the trade sheet (one trade: its picture, the
   level it was taken at, tags, a note, the next one). Loaded after app.js, whose chart, dialogs and helpers it uses.

   Live and practice trades (bar replay) are two sources, never in one number: each has its own period (kept on this
   device) and its own choice of accounts (kept on the server). Every other filter is one list, JR.only, of what the
   server calls dim:id (tod:0900, side:long, tag:News, day:2026-12-18), shown as chips and forgotten on a reload.

   "Show on chart" draws one trade, live or practice, in or out of a replay: its entry, exit and its own level (the
   daily levels on the chart are today's on every day). In a replay nothing at or after its clock is drawn. Text that
   people typed (tags, notes, account names) goes on the page as text only. */
'use strict';

const JR = { src: 'live', only: [], view: null, settings: null, data: null, asked: '', want: 0, page: Math.random().toString(36).slice(2, 10),
  full: false, sheet: null, mark: null, back: null, hover: null, dayHover: null, pics: new Map() };
const JR_RANGES = [['today', 'Today'], ['week', 'This week'], ['month', 'This month'], ['7', '7 days'], ['30', '30 days'], ['90', '90 days'],
  ['365', '1 year'], ['all', 'All'], ['custom', 'Dates…']];
const JR_GAP_MS = 5000;   // between two asks that nobody clicked for: an algorithm's fills come many a second
const JR_MORE = 200, JR_DAY_PX = 3;
const JR_WHY = { none: 'no levels kept that day', early: "that day's levels were not out yet", position: 'the entry was before the app knew of it',
  data: 'no stored 1-minute bars at the entry', contract: "another contract month than the chart's", range: 'too few stored days for an average range',
  error: "it could not be matched (the server's log says why)" };
const JR_WHY_SHORT = { none: 'none kept that day', early: 'not out yet', position: 'entry not seen by the app', data: 'no stored bars', contract: 'another contract month',
  range: 'too few stored days', error: 'not matched' };
const jrEl = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null)); return e; };

// ---- words and numbers -------------------------------------------------------------------------------------------------
const jrDayFmt = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' });
const jrDayYear = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
// A date as the server gives it ("2026-12-18"): "Dec 18", with its year when it is not this one's
function jrDate(iso, now = Date.now()) {
  if (!iso) return 'n/a';
  return (iso.slice(0, 4) === new Date(now).toISOString().slice(0, 4) ? jrDayFmt : jrDayYear).format(Date.parse(`${iso}T00:00Z`));
}
const jrSign = (v) => (v < 0 ? '−' : v > 0 ? '+' : '');
const jrMoney = (v) => (v == null ? 'n/a' : money(v));
// An average or an interval's end: whole dollars, cents under $10 (a micro's)
const jrShort = (v) => (v == null ? 'n/a' : `${jrSign(Math.abs(v) < 0.005 ? 0 : v)}$${Math.abs(v) < 9.995 ? Math.abs(v).toFixed(2) : Math.round(Math.abs(v)).toLocaleString('en-US')}`);
const jrSpan = (g) => (g.lo == null ? '' : `${jrShort(g.lo)} to ${jrShort(g.hi)}`);
const jrClass = (v) => (v > 0 ? 'win' : v < 0 ? 'loss' : '');
const jrDec = (t) => S.instruments[tradeChart(t.symbol)]?.decimals ?? 2;
const jrPx = (t, v) => (v == null ? '…' : v.toFixed(jrDec(t)));
const jrWhen = (ms) => `${ax.day.format(ms)} ${ax.hm.format(ms)}`;   // in the zone picked at the clock, as every time in the app
// A line of words and amounts as nodes: an amount is never broken after its sign
const jrNb = (text) => text.split(' ').flatMap((w, i) => [...(i ? [' '] : []), /^[−+]./.test(w) ? jrEl('i', { className: 'nb', textContent: w }) : w]);
// Dollars beside a curve: thousands and millions from $100,000 on, so they fit there
const jrAxis = (v) => { const a = Math.abs(v), f = (x, d) => String(Number(x.toFixed(d))); return a < 99_999.5 ? (v ? jrShort(v) : '$0') : `${jrSign(v)}$${a < 999_950 ? `${f(a / 1e3, 1)}k` : `${f(a / 1e6, 2)}M`}`; };
const jrWhy = (e) => e.replace(/^Not saved: /, '');   // the server's own words say it too
const jrPl = (n, one, many = `${one}s`) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`;
function jrHeld(ms) {
  if (ms == null) return 'n/a';
  const s = Math.round(ms / 1000), m = Math.floor(s / 60), h = Math.floor(m / 60);
  return s < 60 ? `${s} s` : m < 60 ? `${m} min` : h < 24 ? `${h} h${m % 60 ? ` ${m % 60} min` : ''}` : `${Math.floor(h / 24)} d ${h % 24} h`;
}
const JR_ACT = { fade: 'fade', with: 'with the break', unclear: 'unclear' };
// A trade's level in a few words: "S1 fade 1.25", "S1 reaction, fade 2.50", "not at a level (P, 9.50 away)"
function jrLevelText(t) {
  const lv = t.lv || {}, d = lv.dist == null ? '' : Math.abs(lv.dist).toFixed(jrDec(t));
  if (lv.state === 'touch') return `${lv.name} ${JR_ACT[lv.act]} ${d}`;
  if (lv.state === 'after') return `${lv.name} reaction, ${JR_ACT[lv.act]} ${d}`;
  return lv.state === 'away' ? `not at a level (${lv.name}, ${d} away)` : 'no levels known';
}
const JR_PRIOR = { high: 'high', low: 'low', close: 'close' };
const jrList = (a) => (a.length < 2 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a.at(-1)}`);
// ...and in full, for the trade sheet
function jrLevelLines(t) {
  const lv = t.lv || {}, f = (v) => v.toFixed(jrDec(t));
  if (!lv.state || lv.state === 'none') return [`No levels known: ${JR_WHY[lv.why] || lv.why || 'not matched'}.`];
  const at = `${lv.name} ${f(lv.price)}`, d = `${lv.dist ? `${f(Math.abs(lv.dist))} ${lv.dist > 0 ? 'above' : 'below'}` : 'right at it'}, ${lv.pct.toFixed(1)}% of the average day`;
  const known = lv.seen ? [`Levels known since ${jrWhen(lv.seen)}.`] : [];
  if (lv.state === 'away') return [`Not at a level: the nearest is ${at}, ${f(Math.abs(lv.dist))} away.`, ...known];
  const out = [lv.state === 'touch' ? `At the touch of ${at}: ${d}.` : `After the reaction at ${at}: entry ${d}. Price touched it at ${ax.hm.format(lv.touched)}.`];
  out.push(!lv.from ? 'Not clear which side price came from.' : `Price came from ${lv.from}: ${lv.act === 'fade' ? 'a fade' : 'with the break'}.`);
  if (lv.on == null) out.push("The prior day's levels are not known here.");
  else out.push(lv.on.length ? `${lv.name} sits on the prior day's ${jrList(lv.on.map(([k]) => JR_PRIOR[k] || k))}.` : `${lv.name} is on no level of the prior day.`);
  return [...out, ...known];
}
// What a difference between two groups says. a, b: how each is named ("at a level", "not"); lead: the sentence's subject.
function jrDiffText(d, lead, a, b, unit) {
  if (d.why === 'few') return `Too few to compare yet: ${d.a} ${a}, ${d.b} ${b} (30 entries needed in each).`;
  if (d.why === 'days') return `Too few days to compare yet: ${a} ${d.da}, ${b} ${d.db} (5 needed in each).`;
  const say = `${jrShort(d.d)} a ${unit} (95%: ${jrSpan(d)})`;
  return d.lo > 0 ? `${lead} did better: ${say}.` : d.hi < 0 ? `${lead} did worse: ${say}.` : `No clear difference: ${say}.`;
}
// Why an average has no interval, or what it is
function jrSpanTitle(g) {
  if (g.why === 'few') return 'Under 30 entries: too few to trust';
  return g.why === 'days' ? '30 or more entries, but on under 5 days: no interval yet' : `95% interval, by day: ${jrSpan(g)}`;
}
// The line under the account button: which accounts are together, or left out though they traded; more than three by their
// number (title: all of them by name). gold: days already seen
function jrAcctLine(accounts, src) {
  const n = (a) => `${a.name} (${a.trades})`, traded = accounts.filter((a) => a.trades), plain = traded.filter((a) => !a.seen), out = plain.filter((a) => !a.on), on = plain.filter((a) => a.on);
  const say = (long) => (out.length ? [`Left out: ${long || out.length < 4 ? out.map(n).join(', ') : `${out.length} accounts`}`] : on.length > 1 ? [`${on.length} accounts together${long || on.length < 4 ? `: ${on.map(n).join(', ')}` : ''}`] : []);
  const parts = say(false);
  const seen = traded.filter((a) => a.seen), k = (f) => seen.filter(f).reduce((s, a) => s + a.trades, 0), sum = seen.filter((a) => !a.on).reduce((s, a) => s + a.net, 0);
  const left = k((a) => !a.on), kept = k((a) => a.on);
  if (src === 'practice' && left) parts.push(`Left out: ${jrPl(left, 'trade')} on days already seen, ${jrMoney(sum)}`);
  if (src === 'practice' && kept) parts.push(`With ${jrPl(kept, 'trade')} on days you had already seen`);
  return { text: parts.join(' · '), title: say(true)[0] || '', gold: src === 'practice' && kept > 0 };
}

// ---- the view (this device) and what is asked ----------------------------------------------------------------------------
const jrDatesOk = (a, b) => a >= '1971' && a <= b && b < '2100';   // both there and in order (a year half typed: 0002)
function jrViewClean(raw) {
  let v = null;
  try { v = JSON.parse(raw); } catch { /* the start */ }
  const day = (x) => (/^\d{4}-\d\d-\d\d$/.test(x || '') ? x : '');
  const period = (o, start) => {
    const p = { range: JR_RANGES.some(([id]) => id === o?.range) ? o.range : start, from: day(o?.from), to: day(o?.to) };
    return p.range === 'custom' && !jrDatesOk(p.from, p.to) ? { ...p, range: start } : p;
  };
  return { live: period(v?.live, '30'), practice: period(v?.practice, 'all'), unit: v?.unit === 'contract' ? 'contract' : 'trade',
    bar: ['avg', 'net', 'win'].includes(v?.bar) ? v.bar : 'avg', by: v?.by === 'day' ? 'day' : 'trade' };
}
JR.view = jrViewClean(local.get('jrView', ''));
const jrKeep = () => local.set('jrView', JSON.stringify(JR.view, (k, v) => (k === 'typed' ? undefined : v)));
const jrSymTick = () => $('#jr-sym').checked;
// The accounts counted: a chip's (this look only) stands in for the saved choice; null: all of them
const jrChips = (dim) => JR.only.filter((x) => x.id.startsWith(`${dim}:`)).map((x) => x.id.slice(dim.length + 1));
const jrChosen = () => { const c = jrChips('account'); return c.length ? c : JR.settings?.accounts?.[JR.src] || null; };
function jrOnly() {
  const sym = jrSymTick() && !jrChips('symbol').length ? fillSyms().map((s) => `symbol:${s}`) : [];   // the chart's, and its micros' where it shows them
  return [...JR.only.filter((x) => !x.id.startsWith('account:')).map((x) => x.id), ...sym, ...(jrChosen() || []).map((a) => `account:${a}`)];
}
function jrQuery(o = {}) {
  const p = JR.view[JR.src], q = new URLSearchParams({ source: JR.src, range: p.range, unit: JR.view.unit, ...o });
  if (p.range === 'custom') { q.set('from', p.from); q.set('to', p.to); }
  for (const f of jrOnly()) q.append('only', f);
  return q.toString();
}
const jrChunk = () => (phoneLayout() ? 100 : 300);

// ---- asking ------------------------------------------------------------------------------------------------------------------
let jrReq = 0, jrAskedAt = 0, jrSoonT = 0, jrStop = null;
async function journalLoad() {
  if (!journalOpen()) return;
  const id = ++jrReq;   // only the newest request's answer is shown: a longer period's comes later
  clearTimeout(jrSoonT);
  jrSoonT = 0;
  jrAskedAt = Date.now();
  $('#jr-sym-name').textContent = S.symbol;
  jrSync();
  const wait = setTimeout(() => { if (id === jrReq) jrBusy(true); }, 300);
  jrStop?.abort();   // the ask before this one: the server makes its answers one at a time, and would keep this one waiting for it
  const stop = jrStop = new AbortController();
  let j, n;
  try {
    if (!JR.settings) {
      const s = await api('GET', '/api/journal/settings');
      JR.settings ||= await jrOldAccount(s);
      if (id !== jrReq) return;
    }
    JR.asked = JSON.stringify(jrChosen());
    n = jrSaveN;
    j = await api('GET', `/api/journal/report?${jrQuery({ view: JR.full ? 'full' : 'tab', limit: Math.max(JR.want, jrChunk()) })}`, undefined, { signal: stop.signal });
  } catch (e) {
    if (id === jrReq) jrFailed(e.message);
    return;
  } finally {
    clearTimeout(wait);
    if (id === jrReq) jrBusy(false);
  }
  if (id !== jrReq) return;
  JR.settings = j.settings;   // as they are now: another device can have changed them
  const saved = j.settings.accounts[JR.src];
  if (saved && j.accounts.length && !saved.some((a) => j.accounts.some((x) => x.name === a))) JR.settings.accounts[JR.src] = null;   // none of them is there any more: all
  if (JSON.stringify(jrChosen()) !== JR.asked) { journalLoad(); return; }   // other accounts chosen than asked for
  j.asked = JR.src;
  jrLaySaved(j.trades, n);
  for (const [k, x] of jrSaved) if (x.n <= n) jrSaved.delete(k);   // in every answer from here on
  JR.data = j;
  JR.want = j.trades.length;
  jrRespell();
  jrFailed('');
  jrRender();
}
// Once: the account the tab was on before accounts were chosen on the server
async function jrOldAccount(s) {
  const old = local.get('jrAcct', '');
  if (!old || s.chosen.includes('live')) return s;
  try { return await api('PUT', '/api/journal/settings', { accounts: { live: [old] }, page: JR.page }); } catch { return s; }
}
// For what nobody clicked (fills, another page's tags): at most every JR_GAP_MS, and always once after the last
function journalSoon() {
  if (!journalOpen() || jrSoonT) return;
  const left = jrAskedAt + JR_GAP_MS - Date.now();
  if (left <= 0) journalLoad();
  else jrSoonT = setTimeout(() => { jrSoonT = 0; journalLoad(); }, left);
}
function journalHeard(m) {   // tags, notes, settings (source null) or practice trades changed: not this page's own, nor the other source's
  if (m.page !== JR.page && (!m.source || m.source === JR.src)) journalSoon();
}
// Something picked here: from the top of the list again
function jrGo() {
  JR.want = 0;
  JR.hover = JR.dayHover = null;
  jrScroller(false).scrollTop = 0;
  journalLoad();
}
let jrMoreP = null;
function jrMore() {   // the next part of the list; true when there was one
  jrMoreP ||= (async () => {
    const id = jrReq, d = JR.data, n = jrSaveN;
    try {
      const j = await api('GET', `/api/journal/report?${jrQuery({ limit: JR_MORE, offset: d.trades.length })}`);
      if (id !== jrReq || d !== JR.data) return false;
      const have = new Set(d.trades.map(jrId)), more = j.trades.filter((t) => !have.has(jrId(t)));
      jrLaySaved(more, n);
      d.trades.push(...more);
      d.total = j.total;
      JR.want = d.trades.length;
      jrLists();
      return more.length > 0;
    } catch (e) { fail(e); return false; } finally { jrMoreP = null; }
  })();
  return jrMoreP;
}
const jrId = (t) => `${t.account}\n${t.key}`;
const jrHosts = () => [$('#tab-journal'), $('#jr-full')];
const jrScroller = (full = JR.full) => (full ? $('#jr-full .jr-body') : innerWidth <= 760 ? $('#tab-journal') : $('#tab-journal .jr-scroll'));   // (a phone scrolls the whole tab: journal.css)
const jrBusy = (on) => jrHosts().forEach((h) => h.classList.toggle('wait', on));
// Said under the controls, over numbers that are not what is asked for there: they stay, faint, until an answer comes ('')
function jrFailed(why) {
  for (const h of jrHosts()) {
    const box = h.querySelector('.jr-fail');
    h.classList.toggle('old', !!why);
    box.hidden = !why;
    box.replaceChildren(...(why ? [jrEl('p', {}, `The journal could not be read: ${why}`, ...($('#jr-stats').children.length ? [jrEl('small', { textContent: 'What is below is from before.' })] : [])),
      jrEl('button', { type: 'button', textContent: 'Try again', onclick: () => journalLoad() })] : []));
  }
}

// ---- filters --------------------------------------------------------------------------------------------------------------------
const JR_CHIP = { prior: (l) => `On a prior-day level: ${l.toLowerCase()}`, which: (l) => `Prior day's ${JR_PRIOR[l.toLowerCase()] || l}`, size: (l) => `Size ${l.toLowerCase()}`,
  hold: (l) => `Held ${l.toLowerCase()}`, dist: (l) => `Distance ${l.toLowerCase()}`, act: (l) => (l === 'Unclear' ? 'Side unclear' : l) };
function jrPick(dim, id, label, alone = false) {   // a second pick lets it go; alone: in place of the others of its dim
  const full = `${dim}:${id}`, had = JR.only.some((x) => x.id === full);
  JR.only = JR.only.filter((x) => x.id !== full && !(alone && x.id.startsWith(`${dim}:`)));
  if (!had) JR.only.push({ id: full, label: (JR_CHIP[dim] || String)(label) });
  jrGo();
}
// A tag is the same one in any capitals, and the quick list can give it others while its chip is on: the chip takes the ones it
// has now, so that its row and its box know they are on
const jrTagNames = () => [...new Set([...(JR.settings?.tags || []).map((t) => t.name), ...(JR.data?.tags || [])])];
function jrRespell() {
  const names = jrTagNames();
  JR.only = JR.only.map((x) => { const n = x.id.startsWith('tag:') && names.find((t) => `tag:${t}`.toLowerCase() === x.id.toLowerCase()); return n ? { id: `tag:${n}`, label: n } : x; });
}
function jrClear() { JR.only = []; $('#jr-sym').checked = false; jrGo(); }
function jrSource(src, only = []) {
  if (src !== JR.src) { JR.data = null; $('#jr-list').replaceChildren(); $('#jr-stats').replaceChildren(); }
  JR.src = src;
  JR.only = only;
}
async function jrPutSettings(patch) {   // saved, and what the server made of it; throws its words
  JR.settings = await api('PUT', '/api/journal/settings', { ...patch, page: JR.page });
}
// The accounts ticked: null, or a list; saved for this source on the server, so on every device
let jrAcctQ = Promise.resolve();
function jrSetAccounts(names) {
  JR.only = JR.only.filter((x) => !x.id.startsWith('account:'));
  const src = JR.src;
  JR.settings = { ...JR.settings, accounts: { ...JR.settings.accounts, [src]: names } };
  jrAcctQ = jrAcctQ.then(() => api('PUT', '/api/journal/settings', { accounts: { [src]: names }, page: JR.page })).catch(fail);   // one at a time, the last one stands
  jrAcctQ.then(() => jrGo());
}
// What ticking an account's box makes of the choice (accounts: the server's list)
function jrTick(accounts, chosen, name) {
  const base = accounts.filter((a) => !a.seen).map((a) => a.name), now = chosen ? accounts.map((a) => a.name).filter((n) => chosen.includes(n)) : base;
  const next = now.includes(name) ? now.filter((n) => n !== name) : accounts.map((a) => a.name).filter((n) => n === name || now.includes(n));
  return !next.length || (next.length === base.length && base.every((n) => next.includes(n))) ? null : next;
}

// The menus with boxes (accounts, symbols, sides, tags): they stay open while ticking
const jrMenu = jrEl('div', { id: 'jr-menu', hidden: true });
jrMenu.setAttribute('role', 'dialog');
document.body.append(jrMenu);
let jrMenuFor = null;
function jrMenuClose() { const b = jrMenuFor; jrMenu.hidden = true; jrMenuFor = null; b?.setAttribute('aria-expanded', 'false'); }
function jrMenuOpen(btn, label, render) {
  if (jrMenuFor === btn) { jrMenuClose(); return; }
  jrMenuClose();
  jrMenuFor = btn;
  btn.setAttribute('aria-expanded', 'true');
  jrMenu.setAttribute('aria-label', label);
  jrMenu.render = () => { const at = document.activeElement?.dataset?.k; jrMenu.replaceChildren(...render()); if (at != null) [...jrMenu.querySelectorAll('[data-k]')].find((x) => x.dataset.k === at)?.focus(); };
  jrMenu.render();
  jrMenu.hidden = false;
  const r = btn.getBoundingClientRect(), m = jrMenu.getBoundingClientRect();
  jrMenu.style.left = `${Math.max(6, Math.min(r.left, innerWidth - m.width - 6))}px`;
  const under = innerHeight - r.bottom - 10, up = under < Math.min(m.height, 220) && r.top > under;
  Object.assign(jrMenu.style, up ? { top: '', bottom: `${innerHeight - r.top + 4}px`, maxHeight: `${r.top - 10}px` } : { bottom: '', top: `${r.bottom + 4}px`, maxHeight: `${under}px` });
  jrMenu.querySelector('input')?.focus({ preventScroll: true });
}
let jrShutBy = false;   // a finger's tap outside only closes it: the click that follows would press what is under it, seen or not
document.addEventListener('pointerdown', (e) => {
  jrShutBy = false;
  if (jrMenuFor && !jrMenu.contains(e.target) && !jrMenuFor.contains(e.target)) { jrMenuClose(); jrShutBy = e.pointerType === 'touch'; }
}, true);
document.addEventListener('pointercancel', () => { jrShutBy = false; }, true);   // it scrolled: no click comes
document.addEventListener('click', (e) => { if (jrShutBy) { jrShutBy = false; e.stopPropagation(); e.preventDefault(); } }, true);
const jrKeyed = (k, e) => { e.dataset.k = k; return e; };   // the menu drawn again keeps the focus on the same one
function jrBox(key, checked, label, note, onchange, extra) {
  const box = jrKeyed(key, jrEl('input', { type: 'checkbox', checked, onchange }));
  return jrEl('div', { className: 'jr-tick' }, jrEl('label', {}, box, jrEl('span', { className: 'nm', textContent: label }), jrEl('small', { textContent: note })), extra);
}
function jrAccountsMenu(btn) {
  jrMenuOpen(btn, 'Accounts', () => {
    const accounts = JR.data?.accounts || [], chosen = jrChosen(), base = accounts.filter((a) => !a.seen), seen = accounts.filter((a) => a.seen);
    const row = (a) => jrBox(a.name, chosen ? chosen.includes(a.name) : !a.seen, a.name, a.trades.toLocaleString('en-US'), () => { jrSetAccounts(jrTick(accounts, chosen, a.name)); jrMenu.render(); },
      jrKeyed(`only ${a.name}`, jrEl('button', { type: 'button', className: 'link', textContent: 'only', title: `Only ${a.name}`, onclick: () => { jrSetAccounts([a.name]); jrMenu.render(); } })));
    return [jrBox('', !chosen, 'All accounts', 'later ones too', () => { jrSetAccounts(null); jrMenu.render(); }), jrEl('hr'), ...base.map(row),
      ...(seen.length ? [jrEl('p', { className: 'jr-cap', textContent: 'Days you had already seen, kept apart' }), ...seen.map(row)] : []),
      jrEl('p', { className: 'jr-cap', textContent: accounts.length ? 'The number: closed trades in this period.' : 'No accounts yet.' })];
  });
}
const JR_MENUS = { symbol: ['Symbol', () => (JR.data?.symbols || []).map((s) => [s, s])], side: ['Side', () => [['long', 'Long'], ['short', 'Short']]],
  tag: ['Tag', () => jrTagNames().map((t) => [t, t]).concat([['', 'No tag']])] };
function jrFilterMenu(btn, dim) {
  jrMenuOpen(btn, JR_MENUS[dim][0], () => {
    const on = jrChips(dim).concat(dim === 'symbol' && jrSymTick() && !jrChips(dim).length ? fillSyms() : []), rows = JR_MENUS[dim][1]();
    return rows.length ? rows.map(([id, label]) => jrBox(id, on.includes(id), label, '', () => {
      if (dim === 'symbol' && jrSymTick()) {   // the chart's symbol, and its micros that traded, as filters of their own
        $('#jr-sym').checked = false;
        const had = fillSyms().filter((s) => s === S.symbol || JR.data?.symbols?.includes(s));
        JR.only.push(...had.filter((s) => s !== id).map((s) => ({ id: `symbol:${s}`, label: s })));
        if (had.includes(id)) { jrGo(); jrMenu.render(); return; }
      }
      jrPick(dim, id, label);
      jrMenu.render();
    })) : [jrEl('p', { className: 'jr-cap', textContent: 'None in this period.' })];
  });
}

// ---- the controls on top, the same in the tab and in the full view -------------------------------------------------------------
function jrWire(host) {
  const on = (sel, ev, fn) => host.querySelectorAll(sel).forEach((e) => { e[ev] = () => fn(e); });
  host.querySelector('.jr-range').replaceChildren(...JR_RANGES.map(([v, t]) => new Option(t, v)));
  on('.jr-src button', 'onclick', (b) => { if (b.dataset.v !== JR.src) { jrSource(b.dataset.v); jrGo(); } });
  on('.jr-range', 'onchange', (e) => {
    const p = JR.view[JR.src];
    delete p.typed;
    if (e.value === 'custom' && !(p.from && p.to)) { p.asking = true; p.from ||= JR.data?.from || ''; p.to ||= JR.data?.to || ''; jrSync(); host.querySelector('.jr-from').focus(); if (!(p.from && p.to)) return; }
    p.asking = false;
    p.range = e.value;
    jrKeep(); jrGo();
  });
  on('.jr-from, .jr-to', 'onchange', () => {
    const p = JR.view[JR.src], [from, to] = ['.jr-from', '.jr-to'].map((q) => host.querySelector(q).value);
    if (!jrDatesOk(from, to)) { p.typed = { from, to }; jrSync(); return; }   // not a period yet: said under them, and the one shown stays
    delete p.typed;
    Object.assign(p, { from, to, range: 'custom', asking: false });
    jrKeep(); jrGo();
  });
  on('.jr-acct', 'onclick', jrAccountsMenu);
  on('.jr-line', 'onclick', () => jrAccountsMenu(host.querySelector('.jr-acct')));
  on('.jr-by button', 'onclick', (b) => { JR.view.by = b.dataset.v; JR.hover = null; jrKeep(); jrRender(); });
  on('.jr-csv', 'onclick', jrCsv);
}
function jrSync() {   // what every control shows now
  const p = JR.view[JR.src], practice = JR.src === 'practice', chosen = jrChosen(), acct = !chosen ? 'All accounts' : chosen.length === 1 ? chosen[0] : `${chosen.length} accounts`;
  const seg = (h, cls, v) => h.querySelectorAll(`${cls} button`).forEach((b) => { b.classList.toggle('on', b.dataset.v === v); b.setAttribute('aria-pressed', String(b.dataset.v === v)); });
  const line = JR.data ? jrAcctLine(JR.data.accounts, JR.src) : { text: '' }, at = p.typed || p;
  for (const h of jrHosts()) {
    h.classList.toggle('practice', practice);
    seg(h, '.jr-src', JR.src);
    seg(h, '.jr-by', JR.view.by);
    seg(h, '.jr-unit', JR.view.unit);
    seg(h, '.jr-meas', JR.view.bar);
    h.querySelector('.jr-badge').hidden = !practice;
    const sel = h.querySelector('.jr-range');
    sel.value = p.asking ? 'custom' : p.range;
    sel.title = practice ? 'When you practiced it, not the date replayed' : 'By the trade date a trade closed on (17:00 CT starts the next)';
    const dates = h.querySelector('.jr-dates');
    dates.hidden = sel.value !== 'custom';
    dates.classList.toggle('bad', !!p.typed && !!at.from && !!at.to);
    h.querySelector('.jr-dwhy').textContent = !p.typed ? '' : at.from && at.to && at.from > at.to ? 'From is after To: change one of them.' : 'Pick both dates.';
    if (document.activeElement !== h.querySelector('.jr-from')) h.querySelector('.jr-from').value = at.from;
    if (document.activeElement !== h.querySelector('.jr-to')) h.querySelector('.jr-to').value = at.to;
    h.querySelector('.jr-acct').textContent = acct;
    const l = h.querySelector('.jr-line');
    l.textContent = line.text;
    l.title = `${line.title && line.title !== line.text ? `${line.title}\n` : ''}Choose accounts`;
    l.hidden = !line.text;
    l.classList.toggle('gold', !!line.gold);
    const chips = h.querySelector('.jr-chips'), all = [...JR.only];
    if (h.id === 'jr-full' && jrSymTick() && !jrChips('symbol').length) all.unshift({ id: '', label: S.symbol });
    chips.hidden = !all.length;
    chips.replaceChildren(...all.map((x) => jrEl('button', { type: 'button', className: 'jr-chip', title: 'Take this filter off', onclick: () => {
      if (x.id) JR.only = JR.only.filter((y) => y.id !== x.id); else $('#jr-sym').checked = false;
      jrGo();
    } }, jrEl('i', { textContent: '✕' }), ` ${x.label}`)), ...(all.length ? [jrEl('button', { type: 'button', className: 'link', textContent: 'Clear', title: 'Take every filter off', onclick: jrClear })] : []));
  }
  $('#tab-journal .jr-note').textContent = `${practice ? 'Your trades in bar replay.' : 'From your NinjaTrader fills, sent by the add-on (read-only).'} A trade runs flat to flat; P&L after commissions${JR.data?.summary.bare ? ' (some of these fills came with none)' : ''}; MAE/MFE from 1-minute bars.`;
  if (typeof jigsawJournal === 'function') for (const h of jrHosts()) jigsawJournal(h, practice ? null : JR.data?.jigsaw);   // jigsaw.js: its line and the foot
  jrFullButtons();
}

// ---- drawing: the parts both views use ----------------------------------------------------------------------------------------------
function jrCanvas(cv) {   // its context at the screen's own pixels, cleared; null while it has no width (hidden)
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!W || !H) return null;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  return { ctx, W, H };
}
const jrBare = (s) => (!s.bare ? 'Every number is after commissions.' : s.bare === s.trades ? 'No commission came with these fills: every number is before commissions.'
  : `No commission came with the fills of ${s.bare.toLocaleString('en-US')} of these ${s.trades.toLocaleString('en-US')} trades: those are before commissions.`);
const jrUnit = () => (JR.view.unit === 'contract' ? 'contract' : 'trade');
function jrCells(s, full) {
  const un = JR.view.unit === 'contract' ? ' a contract' : '', c = (label, v, o = {}) => jrEl('div', { title: o.title || '' }, jrEl('small', { textContent: label }),
    jrEl('b', { className: o.cls || '' }, v, ...(o.few ? [jrEl('em', { className: 'few', textContent: 'few' })] : [])), ...(o.sub ? [jrEl('span', {}, ...jrNb(o.sub))] : []));
  const dd = s.drawdown, trades = `${s.trades.toLocaleString('en-US')}${s.open ? ` +${s.open} open` : ''}`;
  const fell = dd.max ? `${dd.from ? jrDate(dd.from) : 'the start'} to ${jrDate(dd.to)}, ${dd.back ? `back ${jrDate(dd.back)}` : 'not back yet'}` : '';
  const cells = {
    net: c('Net P&L', s.trades ? jrMoney(s.net) : 'n/a', { cls: jrClass(s.net), title: s.bare ? jrBare(s) : `After ${jrMoney(s.commission).replace('+', '')} of commissions` }),
    trades: c('Trades', trades, { few: s.trades > 0 && s.few, sub: [s.entries !== s.trades && jrPl(s.entries, 'entry', 'entries'), s.unseen && `${s.unseen} exit unseen, not counted`].filter(Boolean).join(' · '),
      title: s.entries !== s.trades ? 'One decision sent to several accounts within 5 seconds is one entry' : s.few ? 'Under 30 entries: too few to trust' : '' }),
    win: c('Win rate', s.win_rate == null ? 'n/a' : `${s.win_rate.toFixed(0)}%`, { title: `${jrPl(s.wins, 'win')}, ${jrPl(s.losses, 'loss', 'losses')}${s.scratch ? `, ${jrPl(s.scratch, 'scratch', 'scratches')}` : ''}` }),
    avg: c(`Average${un || (full ? ' (expectancy)' : '')}`, jrMoney(s.avg), { cls: jrClass(s.avg), sub: [jrSpan(s), full && s.of_loss != null && `${jrSign(s.of_loss)}${Math.abs(s.of_loss).toFixed(2)} of an average loss`].filter(Boolean).join(' · '),
      title: s.trades ? `Win rate x average win less loss rate x average loss. ${jrSpanTitle(s)}` : '' }),
    aw: c(`Avg win${un}`, jrMoney(s.avg_win)), al: c(`Avg loss${un}`, jrMoney(s.avg_loss)),
    pf: c('Profit factor', s.profit_factor == null ? 'n/a' : s.profit_factor.toFixed(2), { title: 'All wins over all losses' }),
    dd: c('Max drawdown', dd.max ? jrMoney(-dd.max) : s.trades ? '$0.00' : 'n/a', { sub: full ? fell : '', title: `The most given back from a high, over closed trades (money given back while a trade was open is not in it).${fell ? ` ${fell}.` : ''}` }),
    run: c('Losing run', s.run.n ? String(s.run.n) : s.trades ? '0' : 'n/a', { sub: s.run.n ? `${jrShort(s.run.net)}${full ? `, from ${jrDate(s.run.from)}` : ''}` : '', title: 'The most losing entries in a row' }) };
  if (!full) return ['net', 'trades', 'win', 'avg', 'aw', 'al', 'pf', 'dd', 'run'].map((k) => cells[k]);
  cells.lw = c('Largest win', jrMoney(s.largest_win));
  cells.ll = c('Largest loss', jrMoney(s.largest_loss));
  cells.com = c('Commission', `$${s.commission.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
    { sub: s.bare ? (s.bare === s.trades ? 'none came with the fills' : `none on ${s.bare.toLocaleString('en-US')} of ${s.trades.toLocaleString('en-US')} trades`) : '', title: jrBare(s) });
  return ['net', 'trades', 'win', 'avg', 'aw', 'al', 'pf', 'dd', 'run', 'lw', 'll', 'com'].map((k) => cells[k]);
}

// Up to four round values from lo to hi, 0 among them when it is between
function jrTicks(lo, hi) {
  const raw = (hi - lo) / 4 || 1, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((v) => v >= raw * 0.999), out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) out.push(Math.abs(v) < step / 2 ? 0 : v);
  return out;
}
const jrGut = (cv) => (cv.id.startsWith('jr-f-') ? 62 : 0);   // the full view's dollars, right of its curve
// The equity curve: the total after each trade (or day), red between it and its high so far. strip (the full view): dollars
// and dates beside it, and the drawdown again under it, from 0 down
function jrDrawCurve(cv, strip) {
  const g = jrCanvas(cv), pts = JR.data ? (JR.view.by === 'day' ? JR.data.day_curve : JR.data.curve) : [];
  if (!g) return;
  const { ctx, H } = g, n = pts.length, W = g.W - jrGut(cv);
  cv.pick = null;
  if (!n) return;
  const cap = strip ? 44 : 0, h = H - cap - (strip ? 26 : 8), vals = pts.flatMap((p) => [p[2], p[3]]), hi = Math.max(0, ...vals), lo = Math.min(0, ...vals), k = (h - 4) / (hi - lo || 1);
  const x = (i) => jrAtX(W, n, i), y = (v) => 4 + (hi - v) * k, x0 = 4;
  const line = (f, from = 0) => { ctx.lineTo(x0, f([0, 0, from, from])); pts.forEach((p, i) => ctx.lineTo(x(i), f(p))); };
  ctx.strokeStyle = css('--line');
  ctx.lineWidth = 1;
  ctx.font = `11px ${css('--num')}`;
  ctx.textBaseline = 'middle';
  for (const v of strip ? jrTicks(lo, hi) : [0]) {
    const at = Math.round(y(v)) + 0.5;
    ctx.globalAlpha = v ? 0.55 : 1;
    ctx.beginPath(); ctx.moveTo(0, at); ctx.lineTo(W, at); ctx.stroke();
    ctx.globalAlpha = 1;
    if (strip) { ctx.fillStyle = css('--fg-dim'); ctx.fillText(jrAxis(v), W + 8, Math.max(7, at)); }
  }
  ctx.beginPath();
  ctx.moveTo(x0, y(0)); pts.forEach((p, i) => { ctx.lineTo(x(i), y(p[3])); });
  for (let i = n - 1; i >= 0; i--) ctx.lineTo(x(i), y(pts[i][2]));
  ctx.lineTo(x0, y(0));
  ctx.fillStyle = 'rgba(229, 83, 75, .28)';
  ctx.fill();
  ctx.beginPath(); line((p) => y(p[2]));
  ctx.strokeStyle = css('--accent-hi');
  ctx.lineWidth = 1.6;
  ctx.lineJoin = 'round';
  ctx.stroke();
  if (cap) {
    const most = Math.max(1e-9, ...pts.map((p) => p[3] - p[2])), t = H - cap - 16;
    ctx.beginPath(); ctx.moveTo(x0, t);
    pts.forEach((p, i) => ctx.lineTo(x(i), t + (p[3] - p[2]) / most * (cap - 4)));
    ctx.lineTo(x(n - 1), t);
    ctx.fillStyle = 'rgba(229, 83, 75, .45)';
    ctx.fill();
    ctx.strokeStyle = css('--line');
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, t + 0.5); ctx.lineTo(W, t + 0.5); ctx.stroke();
    ctx.fillStyle = css('--fg-dim');
    ctx.fillText(most > 1e-6 ? jrAxis(-most) : '', W + 8, t + cap - 9);
    let end = -9;
    for (const k of n > 4 ? [0, 0.25, 0.5, 0.75, 1] : [0, 1]) {   // when: the first, the last, and between when there is room
      const i = Math.round(k * (n - 1)), p = pts[i], text = JR.view.by === 'day' || p[4] ? jrDate(p[4] || p[0]) : ax.day.format(p[0]), tw = ctx.measureText(text).width, tx = Math.max(0, Math.min(W - tw, x(i) - tw / 2));
      if (tx > end + 10 && (k === 1 || tx + tw < W - tw - 10)) { ctx.fillText(text, tx, H - 6); end = tx + tw; }
    }
  }
  const i = JR.hover ?? (JR.dayHover && JR.view.by === 'day' ? pts.findIndex((p) => p[0] === JR.dayHover.b) : null);   // (a day's bar: its day here too)
  if (i != null && pts[i]) {
    ctx.strokeStyle = css('--fg-dim');
    ctx.beginPath(); ctx.moveTo(Math.round(x(i)) + 0.5, 0); ctx.lineTo(Math.round(x(i)) + 0.5, H - (strip ? 16 : 0)); ctx.stroke();
    ctx.fillStyle = css('--accent-hi');
    ctx.beginPath(); ctx.arc(x(i), y(pts[i][2]), 3.5, 0, 7); ctx.fill();
  }
  cv.pick = (px) => Math.max(0, Math.min(n - 1, Math.round((px - 4) / (W - 10) * n) - 1));
}
const jrAtX = (W, n, i) => 4 + (W - 10) * (n > 1 ? (i + 1) / n : 1);   // where the curve has its point i of n
const jrDown = (v) => (v > 0 ? `drawdown ${jrMoney(-v)}` : 'at its high');
function jrReadout() {
  const d = JR.data, day = JR.view.by === 'day', pts = !d ? [] : day ? d.day_curve : d.curve, p = pts[JR.hover];
  if (JR.dayHover) return `${JR.dayHover.label} · ${jrMoney(JR.dayHover.net)} · ${jrPl(JR.dayHover.trades, 'trade')}`;
  if (p) return `${day ? jrDate(p[0]) : p[4] ? `practiced ${jrDate(p[4])} · ${jrWhen(p[0])}` : jrWhen(p[0])} · ${jrMoney(p[1])} · total ${jrMoney(p[2])} · ${jrDown(p[3] - p[2])}`;
  const last = pts.at(-1);
  if (!last) return '';
  return `${jrMoney(last[2])} now · ${jrDown(last[3] - last[2])}${day && d.summary.drawdown.by_day ? ` · max by day ${jrMoney(-d.summary.drawdown.by_day)}` : ''}${!day && JR.src === 'practice' ? ' · in the order practiced' : ''}`;
}
// The day bars' groups: a day each, or a week's or a month's together when a day would be under JR_DAY_PX wide. i, k: the
// places of its first and its last day
function jrDayGroups(days, W) {
  const key = { day: (d) => d.date, week: (d) => { const t = Date.parse(`${d.date}T00:00Z`), w = new Date(t).getUTCDay(); return new Date(t - ((w + 6) % 7) * 864e5).toISOString().slice(0, 10); }, month: (d) => d.date.slice(0, 7) };
  for (const unit of ['day', 'week', 'month']) {
    const by = new Map();
    days.forEach((d, i) => {
      const k = key[unit](d), g = by.get(k) || { a: d.date, i, net: 0, trades: 0, on: false };
      by.set(k, { a: g.a, b: d.date, i: g.i, k: i, net: g.net + d.net, trades: g.trades + d.trades, on: g.on || d.on });
    });
    const list = [...by.values()], slot = Math.min(20, (W - 8) / Math.max(1, list.length));
    if (slot >= JR_DAY_PX || unit === 'month') {
      return { unit, slot, list: list.map((g) => ({ ...g, id: g.a === g.b ? g.a : `${g.a}..${g.b}`, label: g.a === g.b ? jrDate(g.a) : `${jrDate(g.a)} to ${g.a.slice(0, 7) === g.b.slice(0, 7) ? Number(g.b.slice(8)) : jrDate(g.b)}` })) };
    }
  }
  return null;
}
// The day bars. The full view's stand under their days of the By day curve above them; the tab's, close together, at the right
function drawJournalDays(cv, days) {
  const g = jrCanvas(cv), gut = jrGut(cv), W = g ? g.W - gut : 0, D = g && days.length ? jrDayGroups(days, W) : null;
  cv.groups = D;
  cv.title = D && D.unit !== 'day' ? `A bar per ${D.unit}: click one to see only its trades` : 'A bar per day: click one to see only its trades';
  if (!D) return;
  const { ctx, H } = g, max = Math.max(...D.list.map((d) => Math.abs(d.net)), 1), mid = H / 2, any = D.list.some((d) => d.on), m = days.length, day = (W - 10) / m;
  ctx.strokeStyle = css('--line'); ctx.beginPath(); ctx.moveTo(0, mid + 0.5); ctx.lineTo(W, mid + 0.5); ctx.stroke();
  const over = JR.view.by === 'day' && JR.hover != null ? JR.data?.day_curve[JR.hover]?.[0] : null;   // the curve's day under the pointer
  D.list.forEach((d, i) => {   // its middle and its width
    d.w = gut ? Math.min(20, (d.k - d.i + 1) * day) : D.slot;
    d.x = gut ? (jrAtX(W, m, d.i) + jrAtX(W, m, d.k)) / 2 : W - 4 - (D.list.length - i - 0.5) * D.slot;
    const h = (Math.abs(d.net) / max) * (mid - 4), bw = Math.max(1, d.w - (d.w > 4 ? 2 : 1)), x = d.x - bw / 2;
    ctx.globalAlpha = any && !d.on ? 0.45 : 1;
    ctx.fillStyle = d.net >= 0 ? css('--up') : css('--down');
    ctx.fillRect(x, d.net >= 0 ? mid - h : mid, bw, Math.max(1, h));
    if (JR.dayHover?.id === d.id || (over && d.a <= over && over <= d.b)) { ctx.globalAlpha = 1; ctx.fillStyle = 'rgba(236, 230, 214, .12)'; ctx.fillRect(x - 1, 0, bw + 2, H); }
  });
  ctx.globalAlpha = 1;
  cv.pick = (px) => D.list.reduce((a, d) => (Math.abs(d.x - px) < Math.abs(a.x - px) ? d : a));
}
// A pointer or a finger along the curve or the bars: the readout follows; a click on a bar shows only that day
function jrTrack(cv, days) {
  const at = (e) => cv.pick?.(e.clientX - cv.getBoundingClientRect().left);
  const move = (e) => {
    if (!JR.data) return;
    const v = at(e);
    if (days ? v?.id === JR.dayHover?.id : v === JR.hover) return;
    if (days) { JR.dayHover = v || null; JR.hover = null; } else { JR.hover = v ?? null; JR.dayHover = null; }
    jrGraph();
  };
  cv.addEventListener('pointerdown', move);
  cv.addEventListener('pointermove', move);
  const off = () => { if (JR.hover != null || JR.dayHover) { JR.hover = JR.dayHover = null; jrGraph(); } };
  cv.addEventListener('pointerleave', off);
  cv.addEventListener('pointercancel', off);
  if (days) cv.addEventListener('click', (e) => { const d = at(e); if (d) jrPick('day', d.id, d.label, true); });
}
function jrGraph() {
  if (JR.full) { jrDrawCurve($('#jr-f-curve'), true); drawJournalDays($('#jr-f-days'), JR.data?.days || []); $('#jr-f-read').replaceChildren(...jrNb(jrReadout())); return; }
  jrDrawCurve($('#jr-curve'), false);
  drawJournalDays($('#jr-days'), JR.data?.days || []);
  $('#jr-read').replaceChildren(...jrNb(jrReadout()));
}

// A group's bar on a zero line in the middle (win rate: from the left, 0 to 100), in % of the track's width. M: the scale's
// end, the largest of the groups that are not few, with room for their intervals up to twice that (a wide one would leave no
// bars to see); what goes past it is cut there.
function jrScale(groups, by) {
  const f = (g) => Math.abs(by === 'net' ? g.net : g.avg), has = groups.filter((g) => g.n), sure = has.filter((g) => !g.few), top = Math.max(0, ...(sure.length ? sure : has).map(f)) || 1;
  if (by !== 'avg') return top;
  const ends = sure.filter((g) => g.lo != null).flatMap((g) => [Math.abs(g.lo), Math.abs(g.hi)]);
  return Math.max(top, Math.min(2 * top, Math.max(0, ...ends)));
}
function jrBarOf(g, by, M) {
  if (!g.n) return null;
  if (by === 'win') return { a: 0, b: g.win_rate, lo: null, hi: null, cutA: false, cutB: false, up: g.win_rate >= 50 };
  const v = by === 'net' ? g.net : g.avg, at = (x) => 50 + 50 * Math.max(-1, Math.min(1, x / M)), whisker = by === 'avg' && g.lo != null;
  return { a: Math.min(50, at(v)), b: Math.max(50, at(v)), lo: whisker ? at(g.lo) : null, hi: whisker ? at(g.hi) : null, up: v >= 0,
    cutA: v < -M || (whisker && g.lo < -M), cutB: v > M || (whisker && g.hi > M) };
}
function jrBar(g, by, M) {
  const b = jrBarOf(g, by, M), box = jrEl('span', { className: `jr-track${by === 'win' ? ' win' : ''}${g.few ? ' faint' : ''}` });
  if (!b) return box;
  const bar = jrEl('i', { className: b.up ? 'up' : 'down' });
  Object.assign(bar.style, { left: `${b.a}%`, width: `${Math.max(0.6, b.b - b.a)}%` });
  box.append(bar);
  if (b.lo != null) { const w = jrEl('u'); Object.assign(w.style, { left: `${b.lo}%`, width: `${Math.max(0.6, b.hi - b.lo)}%` }); box.append(w); }
  if (b.cutA) box.append(jrEl('s', { className: 'a', textContent: '‹' }));
  if (b.cutB) box.append(jrEl('s', { className: 'b', textContent: '›' }));
  return box;
}
// How many trades a group has; "few" beside 30 or more is about its entries (copies on several accounts are one), so they are said
const jrCount = (g) => [String(g.n), ...(g.n && g.few ? [jrEl('em', { className: 'few', textContent: 'few' })] : []), ...(g.few && g.n >= 30 ? [jrEl('small', { textContent: jrPl(g.entries, 'entry', 'entries') })] : [])];
// One group's row: its name, how many, win rate, bar, average, net; a click filters to it
function jrGroupRow(dim, g, M, by, o = {}) {
  const row = jrEl('button', { type: 'button', className: `jr-g${g.on ? ' on' : ''}${o.sub ? ' sub' : ''}${o.dim ? ' off' : ''}`, title: g.n ? `${jrSpanTitle(g)}\n${jrPl(g.n, 'trade')}${g.entries !== g.n ? `, ${jrPl(g.entries, 'entry', 'entries')}` : ''}: ${jrPl(g.wins, 'win')}, ${jrPl(g.losses, 'loss', 'losses')}. Click: only these` : 'None in this period' },
    jrEl('span', { className: 'l', textContent: g.label }), jrEl('span', { className: 'n' }, ...jrCount(g)),
    jrEl('span', { className: 'w', textContent: g.n ? `${g.win_rate.toFixed(0)}%` : '' }), jrBar(g, by, M),
    jrEl('span', { className: `v ${jrClass(g.avg)}` }, g.n ? jrShort(g.avg) : '', ...(g.lo != null ? [jrEl('small', { textContent: jrSpan(g) })] : [])),
    jrEl('span', { className: 't', textContent: g.n ? jrShort(g.net) : '' }));
  row.dataset.g = `${dim}:${g.id}`;
  row.setAttribute('aria-pressed', String(!!g.on));
  row.onclick = () => jrPick(dim, g.id, g.label);
  return row;
}

// ---- the lists -------------------------------------------------------------------------------------------------------------------------
const jrTagColor = (name) => JR.settings?.tags?.find((t) => t.name.toLowerCase() === name.toLowerCase())?.color || '#8f978f';
function jrTagChip(name) { const c = jrEl('span', { className: 'jr-tag', textContent: name }); c.style.setProperty('--c', jrTagColor(name)); return c; }
const jrName = (t) => `${t.side === 'long' ? 'Long' : 'Short'} ${t.qty} ${t.contract}`;
const jrIn = (t) => `${t.from_position ? 'before ' : ''}${jrWhen(t.entry_ts)}`;   // (one from a position: when it was opened is not known)
const jrResult = (t) => (t.open ? (JR.data?.past ? 'open then' : 'open') : t.net == null ? 'exit unseen' : jrMoney(t.net));
function jrRowTitle(t) {
  return [`${jrPl(t.fills, 'fill')}, commission $${t.commission.toFixed(2)}`, t.lv?.state === 'none' && `No levels known: ${JR_WHY[t.lv.why] || t.lv.why}`,
    t.from_position && "Entry: the average price NinjaTrader or Jigsaw had for the position (fills before it never reached the app)",
    t.unseen_exit && 'Closed by a fill that never reached the app: no exit price or P&L', t.note && `Note: ${t.note}`].filter(Boolean).join('\n');
}
const jrNow = (t) => JR.data?.trades.find((x) => jrId(x) === jrId(t)) || t;   // (a row can be older than the answer it is shown in)
// The rows of these trades: one whose trade is as it was is used again (an algorithm's fills ask every few seconds, and the
// chart beside the list is live)
let jrKept = { of: new Map(), as: '' };
function jrRows(list, make) {
  const as = JSON.stringify([make.name, JR.settings?.tags, JR.full, JR.data.accounts.filter((a) => a.on).map((a) => a.name), JR.data.past, ax.hm.resolvedOptions().timeZone]);
  const had = jrKept.as === as ? jrKept.of : new Map(), of = new Map();
  const rows = list.map((t) => { const id = jrId(t), was = JSON.stringify(t), k = had.get(id), one = k?.was === was ? k : { was, row: make(t) }; of.set(id, one); return one.row; });
  jrKept = { of, as };
  return rows;
}
// An account beside a trade in the side list, where every letter counts: without its @connection, unless another one shown has that name too
const jrAcct = (a) => { const s = a.replace(/(.)@.*$/, '$1'); return JR.data.accounts.some((x) => x.on && x.name !== a && x.name.replace(/(.)@.*$/, '$1') === s) ? a : s; };
// A trade in the list: side, size, contract and result; when, and its prices; its level, tags, MAE and MFE
function jrRow(t) {
  const f = (v) => jrPx(t, v), ex = [t.mae != null && `MAE ${f(t.mae)}`, t.mfe != null && `MFE ${f(t.mfe)}`].filter(Boolean).join(' · ');
  const row = jrEl('div', { className: 'jr-row', title: jrRowTitle(t), tabIndex: 0 },
    jrEl('span', { className: 'a' }, jrEl('span', { className: t.side, textContent: `${t.side === 'long' ? 'Long' : 'Short'} ${t.qty}` }), ` ${t.contract}`),
    jrEl('span', { className: `p ${jrClass(t.net)}`, textContent: jrResult(t) }),
    jrEl('small', { className: 'w', textContent: `${jrIn(t)} · ${f(t.entry)} → ${f(t.exit)}${t.points != null ? ` (${jrSign(t.points)}${Math.abs(t.points).toFixed(jrDec(t))})` : ''}` }),
    jrEl('button', { type: 'button', className: 'jr-pen', textContent: '✎', title: 'Tags, note and picture', onclick: (e) => { e.stopPropagation(); jrSheetOpen(jrNow(t)); } }),
    jrEl('small', { className: 'x' }, jrEl('span', { className: `lv ${t.lv?.state || ''}`, textContent: jrLevelText(t) }), ...t.tags.map(jrTagChip), ...(t.note ? [jrEl('span', { className: 'nt', textContent: '✎ note', title: t.note })] : []),
      jrEl('span', { className: 'e', textContent: ex }), JR.data.accounts.filter((a) => a.on).length > 1 ? jrEl('span', { className: 'ac', textContent: JR.full ? t.account : jrAcct(t.account), title: t.account }) : ''),
    ...(t.made ? [jrEl('small', { className: 'x' }, jrEl('span', { textContent: `practiced ${jrDate(t.day)}` }), ...(t.mark ? [jrEl('span', { className: 'mk', textContent: t.mark })] : []))] : []));
  row.setAttribute('role', 'button');
  row.dataset.t = jrId(t);
  const go = () => (JR.full || phoneLayout() ? jrSheetOpen(jrNow(t)) : journalDraw(jrNow(t)));
  row.onclick = (e) => { if (!(e.detail > 1)) go(); };   // a double click is one: its second would take the trade off again
  row.onkeydown = (e) => { if (e.key === 'Enter' && e.target === row) { e.preventDefault(); go(); } };
  return row;
}
const JR_COLS = ['Time', 'Account', 'Side', 'Size', 'Contract', 'Entry → Exit', 'Points', 'Net', 'MAE', 'MFE', 'Held', 'Level', 'Tags'];
const jrWide = () => $('#jr-full .jr-body').clientWidth >= 1230;   // room for the table's columns; else the list's rows
function jrTableRow(t) {
  const f = (v) => jrPx(t, v), c = (text, cls = '') => jrEl('span', { className: cls, textContent: text });
  const row = jrEl('div', { className: 'jr-tr', title: jrRowTitle(t), tabIndex: 0 }, c(jrIn(t)), c(t.account, 'ac'), c(t.side === 'long' ? 'Long' : 'Short', t.side), c(String(t.qty), 'r'), c(t.contract),
    c(`${f(t.entry)} → ${f(t.exit)}`), c(t.points == null ? '' : `${jrSign(t.points)}${Math.abs(t.points).toFixed(jrDec(t))}`, 'r'), c(jrResult(t), `r p ${jrClass(t.net)}`),
    c(t.mae == null ? 'n/a' : f(t.mae), 'r'), c(t.mfe == null ? 'n/a' : f(t.mfe), 'r'), c(t.held == null ? 'n/a' : jrHeld(t.held), 'r'), c(jrLevelText(t), `lv ${t.lv?.state || ''}`),
    jrEl('span', { className: 'tg' }, ...t.tags.map(jrTagChip), ...(t.note ? [jrEl('span', { className: 'nt', textContent: '✎ note', title: t.note })] : []), ...(t.mark ? [jrEl('span', { className: 'mk', textContent: t.mark })] : [])));
  row.setAttribute('role', 'button');
  row.dataset.t = jrId(t);
  row.onclick = () => jrSheetOpen(jrNow(t));
  row.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); jrSheetOpen(jrNow(t)); } };
  return row;
}
function jrEmpty() {
  const d = JR.data, box = (text, label, fn) => jrEl('div', { className: 'jr-empty' }, jrEl('p', { textContent: text }), ...(label ? [jrEl('button', { type: 'button', textContent: label, onclick: fn })] : []));
  if (JR.src === 'practice' && !d.accounts.length) return box('No practice trades yet. Turn on bar replay and trade there.');
  if (!d.accounts.length) return box("No fills yet: they arrive from the NinjaTrader add-on (Connections, NinjaTrader), or from Jigsaw's logs (Connections, Data).");
  if (JR.only.length || jrSymTick()) return box('No trades match these filters.', 'Clear filters', jrClear);
  return box('No trades in this period.', ...(JR.view[JR.src].range === 'all' ? [] : ['Show all', () => { JR.view[JR.src].range = 'all'; jrKeep(); jrGo(); }]));
}
// Notes whose trade is not there any more: never deleted by themselves
function jrOrphans() {
  const list = JR.data.orphans;
  if (!list.length) return [];
  return [jrEl('div', { className: 'jr-orphans' }, jrEl('h5', { textContent: 'Notes without a trade' }), ...list.map((n) => jrEl('div', { className: 'jr-orphan' },
    jrEl('span', {}, jrEl('b', { textContent: `${n.side === 'long' ? 'Long' : 'Short'} ${n.contract}` }), ` · ${jrWhen(n.entry_ts)} · ${n.account} `, ...n.tags.map(jrTagChip), n.note ? jrEl('p', { textContent: n.note }) : null),
    jrEl('button', { type: 'button', textContent: 'Delete', onclick: async () => {
      if ((await ask({ title: 'Delete this note?', message: 'Its trade is not in the journal any more. The note is gone for good.', input: false, ok: 'Delete', danger: true })) === null) return;
      try { await api('DELETE', `/api/journal/note?${new URLSearchParams({ source: JR.src, account: n.account, key: n.key, page: JR.page })}`); journalLoad(); } catch (e) { fail(e); }
    } }))))];
}
function jrLists() {
  const d = JR.data, box = JR.full ? $('#jr-f-trades') : $('#jr-list'), wide = JR.full && jrWide(), left = d.total - d.trades.length;
  box.classList.toggle('table', wide);
  box.replaceChildren(...(d.trades.length ? [...(wide ? [jrEl('div', { className: 'jr-tr hd' }, ...JR_COLS.map((h) => jrEl('span', { textContent: h })))] : []), ...jrRows(d.trades, wide ? jrTableRow : jrRow)] : JR.full ? [] : [jrEmpty()]),
    ...(left > 0 ? [jrEl('button', { type: 'button', className: 'jr-more', textContent: `Show ${Math.min(JR_MORE, left)} more`, onclick: (e) => { e.target.disabled = true; jrMore().then(() => { e.target.disabled = false; }); } })] : []), ...jrOrphans());
  if (JR.full) $('#jr-full [data-to="trades"]').textContent = `Trades (${d.total.toLocaleString('en-US')})`;
}
function jrRefreshRow(t) {   // its tags or note changed here: that row alone
  const host = JR.full ? $('#jr-f-trades') : $('#jr-list'), old = [...host.children].find((r) => r.dataset?.t === jrId(t));
  if (old) old.replaceWith(old.classList.contains('jr-tr') ? jrTableRow(t) : jrRow(t));
  jrKept.of.delete(jrId(t));
}

// ---- the tab ----------------------------------------------------------------------------------------------------------------------------
const JR_AT = [['yes', 'At a level'], ['no', 'Not at a level'], ['none', 'No levels known']];
const jrAtDiff = () => jrDiffText(JR.data.levels.diff, 'At a level', 'at a level', 'not', jrUnit());
function jrRender() {
  if (!JR.data) return;
  jrSync();
  if (JR.full) jrFullRender(); else jrTabRender();
  jrSheetSync();
  if (jrMenuFor) jrMenu.render();
}
function jrTabRender() {
  const d = JR.data, lv = d.levels, any = d.summary.trades > 0;
  $('#jr-stats').replaceChildren(...jrCells(d.summary, false));
  $('#jr-graph').hidden = !d.days.length;
  const at = $('#jr-at'), M = jrScale(JR_AT.slice(0, 2).map(([k]) => lv[k]), 'avg');
  at.hidden = !any && !d.days.length;
  at.title = `${jrAtDiff()}\nClick: trades at levels, in the full journal`;
  at.replaceChildren(...JR_AT.map(([k, label]) => {
    const g = lv[k];
    return jrEl('span', { className: 'jr-g3' }, jrEl('span', { className: 'l', textContent: label }), jrEl('span', { className: 'n' }, ...jrCount(g)),
      ...(k === 'none' ? [] : [jrBar(g, 'avg', M), jrEl('span', { className: `v ${jrClass(g.avg)}`, textContent: g.n ? jrShort(g.avg) : '' })]));
  }));
  jrLists();
  jrGraph();
}

// ---- the full journal --------------------------------------------------------------------------------------------------------------------
document.body.insertAdjacentHTML('beforeend', `
  <div id="jr-full" class="modal" hidden role="dialog" aria-modal="true" aria-label="Journal">
    <div class="sheet" tabindex="-1">
      <div class="sheet-hd jr-ctl">
        <div class="jr-r1"><b class="jr-h">Journal</b><span class="seg jr-src" role="group" aria-label="Which trades"><button type="button" data-v="live">Live</button><button type="button" data-v="practice" title="Trades made in bar replay">Practice</button></span><b class="jr-badge" hidden>PRACTICE</b>
          <select class="jr-range" aria-label="Period"></select><button type="button" class="jr-acct" aria-haspopup="true">All accounts</button>
          <span class="jr-pcs"><button type="button" data-f="symbol" aria-haspopup="true">Symbol ▾</button><button type="button" data-f="side" aria-haspopup="true">Side ▾</button><button type="button" data-f="tag" aria-haspopup="true">Tag ▾</button></span>
          <button type="button" class="jr-morebtn" aria-haspopup="true">More ▾</button><span class="grow"></span>
          <span class="jr-pcs"><small>Averages</small><span class="seg jr-unit" role="group" aria-label="Averages"><button type="button" data-v="trade">a trade</button><button type="button" data-v="contract" title="A trade's net over the contracts it closed">a contract</button></span>
            <button type="button" class="jr-gear" title="Journal settings" aria-label="Journal settings">⚙</button><button type="button" class="jr-csv" title="Every trade of these filters">Save CSV</button></span>
          <button type="button" class="jr-x" aria-label="Close">✕</button></div>
        <div class="jr-dates" hidden><label>From <input type="date" class="jr-from"></label><label>To <input type="date" class="jr-to"></label><small class="jr-dwhy" role="status"></small></div>
        <button type="button" class="jr-line" title="Choose accounts" hidden></button>
        <div class="jr-jump"><nav aria-label="Parts of the journal"><button type="button" data-to="summary">Summary</button><button type="button" data-to="levels">Levels</button><button type="button" data-to="breaks">Breakdowns</button><button type="button" data-to="trades">Trades</button></nav><div class="jr-chips" hidden></div></div>
      </div>
      <div class="jr-fail" role="alert" hidden></div>
      <div class="jr-body">
        <div id="jr-f-none"></div>
        <section data-part="summary"><div id="jr-f-stats"></div></section>
        <div class="jr-two">
          <section><div class="jr-r2"><h4>Equity</h4><span class="seg jr-by" role="group" aria-label="Equity curve"><button type="button" data-v="trade">By trade</button><button type="button" data-v="day">By day</button></span></div>
            <canvas id="jr-f-curve" role="img" aria-label="Equity curve, with the drawdown under it"></canvas><p id="jr-f-read" class="jr-read"></p><canvas id="jr-f-days" role="img" aria-label="Net P&amp;L by day"></canvas></section>
          <section data-part="levels"><div id="jr-f-levels"></div></section>
        </div>
        <section data-part="breaks"><div class="jr-r2"><h4>Breakdowns</h4><span class="seg jr-meas" role="group" aria-label="What the bars show"><button type="button" data-v="avg" title="Average a trade, also called expectancy">Average</button><button type="button" data-v="net">Net</button><button type="button" data-v="win">Win rate</button></span></div>
          <div id="jr-f-cards"></div>
          <p class="hint"><span id="jr-f-comm">Every number is after commissions.</span> With this many groups some look good or bad by luck alone: trust an average when its interval leaves out 0.</p></section>
        <section data-part="trades"><div class="jr-r2"><h4>Trades</h4><small class="dim">newest first</small></div><div id="jr-f-trades"></div></section>
      </div>
    </div>
  </div>
  <div id="jr-set" class="modal" hidden role="dialog" aria-modal="true" aria-label="Journal settings">
    <div class="sheet" tabindex="-1"><div class="sheet-hd"><b>Journal settings</b><button type="button" class="jr-x" aria-label="Close">✕</button></div>
      <div class="al-body">
        <p><b>At the touch:</b> entry within <input type="number" data-n="at" min="0.5" max="20" step="0.5" inputmode="decimal" aria-label="At the touch, % of the average day's range"> % of the average day's range. <small data-eg="at"></small></p>
        <p><b>After the reaction:</b> the level touched in the last <input type="number" data-n="within" min="1" max="120" step="1" inputmode="numeric" aria-label="After the reaction, minutes"> minutes, entry within <input type="number" data-n="react" min="0" max="30" step="0.5" inputmode="decimal" aria-label="After the reaction, % of the average day's range"> %, going away from it. 0 %: leave this out. <small data-eg="react"></small></p>
        <p><b>On a prior-day level:</b> within <input type="number" data-n="near" min="0.5" max="10" step="0.5" inputmode="decimal" aria-label="On a prior-day level, % of the average day's range"> %. <small data-eg="near"></small></p>
        <h5>Quick tags</h5><div id="jr-tags"></div>
        <form id="jr-tag-new" autocomplete="off"><input type="text" maxlength="24" placeholder="new tag" aria-label="New tag"><button type="submit">Add</button></form>
        <p class="hint">Renaming changes it on every trade. ✕ takes it off this list; trades that have it keep it.</p>
        <p class="jr-err" role="alert" hidden></p>
      </div><div class="sheet-ft"><span class="grow"></span><button type="button" class="jr-x">Close</button></div></div>
  </div>
  <div id="jr-dlg" class="modal" hidden role="dialog" aria-modal="true" aria-labelledby="jr-t-name">
    <div class="sheet" tabindex="-1"><div class="sheet-hd"><b id="jr-t-name"></b><span class="grow"></span><span class="jr-nav"><button type="button" id="jr-t-prev" title="The trade before in the list (←)" aria-label="Previous trade">‹</button><span id="jr-t-at"></span><button type="button" id="jr-t-next" title="The next one in the list (→)" aria-label="Next trade">›</button></span><button type="button" class="jr-x" aria-label="Close">✕</button></div>
      <div class="al-body">
        <p id="jr-t-when" class="dim"></p>
        <div class="jr-pic"><canvas id="jr-t-pic" role="img"></canvas><p id="jr-t-nopic" hidden>No stored bars for this time.</p></div>
        <p id="jr-t-px"></p><p id="jr-t-lv"></p>
        <div class="jr-t-tags"><span class="dim">Tags</span><div id="jr-t-tags"></div></div>
        <label class="jr-t-note"><span class="dim">Note</span><textarea id="jr-t-note" rows="4" maxlength="4000"></textarea></label>
      </div><div class="sheet-ft"><span id="jr-t-status" role="status"></span><span class="grow"></span><button type="button" id="jr-t-show" class="primary">Show on chart</button></div></div>
  </div>`);
const jrFull = $('#jr-full'), jrSet = $('#jr-set'), jrDlg = $('#jr-dlg');
jrHosts().forEach(jrWire);

function jrFullOpen(part) {
  if (!journalOpen()) document.querySelector('.tabs button[data-tab="journal"]').click();   // so every refresh of the tab reaches it
  JR.full = true;
  JR.want = 0;
  JR.hover = JR.dayHover = null;
  jrFull.hidden = false;
  jrFull.querySelector('.sheet').focus();
  if (JR.data) jrFullRender();
  jrJump = part || '';
  journalLoad();
}
let jrJump = '';   // the part to go to once it is drawn
function jrTo(part) { jrFull.querySelector(`[data-part="${part}"]`)?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); }
function jrFullClose() {
  jrMenuClose();
  JR.full = false;
  jrFull.hidden = true;
  JR.hover = JR.dayHover = null;
  jrRender();
  $('#jr-open').focus({ preventScroll: true });
}
function jrFullButtons() {
  for (const b of jrFull.querySelectorAll('[data-f]')) {
    const dim = b.dataset.f, on = jrChips(dim).concat(dim === 'symbol' && jrSymTick() && !jrChips(dim).length ? [S.symbol] : []), [title, rows] = JR_MENUS[dim];
    b.textContent = `${!on.length ? title : on.length > 1 ? `${on.length} ${title.toLowerCase()}s` : rows().find(([id]) => id === on[0])?.[1] ?? on[0]} ▾`;
    b.classList.toggle('on', on.length > 0);
  }
}
function jrFullRender() {
  const d = JR.data, body = jrFull.querySelector('.jr-body'), at = body.scrollTop, focus = document.activeElement?.dataset?.g, none = !d.total;
  body.classList.toggle('none', none);   // no trades: why, at the top, and of the rest only the breakdowns another group can be picked in
  $('#jr-f-none').replaceChildren(...(none ? [jrEmpty()] : []));
  $('#jr-f-stats').replaceChildren(...jrCells(d.summary, true));
  $('#jr-f-comm').textContent = jrBare(d.summary);
  const M = jrScale(['touch', 'after', 'no'].map((k) => d.levels[k]).concat([d.levels.yes]), JR.view.bar);
  const picked = jrChips('at').length > 0, row = (k, sub) => jrGroupRow('at', d.levels[k], M, JR.view.bar, { sub, dim: picked && !d.levels[k].on });
  const why = Object.entries(d.levels.reasons).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} ${JR_WHY_SHORT[k] || k}`).join(', ');
  $('#jr-f-levels').replaceChildren(jrEl('div', { className: 'jr-card' }, jrEl('h4', { textContent: 'Trades at levels' }), row('yes'), row('touch', true), row('after', true), row('no'), row('none'),
    jrEl('p', { className: 'say', textContent: jrAtDiff() }), ...(why ? [jrEl('p', { className: 'hint', textContent: `No levels known: ${why}.` })] : []),
    jrEl('p', { className: 'hint', textContent: `Each trade's first fill, against the levels the app had at that moment. At the touch: within ${JR.settings.at}% of the average day's range. After the reaction: touched in the last ${JR.settings.within} minutes, within ${JR.settings.react}%, going away from it.` })));
  const cards = (d.groups || []).filter((c) => (c.id !== 'account' || c.groups.length > 1 || jrChips('account').length) && !(none && !c.groups.some((g) => g.n)));
  jrFull.querySelector('[data-part="breaks"]').hidden = none && !cards.length;
  jrFull.querySelector('[data-part="trades"]').hidden = none && !d.orphans.length;
  jrPack(cards.map(jrCard));
  jrLists();
  jrGraph();
  body.scrollTop = at;
  if (focus) jrFull.querySelector(`[data-g="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true });
  if (jrJump && d.groups) { const p = jrJump; jrJump = ''; jrTo(p); }
}
// The cards in columns without holes: each in the shortest one so far, in their order; one stays in its column after that, so a
// click never moves the card clicked
let jrCols = { n: 0, of: new Map() }, jrCards = [];
function jrPack(cards = jrCards) {
  const box = $('#jr-f-cards'), W = box.clientWidth, n = W < 700 ? 1 : Math.max(2, Math.min(3, Math.floor((W + 12) / 560)));   // no more than three: the bars are to be seen
  jrCards = cards;
  if (jrCols.n !== n) jrCols = { n, of: new Map() };
  const cols = Array.from({ length: n }, () => jrEl('div', { className: 'jr-col' }));
  box.replaceChildren(...cols);
  for (const c of cards) {
    const high = cols.map((x) => x.offsetHeight), i = jrCols.of.get(c.dataset.card) ?? high.indexOf(Math.min(...high));
    jrCols.of.set(c.dataset.card, i);
    cols[i].append(c);
  }
}
function jrCard(c) {
  const by = JR.view.bar, M = jrScale(c.groups, by), picked = c.id === 'account' ? jrChips('account') : c.groups.filter((g) => g.on).map((g) => g.id), none = !c.groups.some((g) => g.n);
  const rows = c.groups.flatMap((g) => {
    const r = jrGroupRow(c.id, { ...g, on: picked.includes(g.id) }, M, by, { dim: picked.length > 0 && !picked.includes(g.id) });
    return c.id === 'tod' && g.id === '0830' ? [jrEl('div', { className: 'jr-openline' }, jrEl('span', { textContent: 'open' })), r] : [r];
  });
  const card = jrEl('div', { className: 'jr-card' }, jrEl('h4', { textContent: c.title }), ...(c.note ? [jrEl('p', { className: 'hint', textContent: c.note })] : []), ...(none ? [jrEl('p', { className: 'hint', textContent: 'None in this period.' })] : rows));
  card.dataset.card = c.id;
  if (c.id === 'act' && !none) card.append(jrEl('p', { className: 'say', textContent: jrDiffText(JR.data.levels.act_diff, 'Fades', JR.data.levels.act_diff.why === 'few' ? 'fades' : 'fade', 'with the break', jrUnit()) }));
  return card;
}
jrFull.querySelectorAll('[data-to]').forEach((b) => { b.onclick = () => jrTo(b.dataset.to); });
jrFull.querySelectorAll('[data-f]').forEach((b) => { b.onclick = () => jrFilterMenu(b, b.dataset.f); });
jrFull.querySelectorAll('.jr-unit button').forEach((b) => { b.onclick = () => jrSetUnit(b.dataset.v); });
jrFull.querySelectorAll('.jr-meas button').forEach((b) => { b.onclick = () => { JR.view.bar = b.dataset.v; jrKeep(); jrRender(); }; });
function jrSetUnit(v) { JR.view.unit = v; jrKeep(); journalLoad(); }
jrFull.querySelector('.jr-gear').onclick = () => jrSetOpen();
jrFull.querySelector('.jr-x').onclick = jrFullClose;
jrFull.querySelector('.jr-morebtn').onclick = (e) => {   // a phone: what does not fit its top row
  const b = e.currentTarget, r = b.getBoundingClientRect(), sub = (dim) => ({ label: jrFull.querySelector(`[data-f="${dim}"]`).textContent.replace(/ ▾$/, '…'), fn: () => jrFilterMenu(b, dim) });
  showMenu(r.left, r.bottom + 4, [sub('symbol'), sub('side'), sub('tag'), 'sep', { label: 'Averages a trade', check: JR.view.unit === 'trade', fn: () => jrSetUnit('trade') },
    { label: 'Averages a contract', check: JR.view.unit === 'contract', fn: () => jrSetUnit('contract') }, 'sep', { label: 'Journal settings…', fn: jrSetOpen }, { label: 'Save CSV', fn: jrCsv }], b);
};
$('#jr-open').onclick = () => jrFullOpen();
$('#jr-at').onclick = () => jrFullOpen('levels');
$('#jr-sym').onchange = () => { JR.only = JR.only.filter((x) => !x.id.startsWith('symbol:')); jrGo(); };
jrTrack($('#jr-curve'), false); jrTrack($('#jr-days'), true); jrTrack($('#jr-f-curve'), false); jrTrack($('#jr-f-days'), true);
{   // the widths change: the canvases, and the full view's list as a table or as rows
  let was = false, cardsW = 0;
  const again = () => { if (!JR.data) return; jrGraph(); if (!JR.full) return; if (jrWide() !== was) { was = jrWide(); jrLists(); } if (Math.abs($('#jr-f-cards').clientWidth - cardsW) > 1) { cardsW = $('#jr-f-cards').clientWidth; jrPack(); } };
  const ro = new ResizeObserver(() => requestAnimationFrame(again));
  ro.observe($('#tab-journal'));
  ro.observe(jrFull.querySelector('.jr-body'));
}

// ---- its settings -------------------------------------------------------------------------------------------------------------------------
async function jrSetOpen() {
  if (!JR.settings) return;
  jrSet.hidden = false;
  jrSet.querySelector('.sheet').focus();
  jrSetError('');
  jrSetFill();
}
function jrSetError(why) { const e = jrSet.querySelector('.jr-err'); e.textContent = why; e.hidden = !why; }
function jrSetFill() {
  const s = JR.settings, adr = JR.data?.adr || {}, sym = adr[S.symbol] ? S.symbol : Object.keys(adr)[0], dec = S.instruments[sym]?.decimals ?? 2;
  jrSet.querySelectorAll('[data-n]').forEach((i) => { if (document.activeElement !== i) i.value = s[i.dataset.n]; });
  jrSet.querySelectorAll('[data-eg]').forEach((e) => { const pts = sym && (s[e.dataset.eg] / 100 * adr[sym]).toFixed(dec); e.textContent = !sym || !s[e.dataset.eg] ? '' : e.dataset.eg === 'at' ? `${sym} now: an average day of ${adr[sym].toFixed(dec)} points, so ${pts}.` : `${sym} now: ${pts} points.`; });
  $('#jr-tags').replaceChildren(...s.tags.map(jrTagRow));
}
async function jrSetPut(patch, again = true) {
  try { await jrPutSettings(patch); jrSetError(''); if (again) journalLoad(); } catch (e) { jrSetError(e.message); }
  jrSetFill();
}
jrSet.querySelectorAll('[data-n]').forEach((i) => { i.onchange = () => { if (i.value !== '') jrSetPut({ [i.dataset.n]: Number(i.value) }); else jrSetFill(); }; });
const jrTagsPut = (tags) => jrSetPut({ tags: tags.map(({ name, color }) => ({ name, color })) }).then(() => { if (JR.data) jrLists(); });
function jrTagRow(t, i) {
  const tags = JR.settings.tags, move = (from, to) => { const a = [...tags]; a.splice(to, 0, ...a.splice(from, 1)); jrTagsPut(a); };
  const grip = jrEl('button', { type: 'button', className: 'st-grip', textContent: '⠿', title: 'Drag to move it (or ↑ ↓)' }), color = jrEl('input', { type: 'color', value: t.color, title: 'Its color' });
  grip.setAttribute('aria-label', `Move ${t.name}`);
  color.setAttribute('aria-label', `Color of ${t.name}`);
  color.onchange = () => jrTagsPut(tags.map((x) => (x === t ? { ...x, color: color.value } : x)));
  grip.onkeydown = (e) => {
    const to = i + { ArrowUp: -1, ArrowDown: 1 }[e.key];
    if (!(to >= 0 && to < tags.length)) return;
    e.preventDefault(); e.stopPropagation();
    move(i, to);
    setTimeout(() => $('#jr-tags').children[to]?.querySelector('.st-grip').focus(), 60);
  };
  const row = jrEl('div', { className: 'jr-tagrow' }, grip, color, jrEl('span', { className: 'nm', textContent: t.name }),
    jrEl('button', { type: 'button', textContent: 'Rename', onclick: async () => {
      const to = await ask({ title: `Rename "${t.name}"`, value: t.name, ok: 'Rename', maxLength: 24, message: 'On this list and on every trade that has it, live and practice.' });
      if (to == null || to === t.name) return;
      try {
        const r = await api('POST', '/api/journal/tags/rename', { from: t.name, to, page: JR.page });
        JR.settings = await api('GET', '/api/journal/settings');
        toast(`Renamed on ${jrPl(r.changed, 'trade')}`);
        jrSetError('');
        JR.only = JR.only.map((x) => (x.id === `tag:${t.name}` ? { id: `tag:${to}`, label: to } : x));
        journalLoad();
      } catch (e) { jrSetError(e.message); }
      jrSetFill();
    } }), jrEl('button', { type: 'button', className: 'x', textContent: '✕', title: 'Off this list (trades that have it keep it)', onclick: () => jrTagsPut(tags.filter((x) => x !== t)) }));
  grip.onpointerdown = (e) => {   // dragged to its place
    if (e.button !== 0) return;
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    const box = $('#jr-tags'), h = row.offsetHeight, y0 = e.clientY;
    let to = i;
    row.classList.add('drag');
    grip.onpointermove = (ev) => { to = Math.max(0, Math.min(tags.length - 1, i + Math.round((ev.clientY - y0) / h))); [...box.children].forEach((r, k) => { const by = r === row ? to - i : k > i && k <= to ? -1 : k < i && k >= to ? 1 : 0; r.style.transform = by ? `translateY(${by * h}px)` : ''; }); };
    grip.onpointerup = grip.onpointercancel = (ev) => {
      grip.onpointermove = grip.onpointerup = grip.onpointercancel = null;
      row.classList.remove('drag');
      if (ev.type === 'pointerup' && to !== i) move(i, to); else jrSetFill();
    };
  };
  return row;
}
const JR_NEW_COLORS = ['#7e57c2', '#26c6da', '#d4e157', '#ff7043', '#5c6bc0', '#9ccc65'];
$('#jr-tag-new').onsubmit = (e) => {
  e.preventDefault();
  const i = e.target.querySelector('input'), name = i.value.trim();
  if (name) jrTagsPut([...JR.settings.tags, { name, color: JR_NEW_COLORS[JR.settings.tags.length % JR_NEW_COLORS.length] }]).then(() => { if (jrSet.querySelector('.jr-err').hidden) i.value = ''; i.focus(); });
};
const jrSetClose = () => { jrSet.hidden = true; if (JR.full) jrFull.querySelector('.sheet').focus(); };
jrSet.querySelectorAll('.jr-x').forEach((b) => { b.onclick = jrSetClose; });

// ---- one trade: its picture, level, tags and note ------------------------------------------------------------------------------------------
// Saving: a tag at once, the note a second after the last key and on every way out. One save at a time for a trade, the newest
// text last; one that fails is kept, said, and asked about before leaving.
const jrSaves = new Map();   // trade -> { t, src, base: as last saved, want: the next save, run, error }
// An answer says what was stored when it was made: tags and a note saved here since it was asked for, or on their way, are newer.
// They go over it, else they were gone from the page, and the next tap took them off the server too.
const jrSaved = new Map();   // trade -> { tags, note, n: which save }
let jrSaveN = 0;             // saves done
function jrLaySaved(trades, n) {   // n: jrSaveN when these were asked for
  for (const t of trades) {
    const k = `${JR.src}\n${jrId(t)}`, q = jrSaves.get(k), x = jrSaved.get(k);
    if (q) { Object.assign(t, { tags: q.t.tags, note: q.t.note }); q.t = t; } else if (x?.n > n) { Object.assign(t, { tags: x.tags, note: x.note }); delete t.was; }
  }
}
function jrSave(t, tags, note, src = JR.src) {
  const k = `${src}\n${jrId(t)}`;
  let q = jrSaves.get(k);
  if (!q) jrSaves.set(k, (q = { t, src, base: { tags: t.tags, note: t.note }, want: null, run: null, error: '' }));
  q.t = t;
  q.want = { tags: [...tags], note };
  Object.assign(t, { tags: [...tags], note });   // the list shows it at once
  q.error = '';
  q.run ||= jrSaveRun(k, q).finally(() => { q.run = null; jrStatus(); });
  jrStatus();
  return q.run;
}
async function jrSaveRun(k, q) {
  while (q.want) {
    const w = q.want;
    q.want = null;
    try {
      const r = await api('PUT', '/api/journal/note', { source: q.src, account: q.t.account, key: q.t.key, ids: q.t.ids.slice(0, 200), was: q.t.was || [], tags: w.tags, note: w.note, page: JR.page }, { timeout: 15000 });
      q.base = { tags: r.tags, note: r.note };
      jrSaved.set(k, { ...q.base, n: ++jrSaveN });
      delete q.t.was;
      if (!q.want) Object.assign(q.t, q.base);
      jrRefreshRow(q.t);
      JR.tagged = true;
    } catch (e) {
      q.want ||= w;
      q.error = e.message;
      if (JR.sheet?.t !== q.t) { toast(`${jrName(q.t)}: not saved (${jrWhy(e.message)})`); jrUndo(k, q); }   // moved on already: said, and shown as it is on the server
      return;
    }
  }
  jrSaves.delete(k);
}
function jrUndo(k, q) { Object.assign(q.t, q.base); jrSaves.delete(k); jrRefreshRow(q.t); }
const jrSheetSave = () => (JR.sheet ? jrSaves.get(`${JR.sheet.src}\n${jrId(JR.sheet.t)}`) : null);
function jrStatus() {
  const s = JR.sheet, q = jrSheetSave(), el = $('#jr-t-status');
  if (!s) return;
  if (q?.error) el.replaceChildren(`Not saved: ${jrWhy(q.error)} `, jrEl('button', { type: 'button', textContent: 'Try again', onclick: () => jrSave(s.t, s.t.tags, s.note.value) }));
  else el.textContent = q ? 'Saving…' : s.saved ? 'Saved' : '';
  el.classList.toggle('bad', !!q?.error);
}
function jrNoteFlush() {   // the note as it is now, if it was not handed over yet
  const s = JR.sheet;
  if (!s) return null;
  clearTimeout(s.timer);
  if (s.note.value.trim() === s.sent.trim()) return null;
  s.sent = s.note.value;
  s.saved = true;
  return jrSave(s.t, s.t.tags, s.note.value, s.src);
}
async function jrLeave() {   // true: the sheet may show another trade, or close
  const s = JR.sheet;
  if (!s) return true;
  if (s.leaving) return false;
  s.leaving = true;
  try {
    jrNoteFlush();
    const q = jrSheetSave();
    if (q?.run && q.t.note !== q.base.note) await q.run;   // a note on its way: until it is known to be saved
    const left = jrSheetSave();
    if (!left?.error) return true;
    if ((await ask({ title: 'The note is not saved. Leave anyway?', message: left.error, input: false, ok: 'Leave', danger: true })) === null) return false;
    jrUndo(`${s.src}\n${jrId(s.t)}`, left);
    return true;
  } finally { s.leaving = false; }
}
function jrSheetOpen(t) {
  jrMenuClose();
  jrDlg.hidden = false;
  jrSheetShow(t);
  jrDlg.querySelector('.sheet').focus();
}
function jrSheetShow(t) {
  const note = $('#jr-t-note');
  JR.sheet = { t, src: JR.src, at: JR.data.trades.indexOf(t), gone: false, by: null, sent: t.note, note, timer: 0, saved: false };
  jrBeside();
  note.value = t.note;
  jrOther.value = '';
  jrDlg.querySelector('.al-body').scrollTop = 0;
  jrSheetText();
  jrStatus();
  jrPicture(t);
}
function jrSheetText() {
  const { t } = JR.sheet, f = (v) => jrPx(t, v), d = JR.data, at = JR.sheet.at;
  const same = t.exit_ts != null && ax.day.format(t.entry_ts) === ax.day.format(t.exit_ts), out = t.exit_ts == null ? '' : `${same ? '' : `${ax.day.format(t.exit_ts)} `}${ax.clock.format(t.exit_ts)}`;
  $('#jr-t-name').replaceChildren(`${jrName(t)} · `, jrEl('span', { className: jrClass(t.net), textContent: jrResult(t) }));
  $('#jr-t-at').textContent = at >= 0 && d ? (JR.sheet.gone ? `${d.total.toLocaleString('en-US')} in the list` : `${(at + 1).toLocaleString('en-US')} of ${d.total.toLocaleString('en-US')}`) : '';
  $('#jr-t-prev').disabled = !(at > 0);
  $('#jr-t-next').disabled = !(at >= 0 && jrTo1(1) < d?.total);
  $('#jr-t-when').textContent = [`${t.from_position ? 'opened before ' : ''}${ax.day.format(t.entry_ts)} ${ax.clock.format(t.entry_ts)}${out ? ` → ${out}` : ''} ${zs(t.entry_ts)}`, t.held != null && jrHeld(t.held), t.account,
    t.made && `practiced ${jrWhen(t.made)}`, t.mark].filter(Boolean).join(' · ');
  $('#jr-t-px').replaceChildren(`${f(t.entry)} → ${f(t.exit)}${t.points == null ? '' : ` · ${jrSign(t.points)}${Math.abs(t.points).toFixed(jrDec(t))} points`} · commission $${t.commission.toFixed(2)}`, jrEl('br'),
    t.mae == null ? 'MAE and MFE n/a' : `MAE ${f(t.mae)} · MFE ${f(t.mfe)}`, ` · ${jrPl(t.fills, 'fill')}`,
    ...(t.from_position ? [jrEl('br'), "The entry is the average price NinjaTrader or Jigsaw had for the position: fills before it never reached the app."] : []), ...(t.unseen_exit ? [jrEl('br'), 'Closed by a fill that never reached the app: no exit price or P&L.'] : []));
  $('#jr-t-lv').textContent = jrLevelLines(t).join(' ');
  $('#jr-t-show').disabled = !S.instruments[tradeChart(t.symbol)];
  $('#jr-t-show').title = S.instruments[tradeChart(t.symbol)] ? '' : `${t.symbol} is not a chart symbol here`;
  jrSheetTags();
}
function jrSheetTags() {
  const { t } = JR.sheet, quick = (JR.settings?.tags || []).map((x) => x.name), has = (n) => t.tags.some((x) => x.toLowerCase() === n.toLowerCase());
  const names = [...quick, ...t.tags.filter((x) => !quick.some((n) => n.toLowerCase() === x.toLowerCase()))], focus = document.activeElement?.dataset?.tag;
  const box = $('#jr-t-tags'), had = [...box.children].filter((b) => b !== jrOther);
  if (had.map((b) => b.dataset.tag).join('\n') !== names.join('\n')) {   // else the same buttons stay: a finger can be on one
    had.forEach((b) => b.remove());
    box.prepend(...names.map((n) => { const b = jrEl('button', { type: 'button', textContent: n, onclick: () => jrTagTap(n) }); b.dataset.tag = n; return b; }));   // jrOther never moves: it keeps the cursor and what is typed
    if (focus) [...box.children].find((b) => b.dataset.tag === focus)?.focus();
  }
  for (const b of box.children) {
    if (b === jrOther) continue;
    b.className = `jr-tagbtn${has(b.dataset.tag) ? ' on' : ''}`;
    b.style.setProperty('--c', jrTagColor(b.dataset.tag));
    b.setAttribute('aria-pressed', String(has(b.dataset.tag)));
  }
}
const jrOther = jrEl('input', { type: 'text', maxLength: 24, placeholder: 'other tag…', title: 'Enter puts it on this trade (it is not added to the quick tags)' });
jrOther.setAttribute('aria-label', 'Another tag for this trade');
$('#jr-t-tags').append(jrOther);
jrOther.onkeydown = (e) => {
  if (e.key !== 'Enter' || e.isComposing) return;
  e.preventDefault();
  const n = jrOther.value.trim();
  if (/[,;]/.test(n)) { toast('A tag has no comma or semicolon'); return; }
  if (n && !JR.sheet.t.tags.some((x) => x.toLowerCase() === n.toLowerCase())) jrTagTap(n);
  jrOther.value = '';
};
function jrTagTap(n) {   // on, or off again; saved at once, with the note as it is
  const s = JR.sheet, off = s.t.tags.filter((x) => x.toLowerCase() !== n.toLowerCase());
  if (off.length === s.t.tags.length && off.length >= 12) { toast('Up to 12 tags on a trade'); return; }
  clearTimeout(s.timer);
  s.sent = s.note.value;
  s.saved = true;
  jrSave(s.t, off.length < s.t.tags.length ? off : [...s.t.tags, n], s.note.value, s.src);
  jrSheetTags();
}
$('#jr-t-note').oninput = () => { const s = JR.sheet; clearTimeout(s.timer); s.timer = setTimeout(jrNoteFlush, 1000); };
$('#jr-t-note').onblur = () => jrNoteFlush();
document.addEventListener('visibilitychange', () => { if (document.hidden) jrNoteFlush(); });   // the page put away (a phone's other app)
// Its place in the list: `by`, the trades beside it; one that is not in the list any more (a tag took it out of its filter) keeps
// the place it had there, `gone`, where the next one is now
const jrTo1 = (by) => JR.sheet.at + (JR.sheet.gone && by > 0 ? 0 : by);
function jrBeside() { const s = JR.sheet, id = (i) => { const t = JR.data.trades[i]; return t ? jrId(t) : ''; }; s.by = s.at < 0 ? null : [id(s.at - 1), id(jrTo1(1))]; }
async function jrStep(by) {   // the list's next or previous trade; past what is loaded, the next part first
  const s = JR.sheet, d = JR.data, to = jrTo1(by);
  if (s.at < 0 || to < 0 || to >= d.total || !(await jrLeave())) return;
  if (to >= d.trades.length && !(await jrMore())) return;
  const t = JR.data.trades[to];
  if (t && JR.sheet === s) jrSheetShow(t);
}
async function jrSheetClose() {
  if (!(await jrLeave())) return false;
  const at = JR.sheet && jrId(JR.sheet.t);
  jrDlg.hidden = true;
  JR.sheet = null;
  if (JR.full) jrFull.querySelector('.sheet').focus({ preventScroll: true });
  if (at) (JR.full ? $('#jr-f-trades') : $('#jr-list')).querySelector(`[data-t="${CSS.escape(at)}"]`)?.scrollIntoView({ block: 'nearest' });
  if (JR.tagged) { JR.tagged = false; journalLoad(); }   // the tag card and the tag filters
  return true;
}
function jrSheetSync() {   // new data under the open sheet: its trade as it is now, never the text being typed
  const s = JR.sheet;
  if (!s || s.src !== JR.src) return;
  const list = JR.data.trades, place = (id) => (id ? list.findIndex((t) => jrId(t) === id) : -1), i = place(jrId(s.t)), now = list[i], [before, after] = (s.by || []).map(place);
  s.gone = i < 0 && !!s.by;
  s.at = !s.gone ? i : after >= 0 ? after : before >= 0 ? before + 1 : Math.min(s.at, list.length);
  jrBeside();
  if (now) {   // (what is being saved, or was since this answer was asked for, is on it already: jrLaySaved)
    const typed = jrSheetSave() || s.note.value.trim() !== s.sent.trim() || document.activeElement === s.note, pic = (t) => JSON.stringify([t.open, t.exit_ts, t.exit, t.entry, t.qty]), other = pic(now) !== pic(s.t);
    s.t = now;
    if (!typed) { s.note.value = now.note; s.sent = now.note; }
    if (other) jrPicture(now);   // its exit came in, or more was added
  }
  jrSheetText();
}
$('#jr-t-prev').onclick = () => jrStep(-1);
$('#jr-t-next').onclick = () => jrStep(1);
jrDlg.querySelector('.jr-x').onclick = () => jrSheetClose();
$('#jr-t-show').onclick = async () => {
  const t = JR.sheet?.t;
  if (!t || !jrMayDraw(t)) return;
  const back = { sheet: jrId(t) };
  if (await jrSheetClose()) journalDraw(t, back);
};

// Its picture: 1-minute bars (a long trade's in fives and more) around it, the level it was taken at with the touch's
// band, entry, exit, and the best and worst price while it was on.
async function jrPicture(t) {
  const sym = t.lv?.bars || tradeChart(t.symbol), k = `${sym}|${t.pic}`, cv = $('#jr-t-pic'), none = $('#jr-t-nopic');
  none.hidden = true;
  let d = JR.pics.get(k);
  if (!d) {
    jrCanvas(cv);
    try {
      d = S.instruments[sym] ? await api('GET', `/api/journal/bars?${new URLSearchParams({ symbol: sym, start: t.pic[0], end: Math.max(...t.pic) })}`) : { step: 1, bars: [] };
      if (!t.open && Math.max(...t.pic) < Date.now() - 60_000) { JR.pics.set(k, d); if (JR.pics.size > 40) JR.pics.delete(JR.pics.keys().next().value); }
    } catch { d = { step: 1, bars: [] }; }
  }
  if (JR.sheet && jrId(JR.sheet.t) === jrId(t)) { JR.sheet.bars = d; none.hidden = d.bars.length > 0; jrPictureDraw(cv, t, d); }
}
const jrLevelColor = (name) => (name === 'P' ? NT.pivot : name[0] === 'R' ? NT.res : NT.sup);
function jrSpread(labels, lo, hi, gap) {   // labels on one edge, each near its own price, none over another
  const a = [...labels].sort((x, y) => x.y - y.y);
  a.forEach((l, i) => { l.at = Math.max(l.y, i ? a[i - 1].at + gap : lo); });
  for (let i = a.length - 1; i >= 0; i--) a[i].at = Math.min(a[i].at, i === a.length - 1 ? hi : a[i + 1].at - gap);
  return a;
}
function jrPictureDraw(cv, t, d) {
  const g = jrCanvas(cv), bars = d.bars, lv = t.lv || {}, f = (v) => jrPx(t, v);
  cv.setAttribute('aria-label', `${jrName(t)}: in at ${f(t.entry)}, out at ${f(t.exit)}. ${jrLevelText(t)}`);
  if (!g || !bars.length) return;
  const { ctx, W, H } = g, gut = 96, w = W - gut, top = 6, h = H - top - 20, n = bars.length, slot = w / n, long = t.side === 'long';
  const best = t.mfe == null ? null : t.entry + (long ? t.mfe : -t.mfe), worst = t.mae == null ? null : t.entry - (long ? t.mae : -t.mae);
  let hi = Math.max(...bars.map((b) => b[2]), t.entry, t.exit ?? -Infinity), lo = Math.min(...bars.map((b) => b[3]), t.entry, t.exit ?? Infinity);
  const near = lv.price != null && lv.price <= hi + (hi - lo) * 0.6 && lv.price >= lo - (hi - lo) * 0.6;   // a level far off would flatten the bars
  if (near) { hi = Math.max(hi, lv.price + (lv.band || 0)); lo = Math.min(lo, lv.price - (lv.band || 0)); }
  const pad = (hi - lo || 1) * 0.05, y = (v) => top + (hi + pad - v) / (hi - lo + 2 * pad) * h, x = (i) => (i + 0.5) * slot, idx = (ts) => Math.max(0, barIndexTo(bars.map((b) => ({ t: b[0] })), ts));
  const labels = [], at = lv.state === 'touch' || lv.state === 'after', gold = css('--accent-hi');
  if (near) {
    const c = jrLevelColor(lv.name);
    if (at && lv.band) { ctx.globalAlpha = 0.16; ctx.fillStyle = c; ctx.fillRect(0, y(lv.price + lv.band), w, y(lv.price - lv.band) - y(lv.price + lv.band)); ctx.globalAlpha = 1; }
    ctx.strokeStyle = c; ctx.lineWidth = at ? 1.8 : 1.2; ctx.setLineDash(at ? [] : [5, 4]);
    ctx.beginPath(); ctx.moveTo(0, y(lv.price)); ctx.lineTo(w, y(lv.price)); ctx.stroke(); ctx.setLineDash([]);
    labels.push({ y: y(lv.price), text: `${lv.name} ${f(lv.price)}`, c });
  }
  bars.forEach((b, i) => {
    ctx.fillStyle = b[4] >= b[1] ? C.up : C.down;
    ctx.fillRect(x(i) - 0.5, y(b[2]), 1, Math.max(1, y(b[3]) - y(b[2])));
    const bw = Math.max(1, slot * 0.68);
    ctx.fillRect(x(i) - bw / 2, y(Math.max(b[1], b[4])), bw, Math.max(1, Math.abs(y(b[1]) - y(b[4]))));
  });
  const xe = x(idx(t.entry_ts)), xo = t.exit_ts == null || t.exit == null ? null : x(idx(t.exit_ts));
  for (const [v, word] of [[best, 'best'], [worst, 'worst']]) {
    if (v == null) continue;
    ctx.strokeStyle = css('--fg-dim'); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(xe, Math.round(y(v)) + 0.5); ctx.lineTo(xo ?? w, Math.round(y(v)) + 0.5); ctx.stroke();
    labels.push({ y: y(v), text: `${word} ${f(v)}`, c: css('--fg-dim') });
  }
  if (xo != null) { ctx.strokeStyle = gold; ctx.lineWidth = 1.2; ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(xe, y(t.entry)); ctx.lineTo(xo, y(t.exit)); ctx.stroke(); ctx.setLineDash([]); }
  if (lv.state === 'after' && near) { ctx.fillStyle = jrLevelColor(lv.name); ctx.strokeStyle = '#000'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(x(idx(lv.touched)), y(lv.price), 4, 0, 7); ctx.fill(); ctx.stroke(); }
  const mark = (px, v, dir) => {   // ▸ its tip on the entry's bar, ◂ on the exit's
    ctx.beginPath(); ctx.moveTo(px - dir * 2, y(v)); ctx.lineTo(px - dir * 12, y(v) - 6); ctx.lineTo(px - dir * 12, y(v) + 6); ctx.closePath();
    ctx.fillStyle = gold; ctx.strokeStyle = '#000'; ctx.lineWidth = 1; ctx.fill(); ctx.stroke();
  };
  mark(xe, t.entry, 1);
  labels.push({ y: y(t.entry), text: `in ${f(t.entry)}`, c: gold });
  if (Math.abs(t.first_price - t.entry) > 1e-9 && t.first_price <= hi + pad && t.first_price >= lo - pad) {
    ctx.strokeStyle = gold; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(xe, y(t.first_price), 3.5, 0, 7); ctx.stroke();
    labels.push({ y: y(t.first_price), text: `first ${f(t.first_price)}`, c: gold });
  }
  if (xo != null) { mark(xo, t.exit, -1); labels.push({ y: y(t.exit), text: `out ${f(t.exit)}`, c: gold }); }
  ctx.font = `600 11px ${css('--font')}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
  for (const l of jrSpread(labels, top + 6, top + h - 4, 13)) {
    ctx.strokeStyle = l.c; ctx.globalAlpha = 0.6; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(w + 1, l.y); ctx.lineTo(w + 9, l.at); ctx.stroke(); ctx.globalAlpha = 1;
    ctx.fillStyle = l.c; ctx.fillText(l.text, w + 12, l.at);
  }
  ctx.fillStyle = css('--fg-dim'); ctx.font = `11px ${css('--font')}`; ctx.textBaseline = 'alphabetic';
  let end = -9;
  for (const [ts, px, keep] of [[t.entry_ts, xe, 1], [t.exit_ts, xo, 1], [bars[0][0], 0, 0], [bars[n - 1][0], w, 0]].filter((a) => a[0] != null && a[1] != null).sort((a, b) => a[1] - b[1])) {
    const text = ax.hm.format(ts), tw = ctx.measureText(text).width, tx = Math.max(0, Math.min(w - tw, px - tw / 2));
    if (tx < end + 6) { if (!keep) continue; }
    if (tx >= end + 6) { ctx.fillText(text, tx, H - 5); end = tx + tw; }
  }
  ctx.textAlign = 'right';
  ctx.fillText(d.step === 1 ? '1-minute bars' : `${d.step}-minute bars`, W - 2, H - 5);
}
new ResizeObserver(() => { const s = JR.sheet; if (s?.bars) requestAnimationFrame(() => { if (JR.sheet === s) jrPictureDraw($('#jr-t-pic'), s.t, s.bars); }); }).observe($('#jr-t-pic'));

// ---- a trade on the chart -------------------------------------------------------------------------------------------------------------------------
const jrLater = (ts) => !!S.replay && ts >= S.replay.at;   // at or after the replay's clock: not shown yet
function jrMayDraw(t) {
  if (!S.instruments[tradeChart(t.symbol)]) { toast(`${t.symbol} is not a chart symbol here`); return false; }
  if (!TK_MULTI && jrLater(t.entry_ts)) { toast("That trade is later than the replay's clock."); return false; }
  return true;
}
function jrMarkOf(t) {
  const lv = t.lv || {}, at = lv.state === 'touch' || lv.state === 'after';
  return { source: t.source || (t.made ? 'practice' : 'live'), id: t.key ? jrId(t) : `${t.symbol}\n${t.entry_ts}`, symbol: t.symbol, side: t.side, qty: t.qty, entry_ts: t.entry_ts, exit_ts: t.exit_ts ?? null, entry: t.entry, exit: t.exit ?? null, net: t.net ?? null,
    level: at ? { name: lv.name, price: lv.price, from_ts: lv.touched ?? t.entry_ts - 30 * 60_000, date: lv.date || null } : null };
}
// Its entry is in the part of the chart shown now
function jrMarkSeen() {
  const r = jrMarkOn() && S.bars.length ? chart.timeScale().getVisibleLogicalRange() : null, i = r ? barIndexTo(S.bars, JR.mark.entry_ts) : -1;
  return i >= 0 && i >= r.from && i <= r.to;
}
// The same symbol's other bars are asked for (another timeframe, RTH or all hours): a drawn trade in view stays in view
function journalStay() { if (jrMarkSeen()) S.goTo = { sym: S.symbol, ms: JR.mark.entry_ts }; }
// Goes to a trade and draws it (practice trading's results use it too): the same one again, while it is in view, takes it
// off. back: where ↩ goes
function journalDraw(t, back = null) {
  if (!jrMayDraw(t)) return;
  const mark = jrMarkOf(t);
  if (JR.mark?.id === mark.id && !back && !TK_MULTI && jrMarkSeen()) { journalMark(null); return; }
  if (!TK_MULTI) JR.back = { src: JR.src, only: [...JR.only], sym: jrSymTick(), full: JR.full, top: jrScroller().scrollTop, sheet: back?.sheet || null, on: journalOpen() };
  if (JR.full) jrFullClose();
  if (phoneLayout()) setSide(false);
  if (!TK_MULTI) journalMark(mark);
  journalShow({ ...t, mark });
}
// The trade drawn on this chart (null: none). false: it is later than the replay's clock, so nothing moves
function journalMark(mark) {
  if (mark && jrLater(mark.entry_ts)) { toast("That trade is later than the replay's clock."); return false; }
  JR.mark = mark;
  jrMarkRow();
  jrPrim.update();
  return true;
}
const jrPrim = {
  p: null,
  views: [{ zOrder: () => 'top', renderer: () => (jrPrim.p && JR.mark ? { draw: (target) => target.useMediaCoordinateSpace(({ context }) => { try { jrMarkDraw(context); } catch (e) { console.error('journal.js', e); JR.mark = null; } }) } : null) }],
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(jrPrim);
const jrMarkOn = () => JR.mark && tradeChart(JR.mark.symbol) === S.symbol && !S.ext && !jrLater(JR.mark.entry_ts);
function jrMarkDraw(ctx) {
  const m = JR.mark;
  jrMarkRow();   // its row says no more than the replay's clock allows
  if (!jrMarkOn() || !S.bars.length) return;
  const ts = chart.timeScale(), closed = m.exit_ts != null && m.exit != null && !jrLater(m.exit_ts), gold = css('--accent-hi');
  const at = (ms) => { const i = tradeBar(ms) ?? barIndexTo(S.bars, ms); return i < 0 ? null : logicalX(ts, i); };   // (an RTH chart has no bar for a night fill: the last one before it)
  const x0 = at(m.entry_ts), y0 = candles.priceToCoordinate(m.entry), x1 = closed ? at(m.exit_ts) : null, y1 = closed ? candles.priceToCoordinate(m.exit) : null;
  ctx.save();
  if (m.level) {
    const y = candles.priceToCoordinate(m.level.price), a = at(m.level.from_ts) ?? (x0 == null ? null : logicalX(ts, 0)), b = x1 ?? logicalX(ts, S.bars.length - 1), c = jrLevelColor(m.level.name);
    if (y != null && a != null && b != null) {
      ctx.strokeStyle = c; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(a - 6, y); ctx.lineTo(b + 6, y); ctx.stroke();
      const text = `${m.level.name} ${m.level.price.toFixed(S.instruments[S.symbol]?.decimals ?? 2)}${m.level.date ? ` · ${jrDate(m.level.date)}` : ''}`;
      ctx.font = `600 11px ${css('--font')}`;
      ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      const w = ctx.measureText(text).width;
      ctx.globalAlpha = 0.8; ctx.fillStyle = S.cs?.bg || NT.bg; ctx.fillRect(a - 14 - w, y - 8, w + 6, 16); ctx.globalAlpha = 1;
      ctx.fillStyle = c; ctx.fillText(text, a - 11, y);
    }
  }
  const ring = (x, y) => { for (const [w, c] of [[4.5, S.cs?.bg || NT.bg], [2, gold]]) { ctx.lineWidth = w; ctx.strokeStyle = c; ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.stroke(); } };
  if (x0 != null && y0 != null && x1 != null && y1 != null) { ctx.strokeStyle = gold; ctx.lineWidth = 1.5; ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke(); ctx.setLineDash([]); }
  if (x0 != null && y0 != null) ring(x0, y0);
  if (x1 != null && y1 != null) ring(x1, y1);
  ctx.restore();
}
// The legend's last row while a trade is drawn: what it is, back to where it came from, and off
const jrMarkEl = jrEl('div', { id: 'jr-mark', className: 'lg-row', hidden: true }, jrEl('span', { className: 'lg-t' }),
  jrEl('button', { type: 'button', className: 'lg-b jr-back', textContent: '↩', title: 'Back to the journal', onclick: () => jrGoBack() }),
  jrEl('button', { type: 'button', className: 'lg-b', textContent: '✕', title: 'Take the trade off the chart (Esc)', onclick: () => journalMark(null) }));
jrMarkEl.querySelector('.jr-back').setAttribute('aria-label', 'Back to the journal');
jrMarkEl.lastChild.setAttribute('aria-label', 'Take the trade off the chart');
$('#overlay').append(jrMarkEl);
function jrMarkRow() {
  const m = JR.mark, on = !!jrMarkOn();
  if (jrMarkEl.hidden === on) { jrMarkEl.hidden = !on; placeAmtDash(); jrMarkPlace(); }
  if (!on) return;
  const text = `${m.source === 'practice' ? 'Practice trade' : 'Trade'}: ${m.side} ${m.qty} · ${jrWhen(m.entry_ts)}${m.exit_ts != null && !jrLater(m.exit_ts) && m.net != null ? ` · ${jrMoney(m.net)}` : ''}`;
  if (jrMarkEl.firstChild.textContent !== text) jrMarkEl.firstChild.textContent = text;
  jrMarkEl.querySelector('.jr-back').hidden = TK_CELL !== null || !JR.back;
}
// Never under the Toolkit's dashboard, whose layer is over the legend's (on an iPad upright ↩ and ✕ lay there): below it then
function jrMarkPlace() {
  const d = $('#amt-dash'), st = jrMarkEl.style, own = parseFloat(st.marginTop) || 2;
  let to = '';
  if (!jrMarkEl.hidden && !d.hidden) {
    const r = jrMarkEl.getBoundingClientRect(), b = d.getBoundingClientRect(), top = r.top - own + 2;
    if (top < b.bottom && top + r.height > b.top && r.left < b.right && r.right > b.left) to = `${Math.ceil(b.bottom - top + 6)}px`;
  }
  if (st.marginTop !== to) st.marginTop = to;
}
{ const ro = new ResizeObserver(jrMarkPlace); ro.observe($('#amt-dash')); ro.observe($('#overlay')); }
async function jrGoBack() {   // the same source, filters, place in the list and trade
  const b = JR.back;
  if (!b) return;
  const moved = b.src !== JR.src || JSON.stringify(b.only) !== JSON.stringify(JR.only) || b.sym !== jrSymTick();
  if (moved) { jrSource(b.src, b.only); $('#jr-sym').checked = b.sym; JR.want = 0; }
  if (!journalOpen()) document.querySelector('.tabs button[data-tab="journal"]').click(); else if (moved && !b.full) journalLoad();
  if (b.full) jrFullOpen();
  for (let i = 0; i < 100 && (!JR.data || (b.full && !JR.data.groups) || jrHosts()[0].classList.contains('wait')); i++) await new Promise((r) => setTimeout(r, 50));
  jrScroller(b.full).scrollTop = b.top;
  const t = b.sheet && JR.data?.trades.find((x) => jrId(x) === b.sheet);
  if (t) jrSheetOpen(t);
}

// ---- from other parts of the app -------------------------------------------------------------------------------------------------------------------
// Opens the Journal tab on a source; with an account, only it (for this look). Practice: every period, so what was just
// practiced is there.
function journalView({ source = 'live', account = '' } = {}) {
  if (JR.full) jrFullClose();
  $('#jr-sym').checked = false;
  jrSource(source === 'practice' ? 'practice' : 'live', account ? [{ id: `account:${account}`, label: account }] : []);
  if (JR.src === 'practice') { Object.assign(JR.view.practice, { range: 'all', asking: false }); jrKeep(); }
  JR.want = 0;
  document.querySelector('.tabs button[data-tab="journal"]').click();   // which asks
}

// ---- CSV --------------------------------------------------------------------------------------------------------------------------------------------
const JR_CSV = ['Trade date', 'Account', 'Symbol', 'Contract', 'Side', 'Size', 'Contracts traded', 'Entry time CT', 'Exit time CT', 'Entry time UTC', 'Exit time UTC', 'Entry', 'Exit', 'Points', 'Gross', 'Commission',
  'Net', 'MAE', 'MFE', 'Held seconds', 'Status', 'Level match', 'Why unknown', 'Level', 'Level price', 'Distance points', 'Distance % of average day', 'Touched CT', 'Fade or with', 'Prior-day levels', 'Tags', 'Note', 'Source', 'Practiced CT', 'Mark'];
const jrStamp = (zone) => { const f = new Intl.DateTimeFormat('sv-SE', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }); return (ms) => (ms == null ? '' : f.format(ms)); };
function jrCsvRow(t, ct, utc) {
  const n = (v) => (v == null ? '' : Number(v.toFixed(10))), lv = t.lv || {};
  return [t.date || '', t.account, t.symbol, t.contract, t.side, t.qty, t.traded, ct(t.entry_ts), ct(t.exit_ts), utc(t.entry_ts), utc(t.exit_ts), n(t.entry), n(t.exit), n(t.points), n(t.gross), n(t.commission), n(t.net), n(t.mae), n(t.mfe),
    t.held == null ? '' : Math.round(t.held / 1000), t.open ? 'open' : t.net == null ? 'exit unseen' : 'closed', { touch: 'at the touch', after: 'after the reaction', away: 'no' }[lv.state] || 'unknown', lv.why ? JR_WHY[lv.why] || lv.why : '',
    lv.name || '', n(lv.price), n(lv.dist), n(lv.pct), ct(lv.touched), lv.act ? JR_ACT[lv.act] : '', (lv.on || []).map(([k]) => k).join('; '), t.tags.join('; '), t.note, JR.src, ct(t.made), t.mark || ''];
}
async function jrCsv() {
  const ct = jrStamp('America/Chicago'), utc = jrStamp('UTC');
  try {
    const all = [];
    let j;
    do { j = await api('GET', `/api/journal/report?${jrQuery({ limit: 20000, offset: all.length })}`); all.push(...j.trades); } while (j.trades.length && all.length < j.total);
    if (!all.length) { toast('No trades to save.'); return; }
    Csv.save(`journal_${JR.src === 'practice' ? 'practice_' : ''}${j.from}_${j.to}.csv`, JR_CSV, all.map((t) => jrCsvRow(t, ct, utc)));
    toast(`Saved ${jrPl(all.length, 'trade')}`);
  } catch (e) { fail(e); }
}

// ---- keys: Esc closes the top one; ← → go through the trades; nothing typed here reaches the chart's shortcuts ------------------------------------------
const jrOpenDlg = () => [jrDlg, jrSet, jrFull].find((d) => !d.hidden);
function jrKeys(e, d) {
  const typing = e.target.matches?.('input, textarea, select');
  if (jrMenuFor && e.key === 'Escape') { const b = jrMenuFor; jrMenuClose(); b.focus?.(); return; }
  if (e.key === 'Escape') { if (d === jrDlg) jrSheetClose(); else if (d === jrSet) jrSetClose(); else jrFullClose(); return; }
  if (d !== jrDlg || e.altKey || e.shiftKey) return;
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); jrNoteFlush(); jrDlg.querySelector('.sheet').focus(); return; }   // out of the note: → goes on
  if (typing || e.ctrlKey || e.metaKey) return;
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); jrStep(e.key === 'ArrowLeft' ? -1 : 1); }
}
for (const d of [jrDlg, jrSet, jrFull]) {
  d.addEventListener('keydown', (e) => { e.stopPropagation(); jrKeys(e, d); });
  d.addEventListener('pointerdown', (e) => { if (e.target === d) { if (d === jrDlg) jrSheetClose(); else if (d === jrSet) jrSetClose(); else jrFullClose(); } });
}
jrMenu.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') { const b = jrMenuFor; jrMenuClose(); b?.focus?.(); } });
document.addEventListener('keydown', (e) => {
  if (jrMenuFor && e.key === 'Escape' && !jrMenu.contains(e.target)) { const b = jrMenuFor; e.stopPropagation(); jrMenuClose(); b.focus(); return; }   // (a tap on its text leaves the focus on the page)
  const d = jrOpenDlg();
  if (d) {   // the focus went with something drawn again: the key is still the dialog's
    if (d.contains(e.target) || e.target.closest?.('#ask-dlg, #ctx, #jr-menu') || !$('#ask-dlg').hidden || !$('#cn-dlg').hidden) return;   // (Connections opened from its line on Jigsaw is in front)
    e.stopPropagation();
    jrKeys(e, d);
    return;
  }
  // Esc takes the drawn trade off, when nothing else on the page is Esc's
  if (e.key !== 'Escape' || !jrMarkOn() || S.placing || S.anchoring || S.replayPick || !$('#quick').hidden) return;
  const D = drawings.state, busy = D.creating || D.selected || D.tool !== 'select' || D.measure;
  if (busy || [...document.querySelectorAll('.modal, #ctx, #tf-menu, #st-menu, #cs-menu, #ws-menu, #tz-menu, #draw-tree')].some((x) => !x.hidden)) return;
  if (!e.target.closest?.('input, textarea, select')) journalMark(null);
}, true);

if (journalOpen() && Object.keys(S.instruments || {}).length) journalLoad();   // the page was told hello before this file was here
