// The watchlist's second line (Vol under Last, the Ext hours move under Chg and Chg%) in Chrome through Playwright, for
// test_wl_stacked_web.py: a sim server (port) with no quote feed, its Stacked list holding DELL, HPQ, AAPL, MSFT, SPY,
// GOOGL, NVDA, AZO, ES1!, NQ1!, SPX and AAPL+MSFT; the quotes are the server's message (onMessage) as exthours.py makes
// them. At 1400 x 900 (its first load with wlCols as an older version saved it), 1100 and on phones (390, 360), Central
// Time, with the scroll bars a PC shows (Playwright hides them). Logs one JSON line: what each step saw ({ skip } when
// Playwright or its Chrome isn't there). With a shots folder, screenshots go there.
//     node wl_stacked_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/`;
const out = { errors: [] };
const OLD_COLS = JSON.stringify({ chg: true, pct: true, vol: true });   // saved before the Ext hours columns

// The quotes as the server sends them: DELL and HPQ after hours (a big day's), AAPL in the pre-market, MSFT and
// GOOGL (delayed: the widest mark) in the session, SPY closed with no trade since, NVDA and AZO after hours with the
// widest moves (-11.83%, -125.40), SPX an index with no volume, ES1! and NQ1! (the widest price) futures.
function quotes(at) {
  const q = (s, last, prev, vol, extra = {}) => ({ s, last, prev, chg: last - prev, pct: (last - prev) / prev * 100, vol, ts: at, src: 'yahoo', rt: 'live', ...extra });
  const ext = (close, rprev, last, k) => ({ reg_close: close, reg_prev: rprev, chg: close - rprev, pct: (close - rprev) / rprev * 100,
    ext: last, ext_chg: last - close, ext_pct: (last - close) / close * 100, ext_t: at, ext_k: k });
  return [
    q('DELL', 310.48, 334.91, 19.76e6, ext(295.28, 334.91, 310.48, 'post')),
    q('HPQ', 27.9, 28.9, 8.12e6, ext(27.94, 28.9, 27.9, 'post')),
    q('AAPL', 356.0, 354.07, 50.2e6, ext(354.07, 349.08, 356.0, 'pre')),
    q('MSFT', 496.13, 492.5, 20.3e6),
    q('SPY', 718.78, 722.29, 70.1e6, { reg_close: 718.78, reg_prev: 722.29, chg: -3.51, pct: -3.51 / 722.29 * 100 }),
    q('GOOGL', 273.1, 279.05, 40.8e6, { rt: 'delayed', ts: at - 15 * 60e3 }),
    q('NVDA', 131.64, 155.38, 359.53e6, ext(149.3, 155.38, 131.64, 'post')),
    q('AZO', 3708.7, 3800, 0.12e6, ext(3834.1, 3800, 3708.7, 'post')),
    q('SPX', 7201.09, 7237.17, null),
    q('ES1!', 7210.75, 7254.5, 1.62e6, { src: 'ninjatrader' }),
    q('NQ1!', 26325.25, 26276, 0.5123e6, { src: 'ninjatrader' }),
  ];
}
// A stock's chart (DELL's, opened by a click on its row): a few made-up 5-minute bars, as /api/ext/bars answers
function bars(sym, t0) {
  const b = [];
  for (let i = 0; i < 60; i++) b.push({ t: t0 + i * 300_000, o: 300 + i * 0.1, h: 300.5 + i * 0.1, l: 299.5 + i * 0.1, c: 300.2 + i * 0.1, v: 1000 + i, seq: i + 1 });
  return { symbol: sym, spec: '5m', source: 'yahoo', name: sym, type: '', decimals: 2, tick: 0.01, specs: ['1m', '5m', '15m', '1h', '1D'], feed: '',
    exchange: { tz: 'America/New_York', rth: ['09:30', '16:00'], day: '00:00' }, bars: b };
}

