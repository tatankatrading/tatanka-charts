// The AMT Toolkit's yearly open (a Tatanka Charts addition) in Chrome through Playwright, for
// test_amt_yearly_open_page.py: the page of a sim server (port) with ES's stored minutes of 100 days and the year's
// first session. The Toolkit on a 15m chart, then on 1m, 2000t, 16r and 1D charts (each loading its own, often short,
// history): the lines each draws, its warning and its first bar. Its settings dialog: group 8's rows and their values.
// A screenshot of the 15m chart with wkOpen and yrOpen, and of the 1D one. Logs one JSON line ({ skip } when
// Playwright or its Chrome isn't there).
//     node amt_yearly_open_page.js <port> <screenshot dir> [playwright module]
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
    // the chart's Toolkit once it holds still: a prior-day job finishing loads it again (amt_reset, asked anew), so it is
    // read when ready twice a second apart with the same lines
    const read = () => (S.spec && S.loadedSym === S.symbol && S.bars.length && S.amt?.ready ? {
      spec: S.spec, minutes: amtMinutes(), bars: S.bars.length, first: S.bars[0].t, last: S.bars.at(-1).t,
      lines: (S.amt.lines || []).filter((l) => l[0]).map((l) => [l[0], l[1], l[2]]),
      warning: document.querySelector('#amt-warn')?.textContent || '' } : null);
    async function still(test, timeout = 120000) {
      const end = Date.now() + timeout;
      for (;;) {
        const a = await (await page.waitForFunction(`(${read})()`, null, { timeout: Math.max(1000, end - Date.now()) })).jsonValue();
        await page.waitForTimeout(1000);
        const b = await page.evaluate(`(${read})()`);
        if (b && JSON.stringify(a.lines) === JSON.stringify(b.lines) && a.spec === b.spec && (!test || test(b))) return b;
        if (Date.now() > end) throw new Error(`no steady Toolkit: ${JSON.stringify(b && { spec: b.spec, names: b.lines.map((l) => l[0]) })}`);
      }
    }
    const names = (x) => x.lines.map((l) => l[0]);
    await page.goto(`http://127.0.0.1:${port}/?symbol=ES`);
    await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    await page.evaluate(() => { if (!S.st.amt) { S.st.amt = true; studiesChanged('amt'); } });
    // each chart: its own bars loaded, the Toolkit's answer for its engine minutes
    for (const spec of ['15m', '1m', '2000t', '16r', '1D']) {
      await page.evaluate((x) => setSpec(x), spec);
      out.charts[spec] = await still((x) => x.spec === spec && names(x).includes('wkOpen'));
      await settle();
      if (spec === '15m' || spec === '1D') await page.screenshot({ path: `${shots}/es_${spec}_wkopen_yropen.png` });
    }
    // back on 15m, zoomed to the last two days: the screenshot, wkOpen and yrOpen drawn
    await page.evaluate(() => setSpec('15m'));
    await still((x) => x.spec === '15m' && names(x).includes('yrOpen'));
    await settle();
    await page.screenshot({ path: `${shots}/es_15m_wkopen_yropen.png` });
    // the settings dialog: group 8's rows in order, the yearly open's values
    await page.evaluate(() => openInd('amt'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    out.dialog = await page.evaluate(() => {
      const g = document.querySelector('#ind-dlg details[data-group="8. Daily & Weekly Open"]');
      const v = (n) => { const c = document.getElementById(`ind-amt-${n}`); return !c ? null : c.type === 'checkbox' ? c.checked : c.value; };
      return { rows: [...(g?.querySelectorAll('.set') || [])].map((r) => [r.dataset.name, r.querySelector('label')?.textContent || '']),
        values: Object.fromEntries(['yr_showOpen', 'yr_alert_open', 'yr_open_width', 'yr_open_style', 'yr_open_offset', 'yr_open_lb_size', 'wk_showOpen']
          .map((n) => [n, v(n)])) };
    });
    await page.evaluate(() => document.querySelector('#ind-dlg details[data-group="8. Daily & Weekly Open"]')?.scrollIntoView());
    await settle();
    await page.screenshot({ path: `${shots}/amt_dialog_group8.png` });
    // Show Yearly Open off on this chart: its Toolkit loads again without the line, the weekly open stays
    await page.click('[id="ind-amt-yr_showOpen"]');
    await page.click('#ind-dlg .ind-apply');
    const off = await still((x) => !names(x).includes('yrOpen') && names(x).includes('wkOpen'));
    out.off = { own: await page.evaluate(() => tabSet().amt), names: names(off), warning: off.warning };
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
