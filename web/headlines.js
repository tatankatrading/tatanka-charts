'use strict';
/* News headlines (server: chartsrv/headlines.py, /api/headlines), in three places:
   - the Calendar tab's second view, Headlines: newest first, filtered by the chart's symbol, the trader's words, the
     source and a search; new ones appear at the top by themselves, and a list scrolled down never moves (a pill says
     how many are waiting);
   - its settings (the gear): the sources, feeds of your own, your words and the alert on them, what makes a headline be
     about this chart;
   - marks on the chart (Studies > Headlines, off at first): a small sheet of paper at the bar when a headline came out.
     Its card (all of them, once it is pinned) is page HTML, never part of the chart's canvas, so no headline text can be in a saved or posted picture.
   Loaded after app.js, whose chart, Studies menu and Calendar tab it uses. The whole file is one function: its only
   global is window.heads, set by its last line, so if anything here fails app.js finds no `heads` and goes on without
   it. What app.js, the chart library and the timers call is in guard(): an error in it is written to the console once
   and stops nothing.
   Titles are other people's text: they are only ever set as text (textContent, text nodes), and a link is only http(s). */
(() => {
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null)); return e; };
  const said = new Set();
  const oops = (f, e) => { if (!said.has(f)) { said.add(f); console.error('headlines:', e); } };
  const guard = (f) => (...a) => {
    try { const r = f(...a); r?.catch?.((e) => oops(f, e)); return r; } catch (e) { oops(f, e); return undefined; }
  };
  const DAY = 86400e3, ASK_MS = 2000, PAGE = 100, MOST = 500;
  const n1 = (n) => Number(n).toLocaleString('en-US');
  const some = (n, one) => `${n1(n)} ${one}${n === 1 ? '' : 's'}`;
  const AWAY = 'The server does not answer: trying again';
  const why = (e) => (e.status ? e.message : 'The server does not answer');   // (the browser's own words for that: Failed to fetch)
  const sorry = (e) => toast(why(e));
  const clock = (t) => `${ax.hm.format(t)} ${zs(t)}`;   // on the chart's zone clock, as the Calendar's
  const replayAt = () => (!TK_MULTI && S.replay ? Math.floor(S.replay.at) : null);   // (a layout's panel is no one chart's: live)

  // ---- a headline's parts, for the list and for the card on the chart --------------------------------------------------
  function titleParts(h) {   // its text, the trader's words and the searched ones marked (spans from the server)
    const out = [];
    let at = 0;
    for (const [a, b] of h.hits || []) {
      if (a < at || b <= a || b > h.title.length) continue;
      if (a > at) out.push(h.title.slice(at, a));
      out.push(el('mark', { textContent: h.title.slice(a, b) }));
      at = b;
    }
    if (at < h.title.length) out.push(h.title.slice(at));
    return out;
  }
  function titleEl(h) {   // a link that opens the article in a new tab; plain text when there is none to trust
    if (!/^https?:\/\//i.test(h.url || '')) return el('span', { className: 'hl-t' }, ...titleParts(h));
    return el('a', { className: 'hl-t', href: h.url, target: '_blank', rel: 'noopener noreferrer', title: `Opens ${h.host}` }, ...titleParts(h));
  }
  function timeOf(h) {   // [its cell, what that means]
    if (h.how === 'day') return ['day', `The source gives only the date: ${ax.calDay.format(h.t)}`];
    if (h.how === 'seen') return [`~${ax.hm.format(h.t)}`, `The source gives no time: first seen here at ${clock(h.t)}`];
    return [ax.hm.format(h.t), clock(h.t)];
  }
  // A ticker tag as this app's symbol: BRK/B is BRK.B, BTC/USD is BTCUSD (a / is a formula here). None for a stock whose
  // ticker is a future's here (ES, Eversource): it would open the future.
  function tagSym(tag) {
    const s = /^[A-Z]{1,5}\/[A-Z]$/.test(tag) ? tag.replace('/', '.') : tag.replace('/', '');
    return S.instruments?.[s] || S.onlyFutures?.has(s) ? null : s;
  }

  async function openKeys() {   // Connections at Alpaca's card, or at a new one to fill in
    await cnOpen();
    if ($('#cn-dlg').hidden) return;
    const c = cn.list.find((x) => x.id === 'alpaca'), card = $('#cn-list .cn-card[data-id="alpaca"]');
    if (!card) { if (c) cnDraft(c); return; }
    card.closest('details').open = true;
    card.scrollIntoView({ block: 'nearest' });
    card.querySelector('input:not([type=checkbox])')?.focus({ preventScroll: true });
  }

  // ---- the switch and the view (not in a chart of a layout: the page around the charts has them) -----------------------------
  const V = { items: [], more: false, info: null, error: '', q: '', key: '', at: 0, rat: null, gen: 0, shown: false, mark: Infinity,
    wait: null, stale: true, again: 0, from: Infinity, heard: 0, zone: '', older: false, rows: new Map() };
  // V.again: rows loaded before may have changed too, so the next answer goes as far down as the list and none are kept
  // (WHOLE); NOW: and it shows at once, however far down the list is read (the settings were changed). V.from: the time of
  // the oldest one new or changed since the last answer
  const WHOLE = 1, NOW = 2;
  const again = (n, from = Infinity) => { V.again = Math.max(V.again, n); V.from = Math.min(V.from, from); V.heard += 1; };
  const HAS_VIEW = TK_CELL === null;
  const side = () => (local.get('calView', 'cal') === 'heads' ? 'heads' : 'cal');
  const inView = () => HAS_VIEW && side() === 'heads' && calOpen();
  const chartOn = () => local.get('hlChart', '1') === '1', wordsOn = () => local.get('hlWords', '0') === '1', source = () => local.get('hlSource', '');
  const ui = {};

  function buildView() {
    const tab = $('#tab-calendar');
    const seg = el('span', { className: 'seg' }, ...[['cal', 'Calendar'], ['heads', 'Headlines']].map(([v, name]) => {
      const b = el('button', { type: 'button', textContent: name });
      b.dataset.v = v;
      b.onclick = guard(() => setSideView(v));
      return b;
    }));
    seg.setAttribute('role', 'group');
    seg.setAttribute('aria-label', 'Calendar or headlines');
    ui.seg = seg;
    ui.gear = el('button', { type: 'button', className: 'hl-gear', textContent: '\u2699\uFE0E', title: 'Headlines settings: sources, your words, alerts' });
    ui.gear.setAttribute('aria-label', 'Headlines settings');
    ui.gear.onclick = guard(openSettings);
    const top = el('div', { className: 'hl-switch' }, seg, el('span', { className: 'grow' }), ui.gear);

    ui.q = el('input', { type: 'text', placeholder: 'Search headlines', maxLength: 100, autocomplete: 'off', spellcheck: false,
      title: 'fed cut: both words. "rate cut": the phrase. -waller: without it' });
    ui.q.setAttribute('aria-label', 'Search headlines');
    ui.q.setAttribute('enterkeyhint', 'search');
    let timer = 0;
    ui.q.oninput = guard(() => {
      ui.clear.hidden = !ui.q.value;
      clearTimeout(timer);
      timer = setTimeout(guard(() => { V.q = ui.q.value.trim(); load(); }), 250);
    });
    ui.q.onkeydown = guard((e) => { if (e.key === 'Escape' && ui.q.value) { e.stopPropagation(); clearSearch(); } });
    ui.clear = el('button', { type: 'button', className: 'hl-x', textContent: '✕', hidden: true, title: 'Clear the search' });
    ui.clear.setAttribute('aria-label', 'Clear the search');
    ui.clear.onclick = guard(() => { clearSearch(); ui.q.focus(); });

    ui.chart = el('button', { type: 'button', className: 'hl-chip' });
    ui.chart.onclick = guard(() => { local.set('hlChart', chartOn() ? '0' : '1'); chips(); load(); });
    ui.words = el('button', { type: 'button', className: 'hl-chip', textContent: 'My words', title: 'Only headlines with one of your words (the gear has the list)' });
    ui.words.onclick = guard(() => { local.set('hlWords', wordsOn() ? '0' : '1'); chips(); load(); });
    ui.src = el('select', { title: 'Sources' });
    ui.src.setAttribute('aria-label', 'Sources');
    ui.src.onchange = guard(() => { local.set('hlSource', ui.src.value); chips(); load(); });

    ui.asof = el('div', { className: 'hl-asof', hidden: true });
    ui.none = el('div', { className: 'hl-none', hidden: true });
    ui.keys = el('div', { className: 'hl-keys', hidden: true });
    const keysGo = el('button', { type: 'button', className: 'link', textContent: 'add its keys' }), keysX = el('button', { type: 'button', className: 'hl-x', textContent: '✕', title: 'Not again on this device' });
    keysX.setAttribute('aria-label', 'Not again on this device');
    keysGo.onclick = guard(openKeys);
    keysX.onclick = guard(() => { local.set('hlNoKeys', '1'); ui.keys.hidden = true; });
    ui.keys.append(el('span', {}, 'Most headlines come from Alpaca, free: ', keysGo), keysX);

    ui.pill = el('button', { type: 'button', className: 'hl-pill', hidden: true });
    ui.pill.onclick = guard(() => showWaiting());
    ui.list = el('div', { className: 'hl-list' });
    ui.list.setAttribute('role', 'region');
    ui.list.setAttribute('aria-label', 'Headlines');
    ui.list.addEventListener('scroll', guard(() => { if (V.wait && ui.list.scrollTop <= 4) showWaiting(); }), { passive: true });
    ui.foot = el('button', { type: 'button', className: 'hl-foot', title: 'The sources and when each was last read' });
    ui.foot.onclick = guard(openSettings);
    ui.view = el('div', { id: 'hl-view' }, el('div', { className: 'hl-find' }, ui.q, ui.clear), el('div', { className: 'hl-chips' }, ui.chart, ui.words, ui.src),
      ui.none, ui.keys, ui.asof, el('div', { className: 'hl-body' }, ui.pill, ui.list), ui.foot);
    tab.prepend(top);
    tab.append(ui.view);
    const b = document.querySelector('.tabs button[data-tab="calendar"]');
    if (b) { b.title = 'Economic calendar and headlines'; b.addEventListener('click', guard(tick)); }
    $('#news-pill')?.addEventListener('click', guard(() => setSideView('cal')));   // the countdown to a release: the Calendar side
    setSideView(side());
    chips();
  }
  function clearSearch() { ui.q.value = ''; ui.clear.hidden = true; V.q = ''; load(); }
  function setSideView(v) {
    if (local.get('calView', 'cal') !== v) local.set('calView', v);
    const on = v === 'heads';
    $('#tab-calendar').classList.toggle('hl', on);
    for (const b of ui.seg.children) { b.classList.toggle('on', b.dataset.v === v); b.setAttribute('aria-pressed', String(b.dataset.v === v)); }
    ui.gear.hidden = !on;
    tick();
  }
  const symName = () => { const s = String(S.symbol || ''); return s.length > 14 ? `${s.slice(0, 13)}…` : s; };
  const noTopic = () => V.info != null && V.infoSym === S.symbol && V.info.topic == null;
  function chips() {
    const none = noTopic();
    ui.chart.textContent = symName() || 'Chart';
    ui.chart.classList.toggle('on', chartOn() && !none);
    ui.chart.classList.toggle('dim', none);
    ui.chart.setAttribute('aria-pressed', String(chartOn() && !none));
    ui.chart.disabled = none;   // nothing to choose for this one, and the choice for the others stays
    ui.chart.title = none ? `No headline words for ${S.symbol}` : `Only headlines about ${S.symbol}, the chart's symbol`;
    ui.words.classList.toggle('on', wordsOn());
    ui.words.setAttribute('aria-pressed', String(wordsOn()));
    const list = [['', 'All sources'], ['official', 'Official releases'], ...(V.info?.sources || []).map((s) => [s.id, s.name])];
    const want = JSON.stringify(list);
    if (ui.src.dataset.k !== want) {
      ui.src.dataset.k = want;
      ui.src.replaceChildren(...list.map(([v, name]) => el('option', { value: v, textContent: name })));
    }
    if (V.info && !list.some(([v]) => v === source())) local.set('hlSource', '');   // a source turned off or removed since
    ui.src.value = source();
    ui.src.classList.toggle('on', !!source());
  }

  // ---- asking for the list ------------------------------------------------------------------------------------------------
  const viewKey = () => JSON.stringify([S.symbol, chartOn(), wordsOn(), source(), V.q, replayAt() != null]);
  function page(extra = {}) {
    const p = new URLSearchParams({ symbol: S.symbol || '', chart: chartOn() ? 1 : 0, words: wordsOn() ? 1 : 0, source: source(), q: V.q, limit: PAGE, ...extra });
    if (replayAt() != null) p.set('end', String(replayAt()));
    return api('GET', `/api/headlines?${p}`, null, { timeout: 20000 });
  }
  const load = guard(async () => {
    if (!inView() || document.hidden) { V.stale = true; return; }
    const key = viewKey(), rat = replayAt(), gen = ++V.gen, sym = S.symbol;
    const other = key !== V.key || (rat != null && V.rat != null && rat < V.rat);   // another question (or a replay gone back): afresh
    const heard = V.heard, held = V.wait || V, long = { limit: Math.min(MOST, V.items.length + PAGE) };   // (what waits behind the pill is the newer of the two)
    let whole = V.again;
    Object.assign(V, { key, rat, at: Date.now(), stale: false });
    if (other) ui.list.classList.add('busy');
    let got;
    try {
      got = await page(whole && !other ? long : {});
      const last = got.items.at(-1);
      if (!whole && !other && got.more && V.from <= last.t && !below(held.items[0] || last, last)) {   // a new one stands under this page: the rows from before lack it
        whole = WHOLE;
        got = await page(long);
      }
    } catch (e) {
      if (gen !== V.gen) return;
      V.error = e.status === 404 ? 'Headlines are not loaded: see the server log.' : e.status ? `Headlines: ${e.message}` : AWAY;
      if (other) { V.items = []; V.more = false; V.wait = null; }
      render();
      return;
    }
    if (gen !== V.gen) return;
    Object.assign(V, { error: '', info: got, infoSym: sym });
    if (heard === V.heard) Object.assign(V, { again: 0, from: Infinity });   // (else: a message meanwhile, another load is on its way)
    const end = V.items.at(-1), next = other ? { items: got.items, more: got.more } : whole ? downTo(got, end) : joined(got, held.items, held.more);
    const have = new Set(V.items.map((h) => h.id)), fresh = other || whole === NOW ? 0 : next.items.filter((h) => !have.has(h.id)).length;
    if (fresh && ui.list.scrollTop > 4) {   // being read further down: nothing moves, the pill says so
      V.wait = { items: next.items, more: next.more, fresh, past: next.more && !!end && below(end, next.items.at(-1)) };
      status();
      return;
    }
    Object.assign(V, { items: next.items, more: next.more, wait: null });
    render();
    if (other) ui.list.scrollTop = 0;
  });
  const below = (a, b) => a.t < b.t || (a.t === b.t && a.id < b.id);   // a stands under b in the list
  // The newest page over the ones loaded before: those after its last one stay as they were. A page that does not reach
  // them (more came in than it holds, or a replay jumped ahead) stands alone: Show older goes on from it, over the gap.
  function joined(got, items, more) {
    const last = got.items.at(-1);
    if (!got.more || !last || !items.length || below(items[0], last)) return { items: got.items, more: got.more };
    const tail = items.filter((h) => below(h, last));
    return { items: [...got.items, ...tail], more: tail.length ? more : got.more };
  }
  // An answer that goes past the list's last row before, cut there (a page at least)
  function downTo(got, end) {
    const items = got.items.slice(0, Math.max(PAGE, end ? got.items.filter((h) => !below(h, end)).length : 0));
    return { items, more: got.more || items.length < got.items.length };
  }
  function showWaiting() {
    if (!V.wait) return;
    Object.assign(V, { items: V.wait.items, more: V.wait.more, wait: null });
    render();
    ui.list.scrollTop = 0;
  }
  async function older() {
    const last = V.items.at(-1);
    if (V.older || !last) return;
    V.older = true;
    status();
    try {
      const got = await page({ before_t: last.t, before_id: last.id, limit: Math.min(PAGE, MOST - V.items.length) });
      if (last.id !== V.items.at(-1)?.id) return;   // the list is another one by now
      const wait = V.wait?.items.at(-1)?.id === last.id ? V.wait : null;   // (one that stops higher up goes on from there by itself)
      for (const x of [V, wait]) if (x) Object.assign(x, { items: [...x.items, ...got.items], more: got.more });
    } catch (e) { sorry(e); } finally { V.older = false; render(); }
  }

  // ---- drawing it -----------------------------------------------------------------------------------------------------------
  function rowEl(h) {
    const [cell, means] = timeOf(h);
    const from = el('span', {}, h.name + (h.also?.length ? ` · also ${h.also.join(', ')}` : '')), line = el('div', { className: 'hl-m' }, from);
    if (h.host) from.append(el('span', { className: 'hl-site', textContent: ` · ${h.host}` }));   // a touch screen has no hover to say it
    const tags = h.tags || [];
    if (tags.length) {
      const box = el('span', { className: 'hl-tags' });
      for (const tag of tags.slice(0, 3)) {
        const sym = tagSym(tag);
        const b = sym ? el('button', { type: 'button', className: 'hl-tag', textContent: tag, title: `Chart ${sym}` })
          : el('span', { className: 'hl-tag off', textContent: tag, title: `The stock ${tag}: ${tag} here is the future` });
        if (sym) b.onclick = guard(() => { setSymbol(sym); if (phoneLayout()) { setSide(false); tapeSync(); } });   // (a phone: to the chart, as from the watchlist)
        box.append(b);
      }
      if (tags.length > 3) box.append(el('span', { className: 'hl-tag off', textContent: `+${tags.length - 3}`, title: tags.slice(3).join(' ') }));
      line.append(box);
    }
    const row = el('div', { className: 'hl-row' }, el('span', { className: `hl-tm${h.how === 'day' ? ' dim' : ''}`, textContent: cell, title: means }),
      el('div', { className: 'hl-b' }, titleEl(h), line, h.summary ? el('div', { className: 'hl-s', textContent: h.summary }) : null));
    row.dataset.id = h.id;
    return row;
  }
  function render() {
    if (!ui.list) return;
    ui.list.classList.remove('busy');
    chips();
    const rows = new Map(), out = [];
    let day = '';
    for (const h of V.items) {
      const d = ax.calDay.format(h.t);
      if (d !== day) { day = d; out.push(el('div', { className: 'cal-day', textContent: d })); }
      // a row stays the same element while it says the same: a link under the pointer or the focus is not replaced
      const k = JSON.stringify([h.title, h.url, h.hits, h.name, h.also, h.tags, h.summary, h.how, h.t, ax.zone]), was = V.rows.get(h.id);
      const row = was?.k === k ? was : { k, node: rowEl(h) };
      row.node.classList.toggle('new', h.seen > V.mark && replayAt() == null);
      rows.set(h.id, row);
      out.push(row.node);
    }
    V.rows = rows;
    V.zone = ax.zone;
    if (!V.items.length) out.push(empty());
    else if (V.more && V.items.length >= MOST) out.push(el('p', { className: 'hl-end', textContent: `The newest ${MOST} are shown: search to narrow it down.` }));
    else if (V.more) {
      const b = el('button', { type: 'button', className: 'hl-older', textContent: 'Show older' });
      b.onclick = guard(older);
      out.push(b);
    }
    const at = ui.list.scrollTop, focus = document.activeElement;
    ui.list.replaceChildren(...out);
    if (ui.list.scrollTop !== at) ui.list.scrollTop = at;
    if (focus && focus !== document.activeElement && ui.list.contains(focus)) focus.focus({ preventScroll: true });
    status();
  }
  function empty() {
    const p = el('div', { className: 'hl-empty' }), i = V.info;
    const link = (text, fn) => { const b = el('button', { type: 'button', className: 'link', textContent: text }); b.onclick = guard(fn); return b; };
    if (V.error) { p.append(V.error); return p; }
    if (!i) { p.append('Loading…'); return p; }
    if (!i.read_at && !i.idle) {   // the first start
      if (i.failing) p.append('No source has answered yet. ', link('See why', openSettings)); else p.append('Reading the first headlines…');
      return p;
    }
    const about = chartOn() && !noTopic(), any = about || wordsOn() || source() || V.q;
    const src = source() && ui.src.selectedOptions[0]?.textContent;
    p.append(`No headlines${about ? ` about ${S.symbol}` : ''}${wordsOn() ? ' with your words' : ''}${src ? ` from ${src}` : ''}${V.q ? ` for ${V.q}` : ''} in the last ${i.days} days${replayAt() != null ? ' as of then' : ''}.`);
    if (i.idle === 'offline') p.append(' Nothing is read online here (CHART_SYMBOLS_ONLINE=0).');
    if (i.idle === 'off') p.append(' No source is being read. ', link('Choose the sources', openSettings));
    if (any) {
      p.append(i.idle === 'off' ? ' · ' : ' ', link('Show all', () => {
        local.set('hlChart', '0'); local.set('hlWords', '0'); local.set('hlSource', '');
        ui.q.value = ''; ui.clear.hidden = true; V.q = '';
        chips();
        load();
      }));
    }
    return p;
  }
  function replayBar(at) {   // the last bar a replay shows, which its bar of buttons names by its open: how that time stands to it
    const { data, idx, kind, period, days, nextAt, endAt, busy } = S.replay, b = data[idx - 1];
    if (busy || !b) return '';
    const name = `the ${ax.day.format(b.t) === ax.day.format(at) ? '' : `${ax.day.format(b.t)} `}${ax.hm.format(b.t)} bar`;
    return ` (${Math.floor(barEnd(data, idx - 1, kind, period, days, endAt ?? nextAt)) === at ? `the end of ${name}` : `after ${name}`})`;
  }
  const asofNote = (rat) => `Headlines out by ${ax.md.format(rat).replace(',', '')} ${zs(rat)}${replayBar(rat)}`;
  function status() {   // the parts around the list: the pill, the footer, a replay's note, the line on Alpaca's keys
    const i = V.info, n = V.wait?.fresh || 0, rat = replayAt();
    ui.pill.hidden = !n;
    ui.pill.textContent = n ? `${n1(n)}${V.wait.past ? '+' : ''} new ↑` : '';   // (+: what came does not go down to the rows below, so there may be more)
    const at = i?.read_at ? `${Date.now() - i.read_at > 20 * 3600e3 ? `${ax.calDay.format(i.read_at)} ` : ''}${clock(i.read_at)}` : '';
    const idle = i?.idle === 'off' ? 'Reading is off' : i?.idle ? 'Nothing is read online here' : '';
    const bad = V.error.replace(/\.$/, '') || idle || (i?.failing ? `${some(i.failing, 'source')} not answering` : '');
    const read = at && (idle ? `last read ${at}` : `Read ${at}`);
    ui.foot.textContent = (idle ? [bad, read] : [read, bad]).filter(Boolean).join(' · ') || 'Sources and settings';
    ui.foot.classList.toggle('bad', !!bad);
    ui.none.hidden = !noTopic() || !S.symbol;
    if (!ui.none.hidden) ui.none.textContent = `No headline words for ${S.symbol}: headlines about any symbol are shown.`;
    ui.asof.hidden = rat == null;
    if (rat != null) ui.asof.textContent = asofNote(rat);
    ui.keys.hidden = !i || i.keys || !i.sources?.some((s) => s.id === 'alpaca') || i.idle === 'offline' || local.get('hlNoKeys', '0') === '1';
    const b = ui.list.querySelector('.hl-older');
    if (b) { b.disabled = V.older; b.textContent = V.older ? 'Loading…' : 'Show older'; }
  }
  // The gold bar: what came in since the list was last looked at here. hlSeen is the newest one it showed when it was
  // left (another view or tab, the panel folded, the page hidden).
  function enter() {
    V.shown = true;
    V.mark = Number(local.get('hlSeen', '')) || Infinity;   // the first time ever: none is new
    load();
  }
  function leave() {
    V.shown = false;
    if (replayAt() != null || !V.items.length) return;
    const newest = V.items.reduce((m, h) => Math.max(m, h.seen), Number(local.get('hlSeen', '')) || 0);
    local.set('hlSeen', String(newest));
  }

  // ---- settings ---------------------------------------------------------------------------------------------------------------
  const D = { el: null, data: null, timer: 0, from: null, sent: Promise.resolve(), held: new Set() };   // held: the boxes whose text was refused: it stays, to be put right
  const terms = (v) => v.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
  const dq = (k) => D.el.querySelector(`[data-hl="${k}"]`);
  function buildSettings() {
    D.el = el('div', { id: 'hl-dlg', className: 'modal', hidden: true, tabIndex: -1 });
    D.el.setAttribute('role', 'dialog');
    D.el.setAttribute('aria-modal', 'true');
    D.el.setAttribute('aria-labelledby', 'hl-h');
    // (fixed text only: what comes from the server or a feed is set as text below)
    D.el.innerHTML = `<div class="sheet">
      <div class="sheet-hd"><b id="hl-h">Headlines settings</b><button type="button" class="hl-close" data-hl="x" aria-label="Close">✕</button></div>
      <div class="hl-said bad hl-away" data-hl="away" role="status" hidden><span></span> <button type="button" class="link">Try now</button></div>
      <div class="hl-set">
        <div class="hl-hd"><h5>Sources</h5><label class="chk"><input type="checkbox" data-hl="on"> Read these sources</label></div>
        <p class="hint" data-hl="offline" hidden>Nothing is read online here (CHART_SYMBOLS_ONLINE=0).</p>
        <div data-hl="sources"></div>
        <h6>Your feeds</h6>
        <div data-hl="feeds"></div>
        <form class="hl-add" data-hl="feed-form"><input type="text" data-hl="feed-url" inputmode="url" autocapitalize="off" autocomplete="off" spellcheck="false" maxlength="2000"
          placeholder="Address of an RSS or Atom feed" aria-label="Address of an RSS or Atom feed"><button type="submit" data-hl="feed-add">Add</button></form>
        <div class="hl-said" data-hl="feed-said" role="status" hidden></div>
        <label class="hl-fld"><span>Contact for the agencies' sites (optional)</span><input type="text" data-hl="contact" maxlength="100" autocapitalize="off" autocomplete="off" spellcheck="false" placeholder="you@example.com"></label>
        <div class="hl-said bad" data-hl="contact-said" role="status" hidden></div>
        <p class="hint">The SEC and BLS ask programs that read their sites to name one. Sent to the official sources only. Blank: none is sent.</p>

        <div class="hl-hd hl-cols"><h5>My words</h5><small class="dim">alert</small></div>
        <div data-hl="words"></div>
        <form class="hl-add" data-hl="word-form"><input type="text" data-hl="word" maxlength="400" autocapitalize="off" autocomplete="off" spellcheck="false"
          placeholder="Add a word or phrase" aria-label="Add a word or phrase"><button type="submit">Add</button></form>
        <div class="hl-said bad" data-hl="word-said" role="status" hidden></div>
        <p class="hint">Whole words, capitals or not: tariff also finds tariffs. Short words in capitals (US, AI) only in capitals. Nvidia + export: both words. infl*: words that begin so. A comma parts two.</p>

        <h5>Word alerts</h5>
        <label class="chk"><input type="checkbox" data-hl="alert"> Send an alert for my words</label>
        <div class="hl-when"><span>Between <input type="time" data-hl="from" aria-label="From"></span><span>and <input type="time" data-hl="to" aria-label="To"> CT</span></div>
        <label class="chk"><input type="checkbox" data-hl="discord"> Also to the Discord channels I mark private</label>
        <p class="hint">To your app notifications, never to a channel others read. At most one a minute, 12 an hour, and only while it is news (15 minutes).</p>
        <p class="hint hl-goes" data-hl="goes"></p>

        <div data-hl="chart">
          <h5>This chart: <span data-hl="topic"></span></h5>
          <textarea rows="3" data-hl="chart-words" aria-label="Words that make a headline be about this chart" spellcheck="false" autocapitalize="off"></textarea>
          <div class="hl-said bad" data-hl="chart-words-said" role="status" hidden></div>
          <div class="hl-row2"><label class="chk" data-hl="big-l"><input type="checkbox" data-hl="big"> Its biggest companies too</label><span class="grow"></span>
            <button type="button" class="link" data-hl="reset">Back to the starting words</button></div>
          <p class="hint" data-hl="counts"></p>
        </div>

        <h5>Never show headlines with</h5>
        <input type="text" data-hl="hide" autocapitalize="off" autocomplete="off" spellcheck="false" placeholder="price target, ..." aria-label="Never show headlines with these words, separated by commas">
        <div class="hl-said bad" data-hl="hide-said" role="status" hidden></div>
        <label class="hl-fld hl-keep"><span>Keep headlines</span><select data-hl="keep"><option value="3">3 days</option><option value="7">7 days</option><option value="14">14 days</option><option value="30">30 days</option></select></label>
      </div></div>`;
    $('#cn-dlg').before(D.el);   // under Connections and the app's question (Rename, Remove), which open over it
    D.el.addEventListener('keydown', guard((e) => { e.stopPropagation(); if (e.key === 'Escape') closeSettings(); }));
    D.el.addEventListener('pointerdown', guard((e) => { if (e.target === D.el) closeSettings(); }));
    dq('x').onclick = guard(closeSettings);
    dq('away').querySelector('button').onclick = guard(loadSettings);
    for (const k of ['on', 'alert', 'discord']) dq(k).onchange = guard((e) => put({ [k]: e.target.checked }));
    for (const k of ['from', 'to']) dq(k).onchange = guard((e) => { if (e.target.value) put({ [k]: e.target.value.slice(0, 5) }); });
    dq('contact').onchange = guard((e) => put({ contact: e.target.value }, 'contact'));
    dq('hide').onchange = guard((e) => put({ hide: terms(e.target.value) }, 'hide'));
    dq('keep').onchange = guard((e) => put({ keep_days: Number(e.target.value) }));
    dq('chart-words').onchange = guard((e) => { if (D.data?.chart) put({ charts: { [D.data.chart.topic]: { words: terms(e.target.value) } } }, 'chart-words'); });
    dq('big').onchange = guard((e) => { if (D.data?.chart) put({ charts: { [D.data.chart.topic]: { big: e.target.checked } } }); });
    dq('reset').onclick = guard(() => { if (D.data?.chart) { dq('chart-words').value = D.data.chart.start_words.join(', '); put({ charts: { [D.data.chart.topic]: { words: [] } } }, 'chart-words'); } });
    dq('word-form').onsubmit = guard(async (e) => {
      e.preventDefault();
      const box = dq('word'), typed = box.value, s = D.data?.settings, words = terms(typed);
      if (!words.length || !s) return;
      const more = (now) => words.filter((w) => !now.words.some((x) => x.toLowerCase() === w.toLowerCase()));
      if (!more(s).length) { box.value = ''; refused('word'); toast(`${words.join(', ')}: in the list`); return; }
      if (await put((now) => ({ words: [...now.words, ...more(now)] }), 'word') && box.value === typed) box.value = '';
    });
    dq('feed-form').onsubmit = guard(addFeed);
  }
  async function addFeed(e) {
    e.preventDefault();
    const box = dq('feed-url'), b = dq('feed-add'), out = dq('feed-said'), url = box.value.trim();
    if (!url || b.disabled) return;
    b.disabled = true;
    b.textContent = 'Reading…';
    out.hidden = true;
    try {
      const r = await api('POST', '/api/headlines/feeds', { url }, { timeout: 90000 });
      box.value = '';
      out.className = 'hl-said';
      out.replaceChildren(el('div', { textContent: `Added: ${r.feed.name}, ${some(r.kept, 'headline')}` }), ...r.sample.map((t) => el('div', { className: 'dim', textContent: t })));
      loadSettings();
    } catch (err) {
      out.className = 'hl-said bad';
      out.replaceChildren(why(err));
    } finally { out.hidden = false; b.disabled = false; b.textContent = 'Add'; }
  }
  const setUrl = () => `/api/headlines/settings?symbol=${encodeURIComponent(S.symbol || '')}`;
  // One change after another, in the order they were made; what the server answers is what shows, a refusal too. d: the
  // change, or a function of the settings as the change before it left them (two words taken out quickly: both go). k: the
  // box it was typed in, which keeps a text that is refused, with the reason under it.
  function put(d, k = '') {
    const go = async () => {
      try {
        D.data = await api('PUT', setUrl(), typeof d === 'function' ? d(D.data.settings) : d, { timeout: 20000 });
        if (k) refused(k);
        fill();
        return true;
      } catch (e) {
        if (k && !D.el.hidden) refused(k, why(e)); else sorry(e);
        fill();
        return false;
      }
    };
    D.sent = D.sent.then(go, go);
    return D.sent;
  }
  function refused(k, text = '') {
    if (text) D.held.add(k); else D.held.delete(k);
    dq(`${k}-said`).textContent = text;
    dq(`${k}-said`).hidden = !text;
  }
  const loadSettings = guard(async () => {
    const sent = D.sent;
    try {
      const got = await api('GET', setUrl(), null, { timeout: 20000 });
      if (D.el.hidden) return;
      dq('away').hidden = true;
      if (sent !== D.sent) return;   // a change made meanwhile: its own answer is newer
      D.data = got;
      fill();
    } catch (e) {   // said in the dialog, which asks again by itself
      dq('away').firstChild.textContent = e.status === 404 ? 'Headlines are not loaded: see the server log.' : e.status ? e.message : `${AWAY}.`;
      dq('away').hidden = false;
    }
  });
  function openSettings() {
    if (!D.el) buildSettings();
    D.from = document.activeElement;
    D.data = null;
    for (const k of ['feed-said', 'away']) dq(k).hidden = true;
    for (const k of ['contact', 'word', 'chart-words', 'hide']) refused(k);
    D.el.hidden = false;
    D.el.querySelector('.sheet').classList.add('wait');
    D.el.focus();
    loadSettings();
    clearInterval(D.timer);
    D.timer = setInterval(guard(() => { if (!document.hidden) loadSettings(); }), 10000);   // each source's state, as it goes on
  }
  function closeSettings() {
    if (D.el.contains(document.activeElement)) document.activeElement.blur();   // what is typed in a box is saved as it is left
    D.el.hidden = true;
    clearInterval(D.timer);
    D.from?.focus?.({ preventScroll: true });
  }
  function fill() {
    const { settings: s, sources, chart, goes, online } = D.data || {};
    if (!s || !D.el) return;
    D.el.querySelector('.sheet').classList.remove('wait');
    const val = (k, v) => { const e = dq(k); if (document.activeElement !== e && !D.held.has(k) && e.value !== v) e.value = v; };
    for (const k of ['on', 'alert', 'discord']) dq(k).checked = s[k];
    dq('offline').hidden = online;
    val('from', s.from); val('to', s.to); val('contact', s.contact); val('hide', s.hide.join(', ')); val('keep', String(s.keep_days));
    const slow = (x) => ({ ...x, slow: s.alert && s.on && x.on && x.every >= 30 });   // an alert goes only while it is news (15 minutes)
    keepRows(dq('sources'), sources.filter((x) => !x.mine).map(slow), sourceRow);
    keepRows(dq('feeds'), sources.filter((x) => x.mine).map(slow), sourceRow);
    keepRows(dq('words'), s.words.map((w) => ({ id: w, on: !s.quiet_words.includes(w) })), wordRow);
    const where = [goes?.app && 'your app notifications', s.discord && goes?.discord && `${some(goes.discord, 'private Discord channel')}`].filter(Boolean).join(' and ');
    const lacks = [!goes?.app && 'no device has app notifications on (Connections > App notifications)', s.discord && !goes?.discord && 'no Discord channel is marked private (Connections > Discord)'].filter(Boolean).join('; ');
    dq('goes').textContent = `${where ? `Goes now to ${where}.` : 'Shown in the app only for now.'}${lacks ? ` ${lacks[0].toUpperCase()}${lacks.slice(1)}.` : ''}`;
    dq('goes').classList.toggle('bad', s.alert && !where);
    dq('goes').hidden = !s.alert && !s.discord;
    dq('chart').hidden = !chart;
    // a row taken out had the focus: the dialog's again, so a key typed next is not the chart's
    if (document.activeElement === document.body && !D.el.hidden && $('#cn-dlg').hidden && $('#ask-dlg').hidden) D.el.focus({ preventScroll: true });
    if (!chart) return;
    dq('topic').textContent = chart.topic === S.symbol ? chart.topic : `${S.symbol} (${chart.topic})`;
    val('chart-words', chart.words.join(', '));
    const box = dq('chart-words');   // all of them in sight
    if (document.activeElement !== box) { box.style.height = 'auto'; box.style.height = `${Math.min(box.scrollHeight + 4, 260)}px`; }
    dq('chart-words').placeholder = "Words in a title, such as the company's name";
    dq('reset').hidden = chart.words.join() === chart.start_words.join();
    dq('big-l').hidden = chart.big == null;
    dq('big').checked = !!chart.big;
    const { without, with: all } = chart.day;
    dq('counts').textContent = chart.big == null ? `Last 24 hours: ${some(all, 'headline')}.` : `Last 24 hours: ${some(without, 'headline')} without them, ${n1(all)} with them.`;
  }
  // The rows of a list, each kept as it is while it stands for the same thing, so a focused control stays.
  function keepRows(box, list, make) {
    const have = new Map([...box.children].map((r) => [r.dataset.id, r]));
    const rows = list.map((x) => { const r = have.get(String(x.id)) || make(x); r.dataset.id = x.id; r.show(x); return r; });
    if (rows.length !== box.children.length || rows.some((r, i) => box.children[i] !== r)) box.replaceChildren(...rows);
  }
  function sourceRow({ id, mine }) {
    const on = el('input', { type: 'checkbox' }), name = el('span', { className: 'hl-nm' }), dot = el('i', { className: 'hl-dot' });
    const state = el('span', { className: 'hl-st' }), text = el('span'), keys = el('button', { type: 'button', className: 'link' }), slow = el('span', { className: 'hl-slow' }), kept = el('span', { className: 'hl-kept' });
    const row = el('div', { className: 'hl-src' }, el('label', { className: 'chk' }, on, name), dot, state, kept);
    state.append(text, keys, slow);
    keys.onclick = guard(openKeys);
    let now = {};
    const save = (d) => (mine ? feedPut(id, d) : put({ sources: { [id]: d.on } }));
    on.onchange = guard(() => save({ on: on.checked }));
    let every = null;
    if (mine) {
      every = el('select', { title: 'How often it is read' }, ...[5, 15, 30, 60].map((m) => el('option', { value: m, textContent: `${m} min` })));
      every.setAttribute('aria-label', 'How often it is read');
      every.onchange = guard(() => save({ every: Number(every.value) }));
      const rename = el('button', { type: 'button', className: 'link', textContent: 'Rename' }), gone = el('button', { type: 'button', className: 'link', textContent: 'Remove' });
      rename.onclick = guard(async () => { const v = await ask({ title: 'Name of the feed', value: now.name, ok: 'Save', maxLength: 40 }); if (v?.trim()) feedPut(id, { name: v.trim() }); });
      gone.onclick = guard(async () => {
        if (await ask({ title: `Remove ${now.name}?`, message: 'Its headlines go too.', ok: 'Remove', danger: true, input: false }) == null) return;
        try { await api('DELETE', `/api/headlines/feeds/${id}`); } catch (e) { sorry(e); }
        loadSettings();
      });
      row.append(el('span', { className: 'hl-mine' }, every, rename, gone));
    }
    row.show = (x) => {
      now = x;
      on.checked = x.on;
      name.textContent = x.name;
      name.title = x.url || '';
      dot.className = `hl-dot ${x.state}`;
      const lacks = x.state === 'keys' && x.on;   // where they go: one press away
      text.textContent = lacks ? '' : x.said;
      keys.textContent = lacks ? x.said : '';
      keys.hidden = !lacks;
      slow.textContent = x.slow ? ` Read every ${x.every} min: too slow for most word alerts.` : '';
      kept.textContent = x.kept ? `${n1(x.kept)} kept` : '';
      if (every && document.activeElement !== every) every.value = String(x.every);
    };
    return row;
  }
  async function feedPut(id, d) {
    try { await api('PUT', `/api/headlines/feeds/${id}`, d); } catch (e) { sorry(e); }
    loadSettings();
  }
  function wordRow({ id }) {
    const name = el('span', { className: 'hl-nm', textContent: id }), on = el('input', { type: 'checkbox', title: 'An alert for this word (when alerts are on)' });
    const x = el('button', { type: 'button', className: 'hl-x', textContent: '✕', title: `Remove ${id}` });
    on.setAttribute('aria-label', `Alert for ${id}`);
    x.setAttribute('aria-label', `Remove ${id}`);
    on.onchange = guard(() => { const quiet = !on.checked; put((s) => ({ quiet_words: [...s.quiet_words.filter((w) => w !== id), ...(quiet ? [id] : [])] })); });
    x.onclick = guard(() => { row.classList.add('going'); put((s) => ({ words: s.words.filter((w) => w !== id) })); });
    const row = el('div', { className: 'hl-word' }, name, el('label', { className: 'hl-al' }, on), x);
    row.show = (w) => { on.checked = w.on; row.classList.remove('going'); };
    return row;
  }

  // ---- marks on the chart ----------------------------------------------------------------------------------------------------
  const M = { items: [], info: null, key: '', sym: '', until: 0, at: 0, gen: 0, failed: false, groups: [], H: 0, base: 7, open: null, pinned: false, was: false, touch: false, raf: 0,
    whole: false, from: Infinity, asked: null };   // what is still to be asked for: all of them, or those from a time on; asked: what the load on its way does
  const NEAR = 18, W = 16, HT = 13, HOLD = 2000, CARD = 300;
  const mode = () => (local.get('hlMarks', 'key') === 'chart' ? 'chart' : 'key');
  const marksOn = () => !TK_MULTI && !!S.st.heads && S.bars.length > 0 && !calSpec();
  const marksKey = () => [S.symbol, S.bars[0].t, mode(), S.replay ? 'r' : ''].join('|');
  // The bar a headline came out in, or, when that is between two sessions, the first bar that opened after it: one place
  // right of the last bar while there is none yet. null: before the first bar.
  function headBar(bars, t, kind, period) {
    const i = barIndexTo(bars, t);
    if (i < 0) return null;
    return kind === 'time' && t >= barEnd(bars, i, kind, period) ? i + 1 : i;
  }
  function firstAt(items, t) {   // of headlines by time: where those from t on begin
    let a = 0, b = items.length;
    while (a < b) { const m = (a + b) >> 1; if (items[m].t < t) a = m + 1; else b = m; }
    return a;
  }
  // Marks [x, count] by x: one closer than NEAR px to the first of a group joins it.
  function merge(marks, near = NEAR) {
    const out = [];
    for (const [x, n] of marks) { const g = out.at(-1); if (g && x - g[0] < near) g[1] += n; else out.push([x, n]); }
    return out;
  }
  // How high the middle of the row of marks is over the price pane's bottom: on its edge, under the zoom buttons and the »
  // (they float 12 px up), or just above whichever bars of buttons lie over the edge. bars: [top, bottom] of each one
  // shown; all in page px.
  function markBase(paneBottom, bars) {
    let base = 7;
    for (const [top, bottom] of [...bars].sort((a, b) => b[0] - a[0])) if (bottom > paneBottom - base - 10 && top < paneBottom - base + 10) base = paneBottom - top + 11;
    return base;
  }
  // The chart's headlines: all of them once, then only from where a message says something is new (one comes about every
  // minute, to each chart of a layout). A load that fails or is overtaken leaves what it asked for to the next one.
  const loadMarks = guard(async () => {
    if (!marksOn() || document.hidden) return;
    const key = marksKey(), sym = S.symbol, first = Math.max(0, S.bars[0].t), end = S.replay ? Math.floor(S.replay.at) + DAY : null;   // (a replay's next day is held, not drawn)
    const whole = M.whole || !!M.asked?.whole || key !== M.key || (S.replay && S.replay.at > M.until);
    const from = whole ? 0 : Math.min(M.from, M.asked?.from ?? Infinity);
    M.from = Infinity;
    if (!whole && (from === Infinity || from > M.until)) return;   // nothing new, or only after what this replay holds
    const gen = ++M.gen;
    if (M.sym !== sym) { M.items = []; M.info = null; prim.update(); }   // the last symbol's: never on this one's bars
    Object.assign(M, { key, sym, until: end ?? Infinity, at: Date.now(), failed: false, whole: false, asked: { whole, from } });
    const got = [];
    let info = null, before = {};
    try {
      for (let i = 0; i < HOLD / MOST; i++) {
        const p = new URLSearchParams({ symbol: sym, marks: mode(), start: Math.max(first, from), limit: MOST, ...(end ? { end } : {}), ...before });
        info = await api('GET', `/api/headlines?${p}`, null, { timeout: 20000 });
        if (gen !== M.gen) return;
        got.push(...info.items);
        if (!info.more || !info.items.length) break;
        before = { before_t: info.items.at(-1).t, before_id: info.items.at(-1).id };
      }
    } catch { if (gen === M.gen) M.failed = true; return; }   // asked again in half a minute
    const kept = whole || info.more ? [] : M.items.filter((h) => h.t < from);
    Object.assign(M, { items: [...kept, ...got.reverse()].slice(-HOLD), info, asked: null });   // oldest first
    prim.update();
    panelInfo();
  });
  const painter = { draw: guard((target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => draw(context, mediaSize))) };   // (an error thrown while the library paints would stop the whole chart's drawing)
  const prim = {
    p: null,
    views: [{ zOrder: () => 'top', renderer: () => (prim.p ? painter : null) }],
    attached(p) { this.p = p; },
    detached() { this.p = null; },
    paneViews() { return this.views; },
    update() { if (this.p) this.p.requestUpdate(); },
  };
  function draw(ctx, size) {
    M.groups = [];
    M.H = size.height;
    if (M.open) follow();
    if (!marksOn() || !M.items.length || M.sym !== S.symbol) return;
    const ts = chart.timeScale(), kind = isTime() ? 'time' : 'other', period = isTime() ? specSeconds(S.spec) * 1000 : 0, now = S.replay ? S.replay.at : Infinity;
    // Only those that can be in sight, with a bar to spare on each side: this runs at every tick and every move of the pointer.
    const l = ts.coordinateToLogical(-NEAR), r = ts.coordinateToLogical(size.width + NEAR), all = [];
    const first = l == null ? 0 : Math.floor(l) - 2, last = r == null ? Infinity : Math.ceil(r) + 1;
    for (let k = first > 0 ? firstAt(M.items, S.bars[Math.min(first, S.bars.length - 1)].t) : 0; k < M.items.length && M.items[k].t <= now; k++) {
      const h = M.items[k], i = headBar(S.bars, h.t, kind, period);
      if (i > last) break;
      const x = i == null ? null : ts.logicalToCoordinate(i);   // (a whole bar's place: studies.js logicalX copies the library's options each time)
      if (x != null && x > -NEAR && x < size.width + NEAR) all.push([x, h]);
    }
    let k = 0;
    for (const [x, n] of merge(all.map(([x]) => [x, 1]))) { M.groups.push({ x: Math.round(x), items: all.slice(k, k + n).map((m) => m[1]) }); k += n; }
    ctx.save();
    try {
      ctx.font = `bold 9px ${css('--font')}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      const y = Math.round(size.height - M.base);
      for (const g of M.groups) {
        const l = g.x - W / 2, t = y - 6;
        ctx.beginPath();
        (ctx.roundRect || ctx.rect).call(ctx, l + 0.5, t + 0.5, W - 1, HT - 1, 2.5);
        ctx.fillStyle = '#e0e3eb';
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = '#787b86';
        ctx.stroke();
        ctx.fillStyle = '#131722';
        if (g.items.length > 1) ctx.fillText(g.items.length > 9 ? '9+' : String(g.items.length), g.x, y + 1);
        else for (const [dy, w] of [[3, 10], [6, 10], [9, 6]]) ctx.fillRect(l + 3, t + dy, w, 1);   // a sheet of paper: three short lines
      }
    } finally { ctx.restore(); }
  }
  function hit(x, y, touch) {
    const r = touch ? 18 : 13;
    if (Math.abs(y - (M.H - M.base)) > 18) return null;
    return M.groups.filter((g) => Math.abs(g.x - x) <= r).sort((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x))[0] || null;
  }
  const busy = () => !!(S.replayPick || S.anchoring || S.placing) || drawings.state.tool !== 'select';

  // its card: pointed at, or pinned by a click or tap, then with working links
  let card = null;
  function openCard(g, pin) {
    if (!g) { closeCard(); return; }
    const kept = M.open?.items[0].id === g.items[0].id && M.pinned === pin, same = kept && M.open.items.length === g.items.length;
    M.open = g;
    M.pinned = pin;
    if (!card) { card = el('div', { id: 'hl-card' }); $('#chart-wrap').append(card); }
    if (!same) {
      const most = pin ? CARD : 8, more = g.items.length - most, rows = [];   // pinned: all of them, in a card that scrolls
      const dayOf = (t) => ax.calDay.format(t), today = dayOf(S.replay ? S.replay.at : Date.now()), days = g.items.some((h) => dayOf(h.t) !== today);
      let day = '';
      for (const h of g.items.slice(0, most)) {
        if (days && dayOf(h.t) !== day) rows.push(el('div', { className: 'hl-day', textContent: day = dayOf(h.t) }));
        const [cell, means] = timeOf(h);
        const src = el('span', { className: 'hl-m', textContent: h.also?.length ? `${h.name} · also ${h.also.join(', ')}` : h.name });
        rows.push(el('div', { className: 'hl-c' }, el('span', { className: 'hl-tm', textContent: cell, title: means }), el('div', { className: 'hl-b' }, pin ? titleEl(h) : el('span', { className: 'hl-t' }, ...titleParts(h)), src,
          h.summary ? el('div', { className: 'hl-s', textContent: h.summary }) : null)));
      }
      if (more > 0) rows.push(el('div', { className: 'hl-more', textContent: `${n1(more)} more: ${pin ? 'zoom in to see them' : 'click the mark to see all'}` }));
      if (pin) {
        const x = el('button', { type: 'button', className: 'hl-x', textContent: '✕' });
        x.setAttribute('aria-label', 'Close');
        x.onclick = guard(closeCard);
        rows.unshift(x);
      }
      const at = kept ? card.scrollTop : 0;   // one more came in: not back to the top
      card.className = pin ? 'pin' : '';
      card.replaceChildren(...rows);
      card.hidden = false;
      card.scrollTop = at;
    }
    card.hidden = false;
    placeCard();
  }
  function closeCard() { M.open = null; M.pinned = false; if (card) card.hidden = true; }
  function placeCard() {
    const c = $('#chart').getBoundingClientRect(), w = $('#chart-wrap').getBoundingClientRect(), g = M.open;
    const x = c.left - w.left + chart.priceScale('left').width() + g.x, y = c.top - w.top + ppTop() + M.H - M.base;
    card.style.maxHeight = `${Math.max(60, Math.min(y - 22, M.pinned ? 480 : Infinity))}px`;
    const cw = card.offsetWidth, ch = card.offsetHeight;
    card.style.left = `${Math.round(Math.min(Math.max(x - cw / 2, 8), Math.max(8, w.width - cw - 8)))}px`;
    card.style.top = `${Math.round(Math.max(6, y - 12 - ch))}px`;
  }
  function follow() {   // the chart was drawn again (scrolled, zoomed, a new headline): the open card stays with its mark, or goes with it
    if (M.raf) return;
    M.raf = requestAnimationFrame(guard(() => {
      M.raf = 0;
      if (!M.open) return;
      const id = M.open.items[0].id, g = M.groups.find((k) => k.items.some((h) => h.id === id));
      if (!g || g.x < 0 || g.x > ppSize().width) closeCard(); else openCard(g, M.pinned);
    }));
  }
  function onHover(p) {
    if (M.pinned || TK_MULTI || (p.point && p.sourceEvent === undefined)) return;   // (no event: a tick redrew the crosshair, or it is another chart's)
    const g = p.point && (p.paneIndex ?? 0) === pp() && !p.sourceEvent?.altKey && !busy() ? hit(p.point.x, p.point.y, false) : null;
    if (g || M.open) openCard(g, false);
    $('#chart-wrap').classList.toggle('hl-over', !!g);
  }
  function onClick(p) {
    if (TK_MULTI || M.was || busy() || p.sourceEvent?.altKey) return;   // the click was another's: an alert placed, a bar picked, a drawing
    const g = p.point && (p.paneIndex ?? 0) === pp() ? hit(p.point.x, p.point.y, M.touch) : null;
    if (g && !(M.pinned && M.open?.items[0].id === g.items[0].id)) openCard(g, true); else if (M.open) closeCard();
  }
  function base() {
    const c = $('#chart').getBoundingClientRect(), bottom = c.top + ppTop() + ppSize().height, bars = [];
    for (const q of ['#replay-bar', '#draw-bar:not(.col)']) {   // (.col: the drawing tools stand beside the chart, as in a layout's small ones)
      const r = $(q)?.getBoundingClientRect();
      if (r && r.width && r.height) bars.push([r.top, r.bottom]);
    }
    return markBase(bottom, bars);
  }
  // ---- the Studies row ----------------------------------------------------------------------------------------------------------
  let info = null;
  function buildStudy() {
    const at = ST_CAT.findIndex((x) => x.id === 'econ');
    ST_CAT.splice(at >= 0 ? at + 1 : ST_CAT.length, 0, { id: 'heads', name: 'Headlines', group: 'Price and levels', key: 'heads', panel: 'heads',
      kw: 'news marks fed tariff cpi benzinga alpaca rss feed calendar' });
    const seg = el('span', { className: 'seg' }, ...[['key', 'Key', 'Official releases for this chart, and headlines with your words'], ['chart', 'About this chart', "Every headline about the chart's symbol"]].map(([v, name, title]) => {
      const b = el('button', { type: 'button', textContent: name, title });
      b.dataset.v = v;
      b.onclick = guard(() => { local.set('hlMarks', v); panelInfo(); tick(); });
      return b;
    }));
    const set = el('button', { type: 'button', textContent: 'Settings…' });
    set.onclick = guard(() => { openSt(false); openSettings(); });
    info = el('p', { className: 'hint' });
    const p = el('div', { className: 'stp' }, el('div', { className: 'row' }, el('span', { className: 'dim', textContent: 'Show' }), seg, el('span', { className: 'grow' }), set), info);
    p.dataset.p = 'heads';
    p.seg = seg;
    info.panel = p;
    $('#st-panels').append(p);
    panelInfo();
    renderStudiesMenu();
  }
  function panelInfo() {
    if (!info) return;
    for (const b of info.panel.seg.children) { b.classList.toggle('on', b.dataset.v === mode()); b.setAttribute('aria-pressed', String(b.dataset.v === mode())); }
    const none = S.st.heads && !TK_MULTI && M.info && M.info.topic == null && M.sym === S.symbol;
    info.textContent = `A mark at the bar when a headline came out, on charts shorter than a day. Point at it or tap it to read. Key: official releases for this chart and headlines with my words.${
      none ? ` No headline words for ${S.symbol}${mode() === 'key' ? ': my words alone.' : '.'}` : ''}`;
  }

  // ---- once a second, and what app.js calls --------------------------------------------------------------------------------------
  let timer = 0, asked = 0;
  function soon() {   // at most every ASK_MS, however many messages come
    if (timer) return;
    timer = setTimeout(guard(() => { timer = 0; asked = Date.now(); load(); loadMarks(); }), Math.max(0, asked + ASK_MS - Date.now()));
  }
  function tick() {
    if (document.hidden) return;
    if (HAS_VIEW && ui.list) {
      const v = inView();
      if (v !== V.shown) { if (v) enter(); else leave(); }
      else if (v) {
        const moved = replayAt() != null && replayAt() !== V.rat && Date.now() - V.at >= ASK_MS;
        if (viewKey() !== V.key || V.stale || moved || Date.now() - V.at > (V.error ? 10e3 : 60e3)) load();
        if (V.zone !== ax.zone && V.items.length) render();
        const rat = replayAt();
        if (rat != null && rat === V.rat && ui.asof.textContent !== asofNote(rat)) status();   // the list was in before the replay's bars: the bar it names
        if (ui.chart.textContent !== symName()) chips();
      }
    }
    if (TK_MULTI) return;
    if (!marksOn()) { if (M.items.length) { Object.assign(M, { items: [], groups: [], key: '' }); closeCard(); prim.update(); } M.key = ''; return; }
    const due = M.whole || M.from < Infinity || marksKey() !== M.key || (S.replay && S.replay.at > M.until) || (M.failed && Date.now() - M.at > 30e3);
    if (due && Date.now() - M.at >= (M.sym === S.symbol && M.key ? ASK_MS : 0)) loadMarks();
    const b = base();
    if (b !== M.base) { M.base = b; prim.update(); }
  }
  function onMessage(m) {
    if (D.el && !D.el.hidden) loadSettings();
    // n: how many are new, none older than m.from; 0: the settings were changed, another list and other marks
    again(!m.n ? NOW : m.from == null ? WHOLE : 0, m.from ?? Infinity);
    if (!m.n || m.from == null) M.whole = true; else M.from = Math.min(M.from, m.from);
    if (inView() || marksOn()) soon(); else V.stale = true;
  }
  function reload() { again(WHOLE); M.whole = true; soon(); }   // connected again: nothing was heard meanwhile
  function study() { M.key = ''; M.at = 0; panelInfo(); tick(); prim.update(); }

  const style = el('style');
  style.textContent = `
.hl-switch { display: flex; align-items: center; gap: 8px; padding: 8px 10px 0; }
.hl-switch .seg { display: inline-flex; gap: 4px; }
.hl-switch .seg button { padding: 4px 12px; font-size: 12.5px; }
.hl-switch .grow, .hl-row2 .grow { flex: 1; }
.hl-switch .hl-gear { padding: 2px 7px; border-color: transparent; background: none; color: var(--fg-dim); font-size: 17px; line-height: 1.2; }
.hl-switch .hl-gear:hover { color: var(--accent-hi); }
#tab-calendar.hl > :not(.hl-switch):not(#hl-view) { display: none; }
#tab-calendar:not(.hl) > #hl-view { display: none; }
#hl-view { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.hl-find { position: relative; padding: 8px 10px 0; }
.hl-find input { width: 100%; padding-right: 32px; }
.hl-x { border: 0; background: none; padding: 2px 8px; color: var(--fg-dim); font-size: 12px; }
.hl-x:hover { color: var(--fg); }
.hl-find .hl-x { position: absolute; right: 12px; top: 8px; bottom: 0; }
.hl-chips { display: flex; align-items: center; gap: 6px; padding: 8px 10px; border-bottom: 1px solid var(--line); }
.hl-chip { flex: none; padding: 3px 9px; font-size: 12.5px; white-space: nowrap; }
.hl-chip.on, .hl-chips select.on { border-color: var(--accent); color: var(--accent-hi); background: rgba(206, 162, 54, .1); }
.hl-chip.dim { opacity: .5; }
.hl-chips select { flex: 1; min-width: 0; padding: 3px 6px; font-size: 12.5px; text-overflow: ellipsis; }
#hl-view .link, #hl-dlg .link, #hl-card .link { border: 0; background: none; padding: 0; color: var(--accent-hi); font-size: inherit; text-decoration: underline; text-underline-offset: 2px; }
.hl-keys, .hl-asof { display: flex; align-items: center; gap: 6px; padding: 6px 10px; border-bottom: 1px solid var(--line); font-size: 12px; color: var(--fg-dim); }
.hl-keys[hidden], .hl-asof[hidden] { display: none; }
.hl-keys > span { flex: 1; }
.hl-asof { color: var(--accent-hi); }
.hl-none { padding: 6px 10px; border-bottom: 1px solid var(--line); font-size: 12px; color: var(--fg-dim); }
.hl-none[hidden] { display: none; }
.hl-body { position: relative; flex: 1; min-height: 0; display: flex; }
.hl-list { flex: 1; min-width: 0; overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain; }
.hl-list.busy > * { opacity: .5; transition: opacity .1s .25s; }
.hl-list .cal-day { z-index: 1; }
.hl-pill { position: absolute; z-index: 2; top: 30px; left: 50%; transform: translateX(-50%); padding: 4px 14px; border-radius: 14px; background: var(--gold-grad); border-color: var(--accent-lo); color: #15100a; font-weight: 600; font-size: 12.5px; box-shadow: 0 4px 14px rgba(0, 0, 0, .5); }
.hl-pill[hidden] { display: none; }
.hl-row { display: grid; grid-template-columns: 42px minmax(0, 1fr); column-gap: 6px; padding: 6px 10px 7px 9px; border-left: 3px solid transparent; border-bottom: 1px solid rgba(35, 48, 52, .6); }
.hl-row.new { border-left-color: var(--accent-hi); }
.hl-tm { font: 12px/1.5 var(--num); color: var(--fg-dim); white-space: nowrap; }
.hl-tm.dim { opacity: .65; }
.hl-b { min-width: 0; }
.hl-t { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; color: var(--fg); font-size: 13px; line-height: 1.4; text-decoration: none; overflow-wrap: anywhere; }
a.hl-t:hover { text-decoration: underline; text-underline-offset: 2px; }
.hl-t mark { background: rgba(245, 208, 74, .16); color: var(--accent-hi); border-radius: 2px; }
.hl-m { display: block; margin-top: 2px; color: var(--fg-dim); font-size: 11.5px; line-height: 1.5; overflow-wrap: anywhere; }
.hl-site { display: none; }
.hl-row .hl-m { display: flex; flex-wrap: wrap; column-gap: 7px; }
.hl-tags { white-space: nowrap; }
.hl-tag { position: relative; display: inline-block; margin-right: 3px; padding: 0 5px; border: 1px solid var(--line); border-radius: 4px; background: none; color: var(--fg-dim); font: 600 10.5px/1.5 var(--num); }
button.hl-tag:hover { color: var(--accent-hi); }
.hl-tag.off { border-color: transparent; padding: 0 2px; font-weight: 400; }
.hl-s { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; margin-top: 2px; color: var(--fg-dim); font-size: 12px; line-height: 1.4; overflow-wrap: anywhere; }
.hl-empty, .hl-end { padding: 14px 12px; margin: 0; color: var(--fg-dim); font-size: 12.5px; }
.hl-older { display: block; margin: 12px auto; padding: 5px 18px; }
.hl-foot { flex: none; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none; padding: 6px 10px; color: var(--fg-dim); font-size: 11.5px; text-align: left; }
.hl-foot:hover { color: var(--fg); }
.hl-foot.bad { color: #ff9800; }
#hl-dlg:focus { outline: none; }
#hl-dlg .sheet { display: flex; flex-direction: column; width: min(600px, calc(100vw - 24px)); max-height: calc(100% - 32px); background: var(--panel); border: 1px solid var(--line); border-radius: 10px; }
#hl-dlg .sheet.wait .hl-set { opacity: .35; pointer-events: none; }
#hl-dlg .sheet-hd { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; border-bottom: 1px solid var(--line); }
#hl-dlg .hl-close { border: 0; background: none; padding: 2px 8px; color: var(--fg-dim); }
.hl-set { padding: 4px 14px 16px; overflow-y: auto; font-size: 13px; }
.hl-set h5 { margin: 18px 0 6px; font-size: 11.5px; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color: var(--accent-hi); }
.hl-set h5 span { text-transform: none; letter-spacing: 0; font-size: 13px; }
.hl-set h6 { margin: 10px 0 2px; font-size: 12px; font-weight: 600; color: var(--fg-dim); }
.hl-set .hint { margin: 4px 0 0; color: var(--fg-dim); font-size: 12px; line-height: 1.45; }
.hl-hd { display: flex; align-items: baseline; justify-content: space-between; }
.hl-hd.hl-cols, .hl-word { display: grid; grid-template-columns: minmax(0, 1fr) 40px 30px; column-gap: 6px; }
.hl-cols small { text-align: center; }
.hl-set .chk { display: inline-flex; align-items: center; gap: 7px; padding: 3px 0; cursor: pointer; }
.hl-src { display: grid; grid-template-columns: minmax(0, 190px) 10px minmax(0, 1fr) auto; align-items: center; gap: 0 8px; padding: 2px 0; }
.hl-src .hl-nm { overflow-wrap: anywhere; }
.hl-dot { width: 8px; height: 8px; border-radius: 50%; background: #5d6a6a; }
.hl-dot.ok { background: var(--up); } .hl-dot.error { background: var(--down); } .hl-dot.keys, .hl-dot.part { background: #ff9800; }
.hl-dot.off { background: none; border: 1px solid #5d6a6a; }
.hl-st, .hl-kept { color: var(--fg-dim); font-size: 12px; line-height: 1.35; }
.hl-kept { white-space: nowrap; }
.hl-st .link { text-align: left; }
.hl-slow { color: #ff9800; }
.hl-mine { grid-column: 1 / -1; display: flex; align-items: center; gap: 12px; padding: 0 0 6px 22px; font-size: 12px; }
.hl-mine select { padding: 2px 4px; }
@media (max-width: 560px) { .hl-mine { padding-top: 4px; } }
.hl-add { display: flex; gap: 6px; margin: 6px 0; }
.hl-add input { flex: 1; min-width: 0; }
.hl-said { margin: 6px 0; padding: 6px 9px; border-left: 3px solid var(--up); background: var(--panel-2); font-size: 12.5px; overflow-wrap: anywhere; }
.hl-said.bad { border-left-color: var(--down); }
.hl-said[hidden] { display: none; }
#hl-dlg .hl-away { margin: 8px 14px 0; }
.hl-fld { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; margin-top: 10px; }
.hl-fld input { flex: 1; min-width: 180px; }
.hl-keep { margin-top: 16px; }
.hl-word { align-items: center; border-bottom: 1px solid rgba(35, 48, 52, .6); }
.hl-word .hl-nm { padding: 4px 0; overflow-wrap: anywhere; }
.hl-word.going { opacity: .4; }
.hl-word .hl-al { padding: 4px 0; text-align: center; cursor: pointer; }
.hl-when { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 7px; margin: 4px 0 4px 22px; }
.hl-when span { white-space: nowrap; }
.hl-when input { padding: 3px 6px; color-scheme: dark; }
.hl-goes.bad { color: #ff9800 !important; }
.hl-set textarea, .hl-set > input { width: 100%; }
.hl-set textarea { font: inherit; line-height: 1.45; color: var(--fg); background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; resize: vertical; }
.hl-row2 { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; }
#hl-card { position: absolute; z-index: 8; width: max-content; max-width: min(380px, calc(100% - 16px)); overflow-y: auto; padding: 8px 10px; background: var(--panel); border: 1px solid #787b86; border-radius: 8px; box-shadow: 0 8px 24px rgba(0, 0, 0, .55); pointer-events: none; }
#hl-card[hidden] { display: none; }
#hl-card.pin { pointer-events: auto; border-color: var(--accent); }
#hl-card.pin > .hl-x { float: right; margin: -4px -6px 0 6px; }
.hl-c { display: grid; grid-template-columns: 40px minmax(0, 1fr); column-gap: 6px; padding: 3px 0; }
.hl-more { padding: 4px 0 1px 46px; color: var(--fg-dim); font-size: 12px; }
.hl-day { padding: 3px 0 1px; color: var(--accent-hi); font-size: 11.5px; }
#chart-wrap.hl-over #chart canvas { cursor: pointer !important; }
@media (hover: none) { .hl-site { display: inline; } }
@media (max-width: 760px), (hover: none) {
  .hl-switch .seg { flex: 1; }
  .hl-switch .grow { display: none; }
  .hl-switch .seg button { flex: 1; min-height: 40px; font-size: 14px; }
  .hl-switch .hl-gear { min-width: 44px; min-height: 40px; font-size: 20px; }
  .hl-find input { min-height: 40px; font-size: 16px; }   /* 16 px: iOS zooms the page into a smaller box */
  .hl-find .hl-x { min-width: 40px; }
  .hl-chip, .hl-chips select { min-height: 40px; padding: 4px 12px; font-size: 14px; }
  .hl-row { min-height: 44px; padding-top: 9px; padding-bottom: 10px; }
  .hl-t { font-size: 14.5px; }
  .hl-m { font-size: 12.5px; }
  .hl-row .hl-m { row-gap: 5px; }
  .hl-tag { margin-right: 6px; padding: 1px 7px; font-size: 12px; }
  button.hl-tag::after { content: ''; position: absolute; inset: -2px -4px -16px; }   /* a finger's size, the row no taller, and never over the title above it */
  .hl-s { font-size: 13px; }
  .hl-pill { min-height: 40px; padding: 0 18px; border-radius: 20px; }
  .hl-older, .hl-foot { min-height: 40px; font-size: 13px; }
  .hl-keys .hl-x, .hl-keys .link { min-height: 40px; min-width: 40px; }
  #hl-dlg .hl-close, .hl-word .hl-x { min-width: 40px; min-height: 40px; }
  .hl-hd.hl-cols, .hl-word { grid-template-columns: minmax(0, 1fr) 44px 40px; }
  .hl-word .hl-al { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 40px; }
  .hl-set .chk { min-height: 40px; }
  .hl-set input:not([type=checkbox]), .hl-set select, .hl-set textarea { min-height: 40px; font-size: 16px; }
  .hl-add button, .hl-set .link { min-height: 40px; min-width: 44px; }
  #hl-card.pin > .hl-x { min-width: 40px; min-height: 36px; }
  #hl-card.pin .hl-c { padding: 7px 0; }
}
@media (max-width: 560px) {
  .hl-src { grid-template-columns: minmax(0, 1fr) auto; }
  .hl-src .hl-dot { display: none; }
  .hl-src .hl-kept { grid-column: 2; grid-row: 1; }
  .hl-src .hl-st { grid-column: 1 / -1; padding-left: 22px; margin-top: -8px; }
  .hl-src .hl-st::before { content: ''; display: inline-block; width: 8px; height: 8px; margin-right: 6px; border-radius: 50%; background: #5d6a6a; }
  .hl-src .hl-dot.keys ~ .hl-st { display: flex; align-items: baseline; } .hl-src .hl-dot.keys ~ .hl-st::before { flex: none; }
  .hl-src .hl-dot.ok ~ .hl-st::before { background: var(--up); } .hl-src .hl-dot.error ~ .hl-st::before { background: var(--down); }
  .hl-src .hl-dot.keys ~ .hl-st::before, .hl-src .hl-dot.part ~ .hl-st::before { background: #ff9800; } .hl-src .hl-dot.off ~ .hl-st::before { background: none; border: 1px solid #5d6a6a; }
}`;
  document.head.append(style);
  if (HAS_VIEW) buildView();
  buildStudy();
  if (!TK_MULTI) {
    candles.attachPrimitive(prim);
    chart.subscribeCrosshairMove(guard(onHover));
    chart.subscribeClick(guard(onClick));
    $('#chart').addEventListener('pointerdown', guard((e) => { M.was = busy(); M.touch = e.pointerType !== 'mouse'; }), { capture: true, passive: true });   // (before the click ends what was picked)
    document.addEventListener('pointerdown', guard((e) => { if (M.pinned && !card.contains(e.target) && !$('#chart').contains(e.target)) closeCard(); }), { capture: true, passive: true });
    document.addEventListener('keydown', guard((e) => { if (e.key === 'Escape' && M.open) closeCard(); }));
  }
  document.addEventListener('visibilitychange', guard(() => { if (!document.hidden) tick(); else if (V.shown) leave(); }));
  window.addEventListener('pagehide', guard(() => { if (V.shown) leave(); }));
  setInterval(guard(tick), 1000);

  window.heads = { onMessage: guard(onMessage), reload: guard(reload), study: guard(study) };
})();