// A pre/post word cut short: less room before the cell's number than the word takes, with its gap (a flex cell's
// overflow goes out on the left, which scrollWidth doesn't count). Run in the page.
function wordCutOf(x) {
  const r = document.createRange(), s = document.createElement('span'), b = getComputedStyle(x, '::before');
  r.selectNodeContents(x);
  Object.assign(s.style, { position: 'absolute', whiteSpace: 'nowrap', font: b.font, letterSpacing: b.letterSpacing });
  s.textContent = x.dataset.k;
  document.body.append(s);
  const w = s.getBoundingClientRect().width;
  s.remove();
  return r.getBoundingClientRect().left - x.getBoundingClientRect().left < w + 3 - 0.5;
}
// What the desktop watchlist shows: the grid's columns, the header's two lines, each row's lines and where its cells are.
function geo() {
  const vis = (x) => x && getComputedStyle(x).display !== 'none';
  const box = (x) => x.getBoundingClientRect();
  const textRight = (x) => { const r = document.createRange(); r.selectNodeContents(x); return r.getBoundingClientRect().right; };
  const near = (a, b, d = 1.5) => Math.abs(a - b) <= d;
  const head = document.querySelector('.wl-head');
  const hs = [...head.querySelectorAll('span')].filter(vis);
  const line1 = hs.filter((x) => getComputedStyle(x).gridRowStart === '1');
  const heads = hs.map((x) => {
    const line = Number(getComputedStyle(x).gridRowStart), b = box(x);
    const over = line === 2 ? line1.find((y) => near(box(y).left, b.left) && near(box(y).right, b.right)) : null;
    return { text: x.textContent, line, under: over?.textContent ?? null, alignedRight: !!over && near(textRight(over), textRight(x)) && b.top >= box(over).bottom - 1 };
  });
  const dim = getComputedStyle(head).color;
  const chgColorOf = {};
  for (const c of document.querySelectorAll('.wl-row .c.chg')) for (const d of ['up', 'down']) if (c.classList.contains(d)) chgColorOf[d] ||= getComputedStyle(c).color;
  const rows = [...document.querySelectorAll('.wl-body .wl-row')].map((r) => {
    const g = (c) => r.querySelector(`.c.${c}`), tk = r.querySelector('.tk');
    const line2 = [['vol', 'last'], ['xchg', 'chg'], ['xpct', 'pct']].filter(([k]) => vis(g(k)) && g(k).textContent).map(([k, over]) => {
      const x = g(k), b = box(x), o = g(over);
      const under = ['last', 'chg', 'pct'].find((c) => vis(g(c)) && near(box(g(c)).left, b.left) && near(box(g(c)).right, b.right)) || null;
      const word = getComputedStyle(x, '::before').content.replace(/^"|"$/g, '');
      return { k, text: `${x.dataset.k ? `${x.dataset.k} ` : ''}${x.textContent}`, under, alignedRight: near(textRight(o), textRight(x)),
        below: b.top >= box(o).bottom - 1, font: getComputedStyle(x).fontSize, word: word === 'none' ? '' : word, wordCut: !!x.dataset.k && wordCutOf(x),
        dir: ['up', 'down'].find((d) => x.classList.contains(d)) || '', color: getComputedStyle(x).color };
    });
    const rb = box(r), lb = box(g('last'));   // a line's middle against the row's (over its bottom border)
    return { sym: tk.textContent, two: r.classList.contains('two'), height: Math.round(rb.height), line2,
      lastMid: Math.round(((lb.top + lb.bottom) / 2 - (rb.top + rb.bottom - 1) / 2) * 10) / 10,
      fonts: Object.fromEntries(['last', 'chg', 'pct'].map((c) => [c, getComputedStyle(g(c)).fontSize])),
      clipped: [...r.querySelectorAll('.c, .tk')].filter((x) => vis(x) && x.scrollWidth > x.clientWidth + 1).map((x) => x.className),
      tkWhole: tk.scrollWidth <= tk.clientWidth + 1, volDim: getComputedStyle(g('vol')).color === dim, chgColorOf };
  });
  const cols = getComputedStyle(head).gridTemplateColumns;
  return { tracks: cols.split(/\s+/).filter((t) => /^[\d.]+px$/.test(t)).length, cols, head: heads, headHeight: Math.round(box(head).height), rows,
    pageOverflow: document.documentElement.scrollWidth > innerWidth };
}
// A phone's rows: each cell's line, Vol under the name.
function phoneLook() {
  const vis = (x) => x && getComputedStyle(x).display !== 'none';
  const rows = [...document.querySelectorAll('.wl-body .wl-row')].map((r) => {
    const g = (c) => r.querySelector(`.c.${c}`), tk = r.querySelector('.tk'), nm = r.querySelector('.nm'), v = g('vol');
    const filled = [...r.querySelectorAll('.tk, .nm, .c')].filter((x) => vis(x) && x.textContent);
    return { sym: tk.textContent, right: Math.round(r.getBoundingClientRect().right),
      lines: Math.max(...filled.map((x) => Number(getComputedStyle(x.closest('.sym') || x).gridRowStart) || 1)),
      fonts: Object.fromEntries(['last', 'chg', 'pct'].map((c) => [c, getComputedStyle(g(c)).fontSize])),
      place: Object.fromEntries(['last', 'chg', 'pct'].map((c) => [c, getComputedStyle(g(c)).gridRowStart])),
      vol: vis(v) ? { text: v.textContent, row: getComputedStyle(v).gridRowStart, col: getComputedStyle(v).gridColumnStart,
        word: getComputedStyle(v, '::before').content.replace(/^"|"$/g, ''), underName: Math.abs(v.getBoundingClientRect().left - nm.getBoundingClientRect().left) <= 1 } : null,
      xchg: vis(g('xchg')) ? `${g('xchg').dataset.k} ${g('xchg').textContent}` : null, xpct: vis(g('xpct')) ? `${g('xpct').dataset.k} ${g('xpct').textContent}` : null,
      xrow: vis(g('xchg')) ? getComputedStyle(g('xchg')).gridRowStart : null,
      clipped: [...r.querySelectorAll('.c, .tk')].filter((x) => vis(x) && x.scrollWidth > x.clientWidth + 1).map((x) => x.className),
      tkWhole: tk.scrollWidth <= tk.clientWidth + 1 };
  });
  return { rows, pageOverflow: document.documentElement.scrollWidth > innerWidth };
}
// A panel too narrow for "post -11.83%": each Ext cell's number stays whole (its word goes first).
function narrowLook() {
  const textBox = (x) => { const r = document.createRange(); r.selectNodeContents(x); return r.getBoundingClientRect(); };
  return [...document.querySelectorAll('.wl-row .c.xchg[data-k], .wl-row .c.xpct[data-k]')].filter((x) => getComputedStyle(x).display !== 'none')
    .map((x) => { const t = textBox(x), b = x.getBoundingClientRect();
      return { sym: x.closest('.wl-row').querySelector('.tk').textContent, k: x.classList.contains('xchg') ? 'xchg' : 'xpct', text: x.textContent,
        whole: t.left >= b.left - 0.5 && t.right <= b.right + 0.5, wordCut: wordCutOf(x), width: Math.round(b.width) }; });
}
const headLook = () => ({
  head: [...document.querySelectorAll('.wl-head span')].filter((x) => getComputedStyle(x).display !== 'none')
    .map((x) => `${x.textContent}${x.classList.contains('desc') ? ' ▼' : x.classList.contains('asc') ? ' ▲' : ''}`),
  rows: [...document.querySelectorAll('.wl-body .wl-row')].map((r) => ({ sym: r.querySelector('.tk').textContent })),
  stored: { cols: localStorage.getItem('wlCols'), sort: localStorage.getItem('wlSort') },
  tabWatch: [...document.querySelector('#tab-watch').classList].filter((c) => /^(stacked|wide|wider|hide-)/.test(c)).sort(),
});

