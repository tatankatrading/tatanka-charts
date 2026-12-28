'use strict';
/* Tatanka Charts front end. One chart, watchlist and alerts; all state lives on the server. */
const L = window.LightweightCharts;
const $ = (s) => document.querySelector(s);
// Browser storage. In a multi-chart layout each chart keeps its own per-chart settings (layout.js, tkCellKey), starting
// from the first chart's; a change to anything a workspace holds saves the open workspace (the page around the charts
// hears a chart's changes through the storage event).
let workspaces = null;   // layout.js createWorkspaces(), on the page itself (not in a chart of a layout)
let linkedChange = false;   // a chart of a layout applying a linked chart's symbol or timeframe: not passed on again
let specForced = '';   // a timeframe the chart's data source forced on it (free data has fewer): not passed on either
const local = {
  get(k, d) {
    try { return localStorage.getItem(tkCellKey(k)) ?? d; } catch { return d; }
  },
  set(k, v) {
    if (tkWaiting() && tkInWorkspace(k)) return;   // this window is about to open a workspace another one opened (layout.js)
    try { localStorage.setItem(tkCellKey(k), v); } catch { /* private mode */ }
    if (workspaces) workspaces.dirty(k);
  },
  del(k) {
    if (tkWaiting() && tkInWorkspace(k)) return;
    try { localStorage.removeItem(tkCellKey(k)); } catch { /* private mode */ }
    if (workspaces) workspaces.dirty(k);
  },
};
if (TK_CELL !== null) document.body.classList.add('cell');
// The installed app on an iPhone: the page is as tall as the viewport iOS reports, never taller. iOS can report one a
// status bar short of the screen; what lies below it is sometimes drawn and sometimes cut off (it hid the page bar at
// the bottom), so nothing goes there. Short like that, the home indicator is below the page: no room kept for it
// (style.css, body.ios-app, body.ios-short).
if (navigator.standalone && /iPhone/.test(navigator.userAgent)) {
  const fitScreen = () => {
    const long = Math.max(screen.width, screen.height), short = Math.min(screen.width, screen.height);
    const full = matchMedia('(orientation: landscape)').matches ? short : long;
    document.documentElement.style.setProperty('--app-h', `${innerHeight}px`);
    document.body.classList.toggle('ios-short', innerHeight < full - 20);
  };
  document.body.classList.add('ios-app');
  fitScreen();
  addEventListener('resize', fitScreen);
  addEventListener('orientationchange', () => setTimeout(fitScreen, 250));
}
// The keyboard can leave the page scrolled when it closes (iOS): put it back, or what is drawn and what a tap hits drift
// apart.
document.addEventListener('focusout', () => setTimeout(() => {
  if (!document.activeElement?.matches?.('input, textarea, select') && (scrollX || scrollY)) scrollTo(0, 0);
}, 60));
if (TK_CELL) {   // a chart of a layout takes the first chart's settings once (when it first opens), then keeps its own
  try {
    if (localStorage.getItem(tkCellKey('seeded')) === null) {
      // but not an anchored VWAP moved there from the old one-per-symbol anchor (avMigrate): that one stays on one chart
      const noOld = (a) => (Array.isArray(a) ? a.filter((x) => !x?.old) : a);
      const own = (k, v) => {
        try {
          const o = JSON.parse(v);
          if (k === 'avwaps') return JSON.stringify(noOld(o));
          if (k === 'chartTabs' && Array.isArray(o)) return JSON.stringify(o.map((t) => (t?.own?.avwaps ? { ...t, own: { ...t.own, avwaps: noOld(t.own.avwaps) } } : t)));
        } catch { /* as it is */ }
        return v;
      };
      for (const k of TK_PER_CHART) {
        const ck = tkCellKey(k), v = localStorage.getItem(k);
        if (localStorage.getItem(ck) === null && v !== null) localStorage.setItem(ck, own(k, v));
      }
      localStorage.setItem(tkCellKey('seeded'), '1');
    }
  } catch { /* private mode */ }
}
if (TK_MULTI) { document.body.classList.add('multi'); document.getElementById('grid').hidden = false; }

const TF_GROUPS = [
  ['Seconds', 's', [1, 5, 10, 15, 30], 'built from the trades'],
  ['Minutes', 'm', [1, 2, 3, 5, 10, 15, 20, 30, 45]],
  ['Hours', 'h', [1, 2, 3, 4, 6, 8, 12]],
  ['Days, weeks, months', '', ['1D', '2D', '3D', '1W', '2W', '1M', '3M', '6M', '12M'], 'trade dates (futures: 17:00-16:00 CT sessions), Monday-Friday weeks, calendar months'],
  ['Ticks', 't', [100, 250, 500, 1000, 1500, 2000, 3000, 5000], 'trades per bar'],
  ['Volume', 'v', [500, 1000, 2500, 5000, 10000], 'contracts per bar'],
  ['Range', 'r', [4, 6, 8, 10, 12, 16, 20, 30, 40], 'ticks high to low'],
  ['Renko', 'k', [2, 4, 6, 8, 10, 12, 16, 20], 'brick size in ticks'],
];
const DEFAULT_FAVS = ['1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M', '2000t', '16r'];
const SPEC_RE = /^(\d+[smhtvrk]|\d+[DWM])$/;
const UNIT_ORDER = 'smhDWMtvrk';
// Custom timeframes' limits (chartsrv/bars.py): seconds below a minute, up to 365 days, 52 weeks, 12 months.
const TF_MAX = { s: 59, D: 365, W: 52, M: 12 };
const specLabel = (spec) => (/k$/.test(spec) ? `Renko ${parseInt(spec, 10)}` : spec);   // 8k: Renko bricks of 8 ticks
const calSpec = (spec = S.spec) => /^\d+[DWM]$/.test(spec);   // a bar per session(s), week(s) or month(s)
const specKey = (s) => [UNIT_ORDER.indexOf(s.slice(-1)), parseInt(s, 10)];
const bySpec = (a, b) => { const [ua, na] = specKey(a), [ub, nb] = specKey(b); return ua - ub || na - nb; };
function loadTfCustom() {
  try { const t = JSON.parse(local.get('tfCustom', '[]')); return Array.isArray(t) ? t.filter((x) => SPEC_RE.test(x)) : []; } catch { return []; }
}
function loadFavs() {
  try {
    let f = JSON.parse(local.get('favs', ''));
    if (Array.isArray(f)) {
      if (local.get('favsLong', '') !== '1') {   // once: the 4-hour, daily, weekly and monthly charts on the toolbar
        f = [...new Set([...f, '4h', '1D', '1W', '1M'])];
        local.set('favs', JSON.stringify(f));
      }
      local.set('favsLong', '1');
      return f.filter((s) => SPEC_RE.test(s));
    }
  } catch { /* default */ }
  local.set('favsLong', '1');
  return DEFAULT_FAVS.slice();
}
// The NinjaTrader chart (the built-in study set): Tatanka AMT Toolkit, If/Then Bias Table, Level Lines, Gap Analysis,
// HTF EMA and the price line, with executions shown. Those are on by default and nothing else.
const NT_CHART_SET = ['amt', 'ifthen', 'lines', 'gap', 'hema'];
const VP_KINDS = ['aavp', 'pvp', 'prof'];   // Tatanka Auto Anchored, Periodic and Session Volume Profile
const TATANKA_SET = [...NT_CHART_SET, 'tpo', ...VP_KINDS, 'dsma'];   // the Tatanka indicators with NinjaTrader settings
const STUDY_DEFAULTS = { lv: false, ve: false, vr: false, b1: false, b2: false, b3: false, prof: false, aavp: false, pvp: false, right: 'off', fp: 'off', amtDash: true,
  big: false, fills: true, econ: false, heads: false, tpo: false, dsma: false, orng: false, lvidx: false, ...Object.fromEntries(NT_CHART_SET.map((k) => [k, true])) };
// Studies a chart can have several of, as NinjaTrader adds an indicator twice: the first is its own key ('pvp'), the
// others 'pvp_2' to 'pvp_4', each with its own settings (tabSet), drawing and requests, on and off by S.st as the first.
// One is there while S.st has its key (instAdd, instRemove). Level Lines 2: its range and levels this chart's own
// (NinjaTrader's Sharing mode Off), the first's the symbol's.
const MULTI = ['hema', 'aavp', 'pvp', 'prof', 'lines'];
const INST_MAX = 4;   // of each
const INST_RE = /^(hema|aavp|pvp|prof|lines)_([2-9])$/;
const baseOf = (k) => INST_RE.exec(k)?.[1] ?? k;
const instNo = (k) => Number(INST_RE.exec(k)?.[2] || 1);
const instKeys = (base) => [base, ...Object.keys(S.st).filter((k) => INST_RE.test(k) && baseOf(k) === base && instNo(k) <= INST_MAX)
  .sort((a, b) => instNo(a) - instNo(b))];
const vpKeys = () => VP_KINDS.flatMap(instKeys);
const ST_PRESET = 2;   // bumped when the defaults change in a way every device should take once
let stReset = false;
function loadStudies() {
  let st = {};
  try { st = JSON.parse(local.get('studies', '{}')) || {}; } catch { /* defaults */ }
  return studiesFrom(st, true);
}
function studiesFrom(st, note = false) {
  st = st && typeof st === 'object' ? { ...st } : {};
  // Once for every saved state, wherever it comes from (this device, or a workspace saved before): start from what
  // the NinjaTrader chart set shows. The mark travels with the studies, so a workspace opened elsewhere takes it too.
  if ((Number(st._preset) || 0) < ST_PRESET) {
    if (note) stReset = Object.keys(st).length > 0;
    st = {};
  }
  if (typeof st.prof === 'string') st.prof = st.prof !== 'off';   // the ETH / RTH session profiles became the Session Volume Profile
  delete st.undefined;   // saved by the AMT Toolkit's Profile buttons before they were told apart from the studies'
  for (const k of Object.keys(st)) if (INST_RE.test(k) && (typeof st[k] !== 'boolean' || instNo(k) > INST_MAX)) delete st[k];
  // the modes the right-edge profile and the footprint turn back on with, this chart's (stModeOf)
  const modes = st._modes && typeof st._modes === 'object' ? Object.entries(st._modes).filter(([k, v]) => ['right', 'fp'].includes(k) && typeof v === 'string' && v !== 'off') : [];
  if (modes.length) st._modes = Object.fromEntries(modes); else delete st._modes;
  return { ...STUDY_DEFAULTS, ...st, _preset: ST_PRESET };
}
const S = {
  symbol: local.get('sym', 'ES'), spec: local.get('spec', '5m'), st: loadStudies(),
  bars: [], rangeProfile: null, anchoring: false,
  favs: loadFavs(), tfCustom: loadTfCustom(), instruments: {}, levels: {}, alerts: [], events: [], quotes: {},
  subId: 0, kind: 'time', seqTime: new Map(), placing: false, ws: null, retry: 0, lastBar: null, hovering: false,
  loadedKey: '', loadedSym: '', loadNote: '',   // whose bars are on the chart (symbol, timeframe, session); what it waits for
};
// Chart tabs, as on a NinjaTrader chart window: each is a symbol and bar type. Each tab has its own indicators (the
// studies, indicators, their order, hidden ones, and its own Tatanka settings) unless it is linked to the chart's
// shared set (link). Drawings are the symbol's, on every tab of it, unless one is made for its tab only. Kept per
// chart in the workspace; the open tab sets the chart's symbol and timeframe at start.
const TABS_MAX = 30;
const TAB_NAME_MAX = 32;
const TAB_ID = /^[A-Za-z0-9_-]{1,24}$/;
function newTabId() { return `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`; }
const rawLocal = (k, d) => { try { const v = JSON.parse(local.get(k, '')); return v ?? d; } catch { return d; } };
// The chart's shared set, as saved: what linked tabs show (and what each tab started from).
const rawSet = () => { const o = rawLocal('indSet', {}); return o && typeof o === 'object' && !Array.isArray(o) ? o : {}; };
const sharedStudies = () => ({ st: rawLocal('studies', {}), inds: rawLocal('inds', []), layers: rawLocal('layers', []), hidden: rawLocal('stHidden', {}), set: rawSet(),
  avwaps: rawLocal('avwaps', []), vwaps: rawLocal('vwaps', {}), orngs: rawLocal('orngs', {}) });
let cmpLines = [], cmpSeq = 0;   // the compared symbols' lines (compare, below): [{ sym, color, series, id, bars, timer }]
let tabsNew = false;   // a tab got its id (or its own indicators) here: saved at once, so a reload keeps them
// A chart of a layout starts as a copy of the first chart's tabs. The copies take ids of their own, or a drawing kept to
// one tab (This tab only) would show on both charts: any id a chart before this one has is replaced (also in layouts
// saved before).
const tabIdsTaken = new Set();
for (let c = 0; c < (TK_CELL || 0); c++) {
  try { for (const x of JSON.parse(localStorage.getItem(c ? `c${c}.chartTabs` : 'chartTabs')) || []) tabIdsTaken.add(x?.id); } catch { /* none */ }
}
S.tabs = (() => {
  try {
    const t = JSON.parse(local.get('chartTabs', ''));
    const ok = Array.isArray(t) ? t.filter((x) => x && typeof x.sym === 'string' && SPEC_RE.test(x.spec)).slice(0, TABS_MAX)
      .map((x) => ({ id: TAB_ID.test(x.id || '') && !tabIdsTaken.has(x.id) ? x.id : (tabsNew = true, newTabId()), sym: x.sym, spec: x.spec,
        ...(typeof x.name === 'string' && x.name.trim() ? { name: x.name.trim().slice(0, TAB_NAME_MAX) } : {}),
        ...(x.link === true ? { link: true } : x.own && typeof x.own === 'object' ? { own: x.own } : {}),
        ...(x.drawLocal === true ? { drawLocal: true } : {}), ...(x.look && typeof x.look === 'object' ? { look: x.look } : {}),
        ...(Array.isArray(x.cmp) && x.cmp.every((c) => typeof c === 'string') ? { cmp: x.cmp.slice(0, 3), cmpMode: typeof x.cmpMode === 'string' ? x.cmpMode : '' } : {}) })) : [];
    if (ok.length) return ok;
  } catch { /* one tab */ }
  tabsNew = true;
  return [{ id: newTabId(), sym: S.symbol, spec: S.spec }];
})();
for (const t of S.tabs) if (!t.link && !t.own) { t.own = sharedStudies(); tabsNew = true; }   // tabs from before: their own copy of what they showed
S.tab = Math.min(S.tabs.length - 1, Math.max(0, Math.round(Number(local.get('chartTab', '0'))) || 0));
// Each tab has its own chart look: the ⚙ chart settings, price bars on or off, RTH or all hours, the price scale's mode,
// the footprint's settings, the AMT dashboard folded or not. Tabs from before start from what they all showed; the
// open tab's look is the chart's at start.
function lookSaved() {
  const json = (k) => { try { const o = JSON.parse(local.get(k, '{}')); return o && typeof o === 'object' ? o : {}; } catch { return {}; } };
  return { cs: json('chartSet'), barsOff: local.get('barsOff', '0') === '1', rth: local.get('rthOnly', '0') === '1',
    scale: local.get('scaleMode', local.get('scaleLog', '0') === '1' ? 'log' : ''), fp: json('fpSet'), amt: local.get('amtCollapsed', '') };
}
{
  const saved = lookSaved();   // what is missing from a tab's look (all of it, or what came after it was saved)
  for (const t of S.tabs) if (!t.look || Object.keys(saved).some((k) => !(k in t.look))) { t.look = { ...saved, ...(t.look || {}) }; tabsNew = true; }
  const lk = S.tabs[S.tab].look;
  local.set('chartSet', JSON.stringify(lk.cs || {}));
  local.set('barsOff', lk.barsOff ? '1' : '0');
  local.set('rthOnly', lk.rth ? '1' : '0');
  local.set('scaleMode', lk.scale || '');
  local.set('fpSet', JSON.stringify(lk.fp || {}));
  local.set('amtCollapsed', lk.amt || '');   // '': as the device starts (phones folded)
}
// Keeps a change to the chart's look on the open tab (not on a layout's host page: it has no chart).
function lookStore(part, value) {
  const t = S.tabs?.[S.tab];
  if (!t || TK_MULTI) return;
  t.look = { ...(t.look || {}), [part]: value };
  saveTabs();
}
if (tabsNew) saveTabs();
// The open tab when it has its own indicators: on a single chart, and on each chart of a layout (chart 1 shares the
// single chart's storage, so both show the same tab's set). Not the layout's host page, which has no chart.
const ownTab = () => { const t = !TK_MULTI ? S.tabs?.[S.tab] : null; return t && !t.link ? t : null; };
if (ownTab()) S.st = studiesFrom(ownTab().own.st);
// Saves one part of the indicators (st, inds, layers, hidden, set) where the open tab keeps them: its own, or the shared set.
// On a layout's page (no chart of its own) the Studies menu edits the chart last clicked's: that chart saves it.
function studyStore(part, value) {
  if (TK_MULTI) { workspaces?.toActive({ type: 'stpart', part, value }); return true; }
  const t = ownTab();
  if (!t) return false;
  t.own = { ...t.own, [part]: value };
  saveTabs();
  return true;
}
// The Tatanka studies' settings (the AMT Toolkit's too) are each chart's: the open tab's own, the chart's shared set's
// (a linked tab), or on a layout's page the chart last clicked's. Each holds, per study, what differs from the
// server's starting settings (NinjaTrader's defaults, your NinjaTrader settings on top); Apply to all charts (the
// Indicators dialog) sets those and clears the study's from every chart, so they all show it.
S.sharedSet = rawSet();
S.cellSet = {};       // a layout's page: the active chart's open tab's, as it last said
S.cellWhere = '';     // and whose they are, for the dialog
const tabSet = () => (TK_MULTI ? S.cellSet : ownTab() ? ownTab().own.set : S.sharedSet) || {};
// Saves one study's settings (d: what differs from the starting settings) where the open tab keeps them, and shows them.
function tabSetSave(key, d) {
  const set = { ...tabSet() };
  if (d && Object.keys(d).length) set[key] = d; else delete set[key];
  if (TK_MULTI) {   // the chart last clicked saves them
    S.cellSet = set;
    workspaces.toActive({ type: 'indset', key, value: d || {} });
    indSets();
    renderAmtMenu();
    return;
  }
  if (!studyStore('set', set)) { S.sharedSet = set; local.set('indSet', JSON.stringify(set)); }
  if (key === 'amt') { amtFollow(); renderAmtMenu(); } else indApply();
  cellPost('state');
}
// Apply to all charts (the Indicators dialog), after the starting settings were set: no chart keeps its own for this
// study, so every one shows them. This chart's tabs and shared set here; the layout's charts and every other workspace
// through layout.js. freeze (applyAll's, a study that has others of it): what the starting settings were and are now,
// so each other chart's HTF EMA 2 keeps what it shows (tkInstFreeze; this chart's did in applyAll). Resolves to how
// many other workspaces took it.
async function studyAll(key, freeze = null) {
  if (TK_CELL !== null) {   // a chart of a layout: the page around it does the rest
    studyAllHere(key);
    window.parent.postMessage({ tk: true, type: 'all', key: 'study', study: key, freeze }, location.origin);
    return 0;
  }
  if (TK_MULTI) { S.cellSet = tkStudyOmit(S.cellSet, key); indSets(); renderAmtMenu(); } else studyAllHere(key);
  return workspaces ? workspaces.studyAll(key, -1, freeze) : 0;
}
function cellPart(part, v) {   // the page around the charts: its Studies menu edited this chart's
  if (part === 'inds' && Array.isArray(v)) { S.indCfg = v.map(indClean).filter(Boolean).slice(0, IND_MAX); indsChanged(); }
  else if (part === 'layers' && Array.isArray(v)) setLayers(v);
  else if (part === 'hidden' && v && typeof v === 'object' && !Array.isArray(v)) { S.stHidden = { ...v }; saveHidden(); renderStudiesMenu(); }
  else if (part === 'vwaps' && v && typeof v === 'object' && !Array.isArray(v)) { vwFollow(v); vwSave(); }
  else if (part === 'orngs' && v && typeof v === 'object' && !Array.isArray(v)) { orFollow(v); orSave(); }
}
function studyAllHere(key, freeze = null) {   // freeze: another chart's Apply to all (layout.js 'indall')
  instFreeze(key, freeze);
  let n = 0;
  for (const t of S.tabs) {   // each keeps what is its own whatever the starting settings (tkStudyOmit)
    const set = tkStudyOmit(t.own?.set, key);
    if (set !== t.own?.set) { t.own = { ...t.own, set }; n += 1; }
  }
  if (n) saveTabs();
  const shared = tkStudyOmit(S.sharedSet, key);
  if (shared !== S.sharedSet) { S.sharedSet = shared; local.set('indSet', JSON.stringify(shared)); }
  if (key === 'amt') { renderAmtMenu(); amtFollow(); } else indApply();
  indDlg.refresh();
  cellPost('state');
}
// Whose settings the dialog edits: this tab's, the chart's shared ones, or (a layout's page) the active chart's.
function setWhere() {
  if (TK_MULTI) return S.cellWhere || "the chart last clicked's open tab";
  const t = S.tabs?.[S.tab], name = t ? (t.name || `${t.sym} ${specLabel(t.spec)}`) : S.symbol;
  const chart = TK_CELL !== null ? `chart ${TK_CELL + 1}'s` : "this chart's";
  return ownTab() ? `${chart} tab ${name}` : `${chart} linked tabs`;
}
S.symbol = S.tabs[S.tab].sym;
S.spec = S.tabs[S.tab].spec;
S.rth = local.get('rthOnly', '0') === '1';   // regular trading hours only (the server's RTH-only bars)
// style.css's theme values, read once: chart drawing asks for them every frame. (The ones set at run time, --chart-bg,
// --bar-up, --bar-down, --app-h, are not read here.)
const cssSeen = new Map();
const css = (v) => {
  let x = cssSeen.get(v);
  if (x === undefined) { x = getComputedStyle(document.documentElement).getPropertyValue(v).trim(); cssSeen.set(v, x); }
  return x;
};
// NinjaTrader's chart (your Chart style: candles #00B4FF / #FF5252 / doji #CCCCCC, outline and wick match the body, on
// #222222) and the AMT Toolkit's level colors. C.up / C.down follow the chart settings; the app's own --up / --down
// color text only.
const NT = { bg: '#222222', grid: '#2c2c2c', text: '#b4b4b4', up: '#00b4ff', down: '#ff5252', doji: '#cccccc',
  pivot: '#eae857', res: '#ff3333', sup: '#00b300' };
const C = { up: NT.up, down: NT.down, doji: NT.doji, pivot: css('--pivot'), accent: css('--accent'), dim: css('--fg-dim') };

// ---- time: every time shown is in the time zone picked at the clock (yours by default): the axis, crosshair, clock,
// Calendar, alerts, tape, journal, replay, drawings, watchlist. Exchange time (CT) stays for what the exchange defines:
// sessions and their settings, trade dates (D/W/M bars), and the logic behind them ---------------------------------------
const tz = { timeZone: 'America/Chicago' };
const fmtHM = new Intl.DateTimeFormat('en-US', { ...tz, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const fmtDay = new Intl.DateTimeFormat('en-US', { ...tz, month: 'short', day: 'numeric' });
const fmtDate = new Intl.DateTimeFormat('en-US', { ...tz, weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
const fmtMonth = new Intl.DateTimeFormat('en-US', { ...tz, month: 'short', year: 'numeric' });
const fmtYear = new Intl.DateTimeFormat('en-US', { ...tz, year: 'numeric' });
const fmtFull = new Intl.DateTimeFormat('en-US', { ...tz, weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
const isTime = () => S.kind === 'time';
// Tick, range and volume bars use their sequence number as x so bars sharing a second stay distinct.
function labelMs(t) {
  let ms = isTime() ? t * 1000 : S.seqTime.get(t);
  if (ms != null && calSpec()) ms += 7 * 3600e3; // session opens 17:00 the day before; label the trade date
  return ms;
}
const inst = () => S.instruments[S.symbol] || (S.ext?.decimals != null
  ? { symbol: S.symbol, name: S.ext.name, decimals: S.ext.decimals, tick_size: S.ext.tick, point_value: 1, rth: S.ext.exchange?.rth || null }
  : { decimals: 2, tick_size: 0.01 });
const indFmt = () => `${inst().decimals} ${inst().tick_size}`;   // what the indicators' price format is made from (indsBuild)
const px = (p) => (p == null ? '–' : bondTick(inst().symbol) ? bond32(p, inst().tick_size) : Number(p).toFixed(inst().decimals));   // Treasuries: 32nds

// The time zone picked at the clock (kept in the workspace): 'local' (the device's), 'exchange' (the chart's exchange:
// Chicago for the futures, New York for US stocks, UTC for crypto, ...) or a zone name.
const TZ_EXCHANGE = 'America/Chicago';
// The chart's exchange clock: {tz, rth ["HH:MM", "HH:MM"] | null, day: when its trading day starts}. The futures here are
// CME's; a free-data chart's comes with its bars (ext.py).
const exch = () => (S.ext ? S.ext.exchange || { tz: 'America/New_York', rth: null, day: '00:00' } : { tz: TZ_EXCHANGE, rth: inst().rth || null, day: '17:00' });
const tzCity = (zone) => zone.split('/').pop().replace(/_/g, ' ');
const TZ_LOCAL = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || TZ_EXCHANGE; } catch { return TZ_EXCHANGE; } })();
const TZ_CHOICES = [['local', 'Local'], ['exchange', 'Exchange'], ['UTC', 'UTC'], ['America/New_York', 'New York'], ['America/Denver', 'Denver'],
  ['America/Phoenix', 'Phoenix'], ['America/Los_Angeles', 'Los Angeles'], ['Pacific/Honolulu', 'Honolulu'], ['America/Sao_Paulo', 'São Paulo'],
  ['Europe/London', 'London'], ['Europe/Berlin', 'Frankfurt'], ['Europe/Zurich', 'Zurich'], ['Asia/Dubai', 'Dubai'], ['Asia/Kolkata', 'Kolkata'],
  ['Asia/Singapore', 'Singapore'], ['Asia/Hong_Kong', 'Hong Kong'], ['Asia/Tokyo', 'Tokyo'], ['Australia/Sydney', 'Sydney']];
const TZ_SHORT = { 'America/Chicago': 'CT', 'America/New_York': 'ET', 'America/Denver': 'MT', 'America/Phoenix': 'MST', 'America/Los_Angeles': 'PT', UTC: 'UTC' };
const tzZone = (v) => (v === 'local' ? TZ_LOCAL : v === 'exchange' ? exch().tz : v);
// A zone's clock read as UTC (for where the axis marks a new day, hour, ...); its offset found once per UTC hour.
function wallClock(zone) {
  const f = new Intl.DateTimeFormat('en-US', { timeZone: zone, year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', hourCycle: 'h23' });
  const offs = new Map();
  return (ms) => {
    const h = Math.floor(ms / 3600e3);
    let off = offs.get(h);
    if (off === undefined) {
      const p = Object.fromEntries(f.formatToParts(h * 3600e3).map((x) => [x.type, Number(x.value)]));
      offs.set(h, (off = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - h * 3600e3));
    }
    return ms + off;
  };
}
const ctWall = wallClock(TZ_EXCHANGE);
// A datetime-local box's "YYYY-MM-DDTHH:MM" on a zone's clock, both ways.
function inputClock(zone) {
  const f = new Intl.DateTimeFormat('sv-SE', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const re = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/;
  const toInput = (ms) => f.format(ms).replace(' ', 'T');
  const seen = new Map();   // a day's closes, asked for every bar (barCloseMs): each worked out once
  const toMs = (v) => {
    const m = re.exec(v || '');
    if (!m) return null;
    const key = m[0];
    if (seen.has(key)) return seen.get(key);
    const want = Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5]);
    let ms = want;
    for (let k = 0; k < 3; k++) {
      const g = re.exec(toInput(ms));
      ms += want - Date.UTC(+g[1], g[2] - 1, +g[3], +g[4], +g[5]);
    }
    if (seen.size > 20000) seen.clear();
    seen.set(key, ms);
    return ms;
  };
  return { toInput, toMs };
}
const { toInput: msToCtInput, toMs: ctInputToMs } = inputClock(TZ_EXCHANGE);   // the Chicago clock
let ax = null;   // the chosen zone: {pick, zone, short, hm, day, calDay, date, md, wkHm, full, tape, clock, wall, input}
function axZone(pick = local.get('timeZone', 'local')) {
  let zone = tzZone(pick);
  try { new Intl.DateTimeFormat('en-US', { timeZone: zone }); } catch { pick = 'local'; zone = TZ_LOCAL; }   // a zone this browser lacks
  const z = { timeZone: zone };
  const short = TZ_SHORT[zone] || new Intl.DateTimeFormat('en-US', { ...z, timeZoneName: 'short' }).formatToParts(Date.now()).find((x) => x.type === 'timeZoneName')?.value || zone;
  ax = { pick, zone, short, wall: wallClock(zone), input: inputClock(zone),
    hm: new Intl.DateTimeFormat('en-US', { ...z, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }),
    day: new Intl.DateTimeFormat('en-US', { ...z, month: 'short', day: 'numeric' }),
    calDay: new Intl.DateTimeFormat('en-US', { ...z, weekday: 'short', month: 'short', day: 'numeric' }),
    date: new Intl.DateTimeFormat('en-US', { ...z, month: 'short', day: 'numeric', year: 'numeric' }),
    md: new Intl.DateTimeFormat('en-US', { ...z, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }),
    wkHm: new Intl.DateTimeFormat('en-US', { ...z, weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }),
    tape: new Intl.DateTimeFormat('en-US', { ...z, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23', fractionalSecondDigits: 3 }),
    full: new Intl.DateTimeFormat('en-US', { ...z, weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }),
    clock: new Intl.DateTimeFormat('en-US', { ...z, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }) };
}
axZone();
// The chosen zone's name at a moment: "GMT+1" in a London summer, "GMT" in its winter (CT, ET and the like stay).
const zoneShorts = new Map();
function zs(ms) {
  if (TZ_SHORT[ax.zone]) return TZ_SHORT[ax.zone];
  const k = `${ax.zone}|${Math.floor(ms / 3600e3)}`;
  if (!zoneShorts.has(k)) {
    zoneShorts.set(k, new Intl.DateTimeFormat('en-US', { timeZone: ax.zone, timeZoneName: 'short' }).formatToParts(ms)
      .find((x) => x.type === 'timeZoneName')?.value || ax.zone);
  }
  return zoneShorts.get(k);
}
// A time of day on an exchange's clock ("17:00"; CME's by default) as the chosen zone's clock shows it today.
const inputClocks = new Map();
const clockOf = (tz) => inputClocks.get(tz) || inputClocks.set(tz, inputClock(tz)).get(tz);
const exToZone = (hhmm, tz = TZ_EXCHANGE) => (ax.zone === tz ? hhmm : ax.hm.format(clockOf(tz).toMs(`${clockOf(tz).toInput(Date.now()).slice(0, 10)}T${hhmm}`)));
const zoneTimes = (v, tz = TZ_EXCHANGE) => `${v.split('-').map((x) => exToZone(x, tz)).join('-')} ${ax.short}`;   // "08:30-15:00" -> "09:30-16:00 ET"
// An indicator's "HHmm-HHmm" session, written for ES/NQ's 08:30-15:00 CT, at this instrument's own regular hours, as
// the server runs it with Use Instrument Hours on (sessions.rth_mover, move_window): a time nearer the open moves with the
// open, one nearer the close with it; two that would land on the same minute or past each other (11:00-12:00 on CL) move
// as their middle does.
function ownHours(v) {
  const r = inst().rth, hm = (s) => Number(s.slice(0, 2)) * 60 + Number(s.slice(-2));
  if (!r || typeof v !== 'string' || !/^\d{3,4}-\d{3,4}/.test(v)) return v;
  const [o, c] = r.map(hm);
  if (o === 510 && c === 900) return v;
  const move = (m) => (m < 420 || m >= 960 ? m : m + (Math.abs(m - 510) <= Math.abs(m - 900) ? o - 510 : c - 900));
  const [rng, ...days] = v.split(':');
  const [a, b] = rng.split('-').map((e) => hm(e.padStart(4, '0')));
  let [x, y] = [move(a), move(b)];
  if (a !== b && ((a < b) !== (x < y) || x === y)) {
    const mid = (a + Math.floor((((b - a) % 1440) + 1440) % 1440 / 2)) % 1440, d = move(mid) - mid;
    [x, y] = [(a + d + 1440) % 1440, (b + d + 1440) % 1440];
  }
  return [[x, y].map((n) => `${String(Math.floor(n / 60)).padStart(2, '0')}${String(n % 60).padStart(2, '0')}`).join('-'), ...days].join(':');
}
function zoneTexts() {   // the page's fixed texts: [data-ct] holds exchange times, [data-zone] the zone's name
  document.querySelectorAll('[data-ct]').forEach((e) => { e.textContent = zoneTimes(e.dataset.ct); });
  document.querySelectorAll('[data-zone]').forEach((e) => { e.textContent = ax.short; });
}
zoneTexts();

// Where the time axis marks a new day (the date), hour, 30 minutes: the library decides that in UTC, which put the
// date at 19:00 CT (18:00 in winter). These follow the axis zone's clock instead: the date at its midnight, as
// TradingView; on D/W/M charts at the trade date (CT; the session opens 17:00 the day before).
const WEIGHT_STEPS = [[43200e3, 33], [21600e3, 32], [10800e3, 31], [3600e3, 30], [1800e3, 22], [300e3, 21], [60e3, 20], [1e3, 10]];
function wallWeight(cur, prev) {   // the library's weights (year 70, month 60, day 50, 12h ... 1s), on a wall clock
  const a = new Date(cur), b = new Date(prev);
  if (a.getUTCFullYear() !== b.getUTCFullYear()) return 70;
  if (a.getUTCMonth() !== b.getUTCMonth()) return 60;
  if (a.getUTCDate() !== b.getUTCDate()) return 50;
  for (const [d, w] of WEIGHT_STEPS) if (Math.floor(cur / d) !== Math.floor(prev / d)) return w;
  return 0;
}
class ZoneTimeScale extends L.defaultHorzScaleBehavior() {
  fillWeightsForPoints(points, start = 0) {
    if (!isTime() || typeof points[0]?.originalTime !== 'number') { super.fillWeightsForPoints(points, start); return; }   // tick/range/volume: x is a sequence number
    const wall = calSpec() ? (p) => ctWall(p.originalTime * 1000) + 7 * 3600e3 : (p) => ax.wall(p.originalTime * 1000);
    let prev = start ? wall(points[start - 1]) : null, total = 0;
    for (let i = start; i < points.length; i++) {
      const cur = wall(points[i]);
      if (prev !== null) points[i].timeWeight = wallWeight(cur, prev);
      total += cur - (prev ?? cur);
      prev = cur;
    }
    if (!start && points.length > 1) points[0].timeWeight = wallWeight(wall(points[0]), wall(points[0]) - Math.ceil(total / (points.length - 1)));
  }
}
const axTick = (t, type) => {
  const ms = labelMs(t);
  if (ms == null) return '';
  if (/M$/.test(S.spec) || (calSpec() && type <= 1)) return type === 0 ? fmtYear.format(ms) : fmtMonth.format(ms);
  if (calSpec()) return fmtDay.format(ms);   // a trade date (CT), whatever the zone
  return type <= 2 ? ax.day.format(ms) : ax.hm.format(ms);
};
const axTime = (t) => {
  const ms = labelMs(t);
  return ms == null ? '' : /\dM$/.test(S.spec) ? fmtMonth.format(ms) : /\dW$/.test(S.spec) ? `Week of ${fmtDate.format(ms)}`
    : /\dD$/.test(S.spec) ? fmtDate.format(ms) : ax.full.format(ms);
};

// ---- chart --------------------------------------------------------------------------------
// How wide the bars get zoomed in: the library allows half the chart's width (a few fat bars, far wider than tall).
// Zooming out is the library's own (0.5 px). The footprint needs 36 px for its cells and room for the numbers.
const MAX_SPACING = 30, FP_MAX_SPACING = 160;
const chart = L.createChartEx($('#chart'), new ZoneTimeScale(), {
  autoSize: true,
  // No logo on the chart; the credit the library's license asks for is in the chart settings menu.
  layout: { background: { type: L.ColorType.Solid, color: NT.bg }, textColor: NT.text, fontFamily: css('--font'), attributionLogo: false },
  grid: { vertLines: { color: NT.grid }, horzLines: { color: NT.grid } },
  rightPriceScale: { borderColor: '#3a3a3a' },
  // A long press shows the crosshair while the finger is down; lifting it ends that (the library's default kept it
  // until a tap on the chart, and every drag till then moved the crosshair, not the chart: it looked frozen).
  trackingMode: { exitMode: L.TrackingModeExitMode.OnTouchEnd },
  timeScale: {
    borderColor: '#3a3a3a', rightOffset: 6, timeVisible: true, secondsVisible: false, tickMarkFormatter: axTick,
    maxBarSpacing: MAX_SPACING,
  },
  localization: { dateFormat: "dd MMM 'yy", timeFormatter: axTime },
  crosshair: { mode: L.CrosshairMode.Normal },
});
// The price pane: the library's pane pp() (0 unless indicator panes are above it: indsMake), its top in the chart
// (ppTop: the panes above and their 1 px separators), its size. Everything drawn on the bars or measured on them
// (the price scale's controls, the legend, the + button, drawings, alert lines) goes by these.
const pp = () => S.pp || 0;
// A pane's size, none while the library hasn't made its widget yet (a pane just added, before it draws)
function paneSz(i) { try { return chart.paneSize(i); } catch { return { width: 0, height: 0 }; } }
function ppTop() {
  let y = 0;
  for (let i = 0; i < pp(); i++) y += paneSz(i).height + 1;
  return y;
}
const ppSize = () => paneSz(pp());
// Auto scale keeps room around the last price while the last bar is on screen: near the bars' low (after a big drop)
// it adds room below them, near their high room above, enough for a price at the very edge to sit about a fifth of the
// pane in (a third shortened the candles too much). Back toward the middle of the bars' range, no room is added. The
// room is a share of the bars' range, not of the price, so the scale moves when their high or low does, as without it,
// not on every tick; it turns on and off with a margin, so a price on the line doesn't flip it. Scrolled back, the bars
// fit as before. The scale's own margins count (20% above, 10% below by default); log scales work in log space.
const PRICE_ROOM = 0.22;
let roomSide = 0;   // -1 room below the bars, 1 above, 0 none
function roomAroundPrice(base) {
  const r = base(), n = S.bars?.length, last = n ? S.bars[n - 1].c : NaN;
  const vr = n ? chart.timeScale().getVisibleLogicalRange() : null;
  if (!r?.priceRange || !vr || vr.to < n - 1 || vr.from > n - 1 || !Number.isFinite(last)) return r;
  const ps = candles.priceScale().options(), log = ps.mode === L.PriceScaleMode.Logarithmic;
  const mt = ps.scaleMargins?.top ?? 0.2, mb = ps.scaleMargins?.bottom ?? 0.1, band = 1 - mt - mb;
  if (log && !(r.priceRange.minValue > 0 && last > 0)) return r;
  const f = log ? Math.log : (x) => x, back = log ? Math.exp : (x) => x;
  let lo = f(r.priceRange.minValue), hi = f(r.priceRange.maxValue);
  const span = hi - lo, q = (f(last) - lo) / span;   // where the last price is in the bars' range, 0 their low
  if (!(band > 0 && span > 0 && q >= 0 && q <= 1)) return r;
  if (q < 0.15) roomSide = -1;
  else if (q > 0.85) roomSide = 1;
  else if ((roomSide < 0 && q > 0.3) || (roomSide > 0 && q < 0.7)) roomSide = 0;
  const u = (PRICE_ROOM - mb) / band, v = (1 - PRICE_ROOM - mb) / band;   // the edge price's place in the bars' band
  if (roomSide < 0 && u > 0 && u < 1) lo -= span * u / (1 - u);
  else if (roomSide > 0 && v > 0 && v < 1) hi += span * (1 / v - 1);
  else return r;
  return { ...r, priceRange: { minValue: back(lo), maxValue: back(hi) } };
}
const candles = chart.addSeries(L.CandlestickSeries, { upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false,
  autoscaleInfoProvider: roomAroundPrice });
const vol = chart.addSeries(L.HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false });
chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });

// ---- chart settings (per device): bar style, colors, grid, session breaks, crosshair, price line, countdown ------
const CS_DEFAULTS = { style: 'candles', up: NT.up, down: NT.down, doji: NT.doji, bg: NT.bg, volume: true, priceOnly: false, priceLine: true,
  countdown: true, gridLines: 'both', gridColor: NT.grid, textColor: NT.text, xhairColor: '#9598a1', fontSize: 12, watermark: false,
  sessions: true, crosshair: 'normal', rightBars: 6, rightUnit: 'bars', rightPct: 50, plAuto: true, plColor: '#ffffff', plStyle: 'dashed', plWidth: 1, plOpacity: 100, dataWin: false,
  barsFront: true };   // the price bars in front of every study (layerPlan)
const LW_STYLE = { solid: 0, dotted: 1, dashed: 2, large: 3 };
// Background, grid and axis text together, as the chart themes in NinjaTrader and TradingView.
const CS_THEMES = { nt: { bg: NT.bg, gridColor: NT.grid, textColor: NT.text }, black: { bg: '#000000', gridColor: '#1a1a1a', textColor: '#a0a0a0' },
  navy: { bg: '#131722', gridColor: '#1e222d', textColor: '#b2b5be' } };
function csFrom(o) {   // saved or template settings over the defaults; the old Grid on/off is Grid Both or Off
  const cs = { ...CS_DEFAULTS, ...o };
  if (typeof o.grid === 'boolean' && !o.gridLines) cs.gridLines = o.grid ? 'both' : 'off';
  delete cs.grid;
  return cs;
}
function loadCs() {
  let o = {};
  try { o = JSON.parse(local.get('chartSet', '{}')) || {}; } catch { /* defaults */ }
  return csFrom(o);
}
S.cs = loadCs();
C.up = S.cs.up;
C.down = S.cs.down;
C.doji = S.cs.doji;
let altSeries = null;   // OHLC bars or a close line drawn over see-through candles (the candles keep the primitives)
const altPoint = (b) => (altSeries?._style === 'line' ? { time: timeOf(b), value: b.c } : { time: timeOf(b), open: b.o, high: b.h, low: b.l, close: b.c });
// Heikin Ashi (NinjaTrader's HeikenAshi): open = average of the previous HA open and close, close = (O+H+L+C)/4,
// high and low widened to include them, on the instrument's tick. Display only: studies use the real bars.
S.ha = [];
function haAt(i) {
  const b = S.bars[i], p = S.ha[i - 1], t = inst().tick_size, r = (v) => Math.round(v / t) * t;
  const o = r(p ? (p.o + p.c) / 2 : (b.o + b.c) / 2), c = r((b.o + b.h + b.l + b.c) / 4);
  return (S.ha[i] = { o, c, h: Math.max(b.h, o, c), l: Math.min(b.l, o, c) });
}
const haPoint = (i) => { const h = haAt(i); return { time: timeOf(S.bars[i]), open: h.o, high: h.h, low: h.l, close: h.c }; };
function altSetData() {
  if (!altSeries) return;
  if (S.cs.style === 'ha') { S.ha = []; altSeries.setData(S.bars.map((_, i) => haPoint(i))); } else altSeries.setData(S.bars.map(altPoint));
}
const CLEAR = 'rgba(0, 0, 0, 0)';
// Candles as the style asks; see-through when the footprint or another style draws the bars.
// Price bars off (this chart only, for analysis): the candles go see-through (they keep the studies and drawings
// attached to them) and other bar styles hide; the last price stays on the axis.
S.barsOff = local.get('barsOff', '0') === '1';
function setBarsOff(on) {
  S.barsOff = on;
  local.set('barsOff', on ? '1' : '0');
  lookStore('barsOff', on);
  barsLayout();
  barsUi();
}
function barsUi() {
  const b = $('#bars-eye');
  b.innerHTML = EYE_SVG(S.barsOff);
  b.title = S.barsOff ? 'Show the price bars' : 'Hide the price bars (studies and drawings stay)';
  $('#legend-line').classList.toggle('off', S.barsOff);
  $('#cs-bars').checked = !S.barsOff;
}
function barsLayout() {
  const want = extSeries() ? 'line' : ['bars', 'line', 'ha'].includes(S.cs.style) ? S.cs.style : null;   // FRED, EIA: a line
  if (altSeries && (!want || altSeries._style !== want)) { chart.removeSeries(altSeries); altSeries = null; }
  if (want && !altSeries) {
    altSeries = want === 'bars'
      ? chart.addSeries(L.BarSeries, { upColor: C.up, downColor: C.down, thinBars: false }, 0)
      : want === 'ha' ? chart.addSeries(L.CandlestickSeries, { upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false }, 0)
      : chart.addSeries(L.LineSeries, { color: css('--fg'), lineWidth: 2, crosshairMarkerVisible: false }, 0);
    altSeries._style = want;
    altSetData();
    if (S.layersReady) layerSeries();
  }
  const fp = S.st.fp !== 'off' && !S.ext, off = S.barsOff, hide = fp || !!altSeries || off, ha = altSeries?._style === 'ha';   // HA: the real price on the axis
  const maxSp = fp ? FP_MAX_SPACING : MAX_SPACING;   // the footprint off: its wider bars come back in
  if (chart.timeScale().options().maxBarSpacing !== maxSp) chart.timeScale().applyOptions({ maxBarSpacing: maxSp });
  if (hide !== S.candlesHidden) {   // a doji's own colors would show through see-through candles
    S.candlesHidden = hide;
    if (S.bars?.length) candles.setData(S.bars.map((b) => toPoints(b)[0]));
  }
  const axis = !altSeries || ha || fp || off;   // the candles carry the last price unless the other style shows it
  candles.applyOptions(hide ? { upColor: CLEAR, downColor: CLEAR, wickUpColor: CLEAR, wickDownColor: CLEAR, borderVisible: false, lastValueVisible: axis, priceLineVisible: axis && S.cs.priceLine }
    : S.cs.style === 'hollow' ? { upColor: CLEAR, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: true, borderUpColor: C.up, borderDownColor: C.down, lastValueVisible: true, priceLineVisible: S.cs.priceLine }
    : { upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false, lastValueVisible: true, priceLineVisible: S.cs.priceLine });
  if (altSeries) altSeries.applyOptions({ visible: !fp && !off, upColor: C.up, downColor: C.down, priceLineVisible: !ha && S.cs.priceLine, lastValueVisible: !ha,
    ...(ha ? { wickUpColor: C.up, wickDownColor: C.down } : {}) });
  priceLineLayout(true);
  fpMargins();   // the footprint's statistics rows: room for them, or none
}
// The last price line: the bar's color or one picked, solid to long dash, 1-4 px, see-through or not. The bar's color
// see-through is the up or down color of the last bar, set again when that bar turns.
let plKey = '';
function priceLineLayout(force = false) {
  const op = Math.min(1, Math.max(0.1, S.cs.plOpacity / 100)), b = S.lastBar;
  const color = S.tagOld || (!S.cs.plAuto ? (op < 1 ? `${rgbPrefix(S.cs.plColor)}${op})` : S.cs.plColor)
    : op >= 1 ? '' : `${rgbPrefix(!b || b.c > b.o ? C.up : b.c < b.o ? C.down : C.doji)}${op})`);   // tagOld: grey while no trades arrive (feedlight.js)
  const o = { priceLineColor: color, priceLineStyle: LW_STYLE[S.cs.plStyle] ?? 2, priceLineWidth: S.cs.plWidth };
  const key = `${color}|${o.priceLineStyle}|${o.priceLineWidth}`;
  if (!force && key === plKey) return;
  plKey = key;
  candles.applyOptions(o);
  if (altSeries) altSeries.applyOptions(o);
}
function chartLayout() {
  document.documentElement.style.setProperty('--chart-bg', S.cs.bg);
  document.documentElement.style.setProperty('--bar-up', C.up);     // the tape colors trades as the bars are colored
  document.documentElement.style.setProperty('--bar-down', C.down);
  chart.applyOptions({
    layout: { background: { type: L.ColorType.Solid, color: S.cs.bg }, textColor: S.cs.textColor, fontSize: S.cs.fontSize },
    grid: { vertLines: { visible: ['both', 'vert'].includes(S.cs.gridLines), color: S.cs.gridColor },
      horzLines: { visible: ['both', 'horz'].includes(S.cs.gridLines), color: S.cs.gridColor } },
    crosshair: { mode: S.cs.crosshair === 'magnet' ? L.CrosshairMode.MagnetOHLC : L.CrosshairMode.Normal,
      vertLine: { color: S.cs.xhairColor }, horzLine: { color: S.cs.xhairColor } },
  });   // the right margin: amtLayout (it never goes below the setting)
  vol.applyOptions({ visible: S.cs.volume });
  axisStack.height = Math.ceil(S.cs.fontSize * 1.5) + 1;   // the axis tags' height at this font, for stacking them
  axisStack.anchor = () => {   // the live price's label (and the countdown under it): the other tags go around it
    // the candles' label, or the Bars or Line style's (theirs then: the same price on the same scale)
    const shown = candles.options().lastValueVisible || (!!altSeries && altSeries.options().visible && altSeries.options().lastValueVisible);
    if (!S.lastBar || !shown) return null;
    const y = candles.priceToCoordinate(S.lastBar.c);
    return y == null ? null : [y, S.cs.countdown && isTime() && !S.replay && !S.ext ? 2 : 1];
  };
}
// Scale on price only: other series on the price pane stop counting toward its auto-scale.
const keepScale = (base) => base();
function priceOnlyLayout() {
  for (const s of chart.panes()[pp()].getSeries()) {
    if (s === candles || s === vol || s === altSeries || hemaLines().includes(s) || S.inds.some((x) => x.plots.some((q) => q.s === s && q.quiet))) continue;   // the HTF EMA: never (above); makeInd's quiet ones
    if (s.options().priceScaleId?.startsWith('i-')) continue;   // an indicator on a scale of its own (indPlaces): its own range
    s.applyOptions({ autoscaleInfoProvider: S.cs.priceOnly ? () => null : keepScale });
  }
}

// ---- VWAP lines: the chart's VWAPs (session, RTH, and ones that restart each week, month, quarter or year), each with
// three bands, and the anchored VWAPs (below): one band look and one settings shape for all of them ------------------
const lineOpts = { lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, visible: false };
// A line's look from its settings: a color with its opacity (0-100), 1 to 4 px, solid, dashed or dotted.
const LINE_DASH = { solid: L.LineStyle.Solid, dashed: L.LineStyle.Dashed, dotted: L.LineStyle.Dotted };
const opHex = (op) => Math.round(Math.min(100, Math.max(0, op)) * 2.55).toString(16).padStart(2, '0');
const lineLook = (p) => ({ color: p.op >= 100 ? p.color : `${p.color}${opHex(p.op)}`, lineWidth: p.width, lineStyle: LINE_DASH[p.style] ?? L.LineStyle.Solid });
// A VWAP band's look: its VWAP's color, see-through, 1 px, dashed. The session and RTH VWAP's bands, and an anchored
// VWAP's to start with.
const VWAP_BAND = { op: 53, width: 1, style: 'dashed' };
// A VWAP's lines: key, name, band (0: the VWAP itself); u above, l below
const AV_PLOTS = [['v', 'VWAP', 0], ['u1', 'Upper band 1', 1], ['l1', 'Lower band 1', 1], ['u2', 'Upper band 2', 2], ['l2', 'Lower band 2', 2],
  ['u3', 'Upper band 3', 3], ['l3', 'Lower band 3', 3]];
const hex6 = (c) => (typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c) ? c.toLowerCase() : null);
// A VWAP's bands and look as TradingView's Inputs and Style have them, as saved, checked: the bands' kind (standard
// deviation, or percentage of the VWAP), three bands each on or off with its multiplier, each line's look (on, color,
// opacity, width, solid, dashed or dotted: the VWAP 2 px solid, the bands as VWAP_BAND), each band pair's fill (8%
// opaque), the prices on the price scale. main: the VWAP's color, the others' too where not set; d: what bands, fills
// and prices on the scale start on ({ bands: [3 booleans], fills, axis }). Anchored VWAPs and the chart's VWAPs alike.
function vwapLook(o, main, d) {
  const num = (v, lo, hi, dv) => (typeof v === 'number' && v >= lo && v <= hi ? v : dv), on = (v, dv) => (typeof v === 'boolean' ? v : dv);
  const p = o.plots && typeof o.plots === 'object' ? o.plots : {};
  const plot = (x, dv) => ({ on: on(x?.on, true), color: hex6(x?.color) || main, op: Math.round(num(x?.op, 0, 100, dv.op)),
    width: Math.round(num(x?.width, 1, 4, dv.width)), style: Object.hasOwn(LINE_DASH, x?.style ?? '') ? x.style : dv.style });
  const b = Array.isArray(o.bands) ? o.bands : [], f = Array.isArray(o.fills) ? o.fills : [];
  return {
    mode: o.mode === 'pct' ? 'pct' : 'sd',
    bands: [0, 1, 2].map((k) => ({ on: on(b[k]?.on, d.bands[k]), m: num(b[k]?.m, 0, 100, k + 1) })),
    plots: Object.fromEntries(AV_PLOTS.map(([k]) => [k, plot(p[k], k === 'v' ? { op: 100, width: 2, style: 'solid' } : VWAP_BAND)])),
    fills: [0, 1, 2].map((k) => ({ on: on(f[k]?.on, d.fills), color: hex6(f[k]?.color) || main, op: Math.round(num(f[k]?.op, 0, 100, 8)) })),
    axis: on(o.axis, d.axis),
  };
}
// The chart's VWAPs, as TradingView's VWAP (its Anchor period) and NinjaTrader 8's Order Flow VWAP (its Reset interval):
// 've' and 'vr' (the session and RTH VWAPs from before) and up to VW_MORE more ('vw_2' on), each on, off and hidden by
// S.st as any study, with settings of its own on this chart (S.vwSet: key -> settings, kept with the chart's studies as
// 'vwaps'). The server works each one out from every trade (bar.st, its anchor period's place: VW_ANCHORS at); the chart
// draws it with its bands and look.
const VW_ANCHORS = { session: { name: 'session', label: 'Session', at: 0 }, rth: { name: 'RTH', label: 'RTH', at: 2 },
  week: { name: 'week', label: 'Week', at: 4 }, month: { name: 'month', label: 'Month', at: 6 },
  quarter: { name: 'quarter', label: 'Quarter', at: 8 }, year: { name: 'year', label: 'Year', at: 10 } };
const VW_RE = /^vw_([2-9])$/;
const VW_MORE = 6;   // besides the session and RTH VWAPs
const VW_COLORS = ['#ffb74d', '#81c784', '#64b5f6', '#f06292', '#fff176', '#a1887f'];
const isVw = (k) => k === 've' || k === 'vr' || VW_RE.test(k);
const vwKeys = () => ['ve', 'vr', ...Object.keys(S.st).filter((k) => VW_RE.test(k)).sort((a, b) => a.slice(3) - b.slice(3))];
// What a VWAP starts at, and Reset goes back to: the session and RTH VWAPs as they were always drawn (their colors, no
// bands, fills or prices on the scale); another as a new anchored VWAP, TradingView's (band 1 on, its fills, its prices
// on the scale), at its anchor period and color (vwAdd).
const VW_PLAIN = { bands: [false, false, false], fills: false, axis: false };
const VW_FRESH = { bands: [true, false, false], fills: true, axis: true };
const vwStart = (key) => (key === 've' ? { anchor: 'session', color: '#b39ddb', look: VW_PLAIN }
  : key === 'vr' ? { anchor: 'rth', color: '#4dd0e1', look: VW_PLAIN } : { anchor: 'week', color: VW_COLORS[0], look: VW_FRESH });
function vwClean(o, key) {
  o = o && typeof o === 'object' && !Array.isArray(o) ? o : {};
  const d = vwStart(key);
  return { anchor: Object.hasOwn(VW_ANCHORS, o.anchor ?? '') ? o.anchor : d.anchor, ...vwapLook(o, hex6(o.plots?.v?.color) || d.color, d.look) };
}
const vwSetClean = (o) => (o && typeof o === 'object' && !Array.isArray(o)
  ? Object.fromEntries(Object.entries(o).filter(([k]) => isVw(k)).map(([k, v]) => [k, vwClean(v, k)])) : {});
S.vwSet = vwSetClean(ownTab() ? ownTab().own.vwaps : rawLocal('vwaps', {}));
// A VWAP's settings: its own, else (the session and RTH VWAPs, not set since) as drawn before: one set of 1σ, 2σ, 3σ
// switches (S.st b1 to b3) for the bands of both.
const vwOf = (key) => S.vwSet[key] || vwClean({ bands: [1, 2, 3].map((k) => ({ on: !!S.st[`b${k}`] })) }, key);
// Its name: "VWAP (session)", "VWAP (RTH)", "VWAP (week)"; two of one period on the chart are numbered (VWAP (week) 2).
function vwName(key) {
  const a = vwOf(key), base = `VWAP (${VW_ANCHORS[a.anchor].name})`;
  const same = vwKeys().filter((k) => k === key || ((S.st[k] || k in (S.stHidden || {})) && vwOf(k).anchor === a.anchor)), n = same.indexOf(key);
  return n > 0 ? `${base} ${n + 1}` : base;
}
function vwSave() {
  if (!studyStore('vwaps', JSON.parse(JSON.stringify(S.vwSet)))) local.set('vwaps', JSON.stringify(S.vwSet));
  cellPost('state');
}

// ---- Opening range and session levels: 'orng' and up to OR_MORE more ('orng_2' on), each on, off and hidden by S.st as
// any study, its settings this chart's own (S.orSet: key -> settings, kept with the chart's studies as 'orngs', in tab
// snapshots and indicator templates). Each holds any number of opening range windows (minutes from the RTH open, the
// Globex open or a time) with their high, low, mid and extensions, and the session's levels. Worked out from 1-minute
// bars of the chart's symbol and hours (studies.js orCompute; the server's orng.py for alerts), so every timeframe and
// bar type draws the same. Drawing, data and dialog: further down (orRender, orFeed, orAdapter). -------------------
const OR_MORE = 3;   // besides the first
const OR_RE = /^orng_([2-4])$/;
function isOr(k) { return k === 'orng' || /^orng_[2-4]$/.test(k); }
function orKeys() { return ['orng', ...Object.keys(S.st).filter((k) => /^orng_[2-4]$/.test(k)).sort()]; }
const OR_COLORS = ['#26a69a', '#ffa726', '#42a5f5', '#ab47bc', '#ef5350', '#d4e157'];   // a window's, by its place
const OR_PRESETS = [5, 15, 30, 60];
// The range lines, in each window's color: key, name, on, style, width
const OR_LINES = [['h', 'Range high', true, 'solid', 2], ['l', 'Range low', true, 'solid', 2], ['m', 'Range mid', true, 'dashed', 1],
  ['x', 'Extensions', true, 'dotted', 1]];
// The session's levels: key, name in the dialog, label on the chart, color, on (the first copy), style; the alert's line
const OR_LEVELS = [['hi', 'Session high', 'High', '#66bb6a', true, 'solid', 'hi'], ['lo', 'Session low', 'Low', '#ef5350', true, 'solid', 'lo'],
  ['open', 'Session open', 'Open', '#bdbdbd', false, 'dashed', 'open'], ['mid', 'Session mid', 'Mid', '#9e9e9e', false, 'dotted', 'mid'],
  ['rth', 'RTH open', 'RTH open', '#4dd0e1', false, 'dashed', 'rth_open'],
  ['ph', 'Prior high', 'Prior high', '#81c784', true, 'dashed', 'prior_hi'], ['pl', 'Prior low', 'Prior low', '#e57373', true, 'dashed', 'prior_lo'],
  ['pc', 'Prior close', 'Prior close', '#fff176', true, 'dashed', 'prior_close'],
  ['wh', 'Prior week high', 'Prior week high', '#a5d6a7', false, 'dotted', 'week_hi'], ['wl', 'Prior week low', 'Prior week low', '#ef9a9a', false, 'dotted', 'week_lo'],
  ['mh', 'Prior month high', 'Prior month high', '#c5e1a5', false, 'dotted', 'month_hi'], ['ml', 'Prior month low', 'Prior month low', '#ffab91', false, 'dotted', 'month_lo']];
const OR_WIN_MAX = 6, OR_EXT_MAX = 8, OR_DAYS_MAX = 20, OR_MIN_MAX = 1380;
const orTime = (v) => typeof v === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(v);
const OR_ENDS = { rth: 'RTH', close: 'close', london: 'London' };   // where a window can end besides after its minutes (w.to), as its name says it
const orStartOk = (v) => v === 'rth' || v === 'globex' || v === 'london' || (orTime(v) && !(v >= '16:00' && v < '17:00'));
const orNameOk = (v) => typeof v === 'string' && /^[^\x00-\x1f\x7f]{1,16}$/.test(v.trim());   // a window's own name ("London"); none: "OR 15"
const orEndOk = (to, start) => Object.hasOwn(OR_ENDS, to ?? '') && !['rth rth', 'rth london', 'london london'].includes(`${start} ${to}`);
// Ready-made windows (Presets ▾), back to back over the session: Asia from the 17:00 CT open to London's 08:00, London to the
// regular-hours open, New York the regular hours; and the overnight range, up to the regular-hours open. Their ends follow
// the symbol (CL and GC open and close sooner than ES) and London's clock; min: what an older version of the app reads.
const OR_SETS = [
  { name: 'Asia, London, New York', wins: [['Asia', 'globex', 'london', 540, '#ffa726'], ['London', 'london', 'rth', 390, '#42a5f5'], ['New York', 'rth', 'close', 390, '#26a69a']] },
  { name: 'Overnight high and low', wins: [['Overnight', 'globex', 'rth', 930, '#ab47bc']] },
].map((x) => ({ name: x.name, settings: { extOn: false, box: true, boxOp: 8, days: 3, wins: x.wins.map(([name, start, to, min, color]) => ({ on: true, start, min, color, to, name })) } }));
// What a copy starts at, and Reset goes back to: the first, a 15-minute range from the RTH open and the session's high,
// low and the prior session's high, low and close; another, the next window length the chart doesn't have yet, in the
// next color, no session levels (they are the first's).
function orStart(key, taken = []) {
  const first = key === 'orng', min = first ? 15 : OR_PRESETS.find((m) => !taken.includes(m)) ?? 30;
  const color = first ? OR_COLORS[0] : OR_COLORS[(Number(OR_RE.exec(key)?.[1]) - 1) % OR_COLORS.length];
  return { wins: [{ on: true, start: 'rth', min, color }], levels: first };
}
// A copy's settings as saved, checked (anything wrong takes its default).
function orClean(o, key) {
  o = o && typeof o === 'object' && !Array.isArray(o) ? o : {};
  const d = orStart(key), on = (v, dv) => (typeof v === 'boolean' ? v : dv);
  const num = (v, lo, hi, dv) => (typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi ? v : dv);
  const style = (v, dv) => (Object.hasOwn(LINE_DASH, v ?? '') ? v : dv);
  const wins = (Array.isArray(o.wins) ? o.wins : d.wins).filter((w) => w && typeof w === 'object').slice(0, OR_WIN_MAX)
    .map((w, i) => ({ on: on(w.on, true), start: orStartOk(w.start) ? w.start : 'rth', min: Math.round(num(w.min, 1, OR_MIN_MAX, 15)),
      color: hex6(w.color) || OR_COLORS[i % OR_COLORS.length],
      ...(orEndOk(w.to, w.start) ? { to: w.to } : {}), ...(orNameOk(w.name) ? { name: w.name.trim() } : {}) }));
  const ext = [...new Set((Array.isArray(o.ext) ? o.ext : [0.5, 1, 2]).filter((m) => typeof m === 'number' && m > 0 && m <= 100)
    .map((m) => Math.round(m * 1e4) / 1e4))].sort((a, b) => a - b).slice(0, OR_EXT_MAX);
  const lines = Object.fromEntries(OR_LINES.map(([k, , dOn, dStyle, dWidth]) => {
    const x = o.lines?.[k];
    return [k, { on: on(x?.on, dOn), op: Math.round(num(x?.op, 0, 100, 100)), width: Math.round(num(x?.width, 1, 4, dWidth)), style: style(x?.style, dStyle) }];
  }));
  const levels = Object.fromEntries(OR_LEVELS.map(([k, , text, color, dOn, dStyle]) => {
    const x = o.levels?.[k];
    return [k, { on: on(x?.on, dOn && d.levels), color: hex6(x?.color) || color, op: Math.round(num(x?.op, 0, 100, 100)),
      width: Math.round(num(x?.width, 1, 4, 1)), style: style(x?.style, dStyle), text: typeof x?.text === 'string' ? x.text.slice(0, 40) : text }];
  }));
  return { wins, extOn: on(o.extOn, false), ext, box: on(o.box, true), boxOp: Math.round(num(o.boxOp, 0, 100, 10)),
    days: Math.round(num(o.days, 1, OR_DAYS_MAX, 1)), labels: on(o.labels, true), axis: on(o.axis, false), lines, levels };
}
const orSetClean = (o) => (o && typeof o === 'object' && !Array.isArray(o)
  ? Object.fromEntries(Object.entries(o).filter(([k]) => isOr(k)).map(([k, v]) => [k, orClean(v, k)])) : {});
S.orSet = orSetClean(ownTab() ? ownTab().own.orngs : rawLocal('orngs', {}));
const orOf = (key) => S.orSet[key] || orClean(orStart(key), key);
// Its name: "Opening range and session levels", the others numbered ("... 2"); short: in the legend, "Opening range 2".
function orName(key, short = false) {
  const n = OR_RE.exec(key)?.[1];
  return `Opening range${short ? '' : ' and session levels'}${n ? ` ${n}` : ''}`;
}
function orSave() {
  if (!studyStore('orngs', JSON.parse(JSON.stringify(S.orSet)))) local.set('orngs', JSON.stringify(S.orSet));
  cellPost('state');
}
// Their minutes (orFeed), what each draws (orBuild) and its primitive (orPrimOf); seq: the subscriptions made, frame: a
// redraw asked for; ready once the code below them is in (a study turned on as the page starts waits for it).
S.orm = { key: '', id: 0, ws: null, bars: [], busy: false, more: true, daily: null, dailyFor: '', dailyBusy: false };
S.orx = {};   // key -> { days (orCompute's), j (their bars' first and last index), items, tags }
S.orRun = { seq: 0, frame: 0, ready: false, room: 0 };
const orPrims = {};

// ---- footprint: bid x ask per price from stored trades, fetched for the bars in view ---------------------
// Its settings, each tab's (S.fpSet): rows, Imbalance % and POC as saved before; what came later takes its default in
// settings saved before. minVol (always 0, with no control) gave way to minDiff. minDiff: the contracts an imbalance's
// stronger side needs over the weaker one; empty: an imbalance against an empty row; marks: imbalances marked beside the
// numbers and where they don't show; stack: the rows a stacked imbalance needs (0: none); extend: how far its zone goes
// ('through': until price trades through it, 'touch': until it trades at it, 'off': its bar only); stats: the bar
// statistics rows shown, studies.js FP_STATS's keys in that order.
function fpFrom(o) {
  o = o && typeof o === 'object' ? o : {};
  const int = (v, lo, hi, d) => (Number.isInteger(v) && v >= lo && v <= hi ? v : d);
  const keys = ['vol', 'delta', 'dpct', 'dmin', 'dmax', 'cum', 'dchg'];
  return { rows: o.rows ?? 'auto', ratio: o.ratio ?? 300, poc: o.poc ?? true, minDiff: int(o.minDiff, 0, 100000, 10), empty: o.empty === true,
    marks: o.marks !== false, stack: o.stack === 0 ? 0 : int(o.stack, 2, 10, 3), extend: ['through', 'touch', 'off'].includes(o.extend) ? o.extend : 'through',
    stats: Array.isArray(o.stats) ? keys.filter((k) => o.stats.includes(k)) : ['vol', 'delta', 'cum'] };
}
function loadFpSet() {
  let o = {};
  try { o = JSON.parse(local.get('fpSet', '{}')) || {}; } catch { /* defaults */ }
  return fpFrom(o);
}
S.fpSet = loadFpSet();
S.fp = new Map();   // bar number (seq: bars can share an open time) -> {rows: [[price / tick, bid, ask], ...]}
const rgbPrefix = (hex) => `rgba(${parseInt(hex.slice(1, 3), 16)}, ${parseInt(hex.slice(3, 5), 16)}, ${parseInt(hex.slice(5, 7), 16)}, `;
const fpPrim = new FootprintPrimitive(() => (S.st.fp === 'off' || S.ext ? null : {
  mode: S.st.fp, bars: S.bars, fp: S.fp, tick: inst().tick_size, rows: S.fpSet.rows === 'auto' ? 'auto' : Number(S.fpSet.rows),
  ratio: S.fpSet.ratio, minDiff: S.fpSet.minDiff, empty: S.fpSet.empty, marks: S.fpSet.marks, poc: S.fpSet.poc, stack: S.fpSet.stack,
  extend: S.fpSet.extend, stats: S.fpSet.stats, up: C.up, down: C.down, upRgb: rgbPrefix(C.up), downRgb: rgbPrefix(C.down), bg: S.cs.bg,
}));
candles.attachPrimitive(fpPrim);
// The footprint draws every bar itself (cells zoomed in, candles zoomed out), so the bar series step aside.
function fpLayout() {
  barsLayout();
  fpPrim.update();
}
// The bar statistics rows take the bottom of the price pane: the price scale's bottom margin goes up above them, so the
// bars fit clear of them, and the volume bars sit on them (shorter with many rows). Again when the pane's height changes.
let fpMarginsAt = -1;
function fpMargins() {
  const rows = S.st.fp !== 'off' && !S.ext ? S.fpSet.stats.length : 0, h = ppSize().height;
  const band = rows && h > 0 ? Math.min(0.4, fpStatsHeight(rows) / h) : 0;
  if (Math.abs(band - fpMarginsAt) < 0.002) return;
  fpMarginsAt = band;
  candles.priceScale().applyOptions({ scaleMargins: { top: 0.2, bottom: band ? band + 0.05 : 0.1 } });
  vol.priceScale().applyOptions({ scaleMargins: { top: Math.min(0.82, 0.94 - band), bottom: band } });
}
new ResizeObserver(() => fpMargins()).observe($('#chart'));
// fpBack: the bars before the view asked for too, for the stacked zones that can reach into it (fpBackSet)
let fpBusy = false, fpAgain = false, fpTimer = 0, fpBack = 0;
const fpBackSet = () => { fpBack = S.fpSet.stack && S.fpSet.extend !== 'off' ? FP_ZONE_BACK : 0; };
fpBackSet();
const fpSchedule = (delay = 150) => { clearTimeout(fpTimer); fpTimer = setTimeout(fpFetch, delay); };
// Fetches the bars in view that are not cached yet, and the forming bar every time.
async function fpFetch(onlyLast = false) {
  // replay: the live bars until its own come; live again, or another chart: the old ones until the history comes
  if (S.st.fp === 'off' || !S.bars.length || S.ext || S.replay?.idx === 0 || S.liveWait) return;
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), n = S.bars.length;
  if (!r || ts.options().barSpacing < FP_MIN_SPACING) return;
  if (fpBusy) { fpAgain = true; return; }
  let i0 = Math.max(0, Math.floor(r.from) - 1);
  const i1 = Math.min(n - 1, Math.ceil(r.to) + 1);
  // and up to fpBack bars before them, as far as one request goes (400 bars, 8 days)
  for (let k = 0; k < fpBack && i0 > 0 && i1 - i0 < 390 && S.bars[i1].t - S.bars[i0 - 1].t < 7 * 86_400_000; k++) i0 -= 1;
  const need = [];
  for (let i = onlyLast === true ? Math.max(i0, n - 1) : i0; i <= i1; i++) if (i === n - 1 || !S.fp.has(S.bars[i].seq)) need.push(i);
  if (!need.length) return;
  const b = need[need.length - 1], key = `${S.symbol} ${S.spec} ${S.rth}`, rp = S.replay;
  // Tick, volume, range and Renko bars: the bar after b can open in the millisecond of b's last trades, or with b (one
  // print finishing several), so it goes along to just past that millisecond for b's share of it, and is not kept.
  // In replay the one after the last bar shown is hidden in its data (past the bars loaded: the next stretch's first,
  // at nextAt, or at the present the one still forming, at endAt, which is where its hours end when none can be), and
  // a time bar there ends at its end, not at the replay clock (a time picked inside the next one).
  const after = rp && (rp.nextAt ?? rp.endAt);
  const next = b + 1 < n ? S.bars[b + 1] : rp && !isTime() ? rp.data[rp.idx] ?? (after != null ? { t: after, v: 0 } : null) : null;
  const c = !isTime() && next ? b + 1 : b;
  let a = Math.max(need[0], c - 399);
  const end = c > b ? next.t + 1 : next ? next.t
    : rp ? Math.min(rp.at, barEnd(rp.data, rp.idx - 1, rp.kind, rp.period, rp.days, rp.nextAt))
    : Math.max(Date.now() + 3600e3, S.bars[b].t + 1);   // a D chart's bar of a holiday halt: stamped at the next day's open
  while (a < b && end - S.bars[a].t > 8 * 86_400_000) a += 1;   // the server reads at most 8 days of trades a time
  if (end - S.bars[a].t > 8 * 86_400_000) return;                // a week or month bar: no footprint
  const all = S.bars, bars = all.slice(a, b + 1).concat(c > b ? [next] : []), starts = bars.map((x) => x.t);
  const live = all[n - 1].seq;   // the forming bar
  // Tick, volume, range and Renko bars: one print can finish several, so a trade at the time one opens is shared out by
  // their volumes; the first bar's pre (what its opening millisecond gave the bars before it, not sent) is left out.
  const vols = isTime() ? {} : { vols: bars.map((x) => x.v), pre: bars[0].pre || 0 };
  fpBusy = true;
  try {
    // RTH: not the night after each session's last bar; spec: a D chart's bars hold their trade dates' sessions
    const d = await api('POST', '/api/footprint', { symbol: S.symbol, starts, ...vols, end, rth: S.rth, spec: S.spec });
    if (key === `${S.symbol} ${S.spec} ${S.rth}` && all === S.bars) {   // the same load: bars loaded again can be numbered anew
      // The forming bar closed while this was out: the answer can hold the next bar's first trades, or miss its own
      // last ones. applyBars has dropped it and asks again, with the bar after it.
      d.bars.slice(0, b - a + 1).forEach((bar, k) => { if (bars[k].seq !== live || all.at(-1).seq === live) S.fp.set(bars[k].seq, bar); });
      if (S.fp.size > 3000) for (const seq of [...S.fp.keys()].slice(0, S.fp.size - 2000)) S.fp.delete(seq);
      fpPrim.update();
    }
  } catch (e) { console.warn('footprint', e); } finally { fpBusy = false; }
  if (fpAgain) { fpAgain = false; fpSchedule(); }
}
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { if (S.st.fp !== 'off') fpSchedule(); });
// The forming bar fills in live: refresh it once a second while it is in view.
setInterval(() => {
  if (S.st.fp === 'off' || !S.bars.length || document.visibilityState !== 'visible') return;
  const r = chart.timeScale().getVisibleLogicalRange();
  if (!S.replay && r && r.to >= S.bars.length - 1) fpFetch(true);
}, 1000);
// Its Studies panel: Show, Rows, Imbalance % and POC (index.html), then the minimum difference, Settings… (all of
// them, in the Indicators dialog) and what the imbalance rules are now.
{
  const p = document.querySelector('#st-panels .stp[data-p="fp"]'), row = document.createElement('div');
  row.className = 'row';
  row.innerHTML = `<label class="inline" title="The contracts an imbalance's stronger side needs over the weaker one (NinjaTrader's minimum delta for imbalance)">Min. difference
    <input type="number" id="fp-min" min="0" max="100000" step="1" style="width:64px"></label><span class="grow"></span>
    <button type="button" id="fp-set" title="Imbalances, stacked imbalance zones, bar statistics rows">Settings…</button>`;
  p.querySelector('.hint').before(row);
  p.querySelector('.hint').id = 'fp-info';
}
const FP_EXTEND = [['through', 'Until traded through'], ['touch', 'Until touched'], ['off', 'No (their bar only)']];
function renderFpMenu() {
  const f = S.fpSet;
  $('#fp-rows').value = String(f.rows);
  $('#fp-ratio').value = f.ratio;
  $('#fp-poc').checked = !!f.poc;
  $('#fp-min').value = f.minDiff;
  const stats = FP_STATS.filter(([k]) => f.stats.includes(k)).map(([, name]) => name.toLowerCase());
  $('#fp-info').textContent = `Imbalance: ${f.ratio}% of the diagonal row and ${f.minDiff} more contracts${f.empty ? '' : ', not against an empty row'}. `
    + `Stacked: ${f.stack ? `${f.stack} rows, ${f.extend === 'off' ? 'in their bar' : `zones until ${f.extend === 'touch' ? 'touched' : 'traded through'}`}` : 'off'}. `
    + `Under the bars: ${stats.length ? stats.join(', ') : 'nothing'}. Numbers from bars about 40px wide. From stored trades: backfilled history has none.`;
}
function fpSettingsChanged() {
  local.set('fpSet', JSON.stringify(S.fpSet));
  lookStore('fp', { ...S.fpSet });
  const was = fpBack;
  fpBackSet();
  fpMargins();
  fpPrim.update();
  if (fpBack > was) fpSchedule();   // zones on: the bars before the view too
}
const fpSetOne = (o) => { S.fpSet = fpFrom({ ...S.fpSet, ...o }); fpSettingsChanged(); renderFpMenu(); };
$('#fp-rows').onchange = (e) => fpSetOne({ rows: e.target.value });
$('#fp-ratio').onchange = (e) => {
  const v = Math.round(Number(e.target.value));
  if (!(v >= 101 && v <= 2000)) { e.target.value = S.fpSet.ratio; toast('Imbalance: 101 to 2000%'); return; }
  fpSetOne({ ratio: v });
};
$('#fp-poc').onchange = (e) => fpSetOne({ poc: e.target.checked });
$('#fp-min').onchange = (e) => {
  const v = Number(e.target.value);
  if (!(Number.isInteger(v) && v >= 0 && v <= 100000)) { e.target.value = S.fpSet.minDiff; toast('Min. difference: 0 to 100000 contracts'); return; }
  fpSetOne({ minDiff: v });
};
$('#fp-set').onclick = () => { if (S.st.fp === 'off' && !('fp' in S.stHidden)) stSet(stItem('fp'), true); openInd('fp'); };
// ---- in the Indicators dialog ('fp'): every footprint setting, in NinjaTrader's property grid, this tab's own --------
const FP_STAT_HELP = {
  vol: "The bar's volume.", delta: "Buys at the ask less sells at the bid, from the trades with a side (as the Cumulative delta indicator's).",
  dpct: 'Delta as a % of the volume.', dmin: 'The lowest the delta was during the bar, trade by trade from its first trade.',
  dmax: 'The highest the delta was during the bar, trade by trade from its first trade.',
  cum: 'The deltas added up from the session\'s first bar: the 17:00 CT open, or on an RTH chart the regular-hours open.',
  dchg: "This bar's delta less the bar before's.",
};
function fpSchema() {
  return [
    { name: 'rows', group: 'Cells', label: 'Ticks per row', choices: ['auto', '1', '2', '4', '5', '10'], description: 'auto: grouped so the numbers fit at the zoom shown.' },
    { name: 'poc', group: 'Cells', label: 'POC', type: 'bool', description: "Each bar's row with the most volume, boxed in yellow." },
    { name: 'ratio', group: 'Imbalances', label: 'Imbalance %', type: 'int', min: 101, max: 2000,
      description: 'Diagonal: the buyers at a row against the sellers one row down, the sellers against the buyers one row up. 300: at least three times.' },
    { name: 'minDiff', group: 'Imbalances', label: 'Minimum difference', type: 'int', min: 0, max: 100000,
      description: 'Contracts the stronger side needs over the weaker one, as NinjaTrader\'s minimum delta for imbalance. 10: 15 against 5 counts, 6 against 2 does not.' },
    { name: 'empty', group: 'Imbalances', label: 'Against an empty row', type: 'bool',
      description: 'Off: a row where the other side traded nothing is never an imbalance. On: it is when the minimum difference is met.' },
    { name: 'marks', group: 'Imbalances', label: 'Markers', type: 'bool',
      description: 'A bar of the up color on the right edge of a buy imbalance, the down color on the left of a sell one, in every mode; zoomed out, ticks beside the candles.' },
    { name: 'stack', group: 'Stacked imbalances', label: 'Rows in a stack', type: 'int', min: 0, max: 10,
      description: 'Rows in a row with an imbalance on the same side that make a stacked imbalance zone. 0: none.' },
    { name: 'extend', group: 'Stacked imbalances', label: 'Extend zones', choices: FP_EXTEND.map(([, t]) => t),
      description: 'Through: until a later bar trades a tick past the far side (below a buy zone, above a sell zone). Touched: until a later bar trades at any of its prices.' },
    ...FP_STATS.map(([k, name]) => ({ name: `st_${k}`, group: 'Bar statistics', label: name, type: 'bool', description: FP_STAT_HELP[k] })),
  ];
}
function fpDlgValues(f) {
  return { rows: String(f.rows), poc: !!f.poc, ratio: f.ratio, minDiff: f.minDiff, empty: f.empty, marks: f.marks, stack: f.stack,
    extend: FP_EXTEND.find(([k]) => k === f.extend)[1], ...Object.fromEntries(FP_STATS.map(([k]) => [`st_${k}`, f.stats.includes(k)])) };
}
function fpAdapter() {
  const values = () => fpDlgValues(S.fpSet), defaults = () => fpDlgValues(fpFrom({}));
  return {
    key: 'fp', presetKey: 'fp', std: true, title: 'Footprint', version: '', colorFormat: 'hex', defaultsName: 'the defaults',
    note: "Bid x ask per price from the stored trades, as NinjaTrader's Volumetric bars, in the chart's candle colors. "
      + "This tab's own (on every device).",
    shown: () => S.st.fp !== 'off', show: (on) => hideStudy('fp', !on),
    schema: fpSchema, defaults,
    overrides: () => { const v = values(), d = defaults(); return Object.fromEntries(Object.entries(v).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k]))); },
    perSymbol: () => ({}), symbolNames: [],
    async save(d) {
      const v = { ...defaults(), ...d };
      if (v.stack === 1) throw new Error('Rows in a stack: 0 (none) or 2 to 10');
      S.fpSet = fpFrom({ rows: v.rows, poc: v.poc, ratio: v.ratio, minDiff: v.minDiff, empty: v.empty, marks: v.marks, stack: v.stack,
        extend: FP_EXTEND.find(([, t]) => t === v.extend)?.[0], stats: FP_STATS.map(([k]) => k).filter((k) => v[`st_${k}`]) });
      fpSettingsChanged();
      renderFpMenu();
    },
  };
}

// ---- Tatanka indicator settings: every NinjaTrader property of the TPO Profile, Gap Analysis, HTF EMA, If/Then and
// Level Lines with NinjaTrader's default (the server's nt_schema.json), the changes stored on the server for every
// device, a few per symbol. The AMT Toolkit's are in S.amtServer. Edited in the Indicators dialog and the Plan tab. ----
S.ind = (() => { try { return JSON.parse(local.get('indCache', '')) || null; } catch { return null; } })()
  || { schema: {}, overrides: {}, symbols: {}, per_symbol: {} };
const indReady = (key) => !!S.ind.schema[key];
const indDefaults = (key) => Object.fromEntries((S.ind.schema[key]?.settings || []).map((x) => [x.name, x.default]));
// Whose per-symbol values a symbol's chart has: Level Lines on a micro, its full-size contract's (MES: ES's), as
// NinjaTrader's Sharing mode shares them (the server's SHARE).
const indSym = (key, sym = S.symbol) => S.ind.share?.[baseOf(key)]?.[sym] || sym;
function indValues(key, sym = S.symbol, set = tabSet()) {   // key: a study's, or another of it ('pvp_2'): the same starting settings; set: the tab's settings, this one's when none are given
  // Level Lines 2 and on: the range and levels are this chart's (Sharing Off), not the symbol's; the first one's are the
  // symbol's only, never the chart's
  const b = baseOf(key), mine = b === 'lines' && key !== b, own = mine ? {} : S.ind.symbols[b]?.[indSym(b, sym)] || {};
  const symNames = mine ? [] : S.ind.per_symbol?.[b] || [];
  const tab = Object.fromEntries(Object.entries(set[key] || {}).filter(([n]) => !symNames.includes(n)));
  const v = { ...indDefaults(b), ...(S.ind.overrides[b] || {}), ...own, ...tab };   // this tab's settings last
  if (key === 'ifthen' && !own.InstrumentLabel) v.InstrumentLabel = sym;   // NinjaTrader's "ES" is per chart
  return v;
}
let gapDays = (() => {   // the gap history: not a NinjaTrader setting (it scans the chart's loaded days)
  let old = null;
  try { old = JSON.parse(local.get('gaps', '{}'))?.days; } catch { /* none */ }
  const n = Number(local.get('gapDays', old ?? 90));
  return n >= 1 && n <= 180 ? Math.round(n) : 90;
})();
function indSets() {
  S.tpoSet = indValues('tpo');
  S.gapSet = { ...indValues('gap'), days: gapDays };
  S.hemaSets = Object.fromEntries(instKeys('hema').map((k) => [k, indValues(k)]));
  S.hemaSet = S.hemaSets.hema;
  S.ifSet = indValues('ifthen');
  S.llSets = Object.fromEntries(instKeys('lines').map((k) => [k, indValues(k)]));
  S.llSet = S.llSets.lines;
  S.vpSet = Object.fromEntries(vpKeys().map((k) => [k, indValues(k)]));
  S.dsmaSet = indValues('dsma');
}
indSets();

// ---- Tatanka HTF EMA: OnBarUpdate runs here on the chart's bars (studies.js), the server supplies the
// higher-timeframe EMA and the chart EMA before the first bar. Each one on the chart ('hema', 'hema_2'...) has its own
// settings (S.hemaSets), line, answer and requests: S.hx[key] (hemaOf) ------------------------------------------------
S.hx = {};
const LW_DASH = { Solid: 0, Dot: 1, Dash: 2, DashDot: 3, DashDotDot: 4 };   // Lightweight's LineStyle
const hemaSetOf = (k = 'hema') => S.hemaSets?.[k] || S.hemaSet;
function hemaStyle(k = 'hema') {
  const p = hemaSetOf(k).PlotHTFEMA || { color: '#808080', dash: 'Solid', width: 2 };
  return { color: p.color, lineWidth: Math.max(1, Math.round(p.width)), lineStyle: LW_DASH[p.dash] ?? 0 };
}
const hemaTitle = (k = 'hema') => { const o = hemaSetOf(k); return `HTF EMA(${o.HtfPeriod} ${o.HtfPeriodType},${o.EmaLength})`; };
// One's state: data (the server's answer), vals (its value at each bar), keep (what its live bars keep, htfEmaLive), its
// line, and its requests (busy, again: asked again once it answers; error; asked and failed: when last asked and when an
// answer last failed; dueAsked: the answer's due when last asked; noBars: not asked, no bars yet; start: the first bar
// last asked for; gen: one more at each reset, so an answer asked for before it is dropped). The line is left out of
// the price auto-scale: a higher timeframe's EMA can sit hundreds of points from price after a big move, and fitting it
// squashed the candles flat. Off the chart then, it goes off screen.
function hemaOf(k = 'hema') {
  return S.hx[k] ??= { data: null, vals: [], keep: htfEmaKeep(S.bars.at(-1)?.t), busy: false, again: false, error: '', asked: 0, failed: 0,
    dueAsked: null, noBars: false, start: null, gen: 0,
    line: chart.addSeries(L.LineSeries, { ...lineOpts, ...hemaStyle(k), lastValueVisible: true, title: '', autoscaleInfoProvider: () => null,
      ...(S.priceFormat ? { priceFormat: S.priceFormat } : {}) }) };
}
hemaOf();   // the first one's line: made here, before the studies' below (the series order)
const hemaLines = () => Object.values(S.hx).map((h) => h.line);
// A new load: each asks again, and none of the bars ran live (NinjaTrader's historical bars, as after a reload). A reset
// (one's settings changed, or it was taken off or put back on): NinjaTrader adds it anew, its bars historical too. An
// answer on its way was asked for before (other settings, or bars that are gone): dropped (gen), else its values would
// stay on the bars that close before the next answer comes.
function hemaReset(k) { const h = hemaOf(k); h.data = null; h.keep = htfEmaKeep(S.bars.at(-1)?.t); h.gen++; }
function hemaClear() { Object.keys(S.hx).forEach(hemaReset); }
// Daily SMA x4 (below): four plots with price markers (PaintPriceMarkers), and its labels right of the last bar
S.dsma = null;
S.dsmaVals = [];
S.dsmaLive = new Map();   // bar time -> the values a live bar showed
S.dsmaPrep = null;
const dsmaLines = [0, 1, 2, 3].map(() => chart.addSeries(L.LineSeries, { ...lineOpts, lastValueVisible: true, title: '' }));

const timeOf = (b) => (isTime() ? b.t / 1000 : b.seq);
// ---- drawing the chart's VWAPs: each one's lines from its period's values on the bars, the fills between its bands
S.vwx = {};   // key -> { lines: its series (AV_PLOTS), vals: [VWAP, band basis, its period] per bar, sig: as drawn }
const vwShown = () => (S.ext ? [] : vwKeys().filter((k) => S.st[k]));
function vwSeries(key) {   // its lines, made the first time it shows
  let x = S.vwx[key];
  if (!x) {
    const pf = S.priceFormat ? { priceFormat: S.priceFormat } : {};
    x = S.vwx[key] = { lines: Object.fromEntries(AV_PLOTS.map(([k]) => [k, chart.addSeries(L.LineSeries, { ...lineOpts, ...pf })])), vals: [], sig: '' };
    priceOnlyLayout();   // "Scale on price only" holds for its lines too
    if (S.layersReady) layerSeries();   // and they go in its layer
  }
  return x;
}
function vwDrop(key) { const x = S.vwx[key]; if (!x) return; Object.values(x.lines).forEach((l) => chart.removeSeries(l)); delete S.vwx[key]; vwPrim.update(); }
// The period a bar's value belongs to, where the line starts over (its fills are not drawn across): the session's or RTH
// day's trade date, else its week (from Monday), month, quarter or year, a holiday halt's session counted toward the next
// trading day as on the server (taTradeDay).
function vwPeriod(anchor, t) {
  if (anchor === 'session' || anchor === 'rth') return sessionDay(t);
  const d = taTradeDay(t);
  if (anchor === 'week') return String(Math.floor((Date.parse(`${d}T00:00:00Z`) / 86_400_000 + 3) / 7));
  return anchor === 'month' ? d.slice(0, 7) : anchor === 'quarter' ? `${d.slice(0, 4)}Q${Math.floor((d.slice(5, 7) - 1) / 3)}` : d.slice(0, 4);
}
// [VWAP, band basis, its period] at bar b: the server's VWAP and standard deviation for the anchor period (bar.st), the
// basis the standard deviation or 1% of the VWAP (Percentage bands); null where there is none (RTH, outside its hours).
// (period false: not needed, the values only)
function vwVal(a, b, period = true) {
  const at = VW_ANCHORS[a.anchor].at, m = b.st?.[at];
  return m == null ? null : [m, vwapBasis(m, b.st[at + 1] ?? 0, a.mode === 'pct'), period ? vwPeriod(a.anchor, b.t) : null];
}
// A line is drawn when its VWAP is on, the line is on and its band is on (the legend's eye: the VWAP off, S.st).
const vwDrawn = (key, a, k, band) => !!S.st[key] && !S.ext && a.plots[k].on && (!band || a.bands[band - 1].on);
function vwDraw(key, a = vwOf(key)) {   // all of its lines, from the bars
  const x = vwSeries(key);
  x.vals = S.st[key] && !S.ext ? S.bars.map((b) => vwVal(a, b)) : [];
  for (const [k, , band] of AV_PLOTS) {
    const drawn = vwDrawn(key, a, k, band);
    x.lines[k].applyOptions({ ...lineLook(a.plots[k]), visible: drawn, lastValueVisible: a.axis });
    x.lines[k].setData(drawn ? S.bars.map((b, i) => avPoint(a, k, band, b, x.vals[i])) : []);
  }
  x.sig = JSON.stringify([!!S.st[key], !!S.ext, a]);
}
// Draws the ones whose settings, or on and off, changed (all: the bars changed), and takes away those gone.
function vwRender(all = false) {
  const keys = vwKeys();
  for (const k of Object.keys(S.vwx)) if (!keys.includes(k)) vwDrop(k);
  for (const k of keys) {
    const a = vwOf(k), on = !!S.st[k] && !S.ext;
    if (!on && !S.vwx[k]) continue;   // never shown: no lines yet
    if (all || S.vwx[k]?.sig !== JSON.stringify([!!S.st[k], !!S.ext, a])) vwDraw(k, a);
  }
  vwPrim.update();
}
// A bar's new values (a trade), on the lines drawn: the forming bar's, or a new one's (applyBars: before it is in S.bars,
// where it goes by its number).
function vwLive(b) {
  const last = S.bars.at(-1), i = !last || b.seq > last.seq ? S.bars.length : S.bars.length - 1 - (last.seq - b.seq);
  if (i < 0) return;
  for (const k of vwShown()) {
    const x = S.vwx[k], a = vwOf(k);
    if (!x) continue;
    const val = x.vals[i] = vwVal(a, b);
    for (const [p, , band] of AV_PLOTS) if (vwDrawn(k, a, p, band)) x.lines[p].update(avPoint(a, p, band, b, val));
  }
}
// The fills between each band pair (over it when two are on, as TradingView's), not across a new period's start.
const vwPrim = new AnchoredVwapPrimitive(() => vwShown().filter((k) => S.vwx[k]?.vals.length).map((k) => {
  const a = vwOf(k), fill = (f) => `${rgbPrefix(f.color)}${f.op / 100})`;
  return { i0: 0, vals: S.vwx[k].vals, color: a.plots.v.color, marker: false, name: '', bg: '',
    fills: a.bands.map((b, j) => ({ k: b.m, on: b.on && a.fills[j].on && a.fills[j].op > 0, color: fill(a.fills[j]) })).filter((f) => f.on) };
}), () => null);
candles.attachPrimitive(vwPrim);
// Its values at bar i for the legend, data window and If/Then: [label, value, color] of the VWAP and each band that is on
// ("+1σ", "−1σ"; Percentage bands "+0.5%").
function vwValues(key, i, a = vwOf(key)) {
  const b = S.bars[i], v = b && vwVal(a, b, false), unit = a.mode === 'pct' ? '%' : 'σ', out = [['VWAP', v?.[0], a.plots.v.color]];
  a.bands.forEach((band, j) => {
    if (!band.on) return;
    out.push([`+${band.m}${unit}`, v ? vwapBand(v[0], v[1], band.m) : null, a.plots[`u${j + 1}`].color],
      [`−${band.m}${unit}`, v ? vwapBand(v[0], v[1], -band.m) : null, a.plots[`l${j + 1}`].color]);
  });
  return out;
}
function vwDataCells(i) {
  const out = [];
  for (const k of vwShown()) {
    const vals = vwValues(k, i);
    if (vals[0][1] == null) continue;
    out.push([vwName(k), px(vals[0][1])], ...vals.slice(1).map(([n, v]) => [n, v == null ? '–' : px(v)]));
  }
  return out;
}
function setStudyData() {
  vwRender(true);
  drawAvwap();
  orRender();
}
function updateStudyBar(b) { vwLive(b); orSchedule(); }
function applyStudyVisibility() {
  vwRender();
  orFeed();
  if (S.layersReady) applyLayers();   // which studies are on decides each one's pass
  const any = vwShown().length > 0 || orShown().length > 0 || MULTI.some((b) => instKeys(b).some((k) => S.st[k])) || S.st.right !== 'off' || S.st.amt || S.st.tpo || S.st.gap || S.st.dsma || S.st.ifthen || S.st.fp !== 'off' || avShown().length > 0 || S.indCfg.length > 0 || !!S.st.lvidx;
  $('#st-btn').classList.toggle('on', !!any);
}

// ---- anchored VWAPs, as TradingView's Anchored VWAP: several on a chart, each with its own anchor, source, bands
// (standard deviation or percentage, three, each with its multiplier) and the look of each line and fill ------------
// Each one is the chart's own, kept with its other studies (the open tab's, or its linked tabs' shared set; a layout's
// chart its own), for the symbol it was put on: switched to another symbol, the chart shows that one's. S.av: the
// chart's list (every symbol's), as saved; S.avx: id -> what is drawn for one shown (its lines, its values per bar).
const AV_MAX = 10;   // on a chart, for one symbol
const AV_COLORS = ['#f06292', '#ffb74d', '#4fc3f7', '#aed581', '#ba68c8', '#fff176', '#4db6ac', '#e57373'];
const AV_SRC_NAMES = { hlc3: 'hlc3 (typical)', close: 'close', ohlc4: 'ohlc4', hl2: 'hl2 (median)' };
const avId = () => `a${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
// One as saved, its settings checked and the missing ones TradingView's: hlc3, standard deviation, band 1 on (x1), 2
// and 3 off (x2, x3); the bands in the VWAP's color as the session VWAP's, each pair's fill 8% of it; its price on the
// axis and its name on the line (the band look: vwapLook, as the chart's other VWAPs).
function avClean(o) {
  if (!o || typeof o !== 'object' || typeof o.sym !== 'string' || !o.sym || !Number.isFinite(o.t)) return null;
  const on = (v, d) => (typeof v === 'boolean' ? v : d);
  return {
    id: typeof o.id === 'string' && /^[\w-]{1,24}$/.test(o.id) ? o.id : avId(), sym: o.sym, t: Math.round(o.t),
    src: Object.hasOwn(AV_SOURCES, o.src ?? '') ? o.src : 'hlc3', ...vwapLook(o, hex6(o.plots?.v?.color) || AV_COLORS[0], VW_FRESH),
    label: on(o.label, true), hidden: on(o.hidden, false), ...(o.old === true ? { old: true } : {}),
  };
}
function avNew(t, sym = S.symbol) {   // a new one: the first color its symbol's others on the chart don't have
  const used = S.av.filter((a) => a.sym === sym).map((a) => a.plots.v.color);
  return avClean({ sym, t, plots: { v: { color: AV_COLORS.find((c) => !used.includes(c)) || AV_COLORS[used.length % AV_COLORS.length] } } });
}
function avLoad() { const a = ownTab() ? ownTab().own.avwaps : rawLocal('avwaps', []); return Array.isArray(a) ? a.map(avClean).filter(Boolean) : []; }
S.av = avLoad();
S.avx = {};
function avSave() {
  if (!studyStore('avwaps', S.av.map((a) => JSON.parse(JSON.stringify(a))))) local.set('avwaps', JSON.stringify(S.av));
  cellPost('state');
}
const avShown = () => (S.ext ? [] : S.av.filter((a) => a.sym === S.symbol));
// Its name, the anchor on the CT clock: "AVWAP Nov 20 08:30"
const avName = (a) => `AVWAP ${fmtDay.format(a.t)} ${fmtHM.format(a.t)}`;
// Before, one anchor per symbol was kept for every chart (anchor:ES), so it showed on all of them. Once, the first
// chart of the layout that shows its symbol (by its place: chart 1, then 2..., whichever loads first) takes it as its
// own anchored VWAP and the old key goes: no other chart shows it, and the next load finds nothing to take. A single
// chart (a phone shows a layout's first) is the first.
function avMigrate() {
  if (TK_MULTI) return;
  const k = `anchor:${S.symbol}`, old = local.get(k, null);
  if (old == null || avEarlierChart(S.symbol)) return;   // an earlier chart of the layout takes it when it loads
  local.del(k);
  const t = parseInt(old, 10);   // '': one cleared before
  if (!Number.isFinite(t) || S.av.filter((a) => a.sym === S.symbol).length >= AV_MAX) return;
  S.av.push({ ...avNew(t), old: true });   // (a layout's chart opening for the first time doesn't copy it)
  avSave();
}
// Whether a chart before this one in the layout (by its place, not by which loaded first) shows `sym`.
function avEarlierChart(sym) {
  if (!TK_CELL) return false;   // a single chart, or the layout's first
  const want = String(sym).toUpperCase();
  for (let c = 0; c < TK_CELL; c++) if (tkCellSym(c) === want) return true;
  return false;
}
// The chart shows another symbol (and at each hello, the first too): that one's, drawn when its bars come, and an old
// anchor of it comes to this chart.
function avSymbolChanged() {
  for (const id of Object.keys(S.avx)) if (!avShown().some((a) => a.id === id)) avDrop(id);   // (a reconnect's: the same ones stay)
  avPrim.update();
  avMigrate();
}
function avFollow(list) {   // a tab's (applyStudyState)
  const av = (Array.isArray(list) ? list : []).map(avClean).filter(Boolean);
  if (JSON.stringify(av) === JSON.stringify(S.av)) return;
  S.av = av;
  drawAvwap();
  applyStudyVisibility();
}
// The earliest anchor of the ones shown (loaded back to: applyHistory), or null.
function anchorMs() { const t = avShown().filter((a) => !a.hidden).map((a) => a.t); return t.length ? Math.min(...t) : null; }
// An anchor before the bars loaded is loaded back to (applyHistory) when the most a chart holds (OLDER_MAX) can reach
// it. Minute and longer bars: not when the bars back to it are over that, counted by the clock (5 trading days a week,
// 23 hours a day or the RTH hours) or at the loaded bars' own pace (a quiet minute has no bar), whichever is fewer, a
// tenth off for holidays; it then starts at the first bar, with nothing loaded. Seconds bars (a bar only where a trade
// was), tick, volume, range and Renko bars, or a count short of it: loaded back once. One that ran out of room, or past
// the stored history, is remembered for this page's life (avwapFar: symbol, timeframe, hours and anchor), so a
// timeframe switch, tab or reconnect doesn't page back again.
const avwapFar = new Set();
function avwapReach(anchor, key) {
  if (avwapFar.has(key)) return false;
  const n = S.bars.length;
  if (!isTime() || S.spec.endsWith('s') || n < 2) return true;
  const r = S.rth && inst().rth, hm = (s) => +s.slice(0, 2) * 60 + +s.slice(3, 5);
  const day = r ? (hm(r[1]) - hm(r[0]) + 1440) % 1440 || 1440 : 23 * 60;   // minutes a day
  const back = S.bars[0].t - anchor, clock = back / (specSeconds(S.spec) * 1000) * (day / 1440) * (5 / 7);
  const pace = back * (n - 1) / Math.max(1, S.bars[n - 1].t - S.bars[0].t);
  return n + Math.min(clock, pace) * 0.9 <= OLDER_MAX;
}
// The anchor not reached: not tried again on each load when the chart is full or the stored history ended (it is when
// NinjaTrader didn't answer, or on an error).
function avwapMissed(anchor, akey) {
  const o = S.older, ended = !!o && !o.more && !o.waiting;
  if (anchor != null && S.bars[0]?.t > anchor && (S.bars.length >= OLDER_MAX || ended)) avwapFar.add(akey);
}
// One anchored before the bars loaded (typed, or a quick anchor): the older bars back to it, as a load does.
function avBack() {
  const anchor = anchorMs(), akey = `${S.symbol}|${S.spec}|${S.rth}|${anchor}`;
  if (anchor == null || !S.bars.length || anchor >= S.bars[0].t || !avwapReach(anchor, akey)) return;
  olderUntil(() => S.bars[0].t <= anchor, () => drawAvwap(), () => avwapMissed(anchor, akey));
}
// How long the chart's bars are, for the bar an anchor falls in (anchoredStart). 2D and 3D bars hold a weekend or a
// holiday as often as not: each one runs to the next one's open (barEnd). An RTH chart's bars end at the RTH close
// (barCloseMs), hours before a day or an hour is up: an anchor in the night is the next day's.
const avwapPeriod = () => (!isTime() ? 0 : S.rth && !S.ext && inst().rth ? barCloseMs : daysSpec(S.spec) ? Infinity : specSeconds(S.spec) * 1000);
// A line is drawn when it is on, its band is on, and the anchored VWAP isn't hidden (the legend's eye).
const avDrawn = (a, k, band) => !a.hidden && a.plots[k].on && (!band || a.bands[band - 1].on);
function avOf(a) {   // its drawing, made the first time it shows
  let x = S.avx[a.id];
  if (!x) {
    const pf = S.priceFormat ? { priceFormat: S.priceFormat } : {};
    x = S.avx[a.id] = { lines: Object.fromEntries(AV_PLOTS.map(([k]) => [k, chart.addSeries(L.LineSeries, { ...lineOpts, ...pf })])),
      i0: -1, vals: [], run: null, done: 0, doneSeq: null, bars: null };
    priceOnlyLayout();   // "Scale on price only" holds for its lines too
    if (S.layersReady) layerSeries();   // and they go in the anchored VWAP's layer
  }
  return x;
}
function avDrop(id) { const x = S.avx[id]; if (!x) return; Object.values(x.lines).forEach((s) => chart.removeSeries(s)); delete S.avx[id]; }
function avLook(a) {   // its lines' look, which are drawn, and their prices on the axis (Labels on the price scale)
  const x = avOf(a);
  for (const [k, , band] of AV_PLOTS) x.lines[k].applyOptions({ ...lineLook(a.plots[k]), visible: avDrawn(a, k, band), lastValueVisible: a.axis });
}
// [VWAP, band basis] at a bar, from the run's [VWAP, standard deviation]
const avVal = (a, v) => v && [v[0], vwapBasis(v[0], v[1], a.mode === 'pct')];
function avPoint(a, k, band, b, val) {   // a line's point at bar b: the VWAP, or a band its multiplier of the basis away
  if (!val) return { time: timeOf(b) };
  return { time: timeOf(b), value: band ? vwapBand(val[0], val[1], (k[0] === 'l' ? -1 : 1) * a.bands[band - 1].m) : val[0] };
}
function avFull(a, x, i0) {
  const run = new AnchoredVwapRun(a.src), n = S.bars.length, vals = [];
  for (let i = i0; i < n; i++) vals.push(avVal(a, run.step(S.bars[i], i < n - 1)));
  Object.assign(x, { i0, vals, run, done: n - 1, doneSeq: n > 1 ? S.bars[n - 2].seq : null, bars: S.bars });
  for (const [k, , band] of AV_PLOTS) x.lines[k].setData(avDrawn(a, k, band) ? vals.map((v, j) => avPoint(a, k, band, S.bars[i0 + j], v)) : []);
}
// New and forming bars only, as the indicators (indLive): closed bars step it on, the forming bar is a step not kept.
// false: the bars before changed, so from the anchor again.
function avLive(a, x) {
  const n = S.bars.length;
  if (x.bars !== S.bars || x.done > n - 1 || (x.done > x.i0 && S.bars[x.done - 1].seq !== x.doneSeq)) return false;
  for (let i = x.done; i < n; i++) {
    const val = x.vals[i - x.i0] = avVal(a, x.run.step(S.bars[i], i < n - 1));
    for (const [k, , band] of AV_PLOTS) if (avDrawn(a, k, band)) x.lines[k].update(avPoint(a, k, band, S.bars[i], val));
  }
  x.vals.length = n - x.i0;
  x.done = n - 1;
  x.doneSeq = n > 1 ? S.bars[n - 2].seq : null;
  return true;
}
// Draws the chart's anchored VWAPs for its symbol (live: a new trade, only the last bars), and takes away the lines of
// ones no longer shown.
function drawAvwap(live = false) {
  const shown = avShown(), period = avwapPeriod();
  for (const id of Object.keys(S.avx)) if (!shown.some((a) => a.id === id)) avDrop(id);
  for (const a of shown) {
    const x = avOf(a), i0 = S.bars.length ? anchoredStart(S.bars, a.t, period) : -1;
    if (!live) avLook(a);
    if (i0 < 0) {   // no bar at or after its anchor
      if (x.i0 >= 0 || !live) Object.values(x.lines).forEach((s) => s.setData([]));
      Object.assign(x, { i0: -1, vals: [], run: null, bars: null });
    } else if (!(live && x.i0 === i0 && !S.indDirty && avLive(a, x))) avFull(a, x, i0);
  }
  avPrim.update();
  if (!live) renderAvInfo();
}
// The fills, ▲ markers and names (studies.js); a marker only where its anchor is on the bars loaded.
const avState = (a) => {
  const x = S.avx[a.id], fill = (f) => `${rgbPrefix(f.color)}${f.op / 100})`;
  return { i0: x.i0, vals: x.vals, color: a.plots.v.color, marker: !!S.bars.length && a.t >= S.bars[0].t, name: a.label ? avName(a) : '',
    bg: hex6(S.cs.bg) ? `${rgbPrefix(S.cs.bg)}0.75)` : '',
    fills: a.bands.map((b, j) => ({ k: b.m, on: b.on && a.fills[j].on && a.fills[j].op > 0, color: fill(a.fills[j]) })).filter((f) => f.on) };
};
const avPrim = new AnchoredVwapPrimitive(() => avShown().filter((a) => !a.hidden && S.avx[a.id]?.i0 >= 0).map(avState), (i) => S.bars[i]?.l);
candles.attachPrimitive(avPrim);
// Its values at bar i ([VWAP, band basis]), or null
function avAt(a, i) { const x = S.avx[a.id]; return x && x.i0 >= 0 && i >= x.i0 ? x.vals[i - x.i0] || null : null; }
// Its lines' values at bar i for the legend and data window: [name, value, color], the bands that are on.
function avValues(a, i) {
  const v = avAt(a, i), unit = a.mode === 'pct' ? '%' : 'σ', out = [['VWAP', v?.[0], a.plots.v.color]];
  a.bands.forEach((b, j) => {
    if (!b.on) return;
    out.push([`+${b.m}${unit}`, v && vwapBand(v[0], v[1], b.m), a.plots[`u${j + 1}`].color], [`−${b.m}${unit}`, v && vwapBand(v[0], v[1], -b.m), a.plots[`l${j + 1}`].color]);
  });
  return out;
}
function avDataCells(i) {
  const out = [];
  for (const a of avShown()) {
    if (a.hidden || !avAt(a, i)) continue;   // (a bar before its anchor: none)
    const vals = avValues(a, i);
    out.push([avName(a), vals[0][1] == null ? '–' : px(vals[0][1])], ...vals.slice(1).map(([k, v]) => [k, v == null ? '–' : px(v)]));
  }
  return out;
}

// ---- standard indicators (runners in studies.js): averages on the price pane, the rest in panes below ---------
const IND_COLORS = { ema: ['#ffb74d', '#4fc3f7', '#aed581', '#f48fb1'], sma: ['#ce93d8', '#fff176', '#80cbc4', '#ff8a65'],
  wma: ['#80deea', '#ffcc80', '#c5e1a5'], hma: ['#f06292', '#9575cd', '#4db6ac'], vwma: ['#ffd54f', '#64b5f6'], dema: ['#a1887f', '#90caf9'],
  tema: ['#e57373', '#81c784'], smma: ['#ba68c8', '#4dd0e1'], boll: ['#ffb74d', '#4fc3f7'], kelt: ['#4dd0e1', '#ffb74d'], donch: ['#90caf9', '#ffb74d'],
  rsi: ['#b39ddb'], macd: ['#4fc3f7'], stoch: ['#4fc3f7'], stochrsi: ['#b39ddb'], willr: ['#4fc3f7'], cci: ['#ffb74d'], mom: ['#4fc3f7'],
  roc: ['#4fc3f7'], adx: ['#ffd54f'], atr: ['#ffb74d'], psar: ['#e0e0e0', '#ffb74d'], supertrend: ['#26a69a'], ichimoku: ['#2962ff'],
  obv: ['#4fc3f7'], mfi: ['#b39ddb'], volma: ['#ffb74d'], rvol: ['#90a4ae'], cvd: ['#4fc3f7'], pivots: ['#ffd54f', '#4fc3f7'],
  camarilla: ['#ffd54f', '#4fc3f7'], linreg: ['#4fc3f7', '#ffb74d'], cot: ['#ef5350'], kama: ['#f06292', '#4db6ac'], macross: ['#4fc3f7', '#aed581', '#f48fb1'],
  squeeze: ['#26a69a'], chop: ['#ffb74d'], bbw: ['#4fc3f7', '#ffb74d'], aroon: ['#4fc3f7'], cmf: ['#81c784'], adl: ['#4fc3f7'], delta: ['#4fc3f7'],
  adr: ['#ffd54f', '#4fc3f7', '#f48fb1'], swing: ['#e0e0e0'], zigzag: ['#e0e0e0', '#ffb74d'] };
// The signal lines' orange; a new indicator pane's height against the price pane's (1): a third of the chart beside one.
const IND_SIGNAL = '#ff9800', IND_PANE_H = 0.5;
// A chart's indicator list as saved (a tab's, the shared set's, a template's): each copy cleaned and with an id of its
// own. A list saved before copies kept their color and levels is shown as it was drawn, and kept that way: each copy
// without a color picked takes the one it showed (by its place among the copies of its kind), and its levels and fills
// as drawn then (indUpgrade). Removing one no longer recolors the others.
function indsFrom(a) {
  if (!Array.isArray(a)) return [];
  const out = [], seen = {}, ids = new Set();
  for (const x of a) {
    let c = indClean(x);
    if (!c) continue;
    const k = seen[c.type] = (seen[c.type] ?? -1) + 1, pal = IND_COLORS[c.type];
    if (!c.color && pal) c.color = pal[k % pal.length];
    c = indUpgrade(c);
    if (!c.id || ids.has(c.id)) c.id = indNewId(ids, out.length);
    ids.add(c.id);
    out.push(c);
    if (out.length >= IND_MAX) break;
  }
  return out;
}
// A copy's id: n<place> for one saved before copies had ids (the same each time the list loads until it is saved
// again), else random.
function indNewId(taken, at = -1) {
  let id = at >= 0 ? `n${at}` : '';
  while (!id || taken.has(id)) id = Math.random().toString(36).slice(2, 10);
  return id;
}
function loadInds() {
  return indsFrom(ownTab() ? ownTab().own.inds : rawLocal('inds', []));
}
S.indCfg = loadInds();
S.inds = [];          // per setting: {c, plots: [{s: series, pt, show, color, color2, st}], run, vals, done, doneSeq, label, extra, fill}
S.indDirty = false;   // a closed bar changed: recompute from the first bar
S.hoverIdx = -1;      // bar under the crosshair, for the values in the legends
const valPt = (b, v) => (v == null || !Number.isFinite(v) ? { time: timeOf(b) } : { time: timeOf(b), value: v });
function indFormat(c, v, pl = null) {   // pl: the plot it is of, where that has a format of its own (ADR used: percent)
  if (v == null || !Number.isFinite(v)) return '–';
  if (pl?.fmt === 'percent') return `${Math.round(v)}%`;
  const f = IND_DEFS[c.type].fmt, p = c.scale?.precision;
  if (p != null && c.type !== 'cot') return v.toFixed(p);
  if (c.type === 'cvd' || c.type === 'delta') return (v > 0 ? '+' : '') + Math.round(v);
  if (c.type === 'cot') return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v) >= 1e6 ? `${(Math.abs(v) / 1e6).toFixed(2)}M` : `${(Math.abs(v) / 1e3).toFixed(1)}K`}`;
  if (typeof f === 'number') return v.toFixed(f);
  if (f === 'volume') return Math.round(v).toLocaleString('en-US');
  if (f === 'fine') return v.toFixed(inst().decimals + 2);
  return px(v);
}
// The price scale's format: the precision picked, else the indicator's (fmt).
function indPf(c) {
  const def = IND_DEFS[c.type], dec = inst().decimals, p = c.scale?.precision;
  if (p != null) return { type: 'price', precision: p, minMove: 10 ** -p };
  if (def.fmt === 'volume') return { type: 'volume' };
  if (typeof def.fmt === 'number') return { type: 'price', precision: def.fmt, minMove: 10 ** -def.fmt };
  if (def.fmt === 'fine') return { type: 'price', precision: dec + 2, minMove: 10 ** -(dec + 2) };
  return { type: 'price', precision: dec, minMove: inst().tick_size };
}
const indColor = (pick, main) => ({ main, signal: IND_SIGNAL, up: C.up, down: C.down }[pick] || pick);
// A color at an opacity: '#rrggbb', or '#rrggbbaa' under 100%.
const indAlpha = (hex, op) => (op >= 100 ? hex : `${hex}${Math.floor(Math.max(0, op) * 2.55).toString(16).padStart(2, '0')}`);
const IND_LS = () => ({ solid: L.LineStyle.Solid, dotted: L.LineStyle.Dotted, dashed: L.LineStyle.Dashed });
// A plot's style with its colors as drawn: main is the copy's color, up and down the chart's candle colors.
function indStyle(c, j) {
  const st = indPlotStyle(c, j), main = c.color || '#ffffff';
  return { ...st, color: indColor(st.color, main), ...(st.color2 ? { color2: indColor(st.color2, main) } : {}) };
}
// A histogram's bar color: above or below zero, or (Four colors, TradingView's) also rising or falling from the bar
// before. alpha false: as the legend writes the value.
function indHistColor(st, v, prev, alpha = true) {
  let col = v >= 0 ? st.color : st.color2 || st.color;
  if (st.four) {
    const up = prev != null && Number.isFinite(prev) && prev < v;
    col = st.c4[v >= 0 ? (up ? 0 : 1) : (up ? 2 : 3)];
  }
  return alpha ? indAlpha(col, st.opacity) : col;
}
// An indicator from its plots (ta.js IND_DEFS) in their own style: lines, steps, dots, histograms, candles; pivots as a
// segment a period (IndLevelsPrimitive); the Ichimoku cloud ahead of the bars (IchimokuPrimitive); levels as price
// lines and fills under the plots (IndFillPrimitive); a window drawn over its last bars. Each plot's last value on the
// price scale unless turned off. A plot its settings don't draw (RSI's Bollinger Bands without SMA + Bollinger Bands,
// ta.js indOn) has no series: ind.plots holds the drawn ones, in IND_DEFS' order. at: where it draws (indPlaces: its
// pane, its price scale, its pane's height if it is the pane's first); none, where its kind draws: a pane of its own
// below the others, or the price pane (the volume's scale for Volume MA).
function makeInd(c, at) {
  const def = IND_DEFS[c.type], pane = at ? at.pane : def.pane === true ? chart.panes().length : 0, add = (type, o) => chart.addSeries(type, o, pane);
  const scaleId = at ? at.scale : def.pane === 'vol' ? 'vol' : '';
  const pf = indPf(c), vol = scaleId === 'vol', tags = c.scale?.label !== false && at?.tags !== false, LS = IND_LS(), fold = !!at?.fold;   // (collapsed: its header only)
  const range = def.range && ((lib) => {   // grow: a value past its range is in view too (Choppiness after a big gap)
    const [lo, hi] = def.range, r = def.grow ? lib?.()?.priceRange : null;
    return { priceRange: { minValue: Math.min(lo, r?.minValue ?? lo), maxValue: Math.max(hi, r?.maxValue ?? hi) } };
  });
  const ind = { c, color: c.color, plots: [], run: null, vals: [], done: 0, doneSeq: null, label: null, extra: null, fill: null,
    at: { pane, lib: at?.lib ?? pane, scale: scaleId, k: at?.k ?? 0, ...(fold ? { fold } : {}) } };
  const order = def.plots.map((_, j) => j).sort((a, b) => (def.plots[a].z || 0) - (def.plots[b].z || 0));   // a histogram under the lines
  for (const j of order) {
    if (!indOn(c, def.plots[j].on)) continue;
    const pl = def.plots[j], st = indStyle(c, j), show = st.show && !c.hidden;
    // on the price's scale nothing makes room for ADR's levels (stretch) or for a level that is not shown; on a scale of
    // its own they are all it has to go by
    const quiet = !pane && !scaleId && (def.stretch === false || (pl.kind === 'level' && !st.show));
    const base = { priceFormat: pf, priceLineVisible: false, lastValueVisible: tags && pl.price !== false && !vol && !fold, visible: !fold && pl.kind !== 'value' && (pl.kind === 'level' ? !c.hidden : show),
      ...(scaleId ? { priceScaleId: scaleId } : {}), ...(range ? { autoscaleInfoProvider: range } : quiet ? { autoscaleInfoProvider: () => null } : {}) };
    const p = { pl, st, show, color: st.color, color2: st.color2, quiet };
    if (pl.kind === 'hist') {
      p.s = add(L.HistogramSeries, { ...base, ...(pl.color2 ? {} : { color: indAlpha(st.color, st.opacity) }) });   // (colored bar by bar)
      p.pt = pl.color2 ? (b, o, prev) => (o[pl.i] == null || !Number.isFinite(o[pl.i]) ? { time: timeOf(b) }
        : { time: timeOf(b), value: o[pl.i], color: indHistColor(st, o[pl.i], prev?.[pl.i]) }) : (b, o) => valPt(b, o[pl.i]);
    } else if (pl.kind === 'candle') {   // cumulative delta: each bar from the running total before it to the total after it
      p.s = add(L.CandlestickSeries, { ...base, upColor: indAlpha(st.color, st.opacity), downColor: indAlpha(st.color2, st.opacity),
        borderVisible: false, wickVisible: false });
      p.pt = (b, o) => (o[0] == null || o[1] == null ? { time: timeOf(b) }
        : { time: timeOf(b), open: o[0], high: Math.max(o[0], o[1]), low: Math.min(o[0], o[1]), close: o[1] });
    } else {
      // a step line also on a higher timeframe with Wait for timeframe closes: each bar holds the last closed one's value
      const steps = pl.kind === 'step' || (pl.kind === 'line' && !!c.tf && c.wait !== false && !!htfOf(c).tf);
      p.s = add(L.LineSeries, { ...base, color: indAlpha(st.color, st.opacity), lineWidth: st.width, lineStyle: LS[st.dash] ?? LS.solid,
        crosshairMarkerVisible: false, ...(steps ? { lineType: L.LineType.WithSteps } : {}),
        ...(pl.kind === 'dots' ? { lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: st.width * 0.75, lastValueVisible: false } : {}),
        ...(pl.kind === 'level' || pl.i == null ? { lineVisible: false, lastValueVisible: false } : {}) });
      if (pl.kind === 'line') p.steps = steps;
      if (pl.i == null) p.drawn = true;   // marks and legs: no values of its own (indmore.js draws them)
      else if (pl.i < 0) { p.lagging = true; p.pt = (b) => ({ time: timeOf(b) }); }   // Ichimoku's lagging close: indLagging
      else p.pt = (b, v, prev) => (pl.dir == null || v[1] === pl.dir ? valPt(b, v[pl.i])
        // not drawn there: see-through, as a bar with no value would be joined over; on the bar it ends, at its last level (no jump to the other side's)
        : pl.kind === 'line' && v[pl.i] != null ? { time: timeOf(b), value: prev?.[1] === pl.dir ? prev[pl.i] : v[pl.i], color: 'rgba(0, 0, 0, 0)' } : { time: timeOf(b) });
    }
    if (pl.dir != null && pl.kind === 'line') p.tag = base.lastValueVisible;   // its price on the scale only while it is the side drawn (indDirTags)
    ind.plots[j] = p;
  }
  ind.plots = ind.plots.filter(Boolean);
  // what levels and fills hang on: the first plot shown (a hidden series draws nothing of its own)
  const host = (ind.plots.find((p) => p.show && p.pl.kind !== 'level' && p.pl.kind !== 'value' && !p.drawn) || ind.plots[0]).s;
  for (const lv of fold ? [] : indLevels(c)) {
    if (lv.show) host.createPriceLine({ price: lv.value, color: indAlpha(lv.color, lv.opacity), lineWidth: lv.width, lineStyle: LS[lv.dash] ?? LS.dashed, axisLabelVisible: false });
  }
  if (!fold && def.fills && indFillState(ind)) host.attachPrimitive(ind.fill = new IndFillPrimitive(() => indFillState(ind)));   // one shown
  if (!fold && def.plots.some((pl) => pl.kind === 'level')) ind.plots[0].s.attachPrimitive(ind.extra = new IndLevelsPrimitive(() => indLevelsState(ind)));
  if (!fold && !c.hidden && globalThis.INDMORE && def.plots.some((pl) => pl.i == null)) ind.plots[0].s.attachPrimitive(ind.marks = new globalThis.INDMORE.Turns(() => globalThis.INDMORE.turnsState(ind)));
  if (!fold && c.type === 'ichimoku') host.attachPrimitive(ind.extra = new IchimokuPrimitive(() => ichimokuState(ind)));
  if (range) host.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.08 } });
  if (fold && !at.k) host.priceScale().applyOptions({ textColor: 'rgba(0, 0, 0, 0)' });   // a collapsed pane: no numbers on its axis (its pane goes with it)
  if (pane > 0) {
    if (!at || at.h != null) ind.plots[0].s.getPane().setStretchFactor(at ? at.h : IND_PANE_H);   // the price pane is 1
    ind.label = { update: paneHdQueue };   // its name, values and buttons over the pane (paneHds)
    ind.plots[0].s.getPane().attachPrimitive(ind.probe = new PaneProbe(paneHdQueue));
  }
  return ind;
}
// A pane's top left: steps right of the drawing toolbar where the toolbar reaches down into it.
function labelX(series) {
  const bar = $('#draw-bar');
  if (bar.hidden) return 6;
  const r = bar.getBoundingClientRect(), p = series.getPane().getHTMLElement()?.getBoundingClientRect();
  if (!p || r.bottom < p.top + 4 || r.top > p.top + 18 || r.left > p.left + 60) return 6;
  return Math.max(6, r.right - p.left + 6);
}
// What indmore.js does for the indicators (marks at turns, the names of level lines, a few words and sizes), called through
// here alone. While that file did not load, or where one of its functions fails, the chart and every line go on without that
// part: `or` is said in its place, and the log says why, once.
const indMoreFailed = new Set();
function indMore(what, or = null, ...args) {
  if (!globalThis.INDMORE) return or;
  try { return globalThis.INDMORE[what](...args); } catch (e) {
    if (!indMoreFailed.has(what)) { indMoreFailed.add(what); console.error('indmore.js', what, e); }
    return or;
  }
}
// Title and values at the crosshair (or the last bar), each in its plot's color.
function indParts(ind) {
  const n = S.hoverIdx >= 0 && S.hoverIdx < ind.vals.length ? S.hoverIdx : ind.vals.length - 1, v = ind.vals[n];
  if (ind.c.type === 'cot' && S.cot?.error) return [[`COT: ${S.cot.error}`, C.dim]];
  const parts = [[indTitle(ind.c), C.dim]], why = indMore('why', ind.c.tf ? htfWhy(ind.c) : '', ind, v);
  if (why) return [...parts, [why, C.dim]];
  if (!v || ind.c.hidden) return parts;
  return [...parts, ...indValueParts(ind, v, ind.vals[n - 1])];
}
// Each plot's value in its color, the hidden ones left out (a line drawn by two plots, as SuperTrend's up and down,
// once: in the one drawn). prev: the bar before's, for a histogram colored by rising and falling. named: each with its
// line's name too ([value, color, name]).
function indValueParts(ind, v, prev, named = false) {
  const out = [], seen = new Set(), cot = ind.c.type === 'cot';
  for (const p of ind.plots) {
    const pl = p.pl, i = pl?.i;
    if (i == null || i < 0 || !p.show || seen.has(i) || (pl.dir != null && v[1] !== pl.dir) || (pl.legend === false && !named)) continue;
    seen.add(i);
    if (pl.text) { out.push(named ? [pl.text, p.color, ''] : [pl.text, p.color]); continue; }   // a state in words (squeeze on)
    const col = pl.kind === 'candle' ? (v[1] >= v[0] ? p.color : p.color2) : pl.kind === 'hist' && pl.color2 ? indHistColor(p.st, v[i], prev?.[i], false) : p.color;
    const text = `${indFormat(ind.c, v[i], pl)}${pl.tail?.(v, ind.c) || ''}`;
    out.push(named ? [text, col, indPlotLabel(IND_DEFS[ind.c.type], pl)] : [`${cot || pl.kind === 'value' ? `${pl.label} ` : ''}${text}`, col]);
  }
  const away = named ? '' : indMore('awayNote', '', ind);
  if (away) out.push([away, C.dim]);
  return out;
}
function indFull(ind) {
  const n = S.bars.length;
  let run = null, vals;
  const tf = ind.c.tf ? htfOf(ind.c) : { tf: null };
  if (tf.tf) vals = htfFull(ind);   // on a higher timeframe's bars (below)
  else if (tf.why) {   // one below the chart's: nothing drawn, its legend says why
    ind.htf = null;
    run = { step: () => IND_NONE };
    vals = new Array(n).fill(IND_NONE);
  } else {
    ind.htf = null;
    run = indRunner(ind.c, isTime() && S.spec.endsWith('s'));
    vals = new Array(n);
    for (let i = 0; i < n; i++) vals[i] = run.step(S.bars[i], i < n - 1);
  }
  Object.assign(ind, { run, vals, done: Math.max(n - 1, 0), doneSeq: n > 1 ? S.bars[n - 2].seq : null });
  const steps = ind.c.wait !== false && !!tf.tf;   // (the chart's timeframe changed since its lines were made)
  for (const p of ind.plots) if (p.steps != null && p.steps !== steps) { p.steps = steps; p.s.applyOptions({ lineType: steps ? L.LineType.WithSteps : L.LineType.Simple }); }
  if (IND_DEFS[ind.c.type].window) indWindow(ind);
  else for (const p of ind.plots) if (!p.drawn) p.s.setData(p.lagging ? indLagging(ind) : S.bars.map((b, i) => p.pt(b, vals[i], vals[i - 1])));
  indMore('dirTags', null, ind);
  ind.label?.update();
  ind.extra?.update();
  ind.fill?.update();
  ind.marks?.update();
}
// Ichimoku's lagging line: each bar's close drawn displacement - 1 bars back (none on a higher timeframe: its bars are
// that timeframe's, which the chart's bars don't count).
function indLagging(ind) {
  if (ind.htf) return [];
  const n = S.bars.length, shift = Math.max(0, ind.c.disp - 1);
  return S.bars.map((b, i) => (i + shift < n ? { time: timeOf(b), value: S.bars[i + shift].c } : { time: timeOf(b) }));
}
// The regression channel: the line through the last bars as the last one has it (none before them). On a higher
// timeframe its points are that timeframe's bars, each at the chart bar that ends with it (htfPositions).
function indWindow(ind) {
  const n = S.bars.length, o = ind.vals[n - 1];
  if (!o || o[0] == null) { for (const p of ind.plots) p.s.setData([]); return; }
  const [end, , , slope, band, m] = o;
  if (ind.htf?.eng) {
    // its last point: the last closed bar of that timeframe, or (Wait off) the forming one, at the last chart bar
    const pos = htfPositions(ind), last = ind.htf.eng.partial ? pos[n - 1] : ind.htf.eng.k - 1, first = last - (m - 1), pts = [[], [], []];
    S.bars.forEach((b, j) => {
      if (pos[j] == null || pos[j] < first - 1e-9 || pos[j] > last + 1e-9) return;
      const mid = end - slope * (last - pos[j]);
      [mid, mid + band, mid - band].forEach((v, k) => pts[k].push({ time: timeOf(b), value: v }));
    });
    ind.plots.forEach((p, k) => p.s.setData(pts[k]));
    return;
  }
  ind.plots.forEach((p, k) => p.s.setData(S.bars.slice(n - m).map((b, j) => {
    const mid = end - slope * (m - 1 - j);
    return { time: timeOf(b), value: k === 0 ? mid : k === 1 ? mid + band : mid - band };
  })));
}
// Levels (pivots): a segment for each run of bars with the same level, from half a bar before the first to half a bar
// after the last, and in front of everything the latest one's name and price at its right end (indmore.js indNamesDraw).
class IndLevelsPrimitive {
  constructor(getState) {
    this.getState = getState;
    this.p = null;
    this.views = [{ zOrder: () => 'normal', renderer: () => (this.p ? { draw: (t) => t.useMediaCoordinateSpace((sc) => this.draw(sc.context, sc.mediaSize)) } : null) },
      { zOrder: () => 'top', renderer: () => (this.p && this.getState()?.levels?.length ? { draw: (t) => t.useMediaCoordinateSpace((sc) => indMore('names', null, sc.context, sc.mediaSize, this.getState().id)) } : null) }];
  }
  draw(ctx) {
    const st = this.getState();
    if (!st || !st.vals.length) return;
    const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), n = st.vals.length;
    if (!r) return;
    const half = ts.options().barSpacing / 2, i0 = Math.max(0, Math.floor(r.from) - 1), i1 = Math.min(n - 1, Math.ceil(r.to) + 1);
    ctx.save();
    for (const lv of st.levels) {
      ctx.strokeStyle = lv.color;
      ctx.lineWidth = lv.width;
      ctx.setLineDash(lv.dash === 'dashed' ? [4 * lv.width, 3 * lv.width] : lv.dash === 'dotted' ? [lv.width, 2 * lv.width] : []);
      let j = i0;
      while (j <= i1) {
        const v = st.vals[j]?.[lv.i];
        let k = j;
        while (k + 1 <= i1 && st.vals[k + 1]?.[lv.i] === v) k += 1;
        const y = v == null ? null : this.p.series.priceToCoordinate(v);
        if (y != null) {
          const x0 = ts.logicalToCoordinate(j) - half, x1 = ts.logicalToCoordinate(k) + half, yy = Math.round(y) + (lv.width % 2 ? 0.5 : 0);
          ctx.beginPath(); ctx.moveTo(x0, yy); ctx.lineTo(x1, yy); ctx.stroke();
        }
        j = k + 1;
      }
    }
    ctx.restore();
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; }
  paneViews() { return this.views; }
  update() { if (this.p) this.p.requestUpdate(); }
}
function indLevelsState(ind) {
  const def = IND_DEFS[ind.c.type], last = ind.vals[ind.vals.length - 1], tf = def.tfs && ind.c.tf !== def.tfs[0] ? ` ${ind.c.tf}` : '';   // ADR's of a week or a month say so
  return { id: ind.c.id, vals: ind.vals, fmt: (v) => indFormat(ind.c, v),
    levels: ind.plots.filter((p) => p.pl?.kind === 'level' && p.show).map((p) => ({ i: p.pl.i, color: indAlpha(p.color, p.st.opacity), width: p.st.width,
      dash: p.st.dash, label: def.lines[p.pl.i][1] + tf, note: def.note?.(last, p.pl.i) || '' })) };
}
// The fills under an indicator's plots (TradingView's): between its highest and lowest level shown, across the pane
// (RSI's 70 to 30), or between two of its lines bar by bar (Bollinger's upper and lower band).
class IndFillPrimitive extends IndLevelsPrimitive {
  constructor(getState) {
    super(getState);
    this.views[0].zOrder = () => 'bottom';
  }
  draw(ctx, size) {
    const st = this.getState();
    if (!st || !this.p) return;
    const Y = (v) => (v == null || !Number.isFinite(v) ? null : this.p.series.priceToCoordinate(v));
    ctx.save();
    for (const f of st.fills) {
      ctx.fillStyle = f.color;
      if (f.kind === 'levels') {
        const y0 = Y(f.hi), y1 = Y(f.lo);
        if (y0 != null && y1 != null) ctx.fillRect(0, Math.min(y0, y1), size.width, Math.abs(y1 - y0));
        continue;
      }
      const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), n = st.vals.length;
      if (!r || !n) continue;
      const i0 = Math.max(0, Math.floor(r.from) - 1), i1 = Math.min(n - 1, Math.ceil(r.to) + 1);
      let run = [];
      const flush = () => {
        if (run.length > 1) {
          ctx.beginPath();
          run.forEach(([x, ya], k) => (k ? ctx.lineTo(x, ya) : ctx.moveTo(x, ya)));
          for (let k = run.length - 1; k >= 0; k--) ctx.lineTo(run[k][0], run[k][2]);
          ctx.closePath();
          ctx.fill();
        }
        run = [];
      };
      let was = null;   // the bar before (side: a fill only where a is above b, 1, or below it, -1; it ends where they cross)
      for (let j = i0; j <= i1; j++) {
        const x = ts.logicalToCoordinate(j), ya = Y(st.vals[j]?.[f.a]), yb = Y(st.vals[j]?.[f.b]);
        if (x == null || ya == null || yb == null) { flush(); was = null; continue; }
        if (f.side) {
          const d = (yb - ya) * f.side;
          if (was && was.d * d < 0) { const k = was.d / (was.d - d), y = was.ya + (ya - was.ya) * k; run.push([was.x + (x - was.x) * k, y, y]); }
          was = { x, ya, d };
          if (d <= 0) { flush(); continue; }
        }
        run.push([x, ya, yb]);
      }
      flush();
    }
    ctx.restore();
  }
}
function indFillState(ind) {
  const def = IND_DEFS[ind.c.type], shown = indLevels(ind.c).filter((lv) => lv.show).map((lv) => lv.value), fills = [];
  def.fills.forEach((f, k) => {
    const st = indFillStyle(ind.c, k);
    const side = { above: 1, below: -1 }[f.kind];
    if (!st.show || (f.kind !== 'levels' && f.kind !== 'plots' && !side) || !indOn(ind.c, f.on)) return;
    const color = indAlpha(indColor(st.color, ind.c.color || '#ffffff'), st.opacity);
    if (f.kind === 'plots' || side) fills.push({ kind: 'plots', a: f.a, b: f.b, ...(side ? { side } : {}), color });
    else if (shown.length > 1) fills.push({ kind: 'levels', hi: Math.max(...shown), lo: Math.min(...shown), color });
  });
  return fills.length ? { vals: ind.vals, fills } : null;
}
// The Ichimoku cloud between Span A and Span B, displacement - 1 bars ahead of where they were made (past the last bar
// too), in its fill colors: Span A above, Span B above; and the spans' lines out there.
class IchimokuPrimitive extends IndLevelsPrimitive {
  draw(ctx) {
    const st = this.getState();
    if (!st || !st.vals.length) return;
    const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), n = st.vals.length, sh = st.shift;
    if (!r) return;
    const j0 = Math.max(0, Math.floor(r.from) - 1 - sh), j1 = Math.min(n - 1, Math.ceil(r.to) + 1 - sh);
    const Y = (v) => (v == null ? null : this.p.series.priceToCoordinate(v)), X = (j) => ts.logicalToCoordinate(j + sh);
    ctx.save();
    for (let j = j0; j < j1; j++) {
      const { ia = 4, ib = 5 } = st, a0 = st.vals[j]?.[ia], b0 = st.vals[j]?.[ib], a1 = st.vals[j + 1]?.[ia], b1 = st.vals[j + 1]?.[ib];
      if (a0 == null || b0 == null || a1 == null || b1 == null) continue;
      const x0 = X(j), x1 = X(j + 1), ya0 = Y(a0), yb0 = Y(b0), ya1 = Y(a1), yb1 = Y(b1);
      if ([x0, x1, ya0, yb0, ya1, yb1].some((x) => x == null)) continue;
      const fill = a0 + a1 >= b0 + b1 ? st.up : st.down;
      if (fill) {
        ctx.fillStyle = fill;
        ctx.beginPath(); ctx.moveTo(x0, ya0); ctx.lineTo(x1, ya1); ctx.lineTo(x1, yb1); ctx.lineTo(x0, yb0); ctx.closePath(); ctx.fill();
      }
      if (j + 1 + sh > n - 1) {   // past the last bar: the spans' own lines (the series stop at it)
        for (const [ya, yb, ln] of [[ya0, ya1, st.lineA], [yb0, yb1, st.lineB]]) {
          if (!ln) continue;
          ctx.lineWidth = ln.width;
          ctx.strokeStyle = ln.color;
          ctx.beginPath(); ctx.moveTo(x0, ya); ctx.lineTo(x1, yb); ctx.stroke();
        }
      }
    }
    ctx.restore();
  }
}
function ichimokuState(ind) {
  const fill = (k) => { const st = indFillStyle(ind.c, k); return st.show ? `rgba(${hexRgb(indColor(st.color, ind.c.color)).join(', ')}, ${st.opacity / 100})` : null; };
  const line = (j) => { const p = ind.plots[j]; return p?.show ? { color: indAlpha(p.color, p.st.opacity), width: p.st.width } : null; };
  // on a higher timeframe: the cloud between the spans as each bar shows them, not drawn ahead (its bars are that
  // timeframe's); else between the spans made at each bar, displacement - 1 bars ahead
  const htf = !!ind.htf;
  return { vals: ind.vals, shift: htf ? 0 : Math.max(0, ind.c.disp - 1), ia: htf ? 2 : 4, ib: htf ? 3 : 5, up: fill(0), down: fill(1), lineA: line(2), lineB: line(3) };
}
// New and forming bars only: closed bars step the runner on, the forming bar is a step that is not kept.
function indLive(ind) {
  const n = S.bars.length;
  if (ind.done > n - 1 || (ind.done > 0 && S.bars[ind.done - 1].seq !== ind.doneSeq) || ((ind.c.tf || ind.htf) && htfStale(ind))) { indFull(ind); return; }
  const win = IND_DEFS[ind.c.type].window, closed = ind.done < n - 1, step = ind.htf ? htfStep(ind) : (i) => ind.run.step(S.bars[i], i < n - 1);
  for (let i = ind.done; i < n; i++) {
    const v = ind.vals[i] = step(i);
    if (!win) for (const p of ind.plots) if (!p.lagging && !p.drawn) p.s.update(p.pt(S.bars[i], v, ind.vals[i - 1]));
  }
  ind.vals.length = n;
  if (win) indWindow(ind);
  indMore('dirTags', null, ind);
  for (const p of ind.plots) if (p.lagging && closed) p.s.setData(indLagging(ind));   // as bars close
  ind.extra?.update();
  ind.fill?.update();
  ind.marks?.update();
  ind.done = Math.max(n - 1, 0);
  ind.doneSeq = n > 1 ? S.bars[n - 2].seq : null;
  ind.label?.update();
}
function indsUpdate(full = false) {
  if (S.indDirty) { full = true; S.indDirty = false; }
  for (const ind of S.inds) {
    if (full || !(ind.run || ind.htf)) { indFull(ind); continue; }
    try { indLive(ind); } catch (e) { console.warn('indicator update', e); indFull(ind); }
  }
  if (full) indMore('room');
  htfWake();
  paneHdQueue();
}
chart.timeScale().subscribeVisibleLogicalRangeChange(() => indMore('away'));   // (a ZigZag with no turn in view says so)

// ---- higher timeframes, as TradingView's Timeframe input: a copy with one (its record's tf) is worked out on that
// timeframe's bars as the app builds them for its chart (this chart's symbol and session, RTH or not, with the
// exchange's holidays and early closes), through a subscription of their own (history, then live), older ones from
// /api/older as far back as the chart's bars need; and shown on the chart's bars by ta.js' IndHtf, each chart bar
// seeing the bars of that timeframe closed by its own close (Wait for timeframe closes off: the forming one too, from
// the chart's own bars, or where they don't divide that timeframe from finer bars that do: htfFine). One set per
// timeframe for every copy on it. In bar replay only those opened before the replay clock count. On a free-data chart
// the bars of that timeframe come as its chart's do (htfExtLoad: the source's, polled), and close on its exchange's
// clock (extClose).
S.htf = {};   // timeframe -> {key, id, ws, bars, ends (when each closes), rev (one more when bars a copy used change), more, busy, error}
const HTF_WARM = 300;   // that timeframe's bars wanted before the chart's first bar, so its values there are settled
const htfOwnId = (id) => id >= 5e6 && id < 6e6;   // the subscriptions' ids (the opening range's are 3e6 on, compare lines' 1e6)
let htfSeq = 0, htfTimer = 0, htfTimerAt = 0;
const htfKind = () => (/^\d+[smhDWM]$/.test(S.spec) ? 'time' : 'bars');   // from the spec: the history may be on its way
// A copy's timeframe on this chart ({tf: null}: the chart's bars; why: one it can't be worked out on here). A free-data
// chart takes one its source builds a chart of (minutes and hours up to a day, days, weeks, months; FRED and EIA: 1D,
// 1W, 1M).
function htfOf(c) {
  const o = indTfOf(c, S.spec, htfKind());
  if (!o.tf) return o;
  if (S.ext) return specOk(o.tf) ? o : { tf: null, why: `${c.tf}: ${S.symbol}'s data has no ${c.tf} bars (${(S.ext.specs || EXT_SPECS[extSource(S.symbol)]).join(', ')})` };
  if (!S.instruments[S.symbol]) return { tf: null, why: `${c.tf}: a higher timeframe needs this chart's bars` };
  return o;
}
const htfOn = (ind) => !!htfOf(ind.c).tf;
// Whether this chart's bars divide tf: each close of tf is a chart bar's close (5m bars and 1h; any intraday bars and a
// day or longer, as the day's close ends them; 1D bars and a week). Not on tick, volume, range or Renko charts.
function htfDivides(tf) {
  if (htfKind() !== 'time') return false;
  const cal = /^(\d+)([DWM])$/, a = cal.exec(S.spec), b = cal.exec(tf);
  if (!a) return b ? true : taTfSec(tf) % taTfSec(S.spec) === 0;
  if (!b) return false;
  const [n, u] = [Number(a[1]), a[2]], [m, v] = [Number(b[1]), b[2]];
  if (u === 'D') return n === 1 || (v === 'D' && m % n === 0);
  return u === v && m % n === 0;   // weeks into weeks, months into months
}
// The finer bars a Wait-off copy on tf builds its forming bar from where this chart's bars don't divide tf (ta.js
// IndHtf's m), so its value is exact: minutes from the stored 1-minute bars, the longest that divides both (1m for 5m
// on a 2m chart, 3m for 45m on a 6m chart), days for a week or a month on a 2D or 1W chart. None where the chart's bars
// divide it, on a free-data chart (no 1-minute bars here) or where the chart's bars don't end on a minute (seconds,
// ticks, volume, range, Renko).
function htfFine(tf) {
  if (!tf || S.ext || !S.instruments[S.symbol] || htfKind() !== 'time' || htfDivides(tf)) return null;
  if (/^\d+[DWM]$/.test(S.spec)) {
    const u = S.spec.slice(-1);
    return u === tf.slice(-1) && u !== 'D' ? `1${u}` : '1D';   // (2W into 3W: weeks; else days)
  }
  if (/[DWM]$/.test(tf) || S.spec.endsWith('s')) return null;
  const gcd = (x, y) => (y ? gcd(y, x % y) : x), g = gcd(taTfSec(S.spec), taTfSec(tf)) / 60;
  return g % 60 === 0 ? `${g / 60}h` : `${g}m`;
}
// Said in a Wait-off copy's legend row and pane header (their tooltip) where its forming bar is an estimate: the
// chart's bars don't divide its timeframe and there are no finer bars to build it from.
function htfNote(c) {
  const tf = c?.tf && c.wait === false ? htfOf(c).tf : null;
  if (!tf || htfDivides(tf) || htfFine(tf)) return '';
  const est = `so a chart bar that spans a ${tf} close counts in the next ${tf} bar: the forming bar's value is an estimate (each closed bar's is exact).`;
  if (htfKind() !== 'time') return `With Wait for timeframe closes off, the forming ${tf} bar is built from this chart's ${specWords(S.spec)}, which close at any time, ${est}`;
  const why = S.ext ? `there are no 1-minute bars of ${S.symbol} here` : 'its seconds bars don\'t end on a minute';
  return `With Wait for timeframe closes off, the forming ${tf} bar is built from this chart's ${specWords(S.spec)}, which don't divide ${tf}, and ${why}, ${est}`;
}
// What the copies need: the timeframes they are on, and the finer bars of a Wait-off one (fine: how far before the
// chart's first bar they must reach, its timeframe's length: the bar that holds that first bar from its open).
function htfWant() {
  const want = new Map();
  for (const c of S.indCfg) {
    const tf = c.tf && htfOf(c).tf;
    if (!tf) continue;
    if (!want.has(tf) || want.get(tf).fine) want.set(tf, { fine: 0 });
    const f = c.wait === false ? htfFine(tf) : null;
    if (f && !(want.has(f) && !want.get(f).fine)) want.set(f, { fine: Math.max(want.get(f)?.fine || 0, taTfSec(tf) * 1000) });
  }
  return want;
}
// The subscriptions the copies need, made, kept or dropped: another symbol or session asks anew; a new connection asks
// again, the bars kept until its history comes. On a free-data chart each is polled (htfExtLoad).
const htfKey = (tf) => `${S.ext ? 'ext|' : ''}${S.symbol}|${S.rth ? 1 : 0}|${tf}`;
function htfFeed() {
  const want = htfWant(), open = S.ws?.readyState === 1;
  for (const [tf, x] of Object.entries(S.htf)) {
    if (want.has(tf) && x.key === htfKey(tf)) { x.fine = want.get(tf).fine; continue; }
    if (x.id && x.ws === S.ws && open) send({ op: 'unsub', id: x.id });
    clearTimeout(x.poll);
    x.stop?.abort();
    delete S.htf[tf];
  }
  for (const [tf, w] of want) {
    let x = S.htf[tf];
    if (!x) x = S.htf[tf] = { key: htfKey(tf), id: 0, ws: null, bars: [], ends: [], rev: 0, more: !S.ext, busy: false, error: '', fine: w.fine };
    if (S.ext) { if (!x.asked) { x.asked = true; htfExtLoad(tf, x); } continue; }
    if (open && (x.ws !== S.ws || !x.id)) {
      if (x.id && x.ws === S.ws) send({ op: 'unsub', id: x.id });
      Object.assign(x, { id: 5e6 + ++htfSeq, ws: S.ws });
      send({ op: 'sub', id: x.id, symbol: S.symbol, spec: tf, rth: S.rth });
    }
  }
}
// A free-data chart's bars of that timeframe, as a chart of it has them (/api/ext/bars, the same source), then polled
// as that chart polls: the last bar again and any newer (one a copy took as closed changed: all worked out again).
async function htfExtLoad(tf, x, poll = false) {
  const stop = x.stop = new AbortController(), key = x.key, mine = () => S.htf[tf] === x && x.key === key && htfKey(tf) === key;
  try {
    const d = await api('GET', `/api/ext/bars?symbol=${encodeURIComponent(S.symbol)}&spec=${encodeURIComponent(tf)}&rth=${S.rth ? 1 : 0}`, null,
      { timeout: EXT_WAIT_MS, signal: stop.signal });
    if (!mine()) return;
    if (d.spec !== tf || !d.bars?.length) throw new Error(`no ${tf} bars from ${d.source || 'its source'}`);
    const bars = d.bars.map(htfBar);
    if (!poll || !x.bars.length) { Object.assign(x, { bars, ends: [], error: '' }); htfRedraw(x, true); }
    else htfBars({ id: x.id, bars: bars.filter((b) => b.t >= x.bars.at(-1).t) }, x);
  } catch (e) {
    if (!mine() || e.name === 'AbortError') return;
    if (!x.bars.length && x.error !== e.message) { x.error = e.message; indsUpdate(true); legend(S.lastBar); }
  }
  if (mine()) x.poll = setTimeout(() => htfExtLoad(tf, x, true), x.bars.length ? extEvery(tf) : EXT_RETRY_MS);
}
const htfById = (id) => Object.values(S.htf).find((x) => x.id === id);
const htfBar = ({ t, o, h, l, c, v, d, nd }) => ({ t, o, h, l, c, v, d, ...(nd ? { nd } : {}) });   // (nd: no trade of it has a known side: Delta blank)
// The copies using x: on its timeframe, or building their forming bar from it.
const htfUsers = (x) => S.inds.filter((ind) => ind && (S.htf[htfOf(ind.c).tf] === x || ind.htf?.fine?.x === x));
// Its copies drawn again: all of them (bars they used changed), else the last chart bar's (a bar of that timeframe opened).
function htfRedraw(x, full) {
  if (full) x.rev += 1;
  clearTimeout(x.frame);
  x.frame = setTimeout(() => {   // the server's batches come every 150 ms; the chart's own update draws them too
    x.frame = 0;
    if (htfUsers(x).length) { indsUpdate(); if (full) indMore('room'); legend(S.lastBar); }
  }, full ? 0 : 150);
}
function htfHistory(m) {
  if (!htfOwnId(m.id)) return false;
  const x = htfById(m.id);
  if (!x) return true;   // an old one's answer: nobody's
  Object.assign(x, { bars: m.bars.map(htfBar), ends: [], more: true, error: '' });
  htfRedraw(x, true);
  htfOlder(x);
  return true;
}
function htfBars(m, ext = null) {
  if (!ext && !htfOwnId(m.id)) return false;
  const x = ext || htfById(m.id);
  if (!x) return true;
  // the bars a copy took as closed (on this timeframe), or as finer bars kept (IndHtf's mi)
  const a = x.bars, used = Math.max(0, ...S.inds.map((ind) => (ind?.htf?.x === x ? ind.htf.eng.k : ind?.htf?.fine?.x === x ? ind.htf.eng.mi : 0)));
  let full = false, grew = false;
  for (const raw of m.bars) {
    const b = htfBar(raw), last = a.at(-1);
    if (!last || b.t > last.t) { a.push(b); grew = true; continue; }
    let i = a.length - 1;
    while (i > 0 && a[i].t > b.t) i--;
    if (a[i].t !== b.t) continue;
    if (ext && JSON.stringify(a[i]) === JSON.stringify(b)) continue;   // (a poll: the same bar again)
    a[i] = b;
    x.ends.length = Math.min(x.ends.length, i);
    if (i < used) full = true;   // one a copy took as closed: worked out again
  }
  if (a.length > 60_000) { a.splice(0, a.length - 50_000); x.ends = []; full = true; }
  if (full || grew || (ext && m.bars.length)) htfRedraw(x, full);
  return true;
}
function htfReload(id) {
  if (!htfOwnId(id)) return false;
  const x = htfById(id);
  if (x) { x.id = 0; htfFeed(); }   // asked again (a gap fill): its history comes anew
  return true;
}
function htfError(m) {
  const x = htfById(m.id);
  if (!x) return htfOwnId(m.id);
  x.error = m.message;
  indsUpdate(true);
  legend(S.lastBar);
  return true;
}
// Older bars of that timeframe, until HTF_WARM of them come before the chart's first bar (finer bars: until they reach
// back to the open of the bar of the copies' timeframe that holds it), or there are none older.
async function htfOlder(x) {
  if (x.busy || !x.more || !x.bars.length || !S.bars.length) return;
  const before = () => { let k = 0; while (k < x.bars.length && x.bars[k].t < S.bars[0].t) k++; return k; };
  const enough = () => (x.fine ? x.bars[0].t <= S.bars[0].t - x.fine : before() >= HTF_WARM);
  if (enough()) return;
  x.busy = true;
  const tf = Object.keys(S.htf).find((k) => S.htf[k] === x), key = x.key;
  let added = false;
  try {
    for (let n = 0; n < 12 && S.htf[tf] === x && x.key === key && x.more && S.bars.length && !enough(); n++) {
      const top = x.bars[0].t, q = new URLSearchParams({ symbol: S.symbol, spec: tf, before: top, count: 2000, rth: S.rth, have: x.bars.length });
      const d = await api('GET', `/api/older?${q}`, undefined, { timeout: 60_000 });
      if (S.htf[tf] !== x || x.key !== key || x.bars[0]?.t !== top) return;   // its history came again meanwhile
      const add = d.bars.filter((b) => b.t < top).map(htfBar);
      if (add.length) { x.bars = [...add, ...x.bars]; x.ends = []; added = true; }
      if (!add.length || !d.more || d.fetching) { x.more = !!d.more && !!add.length; break; }
    }
  } catch (e) { console.warn('higher timeframe: older bars', e); } finally { x.busy = false; }
  if (added && S.htf[tf] === x) htfRedraw(x, true);
}
// When each of its bars closes (ta.js IndHtf's hEnd), worked out once a bar: barCloseMs on that timeframe, on this
// chart's session (16:00 CT, the RTH close, a halt or early close); on a free-data chart its exchange's (extClose).
function htfEnds(x, tf) {
  for (let i = x.ends.length; i < x.bars.length; i++) x.ends[i] = S.ext ? extClose(x.bars[i], tf) : barCloseMs(x.bars[i], tf);
  return x.ends;
}
// When chart bar i is complete: a time bar's close (barCloseMs: its length, cut at the day's close; a free-data chart's
// on its exchange's clock), a tick, volume, range or Renko bar's when the next one opens, or its own session's close when
// that comes first (they start anew with each session: Friday's last one is over at 16:00 CT, not as Sunday opens; bar
// replay's e where its hours end first).
function htfChartEnd(i) {
  const b = S.bars[i], n = S.bars.length;
  if (isTime()) return S.ext ? extClose(b, S.spec) : barCloseMs(b);
  return Math.min(b.e ?? Infinity, barCloseMs(b, '1D'), i < n - 1 ? S.bars[i + 1].t : Infinity);
}
// The higher timeframe's bars a copy may see now, and the finer ones its forming bar is built from (m: none, or its
// timeframe doesn't need them): in bar replay those opened before its clock, and the clock as now.
function htfData(ind) {
  const tf = htfOf(ind.c).tf, was = S.htf[tf], f = ind.c.wait === false ? htfFine(tf) : null;
  // asked for as the chart's bars come (another symbol or session, a new connection, a tab or template with it)
  if (!was || was.key !== htfKey(tf) || (!S.ext && S.ws?.readyState === 1 && was.ws !== S.ws) || (f && S.htf[f]?.key !== htfKey(f))) htfFeed();
  const x = S.htf[tf], y = f ? S.htf[f] : null;
  if (!x) return null;
  const ends = htfEnds(x, tf), r = S.replay, opened = (a) => { let k = a.length; while (k > 0 && a[k - 1].t >= r.at) k--; return k; };
  if (!r) return { x, h: x.bars, hEnd: ends, now: Date.now(), y, m: y?.bars || null };
  const k = opened(x.bars);
  return { x, h: x.bars.slice(0, k), hEnd: ends.slice(0, k), now: r.at, y, m: y ? y.bars.slice(0, opened(y.bars)) : null };
}
function htfFull(ind) {
  const d = htfData(ind), n = S.bars.length, tf = htfOf(ind.c).tf;
  if (!d) { ind.htf = { x: null, eng: null, rev: -1, tf }; return new Array(n).fill(IND_NONE); }
  if (d.x.more && !d.x.busy) htfOlder(d.x);   // the chart's bars reach further back (scrolled, a replay): older ones too
  if (d.y?.more && !d.y.busy) htfOlder(d.y);
  const eng = new IndHtf(() => indRunner(ind.c, false, specSeconds(tf) * 1000), ind.c.wait !== false), vals = new Array(n);
  eng.trades = !isTime();
  if (IND_DEFS[ind.c.type].tfs) Object.assign(eng, { part: S.replay ? 'open' : 'live', own: !!S.ext, hours: extHours(tf) });   // ADR: also on a day the chart's bars start inside of
  for (let i = 0; i < n; i++) vals[i] = eng.at(S.bars[i], htfChartEnd(i), d.h, d.hEnd, i < n - 1, d.now, d.m);
  ind.htf = { x: d.x, eng, rev: d.x.rev, tf, at: S.replay ? S.replay.at : null, fine: d.y ? { x: d.y, rev: d.y.rev } : null };
  return vals;
}
// Worked out again in full: its bars came again or older ones in front (rev), another of that timeframe, a replay jump;
// the finer bars likewise.
function htfStale(ind) {
  if (!ind.htf) return htfOn(ind);
  const x = S.htf[ind.htf.tf], f = ind.c.wait === false ? htfFine(ind.htf.tf) : null, y = f ? S.htf[f] : null, was = ind.htf.fine;
  return !htfOn(ind) || htfOf(ind.c).tf !== ind.htf.tf || ind.htf.x !== x || !x || ind.htf.rev !== x.rev || (S.replay ? S.replay.at < (ind.htf.at ?? Infinity) : ind.htf.at != null)
    || (was?.x || null) !== y || (!!y && was.rev !== y.rev);
}
// Chart bar i's values, the bars from the last update on (indLive).
function htfStep(ind) {
  const d = htfData(ind), n = S.bars.length;
  if (S.replay) ind.htf.at = S.replay.at;
  return (i) => ind.htf.eng.at(S.bars[i], htfChartEnd(i), d.h, d.hEnd, i < n - 1, d.now, d.m);
}
// The chart drawn again when the next bar of a timeframe a copy is on closes inside the forming chart bar (no trade
// may come: a session's close, a quiet market), so it shows that bar then.
function htfWake() {
  if (S.replay || !S.bars.length) return;
  const n = S.bars.length, end = htfChartEnd(n - 1), now = Date.now();
  let at = Infinity;
  for (const ind of S.inds) {
    const x = ind?.htf?.x, k = ind?.htf?.eng?.k;
    if (!x || k == null || k >= x.bars.length) continue;
    const e = htfEnds(x, ind.htf.tf)[k];
    if (e > now && e <= end && e < at) at = e;
  }
  if (at === htfTimerAt && htfTimer) return;
  clearTimeout(htfTimer);
  htfTimer = 0;
  htfTimerAt = at;
  if (at < Infinity) htfTimer = setTimeout(() => { htfTimer = 0; htfTimerAt = 0; indsUpdate(); legend(S.lastBar); }, Math.min(at - now + 250, 6 * 3600e3));
}
// What a copy's legend row or pane header says in place of its values: why it draws nothing (a timeframe below the
// chart's, one a free-data chart's source doesn't build), or that timeframe's bars didn't come.
function htfWhy(c) {
  const o = htfOf(c);
  if (o.why) return o.why;
  const x = o.tf && S.htf[o.tf];
  return x?.error ? `${o.tf} bars: ${x.error}` : '';
}
// Each chart bar's place among the higher timeframe's bars (the regression channel's points): k at the chart bar that
// ends with bar k, in between by the time through it; null before them.
function htfPositions(ind) {
  const d = htfData(ind), n = S.bars.length, out = new Array(n).fill(null);
  if (!d || !d.h.length) return out;
  let k = 0;
  for (let j = 0; j < n; j++) {
    const end = j < n - 1 ? htfChartEnd(j) : Math.min(htfChartEnd(j), d.now);
    while (k < d.h.length && d.hEnd[k] < end) k++;
    if (k >= d.h.length) { out[j] = d.h.length - 1 + 1e-6; continue; }
    const from = k ? d.hEnd[k - 1] : d.h[k].t, span = d.hEnd[k] - from;
    out[j] = k - 1 + (span > 0 ? Math.min(1, Math.max(0, (end - from) / span)) : 1);
  }
  return out;
}
// ---- CFTC Commitments of Traders: weekly net positions by group, each week from when it was published -------------
S.cot = null;   // { symbol, rows: [{ t, comm, large, small, oi }], error }
function cotRunner(span = isTime() ? specSeconds(S.spec) * 1000 : 0) {   // span: its bars' length (a higher timeframe's)
  const rows = S.cot?.symbol === S.symbol ? S.cot.rows || [] : [];
  let i = -1;
  return { step: (b) => {   // the last week published by the end of this bar
    while (i + 1 < rows.length && rows[i + 1].t < b.t + span) i += 1;
    const r = rows[i];
    return r ? [r.comm, r.large, r.small] : [null, null, null];
  } };
}
async function cotRequest() {
  const sym = S.symbol;
  if (!S.indCfg.some((c) => c.type === 'cot') || S.cot?.symbol === sym) return;
  S.cot = { symbol: sym, rows: [] };
  try {
    const d = await api('GET', `/api/cot?symbol=${encodeURIComponent(sym)}`);
    if (sym === S.symbol) S.cot = { symbol: sym, rows: d.rows, market: d.market };
  } catch (e) { if (sym === S.symbol) S.cot = { symbol: sym, rows: [], error: e.message }; }
  if (sym === S.symbol) indsUpdate(true);
}
// ---- indicator panes, as TradingView's: a copy draws on the price pane (on a scale of its own or the price's) or in an
// indicator pane, alone or with others (each with its own scale and levels); a pane moves up or down (above the price
// pane too), can fill the chart (Maximize pane; the price pane too), collapse to its header and keeps the height its
// separator is dragged to. Kept with each copy's record (ta.js indPaneClean), so its tab, layout and workspace keep
// them; a copy with none draws where it always did. The price pane is the library's pane S.pp (pp()), 0 unless panes
// are above it. ----
// Its pane when nothing says otherwise: an oscillator's own (its key is the copy's id), an average's the price pane.
const indHome = (c) => (IND_DEFS[c.type].pane === true ? c.id : 'price');
const indGroup = (c) => c.pane?.g ?? indHome(c);
// On the price pane: on a scale of its own (an oscillator's default) or the price's (an average's; Volume MA's, the volume's).
const indOwnScale = (c) => (c.pane?.scale ?? (IND_DEFS[c.type].pane === true ? 'own' : 'price')) === 'own';
// Where the copies draw: the price pane's (price), then the indicator panes from the top (panes: each one's key, its
// copies in the list's order, its height against the price pane's h, max when it fills the chart, fold when collapsed
// to its header), how many of them are above the price pane (above: the first ones, up on their records), whether the
// price pane fills the chart (pmax) and each copy's scale on the price pane (scale: id -> 'own' or 'price'). A pane's
// place, height, max, up and fold are its first copy's; a pane with no place (one added since) goes below the others,
// in the list's order. One pane at most fills the chart, the price pane first.
function indPanes(cfg = S.indCfg) {
  const price = [], groups = new Map();
  cfg.forEach((c, i) => {
    const g = indGroup(c);
    if (g === 'price') { price.push(c); return; }
    if (!groups.has(g)) groups.set(g, { key: g, list: [], at: i, n: c.pane?.n, h: c.pane?.h, max: !!c.pane?.max, up: !!c.pane?.up, fold: !!c.pane?.fold });
    groups.get(g).list.push(c);
  });
  const panes = [...groups.values()].sort((a, b) => b.up - a.up || (a.n ?? Infinity) - (b.n ?? Infinity) || a.at - b.at);
  const pmax = !!panes.length && cfg.some((c) => c.pane?.pmax);
  let maxed = pmax;
  for (const p of panes) { if (maxed) p.max = false; maxed ||= p.max; if (p.max) p.fold = false; }
  return { price, panes, scale: new Map(cfg.map((c) => [c.id, indOwnScale(c) ? 'own' : 'price'])), above: panes.filter((p) => p.up).length, pmax };
}
// The library's place of indicator pane k (0 from the top): those above the price pane first, then the price pane (at
// lay.above), then the rest.
const indLib = (lay, k) => (k < lay.above ? k : k + 1);
// Each copy's place for makeInd: its pane as made (0: the price pane; pane k is made k + 1, the price pane moved below
// those above it after: indsMake), lib (its pane's place in the library then), its price scale ('': the pane's own,
// 'vol': the volume's, 'i-<id>': one of its own with no axis), k (its row in its pane's header) and, on a pane's first,
// the pane's height; fold on a collapsed pane's copies. In a pane of several, the one the pane was made for (its key is
// that copy's id; else the first) has the pane's scale, axis and first header row, and each other one a scale of its
// own: RSI (0 to 100) beside MACD reads as each does alone, and two on the same fixed range (RSI and Stochastics, 0 to
// 100) line up. tags false: its last values stay off the axis, which reads another scale (an ATR of 5.00 among ES
// prices, MACD on RSI's 0 to 100); its header or legend row has them. One on the same fixed range as the axis' keeps
// them: they are at its values there.
function indPlaces(lay) {
  const at = new Map(), same = (a, b) => !!IND_DEFS[a.type].range && JSON.stringify(IND_DEFS[a.type].range) === JSON.stringify(IND_DEFS[b.type].range);
  for (const c of lay.price) {
    const own = lay.scale.get(c.id) === 'own';
    at.set(c, { pane: 0, lib: lay.above, k: 0, scale: own ? `i-${c.id}` : IND_DEFS[c.type].pane === 'vol' ? 'vol' : '', ...(own ? { tags: false } : {}) });
  }
  lay.panes.forEach((p, n) => {
    const head = p.list.find((c) => c.id === p.key) || p.list[0];
    [head, ...p.list.filter((c) => c !== head)].forEach((c, k) => at.set(c, { pane: n + 1, lib: indLib(lay, n), k, scale: k ? `i-${c.id}` : '',
      ...(p.fold ? { fold: true } : {}), ...(k ? (same(c, head) ? {} : { tags: false }) : { h: p.max ? 1 : p.h ?? IND_PANE_H }) }));
  });
  return at;
}
// Makes every copy's series where it draws: the price pane's first, then each pane from the top, its first copy first
// (the library makes a pane as the first series asks for it), then moves the price pane below the panes above it
// (S.pp: its place). Copy -> what makeInd made.
function indsMake(lay) {
  const at = indPlaces(lay), made = new Map();
  for (const c of [...at.keys()].sort((a, b) => at.get(a).pane - at.get(b).pane || at.get(a).k - at.get(b).k)) made.set(c, makeInd(c, at.get(c)));
  S.pp = lay.above && chart.panes().length > lay.above ? lay.above : 0;
  for (let i = 0; i < S.pp; i++) chart.swapPanes(i, i + 1);   // (the model's: its pane widgets may not be made yet, as at the start)
  return made;
}
// The panes' heights: the price pane 1, each indicator pane its own (as makeInd set them), a collapsed one its header's
// (IND_FOLD_PX a row, worked out against the others' as the chart's height is now: again when it changes). One
// maximized has the chart, the others a sliver each, and the separators can't be dragged until it is restored; when
// it is an indicator pane, what sits on the price pane (the legend, the AMT dashboard) hides with it, as TradingView's.
const IND_FOLD_PX = (rows) => 7 + 19 * rows;
function indPaneSizes(lay = indPanes()) {
  const panes = chart.panes(), max = lay.panes.findIndex((p) => p.max), big = max >= 0 || lay.pmax;
  const fs = new Array(panes.length).fill(1);
  lay.panes.forEach((p, k) => { if (indLib(lay, k) < fs.length) fs[indLib(lay, k)] = big ? (k === max ? 1 : 0.003) : p.h ?? IND_PANE_H; });
  if (big && max >= 0 && (S.pp || 0) < fs.length) fs[S.pp || 0] = 0.003;
  const folds = big ? [] : lay.panes.map((p, k) => [p, indLib(lay, k)]).filter(([p, i]) => p.fold && i < fs.length);
  const unknown = folds.length && panes.some((_, i) => !paneSz(i).height);   // (not drawn yet: again in a moment)
  clearTimeout(indPaneSizes.later);
  if (unknown && (indPaneSizes.tries = (indPaneSizes.tries || 0) + 1) <= 30) indPaneSizes.later = setTimeout(() => indPaneSizes(), 100);
  if (!unknown) indPaneSizes.tries = 0;
  if (folds.length && !unknown) {   // f / (F + sum of the folded f) of the height there is: each one's header rows
    const total = panes.reduce((a, _, i) => a + paneSz(i).height, 0), want = folds.map(([p]) => IND_FOLD_PX(p.list.length));
    const F = fs.reduce((a, f, i) => a + (folds.some(([, j]) => j === i) ? 0 : f), 0), room = Math.max(1, total - want.reduce((a, b) => a + b, 0));
    folds.forEach(([, i], j) => { fs[i] = (want[j] * F) / room; });
  }
  panes.forEach((p, i) => { if (Math.abs(p.getStretchFactor() - fs[i]) > 1e-9) p.setStretchFactor(fs[i]); });
  if (chart.options().layout.panes.enableResize !== !big) chart.applyOptions({ layout: { panes: { enableResize: !big } } });
  $('#chart-wrap').classList.toggle('pane-max', max >= 0);
  S.paneMax = max >= 0;
  S.paneFold = folds.map(([, i]) => i);
  ppRestore().hidden = !lay.pmax;
  layoutControls();
}
// The price pane maximized: its way back, beside the legend's first line (as an indicator pane's is on its header).
function ppRestore() {
  let b = $('#pp-restore');
  if (!b) {
    b = Object.assign(document.createElement('button'), { type: 'button', id: 'pp-restore', className: 'lg-restore', textContent: 'Restore pane', hidden: true,
      title: 'The indicator panes back to their heights' });
    b.onclick = (e) => { e.stopPropagation(); pricePaneMax(false); };
    $('#legend-line').append(b);
  }
  return b;
}
// Removes every indicator's series (their panes go with them, the price pane back to the top) and builds them again
// from S.indCfg, each where it draws.
function indsBuild() {
  cotRequest();
  S.indFmt = indFmt();
  S.pp = 0;   // (the panes above it go with their series)
  for (const ind of S.inds) {
    if (ind.probe) ind.plots[0]?.s.getPane().detachPrimitive(ind.probe);
    for (const p of ind.plots) chart.removeSeries(p.s);
  }
  const lay = indPanes(), made = indsMake(lay);
  S.inds = S.indCfg.map((c) => made.get(c));
  indPaneSizes(lay);
  indsUpdate(true);
  priceOnlyLayout();   // new series: "Scale on price only" holds for them too
  if (S.layersReady) layerSeries();   // and back in their layers
}
// A change to where copies draw: edit changes the panes indPanes gives (their order and copies, lay.price, lay.scale,
// lay.above, lay.pmax; false: nothing to do), then every copy keeps its place (only what is not its default) and the
// chart draws them.
function indPaneEdit(edit) {
  const lay = indPanes();
  if (edit(lay) === false) return;
  indPaneKeep(lay);
  indsChanged();
}
// Each copy's place as lay has it, on its record: on the price pane, that and its scale where they are not its own; in
// an indicator pane, the pane's key (not for its own), place, height, max, up (above the price pane) and fold (on every
// copy in it: removing one leaves them with the others); pmax (the price pane maximized) on every copy.
function indPaneKeep(lay) {
  const put = (c, o) => {
    const i = S.indCfg.indexOf(c);
    if (i < 0) return;
    const { pane: _, ...rest } = c;
    S.indCfg[i] = indClean({ ...rest, pane: { ...o, ...(lay.pmax && lay.panes.length ? { pmax: true } : {}) } });
  };
  for (const c of lay.price) {
    const scale = lay.scale.get(c.id), kind = IND_DEFS[c.type].pane === true ? 'own' : 'price';
    put(c, { ...(indHome(c) !== 'price' ? { g: 'price' } : {}), ...(scale !== kind ? { scale } : {}) });
  }
  lay.panes.forEach((p, n) => {
    for (const c of p.list) {
      put(c, { ...(p.key !== indHome(c) ? { g: p.key } : {}), n, ...(p.h != null ? { h: p.h } : {}), ...(p.max ? { max: true } : {}),
        ...(n < lay.above ? { up: true } : {}), ...(p.fold ? { fold: true } : {}) });
    }
  });
  S.inds.forEach((x, i) => { if (x && S.indCfg[i]?.id === x.c.id) x.c = S.indCfg[i]; });   // (what is drawn: the same copies)
}
const indPaneOf = (lay, c) => lay.panes.findIndex((p) => p.list.includes(c));   // -1: the price pane
// Its pane one place up or down (dir -1 or 1): TradingView's Move pane up and Move pane down. Past the price pane (the
// first one below it up, the last one above it down) it changes sides; else it changes places with the next one.
function indPaneMove(id, dir) {
  indPaneEdit((lay) => {
    const k = indPaneOf(lay, indById(id));
    if (k < 0) return pricePaneStep(lay, dir);
    if (dir < 0 && k === lay.above) lay.above += 1;
    else if (dir > 0 && k === lay.above - 1) lay.above -= 1;
    else {
      const j = k + dir;
      if (j < 0 || j >= lay.panes.length) return false;
      [lay.panes[k], lay.panes[j]] = [lay.panes[j], lay.panes[k]];
    }
    lay.panes.forEach((p) => { p.max = false; });
    lay.pmax = false;
    return true;
  });
}
// The price pane one place up or down: the indicator pane above it goes below it, or the one below it above.
function pricePaneStep(lay, dir) {
  const to = lay.above + dir;
  if (to < 0 || to > lay.panes.length) return false;
  lay.above = to;
  lay.panes.forEach((p) => { p.max = false; });
  lay.pmax = false;
  return true;
}
const pricePaneMove = (dir) => indPaneEdit((lay) => pricePaneStep(lay, dir));
// Its pane fills the chart (on) or goes back to its height: TradingView's Maximize pane and Restore pane. (id: the
// price pane's for a copy on it, or a Tatanka study's: pricePaneMax.)
function indPaneMax(id, on) {
  indPaneEdit((lay) => {
    const k = indPaneOf(lay, indById(id));
    if (k < 0) return paneMaxSet(lay, -1, on);
    return paneMaxSet(lay, k, on);
  });
}
function paneMaxSet(lay, k, on) {   // k: the indicator pane, -1 the price pane
  if (!lay.panes.length) return false;
  lay.panes.forEach((p, i) => { p.max = on && i === k; if (p.max) p.fold = false; });
  lay.pmax = on && k < 0;
  return true;
}
const pricePaneMax = (on) => indPaneEdit((lay) => paneMaxSet(lay, -1, on));
// Its pane collapsed to its header (on: its copies' rows, their values still updating) or back to its height.
function indPaneFold(id, on) {
  indPaneEdit((lay) => {
    const k = indPaneOf(lay, indById(id));
    if (k < 0 || lay.panes[k].fold === on) return false;
    lay.panes[k].fold = on;
    if (on) { lay.panes.forEach((p) => { p.max = false; }); lay.pmax = false; }
    return true;
  });
}
// It moves: into another indicator pane (to: its key), onto the price pane ('price', on its own scale or the price's:
// scale 'own' or 'price'), or into a new pane right below the one it is in ('new'; from the price pane, the first below
// it) or right above it ('newUp'; from the price pane, the last above it). Any of these restores a maximized pane.
function indMoveTo(id, to, scale = 'own') {
  indPaneEdit((lay) => {
    const c = indById(id);
    if (!c) return false;
    const k = indPaneOf(lay, c);
    let at = k < 0 ? lay.above : k + (to === 'newUp' ? 0 : 1), up = k < 0 ? to === 'newUp' : k < lay.above;   // where a new pane goes
    if (k < 0) lay.price.splice(lay.price.indexOf(c), 1);
    else {
      const p = lay.panes[k];
      p.list.splice(p.list.indexOf(c), 1);
      if (!p.list.length) {   // the last one out: the pane goes
        lay.panes.splice(k, 1);
        if (k < lay.above) lay.above -= 1;
        at = k;
      }
    }
    lay.panes.forEach((p) => { p.max = false; });
    lay.pmax = false;
    if (to === 'price') { lay.price.push(c); lay.scale.set(c.id, scale); return true; }
    if (to === 'new' || to === 'newUp') {   // its own id is the key unless another pane has it (it was moved out of the one made for it)
      const key = lay.panes.some((p) => p.key === c.id) ? indNewId(new Set([...S.indCfg.map((x) => x.id), ...lay.panes.map((p) => p.key)])) : c.id;
      lay.panes.splice(at, 0, { key, list: [c], h: undefined, max: false, fold: false });
      if (up) lay.above += 1;
      return true;
    }
    const p = lay.panes.find((x) => x.key === to);
    if (!p) return false;
    p.list.push(c);
    return true;
  });
}
// On the price pane: its own scale or the price's.
function indScaleSet(id, scale) {
  indPaneEdit((lay) => {
    const c = indById(id);
    if (!c || indPaneOf(lay, c) >= 0 || lay.scale.get(id) === scale) return false;
    lay.scale.set(id, scale);
    return true;
  });
}
// A separator dragged (the library tells nothing): after a press on the page ends, each indicator pane's height
// against the price pane's, kept with its copies when it changed (the chart shows it already: nothing is drawn again).
// A collapsed pane keeps its height: dragged, it goes back to its header's.
function indPaneHeights() {
  if (S.paneMax || !S.inds.length) return;
  const lay = indPanes(), panes = chart.panes();
  if (!lay.panes.length || lay.pmax || panes.length !== lay.panes.length + 1) return;
  const base = panes[lay.above].getStretchFactor();
  if (!(base > 0)) return;
  const hs = lay.panes.map((p, n) => (p.fold ? p.h : Math.round(Math.min(50, Math.max(0.02, panes[indLib(lay, n)].getStretchFactor() / base)) * 1000) / 1000));
  const moved = (h, n) => !lay.panes[n].fold && Math.abs(h - (lay.panes[n].h ?? IND_PANE_H)) >= 0.002;
  if (!hs.some(moved)) {
    if (lay.panes.some((p) => p.fold)) indPaneSizes(lay);   // a collapsed one's separator: back to its header
    return;
  }
  hs.forEach((h, n) => { if (!lay.panes[n].fold) lay.panes[n].h = h; });
  indPaneKeep(lay);
  indsSave();
  if (lay.panes.some((p) => p.fold)) indPaneSizes(lay);
}
window.addEventListener('pointerup', () => setTimeout(indPaneHeights, 0), true);
window.addEventListener('touchend', () => setTimeout(indPaneHeights, 0), true);
// The chart's indicators kept where the open tab keeps them (indsChanged: and drawn again).
function indsSave() {
  if (!studyStore('inds', S.indCfg.map((c) => ({ ...c })))) local.set('inds', JSON.stringify(S.indCfg));
  cellPost('state');
}
function indsChanged() {
  indsSave();
  htfFeed();   // the higher timeframes' bars the copies need now
  indsBuild();
  renderIndMenu();
  applyStudyVisibility();
  legend(S.lastBar);
  indDlg.refresh();
}
function renderIndMenu() { stRender(); }   // each indicator's instances are in its Studies row
const indById = (id) => S.indCfg.find((c) => c.id === id);
// The quick settings of every copy of one indicator in its Studies row: its periods, its color (the copy's own: every
// line drawn in it), or where one color can't stand for it (SuperTrend, Ichimoku, ADX, pivots, COT) a box for each of
// its colors; ⚙ opens all of its settings (the Indicators dialog). Right-click its name (a long press on a phone) to
// remove it.
function indEditors(type) {
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  return S.indCfg.filter((c) => c.type === type).map((c) => {
    const def = IND_DEFS[c.type], row = el('div', { className: `row ind${def.quick ? ' wide' : ''}` });
    row.append(el('span', { className: 'ind-nm', textContent: indTitle(c), title: 'Right-click (a long press on a phone) to remove' }));
    onMenuPress(row, '.ind-nm', (_, x, y) => showMenu(x, y, [{ label: `Remove ${indTitle(c)}`, fn: () => indRemove(c.id) }]));
    for (const [k, label, , lo, hi, o] of def.params) {
      if (o?.choices) {   // Pivots' range: Daily, Weekly, Monthly
        const sel = el('select', { title: label });
        sel.setAttribute('aria-label', `${def.name} ${label}`);
        sel.append(...o.choices.map((x) => new Option(x, x)));
        sel.value = c[k];
        sel.onchange = () => indSet(c.id, { [k]: sel.value });
        row.append(sel);
        continue;
      }
      const step = o?.step || 1, inp = el('input', { type: 'number', ...indArrows(lo, o), max: hi, value: c[k], title: label, style: indBoxCss(c[k], 46) });
      inp.setAttribute('aria-label', `${def.name} ${label}`);
      inp.onchange = () => {
        const v = Number((Math.round(Number(inp.value) / step) * step).toFixed(indDecimals(step)));
        if (inp.value === '' || !(v >= lo && v <= hi)) { inp.value = c[k]; toast(`${label}: ${lo} to ${hi}`); return; }
        indSet(c.id, { [k]: v });
      };
      row.append(inp);
    }
    for (const slot of def.quick || []) {   // the pivots' formula
      const [, choices, label] = def.ma[slot], sel = el('select', { title: label });
      sel.setAttribute('aria-label', `${def.name} ${label}`);
      sel.append(...choices.map(([x, t]) => new Option(t, x)));
      sel.value = indMa(c, slot);
      sel.onchange = () => indSet(c.id, { ma: { ...indById(c.id)?.ma, [slot]: sel.value } });
      row.append(sel);
    }
    if (c.type === 'cvd') {
      const sel = el('select', { title: 'Restart' });
      sel.setAttribute('aria-label', 'Cumulative delta restart');
      sel.append(el('option', { value: 'session', textContent: 'each session' }), el('option', { value: 'none', textContent: 'never' }));
      sel.value = c.reset;
      sel.onchange = () => indSet(c.id, { reset: sel.value });
      row.append(sel);
    }
    for (const [label, js] of indSwatches(c)) {
      const col = el('input', { type: 'color', value: indSwatchColor(c, js), title: label === 'Color' ? 'Color' : `${label} color` });
      col.setAttribute('aria-label', `${def.name} ${label === 'Color' ? 'color' : `${label} color`}`);
      col.onchange = () => { const now = indById(c.id); if (now) indSet(c.id, indSwatchSet(now, js, col.value)); };   // as it is now
      row.append(col);
    }
    const set = el('button', { type: 'button', className: 'ind-set', textContent: '⚙', title: 'All its settings: each line\'s style, levels, fills, presets' });
    set.setAttribute('aria-label', `${indTitle(c)} settings`);
    set.onclick = () => indOpenSettings(c.id);
    row.append(set);
    return row;
  });
}
// The Studies row's color boxes: [label, plot indexes] (null: the copy's own color, every line drawn in it).
function indSwatches(c) {
  const def = IND_DEFS[c.type];
  return def.swatches || [['Color', null]];
}
function indSwatchColor(c, js) {
  if (!js) {   // the copy's color as its first line drawn in it shows it
    const j = IND_DEFS[c.type].plots.findIndex((pl) => pl.color === 'main');
    return j >= 0 ? indStyle(c, j).color : c.color || '#ffffff';
  }
  return indStyle(c, js[0]).color;
}
// What a color box changes: the copy's color, and every line drawn in it again (one given a color of its own in the
// dialog too); or those plots' colors.
function indSwatchSet(c, js, color) {
  const def = IND_DEFS[c.type], plots = def.plots.map((_, j) => ({ ...(c.plots?.[j] || {}) }));
  if (!js) {
    def.plots.forEach((pl, j) => { if (pl.color === 'main') delete plots[j].color; });
    return { color, plots };
  }
  for (const j of js) plots[j].color = color;
  return { plots };
}
// One copy's settings changed (o: what changes): cleaned, kept and drawn again.
function indSet(id, o) {
  const i = S.indCfg.findIndex((c) => c.id === id);
  if (i < 0) return;
  const c = indClean({ ...S.indCfg[i], ...o });
  if (!c) return;
  S.indCfg[i] = c;
  indsChanged();
}
function indRemove(id) {
  const i = S.indCfg.findIndex((c) => c.id === id);
  if (i >= 0) { S.indCfg.splice(i, 1); indsChanged(); }
}
// Another copy of an indicator: a color of its own, kept with it (the first of its colors no copy of it has), and,
// where its kind has them, the first of its usual other settings no copy has (EMA 9 beside EMA 21, a Weekly pivot
// beside the Daily, Bollinger at 3 deviations), within its limits. Starts at TradingView's levels and fills. v: its
// inputs as the dialog has them, for one with settings ready made (ST_READY).
function indAdd(type, v = null) {
  if (S.indCfg.length >= IND_MAX) { toast(`Up to ${IND_MAX} indicators`); return null; }
  const def = IND_DEFS[type], same = S.indCfg.filter((x) => x.type === type), pal = IND_COLORS[type] || ['#4fc3f7'];
  const c = indClean({ type, v: 2 });
  c.color = pal.find((col) => !same.some((x) => x.color === col)) || pal[same.length % pal.length];
  const set = same.length ? def.sets?.find((o) => !same.some((x) => Object.keys(o).every((q) => x[q] === o[q]))) : null;   // MA cross: 34 and 50 beside 9 and 21
  if (set) Object.assign(c, set);
  const [k, picks] = def.more || [];
  if (!v && k && same.some((x) => x[k] === c[k])) {
    const free = picks.find((v) => !same.some((x) => x[k] === v));
    if (free != null) c[k] = free;
  }
  const out = v ? indRecord(c, { ...indStdValues(c), ...v }) : indClean(c);   // within its limits
  out.id = indNewId(new Set(S.indCfg.flatMap((x) => [x.id, x.pane?.g])));   // (nor a pane's key: it would join it)
  S.indCfg.push(out);
  indsChanged();
  return out;
}
// ---- the header of an indicator in an indicator pane (TradingView's status line): its name and values, then on hover,
// focus or a tap its eye, ⚙ settings and ⋯ more (Settings, Hide, Add alert, the pane's moves, Remove). Over the pane, so
// it follows it as panes come, go or are dragged to another height; several in one pane, one row under the other. With
// the focus on one, Shift+↑ and Shift+↓ move its pane. Saved pictures draw it (chartImage). ----
// (made here, so web/index.html stays as it is shared with the other work on main)
$('#overlay').after(Object.assign(document.createElement('div'), { id: 'pane-hds' }));
let paneHdRaf = 0;
function paneHdQueue() {
  if (paneHdRaf || typeof requestAnimationFrame !== 'function') return;
  paneHdRaf = requestAnimationFrame(() => { paneHdRaf = 0; paneHds(); });
}
function paneHds() {
  const box = $('#pane-hds');
  if (!box) return;
  // the price pane's things follow it once the panes are drawn where they now are (layoutControls)
  if ($('#chart-wrap').style.getPropertyValue('--pp-top') !== `${ppTop()}px`) layoutControls();
  const wrap = $('#chart-wrap').getBoundingClientRect(), keep = new Set(), next = new Map();   // pane -> the next row's top
  const list = S.inds.filter((ind) => ind?.at?.pane > 0 && ind.plots[0]).sort((a, b) => a.at.pane - b.at.pane || a.at.k - b.at.k);
  for (const ind of list) {
    const id = ind.c.id, s = ind.plots[0].s;
    keep.add(id);
    let row = box.querySelector(`.pane-hd[data-id="${id}"]`);
    if (!row) { row = paneHdRow(ind); box.append(row); }
    row.classList.toggle('off', !!ind.c.hidden);
    const t = row.querySelector('.lg-t'), parts = indParts(ind), sig = JSON.stringify(parts);
    if (t.dataset.parts !== sig) {
      t.dataset.parts = sig;
      t.replaceChildren(...parts.map(([x, col]) => { const sp = document.createElement('span'); sp.textContent = x; sp.style.color = col; return sp; }));
    }
    const eye = row.querySelector('.lg-eye');
    if (eye.dataset.off !== String(!!ind.c.hidden)) {
      eye.dataset.off = String(!!ind.c.hidden);
      eye.innerHTML = EYE_SVG(!!ind.c.hidden);
      eye.title = ind.c.hidden ? 'Show' : 'Hide (stays on the chart)';
      eye.setAttribute('aria-label', `${ind.c.hidden ? 'Show' : 'Hide'} ${indTitle(ind.c)}`);
    }
    const tip = `${htfNote(ind.c) ? `${htfNote(ind.c)}\n\n` : ''}${PANE_HD_TIP}`;
    if (row.title !== tip) row.title = tip;
    const restore = row.querySelector('.lg-restore'), maxed = !!ind.c.pane?.max && ind.at.k === 0;
    if (restore.hidden === maxed) restore.hidden = !maxed;
    const expand = row.querySelector('.lg-expand'), folded = !!ind.at.fold && ind.at.k === 0;   // a collapsed pane's way back
    if (expand.hidden === folded) expand.hidden = !folded;
    row.classList.toggle('fold', !!ind.at.fold);
    const r = s.getPane().getHTMLElement()?.getBoundingClientRect();
    if (!r) continue;
    // a pane too short for it (another one maximized, or many in one pane) shows none, or only the rows that fit
    const y = next.get(ind.at.pane) ?? Math.round(r.top - wrap.top + 2), fits = r.height >= 24 && (ind.at.k === 0 || y + 16 <= r.bottom - wrap.top);
    if (row.hidden === fits) row.hidden = !fits;
    if (!fits) continue;
    const top = `${y}px`, left = `${Math.round(r.left - wrap.left + labelX(s) - 4)}px`;
    if (row.style.top !== top) row.style.top = top;
    if (row.style.left !== left) row.style.left = left;
    const max = `${Math.max(80, Math.round(r.width - labelX(s) - 8))}px`;
    if (row.style.maxWidth !== max) row.style.maxWidth = max;
    next.set(ind.at.pane, y + row.offsetHeight + 1);
  }
  for (const row of [...box.children]) if (!keep.has(row.dataset.id)) row.remove();
}
const PANE_HD_TIP = 'Right-click (a long press on a phone) for more: move or maximize its pane, Remove';
function paneHdRow(ind) {
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props), id = ind.c.id, name = () => indTitle(indById(id) || ind.c);
  const row = el('div', { className: 'pane-hd lg-row' }), bs = el('span', { className: 'lg-bs' });
  row.dataset.id = id;
  row.title = PANE_HD_TIP;
  const eye = el('button', { type: 'button', className: 'lg-b lg-eye' });
  const set = el('button', { type: 'button', className: 'lg-b', textContent: '⚙', title: 'Settings' });
  const more = el('button', { type: 'button', className: 'lg-b', textContent: '⋯', title: 'More: move or maximize its pane, Remove' });
  const restore = el('button', { type: 'button', className: 'lg-restore', textContent: 'Restore pane', title: 'Back to its height, with the other panes', hidden: true });
  const expand = el('button', { type: 'button', className: 'lg-restore lg-expand', textContent: 'Expand pane', title: 'Back to its height: its lines drawn again', hidden: true });
  set.setAttribute('aria-label', `${name()} settings`);
  more.setAttribute('aria-label', `More for ${name()}`);
  more.setAttribute('aria-haspopup', 'menu');
  eye.onclick = (e) => { e.stopPropagation(); hideStudy(`ind:${id}`, !indById(id)?.hidden); };
  set.onclick = (e) => { e.stopPropagation(); indOpenSettings(id); };
  more.onclick = (e) => { e.stopPropagation(); indMenuAt(more, id, e); };
  restore.onclick = (e) => { e.stopPropagation(); indPaneMax(id, false); };
  expand.onclick = (e) => { e.stopPropagation(); indPaneFold(id, false); };
  row.onclick = () => { if (!matchMedia('(hover: hover)').matches) row.classList.toggle('sel'); };
  row.ondblclick = () => { if (matchMedia('(hover: hover)').matches) indOpenSettings(id); };
  row.onkeydown = (e) => {   // Shift+↑ / Shift+↓: its pane up or down (the focus stays on the button)
    if (!e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
    e.preventDefault();
    e.stopPropagation();
    indPaneMove(id, e.key === 'ArrowUp' ? -1 : 1);
  };
  bs.append(eye, set, more);
  row.append(el('span', { className: 'lg-t' }), bs, restore, expand);
  return row;
}
// A copy's ⋯ menu under its button; opened with Enter or Space (detail 0), the focus goes to its first item.
const indMenuAt = (btn, id, e) => menuAt(btn, indMenu(id), e);
function menuAt(btn, items, e) {
  const r = btn.getBoundingClientRect();
  showMenu(r.left, r.bottom + 2, items, btn);
  if (e?.detail === 0 && !$('#ctx').hidden) ctxFocus();
}
// A copy's settings: the Indicators dialog, on it.
function indOpenSettings(id) {
  if (indById(id)) openInd(`ind:${id}`);
}
// The menu of a copy on the chart (its legend row, its pane's header): Settings, Hide or Show, Add alert, where it draws
// (indPaneItems), Remove.
function indMenu(id) {
  const c = indById(id);
  if (!c) return [];
  return [
    { label: 'Settings…', fn: () => indOpenSettings(id) },
    { label: c.hidden ? 'Show' : 'Hide', fn: () => hideStudy(`ind:${id}`, !c.hidden) },
    ...(indAlerts(c.type) && S.instruments[S.symbol] ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: `i:${c.type}`, ind: c }) }] : []),
    ...(c.type === 'cvd' && flowOn() && S.instruments[S.symbol] ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: 'f:cvd', ind: c }) }] : []),
    'sep',
    ...indPaneItems(c),
    'sep',
    { label: 'Remove from the chart', fn: () => indRemove(id) },
  ];
}
// Where a copy can go, as TradingView's Move to and Pin to scale: in an indicator pane, its pane up or down (past the
// price pane too), filling the chart or collapsed to its header, then into the pane next to it above or below (each
// named by what is in it; not across the price pane) or another one, a new pane above or below (one sharing its pane),
// or onto the price pane on its own scale or the price's. On the price pane: the price pane's place and size
// (pricePaneItems), its scale, a new pane above or below the price pane, or into an indicator pane.
function indPaneItems(c) {
  const lay = indPanes(), k = indPaneOf(lay, c), id = c.id, out = [], keys = matchMedia('(hover: hover)').matches;   // (a phone: no keys to show)
  const named = (p) => { const [a, ...more] = p.list.map(indTitle); return more.length ? `${a} and ${more.length} more` : a; };
  const vol = c.type === 'volma', price = vol ? 'volume scale' : 'price scale', n = lay.panes.length;
  const near = (j) => k >= 0 && Math.abs(j - k) === 1 && j >= 0 && j < n && !(Math.min(j, k) === lay.above - 1 && Math.max(j, k) === lay.above);
  if (k >= 0) {
    const p = lay.panes[k];
    out.push({ label: 'Move pane up', key: keys ? 'Shift+↑' : '', disabled: k === 0 && lay.above > 0, fn: () => indPaneMove(id, -1) },
      { label: 'Move pane down', key: keys ? 'Shift+↓' : '', disabled: k === n - 1 && k >= lay.above, fn: () => indPaneMove(id, 1) },
      { label: p.max ? 'Restore pane' : 'Maximize pane', fn: () => indPaneMax(id, !p.max) },
      { label: p.fold ? 'Expand pane' : 'Collapse pane', fn: () => indPaneFold(id, !p.fold) }, 'sep');
    if (near(k - 1)) out.push({ label: `Move to pane above (${named(lay.panes[k - 1])})`, fn: () => indMoveTo(id, lay.panes[k - 1].key) });
    if (near(k + 1)) out.push({ label: `Move to pane below (${named(lay.panes[k + 1])})`, fn: () => indMoveTo(id, lay.panes[k + 1].key) });
  } else if (n) out.push(...pricePaneItems(lay), 'sep');
  lay.panes.forEach((p, j) => { if (j !== k && !near(j)) out.push({ label: `Merge into pane with ${named(p)}`, fn: () => indMoveTo(id, p.key) }); });
  if (k < 0 || lay.panes[k].list.length > 1) {
    out.push({ label: 'Move to new pane above', fn: () => indMoveTo(id, 'newUp') }, { label: 'Move to new pane below', fn: () => indMoveTo(id, 'new') });
  }
  if (k >= 0) {
    out.push({ label: 'Move to price pane, own scale', fn: () => indMoveTo(id, 'price', 'own') },
      { label: `Move to price pane, ${price}`, fn: () => indMoveTo(id, 'price', 'price') });
  } else {
    const own = lay.scale.get(id) === 'own';
    out.push({ label: 'On its own scale', check: own, fn: () => indScaleSet(id, 'own') }, { label: `On the ${price}`, check: !own, fn: () => indScaleSet(id, 'price') });
  }
  return out;
}
// The price pane's own, for what draws on it (a copy on it, a Tatanka study's legend row): up or down past the
// indicator panes (Shift+↑ and Shift+↓ on its legend rows), filling the chart or back. None with no indicator pane.
function pricePaneItems(lay = indPanes()) {
  if (!lay.panes.length) return [];
  const keys = matchMedia('(hover: hover)').matches;
  return [{ label: 'Move pane up', key: keys ? 'Shift+↑' : '', disabled: lay.above === 0, fn: () => pricePaneMove(-1) },
    { label: 'Move pane down', key: keys ? 'Shift+↓' : '', disabled: lay.above === lay.panes.length, fn: () => pricePaneMove(1) },
    { label: lay.pmax ? 'Restore pane' : 'Maximize pane', fn: () => pricePaneMax(!lay.pmax) }];
}

// ---- the standard indicators in the Indicators dialog (indicators.js): one entry per copy on the chart ('ind:<id>'),
// its settings as TradingView's Inputs and Style tabs have them: its inputs, each plot's style, its levels and fills,
// the price scale's labels and precision. The dialog edits them as flat values (indStdValues); what is kept is the copy's
// record with only what differs from its defaults (indRecord). Its Inputs are its periods, then (TradingView's) its
// source, moving average types and their numbers (indInputs): src, ma_<slot> and the xp keys as values, the record's src,
// ma and xp keys (ta.js indClean).
const IND_PREC = ['Default', '0', '1', '2', '3', '4', '5', '6', '7', '8'];
const IND_SRC_NOTE = 'The price each bar gives it: close, open, high, low, or hl2 (high + low) / 2, hlc3 (high + low + close) / 3, '
  + 'ohlc4 (all four) / 4, hlcc4 (high + low + 2 x close) / 4.';
const IND_BB_NOTE = 'With SMA + Bollinger Bands: how many standard deviations the bands are from the line.';
// What the Inputs rows say, by indicator and row (src for every source), in plain words.
const IND_INPUT_NOTES = {
  src: IND_SRC_NOTE,
  'kelt.src': `${IND_SRC_NOTE} NinjaTrader's Keltner reads hlc3 (the typical price), TradingView's the close.`,
  'cci.src': `${IND_SRC_NOTE} NinjaTrader's and TradingView's CCI read hlc3 (the typical price).`,
  'boll.ma_basis': "The middle line's average (SMA is NinjaTrader's and TradingView's). The bands stay the standard deviation about the SMA, as TradingView's.",
  'kelt.mult': "How many band widths (Bands style) the bands are from the middle: NinjaTrader's Offset multiplier, TradingView's Multiplier.",
  'kelt.ma_basis': "The middle line's average of the source: SMA is NinjaTrader's, EMA TradingView's (its Use exponential MA).",
  'kelt.ma_bands': "How far the bands are from the middle, times Offset. Average range (NinjaTrader's): the SMA of high minus low over Period. "
    + "TradingView's: Average True Range over ATR length (its default), True Range (each bar's own), Range (the RMA of high minus low over Period).",
  'kelt.atrLen': 'The Average True Range\'s length, with Bands style Average True Range.',
  'rsi.ma_smooth': "The line over the RSI (Avg). EMA is NinjaTrader's (it starts from 50); TradingView's RSI-based MA is an SMA of 14. "
    + 'SMA + Bollinger Bands adds bands either side of it. None: no line.',
  'rsi.smooth': "The smoothing line's length (NinjaTrader's Smooth).",
  'rsi.bbDev': IND_BB_NOTE,
  'cci.ma_smooth': "A line over the CCI (Avg), as TradingView's: None (no line, as NinjaTrader's) or an average of it. "
    + 'SMA + Bollinger Bands adds bands either side of it.',
  'cci.maLen': "The smoothing line's length.",
  'cci.bbDev': IND_BB_NOTE,
  'macd.ma_osc': "The fast and slow averages of the source: EMA (NinjaTrader's and TradingView's) or SMA.",
  'macd.ma_signal': 'The signal line, an average of the MACD line: EMA or SMA.',
  'adr.len': 'How many days (weeks, months) the average is of, not counting the one now: with fewer loaded, the legend says how many.',
  'adr.ma_from': "Open: the average range above and below the day's open. Previous close: from the last close. Low and high so far: the day's low plus the average and its high less it, where the day would end up if it runs its average range from here.",
  'adr.mult': 'The outer lines: this many average ranges away. 1: the whole average range.',
  'adr.inner': 'The inner lines: this share of the average range. 0.5: half of it.',
  'swing.len': 'Bars needed on each side: a high above this many bars before it and not below as many after it. 2: Williams fractals. A mark shows up only when the last of them has closed, on the bar it is about, and then never moves.',
  'zigzag.size': 'How far price has to come back from a high or low before it is a turn, in average true ranges, percent or points. A turn is marked only once a closed bar has come back that far, and stays for the bars loaded (loading older ones can change the first few at the left edge).',
  'zigzag.ma_by': "Average true ranges fits every symbol and timeframe (the ATR as it was at the turn). This one looks at the reversal size only, on highs and lows: TradingView's also needs its Pivot legs and NinjaTrader's can use closes, so at the same percent or points some of their turns differ.",
  'squeeze.dev': 'Bollinger Bands: standard deviations from the average.',
  'squeeze.mult': 'Keltner Channels: average ranges from the average. The squeeze is on while the Bollinger Bands are inside them.',
  'pivots.ma_kind': "Floor: NinjaTrader's Pivots. Fibonacci: 0.382, 0.618 and 1 of the range from the pivot. Woodie: weighted by the new period's open. DeMark: one resistance and one support.",
  'bbw.look': 'Bars the highest and lowest lines look back over (125 daily bars are about six months).',
  'atr.ma_smooth': "The average of the true range: RMA (Wilder's, NinjaTrader's and TradingView's) or TradingView's SMA, EMA or WMA.",
};
// Names the dialog gives a period where the indicator's own would read badly beside the new rows (RSI's Smooth beside
// its Smoothing type).
const IND_INPUT_LABELS = { 'rsi.smooth': 'Smoothing length' };
// The Inputs rows: the periods (params), the source, each moving average slot's type and the xp numbers, in the order
// the indicator gives (order: TradingView's) or that one. by: what each is (param, src, ma with its slot, xp).
function indInputs(c) {
  const def = IND_DEFS[c.type], out = [], num = (k, label, d, lo, hi, o, by) => ({ name: k, label, type: o?.step ? 'float' : 'int', min: lo, max: hi, default: d, by });
  for (const [k, label, d, lo, hi, o] of def.params) out.push(o?.choices ? { name: k, label, choices: o.choices, default: d, by: 'param' } : num(k, label, d, lo, hi, o, 'param'));
  if (def.src) out.push({ name: 'src', label: 'Source', choices: Object.keys(IND_SRC), default: def.src, by: 'src' });
  for (const [slot, [d, choices, label]] of Object.entries(def.ma || {})) {
    out.push({ name: `ma_${slot}`, label, choices: choices.map(([, l]) => l), default: choices.find(([x]) => x === d)[1], by: 'ma', slot });
  }
  for (const [k, label, d, lo, hi, o] of def.xp || []) out.push(num(k, label, d, lo, hi, o, 'xp'));
  if (def.order) out.sort((a, b) => def.order.indexOf(a.name) - def.order.indexOf(b.name));
  return out.map((x) => ({ ...x, label: IND_INPUT_LABELS[`${c.type}.${x.name}`] ?? x.label,
    description: IND_INPUT_NOTES[`${c.type}.${x.name}`] ?? (x.by === 'src' ? IND_INPUT_NOTES.src : x.description) }));
}
// Whether any line of it can show its last value on the price scale (not levels, dots, marks or a legend value).
const indHasTags = (def) => def.pane !== 'vol' && def.plots.some((pl) => pl.price !== false && ['line', 'step', 'hist', 'candle'].includes(pl.kind));
function indSchema(c) {
  const def = IND_DEFS[c.type], out = [];
  for (const { by: _, slot, ...x } of indInputs(c)) {
    out.push({ ...x, group: 'Inputs', ...(def.unit && slot === def.unit.by ? { redo: [def.unit.of], moves: (now, was, get) => indMore('unitMove', null, def, now, was, get(def.unit.of)) } : {}) });   // (its size goes with its unit)
  }
  if (c.type === 'cvd') out.push({ name: 'reset', group: 'Inputs', label: 'Restart', choices: ['Each session', 'Never'], description: 'At each 17:00 CT session open, or never.' });
  out.push(...indTfRows(c));
  def.plots.forEach((pl, j) => {
    out.push({ name: `p${j}`, group: 'Style', label: indPlotLabel(def, pl), type: 'plot', kind: pl.kind,
      ...(pl.kind === 'mark' || pl.kind === 'value' ? { noline: true } : {}),   // letters and numbers: no width, no line style
      ...(pl.kind === 'hist' && pl.color2 ? { greyed: (get) => (get('four') ? 'The four colors below are used' : '') } : {}),
      description: pl.kind === 'candle' ? 'Rising and falling.' : pl.kind === 'hist' && pl.color2 ? 'Above and below zero.' : '' });
    if (pl.kind === 'hist' && pl.color2) {   // MACD's: TradingView's four colors, picked by rising and falling
      out.push({ name: 'four', group: 'Style', label: 'Histogram in four colors', type: 'bool', redo: [`p${j}`, 'c4_0', 'c4_1', 'c4_2', 'c4_3'],
        description: "TradingView's: above and below zero, each rising or falling from the bar before. Off: above and below zero only." });
      ['Above zero, rising', 'Above zero, falling', 'Below zero, rising', 'Below zero, falling']
        .forEach((label, n) => out.push({ name: `c4_${n}`, group: 'Style', label, type: 'color', greyed: (get) => (get('four') ? '' : 'With Histogram in four colors on') }));
    }
  });
  if (def.levels) {
    out.push({ name: 'levels', group: 'Levels', label: 'Horizontal levels', type: 'levels', max: IND_LEVELS_MAX,
      description: 'Each with its value, color, opacity, width and line style; untick one to hide it.' });
  }
  (def.fills || []).forEach((f, k) => out.push({ name: `f${k}`, group: 'Fills', label: f.label, type: 'fill',
    description: f.kind === 'levels' ? 'Between the highest and the lowest level shown.' : f.a != null ? `Between the ${def.lines[f.a][1].toLowerCase()} and ${def.lines[f.b][1].toLowerCase()} lines${f.kind === 'plots' ? '' : `, where the ${def.lines[f.a][1].toLowerCase()} is ${f.kind}`}.` : '' }));
  if (indHasTags(def)) out.push({ name: 'label', group: 'Price scale', label: 'Labels on the price scale', type: 'bool', description: 'Each line\'s last value on the price scale.' });
  out.push({ name: 'precision', group: 'Price scale', label: 'Precision', choices: IND_PREC, description: 'Decimals of its values, on the scale and in the legend. Default: as the indicator has them.' });
  return out;
}
// TradingView's Timeframe and Wait for timeframe closes, at the end of the Inputs: Chart (the chart's bars) or a higher
// timeframe, or Custom… to type one (45m, 3h, 2D: indTfParse), kept in the list with the chart's custom timeframes
// (the timeframe menu's Custom group) that are above this chart's; one below this chart's is listed only when the copy
// has it, and said not to draw.
const IND_TF_NOTE = 'Works the indicator out on these bars, as on a chart of that timeframe (this chart\'s session, RTH '
  + 'or not, holidays and early closes), and shows it on this chart\'s bars. Chart: this chart\'s own bars. Custom…: '
  + 'type one, as 45m, 3h or 2D.';
const IND_WAIT_NOTE = 'On: each bar shows the last closed bar of that timeframe, a step at the bar that ends with it; '
  + 'it never changes once drawn. Off: the forming bar too, as of each bar\'s close (worked out from this chart\'s bars) '
  + 'and with every trade live. With a timeframe only.';
function indTfRows(c) {
  const own = IND_DEFS[c.type].tfs;
  if (own) return [{ name: 'tf', group: 'Inputs', label: 'Range of', choices: own, description: 'The average range of days (1D), weeks (1W) or months (1M), on this chart\'s session. The lines and how much is used are as of each bar.' }];
  const kind = htfKind(), above = (tf) => kind !== 'time' || taTfSec(tf) > taTfSec(S.spec), why = htfOf(c).why;
  const choices = ['Chart', ...[...new Set([...indTfChoices(S.spec, kind), ...(S.tfCustom || []).filter((tf) => indTfOk(tf) && above(tf))])].sort((a, b) => taTfSec(a) - taTfSec(b))];
  if (c.tf && !choices.includes(c.tf)) choices.push(c.tf);
  const custom = { label: 'Custom…', title: 'Timeframe', placeholder: 'e.g. 45m, 3h, 2D',
    message: 'Minutes (45m), hours (3h), days (2D), weeks (2W) or months (3M), above this chart\'s.',
    check: (text) => {
      const tf = indTfParse(text);
      if (!tf) return { error: 'Timeframe: whole minutes (up to 1440m), hours (up to 24h), days, weeks or months, as 45m, 3h, 2D' };
      return above(tf) ? { value: tf } : { error: `Timeframe: ${tf} is not above this chart's ${S.spec}` };
    } };
  return [{ name: 'tf', group: 'Inputs', label: 'Timeframe', choices, custom, description: why ? `${IND_TF_NOTE} Now: ${why}.` : IND_TF_NOTE },
    { name: 'wait', group: 'Inputs', label: 'Wait for timeframe closes', type: 'bool', description: IND_WAIT_NOTE }];
}
// A copy's settings as the dialog shows them: its inputs, and each style with its colors as drawn (#rrggbb).
function indStdValues(c) {
  const def = IND_DEFS[c.type], v = {}, main = c.color || '#ffffff', col = (t) => indColor(t, main);
  for (const x of indInputs(c)) {
    if (x.by === 'src') v.src = indSrc(c);
    else if (x.by === 'ma') v[x.name] = def.ma[x.slot][1].find(([t]) => t === indMa(c, x.slot))[1];
    else if (x.by === 'xp') v[x.name] = indXp(c, x.name);
    else v[x.name] = c[x.name];
  }
  if (c.type === 'cvd') v.reset = c.reset === 'none' ? 'Never' : 'Each session';
  v.tf = c.tf || 'Chart';
  if (!def.tfs) v.wait = c.wait !== false;
  def.plots.forEach((pl, j) => {
    const st = indPlotStyle(c, j);
    v[`p${j}`] = { show: st.show, color: col(st.color), ...(st.color2 ? { color2: col(st.color2) } : {}), opacity: st.opacity, width: st.width, dash: st.dash };
    if (pl.kind === 'hist' && pl.color2) { v.four = st.four; st.c4.forEach((x, n) => { v[`c4_${n}`] = x; }); }
  });
  if (def.levels) v.levels = indLevels(c).map((lv) => ({ ...lv }));
  (def.fills || []).forEach((f, k) => { const st = indFillStyle(c, k); v[`f${k}`] = { show: st.show, color: col(st.color), opacity: st.opacity }; });
  if (indHasTags(def)) v.label = c.scale?.label !== false;
  v.precision = c.scale?.precision != null ? String(c.scale.precision) : 'Default';
  return v;
}
// The copy at its defaults: its kind's settings and style, TradingView's levels and fills, its own color kept.
const indFresh = (c) => indClean({ type: c.type, id: c.id, v: 2, color: c.color });
// The values the dialog shows, back as the copy's record: what differs from its defaults (a color left as the
// default keeps following the copy's color or the candle colors).
function indRecord(c, v) {
  const def = IND_DEFS[c.type], d = indStdValues(indFresh(c)), same = (x, y) => JSON.stringify(x) === JSON.stringify(y);
  const out = { type: c.type, id: c.id, v: 2, color: c.color, ...Object.fromEntries(def.params.map(([k]) => [k, v[k]])) };
  if (def.src) out.src = v.src;
  if (def.ma) out.ma = Object.fromEntries(Object.entries(def.ma).map(([slot, [dv, choices]]) => [slot, choices.find(([, l]) => l === v[`ma_${slot}`])?.[0] ?? dv]));
  for (const [k] of def.xp || []) out[k] = v[k];   // (indClean keeps what is not the indicator's own)
  if (c.type === 'cvd') out.reset = v.reset === 'Never' ? 'none' : 'session';
  if (indTfOk(v.tf)) { out.tf = v.tf; out.wait = v.wait !== false; }   // (indClean keeps wait only when off)
  const plots = def.plots.map((pl, j) => {
    const a = v[`p${j}`], b = d[`p${j}`], o = {};
    for (const k of ['show', 'color', 'color2', 'opacity', 'width', 'dash']) if (a[k] !== undefined && !same(a[k], b[k])) o[k] = a[k];
    if (pl.kind === 'hist' && pl.color2) {
      if (v.four !== d.four) o.four = v.four;
      const c4 = [0, 1, 2, 3].map((n) => v[`c4_${n}`]);
      if (!same(c4, [0, 1, 2, 3].map((n) => d[`c4_${n}`]))) o.c4 = c4;
    }
    return o;
  });
  if (plots.some((o) => Object.keys(o).length)) out.plots = plots;
  if (def.levels && !same(v.levels, d.levels)) out.levels = v.levels;
  const fills = (def.fills || []).map((f, k) => Object.fromEntries(Object.entries(v[`f${k}`]).filter(([x, y]) => !same(y, d[`f${k}`][x]))));
  if (fills.some((o) => Object.keys(o).length)) out.fills = fills;
  const scale = { ...(v.label === false ? { label: false } : {}), ...(v.precision !== 'Default' ? { precision: Number(v.precision) } : {}) };
  if (Object.keys(scale).length) out.scale = scale;
  if (c.pane) out.pane = c.pane;   // where it draws (its pane's menu)
  if (c.hidden) out.hidden = true;
  return indClean(out);
}
// TradingView's own settings of an indicator whose defaults here are NinjaTrader's: a preset in Presets ▾ (its inputs
// only; the copy keeps its style). Keltner's: an EMA 20 of the close, bands 2 Average True Ranges of 10.
const IND_TV = {
  kelt: { name: "TradingView's Keltner Channels", v: { len: 20, mult: 2, src: 'close', ma_basis: 'EMA', ma_bands: 'Average True Range', atrLen: 10 } },
  boll: { name: "TradingView's Bollinger Bands", v: { len: 20, dev: 2, src: 'close', ma_basis: 'SMA' } },
  rsi: { name: "TradingView's RSI", v: { len: 14, src: 'close', ma_smooth: 'SMA', smooth: 14, bbDev: 2 } },
  cci: { name: "TradingView's CCI", v: { len: 20, src: 'hlc3', ma_smooth: 'None', maLen: 14, bbDev: 2 } },
  stoch: { name: "TradingView's Stochastics", v: { k: 14, smooth: 1, d: 3 } },
  swing: { name: 'Williams fractals (2 bars each side)', v: { len: 2 } },
  macd: { name: 'Awesome Oscillator (the MACD line: SMA 5 less SMA 34 of hl2)', v: { fast: 5, slow: 34, smooth: 5, src: 'hl2', ma_osc: 'SMA', ma_signal: 'SMA' } },
};
// Its name in the dialog's list: as the legend has it, numbered where two read the same (EMA 21 (2)).
function indDlgTitle(c) {
  const t = indTitle(c), same = S.indCfg.filter((x) => indTitle(x) === t);
  return same.length > 1 ? `${t} (${same.indexOf(c) + 1})` : t;
}
function indStdAdapter(id) {
  const now = () => indById(id), c = now();
  if (!c) return null;
  const def = IND_DEFS[c.type], where = () => {
    const k = S.indCfg.filter((x) => x.type === c.type).indexOf(now());
    return k > 0 ? `the ${['first', 'second', 'third', 'fourth', 'fifth', 'sixth'][k] || `${k + 1}th`} ${def.name}` : `the first ${def.name}`;
  };
  const values = () => indStdValues(now() || c), defaults = () => indStdValues(indFresh(now() || c));
  return {
    key: `ind:${id}`, presetKey: c.type, std: true, title: indDlgTitle(c), version: '', colorFormat: 'hex', defaultsName: 'the defaults',
    note: `${def.long || def.name}. This chart's own (on every device): saved for ${setWhere()} only. Apply to all charts gives these settings to ${where()} on every chart. Presets are shared by every ${def.name}.`,
    shown: () => !now()?.hidden, show: (on) => hideStudy(`ind:${id}`, !on),
    schema: () => indSchema(now() || c), defaults, builtins: () => (IND_TV[c.type] ? [{ name: IND_TV[c.type].name, settings: IND_TV[c.type].v }] : []),
    overrides: () => { const v = values(), d = defaults(); return Object.fromEntries(Object.entries(v).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k]))); },
    perSymbol: () => ({}), symbolNames: [],
    async save(d) {
      const x = now();
      if (!x) return;
      const i = S.indCfg.indexOf(x);
      S.indCfg[i] = indRecord(x, { ...defaults(), ...d });
      indsChanged();
    },
    allMessage: () => `${where()[0].toUpperCase()}${where().slice(1)} on every tab of every chart, layout and workspace takes these settings, its inputs and colors included. A chart without one is left as it is; each keeps its own eye (shown or hidden).`,
    async applyAll(d) {   // here first (as Apply), then the same place on every chart (env.allCharts: indsAllCharts)
      await this.save(d);
      const x = now();
      const { id: _, hidden: __, pane: ___, ...rec } = x;   // each chart keeps its own eye and panes
      return { std: true, type: x.type, k: S.indCfg.filter((y) => y.type === x.type).indexOf(x), rec };
    },
  };
}
// Apply to all charts for a standard indicator: these settings on the copy of its kind in the same place (the first
// EMA, the second EMA...) on every tab of every chart, layout and workspace; a chart without one is left as it is.
// This chart's tabs and shared set here, the others through layout.js (tkIndsPut). Resolves to how many other
// workspaces took it.
async function indsAllCharts(ind) {
  if (TK_CELL !== null) {   // a chart of a layout: the page around it does the rest
    indsAllHere(ind);
    window.parent.postMessage({ tk: true, type: 'all', key: 'inds', ind }, location.origin);
    return 0;
  }
  if (!TK_MULTI) indsAllHere(ind);   // (a layout's page: its charts do theirs)
  return workspaces ? workspaces.indsAll(ind, -1) : 0;
}
function indsAllHere(ind) {
  let n = 0;
  for (const t of S.tabs) {
    if (!t.own || t === ownTab()) continue;   // the open tab: as it shows, below
    const inds = tkIndsPut(t.own.inds, ind);
    if (inds !== t.own.inds) { t.own = { ...t.own, inds }; n += 1; }
  }
  if (n) saveTabs();
  if (ownTab()) {   // the chart's shared set (its linked tabs)
    const was = rawLocal('inds', []), shared = tkIndsPut(was, ind);
    if (shared !== was) local.set('inds', JSON.stringify(shared));
  }
  const cur = tkIndsPut(S.indCfg, ind);
  if (cur !== S.indCfg) { S.indCfg = indsFrom(cur); indsChanged(); }
}

// ---- the visible-range or composite volume profile at the right edge ----------------------------------------------
const rangePrim = new ProfilePrimitive(() => ({ bars: S.bars, tick: inst().tick_size, sessions: [], range: S.st.right === 'off' ? null : S.rangeProfile }));
candles.attachPrimitive(rangePrim);

// ---- Tatanka volume profiles (AAVP, PVP, SVP): the NinjaTrader calculation cores run on the server (vp.py) over the
// stored 1-minute bars and trades, for every chart of the symbol; their OnRender is ported in studies.js -----------
S.vp = {};      // kind -> the server's answer (finished profiles kept from earlier answers)
S.vpErr = {};
S.vpLive = {};  // AAVP, PVP: kind -> their plots' values on the bars that formed while it ran (vpLiveNote)
const vpHeld = {};   // kind -> {sym, key, byStart}: the finished profiles held, named in the next request
const vpBusy = {};
const vpIntraday = () => /^\d+[smhtvrk]$/.test(S.spec);   // NinjaTrader's IsIntraday: seconds to hours, tick, volume, range, Renko
// A stock charted from Interactive Brokers: its volume profiles run on its history from there (ib_history.py), stored
// here as a future's minutes are. Other free-data charts have no bars to build them from.
const extMinutes = () => S.ext?.minutes === 'ibkr';
const vpOnExt = (k) => VP_KINDS.includes(baseOf(k)) && extMinutes();
const VP_TIER_WORDS = { '1m': '1-minute bars', '30m': '30-minute bars', '1d': 'daily bars' };
const vpCtTime = (ms) => `${msToCtInput(ms).slice(11, 16)} CT`;
const vpDay = (ms) => new Date(ms).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: TZ_EXCHANGE });
// How a stock's history from Interactive Brokers stands (the answer's ib, ib_history.status), as its profiles' notice
// says it: what is loading (each tier's progress), paused for IBKR's request limits, not connected, or why IBKR
// refused it. Times in CT. '' once it is all in.
function vpIbNote(ib) {
  if (!ib || ['ready', 'none'].includes(ib.state)) return '';
  const sym = S.symbol, tiers = ib.tiers || [];
  const unit = (x) => `${x.done} of ${x.total} ${x.unit}${x.total === 1 ? '' : 's'}`;
  const progress = tiers.length > 1
    ? `Loading history from Interactive Brokers: ${tiers.map((x) => `${VP_TIER_WORDS[x.size]}: ${x.whole ? 'done' : unit(x)}`).join('; ')}`
    : `Loading 1-minute history from Interactive Brokers: ${unit(tiers[0] || { done: ib.done, total: ib.total, unit: 'week' })}`;
  if (ib.state === 'loading') return `${progress}.`;
  if (ib.state === 'paced') return `${progress}, paused for IBKR's request limits until ${vpCtTime(ib.retry)}.`;
  if (ib.state === 'slow') return `${progress}. IBKR sent no answer in time: asking again at ${vpCtTime(ib.retry)}.`;
  if (ib.state === 'offline') return `Interactive Brokers is not connected, so no history of ${sym} loads from it${ib.last ? ` (its 1-minute bars here end ${vpDay(ib.last)} ${vpCtTime(ib.last)})` : ''}. Connections > Interactive Brokers.`;
  if (ib.state === 'refused') return `Interactive Brokers refused ${sym}'s ${VP_TIER_WORDS[ib.size] || 'history'}: ${ib.why}. Asking again at ${vpCtTime(ib.retry)}.`;
  if (ib.state === 'foreign') return `Another feed's 1-minute bars are stored under ${sym} here, so none load from Interactive Brokers.`;
  return '';
}
// Which bars a stock's AAVP or PVP took where (the profiles' tiers, the answer's tier_from), for its notice: '' when
// they are all 1-minute bars.
function vpTierNote(kind, d) {
  if (!d || kind === 'prof') return '';
  const used = new Set((kind === 'aavp' ? [d.profile] : d.profiles || []).flatMap((p) => p?.tiers || []));
  if (!used.has('30m') && !used.has('1d')) return '';
  const f = d.tier_from || {}, parts = [];
  if (used.has('30m')) parts.push(used.has('1m') && f['1m'] != null ? `before ${vpDay(f['1m'])} from 30-minute bars` : 'from 30-minute bars');
  if (used.has('1d')) {
    const finer = used.has('30m') ? f['30m'] : used.has('1m') ? f['1m'] : null;
    parts.push(finer != null ? `before ${vpDay(finer)} from daily bars` : 'from daily bars');
  }
  return kind === 'aavp'
    ? `AAVP: its stretch ${parts.join(', ')}: the volume at each price is spread over each bar's range, so the older part is coarser.`
    : `Periods ${parts.join(', ')}: the volume at each price is spread over each bar's range, so older profiles are coarser.`;
}
// A stock's SVP: sessions older than its 1-minute bars are left out (a session from 30-minute or daily bars says
// nothing at a price).
function vpSvpNote(d, set) {
  const ib = d?.ib;
  if (!ib || ib.state !== 'ready' || !ib.minutes_from || (d.sessions?.length || 0) >= (set?.SessionsToKeep || 0)) return '';
  return `SVP: no sessions before ${vpDay(ib.minutes_from)}: the 1-minute bars of ${S.symbol} here start then, and a session is not built from 30-minute or daily bars.`;
}
// The hover text of a stock's AAVP or PVP period (its tooltip): which bars it took.
function vpTierTip(kind, p) {
  const t = (p?.tiers || []).map((x) => VP_TIER_WORDS[x].replace(' bars', ''));
  if (!t.length) return '';
  const words = t.length === 1 ? `${t[0]} bars` : `${t.slice(0, -1).join(', ')} and ${t.at(-1)} bars`;
  return `${kind === 'aavp' ? 'AAVP' : 'PVP'} from ${p.window[0]}, this period: ${words}`;
}
function vpBase(k) {   // k: the profile's key ('pvp', or another of it: 'pvp_2'); kind: which profile it is
  const kind = baseOf(k);
  if (!S.st[k] || (S.ext && !extMinutes()) || !indReady(kind) || !S.bars.length || !S.vpSet[k]) return null;
  // AAVP and PVP on D, W and M charts too (NinjaTrader's: AAVP intraday or 1 Day, PVP intraday): the profiles are the
  // server's from 1-minute bars whatever the chart's bars, each drawn across the bars its stretch falls in. SVP stays
  // intraday: a session's profile is narrower than one bar there.
  const daily = S.spec === '1D', cal = calSpec() && !daily;
  let error = S.vpErr[k] || S.vp[k]?.error || '';
  if (kind === 'aavp' && !vpIntraday() && !daily && !cal) error = 'Use an intraday chart or a D, W or M chart. The anchor period can still be Year, Quarter, Month, Week, or Session.';
  if (kind === 'pvp' && !vpIntraday() && !daily && !cal) error = 'Use an intraday chart or a D, W or M chart. The profile Period can still be Daily, Weekly, Monthly, or Yearly.';
  if (kind === 'prof' && !vpIntraday()) error = 'Use an intraday chart (for example, 30 Minute): a session\'s profile is narrower than one D, W or M bar.';
  const d = S.vp[k]?.symbol === S.symbol ? S.vp[k] : null;
  const ext = S.ext ? { ext: true, ibNote: [vpIbNote(d?.ib), kind === 'prof' ? vpSvpNote(d, S.vpSet[k]) : vpTierNote(kind, d)].filter(Boolean).join(' '),
    extEmpty: kind === 'prof' ? `no 1-minute bars of ${S.symbol} in the custom session here (a session is built from 1-minute bars only).`
      : `no bars of ${S.symbol} from Interactive Brokers here yet.` } : {};
  return { kind, key: k, d, set: S.vpSet[k], bars: S.bars, tick: S.ext ? d?.tick ?? inst().tick_size : inst().tick_size,
    periodMs: isTime() && !calSpec() ? specSeconds(S.spec) * 1000 : 0, barEnd: S.ext ? (b) => extClose(b, S.spec) : barCloseMs, daily,
    cal: daily || cal, error, fmt: pxTick, ...ext };
}
// Texts stacked: the top messages below the legend, one NinjaTrader text box (46 px) apart; the bottom notices upward,
// each 20 px above the one before's top line (one wrapped on a narrow chart goes up from where it is written, its last
// line reaching 16 px down), none over the AMT Toolkit's warning (64 px up, its lines down from there): one that would
// be goes above it.
let vpMeasure = null;
function vpState(k) {
  const st = vpBase(k);
  if (!st) return null;
  const bar = $('#draw-bar'), r = bar && !bar.hidden ? bar.getBoundingClientRect() : null;   // the drawing tools cover the left edge
  const textX = r && r.width ? Math.max(12, r.right - $('#chart-wrap').getBoundingClientRect().left + 8) : 12;
  vpMeasure ||= document.createElement('canvas').getContext('2d');
  vpMeasure.font = VP_FONT;   // as drawVp wraps them
  const w = Math.max(100, chart.timeScale().width() - textX - 12), up = (n) => (vpWrap(vpMeasure, n, w).length - 1) * 1.33 * VP_FONT_PX;
  const wh = amtWarnHeight(), place = (y, n) => (wh && y - 16 < 64 && y + up(n) > 64 - wh ? 64 + 16 + 4 : y);
  let msgY = Math.max(35, legendBox().bottom + 4), noticeY = 23;
  for (const j of vpKeys()) {
    if (j === k) break;
    const o = vpBase(j), n = o && !vpMessage(o) && vpNotice(o);
    if (o && vpMessage(o)) msgY += 46;
    else if (n) noticeY = place(noticeY, n) + up(n) + 20;
  }
  const n = vpNotice(st);
  if (n) noticeY = place(noticeY, n);
  return { ...st, msgY, noticeY, textX, touches: st.kind === 'pvp' && st.d?.profiles ? vpTouches(k, st.d) : null,
    hits: st.ext ? (vpHits[k] = []) : null };
}
// A stock's drawn AAVP and PVP profiles (studies.js vpHit), for their hover text: the pointer over one names the bars its
// period took (the chart's tooltip).
const vpHits = {};
let vpTipShown = '';
function vpHover(pt) {
  let tip = '';
  if (S.ext && pt) {
    for (const k of vpKeys()) {
      const h = S.st[k] && !(k in S.stHidden) ? (vpHits[k] || []).find((x) => pt.x >= x.left && pt.x <= x.right && pt.y >= x.top && pt.y <= x.bottom) : null;
      if (h && (tip = vpTierTip(baseOf(k), h.p))) break;
    }
  }
  if (tip !== vpTipShown) { vpTipShown = tip; $('#chart-wrap').title = tip; }
}
// PVP's "until touched" ends on this chart's own bars, as NinjaTrader checks them (studies.js pvpTouches): the bars as
// drawn, Renko bricks and Heikin Ashi bars too. Each draw asks; what was found is kept per profile (pvpTouches' memo),
// so only the bars since are checked: all again when the chart's bars are others (a load, older ones in front, another
// bar style).
const vpTouchMemo = {};
function vpTouches(k, d) {
  const n = S.bars.length, ha = altSeries?._style === 'ha', m = vpTouchMemo[k];
  const memo = m && m.bars === S.bars && m.first === S.bars[0]?.t && m.ha === ha && n >= m.n ? m.memo : new Map();
  vpTouchMemo[k] = { bars: S.bars, first: S.bars[0]?.t, ha, n, memo };
  if (ha && S.ha.length !== n) for (let i = 0; i < n; i++) haAt(i);
  const v = pvpTouches(d.profiles, S.bars, ha ? (i) => [S.ha[i].l, S.ha[i].h] : (i) => [S.bars[i].l, S.bars[i].h], memo);
  for (const start of memo.keys()) if (!v.has(start)) memo.delete(start);   // profiles gone
  return v;
}
// Each profile's drawing, made the first time it is asked for (another of a kind when it is added); its layer is its
// key's (applyLayers puts it in its place)
const vpPrims = {};
function vpPrim(k) {
  if (!vpPrims[k]) {
    const p = vpPrims[k] = new VolumeProfilePrimitive(() => vpState(k));
    candles.attachPrimitive(p);
    layerZ(p);
  }
  return vpPrims[k];
}
vpKeys().forEach(vpPrim);
const vpList = (k) => (baseOf(k) === 'pvp' ? 'profiles' : baseOf(k) === 'prof' ? 'sessions' : null);
// Profiles the server sent as "same" are the ones held; finished ones are held for the next request. SVP: a held session
// without its per-bar values yet (worked out in the background) is named in nodev; they come with its "same".
function vpMerge(k, d, sym) {
  const list = vpList(k);
  if (!list) return d;
  const h = vpHeld[k], held = h && h.sym === sym && h.key === d.key ? h.byStart : new Map(), keep = new Map();
  d[list] = d[list].map((p) => (p.same ? held.get(p.start) && { ...held.get(p.start), ...(p.touch ? { touch: p.touch } : {}), ...(p.dev ? { dev: p.dev } : {}) } : p)).filter(Boolean);
  for (const p of d[list]) if (baseOf(k) === 'pvp' ? p.closed : p.done) keep.set(p.start, p);
  vpHeld[k] = { sym, key: d.key, byStart: keep };
  return d;
}
// The view an answer is for: replay's clock (its jumps), ETH/RTH, the settings (a changed one: the answer held and one
// on its way are the old setting's, not noted on the bars, vpLiveNote), and for SVP the clock's zone (Session time zone
// Chart). An answer asked for another is not this chart's.
const vpViewKey = (k) => `${!!S.replay && S.replay.jumps} ${S.rth || (!!S.ext && calSpec())} ${JSON.stringify(S.vpSet[k] ?? null)}${baseOf(k) === 'prof' ? ` ${ax.zone}` : ''}`;
// One request per kind at a time; the server keeps what it built, so asking again is cheap.
async function vpRequest(k, reset) {
  if (reset) { S.vp[k] = null; S.vpErr[k] = ''; delete vpHeld[k]; delete S.vpLive[k]; }
  if (!S.st[k] || !indReady(baseOf(k)) || !(S.ext ? extMinutes() : S.instruments[S.symbol]) || !S.vpSet[k]) { S.vp[k] = null; vpPrim(k).update(); renderVpInfo(k); return; }
  if (vpBusy[k]) { vpBusy[k] = 'again'; return; }
  vpBusy[k] = true;
  const sym = S.symbol, h = vpHeld[k], q = new URLSearchParams({ symbol: sym, s: JSON.stringify(S.vpSet[k]) }), view = vpViewKey(k);
  if (h && h.sym === sym && h.byStart.size) {
    q.set('key', h.key);
    q.set('have', [...h.byStart.keys()].join(','));
    const nodev = [...h.byStart.values()].filter((p) => baseOf(k) === 'prof' && !p.dev).map((p) => p.start);
    if (nodev.length) q.set('nodev', nodev.join(','));
  }
  // an RTH chart's: its regular hours' minutes and trades, as NinjaTrader's on an RTH template; a stock's D, W and M
  // charts too: their bars are its regular hours'
  if (S.rth || (S.ext && calSpec())) q.set('rth', 'true');
  if (baseOf(k) === 'prof' && S.vpSet[k].SessionTimeZone === 'Chart') q.set('tz', ax.zone);   // NinjaTrader's Chart: this chart's zone
  replayUntil(q);
  if (S.replay) q.set('rid', REPLAY_RID);
  try {
    const d = await api('GET', `/api/vp/${baseOf(k)}?${q}`);
    if (sym === S.symbol && S.st[k] && view === vpViewKey(k)) { S.vp[k] = vpMerge(k, d, sym); d.view = view; S.vpErr[k] = ''; vpLiveNote(k); }
  } catch (e) {
    if (sym === S.symbol) S.vpErr[k] = e.message;
  } finally {
    const again = vpBusy[k] === 'again';
    vpBusy[k] = false;
    if (again) vpRequest(k);
  }
  if (!vpPrims[k] && !(k in S.st)) return;   // taken off the chart meanwhile
  vpPrim(k).update();
  renderVpInfo(k);
  legend(S.lastBar);
}
function vpAll(reset) { S.vpLive = {}; for (const k of vpKeys()) vpRequest(k, reset); }   // the chart's bars again: as an indicator loaded again
// AAVP's and PVP's POC, VAH and VAL plots: NinjaTrader resets them on every bar of history and publishes the profile's
// levels on the bars that form while it runs (and the last one at load), each at its latest. Its history pass runs the
// series by time stamp (bars stamped at their end, the chart's first on a tie), so the forming minute publishes on the
// chart bar then current: when it ends before the forming bar does, the bar before that one keeps them too (not on a
// 1-minute chart, nor in a bar's last minute, nor on tick or range bars). Kept here per bar (its open and seq) as the
// answers and the live bar come, for the data window (S.vpLive); the first note since a load (or a changed setting) is
// the load's.
// Not while the bars shown are another view's, on their way out (a replay jump, another timeframe or ETH/RTH: noted on
// the new last bar when they come, applyHistory), nor from an answer of another view or of a setting changed since (the
// bars that close before the new setting's answer stay empty, but for the one before the forming bar, as at load;
// NinjaTrader's load is at once).
const vpBarKey = (b) => `${b.t}|${b.seq ?? ''}`;
function vpLiveNote(k) {
  if (!['aavp', 'pvp'].includes(baseOf(k)) || !S.bars.length || S.liveWait || S.replay?.loading || S.vp[k]?.view !== vpViewKey(k)) return;
  const p = vpLatest(vpBase(k));
  if (!p) return;
  const n = S.bars.length, load = !S.vpLive[k], m = S.vpLive[k] || (S.vpLive[k] = new Map()), v = [p.poc, p.vah, p.val];
  if (load && n > 1 && isTime() && !calSpec()) {   // the minute forming now (the replay clock's) ends before the last bar
    const at = S.replay ? S.replay.at : Date.now();
    if (Math.floor(at / 60e3) * 60e3 + 60e3 < barCloseMs(S.bars[n - 1])) m.set(vpBarKey(S.bars[n - 2]), v);
  }
  m.set(vpBarKey(S.bars[n - 1]), v);
  if (m.size > 20000) m.delete(m.keys().next().value);
}
function vpLiveTick() { for (const k of vpKeys()) if (S.st[k] && S.vp[k]) vpLiveNote(k); }   // the forming bar: the levels now
// The volume profiles' POC, VAH and VAL at bar i, as NinjaTrader's Data Box has their plots: SVP's the session's as of
// the bar's close (svpAt; the last bar: now), AAVP's and PVP's as published live (above). null: none there.
function vpBarValues(k, st, i) {
  if (st.kind !== 'prof') return S.vpLive[k]?.get(vpBarKey(S.bars[i])) || null;
  const n = S.bars.length, close = i >= n - 1 ? Infinity : st.periodMs ? barCloseMs(S.bars[i]) : S.bars[i + 1].t;
  return svpAt(st.d.sessions, close);
}
function vpDataCells(i) {
  const out = [];
  for (const k of vpKeys()) {
    const st = S.st[k] && !(k in S.stHidden) ? vpBase(k) : null;
    if (!st || st.error || !st.d) continue;
    const v = vpBarValues(k, st, i), f = (x) => (v ? pxTick(x) : '–');
    out.push([`${{ aavp: 'AAVP', pvp: 'PVP', prof: 'SVP' }[st.kind]}${k === baseOf(k) ? '' : ` ${instNo(k)}`} POC`, f(v?.[0])],
      ['VAH', f(v?.[1])], ['VAL', f(v?.[2])]);
  }
  return out;
}
// SVP: a finished session held without its per-bar values (worked out in the background, vpMerge)
const vpNoDev = (k) => baseOf(k) === 'prof' && vpHeld[k]?.sym === S.symbol && [...vpHeld[k].byStart.values()].some((p) => !p.dev);
// Every 3 seconds, as the indicators publish OnEachTick: the forming minute and the latest trades. In replay (its clock
// moves with the steps) only for SVP's per-bar values worked out in the background, paused too.
function vpPoll() {
  if (document.visibilityState === 'visible') for (const k of vpKeys()) if (S.st[k] && (!S.ext || extMinutes()) && (!S.replay || vpNoDev(k))) vpRequest(k);
}
setInterval(vpPoll, 3000);
// A Tatanka study's line in its Studies panel: the panel is its kind's, shown under the row opened (stRow), so another
// of it ('pvp_2') writes there only while its row is the one open.
function infoEl(k) {
  const el = document.getElementById(`${baseOf(k)}-info`);
  return el && (el.closest('.stp')?.dataset.k || baseOf(k)) === k ? el : null;
}
function renderVpInfo(k) {
  const el = infoEl(k), d = S.vp[k], o = S.vpSet[k], kind = baseOf(k);
  if (!el) return;
  if (!S.st[k]) { el.textContent = ''; return; }
  const st = vpBase(k);
  if (st?.error) { el.textContent = st.error; return; }
  if (!d) { el.textContent = 'Loading…'; return; }
  if (S.ext && (st?.ibNote || !vpHas(st))) {   // a stock's: how its history from Interactive Brokers stands
    el.textContent = st?.ibNote || `No bars of ${S.symbol} from Interactive Brokers here yet.`;
    return;
  }
  if (kind === 'aavp') {
    const p = d.profile;
    el.textContent = !p ? 'No 1-minute bars stored for this symbol yet.'
      : `${o.AnchorPeriod} from ${p.window[0]}${p.first ? ' (stored bars start later)' : ''}: ${p.rows.length} rows of ${p.tpr} tick${p.tpr > 1 ? 's' : ''}.`;
  } else if (kind === 'pvp') {
    const p = d.profiles.at(-1);
    el.textContent = !p ? 'No 1-minute bars stored for this symbol yet.'
      : `${d.profiles.length} ${o.Period.toLowerCase()} profile${d.profiles.length > 1 ? 's' : ''}; the latest from ${p.window[0]}, ${p.rows.length} rows of ${p.tpr} tick${p.tpr > 1 ? 's' : ''}.`;
  } else {
    const n = d.sessions.filter((p) => p.approx).length;
    const zone = ['ExchangeTemplate', 'Central'].includes(o.SessionTimeZone) ? 'CT' : o.SessionTimeZone === 'Chart' ? ax.short : o.SessionTimeZone;
    const hours = d.hours || `${o.SessionStart}-${o.SessionEnd}`;   // the window the server ran (Use Instrument Hours: its own hours)
    el.textContent = `${d.sessions.length} session${d.sessions.length === 1 ? '' : 's'} ${hours} ${zone}${S.rth ? ' (RTH)' : ''}, from every trade stored here`
      + (S.ext ? `; from Interactive Brokers' 1-minute bars of ${S.symbol} (no trades are stored for it).`
        : n ? `; ${n} with minutes from 1-minute bars (no trades stored then: keep the NinjaTrader add-on connected for every trade).` : '.');
  }
  if (S.ext && kind !== 'prof') el.textContent += ' From Interactive Brokers\' bars stored here.';
}

// ---- Tatanka If/Then: the pasted block lives on the server per symbol; parsing, the active band and drawing
// run here on every tick (studies.js) ------------------------------------------------------------------------
S.ifData = null;
S.ifRows = [];
// A color as [r, g, b, a]: '#rrggbbaa' (the background and border, with their opacity) or '#rrggbb' (opaque).
const hexA = (h) => [...hexRgb(h), h.length === 9 ? parseInt(h.slice(7), 16) / 255 : 1];
// NinjaTrader's Data series > Input series, what Price source "Input series" reads (Inputs[0][0]): the chart's bars as one
// of NinjaTrader's price types (Close unless set), or a line of an indicator on this chart. Here this chart's own
// setting, InputSeries: a price type, or a line on the chart by its name: an indicator's ("EMA 21", "Bollinger 14 2:
// Upper"), a VWAP's and the bands shown ("VWAP (RTH): +1σ", "VWAP (week): −1.5σ"), an HTF EMA ("HTF EMA 2") or a Daily
// SMA x4 plot ("Daily SMA x4: DailySMA1").
const IF_BAR_INPUTS = { Close: (b) => b.c, Open: (b) => b.o, High: (b) => b.h, Low: (b) => b.l, Median: (b) => (b.h + b.l) / 2,
  Typical: (b) => (b.h + b.l + b.c) / 3, Weighted: (b) => (b.h + b.l + b.c + b.c) / 4 };
const ifInputName = (c, label, n) => (n > 1 ? `${indTitle(c)}: ${label}` : indTitle(c));
const ifNum = (v) => (v == null || !Number.isFinite(v) ? NaN : v);
// The lines of the studies on this chart: [name, (i) => the value at bar i], in the Studies menu's order.
function ifStudyLines() {
  const out = [];
  for (const key of vwKeys()) {
    if (!S.st[key]) continue;
    const name = vwName(key), a = vwOf(key), line = (j) => (i) => ifNum(vwValues(key, i, a)[j][1] ?? NaN);   // its value, or NaN
    vwValues(key, 0, a).forEach(([label], j) => out.push([j ? `${name}: ${label}` : name, line(j)]));
  }
  for (const k of instKeys('hema')) {
    if (S.st[k]) out.push([k === 'hema' ? 'HTF EMA' : `HTF EMA ${instNo(k)}`, (i) => ifNum(S.hx[k]?.vals[i])]);
  }
  if (S.st.dsma) for (const p of [0, 1, 2, 3]) out.push([`Daily SMA x4: DailySMA${p + 1}`, (i) => ifNum(S.dsmaVals[p]?.[i])]);
  return out;
}
// (from the chart's indicator list, not the built ones: a layout's page has only the list of the chart last clicked)
function ifInputChoices() {
  const out = Object.keys(IF_BAR_INPUTS);
  for (const c of S.indCfg || []) {   // the lines it draws with its settings (RSI's bands only with SMA + Bollinger Bands)
    const lines = indLinesOn(c);
    for (const [, , label] of lines) out.push(ifInputName(c, label, lines.length));
  }
  for (const [name] of ifStudyLines()) out.push(name);
  return [...new Set(out)];
}
// The input at the chart's bar i: NaN where the line has none; a line no longer on the chart: the bars' Close.
function ifInputValue(name, i) {
  const b = S.bars[i];
  if (!name || name in IF_BAR_INPUTS) return IF_BAR_INPUTS[name || 'Close'](b);
  for (const x of S.inds || []) {
    const lines = indLinesOn(x.c), k = lines.find(([, , label]) => ifInputName(x.c, label, lines.length) === name)?.[0];
    if (k != null) return ifNum(x.vals[i]?.[k]);
  }
  const line = ifStudyLines().find(([n]) => n === name);
  return line ? line[1](i) : b.c;
}
function ifPrice(b, src, i = S.bars.length - 1) {   // ReadPrice: b is the chart's bar i
  switch (src) {
    case 'Open': return b.o;
    case 'High': return b.h;
    case 'Low': return b.l;
    case 'HL2': return (b.h + b.l) / 2.0;
    case 'HLC3': return (b.h + b.l + b.c) / 3.0;
    case 'OHLC4': return (b.o + b.h + b.l + b.c) / 4.0;
    case 'HLCC4': return (b.h + b.l + b.c + b.c) / 4.0;
    case 'Input series': return ifInputValue(S.ifSet.InputSeries, i);
    default: return b.c;
  }
}
// The block the chart shows: in bar replay the one that stood at the replay clock (the server's then; '' when none is kept
// from before it), else the saved one. S.ifData.rows is always the saved one: the Plan tab and the dialogs edit it.
const ifThenOf = () => (S.replay ? S.ifData?.then : null) ?? null;
const ifBlock = () => (ifThenOf() ? ifThenOf().rows : S.ifData?.rows) ?? '';
const ifTake = () => { S.ifRows = biasParse(ifBlock()); };
function ifFrame() {   // no rows: NinjaTrader still draws the table's header row
  if (!S.bars.length) return null;
  const price = ifPrice(S.bars[S.bars.length - 1], S.ifSet.PriceSource);
  return { rows: S.ifRows, price, atr: S.ifData?.atr ?? NaN, active: biasActiveRow(S.ifRows, price) };
}
const ifPrim = new IfThenPrimitive(() => {
  if (!S.st.ifthen || S.ext || !indReady('ifthen')) return null;
  const frame = ifFrame(), o = S.ifSet;
  if (!frame) return null;
  const style = {
    ...o, fmt: bondTick(inst().symbol) ? px : null, Above: hexA(o.AboveBrush), Below: hexA(o.BelowBrush),
    Within: hexA(o.WithinBrush), Background: hexA(o.BackgroundBrush), Border: hexA(o.BorderBrush),
  };
  // Labels sit at the chart's right edge (LabelOffset is the room kept for them right of the last candle).
  return {
    frame, style, full: ifFull(),
    legend: o.ShowTable ? legendBox() : null, avoidTop: o.ShowTable ? amtDashBottom() : 0,
  };
});
candles.attachPrimitive(ifPrim);
// On a phone-width chart the labels are cut to one line; a tap on one (or the table), or Studies > If/Then > Full text,
// shows every word (this device).
const ifFull = () => local.get('ifFull', '0') === '1';
function setIfFull(on) {
  local.set('ifFull', on ? '1' : '0');
  $('#if-full').checked = on;
  ifPrim.update();
}
$('#if-full').checked = ifFull();
$('#if-full').onchange = (e) => setIfFull(e.target.checked);

// ---- Tatanka Gap Analysis: the GapEngine runs on the server over the chart's bars, the live bar fills here ----
const GAP_SERVER = ['MinimumGapPoints', 'UseInstrumentHours', 'days'];
S.gaps = null;
S.gapError = '';
S.gapAlerts = {};
// Its alert switches are the symbol's, the same on every chart of it, as the server's gap alerts for the symbol have them
// (their new and fill), not a chart's own: another symbol's charts keep theirs.
const GAP_SWITCH = { AlertOnNewGap: 'new', AlertOnGapFill: 'fill' };
const GAP_SHARED = new Set(Object.keys(GAP_SWITCH));
S.gapSwitches = null;   // symbol -> { new, fill }, from the server
S.gapNotice = [];       // those its first start turned off (from each symbol's alerts as saved before): said once
const gapShown = (sym = S.symbol) => Object.fromEntries(Object.entries(GAP_SWITCH).map(([k, n]) => [k, S.gapSwitches?.[sym]?.[n] ?? true]));
const gapSpecOk = () => /^\d+[mh]$/.test(S.spec) || gapSeconds();   // NinjaTrader's Minute or Second charts
const gapSeconds = () => /^([1-9]|[1-5]\d)s$/.test(S.spec);   // 1s-59s: the server runs it over this chart's own bars
// Where the symbol/OHLC legend ends, in chart pixels: tables drawn at the top move below it if they would overlap.
// Measured once per frame (every drawn study asks; each measure can force a layout), then forgotten.
let legendSeen = null, dashSeen = null, warnSeen = null;
const forgetMeasures = () => { legendSeen = dashSeen = warnSeen = null; };
function legendBox() {
  if (!legendSeen) { legendSeen = measureLegend(); queueMicrotask(forgetMeasures); }
  return legendSeen;
}
function measureLegend(above = Infinity) {   // above: only the lines starting higher than this (px from the chart's top)
  const wrap = $('#chart-wrap').getBoundingClientRect();
  let right = 0, bottom = 0;
  for (const el of [$('#legend'), $('#dwin'), $('#legend-st'), $('#lv-meta')]) {
    if (!el.textContent || el.hidden) continue;
    const r = document.createRange();
    r.selectNodeContents(el);
    for (const q of r.getClientRects()) {
      if (q.top - wrap.top >= above) continue;
      right = Math.max(right, q.right - wrap.left); bottom = Math.max(bottom, q.bottom - wrap.top);
    }
  }
  return { right, bottom };
}
function amtWarnHeight() {   // the AMT Toolkit's warning at the bottom left: how tall, 0 when it shows none
  if (warnSeen == null) {
    const el = $('#amt-warn');
    warnSeen = el && !el.hidden && el.textContent ? el.offsetHeight : 0;
    queueMicrotask(forgetMeasures);
  }
  return warnSeen;
}
function amtDashBottom() {
  if (dashSeen == null) {
    const el = $('#amt-dash');
    dashSeen = el && !el.hidden ? el.offsetTop + el.offsetHeight : 0;
    queueMicrotask(forgetMeasures);
  }
  return dashSeen;
}
const gapPrim = new GapPrimitive(() => {
  if (!S.st.gap || S.ext || !indReady('gap') || !S.gapSet.EnabledAnalysis) return null;
  const error = !gapSpecOk() ? 'Use a minute, hour or second chart. Session boundaries require time-based bars.' : S.gapError;
  return {
    gaps: isTime() ? S.gaps : null, error, bars: S.bars, periodMs: specSeconds(S.spec) * 1000, set: S.gapSet,
    fmt: (p) => px(Math.round(p / inst().tick_size) * inst().tick_size), avoidTop: amtDashBottom(), legend: legendBox(),
  };
});
candles.attachPrimitive(gapPrim);

// ---- Tatanka TPO Profile: computed on the server from the chart's bars by the ported code, drawn here ----
// drawing settings: never sent to /api/tpo (it refuses them), a change only redraws (indApply). The width ones, the POC's and
// the VAH/VAL's price axis labels, Extend VAH/VAL (to the answer's ext_end), the stats and the 50% line (each answer has
// every profile's high and low, and the letter profiles' stats) are this app's own.
const TPO_DRAWING = ['BoxTransparency', 'StartColor', 'EndColor', 'TextColor', 'PocColor', 'PocAxisLabel', 'VaAxisLabel', 'PolyColor',
  'VaColor', 'ExtendVa', 'WidthMode', 'LetterWidthBars', 'ProfileWidthPercent', 'ShowStats', 'StatsVolume', 'StatsDeltaVolume',
  'StatsTrades', 'StatsDeltaTrades', 'StatsRange', 'ShowHalfback', 'HalfbackColor', 'HalfbackWidth', 'HalfbackStyle', 'ExtendHalfback'];
S.tpo = null;
S.tpoLive = null;   // the developing profile's high, low and stats between answers (tpoLivePoll)
S.tpoError = '';
S.tpoAlerts = {};   // symbol -> its prior POC alert as the server has it (the hello's, then each 'tpo_alerts')
// the TPO settings that move the POC: the prior POC alert keeps the chart's (server/chartsrv/tpo_alerts.py KEYS)
const TPO_ALERT_KEYS = ['FilterByTime', 'SessionTime', 'UseInstrumentHours', 'BlockMinutes', 'AutoRowHeight', 'TargetRows', 'RowHeightTicks', 'ShiftAtRoll'];
const tpoPrim = new TpoPrimitive(() => ({
  tpo: S.st.tpo && isTime() && indReady('tpo') ? S.tpo : null, bars: S.bars, periodMs: specSeconds(S.spec) * 1000, set: S.tpoSet,
  fmt: (p) => px(Math.round(p / inst().tick_size) * inst().tick_size),   // the POC's and VAH/VAL's axis tags: to the tick
  // the stats: the developing profile's between answers, Δ HL's ticks, the Δ lines in the chart's up and down colors, on
  // the chart's background a little see-through (read only where drawn: the stats and the 50% line's label)
  live: S.tpoLive, tick: inst().tick_size,
  get up() { return C.up; }, get down() { return C.down; }, get bg() { return hex6(S.cs.bg) ? `${rgbPrefix(S.cs.bg)}0.75)` : ''; },
}));
candles.attachPrimitive(tpoPrim);

// ---- Tatanka AMT Toolkit: computed on the server by the ported engine, drawn here ----------------
S.amt = null;
S.amtServer = { defaults: {}, overrides: {}, symbols: {}, alerts: {} };
const specSeconds = (spec) => { const n = parseInt(spec, 10), u = spec.slice(-1); return u === 's' ? n : u === 'm' ? n * 60 : u === 'h' ? n * 3600 : ({ D: 1, W: 7, M: 31 }[u] || 0) * 86400 * n; };
// The Toolkit runs on 1-30 minute bars: minute charts use their size, longer ones 30, tick/range/volume 5.
function amtMinutes() { const u = S.spec.slice(-1); return u === 's' ? 1 : u === 'm' ? Math.max(1, Math.min(30, parseInt(S.spec, 10))) : 'hDWM'.includes(u) ? 30 : 5; }
const amtPrim = new AmtPrimitive(() => ({
  amt: S.st.amt ? S.amt : null, bars: S.bars, periodMs: isTime() ? specSeconds(S.spec) * 1000 : 0,
  tick: inst().tick_size, font: css('--font'), fmt: (p) => px(Math.round(p / inst().tick_size) * inst().tick_size),
}));
candles.attachPrimitive(amtPrim);

// The Toolkit draws labels and the developing profile up to 50 bars right of the last bar, as on a
// NinjaTrader chart with a right margin; give the chart that room while it's on (and the If/Then and Daily SMA labels
// theirs).
const AMT_ROOM = 0.3;
// amtRoomWas: the chart's width and bar spacing at the last range change. amtRoomSet: the range a load or Reset view
// set (the library applies it on its next frame), until the chart shows it.
let amtRoomFrame = 0, amtRoomWas = null, amtRoomSet = null;
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { if (!amtRoomFrame) amtRoomFrame = requestAnimationFrame(amtRoomCheck); });
// The view changed: the margin's cap again. A zoom (wheel, pinch) changes the bar spacing on the same width and keeps
// the view it made; a resize (a phone turned, the sidebar) changes the width and sets the margin as a load does. So
// does the range a load or Reset view set: it changes the bar spacing after a zoom too, but it is not one.
function amtRoomCheck() {
  amtRoomFrame = 0;
  const ts = chart.timeScale(), was = amtRoomWas, now = [ts.width(), ts.options().barSpacing], lr = ts.getVisibleLogicalRange();
  const load = !!amtRoomSet && !!lr && Math.abs(lr.from - amtRoomSet.from) < 0.5 && Math.abs(lr.to - amtRoomSet.to) < 0.5;
  amtRoomWas = now;
  if (load) amtRoomSet = null;
  // A margin in % of the width: a load and every zoom and resize set it again. now[2]: the latest bar at its place
  // (following the latest bars), or put there now (the library moves it on its next frame: the range read here is still
  // the old one).
  const pct = S.cs.rightUnit === 'pct', moved = !load && !!was && (was[0] !== now[0] || was[1] !== now[1]);
  const set = (S.st.amt || S.st.ifthen || S.st.dsma || pct || (S.indRoom && load)) && amtLayout(!load && !!was && was[0] === now[0] && was[1] !== now[1], pct && (load || moved) ? load || !!was[2] : null);
  const r = pct && !set && ts.getVisibleLogicalRange(), n = S.bars.length;
  now[2] = pct && (set || (!!r && n > 0 && Math.abs(r.to - (n - 1) - ts.options().rightOffset) * now[1] < Math.max(4, now[1] / 2)));
}
// The Right margin setting in bars at this width and bar spacing. In % of the width: the latest bar's middle at
// (100 - p)% of the price pane (the library draws it offset + 0.5 bars and 1 px in from the right edge).
const pctBars = (width, spacing, p) => (width > 0 && spacing > 0 ? Math.max(0, (width * p / 100 - 1) / spacing - 0.5) : 0);
const rightMargin = () => (S.cs.rightUnit === 'pct' ? pctBars(chart.timeScale().width(), chart.timeScale().options().barSpacing, S.cs.rightPct) : S.cs.rightBars);
// A load's and Reset view's range: the latest 150 bars and the margin (ro: the option, with the labels' room). In % of
// the width: as many bars across as a fresh chart's (163), the latest at its place.
function latestRange(n, ro) {
  if (S.cs.rightUnit !== 'pct') return { from: n - 150 - ro, to: n + ro };
  const to = n - 1 + Math.max(0, 163 * S.cs.rightPct / 100 - 0.5);
  return { from: to - 162, to };
}
// follow (a margin in % of the width, after a zoom or resize): whether the latest bar was at its place before it. It
// goes back there, also from out of view; a chart scrolled back keeps its view. The % is never capped.
function amtLayout(zoomed = false, follow = null) {
  const base = rightMargin();
  let ro = Math.max(base, S.st.amt && !S.ext ? (window.innerWidth < 760 ? 25 : 55) : 0);   // never less than the setting
  if (S.st.ifthen && S.ifSet.LineLabels && S.ifRows.length) ro = Math.max(ro, S.ifSet.LabelOffset + 2);   // If/Then labels
  if (S.st.dsma && S.dsmaSet.ShowLabels) {   // Daily SMA x4's: LabelOffset bars on, then about "200 SMA - 6897.25"
    const fs = { Tiny: 10, Small: 12, Large: 18 }[S.dsmaSet.LabelSize] || 14;
    ro = Math.max(ro, S.dsmaSet.LabelOffset + Math.ceil((fs * 9) / chart.timeScale().options().barSpacing));
  }
  const orRoom = S.orRun?.room;   // the opening ranges' and session levels' labels right of the last bar (orRender)
  if (orRoom) ro = Math.max(ro, Math.ceil(orRoom / chart.timeScale().options().barSpacing));
  if (S.indRoom) ro = Math.max(ro, Math.ceil(S.indRoom / chart.timeScale().options().barSpacing + 0.5));   // the indicators' level names (indNamesRoom)
  const ixRoom = S.st.lvidx ? S.ix?.room : 0;   // ES levels on SPX's (ixRender)
  if (ixRoom) ro = Math.max(ro, Math.ceil(ixRoom / chart.timeScale().options().barSpacing));
  // at most about a third of the bars in view: set in bars, zooming in pushed the last bars to the left edge and off it
  // (footprint's wide bars: the last at the legend); the labels further right show again zoomed out
  const view = chart.timeScale().getVisibleLogicalRange();
  if (view && view.to > view.from) ro = Math.min(ro, Math.max(2, Math.floor((view.to - view.from) * AMT_ROOM)));
  ro = Math.max(ro, base);
  // Setting the margin scrolls the chart to the latest bars: only when it changes, and a chart scrolled back stays put.
  // A zoom (the cap again) keeps the view it made, on the bar under the cursor, unless the empty space right of the
  // last bar is more than the new cap: then the last bar comes in to it.
  const ts = chart.timeScale();
  const lr = ts.getVisibleLogicalRange(), n = S.bars.length, back = lr && n && lr.to < n - 1;
  if (Math.abs(ts.options().rightOffset - ro) < 1e-6 && !(follow && lr && n && Math.abs(lr.to - (n - 1) - ro) > 1e-6)) return false;
  const keep = follow !== null ? !follow : back || (zoomed && lr && n && lr.to - (n - 1) <= ro);
  ts.applyOptions({ rightOffset: ro });
  if (keep) ts.setVisibleLogicalRange(lr);
  return !keep;   // the latest bar put at the margin
}
// The chart's Toolkit settings: the server's starting ones with the open tab's on top (tabSet). The alert settings
// are the server's for the chart's symbol, the same on every chart of it (one runner per symbol alerts), and the levels
// file the server's on every chart (the levels are the symbol's): never a tab's own.
const amtShared = () => new Set(S.amtServer.shared || []);
const amtBySymbol = () => new Set(S.amtServer.per_symbol || []);
const pickSet = (o, keys, keep) => Object.fromEntries(Object.entries(o || {}).filter(([k]) => keys.has(k) === keep));
const amtOwn = () => pickSet(tabSet().amt, amtShared(), false);
// What a chart of the symbol starts from: every chart's starting settings with the symbol's alert settings (a symbol
// with none: NinjaTrader's).
const amtStart = (sym = S.symbol) => ({ ...(S.amtServer.overrides || {}), ...(S.amtServer.symbols?.[sym] || {}) });
const amtEff = () => ({ ...amtStart(), ...amtOwn() });
// What the server runs this chart's Toolkit on: '' the symbol's starting settings (no set sent: whatever the server's are now), else
// the chart's own; '?' its own, asked for before the server's settings had come (asked again when they do).
const amtKey = () => (Object.keys(amtOwn()).length ? JSON.stringify(amtEff()) : '');
let amtSent = '';
function amtRequest() {
  S.amt = null;
  amtSent = S.amtServer.schema ? amtKey() : Object.keys(amtOwn()).length ? '?' : '';
  amtReplayAgain = false;
  amtSend();
  renderAmtDash();
  amtPrim.update();
}
// Replaying, the server's runner of this chart is carried to the replay clock at each ask: one at a time (a first load
// takes seconds), the latest clock asked next.
let amtReplayWait = 0, amtReplayAgain = false;
function amtSend() {
  const own = amtSent && amtSent !== '?' ? { set: amtEff() } : {};
  if (!S.st.amt || !S.subId || S.ext) return;
  amtReplayWait = S.replay ? Date.now() : 0;
  send({ op: 'amt', id: S.subId, symbol: S.symbol, minutes: amtMinutes(), ...own, ...(S.replay ? { until: Math.round(S.replay.at) } : {}) });
}
function amtReplayAsk() {
  if (!S.st.amt || !S.replay) return;
  if (amtReplayWait && Date.now() - amtReplayWait < 120_000) { amtReplayAgain = true; return; }
  amtSend();
}
function amtAnswered() {
  amtReplayWait = 0;
  if (amtReplayAgain) { amtReplayAgain = false; amtReplayAsk(); }
}
function amtFollow() { if (S.st.amt && amtKey() !== amtSent) amtRequest(); }   // its settings changed
function amtMerge(m) {
  const d = m.data, keep = S.amt;
  if (!m.full && !keep) return;   // only what changed, of a run asked for again since (new settings): its full answer comes
  if (m.full) S.amt = { ...d, past: d.past || [], history: d.history || [], samples: d.samples || [], vwap: d.vwap || [] };
  else {   // only what changed is sent; keep the rest
    S.amt = { ...keep, ...d };
    for (const k of ['style', 'past', 'history', 'samples', 'vwap']) if (!d[k]) S.amt[k] = keep[k];
    if (d.vwap_add) {   // new RTH VWAP points; 20 days kept, as on the server
      const v = (keep.vwap || []).concat(d.vwap_add), cut = v.at(-1)[0] - 20 * 86400e3;
      S.amt.vwap = v[0][0] < cut ? v.filter((x) => x[0] >= cut) : v;
    }
  }
  renderAmtDash();
  amtPrim.update();
}
function renderAmtDash() {
  const el = $('#amt-dash'), warn = $('#amt-warn'), d = S.amt;
  const ready = S.st.amt && !S.ext && d && d.ready;
  warn.hidden = !S.st.amt || !!S.ext;
  warn.textContent = !S.st.amt ? '' : !d ? 'Tatanka AMT v1.2.4 — loading chart and secondary history…'
    : !d.ready ? 'Tatanka AMT v1.2.4 — waiting for bars' : [amtTzWarning(), d.warning].filter(Boolean).join(' ');
  el.hidden = !(ready && S.st.amtDash && d.style?.tbl_show !== false);
  if (!el.hidden) {
    // Folding to SESSION and DAY TYPE is this app's (phones start folded); NinjaTrader always shows every row. A phone
    // turned is wider than 760 px, its chart then only about 280 px high: by its screen, it is still a phone.
    const phone = window.innerWidth < 760 || Math.min(screen.width, screen.height) < 500;
    const folded = (local.get('amtCollapsed', '') || (phone ? '1' : '0')) === '1';
    el.classList.toggle('collapsed', folded);
    el.querySelector('.rows').replaceChildren(...d.dash.labels.slice(0, folded ? (phone ? 0 : 2) : undefined).map((label, i) => {
      const r = document.createElement('div'), k = document.createElement('span'), v = document.createElement('span');
      r.className = 'r';
      k.className = 'k';
      v.className = 'v';
      k.textContent = label;
      v.textContent = d.dash.values[i];
      v.style.color = argb(d.dash.colors[i]);
      r.append(k, v);
      return r;
    }));
  }
  placeAmtDash();
}
// Where NinjaTrader's Dashboard() and notices go, in the price pane: FontSize(tbl_size), rows fs + 10 high, the table
// max(310, 25 fs) wide, 10px from the side, 10px from the top, centred, or 55px up from the bottom; the notices 64px
// up from the bottom, 10px in. A table wider than the pane stays on screen. Folded on a phone it is only its title,
// a tab in the top corner beside the legend's first line instead of a bar across the chart. In the top right corner
// of a wider chart the data window's row (the legend's second line) wraps before the table, not under it.
const AMT_FS = { tiny: 10, small: 12, large: 18, huge: 24 };
let amtDashAt = '', amtMeasure = null;
function placeAmtDash() {
  const el = $('#amt-dash'), warn = $('#amt-warn'), d = S.amt;
  const left = chart.priceScale('left').width(), W = chart.timeScale().width(), H = ppSize().height, top = ppTop();
  let at = `${left} ${W} ${H} ${top} ${warn.hidden}`, dwin = '';
  if (!el.hidden && d) {
    const narrow = W < 520;   // a phone: smaller, and below the legend's two lines
    const pill = narrow && !el.querySelector('.rows').children.length;
    const fs = narrow ? 11 : AMT_FS[String(d.style?.tbl_size || '').toLowerCase()] || 14, rh = fs + 10;
    if (pill && !amtMeasure) amtMeasure = document.createElement('canvas').getContext('2d');
    if (pill) amtMeasure.font = `${fs}px ${getComputedStyle(el).fontFamily}`;
    let w = pill ? Math.ceil(amtMeasure.measureText(`${el.querySelector('.t').textContent} ▾`).width) + 18
      : narrow ? Math.min(W - 20, 220) : Math.max(310, fs * 25);
    const h = rh * (el.querySelector('.rows').children.length + 1), pos = d.style?.tbl_pos || 'Top Right';
    let below = narrow ? $('#overlay').offsetHeight + 10 : 10;   // a phone: under the legend, not over it
    if (narrow && !pos.includes('Left')) {   // in the top corner beside the legend when there is room; open, the table
      // drops down from the same corner (beside the legend's first line for the tab, all its lines for the table),
      // a little narrower if it must
      const right = pill ? measureLegend(4 + rh + 2).right : legendBox().right;   // the tab: the lines beside it
      const room = W - 6 - Math.ceil(right) - 6;
      if (room >= (pill ? w : 200)) { below = 4; w = Math.min(w, room); }
    }
    const x = Math.max(left, left + (pos.includes('Left') ? 10 : W - w - (narrow ? 6 : 10)));
    const y = top + (pos.includes('Bottom') ? H - h - 55 : pos.includes('Middle') ? (H - h) / 2 : below);
    el.classList.toggle('pill', pill);
    // (the legend sits 8 px in: its row ends 8 px before the table)
    if (!narrow && !pos.includes('Left') && !pos.includes('Bottom') && !pos.includes('Middle')) dwin = `min(100%, ${Math.max(120, x - 16)}px)`;
    at += ` ${x} ${y} ${w} ${h} ${fs}`;
    if (at !== amtDashAt) {
      Object.assign(el.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
      el.style.setProperty('--fs', `${fs}px`);
      el.style.setProperty('--rh', `${rh}px`);
    }
  }
  at += ` ${dwin}`;
  if (at === amtDashAt) return;
  amtDashAt = at;
  $('#dwin').style.maxWidth = dwin;
  Object.assign(warn.style, { left: `${left + 10}px`, top: `${top + H - 64}px`, width: `${Math.max(0, W - 20)}px`, maxHeight: '64px' });
}
$('#amt-dash').onclick = () => {
  const c = !$('#amt-dash').classList.contains('collapsed');
  local.set('amtCollapsed', c ? '1' : '0');
  lookStore('amt', c ? '1' : '0');
  renderAmtDash();
};
let amtHeard = 0;   // 'amt_settings' broadcasts heard: a GET out meanwhile may answer with what they changed, from before
async function loadAmtServer() {
  const n = amtHeard;
  let got = null;
  try { got = await api('GET', '/api/amt'); } catch { /* keep defaults */ }
  if (n !== amtHeard) return loadAmtServer();   // one came meanwhile: asked again, after it
  if (got) S.amtServer = got;
  renderAmtMenu();
  amtFollow();   // a chart with its own settings, asked for before these came
}
function renderAmtMenu() {
  const period = amtValue('mvp_tf_mode') || 'Weekly';
  document.querySelectorAll('#amt-period button').forEach((b) => b.classList.toggle('on', b.dataset.v === period));
  const a = S.amtServer.alerts?.[S.symbol], set = amtValue('LevelAlertMode') || 'Cross';
  $('#amt-alerts').checked = !!a?.on;
  $('#amt-info').textContent = S.st.amt ? `Running on ${amtMinutes()}-minute bars. ${a?.on ? `Alerts: ${set}.` : ''}` : '';
  const def = S.amtServer.defaults || {}, n = Object.entries(amtEff()).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(def[k])).length;
  $('#amt-set-count').textContent = n ? `${n} changed from NinjaTrader's defaults` : "NinjaTrader's defaults";
}
// tzguard: the fields the Toolkit checks (ValidateSettings); any changed from its default puts the warning on the chart.
const AMT_TZ_FIELDS = ['mvp_sess_time', 'mvp_alert_time', 'ib_session', 'ib_alert_time', 'ib_stop_time', 'amt_sess', 'amt_del_sess',
  'pd_sess_time', 'cc_sess_def', 'sp_rth_session', 'spikeTimeRange', 'context_session', 'tbl_session', 'vwap_start_h',
  'vwap_start_m', 'vwap_end_h', 'vwap_end_m', 'inv_start_h', 'inv_end_h', 'inv_end_m'];
function amtTzWarning() {
  if (amtValue('tzguard_enable') === false) return '';
  const o = amtEff(), def = S.amtServer.defaults || {};
  return AMT_TZ_FIELDS.some((k) => k in o && o[k] !== def[k])
    ? 'Session fields differ from defaults. All session fields are Central exchange time.' : '';
}
const amtValue = (k) => { const o = amtEff(); return (k in o ? o : S.amtServer.defaults || {})[k]; };
document.querySelectorAll('#amt-period button').forEach((b) => {
  b.onclick = () => {   // this chart's, as the dialog's Profile Timeframe
    const own = { ...amtOwn() }, start = { ...(S.amtServer.defaults || {}), ...amtStart() };
    if (b.dataset.v === start.mvp_tf_mode) delete own.mvp_tf_mode; else own.mvp_tf_mode = b.dataset.v;
    tabSetSave('amt', own);
  };
});
// Saves changes to the server's AMT settings (only what changed is sent, over the server's as they are then): the alert
// settings the symbol's, for every chart of it (another symbol's charts keep theirs); the rest every chart's (the levels
// file; on Apply to all charts every setting shown). A chart of no instrument (no AMT alerts) has no alert settings.
async function amtPatch(d, sym = S.symbol) {
  const own = S.instruments[sym];
  if (!own && Object.keys(pickSet(d, amtBySymbol(), true)).length) {
    throw new Error(`The AMT alert settings are each instrument's and ${sym} is not one: change them on an instrument's chart`);
  }
  await api('PATCH', own ? `/api/amt/settings?symbol=${encodeURIComponent(sym)}` : '/api/amt/settings', d);
}
$('#amt-alerts').onchange = async (e) => {
  const on = e.target.checked;
  try {
    // on this chart's bars and own settings: the alerts are on what it draws (NinjaTrader alerts per chart)
    await api('PUT', `/api/amt/alerts/${S.symbol}`, { on, minutes: amtMinutes(), ...(Object.keys(amtOwn()).length ? { set: amtEff() } : {}) });
    toast(on ? `AMT alerts on for ${S.symbol}` : `AMT alerts off for ${S.symbol}`);
    await loadAmtServer();
  } catch (err) { e.target.checked = !on; fail(err); }
};

// ---- Tatanka indicator settings: load, save, apply ------------------------------------------------------------------
const indCache = () => local.set('indCache', JSON.stringify(S.ind));
// Settings broadcast while loadInd's answer was on its way: the server may have read them before, so they go over it.
let indHeard = null;
async function loadInd() {
  const heard = indHeard = [];
  try { S.ind = await api('GET', '/api/indicators'); } catch { return; } finally { if (indHeard === heard) indHeard = null; }
  heard.forEach(indSaved);
  if (S.fillsFor && !S.fillsFor.startsWith(`${fillSyms()} `)) fillsSchedule(0);   // the micros of this chart's symbol weren't known yet
  indCache();
  indApply();
  indDlg.refresh();
  renderPlanLines(false);
}
function indSymbolSaved(key, sym, values) {
  const all = (S.ind.symbols[key] ??= {});
  if (Object.keys(values || {}).length) all[sym] = values; else delete all[sym];
}
function indSaved(m) {   // an 'indicators' broadcast: a key's settings, or a symbol's own values
  if (m.symbol) indSymbolSaved(m.key, m.symbol, m.values); else S.ind.overrides[m.key] = m.overrides;
}
async function indPut(key, overrides) {
  S.ind.overrides[key] = await api('PUT', `/api/indicators/${key}`, overrides);
  indCache();
  indApply();
}
async function indPutSymbol(key, values, sym = S.symbol) {
  // a micro's Level Lines: its full-size contract's, which the server saves them as (asked as the chart's own symbol:
  // the full-size one may not be an instrument here)
  indSymbolSaved(key, indSym(key, sym), await api('PUT', `/api/indicators/${key}/${sym}`, values));
  if ('RowsBlock' in values && sym === S.symbol) {
    S.ifData = { ...(S.ifData || {}), rows: values.RowsBlock, updated: Date.now() };
    ifTake();
    renderPlanIf(true);
  }
  indCache();
  indApply();
}
// New settings: recompute, then ask the server again only where an engine input changed (else just redraw).
const indSnap = () => ({ tpo: S.tpoSet, gap: S.gapSet, hema: S.hemaSets, ifthen: S.ifSet, vp: S.vpSet });
// was: the sets as they were drawn (a tab switch takes them before its instances change them)
function indApply(was = indSnap()) {
  indSets();
  const now = { tpo: S.tpoSet, gap: S.gapSet, hema: S.hemaSets, ifthen: S.ifSet };
  const moved = (k, names, i) => names.some((n) => JSON.stringify((i ? was[k]?.[i] : was[k])?.[n]) !== JSON.stringify((i ? now[k][i] : now[k])?.[n]));
  if (moved('tpo', Object.keys(now.tpo).filter((n) => !TPO_DRAWING.includes(n)))) tpoRequest(); else { tpoPrim.update(); renderTpoInfo(); }
  if (moved('gap', ['RthStart', 'RthEnd', 'MinimumGapPoints', 'UseInstrumentHours', 'EnabledAnalysis'])) gapRequest(); else { gapPrim.update(); renderGapInfo(); }
  const fresh = (sets, k) => !!sets && !(k in sets);   // one just put on: asked for already (studiesChanged)
  for (const k of instKeys('hema')) if (!fresh(was.hema, k) && moved('hema', ['HtfPeriodType', 'HtfPeriod', 'EmaLength', 'Mode'], k)) { hemaReset(k); hemaRequest(k); } else hemaDraw(k);
  // none yet (the settings came after the chart, or it failed) or a longer one: ask; else just draw
  if (S.st.dsma && (!S.dsma || Math.max(...dsmaPeriods()) > S.dsma.length)) dsmaRequest(); else dsmaDraw();
  if (moved('ifthen', ['AtrLength'])) ifRequest();
  // a changed setting: NinjaTrader loads the indicator again, its plots empty on the bars of history (S.vpLive)
  for (const k of vpKeys()) { if (!fresh(was.vp, k) && JSON.stringify(was.vp?.[k]) !== JSON.stringify(S.vpSet[k])) { delete S.vpLive[k]; vpRequest(k); } vpPrim(k).update(); renderVpInfo(k); }
  amtLayout();
  ifPrim.update();
  renderIfInfo();
  instKeys('lines').forEach((k) => { llPrimOf(k).update(); renderLlInfo(k); });
  if (S.ix && JSON.stringify(ixSet()) !== JSON.stringify(S.ix.set)) ixSync();   // ES levels on SPX's (this chart's)
  legend(S.lastBar);
}
function renderTatankaMenu() {
  renderAmtMenu();
  renderTpoInfo();
  renderGapMenu();
  instKeys('hema').forEach(renderHemaInfo);
  renderDsmaInfo();
  renderIfInfo();
  instKeys('lines').forEach(renderLlInfo);
  vpKeys().forEach(renderVpInfo);
}

// ---- TPO Profile ------------------------------------------------------------------------------------------------
const tpoSpecOk = () => /^\d+[mh]$/.test(S.spec);
let tpoBusy = false, tpoAgain = false;
// Asks again whenever a bar closes; one request at a time, the latest settings win. On an RTH chart the server builds
// it from the regular-hours bars (rth; left out on all hours, as an older server takes the request), and an answer
// asked for the other hours is not this chart's. Gap Analysis and HTF EMA ask the same way.
async function tpoRequest(reset) {
  if (reset) { S.tpo = null; S.tpoLive = null; S.tpoError = ''; }
  if (!S.st.tpo || !tpoSpecOk() || !S.instruments[S.symbol] || !indReady('tpo')) { S.tpo = null; tpoPrim.update(); renderTpoInfo(); return; }
  if (tpoBusy) { tpoAgain = true; return; }
  tpoBusy = true;
  const key = studyView();
  const q = new URLSearchParams({ symbol: S.symbol, spec: S.spec });
  if (S.rth) q.set('rth', 'true');
  for (const [k, v] of Object.entries(S.tpoSet)) if (!TPO_DRAWING.includes(k)) q.set(k, String(v));
  replayUntil(q);
  try {
    const d = await api('GET', `/api/tpo?${q}`);
    if (key === studyView() && S.st.tpo) { S.tpo = d; S.tpoLive = null; S.tpoError = ''; }
  } catch (e) {
    S.tpo = null;
    S.tpoError = e.message;
  } finally {
    tpoBusy = false;
  }
  tpoPrim.update();
  renderTpoInfo();
  if (tpoAgain) { tpoAgain = false; tpoRequest(); }
}
// The developing profile's stats (a Tatanka Charts addition) between answers, as they trade: every 3 seconds, as the
// volume profiles ask, while they are drawn, /api/tpo/live for its window (the answer's win: the bars it takes, the
// forming one's too while it is in the session). Its high and low move with the chart's own bars too (tpoHl).
let tpoLiveBusy = false;
async function tpoLivePoll() {
  const d = S.tpo, p = d?.profiles?.at(-1);
  if (tpoLiveBusy || document.visibilityState !== 'visible' || !S.st.tpo || !p?.live || !p.win || !p.stats || !tpoStatsOn(S.tpoSet)) return;
  tpoLiveBusy = true;
  const key = studyView(), q = replayUntil(new URLSearchParams({ symbol: S.symbol, start: String(p.win[0]), end: String(p.win[1]) }));
  try {
    const r = await api('GET', `/api/tpo/live?${q}`);
    if (S.tpo === d && key === studyView()) { S.tpoLive = r; tpoPrim.update(); }
  } catch { /* the next answer has them */ } finally {
    tpoLiveBusy = false;
  }
}
setInterval(tpoLivePoll, 3000);
function renderTpoInfo() {
  const a = S.tpoAlerts?.[S.symbol];   // the symbol's prior POC alert: its box, and what it watches (tpoAlertText)
  $('#tpo-alert').checked = !!a?.on;
  $('#tpo-alert-info').textContent = S.st.tpo && a?.on ? tpoAlertText(a) : '';
  const el = $('#tpo-info');
  if (!S.st.tpo) { el.textContent = ''; return; }
  if (!tpoSpecOk()) { el.textContent = 'Needs a minute or hour chart.'; return; }
  if (S.tpoError) { el.textContent = S.tpoError; return; }
  const d = S.tpo, t = inst().tick_size;
  const step = d?.profiles?.at(-1)?.step ?? d?.step;   // the newest profile's rows (the engine's can be the next day's already)
  // the Session Time the server ran (one the profile can't read, 0860-1500, as typed); an older server's has none
  const hours = d?.session ?? (S.tpoSet.UseInstrumentHours === false ? S.tpoSet.SessionTime : ownHours(S.tpoSet.SessionTime));
  el.textContent = !d ? 'Loading…' : step ? `Rows ${px(step)} (${Math.round(step / t)} ticks), ${d.minutes}-minute bars, ${hours} CT.` : 'Waiting for bars.';
}

// The prior POC alert (a Tatanka Charts addition, server/chartsrv/tpo_alerts.py): each symbol's, run on the server on the
// bars, hours and TPO settings of the chart it was switched on from (the settings that move the POC: TPO_ALERT_KEYS), so
// it alerts with no chart open. The Studies panel says what it watches, and when this chart's bars or settings are not
// the ones it runs on.
const tpoMinutes = () => ((m) => (m ? Number(m[1]) * (m[2] === 'h' ? 60 : 1) : null))(/^(\d+)([mh])$/.exec(S.spec || ''));
const TPO_ALERT_MAX = 1440;   // the alert runs on minute and hour charts up to 24 hours (the server's MAX_MINUTES)
const tpoAlertOk = () => tpoSpecOk() && tpoMinutes() <= TPO_ALERT_MAX;   // this chart can switch it on
const tpoAlertRth = (sym = S.symbol) => !!S.rth && !!S.instruments[sym]?.rth;
let tpoAlertsHeard = 0;   // 'tpo_alerts' messages heard: one that came while a PUT was out is newer than its answer
// whether the alert runs on this chart's bars, hours and TPO settings (they move the POC it watches)
const tpoAlertHere = (a) => (a.minutes === tpoMinutes() && !!a.rth === tpoAlertRth()
  && TPO_ALERT_KEYS.every((k) => JSON.stringify(a.set?.[k]) === JSON.stringify(S.tpoSet[k])));
function tpoAlertText(a) {
  const bars = `${a.minutes >= 60 && a.minutes % 60 === 0 ? `${a.minutes / 60}-hour` : `${a.minutes}-minute`}${a.rth ? ' RTH' : ''} bars`;
  const where = a.session ? `${a.session} CT` : 'Globex day';   // Filter by Time off: one profile per 17:00-16:00 CT day
  const next = a.next ? `${fmtHM.format(a.next)} CT ${fmtDay.format(a.next)}` : '';
  const watch = a.poc != null
    ? `Alert on: watching the prior POC ${px(a.poc)} (${fmtDay.format(a.to)} session, ${where}), ${bars}.${next ? ` Next: after ${next}.` : ''}`
    : a.paused   // a contract roll: the prior session is the old contract's, off by the spread
      ? `Alert on, paused after the contract roll: the prior session's POC is the old contract's price. It watches the next session's POC${next ? `, from ${next}` : ''}.`
      : `Alert on, no prior POC yet: ${a.why || 'working it out'}.`;
  // a chart that can't switch it on (1D, tick, range, seconds, over 24 hours) says what it runs on; one that can, when
  // its bars or TPO settings are not the ones it runs on
  if (!tpoAlertOk()) return `${watch} It runs on the ${bars} of the chart it was switched on from.`;
  return watch + (indReady('tpo') && !tpoAlertHere(a) ? ' It runs on another chart\'s bars or TPO settings: switch it off and on here for this chart\'s.' : '');
}
// The PUT's body: off, or on with this chart's bars, hours and TPO settings. An Error saying why this chart can't.
function tpoAlertBody(on, sym = S.symbol) {
  if (!S.instruments[sym]) throw new Error(`The TPO alert is each instrument's and ${sym} is not one`);
  if (!on) return { on };
  if (!tpoSpecOk()) throw new Error('The TPO alert needs a minute or hour chart');
  if (tpoMinutes() > TPO_ALERT_MAX) throw new Error(`The TPO alert runs on minute and hour charts up to 24 hours (this one is ${S.spec})`);
  if (!indReady('tpo')) throw new Error('Settings are still loading');
  return { on, minutes: tpoMinutes(), rth: tpoAlertRth(sym), set: Object.fromEntries(TPO_ALERT_KEYS.map((k) => [k, S.tpoSet[k]])) };
}
$('#tpo-alert').onchange = async (e) => {
  const on = e.target.checked, sym = S.symbol;
  try {
    const body = tpoAlertBody(on, sym);
    const n = tpoAlertsHeard, a = await api('PUT', `/api/tpo/alerts/${encodeURIComponent(sym)}`, body);
    if (n === tpoAlertsHeard) S.tpoAlerts[sym] = a;   // else every page heard it already, and maybe the POC it watches
    toast(on ? `TPO prior POC alert on for ${sym}` : `TPO prior POC alert off for ${sym}`);
  } catch (err) { e.target.checked = !on; fail(err); }
  renderTpoInfo();   // the box too: as the server has it now
};

// ---- Gap Analysis: RTH start and end are NinjaTrader's HHmmss numbers (83000 = 08:30:00 CT) ----------------------------
const hhmm = (v) => String(Math.floor(v / 100)).padStart(4, '0');
const gapRth = () => `${hhmm(S.gapSet.RthStart)}-${hhmm(S.gapSet.RthEnd)}`;
function gapRthOk(g = S.gapSet) {
  const ok = (v) => Number.isInteger(v) && v >= 0 && Math.floor(v / 10000) < 24 && Math.floor(v / 100) % 100 < 60 && v % 100 < 60;
  return ok(g.RthStart) && ok(g.RthEnd) && g.RthStart !== g.RthEnd;
}
const GAP_RTH_BAD = 'Enter different, valid RTH start/end times in HHmmss format.';
let gapBusy = false, gapAgain = false;
async function gapRequest(reset) {
  if (reset) { S.gaps = null; S.gapError = ''; }
  if (!S.st.gap || !gapSpecOk() || !S.instruments[S.symbol] || !indReady('gap') || !S.gapSet.EnabledAnalysis) { S.gaps = null; gapPrim.update(); renderGapInfo(); return; }
  if (!gapRthOk()) {
    S.gaps = null;
    S.gapError = GAP_RTH_BAD;
    gapPrim.update(); renderGapInfo(); return;
  }
  // a second chart's runs over its own bars, from the first: not before they are in (applyHistory asks then), never
  // from the first of the bars still shown (another timeframe's, the live ones under a replay start, the replay's on
  // the way back to live)
  if (gapSeconds() && (S.liveWait || S.replay?.loading)) { S.gaps = null; gapPrim.update(); renderGapInfo(); return; }
  if (gapBusy) { gapAgain = true; return; }
  gapBusy = true;
  const key = studyView();
  const q = new URLSearchParams({ symbol: S.symbol, spec: S.spec, RthStart: S.gapSet.RthStart, RthEnd: S.gapSet.RthEnd });
  if (S.rth) q.set('rth', 'true');
  for (const k of GAP_SERVER) q.set(k, String(S.gapSet[k]));
  if (gapSeconds() && S.bars.length) q.set('start', String(S.bars[0].t));   // over this chart's bars, from its first
  replayUntil(q);
  try {
    const d = await api('GET', `/api/gaps?${q}`);
    if (key === studyView() && S.st.gap) {
      d.curBar = d.bar;
      d.curT = d.t;
      S.gaps = d;
      S.gapError = '';
      gapCatchUp();
    }
  } catch (e) {
    S.gaps = null;
    S.gapError = e.message;
  } finally {
    gapBusy = false;
  }
  gapPrim.update();
  renderGapInfo();
  if (gapAgain) { gapAgain = false; gapRequest(); }
}
// Bars the chart has from the server's current bar on (the one it computed, then any newer) fill gaps here.
function gapCatchUp() {
  const d = S.gaps, cut = S.replay ? S.replay.at : Infinity;   // replaying: never a bar from after its clock (the bars
  if (!d || d.t == null || !S.bars.length) return;            // shown can still be the live ones, or a later clock's)
  const i0 = barIndexFrom(S.bars, d.t);
  if (i0 < 0 || S.bars[i0].t !== d.t) return;
  for (let i = i0; i < S.bars.length && S.bars[i].t < cut; i++) gapLiveBar(d, S.bars[i], d.bar + (i - i0));
}
function renderGapInfo() {
  const el = $('#gap-info');
  if (!S.st.gap) { el.textContent = ''; return; }
  if (!gapSpecOk()) { el.textContent = 'Needs a minute, hour or second chart.'; return; }
  if (indReady('gap') && !S.gapSet.EnabledAnalysis) { el.textContent = 'Off: Enabled Analysis is unchecked in its settings.'; return; }
  if (S.gapError) { el.textContent = S.gapError; return; }
  const d = S.gaps, a = S.gapAlerts[S.symbol];
  const alerts = a?.on ? ` Alerts: ${[a.new && 'new gap', a.fill && 'fill'].filter(Boolean).join(' + ') || 'none'}${a.rth ? ' (RTH)' : ''}.`
    : a?.error ? ` Alerts off: ${a.error}` : '';   // on, but its times make no session on its hours (the server's why)
  const span = d?.seconds ? 'the chart\'s bars' : `${S.gapSet.days} days`;   // a seconds chart: from its first bar
  el.textContent = !d ? 'Loading…' : `${d.gaps.length} gaps in ${span}, ${d.gaps.filter((g) => g.fb < 0).length} open. RTH ${d.hours || gapRth()} CT.${alerts}`;
}
function renderGapMenu() {
  $('#gap-alerts').checked = !!S.gapAlerts[S.symbol]?.on;
  $('#gap-days').value = gapDays;
  renderGapInfo();
}
let gapAlertsPut = 0;   // gap alert PUTs sent and changes heard: a GET out meanwhile may answer with them from before
async function loadGapAlerts() {
  const n = gapAlertsPut;
  let got = null;
  try { got = await api('GET', '/api/gaps/alerts'); } catch { /* keep */ }
  if (n !== gapAlertsPut) return loadGapAlerts();   // one went out meanwhile: asked again, after it
  if (got) { S.gapAlerts = got.alerts || {}; if (got.switches) S.gapSwitches = got.switches; S.gapNotice = got.notice || []; }
  renderGapMenu();
}
// rth: the alerts watch the regular hours only, as an RTH chart's Gap Analysis (one setting per symbol: this chart's).
// The alert switches are the server's for the symbol (every chart of it).
async function putGapAlerts(on, sym = S.symbol, rth = S.rth) {
  if (!gapRthOk()) throw new Error(GAP_RTH_BAD);
  const g = S.gapSet;
  gapAlertsPut++;
  const a = await api('PUT', `/api/gaps/alerts/${sym}`, {
    on, RthStart: g.RthStart, RthEnd: g.RthEnd, MinimumGapPoints: g.MinimumGapPoints, UseInstrumentHours: g.UseInstrumentHours !== false,
    rth: !!rth && !!S.instruments[sym]?.rth,
    minutes: ((m) => (m ? Number(m[1]) * (m[2] === 'h' ? 60 : 1) : 1))(/^(\d+)([mh])$/.exec(S.spec || '')),   // this chart's bars: the alerts say what its table does
  });
  S.gapAlerts[sym] = a;   // into the alerts as they are now (a GET's answer may have replaced them meanwhile)
}
// The server's gap alerts use the RTH, minimum size and alert switches: after a change, the symbol's (another symbol's
// alerts keep theirs: its points and hours are its own), keeping whether they are on and the hours they were switched on
// with as the server has them (this page's copy is from its hello: another chart, tab or device may have switched them
// since). g: the settings saved, this chart's by default; sw: the alert switches changed in the dialog (the symbol's,
// every chart of it: only those are sent, over the server's as they are now). A chart of no instrument has no gap alerts.
async function gapAlertsFollow(g = S.gapSet, sw = {}, sym = S.symbol) {
  if (!gapRthOk(g)) throw new Error(GAP_RTH_BAD);
  const switches = Object.fromEntries(Object.entries(sw).filter(([k]) => k in GAP_SWITCH).map(([k, v]) => [GAP_SWITCH[k], v]));
  if (!S.instruments[sym]) {
    if (Object.keys(switches).length) throw new Error(`Gap Analysis' alert switches are each instrument's and ${sym} is not one: change them on an instrument's chart`);
    return;
  }
  gapAlertsPut++;
  const got = await api('PUT', `/api/gaps/alerts?symbol=${encodeURIComponent(sym)}`, {
    ...switches, RthStart: g.RthStart, RthEnd: g.RthEnd, MinimumGapPoints: g.MinimumGapPoints, UseInstrumentHours: g.UseInstrumentHours !== false,
  });
  S.gapAlerts = got.alerts || {};
  if (got.switches) S.gapSwitches = got.switches;
  renderGapInfo();
}
$('#gap-days').onchange = (e) => {
  const n = Math.round(Number(e.target.value));
  if (!(n >= 1 && n <= 180)) { e.target.value = gapDays; toast('History: 1 to 180 days'); return; }
  gapDays = n;
  local.set('gapDays', String(n));
  S.gapSet.days = n;
  gapRequest();
};
$('#gap-alerts').onchange = async (e) => {
  const on = e.target.checked;
  try {
    await putGapAlerts(on);
    toast(on ? `Gap alerts on for ${S.symbol}` : `Gap alerts off for ${S.symbol}`);
  } catch (err) { e.target.checked = !on; fail(err); }
  renderGapMenu();   // the box too: a GET's answer meanwhile may have set it back
};

// An alert switch a chart turned off in its own settings before the switches were shared (the AMT Toolkit's and Gap
// Analysis', each its symbol's on every chart of it): moved to the shared settings once, to the symbols of the tabs that
// had it (a tab's own set: its symbol; the chart's shared set: its linked tabs'), off only (it silences, never turns an
// alert on), and then every shared setting leaves the chart's own, where nothing reads it. Each chart does its own tabs,
// another workspace's when it opens. The gap alert switches the server turned off at its first start (S.gapNotice) are
// said too, by the one page that claims them.
let sharedMoved = false;
async function moveSharedOut() {
  if (sharedMoved || TK_MULTI || !S.amtServer.schema || !S.gapSwitches) return;   // a layout's page has no tabs of its own
  const amtSh = amtShared(), amtNow = (sym) => ({ ...(S.amtServer.defaults || {}), ...amtStart(sym) });
  const own = (set) => Object.keys(set.amt || {}).some((k) => amtSh.has(k)) || Object.keys(set.gap || {}).some((k) => GAP_SHARED.has(k));
  const linked = [...new Set(S.tabs.filter((t) => t.link).map((t) => t.sym))];
  const sets = [...S.tabs.filter((t) => t.own?.set).map((t) => [t.own.set, [t.sym]]), [S.sharedSet, linked]];   // [set, its symbols]
  sharedMoved = true;
  const moved = sets.some(([set]) => own(set));
  if (!moved && !S.gapNotice.length) return;
  // the Alert switches (not the storm cap: off, it sends more)
  const silent = new Map(S.amtServer.schema.filter((x) => x.type === 'bool' && /alert/i.test(x.name) && !x.group.startsWith('18.'))
    .map((x) => [x.name, `${x.group.replace(/^\d+\. /, '')}: ${x.label}`]));
  const amtOff = {}, gapOff = {};   // symbol -> its switches to turn off
  let said = [];
  for (const [set, syms] of sets) {
    for (const [k, v] of Object.entries(set.amt || {})) {
      if (v !== false || !silent.has(k)) continue;
      for (const sym of syms) if (S.instruments[sym] && amtNow(sym)[k] === true) (amtOff[sym] ||= {})[k] = false;
    }
    for (const [k, v] of Object.entries(set.gap || {})) {
      if (v !== false || !(k in GAP_SWITCH)) continue;
      for (const sym of syms) if (S.instruments[sym] && gapShown(sym)[k]) (gapOff[sym] ||= {})[GAP_SWITCH[k]] = false;
    }
  }
  try {
    for (const [sym, off] of Object.entries(amtOff)) await amtPatch(off, sym);
    if (Object.keys(amtOff).length) await loadAmtServer();
    for (const [sym, off] of Object.entries(gapOff)) {
      S.gapSwitches = (await api('PUT', `/api/gaps/alerts?symbol=${encodeURIComponent(sym)}`, off)).switches || S.gapSwitches;
    }
    if (S.gapNotice.length) said = (await api('DELETE', '/api/gaps/alerts/notice')).notice || [];
  } catch { sharedMoved = false; return; }   // kept as they are: tried again at the next hello
  const drop = (set) => {
    const out = { ...set, amt: pickSet(set.amt, amtSh, false), gap: pickSet(set.gap, GAP_SHARED, false) };
    for (const k of ['amt', 'gap']) if (!Object.keys(out[k]).length) delete out[k];
    return out;
  };
  for (const t of S.tabs) if (t.own?.set && own(t.own.set)) t.own = { ...t.own, set: drop(t.own.set) };
  if (moved) saveTabs();
  if (own(S.sharedSet)) { S.sharedSet = drop(S.sharedSet); local.set('indSet', JSON.stringify(S.sharedSet)); }
  const gapName = (k) => (k === 'new' ? 'Gap Analysis: Alert on new gap' : 'Gap Analysis: Alert on full gap fill');
  const it = (a) => (a.length > 1 ? 'them' : 'it');
  const why = [...new Set([...Object.keys(amtOff), ...Object.keys(gapOff)])].map((sym) => {   // each symbol's charts
    const names = [...Object.keys(amtOff[sym] || {}).map((k) => `AMT ${silent.get(k)}`), ...Object.keys(gapOff[sym] || {}).map(gapName)];
    return `Off on every ${sym} chart, as this chart had ${it(names)}: ${names.join('; ')}.`;
  });
  // the first start's: off for every symbol then; said for those that have it off still (not ticked again since)
  const insts = Object.keys(S.instruments), before = new Map();   // whose charts -> the switches
  for (const k of said) {
    const off = insts.filter((sym) => S.gapSwitches?.[sym]?.[k] === false);
    if (!off.length) continue;
    const whose = off.length === insts.length ? 'every chart' : `every ${off.join(', ')} chart`;
    before.set(whose, [...(before.get(whose) || []), gapName(k)]);
  }
  for (const [whose, names] of before) why.push(`Off on ${whose}, as the gap alerts had ${it(names)} before: ${names.join('; ')}.`);
  if (why.length) toast(`Alert switches are shared now by every chart of a symbol (the AMT Toolkit's and Gap Analysis'). ${why.join(' ')}`, 10000);
}

// ---- HTF EMA --------------------------------------------------------------------------------------------------
// Every one on the chart, or one (k): its own request, drawing and ticks, as below.
const hemaEach = (fn) => instKeys('hema').map((k) => fn(k));
async function hemaRequest(k) {
  if (k === undefined) { await Promise.all(hemaEach(hemaRequest)); return; }
  const h = hemaOf(k);
  h.noBars = !S.bars.length;
  if (!S.st[k] || !S.bars.length || !S.instruments[S.symbol] || !indReady('hema')) { h.data = null; hemaDraw(k); return; }
  if (h.busy) { h.again = true; return; }
  h.busy = true;
  h.asked = Date.now();
  h.dueAsked = h.data?.due ?? null;
  h.start = S.bars[0].t;
  const key = `${S.symbol} ${S.spec} ${S.rth}`, o = hemaSetOf(k), gen = h.gen;
  const q = new URLSearchParams({ symbol: S.symbol, spec: S.spec, start: S.bars[0].t, HtfPeriodType: o.HtfPeriodType,
    HtfPeriod: o.HtfPeriod, EmaLength: o.EmaLength, Mode: o.Mode });
  if (S.rth) q.set('rth', 'true');
  const mine = () => key === `${S.symbol} ${S.spec} ${S.rth}` && S.st[k] && h.gen === gen;   // not reset meanwhile
  try {
    const d = await api('GET', `/api/htfema?${q}`);
    if (mine()) { h.data = d; h.error = ''; }
  } catch (e) {
    if (mine()) {
      h.data = null;
      h.error = e.message;
      h.failed = Date.now();
    }
  } finally {
    h.busy = false;
  }
  if (S.hx[k] !== h) return;   // taken off the chart meanwhile
  hemaDraw(k);
  if (h.again) { h.again = false; hemaRequest(k); }
}
const hemaPeriodMs = () => (isTime() ? specSeconds(S.spec) * 1000 : 0);
const hemaCal = () => /^\d+[DWM]$/.test(S.spec) && S.spec !== '1D';   // bars of several sessions (1D: cut at its close)
// NinjaTrader's barsTimeStamped: the chart's bars and the source's are Second or Minute bars (seconds, minute and hour
// charts; a Second or Minute source), so a chart bar opening after the forming source bar's close counts it at once.
const hemaStamped = (k) => (hemaPeriodMs() > 0 && hemaPeriodMs() < 86_400_000 && !hemaCal()
  && ['Second', 'Minute'].includes(hemaSetOf(k)?.HtfPeriodType));
// When the bar after the last one opens: in bar replay the next bar's (the HTF bars run to the present; past the bars
// loaded, the next stretch's, else the replay clock), else the server's once a calendar bar is over (its last HTF bar
// runs after it, as on a tie).
const hemaAfter = (h = hemaOf()) => { const r = S.replay; return r ? r.data[r.idx]?.t ?? r.nextAt ?? r.at : h.data?.next; };
const hemaPoint = (b, v) => (Number.isNaN(v) ? { time: timeOf(b) } : { time: timeOf(b), value: v });
// Its value at each bar. Live, Exact and Live keep NinjaTrader's realtime values: a bar that ran live keeps what its last
// call showed, a source bar closing inside it after that counts from the next (htfEmaLive; update: a bar update). In
// bar replay each bar comes whole at its close, with no trades inside it to have a last call: as a reload shows it.
// (NinjaTrader's Playback runs replayed trades as realtime, and its bars would keep theirs as on a live chart.)
function hemaVals(k, update) {
  const h = hemaOf(k), d = S.st[k] ? h.data : null;
  if (!d) { if (update && !S.replay) h.keep.last = S.bars.at(-1)?.t; return []; }   // none to keep: bars closing now show the reload's
  const a = [S.bars, d, hemaPeriodMs(), hemaCal(), hemaAfter(h)];
  if (S.replay || d.mode === 'SmoothScaled') return htfEmaValues(...a);
  h.keep.stamped = hemaStamped(k);
  return htfEmaLive(h.keep, ...a, update);
}
function hemaDraw(k, update = false) {
  if (k === undefined) { hemaEach((x) => hemaDraw(x)); return; }
  const h = hemaOf(k), d = S.st[k] ? h.data : null;
  h.line.applyOptions({ visible: !!d, ...hemaStyle(k) });
  h.vals = hemaVals(k, update);
  h.line.setData(d ? S.bars.map((b, i) => hemaPoint(b, h.vals[i])) : []);
  renderHemaInfo(k);
}
// Calculate.OnPriceChange: the forming bar's value moves with its close.
function hemaLive(k) {
  if (k === undefined) { hemaEach(hemaLive); return; }
  const h = hemaOf(k);
  if (!S.st[k] || !S.bars.length) return;
  const vals = hemaVals(k, true), i = S.bars.length - 1;
  if (!h.data) return;
  h.vals = vals;
  try { h.line.update(hemaPoint(S.bars[i], vals[i])); } catch { hemaDraw(k); }
}
// A bar's update: the line follows it. The server is asked again when a chart bar closes and its answer may have
// changed: the forming HTF bar closed (d.due; or none was forming), the chart's first bar is another (bars trimmed), a
// bar of several sessions was over (d.next), or a minute after a failed answer; on a seconds or tick chart a bar closes
// every second or so. Not while it is being asked: the bars closing meanwhile ask once it answers, if it is out of date
// (new bars and settings ask again then). For Exact and Live (the last closed HTF bar's EMA) also when an HTF bar
// closes inside the forming one, as on a 4h, day or week chart (at most once a minute, the clocks can differ), and on
// every trade while the server holds one past its close for a trade after it (d.held: NinjaTrader 1.0.1 steps with that
// trade; for a minute at most, should the server's trades and the chart's part). Inside a forming chart bar, any source
// asks again once each source bar has closed (the answer's due, not asked for since: the update after its close), at
// most every 10 seconds (a Second source closes a bar every few seconds), so the bar's next price change counts it as
// NinjaTrader's does (a live bar keeps that value), and every period of the source (10 seconds to a minute) while the
// clocks differ.
function hemaTick(closed, k) {
  if (k === undefined) { hemaEach((x) => hemaTick(closed, x)); return; }
  if (!S.st[k]) return;
  const h = hemaOf(k);
  if (!h.data && h.noBars) { hemaRequest(k); return; }   // the first bars came (a chart or a replay that started empty)
  if (closed) hemaDraw(k, true); else hemaLive(k);
  if (S.replay || h.busy) return;
  const d = h.data, now = Math.max(Date.now(), S.bars.at(-1)?.t ?? 0), due = d && (d.held || now >= (d.due ?? 0));
  const o = hemaSetOf(k), secs = o?.HtfPeriodType === 'Second' && o.HtfPeriod % 60;
  const every = secs ? Math.min(60_000, Math.max(10_000, o.HtfPeriod * 1000)) : 60_000;
  if (closed && (d ? due || S.bars[0].t !== h.start || d.next != null : now - h.failed > 60_000)) hemaRequest(k);
  else if (d && d.mode !== 'SmoothScaled' && due && (d.held && now - d.due < 60_000 || now - h.asked > every
    || h.dueAsked !== d.due && now - h.asked >= 10_000)) hemaRequest(k);
}
function renderHemaInfo(k = 'hema') {
  const el = infoEl(k), o = hemaSetOf(k), h = hemaOf(k);
  if (!el) return;
  if (!S.st[k]) { el.textContent = ''; return; }
  if (h.error) { el.textContent = h.error; return; }
  const n = o.HtfPeriod, unit = { Second: 's', Day: 'D', Week: 'W', Month: 'M', Year: 'Y' }[o.HtfPeriodType];
  const src = unit ? `${n}${unit}` : n % 60 ? `${n}m` : `${n / 60}h`;
  const d = h.data;
  el.textContent = !d ? 'Loading…'
    : o.Mode === 'SmoothScaled' ? `EMA ${d.scaled} of this chart's bars (${src} ${o.EmaLength} scaled).`
    : o.Mode === 'ExactHTF' ? `Last closed ${src} EMA ${o.EmaLength}.` : `${src} EMA ${o.EmaLength} with the live price.`;
}

// ---- Daily SMA x4: OnBarUpdate runs here on the chart's bars (studies.js), over the daily bars the server builds
// from its 1-minute bars; the developing day's close is the live price. -------------------------------------------
const dsmaPeriods = () => [1, 2, 3, 4].map((i) => S.dsmaSet[`SMA${i}Length`]);
const pxTick = (p) => px(Math.round(p / inst().tick_size) * inst().tick_size);   // NinjaTrader's FormatPrice
function dsmaStyle(i) {   // Configure: every plot's width is Line Width
  const p = S.dsmaSet[`PlotDailySMA${i + 1}`] || { color: '#808080', dash: 'Solid' };
  return { color: p.color, lineWidth: S.dsmaSet.LineWidth || 2, lineStyle: LW_DASH[p.dash] ?? 0 };
}
let dsmaBusy = false, dsmaAgain = false, dsmaError = '', dsmaAsked = 0, dsmaNoBars = false;   // dsmaNoBars: not asked, no bars yet
const dsmaKey = () => `${S.symbol} ${S.spec} ${S.rth} ${S.bars[0]?.t}`;
async function dsmaRequest() {
  dsmaNoBars = !S.bars.length;
  if (!S.st.dsma || !S.bars.length || !S.instruments[S.symbol] || !indReady('dsma')) { S.dsma = null; dsmaDraw(); return; }
  if (dsmaBusy) { dsmaAgain = true; return; }
  dsmaBusy = true;
  dsmaAsked = Date.now();
  const key = dsmaKey(), length = Math.max(...dsmaPeriods());
  try {
    const d = await api('GET', `/api/dsma?${new URLSearchParams({ symbol: S.symbol, start: S.bars[0].t, length, rth: S.rth })}`);
    if (key === dsmaKey() && S.st.dsma) { S.dsma = { ...d, length }; dsmaError = ''; }
  } catch (e) {
    S.dsma = null;
    dsmaError = e.message;
  } finally {
    dsmaBusy = false;
  }
  dsmaDraw();
  if (dsmaAgain) { dsmaAgain = false; dsmaRequest(); }
}
const dsmaOpts = () => ({ cal: /^\d+[DWM]$/.test(S.spec), periodMs: isTime() ? specSeconds(S.spec) * 1000 : 0, live: S.dsmaLive,
  price: S.bars.at(-1)?.c, until: S.replay ? S.replay.at : null });
const dsmaPoint = (b, v) => (Number.isFinite(v) ? { time: timeOf(b), value: v } : { time: timeOf(b) });
function dsmaDraw() {
  const d = S.st.dsma ? S.dsma : null;
  S.dsmaPrep = d ? dailySmaPrep(d.days, dsmaPeriods()) : null;
  S.dsmaVals = d ? dailySmaValues(S.bars, d, S.dsmaPrep, dsmaOpts()) : [];
  dsmaLines.forEach((l, i) => {
    l.applyOptions({ visible: !!d, ...dsmaStyle(i) });
    l.setData(d ? S.bars.map((b, j) => dsmaPoint(b, S.dsmaVals[i][j])) : []);
  });
  dsmaPrim.update();
  renderDsmaInfo();
  if (!S.hovering) legend(S.lastBar);
}
// OnEachTick: the last bar's values with the live price (the last bar's alone: they don't depend on the others).
function dsmaLive() {
  if (!S.dsmaPrep || !S.bars.length) return;
  const i = S.bars.length - 1, b = S.bars[i], out = dailySmaValues([b], S.dsma, S.dsmaPrep, dsmaOpts());
  S.dsmaVals.developing = out.developing;
  out.forEach((v, p) => {
    S.dsmaVals[p][i] = v[0];
    try { dsmaLines[p].update(dsmaPoint(b, v[0])); } catch { /* the next full draw */ }
  });
  dsmaPrim.update();
}
// A new bar: its values and the one before's (whose close is now known); the bars before keep theirs. Drawn whole
// when the one before changed (it took no live tick) or more than one bar came.
function dsmaAppend() {
  const n = S.bars.length, was = S.dsmaVals;
  if (!S.dsmaPrep || n < 2 || was.length !== 4 || was[0].length !== n - 1) { dsmaDraw(); return; }
  const out = dailySmaValues(S.bars.slice(-2), S.dsma, S.dsmaPrep, dsmaOpts());
  if (out.some((v, p) => !Object.is(v[0], was[p][n - 2]))) { dsmaDraw(); return; }
  was.developing = out.developing;
  out.forEach((v, p) => {
    was[p].push(v[1]);
    try { dsmaLines[p].update(dsmaPoint(S.bars[n - 1], v[1])); } catch { /* the next full draw */ }
  });
  dsmaPrim.update();
  if (!S.hovering) legend(S.lastBar);
}
// Live bars (and replay's, as NinjaTrader's playback): a bar that took the developing day's values keeps them, as
// NinjaTrader's realtime bars do; a new trading day is asked for once one has begun.
function dsmaTick(closed) {
  if (!S.st.dsma) return;
  if (!S.dsma) { if (dsmaNoBars || (dsmaError && !S.replay && Date.now() - dsmaAsked > 60_000)) dsmaRequest(); return; }   // the first bars came, or it failed: again
  if (closed) dsmaAppend(); else dsmaLive();
  const i = S.bars.length - 1;
  if (S.dsmaVals.developing) S.dsmaLive.set(S.bars[i].t, S.dsmaVals.map((v) => v[i]));
  if (S.replay) return;
  const last = S.dsma.days.at(-1), now = Math.max(Date.now(), S.bars[i].t);
  if ((!last || now >= last[1]) && now - dsmaAsked > 60_000) dsmaRequest();
}
// OnRender's labels: only while the last bar is on screen (ChartBars.ToIndex), LabelOffset bar spaces right of it.
const dsmaPrim = {
  p: null,
  views: [{ zOrder: () => 'top', renderer: () => (dsmaPrim.p ? { draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => dsmaLabels(context, mediaSize)) } : null) }],
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
function dsmaLabels(ctx, size) {
  const n = S.bars.length, ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
  if (!S.st.dsma || !S.dsma || !S.dsmaSet.ShowLabels || !n || S.dsmaVals.length !== 4 || !r || r.to < n - 1.5) return;
  const x = ts.logicalToCoordinate(n - 1);
  if (x == null) return;
  drawDailySmaLabels(ctx, size, candles, { x, spacing: ts.options().barSpacing, vals: S.dsmaVals.map((v) => v[n - 1]),
    periods: dsmaPeriods(), colors: [0, 1, 2, 3].map((i) => dsmaStyle(i).color), s: S.dsmaSet, fmt: pxTick });
}
function renderDsmaInfo() {
  const el = $('#dsma-info');
  if (!el) return;
  if (!S.st.dsma) { el.textContent = ''; return; }
  if (dsmaError) { el.textContent = dsmaError; return; }
  const d = S.dsma;
  if (!d) { el.textContent = 'Loading…'; return; }
  const p = dsmaPeriods(), short = p.filter((n) => n > d.days.length).sort((a, b) => a - b);
  el.textContent = `${d.days.length} daily bars from the 1-minute bars stored here${S.rth && inst().rth ? ' (regular hours)' : ''}.`
    + (short.length ? ` Too few for ${short.join(', ')}: those lines start once that many days are stored.` : '');
}

// ---- If/Then: the block is per symbol on the server (the Plan tab); fetched even while hidden, for the Plan tab ------
// ifHeard: blocks broadcast for the open symbol; ifAsked: in replay, the clock asked for and the answer's today
let ifFetched = 0, ifHeard = 0, ifReq = 0, ifAsked = null;
// In replay the daily ATR is the one as it stood at the replay clock: asked again when the clock reaches another trade
// date, and each minute until that day's first trade is in (before it, the ATR is the day's before the last one). The
// plan too: asked again when the clock reaches the time the next version of it was saved.
function ifStale() {
  const a = ifAsked, at = S.replay.at;
  return !a || tradeDate(at) !== tradeDate(a.at) || (a.today === false && Math.floor(at / 60e3) > Math.floor(a.at / 60e3))
    || (a.next != null && at >= a.next);
}
async function ifRequest() {
  if (!S.instruments[S.symbol] || !indReady('ifthen')) { renderIfInfo(); return; }
  const sym = S.symbol, was = S.ifData, heard = ifHeard, req = ++ifReq;   // only the newest answer: the latest clock's
  const asked = ifAsked = S.replay ? { at: S.replay.at, today: null, next: null } : null;
  ifFetched = Date.now();
  try {
    const rth = S.rth, q = replayUntil(new URLSearchParams({ atr: S.ifSet.AtrLength }));
    if (rth) q.set('rth', 'true');
    const d = await api('GET', `/api/ifthen/${sym}?${q}`);
    if (req !== ifReq || sym !== S.symbol || rth !== S.rth) return;
    if (asked) Object.assign(asked, { today: d.today, next: d.then?.next ?? null });
    // a block broadcast while this was answered: the answer may have been read before it was saved
    const late = ifHeard !== heard && S.ifData;
    S.ifData = late ? { ...d, rows: late.rows, updated: late.updated } : d;
    ifTake();
  } catch (e) {
    if (req === ifReq) { $('#if-info').textContent = e.message; ifAsked = null; }   // replay: asked again at the next bar
    return;
  }
  amtLayout();
  ifPrim.update();
  renderPlanIf(false);
  renderIfInfo();
  if (was?.rows !== S.ifData.rows) indDlg.refresh();   // an open Indicators dialog shows the block that came
}
function renderIfInfo() {
  const el = $('#if-info');
  if (!S.st.ifthen) { el.textContent = ''; return; }
  const f = ifFrame(), d = S.ifData;
  if (!d) { el.textContent = 'Loading…'; return; }
  if (!S.ifRows.length) {
    el.textContent = ifBlock() ? 'No valid rows: use BIAS|LO|HI|TEXT, one band per line.'
      : ifThenOf() ? `No plan kept for ${S.symbol} from before the replay's time.` : `No block for ${S.symbol}: paste it on the Plan tab.`;
    return;
  }
  const act = f && f.active >= 0 ? `now in ${biasRange(S.ifRows[f.active])}` : '';
  const input = S.ifSet.PriceSource === 'Input series' ? ` Price: ${S.ifSet.InputSeries || 'Close'}${ifInputKnown() ? '' : ' (not on this chart: Close)'}.` : '';
  const was = ifThenOf(), then = was ? ` The plan as saved ${ax.full.format(was.saved)} ${zs(was.saved)}, the one that stood at the replay's time.` : '';
  el.textContent = `${S.ifRows.length} bands${act ? `, ${act}` : ''}.${then} Daily ATR(${S.ifSet.AtrLength}) ${d.atr != null ? px(d.atr) : 'needs more days'}.${input}`;
}
const ifInputKnown = (name = S.ifSet.InputSeries) => !name || ifInputChoices().includes(name);

// ---- Level Lines: NinjaTrader's OnRender (studies.js); the range and levels are per symbol ------------------------------
// A line's price as its label shows it (BuildLabelText): on a tick, as the instrument writes prices; between ticks (a
// range's mid on an odd number of ticks, a level typed off the tick) its own price, not the tick it rounds to (Level
// Lines v1.1.1): "0." and as many decimals as the instrument writes (at least 1) and up to 4 more, so a Treasury's
// off-tick line reads 110.50781, not the 32nd it rounds to.
function llPrice(p) {
  const t = inst().tick_size;
  if (!t) return px(p);
  const n = p / t, s = px(Math.round(n) * t);
  if (Math.abs(n - Math.round(n)) <= 1e-6) return s;
  const dot = s.indexOf('.'), d = Math.max(1, dot < 0 ? 0 : s.length - dot - 1);
  return Number(p).toFixed(d + 4).replace(new RegExp(`(\\.\\d{${d}}\\d*?)0+$`), '$1');
}
// Each Level Lines' drawing ('lines', another: 'lines_2'), made the first time it is asked for; its layer is its key's.
const llState = (k) => (S.st[k] && !S.ext && indReady('lines') && S.llSets?.[k] ? { s: S.llSets[k], fmt: llPrice } : null);
const llPrim = new LevelLinesPrimitive(() => llState('lines'));
candles.attachPrimitive(llPrim);
const llPrims = {};   // the others
function llPrimOf(k) {
  if (k === 'lines') return llPrim;
  if (!llPrims[k]) {
    const p = llPrims[k] = new LevelLinesPrimitive(() => llState(k));
    candles.attachPrimitive(p);
    layerZ(p);
  }
  return llPrims[k];
}
// Whose levels a symbol's first Level Lines shows: "ES/MES" on either, as NinjaTrader's waiting message names them.
function llShared(sym = S.symbol) {
  const full = indSym('lines', sym), micro = Object.entries(S.ind.share?.lines || {}).find(([, f]) => f === full)?.[0];
  return micro ? `${full}/${micro}` : sym;
}
function renderLlInfo(k = 'lines') {
  const el = infoEl(k);
  if (!el) return;
  if (!S.st[k]) { el.textContent = ''; return; }
  const n = indReady('lines') && S.llSets?.[k] ? levelLinesOf(S.llSets[k]).length : 0;
  if (k !== 'lines') el.textContent = n ? `${n} lines on this chart.` : 'No range or levels on this chart: add them in Settings….';
  else el.textContent = n ? `${n} lines on ${llShared()}.` : `No range or levels for ${llShared()}: add them on the Plan tab.`;
}

// ---- Plan tab: this symbol's daily levels (as TradingView takes them), If/Then block and Level Lines ---------------------
// who: whose text the box holds, the chart's symbol (the Level Lines boxes: the symbol whose levels they are, MES's are
// ES's)
const markDirty = (e, who = S.symbol) => { e.target.dataset.dirty = '1'; e.target.dataset.sym ||= who; };
// fill: replace what is in a box unless it has unsaved edits or the cursor is in it; says whether it did. A box holding
// another symbol's text (dataset.sym: the chart switched since) is replaced, edited or not; its own symbol's edits stay
// through a reconnect or new levels, and the Level Lines edits through a switch between a micro and its full-size
// contract, which edit the same levels.
function fillBox(el, v, fill, who = S.symbol) {
  fill ||= !!el.dataset.sym && el.dataset.sym !== who;
  if ((fill || !el.dataset.dirty) && document.activeElement !== el) { el.value = v; delete el.dataset.dirty; el.dataset.sym = who; return true; }
  return false;
}
S.lvStatus = null;
async function loadPlanLevels() {
  const sym = S.symbol;
  if (isExtSym(sym)) { S.lvStatus = null; $('#pl-lv-src').textContent = 'Levels are for the live futures charts.'; return; }
  try {
    const d = await api('GET', `/api/amt/levels/${sym}`);
    if (sym === S.symbol) { S.lvStatus = d; renderPlanLevels(false); indDlg.refresh(); }   // and in an open Indicators dialog
  } catch (e) { $('#pl-lv-src').textContent = e.message; }
}
const LV_ORIGIN = { file: 'levels file', link: 'levels link', paste: 'pasted line' };
function renderPlanLevels(fill) {
  const d = S.lvStatus, src = $('#pl-lv-src');
  if (!d) { src.textContent = 'Loading…'; return; }
  src.textContent = (d.count ? `${S.symbol}: ${d.count} levels${d.date ? ` for ${d.date}` : ''} from the ${LV_ORIGIN[d.origin] || d.origin}`
    + `${(d.origin === 'file' || d.origin === 'link') && d.where ? ` (${d.where})` : ''}.` : `${S.symbol}: no levels yet.`) + (d.error ? ` ${d.error}` : '');
  src.classList.toggle('bad', !!d.error);
  fillBox($('#pl-lv'), d.paste || '', fill);
  $('#pl-lv-msg').textContent = d.origin === 'file' || d.origin === 'link' ? 'A levels file or link wins over a pasted line.' : '';
}
async function savePlanLevels(text) {
  S.lvStatus = await api('PUT', `/api/amt/levels/${S.symbol}`, { text });
  delete $('#pl-lv').dataset.dirty;
  renderPlanLevels(true);
  if (text.trim() && !S.st.amt) { setStudy('amt', true); toast('AMT Toolkit turned on: it draws the daily levels'); }
}
$('#pl-lv').oninput = markDirty;
$('#pl-lv-save').onclick = async () => {
  const text = $('#pl-lv').value;
  try {
    await savePlanLevels(text);
    if (S.st.amt) toast(text.trim() ? `${S.symbol}: ${S.lvStatus.count} levels applied` : `${S.symbol}: pasted levels cleared`);
  } catch (e) { fail(e); }
};
$('#pl-lv-clear').onclick = async () => {
  $('#pl-lv').value = '';
  try { await savePlanLevels(''); toast(`${S.symbol}: pasted levels cleared`); } catch (e) { fail(e); }
};

function renderPlanIf(fill = true) {
  const d = S.ifData, box = $('#pl-if');
  // a box holding another symbol's block (the chart switched since) is replaced, edited or not; empty until this one's
  const other = !!box.dataset.sym && box.dataset.sym !== S.symbol;
  if ((d || other) && fillBox(box, d?.rows || '', fill || other)) box.dataset.sym = S.symbol;
  const sure = $('#pl-if-save').dataset.sure;   // Save armed for another symbol or other rows: back to plain Save
  if (sure && sure !== `${S.symbol}\n${box.value}`) ifSaveDisarm();
  if (!$('#pl-if-save').dataset.sure) $('#pl-if-msg').textContent = !d ? '' : `${biasParse(d.rows).length} bands${d.updated ? `, saved ${ax.full.format(d.updated)} ${zs(d.updated)}` : ''}${
    !ifThenOf() ? '' : ifThenOf().saved ? `. The replay shows the plan saved ${ax.full.format(ifThenOf().saved)} ${zs(ifThenOf().saved)}` : '. No plan is kept from before the replay\'s time, so the chart shows none'}`;
  $('#pl-if-alert').hidden = !S.instruments[S.symbol];   // alerts run on a live future's trades
}
$('#pl-if').oninput = markDirty;
// The rows' prices against the chart's: the middle of the bands' edges (an open end, 0 or 9999999, left out) more than
// 1.5 times off the symbol's last price is another market's plan (NQ's rows pasted on the ES chart, which Save would
// keep as ES's plan in place of its own). { mid, last, like }: like, the live future whose last price is within 20% of
// the middle (the shortest name: NQ before MNQ), else null; null when the prices fit or either is unknown.
function ifOtherPrices(text, sym) {
  const v = biasParse(text).flatMap((r) => [r.Low, r.High]).filter((x) => x > 0 && x < 1e6).sort((a, b) => a - b);
  const q = (s) => S.quotes?.[wlKey(s, S.instruments)]?.last;
  const last = q(sym) > 0 ? q(sym) : S.bars?.at(-1)?.c;
  if (!v.length || !(last > 0)) return null;
  const mid = v[v.length >> 1], off = (a, b) => Math.abs(Math.log(a / b));
  if (off(mid, last) < Math.log(1.5)) return null;
  const like = Object.keys(S.instruments || {}).filter((s) => s !== sym && q(s) > 0 && off(mid, q(s)) < Math.log(1.2))
    .sort((a, b) => a.length - b.length)[0] || null;
  return { mid, last, like };
}
// Save armed: the box's rows look like another market's. The next Save of the same rows on the same symbol saves them;
// an edit, another symbol or a save goes back to plain Save.
function ifSaveArm(o) {
  const btn = $('#pl-if-save'), msg = $('#pl-if-msg'), sym = S.symbol;
  const n = (x) => x.toLocaleString('en-US', { maximumFractionDigits: 2 });
  btn.dataset.sure = `${sym}\n${$('#pl-if').value}`;
  btn.textContent = `Save to ${sym} anyway`;
  msg.textContent = `These rows' prices (around ${n(o.mid)}) look like ${o.like ? `${o.like}'s` : "another market's"}, not ${sym}'s (${n(o.last)}). Saving here replaces ${sym}'s plan.${o.like ? ` Open ${o.like} to save them as ${o.like}'s.` : ''}`;
  msg.classList.add('bad');
  toast(`${sym}: these If/Then rows look like ${o.like ? `${o.like}'s` : "another market's"} prices. Not saved.`, 6000);
}
function ifSaveDisarm() {
  const btn = $('#pl-if-save');
  delete btn.dataset.sure;
  btn.textContent = 'Save';
  $('#pl-if-msg').classList.remove('bad');
}
$('#pl-if-save').onclick = async () => {
  const ta = $('#pl-if'), sure = $('#pl-if-save').dataset.sure === `${S.symbol}\n${ta.value}`;
  const off = !sure && ifOtherPrices(ta.value, S.symbol);
  if (off) { ifSaveArm(off); return; }
  if ($('#pl-if-save').dataset.sure) ifSaveDisarm();
  try {
    const plan = { rows: ta.value };
    const d = await api('PUT', `/api/ifthen/${S.symbol}`, plan);
    delete ta.dataset.dirty;
    S.ifData = { ...(S.ifData || {}), ...d };
    ifTake();
    toast(`If/Then saved for ${S.symbol}: ${biasParse(d.rows).length} bands`);
    if (!S.st.ifthen) setStudy('ifthen', true);
  } catch (e) { fail(e); }
  amtLayout();
  ifPrim.update();
  renderPlanIf(false);
  renderIfInfo();
};
$('#pl-if').addEventListener('input', () => { if ($('#pl-if-save').dataset.sure) { ifSaveDisarm(); renderPlanIf(false); } });
// alerts on this plan, as it changes. The alert reads the saved plan: a paste not saved yet is saved first (as Save),
// so the dialog lists the rows in the box; not saved (an error, shown), no dialog
$('#pl-if-alert').onclick = async () => {
  if ($('#pl-if').dataset.dirty) {
    await $('#pl-if-save').onclick();
    if ($('#pl-if').dataset.dirty) return;
  }
  openAlertDialog({ sym: S.symbol, src: 'ifthen' });
};

const LL_BOXES = ['#pl-ll-top', '#pl-ll-bot', '#pl-ll'];
// The range boxes take a price as the chart writes it: on a Treasury chart 32nds (110'165, 110'16.5, 110-165) or a
// plain number, as the levels box. A saved one shows in 32nds there when it is on the tick (110.515625: 110'165).
const LL_32 = /^[+-]?\d+['-]\d\d?(?:\.?\d)?$/;
function llRangeIn(text) {
  const t = text.trim().replace(/,/g, '');
  return t === '' ? 0 : bondTick(S.symbol) && LL_32.test(t) ? parse32(t) : Number(t);
}
function llRangeShown(p) {
  if (!p) return '';
  const t = inst().tick_size;
  return bondTick(S.symbol) && t && Math.abs(p / t - Math.round(p / t)) < 1e-9 ? px(p) : String(p);
}
function renderPlanLines(fill = true) {
  if (!indReady('lines')) return;
  const s = S.llSet, mode = bondTick(S.symbol) ? 'text' : 'decimal';   // a phone's keypad: 32nds need the apostrophe
  for (const q of ['#pl-ll-top', '#pl-ll-bot']) $(q).inputMode = mode;
  const who = indSym('lines');
  fillBox($('#pl-ll-top'), llRangeShown(s.RangeTop), fill, who);
  fillBox($('#pl-ll-bot'), llRangeShown(s.RangeBottom), fill, who);
  fillBox($('#pl-ll'), s.CustomLevels || '', fill, who);
  const n = levelLinesOf(s).length, both = llShared();
  $('#pl-ll-msg').textContent = [n ? `${n} lines` : '', both !== S.symbol ? `shared by ${both}` : ''].filter(Boolean).join(', ');
  renderLlLeft();
}
LL_BOXES.forEach((q) => { $(q).oninput = (e) => markDirty(e, indSym('lines')); });
$('#pl-ll-save').onclick = async () => {
  const top = llRangeIn($('#pl-ll-top').value), bot = llRangeIn($('#pl-ll-bot').value);
  if (!(top >= 0) || !(bot >= 0)) { toast('Range top and bottom: a price, or empty for none'); return; }
  try {
    await indPutSymbol('lines', { RangeTop: top, RangeBottom: bot, CustomLevels: $('#pl-ll').value });
    LL_BOXES.forEach((q) => delete $(q).dataset.dirty);
    renderPlanLines(true);
    toast(`Level Lines saved for ${S.symbol}`);
    if (!S.st.lines) setStudy('lines', true);
  } catch (e) { fail(e); }
};
// A micro's own levels from before it shared its full-size contract's, set aside as that one had its own (the server's
// ind_symbol_left): on both charts' Plan tab until dismissed, to copy what is still wanted.
function llLeft() {
  const full = indSym('lines');
  return Object.entries(S.ind.left?.lines || {}).find(([micro]) => indSym('lines', micro) === full) || null;
}
function renderLlLeft() {
  const el = $('#pl-ll-left'), x = llLeft();
  el.hidden = !x;
  if (!x) return;
  const [micro, v] = x, full = indSym('lines', micro);
  const range = [v.RangeTop ? `top ${llRangeShown(v.RangeTop)}` : '', v.RangeBottom ? `bottom ${llRangeShown(v.RangeBottom)}` : ''].filter(Boolean).join(', ');
  $('#pl-ll-left-what').textContent = `${micro} had levels of its own before it shared ${full}'s. They are not shown: copy what you want into the boxes above.`;
  $('#pl-ll-left-text').value = [range ? `Range ${range}` : '', v.CustomLevels || ''].filter(Boolean).join('\n');
}
$('#pl-ll-left-x').onclick = async () => {
  const x = llLeft();
  if (!x) return;
  try { S.ind.left = (await api('DELETE', `/api/indicators/lines/${x[0]}/left`)).left; } catch (e) { fail(e); return; }
  indCache();
  renderLlLeft();
};

// ---- the Indicators dialog (indicators.js): one adapter per indicator ---------------------------------------------
const setStudy = (k, on) => { if (replayBlocks(k)) return; S.st[k] = on; studiesChanged(k); };
const LVL_TEXT = { name: 'lvl_text', group: '2. Daily Levels', order: 9, label: 'Paste Levels Here', type: 'text',
  description: "This symbol's levels: the one-line paste (2026-09-30, pivot, prices...) or the Pivot Level / Resistance Levels / Support Levels block. Used when no levels file or link has levels. Also on the Plan tab." };
const IND_ORDER = ['amt', 'ifthen', 'lines', 'tpo', 'gap', 'hema', 'dsma', ...VP_KINDS];
const indOrder = () => IND_ORDER.flatMap((k) => (MULTI.includes(k) ? instKeys(k) : [k]));   // another of one after it
const IND_NOTES = {
  amt: 'Runs on the server for every device. All session fields are Central exchange time. The alert settings (the Alerts group, every Alert switch and the level zone width, marked with the symbol) are the symbol\'s: the same on every chart of it (one alert runner per symbol), while another symbol\'s charts keep theirs, also on Apply to all charts. The levels file is the same on every chart. Presets leave both as they are. The alerts follow their Alert switches only: a group\'s Enable switch only shows or hides it on this chart.',
  ifthen: "The block and the instrument label are this symbol's; the block is also on the Plan tab.",
  lines: "The range and the custom levels are this symbol's (a micro's are its full-size contract's: MES and ES share them, as NinjaTrader's Sharing mode); they are also on the Plan tab.",
  lines_n: "This one's range and custom levels are this chart's own, as NinjaTrader's Sharing mode Off: for extra lines on one chart only.",
  gap: 'How many days it scans is in the Studies menu (History). The alert switches (marked with the symbol) are the symbol\'s: the same on every chart of it (the server\'s gap alerts for it), while another symbol\'s charts keep theirs, also on Apply to all charts. The symbol\'s gap alerts take the RTH times, Use Instrument Hours and minimum gap size of the chart of it that last saved them or switched them on, never another symbol\'s. Presets leave the alert switches as they are.',
  hema: "The source can be Second, Minute, Day, Week, Month or Year bars, as NinjaTrader's time bars. A Second source is built from the stored trades and works on seconds, minute, hour and 1D charts.",
  dsma: "Daily bars from the 1-minute bars stored here (the last 1000, as NinjaTrader loads), one per CME trading day, or per regular session on an RTH chart. Plot widths are Line Width.",
  aavp: "Runs on the server from the 1-minute bars stored here, as far back as they go. Pin to visible edge keeps a long anchor's histogram on screen.",
  pvp: "Runs on the server from the 1-minute bars stored here. A line ends at the first bar that touches it after its period.",
  prof: 'Runs on the server from every trade stored here, up or down by the tick rule. Session times are in CT (ExchangeTemplate and Central), Eastern or UTC as picked, or the chart\'s own time zone (Chart: the clock\'s).',
};
const same = (x, y) => JSON.stringify(x ?? {}) === JSON.stringify(y ?? {});
const IF_INPUT = { name: 'InputSeries', group: 'Data Series', order: 0, label: 'Input series', type: 'choice', default: 'Close',
  description: "What Price source \"Input series\" reads, as NinjaTrader's Data Series > Input series: the bars as a price type (Close, Open, High, Low, Median, Typical, Weighted) or a line on this chart: an indicator's, a VWAP, an HTF EMA or a Daily SMA x4 plot. This chart's own: Apply to all charts leaves it." };
function indAdapter(key) {
  const whose = ` Saved for ${setWhere()} only; Apply to all charts puts them on every chart.`;
  if (key === 'amt') {
    const sch = [...(S.amtServer.schema || [])];
    const i = sch.findIndex((x) => x.group === LVL_TEXT.group && x.order > LVL_TEXT.order);
    sch.splice(i < 0 ? sch.length : i, 0, LVL_TEXT);
    const shared = amtShared(), server = () => amtStart();
    // the chart's settings over the starting ones; the shared ones (the symbol's alert settings, the levels file) as the
    // server has them now, so the draft holds only those changed here, and only those are sent (over the server's as
    // they are then)
    return {
      key, title: 'AMT Toolkit', version: S.amtServer.version, colorFormat: 'argb', note: `${IND_NOTES.amt}${whose}`,
      shown: () => !!S.st.amt, show: (on) => setStudy('amt', on),
      schema: () => sch, defaults: () => ({ ...(S.amtServer.defaults || {}), ...server() }),
      ntDefaults: () => S.amtServer.defaults || {}, overrides: () => amtOwn(), sharedNames: shared,
      symbolShared: amtBySymbol(), allNote: () => ` The alert settings go to every ${S.symbol} chart only: each symbol keeps its own.`,
      symbolNames: ['lvl_text'], perSymbol: () => ({ lvl_text: S.lvStatus?.paste ?? '' }), symbolDefault: () => '',
      async save(d, s) {
        const mine = pickSet(d, shared, false), all = pickSet(d, shared, true);
        if (Object.keys(all).length) {   // the alert settings (every chart of this symbol) or the levels file (every chart)
          await amtPatch(all);
          await loadAmtServer();
        }
        if (!same(mine, amtOwn())) {   // checked as the Toolkit does, then kept by the chart
          await api('POST', '/api/amt/settings/check', { ...pickSet(server(), shared, false), ...mine });
          tabSetSave('amt', mine);
        }
        if (s && s.lvl_text !== (S.lvStatus?.paste ?? '')) await savePlanLevels(s.lvl_text);
        else if ('LevelsFile' in d || 'LevelsFile' in server()) setTimeout(loadPlanLevels, 6000);   // read on the next check
      },
      async applyAll(d) {   // every chart: these become the starting settings, and no chart keeps its own
        // over the server's as they are now: the shared ones changed here only, the alert settings this symbol's
        await amtPatch(d);
        await loadAmtServer();
      },
    };
  }
  // another of a study ('pvp_2'): its kind's settings, its own on this chart; no Apply to all charts (the others' charts
  // have none of it), and unticked it goes (instRemove)
  const b = baseOf(key), inst = b !== key;
  const sc = S.ind.schema[b], shared = key === 'gap' ? GAP_SHARED : new Set();
  // If/Then's Input series (NinjaTrader's Data Series group): this app's own setting, its choices this chart's
  const local = key === 'ifthen' ? { InputSeries: 'Close' } : {};
  const inputRow = () => {
    const cur = tabSet().ifthen?.InputSeries, choices = ifInputChoices();
    return { ...IF_INPUT, choices: cur && !choices.includes(cur) ? [...choices, cur] : choices };
  };
  // Level Lines 2 and on: the range and levels are the chart's own settings, not the symbol's
  const symNames = b === 'lines' && inst ? [] : S.ind.per_symbol?.[b] || [], whoseSym = indSym(b);
  const a = {
    key, presetKey: b, title: `${sc.title.replace(/^Tatanka /, '')}${inst ? ` ${instNo(key)}` : ''}`, version: sc.version, colorFormat: 'hex',
    note: `${(b === 'lines' && inst ? IND_NOTES.lines_n : IND_NOTES[b]) || ''}${inst ? ` Saved for ${setWhere()} only.` : whose}`,
    shown: () => !!S.st[key], show: (on) => (inst && !on ? instRemove(key) : setStudy(key, on)),
    // the chart's settings sit on top of the starting ones (the server's): "default" here is what those say; Gap
    // Analysis' alert switches as the server's gap alerts for the chart's symbol have them, as the AMT Toolkit's
    schema: () => (key === 'ifthen' ? [inputRow(), ...sc.settings] : sc.settings),
    defaults: () => ({ ...indDefaults(b), ...local, ...(S.ind.overrides[b] || {}), ...(key === 'gap' ? gapShown() : {}) }),
    ntDefaults: () => ({ ...indDefaults(b), ...local }), overrides: () => pickSet(tabSet()[key], shared, false), sharedNames: shared,
    ...(key === 'gap' ? { symbolShared: shared, allNote: () => ` The alert switches go to every ${S.symbol} chart only, and only ${S.symbol}'s gap alerts take the RTH times and minimum gap size: each symbol keeps its own.` } : {}),
    ...(key === 'ifthen' ? { allNote: () => " Input series stays each chart's own: its choices are that chart's indicators." } : {}),
    symbolNames: symNames, symbolLabel: () => (b === 'lines' ? llShared() : S.symbol),
    perSymbol: () => ({ ...(S.ind.symbols[b]?.[whoseSym] || {}), ...(key === 'ifthen' ? { RowsBlock: S.ifData?.rows ?? '' } : {}) }),
    symbolDefault: (n) => (n === 'InstrumentLabel' ? S.symbol : n === 'RowsBlock' ? '' : indDefaults(b)[n]),
    async save(d, s) {
      // never the symbol's own as the chart's (a preset of Level Lines 2 loaded into the first one holds its levels)
      const mine = pickSet(pickSet(d, shared, false), new Set(symNames), false);
      if (!same(mine, a.overrides())) tabSetSave(key, mine);
      if (s) {   // only what changed, so an unchanged If/Then block keeps its saved time
        const cur = a.perSymbol(), ch = Object.fromEntries(Object.entries(s).filter(([k, v]) => !same(v, cur[k] ?? a.symbolDefault(k))));
        if (Object.keys(ch).length) await indPutSymbol(b, ch);
        if (key === 'lines') renderPlanLines(true);
      }
      if (key === 'gap') await gapAlertsFollow(S.gapSet, pickSet(d, shared, true));   // the chart's symbol's alerts
    },
    async applyAll(d) {   // every chart: these become the starting settings, and no chart keeps its own
      const full = { ...a.defaults(), ...d }, nt = indDefaults(key);
      // never the symbol's own, as save() (a preset of Level Lines 2 loaded into the first one holds its range and
      // levels): the server refuses them, and they would be taken for the starting ones below
      const put = Object.fromEntries(Object.entries(full).filter(([n, v]) => n in nt && !shared.has(n) && !symNames.includes(n) && !same(v, nt[n])));
      // HTF EMA 2 keeps what it shows: its settings are what differs from these. This chart's tabs now, before they
      // change (back as they were if the server refuses these); the other charts' and workspaces' with what this
      // returns (allCharts), once it took them
      const freeze = INST_RE.test(`${key}_2`) ? { nt, was: { ...nt, ...(S.ind.overrides[key] || {}) }, now: { ...nt, ...put } } : null;
      const undo = instFreeze(key, freeze);
      try { await indPut(key, put); } catch (e) { undo?.(); throw e; }
      // this app's own settings (If/Then's Input series) are no starting settings, and allCharts leaves each chart's as
      // saved (TK_CHART_ONLY): this chart's as the dialog shows it, applied or not, is saved first (none: back to Close)
      const only = new Set(Object.keys(local)), had = tabSet()[key] || {};
      if (only.size && !same(pickSet(d, only, true), pickSet(had, only, true))) tabSetSave(key, { ...pickSet(had, only, false), ...pickSet(d, only, true) });
      // as OK does, for this symbol's alerts (another's keep theirs); this tab's own may still be in S.gapSet until allCharts
      if (key === 'gap') await gapAlertsFollow(full, pickSet(d, shared, true));
      return freeze;
    },
  };
  if (inst) delete a.applyAll;
  return a;
}
const indDlg = createIndicatorsDialog({
  root: $('#ind-dlg'), local, toast, fail: (e) => fail(e), symbol: () => S.symbol, ask: (o) => ask(o),
  templates: () => templates,   // NinjaTrader's "Save as template", on every device (defined further down)
  adapters: () => [...indOrder().filter((k) => (k === 'amt' ? S.amtServer.schema : S.ind.schema[baseOf(k)])).map(indAdapter),
    ...vwKeys().filter((k) => S.st[k] || k in S.stHidden).map(vwAdapter),   // the chart's VWAPs
    ...orKeys().filter((k) => S.st[k] || k in S.stHidden).map(orAdapter),   // its opening ranges and session levels
    ...(S.st.fp !== 'off' || 'fp' in S.stHidden ? [fpAdapter()] : []),   // the footprint
    ...(S.st.lvidx || 'lvidx' in S.stHidden ? [ixAdapter()] : []),   // ES levels on SPX
    ...S.indCfg.map((c) => indStdAdapter(c.id)).filter(Boolean)],   // then the chart's standard indicators, each copy
  allCharts: (key, freeze) => (freeze?.std ? indsAllCharts(freeze) : freeze?.or ? orAllCharts(freeze) : freeze?.vw ? vwAllCharts(freeze)
    : studyAll(key, freeze)),
});
$('#ind-dlg .ind-left .hint').textContent = "The box shows or hides it on the chart. Settings are each chart's own (on every device): "
  + "the Tatanka indicators start at NinjaTrader's defaults, the others (EMA, RSI, MACD...) at this app's. Apply to all charts puts them on every chart.";
function openInd(key) {
  if (!/^(ind|vw):|^(fp|lvidx)$/.test(key || '') && !S.amtServer.schema && !indReady('tpo')) { toast('Settings are still loading'); return; }
  openSt(false);
  indDlg.open(true, key);
}
function showPlan(focus) {
  openSt(false);
  document.querySelector('.tabs button[data-tab="plan"]').click();
  if (focus) setTimeout(() => $(`#${focus}`)?.focus(), 60);
}
document.querySelectorAll('[data-ind]').forEach((b) => { b.onclick = () => openInd(b.dataset.ind || undefined); });
document.querySelectorAll('[data-plan]').forEach((b) => { b.onclick = () => showPlan(b.dataset.plan); });
$('#pl-all').onclick = () => openInd();
$('#amt-set-open').onclick = () => openInd('amt');


let rangeTimer = 0, rangeReq = 0;
function scheduleRange(delay = 400) { clearTimeout(rangeTimer); rangeTimer = setTimeout(fetchRange, delay); }
async function fetchRange() {
  const mode = S.st.right, n = S.bars.length;
  if (mode === 'off' || !n || S.ext) { S.rangeProfile = null; rangePrim.update(); return; }
  let q;
  if (mode === 'visible') {
    const r = chart.timeScale().getVisibleLogicalRange();
    if (!r) return;
    const i0 = Math.min(Math.max(Math.floor(r.from), 0), n - 1), i1 = Math.min(Math.max(Math.ceil(r.to), 0), n - 1);
    q = `start=${S.bars[i0].t}&end=${i1 + 1 < n ? S.bars[i1 + 1].t : Date.now() + 60000}&rth=${S.rth}`;   // RTH: not the nights between the sessions
  } else q = `sessions=${mode === 'c5' ? 5 : 20}`;
  if (S.replay) q += `&until=${Math.round(S.replay.at)}`;   // nothing traded after the replay clock
  const id = ++rangeReq, sym = S.symbol, view = studyView();
  try {
    const p = await api('GET', `/api/profile?symbol=${sym}&${q}`);
    if (id === rangeReq && view === studyView()) { S.rangeProfile = p && p.v ? p : null; rangePrim.update(); }
  } catch { /* keep the last one */ }
}
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { if (S.st.right === 'visible') scheduleRange(); });
setInterval(() => { if (S.st.right !== 'off' && document.visibilityState === 'visible') fetchRange(); }, 15000);

// Bar under the crosshair, with its delta and study values.
function barAt(time) {
  if (!S.bars.length) return null;
  if (isTime()) { const i = barIndexFrom(S.bars, time * 1000); return i >= 0 && S.bars[i].t === time * 1000 ? S.bars[i] : null; }
  return S.bars[time - S.bars[0].seq] || null;
}

function barIndexAt(time) {
  if (!S.bars.length) return -1;
  if (isTime()) { const i = barIndexFrom(S.bars, time * 1000); return i >= 0 && S.bars[i].t === time * 1000 ? i : -1; }
  const i = time - S.bars[0].seq;
  return i >= 0 && i < S.bars.length ? i : -1;
}

function toPoints(b) {
  const time = timeOf(b);
  if (!isTime()) S.seqTime.set(b.seq, b.t);
  const doji = b.c === b.o && !S.candlesHidden;   // NinjaTrader paints these in its doji color (when the candles show)
  return [doji ? { time, open: b.o, high: b.h, low: b.l, close: b.c, color: C.doji, wickColor: C.doji, borderColor: C.doji } : { time, open: b.o, high: b.h, low: b.l, close: b.c },
          { time, value: b.v, color: (b.c >= b.o ? C.up : C.down) + '66' }];
}

// Bars kept: past this the oldest go, from the chart too, so a bar's index stays the chart's. Older history scrolled
// back to raises it (S.barCap) up to OLDER_MAX, so the live bars don't take back what was asked for.
const BAR_CAP = 20000, OLDER_MAX = 60000;
function trimBars() {
  let cut = S.bars.length - S.barCap;
  // not the bars in view (older ones scrolled back to), unless far past the most a chart holds
  const r = chart.timeScale().getVisibleLogicalRange();
  if (r && S.bars.length < OLDER_MAX + BAR_CAP) cut = Math.min(cut, Math.floor(r.from) - OLDER_EDGE - 50);   // (past the edge that loads them again)
  if (cut <= 0) return;
  S.bars.splice(0, cut);
  if (S.older) Object.assign(S.older, { more: true, next: null });   // dropped from the left: there again to scroll back to
  barsRedraw(-cut);
}
// Every bar again, the view `shift` bars along (bars added or dropped at the left).
function barsRedraw(shift) {
  const r = chart.timeScale().getVisibleLogicalRange();
  if (shift) drawings.shift(shift);   // the measure tool's bars (by index) move with them
  S.seqTime.clear();
  const c = [], v = [];
  for (const b of S.bars) { const [cb, vb] = toPoints(b); c.push(cb); v.push(vb); }
  candles.setData(c);
  vol.setData(v);
  altSetData();
  setStudyData();
  indsUpdate(true);
  hemaDraw();
  dsmaDraw();
  for (const c of cmpLines) c.series.setData(cmpAlign(c));
  if (r) chart.timeScale().setVisibleLogicalRange({ from: r.from + shift, to: r.to + shift });
}

// ---- older history: scrolled or zoomed out to the first bar, the bars before it load (as TradingView's) ------------
// The server builds them as the chart's own (minute and longer bars from stored 1-minute bars; seconds and tick bars
// from stored trades; volume, range and Renko bars from trades, or 1-minute bars where none are stored). They are
// numbered on from the first bar down, so footprints, indicators and bar lookups keep their numbers. Past the stored
// minutes the server asks NinjaTrader for older ones (fetching): asked again when they are in ('older' message), or
// every few seconds meanwhile.
const OLDER_EDGE = 60;   // bars from the left edge of the view at which the next ones are asked for
const OLDER_NOTE = 'loading older bars…', OLDER_NT = 'loading older bars from NinjaTrader…', OLDER_POLL_MS = 3000;
function olderReset() {   // new bars: none older asked for yet (one on its way, or a go-to-date's loading, is dropped)
  if (S.older) clearTimeout(S.older.poll);
  S.older = { more: true, busy: false, waitUntil: 0, next: null, fetching: false, poll: 0, toldApprox: false, toldEnd: false,
    toldMax: false, until: null };
  S.barCap = BAR_CAP;
}
let olderTimer = 0;
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { clearTimeout(olderTimer); olderTimer = setTimeout(olderCheck, 120); });
const olderOn = () => !S.ext && !S.replay && !S.liveWait && S.bars.length && S.older?.more && S.instruments[S.symbol];
function olderCheck() {
  if (!olderOn() || S.older.busy || Date.now() < S.older.waitUntil) return;
  const r = chart.timeScale().getVisibleLogicalRange();
  if (!r || r.from > OLDER_EDGE) return;
  if (S.bars.length >= OLDER_MAX) { if (!S.older.toldMax) { S.older.toldMax = true; toast(`${OLDER_MAX.toLocaleString()} bars loaded: the most a chart holds. A longer timeframe goes further back.`); } return; }
  olderLoad(Math.ceil(r.to - r.from));
}
async function olderLoad(visible) {
  const o = S.older, all = S.bars, first = all[0], sym = S.symbol, spec = S.spec;
  // D/W/M bars read many minutes each: fewer a time
  const count = Math.min(5000, OLDER_MAX - all.length, Math.max(calSpec() ? 200 : 500, visible * 3));
  o.busy = true;
  clearTimeout(o.poll);
  loadNote(o.fetching ? OLDER_NT : OLDER_NOTE);
  try {
    // NinjaTrader asked for older minutes (the last answer): from the second bar, as the first (time bars: one that
    // doesn't restart at each session) can be only part of one, built from where the stored minutes began; it comes
    // again, whole, with the ones before it. After an answer with none (a long stretch with nothing stored): on from where
    // it got. have: tick, volume, range and Renko bars can open on one millisecond, the ones before the chart's sent too.
    const second = all[1], redo = !!(o.fetching && o.next == null && second && isTime());
    const before = o.next ?? (redo ? second.t : first.t), have = o.next == null ? all.findIndex((b) => b.t !== first.t) : 0;
    const q = new URLSearchParams({ symbol: sym, spec, before, count, rth: S.rth, have: have < 0 ? all.length : have });
    const d = await api('GET', `/api/older?${q}`, undefined, { timeout: 60_000 });
    if (o !== S.older || all !== S.bars || all[0] !== first) {   // another load (or a trim) meanwhile: asked again
      if (o === S.older) setTimeout(olderAgain, 0);   // (a trim: from the new first bar; a go-to-date goes on)
      return;
    }
    const got = redo ? d.bars.find((b) => b.t === first.t) : null;
    const again = got && ['o', 'h', 'l', 'c', 'v', 'bv', 'sv', 'n'].some((k) => got[k] !== first[k]) ? got : null;
    const bars = d.bars.filter((b) => b.t < first.t || (!redo && o.next == null && b.t === first.t));
    o.fetching = !!d.fetching;   // NinjaTrader is asked for older ones: asked again when they're in
    o.waiting = d.why === 'wait';   // it didn't answer: asked again when it does ('older')
    o.next = bars.length ? null : d.next ?? (redo && d.more && !d.fetching ? first.t : null);
    o.more = d.more && (d.fetching || bars.length > 0 || (o.next != null && o.next < before));   // never the same ask again
    if (again) Object.assign(first, again, { seq: first.seq });   // (drawn with them)
    if (bars.length) olderPrepend(bars);
    else if (again) barsRedraw(0);
    if (d.approx && bars.length) o.approxTo ??= bars.at(-1).t;   // the newest of them (export.js: a file with them says so)
    if (d.approx && !o.toldApprox) { o.toldApprox = true; toast(`Some older ${spec} bars are built from 1-minute bars: no trades are stored for those days`); }
    if (!d.more && !o.toldEnd) {
      o.toldEnd = true;
      toast(d.why === 'limit' ? `${sym} ${specLabel(spec)}: that's as far back as NinjaTrader's history goes`
        : d.why === 'wait' ? `${sym}: NinjaTrader didn't send older history; it's asked again in a few minutes`
          : `${sym} ${specLabel(spec)}: all the stored history is loaded`);
    }
  } catch (e) {
    if (o === S.older) o.waitUntil = Date.now() + 15_000;   // not again at once (the server stopped, a slow PC)
    console.warn('older bars', e);
  } finally {
    o.busy = false;
    if ((S.loadNote === OLDER_NOTE || S.loadNote === OLDER_NT) && !(o === S.older && o.fetching)) loadNote('');
    else if (o === S.older && o.fetching) loadNote(OLDER_NT);
  }
  if (o !== S.older) return;
  if (o.fetching) o.poll = setTimeout(olderAgain, OLDER_POLL_MS);   // NinjaTrader's on its way: asked again in a while
  else olderAgain();   // still at the edge: on back
}
function olderAgain() {
  const o = S.older;
  if (!o || o.busy) return;
  clearTimeout(o.poll);
  if (o.until) olderUntilStep(); else olderCheck();
  if (o.fetching && !o.busy && S.loadNote === OLDER_NT) loadNote('');   // scrolled away meanwhile: not asked now
}
function olderPrepend(bars) {
  let seq = S.bars[0].seq - bars.length;
  for (const b of bars) b.seq = seq++;
  S.bars.splice(0, 0, ...bars);
  S.barCap = Math.min(OLDER_MAX, Math.max(S.barCap, S.bars.length + BAR_CAP / 4));   // room for live bars before a trim
  barsRedraw(bars.length);
  cmpLines.forEach(cmpOlder);   // the compared symbols' lines back as far
  hemaRequest();   // these read from the first bar on
  dsmaRequest();
  if (S.st.gap && gapSeconds()) gapRequest();
  fillsSchedule(300);
  drawings.update();
  if (anchorMs() != null) drawAvwap();
  legend(S.lastBar);
}
// Go to a moment older than the bars loaded: loads back until reached() (the first bar is at or before it), then
// done(); fail() if the stored history doesn't reach that far (or the chart changes meanwhile).
function olderUntil(reached, done, fail) {
  if (reached()) { done(); return; }
  if (!olderOn() || S.bars.length >= OLDER_MAX) { fail(); return; }
  Object.assign(S.older, { until: reached, done, fail });   // in place of one asked for before
  if (!S.older.busy) olderUntilStep();
}
function olderUntilStep() {
  const o = S.older, { until: reached, done, fail } = o;
  if (reached() || !o.more || S.bars.length >= OLDER_MAX || Date.now() < o.waitUntil) {
    o.until = o.done = o.fail = null;
    if (reached()) done(); else fail();
    return;
  }
  olderLoad(1000);
}

function applyHistory(m) {
  $('#splash').classList.add('gone');   // first chart in: the loading screen fades
  // trade dates and session breaks on this chart's exchange's clock; D/W/M bars are stamped the app's way, at the
  // 17:00 CT open before their day (a free-data chart's too), so theirs on that clock
  setSessionClock(calSpec() ? TZ_EXCHANGE : exch().tz, calSpec() ? '17:00' : exch().day);
  setSessionHolidays(S.ext ? null : S.holidays, inst().calendar || 'equity');   // and CME's holiday halts (the pivots' days)
  cmpClear();   // their points sit on the old bars: gone before the new ones, so the view is the new bars'
  S.kind = m.kind;
  S.seqTime.clear();
  const c = [], v = [];
  for (const b of m.bars) { const [cb, vb] = toPoints(b); c.push(cb); v.push(vb); }
  vol.setData([]);   // the old bars' volume goes first: kept while the new candles land, it can trip the chart up
  candles.setData(c);
  vol.setData(v);
  S.bars = m.bars.slice();
  olderReset();
  S.liveWait = false;   // these are the bars fpFetch asks for
  altSetData();
  S.fp.clear();
  fpSchedule(300);
  setStudyData();
  indsUpdate(true);
  hemaClear();
  hemaDraw();
  hemaRequest();
  S.dsma = null;
  S.dsmaLive.clear();   // a new load: NinjaTrader's historical bars, none of them live
  dsmaDraw();
  dsmaRequest();
  if (S.st.gap && gapSeconds()) gapRequest(true);   // over these bars, from the first
  renderIfInfo();
  scheduleRange(0);
  S.lastBar = m.bars.at(-1) || null;
  vpLiveTick();   // AAVP's and PVP's plots on the last bar at load (an answer that came while the old bars were shown)
  priceLineLayout();
  if (bigOn()) bigSchedule(300);
  fillsSchedule(300);
  const scaleKey = viewKey(), want = S.viewWant;
  S.loadedKey = scaleKey;
  S.loadedSym = S.symbol;   // whose bars the chart shows (subscribe())
  viewLoad();
  // scrolled back into older history before (a reconnect, a gap fill's reload, another tab and back): loaded back to it
  // (the view not if it was moved meanwhile: scrolled, zoomed, a go-to-date); and back to an anchored VWAP's anchor,
  // so it starts there, not at the first bar loaded
  const backView = want?.t != null && want.key === scaleKey && S.bars.length && want.t < S.bars[0].t ? want.t : null;
  const anchor = anchorMs(), akey = `${S.symbol}|${S.spec}|${S.rth}|${anchor}`;
  const backAnchor = anchor != null && S.bars.length && anchor < S.bars[0].t && avwapReach(anchor, akey) ? anchor : null;
  if (backView != null || backAnchor != null) {
    const to = Math.min(backView ?? Infinity, backAnchor ?? Infinity);
    const atEnd = () => { const r = chart.timeScale().getVisibleLogicalRange(); return !!r && r.to >= S.bars.length - 2; };
    olderUntil(() => S.bars[0].t <= to, () => { if (backView != null && atEnd()) viewApply(want); if (backAnchor != null) drawAvwap(); },
      () => avwapMissed(backAnchor, akey));
  }
  if (S.goTo) { const go = S.goTo; S.goTo = null; if (go.sym === S.symbol) goToTime(go.ms); }   // a journal trade on another symbol
  if (ax.pick === 'exchange' && exch().tz !== ax.zone) setChartZone('exchange', false);   // another exchange's clock
  cmpLoad();
  ixSync();   // ES levels on SPX: its days, from the first bar
  loadNote('');   // loaded: the legend says the source
  header();
}
// A load's view: the tab's from before (S.viewWant), else the latest 150 bars. Not while the chart has no width (a
// phone's panel page): a range set then put the bars the library's least 0.5 px apart, shown so once the chart had its
// width, and saved so. It waits, S.viewWant kept (nothing saves over it), until the chart has a width.
function viewLoad() {
  const want = S.viewWant, scaleKey = S.loadedKey;
  S.viewHeld = !chart.timeScale().width();
  if (S.viewHeld) return;
  S.viewWant = null;
  if (viewApply(want)) S.scaleKey = scaleKey;   // the tab's view from before (or the same bars again: as they were)
  else {
    const ro = chart.timeScale().options().rightOffset;
    chart.timeScale().setVisibleLogicalRange(amtRoomSet = latestRange(S.bars.length, ro));   // not a zoom
    if (S.lock) applyLock(true);   // a locked ratio centres on the new bars
    if (scaleKey !== S.scaleKey) {   // another symbol or bar type: a fixed price range from before would show nothing
      if (S.scaleKey && !S.lock && !PS().options().autoScale) setAuto(true);
      S.scaleKey = scaleKey;
    }
  }
}
chart.timeScale().subscribeSizeChange((w) => {
  if (!(w > 0 && S.viewHeld && S.loadedKey === viewKey())) return;
  viewLoad();
  if (S.goTo?.sym === S.symbol) { const ms = S.goTo.ms; S.goTo = null; goToTime(ms); }   // a journal trade picked meanwhile
});
// The chart's bars, gone: while another symbol's bars (a free-data chart's other timeframe or session) are on their
// way, and when they don't come. The tab's view to restore (S.viewWant) stays for them.
function barsClear() {
  cmpClear();
  S.seqTime.clear();
  vol.setData([]);
  candles.setData([]);
  S.bars = [];
  olderReset();
  S.lastBar = null;
  S.loadedKey = S.loadedSym = '';
  altSetData();
  S.fp.clear();
  setStudyData();
  indsUpdate(true);
  hemaClear();
  hemaDraw();
  S.dsma = null;
  S.dsmaLive.clear();
  dsmaDraw();
  priceLineLayout();
  header();
}
// What the chart is waiting for, or why it has no bars: after the legend's name (which every legend() keeps), and
// `over` the chart while it has no bars.
function loadNote(note, over = note) {
  S.loadNote = note;
  const el = $('#chart-msg');
  el.textContent = note && !S.bars.length ? over : '';
  el.hidden = !el.textContent;
  legend(S.lastBar);
}

function applyBars(m) {
  let closed = false;
  const was = S.bars[S.bars.length - 1]?.seq;   // the forming bar before this message
  for (const b of m.bars) {
    const [cb, vb] = toPoints(b);
    try { candles.update(cb); vol.update(vb); if (altSeries && altSeries._style !== 'ha') altSeries.update(altPoint(b)); updateStudyBar(b); } catch (e) { console.warn('bar update', e); }
    const last = S.bars[S.bars.length - 1];
    let at = S.bars.length;
    if (!last || b.seq > last.seq) { S.bars.push(b); if (last) closed = true; }
    else { const i = S.bars.length - 1 - (last.seq - b.seq); if (i >= 0) S.bars[i] = b; if (i < S.bars.length - 1) S.indDirty = true; at = i; }
    if (altSeries?._style === 'ha' && at >= 0) { try { altSeries.update(haPoint(at)); } catch { altSetData(); } }
    S.lastBar = b;
  }
  if (S.cs.plAuto && S.cs.plOpacity < 100) priceLineLayout();   // the bar turned: the line's color with it
  if (S.bars.length > S.barCap + 1000) trimBars();
  if (anchorMs() != null) drawAvwap(true);
  indsUpdate();
  if (closed && S.st.tpo) tpoRequest();
  if (closed && S.st.fp !== 'off' && S.bars.length > 1) {   // every bar the message closed: one print can close several
    for (let i = S.bars.length - 2; i >= 0 && S.bars[i].seq >= was; i--) S.fp.delete(S.bars[i].seq);
    fpSchedule();
  }
  if (S.st.gap && S.gaps) { gapCatchUp(); gapPrim.update(); }
  if (closed && S.st.gap) gapRequest();
  hemaTick(closed);
  dsmaTick(closed);
  vpLiveTick();
  if (S.st.ifthen && S.ifRows.length) {   // OnEachTick: the active band follows the price
    ifPrim.update();
    renderIfInfo();
    if (closed && (S.replay ? ifStale() : Date.now() - ifFetched > 300_000)) ifRequest();   // the daily ATR rolls once a day
  }
  cmpTail();
  if (closed && S.st.lvidx) ixSync();   // a new bar: the day still to open moves onto it at its open
  if (!S.hovering) legend(S.lastBar);
  header();
}

// A clock where TradingView has it: left of % log auto at the time axis' end, on a phone and a desktop, in the chart's
// time zone, to the second. Click it for the zone (as TradingView's): the time axis, crosshair and clock follow it.
function clockTick() {
  $('#clock-t').textContent = ax.clock.format(Date.now());
  setTimeout(clockTick, 1005 - (Date.now() % 1000));   // just after each second turns
}
clockTick();
const tzOffset = (zone) => {   // "UTC-5", "UTC+5:30" now
  const m = Math.round((wallClock(zone)(Date.now()) - Date.now()) / 60e3), a = Math.abs(m);
  return `UTC${m < 0 ? '-' : '+'}${Math.floor(a / 60)}${a % 60 ? `:${String(a % 60).padStart(2, '0')}` : ''}`;
};
function clockLabel() {
  $('#clock .tz').textContent = ` ${ax.short}`;
  $('#clock').title = `Time zone: ${ax.pick === 'local' ? 'local, ' : ax.pick === 'exchange' ? "the chart's exchange, " : ''}${ax.zone.replace(/_/g, ' ')} (${tzOffset(ax.zone)}). Click to change.`;
}
clockLabel();
function tzMenu(open) {
  const m = $('#tz-menu');
  m.hidden = !open;
  if (!open) return;
  const rows = TZ_CHOICES.map(([v, name]) => {
    const zone = tzZone(v), b = document.createElement('button');
    b.type = 'button';
    b.dataset.v = v;
    b.className = v === ax.pick ? 'on' : '';
    const n = document.createElement('span'), o = document.createElement('small');
    n.textContent = v === 'local' ? `Local (${zone.replace(/_/g, ' ')})` : v === 'exchange' ? `Exchange (${tzCity(zone)})` : name;
    o.textContent = tzOffset(zone);
    b.append(n, o);
    return b;
  });
  m.replaceChildren(...rows);
  const r = $('#clock').getBoundingClientRect();
  Object.assign(m.style, { right: `${Math.max(6, innerWidth - r.right)}px`, bottom: `${innerHeight - r.top + 6}px`, maxHeight: `${Math.max(160, r.top - 12)}px` });
  m.querySelector('.on')?.scrollIntoView({ block: 'nearest' });
}
function setChartZone(v, store = true) {
  if (store) local.set('timeZone', v);   // kept in the workspace: every device and chart frame follows
  axZone(v);
  clockLabel();
  $('#clock-t').textContent = ax.clock.format(Date.now());
  renderAlerts(); renderEvents(); calRender(); zoneTexts(); renderRth(); renderPlanIf(false); drawLevels(); replayUi();   // their times too
  for (const k of vpKeys()) if (S.st[k] && baseOf(k) === 'prof' && S.vpSet[k]?.SessionTimeZone === 'Chart') vpRequest(k, true);   // its window is in this zone
  if (anchorMs() != null) drawAvwap();
  if (tapeOpen()) tapeLoad();
  if (typeof journalLoad === 'function' && journalOpen()) journalLoad();
  drawings.update();
  chart.applyOptions({ timeScale: { tickMarkFormatter: (t, k) => axTick(t, k) }, localization: { timeFormatter: (t) => axTime(t) } });   // new: labels drawn again
  if (!isTime() || !S.bars.length) return;
  // The library weighs the axis' points (where a day starts) only when they change: once more with a blank point
  // before the first bar, then as it was.
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), pts = S.bars.map((b) => toPoints(b)[0]);
  candles.setData([{ time: pts[0].time - 1 }, ...pts]);
  candles.setData(pts);
  if (r) ts.setVisibleLogicalRange(r);
}
// A clock change (DST) here or at the exchange while the page is open: the zone's name and the hours shown in it again.
const zoneShift = () => { const t = Date.now(); return `${ax.zone}|${zs(t)}|${ax.wall(t) - ctWall(t)}`; };
let zoneWas = zoneShift();
setInterval(() => { const z = zoneShift(); if (z !== zoneWas) { zoneWas = z; setChartZone(ax.pick, false); } }, 60e3);
$('#clock').onclick = (e) => { e.stopPropagation(); tzMenu($('#tz-menu').hidden); };
$('#tz-menu').onclick = (e) => {
  const b = e.target.closest('button[data-v]');
  if (!b) return;
  tzMenu(false);
  if (b.dataset.v !== ax.pick) setChartZone(b.dataset.v);
};
document.addEventListener('pointerdown', (e) => { if (!$('#tz-menu').hidden && !e.target.closest('#tz-menu, #clock')) tzMenu(false); }, true);
window.addEventListener('storage', (e) => { if (e.key === 'timeZone' && (e.newValue || 'local') !== ax.pick) setChartZone(e.newValue || 'local', false); });   // another chart frame
function legend(b) {
  const el = $('#legend');
  const sp = `${specLabel(S.spec)}${S.rth && (!S.ext || exch().rth) ? ' RTH' : ''}${S.ext?.source ? (S.ext.source === 'formula' ? ' · formula' : extSeries() ? ` · ${S.ext.source.toUpperCase()}` : S.ext.source === 'alpaca' ? ' · real time' : S.ext.source === 'ibkr' ? (S.ext.feed === 'live' ? ' · IBKR real time' : ' · IBKR delayed') : ' · delayed') : ''}`;
  legendStudies(b);
  el.textContent = `${S.replay ? 'REPLAY  ' : ''}${S.symbol} ${sp}${S.loadNote ? ` · ${S.loadNote}` : ''}`;   // just what the chart is: no O H L C V Δ line
  dataWindow(b);
  cmpLegend();
}
// The data window (Chart settings, or the chart's menu): the bar under the crosshair (else the last): open, high, low,
// close, its change from the bar before, range, volume and delta, under the legend's first line.
const shortNum = (n) => (Math.abs(n) >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : Math.abs(n) >= 1e4 ? `${(n / 1e3).toFixed(1)}K` : String(Math.round(n)));
function dataWindow(b) {
  const el = $('#dwin');
  el.hidden = !S.cs.dataWin || !b;
  if (el.hidden) return;
  const i = S.bars[S.hoverIdx] === b ? S.hoverIdx : barIndexTo(S.bars, b.t), prev = S.bars[i - 1];
  const chg = prev ? b.c - prev.c : null, dir = chg > 0 ? 'up' : chg < 0 ? 'down' : '';
  const cells = [['O', px(b.o)], ['H', px(b.h)], ['L', px(b.l)], ['C', px(b.c), dir],
    ...(chg == null ? [] : [['', `${chg > 0 ? '+' : ''}${px(chg)} (${chg > 0 ? '+' : ''}${(chg / Math.abs(prev.c) * 100).toFixed(2)}%)`, dir]]),
    ['R', px(b.h - b.l)], ...(b.v ? [['V', shortNum(b.v)]] : []), ...(b.d != null && !S.ext ? [['Δ', `${b.d > 0 ? '+' : ''}${shortNum(b.d)}`, b.d > 0 ? 'up' : b.d < 0 ? 'down' : '']] : []),
    ...(i >= 0 && !S.ext ? [...vwDataCells(i), ...avDataCells(i), ...orDataCells(i), ...vpDataCells(i)] : []), ...(i >= 0 && S.ext ? ixDataCells(i) : []),
    ...(i >= 0 && S.inds?.length ? indDataCells(i) : [])];
  el.replaceChildren(...cells.map(([k, v, c, color, sep]) => {
    const s = document.createElement('span');
    if (sep) s.className = 'dw-pane';
    if (k) { const ki = document.createElement('i'); ki.textContent = k; s.append(ki); }
    const vv = document.createElement('b'); vv.textContent = v; if (c) vv.className = c;
    if (color) vv.style.color = color;
    s.append(vv);
    return s;
  }));
}

// The standard indicators' values at bar i for the data window, pane by pane as the chart has them, from the top (the
// price pane in its place; each other pane's first cell marked: dw-pane), its copies in their header's order; each
// copy's name and first line's value, then its other lines' with their names, each in its line's color. Hidden ones
// are left out.
function indDataCells(i) {
  const out = [], lib = (x) => x.at.lib ?? x.at.pane, list = S.inds.filter((x) => x?.at && !x.c.hidden).sort((a, b) => lib(a) - lib(b) || a.at.k - b.at.k);
  let pane = pp();   // the last one's
  for (const x of list) {
    const v = x.vals[i], parts = v ? indValueParts(x, v, x.vals[i - 1], true) : [];
    if (!parts.length) continue;
    out.push([indTitle(x.c), parts[0][0], '', parts[0][1], lib(x) !== pane], ...parts.slice(1).map(([t, col, label]) => [label, t, '', col]));
    pane = lib(x);
  }
  return out;
}

// ---- the studies in the legend, as TradingView's: a row each with its values (at the bar under the crosshair).
// Hovering a row (tapping it on a phone) shows its eye and ⚙ settings; double-click opens the settings; right-click
// (a long press on a phone) has Remove; ▴ folds the rows away. ----------------------------------------------------
let lgOpen = local.get('legendOpen', window.innerWidth < 760 ? '0' : '1') === '1', lgSig = '';
function legendRows(b) {
  const at = (vals) => vals[S.hoverIdx >= 0 && S.hoverIdx < vals.length ? S.hoverIdx : vals.length - 1];
  const rows = [];
  for (const it of stCat()) {
    if (it.ind || it.cs) continue;   // indicators: a row per one added, below; the price line is the chart's
    if (it.anchor) { rows.push(...avLegendRows()); continue; }
    if (it.key in S.stHidden) { rows.push({ id: it.id, text: it.name, hidden: true }); continue; }
    if (!stOn(it)) continue;
    if (isVw(it.id)) { rows.push(vwLegendRow(it.id)); continue; }
    if (isOr(it.id)) { rows.push(orLegendRow(it.id)); continue; }
    if (it.id === 'lvidx') { rows.push(ixLegendRow()); continue; }
    let text = it.name, color = '';
    if (baseOf(it.id) === 'hema') {
      const vals = hemaOf(it.id).vals, v = vals.length ? at(vals) : NaN;
      text = `${hemaTitle(it.id)}${Number.isFinite(v) ? ` ${pxTick(v)}` : ''}`;
      color = hemaStyle(it.id).color;
    }
    else if (it.id === 'dsma') {   // each plot's value in its color, as the data box has them
      const p = dsmaPeriods();
      rows.push({ id: it.id, text: 'Tatanka Daily SMA x4', eye: true, parts: [[`Tatanka Daily SMA x4 ${p.join(' ')}`, ''],
        ...S.dsmaVals.map((vals, i) => { const v = at(vals); return [` ${Number.isFinite(v) ? pxTick(v) : '–'}`, dsmaStyle(i).color]; })] });
      continue;
    }
    else if (VP_KINDS.includes(baseOf(it.id))) { const st = vpBase(it.id); if (st) text = vpTitle(st); }
    else if (TATANKA_SET.includes(it.id)) text = `Tatanka ${it.name.replace(/^Tatanka /, '')}`;
    rows.push({ id: it.id, text, color });
  }
  return [...rows, ...indLegendRows()];
}
// The standard indicators' rows on the price pane (one in an indicator pane has its pane's header: paneHds), a
// free-data chart's too; tip: a Wait-off copy's forming bar estimated (htfNote), in the row's tooltip.
function indLegendRows() {
  const rows = [];
  S.inds.forEach((x) => {
    if (x.at ? x.at.pane > 0 : IND_DEFS[x.c.type].pane === true) return;
    const n = S.hoverIdx >= 0 && S.hoverIdx < x.vals.length ? S.hoverIdx : x.vals.length - 1, v = x.vals[n] || [];
    const parts = indValueParts(x, v, x.vals[n - 1]), id = `ind:${x.c.id}`, why = indMore('why', x.c.tf ? htfWhy(x.c) : '', x, v), tip = htfNote(x.c);
    if (x.c.hidden) rows.push({ id, text: `${indTitle(x.c)} `, color: x.color, hidden: true, eye: true });
    else if (why) rows.push({ id, text: `${indTitle(x.c)} ${why}`, eye: true, parts: [[indTitle(x.c), x.color], [` ${why}`, C.dim]] });   // (drawn: none)
    else if (IND_DEFS[x.c.type].lines.length < 2) rows.push({ id, text: `${indTitle(x.c)} ${parts[0]?.[0] ?? '–'}`, color: parts[0]?.[1] || x.color, eye: true, tip });
    else rows.push({ id, text: indTitle(x.c), eye: true, tip, parts: [[indTitle(x.c), ''], ...parts.map(([t, c]) => [` ${t}`, c])] });
  });
  return rows;
}
// A VWAP: its name and value in its line's color, then each band's that is on in its own (at the crosshair).
function vwLegendRow(key) {
  const i = S.hoverIdx >= 0 && S.hoverIdx < S.bars.length ? S.hoverIdx : S.bars.length - 1, name = vwName(key);
  const [[, v, color], ...bands] = vwValues(key, i);
  if (v == null) return { id: key, text: name, eye: true, parts: [[name, color]] };   // (RTH, outside its hours)
  return { id: key, text: name, eye: true, parts: [[`${name} ${px(v)}`, color], ...bands.map(([, x, c]) => [` ${x == null ? '–' : px(x)}`, c])] };
}
// Each anchored VWAP: its name, then its VWAP's and shown bands' values at the crosshair, each in its line's color.
function avLegendRows() {
  const i = S.hoverIdx >= 0 && S.hoverIdx < S.bars.length ? S.hoverIdx : S.bars.length - 1;
  return avShown().map((a) => (a.hidden ? { id: `av:${a.id}`, text: avName(a), hidden: true }
    : { id: `av:${a.id}`, text: avName(a), parts: [[avName(a), ''], ...avValues(a, i).map(([, v, c]) => [` ${v == null ? '–' : px(v)}`, c])] }));
}
function legendStudies(b) {
  // a free-data chart: ES levels on SPX's row alone (the others need this app's own trades)
  const box = $('#legend-st'), rows = S.ext ? [...ixLegendRows(), ...indLegendRows()] : legendRows(b);
  const sig = `${lgOpen}|${rows.map((r) => `${r.id}${r.hidden ? '-' : ''}${r.tip ? '~' : ''}`).join(',')}`;
  if (sig !== lgSig) {   // which studies changed: the rows again; else only their values
    lgSig = sig;
    const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
    const kids = lgOpen ? rows.map((r) => {
      const row = el('div', { className: `lg-row${r.hidden ? ' off' : ''}` }), set = el('button', { type: 'button', className: 'lg-b', textContent: '⚙', title: 'Settings' });
      const eye = el('button', { type: 'button', className: 'lg-b lg-eye', title: r.hidden ? 'Show' : 'Hide (stays on the chart\'s list)', innerHTML: EYE_SVG(r.hidden) });
      const t = el('span', { className: 'lg-t' });
      row.dataset.id = r.id;
      row.title = `${r.tip ? `${r.tip}\n\n` : ''}Right-click (a long press on a phone) for more, including Remove`;
      set.onclick = (e) => { e.stopPropagation(); legendSettings(r.id); };
      eye.onclick = (e) => { e.stopPropagation(); hideStudy(r.id, !r.hidden); };
      row.onclick = () => { if (!matchMedia('(hover: hover)').matches) { const on = !row.classList.contains('sel'); box.querySelectorAll('.lg-row.sel').forEach((x) => x.classList.remove('sel')); row.classList.toggle('sel', on); } };
      row.ondblclick = () => { if (matchMedia('(hover: hover)').matches) legendSettings(r.id); };   // a phone: a quick second tap is not this
      row.append(t, el('span', { className: 'lg-bs' }));
      if (r.eye !== false) row.lastChild.append(eye);
      row.lastChild.append(set);
      {   // its ⋯: a standard indicator's menu (where it draws: a pane of its own, its scale), a study's (the price pane's)
        const ind = r.id.startsWith('ind:'), c = ind ? indById(r.id.slice(4)) : null;
        const more = el('button', { type: 'button', className: 'lg-b', textContent: '⋯', title: ind ? 'More: move to a pane, its scale, Remove' : 'More: the price pane, Remove' });
        more.setAttribute('aria-label', `More for ${c ? indTitle(c) : r.text.trim()}`);
        more.setAttribute('aria-haspopup', 'menu');
        more.onclick = (e) => { e.stopPropagation(); menuAt(more, studyMenu(r.id, !!r.hidden), e); };
        row.lastChild.append(more);
      }
      // reached with Tab (its buttons show then): Enter opens its menu, Shift+↑ / Shift+↓ the price pane up or down
      row.tabIndex = 0;
      row.setAttribute('aria-label', `${r.text.trim()}: Enter for its menu`);
      row.onkeydown = (e) => {
        if (e.target === row && e.key === 'Enter') { e.preventDefault(); menuAt(row.querySelector('.lg-b[aria-haspopup="menu"]') || row, studyMenu(r.id, !!r.hidden), { detail: 0 }); return; }
        if (!e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') || !pricePaneItems().length) return;
        e.preventDefault();
        e.stopPropagation();
        pricePaneMove(e.key === 'ArrowUp' ? -1 : 1);
      };
      return row;
    }) : [];
    if (rows.length) {
      const fold = el('button', { type: 'button', className: 'lg-fold', textContent: lgOpen ? '▴' : `▾ ${rows.length} ${rows.length === 1 ? 'study' : 'studies'}`,
        title: lgOpen ? 'Hide the studies in the legend' : 'Show the studies in the legend' });
      fold.onclick = () => { lgOpen = !lgOpen; local.set('legendOpen', lgOpen ? '1' : '0'); legendStudies(S.lastBar); };
      kids.push(fold);
    }
    box.replaceChildren(...kids);
  }
  if (!lgOpen) return;
  rows.forEach((r, i) => {
    const t = box.children[i]?.firstChild;
    if (!t) return;
    if (r.parts) {   // several values, each in its plot's color
      const sig = JSON.stringify(r.parts);
      if (t.dataset.parts !== sig) {
        t.dataset.parts = sig;
        t.replaceChildren(...r.parts.map(([x, c]) => { const sp = document.createElement('span'); sp.textContent = x; if (c) sp.style.color = c; return sp; }));
      }
      return;
    }
    delete t.dataset.parts;
    if (t.textContent !== r.text) t.textContent = r.text;
    t.style.color = r.color || '';
  });
}
function legendSettings(id) {
  if (id.startsWith('ind:')) { indOpenSettings(id.slice(4)); return; }
  if (isVw(id)) { openInd(`vw:${id}`); return; }
  if (isOr(id)) { openInd(`or:${id}`); return; }
  if (id === 'lvidx') { openInd('lvidx'); return; }
  if (id.startsWith('av:')) { avOpen = id.slice(3); stOpen = 'avwap'; openSt(true); }
  else if (indOrder().includes(id) && (id === 'amt' ? S.amtServer.schema : indReady(baseOf(id)))) openInd(id);
  else if (stItem(id)?.panel) { stOpen = id; openSt(true); }
  else { openSt(true); }
  $('#st-list .st-row.open')?.scrollIntoView({ block: 'nearest' });
}
onMenuPress($('#pane-hds'), '.pane-hd', (row, x, y) => showMenu(x, y, indMenu(row.dataset.id)));
onMenuPress($('#legend-st'), '.lg-row', (row, x, y) => showMenu(x, y, studyMenu(row.dataset.id, row.classList.contains('off'))));
// A legend row's menu (right-click, a long press, its ⋯): a standard indicator's (indMenu, with Add alert), else a
// Tatanka study's: Settings, Hide or Show, Add alert where it has them, the price pane's place and size (it draws on
// the bars, so it goes with them: pricePaneItems), Remove.
function studyMenu(id, off) {
  if (id.startsWith('ind:')) return indMenu(id.slice(4));
  const it = stItem(id), pane = pricePaneItems();
  return [
    { label: 'Settings…', fn: () => legendSettings(id) },
    ...(it?.anchor ? [] : [{ label: off ? 'Show' : 'Hide', fn: () => hideStudy(id, !off) }]),
    ...(isVw(id) && S.instruments[S.symbol] ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: vwStudy(id), vw: id }) }] : []),
    ...(isOr(id) && S.instruments[S.symbol] ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: 'orng', or: id }) }] : []),
    ...(id === 'lvidx' && ixHere() ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: 'lvidx' }) }] : []),
    ...((id === 'fp' || id === 'big') && flowOn() && S.instruments[S.symbol] ? [{ label: 'Add alert…', fn: () => openAlertDialog({ src: id === 'fp' ? 'f:stack' : 'f:big' }) }] : []),
    ...(pane.length ? ['sep', ...pane] : []),
    'sep',
    { label: 'Remove from the chart', fn: () => legendRemove(id) },
  ];
}
function legendRemove(id) {
  if (id.startsWith('av:')) { avRemove(id.slice(3)); return; }
  if (id.startsWith('ind:')) { indRemove(id.slice(4)); return; }
  const it = stItem(id);
  if (it?.key in S.stHidden) { delete S.stHidden[it.key]; saveHidden(); }
  if (it) stSet(it, false);
  legendStudies(S.lastBar);
}
// The eye, as TradingView's: a hidden study keeps its row (dimmed) and its settings, and draws (and computes) nothing
// until shown again. Remembered per chart.
function EYE_SVG(off) { return eyeSvg(off); }
const eyeSvg = (off) => `<svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M2 10s3-6 8-6 8 6 8 6-3 6-8 6-8-6-8-6zM10 8a2 2 0 1 0 0 4 2 2 0 0 0 0-4" fill="none" stroke="currentColor" stroke-width="1.6"/>${off ? '<path d="M3 17L17 3" stroke="currentColor" stroke-width="1.6"/>' : ''}</svg>`;
S.stHidden = (() => { const h = ownTab() ? ownTab().own.hidden : rawLocal('stHidden', {}); return h && typeof h === 'object' ? { ...h } : {}; })();
function saveHidden() { if (!studyStore('hidden', { ...S.stHidden })) local.set('stHidden', JSON.stringify(S.stHidden)); cellPost('state'); }
function hideStudy(id, hide) {
  if (id.startsWith('av:')) {
    const a = S.av.find((x) => x.id === id.slice(3));
    if (a) { a.hidden = hide; avChanged(); }
    return;
  }
  if (id.startsWith('ind:')) {
    const c = indById(id.slice(4));
    if (!c) return;
    if (hide) c.hidden = true; else delete c.hidden;
    indsChanged();
    return;
  }
  const it = stItem(id);
  if (!it || !it.key || replayBlocks(it.key)) return;
  if (hide) {
    S.stHidden[it.key] = S.st[it.key];
    saveHidden();
    S.st[it.key] = it.key in ST_MODES ? 'off' : false;
  } else {
    S.st[it.key] = S.stHidden[it.key] ?? (it.key in ST_MODES ? stModeOf(it.key) : true);
    delete S.stHidden[it.key];
    saveHidden();
  }
  studiesChanged(it.key);
}

chart.subscribeCrosshairMove((p) => {
  const c = p.seriesData?.get(candles), v = p.seriesData?.get(vol);
  S.hovering = !!c;
  S.hoverY = c && p.point ? p.point.y : null;   // (ES levels on SPX: the line nearest the crosshair's price)
  const hi = c ? barIndexAt(p.time) : -1;
  if (hi !== S.hoverIdx) { S.hoverIdx = hi; S.inds.forEach((x) => x.label?.update()); }
  legend(c ? (barAt(p.time) || { o: c.open, h: c.high, l: c.low, c: c.close, v: v?.value ?? 0 }) : S.lastBar);
  if (p.sourceEvent !== undefined) S.xhairLinked = false;   // the pointer is on this chart again
  if (!S.xhairLinked) alertPlus(p);   // another chart's crosshair is not where the pointer is: no + or Alt+H price there
  if (TK_CELL !== null && p.sourceEvent !== undefined) cellXhair(c && hi >= 0 ? S.bars[hi].t : null);
  vpHover((p.paneIndex ?? 0) === pp() ? p.point : null);   // a stock's profile under the pointer: which bars its period took
});

chart.subscribeClick((p) => {
  if (S.replayPick && p.time != null) {
    const i = barIndexAt(p.time), last = i === S.bars.length - 1;
    const at = S.replay && last ? S.replay.at : i >= 0 ? barEnd(S.bars, i, S.kind, isTime() ? specSeconds(S.spec) * 1000 : 0, daysSpec(S.spec)) : NaN;
    if (!Number.isFinite(at) || at > Date.now()) { toast('Pick a bar that has closed'); return; }
    replayStart(at);
    return;
  }
  if (S.anchoring && p.time != null) {   // + Tap a bar, or Move: the bar's open
    const ms = isTime() ? p.time * 1000 : S.seqTime.get(p.time), id = S.anchoring.id;
    setAnchoring(false);
    if (ms != null) avAnchor(id, ms);
    return;
  }
  if (p.point && (p.paneIndex ?? 0) === pp() && !S.placing && drawings.state.tool === 'select' && ifPrim.hit(p.point.x, p.point.y)) { setIfFull(!ifFull()); return; }
  if (!p.point || (p.paneIndex ?? 0) !== pp() || !(S.placing || p.sourceEvent?.altKey)) return;
  const price = candles.coordinateToPrice(p.point.y);
  if (price == null) return;
  setPlacing(false);
  quickAlert(price);
});

// ---- levels ---------------------------------------------------------------------------------
let levelLines = [];
function drawLevels() {
  levelLines.forEach((l) => candles.removePriceLine(l));
  levelLines = [];
  const rp = S.replay, lv = rp ? (rp.lvSym === S.symbol ? rp.levels : null) : S.levels[S.symbol], meta = $('#lv-meta');
  meta.classList.remove('stale');
  if (!S.st.lv || S.st.amt) { meta.textContent = ''; return; }   // Daily levels off, or the AMT Toolkit drawing its own levels (its order: file, link, paste): theirs say where they are from
  if (rp) replayLevels();   // those of the replay's day: drawn again when they come
  if (!lv) { meta.textContent = isExtSym(S.symbol) ? '' : rp ? (rp.lvSym === S.symbol ? 'no daily levels kept for that day' : 'loading levels…') : 'no daily levels'; return; }
  const made = lv.created ? `${ax.full.format(Date.parse(lv.created))} ${zs(Date.parse(lv.created))}` : lv.date;   // when they were made, else their day
  meta.textContent = made ? `${lv.label} · ${made}` : lv.label;
  if (!S.st.lv || S.st.amt) return;   // the AMT Toolkit draws the levels itself, with zones
  for (const [name, price] of lv.lines) {
    const color = name === 'P' ? NT.pivot : name[0] === 'R' ? NT.res : NT.sup;   // the AMT Toolkit's level colors
    levelLines.push(candles.createPriceLine({ price, color, lineWidth: name === 'P' ? 2 : 1, lineStyle: L.LineStyle.Solid, axisLabelVisible: true, title: name }));
  }
}

// ---- header -------------------------------------------------------------------------------
// The top row's parts beside the price: "At close" before it, and the pre- or after-hours move after it (a US stock
// outside regular hours, as TradingView's symbol header), made once around index.html's #q-last and #q-chg.
function quoteParts() {
  let ext = $('#q-ext');
  if (!ext) {
    const box = $('#quote'), reg = document.createElement('span'), lbl = document.createElement('span');
    reg.className = 'q-reg';
    lbl.className = 'q-lbl';
    lbl.innerHTML = '<span class="long">At close</span><span class="short">close</span>';
    reg.append(lbl, ' ', $('#q-last'), ' ', $('#q-chg'));
    ext = document.createElement('span');
    ext.id = 'q-ext';
    ext.innerHTML = '<span class="q-lbl"><span class="long"></span><span class="short"></span></span> <span class="px"></span>'
      + ' <span class="abs"></span> <span class="pct"></span> <span class="t"></span>';
    box.replaceChildren(reg, ' ', ext);
  }
  return ext;
}
// A US stock outside regular hours (the server's exthours.py: reg_close): "At close" with its close and the regular
// session's change, and "After hours" or "Pre-market" with the last trade since, its move from the close and its time.
// on false: back to the plain price and change. Returns on.
function headerExt(q, on) {
  const box = $('#quote'), ext = quoteParts();
  box.classList.toggle('ext', on);
  S.quoteExt = on;
  if (!on) { box.title = ''; return false; }
  const sign = (v, f) => (v == null || !Number.isFinite(v) ? '' : `${v >= 0 ? '+' : ''}${f(v)}`), dir = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '');
  const chg = $('#q-chg');
  $('#q-last').textContent = px(q.reg_close);
  chg.querySelector('.abs').textContent = sign(q.chg, px);
  chg.querySelector('.pct').textContent = sign(q.pct, (v) => `${v.toFixed(2)}%`);
  chg.className = dir(q.chg);
  const moved = !!(q.ext_k && q.ext != null);
  ext.hidden = !moved;
  if (moved) {
    ext.querySelector('.long').textContent = WL_EXT[q.ext_k] || q.ext_k;
    ext.querySelector('.short').textContent = q.ext_k;
    ext.querySelector('.px').textContent = px(q.ext);
    ext.querySelector('.abs').textContent = sign(q.ext_chg, px);
    ext.querySelector('.pct').textContent = sign(q.ext_pct, (v) => `${v.toFixed(2)}%`);
    ext.querySelector('.abs').className = `abs ${dir(q.ext_chg)}`;
    ext.querySelector('.pct').className = `pct ${dir(q.ext_chg)}`;
    const t = wlExtTime(q.ext_t);
    ext.querySelector('.t').textContent = t ? `(${t})` : '';
  }
  box.title = `At close ${px(q.reg_close)} ${sign(q.chg, px)} ${sign(q.pct, (v) => `${v.toFixed(2)}%`)}`
    + (moved ? `. ${WL_EXT[q.ext_k] || q.ext_k} ${px(q.ext)} ${sign(q.ext_chg, px)} ${sign(q.ext_pct, (v) => `${v.toFixed(2)}%`)}${q.ext_t ? ` (${wlExtTime(q.ext_t)})` : ''}` : '');
  return true;
}
function header() {
  // S.lastBar is this symbol's: subscribe() clears another symbol's bars (barsClear) before this one's come
  const last = S.lastBar?.c, q = symQuote(S.symbol);   // ZM1!'s, not Zoom's; the live ES's: ES1!; a formula's from its parts
  const ext = q?.reg_close != null && last != null && !S.replay && !wlIsFormula(S.symbol);
  if ((ext || S.quoteExt) && headerExt(q, ext)) return;
  $('#q-last').textContent = px(last);
  const chg = $('#q-chg'), abs = chg.querySelector('.abs'), pct = chg.querySelector('.pct');
  // in replay the live change means nothing; nor does the simulator's invented close beside a free-data chart's real bars
  if (q?.prev && last != null && !S.replay && !(S.ext && q.src === 'sim')) {
    const d = last - q.prev;
    abs.textContent = `${d >= 0 ? '+' : ''}${px(d)}`;
    pct.textContent = `${d >= 0 ? '+' : ''}${(d / Math.abs(q.prev) * 100).toFixed(2)}%`;   // of its size: a rise from below 0 is up
    chg.className = d >= 0 ? 'up' : 'down';
  } else abs.textContent = pct.textContent = '';
}

function buildHeader() {
  renderSymBtn();
  renderTf();
}
function renderSymBtn() {
  const b = $('#sym');
  b.textContent = S.symbol;
  b.title = `${inst().name || S.ext?.name || S.symbol}: search for another symbol (or just type on the chart)`;
}

// ---- timeframe picker: dropdown of grouped presets + custom, starred ones become toolbar buttons ----
function renderTf() {
  const favs = S.favs.slice().sort(bySpec);
  $('#favs').replaceChildren(...favs.map((p) => {
    const b = document.createElement('button');
    b.textContent = specLabel(p);
    b.classList.toggle('on', p === S.spec);
    b.classList.toggle('na', !specOk(p));
    b.onclick = () => setSpec(p);
    return b;
  }));
  $('#tf-btn').textContent = `${specLabel(S.spec)} ▾`;
  $('#tf-btn').classList.toggle('on', !favs.includes(S.spec));
  const groups = [...TF_GROUPS, ...(S.tfCustom.length ? [['Custom', '', S.tfCustom, 'yours; right-click or long-press one to remove it', true]] : [])];
  $('#tf-groups').replaceChildren(...groups.map(([title, unit, sizes, note, custom]) => {   // unit '': sizes are specs
    const g = document.createElement('div');
    g.className = 'tf-group';
    const h = document.createElement('h5');
    h.textContent = title;
    if (note) { const s = document.createElement('small'); s.textContent = ` · ${note}`; h.append(s); }
    const items = document.createElement('div');
    items.className = 'tf-items';
    items.append(...sizes.map((n) => {
      const spec = unit ? `${n}${unit}` : n, fav = S.favs.includes(spec);
      const b = document.createElement('button');
      b.className = 'tf-item';
      b.classList.toggle('on', spec === S.spec);
      b.classList.toggle('na', !specOk(spec));
      b.title = unit === 'r' ? `${spec}: ${(n * inst().tick_size).toFixed(inst().decimals)} pts on ${S.symbol}` : spec;
      const label = document.createElement('span');
      label.textContent = unit === 'k' ? String(n) : custom ? specLabel(spec) : spec;
      const star = document.createElement('span');
      star.className = 'star' + (fav ? ' on' : '');
      star.textContent = fav ? '★' : '☆';
      star.title = fav ? 'Remove from toolbar' : 'Add to toolbar';
      star.onclick = (e) => { e.stopPropagation(); toggleFav(spec); };
      b.append(label, star);
      if (custom) { b.classList.add('custom'); b.dataset.spec = spec; b.title += ' (right-click, or a long press, to remove it)'; }
      b.onclick = () => { setSpec(spec); openTf(false); };
      return b;
    }));
    g.append(h, items);
    return g;
  }));
}
onMenuPress($('#tf-menu'), '.tf-item.custom', (b, x, y) => {
  const spec = b.dataset.spec;
  showMenu(x, y, [{ label: `Remove ${specLabel(spec)} from the menu`, fn: () => {
    S.tfCustom = S.tfCustom.filter((s) => s !== spec);
    local.set('tfCustom', JSON.stringify(S.tfCustom));
    renderTf();
  } }]);
});
function toggleFav(spec) {
  S.favs = S.favs.includes(spec) ? S.favs.filter((s) => s !== spec) : [...S.favs, spec];
  local.set('favs', JSON.stringify(S.favs));
  renderTf();
}
function openTf(open) {
  $('#tf-menu').hidden = !open;
  $('#tf-btn').setAttribute('aria-expanded', String(open));
  if (open) { openSt(false); renderTf(); }
}
$('#tf-btn').onclick = (e) => { e.stopPropagation(); openTf($('#tf-menu').hidden); };
$('#tf-menu').onclick = (e) => e.stopPropagation();
// pointerdown, not click: the chart cancels touch clicks, so a tap on it would not close the menu
document.addEventListener('pointerdown', (e) => {
  if (!$('#tf-menu').hidden && !e.target.closest('#tf, #ctx')) openTf(false);   // a pick in its right-click menu keeps it
  if (!$('#st-menu').hidden && !e.target.closest('#st, #ask-dlg, #ctx')) openSt(false);   // naming a template keeps it open
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  openTf(false); openSt(false); setAnchoring(false); setPlacing(false);
  if (S.replayPick) { if (S.replay) replayPicking(false); else replayExit(); }
});
$('#tf-custom').onsubmit = (e) => {
  e.preventDefault();
  const n = parseInt($('#tf-n').value, 10), u = $('#tf-unit').value, max = TF_MAX[u] || 100000;
  if (!(n >= 1 && n <= max)) { toast(`Enter a whole number, 1 to ${max}`); return; }
  const spec = u === 's' && n % 60 === 0 ? `${n / 60}m` : `${n}${u}`;
  if (!TF_GROUPS.some(([, unit, sizes]) => sizes.includes(unit ? Number(spec.slice(0, -1)) : spec) && (!unit || spec.endsWith(unit)))
    && !S.tfCustom.includes(spec)) {   // kept in the menu's Custom group, as TradingView's custom intervals
    S.tfCustom = [...S.tfCustom, spec].sort(bySpec).slice(-30);
    local.set('tfCustom', JSON.stringify(S.tfCustom));
  }
  setSpec(spec);
  openTf(false);
};

// ---- symbols with no live chart here: stocks, ETFs, indices, forex, crypto (Yahoo, delayed) and FRED series ---------
const FORMULA_SYM = /(?:FRED:|EIA:|DATA:)?[A-Za-z0-9_.!&^=]+/g;
const FORMULA_MAX = 10;   // symbols in a formula the server charts (formula.MAX_SYMBOLS)
// The server's grammar for a formula (formula.compile_formula): + - * / and parentheses over symbols and numbers.
function formulaOk(f) {
  const OPEN = '\x28', CLOSE = '\x29';   // the parentheses, written so (a test reads this file's declarations by its brackets)
  const toks = f.match(/(?:FRED:|EIA:|DATA:)?[A-Za-z0-9_.!&^=]+|[+\-*/()]/g) || [];
  if (toks.join('') !== f) return false;
  let i = 0;
  const atom = () => {
    const t = toks[i++];
    if (t == null || t === '*' || t === '/' || t === CLOSE) return false;
    if (t === OPEN) return sum() && toks[i++] === CLOSE;
    return t === '-' || t === '+' ? atom() : true;
  };
  const mul = () => { if (!atom()) return false; while (toks[i] === '*' || toks[i] === '/') { i++; if (!atom()) return false; } return true; };
  const sum = () => { if (!mul()) return false; while (toks[i] === '+' || toks[i] === '-') { i++; if (!mul()) return false; } return true; };
  return sum() && i === toks.length;
}
// Typed in the quick switch: a formula, unless it is words joined by hyphens ("nasdaq-100", "e-mini") with a search
// result there to take instead; parts the app knows (ES1!-NQ1!, FRED:DGS10-FRED:DGS2, watchlist symbols) are one.
const quickFormula = (v) => wlIsFormula(v) && (/[/*+()]/.test(v) || wlTokens(wlBare(wlNorm(v)).toUpperCase())
  .every((t) => /[!:]/.test(t) || !!S.instruments[t] || !!S.quotes?.[t]));
// A watchlist or search symbol as the chart takes it: "ES1!" or "ES" is the live ES chart; a root no stock has ("6E",
// "ZB": the hello's only_futures) is its future, 6E1!, as the server charts and quotes it; any other single symbol
// charts from free data; a formula ("VIXM/VIXY", "ES1!/NQ1!") charts from its parts' bars (formula.py).
function chartSym(sym) {
  const b = wlBare(wlNorm(String(sym || ''))).trim(), k = wlRoot(b);   // in capitals first: "fred:" is FRED's, not an exchange
  if (S.instruments[k]) return k;
  if (S.onlyFutures?.has(b)) return `${b}1!`;
  if (S.catalog?.[k] && WL_FUT.test(b)) return b;   // RTY1!: added when opened (MET alone stays MetLife)
  if (b && !wlIsSection(b) && wlIsFormula(b)) {   // a formula that reads as one; a live chart's root is its symbol (ES/NQ: ES1!/NQ1!)
    const f = wlAsFuture(b.replace(/\s+/g, ''), S.onlyFutures).replace(FORMULA_SYM, (t) => (S.instruments[t] ? `${t}1!` : t));
    return f.length <= 120 && wlTokens(f).length && new Set(wlTokens(f)).size <= FORMULA_MAX && formulaOk(f) ? f : null;
  }
  if (!b || wlIsSection(b) || wlTokens(b).length !== 1 || !WL_SYM.test(b)) return null;
  return b;
}
const isExtSym = (sym) => !S.instruments[sym];
const EXT_SPECS = { fred: ['1D', '1W', '1M'], eia: ['1D', '1W', '1M'], data: ['1D', '1W', '1M'], yahoo: ['1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'] };
const extSource = (sym) => (wlIsFormula(sym) ? (wlTokens(sym).some((t) => /^(FRED|EIA|DATA):/.test(t)) ? 'fred' : 'yahoo')   // its parts'
  : sym.startsWith('FRED:') ? 'fred' : sym.startsWith('EIA:') ? 'eia' : sym.startsWith('DATA:') ? 'data' : 'yahoo');
const extSeries = () => wlSeries(S.ext?.source) || !!S.ext?.line;   // FRED or EIA (or a formula of them): a line of values
const specOk = (spec) => !S.ext || ((S.ext.custom ?? extSource(S.symbol) === 'yahoo')   // built from shorter bars
  && ((/^\d+[mh]$/.test(spec) && specSeconds(spec) <= 86400) || calSpec(spec))) || (S.ext.specs || EXT_SPECS[extSource(S.symbol)]).includes(spec);
// Studies drawn from this app's own trades or its futures' settings: not on a free-data chart.
const EXT_OFF = { lv: 1, ve: 1, vr: 1, b1: 1, b2: 1, b3: 1, prof: 1, aavp: 1, pvp: 1, right: 1, fp: 1, fills: 1, big: 1, amt: 1, amtDash: 1,
  ifthen: 1, lines: 1, tpo: 1, gap: 1, hema: 1, dsma: 1 };
function extSpecFor(spec, src) {   // the nearest timeframe the chart's source can build
  const ok = EXT_SPECS[src];
  if (ok.includes(spec)) return spec;
  if (src !== 'yahoo') return '1D';
  if (/^\d+[mh]$/.test(spec) && specSeconds(spec) <= 86400) return spec;   // any minute or hour bars up to a day
  if (calSpec(spec)) return spec;                     // 2D, 2W, 3M: from days, weeks, months
  if (/^\d+s$/.test(spec)) return '1m';
  if (!/^\d+[mh]$/.test(spec)) return '5m';           // tick, volume, range, Renko: time bars
  const ms = specSeconds(spec);
  return ok.filter((x) => /[mh]$/.test(x) && specSeconds(x) <= ms).at(-1) || '1m';
}
let extTimer = 0, extStop = null;
// How long a free-data chart waits for its bars: past the server's longest answer (ext.py ANSWER_S: IBKR 10 s at most,
// then Alpaca, then Yahoo, each with a limit), so a source that hangs still leaves time for the next one's bars.
// Not answered (or the server's error): the chart says so, with none of the bars before, and asks again in a while.
const EXT_WAIT_MS = 60e3, EXT_RETRY_MS = 15e3;
const extEvery = (spec = S.spec) => (extSeries() ? 1800e3 : calSpec(spec) ? 120e3 : S.ext?.source === 'alpaca' ? 10e3 : S.ext?.source === 'ibkr' ? 15e3 : 30e3);   // newest bars
async function extLoad(poll = false) {
  clearTimeout(extTimer);
  extStop?.abort();   // an answer still on its way: not waited for any more
  const stop = extStop = new AbortController(), sym = S.symbol, spec = S.spec, id = S.subId;
  const mine = () => id === S.subId && sym === S.symbol;   // still this chart (subscribe() since: another symbol, timeframe or session)
  try {
    const d = await api('GET', `/api/ext/bars?symbol=${encodeURIComponent(sym)}&spec=${encodeURIComponent(spec)}&rth=${S.rth ? 1 : 0}`, null,
      { timeout: EXT_WAIT_MS, signal: stop.signal });
    if (!mine() || spec !== S.spec || !S.ext) return;
    // another source took over (IBKR too slow for a while, or back): its bars in full, not joined onto the other's
    const other = d.source !== S.ext.source || d.feed !== S.ext.feed, moved = poll && other;
    const minutes = (d.minutes || '') !== (S.ext.minutes || '');   // its volume profiles from IBKR's bars, or no longer
    const count = !!S.ext.source && (other || minutes || !!d.ibkr !== !!S.ext.ibkr);   // its range volume profiles counted again, from what it has now
    Object.assign(S.ext, { source: d.source, feed: d.feed, custom: d.custom, name: d.name, type: d.type, specs: d.specs, decimals: d.decimals, tick: d.tick,
      exchange: d.exchange, minutes: d.minutes || '', ibkr: !!d.ibkr });
    if (minutes) { renderStudiesMenu(); vpAll(true); }
    if (count) drawings.barsChanged?.();
    renderRth();
    if (d.spec !== S.spec) { S.spec = specForced = d.spec; local.set('spec', d.spec); tabSync(); }   // the nearest the source has
    renderTf();
    if (poll && S.bars.length && !moved) extMerge(d.bars);
    else {
      if (!d.bars?.length) throw new Error(`No ${sym} bars from ${d.source || 'the server'}`);   // the server says why instead (400)
      if (!S.viewWant && S.loadedKey === viewKey()) S.viewWant = viewSnap();   // the same chart's bars again: its view stays
      applyPriceFormat();
      if (S.indFmt !== indFmt()) indsBuild();   // the indicators were made before the source's decimals came
      barsLayout();
      vol.applyOptions({ visible: S.cs.volume && !extSeries() });
      renderSymBtn();
      applyHistory({ kind: 'time', bars: d.bars });
    }
  } catch (e) {
    if (!mine()) return;
    if (!poll) {   // no bars, and why: never the bars of what the chart showed before
      if (S.bars.length) barsClear();
      const again = e.status == null || e.status >= 500;   // no answer, or the server failed: asked again in a while
      loadNote(again ? `${e.message}; trying again…` : e.message);
      toast(`${sym}: ${e.message}`);
      if (again) extTimer = setTimeout(() => extLoad(), EXT_RETRY_MS);
      return;
    }
  }
  if (mine()) extTimer = setTimeout(() => extLoad(true), extEvery());
}
function extMerge(bars) {   // a poll's answer: the last bar again, and any newer
  const last = S.bars.at(-1);
  let seq = last.seq;
  const fresh = bars.filter((b) => b.t >= last.t).map((b) => ({ ...b, seq: b.t === last.t ? last.seq : ++seq }));
  if (fresh.length) applyBars({ bars: fresh });
}
let extWall = { tz: '', at: null };
// When the free-data bar opening at t ends. Months and N days run to the next one's 17:00 CT open, as the server
// groups them (N Monday-Friday trading days; calendar days for crypto, which trades every day); others, their length.
// Crypto's days are UTC days: its days, weeks and months end at 00:00 UTC (18:00 or 19:00 CT), past the 17:00 CT open.
function extBarEnd(t) {
  const n = parseInt(S.spec, 10), u = S.spec.slice(-1), x = exch(), utc = x.tz === 'UTC' && !x.rth;
  if (!(utc && calSpec()) && u !== 'M' && !(u === 'D' && n > 1)) return t + specSeconds(S.spec) * 1000;
  const d = new Date(`${tradeDate(t)}T12:00:00Z`);
  if (u === 'M') d.setUTCMonth(d.getUTCMonth() + n, 1);
  else if (utc) d.setUTCDate(d.getUTCDate() + n * (u === 'W' ? 7 : 1));
  else for (let k = 0; k < n;) { d.setUTCDate(d.getUTCDate() + 1); if (d.getUTCDay() % 6) k += 1; }
  if (utc) return Date.parse(`${d.toISOString().slice(0, 10)}T00:00:00Z`);   // the next bar's first day starts
  d.setUTCDate(d.getUTCDate() - 1);   // a day's session opens at 17:00 CT the evening before
  return ctInputToMs(`${d.toISOString().slice(0, 10)}T17:00`);
}
// When a free-data bar of `spec` opening at b.t closes, on its exchange's clock: for a copy on a higher timeframe
// (htfEnds) and for the chart's own bars (htfChartEnd), alike. Minutes and hours at their length, cut at the end of
// their trading day; a day, N days, a week or a month with the end of its last trading day (Monday to Friday, crypto's
// every day; a New York stock's not on a day NYSE is closed, CME's US holidays). A future's chart (CME's clock) as a
// live one's.
function extClose(b, spec) {
  const x = exch();
  if (!x.rth && x.tz === TZ_EXCHANGE && x.day === '17:00') return barCloseMs(b, spec);
  const cal = /^(\d+)([DWM])$/.exec(spec);
  if (!cal) return Math.min(b.t + specSeconds(spec) * 1000, extDayEnd(sessionDay(b.t)));
  const n = Number(cal[1]), every = x.tz === 'UTC' && !x.rth, d = new Date(`${tradeDate(b.t)}T12:00:00Z`), iso = () => d.toISOString().slice(0, 10);
  const trades = () => every || (d.getUTCDay() % 6 && nyseDay(iso()) !== 'closed');
  if (cal[2] === 'D') for (let k = 1; k < n;) { d.setUTCDate(d.getUTCDate() + 1); if (every || d.getUTCDay() % 6) k += 1; }
  else if (cal[2] === 'W') d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7 + 7 * (n - 1) + (every ? 6 : 4));   // its Friday (Sunday)
  else d.setUTCMonth(d.getUTCMonth() + n, 0);
  for (let k = 0; k < 7 && !trades(); k += 1) d.setUTCDate(d.getUTCDate() - 1);
  return extDayEnd(iso());
}
// When a free-data chart's trading day ('YYYY-MM-DD' on its exchange's clock) ends: at the regular close on a regular-
// hours chart of a stock or an index (an NYSE half day's at 13:00 New York), at 20:00 New York with a New York stock's
// pre- and post-market (17:00 on a half day), else where the next day starts (17:00 New York for currencies, 00:00 UTC
// for crypto, midnight for FRED and EIA, their values' days).
const extClocks = {};
function extDayEnd(day) {
  const x = exch(), clock = (extClocks[x.tz] ??= inputClock(x.tz)), ny = x.tz === 'America/New_York';
  const half = ny && nyseDay(day) === 'half';   // (its post-market to 17:00)
  if (x.rth) return clock.toMs(`${day}T${ny && !S.rth ? (half ? '17:00' : '20:00') : half ? '13:00' : x.rth[1]}`);
  if (x.day !== '00:00') return clock.toMs(`${day}T${x.day}`);
  const d = new Date(`${day}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return clock.toMs(`${d.toISOString().slice(0, 10)}T00:00`);
}
// On a New York stock's chart with its pre- and post-market, whose days, weeks and months (tf) are bars of the regular
// hours only: f(b, until), what chart bar b has traded in by then: 1 regular hours only (09:30 to 16:00 New York, 13:00
// on a half day), 0 none of them, 2 both (an hourly bar from 09:00). null on any other chart or for a timeframe of
// minutes and hours.
function extHours(tf) {
  const x = S.ext && !S.rth && !calSpec() && /[DWM]$/.test(tf) ? exch() : null;
  if (!x?.rth || x.tz !== 'America/New_York') return null;
  const clock = (extClocks[x.tz] ??= inputClock(x.tz));
  return (b, until) => {
    const day = sessionDay(b.t), open = clock.toMs(`${day}T09:30`), close = clock.toMs(`${day}T${nyseDay(day) === 'half' ? '13:00' : '16:00'}`);
    return until <= open || b.t >= close ? 0 : b.t >= open && until <= close ? 1 : 2;
  };
}
// A New York stock's day from CME's US holidays (as exthours.py reads them): 'closed' (CME closed or halted), 'half'
// (an early close: NYSE's half day), else null. Only a New York exchange's.
function nyseDay(day) {
  const x = exch(), h = S.holidays?.[day], g = (v) => (v && typeof v === 'object' ? v.equity || v.default : v);
  if (!h || x.tz !== 'America/New_York' || !x.rth) return null;
  return h.closed || g(h.halt) ? 'closed' : g(h.close) ? 'half' : null;
}
// A symbol's quote; a formula's worked out from its parts' (as the watchlist's): as new as its newest part, simulated
// when one is.
function symQuote(sym) {
  if (!wlIsFormula(sym)) return S.quotes[wlKey(sym, S.instruments)];
  const parts = wlTokens(sym).map((t) => S.quotes[wlKey(t, S.instruments)]);
  if (!parts.length || parts.some((q) => q?.last == null)) return null;
  const val = (k) => wlEval(sym, (t) => S.quotes[wlKey(t, S.instruments)]?.[k] ?? NaN), last = val('last'), prev = val('prev');
  return Number.isFinite(last) ? { last, prev: Number.isFinite(prev) ? prev : null, ts: Math.max(...parts.map((q) => q.ts ?? 0)),
    src: parts.some((q) => q.src === 'sim') ? 'sim' : 'formula' } : null;
}
function extQuote(qs) {   // the symbol's quote (the server quotes a charted one) moves the last bar between polls
  if (!['yahoo', 'alpaca', 'ibkr', 'formula'].includes(S.ext?.source) || !S.bars.length || S.replay) return;
  const f = S.ext.source === 'formula';
  if (f && !qs.some((x) => wlTokens(S.symbol).some((t) => wlKey(t, S.instruments) === x.s))) return;   // none of its parts'
  const q = f ? symQuote(S.symbol) : qs.find((x) => x.s === wlKey(S.symbol, S.instruments)), last = S.bars.at(-1);
  // the simulator's quote (a fresh install's watchlist prices) is invented: it never moves real bars
  if (!q || q.last == null || q.src === 'sim' || q.ts < last.t || q.ts >= extBarEnd(last.t)) return;
  const x = exch();
  if (x.rth && (S.rth || calSpec())) {   // regular hours (and a stock's days): the pre- and post-market's trades stay off
    if (extWall.tz !== x.tz) extWall = { tz: x.tz, at: wallClock(x.tz) };
    const sec = Math.floor(extWall.at(q.ts) / 1000) % 86400, [a, b] = x.rth.map((v) => +v.slice(0, 2) * 3600 + +v.slice(3, 5) * 60);
    if (sec < a || sec > b) return;
  }
  const c = f ? Number(q.last.toFixed(S.ext.decimals ?? 4)) : q.last;
  applyBars({ bars: [{ ...last, h: Math.max(last.h, c), l: Math.min(last.l, c), c }] });
}

// ---- compare (TradingView's Compare): up to three other symbols as % lines over the chart. The price scale goes to %,
// so each line starts at 0% at the view's left edge. Each takes its symbol's close as of each of the chart's bars, so
// no times of its own reach the axis (a stock over a 24-hour future: flat while it is closed). Live symbols come as a
// subscription of their own, free-data ones from their bars, refreshed. Kept per chart tab. -----------------------------
const CMP_COLORS = ['#ff9800', '#e040fb', '#26c6da'];
const CMP_MAX = 3;
const cmpList = () => S.tabs[S.tab]?.cmp || [];
function cmpAlign(c) {
  const out = [], cb = c.bars;
  let j = -1;
  for (const b of S.bars) {
    while (j + 1 < cb.length && cb[j + 1].t <= b.t) j++;
    if (j >= 0) out.push({ time: timeOf(b), value: cb[j].c });
  }
  return out;
}
function cmpClear() {
  for (const c of cmpLines) { if (c.id) send({ op: 'unsub', id: c.id }); clearTimeout(c.timer); chart.removeSeries(c.series); }
  cmpLines = [];
}
function cmpLoad() {
  cmpClear();
  const list = cmpList();
  if (list.length && isTime() && !S.replay && S.bars.length) {
    if (PS().options().mode !== PSM.Percentage) setScaleMode(PSM.Percentage);
    list.forEach((sym, k) => {
      const color = CMP_COLORS[k % CMP_COLORS.length];
      const series = chart.addSeries(L.LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: sym.replace(/^(FRED|EIA|DATA):/, '') });
      const c = { sym, color, series, id: 0, bars: [], timer: 0 };
      cmpLines.push(c);
      if (isExtSym(sym)) cmpExt(c);
      else { c.id = 1e6 + ++cmpSeq; send({ op: 'sub', id: c.id, symbol: sym, spec: S.spec, rth: S.rth }); }
    });
  }
  cmpLegend();
}
function cmpHistory(m) {
  const c = cmpLines.find((x) => x.id === m.id);
  if (!c) return m.id > 1e6;   // an old compare's answer: not the chart's either
  c.bars = m.bars;
  c.series.setData(cmpAlign(c));
  cmpLegend();
  cmpOlder(c);   // the chart scrolled back further than its history
  return true;
}
// A compared symbol's older bars, back to the chart's first (older history scrolled back to): as the chart's own, from
// what is stored (a live symbol's; a free-data one's history is all its own already).
async function cmpOlder(c) {
  if (c.older || !c.id || !c.bars.length || !S.instruments[c.sym]) return;
  c.older = true;
  try {
    let ask = c.bars[0].t;
    for (let k = 0; k < 20 && cmpLines.includes(c) && S.bars.length && c.bars[0].t > S.bars[0].t; k++) {
      const top = c.bars[0].t, q = new URLSearchParams({ symbol: c.sym, spec: S.spec, before: ask, count: 5000, rth: S.rth, have: 1 });
      const d = await api('GET', `/api/older?${q}`, undefined, { timeout: 60_000 });
      if (!cmpLines.includes(c) || !c.bars.length || c.bars[0].t !== top) return;   // gone, or its history again
      const add = d.bars.filter((b) => b.t < top);
      if (add.length) { c.bars = [...add, ...c.bars]; c.series.setData(cmpAlign(c)); ask = add[0].t; }
      else if (d.next != null && d.next < ask) ask = d.next;   // a stretch with nothing stored: on from where it got
      else break;
      if (!d.more || d.fetching) break;   // (NinjaTrader's on its way: on with the chart's next older bars)
    }
  } catch (e) { console.warn('compare older bars', e); } finally { c.older = false; }
}
function cmpBars(m) {
  const c = cmpLines.find((x) => x.id === m.id);
  if (!c) return;
  for (const b of m.bars) {   // the same bar again (its seq) or a new one
    const last = c.bars.at(-1);
    if (last && b.seq === last.seq) c.bars[c.bars.length - 1] = b; else if (!last || b.t >= last.t) c.bars.push(b);
  }
  cmpTail();
}
function cmpReload(id) {
  const c = cmpLines.find((x) => x.id === id);
  if (c) { c.id = 1e6 + ++cmpSeq; send({ op: 'unsub', id }); send({ op: 'sub', id: c.id, symbol: c.sym, spec: S.spec, rth: S.rth }); }
}
async function cmpExt(c) {
  try {
    const d = await api('GET', `/api/ext/bars?symbol=${encodeURIComponent(c.sym)}&spec=${encodeURIComponent(S.spec)}&rth=${S.rth ? 1 : 0}`);
    if (!cmpLines.includes(c)) return;
    c.bars = d.bars;
    c.ibkr = !!d.ibkr;   // Interactive Brokers data on the chart: Post to Discord to a private channel only (chartIbkr)
    c.series.setData(cmpAlign(c));
    cmpLegend();
  } catch (e) {
    if (cmpLines.includes(c) && !c.bars.length) toast(`${c.sym}: ${e.message}`);
    // refused (a free-data symbol this timeframe can't have: AAPL on 30s, a FRED series on 5m): said once, not every
    // 30 s; asked again when the timeframe changes (cmpLoad)
    if (e.status >= 400 && e.status < 500) return;
  }
  if (cmpLines.includes(c)) c.timer = setTimeout(() => cmpExt(c), calSpec() ? 120e3 : 30e3);
}
function cmpTail() {   // the chart's newest bar: each line's value as of it
  const b = S.bars.at(-1);
  if (!b || !cmpLines.length) return;
  for (const c of cmpLines) {
    const j = barIndexTo(c.bars, b.t);
    if (j >= 0) { try { c.series.update({ time: timeOf(b), value: c.bars[j].c }); } catch { c.series.setData(cmpAlign(c)); } }
  }
  if (!S.hovering) cmpLegend();
}
// Under the legend: each line's change, as the scale shows it (from the view's first bar to the one under the crosshair).
function cmpLegend() {
  const el = $('#cmp-lg');
  el.hidden = !cmpLines.length;
  if (el.hidden) { el.replaceChildren(); return; }
  const r = chart.timeScale().getVisibleLogicalRange(), n = S.bars.length;
  const i0 = Math.max(0, Math.min(n - 1, Math.ceil(r?.from ?? 0))), i1 = S.hovering && S.hoverIdx >= 0 ? S.hoverIdx : n - 1;
  el.replaceChildren(...cmpLines.map((c) => {
    const at = (i) => { const j = barIndexTo(c.bars, S.bars[i]?.t ?? -Infinity); return j >= 0 ? c.bars[j].c : null; };
    const a = at(i0), z = at(i1), pct = a && z != null ? (z / a - 1) * 100 : null;
    const row = document.createElement('span'), dot = document.createElement('i'), v = document.createElement('b'), x = document.createElement('button');
    row.className = 'cmp-row';
    dot.style.background = c.color;
    v.textContent = pct == null ? '…' : `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
    v.className = pct > 0 ? 'up' : pct < 0 ? 'down' : '';
    x.type = 'button';
    x.textContent = '×';
    x.title = `Stop comparing ${c.sym}`;
    x.onclick = () => cmpRemove(c.sym);
    row.append(dot, `${c.sym} `, v, x);
    return row;
  }));
}
function cmpSave(list) {
  const t = S.tabs[S.tab];
  if (!t) return;
  if (list.length && !t.cmp?.length) t.cmpMode = local.get('scaleMode', '');   // the scale before: back to it after
  if (list.length) t.cmp = list; else delete t.cmp;
  saveTabs();
}
function cmpAsk() {   // the ⊕ Compare button and the chart's menu: the symbol search, picking a symbol to compare
  if (!isTime() || S.replay) { toast(S.replay ? 'Leave replay first' : 'Compare works on time charts (minutes, hours, days)'); return; }
  if (cmpList().length >= CMP_MAX) { toast(`${CMP_MAX} symbols at most: remove one (× in the legend)`); return; }
  quickOpen('', true);
}
function cmpAdd(pick) {
  const sym = chartSym(pick);
  if (!sym) { toast(`No chart for ${pick}`); return; }
  if (sym === S.symbol || cmpList().includes(sym)) { toast(`${sym} is on the chart already`); return; }
  if (cmpList().length >= CMP_MAX) return;
  cmpSave([...cmpList(), sym]);
  cmpLoad();
}
$('#cmp-btn').onclick = (e) => { e.stopPropagation(); cmpAsk(); };
function cmpRemove(sym) {
  const t = S.tabs[S.tab], list = cmpList().filter((x) => x !== sym);
  const back = !list.length ? t?.cmpMode ?? '' : null;
  cmpSave(list);
  if (back != null) { delete t.cmpMode; saveTabs(); setScaleMode(back === 'log' ? PSM.Logarithmic : back === 'pct' ? PSM.Percentage : PSM.Normal); }
  cmpLoad();
}

function setSymbol(sym) {
  const c = chartSym(sym);
  if (TK_MULTI) { if (c) workspaces.toActive({ type: 'symbol', sym: c }); return; }   // the chart last clicked
  if (!c || c === S.symbol) return;
  if (S.replay && isExtSym(c)) replayExit();   // replay runs on this app's own trades
  S.symbol = c; local.set('sym', c); renderSymBtn();
  onSymbolChanged();
  subscribe();
  tabSync();
}

// ---- chart tabs ------------------------------------------------------------------------------------------------
function saveTabs() { local.set('chartTabs', JSON.stringify(S.tabs)); local.set('chartTab', String(S.tab)); }
function tabSync() {   // the chart changed symbol or timeframe: so did the open tab
  cellPost('state');
  if (TK_MULTI) return;   // this page's symbol follows the active chart; its tabs are the first chart's
  const t = S.tabs[S.tab];
  if (t && t.sym === S.symbol && t.spec === S.spec) return;
  S.tabs[S.tab] = { ...t, sym: S.symbol, spec: S.spec };   // a renamed tab keeps its name
  saveTabs();
  renderTabs();
}
// As TradingView's tabs: click opens, double-click (or F2) renames, drag moves, right-click (or a long press) has the
// rest; middle-click closes.
function renderTabs() {
  $('#ctabs-list').replaceChildren(...S.tabs.map((t, i) => {
    const tab = document.createElement('div'), nm = document.createElement('span'), b = document.createElement('b');
    const what = `${t.sym} ${specLabel(t.spec)}`;
    tab.className = 'ctab';
    tab.classList.toggle('on', i === S.tab);
    tab.classList.toggle('named', !!t.name);
    tab.classList.toggle('linked', !!t.link);
    tab.dataset.i = i;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(i === S.tab));
    tab.tabIndex = 0;
    tab.title = `${t.name ? `${t.name}: ` : ''}${what}. ${t.link ? 'Linked: the shared indicators. ' : 'Its own indicators. '}${t.drawLocal ? 'New drawings stay on this tab. ' : ''}Double-click to rename, drag to move, right-click to close and more`;
    nm.className = 'nm';
    if (t.name) {
      const sm = document.createElement('small');
      b.textContent = t.name;
      sm.textContent = what;
      nm.append(b, sm);
    } else {
      b.textContent = t.sym;
      nm.append(b, specLabel(t.spec));
    }
    tab.onclick = () => { if (Date.now() > tabDrag.until) openTab(i); };   // not the click that ends a drag or long press
    tab.ondblclick = () => renameTab(i);
    tab.onkeydown = (e) => tabKey(e, i);
    tab.onauxclick = (e) => { if (e.button === 1) { e.preventDefault(); closeTab(i); } };
    tab.oncontextmenu = (e) => { e.preventDefault(); tabMenu(i, e.clientX, e.clientY); };
    tab.onpointerdown = (e) => tabPointer(e, i);
    tab.append(nm);   // no ✕ to hit by mistake: Close is in its menu (right-click, or a long press on a phone)
    return tab;
  }));
  $('#ctab-add').disabled = S.tabs.length >= TABS_MAX;
  $('#ctabs-list .ctab.on')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
function openTab(i) {
  if (i === S.tab || !S.tabs[i]) return;
  if (S.replay && S.tab >= 0) { toast('Leave replay first'); return; }
  const was = S.tabs[S.tab];
  viewSave(true);   // where the tab was
  S.tab = i;
  S.viewWant = S.views[S.tabs[i].id] || null;
  saveTabs();
  renderTabs();
  if (!(was?.link && S.tabs[i].link)) applyStudyState(ownTab() ? ownTab().own : sharedStudies());   // its indicators
  drawings.select(null);   // and its drawings (the symbol's, and its own)
  drawings.update();
  const t = S.tabs[i], sym = chartSym(t.sym) || S.symbol, rth = applyLook(t.look);   // its chart settings
  if (sym !== S.symbol) {
    if (t.spec !== S.spec) { S.spec = t.spec; local.set('spec', t.spec); renderTf(); }
    setSymbol(sym);
  } else if (t.spec !== S.spec) setSpec(t.spec);
  else if (rth) subscribe();   // only RTH / all hours differs: the bars again
  else { viewApply(S.viewWant); S.viewWant = null; amtFollow(); cmpLoad(); }   // the same bars: its view now (its Toolkit settings, its Compare lines)
  tabSync();
}
// A tab's look on the chart: its chart settings, price bars, scale mode; RTH or all hours set for the next load (true
// when that changed, so the caller loads the bars again).
function applyLook(lk) {
  if (!lk) return false;
  applyCs(lk.cs || {});
  if (!!lk.barsOff !== S.barsOff) setBarsOff(!!lk.barsOff);
  const mode = lk.scale === 'log' ? PSM.Logarithmic : lk.scale === 'pct' ? PSM.Percentage : PSM.Normal;
  if (PS().options().mode !== mode) setScaleMode(mode);
  const fp = fpFrom(lk.fp || {});
  if (JSON.stringify(fp) !== JSON.stringify(S.fpSet)) { S.fpSet = fp; fpSettingsChanged(); renderFpMenu(); }
  if ((lk.amt || '') !== local.get('amtCollapsed', '')) { local.set('amtCollapsed', lk.amt || ''); renderAmtDash(); }
  if (!!lk.rth === S.rth) return false;
  S.rth = !!lk.rth;
  local.set('rthOnly', S.rth ? '1' : '0');
  renderRth();
  return true;
}
const lookNow = () => ({ cs: { ...S.cs }, barsOff: !!S.barsOff, rth: !!S.rth, scale: local.get('scaleMode', ''), fp: { ...S.fpSet },
  amt: local.get('amtCollapsed', '') });
function addTab(copy = S.tab, pick = true) {   // pick: then choose its symbol (Esc keeps the copied one)
  if (S.replay) { toast('Leave replay first'); return; }
  if (S.tabs.length >= TABS_MAX) { toast(`${TABS_MAX} tabs at most`); return; }
  const from = S.tabs[copy] || { sym: S.symbol, spec: S.spec };
  const ind = from.link ? { link: true } : { own: JSON.parse(JSON.stringify(copy === S.tab ? studySnapshot() : from.own || sharedStudies())) };
  const look = JSON.parse(JSON.stringify(copy === S.tab || !from.look ? lookNow() : from.look));   // its chart settings too
  S.tabs.splice(copy + 1, 0, { id: newTabId(), sym: from.sym, spec: from.spec, ...ind, ...(from.drawLocal ? { drawLocal: true } : {}), look,
    ...(from.cmp?.length ? { cmp: [...from.cmp], cmpMode: from.cmpMode || '' } : {}) });
  if (copy === S.tab) {
    S.tab += 1;
    saveTabs();
    renderTabs();
    drawings.select(null);   // a new tab: the one before's own drawings go
    drawings.update();
    if (pick) quickOpen('');
  } else {
    if (copy < S.tab) S.tab += 1;
    saveTabs();
    openTab(copy + 1);
  }
}
function closeTab(i) {
  if (S.tabs.length < 2) return;
  if (S.replay && i === S.tab) { toast('Leave replay first'); return; }   // the next tab's studies would mix with replay's
  const was = S.tab;
  S.tabs.splice(i, 1);
  if (i === was) { S.tab = -1; openTab(Math.min(i, S.tabs.length - 1)); return; }
  if (i < was) S.tab = was - 1;
  saveTabs();
  renderTabs();
}
// Keeps the tabs in `keep` (indexes), in order; the open one stays open if it is kept, else the first kept opens.
function keepTabs(keep) {
  if (S.replay && !keep.includes(S.tab)) { toast('Leave replay first'); return; }
  const open = S.tabs[S.tab];
  S.tabs = keep.map((i) => S.tabs[i]);
  const j = S.tabs.indexOf(open);
  if (j >= 0) { S.tab = j; saveTabs(); renderTabs(); } else { S.tab = -1; openTab(0); }
}
function moveTab(from, to) {
  to = Math.max(0, Math.min(S.tabs.length - 1, to));
  if (from === to || !S.tabs[from]) return;
  const open = S.tabs[S.tab], [t] = S.tabs.splice(from, 1);
  S.tabs.splice(to, 0, t);
  S.tab = S.tabs.indexOf(open);
  saveTabs();
  renderTabs();
  $(`#ctabs-list .ctab[data-i="${to}"]`)?.focus();
}
// In place, as TradingView renames a tab: Enter keeps it, Esc cancels, empty goes back to symbol and timeframe.
function renameTab(i) {
  const tab = $(`#ctabs-list .ctab[data-i="${i}"]`), t = S.tabs[i];
  if (!tab || !t) return;
  const inp = Object.assign(document.createElement('input'), { type: 'text', value: t.name || '', maxLength: TAB_NAME_MAX,
    placeholder: `${t.sym} ${specLabel(t.spec)}`, className: 'ctab-in', spellcheck: false, autocomplete: 'off' });
  inp.setAttribute('aria-label', 'Tab name');
  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    if (save) {
      const name = inp.value.trim().slice(0, TAB_NAME_MAX);
      if (name) S.tabs[i] = { ...S.tabs[i], name }; else { const { name: _, ...rest } = S.tabs[i]; S.tabs[i] = rest; }
      saveTabs();
    }
    renderTabs();
  };
  inp.onkeydown = (e) => {
    e.stopPropagation();   // typing a name is not chart shortcuts
    if (e.key === 'Enter') finish(true);
    if (e.key === 'Escape') finish(false);
  };
  inp.onblur = () => finish(true);
  inp.onclick = inp.ondblclick = inp.onpointerdown = (e) => e.stopPropagation();
  tab.querySelector('.nm').replaceWith(inp);
  inp.focus();
  inp.select();
}
// What the chart shows now, as a tab keeps it.
function studySnapshot() {
  return { st: { ...S.st, ...S.replay?.hidden }, inds: S.indCfg.map((c) => ({ ...c })), layers: [...S.layers], hidden: { ...S.stHidden },
    set: JSON.parse(JSON.stringify(tabSet())), avwaps: JSON.parse(JSON.stringify(S.av)), vwaps: JSON.parse(JSON.stringify(S.vwSet)),
    orngs: JSON.parse(JSON.stringify(S.orSet)) };
}
// Shows a tab's indicators (its own, or the shared set): studies on and off, indicators, order, hidden, settings.
function applyStudyState(t) {
  indDlg.open(false);   // its settings were the other tab's
  const was = indSnap();   // what is drawn, before the instances below take the new tab's sets
  S.stHidden = t.hidden && typeof t.hidden === 'object' ? { ...t.hidden } : {};
  const st = studiesFrom(t.st);
  for (const k of Object.keys(STUDY_DEFAULTS)) if (S.st[k] !== st[k]) { S.st[k] = st[k]; studiesChanged(k); }
  instFollow(st, false);
  const inds = indsFrom(t.inds);
  if (JSON.stringify(inds) !== JSON.stringify(S.indCfg)) { S.indCfg = inds; indsChanged(); }
  avFollow(t.avwaps);
  vwFollow(t.vwaps, st);
  orFollow(t.orngs, st);
  setLayers(Array.isArray(t.layers) ? t.layers : []);
  indApply(was);
  renderStudiesMenu();
  legend(S.lastBar);
}
// The other HTF EMAs and volume profiles of a tab or template (st): the chart's go where st has none, and st's are put
// on, on or off as st has them (save: what a template brings is saved; a tab's own are saved already).
function instFollow(st, save) {
  for (const k of Object.keys(S.st)) if (INST_RE.test(k) && !(k in st)) { if (save) instRemove(k); else { instDrop(k); studiesChanged(k); } }
  for (const k of Object.keys(st)) {
    if (!INST_RE.test(k) || S.st[k] === st[k]) continue;
    S.st[k] = st[k];
    indSets();
    studiesChanged(k);
  }
}
// Linked: the tab shows the chart's shared indicators (and its changes go there); unlinked: its own, starting from
// what it shows now.
function setTabLink(i, link) {
  const t = S.tabs[i];
  if (!t || !!t.link === link) return;
  if (link) { delete t.own; t.link = true; } else {   // what it shows now (read while it still reads the shared set)
    const own = JSON.parse(JSON.stringify(i === S.tab ? studySnapshot() : sharedStudies()));
    delete t.link;
    t.own = own;
  }
  saveTabs();
  renderTabs();
  if (i === S.tab) { applyStudyState(link ? sharedStudies() : t.own); amtFollow(); }
  toast(link ? 'This tab shows the shared indicators (with every linked tab)' : 'This tab has its own indicators now');
}
function tabMenu(i, cx, cy) {
  const t = S.tabs[i], n = S.tabs.length;
  if (!t) return;
  showMenu(cx, cy, [
    { label: 'Rename…', fn: () => renameTab(i), key: 'F2' },
    ...(t.name ? [{ label: `Name: back to ${t.sym} ${specLabel(t.spec)}`, fn: () => { const { name: _, ...rest } = S.tabs[i]; S.tabs[i] = rest; saveTabs(); renderTabs(); } }] : []),
    { label: 'Duplicate', fn: () => addTab(i, false), disabled: n >= TABS_MAX },
    'sep',
    { label: 'Own indicators (off: linked to the shared set)', check: !t.link, fn: () => setTabLink(i, !t.link) },
    { label: 'New drawings on this tab only', check: !!t.drawLocal, fn: () => { if (t.drawLocal) delete t.drawLocal; else t.drawLocal = true; saveTabs(); renderTabs(); } },
    'sep',
    { label: 'Move left', fn: () => moveTab(i, i - 1), disabled: i === 0, key: 'Shift+←' },
    { label: 'Move right', fn: () => moveTab(i, i + 1), disabled: i === n - 1, key: 'Shift+→' },
    'sep',
    { label: 'Close', fn: () => closeTab(i), disabled: n < 2, key: 'Del' },
    { label: 'Close other tabs', fn: () => keepTabs([i]), disabled: n < 2 },
    { label: 'Close tabs to the right', fn: () => keepTabs(S.tabs.map((_, j) => j).filter((j) => j <= i)), disabled: i === n - 1 },
  ]);
}
function tabKey(e, i) {
  const go = (j) => $(`#ctabs-list .ctab[data-i="${j}"]`)?.focus();
  const k = e.key, menuKey = k === 'ContextMenu' || (e.shiftKey && k === 'F10');
  if (!['Enter', ' ', 'F2', 'Delete', 'ArrowLeft', 'ArrowRight'].includes(k) && !menuKey) return;
  e.preventDefault();
  e.stopPropagation();   // not the chart's keys (arrows scroll it, Delete removes a drawing)
  if (k === 'Enter' || k === ' ') openTab(i);
  else if (k === 'F2') renameTab(i);
  else if (k === 'Delete') closeTab(i);
  else if (menuKey) { const r = e.currentTarget.getBoundingClientRect(); tabMenu(i, r.left, r.bottom); }
  else {
    const j = i + (k === 'ArrowLeft' ? -1 : 1);
    if (e.shiftKey) moveTab(i, j); else go(Math.max(0, Math.min(S.tabs.length - 1, j)));
  }
}
// Dragging a tab: with a mouse or pen it moves once it has gone 5 px; on a touch screen the bar scrolls instead, and a
// long press opens the tab's menu (Move left / right). Listeners on the document: the tab moves in the page while
// dragged, which would lose a capture on it.
const tabDrag = { moved: false, until: 0 };
function tabPointer(e, i) {
  if (e.target.closest('.x, input') || e.button !== 0) return;
  const tab = e.currentTarget, x0 = e.clientX, y0 = e.clientY;
  tabDrag.moved = false;
  if (e.pointerType === 'touch') {
    const timer = setTimeout(() => { tabDrag.until = Date.now() + 800; tabMenu(i, x0, y0 + 12); }, 550);
    const stop = () => { clearTimeout(timer); document.removeEventListener('pointermove', far); document.removeEventListener('pointerup', stop); document.removeEventListener('pointercancel', stop); };
    const far = (ev) => { if (Math.abs(ev.clientX - x0) > 8 || Math.abs(ev.clientY - y0) > 8) stop(); };
    document.addEventListener('pointermove', far);
    document.addEventListener('pointerup', stop);
    document.addEventListener('pointercancel', stop);
    return;
  }
  const list = $('#ctabs-list'), open = S.tabs[S.tab];
  let order = S.tabs.map((_, j) => j);
  const move = (ev) => {
    if (!tabDrag.moved) {
      if (Math.abs(ev.clientX - x0) < 5) return;
      tabDrag.moved = true;
      tab.classList.add('drag');
      document.body.classList.add('tab-dragging');
    }
    // the tab goes before the first other tab whose middle is right of the pointer
    const others = [...list.children].filter((c) => c !== tab);
    const before = others.find((c) => { const r = c.getBoundingClientRect(); return ev.clientX < r.left + r.width / 2; });
    if (before ? tab.nextSibling !== before : list.lastChild !== tab) list.insertBefore(tab, before || null);
  };
  const up = () => {
    document.removeEventListener('pointermove', move);
    document.removeEventListener('pointerup', up);
    document.removeEventListener('pointercancel', up);
    if (!tabDrag.moved) return;
    tab.classList.remove('drag');
    document.body.classList.remove('tab-dragging');
    order = [...list.children].map((c) => Number(c.dataset.i));
    S.tabs = order.map((j) => S.tabs[j]);
    S.tab = S.tabs.indexOf(open);
    saveTabs();
    renderTabs();
    tabDrag.until = Date.now() + 300;
    tabDrag.moved = false;
  };
  document.addEventListener('pointermove', move);
  document.addEventListener('pointerup', up);
  document.addEventListener('pointercancel', up);
}
$('#ctab-add').onclick = () => addTab();
renderTabs();
function applyPriceFormat() {
  const i = inst(), priceFormat = bondTick(i.symbol) ? { type: 'custom', minMove: i.tick_size, formatter: (p) => bond32(p, i.tick_size) }
    : { type: 'price', precision: i.decimals, minMove: i.tick_size };
  S.priceFormat = priceFormat;   // the lines made later too (another HTF EMA)
  candles.applyOptions({ priceFormat });
  Object.values(S.vwx).forEach((x) => Object.values(x.lines).forEach((l) => l.applyOptions({ priceFormat })));
  Object.values(S.avx).forEach((x) => Object.values(x.lines).forEach((l) => l.applyOptions({ priceFormat })));
  hemaLines().forEach((l) => l.applyOptions({ priceFormat }));
  dsmaLines.forEach((l) => l.applyOptions({ priceFormat }));
}
function onSymbolChanged() {
  avSymbolChanged();
  renderRth();
  applyPriceFormat();
  indsBuild();
  indSets();
  instKeys('lines').forEach((k) => llPrimOf(k).update());
  renderPlanLines(false);   // also on each hello: the same symbol's edits stay
  S.lvStatus = null;
  loadPlanLevels();
  S.rangeProfile = null;
  rangePrim.update();
  applyStudyVisibility();
  drawLevels(); alertPrim.update(); watch.markActive();
  renderAmtMenu();
  indDlg.refresh();   // an open Indicators dialog: the symbol's own settings (the AMT Toolkit's alert settings too)
}
function setSpec(spec) {
  if (!SPEC_RE.test(spec)) { toast(`Bad bar type "${spec}". Use 5m, 4h, 1D, 1W, 1M, 2000t, 5000v, 16r`); return; }
  if (TK_MULTI) { workspaces.toActive({ type: 'spec', spec }); return; }
  if (!specOk(spec)) {
    toast(`${S.symbol}: ${extSource(S.symbol) === 'yahoo' ? 'time bars only: minutes and hours up to 24h, days, weeks, months' : `comes in ${EXT_SPECS[extSource(S.symbol)].join(', ')}`}`);
    return;
  }
  if (spec === S.spec) return;
  if (typeof journalStay === 'function') journalStay();   // a journal trade in view stays in view
  S.spec = spec; local.set('spec', spec); renderTf(); subscribe(); tabSync();
}
function setPlacing(on) {
  S.placing = on;
  $('#place').classList.toggle('on', on);
  $('#chart-wrap').classList.toggle('placing', on);
}

$('#sym').onclick = () => quickOpen('');
$('#place').onclick = () => setPlacing(!S.placing);
// ETH / RTH: all Globex hours, or the instrument's regular hours only (bars count from the RTH open, as on a
// NinjaTrader chart with an RTH trading-hours template).
function renderRth() {
  const b = $('#rth-btn');
  b.textContent = S.rth ? 'RTH' : 'ETH';
  b.classList.toggle('on', S.rth);
  document.querySelectorAll('#cs-rth button').forEach((x) => x.classList.toggle('on', (x.dataset.v === 'rth') === S.rth));
  b.title = S.rth ? `Regular hours only (${exch().rth ? zoneTimes(exch().rth.join('-'), exch().tz) : 'all hours: no RTH for this symbol'}). Click for all hours.`
    : `All hours${S.ext ? '' : ' (Globex)'}. Click for regular hours only.`;
}
function setRth(on) {
  if (on === S.rth) return;
  if (typeof journalStay === 'function') journalStay();   // a journal trade in view stays in view
  S.rth = on;
  local.set('rthOnly', S.rth ? '1' : '0');
  lookStore('rth', on);
  renderRth();
  subscribe();
  cellPost('state');
}
$('#rth-btn').onclick = () => setRth(!S.rth);
renderRth();

// ---- studies menu ------------------------------------------------------------------------
function renderStudiesMenu() {
  // drawn from this app's own trades: not on a free-data chart (a stock's volume profiles from IBKR's bars: vpOnExt)
  const ext = (k) => !!S.ext && k in EXT_OFF && !vpOnExt(k);
  document.querySelectorAll('input[data-st]').forEach((el) => {
    el.checked = !!S.st[el.dataset.st];
    el.disabled = (!!S.replay && el.dataset.st in REPLAY_OFF) || ext(el.dataset.st);
  });
  document.querySelectorAll('#st-menu .seg[data-st]').forEach((seg) => seg.querySelectorAll('button')
    .forEach((b) => { b.classList.toggle('on', b.dataset.v === S.st[seg.dataset.st]); b.disabled = ext(seg.dataset.st); }));
  $('#st-ext').hidden = !S.ext;
  $('#st-ext').textContent = extMinutes()
    ? `Free-data chart: the volume profiles (AAVP, PVP, SVP) run on ${S.symbol}'s history from Interactive Brokers; the other Tatanka studies, VWAP and profiles need this app's own futures trades, so they show on the live futures charts.`
    : 'Free-data chart: the Tatanka studies, VWAP and profiles need this app\'s own futures trades, so they show on the live futures charts.';
  stRender();
}
function studiesChanged(key) {
  if (key in ST_MODES && S.st[key] !== 'off') S.st._modes = { ...S.st._modes, [key]: S.st[key] };   // what it turns back on with: this chart's
  if (key in S.stHidden && S.st[key] && S.st[key] !== 'off') { delete S.stHidden[key]; saveHidden(); }
  if (TK_MULTI) { workspaces.toActive({ type: 'study', key, on: S.st[key] }); return; }   // the active chart's
  cellPost('state');
  const st = S.replay ? { ...S.st, ...S.replay.hidden } : S.st;
  if (!studyStore('st', { ...st })) local.set('studies', JSON.stringify(st));
  renderStudiesMenu();
  if (key === 'lv') drawLevels();
  if (key === 'lvidx') ixSync();
  if (key === 'econ') { if (S.st.econ && !S.cal.at) calLoad(); econPrim.update(); }
  if (key === 'heads' && typeof heads !== 'undefined') heads.study();   // the headline marks (headlines.js)
  if (key === 'right') fetchRange();
  if (key === 'fp') { fpLayout(); fpSchedule(0); }
  if (key === 'amt') {
    amtLayout();
    if (S.st.amt) amtRequest(); else { send({ op: 'amt_off', id: S.subId }); S.amt = null; }
    drawLevels();
    renderAmtMenu();
  }
  if (key === 'amt' || key === 'amtDash') { renderAmtDash(); amtPrim.update(); }
  if (key === 'tpo') tpoRequest(true);
  if (VP_KINDS.includes(baseOf(key)) && key in S.st) vpRequest(key, true);   // (not one just taken off: instDrop)
  if (key === 'gap') { gapRequest(true); renderGapMenu(); }
  if (key === 'ifthen') { amtLayout(); if (S.st.ifthen) ifRequest(); renderIfInfo(); ifPrim.update(); }
  if (baseOf(key) === 'hema' && key in S.st) {   // taken off or put on: anew (not one left on)
    if (!S.st[key] || !hemaOf(key).data) hemaReset(key);
    if (S.st[key]) hemaRequest(key); else hemaDraw(key);
  }
  if (key === 'dsma') { amtLayout(); if (S.st.dsma) dsmaRequest(); else { S.dsma = null; dsmaDraw(); } }
  if (baseOf(key) === 'lines' && key in S.st) { llPrimOf(key).update(); renderLlInfo(key); }
  if (key === 'big') { tapeSync(); bigSchedule(0); bigPrim.update(); }
  if (key === 'fills') fillsSchedule(0);
  if (TATANKA_SET.includes(baseOf(key))) indDlg.refresh();
  if (key === 'amt' || key === 'amtDash') gapPrim.update();   // the gap table moves below the AMT dashboard
  applyStudyVisibility();
  legend(S.lastBar);
  rangePrim.update();
}
const replayBlocks = (k) => { if (!S.replay || !(k in REPLAY_OFF)) return false; toast('Not during replay: it is drawn from later data'); renderStudiesMenu(); return true; };
// Another HTF EMA or volume profile on the chart (the Studies menu's + Add another): the next free key ('pvp_2'),
// starting from the first one's settings on this chart, its Settings open. On a layout's page, the chart last clicked's.
function instAdd(base) {
  if (instKeys(base).length >= INST_MAX) { toast(`Up to ${INST_MAX} of each on a chart`); return null; }
  let n = 2;
  while (`${base}_${n}` in S.st) n += 1;
  const k = `${base}_${n}`;
  if (TK_MULTI) { S.st[k] = true; workspaces.toActive({ type: 'study', key: k, on: true }); stRender(); return k; }
  instPut(k, tabSet()[base]);
  return k;
}
// Another of a study (HTF EMA 2) keeps only what differs from the study's starting settings: before those change
// (Apply to all charts on the first), each one on this chart is saved as what it shows, against the new ones: on
// every tab with its own studies and in the linked tabs' set (tkInstFreeze, layout.js; f: { nt, was, now }). Once
// each: the other charts of a layout do theirs ('indall'), so the page around them none. What it returns puts them
// back as they were (the server refused the new starting settings), each tab and the shared set not changed since.
function instFreeze(b, f) {
  if (!f || TK_MULTI) return null;
  const moved = [];   // [tab, its set before, after]
  for (const t of S.tabs) {
    if (!t.own) continue;
    const before = t.own.set, old = before || {}, set = tkInstFreeze(old, { ...(t.own.st || {}), ...(t === ownTab() ? S.st : {}) }, b, f);
    if (set !== old) { t.own = { ...t.own, set }; moved.push([t, before, set]); }
  }
  if (moved.length) saveTabs();
  const was = S.sharedSet, set = tkInstFreeze(was, { ...rawLocal('studies', {}), ...(ownTab() ? {} : S.st) }, b, f);
  const shared = set !== was;
  if (shared) { S.sharedSet = set; local.set('indSet', JSON.stringify(set)); }
  if (!moved.length && !shared) return null;
  indApply();
  cellPost('state');
  return () => {
    let n = 0;
    for (const [t, old, now] of moved) if (S.tabs.includes(t) && t.own?.set === now) { t.own = { ...t.own, set: old }; n += 1; }
    if (n) saveTabs();
    if (shared && S.sharedSet === set) { S.sharedSet = was; local.set('indSet', JSON.stringify(was)); n += 1; }
    if (!n) return;
    indApply();
    cellPost('state');
  };
}
function instPut(k, from) {   // one added: on, with these settings (what differs from the starting ones), if any
  if (!INST_RE.test(k) || k in S.st || instKeys(baseOf(k)).length >= INST_MAX) return;
  S.st[k] = true;
  indSets();
  if (from && Object.keys(from).length) tabSetSave(k, JSON.parse(JSON.stringify(from)));
  studiesChanged(k);
  setLayers(S.layers);   // its layer next to the first one's
}
// One taken off (its box unticked, Remove): its settings go too. instDrop: only off this chart's view (a tab switch to
// one without it), what is saved left alone.
function instRemove(k) {
  if (!INST_RE.test(k) || !(k in S.st)) return;
  if (TK_MULTI) { delete S.st[k]; workspaces.toActive({ type: 'study', key: k, on: null }); stRender(); return; }
  if (k in S.stHidden) { delete S.stHidden[k]; saveHidden(); }
  instDrop(k);   // first: nothing asks for it again
  if (k in tabSet()) tabSetSave(k, null);
  studiesChanged(k);
  setLayers(S.layers);
  if (stOpen === k) stOpen = '';
}
function instDrop(k) {
  delete S.st[k];
  const h = S.hx[k];
  if (h) { chart.removeSeries(h.line); delete S.hx[k]; }
  const p = vpPrims[k] || llPrims[k];
  if (p) { candles.detachPrimitive(p); delete vpPrims[k]; delete llPrims[k]; }
  for (const o of [S.vp, S.vpErr, vpHeld, vpBusy, S.vpLive, vpTouchMemo]) delete o[k];   // and its live values, its touches
  indSets();
  legend(S.lastBar);
}
document.querySelectorAll('input[data-st]').forEach((el) => {   // the Studies menu and the Plan tab
  el.onchange = () => { if (replayBlocks(el.dataset.st)) return; S.st[el.dataset.st] = el.checked; studiesChanged(el.dataset.st); };
});
document.querySelectorAll('#st-menu .seg[data-st] button').forEach((b) => {   // (not the AMT Toolkit's Profile period)
  b.onclick = () => { if (replayBlocks(b.parentElement.dataset.st)) return; S.st[b.parentElement.dataset.st] = b.dataset.v; studiesChanged(b.parentElement.dataset.st); };
});
function openSt(open) {
  const menu = $('#st-menu');
  menu.hidden = !open;
  menu.style.marginLeft = '';
  $('#st-btn').setAttribute('aria-expanded', String(open));
  if (open) {
    openTf(false);
    $('#st-q').value = '';
    renderStudiesMenu(); renderTatankaMenu(); renderFpMenu(); renderBigMenu();
    const past = menu.getBoundingClientRect().right - (document.documentElement.clientWidth - 8);   // (a narrow window, a tablet upright: back inside its right edge)
    if (past > 0) menu.style.marginLeft = `${-Math.ceil(past)}px`;
    if (matchMedia('(hover: hover)').matches) $('#st-q').focus();   // not on a phone: no keyboard popping up
  }
}

// ---- the Studies menu: a search, one row per study, and a study's settings only once it is opened -----------------
const ST_MODES = { right: 'visible', fp: 'bidask' };   // studies with modes: the one they turn on with
const ST_GROUPS = ['Tatanka', 'Price and levels', 'Volume', 'Moving averages', 'Bands and channels', 'Oscillators', 'Trend and volatility', 'Other'];
const ST_CAT = [
  { id: 'amt', name: 'Tatanka AMT Toolkit', group: 'Tatanka', key: 'amt', panel: 'amt', kw: 'auction market theory volume profile dashboard ib npoc levels' },
  { id: 'ifthen', name: 'If/Then Bias Table', group: 'Tatanka', key: 'ifthen', panel: 'ifthen', kw: 'bias plan' },
  { id: 'lines', name: 'Level Lines', group: 'Tatanka', key: 'lines', panel: 'lines', kw: 'range custom lines' },
  { id: 'gap', name: 'Gap Analysis', group: 'Tatanka', key: 'gap', panel: 'gap', kw: 'gaps fill' },
  { id: 'hema', name: 'HTF EMA', group: 'Tatanka', key: 'hema', panel: 'hema', kw: 'higher timeframe moving average' },
  { id: 'dsma', name: 'Daily SMA x4', group: 'Tatanka', key: 'dsma', panel: 'dsma', kw: 'daily simple moving averages 8 21 50 200 sma' },
  { id: 'tpo', name: 'TPO Profile', group: 'Tatanka', key: 'tpo', panel: 'tpo', kw: 'market profile letters single prints' },
  { id: 'aavp', name: 'Auto Anchored Volume Profile', group: 'Tatanka', key: 'aavp', panel: 'aavp', kw: 'aavp vp poc value area year quarter month week anchor' },
  { id: 'pvp', name: 'Periodic Volume Profile', group: 'Tatanka', key: 'pvp', panel: 'pvp', kw: 'pvp vp poc value area daily weekly monthly naked touched' },
  { id: 'prof', name: 'Session Volume Profile', group: 'Tatanka', key: 'prof', panel: 'prof', kw: 'svp vp poc value area session rth' },
  { id: 'pline', name: 'Price line', group: 'Price and levels', cs: 'priceLine', kw: 'last price' },
  { id: 'fills', name: 'Your fills', group: 'Price and levels', key: 'fills', panel: 'fills', kw: 'executions trades journal' },
  { id: 'lv', name: 'Daily levels', group: 'Price and levels', key: 'lv', kw: 'support resistance pivot plan file link paste' },
  { id: 'lvidx', name: 'ES levels on SPX', group: 'Price and levels', key: 'lvidx', panel: 'lvidx',
    kw: 'spx ndx nq index cash basis s&p nasdaq daily levels converted support resistance pivot' },
  { id: 'econ', name: 'Economic events', group: 'Price and levels', key: 'econ', panel: 'econ', kw: 'calendar news cpi fomc payrolls' },
  { id: 'orng', name: 'Opening range and session levels', group: 'Price and levels', key: 'orng', panel: 'orng',
    kw: 'orb opening range breakout initial balance ib extensions session high low open mid rth open prior day pdh pdl close week month levels sessions boxes asia tokyo london new york overnight onh onl killzone' },
  { id: 've', name: 'VWAP (session)', group: 'Volume', key: 've', panel: 'vwap', kw: 'volume weighted average price bands week month quarter year anchor period' },
  { id: 'vr', name: 'VWAP (RTH)', group: 'Volume', key: 'vr', panel: 'vwap', kw: 'volume weighted average price bands regular hours' },
  { id: 'avwap', name: 'Anchored VWAP', group: 'Volume', anchor: true, panel: 'avwap', kw: 'volume weighted average price' },
  { id: 'right', name: 'Volume profile (right edge)', group: 'Volume', key: 'right', panel: 'right', kw: 'visible range vrvp composite poc' },
  { id: 'fp', name: 'Footprint', group: 'Volume', key: 'fp', panel: 'fp', kw: 'order flow bid ask delta imbalance' },
  { id: 'big', name: 'Big trades', group: 'Volume', key: 'big', panel: 'big', kw: 'bubbles large orders block' },
  ...Object.entries(IND_DEFS).map(([t, d]) => ({ id: `i:${t}`, name: d.long || d.name, group: d.group, ind: t, panel: 'ind', kw: d.kw || '' })),
].map((it, k) => [it, k]).sort((a, b) => ST_GROUPS.indexOf(a[0].group) - ST_GROUPS.indexOf(b[0].group) || a[1] - b[1]).map(([it]) => it);   // each group together
// Ready-made settings of a row above, found by a search only, under the name people look for them by: its tick puts a copy
// with them on the chart, or takes the ones that have them off. own: the words that bring it up; v: a standard
// indicator's inputs as its dialog has them; set: the opening range's windows (OR_SETS).
const ST_READY = [
  ...[['Fibonacci', 'fibonacci fib'], ['Woodie', 'woodie woodies'], ['DeMark', 'demark']].map(([x, own]) => ({ id: `r:${x}`, name: `Pivot points, ${x}`, group: 'Price and levels', ind: 'pivots', v: { ma_kind: x }, own, kw: 'pivots support resistance' })),
  { id: 'r:ao', name: 'Awesome Oscillator', group: 'Oscillators', ind: 'macd', v: IND_TV.macd.v, own: 'awesome ao accelerator bill', kw: 'williams macd' },
  { id: 'r:sessions', name: 'Asia, London, New York sessions', group: 'Price and levels', set: OR_SETS[0], own: 'asia asian tokyo london new york ny boxes killzone', kw: 'session high low' },
  { id: 'r:night', name: OR_SETS[1].name, group: 'Price and levels', set: OR_SETS[1], own: 'overnight onh onl globex', kw: 'session range' },
].map((x) => ({ ...x, ready: true }));
const stReadyIs = (it, c) => { if (c.type !== it.ind) return false; const now = indStdValues(c); return Object.entries(it.v).every(([k, x]) => now[k] === x); };
// The rows: ST_CAT, with another of an HTF EMA or volume profile (instAdd) after the ones before it, numbered, and the
// chart's other VWAPs (vwAdd) after the RTH VWAP; each VWAP named by its anchor period ("VWAP (week)").
function stCat() {
  const out = [];
  for (const it of ST_CAT) {
    out.push(isVw(it.key) ? { ...it, name: vwName(it.key) } : it);
    if (MULTI.includes(it.key)) for (const k of instKeys(it.key).slice(1)) out.push({ ...it, id: k, key: k, name: `${it.name} ${instNo(k)}`, inst: true });
    if (it.key === 'vr') for (const k of vwKeys().slice(2)) out.push({ ...it, id: k, key: k, name: vwName(k), inst: true, kw: `${it.kw} week month quarter year anchor period` });
    if (it.key === 'orng') for (const k of orKeys().slice(1)) out.push({ ...it, id: k, key: k, name: orName(k), inst: true });
  }
  return out;
}
const stItem = (id) => stCat().find((x) => x.id === id);
let stOpen = '';   // the row whose settings show
// The mode a study turns back on with: the one it had on this chart (kept with its studies), else this browser's from
// before that was each chart's, else its first.
const stModeOf = (k) => S.st._modes?.[k] || local.get(`stMode.${k}`, ST_MODES[k]);
function stOn(it) {
  if (it.ready) return it.v ? S.indCfg.some((c) => stReadyIs(it, c)) : orKeys().some((k) => S.st[k] && orHas(k, it.set));
  if (it.cs) return !!S.cs[it.cs];
  if (it.anchor) return avShown().length > 0;
  if (it.ind) return S.indCfg.some((c) => c.type === it.ind);
  return it.key in ST_MODES ? !!S.st[it.key] && S.st[it.key] !== 'off' : !!S.st[it.key];
}
function stBlocked(it) {   // why it can't be switched now, or ''
  if (it.key === 'lvidx' && !(S.ext && ixPairOf(S.symbol))) return 'For a chart of SPX or NDX (ES or NQ levels on it)';
  if (S.ext && VP_KINDS.includes(baseOf(it.key))) {   // a stock's from IBKR's bars; on others, there are none to build them from
    return extMinutes() ? '' : `Needs this app's own futures trades: there are no 1-minute bars of ${S.symbol} here`;
  }
  if (S.ext && (baseOf(it.key) in EXT_OFF || it.anchor || isVw(it.key) || isOr(it.key) || it.set || it.ind === 'cvd' || it.ind === 'delta')) return "Needs this app's own futures trades";
  if (S.replay && it.key in REPLAY_OFF) return 'Not during replay: drawn from later data';
  return '';
}
function stSet(it, on) {
  if (it.ready) {
    if (it.v) { if (on) indAdd(it.ind, it.v); else { S.indCfg = S.indCfg.filter((c) => !stReadyIs(it, c)); indsChanged(); } }
    else if (on) orReady(it.set);
    else for (const k of orKeys().reverse()) if (S.st[k] && orHas(k, it.set)) stSet(stItem(k), false);
    return;
  }
  if (it.cs) { S.cs[it.cs] = on; csChanged(it.cs); stRender(); return; }
  if (it.anchor) {   // ticked: one at the bar tapped; unticked: this symbol's all go, as an indicator's do
    if (on) avTap(null);
    else { const n = avShown().length; S.av = S.av.filter((a) => !avShown().includes(a)); avChanged(); toast(`Removed ${n} anchored VWAP${n === 1 ? '' : 's'}`); }
    return;
  }
  if (it.ind) {
    if (on) indAdd(it.ind); else { S.indCfg = S.indCfg.filter((c) => c.type !== it.ind); indsChanged(); }
    return;
  }
  if (replayBlocks(it.key)) return;
  if (it.inst && !on) { if (VW_RE.test(it.key)) vwRemove(it.key); else if (OR_RE.test(it.key)) orRemove(it.key); else instRemove(it.key); return; }   // another of a study: unticked, it goes
  S.st[it.key] = it.key in ST_MODES ? (on ? stModeOf(it.key) : 'off') : on;
  studiesChanged(it.key);
}
function stRow(it, layer = false) {
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const on = stOn(it), why = stBlocked(it), open = !!it.panel && stOpen === it.id;
  const row = el('div', { className: `st-row${on ? ' on' : ''}${open ? ' open' : ''}` });
  row.dataset.id = it.id;
  if (layer) { row.dataset.layer = it.id; row.append(layerGrip(it.id, it.name)); }
  // what can't be put on now can still be taken off (Delta, the chart gone to a stock); in replay, neither (replayBlocks)
  const box = el('input', { type: 'checkbox', checked: on, disabled: !!why && (!on || (!!S.replay && it.key in REPLAY_OFF)), title: why || (on ? 'On the chart' : 'Add to the chart') });
  box.setAttribute('aria-label', `${it.name} on the chart`);
  box.onchange = () => stSet(it, box.checked);
  const name = el('button', { type: 'button', className: 'st-name', title: why || (it.panel ? 'Settings' : '') });
  name.append(el('span', { textContent: it.name }));
  if (it.panel) name.append(el('span', { className: 'st-chev', textContent: open ? '▾' : '›' }));
  name.onclick = () => {
    if (!it.panel) { if (!box.disabled) stSet(it, !on); return; }
    stOpen = open ? '' : it.id;
    renderStudiesMenu();
  };
  row.append(box, name);
  if (open) {
    const p = document.querySelector(`#st-panels .stp[data-p="${it.panel}"]`);
    if (p) {
      if (MULTI.includes(baseOf(it.key))) {   // its kind's panel, for this one: its settings, info, another, Remove
        p.dataset.k = it.key;
        p.querySelector('[data-ind]').dataset.ind = it.key;
        const more = p.querySelector('.inst-more'), del = p.querySelector('.inst-del');
        const first = !it.inst && !S.st[it.key];   // the first one off: + Add turns it on, not a second beside it
        more.textContent = first ? '+ Add' : '+ Add another';
        more.disabled = !first && instKeys(baseOf(it.key)).length >= INST_MAX;
        more.onclick = () => {
          if (first) { stSet(it, true); renderStudiesMenu(); return; }
          const k = instAdd(baseOf(it.key)); if (k) { stOpen = k; renderStudiesMenu(); if (!TK_MULTI) openInd(k); }
        };
        del.hidden = !it.inst;
        del.onclick = () => instRemove(it.key);
        const plan = p.querySelector('[data-plan]');
        if (plan) plan.hidden = !!it.inst;   // Level Lines 2's levels are in its Settings, not the Plan tab's
        if (baseOf(it.key) === 'hema') renderHemaInfo(it.key); else if (baseOf(it.key) === 'lines') renderLlInfo(it.key); else renderVpInfo(it.key);
      }
      if (it.anchor) renderAvPanel();
      if (it.panel === 'vwap') renderVwPanel(p, it);
      if (it.panel === 'orng') renderOrPanel(p, it);
      if (it.panel === 'lvidx') renderIxPanel(it);
      if (it.ind) {
        p.querySelector('.ind-eds').replaceChildren(...indEditors(it.ind));
        const more = p.querySelector('.ind-more');
        more.textContent = stOn(it) ? '+ Add another' : '+ Add';
        more.disabled = S.indCfg.length >= IND_MAX;
        more.hidden = !!why;   // (it would draw nothing)
        more.onclick = () => indAdd(it.ind);
        p.querySelector('.hint').textContent = [why && `${why}.`, globalThis.INDMORE?.NT.has(it.ind) && 'NinjaTrader 8 formulas.',
          IND_DEFS[it.ind].pane === true && 'Panes below the chart resize by dragging their top edge.'].filter(Boolean).join(' ');
      }
      row.append(p);
    }
  }
  return row;
}
function stRender() {
  const list = $('#st-list');
  if (!list) return;
  document.querySelectorAll('#st-list .stp').forEach((p) => $('#st-panels').append(p));   // back to the store first
  const words = $('#st-q').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const h = (text) => Object.assign(document.createElement('h5'), { textContent: text });
  const out = [];
  if (words.length) {
    const q = words.join(' ');
    const rank = (it) => { const n = it.name.toLowerCase(); return n.startsWith(q) ? 0 : n.split(/[\s(/]+/).some((w) => w.startsWith(words[0])) ? 1 : n.includes(q) || it.kw?.startsWith(q) ? 2 : 3; };
    const hits = stCat().filter((it) => { const t = `${it.name} ${it.group} ${it.kw || ''}`.toLowerCase(); return words.every((w) => t.includes(w)); })
      .map((it, i) => [rank(it), i, it]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2]);
    // first the ready-made ones asked for by a word of their own (woodie, awesome, london), not by their kind's (pivot)
    hits.unshift(...ST_READY.filter((it) => { const t = `${it.name} ${it.group} ${it.kw} ${it.own}`.toLowerCase(); return words.every((w) => t.includes(w))
      && words.some((w) => it.own.split(' ').some((x) => (w.length > 2 ? x.startsWith(w) : x === w))); }));
    out.push(...(hits.length ? hits.map((it) => stRow(it)) : [Object.assign(document.createElement('p'), { className: 'hint', textContent: 'Nothing by that name.' })]));
  } else {
    const cat = stCat(), on = cat.filter(stOn), drawn = S.layersReady ? layerPlan(S.layers).order : [];
    out.push(h('On this chart'));
    if (!on.length) out.push(Object.assign(document.createElement('p'), { className: 'hint', textContent: 'Nothing yet: tick one below.' }));
    else if (drawn.length > 1) {   // the layers, front first, to drag; then the rest (drawn with the bars, or in a pane of their own)
      const box = Object.assign(document.createElement('div'), { id: 'st-layers' });
      box.append(...drawn.map((id) => (id === 'bars' ? barsRow() : stRow(stItem(id), true))));
      out.push(box, ...on.filter((it) => !drawn.includes(it.id)).map((it) => stRow(it)),
        Object.assign(document.createElement('p'), { className: 'hint st-lhint', textContent: 'Drag ⋮⋮ to reorder: higher draws in front. Drawings and alerts are always in front.' }));
    } else out.push(...on.map((it) => stRow(it)));
    let group = '';
    for (const it of cat.filter((x) => !stOn(x))) {
      if (it.group !== group) { group = it.group; out.push(h(group)); }
      out.push(stRow(it));
    }
  }
  list.replaceChildren(...out);
}
function barsRow() {
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const row = el('div', { className: 'st-row on st-bars', title: 'The candles or bars, with volume, footprint, price line and daily levels' });
  row.dataset.layer = 'bars';
  row.append(layerGrip('bars', 'the price bars'), el('span', { className: 'st-nobox' }), el('span', { className: 'st-name', textContent: 'Price bars' }));
  return row;
}
// Drag the ⋮⋮ (mouse or finger), or press it and use the arrow keys: the row moves, and the chart takes the new order.
function layerGrip(id, name) {
  const g = Object.assign(document.createElement('button'), { type: 'button', className: 'st-grip', textContent: '⋮⋮',
    title: 'Drag up to draw in front, down to draw behind (or the arrow keys)' });
  g.setAttribute('aria-label', `Move ${name} in front or behind`);
  const shown = () => [...($('#st-layers')?.children || [])].map((r) => r.dataset.layer);
  g.onkeydown = (e) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    e.preventDefault();
    e.stopPropagation();
    const ids = shown(), i = ids.indexOf(id), j = i + (e.key === 'ArrowUp' ? -1 : 1);
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    layerMove(ids, id);
    $(`#st-layers [data-layer="${id}"] .st-grip`)?.focus();
  };
  g.onpointerdown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const row = g.closest('.st-row'), box = row.parentElement, menu = $('#st-menu'), pid = e.pointerId;
    row.classList.add('drag');
    const move = (ev) => {   // on the page, not the grip: moving its row ends a pointer capture
      if (ev.pointerId !== pid) return;
      const m = menu.getBoundingClientRect();   // near an edge of the menu: it scrolls
      if (ev.clientY < m.top + 28) menu.scrollTop -= 8; else if (ev.clientY > m.bottom - 28) menu.scrollTop += 8;
      for (const r of box.children) {   // past the middle of another row: the two swap
        const b = r.getBoundingClientRect();
        if (r === row || ev.clientY < b.top || ev.clientY > b.bottom) continue;
        box.insertBefore(row, ev.clientY < b.top + b.height / 2 ? r : r.nextSibling);
        break;
      }
    };
    const end = (ev) => {
      if (ev.pointerId !== pid) return;
      document.removeEventListener('pointermove', move);
      document.removeEventListener('pointerup', end);
      document.removeEventListener('pointercancel', end);
      row.classList.remove('drag');
      layerMove(shown(), id);
    };
    document.addEventListener('pointermove', move);
    document.addEventListener('pointerup', end);
    document.addEventListener('pointercancel', end);
  };
  return g;
}
// The rows shown, in their new order. A study that is off stays right behind the shown one it was behind.
function layerMove(ids, moved) {
  const was = layerPlan(S.layers).order;
  if (ids.length !== was.length || ids.every((id, i) => was[i] === id)) { stRender(); return; }   // the menu changed under it: nothing moves
  if (S.cs.barsFront && moved === 'bars') {   // they stay in front: the order kept for when it is unticked stays too
    stRender();
    toast('The price bars stay in front of the studies: untick Price bars in front (⚙ Chart) to put a study over them');
    return;
  }
  // Price bars in front: the list shows where each draws (the bars over the studies, line studies over the others), not
  // the order kept for when it is unticked; only the study moved moves there, next to its new neighbour
  const keep = S.cs.barsFront && moved !== 'bars', over = S.cs.barsFront && !BARS_UNDER.has(moved) && ids.indexOf(moved) < ids.indexOf('bars');
  if (keep) {
    ids = ids.filter((id) => id !== 'bars');
    const i = ids.indexOf(moved), out = S.layers.filter((id) => id !== moved);
    out.splice(i + 1 < ids.length ? out.indexOf(ids[i + 1]) : out.indexOf(ids[i - 1]) + 1, 0, moved);
    setLayers(out);
  } else {
    const behind = new Map();
    let lead = '';
    for (const id of S.layers) {
      if (ids.includes(id)) lead = id;
      else behind.set(lead, [...(behind.get(lead) || []), id]);
    }
    setLayers([...(behind.get('') || []), ...ids.flatMap((id) => [id, ...(behind.get(id) || [])])]);
  }
  const now = layerPlan(S.layers).order.filter((id) => !keep || id !== 'bars');
  if (over || now.indexOf(moved) !== ids.indexOf(moved)) {
    toast(over || (S.cs.barsFront && moved === 'bars')
      ? 'The price bars stay in front of the studies: untick Price bars in front (⚙ Chart) to put a study over them'
      : `${stItem(moved)?.name} can't draw there: the list shows where it draws`);
  }
  else if (now.join() !== ids.join()) toast('Behind the bars, line studies (VWAP, EMA) draw in front of the others');
}
$('#st-q').addEventListener('input', () => { stOpen = ''; stRender(); });
$('#st-q').addEventListener('keydown', (e) => {
  e.stopPropagation();   // typing here is not chart shortcuts
  if (e.key === 'Escape') { if (e.target.value) { e.target.value = ''; stRender(); } else openSt(false); }
  if (e.key === 'Enter') {   // the first match: on, with its settings open
    const first = $('#st-list .st-row');
    const it = first && stItem(first.dataset.id);
    if (!it) return;
    if (!stOn(it) && !stBlocked(it)) stSet(it, true);
    if (it.panel) { stOpen = it.id; renderStudiesMenu(); }
  }
});
// ---- templates: indicator templates (which studies and indicators are on, in what order: Studies ▾) and chart
// templates (the look: ⚙ Chart). Each under a name, saved on the server, the same on every device. ------------------
const indTplData = () => ({ studies: Object.fromEntries(Object.entries({ ...S.st, ...S.replay?.hidden }).filter(([k]) => k !== '_preset')),   // replay hides some: saved as they will be
  inds: S.indCfg.map((c) => ({ ...c })), layers: [...S.layers], vwaps: JSON.parse(JSON.stringify(S.vwSet)), orngs: JSON.parse(JSON.stringify(S.orSet)) });
// Studies a preset or template turns off: none left hidden (a dimmed row in the legend whose eye turns it back on).
function unhideOff(st) {
  const off = Object.keys(S.stHidden).filter((k) => k in st && (!st[k] || st[k] === 'off'));
  off.forEach((k) => delete S.stHidden[k]);
  if (off.length) saveHidden();
}
function applyIndTpl(t) {
  if (S.replay) { toast('Leave replay first'); return false; }
  const st = { ...STUDY_DEFAULTS, ...(t.studies || {}), _preset: ST_PRESET };
  if (typeof st.prof === 'string') st.prof = st.prof !== 'off';
  unhideOff(st);
  for (const k of Object.keys(st)) {
    if (k === '_preset' || !(k in STUDY_DEFAULTS) || S.st[k] === st[k]) continue;
    S.st[k] = st[k];
    studiesChanged(k);
  }
  instFollow(studiesFrom(st), true);
  // the VWAPs' settings (a template saved before had none: the chart keeps its own), the others as it has them
  if (t.vwaps && typeof t.vwaps === 'object') { S.vwSet = { ...vwSetClean(t.vwaps) }; vwSave(); }
  for (const k of Object.keys(S.st)) if (VW_RE.test(k) && !(k in st)) vwRemove(k);
  for (const k of Object.keys(st)) {
    if (!VW_RE.test(k) || typeof st[k] !== 'boolean' || S.st[k] === st[k]) continue;
    S.st[k] = st[k];
    studiesChanged(k);
  }
  vwShowAll();
  // the opening ranges' settings the same way (a template saved before had none: the chart keeps its own)
  if (t.orngs && typeof t.orngs === 'object') { S.orSet = { ...orSetClean(t.orngs) }; orSave(); }
  for (const k of Object.keys(S.st)) if (OR_RE.test(k) && !(k in st)) orRemove(k);
  for (const k of Object.keys(st)) {
    if (!OR_RE.test(k) || typeof st[k] !== 'boolean' || S.st[k] === st[k]) continue;
    S.st[k] = st[k];
    studiesChanged(k);
  }
  orShowAll();
  if (Array.isArray(t.inds)) { S.indCfg = indsFrom(t.inds); indsChanged(); }
  if (Array.isArray(t.layers)) setLayers(t.layers);
  renderStudiesMenu();
  return true;
}
function applyCs(o) {   // chart settings: only what differs is redrawn
  const cs = csFrom(o || {});
  for (const k of Object.keys(CS_DEFAULTS)) if (S.cs[k] !== cs[k]) { S.cs[k] = cs[k]; csChanged(k); }
}
const TPL_UI = {
  indicators: { list: '#st-tpl-list', box: '#st-tpl', btn: '#st-tpl-btn', save: '#st-tpl-save', label: 'Indicator templates',
    title: 'Save these indicators as a template', data: indTplData, apply: applyIndTpl },
  chart: { list: '#cs-tpl-list', box: '#cs-tpl', btn: '#cs-tpl-btn', save: '#cs-tpl-save', label: 'Chart templates',
    title: 'Save these chart settings as a template', data: () => ({ cs: { ...S.cs } }), apply: (t) => { applyCs(t.cs); return true; } },
};
function renderTpl(kind) {
  const u = TPL_UI[kind], box = $(u.list);
  if (!box) return;
  const el = (tag, props) => Object.assign(document.createElement(tag), props), names = templates.names(kind);
  box.replaceChildren(...(!names.length && kind === 'chart' ? [el('p', { className: 'tpl-none', textContent: 'None saved yet.' })] : []),
    ...names.map((name) => {
      const row = el('div', { className: 'tpl-row' });
      row.dataset.name = name;
      row.append(el('button', { type: 'button', className: 'tpl-use', textContent: name, title: 'Apply to this chart (right-click, or a long press, to delete)',
        onclick: () => tplApply(kind, name) }));
      return row;
    }));
}
function tplApply(kind, name) {
  if (TPL_UI[kind].apply(templates.data(kind, name) || {})) toast(`${TPL_UI[kind].label.slice(0, -1)} "${name}" applied`);
}
for (const [kind, u] of Object.entries(TPL_UI)) {   // a template's menu: Apply, Delete
  onMenuPress($(u.list), '.tpl-row', (row, x, y) => {
    const name = row.dataset.name;
    showMenu(x, y, [
      { label: `Apply "${name}"`, fn: () => tplApply(kind, name) },
      'sep',
      { label: 'Delete…', fn: async () => {
        if ((await ask({ title: `Delete the template "${name}"?`, input: false, ok: 'Delete', danger: true })) === null) return;
        try { await templates.del(kind, name); } catch (e) { fail(e); }
      } },
    ]);
  });
}
function renderChartTpl() { renderTpl('indicators'); renderTpl('chart'); }   // the list changed (any device)
for (const [kind, u] of Object.entries(TPL_UI)) {
  $(u.btn).onclick = () => {
    const box = $(u.box), open = box.hidden;
    box.hidden = !open;
    $(u.btn).setAttribute('aria-expanded', String(open));
    $(u.btn).lastChild.textContent = ` ${u.label} ${open ? '▴' : '▾'}`;
    if (open) { renderTpl(kind); box.scrollIntoView({ block: 'nearest' }); }
  };
  $(u.save).onclick = async () => {
    const name = (await ask({ title: u.title, value: '', ok: 'Save', placeholder: kind === 'chart' ? 'e.g. Dark, no grid' : 'e.g. Scalping 2m',
      names: templates.names(kind) }))?.trim().slice(0, 40);
    if (!name) return;
    try { await templates.save(kind, name, u.data()); toast(`Template "${name}" saved on every device`); } catch (e) { fail(e); }
  };
}
$('#st-nt').onclick = () => {   // exactly what the NinjaTrader chart set shows
  if (S.replay) { toast('Leave replay first'); return; }
  const keys = Object.keys(STUDY_DEFAULTS);
  Object.keys(S.st).filter((k) => INST_RE.test(k)).forEach(instRemove);   // one of each: no PVP 2, HTF EMA 2...
  Object.keys(S.st).filter((k) => VW_RE.test(k)).forEach(vwRemove);
  Object.keys(S.st).filter((k) => OR_RE.test(k)).forEach(orRemove);   // and no VWAP but the session and RTH ones (off)
  unhideOff(STUDY_DEFAULTS);
  Object.assign(S.st, STUDY_DEFAULTS);
  keys.forEach((k) => studiesChanged(k));
  if (!S.cs.priceLine) { S.cs.priceLine = true; csChanged('priceLine'); }
  if (S.indCfg.length) { S.indCfg = []; indsChanged(); }   // the NinjaTrader chart set has no EMA, RSI, ...
  stOpen = '';
  renderStudiesMenu();
  toast('Studies match the NinjaTrader chart');
};
function setAnchoring(on) {   // on: { id } to move that anchored VWAP, { id: null } for a new one; false: done
  S.anchoring = on || false;
  $('#chart-wrap').classList.toggle('anchoring', !!on);
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && S.anchoring) setAnchoring(false); });

// ---- the chart's VWAPs: Studies ▾ > VWAP's panel (its anchor period, Settings…, + Add another, Remove) and its entry
// in the Indicators dialog (TradingView's VWAP Inputs and Style) ----------------------------------------------------
// One VWAP's settings changed (patch: what changes): kept as this chart's, drawn, and the menu and legend again.
function vwSetOne(key, patch) {
  S.vwSet = { ...S.vwSet, [key]: vwClean({ ...vwOf(key), ...patch }, key) };
  vwSave();
  vwShowAll();
}
function vwShowAll() {
  applyStudyVisibility();
  stRender();
  legend(S.lastBar);
  indDlg.refresh();
}
// Another VWAP on the chart (+ Add another): the next key, at the first anchor period the chart's VWAPs don't have
// (week, month, quarter, year), in the first color they don't, with TradingView's band 1 and its fill. Returns its key.
function vwAdd() {
  const keys = vwKeys(), more = keys.slice(2);
  if (more.length >= VW_MORE) { toast(`Up to ${VW_MORE + 2} VWAPs on a chart`); return null; }
  let n = 2;
  while (`vw_${n}` in S.st) n += 1;
  const k = `vw_${n}`, on = keys.filter((x) => S.st[x] || x in S.stHidden).map(vwOf);
  const anchor = ['week', 'month', 'quarter', 'year', 'session', 'rth'].find((x) => !on.some((a) => a.anchor === x)) || 'week';
  const color = VW_COLORS.find((c) => !on.some((a) => a.plots.v.color === c)) || VW_COLORS[more.length % VW_COLORS.length];
  S.vwSet = { ...S.vwSet, [k]: vwClean({ anchor, plots: { v: { color } } }, k) };
  vwSave();   // (on a layout's page: its settings reach the chart before it is put on)
  S.st[k] = true;
  if (TK_MULTI) { workspaces.toActive({ type: 'study', key: k, on: true }); stRender(); return k; }
  studiesChanged(k);
  setLayers(S.layers);   // its layer, in front of the RTH VWAP
  return k;
}
// One of the others taken off (its box unticked, Remove): its settings go too.
function vwRemove(k) {
  if (!VW_RE.test(k) || !(k in S.st)) return;
  if (k in S.stHidden) { delete S.stHidden[k]; saveHidden(); }
  delete S.st[k];
  const { [k]: _, ...rest } = S.vwSet;
  S.vwSet = rest;
  vwSave();
  if (TK_MULTI) { workspaces.toActive({ type: 'study', key: k, on: null }); stRender(); return; }
  vwDrop(k);
  studiesChanged(k);
  setLayers(S.layers);
  if (stOpen === k) stOpen = '';
}
// A tab's, a template's or (a layout's chart) the page's VWAPs: their settings, and the others on and off as st has
// them (those st doesn't have go).
function vwFollow(set, st = null) {
  const was = JSON.stringify(S.vwSet);
  S.vwSet = vwSetClean(set);
  if (st) {
    for (const k of Object.keys(S.st)) if (VW_RE.test(k) && !(k in st)) { delete S.st[k]; vwDrop(k); }
    for (const k of Object.keys(st)) if (VW_RE.test(k) && typeof st[k] === 'boolean' && S.st[k] !== st[k]) S.st[k] = st[k];
  }
  if (JSON.stringify(S.vwSet) !== was || st) vwShowAll();
}
const VW_HINT = {
  session: 'Starts over at each 17:00 CT session open.',
  rth: () => (inst().rth ? `Starts over at each regular-hours open (${inst().rth[0]} CT for ${S.symbol}), on half days too.` : `${S.symbol} has no regular hours set.`),
  week: 'Starts over each week at the Sunday 17:00 CT open.',
  month: 'Starts over with the first session of each month: its 17:00 CT open, the evening before the first trading day.',
  quarter: 'Starts over with the first session of each quarter (January, April, July, October), at its 17:00 CT open.',
  year: 'Starts over with the first session of each year, at its 17:00 CT open (New Year\'s Day is closed).',
};
document.querySelector('#st-panels .stp[data-p="vwap"]').innerHTML = `
  <div class="row"><label class="inline">Anchor period <select id="vw-anchor"></select></label><span class="grow"></span><button type="button" id="vw-set" title="Bands, colors, fills: TradingView's Inputs and Style">Settings…</button></div>
  <div class="row"><button type="button" id="vw-more" title="Another VWAP on this chart (weekly, monthly...), with settings of its own">+ Add another</button><button type="button" id="vw-del" hidden>Remove</button></div>
  <p class="hint" id="vw-info"></p>`;
$('#vw-anchor').replaceChildren(...Object.entries(VW_ANCHORS).map(([k, x]) => new Option(x.label, k)));
// The panel of a VWAP's row (it: its Studies row): its anchor period, Settings…, + Add (another), Remove.
function renderVwPanel(p, it) {
  const key = it.key, a = vwOf(key), first = !it.inst && !S.st[key];   // the session or RTH VWAP off: + Add turns it on
  p.dataset.k = key;
  $('#vw-anchor').value = a.anchor;
  $('#vw-anchor').onchange = (e) => { vwSetOne(key, { anchor: e.target.value }); };
  $('#vw-set').onclick = () => { if (!S.st[key] && !(key in S.stHidden)) stSet(it, true); openInd(`vw:${key}`); };
  const more = $('#vw-more'), del = $('#vw-del');
  more.textContent = first ? '+ Add' : '+ Add another';
  more.disabled = !first && vwKeys().length >= VW_MORE + 2;
  more.onclick = () => {
    if (first) { stSet(it, true); return; }
    const k = vwAdd();
    if (k) { stOpen = k; renderStudiesMenu(); }
  };
  del.hidden = !it.inst;
  del.onclick = () => vwRemove(key);
  const hint = VW_HINT[a.anchor];
  $('#vw-info').textContent = `${typeof hint === 'function' ? hint() : hint} From every trade, on the server, so alerts can watch it and its bands. `
    + 'Its bands, colors and fills are in Settings…, this chart\'s own.';
}
// ---- in the Indicators dialog: one entry per VWAP on the chart ('vw:<key>'), as TradingView's VWAP settings: Inputs
// (anchor period, the bands' kind, each band on or off with its multiplier) and Style (each line's look, each band pair's
// fill, the prices on the price scale). Edited as flat values (vwDlgValues), kept as the chart's own (S.vwSet).
const VW_MODES = [['sd', 'Standard deviation'], ['pct', 'Percentage']];
function vwSchema() {
  const out = [
    { name: 'anchor', group: 'Inputs', label: 'Anchor period', choices: Object.values(VW_ANCHORS).map((x) => x.label),
      description: 'Where it starts over: each session (17:00 CT), each regular-hours session, each week (Sunday 17:00 CT), month, quarter or year (at the 17:00 CT open of its first session).' },
    { name: 'mode', group: 'Inputs', label: 'Bands calculation mode', choices: VW_MODES.map(([, t]) => t),
      description: 'Standard deviation: of the prices traded since it started, weighted by volume. Percentage: of the VWAP (1 is 1% above and below).' }];
  for (const j of [1, 2, 3]) {
    out.push({ name: `b${j}`, group: 'Inputs', label: `Band ${j}`, type: 'bool' },
      { name: `m${j}`, group: 'Inputs', label: `Band ${j} multiplier`, type: 'float', min: 0, max: 100, description: j === 1 ? 'Any value: 0.5, 1.5, 2.25...' : '' });
  }
  for (const [k, name] of AV_PLOTS) out.push({ name: `p_${k}`, group: 'Style', label: name, type: 'plot', kind: 'line' });
  for (const j of [1, 2, 3]) out.push({ name: `f${j}`, group: 'Style', label: `Fill ${j}`, type: 'fill', description: `The shading between upper and lower band ${j}, drawn while band ${j} is on. Two fills on add up inside the smaller band.` });
  out.push({ name: 'axis', group: 'Style', label: 'Prices on the price scale', type: 'bool', description: "Its lines' last values as labels on the price scale." });
  return out;
}
function vwDlgValues(a) {
  const v = { anchor: VW_ANCHORS[a.anchor].label, mode: VW_MODES.find(([m]) => m === a.mode)[1] };
  a.bands.forEach((b, j) => { v[`b${j + 1}`] = b.on; v[`m${j + 1}`] = b.m; });
  for (const [k] of AV_PLOTS) { const p = a.plots[k]; v[`p_${k}`] = { show: p.on, color: p.color, opacity: p.op, width: p.width, dash: p.style }; }
  a.fills.forEach((f, j) => { v[`f${j + 1}`] = { show: f.on, color: f.color, opacity: f.op }; });
  v.axis = a.axis;
  return v;
}
// The dialog's values back as settings; a new color for the VWAP goes to the bands and fills that had its color, as the
// anchored VWAP's does.
function vwDlgRecord(key, v, was) {
  const o = { anchor: Object.keys(VW_ANCHORS).find((k) => VW_ANCHORS[k].label === v.anchor) || was.anchor,
    mode: VW_MODES.find(([, t]) => t === v.mode)?.[0] || 'sd', axis: !!v.axis,
    bands: [1, 2, 3].map((j) => ({ on: !!v[`b${j}`], m: Number(v[`m${j}`]) })),
    plots: Object.fromEntries(AV_PLOTS.map(([k]) => { const p = v[`p_${k}`]; return [k, { on: p.show !== false, color: p.color, op: p.opacity, width: p.width, style: p.dash }]; })),
    fills: [1, 2, 3].map((j) => { const f = v[`f${j}`]; return { on: !!f.show, color: f.color, op: f.opacity }; }) };
  const from = was.plots.v.color, to = o.plots.v.color;
  if (to !== from) for (const q of [...AV_PLOTS.slice(1).map(([k]) => o.plots[k]), ...o.fills]) if (q.color === from) q.color = to;
  return vwClean(o, key);
}
// Its defaults (Reset to defaults): as it started (vwStart), at its anchor period and in its color.
const vwFresh = (key) => { const a = vwOf(key); return vwClean({ anchor: a.anchor, plots: { v: { color: a.plots.v.color } } }, key); };
function vwAdapter(key) {
  const values = () => vwDlgValues(vwOf(key)), defaults = () => vwDlgValues(vwFresh(key));
  return {
    key: `vw:${key}`, presetKey: 'vwap', std: true, title: vwName(key), version: '', colorFormat: 'hex', defaultsName: 'the defaults',
    note: `${vwName(key)}, as TradingView's VWAP: worked out on the server from every trade, so alerts can watch it. This chart's own (on every device): saved for ${setWhere()} only. Presets are shared by every VWAP.`,
    shown: () => !!S.st[key], show: (on) => hideStudy(key, !on),
    schema: vwSchema, defaults,
    overrides: () => { const v = values(), d = defaults(); return Object.fromEntries(Object.entries(v).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k]))); },
    perSymbol: () => ({}), symbolNames: [],
    async save(d) {
      if (!(key in S.st)) return;   // taken off since
      const b = [1, 2, 3].map((j) => Number(d[`m${j}`] ?? defaults()[`m${j}`]));
      if (b.some((m) => !(m >= 0 && m <= 100))) throw new Error('Band multiplier: a number from 0 to 100');
      S.vwSet = { ...S.vwSet, [key]: vwDlgRecord(key, { ...defaults(), ...d }, vwOf(key)) };
      vwSave();
      vwShowAll();
    },
    allMessage: () => {   // "The weekly VWAP", "The second weekly VWAP"
      const { anchor, k } = vwPlace(key), which = k ? `${['second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth'][k - 1]} ` : '';
      return `The ${which}${VW_STUDY_NAMES[VW_STUDY[anchor]]} on every tab of every chart, layout and workspace takes these settings (its `
        + 'bands, lines, fills and prices on the scale). A chart without one is left as it is; each keeps its own eye (shown or hidden).';
    },
    async applyAll(d) {   // here first (as Apply), then the VWAP of its period in the same place on every chart (vwAllCharts)
      await this.save(d);
      return { vw: true, key, ...vwPlace(key), rec: JSON.parse(JSON.stringify(vwOf(key))) };
    },
  };
}
// A VWAP's place among the chart's VWAPs of its anchor period: { anchor, k } (k 0: the chart's first weekly VWAP, 1 its
// second...), the session and RTH VWAPs first, as vwKeys lists them (layout.js tkVwPut finds its twin on another chart).
function vwPlace(key) {
  const anchor = vwOf(key).anchor;
  return { anchor, k: vwKeys().filter((k) => vwOf(k).anchor === anchor).indexOf(key) };
}
// Apply to all charts: these settings on the VWAP of the same period in the same place on every tab of every chart,
// layout and workspace that has one. Resolves to how many other workspaces took it.
async function vwAllCharts(vw) {
  if (TK_CELL !== null) {   // a chart of a layout: the page around it does the rest
    vwAllHere(vw);
    window.parent.postMessage({ tk: true, type: 'all', key: 'vwaps', vw }, location.origin);
    return 0;
  }
  if (!TK_MULTI) vwAllHere(vw);
  return workspaces ? workspaces.vwAll(vw, -1) : 0;
}
function vwAllHere(vw) {
  let n = 0;
  for (const t of S.tabs) {
    if (!t.own || t === ownTab()) continue;
    const set = tkVwPut(t.own.vwaps, t.own.st, vw);
    if (set !== t.own.vwaps) { t.own = { ...t.own, vwaps: set }; n += 1; }
  }
  if (n) saveTabs();
  if (ownTab()) {   // the chart's shared set (its linked tabs)
    const was = rawLocal('vwaps', {}), shared = tkVwPut(was, rawLocal('studies', {}), vw);
    if (shared !== was) local.set('vwaps', JSON.stringify(shared));
  }
  const cur = tkVwPut(S.vwSet, S.st, vw);
  if (cur !== S.vwSet) { S.vwSet = vwSetClean(cur); vwSave(); vwShowAll(); }
}

// ---- Opening range and session levels: their bars, what each copy draws, its Studies panel and settings ------------
// The bars: 1-minute bars of the chart's symbol and hours, through a subscription of their own (its history, then live),
// older ones from /api/older as far back as the days shown need; and the 1D bars of the same hours for the prior week and
// month, asked again each trade date. One set for every copy on the chart. A replay leaves out the minutes from its
// clock on.
const orShown = () => (S.ext || !S.instruments[S.symbol] || calSpec() ? [] : orKeys().filter((k) => S.st[k]));
const orOwnId = (id) => id >= 3e6 && id < 4e6;   // the subscriptions' ids (compare lines' are 1e6 on)
function orFeed(again = false) {
  if (!S.orRun.ready) return;
  const want = orShown().length > 0, key = want ? `${S.symbol}|${S.rth ? 1 : 0}` : '';
  if (key === S.orm.key && (!want || S.orm.ws === S.ws) && !again) { orBack(); orDaily(); orRender(); return; }
  if (S.orm.id && S.orm.ws === S.ws) send({ op: 'unsub', id: S.orm.id });
  // the same bars again (a reconnect, a gap fill): what it has stays until they come
  const same = key && key === S.orm.key, open = S.ws?.readyState === 1;   // (not connected yet: asked for once it is, orRender)
  S.orm = { key, id: 0, ws: null, bars: same ? S.orm.bars : [], busy: false, more: true, daily: same ? S.orm.daily : null, dailyFor: same ? S.orm.dailyFor : '',
    dailyBusy: false };
  if (want && open) {
    Object.assign(S.orm, { id: 3e6 + ++S.orRun.seq, ws: S.ws });
    send({ op: 'sub', id: S.orm.id, symbol: S.symbol, spec: '1m', rth: S.rth });
  }
  orRender();
}
const orBar = ({ t, o, h, l, c }) => ({ t, o, h, l, c });
function orHistory(m) {
  if (m.id !== S.orm.id) return orOwnId(m.id);   // an old one's answer: nobody's
  S.orm.bars = m.bars.map(orBar);
  S.orm.more = true;
  orRender();
  orBack();
  orDaily();
  return true;
}
function orBars(m) {
  if (m.id !== S.orm.id) return orOwnId(m.id);
  const a = S.orm.bars;
  for (const x of m.bars) {
    const last = a.at(-1), b = orBar(x);
    if (last && b.t === last.t) a[a.length - 1] = b; else if (!last || b.t > last.t) a.push(b);
  }
  if (a.length > 40_000) a.splice(0, a.length - 30_000);
  orSchedule();
  return true;
}
function orReload(id) { if (id !== S.orm.id) return orOwnId(id); orFeed(true); return true; }
// The trade dates its minutes hold before the replay clock (the first can be part of one).
function orDayCount() {
  const cut = S.replay ? S.replay.at : Infinity, seen = new Set();
  for (const b of S.orm.bars) { if (b.t >= cut) break; seen.add(taTradeDay(b.t)); }
  return seen.size;
}
// Older minutes, until they hold the days shown, the session before the first of them, and one more (it can be cut
// short, so it is never a prior session: orCompute).
async function orBack() {
  const o = S.orm, need = Math.max(0, ...orShown().map((k) => orOf(k).days)) + 2;
  if (o.busy || !o.more || !o.bars.length || orDayCount() >= need) return;
  o.busy = true;
  let again = false;   // its history came again meanwhile: from its first bar again
  try {
    let ask = o.bars[0].t;
    for (let k = 0; k < 12 && o === S.orm && o.more && orDayCount() < need; k++) {
      const top = o.bars[0].t, q = new URLSearchParams({ symbol: S.symbol, spec: '1m', before: ask, count: 5000, rth: S.rth, have: 0 });
      const d = await api('GET', `/api/older?${q}`, undefined, { timeout: 60_000 });
      if (o !== S.orm) return;
      if (o.bars[0]?.t !== top) { again = true; return; }
      const add = d.bars.filter((b) => b.t < top).map(orBar);
      if (add.length) { o.bars = [...add, ...o.bars]; ask = add[0].t; } else if (d.next != null && d.next < ask) ask = d.next;
      else { o.more = false; break; }
      if (!d.more || d.fetching) { o.more = !!d.more; break; }
      orRender();
    }
  } catch (e) { console.warn('opening range: older minutes', e); } finally { o.busy = false; if (again) setTimeout(orBack); }
  if (o === S.orm) orRender();
}
const orWeekly = () => orShown().some((k) => { const v = orOf(k).levels; return v.wh.on || v.wl.on || v.mh.on || v.ml.on; });
// The 1D bars for the prior week and month (the server's alerts read the same ones: study_alerts._or_daily).
async function orDaily() {
  const o = S.orm, last = o.bars.at(-1);
  if (!last || o.dailyBusy || !orWeekly()) return;
  const day = taTradeDay(S.replay ? Math.min(last.t, S.replay.at) : last.t);
  if (o.dailyFor === day) return;
  o.dailyBusy = true;
  try {
    const q = new URLSearchParams({ symbol: S.symbol, spec: '1D', before: Math.round((S.replay ? S.replay.at : Date.now()) + 86_400_000), count: 80, rth: S.rth, have: 0 });
    const d = await api('GET', `/api/older?${q}`, undefined, { timeout: 60_000 });
    if (o !== S.orm) return;
    o.daily = d.bars.map(({ t, h, l }) => ({ t, h, l }));
    o.dailyFor = day;
  } catch (e) { console.warn('opening range: daily bars', e); } finally { o.dailyBusy = false; }
  if (o === S.orm) orRender();
}
// A price between ticks (a mid, an extension) with the decimals it needs, up to 4 more than the instrument's.
function orFmt(v) {
  const t = inst().tick_size, d = inst().decimals;
  if (v == null || !Number.isFinite(v)) return '–';
  if (Math.abs(v / t - Math.round(v / t)) < 1e-6) return px(v);
  for (let k = 1; k <= 4; k++) if (Math.abs(v * 10 ** (d + k) - Math.round(v * 10 ** (d + k))) < 1e-6) return v.toFixed(d + k);
  return v.toFixed(d + 4);
}
// A window's name: its own, else "OR 15", "OR 60 Globex", "OR 30 02:00", "OR Globex to RTH" (as the server's orng.describe).
function orWinName(w) {
  const at = { rth: 'RTH', globex: 'Globex', london: 'London' }[w.start] || w.start;
  return w.name || (w.to ? `OR ${at} to ${OR_ENDS[w.to]}` : `OR ${w.min}${w.start === 'rth' ? '' : ` ${at}`}`);
}
// The time a chart bar's values are as of: its close (the next bar's open; the forming one's, now).
function orBarEnd(j) {
  const b = S.bars[j], next = S.bars[j + 1];
  if (!next) return Infinity;
  return isTime() ? Math.min(b.t + specSeconds(S.spec) * 1000, next.t) : next.t;
}
const orAt = (color, op) => indAlpha(color, op);
// What one copy draws, from the minutes: for each day shown, its windows (box, high, low, mid, extensions) and the
// session's levels; labels and price-scale tags on the latest day's only.
function orBuild(key) {
  const x = S.orx[key] = { days: [], j: [], items: [], tags: [] }, a = orOf(key), o = S.orm;
  if (!S.st[key] || !orShown().includes(key) || !o.bars.length || !S.bars.length || o.key !== `${S.symbol}|${S.rth ? 1 : 0}`) return x;
  setSessionHolidays(S.holidays, inst().calendar || 'equity');
  const cut = S.replay ? S.replay.at : null, asOf = cut ?? Date.now(), rth = inst().rth || null;
  x.days = orCompute(o.bars, { rth, rthOnly: !!(S.rth && rth), windows: a.wins, days: a.days, asOf, cut });
  const last = x.days.length - 1, items = x.items, per = orWeekly() && o.daily ? (d) => orPeriods(o.daily, d.day) : () => ({ week: null, month: null });
  x.days.forEach((d, di) => {
    const latest = di === last, live = latest && asOf < d.end;
    // its chart bars: from the one holding its first minute (a session that starts inside a bar: the sim's, a gap's end)
    let j0 = barIndexTo(S.bars, d.start);
    if (j0 < 0 || taTradeDay(S.bars[j0].t) !== d.day) j0 = barIndexFrom(S.bars, d.start);
    const j1 = barIndexTo(S.bars, d.end - 1);
    x.j.push(j0 >= 0 && j1 >= j0 ? [j0, j1] : null);
    const line = (t0, t1, price, look, color, label, right) => {
      items.push({ k: 'line', t0, t1, price, color: orAt(color, look.op), width: look.width, dash: look.style, label: latest ? label : '', right: right && live, textColor: color });
      if (latest) x.tags.push({ price, color });
    };
    a.wins.forEach((w, i) => {
      const r = d.wins[i];
      if (!w.on || !r) return;
      const name = orWinName(w);
      if (a.box && a.boxOp > 0) {
        items.push({ k: 'box', t0: r.start, t1: r.end, live: !r.done, hi: r.hi, lo: r.lo, fill: orAt(w.color, a.boxOp), edge: orAt(w.color, Math.min(100, a.boxOp * 3)),
          tag: name, color: w.color });
      }
      if (!r.done || r.lineEnd <= r.end) return;
      const L = a.lines, span = r.hi - r.lo, right = asOf < r.lineEnd;
      if (L.h.on) line(r.end, r.lineEnd, r.hi, L.h, w.color, `${name} high`, right);
      if (L.l.on) line(r.end, r.lineEnd, r.lo, L.l, w.color, `${name} low`, right);
      if (L.m.on) line(r.end, r.lineEnd, (r.hi + r.lo) / 2, L.m, w.color, `${name} mid`, right);
      if (a.extOn && L.x.on) {
        for (const m of a.ext) {
          line(r.end, r.lineEnd, r.hi + m * span, L.x, w.color, `${name} +${m}x`, right);
          line(r.end, r.lineEnd, r.lo - m * span, L.x, w.color, `${name} -${m}x`, right);
        }
      }
    });
    const V = a.levels, steps = ['hi', 'lo', 'mid'].filter((k) => V[k].on), [jj0, jj1] = x.j.at(-1) || [];
    if (steps.length && jj0 != null) {   // as each bar closes (NinjaTrader's Current Day OHL)
      const vals = { hi: new Float64Array(jj1 - jj0 + 1), lo: new Float64Array(jj1 - jj0 + 1), mid: new Float64Array(jj1 - jj0 + 1) };
      for (let j = jj0; j <= jj1; j++) {
        const hl = orDevAt(o.bars, d, orBarEnd(j));
        vals.hi[j - jj0] = hl ? hl[0] : NaN;
        vals.lo[j - jj0] = hl ? hl[1] : NaN;
        vals.mid[j - jj0] = hl ? (hl[0] + hl[1]) / 2 : NaN;
      }
      for (const k of steps) {
        const L = V[k], v = vals[k], end = v[v.length - 1];
        items.push({ k: 'step', j0: jj0, j1: jj1, vals: v, t1: d.end, color: orAt(L.color, L.op), width: L.width, dash: L.style, label: latest ? L.text : '',
          lastPrice: end, right: live, textColor: L.color });
        if (latest && Number.isFinite(end)) x.tags.push({ price: end, color: L.color });
      }
    }
    if (V.open.on) line(d.start, d.end, d.open, V.open, V.open.color, V.open.text, true);
    if (V.rth.on && d.rthAt != null) line(d.rthAt, d.rthEnd, d.rthOpen, V.rth, V.rth.color, V.rth.text, asOf < d.rthEnd);
    if (V.ph.on) line(d.start, d.end, d.prior.hi, V.ph, V.ph.color, V.ph.text, true);
    if (V.pl.on) line(d.start, d.end, d.prior.lo, V.pl, V.pl.color, V.pl.text, true);
    if (V.pc.on) line(d.start, d.end, d.prior.close, V.pc, V.pc.color, V.pc.text, true);
    const p = per(d);
    for (const [k, pp, side] of [['wh', p.week, 'hi'], ['wl', p.week, 'lo'], ['mh', p.month, 'hi'], ['ml', p.month, 'lo']]) {
      if (V[k].on && pp) line(d.start, d.end, pp[side], V[k], V[k].color, V[k].text, true);
    }
  });
  return x;
}
function orPrimOf(key) {
  if (!orPrims[key]) {
    const p = orPrims[key] = new OrLevelsPrimitive(() => orState(key));
    candles.attachPrimitive(p);
    layerZ(p);
    // its labels: in front of the bars whatever its layer, as drawings are (not in the layers: never moved)
    p.labels = new OrLevelsPrimitive(() => orState(key), 'labels');
    candles.attachPrimitive(p.labels);
  }
  return orPrims[key];
}
function orState(key) {
  const x = S.orx[key], a = orOf(key);
  if (!x || !x.items.length || !S.st[key]) return null;
  return { items: x.items, tags: x.tags, bars: S.bars, periodMs: isTime() && !calSpec() ? specSeconds(S.spec) * 1000 : 0, labels: a.labels, axis: a.axis,
    fmt: orFmt, font: Math.max(10, Math.round(S.cs.fontSize * 0.92)), bg: `${S.cs.bg}${S.cs.bg.length === 7 ? 'e6' : ''}`, avoid: orAvoid(), taken: orNames(key) };
}
// Where the names of the copies before this one are (all, with no key): the next copy's, and the indicators' level names
// (indNameSpots), go around them. In the order they are drawn, so each paint has the ones it just drew.
function orNames(key) {
  const out = [];
  for (const k of Object.keys(orPrims)) {
    if (k === key) break;
    if (S.st[k]) out.push(...orPrims[k].labels.shown);
  }
  return out;
}
// Where the legend's rows and the data window sit over the chart (its coordinates): no label goes under them. Measured
// at most every quarter second (each paint asks).
let orAvoidAt = 0, orAvoidBoxes = [];
function orAvoid() {
  const now = performance.now();
  if (now - orAvoidAt < 250) return orAvoidBoxes;
  orAvoidAt = now;
  const c = $('#chart').getBoundingClientRect();
  orAvoidBoxes = [...document.querySelectorAll('#legend, #bars-bs, #dwin:not([hidden]), #legend-st .lg-row, #legend-st .lg-fold')].map((e) => {
    const r = e.getBoundingClientRect(), t = e.querySelector('.lg-t'), w = t ? Math.min(r.width, t.scrollWidth + 50) : r.width;
    return { x0: r.left - c.left, y0: r.top - c.top, x1: r.left - c.left + w, y1: r.bottom - c.top };
  }).filter((b) => b.x1 > b.x0 && b.y1 > b.y0);
  return orAvoidBoxes;
}
// The room their labels take right of the last bar, in px: the longest of the latest day's that run on past it, as
// "OR 15 high 6812.25" (two at one price share one, as "OR 15 low, Low 6796.75"); 0 with none.
function orLabelRoom() {
  const at = new Map();   // price -> its label as drawn: the names at it, then the price
  for (const k of orShown()) {
    if (!orOf(k).labels) continue;
    for (const it of S.orx[k]?.items || []) {
      const p = it.lastPrice ?? it.price;
      if (it.right && it.label && Number.isFinite(p)) at.set(p, `${at.has(p) ? `${at.get(p)}, ` : ''}${it.label}`);
    }
  }
  const chars = Math.max(0, ...[...at].map(([p, names]) => names.length + orFmt(p).length + 1));
  return chars ? Math.ceil(chars * Math.max(10, Math.round(S.cs.fontSize * 0.92)) * 0.56) + 14 : 0;
}
// Every copy again (the bars, the minutes or a setting changed), and the ones gone taken off.
function orRender() {
  if (!S.orRun.ready) return;
  // another symbol or session, or a new connection (the chart's history comes after each): its minutes asked for first
  const want = orShown().length ? `${S.symbol}|${S.rth ? 1 : 0}` : '';
  if ((want !== S.orm.key || (want && S.orm.ws !== S.ws)) && S.ws?.readyState === 1) { orFeed(); return; }
  clearTimeout(S.orRun.frame);
  S.orRun.frame = 0;
  for (const k of Object.keys(orPrims)) if (!(k in S.st)) { candles.detachPrimitive(orPrims[k]); candles.detachPrimitive(orPrims[k].labels); delete orPrims[k]; delete S.orx[k]; }
  for (const k of orKeys()) {
    if (!S.st[k] && !orPrims[k]) continue;
    orBuild(k);
    orPrimOf(k).update();
    orPrimOf(k).labels.update();
  }
  const room = orLabelRoom();   // the right margin for their labels, when that changes
  if (room !== S.orRun.room) { S.orRun.room = room; amtLayout(); }
  if (orShown().length) { orBack(); orDaily(); }   // a replay's clock, more days shown: older minutes; a new day: its 1D bars
  if (S.cs.dataWin && !S.hovering) dataWindow(S.lastBar);
}
// Live trades: drawn again at most every 150 ms (the server sends bar updates in batches that often).
function orSchedule() {
  if (S.orRun.ready && !S.orRun.frame && orShown().length) S.orRun.frame = setTimeout(() => { S.orRun.frame = 0; orRender(); if (!S.hovering) legend(S.lastBar); }, 150);
}
// A copy's values at chart bar i, for the legend and the data window: [label, value, color] of each line it draws there.
function orValues(key, i) {
  const x = S.orx[key], a = orOf(key), out = [];
  if (!x || i < 0 || i >= S.bars.length) return out;
  const k = x.j.findIndex((r) => r && r[0] <= i && i <= r[1]);
  if (k < 0) return out;
  const d = x.days[k], T = orBarEnd(i), t = S.bars[i].t;
  a.wins.forEach((w, n) => {
    const r = d.wins[n];
    if (!w.on || !r || T < r.end || t >= r.lineEnd) return;
    const name = orWinName(w), span = r.hi - r.lo;
    if (a.lines.h.on) out.push([`${name} high`, r.hi, w.color]);
    if (a.lines.l.on) out.push([`${name} low`, r.lo, w.color]);
    if (a.lines.m.on) out.push([`${name} mid`, (r.hi + r.lo) / 2, w.color]);
    if (a.extOn && a.lines.x.on) for (const m of a.ext) out.push([`${name} +${m}x`, r.hi + m * span, w.color], [`${name} -${m}x`, r.lo - m * span, w.color]);
  });
  const V = a.levels, hl = orDevAt(S.orm.bars, d, T);
  if (hl) {
    if (V.hi.on) out.push([V.hi.text || 'High', hl[0], V.hi.color]);
    if (V.lo.on) out.push([V.lo.text || 'Low', hl[1], V.lo.color]);
    if (V.mid.on) out.push([V.mid.text || 'Mid', (hl[0] + hl[1]) / 2, V.mid.color]);
  }
  if (V.open.on) out.push([V.open.text || 'Open', d.open, V.open.color]);
  if (V.rth.on && d.rthAt != null && T > d.rthAt && t < d.rthEnd) out.push([V.rth.text || 'RTH open', d.rthOpen, V.rth.color]);
  if (V.ph.on) out.push([V.ph.text || 'Prior high', d.prior.hi, V.ph.color]);
  if (V.pl.on) out.push([V.pl.text || 'Prior low', d.prior.lo, V.pl.color]);
  if (V.pc.on) out.push([V.pc.text || 'Prior close', d.prior.close, V.pc.color]);
  if (orWeekly() && S.orm.daily) {
    const p = orPeriods(S.orm.daily, d.day);
    for (const [lk, pp, side] of [['wh', p.week, 'hi'], ['wl', p.week, 'lo'], ['mh', p.month, 'hi'], ['ml', p.month, 'lo']]) if (V[lk].on && pp) out.push([V[lk].text, pp[side], V[lk].color]);
  }
  return out;
}
function orDataCells(i) {
  const out = [];
  for (const k of orShown()) for (const [n, v] of orValues(k, i)) out.push([n, orFmt(v)]);
  return out;
}
// Its legend row: its name, then each window's high and low and each level's name and value, in their colors (at the
// crosshair). The mids and extensions are in the data window.
function orLegendRow(key) {
  const i = S.hoverIdx >= 0 && S.hoverIdx < S.bars.length ? S.hoverIdx : S.bars.length - 1, name = orName(key, true), parts = [[name, '']];
  let win = '';
  const names = new Set(orOf(key).wins.map(orWinName));
  for (const [label, v, color] of orValues(key, i)) {
    const m = /^(.+) (high|low|mid|[+-][\d.]+x)$/.exec(label), w = m && names.has(m[1]) ? m : null;
    if (w && w[2] !== 'high' && w[2] !== 'low') continue;
    if (w && w[1] !== win) { win = w[1]; parts.push([` ${win}`, color]); }
    parts.push([w ? ` ${orFmt(v)}` : ` ${label} ${orFmt(v)}`, color]);
  }
  // a day's levels need the two sessions before it (the prior one whole): a new install says so instead of nothing
  if (parts.length === 1 && S.orm.bars.length && !S.orx[key]?.days.length && !S.orm.busy) parts.push([' needs 2 earlier sessions stored', '']);
  return { id: key, text: name, eye: true, parts };
}

// One copy's settings changed (patch: what changes): kept as this chart's, drawn, and the menu and legend again.
function orSetOne(key, patch) {
  S.orSet = { ...S.orSet, [key]: orClean({ ...orOf(key), ...patch }, key) };
  orSave();
  orShowAll();
}
function orShowAll() {
  applyStudyVisibility();
  stRender();
  legend(S.lastBar);
  indDlg.refresh();
}
// Another copy on the chart (+ Add another): the next key, the next window length the chart's copies don't have, in its
// own color, without the session levels. Returns its key.
function orAdd(set = null) {
  const keys = orKeys();
  if (keys.length > OR_MORE) { toast(`Up to ${OR_MORE + 1} on a chart`); return null; }
  let n = 2;
  while (`orng_${n}` in S.st) n += 1;
  const k = `orng_${n}`, taken = keys.filter((x) => S.st[x] || x in S.stHidden).flatMap((x) => orOf(x).wins.filter((w) => w.start === 'rth').map((w) => w.min));
  S.orSet = { ...S.orSet, [k]: orClean(set ? { ...orStart(k), ...set.settings } : orStart(k, taken), k) };
  orSave();
  S.st[k] = true;
  if (TK_MULTI) { workspaces.toActive({ type: 'study', key: k, on: true }); stRender(); return k; }
  studiesChanged(k);
  setLayers(S.layers);
  return k;
}
// One of the ready-made sets (OR_SETS): the copy that has its windows turned on, else another copy with them (what is on
// the chart stays as it is).
const orHas = (k, set) => JSON.stringify(orOf(k).wins) === JSON.stringify(orClean(set.settings, k).wins);
function orReady(set) {
  const has = orKeys().find((k) => orHas(k, set));
  if (!has) orAdd(set); else if (!S.st[has]) stSet(stItem(has), true);
}
// One of the others taken off (its box unticked, Remove): its settings go too.
function orRemove(k) {
  if (!OR_RE.test(k) || !(k in S.st)) return;
  if (k in S.stHidden) { delete S.stHidden[k]; saveHidden(); }
  delete S.st[k];
  const { [k]: _, ...rest } = S.orSet;
  S.orSet = rest;
  orSave();
  if (TK_MULTI) { workspaces.toActive({ type: 'study', key: k, on: null }); stRender(); return; }
  studiesChanged(k);
  setLayers(S.layers);
  if (stOpen === k) stOpen = '';
}
// A tab's, a template's or (a layout's chart) the page's: their settings, and the others on and off as st has them.
function orFollow(set, st = null) {
  const was = JSON.stringify(S.orSet);
  S.orSet = orSetClean(set);
  if (st) {
    for (const k of Object.keys(S.st)) if (OR_RE.test(k) && !(k in st)) delete S.st[k];
    for (const k of Object.keys(st)) if (OR_RE.test(k) && typeof st[k] === 'boolean' && S.st[k] !== st[k]) S.st[k] = st[k];
  }
  if (JSON.stringify(S.orSet) !== was || st) orShowAll();
}
// Its Studies panel: what it draws, Settings…, + Add another, Remove.
{
  const p = document.createElement('div');
  p.className = 'stp';
  p.dataset.p = 'orng';
  p.innerHTML = `<p class="hint" id="or-info"></p>
  <div class="row" id="or-sets"></div>
  <div class="row"><button type="button" id="or-set" title="Windows, extensions, session levels, colors">Settings…</button><span class="grow"></span>
  <button type="button" id="or-more" title="Another one on this chart, with settings of its own">+ Add another</button><button type="button" id="or-del" hidden>Remove</button></div>`;
  $('#st-panels').append(p);
}
function renderOrPanel(p, it) {
  const key = it.key, a = orOf(key), first = !it.inst && !S.st[key];
  p.dataset.k = key;
  const wins = a.wins.filter((w) => w.on).map(orWinName), lv = OR_LEVELS.filter(([k]) => a.levels[k].on).map(([, name]) => name.toLowerCase());
  const r = inst().rth, why = calSpec() ? ' Intraday charts only: on a D, W or M chart it draws nothing.' : '';
  $('#or-info').textContent = `${wins.length ? `${wins.join(', ')}${a.extOn ? ` with ${a.ext.map((m) => `${m}x`).join(', ')} extensions` : ''}` : 'No opening range'}`
    + `${lv.length ? `; ${lv.join(', ')}` : ''}. ${a.days === 1 ? 'Today only' : `The last ${a.days} days`}. Times in CT; the RTH open is ${r ? `${r[0]} CT for ${S.symbol}` : 'not set'}.`
    + ` Worked out from 1-minute bars, the same on every timeframe and bar type.${why}`;
  $('#or-set').onclick = () => { if (!S.st[key] && !(key in S.stHidden)) stSet(it, true); openInd(`or:${key}`); };
  const more = $('#or-more'), del = $('#or-del');
  more.textContent = first ? '+ Add' : '+ Add another';
  more.disabled = !first && orKeys().length > OR_MORE;
  more.onclick = () => {
    if (first) { stSet(it, true); return; }
    const k = orAdd();
    if (k) { stOpen = k; renderStudiesMenu(); if (!TK_MULTI) openInd(`or:${k}`); }
  };
  del.hidden = !it.inst;
  del.onclick = () => orRemove(key);
  $('#or-sets').replaceChildren(...OR_SETS.map((set) => {
    const there = orKeys().some((k) => S.st[k] && orHas(k, set));
    const b = Object.assign(document.createElement('button'), { type: 'button', textContent: `+ ${set.name}`, disabled: there, title: there ? 'On the chart' : 'Adds these windows, with what is on the chart left as it is' });
    b.onclick = () => { orReady(set); renderStudiesMenu(); };
    return b;
  }));
}
// ---- in the Indicators dialog: one entry per copy ('or:<key>'), groups Inputs (windows, extensions, days), Style (the
// box, the range lines, labels), Levels (the session's) and Price scale; kept as the chart's own (S.orSet).
function orSchema() {
  return [
    { name: 'wins', group: 'Inputs', label: 'Opening range windows', type: 'orwins', presets: OR_PRESETS, colors: OR_COLORS, most: OR_WIN_MAX, max: OR_MIN_MAX,
      starts: [['rth', 'RTH open'], ['globex', 'Globex open'], ['london', 'London open'], ['custom', 'Time (CT)']], ends: [['london', 'To London open'], ['rth', 'To RTH open'], ['close', 'To RTH close']], bad: orWinBad,
      description: 'Each window: its name, its length (5, 15, 30, 60 minutes, any other, or up to London\'s open or the RTH open or close), where it starts (the RTH open, the 17:00 CT Globex open, London\'s 08:00, or a time in CT) and its color. '
        + 'Its high, low and mid run from its end to the session\'s close (the RTH close for one that starts in regular hours). The RTH times are the symbol\'s own. London\'s 08:00 is 02:00 CT, and 03:00 CT for the few weeks a year when only one of the two has changed its clocks. '
        + 'Two sets are ready made, in Presets and in the Studies row of this one: Asia, London and New York, and the overnight range.' },
    { name: 'extOn', group: 'Inputs', label: 'Extensions', type: 'bool', description: 'Lines a multiple of the range above the high and below the low.' },
    { name: 'ext', group: 'Inputs', label: 'Extension multiples', type: 'string', description: 'Multiples of the range, separated by commas: 0.5, 1, 2 draws lines half a range, one range and two ranges above the high and below the low.' },
    { name: 'days', group: 'Inputs', label: 'Days shown', type: 'int', min: 1, max: OR_DAYS_MAX, description: '1: today only (the latest session). Labels and price-scale tags are on the latest day\'s lines only.' },
    { name: 'box', group: 'Style', label: 'Shade the window', type: 'bool', description: 'A box over the window, from its high to its low, in its color.' },
    { name: 'boxOp', group: 'Style', label: 'Box opacity', type: 'int', min: 0, max: 100 },
    ...OR_LINES.map(([k, name]) => ({ name: `p_${k}`, group: 'Style', label: name, type: 'plot', kind: 'line', nocolor: true, description: k === 'h' ? 'In each window\'s color.' : '' })),
    { name: 'labels', group: 'Style', label: 'Labels on the lines', type: 'bool', description: 'Each line\'s name and price at its right end; two at one price share one label.' },
    ...OR_LEVELS.map(([k, name]) => ({ name: `l_${k}`, group: 'Levels', label: name, type: 'plot', kind: 'line', text: true,
      description: { hi: 'The session\'s high so far, as of each bar (a session: the trade date, from the 17:00 CT open).', ph: 'The session before\'s high, low and close.',
        pc: 'The last trade before the session\'s regular-hours close (15:00 CT on ES and NQ, 13:30 CL, 12:30 GC; earlier on a half day), not CME\'s settlement.',
        rth: 'The first trade at or after the regular-hours open, from there to the regular-hours close.', wh: 'The week before\'s high and low (Monday to Friday trade dates).',
        mh: 'The month before\'s high and low.' }[k] || '' })),
    { name: 'axis', group: 'Price scale', label: 'Labels on the price scale', type: 'bool', description: 'The latest day\'s lines\' prices on the price scale.' },
  ];
}
// Why a window can't be on this symbol ('' if it can): it ends where it starts, or before.
function orWinBad(w) {
  if (!w.to) return '';
  const rth = inst().rth || null, day = sessionDay(Date.now()), s = orWinStart(day, w.start, rth), e = orWinEnd(day, w.to, orEnds(day, rth, false), rth);
  return !orEndOk(w.to, w.start) || (s != null && e != null && e <= s) ? 'it would end before it starts' : '';
}
const orExtText = (ext) => ext.join(', ');
function orDlgValues(a) {
  const v = { wins: a.wins.map((w) => ({ ...w })), extOn: a.extOn, ext: orExtText(a.ext), days: a.days, box: a.box, boxOp: a.boxOp, labels: a.labels, axis: a.axis };
  for (const [k] of OR_LINES) { const p = a.lines[k]; v[`p_${k}`] = { show: p.on, color: '#808080', opacity: p.op, width: p.width, dash: p.style }; }
  for (const [k] of OR_LEVELS) { const p = a.levels[k]; v[`l_${k}`] = { show: p.on, color: p.color, opacity: p.op, width: p.width, dash: p.style, text: p.text }; }
  return v;
}
function orDlgRecord(key, v) {
  const ext = String(v.ext ?? '').split(/[\s,;]+/).filter(Boolean).map(Number);
  return orClean({ wins: v.wins, extOn: !!v.extOn, ext, days: v.days, box: !!v.box, boxOp: v.boxOp, labels: !!v.labels, axis: !!v.axis,
    lines: Object.fromEntries(OR_LINES.map(([k]) => { const p = v[`p_${k}`]; return [k, { on: p.show !== false, op: p.opacity, width: p.width, style: p.dash }]; })),
    levels: Object.fromEntries(OR_LEVELS.map(([k]) => { const p = v[`l_${k}`]; return [k, { on: p.show !== false, color: p.color, op: p.opacity, width: p.width, style: p.dash, text: p.text }]; })) }, key);
}
// Its defaults (Reset to defaults): as a new one of its place starts (orStart).
const orFresh = (key) => orClean(orStart(key), key);
function orAdapter(key) {
  const values = () => orDlgValues(orOf(key)), defaults = () => orDlgValues(orFresh(key));
  const where = () => (key === 'orng' ? 'the first' : `the ${['', '', 'second', 'third', 'fourth'][Number(OR_RE.exec(key)[1])]}`);
  return {
    key: `or:${key}`, presetKey: 'orng', std: true, title: orName(key), version: '', colorFormat: 'hex', defaultsName: 'the defaults',
    note: `${orName(key)}: opening ranges and the session's levels, from 1-minute bars (every timeframe and bar type draws the same; alerts too). This chart's own (on every device): saved for ${setWhere()} only. Times are Central Time. Presets are shared by every copy.`,
    shown: () => !!S.st[key], show: (on) => hideStudy(key, !on),
    schema: orSchema, defaults, builtins: () => OR_SETS,
    overrides: () => { const v = values(), d = defaults(); return Object.fromEntries(Object.entries(v).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k]))); },
    perSymbol: () => ({}), symbolNames: [],
    async save(d) {
      if (!(key in S.st)) return;   // taken off since
      const v = { ...defaults(), ...d }, ext = String(v.ext ?? '').split(/[\s,;]+/).filter(Boolean).map(Number);
      if (ext.some((m) => !(m > 0 && m <= 100))) throw new Error('Extension multiples: numbers above 0, up to 100, separated by commas');
      if (!(Number.isInteger(v.days) && v.days >= 1 && v.days <= OR_DAYS_MAX)) throw new Error(`Days shown: 1 to ${OR_DAYS_MAX}`);
      S.orSet = { ...S.orSet, [key]: orDlgRecord(key, v) };
      orSave();
      orShowAll();
    },
    allMessage: () => `${where()[0].toUpperCase()}${where().slice(1)} Opening range on every tab of every chart, layout and workspace takes these settings. A chart without one is left as it is; each keeps its own eye (shown or hidden).`,
    async applyAll(d) {   // here first (as Apply), then the same copy on every chart (env.allCharts: orAllCharts)
      await this.save(d);
      return { or: true, key, rec: JSON.parse(JSON.stringify(orOf(key))) };
    },
  };
}
// Apply to all charts: these settings on the copy with the same key on every tab of every chart, layout and workspace
// that has it (the first one: every chart, on or off). Resolves to how many other workspaces took it.
async function orAllCharts(or) {
  if (TK_CELL !== null) {   // a chart of a layout: the page around it does the rest
    orAllHere(or);
    window.parent.postMessage({ tk: true, type: 'all', key: 'orngs', or }, location.origin);
    return 0;
  }
  if (!TK_MULTI) orAllHere(or);
  return workspaces ? workspaces.orAll(or, -1) : 0;
}
function orAllHere(or) {
  let n = 0;
  for (const t of S.tabs) {
    if (!t.own || t === ownTab()) continue;
    const set = tkOrPut(t.own.orngs, t.own.st, or);
    if (set !== t.own.orngs) { t.own = { ...t.own, orngs: set }; n += 1; }
  }
  if (n) saveTabs();
  if (ownTab()) {   // the chart's shared set (its linked tabs)
    const was = rawLocal('orngs', {}), shared = tkOrPut(was, rawLocal('studies', {}), or);
    if (shared !== was) local.set('orngs', JSON.stringify(shared));
  }
  const cur = tkOrPut(S.orSet, S.st, or);
  if (cur !== S.orSet) { S.orSet = orSetClean(cur); orSave(); orShowAll(); }
}
S.orRun.ready = true;

// ---- ES levels on SPX ('lvidx'; studies.js ixBuild, drawIxLevels): the future's daily levels on a free-data chart of
// its index (SPX: ES's, NDX: NQ's), each day converted with its own basis, ES minus SPX fixed at 08:31 CT, and before it
// a provisional one from the session before's close, dashed. The server works the days out (index_levels.py); they are
// asked for again as its answer says (every minute, every 10 s around the open) and at once when the levels change.
// Its settings are the chart's own (tabSet().lvidx: what differs from ixClean's), edited in the Indicators dialog. ------
const IX_MAX_DAYS = 60;
S.ix = { want: '', ans: null, err: '', timer: 0, x: { days: [], latest: null }, set: ixClean(null), room: 0 };
function ixSet() { return ixClean(tabSet().lvidx); }
function ixFut() { return ixFutureOf(ixSet(), S.symbol); }
// Whether it draws here: on, on a free-data chart of its future's index.
function ixHere() { return !!S.st.lvidx && !!S.ext && !!ixFut() && IX_PAIRS[ixFut()].charts.includes(String(S.symbol).toUpperCase()); }
function ixTitle(fut = ixFut() || 'ES') { return `${fut} levels on ${IX_PAIRS[fut].index}`; }
// The trading days to ask for: back to the chart's first bar (its weekdays; the server leaves out the holidays), 1 to 60.
function ixDays() {
  if (!S.bars.length) return 1;
  return Math.max(1, Math.min(IX_MAX_DAYS, Math.ceil((Date.now() - S.bars[0].t) / 86_400_000 * 5 / 7) + 2));
}
// The chart's bars, symbol or the study changed: asked for when what it needs is not what it has, else drawn again.
function ixSync() {
  const fut = ixHere() && S.bars.length ? ixFut() : null;
  const want = fut ? `${S.symbol}|${fut}|${ixDays()}|${S.replay ? Math.round(S.replay.at) : ''}` : '';
  if (want !== S.ix.want) {
    if (!want || !S.ix.want.startsWith(`${S.symbol}|${fut}|`)) S.ix.ans = null;   // another chart: none of the last one's
    S.ix.want = want;
    clearTimeout(S.ix.timer);
    if (want) ixRequest();
  }
  ixRender();
}
async function ixRequest() {
  clearTimeout(S.ix.timer);
  const want = S.ix.want, [, fut, days] = want.split('|');
  if (!want) return;
  try {
    const d = await api('GET', `/api/index_levels/${fut}?days=${days}${S.replay ? `&until=${Math.round(S.replay.at)}` : ''}`);
    if (S.ix.want !== want) return;
    S.ix.ans = d;
    S.ix.err = '';
  } catch (e) {
    if (S.ix.want !== want) return;
    S.ix.err = e.message;   // the last answer stays
  }
  ixRender();
  if (!S.replay) S.ix.timer = setTimeout(ixRequest, Math.max(5000, S.ix.ans?.poll_ms || 60_000));
}
// The levels changed (a new publication, the levels file): the future's answer again at once.
function ixLevelsMsg(sym) {
  if (S.ix.want && S.ix.want.split('|')[1] === levelsRootOf(sym)) ixRequest();
}
const levelsRootOf = (sym) => ({ MES: 'ES', MNQ: 'NQ' }[sym] || sym);
function ixRender() {
  S.ix.set = ixSet();
  const ans = ixHere() && S.ix.ans?.future === ixFut() ? S.ix.ans : null;
  S.ix.x = ixBuild(ans, S.bars, S.ix.set, { cal: calSpec(), now: S.replay ? S.replay.at : Date.now() });
  ixPrim.update();
  ixPrim.labels.update();
  const room = ixLabelRoom();   // the right margin for the latest day's labels, when that changes
  if (room !== S.ix.room) { S.ix.room = room; amtLayout(); }
  if (!S.hovering) legend(S.lastBar);
}
// The room the latest day's labels take right of the last bar (its lines running on past it), in px; 0 with none.
function ixLabelRoom() {
  const d = S.ix.x.latest, set = S.ix.set;
  if (!d || !d.live || set.labels === 'none') return 0;
  const chars = Math.max(d.prov ? 34 : 0, ...d.lines.map(([name, es, px]) => ixName(name, set).length + px.toFixed(2).length + 1
    + (set.labels === 'es' ? es.toFixed(2).length + 6 : 0)));
  return Math.ceil(chars * Math.max(10, Math.round(S.cs.fontSize * 0.92)) * 0.56) + 14;
}
function ixState() {
  if (!S.st.lvidx || !S.ix.x.latest) return null;
  return { x: S.ix.x, bars: S.bars, set: S.ix.set, fmt: (v) => v.toFixed(2), font: Math.max(10, Math.round(S.cs.fontSize * 0.92)),
    bg: `${S.cs.bg}${S.cs.bg.length === 7 ? 'e6' : ''}`, dim: C.dim, avoid: orAvoid(), cal: calSpec(), future: S.ix.ans?.future || 'ES' };
}
const ixPrim = new IxLevelsPrimitive(() => ixState());
ixPrim.labels = new IxLevelsPrimitive(() => ixState(), 'labels');   // in front of the bars whatever its layer, as drawings are
candles.attachPrimitive(ixPrim);
candles.attachPrimitive(ixPrim.labels);
// The day the legend and the data window speak of: the one under the crosshair, else the latest (the one still to open
// included, with why it draws nothing).
function ixLegendDay() {
  const x = S.ix.x, hovered = S.hovering && S.hoverIdx >= 0 ? ixDayAt(x, S.hoverIdx) : null;
  return hovered || x.days.at(-1) || null;
}
// Its legend row: its name and the day's basis (or why none); hovering, the line nearest the crosshair's price, its index
// value and the future's level side by side, in its color.
function ixLegendRow() {
  if (!S.ix) return { id: 'lvidx', text: ixTitle(), eye: true };
  const name = ixTitle(), parts = [[name, '']], d = ixLegendDay();
  const why = !ixFut() || !IX_PAIRS[ixFut()].charts.includes(String(S.symbol).toUpperCase())
    ? `for a chart of ${IX_PAIRS[ixFut() || 'ES'].index}` : !S.ix.ans ? (S.ix.err ? `not loaded: ${S.ix.err}` : 'loading…') : '';
  if (why) parts.push([` · ${why}`, C.dim]);
  else if (d) {
    const latest = d === S.ix.x.days.at(-1);
    const when = latest ? '' : `${new Date(`${d.date}T12:00:00Z`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' })}: `;
    parts.push([` · ${when}${ixBasisText(d)}`, C.dim]);
    const set = S.ix.set, p = S.hoverY == null ? NaN : candles.coordinateToPrice(S.hoverY);
    if (S.hovering && d.basis && Number.isFinite(p) && d.lines.length) {
      const [ln, es, px] = d.lines.filter(([n]) => set[ixKind(n)].show).reduce((a, b) => (Math.abs(b[2] - p) < Math.abs(a[2] - p) ? b : a), d.lines[0]);
      parts.push([` · ${ixName(ln, set)} ${px.toFixed(2)} (${S.ix.ans.future} ${es.toFixed(2)})`, set[ixKind(ln)].color]);
    }
  }
  return { id: 'lvidx', text: parts.map((x) => x[0]).join(''), eye: true, parts };
}
function ixLegendRows() {   // a free-data chart's legend: its row alone
  if (!S.ix) return [];
  return 'lvidx' in S.stHidden ? [{ id: 'lvidx', text: ixTitle(), hidden: true }] : S.st.lvidx ? [ixLegendRow()] : [];
}
// The data window: the day's basis, then each line's index value and the future's level, in its color.
function ixDataCells(i) {
  if (!S.st.lvidx || !S.ix?.ans) return [];
  const d = ixDayAt(S.ix.x, i) || (i === S.bars.length - 1 ? S.ix.x.latest : null), set = S.ix.set, fut = S.ix.ans.future;
  if (!d?.basis) return [];
  return [['Basis', `${d.basis.value.toFixed(2)}${d.prov ? ' prov.' : ''}`, '', '', true],
    ...d.lines.filter(([n]) => set[ixKind(n)].show).map(([n, es, px]) => [ixName(n, set), `${px.toFixed(2)} · ${fut} ${es.toFixed(2)}`, '', set[ixKind(n)].color])];
}
// Its Studies panel: what it draws, and Settings….
{
  const p = document.createElement('div');
  p.className = 'stp';
  p.dataset.p = 'lvidx';
  p.innerHTML = `<p class="hint" id="ix-info"></p>
  <div class="row"><button type="button" id="ix-set" title="Pair, provisional lines, colors, labels">Settings…</button></div>`;
  $('#st-panels').append(p);
}
function renderIxPanel(it) {
  const set = ixSet(), fut = ixFut();
  $('#ix-info').textContent = `${fut ? ixTitle(fut) : 'For an SPX or NDX chart'}: each day's ${fut || 'ES'} levels minus that day's basis, `
    + `${fut || 'ES'} minus ${fut ? IX_PAIRS[fut].index : 'SPX'} at 08:31 CT (each one's 08:30 one-minute bar's close, not the index's first print, `
    + `often stale). Before 08:31: ${set.prov ? 'a provisional basis from the session before\'s close, dashed' : 'nothing (provisional lines off)'}.`;
  $('#ix-set').onclick = () => { if (!S.st.lvidx && !('lvidx' in S.stHidden)) stSet(it, true); openInd('lvidx'); };
}
// ---- in the Indicators dialog ('lvidx'): Inputs (pair, provisional lines), Style (each kind's line and label text) and
// Labels; the chart's own (tabSet().lvidx) --------------------------------------------------------------------------
const IX_PAIR_NAMES = [['auto', 'By the chart'], ['ES', 'ES on SPX'], ['NQ', 'NQ on NDX']];
const IX_LABEL_NAMES = [['price', 'Name and price'], ['es', 'Name, price and the future\'s level'], ['none', 'None']];
function ixSchema() {
  const line = (name, label, description) => ({ name, group: 'Style', label, type: 'plot', kind: 'line', text: true, description });
  return [
    { name: 'pair', group: 'Inputs', label: 'Levels', choices: IX_PAIR_NAMES.map(([, t]) => t),
      description: 'Whose daily levels, on which index chart. By the chart: ES levels on an SPX chart, NQ levels on an NDX chart.' },
    { name: 'prov', group: 'Inputs', label: 'Provisional lines before 08:31', type: 'bool',
      description: "When the day's levels are there before 08:31 CT: the levels converted with the session before's basis (the future at the index's close minus the index's close, the same minute), dashed, until the open's basis is there." },
    line('pivot', 'Pivot', 'Its line and its label (P).'),
    line('res', 'Resistance', 'R1, R2...: the label text before each number.'),
    line('sup', 'Support', 'S1, S2...: the label text before each number.'),
    { name: 'labels', group: 'Labels', label: 'Labels', choices: IX_LABEL_NAMES.map(([, t]) => t),
      description: "On the latest day's lines: each name and index price, and the future's level beside it if picked." },
    { name: 'axis', group: 'Labels', label: 'Prices on the price scale', type: 'bool', description: "The latest day's lines' prices on the price scale." },
  ];
}
function ixDlgValues(s) {
  const plot = (x) => ({ show: x.show, color: x.color, opacity: x.opacity, width: x.width, dash: x.dash, text: x.text });
  return { pair: IX_PAIR_NAMES.find(([k]) => k === s.pair)[1], prov: s.prov, pivot: plot(s.pivot), res: plot(s.res), sup: plot(s.sup),
    labels: IX_LABEL_NAMES.find(([k]) => k === s.labels)[1], axis: s.axis };
}
// The chart's settings from the dialog's values: what differs from the defaults (none: the defaults).
function ixDlgRecord(v) {
  const s = ixClean({ ...v, pair: IX_PAIR_NAMES.find(([, t]) => t === v.pair)?.[0], labels: IX_LABEL_NAMES.find(([, t]) => t === v.labels)?.[0] });
  const d = ixClean(null);
  return Object.fromEntries(Object.entries(s).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k])));
}
function ixAdapter() {
  const values = () => ixDlgValues(ixSet()), defaults = () => ixDlgValues(ixClean(null));
  return {
    key: 'lvidx', presetKey: 'lvidx', std: true, title: ixTitle(), version: '', colorFormat: 'hex', defaultsName: 'the defaults',
    note: `${ixTitle()}: the daily levels the Daily levels study draws on the ${ixFut() || 'ES'} chart, each day minus its basis, `
      + `the future minus the index at 08:31:00 CT (each one's 08:30 one-minute bar's close; the index's first 08:30 print is often stale: `
      + `many stocks have not opened yet), fixed for the day. This chart's own (on every device): saved for ${setWhere()} only. Times are Central Time.`,
    shown: () => !!S.st.lvidx, show: (on) => hideStudy('lvidx', !on),
    schema: ixSchema, defaults,
    overrides: () => { const v = values(), d = defaults(); return Object.fromEntries(Object.entries(v).filter(([k, x]) => JSON.stringify(x) !== JSON.stringify(d[k]))); },
    perSymbol: () => ({}), symbolNames: [],
    async save(d) {
      const rec = ixDlgRecord({ ...defaults(), ...d });
      tabSetSave('lvidx', Object.keys(rec).length ? rec : null);
      ixSettingsChanged();
    },
  };
}
// Its settings changed (here, or the chart's tab or the layout's page): asked for again for another pair, else drawn.
function ixSettingsChanged() {
  ixSync();
  stRender();
  indDlg.refresh();
}

// ---- anchored VWAPs: adding one, anchoring, its settings (Studies ▾ > Anchored VWAP), dragging its ▲ -------------
let avOpen = '', avTab = 'in';   // the one whose settings show, and which of them: Inputs or Style
// A change to the chart's anchored VWAPs: saved with its studies, drawn, and the menu and legend again; an anchor
// before the bars loaded loads them back to it.
function avChanged() {
  // a box still focused is let go of first: its change, if it has one still to send, comes now, not as the menu drawn
  // again below takes it out (Chrome's error: a node moved while it blurs)
  const f = document.activeElement;
  if (f && f !== document.body && $('#st-menu').contains(f)) f.blur();
  avSave();
  drawAvwap();
  applyStudyVisibility();
  stRender();
  legend(S.lastBar);
  avBack();
}
function avTap(id) {   // the next bar tapped (clicked) anchors a new one, or moves this one (id)
  const why = stBlocked(stItem('avwap'));
  if (why) { toast(why); return; }
  openSt(false); setPlacing(false); setAnchoring({ id });
  toast(id ? 'Tap the bar to move the anchor to (Esc cancels)' : 'Tap the bar to anchor the VWAP at (Esc cancels)');
}
// A new one anchored at t, or one moved there (id): saved and drawn, its settings the ones that open.
function avAnchor(id, t) {
  if (!Number.isFinite(t)) return;
  let a = id ? S.av.find((x) => x.id === id) : null;
  if (id && !a) return;
  if (a) a.t = t;
  else {
    if (avShown().length >= AV_MAX) { toast(`Up to ${AV_MAX} anchored VWAPs on a chart for one symbol`); return; }
    S.av.push(a = avNew(t));
  }
  avOpen = a.id;
  avChanged();
  toast(`${avName(a)} CT ${id ? 'moved' : 'added'}`);
}
function avRemove(id) {
  S.av = S.av.filter((a) => a.id !== id);
  if (avOpen === id) avOpen = '';
  avChanged();
}
// Quick anchors, on the chart's bars and CME's clock (CT): this session's 17:00 open (a Monday's on Sunday), the latest
// regular-hours open, the prior session's high or low bar, the first session of the week, month, quarter or year
// (its 17:00 open the evening before; a day CME is closed doesn't count), the highest high or lowest low in view.
const AV_QUICK = [['session', "This session's open (17:00 CT)"], ['rth', 'RTH open'], ['pdh', "Prior session's high bar"],
  ['pdl', "Prior session's low bar"], ['week', 'Start of the week'], ['month', 'Start of the month'], ['quarter', 'Start of the quarter'],
  ['year', 'Start of the year'], ['hi', 'Highest high in view'], ['lo', 'Lowest low in view']];
// The moment one anchors at (epoch ms), or null: not on these bars (no prior session loaded, no bars in view).
function avQuick(kind) {
  const bars = S.bars, n = bars.length;
  if (!n) return null;
  const last = bars[n - 1], day = sessionDay(last.t);
  const shift = (d, k) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + k); return x.toISOString().slice(0, 10); };
  const open = (d) => ctInputToMs(`${shift(d, -1)}T17:00`);   // a trade date's session opens at 17:00 CT the day before
  if (kind === 'session') return open(day);
  if (kind === 'rth') {
    const r = inst().rth;
    if (!r) return null;
    for (let i = n - 1; i >= 0 && bars[i].t > last.t - 8 * 86_400_000; i--) {   // the latest bar in regular hours: its day's open
      const d = sessionDay(bars[i].t), o = ctInputToMs(`${d}T${r[0]}`);
      if (bars[i].t >= o && bars[i].t < ctInputToMs(`${d}T${r[1]}`)) return o;
    }
    return ctInputToMs(`${day}T${r[0]}`);   // day bars: the open inside the last one
  }
  if (kind === 'pdh' || kind === 'pdl') {
    let i = n - 1;
    while (i >= 0 && sessionDay(bars[i].t) === day) i--;   // back past this session
    if (i < 0) return null;
    const prev = sessionDay(bars[i].t), hi = kind === 'pdh';
    let best = i;
    for (let j = i; j >= 0 && sessionDay(bars[j].t) === prev; j--) if (hi ? bars[j].h >= bars[best].h : bars[j].l <= bars[best].l) best = j;   // the first of equal ones
    return bars[best].t;
  }
  if (kind === 'hi' || kind === 'lo') {
    const r = chart.timeScale().getVisibleLogicalRange(), a = Math.max(0, Math.ceil(r?.from ?? 0)), b = Math.min(n - 1, Math.floor(r?.to ?? n - 1));
    if (a > b) return null;
    let best = a;
    for (let j = a; j <= b; j++) if (kind === 'hi' ? bars[j].h > bars[best].h : bars[j].l < bars[best].l) best = j;
    return bars[best].t;
  }
  const [y, m] = day.split('-').map(Number), wd = new Date(`${day}T12:00:00Z`).getUTCDay(), mm = (k) => String(k).padStart(2, '0');
  const start = { week: shift(day, -((wd + 6) % 7)), month: `${y}-${mm(m)}-01`, quarter: `${y}-${mm(m - (m - 1) % 3)}-01`, year: `${y}-01-01` }[kind];
  if (!start) return null;
  let d = start;
  for (let k = 0; k < 10 && (!(new Date(`${d}T12:00:00Z`).getUTCDay() % 6) || S.holidays?.[d]?.closed); k++) d = shift(d, 1);   // its first trade date
  return open(d);
}
function avQuickSelect(label, pick) {   // a list of the quick anchors: the one picked goes to pick(its time)
  const sel = document.createElement('select');
  sel.append(new Option(label, ''), ...AV_QUICK.map(([v, name]) => new Option(name, v)));
  sel.setAttribute('aria-label', label);
  sel.onchange = () => {
    const k = sel.value, t = k ? avQuick(k) : null;
    sel.value = '';
    if (k && t == null) toast(k === 'pdh' || k === 'pdl' ? 'The prior session is not on the bars loaded: scroll back, or pick a longer timeframe' : 'No bars for that here');
    else if (t != null) pick(t);
  };
  return sel;
}
// Studies ▾ > Anchored VWAP: add one (tap a bar, a quick anchor, or a date and time typed in CT), then each one on the
// chart for this symbol: its name (click for its settings), eye and remove; open, TradingView's Inputs and Style.
function renderAvPanel() {
  const box = $('#av-list');
  if (!box) return;
  const why = stBlocked(stItem('avwap'));
  $('#av-tap').disabled = $('#av-add').disabled = !!why;
  if ($('#av-quick').options.length < 2) $('#av-quick').replaceWith(Object.assign(avQuickSelect('+ Quick anchor…', (t) => avAnchor(null, t)), { id: 'av-quick' }));
  $('#av-quick').disabled = !!why;
  if (!$('#av-at').value && S.lastBar) $('#av-at').value = msToCtInput(S.lastBar.t);
  box.replaceChildren(...avShown().map(avCard));
  renderAvInfo();
}
// (index.html's panel held the one anchor's Set anchor and Clear: its rows now)
document.querySelector('#st-panels .stp[data-p="avwap"]').innerHTML = `
  <div class="row"><button type="button" id="av-tap" title="Then tap (click) the bar to anchor it at">+ Tap a bar</button><select id="av-quick" aria-label="Add one at a quick anchor"></select></div>
  <div class="row"><input type="datetime-local" id="av-at" aria-label="Anchor date and time, Central Time"><small>CT</small><button type="button" id="av-add">+ Add</button></div>
  <div id="av-list"></div>
  <p id="av-info" class="hint"></p>`;
$('#av-tap').onclick = () => avTap(null);
$('#av-add').onclick = () => {
  const t = ctInputToMs($('#av-at').value);
  if (t == null) { toast('Type a date and time (Central Time)'); return; }
  avAnchor(null, t);
};
function avNote(a) {   // what is off about where it starts
  const x = S.avx[a.id];
  if (!S.bars.length || a.hidden) return '';
  if (!x || x.i0 < 0) return 'No bar at or after its anchor yet: it starts when one comes.';
  if (a.t < S.bars[0].t) return 'Its anchor is before the bars this chart could load: it starts at the first bar.';
  return '';
}
function renderAvInfo() {
  const info = $('#av-info');
  if (!info) return;
  const why = stBlocked(stItem('avwap')), n = avShown().length;
  info.textContent = why || (n ? `Drag a ▲ under its anchor bar to move it. This chart's own, for ${S.symbol}.`
    : 'Tap a bar, pick a quick anchor, or type a date and time (Central Time).');
  document.querySelectorAll('#av-list .av-card').forEach((c) => {
    const a = S.av.find((x) => x.id === c.dataset.id), note = c.querySelector('.av-note');
    if (a && note) note.textContent = avNote(a);
  });
}
const avEl = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
function avCard(a) {
  const open = avOpen === a.id, card = avEl('div', { className: `av-card${open ? ' open' : ''}${a.hidden ? ' off' : ''}` });
  card.dataset.id = a.id;
  const sw = avEl('span', { className: 'av-sw' });
  sw.style.background = a.plots.v.color;
  const nm = avEl('button', { type: 'button', className: 'av-nm', title: open ? 'Fold its settings' : 'Its settings' }, avName(a), avEl('span', { className: 'st-chev', textContent: open ? ' ▾' : ' ›' }));
  nm.setAttribute('aria-expanded', String(open));
  nm.onclick = () => { avOpen = open ? '' : a.id; renderAvPanel(); };
  const eye = avEl('button', { type: 'button', className: 'lg-b', title: a.hidden ? 'Show' : 'Hide (stays on the list)', innerHTML: eyeSvg(a.hidden) });
  eye.setAttribute('aria-label', `${a.hidden ? 'Show' : 'Hide'} ${avName(a)}`);
  eye.onclick = () => { a.hidden = !a.hidden; avChanged(); };
  const del = avEl('button', { type: 'button', className: 'lg-b', textContent: '✕', title: 'Remove' });
  del.setAttribute('aria-label', `Remove ${avName(a)}`);
  del.onclick = () => avRemove(a.id);
  card.append(avEl('div', { className: 'row av-head' }, sw, nm, avEl('span', { className: 'grow' }), eye, del));
  if (!open) return card;
  const tabs = avEl('div', { className: 'row seg av-tabs' });
  for (const [t, label] of [['in', 'Inputs'], ['style', 'Style']]) {
    const b = avEl('button', { type: 'button', textContent: label, className: avTab === t ? 'on' : '' });
    b.onclick = () => { avTab = t; renderAvPanel(); };
    tabs.append(b);
  }
  card.append(tabs, ...(avTab === 'in' ? avInputs(a) : avStyleRows(a)), avEl('p', { className: 'hint av-note', textContent: avNote(a) }));
  return card;
}
const avRow = (label, ...kids) => avEl('div', { className: 'row' }, avEl('span', { className: 'dim', textContent: label }), ...kids);
function avSelect(label, choices, value, set) {
  const sel = avEl('select', {}, ...choices.map(([v, name]) => new Option(name, v)));
  sel.value = value;
  sel.setAttribute('aria-label', label);
  sel.onchange = () => { set(sel.value); avChanged(); };
  return sel;
}
function avCheck(label, on, set) {
  const box = avEl('input', { type: 'checkbox', checked: on });
  box.onchange = () => { set(box.checked); avChanged(); };
  return avEl('label', { className: 'chk' }, box, ` ${label}`);
}
function avNumber(label, value, lo, hi, step, set) {   // whole steps of `step`; out of range: as it was, and why
  const inp = avEl('input', { type: 'number', min: lo, max: hi, step, value, title: label });
  inp.setAttribute('aria-label', label);
  inp.onchange = () => {
    const v = Number(inp.value);
    if (inp.value === '' || !(v >= lo && v <= hi)) { inp.value = value; toast(`${label}: ${lo} to ${hi}`); return; }
    set(v);
    avChanged();
  };
  return inp;
}
// Inputs: the anchor (typed in CT, tapped, or a quick one), the source, the bands' kind and each band's multiplier.
function avInputs(a) {
  const at = avEl('input', { type: 'datetime-local', value: msToCtInput(a.t) });
  at.setAttribute('aria-label', 'Anchor date and time, Central Time');
  at.onchange = () => { const t = ctInputToMs(at.value); if (t == null) at.value = msToCtInput(a.t); else avAnchor(a.id, t); };
  const tap = avEl('button', { type: 'button', textContent: 'Tap a bar', title: 'Then tap the bar to move the anchor to' });
  tap.onclick = () => avTap(a.id);
  const unit = a.mode === 'pct' ? '%' : 'σ';
  return [
    avRow('Anchor, CT', at),
    avEl('div', { className: 'row av-move' }, tap, avQuickSelect('Move to…', (t) => avAnchor(a.id, t))),
    avRow('Source', avSelect('Source', Object.entries(AV_SRC_NAMES), a.src, (v) => { a.src = v; })),
    avRow('Bands', avSelect('Bands calculation', [['sd', 'Standard deviation'], ['pct', 'Percentage']], a.mode, (v) => { a.mode = v; })),
    ...a.bands.map((b, j) => avEl('div', { className: 'row av-band' }, avCheck(`Band ${j + 1}`, b.on, (v) => { b.on = v; }),
      avEl('small', { textContent: '×' }), avNumber(`Band ${j + 1} multiplier`, b.m, 0, 100, 0.5, (v) => { b.m = v; }), avEl('small', { textContent: unit }))),
  ];
}
// Style: each line (on, color, opacity, width, solid / dashed / dotted), each band pair's fill (on, color, opacity), the
// prices on the axis, the name on the line. A new color for the VWAP goes to the bands and fills that had its color.
function avStyleRows(a) {
  const color = (label, p, follow) => {
    const inp = avEl('input', { type: 'color', value: p.color, title: `${label} color` });
    inp.setAttribute('aria-label', `${label} color`);
    inp.onchange = () => {
      const was = p.color;
      p.color = inp.value;
      if (follow) for (const q of [...Object.values(a.plots), ...a.fills]) if (q.color === was) q.color = inp.value;
      avChanged();
    };
    return inp;
  };
  const op = (label, p) => avNumber(`${label} opacity %`, p.op, 0, 100, 5, (v) => { p.op = v; });
  const short = (name) => name.replace(/^(Upper|Lower) band/, '$1');   // "Upper 1"
  const lines = AV_PLOTS.flatMap(([k, name, band]) => {
    const p = a.plots[k], row = [avCheck(short(name), p.on, (v) => { p.on = v; }), color(name, p, k === 'v'), op(name, p),
      avSelect(`${name} width`, [1, 2, 3, 4].map((w) => [String(w), `${w} px`]), String(p.width), (v) => { p.width = Number(v); }),
      avSelect(`${name} style`, [['solid', 'Solid'], ['dashed', 'Dashed'], ['dotted', 'Dotted']], p.style, (v) => { p.style = v; })];
    if (band && !a.bands[band - 1].on) row.forEach((e) => { e.classList.add('av-dim'); e.title = `Band ${band} is off (Inputs)`; });   // drawn once it is on
    return row;
  });
  const fills = a.fills.flatMap((f, j) => [avCheck(`Fill ${j + 1}`, f.on, (v) => { f.on = v; }), color(`Fill ${j + 1}`, f, false), op(`Fill ${j + 1}`, f),
    avEl('span'), avEl('span')]);
  const head = ['', '', 'Opacity', 'Width', 'Style'].map((t) => avEl('small', { textContent: t }));
  return [avEl('div', { className: 'av-grid' }, ...head, ...lines, ...fills),
    avCheck('Prices on the price scale', a.axis, (v) => { a.axis = v; }), avCheck('Name on the line', a.label, (v) => { a.label = v; })];
}
// Dragging a ▲ (mouse or finger) moves its anchor bar by bar, the lines with it; let go, it stays there. Ahead of the
// drawings (one under it waits), and the chart doesn't scroll meanwhile.
let avDragging = null, avDragFrame = 0;   // { a, t: where it was, x0, moved, lock: the chart's scroll and scale settings }
function avHit(x, y, tol) {
  for (const a of avShown().slice().reverse()) {
    if (a.hidden || !(S.avx[a.id]?.i0 >= 0)) continue;
    const m = avPrim.markerAt(avState(a));
    if (m && Math.abs(x - m.x) <= tol + 5 && y >= m.y - tol && y <= m.y + 9 + tol) return a;
  }
  return null;
}
const avLocal = (e) => { const r = $('#chart').getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top - ppTop() }; };   // (in the price pane)
const avInPane = ({ x, y }) => x >= 0 && y >= 0 && x <= ppSize().width && y <= ppSize().height;
$('#chart-wrap').addEventListener('pointerdown', (e) => {
  if (e.button > 0 || S.anchoring || S.placing || S.replayPick || drawings.state.tool !== 'select' || !avShown().length) return;
  const p = avLocal(e), a = avInPane(p) && avHit(p.x, p.y, e.pointerType === 'mouse' ? 2 : 10);
  if (!a) return;
  e.preventDefault();
  e.stopPropagation();
  const o = chart.options();
  avDragging = { a, t: a.t, x0: p.x, moved: false, lock: structuredClone({ handleScroll: o.handleScroll, handleScale: o.handleScale }) };
  chart.applyOptions({ handleScroll: false, handleScale: false });
}, true);
window.addEventListener('pointermove', (e) => {
  const d = avDragging;
  if (!d) return;
  const { x } = avLocal(e);
  if (!d.moved && Math.abs(x - d.x0) < 3) return;
  d.moved = true;
  const l = chart.timeScale().coordinateToLogical(x), i = l == null ? -1 : Math.max(0, Math.min(S.bars.length - 1, Math.round(l)));
  if (i < 0 || S.bars[i].t === d.a.t) return;
  d.a.t = S.bars[i].t;
  avDragFrame ||= requestAnimationFrame(() => {   // a frame at a time
    avDragFrame = 0;
    if (avDragging?.a !== d.a) return;
    const i0 = anchoredStart(S.bars, d.a.t, avwapPeriod());
    if (i0 >= 0) avFull(d.a, avOf(d.a), i0);
    avPrim.update();
  });
}, true);
function avLetGo(keep) {
  const d = avDragging;
  if (!d) return;
  avDragging = null;
  chart.applyOptions(d.lock);
  if (!keep) d.a.t = d.t;   // the system took the touch: where it was
  if (keep && d.moved && d.a.t !== d.t) { avOpen = d.a.id; avChanged(); toast(`${avName(d.a)} CT moved`); } else drawAvwap();
}
window.addEventListener('pointerup', () => avLetGo(true), true);
window.addEventListener('pointercancel', () => avLetGo(false), true);
$('#chart').addEventListener('pointermove', (e) => {   // after the drawings' own pointer (theirs is on the page, first)
  if (e.pointerType !== 'mouse' || (!avDragging && !avShown().length)) return;
  const p = avLocal(e), over = avDragging ? 'grabbing' : avInPane(p) && drawings.state.tool === 'select' && avHit(p.x, p.y, 2) ? 'grab' : null;
  if (over) $('#chart').style.cursor = over;
});
$('#st-btn').onclick = (e) => { e.stopPropagation(); openSt($('#st-menu').hidden); };
$('#st-menu').onclick = (e) => e.stopPropagation();
renderStudiesMenu();
indsBuild();
applyStudyVisibility();
amtLayout();
fpLayout();


// ---- alerts ---------------------------------------------------------------------------------
// timeout (ms): a request still unanswered then is given up (one on a dead connection can wait minutes for TCP).
async function api(method, path, body, { timeout, signal } = {}) {   // signal: the caller drops the request
  const stop = timeout || signal ? new AbortController() : null;
  const timer = timeout && setTimeout(() => stop.abort(new Error(`No answer from the server in ${timeout / 1000} s`)), timeout);
  const drop = () => stop.abort(signal.reason);
  signal?.addEventListener('abort', drop);
  try {
    const r = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined, signal: stop?.signal });
    if (r.status === 401 && path !== '/api/auth/login') authCheck();   // signed out, or a request that crossed a login change
    if (!r.ok) {
      const e = await r.json().catch(() => ({}));
      throw Object.assign(new Error(typeof e.detail === 'string' ? e.detail : JSON.stringify(e.detail ?? r.statusText)), { status: r.status });
    }
    return r.status === 204 ? null : await r.json();
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', drop);
  }
}
const fail = (e) => toast(e.message);

// Alerts work as on TradingView: a Create alert dialog (the button, Alt+A, the chart's right-click menu or the +
// by the price axis), "Add alert" for a one-click crossing alert, alert lines dragged to a new price, and a list
// that shows each alert's state.
const OPS = { cross: 'Crossing', above: 'Crossing up', below: 'Crossing down', gt: 'Greater than', lt: 'Less than', enter: 'Entering channel', exit: 'Exiting channel',
  inside: 'Inside channel', outside: 'Outside channel' };
const CHANNEL = new Set(['enter', 'exit']);   // a price alert's channel (its price and price2)
// An indicator alert's channel (ind_alerts.CHANNELS): a series (the price or a line) against an upper bound b and a lower
// bound c, each a line of the indicator or a value. Inside and Outside are an indicator alert's only.
const IND_CHANNEL = new Set(['enter', 'exit', 'inside', 'outside']);
// A stock's, a series' or a formula's alert (no instrument): its chart's tick and decimals while it is this chart,
// else six significant digits, as the server writes them (free_alerts.free_fmt)
const freeOwn = (sym) => !S.instruments[sym] && sym === S.symbol && S.ext?.decimals != null;
const symTick = (sym) => S.instruments[sym]?.tick_size || (freeOwn(sym) ? S.ext.tick : 0);
const symDec = (sym) => S.instruments[sym]?.decimals ?? (freeOwn(sym) ? S.ext.decimals : 2);
const snap = (p, sym = S.symbol) => (symTick(sym) ? +(Math.round(p / symTick(sym)) * symTick(sym)).toFixed(symDec(sym)) : +(+p).toPrecision(10));
function freeFmt(p) {
  const v = Number(p), d = v ? Math.min(10, Math.max(2, 5 - Math.floor(Math.log10(Math.abs(v))))) : 2;
  const [w, f = ''] = v.toFixed(d).split('.');
  return `${w}.${f.replace(/0+$/, '').padEnd(2, '0')}`;
}
const fmtSym = (sym, p) => (bondTick(sym) ? bond32(p, symTick(sym)) : S.instruments[sym] || freeOwn(sym) ? Number(p).toFixed(symDec(sym)) : freeFmt(p));
const num = (v) => parse32(v);   // 110'165 (32nds) as well as 7450.25

function quickAlert(price) {   // "Add alert": price crossing this level, once (a stock's or a formula's on its quotes)
  const p = snap(price);
  return api('POST', '/api/alerts', { symbol: S.symbol, kind: 'price', price: p, direction: 'cross', ibkr: chartOwnIbkr() })
    .then(() => toast(`Alert: ${S.symbol} crossing ${px(p)}`)).catch(fail);
}

// Study alerts: price touching a VWAP (or one of its bands) or a session profile's POC, VAH or VAL. The VWAPs by anchor
// period: the study the server knows each by (study_alerts.VWAPS), and its name in the alert list.
const VW_STUDY = { session: 'vwap', rth: 'rth_vwap', week: 'vwap_week', month: 'vwap_month', quarter: 'vwap_quarter', year: 'vwap_year' };
const VW_STUDY_NAMES = { vwap: 'session VWAP', rth_vwap: 'RTH VWAP', vwap_week: 'weekly VWAP', vwap_month: 'monthly VWAP',
  vwap_quarter: 'quarterly VWAP', vwap_year: 'yearly VWAP' };
const vwStudy = (key) => VW_STUDY[vwOf(key).anchor];
const vwBandText = (band, mode) => `${band > 0 ? '+' : '−'}${Math.abs(band)}${mode === 'pct' ? '%' : 'σ'}`;
function studyName(p) {
  if (p.study === 'orng') return orAlertName(p);
  if (p.study in VW_STUDY_NAMES) return `${VW_STUDY_NAMES[p.study]}${p.band ? ` ${vwBandText(p.band, p.mode)}` : ''}`;
  return `${p.which === 'previous' ? 'previous' : 'developing'} ${(p.profile || 'eth').toUpperCase()} ${p.study.toUpperCase()}`;
}

// If/Then plan alerts (the server's alerts.py, ifthen.alert_band): each row alerts by itself. A line is one price (LO
// equal to HI, or one end open: LO 0, the line at HI; HI 9999999, at LO) and fires on a touch; a zone has both ends
// and fires when price comes into it. No bottom and no top: never. A row chosen is named by its [LO, HI] as written.
function ifAlertBand(low, high) {
  const lo = Math.min(low, high), hi = Math.max(low, high);
  if (lo <= 0 && hi > 1000000) return null;
  if (lo <= 0) return { kind: 'line', lo: hi, hi };
  if (hi > 1000000 || lo === hi) return { kind: 'line', lo, hi: lo };
  return { kind: 'zone', lo, hi };
}
function ifBandText(sym, low, high) {
  const b = ifAlertBand(low, high), f = (v) => fmtSym(sym, v);
  return !b ? 'no price' : b.kind === 'line' ? f(b.lo) : `${f(b.lo)}–${f(b.hi)}`;
}
const ifRowsText = (sym, rows) => (rows === 'all' || !Array.isArray(rows) ? 'all rows' : rows.map(([lo, hi]) => ifBandText(sym, lo, hi)).join(', '));

// [condition, details] for the list.
// Indicator alert series, as the server names them (ind_alerts.line_name): "Bollinger(14,2) Upper", "EMA(21)".
function indLineName(d) {
  if ('value' in d) return String(d.value);
  if (d.ind === 'price') return 'price';
  const x = indLineNew(d), def = IND_DEFS[x.ind];
  if (!def) return d.ind;
  // a source and moving average types not the indicator's own after its settings: "Keltner(20,2,close,EMA,ATR) Upper"
  const label = def.lines.find(([k]) => k === x.line)?.[1] || x.line, args = [...def.params.map(([k]) => x[k]), ...indCalcWords({ ...x, type: x.ind })].join(',');
  return `${def.name}${args ? `(${args})` : ''}${label === def.name ? '' : ` ${label}`}`;
}
// A channel's bounds as the list writes them (ind_alerts.channel_name), lower to upper: "Bollinger(14,2) Lower to Upper"
// (two lines of one copy: its name once), "30 to 70", "7000 to Bollinger(14,2) Upper".
function indChanName(p) {
  const run = (d) => ('line' in d ? JSON.stringify({ ...d, line: null }) : null);
  const label = (d) => IND_DEFS[d.ind]?.lines.find(([k]) => k === d.line)?.[1] || d.line;
  return `${indLineName(p.c)} to ${run(p.b) && run(p.b) === run(p.c) ? label(p.b) : indLineName(p.b)}`;
}
// The indicator an alert's series are of, as {ind, line, settings}: its watched line's, or, a channel on the price, its
// bounds'.
const indRun = (p) => indLineNew(p.a.ind !== 'price' ? p.a : [p.b, p.c].find((x) => x?.ind && x.ind !== 'price') || p.a);
// A series as saved before there were more indicators ({ind: ema|rsi_avg|macd_diff..., len...}) as {ind, line, settings}.
function indLineNew(d) {
  if (!d || 'line' in d || 'value' in d || d.ind === 'price') return d;
  if (d.ind === 'ema' || d.ind === 'sma') return { ind: d.ind, line: 'v', len: d.len };
  if (d.ind.startsWith('rsi')) return { ind: 'rsi', line: d.ind === 'rsi' ? 'rsi' : 'avg', len: d.len, smooth: d.smooth ?? 3 };
  return { ind: 'macd', line: { macd: 'macd', macd_avg: 'avg', macd_diff: 'diff' }[d.ind], fast: d.fast ?? 12, slow: d.slow ?? 26, smooth: d.smooth ?? 9 };
}
// Order flow alerts (flowalerts.js): whether they loaded, and a call to them whose trouble is only theirs.
const flowOn = () => typeof FLOW !== 'undefined' && FLOW.ready === true;
const flowSafe = (fn, or) => { try { return fn(); } catch (e) { console.error('flowalerts.js', e); return or; } };
function describe(a) {
  const p = a.params, f = (v) => fmtSym(a.symbol, v), tol = p.tolerance_ticks ? ` ±${p.tolerance_ticks}t` : '';
  let what;
  if (a.kind === 'ind') what = `${indLineName(p.a)} ${OPS[p.direction] || p.direction} ${p.c ? indChanName(p) : indLineName(p.b)} on ${p.spec}${p.rth ? ' RTH' : ''}${p.on === 'close' ? ' bar close' : ''}`;
  else if (a.kind === 'price') what = CHANNEL.has(p.direction) ? `${OPS[p.direction]} ${f(p.price)} – ${f(p.price2)}` : `${OPS[p.direction] || p.direction} ${f(p.price)}`;
  else if (a.kind === 'study') what = `touches ${studyName(p)}${tol}`;
  else if (a.kind === 'ifthen') what = `If/Then plan: ${ifRowsText(a.symbol, p.rows)}${tol}`;
  else if (a.kind === 'lvidx') what = `touches ${p.future} levels on ${IX_PAIRS[p.future]?.index || a.symbol}${p.prov === false ? ' from 08:31 CT' : ''}${tol}`;
  else if (a.kind === 'flow') what = flowSafe(() => flowText(a), 'order flow alert');
  else if (a.kind === 'line') {
    const kind = { hline: 'line', hray: 'ray', trend: 'trend line' }[p.type] || 'line';
    const now = drawingLinePrice(p, Date.now(), S.holidays, S.instruments[a.symbol]?.calendar || 'equity');   // the server's level
    what = `${OPS[p.direction] || p.direction} drawn ${kind}${now != null ? ` (now ${f(now)})` : ''}`;
  } else what = `touches ${p.levels === 'all' ? 'Daily levels' : p.levels.join(', ')}${tol}`;
  const rearm = a.repeat && (REARMS.has(a.kind) || (a.kind === 'flow' && p.type === 'zone' && p.extend !== 'touch')) ? `re-arms ${ticksText(p.rearm_ticks ?? 8)} away` : '';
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
  if (a.kind === 'ind' || (a.kind === 'flow' && !['big', 'zone'].includes(a.params.type))) return n ? `Once a bar, at most ${everyText(n).toLowerCase()}` : 'Once a bar';
  return n ? everyText(n) : 'Every time';
}
function alertState(a) {
  if (a.enabled) return ['Active', 'on'];
  if (a.params.expires && a.params.expires <= Date.now()) return ['Expired', ''];
  if (a.last_fired && !a.repeat) return ['Triggered', 'fired'];
  return ['Paused', ''];
}

function renderAlerts() {
  $('#alert-count').textContent = S.alerts.filter((a) => a.enabled).length || '';
  const list = [...S.alerts].sort((a, b) => b.enabled - a.enabled || b.id - a.id);   // active first, newest first
  $('#alert-list').replaceChildren(...list.map((a) => {
    const li = document.createElement('li');
    li.classList.toggle('off', !a.enabled);
    const [cond, details] = describe(a), [state, cls] = alertState(a);
    const what = document.createElement('span'), b = document.createElement('b'), sm = document.createElement('small');
    what.className = 'what';
    b.textContent = cond;
    sm.textContent = details;
    what.append(b, sm);
    if (a.kind === 'flow') what.append(...flowSafe(() => flowNow(a), []));   // what it is doing now
    const st = document.createElement('span');
    st.className = `state ${cls}`;
    st.textContent = state;
    const tog = document.createElement('button');
    tog.textContent = a.enabled ? 'Pause' : 'Restart';
    tog.onclick = (e) => { e.stopPropagation(); api('PATCH', `/api/alerts/${a.id}`, { enabled: !a.enabled }).catch(fail); };
    li.dataset.id = a.id;
    li.title = `${a.kind === 'line' ? 'Set on a drawn line: select the line to change it' : 'Edit'}. Right-click (a long press on a phone) for more, including Delete`;
    li.onclick = () => {
      if (a.kind !== 'line') { openAlertDialog({ alert: a }); return; }
      setSymbol(a.symbol);
      toast('This alert belongs to a drawn line: click the line to change it');
    };
    li.append(what, st, tog);
    return li;
  }));
  $('#al-clear').hidden = !S.alerts.some((a) => !a.enabled && a.kind !== 'line');
  alertPrim.update();
}
onMenuPress($('#alert-list'), 'li', (li, x, y) => {
  const a = S.alerts.find((q) => String(q.id) === li.dataset.id);
  if (!a) return;
  showMenu(x, y, [
    ...(a.kind === 'line' ? [] : [{ label: 'Edit…', fn: () => openAlertDialog({ alert: a }) }]),
    { label: a.enabled ? 'Pause' : 'Restart', fn: () => api('PATCH', `/api/alerts/${a.id}`, { enabled: !a.enabled }).catch(fail) },
    'sep',
    { label: 'Delete', fn: () => api('DELETE', `/api/alerts/${a.id}`).catch(fail) },
  ]);
}, 'button');
$('#al-new').onclick = () => openAlertDialog({ price: S.lastBar?.c });
$('#al-clear').onclick = async () => {
  const off = S.alerts.filter((a) => !a.enabled && a.kind !== 'line');   // a drawn line's alert goes with the line
  if (!off.length || (await ask({ title: `Delete ${off.length} stopped alert${off.length > 1 ? 's' : ''}?`, input: false, ok: 'Delete', danger: true })) === null) return;
  for (const a of off) await api('DELETE', `/api/alerts/${a.id}`).catch(fail);
};

// ---- the Create / Edit alert dialog ---------------------------------------------------------------------------
// dlg.repeat: Only once (false) or not; dlg.every: Once every N minutes (0: Every time; NaN: a custom one not typed yet)
const dlg = { edit: null, sym: null, repeat: false, every: 0 };
const EVERY_PRESETS = [1, 5, 15, 30, 60];   // the Trigger list's; any other N (1 to 1440) is its "Once every … min"
const perText = (n) => (n === 1 ? 'once a minute' : n === 60 ? 'once an hour' : n === 1440 ? 'once a day' : `once every ${n} minutes`);
function setTrig(repeat, every = dlg.every, custom = false) {   // custom: "Once every … min" picked (its box shown)
  const src = $('#al-src').value, price = src === 'price';
  const rearms = !price && !src.startsWith('i:') && (!src.startsWith('f:') || (src === 'f:zone' && $('#al-fextend')?.value !== 'touch'));
  dlg.repeat = repeat;
  dlg.every = !repeat ? 0 : Number.isNaN(every) ? NaN : every || 0;
  if (price && dlg.every === 1 && !custom) dlg.every = 0;   // a price alert's Every time: the same thing (trigList)
  trigList(price);
  const n = dlg.every, mine = custom || Number.isNaN(n) || (n > 0 && !EVERY_PRESETS.includes(n));
  $('#al-trig').value = !repeat ? 'once' : mine ? 'custom' : n ? String(n) : 'repeat';
  $('#al-every-box').hidden = !mine;
  if (mine && n && Number($('#al-every').value) !== n) $('#al-every').value = n;
  $('#al-rearm-row').hidden = !repeat || !rearms;
  const r = dlgTicks('#al-rearm', 1, 2000, 8), away = `${ticksText(r)} away`, wait = n > 0 ? perText(n) : '';   // as Save sends it
  $('#al-trig-hint').textContent = !repeat ? 'Fires once, then stops.'
    : Number.isNaN(n) ? 'Type the minutes it waits between alerts: a whole number from 1 to 1440.'
      : rearms && Number.isNaN(r) ? 'Type how far price must move away before it can fire again: a whole number of ticks from 1 to 2000.'
        : price ? `Fires each time the condition is met, at most ${wait || 'once a minute'}.`
          : src.startsWith('f:') ? flowSafe(() => flowTrigHint(src.slice(2), repeat, wait, away), '')
          : src.startsWith('i:') ? `Fires each bar the condition is met: on its close, or on the first trade that meets it (Intrabar)${wait ? `; at most ${wait}` : ''}.`
            : src === 'ifthen' ? (wait ? `Each row fires when price touches its line or comes into its zone, then waits: at most ${wait}, and not before price has been ${away}. The other rows fire meanwhile.`
              : `Fires each time price touches a line or comes into a zone, again once it has been ${away}.`)
              : (src === 'level' || src === 'lvidx') && wait ? `Each level fires on a touch, then waits: at most ${wait}, and not before price has moved ${away}. The other levels fire meanwhile.`
                : wait ? `Fires on a touch, then at most ${wait}, and not before price has moved ${away}.`
                  : `Fires on each touch, again after price has moved ${away}.`;
}
// The Trigger list: a price alert's has no "Once a minute", as its Every time is at most once a minute already (the same
// choice twice). Taken out, not hidden: iOS lists a hidden option.
let trigOne = null;
function trigList(price) {
  const sel = $('#al-trig'), one = (trigOne ||= sel.querySelector('option[value="1"]'));
  if (!one) return;
  if (price) one.remove();
  else if (one.parentNode !== sel) sel.insertBefore(one, sel.querySelector('option[value="5"]'));
}
// A ticks field (Touch within, Re-arm after) as Save sends it: a whole number lo to hi (empty: the default), else NaN.
// The form checks nothing itself (novalidate): a field it has hidden with a wrong number in it would block Save with
// nowhere to say why, so dlgBody checks those it shows.
function dlgTicks(id, lo, hi, empty) {
  const el = $(id), v = String(el.value ?? '').trim(), n = Number(v);
  if (el.validity?.badInput) return NaN;   // typed, but not a number (the input then reads '')
  return v === '' ? empty : Number.isInteger(n) && n >= lo && n <= hi ? n : NaN;
}
function syncDlg() {
  const src = $('#al-src').value, ind = src.startsWith('i:'), price = src === 'price';
  // Inside and Outside channel are an indicator alert's only: hidden and disabled for a price alert (iOS lists a hidden
  // option)
  const indOnly = (v) => IND_CHANNEL.has(v) && !CHANNEL.has(v);
  [...$('#al-op').options].forEach((o) => { o.hidden = o.disabled = price && indOnly(o.value); });
  if (price && indOnly($('#al-op').value)) $('#al-op').value = 'cross';
  const chan = price && CHANNEL.has($('#al-op').value), ichan = ind && IND_CHANNEL.has($('#al-op').value);
  $('#al-op-row').hidden = !price && !ind;
  $('#al-v1-row').hidden = !price;
  $('#al-i-row').hidden = $('#al-on-row').hidden = !ind;
  $('#al-vs-row').hidden = !ind || ichan;   // a channel has its two bounds instead
  $('#al-cu-row').hidden = $('#al-cl-row').hidden = $('#al-chan-hint').hidden = !ichan;
  if (ind) indDlgSync(); else $('#al-inote').hidden = true;
  if (typeof flowOn === 'function' && flowOn()) flowSafe(() => flowDlgSync(src));
  $('#al-v2-row').hidden = !chan;
  $('#al-v1-label').textContent = chan ? 'Upper bound' : 'Value';
  $('#al-band-row').hidden = !src.includes('vwap');
  $('#al-or-row').hidden = src !== 'orng';
  $('#al-prof-row').hidden = !['poc', 'vah', 'val'].includes(src);
  $('#al-tol-row').hidden = price || ind || src.startsWith('f:');
  $('#al-if-row').hidden = src !== 'ifthen';
  $('#al-ix-row').hidden = src !== 'lvidx';
  // a zone fires on coming into it; an index's converted lines count the future's ticks (a quarter point)
  $('#al-tol-unit').textContent = src === 'ifthen' ? 'ticks of a line' : src === 'lvidx' ? `${dlg.ixFut} ticks (0.25 points each)` : 'ticks';
  if (chan && !$('#al-v2').value) {   // a channel starts 20 ticks tall, under the value
    const v = num($('#al-v1').value);
    // no tick (a stock, series or formula not on this chart): 20 steps of the value's 4th significant digit
    const t = symTick(dlg.sym) || 10 ** (Math.floor(Math.log10(Math.abs(v) || 1)) - 3);
    if (Number.isFinite(v)) $('#al-v2').value = fmtSym(dlg.sym, v - 20 * t);
  }
  setTrig(dlg.repeat);
}
function openAlertDialog({ price, alert, sym, src, ind, vw, or } = {}) {   // sym: another symbol's (the watchlist's), the chart kept
  closeCtx();
  if (alert?.kind === 'flow' && !flowOn()) { toast('Order flow alerts did not load: reload the page'); return; }
  // src: the condition a new one starts on (the Plan tab's If/Then: 'ifthen'; an indicator's: 'i:rsi', ind its copy;
  // a VWAP's: 'vwap_week', vw its key on the chart; an opening range's: 'orng', or its key)
  const a = alert || null, p = a?.params || {}, chan = a?.kind === 'price' && CHANNEL.has(p.direction);
  dlg.edit = a;
  dlg.sym = a?.symbol || sym || S.symbol;
  // a stock, a series or a formula: price alerts only, on its quotes (the others need a live future's trades); an
  // index with a future's levels (SPX, NDX): its ES levels on SPX lines too (ixDlgSync), on a future none of those
  const free = !S.instruments[dlg.sym], ix = free && ixDlgSync(a);
  for (const o of $('#al-src').querySelectorAll('option, optgroup')) {
    if (o.value !== 'price') o.hidden = o.disabled = o.value === 'lvidx' ? !ix : free;
  }
  // a new one starts at the last price: the chart's, or the quote's where there are no bars (the page around a layout's charts)
  const at = a?.kind === 'price' ? (chan ? p.price2 : p.price) : price ?? (dlg.sym === S.symbol && S.lastBar ? S.lastBar.c : symQuote(dlg.sym)?.last);
  $('#al-title').textContent = `${a ? 'Edit' : 'Create'} alert on ${dlg.sym}`;
  $('#al-src').value = !a ? (src && (!free || (src === 'lvidx' && ix)) ? src : 'price') : a.kind === 'price' ? 'price'
    : a.kind === 'level' || a.kind === 'ifthen' || a.kind === 'lvidx' ? a.kind
    : a.kind === 'ind' ? `i:${indBase(indRun(p).ind)}` : a.kind === 'flow' ? `f:${p.type}` : p.study;
  indDlgFill(a?.kind === 'ind' ? p : null);
  if (!a && $('#al-src').value.startsWith('i:')) indDlgDefaults($('#al-src').value.slice(2), ind);
  $('#al-op').value = a?.kind === 'price' || a?.kind === 'ind' ? p.direction : 'cross';
  $('#al-v1').value = at != null ? fmtSym(dlg.sym, snap(at, dlg.sym)) : '';
  $('#al-v2').value = chan ? fmtSym(dlg.sym, p.price) : '';
  if ($('#al-src').value in VW_STUDY_NAMES) vwDlgBands($('#al-src').value, vw, a?.kind === 'study' ? p : null);
  if ($('#al-src').value === 'orng') orDlgLines(or, a?.kind === 'study' ? p : null);
  $('#al-prof').value = p.profile || 'eth';
  $('#al-which').value = p.which || 'current';
  $('#al-tol').value = p.tolerance_ticks ?? 0;
  const exp = p.expires > Date.now() ? p.expires : 0;
  $('#al-exp').value = ax.input.toInput(exp || Date.now() + 30 * 86400e3);   // offered when "Until…" is picked: a month out
  $('#al-exp-tz').textContent = ax.short;   // on the chart's time zone's clock
  setExp(!!exp);   // open-ended unless it has a date
  $('#al-msg').value = a?.note || '';
  dlg.repeat = a ? a.repeat : $('#al-src').value !== 'price';   // touches re-arm
  dlg.every = a?.repeat && p.every_min > 0 ? p.every_min : 0;
  $('#al-every').value = dlg.every || '';
  $('#al-rearm').value = p.rearm_ticks ?? 8;
  dlg.ifRows = a?.kind === 'ifthen' ? p.rows : 'all';
  if ($('#al-src').value === 'ifthen') ifDlgLoad();
  if ($('#al-src').value.startsWith('f:')) flowSafe(() => flowDlgOpen(a, { ind }));   // (a new big trade: once every 5 min)
  $('#al-del').hidden = !a;
  $('#al-ok').textContent = a ? 'Save' : 'Create';
  syncDlg();
  $('#al-dlg').hidden = false;
  if (a || $('#al-src').value !== 'price') $('#al-ok').focus(); else { $('#al-v1').focus(); $('#al-v1').select(); }
}
function closeAlertDialog() { $('#al-dlg').hidden = true; dlg.edit = null; }

// The dialog as an API body, or null (and a toast) when something is missing.
function dlgBody() {
  const src = $('#al-src').value;
  const b = { symbol: dlg.sym, repeat: dlg.repeat, note: $('#al-msg').value.trim() };
  const every = dlg.repeat ? dlg.every ?? 0 : 0;   // Once every N minutes (NaN: typed wrong, or not yet)
  if (every !== 0) {
    if (!(Number.isInteger(every) && every >= 1 && every <= 1440)) { toast('Type the minutes between alerts: a whole number from 1 to 1440'); $('#al-every').focus(); return null; }
    b.every_min = every;
  }
  if ($('#al-exp-on').checked) {
    const ms = ax.input.toMs($('#al-exp').value);
    if (ms == null || ms <= Date.now()) { toast(`Pick an expiration in the future (${ax.short})`); return null; }
    b.expires = ms;
  }
  if (src.startsWith('i:')) return indDlgBody(b, src.slice(2));
  if (src.startsWith('f:')) return flowSafe(() => flowDlgBody(b, src.slice(2)), null);
  if (src === 'price') {
    const v1 = num($('#al-v1').value);
    if (!Number.isFinite(v1)) { toast('Enter a price'); $('#al-v1').focus(); return null; }
    Object.assign(b, { kind: 'price', price: v1, direction: $('#al-op').value });
    if (dlg.sym === S.symbol && chartOwnIbkr()) b.ibkr = true;   // its price read off Interactive Brokers data: app notifications and private Discord only
    if (CHANNEL.has(b.direction)) {
      const v2 = num($('#al-v2').value);
      if (!Number.isFinite(v2) || snap(v2, dlg.sym) === snap(v1, dlg.sym)) { toast('A channel needs two different prices'); $('#al-v2').focus(); return null; }
      b.price2 = v2;
    }
    return b;
  }
  const tol = dlgTicks('#al-tol', 0, 200, 0), rearm = dlgTicks('#al-rearm', 1, 2000, 8);
  if (Number.isNaN(tol)) { toast('Touch within: a whole number of ticks from 0 to 200'); $('#al-tol').focus(); return null; }
  // how far price goes to re-arm it: checked when it shows (it repeats); hidden (Only once), a wrong one is not sent
  if (Number.isNaN(rearm) && dlg.repeat) { toast('Re-arm after: a whole number of ticks from 1 to 2000'); $('#al-rearm').focus(); return null; }
  b.tolerance_ticks = tol;
  b.rearm_ticks = Number.isNaN(rearm) ? dlg.edit?.params.rearm_ticks ?? 8 : rearm;
  if (src === 'level') return { ...b, kind: 'level' };
  if (src === 'lvidx') return { ...b, kind: 'lvidx', future: dlg.ixFut, prov: $('#al-ix-prov').checked };
  if (src === 'ifthen') {
    const rows = ifDlgRows();
    if (!rows) { toast('Pick a row, or All rows'); return null; }
    return { ...b, kind: 'ifthen', rows };
  }
  Object.assign(b, { kind: 'study', study: src });
  if (src === 'orng') {   // the line picked, on the hours it was listed for
    const o = dlg.orLines?.[Number($('#al-orline').value)];
    if (!o) { toast('Pick a line'); return null; }
    return { ...b, line: o.line, rth: !!o.rth };
  }
  if (src in VW_STUDY_NAMES) {   // its band, in the kind of bands its VWAP has
    b.band = Number($('#al-band').value);
    if (b.band && dlg.vwMode === 'pct') b.mode = 'pct';
  }
  else Object.assign(b, { profile: $('#al-prof').value, which: $('#al-which').value });
  return b;
}
// Can the edit be a PATCH, or is it a different alert (another study, band or profile, another indicator condition)?
function sameAlert(a, b) {
  if (a.kind !== b.kind) return false;
  const p = a.params;
  if (b.kind === 'ind') {   // only its trigger, message or expiry changed: kept, with the bar it last fired in (not sent again)
    const was = { ...p, a: indLineNew(p.a), b: indLineNew(p.b) };   // a series as saved before there were more, as the dialog shows it
    delete was.expires;
    delete was.every_min;   // how often: its trigger
    return same(was, { a: b.a, b: b.b, ...(b.c ? { c: b.c } : {}), spec: b.spec, on: b.on, direction: b.direction, ...(b.rth ? { rth: true } : {}) });
  }
  if (b.kind === 'flow') return flowSame(p, b.flow);
  if (b.kind === 'lvidx') return p.future === b.future && (p.prov !== false) === b.prov;   // another future, or provisional lines: anew
  if (b.kind !== 'study') return true;   // (an If/Then alert's rows are PATCHed: it keeps its place and history)
  if (b.study === 'orng') return p.study === 'orng' && same(orAlertLine(p), b.line) && !!p.rth === !!b.rth;
  return p.study === b.study && (b.study in VW_STUDY_NAMES ? (p.band ?? 0) === b.band && (p.band ? p.mode || 'sd' : '') === (b.band ? b.mode || 'sd' : '')
    : p.profile === b.profile && p.which === b.which);
}
$('#al-form').onsubmit = async (e) => {
  e.preventDefault();
  if ($('#al-ok').disabled) return;   // still saving: a second tap or Enter would make a second alert
  const b = dlgBody(), a = dlg.edit;
  if (!b) return;
  $('#al-ok').disabled = true;
  try {
    if (!a) {
      const r = await api('POST', '/api/alerts', b);
      toast(`Alert created: ${describe(r)[0]}`);
    } else if (sameAlert(a, b)) {   // saving restarts a stopped alert, as on TradingView
      const patch = { enabled: true, repeat: b.repeat, note: b.note, expires: b.expires || 0 };
      if (b.every_min || a.params.every_min) patch.every_min = b.every_min || 0;   // 0: no longer (Every time or Only once)
      if (b.kind === 'price') Object.assign(patch, { price: b.price, direction: b.direction, price2: b.price2, ...(b.ibkr ? { ibkr: true } : {}) });
      else Object.assign(patch, { tolerance_ticks: b.tolerance_ticks, rearm_ticks: b.rearm_ticks });
      if (b.kind === 'ifthen') patch.rows = b.rows;
      await api('PATCH', `/api/alerts/${a.id}`, patch);
      toast('Alert saved');
    } else {   // another kind of alert: the new one in its place, in one step
      await api('POST', '/api/alerts', { ...b, replaces: a.id });
      toast('Alert saved');
    }
    closeAlertDialog();
  } catch (err) { fail(err); } finally { $('#al-ok').disabled = false; }
};
$('#al-src').onchange = () => {
  const src = $('#al-src').value;
  if (!dlg.edit && !(dlg.every || Number.isNaN(dlg.every))) dlg.repeat = src !== 'price';   // touches re-arm; indicator alerts once a bar (a wait picked stays)
  if (src.startsWith('i:')) indDlgDefaults(src.slice(2));
  if (src in VW_STUDY_NAMES) vwDlgBands(src);
  if (src === 'orng') orDlgLines();
  if (src === 'ifthen') ifDlgLoad();
  if (src.startsWith('f:')) flowSafe(() => flowDlgDefaults(src.slice(2)));
  syncDlg();
};
// The weekly to yearly VWAPs in the Condition list, after the RTH VWAP (made here: web/index.html stays as main has it).
$('#al-src option[value="rth_vwap"]').after(...Object.entries(VW_STUDY_NAMES).slice(2).map(([v, t]) => new Option(t[0].toUpperCase() + t.slice(1), v)));
// Opening range and session level alerts (the server's orng.py, study_alerts): the Condition, after Daily levels, and its
// Line list (made here: web/index.html stays as main has it). The lines are those of the chart's copy given (its legend
// row's Add alert), else of the first one shown, else a new one's: each window's high, low, mid and extensions, then
// every session level, on the chart's hours (an RTH chart's: the regular hours only, as it draws them).
$('#al-src option[value="level"]').after(new Option('Opening range and session levels', 'orng'));
// ES levels on SPX (NQ levels on NDX): on an index chart, its converted lines (index_levels.py AlertLines; the server
// checks them on the index's quotes); and whether the provisional lines before 08:31 CT count, as the chart's copy
// draws them or not. Made here: web/index.html stays as main has it.
$('#al-src option[value="ifthen"]').after(new Option('ES levels on SPX', 'lvidx'));
{
  const row = document.createElement('label');
  row.className = 'fld';
  row.id = 'al-ix-row';
  row.hidden = true;
  row.innerHTML = '<span>Before 08:31 CT</span><span class="chk"><input type="checkbox" id="al-ix-prov" checked> the provisional lines (dashed), from the session before\'s close</span>';
  $('#al-tol-row').before(row);
}
// The future whose converted lines an alert on dlg.sym watches (an edit: its own; on this chart: the copy's pair, as
// drawn), named in the condition list, and its provisional lines' box; false when dlg.sym is no index with one.
function ixDlgSync(a) {
  const here = dlg.sym === S.symbol && ixHere() ? ixFut() : null;
  const fut = a?.kind === 'lvidx' ? a.params.future : here || ixPairOf(dlg.sym);
  if (!fut || !IX_PAIRS[fut]) return false;
  dlg.ixFut = fut;
  $('#al-src option[value="lvidx"]').textContent = `${fut} levels on ${IX_PAIRS[fut].index}`;
  $('#al-ix-prov').checked = a?.kind === 'lvidx' ? a.params.prov !== false : here ? ixSet().prov : true;
  return true;
}
{
  const row = document.createElement('label');
  row.className = 'fld';
  row.id = 'al-or-row';
  row.hidden = true;
  row.innerHTML = '<span>Line</span><select id="al-orline"></select>';
  $('#al-band-row').after(row);
}
// An alert's line as the dialog lists it: { or?: {start, min, to?}, line, m? }.
const orAlertLine = (p) => ({ ...(p.or ? { or: { start: p.or.start, min: p.or.min, ...(p.or.to ? { to: p.or.to } : {}) } } : {}), line: p.line, ...(p.line === 'ext' ? { m: p.m } : {}) });
function orAlertName(p) {   // as the server names it (orng.describe): "OR 15 high", "OR 30 Globex +1x", "prior close"
  const names = { hi: 'session high', lo: 'session low', open: 'session open', mid: 'session mid', rth_open: 'RTH open', prior_hi: 'prior high',
    prior_lo: 'prior low', prior_close: 'prior close', week_hi: 'prior week high', week_lo: 'prior week low', month_hi: 'prior month high', month_lo: 'prior month low' };
  const what = p.or ? `${orWinName(p.or)} ${p.line === 'ext' ? `${p.m > 0 ? '+' : '-'}${Math.abs(p.m)}x` : p.line}` : names[p.line] || p.line;
  return `${what}${p.rth ? ' (RTH)' : ''}`;
}
function orDlgLines(key = null, p = null) {
  const keys = orShown();
  key = key && keys.includes(key) ? key : keys[0] || null;
  const a = key ? orOf(key) : orClean(orStart('orng'), 'orng'), rth = p ? !!p.rth : !!(S.rth && inst().rth && dlg.sym === S.symbol);
  const lines = [];
  for (const w of a.wins.filter((x) => x.on && !(rth && x.to))) {   // (regular hours only: a window up to their open or their close has no line in them)
    const or = { start: w.start, min: w.min, ...(w.to ? { to: w.to } : {}), ...(w.name ? { name: w.name } : {}) };
    lines.push({ or, line: 'high' }, { or, line: 'low' }, { or, line: 'mid' });
    if (a.extOn) for (const m of a.ext) lines.push({ or, line: 'ext', m }, { or, line: 'ext', m: -m });
  }
  lines.push(...OR_LEVELS.map(([, , , , , , line]) => ({ line })));
  const had = p ? orAlertLine(p) : null;
  if (had && !lines.some((l) => same(orAlertLine(l), had))) lines.unshift({ ...had, ...(p.or ? { or: p.or } : {}) });
  dlg.orLines = lines.map((line) => ({ line, rth }));
  $('#al-orline').replaceChildren(...dlg.orLines.map((o, i) => new Option(orAlertName({ ...o.line, rth: o.rth }), String(i))));
  $('#al-orline').value = String(had ? lines.findIndex((l) => same(orAlertLine(l), had)) : 0);
}
// A VWAP alert's Line list, from the chart's VWAP of that period (the one given: its legend row's Add alert): the VWAP,
// then each band above and below at its multiplier, standard deviations or percent as that VWAP has them (dlg.vwMode); no
// such VWAP on the chart: TradingView's 1, 2 and 3 standard deviations. An alert being edited: its own band and kind.
function vwDlgBands(study, key = null, p = null) {
  const anchor = Object.keys(VW_STUDY).find((k) => VW_STUDY[k] === study);
  key = key && vwStudy(key) === study ? key : vwShown().find((k) => vwOf(k).anchor === anchor) || null;
  const a = key ? vwOf(key) : vwClean({ anchor }, 'vw_2'), mode = p ? (p.mode === 'pct' ? 'pct' : 'sd') : a.mode;
  const ms = key ? [...new Set(a.bands.map((b) => b.m).filter((m) => m > 0))] : [1, 2, 3];
  if (p?.band && !ms.includes(Math.abs(p.band))) ms.push(Math.abs(p.band));
  dlg.vwMode = mode;
  $('#al-band').replaceChildren(new Option('VWAP', '0'), ...ms.flatMap((m) => [new Option(`${vwBandText(m, mode)} band`, String(m)), new Option(`${vwBandText(-m, mode)} band`, String(-m))]));
  $('#al-band').value = String(p?.band ?? 0);
}
// ---- If/Then bands in the dialog: All rows (whatever the plan holds as it changes), or rows picked from the plan as
// it is now, each named by its LO and HI so the choice holds through a new paste. A row picked before and not in the
// plan now stays listed (and kept) until unticked. ----
dlg.ifRows = 'all';
dlg.ifBlock = null;   // the plan shown: the symbol's block, as /api/ifthen keeps it
async function ifDlgLoad() {
  const sym = dlg.sym;
  if (sym === S.symbol && S.ifData && typeof S.ifData.rows === 'string') { dlg.ifBlock = S.ifData.rows; ifDlgRender(); return; }
  dlg.ifBlock = null;
  ifDlgRender();
  try {
    const d = await api('GET', `/api/ifthen/${encodeURIComponent(sym)}`);
    if (dlg.sym === sym && !$('#al-dlg').hidden) { dlg.ifBlock = d.rows || ''; ifDlgRender(); }
  } catch (e) { if (dlg.sym === sym) $('#al-if-msg').textContent = e.message; }
}
function ifDlgRender() {
  const sym = dlg.sym, all = dlg.ifRows === 'all', picked = all ? [] : dlg.ifRows, eps = (symTick(sym) || 1e-6) * 0.01;
  const same = (w, low, high) => Math.abs(w[0] - low) <= eps && Math.abs(w[1] - high) <= eps;
  const rows = dlg.ifBlock == null ? [] : biasParse(dlg.ifBlock), el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const item = (low, high, text, on) => {
    const b = ifAlertBand(low, high), box = el('input', { type: 'checkbox', checked: !!b && on, disabled: !b || all });
    box.dataset.lo = String(low);
    box.dataset.hi = String(high);
    const short = text.replace(/\s+/g, ' ').trim();
    const label = el('label', { className: b ? '' : 'off', title: b ? `${ifBandText(sym, low, high)}: ${short}` : 'No bottom and no top: never alerts' });
    label.append(box, el('span', { className: 'px', textContent: ifBandText(sym, low, high) }),
      el('span', { className: `kind ${b ? b.kind : ''}`, textContent: b ? b.kind : 'none' }),
      el('span', { className: 'txt', textContent: short.length > 60 ? `${short.slice(0, 59).trimEnd()}…` : short }));
    return label;
  };
  const items = rows.map((r) => item(r.Low, r.High, r.Text, all || picked.some((w) => same(w, r.Low, r.High))));
  for (const w of picked) if (!rows.some((r) => same(w, r.Low, r.High))) items.push(item(w[0], w[1], '(not in the plan now)', true));
  $('#al-if-all').checked = all;
  $('#al-if-list').replaceChildren(...items);
  $('#al-if-msg').textContent = dlg.ifBlock == null ? 'Loading the plan…'
    : !rows.length ? `No If/Then plan for ${sym} yet: paste one on the Plan tab` : 'Lines alert on a touch, zones when price comes into them.';
}
function ifDlgRows() {   // 'all', the rows ticked as [[LO, HI], ...], or null (none)
  if ($('#al-if-all').checked) return 'all';
  const rows = [...$('#al-if-list').querySelectorAll('input:checked')].map((b) => [Number(b.dataset.lo), Number(b.dataset.hi)]);
  return rows.length ? rows : null;
}
$('#al-if-all').onchange = (e) => {   // unticked: every row the plan has now, ticked, to untick the ones not wanted
  dlg.ifRows = e.target.checked ? 'all' : biasParse(dlg.ifBlock || '').filter((r) => ifAlertBand(r.Low, r.High)).map((r) => [r.Low, r.High]);
  ifDlgRender();
};
$('#al-if-list').onchange = () => { dlg.ifRows = ifDlgRows() || []; };
// ---- indicator alerts in the dialog: an EMA, SMA, RSI or MACD line on a timeframe, against the price, a value or
// another line; checked on bar close or intrabar (ind_alerts.py) ----
const IND_SPECS = ['1m', '2m', '3m', '5m', '10m', '15m', '30m', '1h', '2h', '4h', '1D', '1W', '1M'];
// The timeframes they run on (ind_alerts.clean_params): whole minutes and hours up to a day, N days, 1W and 1M, so a
// chart's or a copy's own (7m, 45m, 3h, 2D) too; the dialog lists IND_SPECS and adds those (alSpecs). Not seconds,
// ticks, volume, range or Renko, nor 2W or 3M.
const IND_SPEC_WORDS = 'Indicator alerts run on time bars of whole minutes or hours up to a day, days, 1 week and 1 month';
function indSpecOk(spec) {
  const m = /^([1-9]\d*)([mhDWM])$/.exec(spec || ''), n = m ? Number(m[1]) : 0;
  return !!m && ({ m: n <= 1440, h: n <= 24, D: n <= 365, W: n === 1, M: n === 1 })[m[2]];
}
function alSpecs(...extra) {
  const want = [...new Set([...IND_SPECS, ...extra.filter(indSpecOk)])].sort((a, b) => taTfSec(a) - taTfSec(b)), sel = $('#al-ispec');
  if ([...sel.options].map((o) => o.value).join() !== want.join()) sel.replaceChildren(...want.map((x) => new Option(x, x)));
}
{   // what an indicator alert watches when it isn't the chart's bars (indSpecNote): under the indicator's row
  const note = Object.assign(document.createElement('p'), { className: 'hint', id: 'al-inote', hidden: true });
  note.setAttribute('role', 'note');
  $('#al-i-row').after(note);
}
{   // a channel (IND_CHANNEL): what it watches before the operator ("Price  Entering channel"), the price or a line; its
  // upper and lower bounds under it, each a line of the indicator or a value; what it fires on under them. Made here:
  // web/index.html stays as main has it
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const pair = el('span', { className: 'pair' }), cw = el('select', { id: 'al-cw', hidden: true });
  cw.setAttribute('aria-label', 'What it watches: the price or a line');
  $('#al-op').before(pair);
  pair.append(cw, $('#al-op'));
  $('#al-op option[value="exit"]').after(new Option(OPS.inside, 'inside'), new Option(OPS.outside, 'outside'));
  const bound = (k, label) => {
    const row = el('div', { className: 'fld', id: `al-c${k}-row`, hidden: true }), duo = el('span', { className: 'pair' });
    const sel = el('select', { id: `al-c${k}` }), v = el('input', { id: `al-c${k}v`, inputMode: 'decimal', placeholder: 'value' });
    sel.setAttribute('aria-label', `${label}: a line or a value`);
    v.setAttribute('aria-label', `${label} value`);
    v.style.width = '88px';
    duo.append(sel, v);
    row.append(el('span', { textContent: label }), duo);
    return row;
  };
  $('#al-op-row').after(bound('u', 'Upper bound'), bound('l', 'Lower bound'), el('small', { className: 'hint', id: 'al-chan-hint', hidden: true }));
}
const indBase = (k) => (k.startsWith('macd') ? 'macd' : k.startsWith('rsi') ? 'rsi' : k);
$('#al-ispec').replaceChildren(...IND_SPECS.map((s) => new Option(s, s)));
// Whether an indicator has alerts: one with lines, but Accumulation/Distribution, whose total starts at the first bar loaded,
// the chart's at one and the server's at another.
const indAlerts = (kind) => IND_DEFS[kind].lines.length > 0 && IND_DEFS[kind].alert !== false;
{   // every indicator with alerts, by group, after the price and the studies
  const groups = new Map();
  for (const [t, d] of Object.entries(IND_DEFS)) if (indAlerts(t)) (groups.get(d.group) || groups.set(d.group, []).get(d.group)).push(new Option(d.long || d.name, `i:${t}`));
  for (const [g, opts] of groups) { const og = document.createElement('optgroup'); og.label = `Indicators: ${g}`; og.append(...opts); $('#al-src').append(og); }
}
dlg.on = 'close';
function setOn(v) { dlg.on = v; $('#al-on').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === v)); }
$('#al-on').onclick = (e) => { const b = e.target.closest('button'); if (b) setOn(b.dataset.v); };
// What a line starts against, as TradingView's: an oscillator its overbought level, MACD and Stochastics their signal
// line, the rest the price. An object: by line, where they differ (ADR's levels are prices, its range and how much of it is
// used are not); one line's own { v, op }: with the condition that goes with it (0.5 is between a squeeze's 1 and 0).
const IND_AGAINST = { rsi: 70, stoch: 'l:d', stochrsi: 0.8, willr: -25, cci: 100, mom: 0, roc: 0, adx: 25, atr: null, obv: null, mfi: 80,
  volma: null, rvol: 2, macd: 'l:avg', macross: 'l:slow', squeeze: { v: 0, on: { v: 0.5, op: 'below' } }, chop: 38.2, bbw: null, aroon: 'l:down', cmf: 0,
  adr: { adr: null, used: { v: 100, op: 'above' } } };
// What that is for one line, { v, op } (op: the condition, or none).
function indAgainstOf(kind, line) {
  const a = kind in IND_AGAINST ? IND_AGAINST[kind] : 'price', x = a !== null && typeof a === 'object' ? (line in a ? a[line] : 'price') : a;
  return x !== null && typeof x === 'object' ? x : { v: x };
}
// Whether a line is a price, on the chart's scale: what the price, or an average of it, can cross.
const indIsPrice = (kind, line) => !IND_DEFS[kind].pane && !(kind === 'adr' && ['adr', 'used'].includes(line));
// What a line's numbers are, said under it where a wrong value would leave the alert waiting for good.
function indLineNote(kind, line, vs) {
  if (kind === 'squeeze' && line === 'on') return '1 while the squeeze is on, 0 while it is off. Crossing down 0.5: it fired.';
  if (kind === 'adr' && line === 'used') return 'How much of the average range is used up, in percent. It only rises within its day, week or month: use Crossing up.';
  if (kind === 'adr' && line === 'adr') return 'The average range itself, in points. The levels are its other lines.';
  if (kind === 'bbw' && line === 'v' && ['l:hi', 'l:lo'].includes(vs)) return `Against the ${vs === 'l:hi' ? 'highest' : 'lowest'} of the bars before the one it is on: past it is a new ${vs === 'l:hi' ? 'high' : 'low'}.`;
  if (kind === 'obv' && vs === 'value') return "Its total starts at the first bar loaded, the alert's at another than the chart's: a number read off the chart does not fit.";
  return '';
}

// The settings, line and what it crosses, for one indicator: fields built from its settings (ta.js IND_DEFS), its periods
// then its source, moving average types and their numbers (each number shown with the types that use it), from x (the
// chart's copy, or the alert's series); each with its name over it, as the Indicators dialog names it.
function indDlgBuild(kind, x = {}) {
  const def = IND_DEFS[kind], el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const cap = (label, ctl) => { const l = el('label', { className: 'al-ip' }); l.append(el('small', { textContent: label }), ctl); return l; };
  const c = indClean({ ...x, type: kind }), sel = (k, label, opts, v) => {
    const s = el('select', { id: `al-ip-${k}`, title: label });
    s.append(...opts.map(([val, t]) => new Option(t, val)));
    s.value = v;
    s.setAttribute('aria-label', label);
    return s;
  };
  const num = (k, label, lo, hi, o, v) => {
    const i = el('input', { id: `al-ip-${k}`, type: 'number', ...indArrows(lo, o), max: hi, value: v, title: label, style: indBoxCss(v, 60) });
    i.setAttribute('aria-label', label);
    return i;
  };
  const rows = [];
  for (const x2 of indInputs(c)) {
    const [k, label] = [x2.name, x2.label];
    let ctl;
    if (x2.by === 'src') ctl = sel(k, 'Source', Object.keys(IND_SRC).map((v) => [v, v]), indSrc(c));
    else if (x2.by === 'ma') {
      ctl = sel(k, label, def.ma[x2.slot][1].map(([v, t]) => [v, t]), indMa(c, x2.slot));
      let was = ctl.value;
      ctl.onchange = () => {   // (a size goes with its unit: ZigZag's)
        const unit = def.unit?.by === x2.slot ? def.unit.of : null, name = (v) => def.ma[x2.slot][1].find(([y]) => y === v)[1];
        const move = unit && indMore('unitMove', null, def, name(ctl.value), name(was), Number($(`#al-ip-${unit}`).value));
        if (move) Object.assign($(`#al-ip-${unit}`), { value: move[unit], style: indBoxCss(move[unit], 60) });
        was = ctl.value;
        indDlgLines(kind);
        indDlgSync();
      };
    } else if (x2.choices) ctl = sel(k, label, x2.choices.map((v) => [v, v]), x[k] ?? x2.default);
    else ctl = num(k, label, x2.min, x2.max, x2.type === 'float' ? def[x2.by === 'xp' ? 'xp' : 'params'].find(([y]) => y === k)[5] : null,
      x2.by === 'xp' ? indXp(c, k) : x[k] ?? x2.default);
    rows.push(cap(label, ctl));
  }
  $('#al-iparams').replaceChildren(...rows);
  indDlgLines(kind, x.line);
}
// The setting the indicator's fields show now, as the chart keeps one (numbers as typed).
function indDlgSetting(kind) {
  const def = IND_DEFS[kind], v = (k) => $(`#al-ip-${k}`)?.value, out = { type: kind };
  for (const [k, , , , , o] of def.params) out[k] = o?.choices ? v(k) : Number(v(k));
  if (def.src) out.src = v('src');
  if (def.ma) out.ma = Object.fromEntries(Object.keys(def.ma).map((slot) => [slot, v(`ma_${slot}`)]));
  for (const [k] of def.xp || []) out[k] = Number(v(k));
  return out;
}
// Its lines as these settings draw them (RSI's bands only with SMA + Bollinger Bands): the line it watches and the ones
// it can be against; the numbers only with the types that use them.
function indDlgLines(kind, want = $('#al-iline').value) {
  const def = IND_DEFS[kind], c = indClean(indDlgSetting(kind)), lines = indLinesOn(c), vs0 = $('#al-vs').value;
  for (const [k, , , , , o] of def.xp || []) {   // (with its name: the label around it)
    const e = $(`#al-ip-${k}`), off = !indOn(c, o?.on);
    e.hidden = off;
    if (e.parentElement?.classList?.contains('al-ip')) e.parentElement.hidden = off;
  }
  $('#al-iline').replaceChildren(...lines.map(([, k, label]) => new Option(label, k)));
  $('#al-iline').value = lines.some(([, k]) => k === want) ? want : lines[0][1];
  $('#al-iline').hidden = lines.length < 2;
  indVsList(kind, vs0);
  // a channel's series (the price, for an indicator drawn on it, or a line) and its bounds (a line or a value), as
  // picked while they are there
  const keep = (id, opts) => {
    const e = $(id), was = e.value;
    e.replaceChildren(...opts.map(([v, t]) => new Option(t, v)));
    if (opts.some(([v]) => v === was)) e.value = was;
  };
  keep('#al-cw', [...(def.pane ? [] : [['price', 'Price']]), ...lines.map(([, k, label]) => [k, label])]);
  for (const id of ['#al-cu', '#al-cl']) keep(id, [...lines.map(([, k, label]) => [`l:${k}`, label]), ['value', 'Value']]);
}
// What the line picked can be against: the price and its averages only for one that is a price (else only where the alert
// opened to edit has it: want), a value, another of its lines.
function indVsList(kind, want = $('#al-vs').value) {
  const line = $('#al-iline').value, lines = indLinesOn(indClean(indDlgSetting(kind))), price = indIsPrice(kind, line);
  const vs = [...[['price', 'Price']].filter(([v]) => price || v === want && dlg.edit), ['value', 'Value'],
    ...[['ema', 'EMA'], ['sma', 'SMA']].filter(([v]) => price || v === want && dlg.edit), ...(lines.length > 1 ? lines.map(([, k, label]) => [`l:${k}`, label]) : [])];
  $('#al-vs').replaceChildren(...vs.map(([v, t]) => new Option(t, v)));
  $('#al-vs').value = vs.some(([v]) => v === want) ? want : 'value';
}
// Another line picked: what it can be against, and its own start where that is another (ADR used: 100 percent, not the
// price); what was typed stays otherwise.
function indLinePicked() {
  const kind = $('#al-src').value.slice(2), was = JSON.stringify(indAgainstOf(kind, dlg.iline)), op = indAgainstOf(kind, dlg.iline).op;
  const now = indAgainstOf(kind, $('#al-iline').value);
  indVsList(kind);
  if (JSON.stringify(now) !== was || $('#al-vs').value === `l:${$('#al-iline').value}`) {
    indAgainst(kind);
    if (!now.op && op && $('#al-op').value === op) $('#al-op').value = 'cross';
  }
  dlg.iline = $('#al-iline').value;
  indDlgSync();
}
$('#al-iline').onchange = indLinePicked;
// A new indicator alert starts from the chart's copy of it (the one given, from its legend row or pane, else the
// chart's first of its kind: its periods), else its defaults; on the chart's timeframe, or the nearest the alerts run
// on, saying so (indSpecNote); against TradingView-like starting points. A copy on a higher timeframe: on that
// timeframe (1W and 1M too: the server's weekly and monthly bars), on Bar close with Wait for timeframe closes (when the
// chart's line steps), else Intrabar (the forming bar's value, as the chart's line moves with each trade).
function indDlgDefaults(kind, c = null) {
  const copy = c?.type === kind ? c : S.indCfg.find((x) => x.type === kind) || null, tf = copy?.tf ? htfOf(copy).tf : null;
  indDlgBuild(kind, copy || {});
  dlg.htf = tf ? { tf, wait: copy.wait !== false, own: !!IND_DEFS[kind].tfs } : null;
  alSpecs(S.spec, tf);
  $('#al-ispec').value = indAlertSpec(tf || S.spec);
  if (tf) setOn(copy.wait !== false ? 'close' : 'bar');
  if (IND_DEFS[kind].tfs) { $('#al-ispec').value = copy?.tf || IND_DEFS[kind].tfs[0]; setOn('bar'); }   // ADR: its days, weeks or months, on every trade
  else if (dlg.tfs && !tf) setOn('close');   // (picked after ADR in the same dialog: back to where one starts)
  dlg.tfs = !!IND_DEFS[kind].tfs;
  indAgainst(kind);
  indChanDefaults(kind, copy);
  indSpecNote();
}
// What a line crosses at first, as TradingView's (IND_AGAINST): another of its lines when that is the line itself.
function indAgainst(kind) {
  const line = $('#al-iline').value, { v: against, op } = indAgainstOf(kind, line);
  indVsList(kind, typeof against === 'string' ? against : 'value');
  $('#al-vsv').value = typeof against === 'number' ? against : '';
  if (against === `l:${line}`) $('#al-vs').value = `l:${indLinesOn(indClean(indDlgSetting(kind))).map(([, k]) => k).find((k) => k !== line)}`;
  if (op && !IND_CHANNEL.has($('#al-op').value)) $('#al-op').value = op;
  dlg.iline = line;
}
// A channel's series and bounds at first, as TradingView's band alerts: the price between the copy's upper and lower
// lines (Bollinger, Keltner, Donchian, the regression channel; Ichimoku's cloud; Pivots' R1 and S1, Camarilla's R3 and
// S3); an oscillator between its highest and lowest levels shown (RSI 70 and 30), else its bands (RSI's and CCI's with
// SMA + Bollinger Bands); anything else its line, or the price, against values to type.
const IND_CHAN_PAIR = { ichimoku: ['spanA', 'spanB'], pivots: ['r1', 's1'], camarilla: ['r3', 's3'], rsi: ['bbu', 'bbl'], cci: ['bbu', 'bbl'],
  macross: ['fast', 'slow'], swing: ['hi', 'lo'], zigzag: ['top', 'bot'] };
function indChanDefaults(kind, copy = S.indCfg.find((x) => x.type === kind) || null) {
  const def = IND_DEFS[kind], on = indLinesOn(indClean(indDlgSetting(kind))).map(([, k]) => k);
  const [u, l] = IND_CHAN_PAIR[kind] || ['upper', 'lower'], pair = on.includes(u) && on.includes(l);
  const lv = indLevels(indClean({ ...copy, type: kind })).filter((x) => x.show).map((x) => x.value);
  const set = (k, v) => {   // a line's key, a number, or '' (a value to type)
    $(`#al-c${k}`).value = typeof v === 'string' && v ? `l:${v}` : 'value';
    $(`#al-c${k}v`).value = typeof v === 'number' ? v : '';
  };
  $('#al-cw').value = def.pane ? $('#al-iline').value : 'price';
  if (def.pane && new Set(lv).size > 1) { set('u', Math.max(...lv)); set('l', Math.min(...lv)); }
  else if (pair) { set('u', u); set('l', l); }
  else { set('u', def.pane ? '' : on[0]); set('l', ''); }   // the price between a line and a value
}
// The timeframe an indicator alert watches for a chart: its own where alerts run on it (indSpecOk: 7m, 45m, 3h, 2D
// too), else the nearest shorter one (2W: 1W, 3M: 1M, seconds: 1m); tick, volume, range and Renko: 5m.
function indAlertSpec(spec) {
  if (indSpecOk(spec)) return spec;
  const sec = /^\d+[smhDWM]$/.test(spec) ? specSeconds(spec) : 0;
  if (!sec) return '5m';
  return [...IND_SPECS].reverse().find((x) => specSeconds(x) <= sec) || '1m';
}
// A chart's bars in words: 2000-tick bars, 16-tick range bars, 5-minute bars.
function specWords(spec) {
  const n = parseInt(spec, 10), u = spec.replace(/^\d+/, '');
  const w = { s: 'second', m: 'minute', h: 'hour', D: 'day', W: 'week', M: 'month', t: 'tick', v: 'contract volume', r: 'tick range', k: 'tick Renko' }[u];
  return w ? `${n}-${w} bars` : `${spec} bars`;
}
// Said under the indicator when the chart's bars are not ones the alerts run on (a tick, range, volume or Renko chart,
// seconds, 7 minutes, 2 days...): what the alert watches instead.
function indSpecNote() {
  const off = !indSpecOk(S.spec) && dlg.edit?.kind !== 'ind', h = dlg.edit ? null : dlg.htf, spec = $('#al-ispec').value;
  dlg.inote = h ? htfAlertNote(h, spec)
    : off ? `This chart has ${specWords(S.spec)}. ${IND_SPEC_WORDS}, so this one watches ${specWords(spec)}, not the chart's.` : '';
  indNotes();
}
// The notes under the indicator: what it watches (indSpecNote) and what the line picked is.
function indNotes() {
  const kind = $('#al-src').value, ind = kind.startsWith('i:'), chan = IND_CHANNEL.has($('#al-op').value);
  const text = !ind ? '' : [dlg.inote, chan ? '' : indLineNote(kind.slice(2), $('#al-iline').value, $('#al-vs').value)].filter(Boolean).join(' ');
  $('#al-inote').textContent = text;
  $('#al-inote').hidden = !text;
}
// What an alert from a copy on a higher timeframe watches, under the indicator.
function htfAlertNote(h, spec) {
  if (h.own && spec === h.tf) {
    const day = { '1D': 'day', '1W': 'week', '1M': 'month' }[h.tf];
    return `Its lines are the ${day}'s, as on the chart. Intrabar checks every trade and fires at most once a ${day}. Bar close looks once, as the ${day} closes: did it end past the line, from its open.`;
  }
  const what = `This copy is on ${specWords(h.tf)} with Wait for timeframe closes ${h.wait ? 'on' : 'off'}`;
  if (spec !== h.tf && !indSpecOk(h.tf)) return `${what}. ${IND_SPEC_WORDS}, so this one watches ${specWords(spec)}, not the copy's.`;
  if (spec !== h.tf) return `${what}. This alert watches ${specWords(spec)}, not the copy's.`;
  return h.wait ? `${what}, so the alert watches ${specWords(spec)} and starts on Bar close: it checks as each one closes, when the chart's line steps.`
    : `${what}, so the alert watches ${specWords(spec)} and starts on Intrabar: each trade with the forming bar's value, as the chart's line moves.`;
}
$('#al-ispec').onchange = indSpecNote;
function indDlgFill(p) {
  dlg.htf = null;   // (a new one from a copy on a higher timeframe: indDlgDefaults)
  dlg.tfs = false;
  if (!p) { setOn('close'); return; }
  const a = indLineNew(p.a), b = indLineNew(p.b), run = indRun(p);
  indDlgBuild(run.ind, run);
  alSpecs(S.spec, p.spec);
  $('#al-ispec').value = p.spec;
  if (p.c) {   // a channel: what it watches and its bounds (Crossing, picked instead, starts as a new one would)
    indAgainst(run.ind);
    $('#al-cw').value = a.ind === 'price' ? 'price' : a.line;
    for (const [k, x] of [['u', b], ['l', p.c]]) {
      $(`#al-c${k}`).value = 'value' in x ? 'value' : `l:${x.line}`;
      $(`#al-c${k}v`).value = 'value' in x ? x.value : '';
    }
  } else {
    const same = (y) => { const c = indClean({ ...y, type: y.ind }); return JSON.stringify([indTitle(c), c.src, c.ma, ...(IND_DEFS[y.ind].xp || []).map(([k]) => c[k])]); };
    const sameRun = b.ind === a.ind && b.line !== a.line && same(b) === same(a);   // another line of it (the same settings)
    indVsList(run.ind, 'value' in b ? 'value' : b.ind === 'price' ? 'price' : sameRun ? `l:${b.line}` : b.ind);   // else an EMA or SMA
    $('#al-vsv').value = 'value' in b ? b.value : b.len || '';
    indChanDefaults(run.ind);
  }
  $('#al-op').value = p.direction;
  dlg.iline = $('#al-iline').value;
  setOn(p.on);
}
function indDlgSync() {
  const vs = $('#al-vs').value, op = $('#al-op').value, chan = IND_CHANNEL.has(op);
  $('#al-vsv').hidden = vs !== 'value' && vs !== 'ema' && vs !== 'sma';
  $('#al-vsv').placeholder = vs === 'value' ? 'value' : 'length';
  // a channel: what it watches goes before the operator, in place of the line; a bound's box is for a value only
  $('#al-iline').hidden = chan || $('#al-iline').options.length < 2;
  $('#al-cw').hidden = !chan || $('#al-cw').options.length < 2;
  for (const k of ['u', 'l']) $(`#al-c${k}v`).hidden = $(`#al-c${k}`).value !== 'value';
  if (chan) $('#al-chan-hint').textContent = indChanHint($('#al-src').value.slice(2), op, $('#al-cw').value);
  indNotes();
  setOn(dlg.on);
}
// What a channel fires on (ind_alerts.met), under its bounds.
function indChanHint(kind, op, w) {
  const who = w === 'price' ? 'the price' : IND_DEFS[kind].lines.find(([k]) => k === w)?.[1] || w;
  const what = { enter: `Fires when ${who} is inside the channel and was outside it at the previous bar's close.`,
    exit: `Fires when ${who} is outside the channel and was inside it at the previous bar's close.`,
    inside: `Fires each bar ${who} is inside the channel.`, outside: `Fires each bar ${who} is outside the channel.` }[op];
  // a Donchian channel's lines are the highest high and lowest low of its bars, the bar the price is in too
  const donch = kind === 'donch' && w === 'price' ? " The price never leaves a Donchian channel: its lines take in each bar's own high and low." : '';
  return `${what} On a bound counts as inside.${donch}`;
}
$('#al-cw').onchange = $('#al-cu').onchange = $('#al-cl').onchange = indDlgSync;
$('#al-vs').onchange = () => {
  const vs = $('#al-vs').value;
  if (vs === 'ema' || vs === 'sma') $('#al-vsv').value = vs === 'ema' ? 50 : 200;
  else if (vs === 'value') $('#al-vsv').value = '';
  indDlgSync();
};
function indDlgBody(b, kind) {
  const def = IND_DEFS[kind], a = { ind: kind, line: $('#al-iline').value };
  for (const [k, label, , lo, hi, o] of [...def.params, ...(def.xp || [])]) {
    const el = $(`#al-ip-${k}`);
    if (o?.choices) { a[k] = el.value; continue; }
    if (el.hidden) continue;   // (a number its types don't use: the indicator's own)
    const step = o?.step || 1, v = Number(el.value);
    if (el.value === '' || !(v >= lo && v <= hi) || (step === 1 && !Number.isInteger(v))) { toast(`${label}: ${step === 1 ? 'a whole number' : 'a number'} ${lo} to ${hi}`); el.focus(); return null; }
    a[k] = Number((Math.round(v / step) * step).toFixed(indDecimals(step)));
  }
  if (kind === 'macd' && a.fast >= a.slow) { toast('MACD: fast shorter than slow'); return null; }
  {   // its source and moving average types, and the numbers, kept as the server keeps them: only what isn't the indicator's own
    const c = indClean({ ...indDlgSetting(kind), ...a, type: kind });
    for (const [k] of def.xp || []) delete a[k];
    if (c.src) a.src = c.src;
    if (c.ma) a.ma = c.ma;
    for (const [k, , , , , o] of def.xp || []) if (c[k] != null && indOn(c, o?.on)) a[k] = c[k];
  }
  // on the bars the chart shows: regular hours only when it does (an edited alert keeps its own)
  const rth = dlg.edit?.kind === 'ind' ? !!dlg.edit.params.rth : S.rth && !!S.instruments[b.symbol]?.rth;
  if (IND_CHANNEL.has($('#al-op').value)) {   // a channel: its series and bounds in place of the line and what it crosses
    const ch = indChanBody(a);
    return ch && { ...b, kind: 'ind', ...ch, spec: $('#al-ispec').value, on: dlg.on, direction: $('#al-op').value, rth };
  }
  const vs = $('#al-vs').value, v = $('#al-vsv').value;
  let other;
  if (vs === 'price') other = { ind: 'price' };
  else if (vs.startsWith('l:')) {
    other = { ...a, line: vs.slice(2) };
    if (other.line === a.line) { toast('Pick another line, the price or a value'); return null; }
  } else if (vs === 'value') { const n = num(v); if (!Number.isFinite(n)) { toast('Enter the value it crosses'); $('#al-vsv').focus(); return null; } other = { value: n }; }
  else { const n = Number(v); if (!Number.isInteger(n) || n < 1 || n > 1000) { toast('Length: a whole number'); $('#al-vsv').focus(); return null; } other = { ind: vs, line: 'v', len: n }; }
  return { ...b, kind: 'ind', a, b: other, spec: $('#al-ispec').value, on: dlg.on, direction: $('#al-op').value, rth };
}
// A channel's series and bounds as Save sends them (x: the indicator's line with its settings): {a, b, c}, b the upper
// bound (two values: the higher one, as the server keeps them), or null and a toast when a bound is missing or is the
// series it bounds, the two are the same, or the price would be between two values (a price alert's).
function indChanBody(x) {
  const w = $('#al-cw').value, a = w === 'price' ? { ind: 'price' } : { ...x, line: w };
  const bound = (k, what) => {
    if ($(`#al-c${k}`).value !== 'value') return { ...x, line: $(`#al-c${k}`).value.slice(2) };
    const n = num($(`#al-c${k}v`).value);
    if (Number.isFinite(n)) return { value: n };
    toast(`Enter the ${what} bound`);
    $(`#al-c${k}v`).focus();
    return null;
  };
  const hi = bound('u', 'upper'), lo = hi && bound('l', 'lower');
  if (!lo) return null;
  if (same(hi, lo)) { toast('Pick two different bounds'); return null; }
  if (same(hi, a) || same(lo, a)) { toast(`Pick bounds other than ${w === 'price' ? 'the price' : 'the line it watches'}`); return null; }
  if (a.ind === 'price' && 'value' in hi && 'value' in lo) { toast('Pick a line of the indicator for a bound (for two prices, make a Price alert)'); return null; }
  return 'value' in hi && 'value' in lo && hi.value < lo.value ? { a, b: lo, c: hi } : { a, b: hi, c: lo };
}
$('#al-op').onchange = syncDlg;
function setExp(on) {
  $('#al-exp-on').checked = on;
  $('#al-exp-row').hidden = !on;
  $('#al-expseg').querySelectorAll('button').forEach((b) => b.classList.toggle('on', (b.dataset.v === 'date') === on));
}
$('#al-expseg').onclick = (e) => { const b = e.target.closest('button'); if (b) setExp(b.dataset.v === 'date'); };
$('#al-exp').oninput = () => setExp(true);
$('#al-trig').onchange = () => {   // Only once, Every time, Once every N min (the list's, or typed)
  const v = $('#al-trig').value;
  if (v === 'custom') {
    setTrig(true, parseInt($('#al-every').value, 10) || NaN, true);
    $('#al-every').focus(); $('#al-every').select();
  } else setTrig(v !== 'once', v === 'once' || v === 'repeat' ? 0 : Number(v));
};
$('#al-every').oninput = () => {
  const v = $('#al-every').value, n = Number(v);
  setTrig(true, v !== '' && Number.isInteger(n) && n >= 1 && n <= 1440 ? n : NaN, true);
};
$('#al-rearm').oninput = () => setTrig(dlg.repeat);   // the hint says how far
$('#al-del').onclick = () => { const a = dlg.edit; if (a) api('DELETE', `/api/alerts/${a.id}`).then(closeAlertDialog).catch(fail); };
$('#al-close').onclick = $('#al-cancel').onclick = closeAlertDialog;
$('#al-dlg').addEventListener('pointerdown', (e) => { if (e.target === e.currentTarget) closeAlertDialog(); });
$('#al-dlg').addEventListener('keydown', (e) => {   // keys typed here are not chart shortcuts
  e.stopPropagation();
  if (e.key === 'Escape') closeAlertDialog();
});
if (typeof flowInit === 'function') flowSafe(flowInit);   // the Order flow conditions, their tags on the chart (flowalerts.js)

// ---- menus and small dialogs ------------------------------------------------------------------------------
// A menu at (cx, cy). items: { label, fn, key, check, disabled }, 'sep', or an element. Opened from a button
// (owner), a second click on it closes it. beside: a box ({ left, top, right, bottom }) it opens next to instead, never
// over it: its right edge just left of it, top on its row; no room there, under its row (else over it), no taller than
// the room there (it scrolls). No menu is taller than the window.
let ctxOwner = null, ctxBeside = null;
function closeCtx() {
  const plus = ctxBeside !== null;   // the +'s menu: the + and its price go as the pointer leaves them
  $('#ctx').hidden = true;
  ctxOwner = ctxBeside = null;
  if (plus) plusLeft(); else plusXhairOff();
}
function showMenu(cx, cy, items, owner = null, beside = null) {
  const m = $('#ctx');
  if (owner && ctxOwner === owner && !m.hidden) { closeCtx(); return; }
  m.replaceChildren(...items.map((it) => {
    if (it === 'sep') return document.createElement('hr');
    if (it instanceof Element) return it;
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('role', 'menuitem');
    if (it.check != null) { const c = document.createElement('span'); c.className = 'ck'; c.textContent = it.check ? '✓' : ''; b.append(c); }
    b.append(it.label);
    b.disabled = !!it.disabled;
    if (it.key) { const k = document.createElement('kbd'); k.textContent = it.key; b.append(k); }
    b.onclick = () => { closeCtx(); it.fn(); };
    return b;
  }));
  m.style.left = m.style.top = '0px';   // measured at its own size, not squeezed against the window's edge
  Object.assign(m.style, { maxHeight: `${Math.max(0, innerHeight - 8)}px`, overflowX: '', overflowY: '' });
  m.hidden = false;
  m.scrollTop = 0;
  const plus = ctxBeside;
  ctxOwner = owner;
  ctxBeside = beside;
  if (plus && !beside) plusLeft();   // the + menu replaced by another (a watchlist button's): the + goes, as when it closes
  let r = m.getBoundingClientRect();
  if (beside) {
    const below = innerHeight - 4 - (beside.bottom + 4), above = beside.top - 4 - 4;
    if (beside.left - 4 - r.width >= 4) { cx = beside.left - 4 - r.width; cy = beside.top; }
    else {
      const under = r.height <= below || (r.height > above && below >= above), room = Math.max(0, under ? below : above);
      if (r.height > room) { m.style.maxHeight = `${room}px`; r = m.getBoundingClientRect(); }   // a short window (a layout's cell)
      cx = beside.right - r.width; cy = under ? beside.bottom + 4 : beside.top - 4 - r.height;
    }
  }
  m.style.left = `${Math.max(4, Math.min(cx, innerWidth - r.width - 4))}px`;
  m.style.top = `${Math.max(4, Math.min(cy, innerHeight - r.height - 4))}px`;
  const scroll = m.scrollHeight > m.clientHeight + 1;   // taller than its max-height: it scrolls (else as it was)
  Object.assign(m.style, { overflowX: scroll ? 'hidden' : '', overflowY: scroll ? 'auto' : '' });
}
// A menu opened from the keyboard: the focus on its first item; ↑ ↓ Home End go between its items, Esc closes it and
// gives the focus back to the button that opened it.
function ctxFocus() { $('#ctx').querySelector('button:not(:disabled)')?.focus(); }
$('#ctx').addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const owner = ctxOwner;
    e.preventDefault();
    e.stopPropagation();
    closeCtx();
    owner?.focus?.();
    return;
  }
  const items = [...$('#ctx').querySelectorAll('button:not(:disabled)')], i = items.indexOf(document.activeElement);
  const j = { ArrowDown: i + 1, ArrowUp: i < 0 ? -1 : i - 1, Home: 0, End: items.length - 1 }[e.key];
  if (j == null || !items.length) return;
  e.preventDefault();
  e.stopPropagation();
  items[(j + items.length) % items.length].focus();
});
// A name, or a yes/no (input: false): resolves to the text ('' for yes), or null when cancelled. names: the saved
// ones (templates, presets): a dropdown under the name that narrows as you type (arrows, then Enter or Tab, take one);
// a name already saved turns OK into Replace. maxLength: how long the text can be; optional: an empty one is an answer.
function ask({ title, value = '', ok = 'OK', message = '', input = true, danger = false, placeholder = '', names = null, type = 'text',
  maxLength = names ? 40 : 60, optional = false }) {
  return new Promise((resolve) => {
    const dlg = $('#ask-dlg'), inp = $('#ask-in'), form = $('#ask-form'), list = $('#ask-list'), drop = $('#ask-drop'), hint = $('#ask-hint');
    $('#ask-title').textContent = title;
    $('#ask-msg').textContent = message;
    $('#ask-msg').hidden = !message;
    $('#ask-combo').hidden = !input;
    inp.type = type === 'password' ? SECRET_TYPE : type;   // 'datetime-local' for Go to date
    inp.classList.toggle('secret', type === 'password');   // a webhook (cnSecret)
    inp.spellcheck = type !== 'password';
    inp.value = value;
    inp.placeholder = placeholder;
    inp.maxLength = maxLength;   // by default what a template's name keeps
    $('#ask-ok').classList.toggle('danger', danger);
    const saved = input && names ? [...names].sort((a, b) => a.localeCompare(b)) : [];
    let open = false, all = false, hi = -1;   // all: the ▾ list, every saved one
    const matches = () => { const q = inp.value.trim().toLowerCase(); return q && !all ? saved.filter((n) => n.toLowerCase().includes(q)) : saved; };
    const render = () => {
      const items = matches(), q = inp.value.trim(), same = saved.includes(q);
      hi = Math.min(hi, items.length - 1);
      list.hidden = !open || !items.length;
      list.replaceChildren(...items.map((n, i) => {
        const b = document.createElement('button'), at = q && !all ? n.toLowerCase().indexOf(q.toLowerCase()) : -1;
        b.type = 'button';
        b.className = `ask-opt${i === hi ? ' on' : ''}`;
        b.setAttribute('role', 'option');
        b.setAttribute('aria-selected', String(i === hi));
        if (at >= 0) b.append(n.slice(0, at), Object.assign(document.createElement('mark'), { textContent: n.slice(at, at + q.length) }), n.slice(at + q.length));
        else b.textContent = n;
        b.onpointerdown = (e) => e.preventDefault();   // keeps the keyboard up
        b.onclick = () => pick(n);
        return b;
      }));
      drop.hidden = !saved.length;
      drop.setAttribute('aria-expanded', String(!list.hidden));
      $('#ask-ok').textContent = same ? 'Replace' : ok;
      hint.hidden = !same;
      hint.textContent = same ? `"${q}" is saved already: this replaces it.` : '';
    };
    const pick = (n) => { inp.value = n; open = all = false; hi = -1; render(); };
    inp.oninput = () => { open = true; all = false; hi = -1; render(); };
    inp.onkeydown = (e) => {
      const items = matches();
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && items.length) {
        e.preventDefault();
        if (!open) { open = true; hi = -1; }
        hi = e.key === 'ArrowDown' ? (hi + 1) % items.length : hi <= 0 ? items.length - 1 : hi - 1;
        render();
        list.children[hi]?.scrollIntoView({ block: 'nearest' });
      } else if ((e.key === 'Enter' || e.key === 'Tab') && !list.hidden && hi >= 0) {
        e.preventDefault();
        pick(items[hi]);
      } else if (e.key === 'Escape' && !list.hidden) {
        e.preventDefault();
        e.stopPropagation();   // the list closes, not the dialog
        open = false;
        render();
      }
    };
    drop.onpointerdown = (e) => e.preventDefault();
    drop.onclick = () => { open = all = list.hidden; hi = -1; render(); };
    open = saved.length > 0;   // the saved ones show at once
    render();
    const done = (v) => {
      dlg.hidden = true; form.onsubmit = null; inp.oninput = inp.onkeydown = null; list.hidden = true;
      if (dlg.contains(document.activeElement)) document.activeElement.blur();
      resolve(v);
    };
    form.onsubmit = (e) => {
      e.preventDefault();
      const v = inp.value.trim();
      if (input && !v && !optional) { inp.focus(); return; }
      done(input ? v : '');
    };
    $('#ask-cancel').onclick = () => done(null);
    dlg.onpointerdown = (e) => { if (e.target === dlg) done(null); };
    dlg.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') done(null); };
    dlg.hidden = false;
    if (input) { inp.focus(); inp.select(); } else $('#ask-ok').focus();
  });
}

// ---- the chart's menu: right-click (or the + by the price axis: beside it, the box of the + and its price) --------
function openCtx(cx, cy, price, beside = null) {
  const p = snap(price), t = px(p);
  showMenu(cx, cy, [
    { label: `Add alert at ${t}`, fn: () => quickAlert(p) },
    { label: `Create alert at ${t}…`, fn: () => openAlertDialog({ price: p }), key: 'Alt+A' },
    ...(typeof practiceMenuItems === 'function' ? practiceMenuItems(p) : []),   // practice trading in bar replay
    'sep',
    { label: `Horizontal line at ${t}`, fn: () => drawings.addHline(p) },
    ...(navigator.clipboard ? [{ label: `Copy price ${t}`, fn: () => navigator.clipboard.writeText(t).then(() => toast(`Copied ${t}`), fail) }] : []),
    'sep',
    { label: 'Reset chart view', fn: resetView, key: 'Alt+R' },
    { label: 'Go to date…', fn: goToDate, key: 'Alt+G' },
    { label: 'Compare symbol…', fn: cmpAsk },
    { label: 'Save picture', fn: savePicture, key: 'Alt+S' },
    ...(typeof chartExport !== 'undefined' ? [chartExport.menuItem()] : []),
    ...postItems('Post chart to Discord…'),
    { label: S.barsOff ? 'Show price bars' : 'Hide price bars', fn: () => setBarsOff(!S.barsOff) },
    { label: S.cs.dataWin ? 'Hide data window' : 'Show data window', fn: () => { S.cs.dataWin = !S.cs.dataWin; csChanged('dataWin'); } },
    ...(calSpec() ? [] : [{ label: S.cs.sessions ? 'Hide session breaks' : 'Show session breaks', fn: () => { S.cs.sessions = !S.cs.sessions; csChanged('sessions'); } }]),
    ...(drawings.state.list.size ? [{ label: drawings.state.hidden ? 'Show drawings' : 'Hide drawings', fn: () => $('#draw-bar [data-act=hide]').click() },
      { label: `Object tree (${drawings.state.list.size} drawing${drawings.state.list.size > 1 ? 's' : ''})…`, fn: () => drawings.showTree(true) }] : []),
    'sep',
    { label: 'Studies…', fn: () => openSt(true), key: '/' },
    { label: 'Chart settings…', fn: () => openCs(true) },
    { label: 'Keyboard shortcuts', fn: () => showKeys(true), key: '?' },
  ], null, beside);
}
// The price axis' own menu, as TradingView's: the scale modes, the lock, and scaling on price only.
function openScaleCtx(cx, cy) {
  const m = PS().options().mode, auto = PS().options().autoScale && !S.lock;
  showMenu(cx, cy, [
    { label: 'Auto (fits the data)', check: auto, fn: () => setAuto(!auto), key: 'dbl-click' },
    { label: 'Lock price to bar ratio', check: !!S.lock, fn: () => $('#ps-lock').click() },
    { label: 'Scale price chart only', check: !!S.cs.priceOnly, fn: () => { S.cs.priceOnly = !S.cs.priceOnly; csChanged('priceOnly'); } },
    'sep',
    { label: 'Regular', check: m === PSM.Normal, fn: () => setScaleMode(PSM.Normal) },
    { label: 'Percent', check: m === PSM.Percentage, fn: () => setScaleMode(PSM.Percentage) },
    { label: 'Logarithmic', check: m === PSM.Logarithmic, fn: () => setScaleMode(PSM.Logarithmic) },
  ]);
}
function showKeys(on) {
  $('#keys-dlg').hidden = !on;
  if (on) $('#keys-close').focus(); else document.activeElement?.blur();   // keys go to the chart again
}
$('#keys-close').onclick = () => showKeys(false);
$('#keys-dlg').onpointerdown = (e) => { if (e.target.id === 'keys-dlg') showKeys(false); };
$('#keys-dlg').onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') showKeys(false); };
{   // the indicator panes' keys (made here, so web/index.html stays as it is shared with the other work on main)
  const el = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
  const row = (k, what) => { const d = el('div', ''); d.className = 'k'; d.append(el('kbd', k), el('span', what)); return d; };
  $('#keys-dlg .al-body')?.append(el('h5', 'Indicator panes'),
    row('Tab', "to an indicator pane's header: its eye, settings and ⋯ more"),
    row('Shift+↑ / Shift+↓', 'move that pane up or down (past the price pane too)'),
    row('Shift+↑ / Shift+↓', "on a study's row in the legend: move the price pane up or down"),
    row('↑ ↓ in a menu', 'move between its items; Enter picks one, Esc closes it'),
    row('Drag a separator', 'make a pane taller or shorter (kept with the chart)'));
}
// A mouse drag on the chart that goes clearly up or down, with Auto on: TradingView moves the chart and turns Auto off;
// the library alone ignores it (it only pans prices with Auto off). Not a drag a drawing has; a sideways drag's wobble
// doesn't count. A finger never turns Auto off: on a phone nearly every pan goes a little up or down (with Auto off a
// finger still moves the prices, through the library; the price axis scales them).
{
  const el = $('#chart');
  let g = null;
  el.addEventListener('pointerdown', (e) => {
    g = null;
    if (!e.isPrimary || e.pointerType !== 'mouse' || e.button !== 0) return;   // a finger or pen: never (above)
    const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - ppTop();
    if (x > r.width - PS().width() || y < 0 || y > ppSize().height) return;   // the axes and the other panes have their own
    g = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false, on: false };
  }, true);
  window.addEventListener('pointerdown', (e) => { if (g && e.pointerId !== g.id) g = null; }, true);   // a second finger
  window.addEventListener('pointermove', (e) => {
    if (!g || e.pointerId !== g.id) return;
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (!g.moved) {
      if (Math.hypot(dx, dy) < 6) return;
      g.moved = true;
    }
    if (!g.on) {
      const hs = chart.options().handleScroll, o = PS().options();
      if (!hs.pressedMouseMove || !o.autoScale || S.lock || o.mode === PSM.Percentage) { g = null; return; }
      if (Math.abs(dy) < 24 || Math.abs(dy) < Math.abs(dx)) return;
      const r = PS().getVisibleRange();
      if (!r) { g = null; return; }
      PS().setAutoScale(false);
      psSetRange(r);
      Object.assign(g, { on: true, y: e.clientY, r });
      psUi();
    }
    const k = (e.clientY - g.y) / ppSize().height, { from, to } = g.r;
    if (PS().options().mode === PSM.Logarithmic) {
      const d = (Math.log(to) - Math.log(from)) * k;
      psSetRange({ from: from * Math.exp(d), to: to * Math.exp(d) });
    } else psSetRange({ from: from + (to - from) * k, to: to + (to - from) * k });
  }, true);
  const end = (e) => { if (g && e.pointerId === g.id) g = null; };
  window.addEventListener('pointerup', end, true);
  window.addEventListener('pointercancel', end, true);
}
// The mouse wheel over the price axis scales the prices (as TradingView); anywhere else the chart scrolls and zooms.
$('#chart').addEventListener('wheel', (e) => {
  const r = $('#chart').getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - ppTop();
  if (x < r.width - PS().width() || y < 0 || y > ppSize().height || PS().options().mode === PSM.Percentage) return;
  const v = PS().getVisibleRange();
  if (!v) return;
  e.preventDefault();
  e.stopPropagation();
  const k = Math.exp(Math.sign(e.deltaY) * Math.min(Math.abs(e.deltaY), 120) / 600), mid = (v.from + v.to) / 2, half = (v.to - v.from) / 2 * k;
  if (S.lock) { lockZoom(chart.timeScale().options().barSpacing, 1 / k); return; }   // locked: both axes, as the drag
  PS().setAutoScale(false);
  psSetRange({ from: mid - half, to: mid + half });
  psUi();
}, { capture: true, passive: false });
$('#chart').addEventListener('contextmenu', (e) => {
  const r = $('#chart').getBoundingClientRect(), y = e.clientY - r.top - ppTop(), x = e.clientX - r.left;
  if (y < 0 || y > ppSize().height) return;
  if (drawings.letGo()) { e.preventDefault(); return; }   // a drawing selected or being made, or a tool picked: let go, as Esc
  if (S.placing) { setPlacing(false); e.preventDefault(); return; }   // '+ Alert' picked: the same
  if (S.anchoring) { setAnchoring(false); e.preventDefault(); return; }   // + Tap a bar: the same
  if (x > r.width - PS().width()) { e.preventDefault(); openScaleCtx(e.clientX, e.clientY); return; }
  const price = candles.coordinateToPrice(y);
  if (price == null) return;
  e.preventDefault();
  openCtx(e.clientX, e.clientY, price);
});
document.addEventListener('pointerdown', (e) => { if (!$('#ctx').hidden && !e.target.closest('#ctx, #ax-plus, .menu-btn')) closeCtx(); }, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeCtx(); });
window.addEventListener('blur', closeCtx);
window.addEventListener('resize', closeCtx);

// The + that follows the crosshair just left of the price axis, with its price beside it on the axis: the tag the
// chart's crosshair puts there, kept while the + is up (on the chart, on the +, past it on the axis, the moment it stays
// after the pointer leaves, the 3 s after a finger lifts, and while its menu is open). The tag stands in for the
// chart's own crosshair label, which is off while it would be on the tag's row (the setting it had comes back after):
// one price on that row, the one the menu says, and nothing to blink as the pointer goes from the chart to the + and
// the axis. In magnet mode the chart's line can be on another row (an open, high, low or close): its label shows there.
// It stays a moment after the pointer leaves the chart so it can be clicked. On a phone, long-press the chart for the
// crosshair, lift, then tap the + (the crosshair ends when the finger lifts, so there the + stays 3 s).
let plusHide = 0, plusTouch = false, plusOver = false, plusOnTag = false, plusLabelWas = null;
// plusY: the row the + is for (the pointer's, before it is kept inside the pane); plusBar: the bar the crosshair is on;
// plusT: the time the crosshair is held at; plusSize: the pane and axis it was placed on; plusRaf: its watch, a frame.
let plusY = null, plusBar = null, plusT = null, plusSize = '', plusRaf = 0;
$('#chart').addEventListener('pointerdown', (e) => { plusTouch = e.pointerType !== 'mouse'; }, true);
function alertPlus(p) {
  if (ctxBeside) {   // its menu open: the + and its price stay with it, and the crosshair stays held at them, also when
    // the pointer crosses the plot on its way to the menu, left of the +, or leaves the chart (the line comes back at once)
    if (p.sourceEvent !== undefined || (S.plusXhair && (!p.point || (p.paneIndex ?? 0) !== pp()))) plusHoldNow();
    else if (p.point) plusCheck(true);
    return;
  }
  if (S.plusXhair && (plusOver || plusOnTag) && !p.point) { plusHoldNow(); return; }   // onto the + or its tag: held at once
  if (S.plusXhair && p.point && p.sourceEvent === undefined) {   // the crosshair held for the + (or a tick redrawing it):
    plusCheck(true);                                              // its price, not one a pixel's rounding gives, where it is now
    S.hoverPrice = Number($('#ax-plus').dataset.price);
    return;
  }
  const y = p.point && (p.paneIndex ?? 0) === pp() ? p.point.y : null;   // (in the price pane: its own rows)
  S.hoverPrice = y != null ? candles.coordinateToPrice(y) : null;
  if (p.time != null) { S.hoverTime = p.time; plusBar = p.logical ?? null; }
  clearTimeout(plusHide);
  if (S.hoverPrice == null) {
    if (p.point) plusOff();   // on another pane: no + there, and its crosshair has its own label
    else plusLater(plusTouch ? 3000 : 400);
    return;
  }
  plusAt(y, S.hoverPrice);
}
// The + and its tag at row y of the price pane (kept inside it at its top and bottom; below the panes above it), for
// that price.
function plusAt(y, price) {
  const b = $('#ax-plus'), tag = $('#ax-plus-px'), text = px(snap(price)), o = chart.options();
  b.dataset.price = price;
  b.hidden = tag.hidden = false;
  if (tag.textContent !== text) tag.textContent = text;
  const k = plusLook(tag, text, o), pane = ppSize(), bw = b.offsetWidth, bh = b.offsetHeight, half = Math.max(k.h, bh) / 2, y0 = ppTop();
  const mid = Math.min(Math.max(y, half), pane.height - half), d = k.dpr;
  // the label's rows, as the library rounds them to device pixels; within the pane
  const top = Math.min(Math.max(Math.floor(Math.round(mid * d) - Math.floor(d / 2) + Math.max(1, Math.floor(d)) / 2 - k.h * d / 2) / d, 0), pane.height - k.h);
  // on the axis; wider than it (a narrow one): over the plot's edge, with the + left of it
  const left = Math.min(pane.width + chart.priceScale('left').width(), $('#chart').clientWidth - k.w);
  Object.assign(tag.style, { left: `${left}px`, top: `${y0 + top}px`, width: `${k.w}px` });
  b.style.left = `${left - bw - 1}px`;
  b.style.top = `${y0 + top + k.h / 2 - bh / 2}px`;
  plusY = y;
  plusSize = plusSizeNow();
  plusLabel(Math.abs(plusLineY(y, o) - (top + k.h / 2)) >= k.h);   // the chart's own label: not on the tag's row
  if (!plusRaf) plusRaf = requestAnimationFrame(plusWatch);
}
// The row of the chart's crosshair line for one at row y: y, or in magnet mode the open, high, low or close nearest
// it of the bar it is on (of the series on the price pane's own scales), as the library picks it.
function plusLineY(y, o) {
  const M = L.CrosshairMode, mode = o.crosshair.mode;
  if ((mode !== M.Magnet && mode !== M.MagnetOHLC) || plusBar == null) return y;
  let at = y, best = Infinity;
  for (const s of chart.panes()[pp()].getSeries()) {
    const so = s.options();
    if (!so.visible || !['left', 'right', undefined].includes(so.priceScaleId)) continue;   // not on an overlay scale
    const v = s.dataByIndex(plusBar);
    for (const f of mode === M.Magnet ? ['close', 'value'] : ['open', 'high', 'low', 'close', 'value']) {
      const c = v?.[f] == null ? null : s.priceToCoordinate(v[f]);
      if (c != null && Math.abs(c - y) < best) { best = Math.abs(c - y); at = c; }
    }
  }
  return at;
}
// The pane, the axes, the screen's pixels and the font the + was placed for (a change places it again).
const plusSizeNow = () => { const p = ppSize(); return `${p.width} ${p.height} ${ppTop()} ${chart.priceScale('left').width()} ${devicePixelRatio} ${S.cs.fontSize}`; };
// The price scale moved under the + (a new high or low, the axis dragged or wheeled, replay playing): with the pointer
// on the chart, the + or its tag, they stay (under it) and take the price that row has now; with its menu open, or in
// the moment it stays after the pointer or a finger leaves, they keep their price (the menu's, the one picked) and go
// to its row. Either way the held line goes with them. again: placed again even if nothing moved.
function plusCheck(again = false) {
  const b = $('#ax-plus');
  if (b.hidden || plusY == null) return;
  const price = Number(b.dataset.price), y = candles.priceToCoordinate(price), moved = y == null || Math.abs(y - plusY) >= 1;
  if (!moved && !again && plusSizeNow() === plusSize) return;
  if (!moved) plusAt(plusY, price);
  else if (ctxBeside || S.hoverPrice == null) { if (y == null) return; plusAt(y, price); }
  else {
    const now = candles.coordinateToPrice(plusY);
    if (now == null) return;
    plusAt(plusY, now);
    S.hoverPrice = now;   // the pointer's price (Alt+A, Alt+H), as the tag says
  }
  if (moved && S.plusXhair) chart.setCrosshairPosition(Number(b.dataset.price), plusT, candles);
}
function plusWatch() {   // each frame while the + is up
  plusRaf = $('#ax-plus').hidden ? 0 : requestAnimationFrame(plusWatch);
  plusCheck();
}
// The tag's look is the chart's crosshair price label's, as the library draws it: the layout's font and size, the
// horizontal line's label color (opaque) with black or white text by its brightness, 4.5/12 of the font size above and
// below the text, a 5 px tick and 5/12 of the font size before it, 1 px and 5/12 after (the text's width measured with
// its digits as 0s, as the library does, so the width does not jump about), in whole device pixels.
let plusLookKey = '', plusLookOf = null, plusMeasure = null;
function plusLook(tag, text, o = chart.options()) {
  const fs = o.layout.fontSize, font = `${fs}px ${o.layout.fontFamily}`;
  const bg = o.crosshair.horzLine.labelBackgroundColor, dpr = window.devicePixelRatio || 1, key = `${font}|${bg}|${dpr}`;
  if (key !== plusLookKey) {
    plusLookKey = key;
    tag.style.backgroundColor = '';
    tag.style.backgroundColor = bg;
    const [r = 0, g = 0, b = 0] = (getComputedStyle(tag).backgroundColor.match(/[\d.]+/g) || []).map(Number);
    let h = Math.round(fs * 1.75 * dpr);
    if (h % 2 !== Math.max(1, Math.floor(dpr)) % 2) h += 1;
    plusLookOf = { dpr, fs, h: h / dpr };
    Object.assign(tag.style, { backgroundColor: `rgb(${r}, ${g}, ${b})`, color: 0.199 * r + 0.687 * g + 0.114 * b > 160 ? 'black' : 'white',
      font, height: `${h / dpr}px`, lineHeight: `${h / dpr}px`, paddingLeft: `${5 + fs * 5 / 12}px` });
    plusMeasure ||= document.createElement('canvas').getContext('2d');
    plusMeasure.font = font;
  }
  const { dpr: d, fs: f } = plusLookOf;
  return { ...plusLookOf, w: Math.round((1 + f * 10 / 12 + Math.ceil(plusMeasure.measureText(text.replace(/[1-9]/g, '0')).width) + 5) * d) / d };
}
// The chart's own crosshair price label: off while the tag would cover it (on: the setting it had).
function plusLabel(on) {
  if (on === (plusLabelWas === null)) return;
  if (on) { chart.applyOptions({ crosshair: { horzLine: { labelVisible: plusLabelWas } } }); plusLabelWas = null; }
  else { plusLabelWas = chart.options().crosshair.horzLine.labelVisible; chart.applyOptions({ crosshair: { horzLine: { labelVisible: false } } }); }
}
function plusOff() {
  clearTimeout(plusHide);
  cancelAnimationFrame(plusRaf);
  plusRaf = 0;
  $('#ax-plus').hidden = $('#ax-plus-px').hidden = true;
  plusOnTag = false;
  plusY = null;
  plusLabel(true);
  S.hoverPrice = null;   // the pointer is off the chart (its price there, or the one held for the +, gone with it)
  plusXhairOff();
}
// The + goes in a moment, unless the pointer is on it or its tag, or its menu is open, by then.
function plusLater(ms) {
  clearTimeout(plusHide);
  plusHide = setTimeout(() => { if (!plusOver && !plusOnTag && !ctxBeside) plusOff(); }, ms);
}
$('#ax-plus').onclick = (e) => {   // the menu beside the + and its tag, not over them
  const b = e.currentTarget, r = b.getBoundingClientRect(), t = $('#ax-plus-px').hidden ? r : $('#ax-plus-px').getBoundingClientRect();
  openCtx(r.left, r.top, Number(b.dataset.price), { left: Math.min(r.left, t.left), top: Math.min(r.top, t.top), right: Math.max(r.right, t.right), bottom: Math.max(r.bottom, t.bottom) });
  if (e.detail) b.blur();   // clicked or tapped (not Enter or Space): no focus ring left on it once the menu goes
};
// Over the + (or its tag, past it on the axis) the pointer has left the chart, which takes its crosshair away: the
// crosshair is held at the +'s price (on the bar it was last over) while the pointer is on them or its menu is open,
// so the line stays.
function plusHold() {
  const b = $('#ax-plus');
  if (!S.bars.length || b.hidden) return;
  if (!S.plusXhair) plusT = S.hoverTime ?? timeOf(S.bars[S.bars.length - 1]);
  clearTimeout(plusHide);
  S.plusXhair = true;
  requestAnimationFrame(() => {   // after the chart's own mouseleave, which takes its crosshair away
    if (S.plusXhair && (plusOver || plusOnTag || ctxBeside)) plusHoldNow();
  });
}
function plusHoldNow() {   // the crosshair at the +'s price now (its price is the hover price)
  const b = $('#ax-plus');
  if (!S.bars.length || b.hidden) return;
  plusT ??= S.hoverTime ?? timeOf(S.bars[S.bars.length - 1]);
  S.plusXhair = true;
  S.hoverPrice = Number(b.dataset.price);
  chart.setCrosshairPosition(S.hoverPrice, plusT, candles);
}
function plusXhairOff() { if (S.plusXhair) { S.plusXhair = false; plusT = null; chart.clearCrosshairPosition(); } }
function plusLeft() {   // off the + and its tag: the hold ends (its menu open: when it closes) and the + goes in a moment
  if (plusOver || plusOnTag || ctxBeside) return;
  plusXhairOff();
  plusLater(400);
}
const plusTagAt = (x, y) => {   // the pointer on the tag
  const t = $('#ax-plus-px');
  if (t.hidden) return false;
  const r = t.getBoundingClientRect();
  return x >= r.left && x < r.right && y >= r.top && y < r.bottom;
};
function plusTagHover(on) {
  if (on === plusOnTag) return;
  plusOnTag = on;
  if (on) plusHold(); else plusLeft();
}
$('#ax-plus').addEventListener('pointerenter', (e) => {
  if (e.pointerType !== 'mouse') return;
  plusOver = true;
  plusHold();
});
$('#ax-plus').addEventListener('pointerleave', (e) => {
  if (!plusOver) return;
  plusOver = false;
  plusOnTag = plusTagAt(e.clientX, e.clientY);
  plusLeft();
});
// The tag lets the pointer through to the price axis (its drag, wheel and menu); the pointer on it keeps the +.
$('#chart').addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') plusTagHover(plusTagAt(e.clientX, e.clientY)); }, true);
$('#chart').addEventListener('pointerleave', (e) => { if (e.relatedTarget !== $('#ax-plus')) plusTagHover(false); });

// ---- alert lines: the current symbol's active price alerts, dashed, with a bell label and an axis tag. Drag one
// to move the alert (it re-arms); click it to edit. -------------------------------------------------------------
let alDrag = null;   // { a, key: 'price' | 'price2', x0, y0, p, moved, touch }
function alertLevels() {
  const out = [];
  for (const a of S.alerts) {
    if (a.kind !== 'price' || !a.enabled || a.symbol !== S.symbol) continue;
    for (const key of a.params.price2 != null ? ['price', 'price2'] : ['price']) {
      const dragged = alDrag && alDrag.a.id === a.id && alDrag.key === key && alDrag.p != null;
      out.push({ a, key, p: dragged ? alDrag.p : a.params[key] });
    }
  }
  return out;
}
function paintAlertLines(ctx, size) {
  const lv = alertLevels(), Y = (p) => candles.priceToCoordinate(p);
  ctx.save();
  ctx.strokeStyle = ctx.fillStyle = C.accent;
  ctx.globalAlpha = 0.07;
  for (const l of lv) {   // a channel's inside, faintly
    if (l.key !== 'price2') continue;
    const y1 = Y(l.p), y2 = Y(lv.find((o) => o.a === l.a && o.key === 'price').p);
    if (y1 != null && y2 != null) ctx.fillRect(0, Math.min(y1, y2), size.width, Math.abs(y2 - y1));
  }
  ctx.font = '11px -apple-system, "Segoe UI", system-ui, sans-serif';
  ctx.textBaseline = 'middle';
  for (const l of lv) {
    const y = Y(l.p);
    if (y == null) continue;
    const yy = Math.round(y) + 0.5, chan = l.a.params.price2 != null;
    ctx.globalAlpha = alDrag?.a.id === l.a.id ? 1 : 0.85;
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(size.width, yy); ctx.stroke();
    if (chan && l.key === 'price') continue;   // one label, on a channel's upper edge
    const note = l.a.note.length > 24 ? `${l.a.note.slice(0, 23)}…` : l.a.note;
    const text = `🔔 ${OPS[l.a.params.direction] || ''}${note ? ` · ${note}` : ''}`, w = ctx.measureText(text).width + 10;
    const x = Math.max(4, size.width - w - 30);
    ctx.globalAlpha = 1;
    ctx.beginPath(); ctx.roundRect(x, yy - 8, w, 16, 3); ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, x + 5, yy);
    ctx.fillStyle = C.accent;
  }
  ctx.restore();
}
class AlertLinePrimitive {
  constructor() {
    this.p = null;
    this.views = [{ zOrder: () => 'top', renderer: () => (this.p ? { draw: (t) => t.useMediaCoordinateSpace((s) => paintAlertLines(s.context, s.mediaSize)) } : null) }];
  }
  attached(p) { this.p = p; }
  detached() { this.p = null; axisStack.drop(this); }
  paneViews() { return this.views; }
  priceAxisViews() {
    return axisStack.views(this, alertLevels().map((l) => ({ coordinate: () => candles.priceToCoordinate(l.p) ?? -100, text: () => px(l.p),
      textColor: () => '#ffffff', backColor: () => C.accent, visible: () => candles.priceToCoordinate(l.p) != null })));
  }
  update() { if (this.p) this.p.requestUpdate(); }
}
const alertPrim = new AlertLinePrimitive();
candles.attachPrimitive(alertPrim);

let alLockSaved = null;
function alLock(on) {   // the chart must not pan or scale under a dragged line
  if (on && !alLockSaved) {
    const o = chart.options();   // the library's own object, changed in place by the lock: keep a copy
    alLockSaved = structuredClone({ handleScroll: o.handleScroll, handleScale: o.handleScale });
    chart.applyOptions({ handleScroll: false, handleScale: false });
  } else if (!on && alLockSaved) {
    chart.applyOptions(alLockSaved);
    alLockSaved = null;
  }
}
// The alert line under the pointer, while no drawing tool or chart pick is in use.
function alHit(e) {
  const D = drawings.state;
  if (D.tool !== 'select' || D.creating || (D.measure && !D.measure.done) || S.placing || S.anchoring || S.replayPick) return null;
  const r = $('#chart').getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - ppTop();   // (the price pane's rows)
  if (x < 0 || y < 0 || x > r.width || y > ppSize().height) return null;
  const tol = e.pointerType === 'mouse' ? 5 : 12;
  let best = null;
  for (const l of alertLevels()) {
    const ly = candles.priceToCoordinate(l.p), d = ly == null ? Infinity : Math.abs(ly - y);
    if (d <= tol && (!best || d < best.d)) best = { ...l, d, y };
  }
  return best;
}
// Capture on the wrapper: it runs before the drawings' and the chart's own handlers, and stops them.
$('#chart-wrap').addEventListener('pointerdown', (e) => {
  if (e.button > 0 || e.shiftKey || e.altKey || !e.target.closest('#chart')) return;
  const h = alHit(e);
  if (!h) return;
  e.preventDefault();
  e.stopPropagation();
  // A finger: the chart is held only once it moves up or down (sideways it pans, as it would off the line); a mouse
  // holds it at once.
  const touch = e.pointerType !== 'mouse';
  if (!touch) alLock(true);
  alDrag = { a: h.a, key: h.key, x0: e.clientX, y0: h.y, p: null, moved: false, touch, t0: performance.now() };
}, true);
window.addEventListener('pointermove', (e) => {
  if (!alDrag) {
    if (e.pointerType === 'mouse' && !e.buttons) $('#chart-wrap').classList.toggle('al-hover', !!alHit(e));
    return;
  }
  const y = e.clientY - $('#chart').getBoundingClientRect().top - ppTop(), dx = Math.abs(e.clientX - alDrag.x0), dy = Math.abs(y - alDrag.y0);
  if (!alDrag.moved) {
    if (alDrag.touch && dx >= 3 && dx > dy) { alDrag = null; return; }   // sideways: the chart's pan, not the line's
    if (dy < 3) return;
    alLock(true);
  }
  alDrag.moved = true;
  const p = candles.coordinateToPrice(Math.max(0, Math.min(ppSize().height, y)));
  if (p != null) { alDrag.p = snap(p); alertPrim.update(); }
}, true);
window.addEventListener('pointerup', () => {
  const g = alDrag;
  if (!g) return;
  alDrag = null;
  alLock(false);
  // a tap opens it; a finger held still (a long press, the crosshair's elsewhere) does not
  const tap = !g.moved && !(g.touch && performance.now() - g.t0 > 400);
  if (!g.moved || g.p == null || g.p === g.a.params[g.key]) { alertPrim.update(); if (tap) openAlertDialog({ alert: g.a }); return; }
  const old = g.a.params;
  g.a.params = { ...old, [g.key]: g.p };   // drawn at the new price until the server's list arrives
  alertPrim.update();
  api('PATCH', `/api/alerts/${g.a.id}`, { [g.key]: g.p, ...(g.a.symbol === S.symbol && chartOwnIbkr() ? { ibkr: true } : {}) })
    .then(() => toast(`Alert moved to ${px(g.p)}`))
    .catch((err) => { g.a.params = old; alertPrim.update(); fail(err); });
}, true);
window.addEventListener('pointercancel', () => { if (alDrag) { alDrag = null; alLock(false); alertPrim.update(); } }, true);

function renderEvents() {
  $('#event-list').replaceChildren(...S.events.slice(0, 30).map((ev) => {
    const li = document.createElement('li');
    const t = document.createElement('time');
    t.textContent = ax.full.format(ev.ts) + (ev.delivered ? ` · sent ${ev.delivered}` : '');
    const m = document.createElement('span');
    m.textContent = ev.message;
    li.append(t, m);
    if (ev.note) {   // where it went and why (Interactive Brokers data: app notifications and private Discord), or why not
      const n = document.createElement('small');
      n.className = 'ev-note';
      n.textContent = ev.note;
      li.append(n);
    }
    return li;
  }));
}

// The watchlist/alerts panel folds away (a strip on the side); a tab opens it again. On a phone, as TradingView's app,
// it is one page at a time: the chart (the panel folded to its bar at the bottom) or a panel's page, full screen.
// A chart of a layout has no panel, so it is never a panel's page: in a frame narrower than a phone's 760 px the
// phone's page rules (style.css) would hide its chart and header.
const phoneLayout = () => window.innerWidth < 760 && TK_CELL === null && !TK_MULTI;
const sideKey = () => (phoneLayout() ? 'sideOpenPhone' : 'sideOpen');
function setSide(open) {
  const page = open && TK_CELL === null;
  $('main').classList.toggle('side-off', !page);
  document.body.classList.toggle('side-page', page);
  const t = $('#side-toggle');
  t.textContent = open ? '⇥' : '⇤';
  t.title = open ? 'Hide the panel' : 'Show the panel';
  t.setAttribute('aria-expanded', String(open));
  local.set(sideKey(), open ? '1' : '0');
  pageUi();
}
// The phone bar's More: the pages that don't fit (Tape, Journal, Calendar), lit while one of them is open.
function pageUi() {
  const on = !$('main').classList.contains('side-off') && $('.tabs .pg-extra.on');
  $('.tabs .pg-more').classList.toggle('on', !!on);
  $('.tabs .pg-more').textContent = on ? `${on.textContent.trim()} ▴` : 'More';
}
// A phone opens on the chart, not on the page it was left on (whose chart, built with no width, came up squeezed);
// turned, each layout comes back to the page it had before.
if (TK_CELL === null && !TK_MULTI) local.set('sideOpenPhone', '0');
setSide(local.get(sideKey(), phoneLayout() ? '0' : '1') === '1');
{
  let wasPhone = phoneLayout();   // turned (landscape is wider): that layout's own page
  window.addEventListener('resize', () => { if (phoneLayout() !== wasPhone) { wasPhone = phoneLayout(); setSide(local.get(sideKey(), wasPhone ? '0' : '1') === '1'); } });
}
$('.tabs .pg-chart').onclick = () => { setSide(false); tapeSync(); };
$('.tabs .pg-more').onclick = (e) => {
  const r = e.currentTarget.getBoundingClientRect();
  showMenu(r.left, r.top, [...document.querySelectorAll('.tabs .pg-extra')].map((b) => ({ label: b.textContent.trim(), check: b.classList.contains('on') && !$('main').classList.contains('side-off'), fn: () => b.click() })));
};
// The panel's size: its width beside the chart, or on a phone its height under it. Dragged at its edge, kept per device.
function sideSize(px) {
  const phone = window.innerWidth < 760, main = $('main').getBoundingClientRect();
  const key = phone ? 'sideH' : 'sideW', prop = phone ? '--side-h' : '--side-w';
  if (px === undefined) px = Number(local.get(key, '')) || null;
  if (px == null) { document.documentElement.style.removeProperty(prop); return; }
  const v = phone ? Math.round(Math.min(Math.max(px, 120), main.height - 160)) : Math.round(Math.min(Math.max(px, 220), Math.min(900, window.innerWidth - 360)));
  document.documentElement.style.setProperty(prop, `${v}px`);
  return v;
}
sideSize();
{
  const grip = $('#side-grip');
  grip.onpointerdown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const phone = window.innerWidth < 760, main = $('main').getBoundingClientRect(), pid = e.pointerId;
    grip.classList.add('drag');
    document.body.classList.add('resizing');
    let v = null;
    const move = (ev) => { if (ev.pointerId === pid) v = sideSize(phone ? main.bottom - ev.clientY : main.right - ev.clientX); };
    const end = (ev) => {
      if (ev.pointerId !== pid) return;
      document.removeEventListener('pointermove', move);
      document.removeEventListener('pointerup', end);
      document.removeEventListener('pointercancel', end);
      grip.classList.remove('drag');
      document.body.classList.remove('resizing');
      if (v != null) local.set(phone ? 'sideH' : 'sideW', String(v));
    };
    document.addEventListener('pointermove', move);
    document.addEventListener('pointerup', end);
    document.addEventListener('pointercancel', end);
  };
  grip.ondblclick = () => { local.set(window.innerWidth < 760 ? 'sideH' : 'sideW', ''); sideSize(); };
  grip.onkeydown = (e) => {   // arrows: 20 px a press
    const phone = window.innerWidth < 760, d = { ArrowLeft: 20, ArrowRight: -20, ArrowUp: 20, ArrowDown: -20 }[e.key];
    if (!d) return;
    e.preventDefault();
    const r = $('#side').getBoundingClientRect(), v = sideSize((phone ? r.height : r.width) + d);
    local.set(phone ? 'sideH' : 'sideW', String(v));
  };
  window.addEventListener('resize', () => sideSize());
}
$('#side-toggle').onclick = () => { setSide($('main').classList.contains('side-off')); tapeSync(); if (tapeOpen()) tapeLoad(); if (typeof journalLoad === 'function' && journalOpen()) journalLoad(); };   // shown: fills heard while hidden
document.querySelectorAll('.tabs button[data-tab]').forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll('.tabs button[data-tab]').forEach((x) => x.classList.toggle('on', x === b));
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.id === `tab-${b.dataset.tab}`));
    setSide(true);
    pageUi();
    if (typeof tapeSync === 'function') { tapeSync(); if (b.dataset.tab === 'tape') tapeLoad(); if (b.dataset.tab === 'journal' && typeof journalLoad === 'function') journalLoad(); }
    if (b.dataset.tab === 'calendar' && typeof calLoad === 'function') calLoad();
  };
});

let toastTimer;
// An alert you set (price, line, indicator, study) stays on screen until OK, as TradingView's; the Toolkit's and the
// gap alerts, which can come in runs, are a toast.
function firedShow(ev) {
  const li = document.createElement('li'), list = $('#fired-list');
  li.textContent = `${ax.hm.format(ev.ts)}  ${ev.message}`;
  list.prepend(li);
  while (list.children.length > 8) list.lastChild.remove();
  $('#fired').hidden = false;
}
$('#fired-ok').onclick = () => { $('#fired').hidden = true; $('#fired-list').replaceChildren(); };
function toast(msg, ms = 4000) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), ms);
}
// ---- a newer version on GitHub: a small card with the newest changes and how to take it, until Later or Got it. Not
// modal: the chart works beside it, and it never takes the focus (a screen reader hears it said, and Alt+U goes to it).
// Where: in the side panel's column while the panel shows beside the chart (it covers none of the chart); else over
// the chart at the bottom right (a phone: from its left gutter), short of the chart's price axis (updPlace), and
// shorter there: 3 titles (a phone 2). Under 520 px tall, a phone under 360 px wide, or a layout's chart too narrow,
// the count alone (All changes lists them). Got it: not again for this version, on this device ('updateSeen', the key
// the 9-second note before it kept: a device that saw that note for this version sees nothing). Later: back in 24
// hours, or at once for a newer version ('updateLater': the version and when). Either holds for the page even where
// the browser keeps no site data (updMem). In a layout the page around the charts shows it, once; the charts in its
// frames never do. The server's texts (commit titles from GitHub) are set as text.
const UPD_LATER_MS = 24 * 3600e3, UPD_SHOWN = 5;
let updNow = null, updTimer = 0, updFrom = null, updSaid = '';
const updMem = {};   // this page's own Later and Got it, ahead of storage: storage that won't save can't bring it back
const updGet = (k, d) => updMem[k] ?? local.get(k, d);
const updSet = (k, v) => { updMem[k] = v; local.set(k, v); };
// The window's size as the style sheet and the card's fixed place take it (its media queries; the page's width): not
// innerWidth, which a phone's browser still gives as the width before it was turned while it zooms to the new one.
const updShort = window.matchMedia?.('(max-height: 520px)'), updPhone = window.matchMedia?.('(max-width: 600px)'), updOver = window.matchMedia?.('(max-width: 760px)');
function updRoom() {   // where it goes (the side panel's column, or over the chart) and how many titles it has room for
  const side = !updOver?.matches && !$('main').classList.contains('side-off');
  const titles = side ? UPD_SHOWN : updSlim ? 0 : updPhone?.matches ? (document.documentElement.clientWidth < 360 ? 0 : 2) : 3;
  return { side, titles: updShort?.matches ? 0 : titles };
}
// Over the chart it stops short of the chart's price axis, so the prices, the live price's label and its bar
// countdown are never under it: its right edge 8 px left of the axis. Its left edge: a phone's (600 px wide or less)
// 16 px in from the screen's (style.css); else 360 px wide at most, and not past the left edge of the chart's plot
// (the drawing tools' column), unless that leaves under 240 px. In a layout never past the left edge of the chart it
// is over either (8 px in): the next chart's axis ends there; a card narrower than 240 px for that (a layout's narrow
// charts) gives the count alone (updSlim). The axis as the chart draws it (wider for NQ's 25000.00 than ES's
// 6896.25, in log or %), measured again whenever it can change (updAxisMoved): no chart drawn, or none on the screen
// (a phone's panel page), a usual axis' width is kept clear. In a layout each chart tells the page around the charts
// where its axis is (updAxisSay), and the card stops short of those of the charts it is over.
const UPD_GAP = 8, UPD_W = 360, UPD_MIN = 240, UPD_AXIS = 72;
let updSlim = false, updAgain = false;   // placed narrower than UPD_MIN: the count alone; shown again for that, once
// m: { plot, axis, edge, left }, page x's of the chart's plot's left edge, its price axis' left edge (null: not
// measured), its right edge (null: the window's) and, in a layout, its own left edge (the card's never past it). Back:
// { right, width } in px, the card's right from the window's right edge, and its width (null on a phone: from its
// left gutter).
function updPlaceAt(m, vw, phone) {
  const axis = Number.isFinite(m?.axis) ? m.axis : (Number.isFinite(m?.edge) ? m.edge : vw) - UPD_AXIS;
  const r = Math.floor(Math.min(vw, axis) - UPD_GAP);   // the card's right edge
  const lim = Number.isFinite(m?.left) ? m.left + UPD_GAP : 16;   // its left edge never past this
  if (phone) return { right: vw - r, width: null };
  const room = r - ((Number.isFinite(m?.plot) ? m.plot : 0) + UPD_GAP);
  return { right: vw - r, width: Math.max(0, Math.min(Math.floor(r - lim), Math.max(UPD_MIN, Math.min(UPD_W, Math.floor(room))))) };
}
function updAxisHere() {   // this page's chart, as updPlaceAt takes it
  const c = $('#chart').getBoundingClientRect();
  if (!(c.width > 0)) { const r = $('main').getBoundingClientRect(); return { plot: r.left, axis: null, edge: r.width > 0 ? r.right : null }; }   // not on the screen
  const el = chart.chartElement().getBoundingClientRect(), w = chart.priceScale('right').width();
  // the chart's own size (it can be a pixel under its box's) until it takes its box's new one (subscribeSizeChange):
  // the smaller, so a card placed meanwhile is not put over the axis (a window widened moves the card, anchored to its
  // right, with it at once: the chart redraws its axis there a frame later)
  return { plot: c.left + chart.priceScale('left').width(), axis: w > 0 && el.width > 0 ? Math.min(el.right, c.right) - w : null, edge: c.right };
}
// a layout: each chart's frame window → { axis, plot } it said (px in from its right, its left edge); a frame gone, its
// entry with it
const updFrames = new WeakMap();
function updAxisGrid(top, bottom) {   // a layout's: the charts of the right-hand column the card is over (top to bottom)
  const fs = [...document.querySelectorAll('#grid iframe')].map((f) => ({ f, r: f.getBoundingClientRect() })).filter((x) => x.r.width > 0);
  if (!fs.length) return null;
  const right = Math.max(...fs.map((x) => x.r.right)), col = fs.filter((x) => x.r.right >= right - 2);
  const under = col.filter((x) => x.r.bottom > top && x.r.top < bottom);
  let axis = Infinity, plot = -Infinity, left = -Infinity;
  for (const { f, r } of under.length ? under : col.slice(-1)) {
    const d = updFrames.get(f.contentWindow);
    axis = Math.min(axis, r.right - (Number.isFinite(d?.axis) ? d.axis : UPD_AXIS));
    plot = Math.max(plot, r.left + (Number.isFinite(d?.plot) ? d.plot : 0));
    left = Math.max(left, r.left);
  }
  return { plot, axis, edge: right, left };
}
function updPlace() {   // where it is over the chart, as the chart is now; nothing said, nothing redrawn
  const box = $('#upd');
  if (box.hidden || box.classList.contains('side')) return;
  // a layout keeps its charts side by side on a narrow window too: its card stops at the chart it is over, not a phone's
  const vw = document.documentElement.clientWidth, phone = !TK_MULTI && !!updPhone?.matches;
  const over = () => { const b = box.getBoundingClientRect(); return TK_MULTI ? updAxisGrid(b.top, b.bottom) : updAxisHere(); };
  let m = over(), p;
  for (let i = 0; ; i++) {
    p = updPlaceAt(m, vw, phone);
    box.style.setProperty('--upd-r', `${p.right}px`);
    if (p.width === null) box.style.removeProperty('--upd-w'); else box.style.setProperty('--upd-w', `${p.width}px`);
    if (!TK_MULTI || i) break;
    // narrower is taller: over another chart of the layout now? Placed again for that one, once (never back and forth)
    const now = over();
    if (JSON.stringify(now) === JSON.stringify(m)) break;
    m = now;
  }
  const slim = p.width !== null && p.width < UPD_MIN;
  if (slim === updSlim) return;
  updSlim = slim;   // the titles, or the count alone: shown again for that (not said again), once
  if (updAgain || !updNow) return;
  updAgain = true;
  try { updShow(updNow); } finally { updAgain = false; }
}
let updAxisWas = '';
function updAxisSay() {   // a chart of a layout: where its axis is, to the page around the charts, when that changed
  const m = updAxisHere(), w = window.innerWidth;
  const v = { axis: m.axis === null ? null : w - m.axis, plot: m.plot, w, h: window.innerHeight };
  const k = JSON.stringify(v);
  if (k === updAxisWas || !(w > 0)) return;
  updAxisWas = k;
  window.parent.postMessage({ tk: true, type: 'axis', ...v }, location.origin);
}
const updAxisMoved = () => { if (TK_CELL !== null) updAxisSay(); else updPlace(); };
function updAxisHeard(e) {   // the page around a layout's charts: a chart's word on its axis (updAxisSay), from one in #grid only
  const d = e.data;
  if (e.origin !== location.origin || !d?.tk || d.type !== 'axis' || ![...document.querySelectorAll('#grid iframe')].some((f) => f.contentWindow === e.source)) return;
  updFrames.set(e.source, { axis: Number.isFinite(d.axis) ? d.axis : null, plot: Number.isFinite(d.plot) ? d.plot : null });
  updPlace();
}
function updateNote(u) {   // the hello's update, or an 'update' broadcast: { behind, latest, changes }
  updNow = u?.behind > 0 && u.latest ? { behind: Number(u.behind), latest: String(u.latest), changes: Array.isArray(u.changes) ? u.changes : [] } : null;
  updCheck();
}
function updLater() {   // the version Later put off, and when: { v, at }, or null
  try { const l = JSON.parse(updGet('updateLater', 'null')); return l && typeof l.v === 'string' && Number.isFinite(l.at) ? l : null; } catch { return null; }
}
function updWait(u, now = Date.now()) {   // ms until the card shows: 0 at once, Infinity never (none, or Got it on this one)
  if (!u || updGet('updateSeen') === u.latest) return Infinity;
  const l = updLater();
  return l?.v === u.latest ? Math.min(UPD_LATER_MS, Math.max(0, l.at + UPD_LATER_MS - now)) : 0;
}
function updCheck() {   // shown or not, as it stands now (also on a timer: Later's 24 hours with the page left open)
  if (TK_CELL !== null) return;   // a chart of a layout: the page around the charts shows it
  clearTimeout(updTimer);
  const wait = updWait(updNow);
  if (wait <= 0) { updShow(updNow); return; }
  updHide();
  if (Number.isFinite(wait)) updTimer = setTimeout(updCheck, wait + 1000);
}
function updShow(u) {   // also again as the room changes (updFit): said once
  const box = $('#upd'), n = u.behind, room = updRoom();
  // no more titles than the count (the server's numbers disagreeing), each cut by characters, not halves of an emoji
  const shown = u.changes.slice(0, Math.min(n, room.titles)).map((c) => Array.from(String(c)).slice(0, 120).join(''));
  box.classList.toggle('side', room.side);
  box.style.setProperty('--upd-top', `${Math.round($('main').getBoundingClientRect().top) + 8}px`);   // its top stays under the header
  $('#upd-count').textContent = `${n} change${n === 1 ? '' : 's'}${shown.length ? ':' : '.'}`;
  $('#upd-list').replaceChildren(...shown.map((t) => {
    const li = document.createElement('li'), span = document.createElement('span');
    span.textContent = t;
    li.title = t;   // all of a title cut to its line
    li.append(span);
    return li;
  }));
  $('#upd-list').hidden = !shown.length;
  $('#upd-more').textContent = `and ${n - shown.length} more`;
  $('#upd-more').hidden = !shown.length || n <= shown.length;
  $('#upd-app').textContent = `${brand.name} Charts`;
  box.hidden = false;
  updPlace();   // up first: its height tells which charts of a layout it is over
  document.body.classList.add('upd-on');
  if (updSaid === u.latest) return;   // said already (a reconnect's hello, the room changed)
  updSaid = u.latest;
  // said once it is up (a live region heard a moment after it changes): the focus stays where it is
  setTimeout(() => { if (!box.hidden) $('#upd-say').textContent = `Update available: ${n} change${n === 1 ? '' : 's'}, in a card at the bottom of the page. Alt+U goes to it.`; }, 400);
}
function updHide(byKey = false) {
  const box = $('#upd');
  if (box.hidden) return;
  const had = box.contains(document.activeElement);
  box.hidden = true;
  document.body.classList.remove('upd-on');
  $('#upd-say').textContent = '';
  updSaid = '';
  if (!had) return;
  // closed from the keyboard: the focus back where it came from; by a click or tap, let go (a box focused again would
  // bring a phone's keyboard up)
  if (byKey && updFrom?.isConnected && updFrom.focus && !updFrom.closest?.('[hidden]')) updFrom.focus({ preventScroll: true }); else document.activeElement?.blur();
}
function updClose(later, byKey = false) {
  if (updNow && later) updSet('updateLater', JSON.stringify({ v: updNow.latest, at: Date.now() }));
  else if (updNow) updSet('updateSeen', updNow.latest);
  updHide(byKey);
  updCheck();   // Later: its timer
}
function updReach() {   // Alt+U: the focus to the card's Got it (Esc takes it back as Later); not from under a dialog
  const box = $('#upd');
  if (box.hidden || document.querySelector('.modal:not([hidden])') || getComputedStyle(box).visibility === 'hidden') return;
  const from = document.activeElement;
  $('#upd-ok').focus();
  updFrom = from;   // a chart of a layout: its frame
}
$('#upd-later').onclick = (e) => updClose(true, e.detail === 0);   // detail 0: Enter or Space
$('#upd-ok').onclick = (e) => updClose(false, e.detail === 0);
$('#upd-all').onclick = async () => {   // Connections, at its Updates card (App opened for it, not kept open), the focus there
  await cnOpen();
  const card = $('#cn-list .cn-card[data-id="updates"]');
  if (!card || $('#cn-dlg').hidden) return;
  card.closest('details').open = true;
  card.scrollIntoView({ block: 'nearest' });
  card.tabIndex = -1;
  card.focus({ preventScroll: true });
};
$('#upd').addEventListener('focusin', (e) => { if (!$('#upd').contains(e.relatedTarget)) updFrom = e.relatedTarget; });
$('#upd').addEventListener('keydown', (e) => {   // keys here are not chart shortcuts; Esc is Later
  if (document.querySelector('.modal:not([hidden])')) return;   // a dialog over it (All changes' Connections): its Esc
  if (e.key === 'Escape' && document.querySelector('.menu:not([hidden]), #tf-menu:not([hidden]), #ctx:not([hidden]), #quick:not([hidden])')) return;   // a menu's first
  e.stopPropagation();
  if (e.key === 'Escape') { e.preventDefault(); updClose(true, true); }
});
document.addEventListener('keydown', (e) => {   // Alt+U (a Mac: Option+U), also from a chart of a layout: to the page's card
  if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.code !== 'KeyU' || e.target.closest?.('input, textarea, select, [contenteditable]')) return;
  e.preventDefault();
  if (TK_CELL !== null) window.parent.postMessage({ tk: true, type: 'updReach' }, location.origin); else updReach();
});
if (TK_MULTI) window.addEventListener('message', (e) => { if (e.origin === location.origin && e.data?.tk && e.data.type === 'updReach') updReach(); });
// the room it has: the window resized or turned, the side panel shown or hidden
const updFit = () => { if (updNow && !$('#upd').hidden) updShow(updNow); };
window.addEventListener('resize', updFit);
new MutationObserver(updFit).observe($('main'), { attributes: true, attributeFilter: ['class'] });
// the price axis moved (updPlace): the chart's size or its axis' width (a symbol's digits, a timeframe, log or %; the
// library tells the time axis' new width, the rest of the chart's), or the fonts its prices are drawn in loaded. A
// chart of a layout tells the page around the charts, also as its frame is resized (a frame only made shorter or
// taller, its time axis' width the same, is told by its resize alone: which charts are under the card changes); that
// page places the card again as each chart says so, and as charts come and go.
chart.timeScale().subscribeSizeChange(updAxisMoved);
document.fonts?.addEventListener?.('loadingdone', updAxisMoved);
if (TK_CELL !== null) window.addEventListener('resize', updAxisMoved);
if (TK_MULTI) {
  window.addEventListener('message', updAxisHeard);
  new MutationObserver(updPlace).observe($('#grid'), { childList: true });
}
// the fired-alert panel shows above it (style.css, body.upd-on): its height
new ResizeObserver(() => document.body.style.setProperty('--upd-h', `${$('#upd').offsetHeight}px`)).observe($('#upd'));
window.addEventListener('storage', (e) => {   // put off or seen in another window: that choice, not this page's
  if (e.key !== 'updateSeen' && e.key !== 'updateLater') return;
  delete updMem[e.key];
  updCheck();
});

// ---- bar replay: the chart leaves the live feed and steps through bars the server builds around a past moment --
const REPLAY_OFF = {};   // a study drawn from later data, switched off while replaying (none now)
// The Tatanka studies replay: their requests carry the replay clock (until) and the server builds them as they stood
// then (the AMT Toolkit on a runner of the replaying chart's own, Daily levels those of the replay's day), asked again
// as the replay steps.
const replayUntil = (q) => { if (S.replay) q.set('until', String(Math.round(S.replay.at))); return q; };
const REPLAY_RID = Math.random().toString(36).slice(2, 12);   // this chart's replay builds on the server (vp_service)
const studyView = () => `${S.symbol} ${S.spec} ${S.rth} ${S.replay ? S.replay.jumps : ''}`;   // an answer is this view's
let replayJumps = 0;   // every replay start and jump, over every replay: an answer asked in one is never another's
// A replay start, jump or exit: the profiles drawn for the view before (live, or another clock) go until the new ones
// come (TPO and Gap Analysis are asked anew, emptied, by subscribe()).
function replayClearStudies() {
  for (const k of vpKeys()) { S.vp[k] = null; vpPrim(k).update(); }
  S.rangeProfile = null;
  rangePrim.update();
}
let replayRange = 0;
function replayStudies() {
  for (const k of vpKeys()) if (S.st[k]) vpRequest(k);   // one at a time each: playing fast, the latest clock next
  if (S.st.right !== 'off' && !replayRange) replayRange = setTimeout(() => { replayRange = 0; fetchRange(); }, 300);
  amtReplayAsk();
  replayLevels();
  drawings.replayed?.();   // the range volume profiles that go on
}
// Daily levels in replay: the levels the chart had at the replay clock (the server's as_of: those kept for that day),
// asked again every 15 minutes of replay and on a jump.
let replayLvBusy = false;
function replayLevels() {
  const r = S.replay;
  if (!r || !S.st.lv || replayLvBusy || (r.lvSym === S.symbol && Math.abs(r.at - r.lvAt) < 15 * 60e3)) return;
  replayLvBusy = true;
  const at = Math.round(r.at), sym = S.symbol, jumps = r.jumps;
  api('GET', `/api/levels/${encodeURIComponent(sym)}?until=${at}`).catch((e) => (e.status === 404 ? null : undefined)).then((d) => {
    replayLvBusy = false;
    if (S.replay !== r || sym !== S.symbol || jumps !== r.jumps) { replayLevels(); return; }   // asked for another clock
    if (d === undefined) return;   // failed (not "none kept"): asked again at the next step
    Object.assign(r, { levels: d, lvAt: at, lvSym: sym });
    drawLevels();
  });
}
// When bar i is complete: the next bar's open (after: where the last bar ends, where known), or a time bar's end
// if that comes first (the 16:00 close), or a replay's tick, volume or range bar's hours' end that the server sends
// (e) where the next one opens a session later. days: 2D or 3D bars, which hold a weekend or a holiday as often as
// not (a Friday and a Monday): the next bar's open, their days from their open only while that is not known.
const daysSpec = (spec) => /^\d+D$/.test(spec) && parseInt(spec, 10) > 1;
function barEnd(bars, i, kind, periodMs, days = false, after = null) {
  const next = bars[i + 1]?.t ?? after ?? Infinity;
  return kind === 'time' && !(days && next < Infinity) ? Math.min(next, bars[i].t + periodMs) : bars[i].e ?? next;
}
function shownCount(bars, at, kind, periodMs, days, after = null) {   // after: where the last bar ends, as barEnd
  let i = 0;
  while (i < bars.length && barEnd(bars, i, kind, periodMs, days, after) <= at) i++;
  return i;
}
S.replay = null;      // {at: the replay clock, shownAt: the clock of the bars on the chart (at, once a start's or jump's are in), data, idx: bars shown, kind, period, days, nextAt, endAt, playing, busy, hidden, req, empty}
S.replayPick = false; // waiting for a bar tap or a date
let replaySpeed = Number(local.get('rpSpeed', '1')) || 1;

function replayUi() {
  const r = S.replay, on = !!(r || S.replayPick);
  $('#replay-bar').hidden = !on;
  $('#replay-btn').classList.toggle('on', on);
  $('#replay-btn').setAttribute('aria-pressed', String(on));
  $('#rp-pick').hidden = !S.replayPick;
  for (const id of ['#rp-play', '#rp-step', '#rp-speed', '#rp-jump']) $(id).hidden = !r || S.replayPick;   // picking: the date, Go and ✕
  $('#rp-play').textContent = r?.playing ? '⏸' : '▶';
  $('#rp-play').title = r?.playing ? 'Pause (Space)' : 'Play (Space)';
  $('#rp-when').textContent = !r ? 'tap a bar, or:' : r.busy ? 'loading…' : r.idx ? `${ax.day.format(r.data[r.idx - 1].t)} ${ax.hm.format(r.data[r.idx - 1].t)}` : 'no bars yet';
  $('#chart-wrap').classList.toggle('picking', S.replayPick);
  if (typeof practiceUi === 'function') practiceUi(r);   // practice trading (web/practice.js): the clock it is at
}
function replayPicking(on) {
  S.replayPick = on;
  if (on) {
    replayPause();
    const from = S.replay ? S.replay.at : S.bars.at(-1)?.t ?? Date.now();
    $('#rp-date').value = ax.input.toInput(from - 86400e3);   // on the chosen zone's clock
  }
  replayUi();
}
function replayStart(at) {
  if (typeof practiceStart === 'function' && practiceStart(at)) return;   // a practice trade is open: it asks, then comes here again
  S.replayPick = false;
  S.liveKey = null;   // back from replay: the latest bars, not the view replay left
  if (!S.replay) {
    const hidden = {};
    for (const [k, off] of Object.entries(REPLAY_OFF)) if (S.st[k] !== off) hidden[k] = S.st[k];
    S.replay = { at, data: [], idx: 0, kind: 'time', period: 0, nextAt: null, endAt: null, playing: false, timer: 0, busy: false, hidden, req: 0, empty: 0, jumps: 0 };
    for (const k of Object.keys(hidden)) { S.st[k] = REPLAY_OFF[k]; studiesChanged(k); }
  }
  S.replay.shownAt = null;   // the bars on the chart are of another clock until this one's are in; a load that fails leaves them there
  replayPause();
  S.replay.at = at;
  S.replay.jumps = ++replayJumps;   // the studies' answers for the old clock are not this one's
  S.replay.lvSym = null;   // the levels of the new clock's day
  drawLevels();
  replayClearStudies();
  subscribe();   // leaves the live chart and calls replayLoad()
}
async function replayLoad() {
  const r = S.replay, req = ++r.req;
  r.busy = r.loading = true;   // loading: the bars shown are the old clock's until applyHistory
  replayUi();
  try {
    const d = await api('GET', `/api/replay?symbol=${S.symbol}&spec=${S.spec}&at=${Math.round(r.at)}&rth=${S.rth}`);
    if (S.replay !== r || req !== r.req) return;
    Object.assign(r, { data: d.bars, kind: d.kind, period: d.kind === 'time' ? specSeconds(d.spec) * 1000 : 0, days: daysSpec(d.spec), nextAt: d.next_at, endAt: d.end_at, empty: 0 });
    r.idx = shownCount(d.bars, r.at, r.kind, r.period, r.days, d.end_at ?? d.next_at);
    r.loading = false;
    applyHistory({ kind: d.kind, bars: d.bars.slice(0, r.idx) });
    r.shownAt = r.at;
    if (!r.idx) toast(d.bars.length ? 'No bars before that time: press ▶ or ⏭ to start at the first one' : 'No stored bars around that time on this chart');
  } catch (e) {
    if (S.replay === r) { fail(e); loadNote(e.message); }
  } finally {
    if (S.replay === r && req === r.req) { r.busy = r.loading = false; replayUi(); }
  }
}
function replayStep() {
  const r = S.replay;
  if (!r || r.busy) return;
  if (typeof practiceGate === 'function' && practiceGate(r)) return;   // practice trading: the last step's answer is out, or it asks at the close
  if (r.idx >= r.data.length) { replayMore(); return; }
  const i = r.idx++, end = barEnd(r.data, i, r.kind, r.period, r.days, r.endAt ?? r.nextAt);
  r.at = r.shownAt = Number.isFinite(end) ? end : r.nextAt ?? r.endAt ?? r.data[i].t + 1;   // endAt: at the present, the forming bar's open
  applyBars({ bars: [r.data[i]] });
  replayStudies();
  replayUi();
}
// Past the loaded bars: ask for the next stretch and carry on from the last bar shown.
async function replayMore() {
  const r = S.replay;
  if (!r || r.busy) return;
  if (r.nextAt == null) { replayPause(); toast('Replay has caught up with the stored bars. ✕ goes back to live.'); return; }
  const req = ++r.req, last = r.data[r.idx - 1];
  r.busy = true;
  replayUi();
  try {
    const d = await api('GET', `/api/replay?symbol=${S.symbol}&spec=${S.spec}&at=${r.nextAt}&rth=${S.rth}`);
    if (S.replay !== r || req !== r.req) return;
    let j = -1;
    for (let k = d.bars.length - 1; last && k >= 0 && d.bars[k].t >= last.t; k--) {
      const b = d.bars[k];
      if (b.t === last.t && b.o === last.o && b.c === last.c && b.v === last.v) { j = k; break; }
    }
    if (j < 0) {   // not the same bars (data written since): start over at the replay clock
      Object.assign(r, { data: d.bars, idx: shownCount(d.bars, r.at, r.kind, r.period, r.days, d.end_at ?? d.next_at), nextAt: d.next_at, endAt: d.end_at });
      applyHistory({ kind: d.kind, bars: d.bars.slice(0, r.idx) });
      return;
    }
    const off = last.seq - d.bars[j].seq;   // keep the bar numbers the chart already uses
    for (const b of d.bars) b.seq += off;
    Object.assign(r, { data: d.bars, idx: j + 1, nextAt: d.next_at, endAt: d.end_at });
    if (r.idx >= r.data.length) {   // a weekend or holiday: nothing in that stretch, try the next
      r.empty += 1;
      if (r.nextAt != null && r.empty < 8) { r.busy = false; replayMore(); return; }
      replayPause();
      toast(r.nextAt == null ? 'Replay has caught up with the stored bars. ✕ goes back to live.' : 'No more stored bars found');
    } else r.empty = 0;
  } catch (e) {
    if (S.replay === r) { fail(e); replayPause(); }
  } finally {
    if (S.replay === r && req === r.req) { r.busy = false; replayUi(); }
  }
}
function replayPlay() {
  const r = S.replay;
  if (!r || r.playing) return;
  r.playing = true;
  const tick = () => {
    if (S.replay !== r || !r.playing) return;
    replayStep();
    r.timer = setTimeout(tick, 1000 / replaySpeed);
  };
  tick();
  replayUi();
}
function replayPause() {
  const r = S.replay;
  if (!r) return;
  r.playing = false;
  clearTimeout(r.timer);
  replayUi();
}
function replayExit() {
  const r = S.replay;
  S.replayPick = false;
  if (r) {
    replayPause();
    S.replay = null;
    Object.assign(S.st, r.hidden);
    replayClearStudies();
    subscribe();
    for (const k of Object.keys(r.hidden)) studiesChanged(k);
    drawLevels();   // today's again
  }
  replayUi();
}
$('#replay-btn').onclick = () => {
  if (S.replayPick && S.replay) replayPicking(false);
  else if (S.replay || S.replayPick) replayExit();
  else replayPicking(true);
};
$('#rp-play').onclick = () => (S.replay?.playing ? replayPause() : replayPlay());
$('#rp-step').onclick = () => { replayPause(); replayStep(); };
$('#rp-speed').value = String(replaySpeed);
$('#rp-speed').onchange = (e) => { replaySpeed = Number(e.target.value) || 1; local.set('rpSpeed', String(replaySpeed)); };
$('#rp-jump').onclick = () => replayPicking(!S.replayPick);
$('#rp-exit').onclick = replayExit;
$('#rp-go').onclick = () => {
  const at = ax.input.toMs($('#rp-date').value);
  if (at == null || at >= Date.now()) { toast(`Pick a time in the past (${ax.short})`); return; }
  replayStart(at);
};
document.addEventListener('keydown', (e) => {
  if (!S.replay || e.target.closest?.('input, textarea, select')) return;
  if (e.key === 'ArrowRight' && e.shiftKey) { e.preventDefault(); replayPause(); replayStep(); }
  else if (e.key === ' ' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest?.('button')) {
    e.preventDefault();
    if (S.replay.playing) replayPause(); else replayPlay();
  }
});

// ---- chart controls: price-scale corner (auto, log, lock ratio), navigation, go to live, keys, quick switch,
// bar countdown, session breaks, chart settings menu, screenshot and full screen ---------------------------------
const PS = () => candles.priceScale();   // the price pane's (wherever the price pane is: pp())
S.lock = null;   // locked price-to-bar ratio: price units per bar width, or null
// As TradingView's corner: % (percent from the first bar in view) and log are each other's opposite; auto fits the
// data in view, goes off when the axis is dragged and on again with "auto" or a double-click on the axis; the lock
// (price to bar ratio) needs a regular scale and turns auto off. Each choice stays as it is when another is made.
const PSM = L.PriceScaleMode;
// A price range on the axis. On a log scale the library gives prices back but takes its own log units: convert, by
// the formula it uses for this scale (its default when that can't be read).
function psSetRange(r) {
  if (PS().options().mode !== PSM.Logarithmic) { PS().setVisibleRange(r); return; }
  let f = null;
  try { f = PS().Ki().so(); } catch { /* another library build */ }
  const vl = Number.isFinite(f?.Vl) ? f.Vl : 4, bl = Number.isFinite(f?.Bl) ? f.Bl : 1e-4;
  const lg = (x) => { const a = Math.abs(x); if (a < 1e-15) return 0; const y = Math.log10(a + bl) + vl; return x < 0 ? -y : y; };
  PS().setVisibleRange({ from: lg(r.from), to: lg(r.to) });
}
function psUi() {
  const mode = PS().options().mode;
  // Locked: a drag on the price axis zooms both axes (lockZoom) instead of the library scaling the prices alone.
  const axisPrice = !S.lock, hs = chart.options().handleScale;
  if (hs.axisPressedMouseMove && hs.axisPressedMouseMove.price !== axisPrice && (hs.axisPressedMouseMove.time || hs.axisPressedMouseMove.price)) {
    chart.applyOptions({ handleScale: { axisPressedMouseMove: { time: true, price: axisPrice } } });
  }
  for (const [id, on] of [['#ps-auto', !!PS().options().autoScale && !S.lock], ['#ps-log', mode === PSM.Logarithmic],
    ['#ps-pct', mode === PSM.Percentage], ['#ps-lock', !!S.lock]]) {
    $(id).classList.toggle('on', on);
    $(id).setAttribute('aria-pressed', String(on));
  }
}
function setAuto(on) {
  if (on) S.lock = null;
  PS().setAutoScale(on);
  psUi();
  viewSave();
}
function setScaleMode(mode) {
  if (mode !== PSM.Normal && S.lock) { S.lock = null; PS().setAutoScale(true); }   // no ratio to keep on log or %
  PS().applyOptions({ mode });
  local.set('scaleMode', mode === PSM.Logarithmic ? 'log' : mode === PSM.Percentage ? 'pct' : '');
  lookStore('scale', mode === PSM.Logarithmic ? 'log' : mode === PSM.Percentage ? 'pct' : '');
  psUi();
}
$('#ps-auto').onclick = () => setAuto(!(PS().options().autoScale && !S.lock));
$('#ps-log').onclick = () => setScaleMode(PS().options().mode === PSM.Logarithmic ? PSM.Normal : PSM.Logarithmic);
$('#ps-pct').onclick = () => setScaleMode(PS().options().mode === PSM.Percentage ? PSM.Normal : PSM.Percentage);
// Lock price to bar ratio (TradingView): zooming in or out keeps the chart's proportions, so a 45° move stays 45°.
function lockFromView() {
  const r = PS().getVisibleRange(), h = ppSize().height, bs = chart.timeScale().options().barSpacing;
  return r && h > 0 ? (r.to - r.from) / h * bs : null;
}
function applyLock(recenter) {
  if (!S.lock) return;
  const h = ppSize().height, bs = chart.timeScale().options().barSpacing, r = PS().getVisibleRange();
  if (!r || h <= 0) return;
  let mid = (r.from + r.to) / 2;
  if (recenter) {   // new bars: centre on what is in view
    const lr = chart.timeScale().getVisibleLogicalRange();
    let hi = -Infinity, lo = Infinity;
    for (let i = Math.max(0, Math.floor(lr?.from ?? 0)); i <= Math.min(S.bars.length - 1, Math.ceil(lr?.to ?? -1)); i++) { hi = Math.max(hi, S.bars[i].h); lo = Math.min(lo, S.bars[i].l); }
    if (hi >= lo) mid = (hi + lo) / 2;
  }
  const half = S.lock / bs * h / 2;
  PS().setVisibleRange({ from: mid - half, to: mid + half });
}
// Locked, as TradingView: zooming keeps the proportions, so the bars' spacing sets the price range. A drag up or down on
// the price axis (one finger is enough) or the wheel over it zooms in or out; a double-click (double-tap) on it unlocks
// and fits the data again.
function lockZoom(bs0, f) {   // also the time axis' one-finger zoom, locked or not
  const ts = chart.timeScale(), o = ts.options();
  ts.applyOptions({ barSpacing: Math.max(o.minBarSpacing || 0.5, Math.min(o.maxBarSpacing || MAX_SPACING, bs0 * f)) });   // applyLock follows
}
{
  const el = $('#chart');
  let z = null;
  el.addEventListener('pointerdown', (e) => {
    z = null;
    if (!S.lock || !e.isPrimary || (e.pointerType === 'mouse' && e.button !== 0)) return;
    const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - ppTop();
    if (x < r.width - PS().width() || y < 0 || y > ppSize().height) return;
    z = { id: e.pointerId, y: e.clientY, bs: chart.timeScale().options().barSpacing };
  }, true);
  window.addEventListener('pointerdown', (e) => { if (z && e.pointerId !== z.id) z = null; }, true);
  window.addEventListener('pointermove', (e) => {
    if (!z || e.pointerId !== z.id || !S.lock) return;
    lockZoom(z.bs, Math.exp(-(e.clientY - z.y) / 150));   // down: out, up: in, as dragging the axis does unlocked
  }, true);
  const end = (e) => { if (z && e.pointerId === z.id) z = null; };
  window.addEventListener('pointerup', end, true);
  window.addEventListener('pointercancel', end, true);
}
// One finger on the time axis zooms time, as TradingView's app (the library does it for a mouse only): right in, left
// out. Locked, the price range follows (the ratio holds).
{
  const el = $('#chart');
  let z = null;
  el.addEventListener('pointerdown', (e) => {
    z = null;
    if (e.pointerType === 'mouse' || !e.isPrimary) return;
    const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, h = ppSize().height;
    let below = 0;   // the time axis sits under the last pane
    for (let i = 0; i < chart.panes().length; i++) below += chart.paneSize(i).height;
    if (x > r.width - PS().width() || y < below || y > below + chart.timeScale().height() + 6 || h <= 0) return;
    z = { id: e.pointerId, x: e.clientX, bs: chart.timeScale().options().barSpacing };
  }, true);
  window.addEventListener('pointerdown', (e) => { if (z && e.pointerId !== z.id) z = null; }, true);
  window.addEventListener('pointermove', (e) => { if (z && e.pointerId === z.id) lockZoom(z.bs, Math.exp((e.clientX - z.x) / 150)); }, true);
  const end = (e) => { if (z && e.pointerId === z.id) z = null; };
  window.addEventListener('pointerup', end, true);
  window.addEventListener('pointercancel', end, true);
}
$('#ps-lock').onclick = () => {
  if (S.lock) { S.lock = null; psUi(); viewSave(); return; }   // unlocked: the view stays as it is (auto is one click away)
  if (PS().options().mode !== PSM.Normal) setScaleMode(PSM.Normal);
  S.lock = lockFromView();
  PS().setAutoScale(false);
  psUi();
  viewSave();
  toast('Price to bar ratio locked: zooming keeps the proportions');
};
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { applyLock(false); goLiveUi(); viewSave(); });
// The axis was dragged or double-clicked: read back what the chart did, and re-derive a locked ratio.
for (const ev of ['pointerup', 'wheel', 'dblclick']) {
  $('#chart').addEventListener(ev, () => setTimeout(() => { if (S.lock && PS().options().autoScale) S.lock = null; else if (S.lock) S.lock = lockFromView() || S.lock; psUi(); viewSave(); }, 0), true);
}
{
  const m = local.get('scaleMode', local.get('scaleLog', '0') === '1' ? 'log' : '');   // scaleLog: before % was there
  if (m) PS().applyOptions({ mode: m === 'log' ? PSM.Logarithmic : PSM.Percentage });
  psUi();
}
// Each tab's view, as TradingView keeps it: how far it is zoomed and scrolled, and its price scale (auto, a range of
// its own, or locked). Back when the tab opens again, the app starts again, or the same bars load again. This
// device's (a phone shows fewer bars than a desktop), so not in the workspace; each chart of a layout keeps its own (the
// frames would write over each other's).
const VIEWS_MAX = 60, VIEWS_KEY = TK_CELL ? `c${TK_CELL}.tabViews` : 'tabViews';
S.views = (() => {
  try { const v = JSON.parse(local.get(VIEWS_KEY, '{}')); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; } catch { return {}; }
})();
S.viewWant = !TK_MULTI ? S.views[S.tabs[S.tab]?.id] || null : null;   // the open tab's, for the first bars
function viewKey() { return `${S.symbol} ${S.spec} ${S.rth}`; }
// The view now: its width in bars and right edge (bars past the last one when the latest bar is in view, else the
// bar there), the price scale. Null while the bars on the chart are not this symbol's, timeframe's and session's.
function viewSnap() {
  const lr = chart.timeScale().getVisibleLogicalRange(), n = S.bars.length;
  if (!lr || !n || S.loadedKey !== viewKey()) return null;
  const auto = !!PS().options().autoScale && !S.lock, r = PS().getVisibleRange();
  const i = Math.max(0, Math.min(n - 1, Math.floor(lr.to)));
  return { key: viewKey(), w: lr.to - lr.from, ...(lr.to >= n - 1 ? { ro: lr.to - (n - 1) } : { t: S.bars[i].t, f: lr.to - i }), auto,
    ...(S.lock ? { lock: S.lock } : {}), ...(!auto && r ? { pr: [r.from, r.to] } : {}) };
}
function viewApply(v) {   // false: not for these bars (the tab shows another symbol, timeframe or session since)
  const n = S.bars.length;
  if (!v || v.key !== viewKey() || !n || !(v.w > 0)) return false;
  let to = n - 1 + (Number(v.ro) || 0);
  if (v.t != null) {   // scrolled back: to the same bar (not loaded any more: the latest ones)
    const i = barIndexTo(S.bars, v.t);
    if (i >= 0) to = i + (Number(v.f) || 0);
  }
  S.lock = v.lock > 0 ? v.lock : null;
  PS().setAutoScale(!!v.auto && !S.lock);
  chart.timeScale().setVisibleLogicalRange({ from: to - v.w, to });
  if (!v.auto && Array.isArray(v.pr) && v.pr[1] > v.pr[0]) psSetRange({ from: v.pr[0], to: v.pr[1] });
  else if (S.lock) applyLock(true);
  psUi();
  return true;
}
let viewTimer = 0;
function viewSave(now) {   // a moment after the view stops moving (now: at once)
  clearTimeout(viewTimer);
  if (!now) { viewTimer = setTimeout(() => viewSave(true), 800); return; }
  const t = S.tabs?.[S.tab], v = t && !TK_MULTI && !S.replay && !S.viewWant ? viewSnap() : null;
  if (!v) return;
  S.views[t.id] = { ...v, at: Date.now() };
  const ids = Object.keys(S.views);
  if (ids.length > VIEWS_MAX) for (const id of ids.sort((a, b) => S.views[a].at - S.views[b].at).slice(0, ids.length - VIEWS_MAX)) delete S.views[id];
  local.set(VIEWS_KEY, JSON.stringify(S.views));
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') viewSave(true); });
window.addEventListener('pagehide', () => viewSave(true));

// x axis: zoom around the right edge, scroll by a fifth of the view, reset to the latest bars with auto-scale.
function zoom(f) {
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
  if (!r) return;
  const w = Math.max(10, Math.min(5000, (r.to - r.from) * f));
  ts.setVisibleLogicalRange({ from: r.to - w, to: r.to });
}
function scrollBars(f) {
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
  if (!r) return;
  const d = Math.max(1, Math.round((r.to - r.from) * Math.abs(f)));
  ts.setVisibleLogicalRange({ from: r.from + d * Math.sign(f), to: r.to + d * Math.sign(f) });
}
function resetView() {
  const n = S.bars.length, ro = chart.timeScale().options().rightOffset;   // as a fresh load: the room amtLayout gives the labels
  chart.timeScale().setVisibleLogicalRange(amtRoomSet = latestRange(n, ro));   // not a zoom (amtRoomCheck)
  setAuto(true);
}
// Go to date (TradingView's Alt+G): a moment on the chosen zone's clock, centred at the zoom you have, the crosshair on
// its bar; on D/W/M charts a trade date, as their axis shows them. Before the bars loaded: the older ones load back to
// it, as far as the stored history goes (a longer timeframe can reach further).
const tradeDate = (ms) => msToCtInput(ms + 7 * 3600e3).slice(0, 10);   // a D/W/M bar's: its 17:00 CT open the day before
async function goToDate() {
  if (!S.bars.length) return;
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), w = r ? r.to - r.from : 150;
  const mid = S.bars[Math.max(0, Math.min(S.bars.length - 1, Math.round(r ? (r.from + r.to) / 2 : S.bars.length - 1)))];
  let i;
  if (calSpec() && isTime()) {
    const v = await ask({ title: 'Go to date (trade date)', value: tradeDate(mid.t), ok: 'Go', type: 'date' });
    if (!/^\d{4}-\d\d-\d\d$/.test(v || '')) return;
    if (v < tradeDate(S.bars[0].t)) {
      olderGo(() => tradeDate(S.bars[0].t) <= v, goToDate.land.bind(null, w, () => { let j; for (j = S.bars.length - 1; j > 0 && tradeDate(S.bars[j].t) > v;) j -= 1; return j; }),
        () => `The stored history starts ${fmtDate.format(S.bars[0].t + 7 * 3600e3)}: a longer timeframe goes further back`);
      return;
    }
    for (i = S.bars.length - 1; i > 0 && tradeDate(S.bars[i].t) > v;) i -= 1;   // the bar holding that date
  } else {
    const v = await ask({ title: `Go to date (${ax.short})`, value: ax.input.toInput(mid.t), ok: 'Go', type: 'datetime-local' });
    const ms = v == null ? null : ax.input.toMs(v);
    if (ms == null) return;
    const at = () => Math.min(S.bars.length - 1, Math.max(0, barIndexTo(S.bars, ms)));
    if (ms < S.bars[0].t) {
      olderGo(() => S.bars[0].t <= ms, goToDate.land.bind(null, w, at),
        () => `The stored history starts ${ax.md.format(S.bars[0].t)} ${zs(S.bars[0].t)}: a longer timeframe goes further back`);
      return;
    }
    i = at();
  }
  goToDate.land(w, () => i);
}
goToDate.land = (w, at) => {
  const i = at();
  chart.timeScale().setVisibleLogicalRange({ from: i - w / 2, to: i + w / 2 });
  chart.setCrosshairPosition(S.bars[i].c, timeOf(S.bars[i]), candles);
};
// Loads back to a moment before the bars loaded (olderUntil), saying so while it does; then done(), or the toast
// failed() words.
function olderGo(reached, done, failed) {
  const key = viewKey();
  toast('Loading older bars…');
  olderUntil(reached, () => { if (key === viewKey()) done(); }, () => { if (key === viewKey() && S.bars.length) toast(failed()); });
}
const NAV = { out: () => zoom(1.25), in: () => zoom(0.8), left: () => scrollBars(-0.2), right: () => scrollBars(0.2), reset: resetView, date: goToDate };
document.querySelectorAll('#nav [data-nav]').forEach((b) => { b.onclick = () => NAV[b.dataset.nav](); });
function goLiveUi() {
  const r = chart.timeScale().getVisibleLogicalRange();
  $('#go-live').hidden = !r || !S.bars.length || r.to >= S.bars.length - 1;
}
// » and End. The library's scroll there stops a frame short (it never applies its last step): a margin in % of the width
// goes straight to its place.
const goLive = () => { const ts = chart.timeScale(); if (S.cs.rightUnit === 'pct') ts.scrollToPosition(ts.options().rightOffset, false); else ts.scrollToRealTime(); };
$('#go-live').onclick = goLive;
// Floating controls follow the price pane (indicator panes above and below it and the axis widths change): the legend
// at its top (--pp-top), the time controls at its bottom.
function layoutControls() {
  const w = chart.priceScale('right').width(), th = chart.timeScale().height(), h0 = ppSize().height, W = $('#chart').clientWidth, y0 = ppTop();
  Object.assign($('#ps-ctl').style, { minWidth: `${w}px`, height: `${th}px` });   // wider than the axis: over the time axis' end
  Object.assign($('#nav').style, { left: `${(W - w) / 2}px`, top: `${y0 + h0 - 40}px` });
  Object.assign($('#go-live').style, { right: `${w + 8}px`, top: `${y0 + h0 - 40}px` });
  if ($('#chart-wrap').style.getPropertyValue('--pp-top') !== `${y0}px`) $('#chart-wrap').style.setProperty('--pp-top', `${y0}px`);
  placeAmtDash();
}
new ResizeObserver(() => { layoutControls(); if (S.paneFold?.length) indPaneSizes(); }).observe($('#chart'));   // (a collapsed pane: its header's height)
setInterval(() => { layoutControls(); psUi(); }, 1000);   // pane dividers dragged, axis widths changed

// Keys (not while typing): arrows scroll and zoom, Home/End, Alt+R; letters and digits open the quick switch.
document.addEventListener('keydown', (e) => {
  if (e.target.closest('input, textarea, select, [contenteditable]') || !$('#ind-dlg').hidden) return;
  if (TK_MULTI) {   // the charts are in the frames: a letter or digit opens the quick switch on the chart last clicked
    if (!e.ctrlKey && !e.metaKey && !e.altKey && /^[a-z0-9]$/i.test(e.key)) { e.preventDefault(); workspaces.toActive({ type: 'key', key: e.key }, true); }
    return;
  }
  if (e.altKey && !e.shiftKey && e.code === 'KeyR') { e.preventDefault(); resetView(); return; }
  if (e.altKey && !e.shiftKey && e.code === 'KeyG') { e.preventDefault(); goToDate(); return; }
  if (e.altKey && !e.shiftKey && e.code === 'KeyS') { e.preventDefault(); savePicture(); return; }   // TradingView's snapshot
  if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); openSt(true); $('#st-q').focus(); return; }   // as TradingView: / finds an indicator
  if (e.key === '?') { e.preventDefault(); showKeys(true); return; }
  if (e.altKey && e.code === 'KeyA') { e.preventDefault(); openAlertDialog({ price: S.hoverPrice ?? S.lastBar?.c }); return; }
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey && e.key.startsWith('Arrow')) return;
  const k = { ArrowLeft: () => scrollBars(-0.05), ArrowRight: () => scrollBars(0.05), ArrowUp: () => zoom(0.8), ArrowDown: () => zoom(1.25),
    '+': () => zoom(0.8), '=': () => zoom(0.8), '-': () => zoom(1.25), Home: () => chart.timeScale().scrollToPosition(-S.bars.length + 20, false),
    End: () => goLive() }[e.key];
  if (k) { e.preventDefault(); k(); return; }
  if (/^[a-z0-9]$/i.test(e.key)) { e.preventDefault(); quickOpen(e.key); }
});
// The symbol switch searches the symbol database (symsearch.js); it takes timeframes too.
// Opened by Compare it picks a symbol to compare instead (no timeframes).
let quickCompare = false, quickBlurT = 0;
const quickSearch = createSymbolSearch({ input: $('#quick-in'), list: $('#quick-list'), chips: $('#quick-types'), api,
  onPick: (r) => { const cmp = quickCompare; quickClose(); if (cmp) cmpAdd(r.symbol); else setSymbol(r.symbol); } });
function quickOpen(first, compare = false) {
  const box = $('#quick'), inp = $('#quick-in');
  clearTimeout(quickBlurT);   // the last box's, closed by Enter: it would hide this one (and what is typed next is lost)
  quickCompare = compare;
  box.classList.toggle('cmp', compare);
  inp.placeholder = compare ? 'Compare with: symbol or name (ES, RTY, AAPL, DXY…)' : 'Symbol, name or timeframe';
  box.hidden = false;
  inp.value = first;
  inp.focus();
  quickSearch.refresh(0);
}
function quickClose() { $('#quick').hidden = true; $('#quick-in').blur(); quickSearch.clear(); quickCompare = false; }
// "5" -> 5m, "1H" -> 1h, "D" -> 1D, "W" -> 1W, "M" -> 1M (as TradingView: a capital M is months), "2000T" -> 2000t;
// otherwise a symbol.
function quickSpec(v) {
  const m = /^(\d*)([a-z]?)$/i.exec(v);
  if (!m) return null;
  const cal = m[2] === 'M' || /^[dw]$/i.test(m[2]);
  if (!m[1] && !cal) return null;
  const u = !m[2] ? 'm' : cal ? m[2].toUpperCase() : m[2].toLowerCase();
  const spec = `${m[1] || 1}${u}`;
  return SPEC_RE.test(spec) ? spec : null;
}
$('#quick-in').addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { e.preventDefault(); quickClose(); return; }
  if (e.key !== 'Enter') return;
  e.preventDefault();
  const v = $('#quick-in').value.trim(), sym = v.toUpperCase();
  // a result picked with the arrows; else a live chart's symbol, a timeframe, the best match, what was typed (a
  // formula, "VIXM/VIXY", as typed: never its first part's best match)
  const r = quickSearch.active(true) || (!S.instruments[sym] && !quickSpec(v) && !quickFormula(v) && quickSearch.active());
  if (quickCompare) {
    const c = r?.symbol || (S.instruments[sym] ? sym : v && chartSym(v));
    quickClose();
    if (c) cmpAdd(c); else if (v) toast(`No chart for ${v}`);
    return;
  }
  quickClose();
  if (r) setSymbol(r.symbol);
  else if (S.instruments[sym]) setSymbol(sym);
  else if (quickSpec(v)) setSpec(quickSpec(v));
  else if (v && chartSym(v)) setSymbol(v);
  else if (v) toast(`"${v}" is not a symbol or timeframe here (5, 15m, 4h, D, W, M, 2000t, 5000v, 16r, ES, AAPL)`);
});
// Hidden a moment after it loses the focus (a pick in the list registers first), unless it has it again.
$('#quick-in').addEventListener('blur', () => {
  quickBlurT = setTimeout(() => { if (document.activeElement !== $('#quick-in')) $('#quick').hidden = true; }, 100);
});

// Time left in the forming bar, under the last price (TradingView): time bars only, to the bar's end or the day's close:
// 16:00 CT, the RTH end on an RTH chart, or CME's holiday halt or early close (hello's holidays).
const fmtLeft = (ms) => {
  const s = Math.ceil(ms / 1000), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h >= 24 ? `${Math.floor(h / 24)}d ${h % 24}h` : h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
};
function dayCloseCt(day) {   // a trade date's close on this chart's clock, CT "HH:MM"; null: no session that day
  const h = S.holidays?.[day], g = S.instruments[S.symbol]?.calendar || 'equity';
  const at = (v) => (v && typeof v === 'object' ? v[g] || v.default : v);
  const end = S.rth && inst().rth ? inst().rth[1] : '16:00';
  if (h?.closed) return null;
  const t = at(h?.halt) || at(h?.close);
  return t && t < end ? t : end;
}
// A holiday halt (MLK Day, Thanksgiving, ...): the server counts that day's session toward the next day that trades.
function dayHalts(day) {
  const v = S.holidays?.[day]?.halt, g = S.instruments[S.symbol]?.calendar || 'equity';
  return !!(v && typeof v === 'object' ? v[g] || v.default : v);
}
function barCloseMs(b, spec = S.spec) {   // spec: another timeframe's bar on this chart's session (a copy's, ta.js IndHtf)
  const cal = /^(\d+)([DWM])$/.exec(spec);
  if (cal && spec !== '1D') {   // the close of its last day: the Nth Monday-Friday day (closed ones count, as the
    // server groups them), the week's Friday or the month's last, back to one whose session is this bar's
    const n = Number(cal[1]), d = new Date(`${sessionDay(b.t)}T12:00:00Z`), iso = () => d.toISOString().slice(0, 10);
    const trades = () => d.getUTCDay() % 6 && dayCloseCt(iso()) != null && !dayHalts(iso());
    if (cal[2] === 'D') for (let k = 1; k < n;) { d.setUTCDate(d.getUTCDate() + 1); if (d.getUTCDay() % 6) k += 1; }
    else if (cal[2] === 'W') d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7 + 7 * (n - 1) + 4);   // its Friday
    else d.setUTCMonth(d.getUTCMonth() + n, 0);
    for (let k = 0; k < 7 && !trades(); k += 1) d.setUTCDate(d.getUTCDate() - 1);   // Good Friday, a halt, a weekend
    return ctInputToMs(`${iso()}T${dayCloseCt(iso()) || '16:00'}`);
  }
  const close = ctInputToMs(`${sessionDay(b.t)}T${dayCloseCt(sessionDay(b.t)) || '16:00'}`);
  return spec === '1D' ? close : Math.min(b.t + specSeconds(spec) * 1000, close);
}
const countdown = {
  p: null,
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return []; },
  priceAxisViews() {
    const b = S.lastBar;
    if (!this.p || !S.cs.countdown || !b || !isTime() || S.replay || S.ext) return [];
    const left = barCloseMs(b) - Date.now(), y = this.p.series.priceToCoordinate(b.c);
    if (!(left > 0) || y == null) return [];
    return [{ coordinate: () => y + 18, text: () => fmtLeft(left), textColor: () => '#ffffff', backColor: () => S.tagOld || (b.c >= b.o ? C.up : C.down), visible: () => true }];
  },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(countdown);
setInterval(() => { if (S.cs.countdown && document.visibilityState === 'visible') countdown.update(); }, 1000);

// Session breaks: a dashed line where each 17:00 CT session starts (not on 1D, where every bar is one).
// The Monday of a session's trading day ('YYYY-MM-DD'): which week it is.
function sessionWeek(ms) {
  const d = new Date(`${sessionDay(ms)}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}
const sessionBreaks = {
  p: null,
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  views: [{
    zOrder: () => 'bottom',
    renderer: () => ({
      draw: (target) => target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
        const bars = S.bars, ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
        if (!S.cs.sessions || !r || bars.length < 2 || calSpec()) return;
        ctx.save();
        ctx.strokeStyle = 'rgba(120, 123, 134, 0.45)';
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1;
        const half = ts.options().barSpacing / 2;
        // Each session's open; zoomed out so far that they would be closer than 24 px, each week's (a Monday's
        // session) instead, and none when even those would be: lines every few pixels only hide the bars.
        const days = [];
        for (let i = Math.max(1, Math.floor(r.from)); i <= Math.min(bars.length - 1, Math.ceil(r.to)); i++) {
          if (sessionDay(bars[i].t) !== sessionDay(bars[i - 1].t)) days.push(i);
        }
        const gap = (list) => (list.length < 2 ? Infinity : (list.at(-1) - list[0]) / (list.length - 1) * ts.options().barSpacing);
        const monday = (i) => sessionWeek(bars[i].t) !== sessionWeek(bars[i - 1].t);
        let at = days;
        if (gap(days) < 24) at = days.filter(monday);
        if (gap(at) < 24) at = [];
        for (const i of at) {
          const x = ts.logicalToCoordinate(i);
          if (x == null) continue;
          ctx.beginPath();
          ctx.moveTo(Math.round(x - half) + 0.5, 0);
          ctx.lineTo(Math.round(x - half) + 0.5, mediaSize.height);
          ctx.stroke();
        }
        ctx.restore();
      }),
    }),
  }],
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(sessionBreaks);

// The chart settings menu.
function renderCsMenu() {
  document.querySelectorAll('#cs-menu input[data-cs], #cs-menu select[data-cs]').forEach((el) => {
    const v = S.cs[el.dataset.cs];
    if (el.type === 'checkbox') el.checked = !!v; else el.value = v;
  });
  $('#pl-op').textContent = `${S.cs.plOpacity}%`;
  $('#cs-menu .pl-opts').hidden = !S.cs.priceLine;
  $('#cs-menu [data-cs=plColor]').disabled = S.cs.plAuto;
  $('#cs-menu [data-cs=rightBars]').hidden = S.cs.rightUnit === 'pct';
  $('#cs-menu [data-cs=rightPct]').hidden = S.cs.rightUnit !== 'pct';
  document.querySelectorAll('#cs-menu .seg[data-cs]').forEach((seg) => seg.querySelectorAll('button')
    .forEach((b) => b.classList.toggle('on', b.dataset.v === S.cs[seg.dataset.cs])));
}
function csChanged(k) {
  local.set('chartSet', JSON.stringify(S.cs));
  lookStore('cs', { ...S.cs });
  renderCsMenu();
  if (k === 'up' || k === 'down' || k === 'doji') {   // colors: candles, volume, footprint and MACD all take them
    C.up = S.cs.up; C.down = S.cs.down; C.doji = S.cs.doji;
    chartLayout();
    const c = [], v = [];
    for (const b of S.bars) { const [cb, vb] = toPoints(b); c.push(cb); v.push(vb); }
    candles.setData(c); vol.setData(v);
    indsBuild(); priceOnlyLayout();
    fpPrim.update();
  }
  if (['style', 'up', 'down', 'priceLine'].includes(k)) { barsLayout(); altSetData(); }
  if (/^pl[A-Z]/.test(k)) priceLineLayout(true);
  if (['gridLines', 'gridColor', 'textColor', 'xhairColor', 'fontSize', 'crosshair', 'rightBars', 'volume', 'bg'].includes(k)) chartLayout();
  if (['rightBars', 'rightUnit', 'rightPct'].includes(k)) amtLayout();   // the room the AMT labels need stays
  if (k === 'watermark' || k === 'textColor') watermarkLayout();
  if (k === 'priceOnly') priceOnlyLayout();
  if (k === 'sessions') sessionBreaks.update();
  if (k === 'countdown') countdown.update();
  if (k === 'dataWin') legend(S.lastBar);
  if (k === 'barsFront') { applyLayers(); stRender(); }
}
document.querySelectorAll('#cs-menu input[data-cs], #cs-menu select[data-cs]').forEach((el) => {
  if (el.type === 'range') el.oninput = () => { S.cs[el.dataset.cs] = Number(el.value); $('#pl-op').textContent = `${el.value}%`; priceLineLayout(true); };
  el.onchange = () => {
    const k = el.dataset.cs;
    if (el.type === 'checkbox') S.cs[k] = el.checked;
    else if (el.type === 'range' || el.tagName === 'SELECT') S.cs[k] = Number(el.value);
    else if (el.type === 'number') {
      const n = Math.round(Number(el.value));
      if (el.value === '' || !(n >= Number(el.min) && n <= Number(el.max))) { el.value = S.cs[k]; toast(`${el.min} to ${el.max}`); return; }
      S.cs[k] = n;
    } else S.cs[k] = el.value;
    csChanged(k);
  };
});
document.querySelectorAll('#cs-menu .seg[data-cs] button').forEach((b) => {
  b.onclick = () => { S.cs[b.parentElement.dataset.cs] = b.dataset.v; csChanged(b.parentElement.dataset.cs); };
});
document.querySelectorAll('#cs-theme button').forEach((b) => {
  b.onclick = () => { for (const [k, v] of Object.entries(CS_THEMES[b.dataset.t])) if (S.cs[k] !== v) { S.cs[k] = v; csChanged(k); } };
});
document.querySelectorAll('#cs-rth button').forEach((b) => { b.onclick = () => setRth(b.dataset.v === 'rth'); });
$('#st-cs').onclick = () => openCs(true);
// The symbol and timeframe, big and faint in the middle of the chart, as TradingView's watermark.
const watermark = L.createTextWatermark(chart.panes()[0], { horzAlign: 'center', vertAlign: 'center', lines: [] });   // (the price pane's: it goes with it)
function watermarkLayout() {
  const on = S.cs.watermark && !!S.symbol;
  if (!on) { watermark.applyOptions({ visible: false, lines: [] }); return; }   // no layout read (a reflow) when off
  const big = Math.round(Math.min(72, Math.max(28, $('#chart').clientWidth / 9)));
  const color = `${rgbPrefix(S.cs.textColor)}0.12)`;
  watermark.applyOptions({ visible: true, lines: [{ text: S.symbol, color, fontSize: big, fontStyle: 'bold' },
    { text: `${specLabel(S.spec)}${S.rth && exch().rth ? ' · RTH' : ''}`, color, fontSize: Math.round(big / 2.6) }] });
}
// Apply to all charts: these settings on every tab of every chart, layout and workspace.
$('#cs-bars').onchange = (e) => setBarsOff(!e.target.checked);
$('#bars-eye').onclick = (e) => { e.stopPropagation(); setBarsOff(!S.barsOff); };
$('#legend-line').onclick = () => { if (!matchMedia('(hover: hover)').matches) $('#legend-line').classList.toggle('sel'); };   // a phone: tap for the eye
barsUi();
function csToAllTabs(cs) {   // this chart's tabs: each its own settings, all set to these
  for (const t of S.tabs) t.look = { ...(t.look || {}), cs: { ...cs } };
  saveTabs();
}
$('#cs-all').onclick = async () => {
  const value = JSON.stringify(S.cs);
  csToAllTabs(S.cs);
  if (TK_CELL !== null) { window.parent.postMessage({ tk: true, type: 'all', key: 'chartSet', value }, location.origin); return; }
  if (!workspaces) return;
  const n = await workspaces.applyAll('chartSet', value);
  toast(`Chart settings applied to every chart${n ? ` and ${n} other workspace${n > 1 ? 's' : ''}` : ''}`);
};
$('#cs-reset').onclick = () => {
  const old = S.cs;
  S.cs = { ...CS_DEFAULTS };
  for (const k of Object.keys(S.cs)) if (old[k] !== S.cs[k]) csChanged(k);
  local.set('chartSet', '{}');
};
function openCs(open) {
  $('#cs-menu').hidden = !open;
  $('#cs-btn').setAttribute('aria-expanded', String(open));
  if (open) { openSt(false); openTf(false); renderCsMenu(); }
}
$('#cs-btn').onclick = (e) => { e.stopPropagation(); openCs($('#cs-menu').hidden); };
$('#cs-menu').onclick = (e) => e.stopPropagation();
document.addEventListener('pointerdown', (e) => { if (!$('#cs-menu').hidden && !e.target.closest('#cs')) openCs(false); }, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') openCs(false); });

// Screenshot: the chart with a title line (symbol, bar type, time, the legend), saved as a PNG.
// A picture of the chart: the legend's first line and the time above it, the logo and "Powered by Tatanka Charts" on the right (Branding).
// With the panes' top layer (drawings, alert lines, fills, big trades and the studies in front of the bars), without the
// crosshair.
function chartImage() {
  const shot = chart.takeScreenshot(true), pad = 26, out = document.createElement('canvas');
  out.width = shot.width; out.height = shot.height + pad;
  const ctx = out.getContext('2d');
  ctx.fillStyle = css('--bg'); ctx.fillRect(0, 0, out.width, out.height);
  ctx.drawImage(shot, 0, pad);
  // each indicator pane's headers, where they are on screen (not in the chart's canvas: paneHds, several in a pane one
  // under the other); a hidden one dimmed, none from a pane too short to show it (another maximized). Not the price
  // pane's study names in the legend (AMT Toolkit, Level Lines...): the screen keeps them, a saved or posted picture
  // leaves them out
  const rows = document.querySelectorAll?.('#pane-hds .pane-hd') || [];
  if (rows.length) {
    const at = $('#chart').getBoundingClientRect(), k = shot.width / (at.width || shot.width);
    ctx.textBaseline = 'top';
    for (const row of rows) {
      const r = row.getBoundingClientRect(), t = row.querySelector('.lg-t'), hd = row.classList.contains('pane-hd');
      if (row.hidden || !t || !r.width || !r.height || r.bottom <= at.top) continue;
      ctx.font = `${(hd ? 11 : 12) * k}px ${css('--font')}`;
      ctx.globalAlpha = row.classList.contains('off') ? 0.45 : 1;
      const parts = t.children.length ? [...t.children].map((sp) => [sp.textContent, sp.style.color]) : [[t.textContent, t.style.color]];
      let x = (r.left - at.left + 4) * k;
      for (const [text, color] of parts) {
        ctx.fillStyle = color || css('--fg-dim');
        ctx.fillText(text, x, pad + (r.top - at.top + 3) * k);
        x += ctx.measureText(text).width + (hd ? 8 * k : 0);
      }
    }
    ctx.globalAlpha = 1;
  }
  ctx.fillStyle = css('--fg'); ctx.font = '13px ' + css('--font');
  ctx.textBaseline = 'middle';
  ctx.fillText(`${$('#legend').textContent}   ${ax.full.format(Date.now())} ${zs(Date.now())}`, 8, pad / 2);
  const mark = $('#brand img');
  let sign = brand.powered ? 'Powered by Tatanka Charts' : '';
  ctx.fillStyle = css('--accent'); ctx.font = '600 12px ' + css('--font'); ctx.textAlign = 'right';
  ctx.fillText(sign, out.width - 8, pad / 2);
  if (mark?.complete && mark.naturalWidth) {
    const h = 18, w = mark.naturalWidth * h / mark.naturalHeight, tw = sign ? ctx.measureText(sign).width + 6 : 0;
    ctx.drawImage(mark, out.width - 8 - tw - w, (pad - h) / 2, w, h);
  }
  return out;
}
function savePicture() {
  chartImage().toBlob((blob) => {
    const a = document.createElement('a'), stamp = ax.input.toInput(Date.now()).replace(/[-:T]/g, '');
    a.href = URL.createObjectURL(blob);
    a.download = `${S.symbol}_${S.spec}_${stamp}.png`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }, 'image/png');
}
// Post to Discord: the picture and a caption to a channel set in Connections > Discord: chart posts (the server
// holds the webhooks; the browser never sees them). More than one channel: the menu has one item each.
// Interactive Brokers data goes only to your own devices and the Discord channels you mark private: a chart of it (its
// bars, its volume profiles drawn from IBKR's history, a future fed by IBKR's futures feed, a line compared on it) posts
// to the chart-post channels ticked "Private channel" only, each item naming its channel with a note under them; with none,
// the item is off with why under it. The server refuses another channel too.
let shareChannels = [], shareIbkr = new Set();
let shareOff = 'Off on this chart: Interactive Brokers data goes only to the Discord channels you mark private (Connections > Discord: chart posts, Private channel), and none is.';
let shareNote = 'Interactive Brokers data on this chart: only to the channels you marked private.';
async function shareLoad() {
  try {
    const d = await api('GET', '/api/share/channels');
    shareChannels = d.channels;
    shareIbkr = new Set(d.ibkr_futures || []);
    if (d.ibkr_off) shareOff = d.ibkr_off;
    if (d.ibkr_note) shareNote = d.ibkr_note;
  } catch { /* the next connections change */ }
}
// Whether this chart's own bars, or the volume profiles it draws, are Interactive Brokers data: a price alert set or moved
// on it says so (the server keeps it so, ibkr_rule.py); and whether the chart shows any, a compared line's too (Post to
// Discord). A stock whose profiles could come from IBKR's history counts only while one is drawn; a range volume profile
// says itself what it was counted from: one from IBKR's bars stays IBKR's after the chart's source is another.
const chartOwnIbkr = () => (S.ext ? !!S.ext.ibkr || (extMinutes() && vpKeys().some((k) => S.st[k])) || (typeof drawings !== 'undefined' && !!drawings.ibkr?.())
  : shareIbkr.has(S.symbol));
function chartIbkr() {
  return chartOwnIbkr() || cmpLines.some((c) => c.ibkr || shareIbkr.has(c.sym));
}
function postNote(text) {
  const n = document.createElement('p');
  n.className = 'ctx-note';
  n.textContent = text;
  return n;
}
const postItems = (label = 'Post to Discord…') => {
  if (chartIbkr()) {   // the private channels only, each by its name (where it would post), or off and why
    const mine = shareChannels.filter((ch) => ch.private);
    return mine.length ? [...mine.map((ch) => ({ label: `Post to ${ch.name}…`, fn: () => postDiscord(ch) })), postNote(shareNote)]
      : [{ label, disabled: true, fn: () => {} }, postNote(shareOff)];
  }
  return shareChannels.length > 1
    ? shareChannels.map((ch) => ({ label: `Post to ${ch.name}…`, fn: () => postDiscord(ch) }))
    : [{ label, fn: () => postDiscord(shareChannels[0]) }];
};
async function postDiscord(ch) {
  if (chartIbkr() && !ch?.private) { toast(shareOff); return; }
  const img = chartImage().toDataURL('image/png');   // taken now, before the caption box covers anything
  const caption = await ask({ title: `Post chart to ${(shareChannels.length > 1 || chartIbkr()) && ch ? ch.name : 'Discord'}`, ok: 'Post', placeholder: 'Caption (optional)',
    value: `${$('#legend').textContent} · ${ax.md.format(Date.now())} ${zs(Date.now())}`, maxLength: 1800, optional: true });   // the server's caption
  if (caption == null) return;
  toast('Posting…');
  const symbols = [S.symbol, ...cmpLines.map((c) => c.sym)].slice(0, 12);   // the server checks each for IBKR's data too
  try { await api('POST', '/api/share/discord', { caption, image: img, channel: ch?.id || 'discord_charts', symbols, ibkr: chartIbkr() }); toast(`Posted to ${ch?.name || 'Discord'}`); } catch (e) { fail(e); }
}
$('#shot-btn').onclick = (e) => {
  const r = e.currentTarget.getBoundingClientRect();
  showMenu(r.left, r.bottom + 4, [
    { label: 'Save picture', fn: savePicture, key: 'Alt+S' },
    ...(typeof chartExport !== 'undefined' ? [chartExport.menuItem()] : []),
    ...postItems(),
  ]);
};
// Full screen (desktop browsers; an installed phone app is full screen already).
if (!document.fullscreenEnabled) $('#fs-btn').hidden = true;
$('#fs-btn').onclick = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => {});
document.addEventListener('fullscreenchange', () => $('#fs-btn').classList.toggle('on', !!document.fullscreenElement));

barsLayout();
chartLayout();
priceOnlyLayout();
psUi();

// ---- server connection ---------------------------------------------------------------------
function send(m) { if (S.ws?.readyState === WebSocket.OPEN) S.ws.send(JSON.stringify(m)); }
// A CME future not charted here yet (RTY, ZN...): opening it adds it on the server, live at once; NinjaTrader sends its
// trades and its last 14 days. If that fails, it charts from free delayed data like any other symbol.
async function futureAdd(sym) {
  loadNote(`adding ${sym}: NinjaTrader sends its trades and last 14 days…`);
  try {
    S.instruments[sym] = await api('POST', '/api/instruments/add', { symbol: sym });
    delete S.catalog[sym];
    toast(`${sym} added: live from NinjaTrader, its last 14 days filling in`);
  } catch (e) {
    futureAdd.failed.add(sym);
    toast(`${sym}: ${e.message}`);
  }
  if (S.symbol !== `${sym}1!`) return;   // switched to something else meanwhile
  if (S.instruments[sym]) { S.symbol = sym; local.set('sym', sym); onSymbolChanged(); tabSync(); }   // live under its root: its tick size
  renderSymBtn(); subscribe();   // or, failed: RTY1! from free delayed data
}
futureAdd.failed = new Set();
function subscribe() {
  if (TK_MULTI) {   // the charts are in the frames; this page only needs the Plan tab's data for the active one
    tapeSymbol();
    S.ifData = null;
    S.ifRows = [];
    ifRequest();
    renderPlanIf();
    return;
  }
  if (S.subId) send({ op: 'unsub', id: S.subId });
  S.subId += 1;
  clearTimeout(extTimer);
  extStop?.abort();   // a free-data chart's answer on its way: not this chart's any more
  const fut = WL_FUT.exec(S.symbol);
  if (isExtSym(S.symbol) && fut && S.catalog?.[fut[1]] && !futureAdd.failed.has(fut[1])) {
    if (S.bars.length && S.loadedSym !== S.symbol) barsClear();
    futureAdd(fut[1]);
    return;
  }
  const ext = isExtSym(S.symbol);   // no live feed here: Yahoo or FRED history
  S.ext = !ext ? null : S.ext?.symbol === S.symbol ? S.ext : { symbol: S.symbol };
  if (ext) {
    const sp = extSpecFor(S.spec, extSource(S.symbol));
    if (sp !== S.spec) { S.spec = specForced = sp; local.set('spec', sp); }
    delete S.ext.source; delete S.ext.feed;   // until its answer says which source has it (the legend says loading)
  }
  // Never another symbol's bars and last price under this one's name (the header's change is of this symbol's close)
  // while its bars are on their way; a free-data chart's answer can take a while, so not another timeframe's or
  // session's either. A live chart keeps its own bars until the other timeframe comes, at once.
  if (S.bars.length && (S.loadedSym !== S.symbol || (ext && S.loadedKey !== viewKey()))) barsClear();
  renderTf();
  renderStudiesMenu();
  $('#replay-btn').disabled = ext;
  if (!ext) { vol.applyOptions({ visible: S.cs.volume }); barsLayout(); }   // back from a FRED line
  loadNote('loading…', `Loading ${S.symbol} ${specLabel(S.spec)}…`);
  watermarkLayout();
  if (ext) extLoad();
  else if (S.replay) replayLoad();
  else {   // the bars shown are the old ones (replay's, another chart's) until the history comes: no footprint for them
    S.liveWait = true;
    send({ op: 'sub', id: S.subId, symbol: S.symbol, spec: S.spec, rth: S.rth });
  }
  if (drawings.state.loadedFor !== S.symbol) drawings.load();
  drawings.barsChanged?.();   // its range volume profiles asked for again: new history, a gap fill, ETH/RTH, replay on or off
  if (typeof rollShift !== 'undefined' && !S.ext) rollShift.check(S.symbol);   // a future rolled since its lines were drawn: the card offering to move them (rollshift.js)
  tapeSymbol();
  amtRequest();
  tpoRequest(true);
  vpAll(vpKeys().some((k) => S.vp[k] && S.vp[k].symbol !== S.symbol));
  gapRequest(true);
  S.ifData = null;
  S.ifRows = [];
  amtLayout();
  ifRequest();
  renderPlanIf();
}

function onMessage(m) {
  try { if (typeof feedLight !== 'undefined') feedLight.message(m); } catch (e) { console.error('feedlight.js', e); }   // its beat, and whether trades arrive
  switch (m.type) {
    case 'hello':
      versionCheck(m);
      updateNote(m.update);
      S.instruments = m.instruments; S.catalog = m.catalog || {}; S.levels = m.levels; S.holidays = m.holidays || {};
      S.onlyFutures = new Set(m.only_futures || []);
      S.alerts = m.alerts; S.events = m.events;
      m.quotes.forEach((q) => { S.quotes[q.s] = q; });
      watch.setDoc(m.watchlists);
      S.symbol = chartSym(S.symbol) || Object.keys(S.instruments)[0];
      if (!SPEC_RE.test(S.spec)) S.spec = '5m';
      tabSync();
      buildHeader(); renderAlerts(); renderEvents(); onSymbolChanged();
      Promise.all([loadAmtServer(), loadGapAlerts()]).then(moveSharedOut);
      S.tpoAlerts = m.tpo_alerts || {};   // each symbol's TPO prior POC alert (an older server's hello has none): its box
      if (typeof renderTpoInfo === 'function') renderTpoInfo();   // and line as they are now (a test that runs this handler alone has none)
      loadInd();
      drawings.state.loadedFor = null;   // reconnected: reload, edits may have been missed
      if (workspaces && !workspaces.started) { workspaces.started = true; workspaces.start(); }
      else if (workspaces) workspaces.recheck();   // reconnected: a workspace saved meanwhile was not heard
      tapeWant = '';   // a new connection: ask again
      if (typeof journalLoad === 'function' && journalOpen() && !$('#jr-sym').checked) journalLoad();   // reconnected: fills made meanwhile were not heard (this symbol only: subscribe() asks)
      if (S.st.econ || calOpen()) calLoad();
      tplLoad();
      shareLoad();
      setupCheck();
      cellPost('state');
      if (TK_MULTI && workspaces.activeState()) hostActive(workspaces.activeState());   // heard before this hello
      notifyStatus(m.notify);
      pushHello();
      subscribe();
      if (typeof heads !== 'undefined') heads.reload();   // headlines.js: nothing was heard while disconnected
      break;
    case 'update': updateNote(m); break;
    case 'instruments': {   // a future added (here, on another device, or in Connections): live without a reload
      const was = isExtSym(S.symbol);
      S.instruments = m.instruments; S.catalog = m.catalog || {};
      appConfig = m.config;
      loadGapAlerts();   // one put back runs the gap alerts kept for it (or says why not): its tick and Studies line
      watch.render();   // a list's bare root of it ("RTY") is that future now, its quote RTY1!'s
      const fut = WL_FUT.exec(S.symbol || '');
      if (!TK_MULTI && fut && S.instruments[fut[1]]) { S.symbol = fut[1]; local.set('sym', fut[1]); onSymbolChanged(); renderSymBtn(); subscribe(); tabSync(); }   // added on another device
      else if (!TK_MULTI && was && !isExtSym(S.symbol)) { onSymbolChanged(); renderSymBtn(); subscribe(); }
      break;
    }
    case 'history':
      if (htfHistory(m) || orHistory(m)) break;   // (before the compare lines': they take every id over theirs)
      if (cmpHistory(m)) break;
      if (m.id !== S.subId) break;
      if (!S.viewWant && S.liveKey === viewKey()) S.viewWant = viewSnap();   // the same bars again (a reconnect, a gap fill)
      applyHistory(m);
      S.liveKey = viewKey();
      break;
    case 'bars': if (m.id === S.subId) applyBars(m); else if (!htfBars(m) && !orBars(m)) cmpBars(m); break;
    case 'amt': if (m.id === S.subId) { if (S.st.amt) amtMerge(m); amtAnswered(); } break;
    case 'amt_reset': if (m.id === S.subId) { amtSent = 'reset'; loadAmtServer(); } break;   // the starting settings changed: asked again with them
    case 'amt_settings':   // the starting settings, a symbol's alert settings or its alert switch changed (here, on another chart or device)
      amtHeard += 1;
      S.amtServer = { ...S.amtServer, overrides: m.overrides || {}, symbols: m.symbols || {}, alerts: m.alerts || {} };
      renderAmtMenu();
      amtFollow();   // a chart on its own settings: they sit on its symbol's starting ones
      indDlg.refresh();
      break;
    case 'tpo_alerts':   // a symbol's TPO prior POC alert switched, or the POC it watches moved on (each symbol's)
      tpoAlertsHeard += 1;
      S.tpoAlerts = m.alerts || {};
      renderTpoInfo();
      break;
    case 'gap_alerts':   // a symbol's gap alerts or its alert switches changed (each symbol's, so an ES chart shows ES's)
      gapAlertsPut += 1;   // a GET out meanwhile answers with them from before: asked again
      S.gapAlerts = m.alerts || {};
      if (m.switches) S.gapSwitches = m.switches;
      renderGapMenu();
      indDlg.refresh();
      break;
    case 'older':   // NinjaTrader's older bars are in (or it answers again): a chart waiting for them asks again
      if (m.symbol === S.symbol && (S.older?.fetching || S.older?.waiting)) { if (S.older.waiting) Object.assign(S.older, { more: true, waiting: false, toldEnd: false }); olderAgain(); }
      cmpLines.filter((c) => c.sym === m.symbol).forEach(cmpOlder);
      break;
    case 'reload': if (m.id === S.subId && !S.replay) { toast(`${S.symbol}: history filled in from NinjaTrader`); subscribe(); } else if (!htfReload(m.id) && !orReload(m.id)) cmpReload(m.id); break;
    case 'quotes': m.quotes.forEach((q) => { S.quotes[q.s] = q; }); watch.onQuotes(m.quotes); extQuote(m.quotes); header(); break;
    case 'watchlists': watch.setDoc(m.watchlists); break;
    case 'only_futures': S.onlyFutures = new Set(m.only_futures); break;   // the listings came in: a bare ZB charts as ZB1!
    case 'levels': if (m.levels) S.levels[m.symbol] = m.levels; else delete S.levels[m.symbol]; if (m.symbol === S.symbol) { drawLevels(); loadPlanLevels(); } ixLevelsMsg(m.symbol); break;
    case 'alerts': S.alerts = m.alerts; renderAlerts(); drawings.update(); break;
    case 'drawing': case 'drawing_deleted': drawings.onMessage(m); break;
    case 'roll_shift': if (typeof rollShift !== 'undefined') rollShift.onMessage(m); break;   // a roll recorded, its spread found, or its lines moved (rollshift.js)
    case 'ifthen':   // a block saved on another device (also while ifRequest's answer is on its way)
      if ($('#al-src').value === 'ifthen' && !$('#al-dlg').hidden && dlg.sym === m.symbol) { dlg.ifBlock = m.rows; ifDlgRender(); }   // an open alert dialog's rows
      if (m.symbol === S.symbol) {
        ifHeard += 1;
        S.ifData = { ...(S.ifData || {}), rows: m.rows, updated: m.updated };
        ifTake();
        amtLayout();
        ifPrim.update();
        renderPlanIf(false);
        renderIfInfo();
      }
      break;
    case 'indicators':   // settings saved on this or another device
      indSaved(m);
      indHeard?.push(m);
      indCache();
      indApply();
      indDlg.refresh();
      if (m.key === 'lines' && m.symbol === indSym('lines')) renderPlanLines(false);
      break;
    case 'indicators_left': S.ind.left = m.left; indCache(); renderLlLeft(); break;   // dismissed on another device
    case 'amt_levels': if (m.symbol === S.symbol) { S.lvStatus = m.status; renderPlanLevels(false); } break;
    case 'alert_sent': {   // where an alert went, once it has (an alert on Interactive Brokers data: its note)
      const ev = S.events.find((e) => (m.id != null ? e.id === m.id : e.ts === m.ts));
      if (ev) { Object.assign(ev, { delivered: m.delivered, note: m.note }); renderEvents(); }
      break;
    }
    case 'alert':
      S.events.unshift(m.event); renderEvents();
      if (TK_CELL !== null) break;   // the page around the charts announces it once
      if (m.event.alert_id != null) firedShow(m.event); else toast(m.event.message);
      // not before the page is first tapped or clicked: the browser refuses it then, and logs an error (a page just
      // reloaded, a layout's page whose charts take the clicks)
      if (navigator.userActivation?.hasBeenActive !== false) navigator.vibrate?.(200);
      chime(alertSound(m.event));
      break;
    case 'workspaces': if (workspaces) workspaces.heard(m); break;
    case 'journal': if (typeof journalHeard === 'function') journalHeard(m); break;   // tags, notes, settings or practice trades changed (journal.js)
    case 'calendar': if (calOpen() || S.st.econ || newsOn()) calLoad(); break;
    case 'headlines': if (typeof heads !== 'undefined') heads.onMessage(m); break;   // headlines.js
    case 'templates': tplLoad(); break;
    case 'branding': applyBrand(m.branding); break;
    case 'connections': notifyStatus(m.notify); shareLoad(); if (!$('#cn-dlg').hidden) cnPoll(); break;
    case 'trades': onTrades(m); break;
    case 'fill': onFill(m); break;
    case 'error':
      if (m.op === 'sub' && htfError(m)) break;   // a higher timeframe's bars: said in its copies' legend
      if (m.op === 'sub' && m.id === S.subId) { splashSay(`The chart didn't load: ${m.message}`, true); loadNote(m.message); }
      if (m.op === 'amt' && m.id === S.subId) amtAnswered();
      toast(m.message);
      break;
  }
}

// ---- alert sounds: a short chime when an alert fires, made here (no sound files), on this device -------------------
// Price and drawn-line alerts: two notes; levels, studies, indicators, AMT and gaps: three rising; news warnings: four.
const TONES = { price: [[880, 0, 0.14], [1318.5, 0.15, 0.3]], level: [[659.3, 0, 0.12], [987.8, 0.13, 0.12], [1318.5, 0.26, 0.3]],
  news: [[523.3, 0, 0.1], [523.3, 0.16, 0.1], [523.3, 0.32, 0.1], [784, 0.48, 0.35]] };
const soundOn = () => local.get('sndOn', '1') === '1';
let actx = null;
function audioCtx() {   // browsers let a page play sound only after a click or tap on it: made on the first one
  if (!actx) { const A = window.AudioContext || window.webkitAudioContext; if (!A) return null; actx = new A(); }
  if (actx.state === 'suspended') actx.resume().catch(() => {});
  return actx;
}
document.addEventListener('pointerdown', () => { if (soundOn()) audioCtx(); }, { capture: true, passive: true });
function alertSound(ev) {
  if (ev.kind === 'headline') return 'news';   // a word alert on the headlines
  if (ev.alert_id == null) return / impact\)/.test(ev.message || '') ? 'news' : 'level';   // the calendar's warnings; AMT, gaps
  const a = S.alerts.find((x) => x.id === ev.alert_id);
  return !a || a.kind === 'price' || a.kind === 'line' ? 'price' : 'level';
}
function chime(kind, force = false) {
  if (!force && !soundOn()) return;
  const a = audioCtx(), vol = Number(local.get('sndVol', '60')) / 100;
  if (!a || vol <= 0) return;
  for (const [f, at, len] of TONES[kind] || TONES.price) {
    const o = a.createOscillator(), g = a.createGain(), t = a.currentTime + at;
    o.type = 'sine';
    o.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(0.5 * vol, t + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0001, t + len);
    o.connect(g).connect(a.destination);
    o.start(t);
    o.stop(t + len + 0.02);
  }
}
$('#snd-on').checked = soundOn();
$('#snd-vol').value = local.get('sndVol', '60');
$('#snd-on').onchange = (e) => { local.set('sndOn', e.target.checked ? '1' : '0'); if (e.target.checked) chime('price'); };
$('#snd-vol').onchange = (e) => { local.set('sndVol', e.target.value); chime('price', true); };
let sndDemo = 0;
$('#snd-test').onclick = () => { chime(['price', 'level', 'news'][sndDemo++ % 3], true); };

function setConn(ok) {   // the page's own connection; the dot is feedlight.js's (its trouble: green or red as before it)
  try { if (typeof feedLight !== 'undefined') { feedLight.link(ok); return; } } catch (e) { console.error('feedlight.js', e); }
  $('#conn').classList.toggle('ok', ok);
  $('#conn-btn').title = `${ok ? 'Connected to the server' : 'Not connected to the server'} · Connections: data feeds, keys, alert channels`;
}
function notifyStatus(ch) {
  const names = { app: 'app notifications', discord: 'Discord', ntfy: 'ntfy' };
  $('#notify-status').textContent = ch.length ? `Alerts go to: ${ch.map((c) => names[c] || c).join(', ')}` : 'No alert channels set: alerts show here only.';
}

// ---- Connections: the data feeds, data keys and alert channels, set here (saved on the server) or in .env ---------
const cn = { list: [], timer: 0 };
function cnEl(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'dataset') Object.assign(e.dataset, v); else if (k in e) e[k] = v; else e.setAttribute(k, v);
  }
  e.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
  return e;
}
// A key, webhook or token being typed: dots, as a password's, but no password field. The browser takes any password field
// for a sign-in: it offered to save the key, with the port typed above it or the symbol typed next as its username ("Save
// your password?" for a stock in Edge). Only the sign-in and the setup guide's password are ones, each in a form with its username.
const SECRET_TYPE = globalThis.CSS?.supports?.('-webkit-text-security', 'disc') ? 'text' : 'password';
function cnSecret(props = {}) {
  const e = cnEl('input', { type: SECRET_TYPE, className: 'secret', autocomplete: 'off', spellcheck: false, ...props });
  for (const [k, v] of [['autocapitalize', 'off'], ['autocorrect', 'off'], ['writingsuggestions', 'false']]) e.setAttribute(k, v);   // typed as it is
  return e;
}
async function cnOpen() {
  $('#cn-dlg').hidden = false;
  try { cnRender((await api('GET', '/api/connections')).connections); } catch (e) { fail(e); }
  clearInterval(cn.timer);
  cn.timer = setInterval(cnPoll, 3000);
}
function cnClose() { $('#cn-dlg').hidden = true; clearInterval(cn.timer); }
async function cnPoll() {
  if ($('#cn-dlg').hidden) { clearInterval(cn.timer); return; }
  try {
    const list = (await api('GET', '/api/connections')).connections;
    const ids = (l) => l.map((x) => x.id + (x.install ? x.install + x.status : '')).join();   // a plugin added or removed, a package installed: drawn again, unless you're typing
    if (ids(list) !== ids(cn.list) && !$('#cn-list').contains(document.activeElement) && !$('#cn-list .cn-card.draft')) { cnRender(list); cnDots(); return; }
    list.forEach(cnHead);
    for (const c of list) { const i = cn.list.findIndex((x) => x.id === c.id); if (i >= 0) cn.list[i] = { ...cn.list[i], state: c.state, status: c.status }; }
    cnDots();
  } catch { /* the next poll */ }
}
function cnHead(c) {   // the parts that change by themselves: state, status, On, its info line
  const card = $(`#cn-list .cn-card[data-id="${c.id}"]:not(.draft)`);   // a draft keeps what is being typed and ticked
  if (!card) return;
  card.querySelector('.cn-dot').className = `cn-dot ${c.state}`;
  card.querySelector('.cn-status').textContent = c.status;
  const info = card.querySelector('.cn-info');
  if (info) info.textContent = c.info || '';
  const on = card.querySelector('.cn-on input');
  const f = c.fields.find((x) => x.key === 'enabled');
  if (on && f && document.activeElement !== on) on.checked = !!f.value;
}
// One list per kind (Futures feed, Quotes, Data, Alerts and Discord, App), each folding open or shut; folded, it shows
// what is on. Its + adds what isn't listed yet, or another Discord channel, chart-post channel or ntfy topic.
const cnOpenGroups = () => { try { return JSON.parse(localStorage.getItem('cnOpen') || '[]'); } catch { return []; } };
function cnRender(list) {
  cn.list = list;
  const box = $('#cn-list'), open = cnOpenGroups(), top = box.scrollTop;
  box.replaceChildren();
  for (const g of [...new Set(list.map((c) => c.group))]) {
    const items = list.filter((c) => c.group === g), shown = items.filter((c) => c.listed);
    const add = cnAddable(items);
    const plus = add.length ? cnEl('button', { type: 'button', className: 'cn-add', textContent: '+', title: `Add to ${g}`, 'aria-label': `Add to ${g}`,
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); showMenu(r.left, r.bottom + 4, cnAddable(items)); } }) : null;
    const sec = cnEl('details', { className: 'cn-sec', dataset: { group: g } },
      cnEl('summary', {}, cnEl('b', { textContent: g }), cnEl('span', { className: 'cn-dots' }), plus),
      cnEl('div', { className: 'cn-sec-body' }, ...shown.map((c) => cnCard(c)), shown.length ? null : cnEl('p', { className: 'cn-about', textContent: 'Nothing here yet: + adds one.' })));
    sec.open = open.includes(g) || shown.some((c) => c.state === 'error');   // one failing: open, without remembering it
    sec.querySelector('summary').addEventListener('click', () => {   // opened or shut by hand: kept that way
      const now = cnOpenGroups().filter((x) => x !== g);
      try { localStorage.setItem('cnOpen', JSON.stringify(sec.open ? now : [...now, g])); } catch { /* private mode */ }
    });
    box.append(sec);
  }
  cnDots();
  box.scrollTop = top;
}
function cnDots() {   // on each list's fold: what is on, with its state
  // the simulator (not a card: CHART_FEED=sim) feeds the futures and the quotes: said, not "none on"
  const sim = cn.list.some((c) => c.id === 'ninjatrader' && /^Simulator running/.test(c.status || ''));
  for (const sec of $('#cn-list').querySelectorAll('.cn-sec')) {
    const on = cn.list.filter((c) => c.group === sec.dataset.group && c.listed && c.state !== 'off');
    const none = sim && ['Futures feed', 'Quotes'].includes(sec.dataset.group)
      ? cnEl('span', { title: 'Invented trades and quotes (CHART_FEED=sim in .env)' }, cnEl('i', { className: 'cn-dot ok' }), 'Simulator')
      : cnEl('span', { className: 'dim', textContent: 'none on' });
    sec.querySelector('.cn-dots').replaceChildren(...(on.length ? on.map((c) => cnEl('span', { title: c.status },
      cnEl('i', { className: `cn-dot ${c.state}` }), c.title)) : [none]));
  }
}
function cnAddable(items) {   // what a list's + offers
  const out = [];
  for (const c of items) {
    if (c.extra) continue;
    if (c.unavailable) out.push({ label: `${c.title} (not built yet)`, disabled: true, fn() {} });
    else if (!c.listed && !$(`#cn-list .cn-card[data-id="${c.id}"]`)) out.push({ label: c.title, fn: () => cnDraft(c) });
    else if (c.multi && c.state !== 'off' && items.filter((x) => x.type === c.type).length < 12) out.push({ label: c.multi, fn: () => cnDraft(c, true) });
  }
  return out;
}
function cnDraft(c, another = false) {   // a new card at the top of its list: fill it in, Test, Save (or Cancel)
  const sec = $(`#cn-list .cn-sec[data-group="${c.group}"]`);
  if (!sec) return;
  sec.open = true;
  const item = another ? { ...c, id: '', title: c.multi, name: '', extra: true, listed: false, state: 'off', status: 'New',
    fields: c.fields.filter((f) => f.key !== 'enabled').map((f) => ({ ...f, set: false, saved: false, env: false, source: '',
      ...(f.type === 'bool' ? { value: false } : {}) })) } : c;   // a new channel's Private channel tick starts off
  const card = cnCard(item, true);
  sec.querySelector('.cn-sec-body > p.cn-about')?.remove();
  sec.querySelector('.cn-sec-body').prepend(card);
  card.scrollIntoView({ block: 'nearest' });
  card.querySelector('input:not([type=checkbox]), select')?.focus();
}
async function cnRefresh(id, note) {   // the lists again (one added or removed), a note on that card
  try { cnRender((await api('GET', '/api/connections')).connections); } catch (e) { fail(e); return; }
  const m = id && $(`#cn-list .cn-card[data-id="${id}"] .cn-msg`);
  if (m) { m.className = 'cn-msg ok'; m.textContent = note; m.closest('.cn-card').scrollIntoView({ block: 'nearest' }); }
}
async function cnRemove(c) {
  const what = c.extra ? `${c.title} (${c.kind})` : c.title;
  if (await ask({ title: `${c.extra ? 'Delete' : 'Remove'} ${what}?`, input: false, ok: c.extra ? 'Delete' : 'Remove', danger: true,
    message: c.extra ? 'Its URL is deleted from this server.' : 'Its keys and URLs saved here are cleared and it is turned off.' }) == null) return;
  try { await api('DELETE', `/api/connections/${c.id}`); toast(`${c.extra ? 'Deleted' : 'Removed'} ${what}`); await cnRefresh(); } catch (e) { fail(e); }
}
function cnCard(c, draft = false) {
  const on = c.fields.find((f) => f.key === 'enabled');
  const card = cnEl('section', { className: `cn-card${draft ? ' draft' : ''}`, dataset: { id: c.id || 'new' } });
  const toggle = on && !c.locked ? cnEl('label', { className: 'cn-on', title: 'On or off; applies at once' },
    cnEl('input', { type: 'checkbox', checked: !!on.value, onchange: (e) => (draft ? null : cnSave(c.id, { enabled: e.target.checked })) }), ' On') : null;
  card.append(cnEl('div', { className: 'cn-hd' }, cnEl('span', { className: `cn-dot ${c.state}` }), cnEl('b', { textContent: c.title }),
    c.multi && (c.name || c.extra) && !draft ? cnEl('small', { className: 'cn-kind', textContent: c.kind }) : null,
    cnEl('span', { className: 'cn-status', textContent: c.status }), toggle));
  card.append(cnEl('p', { className: 'cn-about', textContent: c.about }));
  if (c.locked) card.append(cnEl('p', { className: 'cn-lock', textContent: c.locked }));
  if (c.locked && c.id === 'ninjatrader') card.append(cnEl('div', { className: 'cn-ft' }, cnEl('button', { type: 'button', textContent: 'Leave the simulator…', onclick: leaveSim })));
  if (c.info) card.append(cnEl('p', { className: 'cn-about cn-info', textContent: c.info }));
  if (c.addon) card.append(cnAddon(c.addon));
  const named = c.multi && (c.extra || c.name || cn.list.some((x) => x.type === c.type && x.extra));   // a name once there are two
  const fields = [...(named ? [{ key: 'name', type: 'text', label: 'Name', value: c.name || '',
    note: c.type === 'discord_charts' ? 'shown in the Post to Discord menu' : 'shown in these lists' }] : []),
    ...c.fields.filter((f) => f.key !== 'enabled')];
  if (c.install?.length) card.append(cnInstall(c));
  if (c.unavailable) return card;
  if (c.push) { card.append(pushPart(c)); return card; }
  if (c.backup) { card.append(backupPart(c)); return card; }
  if (c.login) { card.append(loginPart(c)); return card; }
  if (c.branding) { card.append(brandingPart(c)); return card; }
  if (c.instruments) { card.append(instrumentsPart(c)); return card; }
  if (c.symbol_list) { card.append(symbolsPart(c)); return card; }
  if (c.jigsaw && typeof jigsawPart === 'function') { card.append(jigsawPart(c, card, draft)); return card; }
  const inputs = {};
  for (const f of fields) {
    let input;
    const extra = [];
    if (f.type === 'choice') {
      input = cnEl('select', {}, ...f.options.map(([v, label]) => cnEl('option', { value: String(v), textContent: label, selected: v === f.value })));
    } else if (f.type === 'bool') {   // a tick (a Discord channel's "Private channel: only you can see it")
      input = cnEl('input', { type: 'checkbox', checked: !!f.value });
    } else if (f.type === 'secret') {
      const where = f.source === 'app' ? 'saved here' : f.source === '.env' ? 'from .env' : '';
      input = cnSecret({ placeholder: f.set ? `set (${where}) · paste to replace` : 'not set' });
      if (f.set && !draft) extra.push(cnEl('button', { type: 'button', className: 'link', textContent: 'Clear', title: 'No value, whatever .env says',
        onclick: () => cnSave(c.id, { [f.key]: '' }) }));
      if (f.saved && f.env) extra.push(cnEl('button', { type: 'button', className: 'link', textContent: 'Use .env', title: "Forget the one saved here; .env's applies",
        onclick: () => cnSave(c.id, { [f.key]: null }) }));
    } else {
      input = cnEl('input', { value: f.value ?? '', inputMode: f.type === 'int' ? 'numeric' : 'text', autocomplete: 'off', spellcheck: false });
      if (f.type === 'int') { input.type = 'number'; input.min = f.min; input.max = f.max; input.step = 1; }
      if (f.key === 'name') { input.maxLength = 40; input.placeholder = `e.g. ${c.type === 'discord_charts' ? 'Charts room' : 'Scalps'}`; }
    }
    input.setAttribute('aria-label', `${c.title} ${f.label}`);
    inputs[f.key] = { f, input };
    const tick = f.type === 'bool';   // its words beside the box, in the value's column
    card.append(cnEl('label', { className: `cn-fld${tick ? ' cn-tick' : ''}` }, cnEl('span', { textContent: tick ? '' : f.label }),
      cnEl('span', { className: 'cn-in' }, input, ...(tick ? [cnEl('span', { textContent: f.label })] : []), ...extra),
      f.note ? cnEl('small', { textContent: f.note }) : null));
  }
  const msg = cnEl('span', { className: 'cn-msg' });
  const changed = () => {   // what was typed or picked, as the server takes it
    const out = {};
    for (const [k, { f, input }] of Object.entries(inputs)) {
      if (f.type === 'bool') { if (draft || input.checked !== !!f.value) out[k] = input.checked; continue; }
      const v = input.value.trim();
      if (f.type === 'secret') { if (v) out[k] = v; continue; }
      const val = f.type === 'int' ? Number(v) : f.type === 'choice' ? (typeof f.value === 'number' ? Number(v) : v) : v;
      if (draft || val !== f.value) out[k] = val;   // a new one: all as shown (a plugin's may start from another card's)
    }
    if (draft && on) out.enabled = card.querySelector('.cn-on input').checked;
    return out;
  };
  const url = c.fields.find((f) => f.type === 'secret');
  const test = cnEl('button', { type: 'button', textContent: 'Test', onclick: async () => {
    const body = changed();
    if (draft && c.extra && url && !body[url.key]) { msg.className = 'cn-msg bad'; msg.textContent = `Paste the ${url.label} first`; return; }
    msg.className = 'cn-msg'; msg.textContent = 'Testing…'; test.disabled = true;
    try {
      const r = await api('POST', `/api/connections/${c.id || c.type}/test`, body);
      msg.className = `cn-msg ${r.ok ? 'ok' : 'bad'}`; msg.textContent = r.message;
    } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; }
    test.disabled = false;
  } });
  const save = Object.keys(inputs).length || draft ? cnEl('button', { type: 'button', className: 'primary', textContent: draft ? 'Add' : 'Save', onclick: async () => {
    const body = changed();
    if (draft && c.extra) {   // another channel: the server gives it its id
      try { const n = await api('POST', '/api/connections', { type: c.type, ...body }); await cnRefresh(n.id, 'Added'); } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; }
      return;
    }
    if (!Object.keys(body).length) { msg.className = 'cn-msg'; msg.textContent = 'Nothing changed'; return; }
    if (draft) { try { await api('PUT', `/api/connections/${c.id}`, body); await cnRefresh(c.id, 'Added'); } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; } return; }
    cnSave(c.id, body);
  } }) : null;
  const cancel = draft ? cnEl('button', { type: 'button', textContent: 'Cancel', onclick: () => { card.remove(); cnDots(); } }) : null;
  const remove = !draft && (c.extra || !c.main) ? cnEl('button', { type: 'button', className: 'link cn-rm',   // any shown that isn't a main one
    textContent: c.extra ? 'Delete' : 'Remove from list', onclick: () => cnRemove(c) }) : null;
  card.append(cnEl('div', { className: 'cn-ft' }, remove, msg, cancel, test, save));
  return card;
}
function cnAddon(a) {   // the NinjaTrader add-on: its download, and the steps when the one running is older
  const link = cnEl('a', { href: a.file, download: 'TatankaChartFeed.cs', textContent: `Download the add-on (version ${a.version})` });
  if (!a.old) return cnEl('p', { className: 'cn-about' }, link);
  return cnEl('div', { className: 'cn-lock' }, cnEl('b', { textContent: 'The add-on in NinjaTrader is older than this server. To update it:' }),
    cnEl('ol', {}, cnEl('li', { textContent: 'On the PC with NinjaTrader, double-click update.cmd in the Tatanka Charts folder (it copies it in). Or:' }),
      cnEl('li', {}, link, cnEl('span', { textContent: ', then put it in Documents\\NinjaTrader 8\\bin\\Custom\\AddOns (replace the old one).' })),
      cnEl('li', { textContent: 'In NinjaTrader: New > NinjaScript Editor, press F5. This card turns green when it reconnects.' })));
}
function cnInstall(c) {   // the Python packages its plugin needs: pip on the server, then it starts by itself
  const busy = c.status.startsWith('Installing') && !c.status.includes('failed');
  const label = `Install ${c.install.map((x) => x.split(/[<>=!~[]/)[0]).join(', ')}`;   // the names; the versions are in the status
  const btn = cnEl('button', { type: 'button', className: 'primary', disabled: busy, textContent: busy ? 'Installing…' : label,
    onclick: async () => {
      btn.disabled = true; btn.textContent = 'Installing…';
      try { await api('POST', `/api/connections/${c.id}/install`); cnPoll(); } catch (e) { btn.disabled = false; btn.textContent = label; fail(e); }
    } });
  return cnEl('div', { className: 'cn-ft' }, cnEl('span', { className: 'cn-msg', textContent: 'Installed on this server; stays through updates.' }), btn);
}
// ---- branding (Connections > Branding): the app's name and logo, and "Powered by" on chart pictures, from the server
const BRAND = { name: 'Tatanka', powered: true, logo: false, logo_v: 0 };
let brand = { ...BRAND };
const brandLogo = (b) => (b.logo ? `/api/branding/logo?v=${b.logo_v}` : 'icons/mark.png');
function applyBrand(b) {
  brand = { ...BRAND, ...b };
  const a = $('#brand'), img = a.querySelector('img'), own = brand.name !== BRAND.name;
  a.querySelector('span').textContent = brand.name.toUpperCase();
  a.title = img.alt = own ? brand.name : 'Tatanka Trading';
  if (img.getAttribute('src') !== brandLogo(brand)) img.src = brandLogo(brand);
  document.title = `${brand.name} Charts`;
  document.querySelector('meta[name="apple-mobile-web-app-title"]')?.setAttribute('content', brand.name);
  $('#login-h').textContent = `${brand.name} Charts`;
}
async function brandLoad() {   // the last one seen at once (no flash of the built-in one), then the server's
  try { const b = JSON.parse(localStorage.getItem('brand') || 'null'); if (b) applyBrand(b); } catch { /* private mode */ }
  try {
    const b = await (await fetch('/api/branding')).json();
    applyBrand(b);
    try { localStorage.setItem('brand', JSON.stringify(b)); } catch { /* private mode */ }
  } catch { /* the built-in one stays */ }
}
function brandingPart(c) {
  const b = c.branding, box = cnEl('div', { className: 'cn-push' });
  const msg = cnEl('span', { className: 'cn-msg' });
  const say = (text, ok) => { msg.className = `cn-msg ${ok ? 'ok' : 'bad'}`; msg.textContent = text; };
  const text = (v, label, max) => cnEl('input', { value: v, maxLength: max, autocomplete: 'off', spellcheck: false, 'aria-label': label });
  const row = (label, input, note) => cnEl('label', { className: 'cn-fld' }, cnEl('span', { textContent: label }),
    cnEl('span', { className: 'cn-in' }, ...[input].flat()), note ? cnEl('small', { textContent: note }) : null);
  const name = text(b.name, 'Name', 24), powered = cnEl('input', { type: 'checkbox', checked: b.powered });
  const file = cnEl('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', hidden: true });
  const preview = cnEl('img', { className: 'cn-logo', src: brandLogo(b), alt: '' });
  let logo;   // undefined: as it is; a data URL: the new one; null: the built-in one
  file.onchange = () => {
    const f = file.files[0];
    if (!f) return;
    if (f.size > 200_000) { say('The logo can be up to 200 KB', false); file.value = ''; return; }
    const r = new FileReader();
    r.onload = () => { logo = r.result; preview.src = logo; say('Save to use it', true); };
    r.readAsDataURL(f);
  };
  const pick = cnEl('button', { type: 'button', textContent: 'Choose…', title: 'A PNG, JPEG or WebP up to 200 KB; about 28 px high in the header', onclick: () => file.click() });
  const builtIn = cnEl('button', { type: 'button', className: 'link', textContent: 'Use the built-in one', hidden: !b.logo,
    onclick: () => { logo = null; file.value = ''; preview.src = 'icons/mark.png'; say('Save to use it', true); } });
  const save = cnEl('button', { type: 'button', className: 'primary', textContent: 'Save', onclick: async () => {
    const body = { name: name.value, powered: powered.checked };
    if (logo !== undefined) body.logo = logo;
    save.disabled = true;
    try {
      applyBrand(await api('PUT', '/api/branding', body));
      const card = cnCard((await api('GET', '/api/connections')).connections.find((x) => x.id === 'branding'));
      $('#cn-list .cn-card[data-id="branding"]')?.replaceWith(card);
      const m = card.querySelector('.cn-msg'); m.className = 'cn-msg ok'; m.textContent = 'Saved';
    } catch (e) { say(e.message, false); save.disabled = false; }
  } });
  const reset = cnEl('button', { type: 'button', textContent: 'Defaults', title: 'Tatanka: the built-in name and logo, "Powered by" on', onclick: () => {
    name.value = BRAND.name; powered.checked = BRAND.powered;
    if (b.logo) { logo = null; preview.src = 'icons/mark.png'; }
    say('Save to use them', true);
  } });
  const rows = [row('Name', name, 'In the header, the sign-in and the tab: "<name> Charts"'), row('Logo', [preview, pick, builtIn, file])];
  box.append(...rows, cnEl('label', { className: 'chk' }, powered, ' "Powered by Tatanka Charts" on chart pictures'),
    cnEl('div', { className: 'cn-ft' }, msg, reset, save));
  return box;
}
// Instruments: the futures charted from this server's own trades. Edited here, saved on the server, used after a restart
// (Docker starts it again by itself).
// Symbol list: what the search finds, per type, and each source (built in, Nasdaq, Coinbase, the connected feeds).
const SYM_SRC = { builtin: 'Built in (futures, indices, forex, crypto, FRED)', nasdaq: "Nasdaq's US listings (stocks, ETFs)",
  coinbase: 'Coinbase (crypto)', alpaca: 'Alpaca (US stocks, OTC too)', yahoo: 'Found on Yahoo by searches', fred: 'Found on FRED by searches' };
const SYM_TYPE = { stock: 'stocks', etf: 'ETFs', fund: 'funds', future: 'futures', index: 'indices', forex: 'forex', crypto: 'crypto', economic: 'economic', data: 'your data' };
function symbolsPart(c) {
  const box = cnEl('div', { className: 'cn-push' });
  const types = cnEl('p', { className: 'cn-about' }), list = cnEl('ul', { className: 'cn-devs' }), msg = cnEl('span', { className: 'cn-msg' });
  const name = (src) => SYM_SRC[src] || (src.startsWith('plugin:') ? (cn.list.find((x) => x.id === src.slice(7))?.title || src.slice(7)) : src);
  const load = async () => {
    try {
      const st = await api('GET', '/api/symbols/status');
      types.textContent = Object.entries(st.counts).sort((a, b) => b[1] - a[1]).map(([t, n]) => `${n.toLocaleString()} ${SYM_TYPE[t] || t}`).join(' · ');
      list.replaceChildren(...st.sources.map((s) => cnEl('li', {}, cnEl('span', { textContent: name(s.source) }),
        cnEl('small', { textContent: `${s.rows.toLocaleString()}${s.refreshed ? ` · updated ${ax.md.format(s.refreshed * 1000)}` : ''}${s.error ? ` · failed: ${s.error}` : ''}` }))));
    } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; }
  };
  const now = cnEl('button', { type: 'button', className: 'primary', textContent: 'Update now', onclick: async () => {
    now.disabled = true; msg.className = 'cn-msg'; msg.textContent = 'Updating…';
    try { await api('POST', '/api/symbols/refresh'); } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; now.disabled = false; return; }
    setTimeout(async () => { await load(); msg.className = 'cn-msg ok'; msg.textContent = 'Updated (big lists take a minute)'; now.disabled = false; }, 4000);
  } });
  box.append(types, list, cnEl('div', { className: 'cn-ft' }, msg, now));
  load();
  return box;
}
function instrumentsPart(c) {
  const box = cnEl('div', { className: 'cn-push' });
  const list = cnEl('div', { className: 'inst-list' }), msg = cnEl('span', { className: 'cn-msg' });
  const say = (text, ok) => { msg.className = `cn-msg ${ok ? 'ok' : 'bad'}`; msg.textContent = text; };
  const ft = cnEl('div', { className: 'cn-ft' });
  let st = null, rows = [], open = -1, dirty = false, picking = false;
  const pick = cnEl('div', { className: 'inst-pick' });
  // + Instrument: CME futures with their specs (config/futures.json), found by symbol or name; Other… for the rest
  function picker() {
    if (!picking) { pick.replaceChildren(); return; }
    const q = cnEl('input', { type: 'search', placeholder: 'Search: RTY, gold, yen, 10-year…', autocomplete: 'off', spellcheck: false, 'aria-label': 'Search futures' });
    const box = cnEl('div', { className: 'inst-cat' });
    const fill = () => {
      const t = q.value.trim().toLowerCase(), have = new Set(rows.map((r) => r.symbol));
      const hits = st.catalog.filter((c) => !have.has(c.symbol) && (!t || c.symbol.toLowerCase().startsWith(t) || `${c.name} ${c.group}`.toLowerCase().includes(t)));
      let group = '';
      const out = [];
      for (const c of hits) {
        if (c.group !== group) { group = c.group; out.push(cnEl('div', { className: 'inst-grp', textContent: group })); }
        out.push(cnEl('button', { type: 'button', className: 'inst-opt', onclick: () => {
          const { group: _g, ...row } = c;
          rows.push(row); dirty = true; q.value = ''; render(); say(`${c.symbol} added: Save to use it`, true);
        } }, cnEl('b', { textContent: c.symbol }), cnEl('span', { className: 'inst-txt' }, cnEl('span', { textContent: c.name }), cnEl('small', { textContent: line(c) }))));
      }
      if (!hits.length) out.push(cnEl('p', { className: 'cn-about', textContent: t ? 'None of the listed futures match: Other… types one in.' : 'Every listed future is added.' }));
      box.replaceChildren(...out);
    };
    q.oninput = fill;
    const other = cnEl('button', { type: 'button', className: 'link', textContent: 'Other… (type it in)', onclick: () => {
      rows.push({ symbol: q.value.trim().toUpperCase().slice(0, 6), name: '', tick_size: null, point_value: null, rth: null, calendar: 'equity' });
      picking = false; open = rows.length - 1; dirty = true; render(); list.querySelector('.inst-row.open input')?.focus();
    } });
    pick.replaceChildren(cnEl('div', { className: 'inst-q' }, q, other), box);
    fill();
  }
  const num = (v) => (v === '' || v == null ? null : Number(v));
  const plain = (x, group = false) => Number(x).toLocaleString('en-US', { maximumFractionDigits: 10, useGrouping: group });   // 0.0000005, not 5e-7
  const rolls = (r) => (!r.contract || r.contract === 'volume' ? '' : r.contract === 'dates' ? ' (NinjaTrader dates)' : ' (fixed)');
  const line = (r) => `${plain(r.tick_size)} tick · $${plain(r.point_value, true)}/pt${r.rth ? ` · RTH ${r.rth[0]}-${r.rth[1]}` : ''}${r.calendar && r.calendar !== 'equity' ? ` · ${r.calendar} holidays` : ''}${st.contracts?.[r.symbol] ? ` · ${st.contracts[r.symbol]}${rolls(r)}` : rolls(r)}`;
  function contractPick(r) {   // volume (the default), dates, or a fixed month "MM-YY"
    const mode = !r.contract || r.contract === 'volume' ? 'volume' : r.contract === 'dates' ? 'dates' : 'month';
    const sel = cnEl('select', { 'aria-label': 'Contract' }, ...[['volume', 'By volume'], ['dates', "NinjaTrader's roll dates"], ['month', 'A fixed month']]
      .map(([v, t]) => cnEl('option', { value: v, textContent: t, selected: v === mode })));
    const month = cnEl('input', { value: mode === 'month' ? r.contract : '', placeholder: 'MM-YY, e.g. 03-27', maxLength: 5, hidden: mode !== 'month', autocomplete: 'off', 'aria-label': 'Contract month' });
    sel.onchange = () => { month.hidden = sel.value !== 'month'; r.contract = sel.value === 'month' ? (month.value.trim() || undefined) : sel.value === 'volume' ? undefined : 'dates'; dirty = true; render(false); if (!month.hidden) month.focus(); };
    month.oninput = () => { r.contract = month.value.trim() || undefined; dirty = true; render(false); };
    return cnEl('span', { className: 'inst-rth' }, sel, month);
  }
  function editor(r, i) {
    const f = (label, input, note) => cnEl('label', { className: 'cn-fld' }, cnEl('span', { textContent: label }), cnEl('span', { className: 'cn-in' }, input),
      note ? cnEl('small', { textContent: note }) : null);
    const inp = (key, props = {}, conv = (v) => v) => {
      const e = cnEl('input', { value: r[key] ?? '', autocomplete: 'off', spellcheck: false, ...props });
      e.oninput = () => { r[key] = conv(e.value.trim()); dirty = true; render(false); };
      return e;
    };
    const rth = (k) => {
      const e = cnEl('input', { type: 'time', step: 60, value: r.rth?.[k] ?? '', 'aria-label': k ? 'RTH end' : 'RTH start' });
      e.onchange = () => { const v = [...(r.rth || ['', ''])]; v[k] = e.value; r.rth = v[0] || v[1] ? v : null; dirty = true; render(false); };
      return e;
    };
    const cal = cnEl('select', {}, ...st.calendars.map((g) => cnEl('option', { value: g, textContent: g, selected: (r.calendar || 'equity') === g })));
    cal.onchange = () => { r.calendar = cal.value; dirty = true; render(false); };
    return cnEl('div', { className: 'inst-ed' },
      f('Symbol', inp('symbol', { maxLength: 6, placeholder: 'RTY' }, (v) => v.toUpperCase()), "the root, as NinjaTrader names it"),
      f('Name', inp('name', { maxLength: 40, placeholder: 'E-mini Russell 2000' })),
      f('Tick size', inp('tick_size', { type: 'number', step: 'any', min: 0, placeholder: '0.1' }, num)),
      f('Point value', inp('point_value', { type: 'number', step: 'any', min: 0, placeholder: '50' }, num), '$ per point'),
      f('RTH (CT)', cnEl('span', { className: 'inst-rth' }, rth(0), ' to ', rth(1)), 'regular hours, for RTH VWAP, profiles and the RTH view; empty for none'),
      f('Holidays', cal, "CME's holiday hours for that group (config/holidays.json)"),
      f('Sim price', inp('sim_price', { type: 'number', step: 'any', min: 0, placeholder: 'optional' }, num), 'where the simulator starts it'),
      f('Contract', contractPick(r), 'which month it charts: rolls to the next one after a session in which that one traded more; or on NinjaTrader\'s roll dates; or a month you pick'),
      f('Stale alert', cnEl('input', { type: 'checkbox', checked: !r.quiet, onchange: (e) => { r.quiet = !e.target.checked || undefined; dirty = true; render(false); } }),
        'an alert when its trades stop for 2 minutes in market hours; off for thin markets (and ones added by opening them)'));
  }
  function render(full = true) {
    if (full) {
      list.replaceChildren(...rows.map((r, i) => {
        const row = cnEl('div', { className: `inst-row${i === open ? ' open' : ''}` },
          cnEl('div', { className: 'inst-hd' }, cnEl('b', { textContent: r.symbol || 'new' }),
            cnEl('span', { className: 'inst-txt' }, cnEl('span', { textContent: r.name || '' }), cnEl('small', { textContent: r.tick_size && r.point_value ? line(r) : '' })),
            cnEl('button', { type: 'button', className: 'link', textContent: i === open ? 'Done' : 'Edit', onclick: () => { open = open === i ? -1 : i; render(); } }),
            cnEl('button', { type: 'button', className: 'link', textContent: '×', title: `Take ${r.symbol || 'it'} off the list (its stored data stays)`,
              onclick: () => { rows.splice(i, 1); open = -1; dirty = true; render(); } })),
          i === open ? editor(r, i) : null);
        return row;
      }));
    }
    const add = cnEl('button', { type: 'button', textContent: '+ Instrument', onclick: () => { picking = !picking; render(); pick.querySelector('input')?.focus(); } });
    const apply = async (state) => {   // the server takes a new list at a start: it restarts by itself, pages reload
      st = state;
      if (!st.pending) { load(st, 'Saved'); return; }
      say('Saved: applying (the server restarts, about 10 s; charts reconnect by themselves)…', true);
      try { await api('POST', '/api/server/restart'); await backAfterRestart(); } catch (e) { load(st, 'Saved'); say(`Saved, not applied yet: ${e.message}`, false); }
    };
    const fileBtn = st.source === 'app' ? cnEl('button', { type: 'button', textContent: "File's list", title: 'Back to config/instruments.json', onclick: async () => {
      try { await apply(await api('DELETE', '/api/instruments/config')); } catch (e) { say(e.message, false); }
    } }) : null;
    const save = cnEl('button', { type: 'button', className: dirty ? 'primary' : '', textContent: 'Save', disabled: !dirty, title: 'Saves and applies the list (the server restarts by itself)', onclick: async () => {
      try { await apply(await api('PUT', '/api/instruments/config', { instruments: rows, version: st.version })); }
      catch (e) {
        if (!/changed meanwhile/.test(e.message)) { say(e.message, false); return; }
        api('GET', '/api/instruments/config').then((x) => { load(x); say('The list changed on another device meanwhile (a future opened there?): here it is now. Make your change again.', false); }).catch(() => say(e.message, false));
      }
    } });
    const restart = st.pending && !dirty ? cnEl('button', { type: 'button', className: 'primary', textContent: 'Apply now', onclick: () => apply(st) }) : null;
    ft.replaceChildren(...[msg, add, fileBtn, save, restart].filter(Boolean));
    if (full) picker();
  }
  function load(state, note) {
    st = state; rows = st.instruments.map((r) => ({ ...r })); open = -1; dirty = false; picking = false; render();
    if (note) say(note, true);
  }
  box.append(list, pick, ft);
  api('GET', '/api/instruments/config').then((x) => load(x)).catch((e) => say(e.message, false));
  return box;
}
async function serverRestart() {
  if (await ask({ title: 'Restart the server?', input: false, ok: 'Restart',
    message: 'Charts reconnect in a few seconds. Docker starts it again by itself; a server started by hand needs starting again.' }) == null) return;
  try { await api('POST', '/api/server/restart'); } catch (e) { fail(e); return; }
  await backAfterRestart();
}
async function backAfterRestart(limit = 90e3, note = '') {   // the server stops and Docker starts it again: reload once it answers
  toast(note || 'Restarting…', note ? limit : undefined);   // a note stays up while it waits
  const t0 = Date.now();
  await new Promise((r) => setTimeout(r, 2500));
  while (Date.now() - t0 < limit) {
    try { if ((await fetch('/api/health', { cache: 'no-store' })).ok) { location.reload(); return; } } catch { /* still down */ }
    await new Promise((r) => setTimeout(r, 1500));
  }
  toast('The server did not come back: start it again (docker compose up -d, or the command you start it with)');
}
// ---- staying current by itself: a page from another version of the app (an update), or opened before the instrument
// list changed, reloads once nothing is being typed or set; installed apps on phones included. -----------------------
const APP_VERSION = document.querySelector('meta[name="app-version"]')?.content || '';
let appConfig = null;
function versionCheck(m) {
  const newer = APP_VERSION && m.version && m.version !== APP_VERSION;
  const changed = appConfig !== null && m.config && m.config !== appConfig;
  if (appConfig === null) appConfig = m.config || '';
  if (newer || changed) reloadWhenIdle(newer ? 'Updated' : 'Instruments changed', newer ? m.version : '');
}
async function swOn(version) {   // the service worker serves `version` now (or there is none): up to 10 s
  if (!version || !navigator.serviceWorker?.controller || !window.caches) return;
  navigator.serviceWorker.getRegistration().then((r) => r?.update()).catch(() => {});
  const ready = async () => { try { return (await caches.keys()).every((k) => k === `charts-${version}`); } catch { return true; } };
  for (let i = 0; i < 20 && !(await ready()); i += 1) await new Promise((r) => setTimeout(r, 500));   // the old one's cache goes when the new one takes over
}
function reloadWhenIdle(why, version = '') {
  if (reloadWhenIdle.armed) return;
  reloadWhenIdle.armed = true;
  toast(`${why}: reloading…`);
  const go = () => {   // not in the middle of typing or a dialog (unless the page isn't being looked at)
    // The whole page reloads: in a layout, that is the page around the charts and every chart in it.
    const top = window.top || window, docs = [top.document, ...Array.from(top.frames, (f) => { try { return f.document; } catch { return null; } })];
    const busy = docs.some((doc) => doc && ([...doc.querySelectorAll('.modal')].some((d) => !d.hidden) || doc.activeElement?.matches?.('input, textarea, select')));
    if (busy && document.visibilityState === 'visible') { setTimeout(go, 2000); return; }
    swOn(version).catch(() => {}).finally(() => (window.top || window).location.reload());
  };
  setTimeout(go, 1500);
}
// ---- first run: a fresh install opens a short setup guide (the password, where futures trades come from, alerts) ----
// over the simulator. Each step is in Connections too; "Not now" ends it. An install with data never sees it.
async function leaveSim() {
  if (await ask({ title: 'Leave the simulator?', input: false, ok: 'Leave and restart', danger: true,
    message: "Its invented trades and bars are deleted (a copy of the database is kept next to it) and the server restarts on the real feeds: NinjaTrader's add-on, and the feeds added under Futures feed." }) == null) return false;
  try { await api('POST', '/api/setup/leave-sim'); } catch (e) { fail(e); return false; }
  // the server deletes the trades before it answers again (setup.leave_sim): after weeks on the simulator, minutes
  await backAfterRestart(30 * 60e3, "Deleting the simulator's trades, then restarting (after weeks on it, minutes)…");
  return true;
}
const SETUP = ['welcome', 'password', 'feed', 'alerts'];
async function setupCheck() {
  if (TK_CELL !== null || setupCheck.done) return;
  setupCheck.done = true;
  try { const st = await api('GET', '/api/setup'); if (!st.done) setupShow(st); } catch { /* next load */ }
}
function setupShow(st) {
  let dlg = $('#setup-dlg');
  if (!dlg) {
    dlg = cnEl('div', { id: 'setup-dlg', className: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Set up' });
    dlg.addEventListener('keydown', (e) => e.stopPropagation());
    document.body.append(dlg);
  }
  dlg.hidden = false;
  const save = (step, done = false) => api('PUT', '/api/setup', { step, done }).catch(() => {});
  const close = () => { dlg.hidden = true; };
  const go = (k) => { st.step = Math.max(0, Math.min(SETUP.length - 1, k)); save(st.step); render(); };
  const finish = () => { save(st.step, true); close(); toast('Set up. Connections (the dot, top right) has every setting.'); };
  const btn = (text, fn, primary = false) => cnEl('button', { type: 'button', className: primary ? 'primary' : '', textContent: text, onclick: fn });
  const p = (text) => cnEl('p', { textContent: text });
  function render() {
    const name = SETUP[st.step], body = cnEl('div', { className: 'setup-body' }), ft = cnEl('div', { className: 'setup-ft' });
    const msg = cnEl('span', { className: 'cn-msg' });
    const dots = cnEl('div', { className: 'setup-dots' }, ...SETUP.map((_, i) => cnEl('i', { className: i === st.step ? 'on' : i < st.step ? 'past' : '' })));
    if (name === 'welcome') {
      body.append(cnEl('h3', { textContent: `Welcome to ${brand.name} Charts` }),
        p('It runs on the simulator now: invented futures trades, so every chart and study works before anything is connected.'),
        p('Three short steps connect your own: a password, where your futures trades come from, and where alerts go. Each one can be changed later in Connections (the dot at the top right).'));
      ft.append(btn('Not now', finish), btn('Start', () => go(1), true));
    } else if (name === 'password') {
      body.append(cnEl('h3', { textContent: 'A password' }));
      if (st.login) {
        body.append(p('Login is on: each phone and PC signs in once and stays signed in.'));
        ft.append(btn('Back', () => go(0)), btn('Next', () => go(2), true));
      } else {
        const pw = (label, auto) => cnEl('input', { type: 'password', autocomplete: auto, placeholder: label, 'aria-label': label });
        const a = pw('Password (8+ characters)', 'new-password'), b = pw('The same again', 'new-password');
        body.append(p('Each phone and PC signs in once and stays signed in. Until a password is set, only this PC can open the app: your phone through Tailscale waits for it.'),
          cnEl('form', { onsubmit: (e) => e.preventDefault() },
            cnEl('input', { type: 'text', name: 'username', autocomplete: 'username', value: 'Tatanka Charts', hidden: true }), a, b));   // as #login-form's
        const set = async () => {
          if (a.value.length < 8) { msg.className = 'cn-msg bad'; msg.textContent = 'At least 8 characters'; return; }
          if (a.value !== b.value) { msg.className = 'cn-msg bad'; msg.textContent = "The two don't match"; return; }
          const push = await pushEndpoint();   // this device's app notifications stay
          try { await api('PUT', '/api/auth/password', { new: a.value, label: deviceLabel(), ...(push ? { push } : {}) }); st.login = true; go(2); } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; }
        };
        ft.append(btn('Back', () => go(0)), st.local ? btn('Skip: only this PC opens it', () => go(2)) : null, btn('Set password', set, true));
      }
    } else if (name === 'feed') {
      body.append(cnEl('h3', { textContent: 'Futures trades' }));
      if (st.feed === 'sim') {
        body.append(p('Charts are built from every trade. Where will yours come from?'),
          cnEl('ul', { className: 'setup-list' },
            cnEl('li', {}, cnEl('b', { textContent: 'NinjaTrader' }), ': its add-on forwards the trades of your connection (Rithmic, Tradovate, CQG, Kinetick). The usual way for prop firm accounts.'),
            cnEl('li', {}, cnEl('b', { textContent: 'Interactive Brokers, Databento, or a program of your own' }), ': added under Connections > Futures feed > +.'),
            cnEl('li', {}, cnEl('b', { textContent: 'Not yet' }), ': keep the simulator and look around; Connections > NinjaTrader has "Leave the simulator" for later.')),
          p("Leaving the simulator deletes its invented trades (a copy is kept) and restarts the server; this guide picks up where it was."));
        ft.append(btn('Back', () => go(1)), btn('Keep the simulator', () => go(3)), btn('Leave the simulator', async () => { save(2); await leaveSim(); }, true));
      } else {
        body.append(p('From NinjaTrader:'),
          cnEl('ol', { className: 'setup-list' },
            cnEl('li', {}, cnEl('a', { href: '/api/addon/TatankaChartFeed.cs', download: 'TatankaChartFeed.cs', textContent: 'Download the add-on' }),
              cnEl('span', { textContent: ' (or double-click update.cmd in the Tatanka Charts folder, which copies it in) and put it in Documents\\NinjaTrader 8\\bin\\Custom\\AddOns\\' })),
            cnEl('li', { textContent: 'In NinjaTrader: New > NinjaScript Editor, press F5 (it compiles), close it.' }),
            cnEl('li', { textContent: 'Connect NinjaTrader to your data. The add-on sends every trade here (port 8801); Connections > NinjaTrader turns green.' })),
          p('Other brokers and data vendors: Connections > Futures feed > + (docs/FEEDS.md). Each supplies the futures you give it; NinjaTrader the rest.'));
        ft.append(btn('Back', () => go(1)), btn('Open Connections', () => { close(); cnOpen(); }), btn('Next', () => go(3), true));
      }
    } else {   // the watchlist's prices as they come now: Yahoo, the simulator's (a fresh install), or neither yet
      const q = st.quotes || [], more = 'Interactive Brokers, Alpaca (stocks) and Coinbase (crypto) are real time: Connections > Quotes.';
      body.append(cnEl('h3', { textContent: 'Alerts and quotes' }),
        p('Alerts reach you as app notifications on this phone or PC, in Discord or through ntfy: Connections > Alerts and Discord.'),
        p(q.includes('yahoo') ? `Watchlist prices: Yahoo is on (free; futures lag about 10 minutes). ${more}`
          : q.includes('sim') && st.feed === 'sim' ? `Watchlist prices: invented by the simulator for now, as its trades are (S by each price). Yahoo is free (futures lag about 10 minutes); ${more}`
            : `Watchlist prices: Yahoo is free (futures lag about 10 minutes); ${more}`));
      ft.append(btn('Back', () => go(2)), btn('Open Connections', () => { finish(); cnOpen(); }), btn('Finish', finish, true));
    }
    dlg.replaceChildren(cnEl('div', { className: 'sheet setup' }, dots, body, cnEl('div', { className: 'setup-row' }, msg), ft));
    dlg.querySelector('input:not([hidden]), .setup-ft .primary')?.focus();
  }
  render();
}
function loginPart(c) {
  const box = cnEl('div', { className: 'cn-push' });
  const msg = cnEl('span', { className: 'cn-msg' });
  const say = (text, ok) => { msg.className = `cn-msg ${ok ? 'ok' : 'bad'}`; msg.textContent = text; };
  const pw = (label) => cnSecret({ placeholder: label, 'aria-label': label });   // (the browser keeps the password at the sign-in)
  const refresh = async (note) => {
    const fresh = (await api('GET', '/api/connections')).connections.find((x) => x.id === 'login');
    if (!fresh) return;
    const card = cnCard(fresh);
    $('#cn-list .cn-card[data-id="login"]')?.replaceWith(card);
    if (note) { const m = card.querySelector('.cn-msg'); m.className = 'cn-msg ok'; m.textContent = note; }
  };
  const row = (label, input) => cnEl('label', { className: 'cn-fld' }, cnEl('span', { textContent: label }), cnEl('span', { className: 'cn-in' }, input));
  const cur = pw('Current password'), nw = pw('New password (8+ characters)'), again = pw('The same again');
  const setIt = async (body, note) => {   // push: this device's app notifications stay (with login off, the server can't tell them)
    const push = await pushEndpoint();
    try { await api('PUT', '/api/auth/password', { ...body, label: deviceLabel(), ...(push ? { push } : {}) }); await refresh(note); } catch (e) { say(e.message, false); }
  };
  const newOk = () => {
    if (nw.value.length < 8) { say('At least 8 characters', false); return false; }
    if (nw.value !== again.value) { say("The two don't match", false); return false; }
    return true;
  };
  if (!c.login.enabled) {
    box.append(row('Password', nw), row('Again', again), cnEl('div', { className: 'cn-ft' }, msg,
      cnEl('button', { type: 'button', className: 'primary', textContent: 'Turn on login', onclick: () => newOk() && setIt({ new: nw.value }, 'Login on. Other devices sign in once.') })));
    return box;
  }
  const list = cnEl('ul', { className: 'cn-devs' });
  let sessions = [];
  onMenuPress(list, 'li', (li, x, y) => {   // another device: signed out from its menu, not a ✕ beside it
    const d = sessions.find((q) => String(q.id) === li.dataset.id);
    if (d && !d.current) showMenu(x, y, [{ label: `Sign out ${d.label}`, fn: async () => {
      try { await api('DELETE', `/api/auth/sessions/${d.id}`); await refresh('Signed out'); } catch (e) { say(e.message, false); }
    } }]);
  }, 'button');
  api('GET', '/api/auth/sessions').then((r) => { sessions = r.sessions; list.append(...r.sessions.map((d) => cnEl('li', { dataset: { id: d.id } },
    cnEl('span', { textContent: `${d.label}${d.current ? ' (this one)' : ''}` }),
    cnEl('small', { textContent: `last used ${ax.date.format(d.seen)}` }),
    d.current ? cnEl('button', { type: 'button', className: 'link', textContent: 'Sign out', onclick: async () => { await api('POST', '/api/auth/logout'); location.reload(); } }) : null))); })
    .catch(() => {});
  box.append(cnEl('p', { className: 'cn-hint', textContent: 'Signed-in devices. Right-click one (a long press on a phone) to sign it out.' }), list, cnEl('div', { className: 'cn-ft' }, cnEl('button', { type: 'button', textContent: 'Sign out everywhere else', onclick: async () => {
    try { const r = await api('POST', '/api/auth/sessions/end-others'); await refresh(`${r.ended} signed out`); } catch (e) { say(e.message, false); }
  } })));
  box.append(row('Current', cur), row('New', nw), row('Again', again), cnEl('div', { className: 'cn-ft' }, msg,
    cnEl('button', { type: 'button', textContent: 'Turn off', title: c.login.pc_only ? 'No password: only this PC can use the app, other devices are refused' : 'No password: anyone who reaches the app can use it', onclick: () => setIt({ current: cur.value, new: null }, 'Login off') }),
    cnEl('button', { type: 'button', className: 'primary', textContent: 'Change password', onclick: () => newOk() && setIt({ current: cur.value, new: nw.value }, 'Changed. Other devices sign in again.') })));
  return box;
}

function backupPart(c) {
  const box = cnEl('div', { className: 'cn-push' });
  const msg = cnEl('span', { className: 'cn-msg' });
  const kb = (n) => `${Math.max(1, Math.round(n / 1024)).toLocaleString()} KB`;
  const list = cnEl('ul', { className: 'cn-devs' }, ...c.backup.files.slice(0, 5).map((f) => cnEl('li', {},
    cnEl('span', { textContent: `${ax.md.format(f.created)} ${zs(f.created)}` }), cnEl('small', { textContent: kb(f.size) }),
    c.backup.download ? cnEl('a', { className: 'link', href: `/api/backups/${encodeURIComponent(f.name)}`, download: f.name, textContent: 'Download' }) : null)));
  if (!c.backup.download) box.append(cnEl('p', { className: 'cn-about', textContent: 'Download needs Login on: backups hold your keys.' }));
  const now = cnEl('button', { type: 'button', className: 'primary', textContent: 'Back up now', onclick: async () => {
    now.disabled = true; msg.className = 'cn-msg'; msg.textContent = 'Backing up…';
    try {
      await api('POST', '/api/backups');
      const fresh = (await api('GET', '/api/connections')).connections.find((x) => x.id === 'backup');
      if (fresh) { const card = cnCard(fresh); $('#cn-list .cn-card[data-id="backup"]')?.replaceWith(card); const m = card.querySelector('.cn-msg'); m.className = 'cn-msg ok'; m.textContent = 'Backed up'; }
    } catch (e) { msg.className = 'cn-msg bad'; msg.textContent = e.message; now.disabled = false; }
  } });
  box.append(list, cnEl('div', { className: 'cn-ft' }, msg, now));
  const r = c.backup.retention;
  if (r) {   // how long each trade is kept; 1-minute bars always are
    const keep = cnEl('select', { 'aria-label': 'Keep each trade' }, ...r.choices.map((y) => cnEl('option', { value: y, selected: y === r.years,
      textContent: y ? `${y} year${y > 1 ? 's' : ''}` : 'Always' })));
    const said = cnEl('small', { textContent: r.deleted ? `Last tidy: ${r.deleted.toLocaleString()} older trades removed${r.more ? ', more tonight' : ''}.` : '' });
    keep.onchange = async () => {
      try { await api('PUT', '/api/backups/retention', { years: Number(keep.value) }); said.textContent = 'Saved: applies in the next daily break (16:00 CT).'; }
      catch (e) { said.textContent = e.message; }
    };
    box.append(cnEl('label', { className: 'cn-fld' }, cnEl('span', { textContent: 'Keep each trade' }), cnEl('span', { className: 'cn-in' }, keep),
      cnEl('small', { textContent: 'older ones are removed each day in the 16:00 CT break; 1-minute bars are always kept, so candle charts reach back as far as ever. Tick, footprint and tape detail goes for older days.' }),
      said));
  }
  return box;
}

// App notifications: this device subscribes to the server's Web Push; the list shows every device that did.
const pushIdGet = () => { try { return Number(localStorage.getItem('pushId')) || 0; } catch { return 0; } };
const pushIdSet = (v) => { try { if (v) localStorage.setItem('pushId', String(v)); else localStorage.removeItem('pushId'); } catch { /* private mode */ } };
const b64uBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - s.length % 4) % 4)), (ch) => ch.charCodeAt(0));
function deviceLabel() {
  const ua = navigator.userAgent;
  const dev = /iPhone/.test(ua) ? 'iPhone' : /iPad|Macintosh.*Mobile/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? 'iPad'
    : /Android/.test(ua) ? 'Android' : /Windows/.test(ua) ? 'Windows PC' : /Mac OS X/.test(ua) ? 'Mac' : /Linux/.test(ua) ? 'Linux PC' : 'Device';
  const app = matchMedia('(display-mode: standalone)').matches || navigator.standalone ? 'app' : /Edg\//.test(ua) ? 'Edge' : /Firefox/.test(ua) ? 'Firefox' : /Chrome/.test(ua) ? 'Chrome' : 'Safari';
  return `${dev} · ${app}`;
}
function pushWhyNot() {   // why this browser can't take app notifications, or ''
  const ios = /iPhone|iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  if (!isSecureContext) return 'Open the app from its https:// address (tailscale serve, see docs/PHONE.md) to turn them on here.';
  if (ios && !standalone) return 'On iPhone: Share > Add to Home Screen, then open the app from that icon and turn them on there (iOS 16.4 or later).';
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) return "This browser can't show app notifications.";
  return '';
}
async function pushSub() {   // this browser's push subscription, if it has one
  if (pushWhyNot()) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return (reg && await reg.pushManager.getSubscription()) || null;
}
async function pushMine(devices) {   // this device's subscription, if the server still has it
  const sub = await pushSub();
  return sub && devices.some((d) => d.id === pushIdGet()) ? sub : null;
}
const pushEndpoint = () => pushSub().then((sub) => sub?.endpoint || null, () => null);
let pushHeard = false;
async function pushHello() {   // once a page, connected: the server ties this device's app notifications to its sign-in
  if (pushHeard || TK_CELL !== null) return;   // (turned on with login off, by an older version, or before its sign-in
  pushHeard = true;                            // ran out), so signing it out ends them; and says if it still has them
  try {
    const endpoint = await pushEndpoint();
    if (endpoint) pushIdSet((await api('POST', '/api/push/mine', { endpoint })).id || 0);
  } catch { /* the server is away: asked again on the next page */ }
}
function pushPart(c) {
  const box = cnEl('div', { className: 'cn-push' });
  const why = pushWhyNot();
  const msg = cnEl('span', { className: 'cn-msg' });
  const say = (text, ok) => { msg.className = `cn-msg ${ok === undefined ? '' : ok ? 'ok' : 'bad'}`; msg.textContent = text; };
  const btn = cnEl('button', { type: 'button', className: 'primary', textContent: 'Turn on for this device', disabled: !!why });
  const refresh = async () => {
    try { const r = await api('GET', '/api/connections'); const fresh = r.connections.find((x) => x.id === 'push'); if (fresh) $('#cn-list .cn-card[data-id="push"]')?.replaceWith(cnCard(fresh)); } catch (e) { fail(e); }
  };
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      if (btn.dataset.on) {
        const sub = await pushMine(c.push.devices);
        if (sub) { await api('POST', '/api/push/unsubscribe', { endpoint: sub.endpoint }).catch(() => {}); await sub.unsubscribe(); }
        pushIdSet(0);
      } else {
        const perm = await Notification.requestPermission();   // first, inside the tap: iPhone asks only then
        if (perm !== 'granted') throw new Error(/iPhone|iPad/.test(navigator.userAgent) ? 'Notifications are off for this app: iPhone Settings > Notifications > Tatanka' : 'Notifications are blocked for this site: allow them in the browser (the icon left of the address)');
        const reg = await navigator.serviceWorker.ready;
        let sub = await reg.pushManager.getSubscription();
        const key = b64uBytes(c.push.key);
        if (sub && sub.options?.applicationServerKey && new Uint8Array(sub.options.applicationServerKey).join() !== key.join()) { await sub.unsubscribe(); sub = null; }
        sub = sub || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
        pushIdSet((await api('POST', '/api/push/subscribe', { subscription: sub.toJSON(), label: deviceLabel() })).id);
      }
      await refresh();
    } catch (e) { say(e.message, false); btn.disabled = false; }
  };
  const list = cnEl('ul', { className: 'cn-devs' }, ...c.push.devices.map((d) => cnEl('li', { dataset: { id: d.id } },
    cnEl('span', { textContent: `${d.label}${d.id === pushIdGet() ? ' (this one)' : ''}` }),
    cnEl('small', { textContent: d.last_error ? `last: ${d.last_error}` : d.last_ok ? `last delivered ${ax.md.format(d.last_ok)} ${zs(d.last_ok)}` : `added ${ax.date.format(d.created)}` }))));
  onMenuPress(list, 'li', (li, x, y) => {   // a device's menu: Remove (no ✕ beside it)
    const d = c.push.devices.find((q) => String(q.id) === li.dataset.id);
    if (d) showMenu(x, y, [{ label: `Remove ${d.label}`, fn: async () => {
      try { await api('DELETE', `/api/push/devices/${d.id}`); if (d.id === pushIdGet()) pushIdSet(0); await refresh(); } catch (e) { say(e.message, false); }
    } }]);
  });

  const test = cnEl('button', { type: 'button', textContent: 'Test', disabled: !c.push.devices.length, onclick: async () => {
    say('Sending…');
    try { const r = await api('POST', '/api/connections/push/test', {}); say(r.message, r.ok); } catch (e) { say(e.message, false); }
  } });
  if (why) box.append(cnEl('p', { className: 'cn-lock', textContent: why }));
  if (c.push.devices.length) box.append(cnEl('p', { className: 'cn-hint', textContent: 'Right-click a device (a long press on a phone) to remove it.' }));
  box.append(list, cnEl('div', { className: 'cn-ft' }, msg, test, btn));
  pushMine(c.push.devices).then((sub) => { if (sub) { btn.dataset.on = '1'; btn.textContent = 'Turn off for this device'; btn.className = ''; } }).catch(() => {});
  return box;
}
async function cnSave(id, body) {
  const card = $(`#cn-list .cn-card[data-id="${id}"]`);
  try {
    const c = await api('PUT', `/api/connections/${id}`, body);
    const i = cn.list.findIndex((x) => x.id === id);
    if (i >= 0) cn.list[i] = c;
    const fresh = cnCard(c);
    card?.replaceWith(fresh);
    cnDots();
    const msg = fresh.querySelector('.cn-msg');
    if (msg) { msg.className = 'cn-msg ok'; msg.textContent = 'Saved'; }
  } catch (e) {
    const msg = card?.querySelector('.cn-msg');
    if (msg) { msg.className = 'cn-msg bad'; msg.textContent = e.message; } else fail(e);
    const on = card?.querySelector('.cn-on input');
    if (on && 'enabled' in body) on.checked = !body.enabled;
  }
}
function deviceFacts() {   // what this browser can do: for the report
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  const perm = 'Notification' in window ? Notification.permission : 'not supported';
  return `this device: ${deviceLabel()} · ${location.protocol === 'https:' ? 'https' : 'http (no app notifications)'}`
    + ` · ${standalone ? 'installed app' : 'browser tab'} · notifications ${perm}${pushWhyNot() ? ` (${pushWhyNot()})` : ''}`;
}
async function cnCheck() {
  const btn = $('#cn-check'), sum = $('#cn-sum');
  btn.disabled = true;
  sum.hidden = false;
  sum.className = '';
  sum.textContent = 'Checking every connection in use…';
  try {
    const d = await api('POST', '/api/connections/check');
    const pad = Math.max(...d.results.map((r) => r.title.length));
    const lines = [`${brand.name} Charts check · ${ax.full.format(d.at)} ${zs(d.at)}`, `feeds running: ${d.feeds.join(', ') || 'none'}`,
      ...d.results.map((r) => `  ${r.ok ? 'OK  ' : r.ok === null ? 'off ' : 'FAIL'}  ${r.title.padEnd(pad)}  ${r.message}`), deviceFacts()];
    for (const r of d.results) {
      const m = $(`#cn-list .cn-card[data-id="${r.id}"] .cn-msg`);
      if (m && r.ok !== null) { m.className = `cn-msg ${r.ok ? 'ok' : 'bad'}`; m.textContent = r.message; }
    }
    const bad = d.results.filter((r) => r.ok === false).length, good = d.results.filter((r) => r.ok).length;
    sum.className = bad ? 'bad' : 'ok';
    sum.replaceChildren(cnEl('span', { textContent: `${good} working · ${bad} failing · ${d.results.length - good - bad} off` }),
      cnEl('button', { type: 'button', className: 'link', textContent: 'Copy report', title: 'No keys or URLs in it', onclick: async (e) => {
        try { await navigator.clipboard.writeText(lines.join('\n')); e.target.textContent = 'Copied'; } catch { prompt('Copy the report:', lines.join(' | ')); }
      } }));
    cnPoll();
  } catch (e) { sum.className = 'bad'; sum.textContent = e.message; }
  btn.disabled = false;
}
$('#cn-check').addEventListener('click', cnCheck);
$('#conn-btn').addEventListener('click', cnOpen);
$('#notify-conn').addEventListener('click', cnOpen);
$('#cn-close').addEventListener('click', cnClose);
$('#cn-dlg').addEventListener('pointerdown', (e) => { if (e.target === e.currentTarget) cnClose(); });
const cnEsc = () => { if (!$('#ctx').hidden) closeCtx(); else cnClose(); };   // a + menu open: that first
$('#cn-dlg').addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') cnEsc(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#cn-dlg').hidden && !e.target.closest?.('#ctx')) cnEsc(); });   // focus left with a replaced card
// The loading screen says what it waits on when the chart doesn't come: no answer from the server (the PC asleep, or
// Tailscale off on this device), or the chart's own error; Start fresh drops this device's saved copy of the app.
let splashTimer = 0;
function splashSay(text, fresh = false) {
  const sp = $('#splash');
  if (sp.classList.contains('gone')) return;
  sp.querySelector('span').textContent = text;
  if (fresh) $('#splash-fresh').hidden = false;
}
function splashWatch() {
  clearTimeout(splashTimer);
  splashTimer = setTimeout(() => {
    if (S.ws?.readyState === WebSocket.OPEN) splashSay('Connected, but the chart hasn\'t come yet…', true);
    else splashSay('Can\'t reach the server. Is the PC on? On this device, switch Tailscale off and on. Trying again…', true);
  }, 8000);
}
$('#splash-fresh').addEventListener('click', async () => {
  try { for (const r of (await navigator.serviceWorker?.getRegistrations()) || []) await r.unregister(); } catch { /* none */ }
  try { for (const k of await caches.keys()) await caches.delete(k); } catch { /* none */ }
  location.reload();
});
splashWatch();
let reconnectTimer = 0;
// One socket at a time: events from a replaced socket are ignored, and a pending retry is cancelled.
function connect() {
  clearTimeout(reconnectTimer);
  reconnectTimer = 0;
  if (S.ws && S.ws.readyState <= WebSocket.OPEN) return; // already connecting or open
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
  let opened = false;
  S.ws = ws;
  ws.onopen = () => { if (S.ws !== ws) { ws.close(); return; } opened = true; S.retry = 0; setConn(true); splashSay('Loading the chart…'); splashWatch(); };
  ws.onmessage = (e) => { if (S.ws === ws) onMessage(JSON.parse(e.data)); };
  ws.onclose = (e) => {
    if (S.ws !== ws) return;
    setConn(false);
    if (e.code === 4401) { authCheck(true); return; }   // the server wants the password
    // never opened: the server is down, or it refused this address (start()'s ask may have failed while it was down)
    if (!opened) authCheck();
    reconnectTimer = setTimeout(connect, Math.min(15000, 500 * 2 ** S.retry++));
  };
}
// Phones freeze background tabs; reconnect as soon as the app is visible again.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && !loginShown && (!S.ws || S.ws.readyState === WebSocket.CLOSED)) { S.retry = 0; connect(); }
});

// ---- login: once a password is set on the server (Connections > Login), each device signs in once -----------------
let loginShown = false;
async function authCheck(reconnect = false) {   // ask before showing the sign-in: a password just set here is fine
  try {
    const a = await (await fetch('/api/auth')).json();
    if (a.wrong_host) { wrongHost(); return; }
    if (a.need_password) { needPassword(); return; }   // start() missed it: its ask failed while the PC was starting
    if (a.enabled && !a.signed_in) { showLogin(); return; }
  } catch { /* the server is down */ }
  if (reconnect) reconnectTimer = setTimeout(connect, 1000);
}
function showLogin() {
  if (loginShown) return;
  loginShown = true;
  clearTimeout(reconnectTimer);
  if (TK_CELL !== null) return;   // a chart of a layout: the page around it asks
  $('#login').hidden = false;
  $('#login-pw').hidden = $('#login-ok').hidden = false;   // needPassword() hid them: the password is set now
  $('#login-msg').textContent = '';
  setTimeout(() => $('#login-pw').focus(), 50);
}
$('#login').addEventListener('keydown', (e) => e.stopPropagation());   // typing here is not chart shortcuts
$('#login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('#login-ok').disabled = true;
  $('#login-msg').textContent = '';
  try {
    await api('POST', '/api/auth/login', { password: $('#login-pw').value, label: deviceLabel() });
    location.reload();
  } catch (err) {
    $('#login-msg').textContent = err.message;
    $('#login-pw').select();
    $('#login-ok').disabled = false;
  }
});
function needPassword() {   // a fresh install opened from another device: a password first, on the PC itself
  $('#login').hidden = false;
  $('#login-pw').hidden = $('#login-ok').hidden = true;
  $('#login-msg').textContent = 'Set a password on the PC first: open the app there (http://localhost:8800).';
}
function wrongHost() {   // opened by a name the server doesn't answer to (it takes it for another site's): say so, and stop
  loginShown = true;   // no reconnecting: every try is refused
  clearTimeout(reconnectTimer);
  $('#login').hidden = false;
  $('#login-pw').hidden = $('#login-ok').hidden = true;
  $('#login-msg').textContent = `This app doesn't answer to ${location.hostname}: add it to CHART_ALLOWED_HOSTS in .env on the PC (docs/PHONE.md, Login).`;
}
async function start() {
  brandLoad();
  try {
    const a = await (await fetch('/api/auth')).json();
    if (a.wrong_host) { wrongHost(); return; }
    if (a.need_password) { needPassword(); return; }
    if (a.enabled && !a.signed_in) { showLogin(); return; }
  } catch { /* the server is down: connect() keeps trying */ }
  connect();
}

// ---- drawings (drawings.js): stored on the server per symbol --------------------------------------------
// ---- templates: chart, drawing and indicator templates, saved on the server, the same on every device -------------
S.tpl = {};
const tplPath = (kind, name) => `/api/templates/${encodeURIComponent(kind)}/${encodeURIComponent(name)}`;
const templates = {
  names: (kind) => Object.keys(S.tpl[kind] || {}).sort((a, b) => a.localeCompare(b)),
  data: (kind, name) => S.tpl[kind]?.[name]?.data,
  async save(kind, name, data) { await api('PUT', tplPath(kind, name), { data }); await tplLoad(); },
  async del(kind, name) { await api('DELETE', tplPath(kind, name)); await tplLoad(); },
};
let tplMigrated = false;
async function tplLoad() {
  try { S.tpl = (await api('GET', '/api/templates')).templates || {}; } catch { return; }
  if (!tplMigrated && TK_CELL === null) {   // once: drawing templates this browser kept before they were on the server
    tplMigrated = true;
    try {
      for (const k of Object.keys(localStorage).filter((x) => /^drawTpl\.[a-z]+$/.test(x))) {
        const kind = `draw:${k.slice(8)}`, local_ = JSON.parse(localStorage.getItem(k) || '{}') || {};
        for (const [name, data] of Object.entries(local_)) if (!S.tpl[kind]?.[name] && data && typeof data === 'object') await api('PUT', tplPath(kind, name), { data }).catch(() => {});
        localStorage.removeItem(k);
      }
      S.tpl = (await api('GET', '/api/templates')).templates || {};
    } catch { /* next start */ }
  }
  drawings.templatesChanged?.();
  renderChartTpl?.();
  indDlg.templatesChanged?.();
}
// The session bar i is in on this chart's hours, for a range volume profile (drawtools.js): its trade date, when it ends
// (a holiday's halt or early close; an RTH chart's: the regular close), and a future's regular hours that day.
function barSession(i) {
  const b = S.bars[i], day = sessionDay(b.t), r = !S.ext && inst().rth;
  return { day, end: S.ext ? extClose(b, '1D') : barCloseMs(b, '1D'), rth: r ? [orWinStart(day, 'rth', r), orEnds(day, r).rth] : null };
}
const drawings = createDrawings({
  chart, series: candles, el: $('#chart'), pane: () => ({ i: pp(), top: ppTop() }), bars: () => S.bars, symbol: () => S.symbol, api, toast, ask, menu: showMenu,
  periodMs: () => (isTime() ? specSeconds(S.spec) * 1000 : 0), tick: () => inst().tick_size, hoverPrice: () => S.hoverPrice,
  // CME's hours and holidays, which a future's intraday ETH bars follow (and so the server's trend-line alerts)
  market: () => (isTime() && !calSpec() && !S.ext && S.instruments[S.symbol] && !(S.rth && inst().rth)
    ? { holidays: S.holidays, group: inst().calendar || 'equity' } : null),
  // W and M bars, a week (or a month) apart on the clock, an nM chart's n (its bars calendar months) and the price
  // scale: how a trend line's alert switched on here keeps to the line as this chart draws it
  byClock: () => isTime() && /^\d+[WM]$/.test(S.spec), logScale: () => PS().options().mode === PSM.Logarithmic,
  months: () => (isTime() && /^\d+M$/.test(S.spec) ? parseInt(S.spec, 10) : 0),
  tab: () => (TK_MULTI ? null : S.tabs[S.tab]?.id), tabLocal: () => !TK_MULTI && !!S.tabs[S.tab]?.drawLocal,
  pointValue: () => inst().point_value || 0,
  fmt: (p) => px(Math.round(p / inst().tick_size) * inst().tick_size),
  alerts: () => S.alerts.filter((a) => a.symbol === S.symbol),
  canAlert: () => !S.ext,   // alerts run on live trades
  // for the range volume profile (drawtools.js): when a bar and its session end, what the chart is, and the Periodic
  // Volume Profile's settings (the first range drawn takes its rows and value area)
  session: barSession, barClose: (i) => (!isTime() ? barSession(i).end : S.ext ? extClose(S.bars[i], S.spec) : barCloseMs(S.bars[i])),
  view: () => ({ rth: S.rth || (!!S.ext && calSpec()), replay: S.replay && { at: S.replay.at, jumps: S.replay.jumps, rid: REPLAY_RID }, ext: !!S.ext, minutes: extMinutes(),
    spec: S.spec, cal: calSpec(), time: isTime(), volume: S.bars.some((b) => b.v > 0) }),
  profileSet: () => S.vpSet?.pvp, alertAt: (price) => openAlertDialog({ price }),
  templates,
  ui: { bar: $('#draw-bar'), edit: $('#draw-edit'), paste: $('#draw-paste'), tree: $('#draw-tree') },
});
const watch = createWatchlist({
  root: $('#tab-watch'), api, fail, toast, ask, local, menu: showMenu, closeMenu: closeCtx,
  instruments: () => S.instruments, quotes: () => S.quotes, current: () => S.symbol, onlyFutures: () => S.onlyFutures,
  formulaChart: (b) => chartSym(b),   // as the quick switch charts it: one that reads, of up to FORMULA_MAX symbols
  open: (sym) => {   // on a phone, as TradingView's app: its chart, full screen
    if (TK_MULTI) { workspaces.toActive({ type: 'symbol', sym }); return; }
    setSymbol(sym);
    if (phoneLayout()) { setSide(false); tapeSync(); }
  },
  alert: (sym) => {   // a chart symbol: a live future's ("ES", its quote ES1!'s), a stock's or a formula's
    const price = symQuote(sym)?.last;
    if (TK_MULTI) { workspaces.toActive({ type: 'alert', sym, price }); return; }
    openAlertDialog({ price, sym });   // as TradingView: the chart stays as it is
  },
});
// On a computer the drawing tools are a column beside the chart, as TradingView's, so they cover none of it; a phone
// keeps them in a row over the bottom of the chart. A chart of a layout (one only in a window 760 px or wider) keeps
// the column however narrow its frame: a row there covered the Gap table and the AMT notice.
const phoneWidth = matchMedia('(max-width: 760px)');
function placeDrawBar() {
  const bar = $('#draw-bar'), wrap = $('#chart-wrap'), side = !phoneWidth.matches || TK_CELL !== null;
  if (side && bar.parentElement === wrap) wrap.before(bar);
  else if (!side && bar.parentElement !== wrap) wrap.insertBefore(bar, $('#replay-bar'));
  bar.classList.toggle('col', side);
}
placeDrawBar();
phoneWidth.addEventListener('change', placeDrawBar);
function showDrawBar(on) {
  $('#draw-bar').hidden = !on;
  $('#draw-btn').classList.toggle('on', on);
  $('#draw-btn').setAttribute('aria-pressed', String(on));
  local.set('drawBar', on ? '1' : '0');
  if (!on) drawings.setTool('select');
  S.inds.forEach((x) => x.label?.update());   // pane labels move clear of it
}
showDrawBar(local.get('drawBar', window.innerWidth < 760 ? '0' : '1') === '1');
$('#draw-btn').onclick = () => showDrawBar($('#draw-bar').hidden);

// ---- big trades (bubbles) and time & sales (the Tape tab): the server groups fills at the same millisecond and
// side into one trade, from stored trades and live as they print ----------------------------------------------------
const BIG_DEFAULT = { ES: 25, MES: 25, NQ: 10, MNQ: 10, CL: 20, GC: 10 };
function bigMins() { try { return JSON.parse(local.get('bigMin', '{}')) || {}; } catch { return {}; } }
const bigMin = () => bigMins()[S.symbol] || BIG_DEFAULT[S.symbol] || 20;
S.big = [];
S.bigKey = '';
let tapeMin = Math.max(1, Math.round(Number(local.get('tapeMin', '1'))) || 1);
const tapeOpen = () => $('#tab-tape').classList.contains('on') && !$('main').classList.contains('side-off');
const bigOn = () => S.st.big && !TK_MULTI && !S.ext;
let tapeWant = '';
// One live subscription per page: the smaller of the two sizes, each view keeps what it wants.
function tapeSync() {
  const on = !!S.instruments[S.symbol] && (bigOn() || tapeOpen());
  const min = Math.min(bigOn() ? bigMin() : Infinity, tapeOpen() ? tapeMin : Infinity);
  const want = on ? `${S.symbol} ${min}` : '';
  if (want === tapeWant) return;
  tapeWant = want;
  send(on ? { op: 'tape', symbol: S.symbol, min } : { op: 'tape', symbol: null });
}
let bigTimer = 0;
function bigSchedule(ms = 400) { clearTimeout(bigTimer); bigTimer = setTimeout(bigFetch, ms); }
async function bigFetch() {
  if (!bigOn() || !S.bars.length) { S.big = []; S.bigKey = ''; bigPrim.update(); return; }
  const r = chart.timeScale().getVisibleLogicalRange();
  if (!r) return;
  const i0 = Math.max(0, Math.floor(r.from) - 5), i1 = Math.min(S.bars.length - 1, Math.ceil(r.to));
  // to the replay clock in a replay (its last bar is not the live edge: each step past it asks again)
  const end = i1 + 1 < S.bars.length ? S.bars[i1 + 1].t : S.replay ? S.replay.at : Date.now() + 60_000;
  const start = Math.max(S.bars[i0].t, end - 3 * 86_400_000), sym = S.symbol, min = bigMin();
  // The bars shown are not the clock's yet (a replay started from the live chart, or jumped back, while its bars load):
  // nothing to ask for, its bars ask again when they come (applyHistory).
  if (start > end) return;
  const key = `${sym} ${min}`, live = !S.replay && i1 + 1 >= S.bars.length;
  // Already have it: fetched to the live edge, the stream (onTrades) has kept it up since.
  if (key === S.bigKey && start >= S.bigFrom && (S.bigTo === Infinity || end <= S.bigTo)) return;
  try {
    // the newest 20000 when there are more (a small size on a long range): the bars nearest now keep theirs
    const d = await api('GET', `/api/trades?symbol=${sym}&start=${start}&end=${end}&min=${min}&limit=20000&newest=true`);
    if (sym !== S.symbol || min !== bigMin()) return;
    // newest first, read once: at the live edge the stream's trades since then (onTrades) stay
    const last = d.trades.length ? d.trades[0][0] : start;
    S.big = [...d.trades.reverse(), ...(live ? S.big.filter((t) => t[0] > last) : [])];
    S.bigKey = key;
    S.bigFrom = d.trades.length >= 20000 ? S.big[0][0] : start;
    S.bigTo = live ? Infinity : end;
  } catch (e) { toast(`Big trades: ${e.message}`); }
  bigPrim.update();
}
// The bar a trade (a big one, a fill) printed in, or null where none of the chart's holds it: the hours an RTH chart
// leaves out (the night, the pre-market), on a time chart past the last bar's end, not the next bar. On tick, volume,
// range and Renko bars the forming one holds every trade since it opened, however much longer than the others it runs;
// in replay the last bar shown is not forming: it ends where the next one opens (the clock, typed or jumped to, can be
// well inside that one, which is not shown yet).
function tradeBar(t) {
  const bars = S.bars, rth = S.rth && !S.ext && inst().rth, r = S.replay;
  if (rth) {
    const sec = Math.floor(ctWall(t) / 1000) % 86400, [a, b] = rth.map((v) => +v.slice(0, 2) * 3600 + +v.slice(3, 5) * 60);
    if (sec < a || sec >= b) return null;
  }
  if (isTime()) {
    const i = barIndexTo(bars, t);
    return i >= 0 && t < barEnd(bars, i, 'time', specSeconds(S.spec) * 1000, daysSpec(S.spec)) ? i : null;
  }
  if (r?.idx && t >= barEnd(r.data, r.idx - 1, r.kind, r.period, r.days, r.endAt ?? r.nextAt)) return null;
  if (t > bars.at(-1).t) return bars.length - 1;
  const l = drawings.timeToLogical(t);
  return l == null || l < 0 ? null : Math.floor(l + 1e-9);
}
// Bubbles at the bar each trade printed in, area by size (the size at least, then up to 30px across).
function drawBig(ctx) {
  if (!bigOn() || !S.big.length || !S.bars.length) return;
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(), min = bigMin(), cut = S.replay ? S.replay.at : Infinity;
  ctx.save();
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (const [t, p, sz, side] of S.big) {
    if (t > cut || sz < min) continue;
    const li = tradeBar(t);
    if (li == null || (r && (li < r.from - 1 || li > r.to + 1))) continue;
    const x = logicalX(ts, li), y = candles.priceToCoordinate(p);
    if (x == null || y == null) continue;
    const rad = Math.min(30, 4 + 8 * Math.sqrt(sz / min)), col = side > 0 ? C.up : side < 0 ? C.down : '#c8c8c8';
    ctx.beginPath();
    ctx.arc(x, y, rad, 0, Math.PI * 2);
    ctx.globalAlpha = 0.32;
    ctx.fillStyle = col;
    ctx.fill();
    ctx.globalAlpha = 0.95;
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = col;
    ctx.stroke();
    if (rad >= 11) {
      ctx.globalAlpha = 1;
      ctx.fillStyle = '#ffffff';
      ctx.font = `600 ${Math.min(13, Math.round(rad * 0.75))}px ${css('--font')}`;
      ctx.fillText(String(sz), x, y + 0.5);
    }
  }
  ctx.restore();
}
// ---- economic calendar: the Calendar tab, lines on the chart, warnings before releases (the server's) ---------------
S.cal = { events: [], settings: null, error: '', at: 0, earnings: [], earnings_settings: null, earnings_error: '' };
const calOpen = () => $('#tab-calendar').classList.contains('on') && !$('main').classList.contains('side-off');
const IMPACT_COLOR = { High: '#f23645', Medium: '#ff9800', Low: '#f5d04a', Holiday: '#787b86' };
function calFilter() {
  let imp = ['High'];
  try { const v = JSON.parse(local.get('calImp', '["High"]')); if (Array.isArray(v)) imp = v; } catch { /* default */ }
  return { impacts: imp, ccy: local.get('calCcy', 'USD') };
}
const calShown = (e, f = calFilter()) => f.impacts.includes(e.impact) && (!f.ccy || e.country === f.ccy);
// Major earnings (the server's list: its market-cap floor and added tickers), with USD or All. Nasdaq gives no exact
// time: before the open sits at 06:00 CT, after the close at 15:05 CT.
const EARN_COLOR = '#42a5f5';
const EARN_WHEN = { BMO: 'Before the open', AMC: 'After the close', '': 'Time not given' };
const earnOn = () => local.get('calEarn', '1') === '1';   // the Earnings button (this device)
const earnShown = (f = calFilter()) => (earnOn() && (!f.ccy || f.ccy === 'USD') ? S.cal.earnings : []);
const fmtCap = (c) => (c >= 1e12 ? `$${(c / 1e12).toFixed(2)}T` : `$${Math.round(c / 1e9)}B`);
async function calLoad() {
  try { Object.assign(S.cal, await api('GET', '/api/calendar?days=14'), { at: Date.now() }); } catch (e) { S.cal.error = e.message; }
  calRender();
  econPrim.update();
}
function calRender() {
  const f = calFilter(), now = Date.now(), list = $('#cal-list');
  $('#cal-imp').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === 'Earnings' ? earnOn() : f.impacts.includes(b.dataset.v)));
  $('#cal-ccy').value = f.ccy;
  const st = S.cal.settings;
  if (st && document.activeElement !== $('#cal-min')) { $('#cal-warn').checked = st.warn; $('#cal-min').value = st.minutes; }
  const es = S.cal.earnings_settings;
  if (es) {
    if (document.activeElement !== $('#cal-cap')) $('#cal-cap').value = es.min_cap_b;
    if (document.activeElement !== $('#cal-syms')) $('#cal-syms').value = es.symbols.join(' ');
  }
  const shown = [...S.cal.events.filter((e) => calShown(e, f)), ...earnShown(f).map((e) => ({ ...e, earn: true, t: e.when || !e.day ? e.t : ax.input.toMs(`${e.day}T12:00`) ?? e.t }))]   // no time given: on its date wherever you are
    .filter((e) => e.t > now - 2 * 86400e3).sort((a, b) => a.t - b.t);
  const next = shown.find((e) => e.t >= now);
  const rows = [];
  let day = '';
  for (const e of shown) {
    const d = ax.calDay.format(e.t);   // days and times on the chart's time zone's clock
    if (d !== day) { day = d; const h = document.createElement('div'); h.className = 'cal-day'; h.textContent = d; rows.push(h); }
    const r = document.createElement('div');
    r.className = `cal-row${e.earn ? ' earn' : ''}${e.t < now ? ' past' : ''}${e === next ? ' next' : ''}`;
    const dot = document.createElement('i');
    dot.style.background = e.earn ? EARN_COLOR : IMPACT_COLOR[e.impact] || '#787b86';
    dot.title = e.earn ? 'Earnings' : `${e.impact} impact`;
    const nums = e.earn ? [e.eps != null && `EPS est ${e.eps}`, e.cap && fmtCap(e.cap), e.quarter && `qtr ${e.quarter}`].filter(Boolean).join('  ')
      : [e.actual && `A ${e.actual}`, e.forecast && `F ${e.forecast}`, e.previous && `P ${e.previous}`].filter(Boolean).join('  ');
    const cells = e.earn ? [e.when || '—', e.symbol, e.name, nums] : [ax.hm.format(e.t), e.country, e.title, nums];
    r.append(dot, ...cells.map((v, k) => { const s = document.createElement('span'); s.className = ['t', 'c', 'n', 'v'][k]; s.textContent = v; return s; }));
    if (e.earn) r.querySelector('.t').title = EARN_WHEN[e.when] ?? '';
    rows.push(r);
  }
  if (S.cal.earnings_error && S.cal.earnings_settings?.on && earnOn()) { const p = document.createElement('p'); p.className = 'hint'; p.textContent = `Earnings not read from Nasdaq (${S.cal.earnings_error}); showing the last list.`; rows.unshift(p); }
  if (!rows.length) { const p = document.createElement('p'); p.className = 'hint'; p.textContent = S.cal.error ? `Calendar: ${S.cal.error}` : S.cal.at ? 'Nothing scheduled with these filters.' : 'Loading…'; rows.push(p); }
  list.replaceChildren(...rows);
  if (calOpen() && next) list.querySelector('.cal-row.next')?.scrollIntoView({ block: 'nearest' });
}
function calWarnSave() {   // the warnings follow the tab's filters
  const f = calFilter(), ccys = f.ccy ? [f.ccy] : [...new Set(S.cal.events.map((e) => e.country))].filter((c) => /^[A-Z]{2,4}$/.test(c)).slice(0, 20);
  const minutes = Math.min(120, Math.max(1, Math.round(Number($('#cal-min').value) || 5)));
  api('PUT', '/api/calendar/settings', { warn: $('#cal-warn').checked, minutes, currencies: ccys, impacts: f.impacts.filter((x) => x !== 'Holiday') })
    .then((s) => { S.cal.settings = s; }).catch(fail);
}
$('#cal-imp').onclick = (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.v === 'Earnings') {   // shown or hidden here (list and chart); the server keeps reading them
    local.set('calEarn', earnOn() ? '0' : '1');
    if (earnOn() && S.cal.earnings_settings && !S.cal.earnings_settings.on) calEarnSave();   // switched off server-side before
    calRender(); econPrim.update();
    return;
  }
  const f = calFilter(), imp = f.impacts.includes(b.dataset.v) ? f.impacts.filter((x) => x !== b.dataset.v) : [...f.impacts, b.dataset.v];
  local.set('calImp', JSON.stringify(imp.length ? imp : ['High']));
  calRender(); econPrim.update();
  if ($('#cal-warn').checked) calWarnSave();
};
$('#cal-ccy').onchange = (e) => { local.set('calCcy', e.target.value); calRender(); econPrim.update(); if ($('#cal-warn').checked) calWarnSave(); };
$('#cal-warn').onchange = calWarnSave;
$('#cal-min').onchange = calWarnSave;
function calEarnSave() {
  const cap = Math.min(10000, Math.max(5, Number($('#cal-cap').value) || 200));
  const symbols = [...new Set($('#cal-syms').value.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
  api('PUT', '/api/calendar/earnings', { on: true, min_cap_b: cap, symbols })
    .then((s) => { S.cal.earnings_settings = s; calLoad(); }).catch((e) => { fail(e); calRender(); });
}
$('#cal-cap').onchange = calEarnSave;
$('#cal-syms').onchange = calEarnSave;
setInterval(() => {
  if ((calOpen() || S.st.econ || newsOn()) && Date.now() - S.cal.at > 10 * 60e3) calLoad();
  else if (calOpen()) calRender();   // past rows grey out, the next one moves on
}, 30e3);
// The next release the Calendar shows (its impact and currency filters) within the hour, counting down left of the
// clock: red in its last 2 minutes, "now" for a minute after. A tap opens the Calendar.
const newsOn = () => local.get('newsCd', '1') === '1';
function newsTick() {
  const el = $('#news-pill'), now = Date.now(), f = calFilter();
  const e = newsOn() && !TK_MULTI ? S.cal.events.find((x) => x.impact !== 'Holiday' && calShown(x, f) && x.t > now - 60e3 && x.t - now <= 3600e3) : null;
  if (!e) { el.hidden = true; return; }
  const left = e.t - now, name = `${f.ccy ? '' : `${e.country} `}${e.title}`;
  el.textContent = `${name.length > 24 ? `${name.slice(0, 23)}…` : name} ${left > 0 ? `in ${fmtLeft(left)}` : 'now'}`;
  el.classList.toggle('hot', left <= 120e3);
  el.style.setProperty('--imp', IMPACT_COLOR[e.impact] || '#787b86');
  el.title = `${e.country} ${e.title} at ${ax.hm.format(e.t)} ${zs(e.t)}, ${e.impact.toLowerCase()} impact${e.forecast ? `, forecast ${e.forecast}` : ''}. Tap for the Calendar.`;
  el.hidden = false;
}
setInterval(newsTick, 1000);
$('#news-pill').onclick = () => document.querySelector('.tabs button[data-tab=calendar]')?.click();
$('#cal-cd').checked = newsOn();
$('#cal-cd').onchange = (e) => { local.set('newsCd', e.target.checked ? '1' : '0'); if (e.target.checked && Date.now() - S.cal.at > 10 * 60e3) calLoad(); newsTick(); };
if (newsOn()) setTimeout(() => { if (!S.cal.at) calLoad(); }, 2500);
// Dashed lines where releases fall (time charts shorter than a day), the title at the foot of the line.
const econPrim = {
  p: null,
  views: [{ zOrder: () => 'bottom', renderer: () => (econPrim.p ? { draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => drawEcon(context, mediaSize)) } : null) }],
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(econPrim);
function drawEcon(ctx, size) {
  if (!S.st.econ || !isTime() || calSpec() || !S.bars.length || !(S.cal.events.length || S.cal.earnings.length)) return;
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange();
  if (!r) return;
  const f = calFilter(), t0 = drawings.logicalToTime(r.from), t1 = drawings.logicalToTime(r.to + 2);
  const marks = S.cal.events.filter((e) => e.t >= t0 && e.t <= t1 && calShown(e, f))
    .map((e) => ({ t: e.t, col: IMPACT_COLOR[e.impact] || '#787b86', label: `${e.country} ${e.title}`.slice(0, 26) }));
  const earn = new Map();   // reports at the same time share one line: "MSFT GOOGL META +2 earnings"
  for (const e of earnShown(f)) if (e.t >= t0 && e.t <= t1) earn.set(e.t, [...(earn.get(e.t) || []), e.symbol]);
  for (const [t, syms] of earn) marks.push({ t, col: EARN_COLOR, label: `${syms.slice(0, 3).join(' ')}${syms.length > 3 ? ` +${syms.length - 3}` : ''} earnings` });
  marks.sort((a, b) => a.t - b.t);
  ctx.save();
  ctx.font = `10px ${css('--font')}`;
  ctx.textBaseline = 'bottom';
  let lastX = -1e9, row = 0;
  for (const e of marks) {
    const l = drawings.timeToLogical(e.t);
    if (l == null) continue;
    const x = Math.round(logicalX(ts, l)) + 0.5, col = e.col;
    ctx.strokeStyle = `${col}99`;
    ctx.setLineDash([3, 4]);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, size.height); ctx.stroke();
    ctx.setLineDash([]);
    row = x - lastX < 90 ? row + 1 : 0;   // neighbours stack up instead of overlapping
    lastX = x;
    const label = e.label, w = ctx.measureText(label).width + 8, y = size.height - 34 - row * 15;
    ctx.fillStyle = 'rgba(10, 14, 15, 0.85)';
    ctx.fillRect(x + 2, y - 13, w, 14);
    ctx.fillStyle = col;
    ctx.fillText(label, x + 6, y);
  }
  ctx.restore();
}

const bigPrim = {
  p: null,
  views: [{ zOrder: () => 'top', renderer: () => (bigPrim.p ? { draw: (target) => target.useMediaCoordinateSpace(({ context }) => drawBig(context)) } : null) }],
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(bigPrim);
chart.timeScale().subscribeVisibleLogicalRangeChange(() => { if (bigOn()) bigSchedule(); });
$('#big-min').onchange = (e) => {
  const n = Math.round(Number(e.target.value));
  if (!(n >= 1 && n <= 100000)) { e.target.value = bigMin(); toast('Big trades: 1 to 100000 contracts'); return; }
  local.set('bigMin', JSON.stringify({ ...bigMins(), [S.symbol]: n }));
  S.bigKey = '';
  tapeSync();
  bigSchedule(0);
  tapeLoad();   // its gold rows follow this size
};
function renderBigMenu() { $('#big-min').value = bigMin(); }

function tapeRow(t, fresh) {
  const row = document.createElement('div'), [ts, p, sz, side] = t;
  row.className = `tp-row ${side > 0 ? 'buy' : side < 0 ? 'sell' : ''}${sz >= bigMin() ? ' big' : ''}${fresh ? ' new' : ''}`;
  row.title = t[4] > 1 ? `${t[4]} fills at the same millisecond` : '';
  for (const v of [ax.tape.format(ts), px(p), String(sz)]) { const s = document.createElement('span'); s.textContent = v; row.append(s); }
  return row;
}
// Newest at the top; when scrolled down to read, new trades come in above without moving the view.
function tapeAdd(trades, fresh = true) {
  const list = $('#tp-list');
  if (!trades.length) return;
  const keep = list.scrollTop > 4 ? list.scrollHeight - list.scrollTop : null;
  list.prepend(...trades.slice().reverse().map((t) => tapeRow(t, fresh)));
  if (keep != null) list.scrollTop = list.scrollHeight - keep;   // before the oldest go: rows taken out below stay put
  while (list.childElementCount > 400) list.lastElementChild.remove();
}
let tapeLoaded = '', tapeHeard = [];   // the list's symbol and size, and the live trades it showed for them (the last 400)
async function tapeLoad() {
  if (!tapeOpen() || !S.instruments[S.symbol]) return;
  const sym = S.symbol, min = tapeMin, now = Date.now();
  $('#tp-sym').textContent = sym;
  $('#tp-min').value = tapeMin;
  if (tapeLoaded !== `${sym} ${min}`) tapeHeard = [];
  tapeLoaded = `${sym} ${min}`;
  try {
    const d = await api('GET', `/api/trades?symbol=${sym}&start=${now + 60_000 - 3 * 86_400_000}&end=${now + 60_000}&min=${min}&limit=200&newest=true`);
    if (tapeLoaded !== `${sym} ${min}`) return;
    const last = d.trades.length ? d.trades[0][0] : -Infinity;   // newest first, read once: what printed later stays
    $('#tp-list').replaceChildren();
    tapeAdd(d.trades.reverse(), false);
    tapeAdd(tapeHeard.filter((t) => t[0] > last), false);
  } catch (e) { toast(`Tape: ${e.message}`); }
}
$('#tp-min').onchange = (e) => {
  const n = Math.round(Number(e.target.value));
  if (!(n >= 1 && n <= 100000)) { e.target.value = tapeMin; return; }
  tapeMin = n;
  local.set('tapeMin', String(n));
  tapeSync();
  tapeLoad();
};
function onTrades(m) {
  if (m.symbol !== S.symbol) return;
  if (bigOn()) {
    const min = bigMin();
    for (const t of m.trades) if (t[2] >= min) S.big.push(t);
    if (S.big.length > 20000) { S.big.splice(0, S.big.length - 20000); S.bigFrom = S.big[0][0]; }
    bigPrim.update();
  }
  if (tapeOpen() && tapeLoaded === `${S.symbol} ${tapeMin}`) {
    const ts = m.trades.filter((t) => t[2] >= tapeMin);
    tapeHeard.push(...ts);
    if (tapeHeard.length > 400) tapeHeard.splice(0, tapeHeard.length - 400);
    tapeAdd(ts);
  }
}
// The symbol changed (or the chart the page follows): both start over.
function tapeSymbol() {
  S.fills = [];
  S.fillTrades = [];
  S.fillsFor = '';
  if (typeof journalLoad === 'function' && journalOpen() && $('#jr-sym').checked) journalLoad();
  S.big = [];
  S.bigKey = '';
  bigPrim.update();
  renderBigMenu();
  tapeSync();
  if (tapeOpen()) tapeLoad();
}

// ---- your fills (NinjaTrader's from the add-on, Jigsaw's from its logs; this app places no orders): markers and
// finished trades on the chart, and the Journal tab -------------------------------------------------------------------
S.fills = [];
S.fillTrades = [];
S.fillsFor = '';   // the symbol, account and first bar they are for; S.fillsOpen: the oldest open trade's entry (or null)
const fillAcct = () => local.get('fillAcct', '');
// A micro's fills on its full-size contract's chart too (MES on ES: the same prices), unless that is off (Your fills)
const fillSyms = () => [S.symbol, ...(local.get('fillMicros', '1') === '1' ? Object.entries(S.ind?.share?.lines || {}).filter(([, full]) => full === S.symbol).map(([m]) => m) : [])];
// The chart a trade is shown on: its own symbol's, or its full-size contract's where that one is open with the micros on,
// or where its own is not charted here
const tradeChart = (sym) => { const full = S.ind?.share?.lines?.[sym]; return full && S.instruments[full] && (!S.instruments[sym] || (S.symbol === full && fillSyms().includes(sym))) ? full : sym; };
const money = (v) => `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
// The next ask (fillWant): everything since the chart's first bar (null), or only what new fills from that time on
// change (a new fill); undefined: none waiting. One at a time: what comes meanwhile is asked once that one is in.
let fillTimer = 0, fillBusy = false, fillAgain = false, fillWant;
function fillsSchedule(ms = 400, since = null) {
  fillWant = since == null || fillWant === null ? null : Math.min(fillWant ?? Infinity, since);
  clearTimeout(fillTimer);
  fillTimer = setTimeout(fillsFetch, ms);
}
// Where fills from `ts` on can change the trades: back past every trade still open or closed since, to where every
// position was flat. The fills and trades before it stay as they are. (One of Jigsaw's up to 5 s before goes when it is
// NinjaTrader's too: the two clocks differ, jigsaw_log.LINK_MS.)
function fillsFrom(ts) {
  let from = Math.min(ts, S.fillsOpen ?? Infinity);
  for (const f of S.fills) if (f.exec_id?.startsWith('jig:') && f.ts < from && f.ts >= ts - 5000) from = f.ts;
  for (let i = S.fillTrades.length - 1; i >= 0; i--) {   // by entry, newest first: one pass goes back far enough
    const t = S.fillTrades[i];
    if (t.entry_ts < from && t.exit_ts >= from) from = t.entry_ts;
  }
  return from;
}
async function fillsFetch() {
  if (fillBusy) { fillAgain = true; return; }
  const want = fillWant;
  fillWant = undefined;
  if (!S.st.fills || TK_MULTI || !S.bars.length || S.ext) { S.fills = []; S.fillTrades = []; S.fillsFor = ''; fillPrim.update(); return; }
  const keyNow = () => `${fillSyms()} ${fillAcct()} ${S.bars[0]?.t}`;
  const sym = S.symbol, syms = fillSyms(), first = S.bars[0].t, acct = fillAcct(), key = keyNow();
  const from = want != null && S.fillsFor === key ? Math.max(fillsFrom(want), first) : first, part = from > first;
  const q = (s) => `start=${from}&end=${Date.now() + 60_000}&symbol=${s}${acct ? `&account=${encodeURIComponent(acct)}` : ''}${s === sym ? '' : `&on=${sym}`}`;   // on: another contract month's are marked off
  fillBusy = true;
  try {   // the chart's lines need no MAE or MFE
    const got = await Promise.all(syms.map((s) => Promise.all([api('GET', `/api/fills?${q(s)}`), api('GET', `/api/journal?${q(s)}&excursions=false${part ? '&flat=true' : ''}`)])));
    if (key !== keyNow() || (part && S.fillsFor !== key)) {   // another symbol or account
      fillWant = null;   // picked meanwhile: asked again
      fillAgain = true;
    } else {
      const fills = got.flatMap(([f]) => f.fills), since = got.map(([, j]) => j.open_since).filter((x) => x != null);
      const done = got.flatMap(([, j]) => j.trades).filter((t) => !t.open).sort((a, b) => a.entry_ts - b.entry_ts);
      S.fills = part ? [...S.fills.filter((x) => x.ts < from), ...fills] : fills;
      S.fillTrades = part ? [...S.fillTrades.filter((t) => t.exit_ts < from), ...done] : done;
      S.fillsOpen = since.length ? Math.min(...since) : null;
      S.fillsFor = key;
      fillAccounts(got[0][0].accounts);
      if (typeof jigsawFills === 'function') jigsawFills(S.fills.filter((f) => f.off));
    }
  } catch {
    S.fillsFor = '';   // none yet: the next ask is for everything
  } finally { fillBusy = false; }
  fillPrim.update();
  if (fillAgain) { fillAgain = false; fillsFetch(); }
}
function fillAccounts(list) {
  const sel = $('#fills-acct'), v = fillAcct();
  sel.replaceChildren(new Option('All accounts', ''), ...list.map((a) => new Option(a, a)));
  sel.value = list.includes(v) ? v : '';
  if (v && !list.includes(v)) { local.set('fillAcct', ''); fillsSchedule(0); }   // gone (one of Jigsaw's switched off, or known by NinjaTrader's name now): all, as the menu says
}
$('#fills-acct').onchange = (e) => { local.set('fillAcct', e.target.value); fillsSchedule(0); };
// A fill is an arrow beside its bar, pointing at the fill price from the left (off the candle, so it shows): a buy in
// the up color, a sell in the down color, its size beside it. A finished trade: a dotted line from the average entry
// to the average exit, its net P&L at the exit (none for one closed by a fill the app never got: no exit price). A micro's
// on its full-size contract's chart says its symbol once: at its result, or while it is open at its first fill. What would
// be written over another is moved beside it, or left out where there is no room.
function drawFills(ctx) {
  if (!S.st.fills || TK_MULTI || !S.bars.length) return;
  if (typeof practiceOn === 'function' && practiceOn()) return;   // practice trades alone (web/practice.js)
  const ts = chart.timeScale(), gap = Math.max(2, ts.options().barSpacing * 0.4) + 2;   // the candle's half width and a gap
  const at = (t) => { const i = tradeBar(t); return i == null ? null : logicalX(ts, i); };
  const cut = S.replay ? S.replay.at : Infinity;
  const other = (x) => (x.symbol && x.symbol !== S.symbol ? ` ${x.symbol}` : ''), named = new Set(), marks = [], tags = [], cells = new Map();
  // what is drawn, by 64 px of width: [left, right, y, half its height]. over: the first of them a box would lie on
  const at64 = (l, r) => Array.from({ length: Math.floor(r / 64) - Math.floor(l / 64) + 1 }, (_, k) => Math.floor(l / 64) + k);
  const put = (...box) => at64(box[0], box[1]).forEach((c) => { if (!cells.has(c)) cells.set(c, []); cells.get(c).push(box); });
  const over = (l, r, y, h) => { for (const c of at64(l, r)) for (const p of cells.get(c) || []) if (l < p[1] && r > p[0] && Math.abs(y - p[2]) < h + p[3]) return p; return null; };
  const full = (x) => cells.get(Math.floor(x / 64))?.length > 60;   // (zoomed far out: arrows and lines only)
  ctx.save();
  ctx.font = `600 11px ${css('--font')}`;
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  for (const t of S.fillTrades) {
    if (t.exit_ts > cut || t.exit == null || t.off) continue;
    let x0 = at(t.entry_ts), x1 = at(t.exit_ts);
    const y0 = candles.priceToCoordinate(t.entry), y1 = candles.priceToCoordinate(t.exit);
    if ([x0, x1, y0, y1].includes(null)) continue;
    x0 -= gap; x1 -= gap;   // from arrow tip to arrow tip
    const col = t.net > 0 ? '#26a69a' : '#ef5350';
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.5;
    ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
    ctx.setLineDash([]);
    tags.push([t, col, x1 + 2 * gap + 4, y1]);   // right of the exit bar
  }
  for (const f of S.fills) {
    if (f.ts > cut || f.off) continue;   // (off: another contract month than these bars, its price would be beside them)
    const x = at(f.ts), y = candles.priceToCoordinate(f.price);
    if (x == null || y == null) continue;
    const buy = f.side > 0, s = 6, tip = x - gap, base = tip - s * 1.6, col = buy ? C.up : C.down;
    ctx.fillStyle = col;
    ctx.strokeStyle = '#000000';
    ctx.lineWidth = 1;
    ctx.beginPath();   // ► its tip at the fill price, just left of the candle
    ctx.moveTo(tip, y); ctx.lineTo(base, y - s); ctx.lineTo(base, y + s);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.fillRect(base - 5, y - 1, 5, 2);   // a short shaft
    put(base - 5, tip, y, s);
    const first = other(f) && S.fillsOpen != null && f.ts >= S.fillsOpen && !named.has(f.symbol) && !S.fillTrades.some((t) => t.symbol === f.symbol && t.entry_ts <= f.ts && t.exit_ts >= f.ts);
    if (first) named.add(f.symbol);
    marks.push([`${buy ? '+' : '−'}${f.qty}${first ? other(f) : ''}`, col, base - 7, y]);
  }
  ctx.textAlign = 'right';
  ctx.strokeStyle = css('--chart-bg');   // an outline: readable over the candles
  ctx.lineWidth = 3;
  for (const [label, col, at0, y] of marks) {
    if (full(at0)) continue;
    const w = ctx.measureText(label).width;
    let right = at0, hit = over(right - w, right, y, 6);
    for (let k = 0; hit && k < 4; k++) { right = hit[0] - 4; hit = over(right - w, right, y, 6); }
    if (hit) continue;
    put(right - w, right, y, 6);
    ctx.strokeText(label, right, y);
    ctx.fillStyle = col;
    ctx.fillText(label, right, y);
  }
  ctx.textAlign = 'center';
  for (const [t, col, x, y] of tags) {
    if (full(x)) continue;
    const label = money(t.net) + other(t), w = ctx.measureText(label).width + 10, dy = [0, 19, -19, 38, -38].find((d) => !over(x, x + w, y + d, 9));
    if (dy === undefined) continue;
    put(x, x + w, y + dy, 9);
    ctx.fillStyle = col;
    ctx.fillRect(x, y + dy - 9, w, 18);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(label, x + w / 2, y + dy);
  }
  ctx.restore();
}
const fillPrim = {
  p: null,
  views: [{ zOrder: () => 'top', renderer: () => (fillPrim.p ? { draw: (target) => target.useMediaCoordinateSpace(({ context }) => drawFills(context)) } : null) }],
  attached(p) { this.p = p; },
  detached() { this.p = null; },
  paneViews() { return this.views; },
  update() { if (this.p) this.p.requestUpdate(); },
};
candles.attachPrimitive(fillPrim);

// ---- layers: which study draws in front of which, set in the Studies menu (On this chart, front first) -------------
// A pane paints in three passes: primitives marked 'bottom', then the series in their order (each followed by its
// 'normal' primitives), then 'top'; within a pass, primitives paint in the order attached. The drawn studies hang on
// the candles: behind the bars they are 'bottom'; in front, 'top', or 'normal' (right after the bars) when a line study
// (VWAP, EMA, HTF EMA: series, ordered around the candles) is in front of them. So behind the bars the line studies are
// always in front of the drawn ones, and in front of the bars a drawn study can't sit between two line studies: the
// menu shows the order as drawn. Drawings and alert lines are always in front.
const LAYER_PRIMS = { fills: fillPrim, big: bigPrim, lines: llPrim, amt: amtPrim, tpo: tpoPrim, gap: gapPrim, ifthen: ifPrim,
  econ: econPrim, right: rangePrim, lvidx: ixPrim };
const layerPrims = () => ({ ...LAYER_PRIMS, ...vpPrims, ...llPrims, ...Object.fromEntries(orKeys().map((k) => [k, orPrimOf(k)])) });   // with the volume profiles on the chart and Level Lines 2, each its own
const vwapLines = (k) => (S.vwx[k] ? Object.values(S.vwx[k].lines) : []);
const LAYER_LINES = { ve: () => vwapLines('ve'), vr: () => vwapLines('vr'), avwap: () => Object.values(S.avx).flatMap((x) => Object.values(x.lines)), hema: () => [hemaOf().line], dsma: () => dsmaLines,
  ...Object.fromEntries(Object.keys(IND_DEFS).filter((t) => !IND_DEFS[t].pane)
    .map((t) => [`i:${t}`, () => S.inds.filter((x) => x.c.type === t).flatMap((x) => x.plots.map((p) => p.s))])) };
// As it was drawn before there was a choice: front first.
const LAYER_DEFAULT = ['fills', 'big', 'lines', 'amt', 'tpo', 'gap', 'ifthen', ...VP_KINDS, ...Object.keys(LAYER_LINES).filter((id) => id.startsWith('i:')),
  'hema', 'dsma', 'avwap', 'vr', 've', 'bars', 'econ', 'right'];
LAYER_DEFAULT.splice(LAYER_DEFAULT.indexOf('amt'), 0, 'orng');   // the opening ranges: in front of the AMT Toolkit's levels
LAYER_DEFAULT.splice(LAYER_DEFAULT.indexOf('orng'), 0, 'lvidx');   // ES levels on SPX: in front of those (a chart of SPX has neither)
function layerZ(p) { for (const v of p.views) { const z = v.zOrder; v.zOrder = () => p._z || z(); } }   // its pass: applyLayers
Object.values(LAYER_PRIMS).forEach(layerZ);
// Another HTF EMA or volume profile is a layer of its own, after the ones before it.
// (the chart's other VWAPs: each a layer of its own, in front of the RTH and session VWAPs)
const layerDefault = () => LAYER_DEFAULT.flatMap((id) => (MULTI.includes(id) ? instKeys(id) : id === 'vr' ? [...vwKeys().slice(2), 'vr'] : id === 'orng' ? orKeys() : [id]));
const layerLines = (id) => (baseOf(id) === 'hema' ? [hemaOf(id).line] : VW_RE.test(id) ? vwapLines(id) : LAYER_LINES[id]());
const isLineLayer = (id) => id in LAYER_LINES || baseOf(id) === 'hema' || VW_RE.test(id);
function layersClean(a) {   // every layer once; one it has not seen goes next to its neighbour in the default
  const def = layerDefault(), out = Array.isArray(a) ? [...new Set(a.filter((id) => def.includes(id)))] : [];
  def.forEach((id, i) => {
    if (out.includes(id)) return;
    const prev = def.slice(0, i).reverse().find((x) => out.includes(x));
    out.splice(prev ? out.indexOf(prev) + 1 : 0, 0, id);
  });
  return out;
}
function loadLayers() {
  return layersClean(ownTab() ? ownTab().own.layers : rawLocal('layers', []));
}
S.layers = loadLayers();
const layerOn = (id) => id === 'bars' || (!!stItem(id) && stOn(stItem(id)));
// ⚙ Chart's "Price bars in front" (the default): the candles over every study, whatever the layer order, but your fills
// and big-trade bubbles (marks on the bars) still in front of them.
const BARS_UNDER = new Set(['fills', 'big']);
const barsForward = (order) => [...order.filter((id) => BARS_UNDER.has(id)), 'bars', ...order.filter((id) => id !== 'bars' && !BARS_UNDER.has(id))];
// The studies that are on, as drawn (front first), and the pass each paints in.
function layerPlan(order) {
  if (S.cs.barsFront) order = barsForward(order);
  const on = order.filter(layerOn), b = on.indexOf('bars'), front = on.slice(0, b), back = on.slice(b + 1), line = isLineLayer;
  const k = front.findIndex(line), top = k < 0 ? front : front.slice(0, k), under = k < 0 ? [] : front.slice(k);
  const lines = under.filter(line), normal = under.filter((id) => !line(id)), backLines = back.filter(line), bottom = back.filter((id) => !line(id));
  return { top, lines, normal, backLines, bottom, order: [...top, ...lines, ...normal, 'bars', ...backLines, ...bottom] };
}
// The line studies and the bars, back to front: the series order of the price pane.
function layerSeries() {
  const plan = layerPlan(S.layers), lines = (ids) => ids.slice().reverse().flatMap(layerLines);
  const want = [...lines(plan.backLines), vol, ...(altSeries ? [altSeries] : []), candles, ...lines(plan.lines)];   // alt bars under the see-through candles
  const all = candles.getPane().getSeries(), order = [...want.filter((s) => all.includes(s)), ...all.filter((s) => !want.includes(s))];
  if (order.every((s, i) => all[i] === s)) return;
  order.forEach((s, i) => s.setSeriesOrder(i));
}
let layerAttached = [];
function applyLayers() {
  const plan = layerPlan(S.layers);
  plan.order.filter((id) => VP_KINDS.includes(baseOf(id))).forEach(vpPrim);   // (one just put on: drawn from now)
  plan.order.filter((id) => baseOf(id) === 'lines').forEach(llPrimOf);
  const prims = layerPrims();
  for (const [z, ids] of [['top', plan.top], ['normal', plan.normal], ['bottom', plan.bottom]]) for (const id of ids) prims[id]._z = z;
  const back2front = (ids) => ids.slice().reverse().map((id) => prims[id]);
  const drawn = [...back2front(plan.bottom), ...back2front(plan.normal), ...back2front(plan.top)];
  const seq = [...Object.values(prims).filter((p) => !drawn.includes(p)), sessionBreaks, fpPrim, dsmaPrim, ...drawn, alertPrim, drawings.prim, countdown];
  if (seq.some((p, i) => layerAttached[i] !== p)) {   // attach order is paint order within a pass
    for (const p of seq) if (p.p) candles.detachPrimitive(p);
    for (const p of seq) candles.attachPrimitive(p);
    layerAttached = seq;
  }
  S.layersReady = true;
  layerSeries();
}
function setLayers(order) {
  S.layers = layersClean(order);
  if (!studyStore('layers', [...S.layers])) local.set('layers', JSON.stringify(S.layers));
  cellPost('state');
  applyLayers();
  stRender();
}
applyLayers();

const journalOpen = () => $('#tab-journal').classList.contains('on') && !$('main').classList.contains('side-off');
// A trade from the journal: its symbol on the chart (the active chart in a layout), scrolled to its entry.
function journalShow(t) {
  const sym = tradeChart(t.symbol);
  if (!S.instruments[sym]) { toast(`${t.symbol} is not a chart symbol here`); return; }
  if (TK_MULTI) { workspaces.toActive({ type: 'journal', symbol: t.symbol, entry_ts: t.entry_ts, mark: t.mark }); return; }   // that chart scrolls to it itself
  if (S.symbol === sym && S.bars.length) { goToTime(t.entry_ts); return; }
  S.goTo = { sym, ms: t.entry_ts };   // when its history is in (applyHistory)
  setSymbol(sym);
}
function goToTime(ms) {
  // a phone's Journal page: the chart has no width, so its bars' view waits for one (viewLoad); this goes after it
  if (S.viewHeld) { S.goTo = { sym: S.symbol, ms }; return; }
  const i = barIndexTo(S.bars, ms);
  if (i < 0) {
    olderGo(() => S.bars[0].t <= ms, () => goToTime(ms), () => 'That trade is older than the stored history of this timeframe: pick a longer one');
    return;
  }
  chart.timeScale().setVisibleLogicalRange({ from: i - 40, to: i + 60 });
}
let jrTimer = 0;
function onFill(m) {   // a new fill: markers (the chart's symbols and account only, from the fill on) and the journal refresh
  const f = m.fill;
  if (!f || (fillSyms().includes(f.symbol) && (!fillAcct() || f.account === fillAcct()))) fillsSchedule(300, f?.ts);
  if (typeof journalLoad === 'function' && journalOpen()) { clearTimeout(jrTimer); jrTimer = setTimeout(typeof journalSoon === 'function' ? journalSoon : journalLoad, 300); }   // several at once: asked once
}

// ---- workspaces and layouts (layout.js) --------------------------------------------------------------------------------
// The page itself (one chart, or the page around several) keeps the workspaces; a chart in a layout talks to it.
workspaces = TK_CELL === null ? createWorkspaces({
  api, toast, fail, ask, local,
  onActive: (m) => hostActive(m),
  reload: reloadWhenIdle,
}) : null;
workspaces?.render();
// Several charts: the Plan tab, watchlist highlight and the Studies boxes on the Plan tab follow the chart last clicked.
function hostActive(m) {
  if (m.set && typeof m.set === 'object') {   // its open tab's study settings: what the Indicators dialog here edits
    const moved = JSON.stringify(m.set) !== JSON.stringify(S.cellSet);
    S.cellSet = m.set;
    S.cellWhere = typeof m.where === 'string' ? m.where : '';
    if (moved) { indSets(); renderAmtMenu(); }
  }
  if (Array.isArray(m.inds)) {   // its indicators, order and hidden ones: what the Studies menu here shows and edits
    const inds = m.inds.map(indClean).filter(Boolean).slice(0, IND_MAX);
    if (JSON.stringify(inds) !== JSON.stringify(S.indCfg)) S.indCfg = inds;
  }
  if (m.hidden && typeof m.hidden === 'object') S.stHidden = { ...m.hidden };
  if (m.vwaps && typeof m.vwaps === 'object') S.vwSet = vwSetClean(m.vwaps);   // its VWAPs' settings
  if (m.orngs && typeof m.orngs === 'object') S.orSet = orSetClean(m.orngs);   // its opening ranges'
  if (m.st && typeof m.st === 'object') {   // the other HTF EMAs, volume profiles and VWAPs: its own, none of the last chart's
    const st = { ...S.st, ...m.st }, inst = (o) => Object.keys(o).filter((k) => INST_RE.test(k)).sort().join();
    for (const k of Object.keys(st)) if ((INST_RE.test(k) || VW_RE.test(k) || OR_RE.test(k)) && !(k in m.st)) delete st[k];
    const moved = inst(st) !== inst(S.st);
    S.st = st;
    if (moved) indSets();
    renderStudiesMenu();
    indDlg.refresh();
  }
  if (Array.isArray(m.layers)) S.layers = layersClean(m.layers);   // (after its studies: their layers)
  if (SPEC_RE.test(m.spec || '')) S.spec = m.spec;   // the alert dialog's default timeframe
  if (typeof m.rth === 'boolean') S.rth = m.rth;   // and the hours a new indicator alert computes on, as the chart shows
  if (!chartSym(m.sym) || m.sym === S.symbol) return;
  S.symbol = m.sym;
  S.spec = m.spec;
  watch.markActive();
  indSets();
  renderAmtMenu();   // the symbol's AMT alert switch and alert settings
  indDlg.refresh();
  renderPlanLines(false);   // another symbol's levels show; the edits stay between ES and MES (the same levels)
  S.lvStatus = null;
  loadPlanLevels();
  subscribe();
  renderAlerts();
}
// A chart in a layout: says which symbol, timeframe and studies it shows, moves the other crosshairs, and takes
// symbols, timeframes, studies and alerts from the page around it.
function cellPost(type) {
  if (TK_CELL === null || !chartSym(S.symbol)) return;
  window.parent.postMessage({ tk: true, type, sym: S.symbol, spec: S.spec, st: S.st, set: tabSet(), where: setWhere(), inds: S.indCfg,
    layers: S.layers, hidden: S.stHidden, vwaps: S.vwSet, orngs: S.orSet, rth: S.rth, linked: linkedChange, forced: specForced === S.spec }, location.origin);
  specForced = '';
}
let xhairFrame = 0, xhairMs;
function cellXhair(ms) {
  xhairMs = ms;
  if (!xhairFrame) xhairFrame = requestAnimationFrame(() => { xhairFrame = 0; window.parent.postMessage({ tk: true, type: 'xhair', ms: xhairMs }, location.origin); });
}
if (TK_CELL !== null) {
  document.addEventListener('pointerdown', () => cellPost('active'), true);
  $('#chart').addEventListener('pointerleave', () => cellXhair(null));
  window.addEventListener('focus', () => cellPost('active'));
  window.addEventListener('message', (e) => {
    if (e.origin !== location.origin || !e.data?.tk) return;
    const m = e.data;
    if (m.type === 'symbol' || m.type === 'spec') {
      linkedChange = !!m.link;
      try { if (m.type === 'symbol') setSymbol(m.sym); else setSpec(m.spec); } finally { linkedChange = false; }
    }
    else if (m.type === 'study' && VW_RE.test(m.key) && m.on === null) vwRemove(m.key);   // another VWAP taken off on the page
    else if (m.type === 'study' && OR_RE.test(m.key) && m.on === null) orRemove(m.key);   // another opening range
    else if (m.type === 'study' && INST_RE.test(m.key)) { if (m.on === null) instRemove(m.key); else if (!(m.key in S.st)) instPut(m.key, tabSet()[baseOf(m.key)]); else { S.st[m.key] = !!m.on; studiesChanged(m.key); } }
    else if (m.type === 'study') { if (!replayBlocks(m.key)) { S.st[m.key] = m.on; studiesChanged(m.key); } }
    else if (m.type === 'indset' && typeof m.key === 'string' && m.value && typeof m.value === 'object') tabSetSave(m.key, m.value);
    else if (m.type === 'indall' && typeof m.key === 'string') studyAllHere(m.key, m.freeze);
    else if (m.type === 'indsall' && m.ind?.std) indsAllHere(m.ind);   // another chart's Apply to all charts: a standard indicator's
    else if (m.type === 'orall' && m.or?.rec) orAllHere(m.or);   // ...an opening range's
    else if (m.type === 'vwall' && m.vw?.rec) vwAllHere(m.vw);   // ...a VWAP's
    else if (m.type === 'stpart') cellPart(m.part, m.value);
    else if (m.type === 'set' && m.key === 'chartSet') { try { const cs = JSON.parse(m.value); applyCs(cs); csToAllTabs(csFrom(cs)); } catch { /* not settings */ } }
    else if (m.type === 'alert') openAlertDialog({ price: m.price, sym: m.sym });
    else if (m.type === 'key') quickOpen(m.key);
    else if (m.type === 'journal') { if (typeof journalMark !== 'function' || journalMark(m.mark || null)) journalShow({ symbol: m.symbol, entry_ts: m.entry_ts }); }   // a trade clicked in the page's Journal
    else if (m.type === 'xhair') {
      // the pointer is on this chart (another's move as it left that one can come after it got here), on its + or its
      // + menu: the crosshair here is the pointer's, or the one held at the +
      if (plusOver || plusOnTag || ctxBeside || (!plusTouch && $('#chart').matches(':hover'))) return;
      S.xhairLinked = true;   // the crosshair moves this makes are not the pointer's (the library tells them later, with no pointer event)
      plusOff();   // nor is a + left a moment after the pointer: the linked crosshair's label shows
      if (m.ms == null || !S.bars.length) { chart.clearCrosshairPosition(); return; }
      let lo = 0, hi = S.bars.length - 1;   // the bar this chart has at that moment
      if (S.bars[0].t > m.ms) { chart.clearCrosshairPosition(); return; }
      while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (S.bars[mid].t <= m.ms) lo = mid; else hi = mid - 1; }
      chart.setCrosshairPosition(S.bars[lo].c, timeOf(S.bars[lo]), candles);
    }
  });
}

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
start();
if (stReset && TK_CELL === null) {   // the studies were reset to the NinjaTrader chart set: say so, and save it in the workspace
  setTimeout(() => { toast('Studies now match the NinjaTrader chart. Studies ▾ adds the rest.'); local.set('studies', JSON.stringify(S.st)); }, 4000);
}
