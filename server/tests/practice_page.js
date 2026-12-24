// Practice trading in the page itself, in Chrome through Playwright, for test_practice_page.py: the page of practice_server.py
// (port). With a mouse at 1400 x 860 the whole of it: the scripted morning, dragging, other timeframes, playing, the close,
// going back, leaving and resuming, the keys, sessions, results and settings. Then its look at 1900 x 900 and by touch at
// 1180 x 820, 820 x 1180 and 390 x 844. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't
// there). With a shots folder, a picture of each state goes there.
//     node practice_page.js <port> [shots folder] [walk: pc, look or both]
'use strict';
const [port, SHOTS, WALK = 'both'] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}`;
const out = { errors: [] };
const D = (d, h, m = 0) => Date.UTC(2026, 11, d, h + 6, m);   // a December day's Central time

// What the page shows of practice trading now.
const seen = () => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const R = (e) => { const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom }; };
  const bar = $('#pt-bar'), P = Practice.state, on = !!bar && vis(bar), rb = $('#replay-bar');
  const parts = on ? [...bar.querySelectorAll('button, input[type=text], .pt-tag, #pt-pos, #pt-run, .pt-gold')].filter(vis) : [];
  const text = (id) => { const e = $(id); return e && vis(e) ? e.innerText.replace(/\s+/g, ' ').trim() : null; };
  return { on, bar: on ? R(bar) : null, after: bar?.previousElementSibling?.id || bar?.previousElementSibling?.tagName, chart: R($('#chart-wrap')), vw: innerWidth, vh: innerHeight, wide: document.documentElement.scrollWidth,
    pos: text('#pt-pos'), run: text('#pt-run'), chip: text('#pt-seen') || (text('#pt-pos') || '').match(/Seen|Today/)?.[0] || null, risk: text('#pt-risk'), own: [text('#pt-own-stop'), text('#pt-own-target')], session: text('#pt-session'), real: text('#pt-real'),
    badge: text('#rp-badge'), edge: getComputedStyle($('#chart-wrap'), '::after').borderTopColor, ring: $('#rp-step').classList.contains('pt-ring'), when: $('#rp-when').textContent,
    replay: vis(rb) ? R(rb) : null, replayParts: vis(rb) ? [...rb.querySelectorAll('button, select, input, b')].filter(vis).map(R) : [],
    small: vis(rb) ? [...rb.querySelectorAll('button, select')].filter(vis).filter((e) => { const r = e.getBoundingClientRect(); return r.height < 39.5 || r.width < 39.5; }).map((e) => e.id) : [], pane: ppSize(),
    parts: parts.map((e) => ({ k: e.id || e.className || e.textContent, text: e.tagName === 'INPUT' ? '' : e.innerText, tag: e.tagName, ...R(e) })),
    book: P.run?.books[S.symbol] || null, clock: P.run?.clock ?? null, at: S.replay?.at ?? null, id: P.run?.id ?? null, ended: P.run?.ended ?? null, net: P.run?.net ?? null, n: P.run?.ntrades ?? null, nseen: P.run?.nseen ?? null,
    fills: P.fills.map((f) => [f.name, f.side * f.qty, f.price, f.mark]), toast: $('#toast').hidden ? null : $('#toast').textContent, toastAt: R($('#toast')) };
};

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }

  async function device(name, width, height, touch) {
    const ctx = await browser.newContext({ viewport: { width, height }, hasTouch: touch, isMobile: touch, timezoneId: 'America/Chicago' });
    await ctx.addInitScript(() => { window.__opened = localStorage.getItem('wsOpened'); });
    const p = await ctx.newPage(), acts = [];
    p.on('pageerror', (e) => out.errors.push(`${name}: ${e.message}`));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) out.errors.push(`${name}: ${m.text()}`); });
    p.on('request', (r) => { if (r.url().endsWith('/api/practice/act')) acts.push(r.postDataJSON()); });
    const load = async () => {
      await p.goto(`${BASE}/?symbol=ES`);   // settled: the workspace is in and no reload of layout.js is on its way
      await p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && localStorage.getItem('wsId') && localStorage.getItem('wsOpened') === window.__opened, null, { timeout: 90000 });
    };
    await load();
    let n = 0;
    const L = {
      p, acts, load, name,
      shot: async (what) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}_${String(++n).padStart(2, '0')}_${what}.png` }); },
      calm: async () => { await p.waitForFunction(() => Practice.state.acts === 0 && !S.replay?.busy && !S.replay?.loading, null, { timeout: 30000 }); await p.waitForTimeout(80); },
      see: () => p.evaluate(seen),
      go: async (at) => { await p.evaluate((a) => { replayStart(a); }, at); await p.waitForFunction((a) => document.querySelector('#pt-ask') || (S.replay && S.replay.at >= a - 1 && !S.replay.loading && !S.replay.busy), at, { timeout: 30000 }); if (!await p.$('#pt-ask')) await L.calm(); },
      spec: async (s) => { await p.evaluate((x) => { setSpec(x); }, s); await p.waitForFunction((x) => S.spec === x && S.loadedKey === viewKey() && !S.replay?.loading, s, { timeout: 30000 }); await L.calm(); },
      step: async (k = 1) => { for (let i = 0; i < k; i++) { await p.click('#rp-step'); await L.calm(); } },
      prices: (from, to) => p.evaluate(([a, b]) => { PS().applyOptions({ autoScale: false }); psSetRange({ from: a, to: b }); }, [from, to]).then(() => p.waitForTimeout(150)),
      // where a price is on the chart, in the page; a label, an X or a chip's middle
      y: (price) => p.evaluate((v) => $('#chart').getBoundingClientRect().top + ppTop() + candles.priceToCoordinate(v), price),
      box: (kind, key) => p.evaluate(([k, q]) => { const b = Practice.boxes().find((x) => x.kind === k && x.key === q), c = $('#chart').getBoundingClientRect(); return b && { x: c.left + b.x + b.w / 2, y: c.top + ppTop() + b.y + b.h / 2 }; }, [kind, key]),
      menuAt: async (x, y) => { await p.mouse.click(x, y, { button: 'right' }); await p.waitForSelector('#ctx:not([hidden])'); return p.$$eval('#ctx button', (bs) => bs.map((b) => b.textContent).filter((t) => t.startsWith('Practice'))); },
      pick: async (text) => { await p.click(`#ctx button:has-text("${text}")`); await L.calm(); },
      bracket: async (qty, stop, target) => {
        await p.fill('#pt-qty', String(qty)); await p.press('#pt-qty', 'Enter');
        for (const [k, v] of [['stop', stop], ['target', target]]) {
          if (v) { await p.fill(`#pt-${k}`, String(v)); await p.press(`#pt-${k}`, 'Enter'); } else await p.uncheck(`#pt-${k}-on`);
        }
      },
      question: () => p.evaluate(() => { const d = document.querySelector('#pt-ask'); return d && { title: d.querySelector('b').textContent, text: d.querySelector('p').textContent, buttons: [...d.querySelectorAll('button')].map((b) => b.textContent), focus: document.activeElement.textContent }; }),
      answer: async (text) => { await p.waitForTimeout(430); await p.click(`#pt-ask button:has-text("${text}")`); await p.waitForTimeout(60); },
      api: (path) => p.evaluate((u) => fetch(u).then((r) => r.json()), path),
      // the real fills' words on the chart (their part of a paint, on a canvas that only counts)
      real: () => p.evaluate(() => { const t = [], c = new Proxy({}, { get: (o, k) => (k === 'measureText' ? () => ({ width: 9 }) : k === 'fillText' ? (x) => t.push(x) : () => {}), set: () => true }); drawFills(c); return t; }),
      closed: async () => { await p.waitForTimeout(50); await ctx.close(); },
    };
    return L;
  }

  // ---- everything, with a mouse ----------------------------------------------------------------------------------------------------
  async function pc() {
    const o = out.pc = {}, L = await device('pc', 1400, 860, false), { p } = L;
    await L.spec('1m');
    // the pick row: Random day and its days
    await p.click('#replay-btn');
    await p.waitForSelector('.pt-split:not([hidden])');
    await p.waitForFunction(() => Practice.state.days?.any != null);
    await p.click('.pt-split .menu-btn');
    o.days = await p.$$eval('#ctx button', (bs) => bs.map((b) => b.textContent));
    await L.shot('pick');
    await p.click('.pt-split .menu-btn');
    // the scripted morning, by hand
    await p.fill('#rp-date', '2026-12-10T08:30');
    await p.click('#rp-go');
    await p.waitForFunction(() => S.replay && !S.replay.loading && S.fills.length === 2);
    await L.calm();
    o.realBefore = await L.real();
    if (!await p.isVisible('#pt-bar')) { await p.click('#rp-practice'); await L.calm(); }
    o.flat = await L.see();
    o.realOn = await L.real();
    await L.shot('flat');
    await L.bracket(2, 4, 8);
    await p.click('.pt-buy'); await L.calm();
    o.waiting = await L.see();
    await L.shot('waiting');
    await L.step();
    o.long = await L.see();
    o.server = await L.api(`/api/practice/runs/${o.long.id}`);
    await L.prices(6889, 6912);
    await L.shot('long');
    await p.fill('#pt-qty', '1'); await p.press('#pt-qty', 'Enter');
    await p.click('#pt-own-target'); o.ownMenu = await p.$$eval('#ctx button', (bs) => bs.map((b) => b.textContent)); await p.keyboard.press('Escape');
    const mx = (await L.see()).chart.l + 500;
    o.menuAbove = await L.menuAt(mx, await L.y(6908));
    await L.shot('menu');
    await L.pick('Sell limit 1 @ 6908.00');
    await L.step(2);
    o.scaled = await L.see();
    await p.click('#pt-act button:has-text("Break-even")'); await L.calm();
    o.even = await L.see();
    await L.shot('exit_order');
    await L.step(2);
    await L.bracket(1, 4, 0);
    o.menuBelow = await L.menuAt(mx, await L.y(6893.5));
    await L.pick('Sell stop 1 @ 6893.50');
    await L.shot('entry_order');
    await L.step(3);
    o.morning = await L.see();
    await L.shot('morning');
    o.results = await L.api('/api/practice/results?session=1');
    // the results and the settings
    await p.click('#pt-session'); await p.click('#ctx button:has-text("Results")'); await p.waitForSelector('#pt-results .pt-list');
    o.resultsText = await p.$eval('#pt-results', (e) => e.innerText);
    await L.shot('results');
    await p.keyboard.press('Escape');
    await p.click('#pt-bar [aria-label="Practice settings"]'); await p.waitForSelector('#pt-settings input');
    o.settingsText = await p.$eval('#pt-settings', (e) => e.innerText);
    await L.shot('settings');
    await p.keyboard.press('Escape');
    o.closed = await p.$$eval('.pt-dlg', (x) => x.length);

    // dragging: the stop, Escape, off the chart, + Target
    await p.click('.pt-buy'); await L.step();
    const start = await L.see();
    const drag = async (kind, key, price, how = '') => {
      const b = await L.box(kind, key), own = kind === 'label' && (await L.see()).book[key], y = own ? b.y + await L.y(price) - await L.y(own) : await L.y(price);   // a label from its own price, wherever it stands
      await p.mouse.move(b.x, b.y); await p.mouse.down(); await p.mouse.move(b.x + 30, (b.y + y) / 2, { steps: 3 }); await p.mouse.move(b.x + 60, y, { steps: 3 });
      if (how === 'look') await L.shot('dragging');
      if (how === 'escape') await p.keyboard.press('Escape');
      if (how === 'off') await p.mouse.move((await L.see()).chart.r - 20, y, { steps: 4 });
      await p.mouse.up(); await L.calm();
      return L.see();
    };
    o.dragFrom = start.book;
    o.dragged = (await drag('label', 'stop', 6891, 'look')).book;
    o.escaped = (await drag('label', 'stop', 6893.5, 'escape')).book;
    o.off = (await drag('label', 'stop', 6893.5, 'off')).book;
    o.target = (await drag('chip', 'target', 6911)).book;
    o.wrong = await drag('label', 'target', 6890);   // a target under the last price: refused, and the line goes back
    o.scroll = await p.evaluate(() => chart.options().handleScroll.pressedMouseMove);   // the chart pans again
    // another timeframe, regular hours only: the same run, the same trade
    await L.spec('5m'); o.five = await L.see();
    await p.click('#rth-btn'); await p.waitForFunction(() => S.rth && S.loadedKey === viewKey()); await L.calm(); o.rth = await L.see();
    await L.shot('5m_rth');
    await p.click('#rth-btn'); await p.waitForFunction(() => !S.rth && S.loadedKey === viewKey()); await L.spec('1m'); o.back = await L.see();
    // the keys; Alt+S and Alt+Shift+S are not orders
    let k = L.acts.length;
    await p.mouse.click(mx, 300);
    await p.keyboard.press('Alt+Shift+KeyS'); await p.keyboard.press('Alt+KeyS'); await p.waitForTimeout(400);
    await p.keyboard.press('Escape'); await p.evaluate(() => { for (const d of document.querySelectorAll('.modal:not([hidden])')) d.hidden = true; });
    o.altKeys = L.acts.slice(k).filter((a) => a.op !== 'advance');
    await p.keyboard.press('Shift+KeyX'); await L.calm(); await L.step(); o.shiftX = await L.see();
    k = L.acts.length;
    await p.keyboard.press('Shift+KeyS'); await L.calm(); await L.step(); await p.keyboard.press('Shift+KeyX'); await L.calm(); await L.step();
    o.keyed = L.acts.slice(k).filter((a) => a.op !== 'advance').map((a) => [a.op, a.side ?? null]);
    // Space after Buy plays, and buys nothing more; ten bars a second, every step answered
    await L.bracket(1, 0, 0);
    await p.selectOption('#rp-speed', '10');
    k = L.acts.length;
    const from = await L.see();
    await p.click('.pt-buy'); await p.keyboard.press('Space');
    await p.waitForTimeout(1500);
    o.playing = await p.evaluate(() => S.replay.playing);
    await L.shot('playing');
    await p.keyboard.press('Space'); await L.calm();
    o.played = { from: from.at, see: await L.see(), ops: L.acts.slice(k).map((a) => [a.op, a.at]) };
    // ahead to the close, and its question
    await L.go(D(10, 15, 57));
    o.ahead = await L.question();
    await L.shot('ahead');
    await L.answer('Jump ahead'); await p.waitForFunction((a) => S.replay.at === a && !S.replay.loading, D(10, 15, 57)); await L.calm();
    await L.step(2);
    await p.click('#rp-step'); await p.waitForSelector('#pt-ask');
    o.close = await L.question();
    await L.shot('close');
    await L.answer('Close at'); await L.calm();
    o.closedAt = await L.see();
    // an order in the hour the market is shut, then going back
    await p.click('.pt-buy'); await L.calm(); o.shut = await L.see();
    await L.step(); o.opened = await L.see();
    await L.go(D(10, 9, 30)); o.goBack = await L.question();
    await L.shot('back');
    await L.answer('Stay'); o.stayed = await L.see();
    await L.go(D(10, 9, 30)); await L.answer('Close and go back');
    await p.waitForFunction((a) => S.replay.at === a && !S.replay.loading, D(10, 9, 30)); await L.calm(); await p.waitForTimeout(200);
    o.went = await L.see(); o.endFill = (await L.api(`/api/practice/runs/${o.opened.id}`)).fills.at(-1);
    await p.click('.pt-buy'); await L.step(); await p.click('#pt-act button:has-text("Close")'); await L.calm(); await L.step();
    o.seen = await L.see();
    await L.shot('seen');
    // a session of its own; leave with a trade open, load the page again, resume
    await p.click('#pt-session'); await p.click('#ctx button:has-text("New session")'); await p.fill('#ask-in', 'Opening <b>drives</b>'); await p.click('#ask-ok'); await p.waitForFunction(() => /Opening/.test($('#pt-session').textContent)); await L.calm();
    await p.click('.pt-sell'); await L.step(); o.before = await L.see();
    await p.click('#pt-session'); await L.shot('sessions'); o.sessions = await p.$$eval('#ctx button', (bs) => bs.map((b) => b.textContent)); await p.keyboard.press('Escape');
    await p.click('#rp-exit'); await p.waitForTimeout(400); o.left = await L.see(); o.leftToast = await p.$eval('#toast', (e) => e.textContent);
    await L.load();
    await p.click('#replay-btn'); await p.waitForSelector('.pt-resume:not([hidden])'); o.resume = await p.$eval('.pt-resume', (e) => e.textContent);
    await L.shot('resume');
    await p.click('.pt-resume'); await p.waitForFunction(() => S.replay && !S.replay.loading && S.replay.idx > 0 && Practice.state.run); await L.calm(); o.resumed = await L.see();
    await L.shot('resumed');
    // closed; Practice off: the real fills are back
    await p.click('#pt-act button:has-text("Close")'); await L.calm(); await L.step(); o.done = await L.see(); o.realLate = await L.real();
    await p.click('#rp-practice'); o.offBar = await L.see(); o.realOff = await L.real();
    await L.shot('off');
    await p.click('#rp-exit'); await p.waitForTimeout(300); o.exit = await L.see();
    o.fills = (await L.api(`/api/fills?start=0&end=${D(20, 0)}`)).fills.length;
    await L.closed();
  }

  // ---- how it looks and works at each size ---------------------------------------------------------------------------------------------
  async function look(name, width, height, touch) {
    const o = out[name] = {}, L = await device(name, width, height, touch), { p } = L, cdp = touch ? await p.context().newCDPSession(p) : null;
    const tap = async (sel) => { if (touch) await p.tap(sel); else await p.click(sel); };
    const finger = async (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y, id: 1 }] });
    const row = async () => p.evaluate(() => { const b = $('#replay-bar').getBoundingClientRect(); return { l: b.left, r: b.right, parts: [...document.querySelectorAll('#replay-bar button, #replay-bar input, #replay-bar .pt-split')].filter((e) => e.offsetParent).map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.height]; }) }; });
    await L.spec('1m');
    await p.evaluate(() => $('#replay-btn').click());
    await p.waitForSelector('.pt-split:not([hidden])');
    o.pick = await row();
    await L.shot('pick');
    await L.go(D(10, 10, 0));
    if (!await p.isVisible('#pt-bar')) { await p.evaluate(() => $('#rp-practice').click()); await L.calm(); }
    await p.waitForTimeout(250);
    // off and on again: the study's note goes with the chart's foot at once (its top is 64 px above it), not over the bar till the next second
    o.foot = await p.evaluate(async () => {
      const press = async () => { $('#rp-practice').click(); for (let i = 0; i < 3; i++) await new Promise((f) => requestAnimationFrame(f)); };
      await press(); layoutControls(); await press();
      return $('#amt-warn').offsetTop - ppTop() - ppSize().height;
    });
    await L.calm();
    o.flat = await L.see();
    await L.shot('flat');
    await L.bracket(2, 5, 0);
    await tap('.pt-buy'); await L.calm(); o.waiting = await L.see();
    await L.shot('waiting');
    await L.step(); await p.waitForTimeout(150); o.long = await L.see();
    await p.evaluate(() => { const c = S.bars.at(-1).c; PS().applyOptions({ autoScale: false }); psSetRange({ from: c - 14, to: c + 14 }); }); await p.waitForTimeout(200);
    await L.shot('long');
    if (touch) {
      // a finger drags the stop; one held still opens the chart's menu, which stays open
      const b = await L.box('label', 'stop'), stop = o.long.book.stop, to = b.y + await L.y(stop - 3) - await L.y(stop);
      await finger('touchStart', b.x, b.y); for (let i = 1; i <= 6; i++) { await finger('touchMove', b.x + 4 * i, b.y + (to - b.y) * i / 6); await p.waitForTimeout(16); }
      await finger('touchEnd'); await L.calm();
      o.dragged = [stop, (await L.see()).book.stop];
      const x = o.long.chart.l + (o.long.chart.r - o.long.chart.l) * 0.55, y = await L.y(o.long.book.avg + 8);   // clear of the labels
      await finger('touchStart', x, y); await p.waitForTimeout(560); await finger('touchEnd'); await p.waitForTimeout(350);
      o.menu = await p.$$eval('#ctx:not([hidden]) button', (bs) => bs.map((e) => e.textContent).filter((t) => t.startsWith('Practice')));
      await L.shot('menu');
      await p.evaluate(() => closeCtx());
      const s = await L.box('label', 'pos'); await finger('touchStart', s.x, s.y); await finger('touchEnd'); await p.waitForTimeout(200);
      o.posMenu = await p.$$eval('#ctx:not([hidden]) button', (bs) => bs.map((e) => e.textContent));
      await p.evaluate(() => closeCtx());
    }
    if (width <= 760) {
      await tap('.pt-more'); o.more = await p.$$eval('#ctx:not([hidden]) button', (bs) => bs.map((e) => e.textContent)); await L.shot('more'); await p.evaluate(() => closeCtx());
    }
    await L.go(D(10, 9, 0)); await p.waitForSelector('#pt-ask'); await p.waitForTimeout(100);
    o.ask = await p.evaluate(() => { const r = document.querySelector('.pt-sheet').getBoundingClientRect(); return { l: r.left, r: r.right, b: r.bottom, vh: innerHeight, h: [...document.querySelectorAll('#pt-ask button')].map((b) => b.getBoundingClientRect().height) }; });
    await L.shot('ask');
    await L.answer('Close and go back'); await p.waitForFunction((a) => S.replay.at === a && !S.replay.loading, D(10, 9, 0)); await L.calm(); await p.waitForTimeout(200);
    o.seen = await L.see();
    await tap('.pt-sell'); await L.step(); o.seenLong = await L.see();
    await L.shot('seen');
    await p.evaluate(() => { const m = document.querySelector('#pt-session'), e = m && m.offsetParent ? m : document.querySelector('.pt-more'); e.click(); }); await p.click('#ctx button:has-text("Results")'); await p.waitForSelector('#pt-results .pt-list');
    o.results = await p.evaluate(() => { const r = document.querySelector('#pt-results .pt-sheet').getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, wide: document.querySelector('#pt-results .pt-bd').scrollWidth <= document.querySelector('#pt-results .pt-bd').clientWidth }; });
    await L.shot('results');
    await p.keyboard.press('Escape');
    await tap('#pt-act button:has-text("Close")'); await L.calm(); await L.step(); o.closed = await L.see();
    if (name === 'ipad_wide') {   // turned upright, then a narrow split view: the bar goes to its other place and back
      o.places = [];
      for (const [w, h] of [[820, 1180], [390, 844], [1180, 820]]) { await p.setViewportSize({ width: w, height: h }); await p.waitForTimeout(300); const s = await L.see(); o.places.push([s.after, s.on, s.wide - s.vw]); }
    }
    await p.evaluate(() => { replayExit(); });
    await p.waitForTimeout(300);
    await L.closed();
  }

  // A phone on its side, a chart of a 2 x 2 layout on a small screen: one row, one line, and the candles left to see.
  async function low(name, width, height, touch) {
    const o = out[name] = {}, L = await device(name, width, height, touch), { p } = L, tap = async (sel) => { if (touch) await p.tap(sel); else await p.click(sel); };
    await L.spec('1m');
    await L.go(D(10, 10, 0));
    if (!await p.isVisible('#pt-bar')) { await p.evaluate(() => $('#rp-practice').click()); await L.calm(); }
    if (await p.$('#pt-ask')) { await L.answer('Close it there'); await L.calm(); }
    await p.waitForTimeout(250); o.flat = await L.see(); await L.shot('flat');
    await tap('.pt-buy'); await L.calm(); o.waiting = await L.see();
    for (let i = 0; i < 2; i++) { await tap('#rp-step'); await L.calm(); }
    o.long = await L.see(); await L.shot('toast');
    await p.waitForFunction(() => !$('#toast').classList.contains('show')); await p.waitForTimeout(200); await L.shot('long');
    o.boxes = await p.evaluate(() => Practice.boxes().filter((b) => b.kind === 'label').map((b) => b.x + b.w));
    await tap('.pt-more'); o.more = await p.$$eval('#ctx:not([hidden]) button', (bs) => bs.map((e) => e.textContent)); o.menuAt = await p.evaluate(() => { const r = $('#ctx').getBoundingClientRect(); return [r.top, r.bottom]; }); await L.shot('more');
    await p.evaluate(() => closeCtx());
    await tap('#pt-act button:has-text("Close")'); await L.calm(); await tap('#rp-step'); await L.calm(); o.closed = await L.see();
    await p.evaluate(() => { replayExit(); });
    await p.waitForTimeout(300);
    await L.closed();
  }

  try {
    if (WALK !== 'look') await pc();
    if (WALK !== 'pc') for (const [name, w, h, touch] of [['wide', 1900, 900, false], ['ipad_wide', 1180, 820, true], ['ipad', 820, 1180, true], ['phone', 390, 844, true]]) await look(name, w, h, touch);
    if (WALK !== 'pc') for (const [name, w, h, touch] of [['side', 844, 390, true], ['cell', 517, 361, false]]) await low(name, w, h, touch);
  } catch (e) { out.error = e.stack; if (SHOTS) for (const c of browser.contexts()) for (const pg of c.pages()) await pg.screenshot({ path: `${SHOTS}/error.png` }).catch(() => {}); }
  await browser.close();
  console.log(JSON.stringify(out));
})();
