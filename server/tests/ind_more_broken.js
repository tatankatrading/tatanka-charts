// web/indmore.js not there, broken as it loads, and with each of its functions failing: the page of a sim server (port) in
// Chrome each time, for test_ind_more_page.py. The candles and the lines are drawn and go on with the trades, the legend has
// its values, and the Studies menu, a settings dialog and the panel's tabs open. Logs one JSON line ({ skip } without Chrome).
//     node ind_more_broken.js <port> [shots folder]
'use strict';
const fs = require('fs'), path = require('path');
const [port, SHOTS] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const real = fs.readFileSync(path.join(__dirname, '../../web/indmore.js'), 'utf8');
// Turns stays (it is what draws), its drawing fails; NT is a list
const FAIL = "\nfor (const k of Object.keys(INDMORE)) if (!['Turns', 'NT'].includes(k)) INDMORE[k] = () => { (globalThis.failed ||= {})[k] = (globalThis.failed?.[k] || 0) + 1; throw new Error(`failed on purpose: ${k}`); };\n";
const WAYS = {
  whole: null,
  missing: (r) => r.fulfill({ status: 404, body: '' }),
  throws: (r) => r.fulfill({ contentType: 'text/javascript', body: `throw new Error('broken on purpose');\n${real}` }),
  halfway: (r) => r.fulfill({ contentType: 'text/javascript', body: real.replace('class IndTurnsPrimitive {', "throw new Error('broken on purpose');\nclass IndTurnsPrimitive {") }),
  fails: (r) => r.fulfill({ contentType: 'text/javascript', body: real + FAIL }),
};

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  const walk = async ([name, answer]) => {
    const o = { errors: [], said: [] }, ctx = await browser.newContext({ viewport: { width: 1400, height: 860 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    try {
      if (answer) await ctx.route('**/indmore.js*', answer);
      const p = await ctx.newPage();
      p.on('pageerror', (e) => o.errors.push(e.message));
      p.on('console', (m) => { if (m.type() === 'error' && /indmore\.js/.test(m.text())) o.said.push(m.text().split('\n')[0].slice(0, 90)); });
      await p.goto(`http://127.0.0.1:${port}/?symbol=ES`);
      let navAt = Date.now();
      p.on('framenavigated', (f) => { if (f === p.mainFrame()) navAt = Date.now(); });
      do {   // loaded and settled: a first visit loads again with the workspace the page before it left (its indicators on from the start)
        await p.waitForFunction(() => typeof S !== 'undefined' && typeof reloadWhenIdle === 'function' && (reloadWhenIdle.armed ||= 'held') === 'held'   // (nor for the sim server's instrument list, settling)
          && S.bars?.length > 50 && S.loadedKey === viewKey() && chart.paneSize(0).height > 50, null, { timeout: 60000 });
        await p.waitForTimeout(300);
      } while (Date.now() - navAt < 2500);
      await p.evaluate(() => {   // each kind that file has a part in, and a plain line
        S.indCfg = ['swing', 'zigzag', 'adr', 'pivots', 'supertrend', 'ema'].map((type, i) => indClean({ type, id: `t${i}` }));
        indsChanged();
      });
      await p.waitForTimeout(700);
      const look = () => p.evaluate(() => ({ made: S.inds.map((x) => x.c.type), ema: S.inds.at(-1).vals.at(-1)?.[0] ?? null, close: S.bars.at(-1).c, trades: S.bars.at(-1).v + S.bars.length * 1e9,
        legend: [...document.querySelectorAll('#legend-st .lg-row')].map((e) => e.textContent.trim()) }));
      // what is painted: how many of the candles' two colors and of the EMA's are on the chart's own canvas (a picture of it)
      const painted = () => p.evaluate(() => { const c = chart.takeScreenshot(), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
        const want = { up: hex(C.up), down: hex(C.down), ema: hex(S.inds.at(-1).plots[0].color) }, n = { up: 0, down: 0, ema: 0 };
        for (let i = 0; i < d.length; i += 4) for (const k in want) if (Math.abs(d[i] - want[k][0]) + Math.abs(d[i + 1] - want[k][1]) + Math.abs(d[i + 2] - want[k][2]) < 12) n[k]++;
        return n; });
      o.first = await look();
      o.paint = await painted();
      // scrolled back and zoomed: painted again, other bars
      await p.evaluate(() => { const n = S.bars.length; chart.timeScale().setVisibleLogicalRange({ from: n - 90, to: n - 30 }); });
      await p.waitForTimeout(400);
      o.scrolled = await painted();
      await p.evaluate(() => { const n = S.bars.length; chart.timeScale().setVisibleLogicalRange({ from: n - 60, to: n + 6 }); });
      await p.waitForFunction((was) => S.bars.at(-1).v + S.bars.length * 1e9 !== was, o.first.trades, { timeout: 20000 });   // the sim's trades go on
      await p.waitForTimeout(500);
      o.later = await look();
      o.drawnTo = await p.evaluate(() => [S.inds.at(-1).plots[0].s.data().at(-1).value, S.inds.at(-1).vals.at(-1)[0]]);
      await p.evaluate(() => openSt(true));
      await p.fill('#st-q', 'zig');
      o.studies = await p.evaluate(() => [...document.querySelectorAll('#st-list .st-row')].filter((e) => e.offsetParent).length);
      if (SHOTS) await p.screenshot({ path: path.join(SHOTS, `indicators_file_${name}.png`) });
      await p.evaluate(() => { $('#st-q').value = ''; openSt(false); });
      await p.evaluate(() => { const c = S.indCfg[1]; indSchema(c).forEach((x) => x.moves?.('Percent', 'Average true ranges', () => 3)); });   // its dialog's rows, and a unit picked
      o.rows = await p.evaluate(() => S.indCfg.map((c) => indSchema(c).length));
      o.parts = await p.evaluate(() => ({ flow: typeof flowOn === 'function', journal: typeof jrSync === 'function', heads: typeof heads === 'object', tabs: document.querySelectorAll('#tabs button, .tabs button').length }));
      await p.waitForTimeout(100);
      o.failed = await p.evaluate(() => globalThis.failed || null);
    } catch (e) { o.error = e.message.split('\n').slice(0, 3).join(' '); }
    await ctx.close();
    return [name, o];
  };
  const got = {};   // one at a time: pages open together share a workspace, and one opens it anew when the other changes it
  for (const way of Object.entries(WAYS)) { const [name, o] = await walk(way); got[name] = o; }
  console.log(JSON.stringify(got));
  await browser.close();
})();
