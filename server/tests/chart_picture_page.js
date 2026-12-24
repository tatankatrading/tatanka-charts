// A picture of the chart taken right after a time-scale change, in the same task, for test_chart_picture_page.py: the
// page of a sim server (port) on ES, its right offset set and chartImage() called at once, five times. Lightweight
// Charts' takeScreenshot drew the pending invalidation without taking it off the chart, merged it into itself and never
// ended, freezing the page (web/vendor: patched). Logs one JSON line: each picture's size and time ({ hung } when the
// page doesn't answer in 40 s; { skip } when Playwright or its Chrome isn't there).
//     node chart_picture_page.js <port>
'use strict';
const [port] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [], pictures: [] };
setTimeout(() => { console.log(JSON.stringify({ ...out, hung: true })); process.exit(0); }, 40000);   // a frozen page answers nothing

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
  try {
    const page = await (await browser.newContext({ viewport: { width: 1200, height: 700 }, serviceWorkers: 'block' })).newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    await page.goto(`http://127.0.0.1:${port}/?symbol=ES`);
    await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 20 && S.loadedSym === S.symbol, null, { timeout: 30000 });
    await page.waitForTimeout(500);
    for (let k = 0; k < 5; k++) {
      const t0 = Date.now();
      const size = await page.evaluate((k) => {
        chart.timeScale().applyOptions({ rightOffset: 5 + k * 3 });   // a time-scale change, not drawn yet...
        const im = chartImage();                                       // ...and the picture in the same task
        return [im.width, im.height];
      }, k);
      out.pictures.push({ size, ms: Date.now() - t0 });
      await page.waitForTimeout(200);
    }
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  }
  console.log(JSON.stringify(out));
  await browser.close();
  process.exit(0);
})();
