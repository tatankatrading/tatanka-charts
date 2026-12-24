// The Ext hours columns and the top row of a stock outside regular hours, in Chrome through Playwright, for
// test_ext_hours_web.py: a sim server (port) with no quote feed, its Earnings list holding DELL, HPQ, AAPL, SPY, MSFT,
// SPX and ES1!; the quotes are the server's message (onMessage) as exthours.py makes them; DELL's chart bars are made
// up here (no Yahoo in a test). At 1400 x 900, a laptop's 1100 and at phone widths (390, 360), Central Time. Logs one JSON line: what
// each step saw ({ skip } when Playwright or its Chrome isn't there). With a shots folder, screenshots go there.
//     node ext_hours_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/`;
const out = { errors: [] };

// The quotes as the server sends them, at 17:41 CT today (17:41 is ext_t; a pre-market one at 07:12): DELL and HPQ
// after hours, AAPL in the pre-market, SPY after its close with no trade since, MSFT in the session, SPX an index.
function quotes(at, kind = 'post') {
  const q = (s, last, prev, extra = {}) => ({ s, last, prev, chg: last - prev, pct: (last - prev) / prev * 100, vol: 1e6, ts: at, src: 'yahoo', rt: 'live', ...extra });
  const ext = (close, rprev, last, k = kind) => ({ reg_close: close, reg_prev: rprev, chg: close - rprev, pct: (close - rprev) / rprev * 100,
    ext: last, ext_chg: last - close, ext_pct: (last - close) / close * 100, ext_t: at, ext_k: k });
  return [
    q('DELL', 304.45, 336.66, ext(335.46, 336.66, 304.45)),
    q('HPQ', 27.7, 28.9, ext(27.94, 28.9, 27.7)),
    q('AAPL', 356.0, 354.07, ext(354.07, 349.08, 356.0, 'pre')),
    q('SPY', 718.78, 722.29, { reg_close: 718.78, reg_prev: 722.29, chg: -3.51, pct: -3.51 / 722.29 * 100 }),
    q('MSFT', 496.13, 492.5),
    q('SPX', 7201.09, 7237.17),
  ];
}
// DELL's 5-minute bars today from 03:00 CT (a made-up walk; the chart's answer as /api/ext/bars gives it)
function dellBars(day0) {
  const bars = [];
  let c = 330;
  for (let i = 0; i < 180; i++) {
    const o = c;
    c = Math.round((o + Math.sin(i / 7) * 1.3 + (i === 144 ? -30 : 0)) * 100) / 100;
    bars.push({ t: day0 + i * 300_000, o, h: Math.max(o, c) + 0.4, l: Math.min(o, c) - 0.4, c, v: 1000 + i, seq: i + 1 });
  }
  return { symbol: 'DELL', spec: '5m', source: 'yahoo', name: 'Dell Technologies Inc.', type: '', decimals: 2, tick: 0.01,
    specs: ['1m', '5m', '15m', '1h', '1D'], feed: '', exchange: { tz: 'America/New_York', rth: ['09:30', '16:00'], day: '00:00' }, bars };
}

