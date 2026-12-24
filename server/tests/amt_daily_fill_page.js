// The AMT Toolkit's Fill From Daily Bars (a Tatanka Charts addition) in Chrome through Playwright, for
// test_amt_daily_fill_page.py: the page of a server (port) with ES's stored minutes of the last days only and Yahoo's
// daily bars before them. The Toolkit on a 15m chart, then on 1m, 2000t, 16r and 1D charts (each loading its own
// history): the lines each draws, its warning, its dashboard and its first bar, once the prior week's and month's lines
// are in (the daily bars are looked up in the background; the Toolkit loads again with them). Its settings dialog: group
// 1's rows and the new setting's value and hint. A screenshot of the 15m chart with the lines from daily bars. Then the
// setting off on that chart. Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node amt_daily_fill_page.js <port> <screenshot dir> [playwright module]
'use strict';
const [port, shots, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [], charts: {} };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 800 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    // the chart's Toolkit once it holds still: the daily bars coming load it again (amt_reset, asked anew), so it is
    // read when ready twice a second apart with the same lines
    const read = () => (S.spec && S.loadedSym === S.symbol && S.bars.length && S.amt?.ready ? {
      spec: S.spec, minutes: amtMinutes(), bars: S.bars.length, first: S.bars[0].t, last: S.bars.at(-1).t,
      lines: (S.amt.lines || []).filter((l) => l[0]).map((l) => [l[0], l[1], l[2]]),
      dash: S.amt.dash ? S.amt.dash.values : null,
      warning: document.querySelector('#amt-warn')?.textContent || '' } : null);
    async function still(test, timeout = 120000) {
      const end = Date.now() + timeout;
      for (;;) {
        const a = await (await page.waitForFunction(`(${read})()`, null, { timeout: Math.max(1000, end - Date.now()) })).jsonValue();
        await page.waitForTimeout(1000);
        const b = await page.evaluate(`(${read})()`);
        if (b && JSON.stringify(a.lines) === JSON.stringify(b.lines) && a.spec === b.spec && (!test || test(b))) return b;
        if (Date.now() > end) throw new Error(`no steady Toolkit: ${JSON.stringify(b && { spec: b.spec, names: b.lines.map((l) => l[0]), warning: b.warning })}`);
      }
    }
    const names = (x) => x.lines.map((l) => l[0]);
    const filled = (x) => ['pwHigh', 'pwLow', 'pmHigh', 'pmLow'].every((n) => names(x).includes(n));
    await page.goto(`http://127.0.0.1:${port}/?symbol=ES`);
    await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    await page.evaluate(() => { if (!S.st.amt) { S.st.amt = true; studiesChanged('amt'); } });
    for (const spec of ['15m', '1m', '2000t', '16r', '1D']) {
      await page.evaluate((x) => setSpec(x), spec);
      out.charts[spec] = await still((x) => x.spec === spec && filled(x));
      await settle();
      if (spec === '1D') await page.screenshot({ path: `${shots}/es_1D_daily_fill.png` });
    }
    await page.evaluate(() => setSpec('15m'));
    await still((x) => x.spec === '15m' && filled(x));
    await settle();
    await page.screenshot({ path: `${shots}/es_15m_daily_fill.png` });
    // the settings dialog: group 1's rows in order, the new setting's value and hint
    await page.evaluate(() => openInd('amt'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    out.dialog = await page.evaluate(() => {
      const g = document.querySelector('#ind-dlg details[data-group="1. Global Settings"]');
      const row = g?.querySelector('.set[data-name="daily_fill"]');
      const c = document.getElementById('ind-amt-daily_fill');
      return { rows: [...(g?.querySelectorAll('.set') || [])].map((r) => [r.dataset.name, r.querySelector('label')?.textContent || '']),
        checked: c ? c.checked : null, hint: row?.querySelector('small')?.textContent || '' };
    });
    await page.evaluate(() => document.querySelector('#ind-dlg details[data-group="1. Global Settings"]')?.scrollIntoView());
    await settle();
    await page.screenshot({ path: `${shots}/amt_dialog_group1.png` });
    // off on this chart: its Toolkit loads again with the stored minutes only, as NinjaTrader v1.2.4
    await page.click('[id="ind-amt-daily_fill"]');
    await page.click('#ind-dlg .ind-apply');
    const off = await still((x) => x.spec === '15m' && !names(x).includes('pwHigh') && !names(x).includes('pmHigh'));
    out.off = { own: await page.evaluate(() => tabSet().amt), names: names(off), dash: off.dash, warning: off.warning };
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
