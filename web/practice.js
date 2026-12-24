'use strict';
/* Practice trading in bar replay (docs/CHARTS.md "Practice trading"): the Practice bar under the chart (size, Buy, Sell, the
   position, Close, stop, target), orders and the position drawn on the replayed chart and dragged, practice fills with a P,
   Random day and Resume in the replay bar, sessions, results and settings. Nothing in here is a real order: it asks
   /api/practice only (practice_service.py), and the server decides every fill, from data after the replay's clock.

   Loaded after app.js, whose chart, menu and helpers it uses (S, candles, chart, api, ask, showMenu, toast, px, snap, ax, money).
   app.js calls the functions at the end of this file, each looked for first and caught here, so the replay runs on without it:
   practiceUi (every start, load, step, play, pause and exit, the clock already moved), practiceStart (before a start or a jump),
   practiceGate (before the next bar), practiceMenuItems (the chart's menu), practiceOn (the real fills are hidden while it is up).

   One request at a time, in order: a step waits for the answer of the one before (practiceGate), so what the page shows is what
   the server has at that clock. No answer: the replay stops and the same action, its id too, is sent again until it is answered,
   so it is never lost and never done twice. With no position and no order, stepping asks nothing. */
const Practice = (() => {
  const API = '/api/practice', off = TK_MULTI;   // the page around a layout: each chart in it has its own replay, so its own run
  const narrow = matchMedia('(max-width: 760px)'), mid = matchMedia('(max-width: 1000px)');   // a phone; an upright iPad: shorter texts, so its bar keeps two rows
  const low = matchMedia('(max-height: 480px)');   // a phone on its side, a chart of a 2 x 2 layout: the bar is one row, the rest of it in its ⋯ menu
  const P = {
    there: null,       // the server has practice trading: true, false, null (not asked yet)
    on: local.get('ptOn', '') === '1',
    cfg: null,         // sessions, settings and runs left open, for the chart's symbol (cfg.of)
    run: null, fills: [], trades: [],   // the run as last answered, its fills and finished trades
    ctx: null,         // the clock and the chart of the bars shown: what an action is sent with
    seen: null,        // an order here would be marked: {now: 0 | 1 seen before | 2 today's session, until, last: the last price, at, sym}
    lo: null, start: 0, spanned: '', sentAt: 0,   // what this replay has shown: from the left-most bar's open to the clock
    hold: false,       // a start or jump whose bars are not in yet, or did not come: the ones on the chart are of the clock before it
    left: null,        // the bars of the replay just left: on the chart until the live ones are in
    live: false,       // a replay is on (the last practiceUi's)
    acts: 0,           // actions sent or waiting to be
    lost: false,       // no answer to the one on its way: it is sent again
    behind: false,     // ⏭ pressed meanwhile: done once the answer is in
    advanced: '',      // the clock and chart the last advance was for
    playing: false, asked: null, dlg: null, pass: false, next: null, late: false,
    drag: null, moving: new Map(), days: null, gen: 0,
  };

  // ---- small helpers -----------------------------------------------------------------------------------------------------
  const el = (tag, props = {}, ...kids) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...kids.filter((k) => k != null && k !== false));
    return e;
  };
  const btn = (text, title, fn, cls = '') => {
    const b = el('button', { type: 'button', textContent: text, title, className: cls });
    b.onclick = (e) => { b.blur(); fn(e); };   // or Space, which plays the replay, would press it again
    return b;
  };
  const when = (t) => `${ax.day.format(t)} ${ax.hm.format(t)}`;   // as the replay bar beside it
  const tight = () => mid.matches || low.matches;
  const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
  const sideOf = (q) => (q > 0 ? 'long' : 'short');
  const cap = (s) => s[0].toUpperCase() + s.slice(1);
  const dollars = (v) => `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(Math.round(v)).toLocaleString('en-US')}`;   // money, whole
  const usd = (v) => `$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
  const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '');
  const future = () => !S.ext && !!S.instruments[S.symbol];
  const live = () => P.run && !P.run.ended;
  const busy = (b) => !!(b && (b.qty || b.orders.length));
  const stakes = (run = P.run) => !!run && !run.ended && Object.values(run.books).some(busy);
  const book = () => (live() ? P.run.books[S.symbol] : null) || null;
  const waiting = () => book()?.orders.filter((o) => o.type === 'market') || [];
  const shown = () => !off && !!P.there && P.on && !!S.replay && future();   // the practice bar is up
  const ready = () => shown() && !S.replay.loading && !P.hold && !P.lost && P.cfg?.of === S.symbol;
  const set = () => P.cfg?.sym || {};
  const day = (t) => Math.floor((ctWall(t) + 8 * 3600e3) / 864e5);   // the trade date, 16:00 CT to 16:00: an order in the hour the market is shut fills in the next
  const noMore = () => { const r = S.replay; return !!r && r.idx >= r.data.length && r.nextAt == null; };
  const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  // Regular hours up to t, their close with them (CT, as the server's RthClock).
  const inHours = (t) => {
    const h = inst().rth?.map((x) => +x.slice(0, 2) * 60 + +x.slice(3, 5)), m = (ctWall(t) % 864e5) / 60_000;
    return !h || (m > h[0] && m <= h[1]);
  };
  // The clock is past the last bar drawn: a longer timeframe chosen, or a time typed, inside a bar. That bar comes later, and the
  // last price is not the chart's. Nor is it past a regular-hours chart's hours: a 1h bar to 15:30, or a day's, has trades to 15:00 only.
  const inside = () => {
    const r = S.replay, i = r ? r.idx - 1 : -1, at = P.ctx?.at;
    return i >= 0 && at != null && (at > barEnd(r.data, i, r.kind, r.period, r.days, r.endAt ?? r.nextAt) || (P.ctx.rth && !inHours(at)));
  };
  // The last price before the clock: the server's for this clock (the run's, else asked for by seenHere), else the last bar drawn's
  // close. Null: not known yet.
  const served = () => {
    const b = book(), at = P.ctx?.at;
    if (b?.last != null && P.run.clock === at) return b.last;
    return P.seen?.at === at && P.seen?.sym === S.symbol ? P.seen.last ?? null : null;
  };
  const lastPrice = () => served() ?? (inside() ? null : S.bars.at(-1)?.c ?? null);

  // ---- requests: one at a time, in order ----------------------------------------------------------------------------------
  let tail = Promise.resolve(), kick = null;
  const queue = (fn) => { const p = tail.then(fn); tail = p.catch((e) => console.error('practice:', e)); return tail; };
  async function post(body, gen) {
    for (let n = 0; ; n++) {
      try { return await api('POST', `${API}/act`, body, { timeout: 15000 }); } catch (e) {
        if (e.status && (e.status < 500 || e.status === 503)) throw e;   // refused, or the database can't be written: said, not repeated
        if (gen !== P.gen) throw e;   // the replay was left meanwhile
        P.lost = true;
        replayPause();
        render();
        if (!n) toast('Practice: no answer from the server. The replay is paused; press ▶ to go on.', 8000);
        await new Promise((done) => { const t = setTimeout(done, n ? 5000 : 1500); kick = () => { clearTimeout(t); done(); }; });
      } finally { P.lost = false; }
    }
  }
  // An action, sent with the clock it was made at. quiet: the replay is being left, nothing of the answer is shown.
  function act(op, more = {}, quiet = false) {
    // since: from when this chart has shown its symbol without a break. What the server marks as shown begins there, not at the
    // run's own start: a jump ahead shows nothing of the days between.
    const { at, symbol, rth, daily, tied } = P.ctx, body = { id: newId(), op, at, since: Math.min(P.start || at, at), symbol, rth, daily, tied, ...more }, gen = P.gen;
    P.acts++;
    render();
    return queue(async () => {
      try {
        if (!quiet && gen !== P.gen) return false;
        if (!('run' in body)) body.run = live() ? P.run.id : null;
        if (body.run == null && op !== 'order') return false;
        body.have = P.run && P.run.id === body.run ? P.fills.length : 0;
        const d = await post(body, gen);
        if (!quiet && gen === P.gen) take(d);
        return true;
      } catch (e) {
        if (!quiet && gen === P.gen) refused(e, body);
        return false;
      } finally {
        P.acts--;
        P.moving.clear();
        render();
        lines.update();
        if (!P.acts && P.behind) {   // ⏭ pressed while the last step's answer was out
          P.behind = false;
          if (S.replay && !S.replay.playing) replayStep();
        }
      }
    });
  }
  function take(d) {
    const run = d.run;
    if (P.run?.id !== run.id) { P.fills = []; P.trades = []; }
    if (P.run?.flat_at && !run.flat_at) P.asked = null;   // the close that was chosen went with its orders: a new one's is not taken care of yet
    P.run = run;
    P.fills.push(...d.fills);
    if (d.trades.length) { P.trades = d.trades; counts(); }
    P.seen = { ...run.seen, last: run.books[S.symbol]?.last, at: run.clock, sym: S.symbol };
    if (!stakes()) notOpen(run.id);
    say(d);
    if (P.fills.length !== run.nfills) reload(run.id);   // out of step (a trade on another device): all of it again
  }
  const reload = (id) => {
    const gen = P.gen;
    return queue(async () => {
      const d = await api('GET', `${API}/runs/${id}?${viewQuery()}`);
      if (gen === P.gen) { adopt(d); P.advanced = viewKeyOf(d.run.id, d.run.clock); }   // (as this chart sees it: nothing more to ask at that clock)
    }).then(() => { render(); lines.update(); });
  };
  const viewQuery = () => `symbol=${encodeURIComponent(S.symbol)}&rth=${S.rth}&daily=${calSpec()}`;
  const viewKeyOf = (id, at) => [id, at, S.symbol, !!S.rth, calSpec()].join(' ');
  function adopt(d) { P.run = d.run; P.fills = d.fills; P.trades = d.trades; P.advanced = ''; }
  function forget() { P.run = null; P.fills = []; P.trades = []; P.advanced = ''; P.asked = null; }
  const notOpen = (id) => { if (P.cfg) P.cfg.open = P.cfg.open.filter((r) => r.id !== id); };

  function refused(e, body) {
    if (e.status === 404 && body.run != null) { notOpen(body.run); forget(); toast(e.message); return; }
    if (e.status === 409) {   // another device had this run
      if (/ended/.test(e.message)) { notOpen(body.run); forget(); toast(e.message); return; }
      reload(body.run).then(() => {
        if (!live()) return;
        toast(`This practice run went on on another device, to ${when(P.run.clock)}: the replay goes there.`, 7000);
        P.pass = true;
        replayStart(P.run.clock);
      });
      return;
    }
    if (e.status === 503) replayPause();
    const tell = (last) => toast(`Practice: ${e.message}${last != null ? ` Last price: ${fmtSym(body.symbol, last)}.` : ''}`, 6000);
    if (/last price/i.test(e.message)) priceAt(body.symbol, body.at).then(tell); else tell(null);
    P.advanced = '';   // (nothing written, or a step refused: the next step sends its clock, and the server catches up)
    P.behind = false;
    if (body.op === 'flat') P.asked = null;   // the close is not taken care of: asked again
    if (e.status !== 503 && body.op !== 'advance' && stakes() && P.run.clock < P.ctx.at) advance();   // a step before it never arrived: its fills are not lost with the refusal
  }

  // The price the server refused it by, its own at that clock, not the chart's last close: the menu goes by it too from then on.
  async function priceAt(symbol, at) {
    const gen = P.gen, still = () => gen === P.gen && P.ctx?.at === at && S.symbol === symbol;
    if (still() && served() != null) return served();
    let d = null;
    try { d = await seenAt(symbol, at); } catch { /* the page's own, then */ }
    if (d?.last != null && still()) P.seen = { ...d, at, sym: symbol };
    return d?.last ?? (still() ? lastPrice() : null);
  }

  // What just happened, in one toast.
  const MARKS = {
    'stop assumed': "The minute's trades are not stored: the stop was counted.",
    'order assumed': "The minute's trades are not stored: the worse order of things was counted.",
    'maybe a roll': 'The contract may have rolled here: the price step can be the roll, not the market.',
  };
  function fillText(f) {
    const what = `${f.side > 0 ? 'bought' : 'sold'} ${f.qty} @ ${fmtSym(f.symbol, f.price)}`;
    const how = { Stop: 'stopped out, ', Target: 'target reached, ', Close: 'closed, ', 'Close at the close': 'out at the close, ', Roll: 'the contract rolled, out at the last price before it: ', 'Run ended': 'out at the last price, ' }[f.name] || '';
    return `${f.symbol === S.symbol ? '' : `${f.symbol} `}${how}${what}${/ (limit|stop)$/.test(f.name) ? ` (${f.name.split(' ')[1]})` : ''}`;
  }
  function say(d) {
    const all = [];   // a reversal is two fills of one order (out, then in): said as the one trade it was
    for (const f of d.fills) {
      const p = all.at(-1);
      if (p && f.order_id && p.order_id === f.order_id && p.symbol === f.symbol) all[all.length - 1] = { ...p, qty: p.qty + f.qty }; else all.push(f);
    }
    const out = all.slice(-3).map(fillText), n = all.length - out.length;
    if (n > 0) out.unshift(`${plural(n, 'fill')} before`);
    const marks = Object.keys(MARKS).filter((m) => d.fills.some((f) => f.mark.includes(m))).map((m) => MARKS[m]);
    const text = [out.length ? `${cap(out.join(', then '))}.` : '', ...marks, ...d.said].filter(Boolean).join(' ');
    if (text) toast(`Practice: ${text[0].toLowerCase()}${text.slice(1)}`, marks.length || d.said.length || out.length > 1 ? 8000 : 5000);
  }

  // ---- the server's settings, sessions and runs left open --------------------------------------------------------------------
  let cfgOn = null, cfgFailed = 0;
  async function loadCfg(again = false) {
    if (cfgOn) { await cfgOn; if (!again) return; }
    if (off || !future() || (!again && (P.cfg?.of === S.symbol || P.there === false || Date.now() - cfgFailed < 10_000))) return;
    cfgOn = loadCfgNow();
    try { await cfgOn; } finally { cfgOn = null; }
    if (future() && P.there && P.cfg?.of !== S.symbol && !cfgFailed) { loadCfg(); return; }   // another symbol meanwhile
    draw();
    if (S.replayPick) pickRow();
    leftOpen();
  }
  async function loadCfgNow() {
    const sym = S.symbol;
    cfgFailed = 0;
    try {
      const d = await api('GET', `${API}?symbol=${encodeURIComponent(sym)}`);
      P.there = true;
      for (const w of [putBusy, putWant]) if (w?.symbol === sym) Object.assign(d.sym, w.set);   // typed here, not on the server yet: never lost to its older answer
      if (sym === S.symbol) P.cfg = { ...d, of: sym };
    } catch (e) {
      cfgFailed = Date.now();
      if (e.status === 404) P.there = false;   // a server without it: no button, no Random day
      else if (P.there) toast(`Practice: ${e.message}`);
    }
  }
  async function counts() {   // the sessions with their trades counted, nothing else of the settings
    try {
      const d = await api('GET', `${API}?symbol=${encodeURIComponent(S.symbol)}`);
      if (P.cfg) P.cfg.sessions = d.sessions;
    } catch { /* as it was */ }
  }
  let putWant = null, putBusy = null, putTimer = 0;
  function save(change) {   // the symbol's own settings: at once here, a moment later on the server (several clicks: one request)
    const sym = S.symbol;
    Object.assign(P.cfg.sym, change);
    if (putWant && putWant.symbol !== sym) savePut();
    putWant = { symbol: sym, set: { ...putWant?.set, ...change } };
    clearTimeout(putTimer);
    putTimer = setTimeout(savePut, 400);
    render();
  }
  function savePut() {
    const body = putWant;
    putWant = null;
    clearTimeout(putTimer);
    return body ? put(body) : null;
  }
  const put = (body) => { if (body.symbol) putBusy = body; return api('PUT', `${API}/settings`, body).finally(() => { if (putBusy === body) putBusy = null; }).then((d) => {
    if (body.symbol && body.symbol === P.cfg?.of && !putWant) P.cfg.sym = d.sym;
    render();
    return true;
  }, (e) => { toast(`Practice: ${e.message}`); loadCfg(true); return false; }); };
  const putAll = (change) => { Object.assign(P.cfg, change); return put(change); };

  // ---- a question: the safe button first and in focus, Escape is the safe one, and no click counts in the first 400 ms -----------
  function choose({ title, text, buttons, check = '', esc = buttons[0].v }) {
    P.dlg?.done(null);
    return new Promise((resolve) => {
      const born = performance.now(), box = check ? el('input', { type: 'checkbox' }) : null;
      const dlg = el('div', { className: 'modal pt-dlg', id: 'pt-ask' });
      dlg.setAttribute('role', 'alertdialog');
      dlg.setAttribute('aria-modal', 'true');
      dlg.setAttribute('aria-labelledby', 'pt-ask-t');
      const done = (v) => { if (!P.dlg || P.dlg.dlg !== dlg) return; P.dlg = null; dlg.remove(); resolve({ v, always: !!box?.checked }); };
      const bs = buttons.map((b, i) => {
        const x = btn(b.label, '', () => { if (performance.now() - born >= 400) done(b.v); }, i ? b.cls || '' : 'safe');
        return x;
      });
      dlg.append(el('div', { className: 'pt-sheet' }, el('div', { className: 'pt-hd' }, el('b', { id: 'pt-ask-t', textContent: title })),
        el('div', { className: 'pt-bd' }, el('p', { textContent: text }), box && el('label', { className: 'chk' }, box, ` ${check}`)),
        el('div', { className: 'pt-ft' }, ...bs)));
      dlg.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') done(esc); };
      P.dlg = { dlg, done };
      document.body.append(dlg);
      bs[0].focus();
    });
  }
  const holding = (run = P.run) => Object.entries(run.books).filter(([, b]) => b.qty)
    .map(([s, b]) => `${sideOf(b.qty)} ${Math.abs(b.qty)} ${s} from ${fmtSym(s, b.avg)}`);
  const working = (run = P.run) => Object.values(run.books).reduce((n, b) => n + b.orders.length, 0);
  function youAre(run = P.run) {
    const h = holding(run), n = working(run);
    return h.length ? `You are ${h.join(' and ')}${n ? `, with ${plural(n, 'working order')}` : ''}.` : `You have ${plural(n, 'working order')}.`;
  }
  const brief = (run) => {   // "long 1 ES", "ES, 2 orders"
    const [s, b] = Object.entries(run.books).find(([, x]) => x.qty) || Object.entries(run.books).find(([, x]) => busy(x)) || [run.symbol, null];
    return b?.qty ? `${sideOf(b.qty)} ${Math.abs(b.qty)} ${s}` : `${s}, ${plural(b?.orders.length || 0, 'order')}`;
  };

  // ---- the replay: starts and jumps ---------------------------------------------------------------------------------------
  // True: a question is open, and its answer starts the replay again.
  function start(at) {
    if (off) return false;
    const r = S.replay, was = P.ctx?.at ?? r?.at;   // was: the clock of the bars shown (a jump that failed left the replay's own at a time never shown)
    if (r && P.acts) { tail.then(() => { if (S.replay === r) replayStart(at); }); return true; }   // the last action's answer first
    if (P.pass) P.pass = false;
    else if (r && stakes() && was !== at) {
      if (at < was) goBack(at); else goAhead(at);
      return true;
    }
    if (r) span(true); else liveView();   // what was on the screen up to now
    if (P.next) {
      if (r && live() && P.run.id !== P.next.run.id) act('end', { why: 'data', run: P.run.id }, true);
      adopt(P.next);
      Object.assign(P, { next: null, ctx: hereAt(at, S.kind), start: at });   // (its bars may not come: the run is at this clock all the same)
    } else if (!r) forget();
    else if (P.run && !stakes() && (at < was || (day(at) !== day(was) && at !== P.run.clock))) {   // flat, and back or to another day (but not where the run is): it just ends, and the next order begins another
      if (live()) act('end', { why: at < was ? 'back' : 'data', run: P.run.id }, true);
      forget();
    }
    Object.assign(P, { hold: true, lo: null, asked: null, late: false, seen: null });
    if (P.drag) dropDrag();
    return false;
  }
  async function goBack(at) {
    replayPause();
    const h = holding(), open = Object.entries(P.run.books).filter(([, b]) => b.qty), last = open.map(([s, b]) => fmtSym(s, b.last)).join(', ');
    // where it goes, by each trade's own mark
    const goes = (b) => (b.seen ? `is kept apart from your results (${MARK[b.seen]})` : 'counts in your results');
    const one = open.every(([, b]) => goes(b) === goes(open[0][1])), where = one ? `${h.length ? ` and ${goes(open[0][1])}` : ''}.` : `. ${open.map(([s, b]) => `${s} ${goes(b)}`).join(', ')}.`;
    const { v } = await choose({ title: 'Go back in time?', text: `${youAre()} Going back ends this run: ${h.length
      ? `the position closes at the last price shown (${last}, less slippage)${where} Orders are cancelled.` : 'the orders are cancelled.'}`,
    buttons: [{ label: 'Stay', v: false }, { label: h.length ? 'Close and go back' : 'Cancel them and go back', v: true, cls: 'danger' }] });
    if (!v) { stay(); return; }
    if (!(await act('end', { why: 'back' }))) return;
    P.pass = true;
    replayStart(at);
  }
  async function goAhead(at) {
    replayPause();
    const { v } = await choose({ title: `Jump ahead to ${when(at)}?`, text: `${youAre()} ${holding().length ? 'Your position and orders stay' : 'Your orders stay'} in the market on the way and can fill.`,
      buttons: [{ label: 'Stay', v: false }, { label: 'Jump ahead', v: true }] });
    if (!v) { stay(); return; }
    P.pass = true;
    replayStart(at);
  }
  const stay = () => { if (S.replay && S.replayPick) replayPicking(false); };

  // An earlier run that still has a position or orders: asked when Practice is on in a replay, and again at a first order.
  const others = () => {   // the runs other charts of this layout have in hand
    try { return TK_CELL === null ? [] : [...parent.document.querySelectorAll('#grid iframe')].map((f) => f.contentWindow).filter((w) => w !== window).map((w) => w.practiceRun?.()).filter(Boolean); } catch { return []; }
  };
  const openRun = () => { const o = others(); return (P.cfg?.open || []).find((r) => r.id !== P.run?.id && !o.includes(r.id)) || null; };
  async function leftOpen(again = false) {   // true: nothing in the way (any more)
    if (!shown() || live() || S.replay.loading || P.hold) return true;
    const run = openRun();
    if (!run || (P.late && !again)) return !run;
    if (P.dlg) return false;
    P.late = true;
    replayPause();
    const { v } = await choose({ title: 'You left a practice trade open', text: `${cap(brief(run))}${holding(run).length ? ` from ${holding(run)[0].split(' from ')[1]}` : ''}, ${when(run.clock)}.`,
      buttons: [{ label: 'Resume it', v: 'resume' }, { label: 'Close it there', v: 'close' }], esc: null });
    if (v === 'resume') { resume(run); return false; }
    if (v !== 'close') return false;
    try {
      await api('POST', `${API}/act`, { run: run.id, id: newId(), op: 'end', why: 'data', at: run.clock, symbol: run.symbol });
      toast(`Practice: ${brief(run)} is closed at the last price it had.`);
    } catch (e) { fail(e); return false; }
    await loadCfg(true);
    return true;
  }
  async function resume(run) {
    let d;
    try { d = await api('GET', `${API}/runs/${run.id}`); } catch (e) { fail(e); loadCfg(true); return; }
    P.on = true;
    local.set('ptOn', '1');
    if (S.replay && S.symbol !== run.symbol) replayExit();
    P.next = d;
    P.pass = true;
    if (S.symbol !== run.symbol) setSymbol(run.symbol);
    replayStart(d.run.clock);
  }

  // ---- the replay: every step, load, play, pause and exit (app.js replayUi). Never asks or holds: replayPause() comes here too ----
  function ui(r) {
    if (off) return;
    build();
    if ((r || S.replayPick) && P.cfg?.of !== S.symbol) loadCfg();
    if (S.replayPick) pickRow(); else P.days = null;
    if (!r) { if (P.live) leave(); draw(); return; }
    P.live = true;
    if (P.hold) {
      if (r.loading || r.shownAt !== r.at) { draw(); return; }   // past here: they are in, or a step went on from the ones before, at their clock again
      Object.assign(P, { hold: false, start: Math.round(r.at) });
    }
    if (P.ctx && P.ctx.symbol !== S.symbol) {   // another symbol at the same clock: what the last one's chart showed, then anew
      span(true);
      Object.assign(P, { lo: null, start: Math.round(r.at), seen: null });
    }
    P.ctx = hereAt(r.at, r.kind);
    if (r.loading) { draw(); return; }
    track();
    if (stakes()) advance();
    else if (shown()) { seenHere(); leftOpen(); }
    span(P.playing && !r.playing);
    P.playing = r.playing;
    draw();
  }
  const hereAt = (at, kind) => ({ at: Math.round(at), symbol: S.symbol, rth: !!S.rth, daily: calSpec(), tied: kind !== 'time' });
  function advance() {   // the run goes where the chart is (also: the close it nears, when the chart's hours change)
    const key = viewKeyOf(P.run.id, P.ctx.at);
    if (P.advanced === key) return;
    P.advanced = key;
    act('advance');
  }
  // Before the next bar is drawn. True: not now (the timer of a playing replay just comes round again).
  function gate(r) {
    if (off) return false;
    if (P.acts) { if (P.lost) kick?.(); if (!r.playing) P.behind = true; return true; }
    if (P.dlg) return true;
    if (!shown() || !stakes() || !P.run.close_at || r.idx >= r.data.length) return false;
    const end = barEnd(r.data, r.idx, r.kind, r.period, r.days, r.endAt ?? r.nextAt), how = P.cfg?.at_close || 'ask';
    if (!(end >= P.run.close_at) || P.asked === P.run.close_at || P.run.flat_at || how === 'hold') return false;
    P.asked = P.run.close_at;   // once a close
    if (how === 'close') { act('flat', { on: true }); if (!r.playing) P.behind = true; return true; }
    atClose(r.playing);
    return true;
  }
  async function atClose(playing) {
    replayPause();
    const close = P.run.close_at, out = ax.hm.format(Math.max(P.run.clock, close - 60_000)), h = holding();
    const { v, always } = await choose({ title: `${S.rth && inst().rth ? 'Regular hours end' : 'The market closes'} at ${ax.hm.format(close)}`, text: youAre(), check: 'Always do this',
      buttons: [{ label: h.length ? 'Hold' : 'Keep them', v: 'hold' }, { label: h.length ? `Close at ${out}` : `Cancel at ${out}`, v: 'close' }] });
    if (!S.replay || v === null) return;
    if (always) putAll({ at_close: v });
    if (v === 'close') await act('flat', { on: true });
    if (!S.replay) return;
    if (playing) replayPlay(); else replayStep();
  }
  function leave() {   // ✕: back to live
    const run = P.run;
    span(true);
    P.gen++;
    if (stakes()) toast(`Practice paused at ${when(run.clock)} with ${brief(run)}. Replay, then Resume, to carry on.`, 8000);
    else if (run) {
      if (!run.ended) act('end', { why: 'data', run: run.id }, true);
      const parts = [run.ntrades && `${plural(run.ntrades, 'trade')}, ${money(run.net)}`, run.nseen && `${plural(run.nseen, 'trade')} seen before kept apart, ${money(run.seen_net)}`].filter(Boolean);
      if (parts.length) toast(`Practice: ${parts.join(' · ')}. They are in ${typeof journalView === 'function' ? 'the Journal under Practice' : "Results, in the practice bar's session menu"}.`, 8000);
    }
    forget();
    if (P.dlg) P.dlg.done(null);
    if (P.drag) dropDrag();
    Object.assign(P, { live: false, hold: false, left: S.bars, ctx: null, lo: null, seen: null, behind: false, cfg: null });
    if (S.replayPick) loadCfg();
  }

  // ---- what the replay has shown (hindsight): spans of time, kept on the server per market -----------------------------------------
  const inView = () => {   // the first and last bar in view, or null
    const v = chart.timeScale().getVisibleLogicalRange(), n = S.bars.length;
    if (!v || !n || v.to < 0 || v.from > n - 1) return null;
    return [Math.max(0, Math.round(v.from)), Math.min(n - 1, Math.round(v.to))];
  };
  function track() {   // the left end only moves down: scrolled back, a longer timeframe
    if (calSpec()) { P.lo = Math.min(P.lo ?? Infinity, P.start); return; }   // a candle a day does not show how a day went
    const v = inView();
    if (v && S.loadedKey === viewKey()) P.lo = Math.min(P.lo ?? Infinity, S.bars[v[0]].t);
  }
  const sendSpan = (symbol, lo, hi) => queue(() => api('POST', `${API}/seen`, { symbol, lo: Math.round(lo), hi: Math.round(hi) }, { timeout: 15000 }).catch(() => {}));
  function span(now) {   // from the left-most bar to the clock: on a pause, a jump, another symbol, the exit; every 10 s while it plays
    const c = P.ctx;
    if (!c || P.lo == null || P.there === false || P.hold || c.at <= P.lo) return;
    const key = `${c.symbol} ${P.lo} ${c.at}`;
    if (key === P.spanned || (!now && Date.now() - P.sentAt < 10_000)) return;
    P.spanned = key;
    P.sentAt = Date.now();
    sendSpan(c.symbol, P.lo, c.at);
  }
  function liveView() {   // the live chart's bars in view as a replay starts (not those of a replay just left: sent as it was left)
    const v = future() && !calSpec() && S.loadedKey === viewKey() && S.bars !== P.left && P.there !== false ? inView() : null;
    if (!v) return;
    const last = S.bars[v[1]].t, end = barEnd(S.bars, v[1], S.kind, isTime() ? specSeconds(S.spec) * 1000 : 0, daysSpec(S.spec));
    const over = last + 864e5 - ((ctWall(last) + 7 * 3600e3) % 864e5);   // its session's end, 17:00 CT: a tick bar with none after it goes on to there at most, not to now
    sendSpan(S.symbol, S.bars[v[0]].t, Math.min(end, over, Date.now()));
  }
  // With nothing at stake no action is sent, so whether an order here would be marked is asked for on its own: at a start, when
  // the clock passes the end of what was seen, on another day. And the last price, where the last bar drawn does not tell it (a range or
  // Renko bar closes at a price worked out, a tick or more from its last trade).
  const seenAt = (symbol, at) => api('GET', `${API}/seen?symbol=${encodeURIComponent(symbol)}&at=${at}`, undefined, { timeout: 15000 });
  let seenBusy = false;
  function seenHere() {
    const { at, symbol } = P.ctx, s = P.seen, made = ['range', 'renko'].includes(S.replay.kind);
    if (seenBusy || (s && s.sym === symbol && at >= s.at && day(at) === day(s.at) && !(s.until && at >= s.until) && !((made || inside()) && s.at !== at))) return;
    seenBusy = true;
    const gen = P.gen;
    queue(async () => {
      try {
        const d = await seenAt(symbol, at);
        if (gen === P.gen && S.symbol === symbol) P.seen = { ...d, at, sym: symbol };
      } catch { /* asked again at the next step */ } finally { seenBusy = false; }
      if (gen === P.gen && P.ctx && P.seen?.at === at && P.ctx.at !== at && !stakes()) seenHere();   // the clock moved meanwhile
      render();
    });
  }
  if (!off) {
    chart.timeScale().subscribeVisibleLogicalRangeChange(() => { if (S.replay && !S.replay.loading && !P.hold && P.ctx) track(); });
    addEventListener('pagehide', () => {
      const c = P.ctx;
      if (c && P.lo != null && !P.hold && c.at > P.lo) fetch(`${API}/seen`, { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: c.symbol, lo: Math.round(P.lo), hi: c.at }) }).catch(() => {});
      if (putWant) fetch(`${API}/settings`, { method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(putWant) }).catch(() => {});
    });
  }

  // ---- what you do ------------------------------------------------------------------------------------------------------------------
  async function order(side, type, price = null) {
    if (!ready()) return;
    if (!live() && openRun() && !(await leftOpen(true))) return;
    if (!ready()) return;
    const s = set();
    act('order', { side, type, qty: s.qty, ...(price == null ? {} : { price }), stop: s.stop_on ? s.stop : null, target: s.target_on ? s.target : null });
  }
  function closeAll(qty = null) {
    if (!ready() || !busy(book())) return;
    if (noMore() && book().qty && qty == null) {   // no trade is left to close on
      act('end', { why: 'data' }).then(() => { if (P.run?.ended) toast('Practice: no more stored bars, so it closed at the last price, less slippage.', 8000); });
      return;
    }
    act('close', qty == null ? {} : { qty });
  }
  function reverse() { const s = set(); if (ready() && book()?.qty) act('reverse', { stop: s.stop_on ? s.stop : null, target: s.target_on ? s.target : null }); }
  const breakEven = () => { if (ready() && book()?.qty) act('breakeven'); };
  const protect = (k, price) => { if (ready() && book()?.qty) act('protect', { [k]: price }); };
  const pastEntry = () => { const b = book(); return !!b?.qty && b.last != null && (b.last - b.avg) * b.qty > 0; };
  async function askPrice(title, value, fn) {
    const v = await ask({ title, value: value == null ? '' : px(value), ok: 'Set', placeholder: 'Price' });
    if (v === null) return;
    const p = num(v);
    if (Number.isFinite(p)) fn(snap(p)); else toast(`"${v}" is not a price`);
  }
  const askExit = (k) => {
    const b = book();
    if (b?.qty) askPrice(k === 'stop' ? 'Stop price' : 'Target price', b[k] ?? snap(b.avg + Math.sign(b.qty) * (k === 'stop' ? -1 : 1) * set()[k] * inst().tick_size), (p) => protect(k, p));
  };
  const exitItems = (k) => [{ label: 'Change price…', fn: () => askExit(k) }, ...(k === 'stop' ? [{ label: 'Break-even', disabled: !pastEntry(), fn: breakEven }] : []),
    { label: 'Remove', fn: () => protect(k, null) }];
  const askSize = async (o) => {
    const v = await ask({ title: 'Contracts', value: String(o.qty), ok: 'Set' }), n = Number(v);
    if (v === null) return;
    if (Number.isInteger(n) && n > 0) act('change', { order: o.id, qty: n }); else toast(`"${v}" is not a number of contracts`);
  };

  // ---- the bar ------------------------------------------------------------------------------------------------------------------------
  const RANDOM = 'Starts at the regular open of a past day no replay has shown: nothing after the open was on the screen';
  let ui_ = null;   // its parts, made at the first replay
  function build() {
    if (ui_ || off) return;
    const u = ui_ = {};
    u.badge = el('b', { id: 'rp-badge', hidden: true }, 'PRACTICE', el('span', { className: 'l', textContent: ' · not real orders' }));
    $('#replay-bar').prepend(u.badge);
    u.toggle = btn('Practice', 'Practice trading on the replay: orders that never leave this app', toggle);
    Object.assign(u.toggle, { id: 'rp-practice', hidden: true });
    $('#rp-jump').after(u.toggle);
    // the pick row: a paused run first, Random day at its end
    u.resume = btn('', 'Goes back to the time, the position and the orders you left', () => { const r = openRun(); if (r) resume(r); }, 'pt-resume');
    u.random = btn('Random day', RANDOM, () => randomDay());
    u.which = el('button', { type: 'button', textContent: '▾', title: 'Which days', className: 'menu-btn' });
    u.which.setAttribute('aria-haspopup', 'true');
    u.which.setAttribute('aria-label', 'Which days');
    u.which.onclick = () => { u.which.blur(); daysMenu(); };
    u.split = el('span', { className: 'pt-split', hidden: true }, u.random, u.which);
    u.resume.hidden = true;
    $('#rp-pick').prepend(u.resume);
    $('#rp-pick').append(u.split);
    // row one: size, Buy, Sell, the position, Close
    const text = (label, fn, mode = 'decimal') => {
      const i = el('input', { type: 'text', inputMode: mode, autocomplete: 'off', maxLength: 9 });
      i.setAttribute('aria-label', label);
      i.onchange = () => fn(i.value);
      i.onkeydown = (e) => { if (e.key === 'Enter') i.blur(); else if (e.key === 'Escape') { i.value = i.defaultValue; i.blur(); } };
      i.onfocus = () => i.select();
      return i;
    };
    const size = (v) => { const n = Math.round(Number(v)); if (n >= 1 && n <= 100) save({ qty: n }); else { if (v !== null) toast('Practice: 1 to 100 contracts.'); render(); } };
    u.qty = text('Contracts', size, 'numeric');
    u.qty.id = 'pt-qty';
    u.less = btn('−', 'One contract less', () => size(Math.max(1, (set().qty || 1) - 1)));
    u.more1 = btn('+', 'One contract more', () => size(Math.min(100, (set().qty || 1) + 1)));
    u.buy = btn('Buy', '', () => order(1, 'market'), 'pt-buy');
    u.sell = btn('Sell', '', () => order(-1, 'market'), 'pt-sell');
    u.pos = el('span', { id: 'pt-pos' });
    u.be = btn('Break-even', '', breakEven, 'pt-hi');   // pt-hi: in the ⋯ menu where the window is low
    u.rev = btn('Reverse', '', reverse, 'pt-hi');
    u.close = btn('Close', '', () => closeAll());
    u.act = el('span', { id: 'pt-act' }, u.be, u.rev, u.close);
    u.menu = btn('⋯', 'Session, results, settings', () => sessionMenu(u.menu), 'pt-more pt-ph menu-btn');   // a phone, a low window: what the bar has no room for
    u.menu.setAttribute('aria-label', 'Session, results, settings');
    u.one = el('div', { className: 'pt-row', id: 'pt-one' }, el('b', { className: 'pt-tag', textContent: 'PRACTICE' }),
      el('span', { className: 'pt-qty' }, u.less, u.qty, u.more1), u.buy, u.sell, u.pos, u.act, u.menu);
    // row two: the stop and target the next entry brings and what it risks; in a position its own stop and target in their place (the
    // next entry's would be taken for them); the run, the session
    const exit = (k, name) => {
      const on = el('input', { type: 'checkbox', id: `pt-${k}-on` }), v = text(`${name} distance`, (x) => distance(k, x));
      v.id = `pt-${k}`;
      on.onchange = () => { on.blur(); save({ [`${k}_on`]: on.checked }); };
      u[k] = v;
      u[`${k}On`] = on;
      return el('span', { className: 'pt-br', title: `${name}: comes with the next order that opens a position, this far from its fill` }, el('label', {}, on, name), v);
    };
    u.unit = btn('pts', 'Points or ticks', () => save({ unit: set().unit === 'ticks' ? 'pts' : 'ticks' }));
    u.risk = el('span', { id: 'pt-risk' });
    u.next = [exit('stop', 'Stop'), exit('target', 'Target'), u.unit, u.risk];
    u.own = Object.fromEntries(['stop', 'target'].map((k) => {
      const b = btn('', '', () => { if (book()?.[k] == null) askExit(k); else menuOver(b, exitItems(k)); });
      b.id = `pt-own-${k}`;
      return [k, b];
    }));
    u.seen = el('span', { className: 'pt-gold pt-pc', id: 'pt-seen', hidden: true });
    u.real = el('span', { id: 'pt-real', className: 'pt-pc', textContent: 'real fills hidden', title: 'Your own fills on these days come back when Practice is off or the replay ends', hidden: true });
    u.also = btn('', "To that symbol's chart", () => { if (u.also.dataset.sym) setSymbol(u.also.dataset.sym); }, 'pt-pc');
    u.also.id = 'pt-also';
    u.runs = el('span', { id: 'pt-run', className: 'pt-pc' });
    u.session = btn('', 'Practice sessions and their results', () => sessionMenu(u.session), 'pt-pc menu-btn');
    u.session.id = 'pt-session';
    u.gear = btn('⚙', 'Practice settings', settings, 'pt-pc');
    u.gear.setAttribute('aria-label', 'Practice settings');
    u.end = el('span', { className: 'pt-row pt-end' }, u.real, u.also, u.runs, u.session, u.gear);
    u.two = el('div', { className: 'pt-row', id: 'pt-two' }, ...u.next, u.own.stop, u.own.target, u.seen, u.end);
    u.bar = el('div', { id: 'pt-bar', hidden: true }, u.one, u.two);
    u.bar.setAttribute('role', 'toolbar');
    u.bar.setAttribute('aria-label', 'Practice trading');
    place();
    for (const m of [narrow, mid, low]) m.addEventListener('change', () => { place(); draw(); });   // an iPad turned or in a split view, a phone turned
    const sizes = new ResizeObserver(() => {
      toastRoom();
      requestAnimationFrame(layoutControls);   // the chart is drawn at its new height by then: its note goes with its foot, not over this bar until the next second
    });
    for (const e of [u.bar, $('#replay-bar'), $('#chart-wrap')]) sizes.observe(e);
    const k = (key, what) => { const d = el('div', { className: 'k' }, el('kbd', { textContent: key }), el('span', { textContent: what })); return d; };
    $('#keys-dlg .al-body')?.append(el('h5', { textContent: 'Practice trading (in bar replay, Practice on)' }), k('Shift+B', 'buy at market'),
      k('Shift+S', 'sell at market'), k('Shift+X', 'close the position, cancel its orders'));
  }
  const phone = () => narrow.matches && TK_CELL === null;
  function place() {   // under the chart and the panel; on a phone between the chart and the page bar
    const after = phone() ? $('#chart-wrap') : $('main');
    if (ui_.bar.previousElementSibling !== after) after.after(ui_.bar);
  }
  function toggle() {
    if (P.on && stakes()) { toast(`${youAre()} The practice bar stays while a trade or an order is open.`); return; }
    P.on = !P.on;
    P.late = false;
    local.set('ptOn', P.on ? '1' : '0');
    replayUi();   // (and the clock beside it: render)
    fillPrim.update();
  }
  const distText = (ticks) => {   // a distance as typed: ticks, or points with no more decimals than it needs (0.3125, 5.00)
    if (set().unit === 'ticks') return String(ticks);
    const d = inst().decimals, t = (ticks * inst().tick_size).toFixed(d);
    return d > 2 ? t.replace(/0+$/, '').replace(/\.(\d?)$/, (m, x) => `.${x.padEnd(2, '0')}`) : t;
  };
  function distance(k, text) {
    const v = Number(String(text).replace(',', '.')), ticks = set().unit === 'ticks', n = Math.round(ticks ? v : v / inst().tick_size), most = 10_000;
    if (n >= 1 && n <= most) { save({ [k]: n, [`${k}_on`]: true }); return; }
    toast(n > most ? `Practice: at most ${(ticks ? most : most * inst().tick_size).toLocaleString('en-US', { maximumFractionDigits: 4 })} ${ticks ? 'ticks' : 'points'}.` : 'Practice: at least one tick.');
    render();
  }
  async function askDistance(k) {   // from the ⋯ menu, where row two has no room
    const s = set(), v = await ask({ title: `${cap(k)} with the next order, ${s.unit === 'ticks' ? 'ticks' : 'points'} from its fill`, value: s[`${k}_on`] ? distText(s[k]) : '', ok: 'Set', placeholder: 'Empty: none', optional: true });
    if (v === null) return;
    if (v === '') save({ [`${k}_on`]: false }); else distance(k, v);
  }
  const MARK = { 1: 'seen before', 2: "today's session" };
  // The mark here: the open position's own, whatever the clock says now; else what an order placed here would get.
  const marked = () => { const b = book(); return b?.qty && b.seen ? { now: b.seen, open: true } : P.seen; };
  const seenText = (whole = !tight()) => { const m = marked(); return MARK[m?.now] ? `${cap(MARK[m.now])}${m.now === 1 && whole && m.until ? ` until ${ax.hm.format(m.until)}` : ''}` : ''; };
  const seenWhy = () => {
    const m = marked();
    if (m?.open) return `This trade is marked (${MARK[m.now]}) and kept apart from your results.`;
    return (tight() && m?.until ? `${seenText(true)}. ` : '') + (m?.now === 2 ? 'This is the session trading right now, and the watchlist shows where it went: a trade placed here is marked and kept apart from your results.'
      : 'A replay, or the chart before it, has already shown later bars of this day: a trade placed here is marked and kept apart from your results.');
  };

  function draw() { render(); lines.update(); }
  function toastRoom() {   // a toast goes above the practice bar and the replay bar while they are up: a fill's words never lie over Close or ⏭
    const tops = shown() ? [ui_.bar, $('#replay-bar')].map((e) => e.getBoundingClientRect()).filter((r) => r.height).map((r) => r.top) : [];
    document.body.classList.toggle('pt-up', tops.length > 0);
    if (tops.length) document.body.style.setProperty('--pt-toast', `${Math.round(innerHeight - Math.min(...tops) + 8)}px`);
  }
  function render() {
    const u = ui_;
    if (!u) return;
    const r = S.replay, up = shown(), b = book(), s = set(), ok = ready(), q = b?.qty || 0, w = waiting(), put_ = (e, t) => { if (e.textContent !== t) e.textContent = t; };
    u.toggle.hidden = !(r || S.replayPick) || !P.there || !future();   // (also before the start is picked)
    u.toggle.setAttribute('aria-pressed', String(P.on));
    u.badge.hidden = u.bar.hidden = !up;
    $('#chart-wrap').classList.toggle('pt-on', up);
    $('#rp-step').classList.toggle('pt-ring', up && w.length > 0 && !P.acts);
    if (up && r.idx && !r.busy && P.ctx) put_($('#rp-when'), when(P.ctx.at));   // the clock, as every text of practice trading (app.js: the last bar's own time)
    $('#rp-when').title = up ? 'The clock: the end of the last bar shown' : '';
    if (!up) { toastRoom(); return; }
    u.bar.classList.toggle('pos', !!q);
    // row one
    if (document.activeElement !== u.qty) u.qty.value = u.qty.defaultValue = String(s.qty ?? '');
    const at = w.length ? '' : P.run?.opens ? ` Fills when the market opens (${ax.hm.format(P.run.opens)}).` : ' Fills at the next trade.';
    u.buy.title = `Practice: buy ${s.qty} at market (Shift+B).${at}`;
    u.sell.title = `Practice: sell ${s.qty} at market (Shift+S).${at}`;
    for (const x of [u.buy, u.sell, u.less, u.more1, u.qty, u.stop, u.target, u.stopOn, u.targetOn, u.unit, u.gear, u.session, u.menu]) x.disabled = !ok;
    u.act.hidden = !q && !(b && b.orders.length);
    u.be.hidden = u.rev.hidden = !q;
    u.be.disabled = !ok || !pastEntry() || w.length > 0;
    u.be.title = pastEntry() ? 'Moves the stop to your average entry' : 'The last price is not past your entry: a stop there would fill at once';
    u.rev.disabled = !ok || w.length > 0;
    u.rev.title = `Practice: ${q > 0 ? 'sell' : 'buy'} ${2 * Math.abs(q)} at market, so ${sideOf(q)} becomes ${sideOf(-q)}, with ${['stop', 'target'].map((k) => (s[`${k}_on`] ? `a ${k} ${distText(s[k])} ${s.unit === 'ticks' ? 'ticks' : 'points'} away` : `no ${k}`)).join(' and ')}`;
    u.close.disabled = !ok || !busy(b);
    put_(u.close, q ? 'Close' : 'Cancel orders');
    u.close.title = q ? `Practice: closes this position at market and cancels ${S.symbol}'s practice orders (Shift+X)` : `Cancels ${S.symbol}'s practice orders`;
    u.pos.replaceChildren(...posText(b, q, w));
    // row two
    for (const e of u.next) e.hidden = !!q;
    for (const k of ['stop', 'target']) {
      const e = u.own[k], v = q ? b[k] : null;
      e.hidden = !q;
      e.disabled = !ok;
      put_(e, v == null ? `+ ${cap(k)}` : `${cap(k)} ${px(v)}  ${(tight() ? dollars : money)((v - b.avg) * q * b.pv)}`);
      e.title = v == null ? `This trade has no ${k}: sets one` : `This trade's ${k}: change its price${k === 'stop' ? ', break-even' : ''} or remove it (or drag its line on the chart)`;
    }
    u.stopOn.checked = !!s.stop_on;
    u.targetOn.checked = !!s.target_on;
    for (const k of ['stop', 'target']) if (document.activeElement !== u[k] && s[k]) u[k].value = u[k].defaultValue = distText(s[k]);
    put_(u.unit, s.unit === 'ticks' ? 'ticks' : 'pts');
    const i = inst(), worth = (t) => t * i.tick_size * i.point_value * s.qty;
    put_(u.risk, s.qty && i.point_value ? [s.stop_on && usd(worth(s.stop)), s.target_on && usd(worth(s.target))].filter(Boolean).join(' : ') : '');
    u.risk.title = `What the ${[s.stop_on && 'stop risks', s.target_on && 'target makes'].filter(Boolean).join(' and the ')} on ${plural(s.qty || 0, 'contract')}, before costs`;
    const seen = seenText();
    u.seen.hidden = !seen;
    put_(u.seen, seen);
    u.seen.title = seenWhy();
    u.real.hidden = tight() || !S.st.fills || !S.fills.some((f) => f.ts <= r.at);
    const also = elsewhere();
    u.also.hidden = !also;
    if (also) { u.also.dataset.sym = also.sym; put_(u.also, also.text); }
    put_(u.runs, runText());
    u.runs.title = P.run ? [`Since you started at ${when(P.run.started)}, trades that are finished.`, P.run.nseen && `Seen before, not in it: ${plural(P.run.nseen, 'trade')}, ${money(P.run.seen_net)}.`, 'All of the session: Results.'].filter(Boolean).join(' ') : '';
    const ses = P.cfg?.sessions?.find((x) => x.id === (live() ? P.run.session : P.cfg.session));
    put_(u.session, `${tight() ? '' : 'Session: '}${ses ? ses.name : FIRST} ▾`);
  }
  function elsewhere() {   // the run's position or orders in another symbol
    const [sym, x] = (live() && Object.entries(P.run.books).find(([k, v]) => k !== S.symbol && busy(v))) || [];
    return sym ? { sym, text: x.qty ? `Also ${sym} ${sideOf(x.qty)} ${Math.abs(x.qty)} ${money(x.open_usd)}` : `Also ${sym}: ${plural(x.orders.length, 'order')}` } : null;
  }
  const FIRST = 'Practice';
  function runText(short = false) {   // short: a phone's, which has no hover to say the rest
    const r = P.run, n = r?.ntrades || 0, seen = r?.nseen || 0;
    if (!n && !seen) return 'No trades yet';
    if (short && !n) return `Seen: ${money(r.seen_net)} · ${plural(seen, 'trade')}`;
    return `${short ? '' : 'Run '}${money(r.net)} · ${plural(n, 'trade')}${seen ? ` · ${seen} seen${short ? '' : ' apart'}` : ''}`;
  }
  const ticksText = (b) => { const t = b.open_pts / b.tick; return `${t > 0 ? '+' : t < 0 ? '−' : ''}${Math.abs(t).toFixed(Number.isInteger(+t.toFixed(3)) ? 0 : 1)} t`; };
  function posText(b, q, w) {
    const out = [], span_ = (t, c = '', title = '') => el('span', { textContent: t, className: c, title });
    if (P.lost) return [span_('No answer from the server: ▶ tries again', 'pt-wait')];
    if (q) {
      out.push(span_(`${cap(sideOf(q))} ${Math.abs(q)} @ ${px(b.avg)}`, 'pt-cut'), ' ');
      if (b.open_usd != null) out.push(el('span', { className: cls(b.open_usd) }, el('span', { className: 't', textContent: `${ticksText(b)} ` }), (narrow.matches || low.matches ? dollars : money)(b.open_usd)));
    } else if (!w.length) out.push('Flat');
    if (P.hold && !S.replay.busy) return [...out, ' ', span_('Jump again: no bars came', 'pt-wait pt-cut')];   // (everything is off until then, or until ▶ goes on from here)
    const seen = seenText();   // on a phone here, short, before the words that can be cut; a tap says the sentence
    if (seen) { const x = span_(marked().now === 2 ? 'Today' : 'Seen', 'pt-gold pt-ph', seenWhy()); x.onclick = () => toast(seenWhy(), 8000); out.push(' ', x); }
    if (w.length) {
      const o = w[0], n = w.length > 1 ? ` (+${w.length - 1})` : '', what = `${o.name === 'Close' ? 'Close' : o.side > 0 ? 'Buy' : 'Sell'} ${o.qty}`;
      const then = P.run.opens ? `when the market opens (${ax.hm.format(P.run.opens)})` : 'at the next trade';
      const short = P.run.opens ? `opens ${ax.hm.format(P.run.opens)}` : 'next trade';
      out.push(' ', span_(narrow.matches || low.matches ? `${what}${n}: ${short} ⏭` : mid.matches ? `${what}${n} ${then}: ⏭` : `${what} at market${n}: fills ${then}. Press ▶ or ⏭`, 'pt-wait pt-cut'));
    }
    if (!q && !w.length) out.push(span_(` · ${runText(true)}`, 'dim pt-ph pt-cut'));
    return out;
  }

  // ---- the pick row: Resume, Random day ---------------------------------------------------------------------------------------------------
  function pickRow() {
    const u = ui_, run = P.there && !stakes() ? openRun() : null;
    u.resume.hidden = !run;
    if (run) u.resume.textContent = `Resume: ${brief(run)}, ${when(run.clock)}`;
    u.split.hidden = !P.there || !future() || !inst().rth;
    if (!u.split.hidden && P.days?.of !== S.symbol) {
      const sym = S.symbol;
      P.days = { of: sym };
      api('GET', `${API}/days?symbol=${encodeURIComponent(sym)}`).then((d) => { if (P.days?.of === sym) Object.assign(P.days, d); noDay(); }).catch(() => {});
    }
    noDay();
  }
  function noDay() {   // no day to pick at all: grey, with the reason (a press says it too, where there is no hover)
    const why = P.days?.why || '';
    ui_.random.setAttribute('aria-disabled', String(!!why));
    ui_.random.title = why || RANDOM;
  }
  function menuOver(from, items) {   // both bars are at the window's bottom: a menu opens above its button, never on it
    const b = from.getBoundingClientRect(), m = $('#ctx');
    showMenu(b.left, b.top - 4, items, from);
    if (!m.hidden) m.style.top = `${Math.max(4, b.top - 4 - m.getBoundingClientRect().height)}px`;
  }
  const whichDays = () => P.cfg?.random || (P.days?.levels ? 'levels' : 'any');
  function daysMenu() {
    const left = (n) => (n == null ? '' : ` (${n} left)`), of = whichDays(), pick = (v) => { if (P.cfg) putAll({ random: v }); };
    menuOver(ui_.which, [{ label: `Days with levels${left(P.days?.levels)}`, check: of === 'levels', fn: () => pick('levels') },
      { label: `Any day${left(P.days?.any)}`, check: of === 'any', fn: () => pick('any') }, ...(P.days?.why ? [el('p', { className: 'ctx-note', textContent: P.days.why })] : [])]);
  }
  async function randomDay() {
    if (P.days?.why) { toast(P.days.why, 7000); return; }
    let d;
    try { d = await api('GET', `${API}/random?symbol=${encodeURIComponent(S.symbol)}&of=${whichDays()}`); } catch (e) { toast(e.message, 7000); return; }
    replayStart(d.at);
  }

  // ---- sessions, results, settings ------------------------------------------------------------------------------------------------------------
  function sessionMenu(from) {
    const c = P.cfg, cur = live() ? P.run.session : c.session, now = c.sessions.find((x) => x.id === cur) || c.sessions[0];
    const first = Math.min(...c.sessions.map((x) => x.id));
    const also = from === ui_.menu ? elsewhere() : null;   // a phone's bar has no room for it
    const items = [...(also ? [{ label: also.text, fn: () => setSymbol(also.sym) }, 'sep'] : []), ...(from === ui_.menu && low.matches ? lowItems() : []), ...c.sessions.map((x) => ({ label: `${x.name}  (${plural(x.trades, 'trade')}${x.seen_trades ? `, ${x.seen_trades} seen` : ''})`, check: x.id === cur, fn: () => useSession(x.id) })), 'sep',
      { label: 'New session…', fn: newSession }, { label: `Rename "${now.name}"…`, disabled: now.id === first, fn: () => renameSession(now) },
      { label: `Delete "${now.name}"…`, disabled: now.id === first, fn: () => deleteSession(now) }, 'sep', { label: 'Results…', fn: () => results(now.id) },
      ...(typeof journalView === 'function' ? [{ label: 'Open in the Journal', fn: () => journalView({ source: 'practice', account: now.account }) }] : []),
      ...(from === ui_.menu ? [{ label: 'Practice settings…', fn: settings }] : [])];
    menuOver(from, items);
    counts();   // (another device may trade too: right the next time it opens)
  }
  function lowItems() {   // what a low window's bars leave out: row two, Break-even and Reverse, and the replay bar's Jump and Practice
    const b = book(), s = set(), q = b?.qty, now = (k) => (s[`${k}_on`] ? `${distText(s[k])} ${s.unit === 'ticks' ? 'ticks' : 'points'}` : 'none');
    return [...(q ? [...['stop', 'target'].map((k) => ({ label: b[k] == null ? `Set a ${k}…` : `${cap(k)} ${px(b[k])}…`, fn: () => askExit(k) })), { label: 'Break-even', disabled: !pastEntry(), fn: breakEven },
      { label: 'Reverse', disabled: waiting().length > 0, fn: reverse }]
      : ['stop', 'target'].map((k) => ({ label: `${cap(k)} with the next order: ${now(k)}…`, fn: () => askDistance(k) }))), 'sep',
    { label: 'Jump to another time…', fn: () => $('#rp-jump').click() }, { label: 'Practice off', fn: toggle }, 'sep'];
  }
  async function useSession(id) {   // the next order's run is in it; a run belongs to the session it began in
    if (live() && P.run.session === id) return;
    if (stakes()) { toast(`${youAre()} Close it first: it belongs to the session it began in.`); return; }
    if (live()) { act('end', { why: 'data', run: P.run.id }, true); forget(); }
    await putAll({ session: id });
    draw();
  }
  async function newSession() {
    const name = await ask({ title: 'New practice session', ok: 'Create', placeholder: 'Opening drives', maxLength: 40 });
    if (!name) return;
    try { const d = await api('POST', `${API}/sessions`, { name }); await loadCfg(true); await useSession(d.id); } catch (e) { fail(e); }
  }
  async function renameSession(s) {
    const name = await ask({ title: 'Rename the session', value: s.name, ok: 'Rename', maxLength: 40 });
    if (!name || name === s.name) return;
    try { await api('PATCH', `${API}/sessions/${s.id}`, { name }); } catch (e) { fail(e); }
    loadCfg(true);
  }
  async function deleteSession(s) {
    const n = s.trades + s.seen_trades;
    const { v } = await choose({ title: `Delete "${s.name}" and its ${plural(n, 'practice trade')}?`, text: 'This cannot be undone. Real trades are not touched.',
      buttons: [{ label: 'Keep', v: false }, { label: 'Delete', v: true, cls: 'danger' }] });
    if (!v) return;
    try { await api('DELETE', `${API}/sessions/${s.id}`); } catch (e) { fail(e); return; }
    if (P.run?.session === s.id) forget();
    await loadCfg(true);
    draw();
  }
  function sheet(id, title, wide = false) {
    $(`#${id}`)?.remove();
    const back = document.activeElement, dlg = el('div', { className: 'modal pt-dlg', id }), body = el('div', { className: 'pt-bd' });
    const close = () => { dlg.remove(); if (back?.isConnected && back !== document.body) back.blur?.(); };
    const x = btn('✕', 'Close', close);
    x.setAttribute('aria-label', 'Close');
    dlg.setAttribute('role', 'dialog');
    dlg.setAttribute('aria-modal', 'true');
    dlg.setAttribute('aria-labelledby', `${id}-t`);
    dlg.append(el('div', { className: `pt-sheet${wide ? ' wide' : ''}` }, el('div', { className: 'pt-hd' }, el('b', { id: `${id}-t`, textContent: title }), x), body));
    dlg.onpointerdown = (e) => { if (e.target === dlg) close(); };
    dlg.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') close(); };
    document.body.append(dlg);
    x.focus();
    return { body, close };
  }
  async function results(sid) {
    const s = P.cfg.sessions.find((x) => x.id === sid), d = sheet('pt-results', `Practice results: ${s ? s.name : FIRST}`, true);
    let j;
    try { j = await api('GET', `${API}/results?session=${sid}`); } catch (e) { d.body.append(el('p', { textContent: e.message })); return; }
    const st = j.stats, cell = (k, v, c = '') => el('div', {}, el('small', { textContent: k }), el('b', { textContent: v, className: c }));
    const m = (v) => (v == null ? '–' : money(v)), note = (t) => el('p', { className: 'dim', textContent: t });
    if (!j.trades.length) { d.body.append(note('No practice trades in this session yet. In a replay with Practice on, press Buy or Sell, then ▶.')); return; }
    d.body.append(el('div', { className: 'pt-stats' }, cell('Net', st.trades ? money(st.net) : '–', cls(st.net)), cell('Trades', `${st.trades}${st.open ? ` +${st.open} open` : ''}`),
      cell('Won', st.win_rate == null ? '–' : `${st.win_rate.toFixed(0)}%`), cell('Average win', m(st.avg_win)), cell('Average loss', m(st.avg_loss)),
      cell('Profit factor', st.profit_factor == null ? '–' : st.profit_factor.toFixed(2))));
    if (st.trades && st.trades < 30) d.body.append(note(`Few trades (${st.trades}): these numbers can change a lot.`));
    if (j.seen.trades) d.body.append(note(`Seen before: ${plural(j.seen.trades, 'trade')}, ${money(j.seen.net)}, kept apart (not in the numbers above).`));
    if (j.assumed) d.body.append(note(`In ${plural(j.assumed, 'trade')} the order of things inside a minute was not stored: the worse one was counted.`));
    d.body.append(el('div', { className: 'pt-list' }, ...j.trades.map((t) => {
      const f = (v) => (v == null ? '…' : fmtSym(t.symbol, v));
      const b = el('button', { type: 'button', title: 'Shows it on the chart' }, el('span', { textContent: `${ax.day.format(t.entry_ts)} ${ax.hm.format(t.entry_ts)}  ${cap(t.side)} ${t.qty} ${t.contract}` }),
        el('b', { textContent: t.open ? 'open' : `${money(t.net)}${t.mark ? ' *' : ''}`, className: t.open ? '' : cls(t.net) }), el('small', { textContent: `${f(t.entry)} → ${t.open ? 'open' : f(t.exit)}` }),
        t.mark && el('small', { className: 'pt-mk', textContent: t.mark }));
      b.onclick = () => { d.close(); if (typeof journalDraw === 'function') journalDraw({ ...t, source: 'practice' }); else journalShow(t); };
      return b;
    })));
    if (j.trades.length === 300) d.body.append(note('The newest 300.'));
  }
  function settings() {
    const d = sheet('pt-settings', `Practice settings: ${S.symbol}`), sym = S.symbol;
    const paint = () => {
      const s = set(), c = P.cfg;
      if (c?.of !== sym) { d.close(); return; }
      const box = (k, what, note, max, whole) => {
        const i = el('input', { type: 'text', inputMode: whole ? 'numeric' : 'decimal', value: whole ? String(s[k]) : s[k].toFixed(2) });
        i.setAttribute('aria-label', what);
        i.onkeydown = (e) => { if (e.key === 'Enter') i.blur(); };
        i.onchange = async () => {
          const v = Number(i.value.replace(',', '.'));
          if (i.value.trim() === '' || !Number.isFinite(v)) { paint(); return; }
          await put({ symbol: sym, set: { [k]: v } });
          paint();
        };
        return el('div', { className: 'pt-fld' }, el('span', { textContent: what }), el('span', {}, i, whole ? ' ticks' : ''), note && el('small', { textContent: note }));
      };
      const pick = (k, what, opts) => el('div', { className: 'pt-fld' }, el('span', { textContent: what }), el('span', { className: 'seg' }, ...opts.map(([v, label]) => {
        const i = el('input', { type: 'radio', name: `pt-${k}`, checked: c[k] === v });
        i.onchange = () => putAll({ [k]: v });
        return el('label', {}, i, label);
      })));
      const reset = btn(`Starting values for ${sym}`, '', async () => { await put({ symbol: sym, set: null }); paint(); });
      d.body.replaceChildren(box('commission', 'Commission per contract, each side', { fills: 'From your own fills.', start: "A starting value: set your broker's.", set: 'Set by you.' }[s.commission_from]),
        box('slip', 'Slippage, market orders', '', 4, true), box('stop_slip', 'Slippage, stop orders', '', 4, true),
        pick('limit', 'Limit orders fill when price', [['through', 'trades through'], ['touch', 'touches']]), pick('at_close', 'At the close, with a trade open', [['ask', 'Ask'], ['close', 'Close it'], ['hold', 'Hold']]),
        el('div', {}, reset), el('p', { className: 'dim', textContent: 'Kept at once, for the next fills. The size, the stop and the target are in the bar, each symbol its own.' }));
    };
    paint();
  }

  // ---- on the chart: the position, its stop and target, the orders; practice fills and finished trades -----------------------------------------
  // A row: {key, p: its price, text: its words, longest first, near: with the price and brief: without it, for a small chart (the axis
  // has the price beside the line), stripe, dash, width, x: has an X, chips, move: what a drag changes}. Labels are stacked apart, never
  // one over another, and the hit boxes are kept as drawn. Every text starts with the word, on a saved picture too.
  let boxes = [], hovered = false, press = null;   // press: a finger held still on the chart
  const V = () => css('--practice'), VB = () => css('--practice-bg');
  const SHORT = { limit: 'LMT', stop: 'STP' };
  function rows() {
    const b = shown() && !P.hold && !S.replay.loading ? book() : null, out = [];
    if (!b) return out;
    const dir = Math.sign(b.qty), n = Math.abs(b.qty), g = P.drag?.moved ? P.drag : null;
    const at = (key, p) => (g && g.key === key && g.p != null ? g.p : P.moving.get(key) ?? p), dots = (key) => (P.moving.has(key) ? ' …' : '');
    const stripe = (side) => (side > 0 ? C.up : C.down);
    if (b.qty) {
      const words = `PRACTICE ${sideOf(b.qty).toUpperCase()} ${n} @ ${px(b.avg)}`, usd_ = b.open_usd == null ? '' : `  ${money(b.open_usd)}`;
      const chips = low.matches ? [] : ['stop', 'target'].filter((k) => b[k] == null && at(k, null) == null).map((k) => ({ key: k, text: k === 'stop' ? '+ Stop' : '+ Target' }));
      const brief = `PRACTICE ${sideOf(b.qty).toUpperCase()} ${n}`;
      out.push({ key: 'pos', p: b.avg, text: [`${words}${b.open_usd == null ? '' : `  ${ticksText(b)}`}${usd_}`, `${words}${usd_}`, words], near: [words, brief],
        brief: [...(b.open_usd == null ? [] : [`${brief}  ${dollars(b.open_usd)}`]), brief], stripe: stripe(dir), dash: [], width: 2, x: true, chips });
      for (const k of ['stop', 'target']) {
        const p = at(k, b[k]);
        if (p == null) continue;
        const v = (p - b.avg) * b.qty * b.pv, t = `PRACTICE ${k.toUpperCase()} ${n} @ ${px(p)}`, w = `PRACTICE ${k.toUpperCase()}`;
        out.push({ key: k, p, text: [`${t}  ${money(v)}${dots(k)}`, t], near: [`${w} ${px(p)}  ${dollars(v)}`, `${w} ${px(p)}`], brief: [`${w}  ${dollars(v)}${dots(k)}`, w], stripe: stripe(k === 'target' ? 1 : -1), dash: [6, 4], width: 1, x: true, move: k });
      }
    }
    for (const o of b.orders) {
      if (o.type === 'market') continue;
      const key = `o${o.id}`, p = at(key, o.price);
      const w = `PRACTICE ${o.side > 0 ? 'BUY' : 'SELL'} ${SHORT[o.type]} ${o.qty}`, t = [`${w} @ ${px(p)}${dots(key)}`];
      out.push({ key, o, p, text: t, near: t, brief: [`${w}${dots(key)}`], stripe: stripe(o.side), dash: o.type === 'limit' ? [] : [6, 4], width: 1, x: true, move: 'order' });
      for (const [k, d] of [['stop', -1], ['target', 1]]) if (o[k]) out.push({ key: `${key}${k}`, p: p + o.side * d * o[k] * b.tick, faint: k });   // until it fills
    }
    return out;
  }
  // Where the labels must end so that the replay bar, which floats over the chart, covers none (`right`: how far they reach).
  function overBar(right) {
    const b = $('#replay-bar').getBoundingClientRect(), c = $('#chart').getBoundingClientRect(), y = b.top - c.top - ppTop();
    return b.height && b.left - c.left < right && y > 120 ? y : Infinity;
  }
  // What else lies over the chart where a label can go: the AMT Toolkit's dashboard (on a phone a tab in the top corner) and its note
  // at the foot. In the pane's coordinates, measured at most every quarter second (each paint asks).
  let lyingAt = 0, lying = [];
  function lyingOver() {
    const now = performance.now();
    if (now - lyingAt < 250) return lying;
    lyingAt = now;
    const c = $('#chart').getBoundingClientRect(), top = c.top + ppTop();
    lying = ['#amt-dash', '#amt-warn'].map((id) => $(id)).filter((e) => e && !e.hidden && e.textContent).map((e) => e.getBoundingClientRect())
      .filter((b) => b.width && b.height).map((b) => ({ x0: b.left - c.left, x1: b.right - c.left, y0: b.top - top, y1: b.bottom - top }));
    return lying;
  }
  function paint(ctx, size) {
    boxes = [];
    if (!shown() || P.hold) return;
    const y = (p) => candles.priceToCoordinate(p), all = rows().map((l) => ({ ...l, y0: y(l.p) })).filter((l) => l.y0 != null);
    ctx.save();
    marks(ctx, size.width);
    ctx.font = `600 11px ${css('--font')}`;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    const H = 18, gap = 2, line = (l, color) => {
      const yy = Math.round(l.y0) + 0.5;
      ctx.strokeStyle = color;
      ctx.lineWidth = l.width || 1;
      ctx.setLineDash(l.dash || [2, 4]);
      ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(size.width, yy); ctx.stroke();
      ctx.setLineDash([]);
    };
    for (const l of all.filter((x) => x.faint)) {
      ctx.globalAlpha = 0.5;
      line(l, V());
      ctx.fillStyle = V();
      ctx.fillText(l.faint, size.width - 8 - ctx.measureText(l.faint).width, Math.round(l.y0) - 7);
    }
    ctx.globalAlpha = 1;
    // the labels' rows: each at its line, pushed down to clear the one above, then the stack pulled up into the pane; past the study's
    // dashboard on the way down and its note on the way up
    const ls = all.filter((x) => !x.faint).sort((a, b) => a.y0 - b.y0), wide = (t) => Math.ceil(ctx.measureText(t).width);
    const top = ppTop(), legend = orAvoid(), over = ls.length ? lyingOver() : [], small = size.width < 520 || size.height < 260;
    for (const l of ls) {
      line(l, V());
      const away = l.y0 < 0 ? '▲ ' : l.y0 > size.height ? '▼ ' : '';   // its line is out of view: where it is, and its price, which the axis can't show
      l.words = (!small ? l.text : away || P.drag?.key === l.key ? l.near : l.brief).map((t) => (away ? t.replace('PRACTICE ', `PRACTICE ${away}`) : t));
      l.chips = (l.chips || []).map((c) => ({ ...c, w: wide(c.text) + 12 }));
      l.rest = l.chips.reduce((n, c) => n + c.w + gap, 0) + (l.x ? H + gap : 0) + 16;
    }
    const at = (l, ly) => {   // where its box begins (the legend's rows are over the chart: right of them) and ends, and its text there
      const past = Math.max(0, ...legend.filter((b) => b.y0 - top < ly + H / 2 && b.y1 - top > ly - H / 2).map((b) => b.x1)) + 8;
      const fits = (x) => l.words.find((t) => x + wide(t) + l.rest <= size.width - 4), x = past > 8 && fits(past) ? past : 8, text = fits(x) || l.words.at(-1);
      return { x, text, x1: x + wide(text) + l.rest };
    };
    const clear = (l, ly, up) => {
      for (const b of over) {
        const a = at(l, ly);
        if ((up ? b.y0 > size.height * 0.4 : b.y1 < size.height * 0.6) && b.x0 < a.x1 && b.x1 > a.x && b.y0 < ly + H / 2 && b.y1 > ly - H / 2) ly = up ? b.y0 - H / 2 - 1 : b.y1 + H / 2 + 1;
      }
      return ly;
    };
    let prev = -Infinity;
    for (const l of ls) { l.ly = clear(l, Math.max(l.y0, H / 2 + 1, prev + H + gap), false); prev = l.ly; }
    let next = Math.min(size.height, overBar(8 + Math.max(0, ...ls.map((l) => wide(l.words[0]) + l.rest)))) - H / 2 - 1;
    for (let i = ls.length - 1; i >= 0; i--) { ls[i].ly = clear(ls[i], Math.min(ls[i].ly, next), true); next = ls[i].ly - H - gap; }
    for (const l of ls) {
      const ly = Math.round(l.ly) + 0.5, yy = Math.round(l.y0) + 0.5, { x, text } = at(l, ly), w = wide(text) + 16;
      if (Math.abs(ly - yy) > 1) { ctx.strokeStyle = V(); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x + 2, yy); ctx.lineTo(x + 2, ly); ctx.stroke(); }   // to its line
      ctx.fillStyle = VB();
      ctx.fillRect(x, ly - H / 2, w, H);
      ctx.fillStyle = l.stripe;
      ctx.fillRect(x, ly - H / 2, 4, H);
      ctx.fillStyle = '#ffffff';
      ctx.fillText(text, x + 10, ly + 0.5);
      boxes.push({ kind: 'label', key: l.key, o: l.o, move: l.move, p: l.p, x, y: ly - H / 2, w, h: H, cy: ly });
      let bx = x + w + gap;
      const button = (kind, bw, more) => {
        ctx.fillStyle = '#1b2326';
        ctx.strokeStyle = V();
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.roundRect(bx + 0.5, ly - H / 2 + 0.5, bw - 1, H - 1, 3); ctx.fill(); ctx.stroke();
        boxes.push({ kind, key: l.key, o: l.o, ...more, x: bx, y: ly - H / 2, w: bw, h: H, cy: ly });
      };
      for (const c of l.chips) {
        button('chip', c.w, { key: c.key, move: c.key });
        ctx.fillStyle = '#d9c7ff';
        ctx.fillText(c.text, bx + 6, ly + 0.5);
        bx += c.w + gap;
      }
      if (l.x) {
        button('x', H);
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(bx + 5.5, ly - 3.5); ctx.lineTo(bx + H - 5.5, ly + 3.5);
        ctx.moveTo(bx + H - 5.5, ly - 3.5); ctx.lineTo(bx + 5.5, ly + 3.5);
        ctx.stroke();
      }
    }
    ctx.restore();
  }
  // Practice fills: a violet triangle with a P in it (▲ a buy, under its price; ▼ a sell, above it), so never taken for a real one.
  // Finished trades: a dotted violet line from the average entry to the average exit, the net in a box with a violet edge.
  function marks(ctx, width) {
    const cut = S.replay.at, ts = chart.timeScale(), gap = Math.max(2, ts.options().barSpacing * 0.4) + 2, n = S.bars.length;
    if (!n) return;
    const at = (t) => {   // its bar; a fill in hours an RTH chart leaves out: the last bar before it
      const i = tradeBar(t), j = i ?? barIndexTo(S.bars, t);
      return j < 0 ? null : { x: logicalX(ts, j), out: i == null };
    };
    ctx.font = `600 11px ${css('--font')}`;
    ctx.textBaseline = 'middle';
    const nets = [], put_ = [];
    for (const t of P.trades) {
      if (t.symbol !== S.symbol || t.exit_ts > cut) continue;
      const a = at(t.entry_ts), z = at(t.exit_ts), y0 = candles.priceToCoordinate(t.entry), y1 = candles.priceToCoordinate(t.exit);
      if (!a || !z || [a.x, z.x, y0, y1].includes(null)) continue;
      ctx.strokeStyle = V();
      ctx.lineWidth = 1.5;
      ctx.setLineDash([2, 3]);
      ctx.beginPath(); ctx.moveTo(a.x - gap, y0); ctx.lineTo(z.x - gap, y1); ctx.stroke();
      ctx.setLineDash([]);
      if (z.x <= width) nets.push({ t, x: z.x + gap + 4, y: y1 });   // (scrolled back, the later ones are out of view)
    }
    for (const f of P.fills) {
      if (f.symbol !== S.symbol || f.ts > cut) continue;
      const b = at(f.ts), y = candles.priceToCoordinate(f.price);
      if (!b || b.x == null || y == null) continue;
      const x = b.x - gap, d = f.side > 0 ? 1 : -1, w = 9, h = 15;
      ctx.fillStyle = VB();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - w, y + d * h); ctx.lineTo(x + w, y + d * h); ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#ffffff';
      ctx.font = `700 9px ${css('--font')}`;
      ctx.textAlign = 'center';
      ctx.fillText('P', x, y + d * (h - 5));
      ctx.font = `600 11px ${css('--font')}`;
      ctx.fillStyle = V();
      ctx.textAlign = 'right';
      ctx.fillText(`${f.side > 0 ? '+' : '−'}${f.qty}${b.out ? ` ${ax.hm.format(f.ts)}` : ''}`, x - w - 3, y + d * (h - 6));
    }
    // The nets last, on top of the triangles, none over another. Right of the exit bar; where the price axis is too near, under or
    // over the exit instead (its triangle is on the other side).
    ctx.textAlign = 'left';
    ctx.lineWidth = 2;
    ctx.strokeStyle = V();
    for (const { t, x, y } of nets) {
      const label = `${money(t.net)}${t.mark ? '*' : ''}`, w = ctx.measureText(label).width + 12, room = x + w <= width - 2, lx = room ? x : width - w - 3;
      let ly = room ? y : y + (t.side === 'long' ? 14 : -14);
      for (let i = 0; i < 6; i++) { const hit = put_.find((b) => Math.abs(b.y - ly) < 20 && lx < b.x + b.w && b.x < lx + w); if (!hit) break; ly = hit.y + 20; }
      put_.push({ x: lx, y: ly, w });
      ctx.fillStyle = t.net > 0 ? '#1d7f76' : '#c43d3a';
      ctx.fillRect(lx, ly - 9, w, 18);
      ctx.strokeRect(lx, ly - 9, w, 18);
      ctx.fillStyle = '#ffffff';
      ctx.fillText(label, lx + 6, ly + 0.5);
    }
  }
  const lines = {
    p: null,
    views: [{ zOrder: () => 'top', renderer: () => (lines.p ? { draw: (t) => t.useMediaCoordinateSpace((s) => safe(() => paint(s.context, s.mediaSize))) } : null) }],
    attached(p) { this.p = p; },
    detached() { this.p = null; axisStack.drop(this); },
    paneViews() { return this.views; },
    priceAxisViews() {
      return axisStack.views(this, safe(() => rows().filter((l) => !l.faint).map((l) => ({ coordinate: () => candles.priceToCoordinate(l.p) ?? -100, text: () => px(l.p),
        textColor: () => '#ffffff', backColor: () => VB(), visible: () => candles.priceToCoordinate(l.p) != null }))) || []);
    },
    update() { if (this.p) this.p.requestUpdate(); },
  };
  const safe = (fn) => { try { return fn(); } catch (e) { console.error('practice:', e); return undefined; } };
  if (!off) candles.attachPrimitive(lines);

  // What is under the pointer: an X, a chip or a label, the one it is inside first, then the nearest.
  function hit(e) {
    const D = drawings.state;
    if (!ready() || !boxes.length || D.tool !== 'select' || D.creating || (D.measure && !D.measure.done) || S.placing || S.anchoring || S.replayPick) return null;
    const r = $('#chart').getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - ppTop();
    if (x < 0 || y < 0 || x > r.width || y > ppSize().height) return null;
    const pad = e.pointerType === 'mouse' ? 0 : 6;
    let best = null;
    for (let k = boxes.length - 1; k >= 0; k--) {
      const b = boxes[k];
      if (x < b.x - pad || x > b.x + b.w + pad || y < b.y - pad || y > b.y + b.h + pad) continue;
      const inside = x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h;
      const d = Math.hypot(x - Math.max(b.x, Math.min(b.x + b.w, x)), y - b.cy) - (inside ? 1e6 : 0);
      if (!best || d < best.d) best = { ...b, d, py: y };
    }
    return best;
  }
  const rowMenu = (cx, cy, b) => {
    const k = book(), o = b.o, n = Math.abs(k?.qty || 0), change = (key, fn) => ({ label: 'Change price…', fn: () => askPrice('Price', key, fn) });
    if (!k) return;
    if (o) showMenu(cx, cy, [change(o.price, (p) => act('change', { order: o.id, price: p })), { label: 'Change size…', fn: () => askSize(o) }, { label: 'Cancel', fn: () => act('cancel', { order: o.id }) }]);
    else if (b.key === 'pos') {
      showMenu(cx, cy, [{ label: 'Close', fn: () => closeAll() }, ...(n > 1 ? [{ label: `Close half (${Math.floor(n / 2)})`, fn: () => closeAll(Math.floor(n / 2)) }] : []),
        { label: 'Break-even', disabled: !pastEntry(), fn: breakEven }, { label: 'Reverse', disabled: waiting().length > 0, fn: reverse }, 'sep',
        { label: 'Stop…', fn: () => askExit('stop') }, { label: 'Target…', fn: () => askExit('target') }]);
    } else {
      showMenu(cx, cy, exitItems(b.key));
    }
  };
  function dropDrag(said) {   // it ends with no move: Escape, the pointer off the chart
    if (!P.drag) return;
    P.drag = null;
    alLock(false);
    lines.update();
    if (said) toast(said);
  }
  if (!off) {
    // On the window, before the chart's own handlers and the alert lines': a label is drawn over what is under it.
    addEventListener('pointerdown', (e) => {
      if (P.drag && e.pointerId !== P.drag.id) { dropDrag(); return; }   // a second finger
      if (!shown() || e.button > 0 || e.shiftKey || e.altKey || e.ctrlKey || !e.target.closest?.('#chart')) return;
      const h = hit(e);
      if (!h) return;
      e.preventDefault();
      e.stopPropagation();
      if (!$('#ctx').hidden) closeCtx();
      press = null;
      alLock(true);
      // A label is dragged from its own price, wherever it is drawn: pushed off its line, or at the pane's edge with the line out of view.
      P.drag = { ...h, id: e.pointerId, y0: h.py, line: h.p == null ? null : candles.priceToCoordinate(h.p), p: null, moved: false };
    }, true);
    addEventListener('pointermove', (e) => {
      const g = P.drag;
      if (!g) {
        if (e.pointerType === 'mouse' && !e.buttons && (boxes.length || hovered)) {   // (hovered: the label went from under the pointer)
          const h = e.target.closest?.('#chart') ? hit(e) : null;
          hovered = !!h;
          $('#chart-wrap').classList.toggle('pt-hover', !!h && h.kind !== 'x' && !!h.move);
          $('#chart-wrap').classList.toggle('pt-hover-x', !!h && (h.kind === 'x' || !h.move));
        }
        return;
      }
      if (e.pointerId !== g.id || g.kind === 'x' || !g.move) return;
      const r = $('#chart').getBoundingClientRect(), y = e.clientY - r.top - ppTop();
      if (g.moved && (e.clientX < r.left || e.clientX > r.right - PS().width() || y < 0 || y > ppSize().height)) { dropDrag('Practice: nothing moved, the pointer left the chart'); return; }
      if (!g.moved && Math.abs(y - g.y0) < 4) return;
      g.moved = true;
      const p = candles.coordinateToPrice(g.line == null ? y : g.line + y - g.y0);   // (a chip's: the pointer's own price)
      if (p != null) { g.p = snap(p); lines.update(); }
    }, true);
    addEventListener('pointerup', (e) => {
      const g = P.drag;
      if (!g || e.pointerId !== g.id) return;
      P.drag = null;
      alLock(false);
      const still = hit(e), same = still && still.kind === g.kind && still.key === g.key;
      if (g.moved && g.p != null) {
        P.moving.set(g.key, g.p);   // drawn there until the server's answer
        if (g.move === 'order') act('change', { order: g.o.id, price: g.p }); else act('protect', { [g.move]: g.p });
      } else if (!same) { /* let go somewhere else: nothing */ } else if (g.kind === 'x') {
        if (g.o) act('cancel', { order: g.o.id }); else if (g.key === 'pos') closeAll(); else protect(g.key, null);
      } else if (g.kind === 'chip') askExit(g.key);
      else setTimeout(() => rowMenu(e.clientX, e.clientY, g));   // after this click, which would close it
      lines.update();
    }, true);
    addEventListener('pointercancel', () => dropDrag(), true);
    addEventListener('blur', () => dropDrag());

    // Shift+B, Shift+S, Shift+X: before the page's own keys (a letter opens the symbol box). Alt+S saves a picture and Alt+Shift+S
    // data, on the same letter: any other key held, a repeat, a field, a dialog or a menu open, and the event goes on untouched.
    addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && P.drag) { e.preventDefault(); e.stopPropagation(); dropDrag(); return; }
      if (!e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || e.repeat || !['KeyB', 'KeyS', 'KeyX'].includes(e.code)) return;
      if (!ready() || e.target.closest?.('input, textarea, select, [contenteditable]') || document.querySelector('.modal:not([hidden]), #ctx:not([hidden])')) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.code === 'KeyX') closeAll(); else order(e.code === 'KeyB' ? 1 : -1, 'market');
    }, true);

    // A phone: a finger held still on the chart, then lifted, opens the chart's menu at that price, as a right-click on a PC.
    $('#chart').addEventListener('pointerdown', (e) => {
      press = e.pointerType !== 'mouse' && e.isPrimary && !P.drag && !e.defaultPrevented && ready() ? { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now() } : null;
    });
    addEventListener('pointermove', (e) => { if (press && e.pointerId === press.id && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10) press = null; }, true);
    addEventListener('pointerdown', (e) => { if (press && e.pointerId !== press.id) press = null; }, true);   // a pinch
    addEventListener('pointerup', (e) => {
      const g = press;
      press = null;
      if (!g || e.pointerId !== g.id || performance.now() - g.t < 450 || !$('#ctx').hidden) return;   // (another's long press opened it)
      const r = $('#chart').getBoundingClientRect(), y = g.y - r.top - ppTop();
      if (y < 0 || y > ppSize().height || g.x - r.left > r.width - PS().width()) return;
      const p = candles.coordinateToPrice(y);
      if (p != null) openCtx(g.x, g.y, p);
    }, true);
    addEventListener('pointercancel', () => { press = null; }, true);
  }

  // ---- the chart's menu: a group after the alerts' ----------------------------------------------------------------------------------------------
  function menu(price) {
    if (!ready()) return [];
    const last = lastPrice(), p = snap(price), b = book(), t = px(p), n = set().qty;
    if (last == null || !n) return [];
    const it = (side, type) => ({ label: `Practice: ${side > 0 ? 'Buy' : 'Sell'} ${type} ${n} @ ${t}`, fn: () => order(side, type, p) });
    const out = p < last ? [it(1, 'limit'), it(-1, 'stop')] : p > last ? [it(-1, 'limit'), it(1, 'stop')] : [it(1, 'limit'), it(-1, 'limit')];
    if (b?.qty && p !== last) { const k = (p < last) === (b.qty > 0) ? 'stop' : 'target'; out.push({ label: `Practice: ${cap(k)} at ${t}`, fn: () => protect(k, p) }); }
    return ['sep', ...out];
  }

  return { ui, start, gate, menu, on: shown, run: () => (live() ? P.run.id : null), state: P, rows, boxes: () => boxes };
})();

/* What app.js calls. Each caught: a fault in here leaves the replay as it is without practice trading. */
function practiceSafe(fn, or) { try { return fn(); } catch (e) { console.error('practice:', e); return or; } }
function practiceUi(r) { practiceSafe(() => Practice.ui(r)); }
function practiceStart(at) { return practiceSafe(() => Practice.start(at), false); }
function practiceGate(r) { return practiceSafe(() => Practice.gate(r), false); }
function practiceMenuItems(p) { return practiceSafe(() => Practice.menu(p), []); }
function practiceOn() { return practiceSafe(() => Practice.on(), false); }
function practiceRun() { return practiceSafe(() => Practice.run(), null); }   // for the other charts of a layout: the run in this one's hands