// What the page shows: the watchlist's head and rows (visible cells; a cell's pre or post), the top row, the details.
function look() {
  const vis = (x) => x && getComputedStyle(x).display !== 'none';
  const cell = (x) => (vis(x) ? `${x.dataset.k ? `${x.dataset.k} ` : ''}${x.textContent}` : null);
  const rows = [...document.querySelectorAll('.wl-body .wl-row')].map((r) => {
    const g = (c) => r.querySelector(`.c.${c}`);
    return { sym: r.querySelector('.tk').textContent, last: cell(g('last')), chg: cell(g('chg')), pct: cell(g('pct')), xchg: cell(g('xchg')),
      xpct: cell(g('xpct')), xcls: g('xchg').className, xtitle: g('xpct').title, lastTitle: g('last').title,
      clipped: ['last', 'chg', 'pct', 'xchg', 'xpct'].filter((c) => vis(g(c)) && g(c).scrollWidth > g(c).clientWidth + 1),
      xrow: vis(g('xchg')) && g('xchg').textContent ? getComputedStyle(g('xchg')).gridRowStart : null,
      right: Math.round(r.getBoundingClientRect().right) };
  });
  const quote = document.querySelector('#quote'), ext = document.querySelector('#q-ext');
  return {
    head: [...document.querySelectorAll('.wl-head span')].filter(vis).map((x) => `${x.textContent}${x.classList.contains('desc') ? ' ▼' : x.classList.contains('asc') ? ' ▲' : ''}`),
    rows, quote: quote.innerText.replace(/\s+/g, ' ').trim(), quoteTitle: quote.title, quoteExt: quote.classList.contains('ext'),
    extShown: vis(ext), quoteLines: [...quote.children].filter(vis).map((x) => ({ text: x.innerText.replace(/\s+/g, ' ').trim(), fits: x.scrollWidth <= x.clientWidth + 1 })),
    quoteFits: quote.scrollWidth <= quote.clientWidth + 1,
    stacked: vis(ext) && ext.getBoundingClientRect().top >= quote.querySelector('.q-reg').getBoundingClientRect().bottom - 2,
    detail: document.querySelector('#wl-detail')?.innerText.replace(/\s+/g, ' ').trim(),
    tabWatch: [...document.querySelector('#tab-watch').classList].filter((c) => /^(stacked|wide|wider|hide-)/.test(c)).sort(),
    pageOverflow: document.documentElement.scrollWidth > innerWidth, top: Math.round(document.querySelector('#top').getBoundingClientRect().height),
    stored: { cols: localStorage.getItem('wlCols'), sort: localStorage.getItem('wlSort') },
  };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    for (const [name, vp] of [['desk', { width: 1400, height: 900 }], ['laptop', { width: 1100, height: 800 }], ['phone', { width: 390, height: 844 }],
      ['small', { width: 360, height: 740 }]]) {
      const phone = name === 'phone' || name === 'small';
      const ctx = await browser.newContext({ viewport: vp, deviceScaleFactor: 2, timezoneId: 'America/Chicago', isMobile: phone, hasTouch: phone });
      await ctx.addInitScript(() => {   // the list to show
        if (sessionStorage.getItem('seeded')) return;
        localStorage.setItem('wlList', 'earn');
        sessionStorage.setItem('seeded', '1');
      });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => out.errors.push(`${name}: ${e}`));
      await p.route('**/api/ext/bars**', (r) => r.fulfill({ json: dellBars(out.day0) }));
      await p.route('**/api/symbols/details**', (r) => r.fulfill({ json: { symbol: 'DELL' } }));
      const wait = (ms) => p.waitForTimeout(ms);
      const shot = async (n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${n}.png` }); };
      const state = async () => { await wait(250); return p.evaluate(look); };
      await p.goto(BASE);
      await p.waitForFunction(() => typeof S !== 'undefined' && typeof onMessage === 'function' && document.querySelectorAll('.wl-row').length > 3, null, { timeout: 60000 });
      await wait(3500);   // the server's workspace is applied first
      const at = await p.evaluate(() => {
        const ymd = new Date().toLocaleDateString('en-CA', { timeZone: 'America/Chicago' });
        return { post: ctInputToMs(`${ymd}T17:41`), pre: ctInputToMs(`${ymd}T07:12`), day0: ctInputToMs(`${ymd}T03:00`) };
      });
      out.day0 = at.day0;
      const send = (qs) => p.evaluate((x) => onMessage({ type: 'quotes', quotes: x }), qs);
      const r = out[name] = {};
      const page = (label) => p.evaluate((l) => [...document.querySelectorAll('.tabs button')].find((b) => b.textContent.trim() === l)?.click(), label);
      if (phone) await page('Watchlist');
      if (name !== 'laptop') {
        // off until ticked: on the desk at first; a phone's choices are the phone workspace's (the first phone's ticks)
        r.before = await state();
        const menu = () => p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
        for (const label of ['Ext hours change', 'Ext hours %']) {
          await p.click('#wl-more');
          await wait(200);
          const items = await menu();
          r.menu ||= items;
          if (items.includes(label)) await p.locator('#ctx button', { hasText: label }).first().click();   // not ticked yet (not Sort by)
          else await p.keyboard.press('Escape');
          await wait(200);
        }
        await p.click('#wl-more');
        await wait(200);
        r.menuOn = await p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
        await p.keyboard.press('Escape');
      }
      await send(quotes(at.post));
      r.on = await state();
      if (phone) {
        await wait(1000);   // the price flashes faded
        r.list = await state();
        await shot(`${name}-watchlist`);
        await page('Chart');
      } else if (name === 'desk') {
        await p.click('.wl-head [data-col=xpct]');
        r.sortDown = await state();
        await shot('desk-watchlist-sorted');
        await p.click('.wl-head [data-col=xpct]');
        r.sortUp = await state();
        await p.click('.wl-head [data-col=xchg]');
        r.sortChg = await state();
        await p.click('.wl-head [data-col=xchg]');
        await p.click('.wl-head [data-col=xchg]');   // a third click: the list's own order
        r.unsorted = await state();
      }
      await p.evaluate(() => setSymbol('DELL'));
      await p.waitForFunction(() => S.symbol === 'DELL' && S.bars?.length > 100, null, { timeout: 30000 });
      await send(quotes(at.post));
      r.post = await state();
      await shot(`${name}-dell-after-hours`);
      await send(quotes(at.pre, 'pre'));
      r.pre = await state();
      await send([{ s: 'DELL', last: 331.2, prev: 336.66, chg: 331.2 - 336.66, pct: (331.2 - 336.66) / 336.66 * 100, vol: 1e6, ts: Date.now(), src: 'yahoo', rt: 'live' }]);
      r.session = await state();
      await ctx.close();
    }
  } catch (e) {
    out.error = String(e.stack || e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