(async () => {
  let browser;
  try { browser = await chromium.launch({ ignoreDefaultArgs: ['--hide-scrollbars'] }); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    for (const [name, vp] of [['desk', { width: 1400, height: 900 }], ['laptop', { width: 1100, height: 800 }], ['phone', { width: 390, height: 844 }],
      ['small', { width: 360, height: 740 }]]) {
      const phone = name === 'phone' || name === 'small';
      const ctx = await browser.newContext({ viewport: vp, deviceScaleFactor: 2, timezoneId: 'America/Chicago', isMobile: phone, hasTouch: phone });
      await ctx.addInitScript(([first, cols]) => {   // the list to show; the first page has an older version's wlCols
        if (sessionStorage.getItem('seeded')) return;
        localStorage.setItem('wlList', 'stk');
        localStorage.setItem('wlDetail', '1');
        if (first) localStorage.setItem('wlCols', cols);
        sessionStorage.setItem('seeded', '1');
      }, [name === 'desk', OLD_COLS]);
      await ctx.addInitScript({ content: `window.wordCutOf = ${wordCutOf};` });   // for geo() and narrowLook(), in the page
      const p = await ctx.newPage();
      const errors = [];
      p.on('pageerror', (e) => { errors.push(`${e}`); out.errors.push(`${name}: ${e}`); });
      await p.route('**/api/ext/bars**', (r) => r.fulfill({ json: bars(new URL(r.request().url()).searchParams.get('symbol') || 'DELL', Date.now() - 6 * 3600e3) }));
      await p.route('**/api/symbols/details**', (r) => r.fulfill({ json: { symbol: 'DELL' } }));
      const wait = (ms) => p.waitForTimeout(ms);
      const shot = async (n, el) => { if (SHOTS) await (el ? p.locator(el).screenshot({ path: `${SHOTS}/${n}.png` }) : p.screenshot({ path: `${SHOTS}/${n}.png` })); };
      let navAt = 0;
      p.on('framenavigated', (f) => { if (f === p.mainFrame()) navAt = Date.now(); });
      await p.goto(BASE);
      do {   // loaded and settled: a first visit may load the page again
        await p.waitForFunction(() => typeof S !== 'undefined' && typeof onMessage === 'function' && document.querySelectorAll('.wl-row').length > 5, null, { timeout: 60000 });
        await p.waitForTimeout(300);
      } while (Date.now() - navAt < 2000);
      await wait(3500);   // the server's workspace is applied first
      const send = () => p.evaluate((x) => onMessage({ type: 'quotes', quotes: x }), quotes(Date.now()));
      const menuItems = async () => {
        await p.click('#wl-more');
        await wait(150);
        const items = await p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
        await p.keyboard.press('Escape');
        await wait(100);
        return items;
      };
      const pick = async (label) => {
        await p.click('#wl-more');
        await wait(150);
        await p.locator('#ctx button', { hasText: new RegExp(`^✓?${label.replace(/[.*+?^${}()|[\]\\%]/g, '\\$&')}( [▲▼])?$`) }).click();
        await wait(250);
      };
      const TICK = { vol: 'Volume', xchg: 'Ext hours change', xpct: 'Ext hours %' };
      const setCols = async (want) => {   // ⋯'s ticks to these: each one that differs clicked
        for (const [k, on] of Object.entries(want)) {
          const items = await menuItems();
          if (items.includes(`✓${TICK[k]}`) !== on) await pick(TICK[k]);
        }
      };
      const r = out[name] = {};
      if (phone) await p.evaluate(() => [...document.querySelectorAll('.tabs button')].find((b) => b.textContent.trim() === 'Watchlist')?.click());
      await send();
      await wait(1200);   // the price flashes faded
      if (name === 'desk') {
        const s = await p.evaluate(geo);
        r.saved = { ...(await p.evaluate(headLook)), menu: await menuItems(), rows: s.rows };
        r.saved.stored = r.saved.stored.cols;
      }
      if (!phone) {
        r.combos = {};
        // each combination of Vol, Ext and Ext%, one tick apart
        for (const combo of ['000', '001', '011', '010', '110', '111', '101', '100', '111']) {
          const [vol, xchg, xpct] = [...combo].map((c) => c === '1');
          await setCols({ vol, xchg, xpct });
          await p.mouse.move(5, 5);
          await wait(250);
          r.combos[combo] = { ...(await p.evaluate(geo)), errors: [...errors] };
          await shot(`${name}-cols-${combo}`, '#side');
        }
        if (name === 'desk') {
          await p.evaluate(() => document.documentElement.style.setProperty('--side-w', '250px'));   // as dragged there (app.js sideSize)
          await wait(400);
          r.narrow = await p.evaluate(narrowLook);
          await shot('desk-narrow-250', '#side');
          await p.evaluate(() => document.documentElement.style.removeProperty('--side-w'));
          await wait(400);
          const col = async (c) => { await p.click(`.wl-head [data-col=${c}]`); await wait(250); return p.evaluate(headLook); };
          r.sortVol = await col('vol');
          await shot('desk-sorted-vol', '#side');
          r.sortVolUp = await col('vol');
          await col('vol');   // a third click: the list's own order
          r.sortExt = await col('xchg');
          r.sortExtPct = await col('xpct');
          await col('xpct');
          r.unsorted = await col('xpct');
          // a two-line row in use: hovered, selected, the active chart's mark, Edit list's grip, dragged
          const u = r.rowUse = {};
          const rowOf = (sym) => p.locator('.wl-row', { has: p.locator('.tk', { hasText: new RegExp(`^${sym.replace(/[!+]/g, '\\$&')}$`) }) });
          u.active = await p.evaluate(() => { const a = document.querySelector('.wl-row.active'); return a && { sym: a.querySelector('.tk').textContent, two: a.classList.contains('two'), shadow: getComputedStyle(a).boxShadow }; });
          const dell = rowOf('DELL'), db = await dell.boundingBox();
          await p.mouse.move(db.x + db.width / 2, db.y + db.height - 6);   // its second line
          await wait(150);
          u.hover = await p.evaluate(([x, y]) => { const r = document.elementFromPoint(x, y).closest('.wl-row'); return { hit: r?.querySelector('.tk').textContent, two: r?.classList.contains('two'), bg: getComputedStyle(r).backgroundColor }; },
            [db.x + db.width / 2, db.y + db.height - 6]);
          await p.mouse.click(db.x + db.width * 0.4, db.y + db.height - 6);
          await wait(600);
          await p.mouse.move(5, 5);
          u.sel = await p.evaluate(() => { const s = document.querySelector('.wl-row.sel'); return { cls: s?.querySelector('.tk').textContent === 'DELL', bg: s && getComputedStyle(s).backgroundColor,
            detail: document.querySelector('#wl-detail').innerText.replace(/\s+/g, ' ').trim() }; });
          await shot('desk-row-selected', '#side');
          await pick('Edit list: drag to reorder');
          u.edit = await p.evaluate(() => { const r = [...document.querySelectorAll('.wl-row')].find((x) => x.querySelector('.tk').textContent === 'DELL'), g = r.querySelector('.grip');
            return { gripShown: getComputedStyle(g).display !== 'none', grip: Math.round(g.getBoundingClientRect().height), row: Math.round(r.getBoundingClientRect().height) }; });
          await shot('desk-editing', '#side');
          const hb = await rowOf('HPQ').boundingBox(), from = await rowOf('DELL').boundingBox();
          await p.mouse.move(from.x + 6, from.y + from.height / 2);   // by the grip
          await p.mouse.down();
          for (let k = 1; k <= 8; k++) { await p.mouse.move(from.x + 6, from.y + from.height / 2 + (hb.y + hb.height * 0.75 - from.y - from.height / 2) * k / 8); await wait(30); }
          await p.mouse.up();
          await wait(800);
          u.dragged = (await p.evaluate(headLook)).rows.map((x) => x.sym);
          u.saved = await p.evaluate(async () => (await (await fetch('/api/watchlists')).json()).lists.find((l) => l.id === 'stk').items);
          const back = await rowOf('DELL').boundingBox(), top = await rowOf('HPQ').boundingBox();   // and back above HPQ
          await p.mouse.move(back.x + 6, back.y + back.height / 2);
          await p.mouse.down();
          for (let k = 1; k <= 8; k++) { await p.mouse.move(back.x + 6, back.y + back.height / 2 + (top.y + top.height * 0.25 - back.y - back.height / 2) * k / 8); await wait(30); }
          await p.mouse.up();
          await wait(800);
          u.draggedBack = (await p.evaluate(headLook)).rows.map((x) => x.sym);
          await pick('Done editing');
        }
      } else {
        const look = async () => ({ ...(await p.evaluate(phoneLook)), errors: [...errors] });
        await setCols({ vol: true, xchg: true, xpct: true });
        await wait(250);
        r.both = await look();
        await shot(`${name}-vol-ext`);
        await setCols({ vol: true, xchg: false, xpct: false });
        await wait(250);
        r.volOnly = await look();
        await shot(`${name}-vol-only`);
        await setCols({ vol: false, xchg: true, xpct: true });
        await wait(250);
        r.extOnly = await look();
        await setCols({ vol: true });
        r.menu = await menuItems();
        await pick('Sort by Volume');
        r.sortVol = await look();
        await shot(`${name}-sorted-vol`);
        await pick('Sort by Ext hours %');
        r.sortXpct = await look();
        await pick('Clear sort (list order)');
      }
      await ctx.close();
    }
  } catch (e) {
    out.error = String(e.stack || e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
