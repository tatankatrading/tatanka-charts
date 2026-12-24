// Standard indicators on a higher timeframe in Chrome through Playwright, for test_ind_htf_page.py: the page of a sim
// server (port) with days of ES's 1-minute bars, at 1400 x 900 in Central Time, on a 2-minute chart. Sets RSI 14 to 1h
// and EMA 20 to 15m in the Indicators dialog, turns Wait for timeframe closes off and on, reads the legend, the pane
// header, the data window and the saved picture, opens Add alert… from the RSI, switches to a 4h chart (below: nothing
// drawn) and a tick chart (by time), replays an earlier day (each replayed bar as the live chart has it), applies an
// indicator template, and opens a two-chart layout. Logs one JSON line: what each step saw ({ skip } when Playwright or
// its Chrome isn't there). With a shots folder, screenshots go there.
//     node htf_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

// The copies: each one's record, its name and values as the legend or its pane header writes them, its lines' type
// (1: steps), how many bars have a value, and its first value at each bar (with the bar's time).
function look() {
  return {
    spec: S.spec, kind: S.kind,
    recs: Object.fromEntries(S.indCfg.map((c) => [c.type, { tf: c.tf ?? null, wait: c.wait ?? null }])),
    inds: Object.fromEntries(S.inds.map((x) => [x.c.type, { id: x.c.id, steps: x.plots.map((q) => q.s.options().lineType),
      shown: x.vals.filter((v) => v && v.length && v[0] != null).length, n: x.vals.length }])),
    legend: [...document.querySelectorAll('#legend-st .lg-row')].filter((r) => r.dataset.id?.startsWith('ind:')).map((r) => r.querySelector('.lg-t')?.textContent),
    heads: [...document.querySelectorAll('#pane-hds .pane-hd')].map((h) => h.querySelector('.lg-t').textContent),
    htf: Object.fromEntries(Object.entries(S.htf).map(([k, x]) => [k, x.bars.length])),
  };
}
const valuesOf = (type) => { const x = S.inds.find((i) => i.c.type === type); return S.bars.map((b, i) => [b.t, x.vals[i]?.[0] ?? null]); };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 1, timezoneId: 'America/Chicago' });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e)));
    const wait = (ms) => p.waitForTimeout(ms);
    const shot = async (name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const ready = (f = p) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 50, null, { timeout: 60000 });
    const on = (spec) => p.waitForFunction((x) => S.spec === x && S.loadedKey === viewKey() && S.bars.length > 20, spec, { timeout: 60000 });
    const drawn = (f = p) => f.waitForFunction(() => S.inds.length && S.inds.every((x) => !x.c.tf || (x.htf?.x?.bars.length && x.vals.some((v) => v?.[0] != null))), null, { timeout: 60000 });
    const ctl = (label) => p.locator('#ind-dlg').getByLabel(label, { exact: true });
    const apply = async () => { await p.click('#ind-dlg .ind-apply'); await wait(400); };
    await p.goto(BASE);
    await ready();
    await p.evaluate(() => setSpec('2m'));
    await on('2m');
    await p.evaluate(() => { S.indCfg = []; indsChanged(); indAdd('rsi'); indAdd('ema'); });
    await wait(500);
    const ids = await p.evaluate(() => Object.fromEntries(S.indCfg.map((c) => [c.type, c.id])));
    out.start = await p.evaluate(look);

    // ---- RSI 14 on 1h, from its pane header's ⚙: the Timeframe row, Wait for timeframe closes on ----
    await p.click(`.pane-hd[data-id="${ids.rsi}"] .lg-b[title="Settings"]`);
    await wait(300);
    out.rows = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .ind-body label')].map((l) => l.textContent.trim()).filter((t) => /Timeframe|Wait/.test(t)));
    out.choices = await ctl('Timeframe').evaluate((s) => [...s.options].map((o) => o.value));
    out.waitBox = await ctl('Wait for timeframe closes').isChecked();
    await ctl('Timeframe').selectOption('1h');
    await shot('dialog_timeframe');
    await apply();
    await drawn();
    // ---- EMA 20 on 15m, from its legend row's ⚙ ----
    await p.click(`#ind-dlg .ind-item:has-text("EMA 21")`);
    await wait(200);
    await ctl('Period').fill('20');
    await ctl('Period').dispatchEvent('change');
    await ctl('Timeframe').selectOption('15m');
    await apply();
    await p.evaluate(() => indDlg.open(false));
    await drawn();
    await wait(300);
    out.on = await p.evaluate(look);
    out.rsiOn = await p.evaluate(valuesOf, 'rsi');
    out.emaOn = await p.evaluate(valuesOf, 'ema');
    await shot('rsi_1h_ema_15m');

    // ---- the data window and the saved picture name them ----
    await p.evaluate(() => { S.hoverIdx = S.bars.length - 40; S.cs.dataWin = true; csChanged('dataWin'); dataWindow(S.bars[S.hoverIdx]); });
    await wait(200);
    out.dwin = await p.evaluate(() => [...document.querySelectorAll('#dwin > span')].map((s) => s.textContent));
    await p.evaluate(() => { S.hoverIdx = -1; S.cs.dataWin = false; csChanged('dataWin'); });
    out.picture = await p.evaluate(() => {
      const said = [], orig = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (t, x, y) { said.push(t); return orig.call(this, t, x, y); };
      try { chartImage(); } finally { CanvasRenderingContext2D.prototype.fillText = orig; }
      return said;
    });

    // ---- Wait for timeframe closes off: the forming hour's RSI on each bar; then on again ----
    await p.evaluate((id) => indOpenSettings(id), ids.rsi);
    await wait(300);
    await ctl('Wait for timeframe closes').setChecked(false);
    await apply();
    await p.evaluate(() => indDlg.open(false));
    await drawn();
    await wait(300);
    out.off = await p.evaluate(look);
    out.rsiOff = await p.evaluate(valuesOf, 'rsi');
    await shot('rsi_1h_wait_off');

    // ---- Add alert… from the RSI's pane menu: on 1-hour bars, Intrabar with Wait off; Bar close with it on ----
    const alertFrom = async () => {
      await p.click(`.pane-hd[data-id="${ids.rsi}"]`, { button: 'right' });
      await wait(200);
      await p.click('#ctx button:has-text("Add alert")');
      await wait(300);
      const a = await p.evaluate(() => ({ src: $('#al-src').value, spec: $('#al-ispec').value, on: $('#al-on button.on')?.dataset.v,
        note: $('#al-inote').hidden ? '' : $('#al-inote').textContent }));
      await p.evaluate(() => closeAlertDialog());
      return a;
    };
    out.alertOff = await alertFrom();
    await p.evaluate((id) => { const i = S.indCfg.findIndex((c) => c.id === id); S.indCfg[i] = indClean({ ...S.indCfg[i], wait: true }); indsChanged(); }, ids.rsi);
    await drawn();
    out.alertOn = await alertFrom();

    // ---- a 4h chart: 1h is below it, nothing drawn, the header says why; back on 2m it draws again ----
    await p.evaluate(() => setSpec('4h'));
    await on('4h');
    await wait(500);
    out.h4 = await p.evaluate(look);
    // ---- a tick chart: the copies by time ----
    await p.evaluate(() => setSpec('100t'));
    await on('100t');
    await drawn();
    await wait(500);
    out.tick = await p.evaluate(look);
    out.tickLast = await p.evaluate(() => { const x = S.inds.find((i) => i.c.type === 'rsi'), d = htfData(x); return { v: x.vals.at(-1)?.[0] ?? null, k: x.htf.eng.k, h: d.h.length }; });
    await p.evaluate(() => setSpec('2m'));
    await on('2m');
    await drawn();
    await wait(300);
    out.back = await p.evaluate(look);

    // ---- bar replay of an earlier day: each replayed bar's values as the live chart has them, Wait on and off ----
    const live = { on: await p.evaluate(valuesOf, 'rsi'), ema: await p.evaluate(valuesOf, 'ema') };
    const at = await p.evaluate(() => S.bars[Math.floor(S.bars.length / 2)].t + 60_000);
    await p.evaluate((x) => replayStart(x), at);
    await p.waitForFunction(() => S.replay && !S.replay.busy && S.bars.length > 50, null, { timeout: 60000 });
    await drawn();
    await wait(500);
    const replayed = async () => ({ at: await p.evaluate(() => S.replay.at), rsi: await p.evaluate(valuesOf, 'rsi'), ema: await p.evaluate(valuesOf, 'ema') });
    out.replay = [await replayed()];
    for (let k = 0; k < 40; k++) await p.evaluate(() => replayStep());
    await wait(500);
    out.replay.push(await replayed());
    await shot('replay');
    out.live = live;
    await p.evaluate((id) => { const i = S.indCfg.findIndex((c) => c.id === id); S.indCfg[i] = indClean({ ...S.indCfg[i], wait: false }); indsChanged(); }, ids.rsi);
    await drawn();
    out.replayOff = await replayed();
    await p.evaluate(() => replayExit());
    await on('2m');
    await drawn();
    await wait(500);
    out.liveOff = await p.evaluate(valuesOf, 'rsi');

    // ---- an indicator template keeps the timeframes ----
    out.tpl = await p.evaluate(() => { const t = indTplData(); S.indCfg = []; indsChanged(); applyIndTpl(t); return S.indCfg.map((c) => [c.type, c.tf ?? null, c.wait ?? null]); });
    await drawn();

    // ---- a two-chart layout: each chart subscribes to its own higher timeframes and draws them ----
    await wait(2600);   // (the tab is saved)
    await p.evaluate(() => localStorage.setItem('layout', '2'));
    await p.reload();
    await p.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 30000 });
    const frames = () => [0, 1].map((i) => p.frames().find((f) => f.url().includes(`cell=${i}`)));
    for (let i = 0; i < 60 && frames().some((f) => !f); i++) await wait(250);
    out.cells = [];
    for (const f of frames()) {
      await ready(f);
      await drawn(f);
      out.cells.push(await f.evaluate(look));
    }
    await shot('layout');
    await p.evaluate(() => localStorage.setItem('layout', '1'));
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
