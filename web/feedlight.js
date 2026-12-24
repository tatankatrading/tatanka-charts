'use strict';
/* The feed light: the dot at the top right follows the trades of the chart's symbol, not only the page's connection;
   when they stop in market hours the last price's tag goes grey and one short strip on the chart says since when.

   The server judges each future (server/chartsrv/feedlight.py) and tells the pages that asked ("feed", at least every
   3 s). FeedRules turns that, the page's own connection, replay and a free-data chart into the one look of the dot, with
   no page around it (server/tests/test_feedlight_web.py runs it in node). The rest draws it. app.js hands it every
   message (message) and the connection's ups and downs (link), and takes S.tagOld for the last price's tag.
   docs/CONNECTIONS.md, "The dot", says what a user sees. */

const FeedRules = (() => {
  const SAY_MS = 3000;       // the server not heard this long (awake): said; before that, "checking"
  const FRESH_MS = 120_000;  // a free-data price at most this old is "arriving"; an older one is given its time
  const TODAY_MS = 20 * 3600e3;   // a last trade older than this is of another day: its day is said, not "ago"
  const CLOCK_MS = 10_000;        // the server's clock this far ahead of NinjaTrader's PC: alerts on trades do not fire (ninjatrader.py LIVE_WINDOW_MS)
  // the dot's looks, worst last: a layout's dot shows the worst of its charts
  const RANK = ['grey', 'replay', 'slow', 'ok', 'amber', 'red'];
  const EXT = { closed: 'not trading now', eod: 'daily values', sim: 'simulated prices' };

  function ago(ms) {
    const s = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(s / 3600);
    if (h >= 24) return `${Math.floor(h / 24)} d ${h % 24} h`;
    return h ? `${h} h ${Math.floor(s / 60) % 60} min` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  }
  const when = (last, now, at) => (now - last < TODAY_MS ? at.clock(last) : at.day(last));
  // "ES stopped 09:41:07 CT, 0:38 ago"; from another day (NinjaTrader not started today) "No ES trades since Mon 15:59 CT"
  function stopped(sym, last, now, at) {
    if (!last) return `No ${sym} trades yet`;
    return now - last < TODAY_MS ? `${sym} stopped ${at.clock(last)}, ${ago(now - last)} ago` : `No ${sym} trades since ${at.day(last)}`;
  }

  // "no trades for 2:05"; when none came since the session's open (or since the server listens for it), counted from then
  const none = (last, since, now, at) => (since ? `no trades since ${at.hm(since)} (${ago(now - since)})` : `no trades for ${ago(now - last)}`);

  // x: { now (the server's clock), sym, at: { clock(ms), day(ms), hm(ms) }, strip (the setting; false: none),
  //      lost, checking (the page's connection), heard (ms since the server was last heard, awake), since (when that was),
  //      unsure (the server's part gives no answer), replay, loading,
  //      ext: null | { rt, name, bad, ts }, s: [code, feed, last trade, limit s, when] | null, feed (its name),
  //      clock (ms the server's clock is ahead of NinjaTrader's PC) }; when: the next open (closed), or since when it is silent
  // -> { dot, text (its words), strip ('' for none; what stands before " · " is enough on a narrow chart),
  //      old (the last price's tag grey), why (what the strip is about, for its ✕: 'server', the feed's id or the symbol),
  //      link (it is about the page's own connection) }
  function look(x) {
    const { sym, now, at } = x;
    const out = (dot, text, strip = '', old = !!strip, why = '') => ({ dot, text, strip: x.strip === false ? '' : strip, old, why, link: why === 'server' });
    if (x.lost && x.heard >= SAY_MS) {
      const t = `No answer from the server since ${at.clock(x.since)}`;
      return out('red', t, `${t} · trying again`, !x.replay, 'server');
    }
    if (x.lost || x.checking) return out('grey', 'Checking the connection to the server', '', false, 'server');
    if (!sym) return out('grey', 'The chart is loading');
    if (x.replay) return out('replay', 'Replay: stored bars, not the market now');
    if (x.ext) return free(x, out);
    if (x.loading) return out('grey', `${sym}: the chart is loading`);
    if (x.unsure || !x.s) return out('slow', 'Connected to the server. Whether prices arrive is not known');
    const [code, feed, last, limit, when] = x.s;
    const stop = stopped(sym, last, now, at), age = ago(now - (last || now)), dry = last ? `${sym}: ${none(last, when, now, at)}` : stop;
    switch (code) {
      case 'ok': return feed === 'ninjatrader' && x.clock >= CLOCK_MS ? out('slow', `${sym}: trades arriving (${x.feed}), but alerts on trades do not fire: ${off(x.clock)}`)
        : out('ok', `${sym}: trades arriving (${x.feed})`);
      case 'closed': return out('grey', `${sym}: the market is closed${when ? `, opens ${at.day(when)}` : ''}`);
      case 'usual': return out('grey', dry);
      case 'off': return out('grey', `${sym}: no futures feed is on`);
      case 'gone': return out('red', `${stop}: ${x.feed} is not connected`, `${stop} · ${x.feed} is not connected`, true, feed);
      case 'nodata': return out('red', `${stop}: ${x.feed} is connected but sends no prices`, `${stop} · ${x.feed} sends no prices`, true, feed);
      case 'back': return out('amber', `${stop}: ${x.feed} is back, no trade yet`, `${stop} · ${x.feed} is back, no trade yet`, true, feed);
      case 'stopped': return out('amber', stop, stop, true, feed);
      case 'quiet': return out('amber', dry, `${dry} · other markets are trading`, true, sym);
      case 'silent': return out('amber', dry, dry, true, sym);
      case 'behind': return out('amber', `${sym} trades are ${age} behind`, `${sym} trades are ${age} behind`, true, sym);
      default: return out('grey', `${sym}: checking`, '', !!last && now - last > (limit || 900) * 1000);   // start: an old price is grey before its first trade too
    }
  }
  const off = (clock) => `the server's clock is ${Math.round(clock / 1000)} s ahead of NinjaTrader's PC`;
  const clockLine = (clock, said) => (clock >= CLOCK_MS ? `${said.includes(off(clock)) ? '' : `Alerts on trades do not fire: ${off(clock)}. `}Set the clocks right (restarting Docker Desktop does).` : '');   // said: the dot's words above it
  // A free-data chart: by its source's own word, never by silence, and never a strip
  function free({ ext: e, sym, now, at }, out) {
    if (e.bad) return out('amber', `${sym}: ${e.name} is not answering`);
    if (EXT[e.rt]) return out(e.rt === 'sim' ? 'ok' : 'grey', `${sym}: ${EXT[e.rt]}`);
    const by = e.name ? ` (${e.name})` : '';
    if (e.rt === 'live' && now - e.ts <= FRESH_MS) return out('ok', `${sym}: prices arriving${by}`);
    if (e.rt === 'live' && e.ts) return out('slow', `${sym}: last price ${when(e.ts, now, at)}${by}`);
    return out('slow', `${sym}: ${e.rt === 'delayed' ? 'delayed prices' : 'prices asked for now and then'}${by}`);
  }

  // Several charts: the worst one's look, the words of every chart that is not all right
  function worst(looks) {
    if (!looks.length) return null;
    const top = looks.reduce((a, b) => (RANK.indexOf(b.dot) > RANK.indexOf(a.dot) ? b : a));
    const bad = [...new Set(looks.filter((l) => l.dot === 'amber' || l.dot === 'red').map((l) => l.text))];
    return { ...top, strip: '', old: false, why: '', link: false, text: bad.length ? bad.join('\n') : top.text };
  }

  // Connections' "Prices now": m, the server's message -> { sum (the line above), down: [a feed that is down for all of its
  // open markets, said once], rows: [{ sym, dot, words, side }] }. known false (the server does not answer, or its light): the
  // message is of before, so of each market only its last trade then
  function list(m, now, at, known = true) {
    const all = Object.entries(m?.s || {}), n = (code) => all.filter(([, x]) => x[0] === code).length, name = (f) => m.names?.[f] || f;
    const shut = n('closed'), few = n('usual'), of = all.length - shut - few - n('off');   // of: the markets that should trade now
    const sum = !all.length ? 'Prices now'
      : of || few ? `Prices now: ${[of && `${n('ok')} of ${of} arriving`, few && `${few} with few trades now`].filter(Boolean).join(' · ')}`
        : `Prices now: ${shut ? 'the markets are closed' : 'no futures feed is on'}`;
    const side = (last) => last && `last ${when(last, now, at)}`;
    if (!known && all.length) return { sum: 'Prices now: not known', down: [], rows: all.map(([sym, x]) => ({ sym, dot: 'grey', words: '', side: side(x[2]) || '' })) };
    const down = [], said = new Set();
    for (const f of new Set(all.map(([, x]) => x[1]))) {
      const own = all.map(([, x]) => x).filter((x) => x[1] === f && x[0] !== 'closed'), code = own[0]?.[0];
      if (own.length < 2 || !['gone', 'nodata'].includes(code) || own.some((x) => x[0] !== code)) continue;
      const last = Math.max(0, ...own.map((x) => x[2] || 0));
      said.add(f);
      down.push(`${name(f)} ${code === 'gone' ? 'is not connected' : 'is connected but sends no prices'}${last ? `: nothing since ${when(last, now, at)}` : ''}`);
    }
    const words = ([code, f, last, , t]) => {
      const age = ago(now - (last || now));
      switch (code) {
        case 'ok': return 'arriving';
        case 'closed': return `closed${t ? `, opens ${at.day(t)}` : ''}`;
        case 'off': return 'no futures feed is on';
        case 'start': return 'checking';
        case 'behind': return `${age} behind`;
        case 'usual': case 'quiet': case 'silent': return last ? none(last, t, now, at) : 'no trades yet';
        default: {   // stopped, gone, nodata, back
          const why = { gone: ` (${name(f)} is not connected)`, nodata: ` (${name(f)} sends no prices)`, back: `, ${name(f)} is back` }[code] || '';
          return last ? `stopped ${age} ago${why}` : `no trades yet${why}`;
        }
      }
    };
    const rows = all.map(([sym, x]) => {
      const [code, f, last, limit] = x;
      const more = limit && ['ok', 'quiet', 'silent', 'stopped'].includes(code) && `amber after ${ago(limit * 1000)}`;
      return { sym, dot: look({ now, heard: 0, sym, s: x, feed: name(f), at }).dot, words: said.has(f) && code !== 'closed' ? '' : words(x), side: [side(last), more].filter(Boolean).join(' · ') };
    });
    return { sum, down, rows };
  }

  // ...and the line under "Amber after": where the limits come from. c, GET /api/feedlight: learned, the sessions each
  // market's half hour now is known of; under need, it has the starting limits (start: s in regular hours, at other hours)
  function learned({ learned: known, need, keep, start, settings }) {
    const all = Object.entries(known), young = all.filter(([, n]) => n < need).map(([sym]) => sym), old = all.map(([, n]) => n).filter((n) => n >= need);
    if (!all.length) return '';
    if (!old.length) return `Not learned yet: amber after ${start.map((s) => ago(s * settings.times * 1000)).join(' in regular hours, ')} at other hours. It learns each day after the close.`;
    const own = `each market's own at this half hour, from ${Math.min(...old)} or more of its last ${keep} sessions.`;
    return young.length ? `Not learned yet: ${young.join(', ')}. The others: ${own}` : `Usual quiet spells: ${own}`;
  }
  return { look, worst, ago, stopped, list, learned, clockLine };
})();

