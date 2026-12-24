// ES levels on SPX in Chrome through Playwright, for test_index_levels_page.py: the page of a sim server (port), its SPX
// chart's bars and the study's answers given by the test (as /api/ext/bars and /api/index_levels/ES answer them: the
// server's own answers, worked out by index_levels.py on the test's minutes), walked as a trader would. Put on from
// the Studies menu at 08:20 (Tuesday's lines provisional, right of the last bar); at the next ask the answer has 08:31's
// basis and the lines switch with no reload; hovering a line of Monday's shows its SPX value and ES level; the data
// window; the Indicators dialog (provisional lines off, labels with the ES level) and a reload that keeps them; the
// saved picture holds the lines and leaves the legend row out; an alert from its legend row; replay is off on an SPX chart; a layout's other chart keeps its own.
// Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node index_levels_page.js <port> <data JSON file: { bars: [A's, B's], ans: [A, B] }>
'use strict';
const fs = require('fs');
const [port, dataFile] = process.argv.slice(2);
const DATA = JSON.parse(fs.readFileSync(dataFile, 'utf8'));
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=SPX`;
const out = { errors: [] };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 800 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    let stage = 0;
    const asked = [];
    await ctx.route('**/api/ext/bars**', (r) => r.fulfill({ json: DATA.bars[stage] }));
    await ctx.route('**/api/index_levels/**', (r) => { asked.push(r.request().url().replace(/^.*\/api/, '/api')); r.fulfill({ json: DATA.ans[stage] }); });
    await ctx.addInitScript(() => {   // a first visit: the SPX 1-minute chart
      if (localStorage.getItem('sym') === null) { localStorage.setItem('sym', 'SPX'); localStorage.setItem('spec', '1m'); }
    });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    let navAt = 0;
    page.on('framenavigated', (f) => { if (f === page.mainFrame()) navAt = Date.now(); });
    const ready = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.symbol === 'SPX' && S.bars.length > 20 && S.loadedSym === 'SPX'
      && chart.paneSize(0).height > 50, null, { timeout: 30000 });
    const frames = () => [0, 1].map((i) => page.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
    async function load(cells = 0) {   // the page (and its charts), loaded and settled: a first visit may load it again
      do {
        if (cells) {
          await page.waitForFunction((n) => document.querySelectorAll('#grid iframe').length === n, cells, { timeout: 30000 });
          for (const f of frames()) await ready(f);
        } else await ready(page);
        await page.waitForTimeout(300);
      } while (Date.now() - navAt < 1500);
      await page.waitForTimeout(500);
    }
    const state = (f = page) => f.evaluate(() => ({ set: ixSet(), saved: tabSet().lvidx || null, on: !!S.st.lvidx,
      days: S.ix.x.days.map((d) => ({ date: d.date, shown: d.shown, ahead: d.ahead, prov: d.prov, kind: d.basis?.kind || null })),
      latest: S.ix.x.latest?.date || null, legend: document.querySelector('#legend-st .lg-row[data-id="lvidx"]')?.textContent || '', room: S.ix.room }));

    await page.goto(BASE);
    await load();
    // ---- put on: Studies ▾ > ES levels on SPX ----
    await page.evaluate(() => openSt(true));
    out.row = await page.evaluate(() => { const r = document.querySelector('#st-list .st-row[data-id="lvidx"]'); return r && { name: r.textContent, disabled: r.querySelector('input').disabled }; });
    await page.click('#st-list .st-row[data-id="lvidx"] input[type=checkbox]');
    await page.evaluate(() => openSt(false));
    await page.mouse.move(5, 5);   // off the chart (the menu was over it): no crosshair
    await page.waitForFunction(() => S.ix.ans && S.ix.x.latest, null, { timeout: 30000 });
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    out.before = await state();
    out.asked = asked.slice();
    out.drawn = await page.evaluate(() => { const s = ixState(); return { prov: s.x.latest.prov, ahead: s.x.latest.ahead, lines: s.x.latest.lines }; });
    // ---- 08:31: the next ask (the answer said 5 s) has the open's basis; the same page, no reload ----
    await page.evaluate(() => { window.stillHere = true; });
    stage = 1;
    await page.waitForFunction(() => S.ix.ans?.days.at(-1).basis?.kind === 'open', null, { timeout: 20000 });
    out.after = await state();
    out.noReload = await page.evaluate(() => window.stillHere === true);
    out.afterLines = await page.evaluate(() => S.ix.x.latest.lines);
    // ---- hovering Monday's P line: its SPX value and ES level in the legend; the data window ----
    const hov = await page.evaluate(() => {
      const d = S.ix.x.days.find((x) => x.date === '2026-11-23'), j = d.j1 - 30, [, es, px] = d.lines[0];
      const r = $('#chart').getBoundingClientRect();
      return { x: r.left + chart.timeScale().logicalToCoordinate(j), y: r.top + candles.priceToCoordinate(px), j, es, px };
    });
    await page.mouse.move(hov.x, hov.y);
    await page.waitForTimeout(300);
    out.hover = { ...hov, legend: await page.evaluate(() => document.querySelector('#legend-st .lg-row[data-id="lvidx"]')?.textContent || '') };
    out.dwin = await page.evaluate((j) => ixDataCells(j), hov.j);
    await page.mouse.move(5, 5);
    // ---- the saved picture: the legend row drawn, the lines' pixels (P's color), none with it hidden ----
    const picture = () => page.evaluate(() => {
      const texts = [], orig = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (t, ...a) { texts.push(String(t)); return orig.call(this, t, ...a); };
      let im;
      try { im = chartImage(); } finally { CanvasRenderingContext2D.prototype.fillText = orig; }
      const d = im.getContext('2d').getImageData(0, 0, im.width, im.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - 0xea) < 12 && Math.abs(d[i + 1] - 0xe8) < 12 && Math.abs(d[i + 2] - 0x57) < 16) n += 1;
      return { texts: texts.filter((t) => /levels on SPX|basis/.test(t)), pivotPx: n };
    });
    out.picture = await picture();
    await page.evaluate(() => hideStudy('lvidx', true));
    out.pictureHidden = await picture();
    out.hiddenLegend = await page.evaluate(() => document.querySelector('#legend-st .lg-row[data-id="lvidx"]')?.className || '');
    await page.evaluate(() => hideStudy('lvidx', false));
    // ---- the Indicators dialog: provisional lines off, labels with the ES level, Apply ----
    await page.evaluate(() => legendSettings('lvidx'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    out.dialog = await page.evaluate(() => ({ title: $('#ind-dlg .ind-title').textContent,
      groups: [...document.querySelectorAll('#ind-dlg .ind-body details summary')].map((x) => x.firstChild.textContent) }));
    await page.uncheck('[id="ind-lvidx-prov"]');
    await page.selectOption('[id="ind-lvidx-labels"]', { label: "Name, price and the future's level" });
    await page.click('#ind-dlg .ind-apply');
    await page.click('#ind-dlg .ind-cancel');
    stage = 0;   // 08:20's answer again: its provisional day is not drawn now
    await page.evaluate(() => ixRequest());
    await page.waitForFunction(() => S.ix.ans?.days.at(-1).basis?.kind === 'provisional', null, { timeout: 20000 });
    out.provOff = await state();
    // ---- an alert from its legend row (Add alert…): ES levels on SPX, as the copy draws them (no provisional lines) ----
    await page.click('#legend-st .lg-row[data-id="lvidx"]', { button: 'right' });
    out.menu = await page.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
    await page.click('#ctx button:has-text("Add alert…")');
    await page.waitForSelector('#al-dlg:not([hidden])');
    out.alertDlg = await page.evaluate(() => ({ src: $('#al-src').value, text: $('#al-src').selectedOptions[0].textContent,
      offered: [...$('#al-src').options].filter((o) => !o.hidden).map((o) => o.value), ix: !$('#al-ix-row').hidden, prov: $('#al-ix-prov').checked,
      tol: !$('#al-tol-row').hidden, unit: $('#al-tol-unit').textContent, rearm: !$('#al-rearm-row').hidden, hint: $('#al-trig-hint').textContent }));
    await page.fill('#al-tol', '2');
    await page.click('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden, null, { timeout: 10000 });
    out.alertSaved = await page.evaluate(async () => (await api('GET', '/api/alerts')).filter((a) => a.kind === 'lvidx').map((a) => [a.symbol, a.params, describe(a)]));
    // ---- a reload keeps them ----
    await page.reload();
    await load();
    await page.waitForFunction(() => S.ix.ans, null, { timeout: 30000 });
    out.reloaded = await state();
    out.replayOff = await page.evaluate(() => $('#replay-btn').disabled);
    // ---- a two-chart layout: settings changed on one chart are not the other's ----
    await page.evaluate(() => localStorage.setItem('layout', '2'));
    await page.reload();
    await load(2);
    const [fa, fb] = frames();
    await fa.evaluate(() => ixAdapter().save({ pair: 'ES on SPX', prov: true }));
    await page.waitForTimeout(300);
    out.layout = { a: await state(fa), b: await state(fb) };
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
