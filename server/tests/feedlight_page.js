// The feed light in Chrome through Playwright, for test_feedlight_page.py: a server on CHART_FEED=ninjatrader and an add-on of
// this test's own on its socket. Its trades and quotes stop, one market falls silent, the add-on goes and comes back, the server
// hangs, a tablet and a layout sleep on dead connections, a phone reconnects over a line of 9 kbit/s; what the dot, the strip, the
// grey tag, the watchlist, the phone and a layout of two say of it. What needs no other page's step runs beside it. The server's clock is moved to a weekday's 10:30 CT (the test's sitecustomize); the add-on's and the pages' with it.
// Logs one JSON line of what each step saw ({ skip } when Playwright or its Chrome isn't there); pictures go to shots, if given.
//     node feedlight_page.js <port> <NinjaTrader port> <server pid> <ms the clock is moved> [shots]
'use strict';
const net = require('net');
const [port, nt, pid, shift, OUT] = process.argv.slice(2).map((v, i) => (i < 4 ? Number(v) : v));
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/`, out = { errors: [], took: {}, began: {} }, sleep = (ms) => new Promise((r) => setTimeout(r, ms)), clock = () => Date.now() + shift;

// ---- the add-on: trades of `on` five times a second, quotes of `quoted` once, its beat every 5 s ------------------------------
const PX = { ES: 7400, NQ: 27900, CL: 84, GC: 3615, MES: 7400, MNQ: 27900 }, STEP = { CL: 0.01, GC: 0.1 }, ALL = Object.keys(PX);
const A = { on: new Set(ALL), quoted: new Set(ALL), sock: null };
const join = () => { const c = net.connect(nt, '127.0.0.1', () => { A.sock = c; c.write(`HELLO||27\n${ALL.map((k) => `C|${k}|${k} 03-27\n`).join('')}H|${clock()}\n`); }); c.on('error', () => {}); c.on('data', () => {}); c.on('close', () => { A.sock = null; }); };
const leave = () => { A.sock?.destroy(); A.sock = null; };
const silent = () => { A.on.clear(); A.quoted.clear(); }, sending = () => { ALL.forEach((k) => { A.on.add(k); A.quoted.add(k); }); };
let tick = 0;
const feed = setInterval(() => {
  tick += 1;
  if (!A.sock) return;
  for (const k of A.on) { PX[k] += (Math.random() < 0.5 ? -1 : 1) * (STEP[k] || 0.25); A.sock.write(`T|${k}|${clock()}|${PX[k].toFixed(2)}|${1 + tick % 5}|1\n`); }
  if (tick % 5 === 0) for (const k of A.quoted) A.sock.write(`Q|${k}|${PX[k].toFixed(2)}|${(PX[k] * 1.002).toFixed(2)}|1000\n`);
  if (tick % 25 === 0) A.sock.write(`H|${clock()}\n`);
}, 200);

// ---- a weak line: a proxy before the server whose sockets (/ws) get kbps kbit/s, all of them together, once slow --------------------
const line = { kbps: 0, freeAt: 0, sockets: 0 };
const proxy = net.createServer((a) => {
  const b = net.connect(port, '127.0.0.1'), end = () => { a.destroy(); b.destroy(); };
  let ws = null;
  a.on('data', (d) => { if (ws === null) { ws = d.toString('latin1').startsWith('GET /ws'); line.sockets += ws; } b.write(d); });
  b.on('data', (d) => {
    if (!ws || !line.kbps) { a.write(d); return; }
    b.pause();
    const step = (i) => { if (i >= d.length) { b.resume(); return; } const now = Date.now(), part = d.subarray(i, i + 600); line.freeAt = Math.max(line.freeAt, now) + part.length * 8 / line.kbps; setTimeout(() => { a.write(part); step(i + 600); }, line.freeAt - now); };
    step(0);
  });
  for (const x of [a, b]) { x.on('close', end); x.on('error', end); }
});

// ---- what a page shows ----------------------------------------------------------------------------------------------------------
const state = (f) => f.evaluate(() => {
  const s = $('#feed-strip'), d = $('#wl-detail'), dim = getComputedStyle(document.documentElement).getPropertyValue('--fg-dim').trim(), probe = document.body.appendChild(document.createElement('i'));
  probe.style.color = dim;
  const grey = getComputedStyle(probe).color; probe.remove();
  const row = (t) => [...document.querySelectorAll('.wl-row')].filter((r) => r.querySelector('.tk').textContent === t).map((r) => getComputedStyle(r.querySelector('.last')).color === grey);
  return { dot: $('#conn').className.replace('dot ', ''), title: $('#conn-btn').title.split('\n').slice(0, -1).join('\n'), label: $('#conn-btn').getAttribute('aria-label'), strip: s.hidden ? '' : s.querySelector('.w').textContent, color: s.className,
    why: feedLight.now()?.why, tag: S.tagOld || '', header: getComputedStyle($('#q-last')).color === grey, rows: { ES: row('ES1!'), NQ: row('NQ1!'), SPY: row('SPY') },
    detail: { dim: d.classList.contains('fl-old') && getComputedStyle(d.querySelector('.wd-last') || d).color === grey, of: d.querySelector('.wd-sym')?.textContent, says: (d.querySelector('.wd-meta')?.textContent || '').split(' · ')[0] } };
});
// The colors on the price axis at the last price: its tag and the countdown under it, out of the library's own picture of the chart
const tag = (f) => f.evaluate(() => {
  const c = chart.takeScreenshot(), k = c.width / $('#chart').clientWidth, w = chart.priceScale('right').width(), y = ppTop() + candles.priceToCoordinate(S.lastBar.c), rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join();
  const share = (Y) => { const d = c.getContext('2d').getImageData(Math.round(c.width - (w - 6) * k), Math.round((Y - 3) * k), Math.round((w - 12) * k), Math.round(6 * k)).data, n = {}; for (let i = 0; i < d.length; i += 4) { const x = `${d[i]},${d[i + 1]},${d[i + 2]}`; n[x] = (n[x] || 0) + 4 / d.length; } return n; };
  const name = (n) => (n[rgb('#454d50')] > 0.3 ? 'grey' : [C.up, C.down, C.doji].some((h) => n[rgb(h)] > 0.3) ? 'as it is' : JSON.stringify(Object.entries(n).sort((a, b) => b[1] - a[1]).slice(0, 2)));
  return [name(share(y)), name(share(y + 18))];
});
// Where the strip stands, and whether each thing that is tapped gets a tap at its middle
const place = (f) => f.evaluate(() => {
  const r = (e) => { const b = e?.getBoundingClientRect(); return b?.width ? [b.left, b.top, b.right, b.bottom].map((v) => Math.round(v * 10) / 10) : null; };
  const at = (e, x = 0.5, y = 0.5) => { const b = e.getBoundingClientRect(), t = document.elementFromPoint(b.left + b.width * x, b.top + b.height * y); return !!t && (t === e || e.contains(t)); };
  const q = (s) => document.querySelector(s), x = q('#feed-strip .x'), xs = r(x), tall = (Y) => document.elementFromPoint((xs[0] + xs[2]) / 2, Y) === x;
  let top = xs && xs[1], end = xs && xs[3];
  if (xs) { while (top > xs[1] - 12 && tall(top - 1)) top -= 1; while (end < xs[3] + 12 && tall(end)) end += 1; }
  const dash = q('#amt-dash'), hd = dash.querySelector('.hd');
  return { wrap: r(q('#chart-wrap')), axis: chart.priceScale('right').width(), strip: r(q('#feed-strip')), x: xs, touch: xs && [xs[2] - xs[0], end - top], free: { x: !!xs && at(x), w: !!xs && at(q('#feed-strip .w')) },
    words: q('#feed-strip .w').textContent, legend: Math.max(0, ...[...document.querySelectorAll('#legend, #legend-st .lg-row')].map(r).filter((b) => b && xs && b[1] < r(q('#feed-strip'))[3]).map((b) => b[2])),
    amt: { box: r(dash), pill: dash.classList.contains('pill'), rows: dash.querySelector('.rows').children.length, free: !dash.hidden && [0.1, 0.5, 0.9].map((k) => at(hd, k)) }, fold: q('.lg-fold')?.offsetWidth ? at(q('.lg-fold')) : null };
});

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  let step = 'start';
  const t0 = Date.now(), next = (s) => { step = s; out.began[s] = Math.round((Date.now() - t0) / 100) / 10; };   // (began: the seconds each step started at)
  const shot = async (p, name) => { if (OUT) await p.screenshot({ path: `${OUT}/feedlight_${name}.png` }); };
  try {
    join();
    const socks = [];   // the tablet's and the layout's sockets: one can go dead without a word
    async function open(name, w, h, touch, { layout, wakes, base = BASE } = {}) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: touch, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
      await ctx.addInitScript((off) => { const D = Date; window.Date = class extends D { constructor(...a) { if (a.length) super(...a); else super(D.now() + off); } static now() { return D.now() + off; } }; }, shift);
      await ctx.addInitScript(() => { localStorage.setItem('wsAuto', '0'); });   // (each device its own page: no word of the others' changes)
      if (layout) await ctx.addInitScript(() => { localStorage.setItem('layout', '2'); if (!localStorage.getItem('c1.sym')) { localStorage.setItem('c1.sym', 'NQ'); localStorage.setItem('c1.seeded', '1'); } });
      if (wakes) {
        await ctx.routeWebSocket(/\/ws$/, (ws) => {
          const s = { name, dead: false, closed: false }, server = ws.connectToServer();
          socks.push(s);
          server.onMessage((m) => { if (!s.dead) ws.send(m); });
          ws.onMessage((m) => { if (!s.dead) server.send(m); });
          ws.onClose(() => { s.closed = true; server.close(); });
          server.onClose(() => { s.closed = true; if (!s.dead) ws.close(); });
        });
      }
      const p = await ctx.newPage();
      p.on('pageerror', (e) => out.errors.push(`${name}: ${step}: ${e.message}`));
      await p.goto(base);
      return p;
    }
    const cells = (p) => p.frames().filter((f) => f !== p.mainFrame() && f.url().startsWith(BASE));
    // a page's dot, seen every 50 ms: until(p, 'fl-red') gives the seconds from `from` (now) until it is that
    const until = async (p, dot, ms = 30000, from = Date.now()) => { try { await p.waitForFunction((d) => document.querySelector('#conn').className === `dot ${d}`, dot, { timeout: ms, polling: 50 }); } catch { throw new Error(`${step}: ${dot} never came: ${JSON.stringify(await state(p))}`); } return (Date.now() - from) / 1000; };
    const every = (dot, ms, from) => Promise.all(Object.values(P).map((p) => until(p, dot, ms, from)));

    next('open');
    await new Promise((r) => { proxy.listen(0, '127.0.0.1', r); });
    const P = {}, [pc, phone, ipad, lay, far] = await Promise.all([open('pc', 2000, 1590, false), open('phone', 390, 844, true), open('ipad', 1024, 1366, true, { wakes: true }), open('layout', 1600, 900, false, { layout: true, wakes: true }),
      open('far', 390, 844, true, { base: `http://127.0.0.1:${proxy.address().port}/` })]);
    Object.assign(P, { pc, phone, ipad });
    await every('fl-ok', 40000); await until(lay, 'fl-ok', 40000);
    for (const f of cells(lay)) await f.waitForFunction(() => S.bars?.length > 50 && feedLight.now()?.dot === 'ok', null, { timeout: 30000 });
    await Promise.all(Object.values(P).map((p) => p.waitForFunction(() => S.bars?.length > 50 && !!S.lastBar, null, { timeout: 30000 })));
    // a price of a free source beside NinjaTrader's (made up)
    const spy = (p) => p.evaluate(() => onMessage({ type: 'quotes', quotes: [{ s: 'SPY', last: 739.12, prev: 741, chg: -1.88, pct: -0.25, ts: Date.now() - 1200e3, rt: 'live', src: 'alpaca' }] }));
    await spy(P.pc);
    await P.pc.evaluate(() => { [...document.querySelectorAll('.wl-row')].find((r) => r.querySelector('.tk').textContent === 'ES1!')?.click(); });
    await sleep(1200);
    out.ok = { pc: await state(P.pc), phone: await state(P.phone), tag: await tag(P.pc), layout: await state(lay) };
    await shot(P.pc, 'ok');

    // The phone far away reconnects over its weak line: what its dot is until the chart's bars are there, and on how many sockets
    const slow = (async () => {
      await far.waitForFunction(() => S.bars?.length > 50 && !S.liveWait && feedLight.state.beat, null, { timeout: 30000 });
      line.kbps = 9;
      const had = line.sockets, from = Date.now(), seen = await far.evaluate((ms) => new Promise((done) => {
        const dots = [], end = (got) => { applyHistory = was; done({ dots, got }); }, was = applyHistory, look = () => { const d = $('#conn').className.replace('dot fl-', ''); if (d !== dots.at(-1)) dots.push(d); };
        setInterval(look, 50); setTimeout(() => end(false), ms);
        applyHistory = (m) => { look(); was(m); end(true); };
        S.ws.close();
      }), 60000);
      out.slow = { ...seen, took: (Date.now() - from) / 1000, sockets: line.sockets - had };
      line.kbps = 0;
      await far.close();
    })().catch((e) => { out.slow = { error: e.message }; });
    // A sleep: each frame hidden, every socket of the page dead without a word; woken `ms` later at the soonest
    const see = (f, v) => f.evaluate((x) => { window.__v = x; if (!window.__patched) { window.__patched = 1; Object.defineProperty(document, 'visibilityState', { get: () => window.__v }); } document.dispatchEvent(new Event('visibilitychange')); }, v);
    out.wake = {};
    async function asleep(name, p, frames) {
      const mine = () => socks.filter((s) => s.name === name);
      for (const f of frames) await see(f, 'hidden');
      const dead = mine().filter((s) => !s.closed), had = mine().length, from = Date.now();
      dead.forEach((s) => { s.dead = true; });
      return async (ms) => {   // woken: grey at once, then what the dot is with the first answer over the new connection
        await sleep(from + ms - Date.now());
        const w = out.wake[name] = { dead: dead.length, whileHidden: mine().length - had }, t = Date.now();
        await Promise.all(frames.map((f) => see(f, 'visible')));
        await sleep(250);
        w.first = (await state(p)).dot;
        await p.waitForFunction(() => !['fl-grey', 'fl-slow'].includes($('#conn').className.replace('dot ', '')), null, { timeout: 30000, polling: 50 });
        w.took = (Date.now() - t) / 1000;
        await sleep(1500);
        Object.assign(w, { opened: mine().length - had, after: await Promise.all(frames.slice(-2).map(async (f) => (await state(f)).dot)) });
      };
    }

    next('no prices');   // NinjaTrader's data connection lost, its add-on alive
    const wakeLay = asleep('layout', lay, [lay.mainFrame(), ...cells(lay)]);
    silent();
    let t = Date.now();
    out.took.nodata = await every('fl-red', 30000, t);
    const layWoken = wakeLay.then((wake) => wake(9500));
    await sleep(1300);
    out.nodata = { pc: await state(P.pc), phone: await state(P.phone), ipad: await state(P.ipad), tag: await tag(P.pc), phoneTag: await tag(P.phone), at: { pc: await place(P.pc), phone: await place(P.phone), ipad: await place(P.ipad) } };
    await Promise.all(Object.entries(P).map(([n, p]) => shot(p, `stopped_${n}`)));
    // the strip's words, or the dot, open Connections: the list open, the dot's sentence first
    const conns = (p) => p.evaluate(() => ({ shown: !$('#cn-dlg').hidden, open: $('#feed-now details').open, first: $('.fl-say').textContent, dot: $('.fl-say .dot').className, sum: $('#feed-now summary').textContent, down: $('.fl-down').textContent, clock: $('.fl-clock').textContent,
      rows: [...document.querySelectorAll('.fl-row')].map((r) => [r.querySelector('.dot').className.replace('dot fl-', ''), ...[...r.children].slice(1).map((e) => e.textContent)].join('|')), set: $('.fl-set').textContent, wide: $('#cn-dlg .sheet').scrollWidth - $('#cn-dlg .sheet').clientWidth,
      card: (() => { const c = $('#cn-list .cn-card[data-id="ninjatrader"]'); return [c.querySelector('.cn-dot').className.replace('cn-dot ', ''), c.querySelector('.cn-status').textContent]; })() }));
    const opened = async (p) => { await p.waitForFunction(() => $('.fl-set').textContent && $('#cn-list .cn-card[data-id="ninjatrader"]'), null, { timeout: 8000 }); await sleep(300); return conns(p); };
    // ...each thing in it within reach on a small screen, with n futures: scrolled to, it takes the tap
    const reach = (p, n) => p.evaluate((many) => {
      const F = feedLight.state, was = F.msg, all = Object.entries(was.s), on = (e) => { e.scrollIntoView({ block: 'nearest' }); const b = e.getBoundingClientRect(), t = document.elementFromPoint(b.left + Math.min(20, b.width / 2), b.top + b.height / 2); return !!t && (t === e || e.contains(t)); };
      F.msg = { ...was, s: Object.fromEntries(Array.from({ length: many }, (_, i) => (all[i] ? all[i] : [`X${i}`, all[0][1]]))) }; feedLight.show();
      const got = { rows: document.querySelectorAll('.fl-row').length, last: on([...document.querySelectorAll('.fl-row')].at(-1)), select: on($('.fl-set select')), lists: [...document.querySelectorAll('#cn-list .cn-sec > summary')].map(on), first: on($('.fl-say .w')) };
      const list = $('#cn-scroll') || $('#cn-list'); list.scrollTop = 1e5; const at = list.scrollTop; cnRender(cn.list); got.kept = at > 0 && list.scrollTop === at;   // the lists drawn again: it stays where it was
      F.msg = was; feedLight.show(); list.scrollTop = 0;
      return got;
    }, n);

    async function onThePC() {
      const p = P.pc, xy = out.nodata.at.pc.x;   // the axis' "+" beside the strip, its ✕ still gets the click, and it stays away on another tab and back
      await p.mouse.move(900, (xy[1] + xy[3]) / 2); await p.mouse.move(905, (xy[1] + xy[3]) / 2); await sleep(300);
      out.plus = await p.evaluate(() => { const b = $('#feed-strip .x').getBoundingClientRect(); return { shown: !$('#ax-plus').hidden, at: [0.15, 0.5, 0.85].map((k) => document.elementFromPoint(b.left + b.width * k, (b.top + b.bottom) / 2) === $('#feed-strip .x')) }; });
      await p.click('#conn-btn'); out.conns = await opened(p); await shot(p, 'connections_stopped');
      await p.evaluate(() => { cnClose(); }); out.nodata.later = (await state(p)).strip;
      await p.click('#feed-strip .x'); await sleep(200);
      out.away = [(await state(p)).strip];
      await p.evaluate(() => { setSymbol('SPY'); }); await p.waitForFunction(() => S.ext && S.symbol === 'SPY', null, { timeout: 8000 }); await sleep(600); await spy(p); await sleep(1200);
      out.spy = await state(p);
      await p.click('#conn-btn'); await sleep(500); out.spyFirst = await conns(p); await p.evaluate(() => { cnClose(); });
      await p.evaluate(() => { setSymbol('ES'); }); await p.waitForFunction(() => S.symbol === 'ES' && S.bars?.length > 50 && !S.liveWait, null, { timeout: 20000 }); await sleep(1300);
      const s = await state(p); out.away.push(s.strip, s.dot, s.tag);
    }
    async function onThePhone() {   // the strip up, the AMT tab and the legend's button take the tap; with each of them open the other is still free
      const p = P.phone, tap = async (q) => { await p.tap(q); await sleep(1300); return { at: await place(p), legend: await p.evaluate(() => !$('#overlay').classList.contains('folded') && document.querySelectorAll('#legend-st .lg-row').length) }; };
      out.phone = {};
      out.phone.amt = await tap('#amt-dash'); await shot(p, 'stopped_phone_table');
      out.phone.folded = (await tap('#amt-dash')).at.amt.rows;
      out.phone.fold = await tap('.lg-fold'); await p.tap('.lg-fold'); await sleep(300);
      // ...the other pages have no header: the Chart button carries the mark
      const chartMark = () => p.evaluate(() => { const c = getComputedStyle($('.tabs .pg-chart'), '::after'), top = $('#top'); return { mark: c.content !== 'none' && c.content !== 'normal' ? c.backgroundColor : '', header: top.offsetHeight > 0 }; });
      await p.evaluate(() => document.querySelector('.tabs button[data-tab="watch"]').click()); await sleep(600);
      out.phone.mark = await chartMark(); await shot(p, 'stopped_phone_watchlist');
      await p.evaluate(() => document.querySelector('.tabs .pg-chart').click()); await sleep(600);
      await p.tap('#feed-strip .w'); out.phone.conns = await opened(p); await shot(p, 'connections_phone');
      out.reach = [await reach(p, 14)];
      await p.setViewportSize({ width: 844, height: 390 }); await sleep(400);
      out.reach.push(await reach(p, 6)); await shot(p, 'connections_phone_turned');
      await p.setViewportSize({ width: 390, height: 844 }); await p.evaluate(() => { cnClose(); });
    }
    async function onTheTablet() {   // a drawing made and selected: its toolbar comes where the strip stands
      const p = P.ipad, b = await p.evaluate(() => { const r = $('#chart').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }), xy = (x, y) => [b[0] + b[2] * x, b[1] + b[3] * y];
      await p.evaluate(() => { document.querySelector('#draw-bar [data-tool=trend]').click(); });
      await p.touchscreen.tap(...xy(0.25, 0.45)); await sleep(300); await p.touchscreen.tap(...xy(0.5, 0.6)); await sleep(400);
      if (await p.evaluate(() => $('#draw-edit').hidden)) await p.touchscreen.tap(...xy(0.375, 0.525));
      await p.waitForFunction(() => !$('#draw-edit').hidden, null, { timeout: 5000 }); await sleep(1300);
      const bar = () => p.evaluate(() => { const e = $('#draw-edit'), r = e.getBoundingClientRect(); return e.hidden ? null : [r.left, r.top, r.right, r.bottom].map(Math.round); });
      out.toolbar = [{ bar: await bar(), at: await place(p) }]; await shot(p, 'toolbar_ipad');
      await p.keyboard.press('Escape'); await sleep(1300);
      out.toolbar.push({ bar: await bar(), at: await place(p) });
    }
    await Promise.all([onThePC(), onThePhone(), onTheTablet(), layWoken]);

    next('prices again');
    await P.pc.evaluate(() => { [...document.querySelectorAll('.wl-row')].find((r) => r.querySelector('.tk').textContent === 'ES1!')?.click(); });
    sending(); t = Date.now();
    out.took.ok = await every('fl-ok', 15000, t); await until(lay, 'fl-ok', 15000);
    await sleep(1300);
    out.again = { pc: await state(P.pc), tag: await tag(P.pc), phone: await state(P.phone) };

    next('the add-on gone');
    leave(); t = Date.now();
    out.took.gone = await every('fl-red', 20000, t);
    await until(lay, 'fl-red', 20000, t);
    await sleep(1200);
    out.gone = { pc: await state(P.pc), tag: await tag(P.pc) };
    const both = async () => ({ page: await state(lay), cells: await Promise.all(cells(lay).map(state)) });
    out.layGone = await both(); await shot(lay, 'layout');
    // the AMT table in a chart of the layout folded: its title row gets the click along its width
    out.layFold = await Promise.all(cells(lay).map(async (f) => {
      await f.evaluate(() => { const d = $('#amt-dash'), r = d.querySelector('.rows').children; if (r.length) r[r.length - 1].click(); });
      await sleep(1300);
      return place(f);
    }));
    await cells(lay)[0].click('#amt-dash .hd'); await sleep(200);   // a real click there opens it, a row folds it again
    out.layOpened = await cells(lay)[0].evaluate(() => { const r = $('#amt-dash .rows').children, n = r.length; r[n - 1]?.click(); return n; });
    await cells(lay)[0].click('#feed-strip .x'); await sleep(1300);
    out.layAway = await both();
    // back, and its trades 2 s later: the strip stays and says so
    silent(); join(); t = Date.now();
    out.took.back = await until(P.pc, 'fl-amber', 10000, t);
    await sleep(2000);
    out.back = { pc: await state(P.pc), tag: await tag(P.pc), layout: await both() }; await shot(P.pc, 'back');
    sending(); t = Date.now();
    out.took.ok2 = await until(P.pc, 'fl-ok', 10000, t);

    next('one market quiet');   // ES alone, the others trade; its limit is learned from the seeded silences: 15 s
    await sleep(500); await until(lay, 'fl-ok', 10000);
    const wakeIpad = asleep('ipad', P.ipad, [P.ipad.mainFrame()]);
    A.on.delete('ES'); t = Date.now();
    out.took.quiet = await until(P.pc, 'fl-amber', 40000, t);
    await sleep(1200);
    out.quiet = { pc: await state(P.pc), layout: await both(), phone: await place(P.phone) };
    await shot(P.pc, 'quiet'); await shot(P.phone, 'quiet_phone'); await shot(lay, 'layout_quiet');

    next('the settings');
    const ipadWoken = wakeIpad.then((wake) => wake(9500));
    await P.pc.click('#conn-btn'); out.quietConns = await opened(P.pc); await shot(P.pc, 'connections');
    // the two choices, by the keyboard: they reach every page, and each keeps the focus for the next key
    const focus = () => P.pc.evaluate(() => ({ INPUT: 'strip', SELECT: 'times' }[document.activeElement.tagName] || document.activeElement.tagName));
    await P.pc.focus('.fl-set input'); await P.pc.keyboard.press('Space'); await P.phone.waitForFunction(() => $('#feed-strip').hidden && S.tagOld, null, { timeout: 5000 });
    out.stripOff = await state(P.phone); out.focus = [await focus()];
    await P.pc.keyboard.press('Space'); await P.phone.waitForFunction(() => !$('#feed-strip').hidden, null, { timeout: 5000 }); out.focus.push(await focus());
    await P.pc.focus('.fl-set select'); await P.pc.keyboard.press('ArrowDown'); await sleep(300); await P.pc.keyboard.press('ArrowDown');
    await until(P.pc, 'fl-ok', 6000); out.times4 = await P.pc.evaluate(() => $('.fl-set select').value); out.focus.push(await focus());   // 60 s now
    await P.pc.keyboard.press('Home'); await until(P.pc, 'fl-amber', 6000);
    await P.pc.evaluate(() => { cnClose(); });

    next('replay');
    A.on.add('ES'); await until(P.pc, 'fl-ok', 15000);
    await P.pc.click('#replay-btn'); await P.pc.click('#rp-go'); await until(P.pc, 'fl-replay', 15000); await sleep(1300);
    out.replay = { pc: await state(P.pc) }; await shot(P.pc, 'replay');
    await P.pc.evaluate(() => { replayExit(); });
    next('the weak line and the tablet');   // begun long before: what is left of them
    await Promise.all([ipadWoken, slow]);

    next('the server hangs');
    process.kill(pid, 'SIGSTOP'); t = Date.now();
    try {
      out.took.server = await every('fl-red', 30000, t);
      await sleep(400);
      out.server = { pc: await state(P.pc), phone: await place(P.phone), phoneSays: await state(P.phone) }; await shot(P.phone, 'server_phone'); await shot(P.pc, 'server_pc');
    } finally { process.kill(pid, 'SIGCONT'); }
    await every('fl-ok', 30000);
    await sleep(300);
    out.serverBack = await state(P.pc);
  } catch (e) { out.error = `${step}: ${e.stack || e.message}`; }
  clearInterval(feed); leave(); proxy.close();
  await browser.close();
  console.log(JSON.stringify(out));
  process.exit(0);
})();