if (typeof document !== 'undefined') window.feedLight = (() => {
  const LOST = 8, DROP = 15, WAKE = 4;   // seconds awake without a word: lost, the connection given up, given up after a wake
  const STALE = 10, AGAIN = 30;          // ...without its own message while others come: whether prices arrive is not known; asked again every
  const DROP_MAX = 60, JOIN = 10;        // DROP twice as long after each time in vain, to this; a connection that never opens
  const GREY = '#454d50';                // the last price's tag: darker than any study's own grey tag (#808080)
  const F = {
    msg: null, now: null,                // the server's last message; the dot's look
    off: 0,                              // the server's clock less this device's
    heard: Date.now(), awake: Date.now(), ticked: Date.now(),
    up: false, checking: true, lost: false,   // the socket is open; not known yet whether it lives; it does not
    miss: 0, waited: 0,                  // seconds without any message, without the light's own
    met: false, beat: false, beats: 0,   // on this connection: a message came; the server's part has answered; how often since
    pieces: [],                          // a long message on its way
    n: 0, want: 0, asked: 0,             // a question asked after a wake: its number, and how long ago (s)
    joining: 0, drop: DROP,
    dim: false, open: false,             // a row is dimmed; Connections is open
    ask: false, cfg: null,               // its settings: to be asked for; the last answer
  };
  // What the strip was put away for (✕), until that is well again. A layout: once for all its charts
  const own = new Set(), hid = () => (TK_CELL !== null && window.parent.feedLight?.hid) || own;
  const at = {
    clock: (ms) => `${ax.clock.format(ms)} ${ax.short}`,
    hm: (ms) => `${ax.hm.format(ms)} ${ax.short}`,
    day: (ms) => `${(Math.abs(Date.now() - ms) < 6 * 86400e3 ? ax.wkHm : ax.md).format(ms)} ${ax.short}`,
  };
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const HIDE = 'Hide until prices are back';
  const say = el('button', { type: 'button', className: 'w' }), shut = el('button', { type: 'button', className: 'x', textContent: '✕', title: HIDE });
  shut.setAttribute('aria-label', HIDE);
  const strip = el('div', { id: 'feed-strip', hidden: true }, say, shut);
  const live = el('span', { className: 'sr-only', id: 'feed-say' });
  live.setAttribute('role', 'status');
  say.onclick = () => { const w = TK_CELL !== null ? window.parent : window; w.cnOpen(); w.feedLight?.show(); };
  shut.onclick = () => { if (F.now?.why) hid().add(F.now.why); draw(); };
  $('#chart-wrap').append(strip, live);
  $('#conn').className = 'dot fl-grey';   // nothing known yet

  // A free-data chart's source: how current its price is, and whether it fails by its own word. A formula: as good as its worst part
  function extOf() {
    const formula = wlIsFormula(S.symbol), q = symQuote(S.symbol);
    const parts = formula ? wlTokens(S.symbol).map((t) => S.quotes[wlKey(t, S.instruments)]) : [q];
    const src = q?.src && q.src !== 'formula' ? q.src : S.ext.source === 'formula' ? '' : S.ext.source || '';
    const bad = (formula ? parts.map((p) => p?.src) : [src]).find((x) => F.msg?.bad?.includes(x));
    const rt = extSeries() ? 'eod' : parts.length && parts.every((p) => p?.rt === 'live') ? 'live' : parts.find((p) => p?.rt && p.rt !== 'live')?.rt || '';
    return { rt, ts: Math.min(...parts.map((p) => p?.ts || 0)), name: WL_SRC[bad || src] || F.msg?.names?.[bad || src] || bad || src, bad: !!bad };
  }
  function here() {
    const t = Date.now(), s = F.msg?.s?.[S.symbol];
    return FeedRules.look({ now: t + F.off, sym: S.symbol, at, strip: F.msg?.strip,
      lost: F.lost || !F.up, checking: F.checking, heard: t - Math.max(F.heard, F.awake), since: F.heard + F.off,
      unsure: unsure(), replay: !!S.replay, loading: !S.ext && !!S.liveWait,
      ext: S.ext ? extOf() : null, s, feed: s ? F.msg.names?.[s[1]] || s[1] : '', clock: F.msg?.clock });
  }
  const unsure = () => !F.beat || F.waited >= STALE;   // its last message says nothing of now

  function draw() {
    let l = here();
    if (TK_MULTI && !l.link) {   // the page around several charts: the worst of them (each shows its own strip)
      const all = [...document.querySelectorAll('#grid iframe')].map((f) => { try { return f.contentWindow.feedLight?.now(); } catch { return null; } }).filter(Boolean);
      if (all.length) l = FeedRules.worst(all);
    }
    const was = F.now, ill = (x) => x?.dot === 'red' || x?.dot === 'amber';
    F.now = l;
    if (was?.dot !== l.dot) {
      $('#conn').className = `dot fl-${l.dot}`;
      document.body.classList.toggle('fl-bad', ill(l));
      document.body.dataset.fl = l.dot;
    }
    if (was?.text !== l.text) {
      $('#conn-btn').title = `${l.text}\nClick for Connections: data feeds, keys, alert channels`;
      $('#conn-btn').setAttribute('aria-label', `${l.text.replace(/\n/g, '. ')}. Click for Connections: data feeds, keys, alert channels`);
    }
    strip.hidden = !l.strip || hid().has(l.why);
    if (!strip.hidden) { strip.className = l.dot; place(l.strip); }
    if (was?.dot !== l.dot) live.textContent = strip.hidden ? (ill(was) && !ill(l) ? l.text : '') : l.strip;   // read out once, not every second
    const tag = l.old ? GREY : '';
    if (tag !== (S.tagOld || '')) {   // the last price's tag, its line, the countdown under it, the header's price
      S.tagOld = tag;
      document.body.classList.toggle('fl-old', !!tag);
      priceLineLayout();
      countdown.update();
    }
    rows();
    const open = !$('#cn-dlg').hidden;
    if (open && !F.open) { F.ask = true; box.open ||= ill(l); }   // opened: the settings asked for; with something wrong, the list open
    if (open) panel(l);
    F.open = open;
  }

  // Top right, left of the price axis: all of it when it ends clear of the legend's lines, else the part that matters. On a narrow
  // chart (as placeAmtDash: a phone, a small chart of a layout) that part, under the legend and the AMT table or its tab: both are
  // tapped. On a wide one under the AMT table only while that is folded: its title row is then all there is to open it by.
  // Under the toolbar of a selected drawing wherever that meets it.
  function place(words) {
    const short = words.split(' · ')[0], narrow = chart.timeScale().width() < 520;
    const over = $('#overlay'), dash = $('#amt-dash'), bar = $('#draw-edit'), end = (e) => e.offsetTop + e.offsetHeight, box = (e) => e.getBoundingClientRect();
    strip.style.setProperty('--axis', `${chart.priceScale('right').width()}px`);
    say.textContent = narrow ? short : words;
    say.title = `${words}\nClick for Connections`;
    let under = 0;
    if (narrow) under = Math.max(end(over), !dash.hidden && dash.offsetTop < end(over) + 20 ? end(dash) : 0);
    else if (!dash.hidden && !dash.querySelector('.rows').children.length && dash.offsetTop < ppTop() + 40 && dash.offsetLeft + dash.offsetWidth > strip.offsetLeft) under = end(dash);
    const stand = () => { const top = under || narrow ? `${Math.min(under + 6, ppTop() + ppSize().height / 2)}px` : ''; if (strip.style.top !== top) strip.style.top = top; };
    stand();
    const wrap = box($('#chart-wrap'));
    let me = box(strip);
    if (!bar.hidden) {
      const b = box(bar);
      if (b.left < me.right && b.right > me.left && b.top < me.bottom && b.bottom > me.top) { under = b.bottom - wrap.top; stand(); me = box(strip); }
    }
    if (narrow) return;
    const beside = [...document.querySelectorAll('#legend, #legend-st .lg-row')].map(box)
      .filter((r) => r.width && r.top < me.bottom && r.bottom > wrap.top);
    if (me.left < Math.max(0, ...beside.map((r) => r.right)) + 8) say.textContent = short;
  }

  // The watchlist's prices that no longer come, of a feed that is gone or a future that stopped: dimmed, and "Live" in the
  // panel below them says Stopped (watchlist.js writes it again with the next quote).
  function rows() {
    const m = F.msg, all = F.lost && F.now?.dot === 'red', gone = new Set(m?.bad || []), stop = {};
    for (const [k, x] of Object.entries(m?.s || {})) {
      if (x[0] === 'gone' || x[0] === 'nodata') gone.add(x[1]);
      if (['stopped', 'back', 'behind'].includes(x[0])) stop[`${k}1!`] = x[1];
    }
    const any = all || gone.size > 0 || Object.keys(stop).length > 0;
    if (!any && !F.dim) return;
    F.dim = any;
    const down = (e) => { const k = wlKey(e.textContent, S.instruments), q = S.quotes[k]; return !!q && (all || gone.has(q.src) || stop[k] === q.src); };
    document.querySelectorAll('.wl-row').forEach((r) => r.classList.toggle('fl-old', down(r.querySelector('.tk'))));
    const d = $('#wl-detail'), tk = d?.querySelector('.wd-sym'), meta = d?.querySelector('.wd-meta');
    if (!tk || !meta) return;
    const off = down(tk), words = meta.textContent.replace(/^(Live|Stopped)\b/, off ? 'Stopped' : 'Live');
    d.classList.toggle('fl-old', off);
    if (meta.textContent !== words) meta.textContent = words;
  }

  // ---- the connection to the server ----------------------------------------------------------------------------------
  function message(m) {   // every message of the socket, before app.js looks at it
    F.miss = 0;
    F.met = true;
    if (!F.want) F.heard = Date.now();   // (asked after a wake: what comes before the answer may be from before the sleep)
    if (m.type === 'hello') { Object.assign(F, { up: true, beat: false, waited: 0, want: 0 }); send({ op: 'feed' }); return; }
    if (m.type === 'piece') piece(m);
    if (m.type === 'feed') { state(m); return; }
    if (F.lost) { F.lost = false; draw(); }
  }
  // A long message (a chart's history) comes in pieces (feedlight.py pieces), so that a weak line is heard all the while; whole,
  // it goes to app.js as any other: before the next message, and an error in there is its own.
  function piece(m) {
    if (m.i === 0) F.pieces = [];
    if (F.pieces.push(m.s) < m.of) return;
    const whole = F.pieces.join('');
    F.pieces = [];
    queueMicrotask(() => onMessage(JSON.parse(whole)));
  }
  function state(m) {
    if (F.want && m.n !== F.want) return;   // a beat held back while the device slept says nothing of now: the answer comes after it
    const off = m.now - Date.now();   // the largest: a delay only makes it smaller. 2 s smaller: a clock was set, here or there
    F.off = F.beat && off > F.off - 2000 ? Math.max(F.off, off) : off;
    F.beats = F.beat ? F.beats + 1 : 0;
    Object.assign(F, { msg: m, heard: Date.now(), checking: false, lost: false, waited: 0, want: 0, beat: true });
    if (F.beats === 100) F.drop = DROP;   // five good minutes
    const h = hid();
    if (h.size) {   // the strip put away for the server, a feed, a market: until that one is well again
      const all = Object.entries(m.s), ill = new Set(all.filter(([, x]) => ['gone', 'nodata', 'stopped', 'back'].includes(x[0])).map(([, x]) => x[1]));
      h.delete('server');
      for (const [sym, x] of all) if (x[0] === 'ok') { h.delete(sym); if (!ill.has(x[1])) h.delete(x[1]); }
    }
    draw();
  }
  function link(ok) {   // the socket opened, or closed (app.js setConn)
    Object.assign(F, { up: ok, miss: 0, waited: 0, want: 0, joining: 0, checking: ok, lost: !ok, met: false, beat: false, pieces: [] });
    draw();
  }
  // Shown again after a sleep, or on another network: the socket may be dead and say it is open. Asked: 4 s to answer.
  function wake() {
    F.awake = Date.now();
    F.waited = F.joining = 0;
    if (S.ws?.readyState === 3 && !loginShown) { S.retry = 0; connect(); return; }   // closed, its next try seconds off: now
    if (S.ws?.readyState !== 1) return;
    Object.assign(F, { miss: 0, asked: 0, want: F.met ? F.n += 1 : 0 });   // (just opened: its hello is still on its way)
    if (Date.now() - F.heard > LOST * 1000) F.checking = true;
    send(F.want ? { op: 'feed', n: F.want } : { op: 'feed' });
    draw();
  }
  function drop() {   // as if the browser had said it closed: the page connects again at once (app.js connect)
    const ws = S.ws, closed = ws?.onclose;
    if (!closed) return;
    ws.onclose = null;
    try { ws.close(); } catch { /* gone */ }
    if (F.want) F.awake = Date.now();   // after a wake: the new connection has its 3 s before anything is called lost
    closed.call(ws, { code: 1006 });
  }
  function second() {
    const t = Date.now(), slept = t - F.ticked > 4000;
    if (t < F.ticked) { F.heard = Math.min(F.heard, t); F.awake = Math.min(F.awake, t); }   // this device's clock was set back
    F.ticked = t;
    if (document.visibilityState !== 'visible') return;   // a phone's frozen page is no fault: nothing counted, nothing said
    if (slept) wake();
    else if (S.ws?.readyState === 1) {
      F.miss += 1; F.waited += 1;
      if (F.want) {
        F.asked += 1;
        if (F.asked >= WAKE && F.miss >= 2 && !F.pieces.length) drop();   // (the answer comes after a long message on its way)
        else if (F.asked >= WAKE + 2) Object.assign(F, { want: 0, checking: false, waited: STALE });   // others come, its answer does not: the connection lives, the states are from before the sleep
      } else if (F.miss >= F.drop) { F.drop = Math.min(DROP_MAX, F.drop * 2); drop(); }   // (also without a beat yet: it can die right after its hello)
      else if (F.miss >= LOST) F.lost = true;
      if (F.waited >= STALE) {   // connected, and its part gives no answer: said (unsure), and asked again: that starts looks that ended
        F.checking = false;
        if ((F.waited - STALE) % AGAIN === 0) send({ op: 'feed' });
      }
    } else if (S.ws?.readyState === 0 && (F.joining += 1) >= JOIN) { F.joining = 0; drop(); }   // a phone's connection tried on a network that went
    draw();
  }
  setInterval(second, 1000);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') { F.ticked = Date.now(); wake(); } });
  window.addEventListener('pageshow', (e) => { if (e.persisted) wake(); });
  window.addEventListener('online', wake);

  // ---- Connections: the dot's words, each future now, and the two choices -------------------------------------------------
  const first = el('div', { className: 'fl-say' }, el('span', { className: 'dot' }), el('span', { className: 'w' }));   // (a finger has no tooltip)
  const sum = el('summary'), down = el('div', { className: 'fl-down' }), table = el('div', { className: 'fl-rows' });
  const clock = el('small', { className: 'fl-clock' }), set = el('div', { className: 'fl-set' });
  const box = el('details', {}, sum, down, table, set), lists = $('#cn-list'), body = el('div', { id: 'cn-scroll' });
  lists.before(body);   // the box and the lists scroll together: beside them it would leave the lists no room on a small screen
  body.append(el('div', { id: 'feed-now' }, first, clock, box), lists);
  function panel(l) {
    const known = !unsure() && F.up && !F.lost && !F.checking, p = FeedRules.list(F.msg, Date.now() + F.off, at, known);
    first.firstChild.className = `dot fl-${l.dot}`;
    lists.classList.toggle('fl-old', F.lost || !F.up);   // the cards' dots are of the last answer too
    first.lastChild.textContent = l.text;
    clock.textContent = known ? FeedRules.clockLine(F.msg.clock, l.text) : '';
    sum.textContent = p.sum;
    down.textContent = p.down.join('\n');
    table.replaceChildren(...p.rows.map((r) => el('div', { className: 'fl-row' }, el('span', { className: `dot fl-${r.dot}` }), el('b', { textContent: r.sym }),
      el('span', { className: 'w', textContent: r.words }), el('small', { textContent: r.side }))));
    if (!F.ask) return;
    F.ask = false;
    api('GET', '/api/feedlight').then((d) => { F.cfg = d; choices(); }).catch(() => {});   // (none: the rows alone, until Connections is opened again)
  }
  // The two choices: made once and then only set, so that they keep the keyboard's focus
  const on = el('input', { type: 'checkbox', onchange: () => save({ strip: on.checked }) }), times = el('select', { onchange: () => save({ times: Number(times.value) }) }), from = el('small');
  let saves = 0;
  async function save(v) {
    const n = saves += 1;
    try { const now = await api('PUT', '/api/feedlight', v); if (n === saves) F.cfg.settings = now; } catch (e) { toast(e.message); }
    if (n === saves) choices();   // (changed again meanwhile: the last one's answer)
  }
  function choices() {
    const c = F.cfg.settings;
    if (!set.firstChild) {
      times.append(...F.cfg.choices.map((x) => el('option', { value: x, textContent: x === 1 ? 'the usual quiet spell' : `${x} times the usual` })));
      set.append(el('label', { className: 'chk' }, on, ' Strip on the chart when prices stop'), el('label', {}, 'Amber after ', times), from);
    }
    on.checked = c.strip;
    times.value = c.times;
    from.textContent = FeedRules.learned(F.cfg);
  }

  if (S.ws?.readyState === 1) { link(true); send({ op: 'feed' }); }   // connected before this file came: the hello was not heard here
  $('#conn-btn').addEventListener('click', () => draw());   // (after app.js's own, which opened Connections: its words at once)
  return { message, link, now: () => F.now, show: () => { box.open = true; draw(); }, hid: own, state: F };
})();
if (typeof module !== 'undefined') module.exports = FeedRules;
