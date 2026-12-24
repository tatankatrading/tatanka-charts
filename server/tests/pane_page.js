// Indicator panes in Chrome through Playwright, for test_pane_page.py: the page of a sim server (port) with bars, at
// 1400 x 900 in Central Time. Moves panes up and down (menu and keys), merges and unmerges, puts indicators on the price
// pane and back, maximizes and restores, drags a separator and reloads, then checks tabs, a two-chart layout, the
// workspace, a chart saved before, the data window and the saved picture. Logs one JSON line: what each step saw
// ({ skip } when Playwright or its Chrome isn't there). With a shots folder, screenshots go there.
//     node pane_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

// What the chart shows of its indicators: each pane's height and stretch, each copy's pane (as made and as the library
// has its series), header row, scales, levels and fill, the headers over the panes, the legend's rows, the records.
function look() {
  const wrap = $('#chart-wrap').getBoundingClientRect();
  return {
    panes: chart.panes().map((q, i) => ({ h: chart.paneSize(i).height, f: q.getStretchFactor() })),
    inds: Object.fromEntries(S.inds.map((x) => [x.c.type, { id: x.c.id, pane: x.at.pane, k: x.at.k, lib: x.plots[0].s.getPane().paneIndex(),
      scales: [...new Set(x.plots.map((p) => p.s.options().priceScaleId ?? ''))], levels: x.plots.flatMap((p) => p.s.priceLines().map((l) => l.options().price)),
      fill: !!x.fill, tags: x.plots.some((p) => p.s.options().lastValueVisible) }])),
    heads: [...document.querySelectorAll('#pane-hds .pane-hd')].map((h) => ({ id: h.dataset.id, text: h.querySelector('.lg-t').textContent, hidden: h.hidden,
      top: h.getBoundingClientRect().top - wrap.top, restore: !h.querySelector('.lg-restore').hidden })),
    legend: [...document.querySelectorAll('#legend-st .lg-row')].map((r) => r.dataset.id).filter((x) => x.startsWith('ind:')).map((x) => x.slice(4)),
    recs: Object.fromEntries(S.indCfg.map((c) => [c.type, c.pane ?? null])),
  };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 1, timezoneId: 'America/Chicago' });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e)));
    const ready = (f = p) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && (chart.paneSize(0).height > 50 || S.paneMax), null, { timeout: 60000 });   // (a pane maximized: the price pane is a sliver)
    const settle = (f = p) => f.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const wait = (ms) => p.waitForTimeout(ms);
    const shot = async (name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const state = async (f = p) => { await settle(f); await wait(150); return f.evaluate(look); };
    const menu = () => p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => ({ text: b.textContent, off: b.disabled })));
    const pick = async (text) => { await p.click(`#ctx button:has-text("${text}")`); await wait(300); };
    const headMenu = async (id) => { await p.click(`.pane-hd[data-id="${id}"]`, { button: 'right' }); await wait(200); };
    const legendMenu = async (id) => {   // its ⋯ (the row's buttons show on hover)
      await p.hover(`#legend-st .lg-row[data-id="ind:${id}"]`);
      await p.click(`#legend-st .lg-row[data-id="ind:${id}"] .lg-b[aria-haspopup="menu"]`);
      await wait(200);
    };
    await p.goto(BASE);
    await ready();
    await wait(500);

    await p.evaluate(() => { S.indCfg = []; indsChanged(); for (const t of ['rsi', 'stoch', 'macd', 'atr', 'ema']) indAdd(t); });
    const ids = await p.evaluate(() => Object.fromEntries(S.indCfg.map((c) => [c.type, c.id])));
    out.ids = ids;
    out.start = await state();

    // ---- merge: Stochastics into RSI's pane from its header's menu (Move to pane above) ----
    await headMenu(ids.stoch);
    out.stochMenu = await menu();
    await pick('Move to pane above');
    out.merged = await state();
    await shot('merged');

    // ---- Shift+↑ / Shift+↓ on MACD's header: its pane up past RSI's, and back; the focus stays ----
    await p.focus(`.pane-hd[data-id="${ids.macd}"] .lg-eye`);
    await p.keyboard.press('Shift+ArrowUp');
    out.keyUp = await state();
    out.keyFocus = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'));
    await p.keyboard.press('Shift+ArrowDown');
    out.keyDown = await state();

    // ---- from the keyboard: MACD's ⋯, the menu's items with ↓, Maximize pane; then Restore pane ----
    const before = await state();
    await p.focus(`.pane-hd[data-id="${ids.macd}"] .lg-eye`);
    await p.keyboard.press('Tab');
    await p.keyboard.press('Tab');
    await p.keyboard.press('Enter');
    await wait(200);
    out.menuFocus = await p.evaluate(() => document.activeElement?.textContent);
    for (let i = 0; i < 15; i++) {
      if ((await p.evaluate(() => document.activeElement?.textContent || '')).startsWith('Maximize pane')) break;
      await p.keyboard.press('ArrowDown');
    }
    out.menuAt = await p.evaluate(() => document.activeElement?.textContent);
    await p.keyboard.press('Enter');
    out.max = await state();
    out.maxOverlay = await p.evaluate(() => getComputedStyle($('#overlay')).display);
    out.maxPicture = await p.evaluate(() => {   // what the saved picture writes over the panes
      const said = [], orig = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (t, x, y) { said.push(t); return orig.call(this, t, x, y); };
      try { chartImage(); } finally { CanvasRenderingContext2D.prototype.fillText = orig; }
      return said;
    });
    await shot('maximized');
    await p.click(`.pane-hd[data-id="${ids.macd}"] .lg-restore`);
    out.restored = await state();
    out.before = before;

    // ---- unmerge: Stochastics out to a new pane below RSI's ----
    await headMenu(ids.stoch);
    await pick('Move to new pane below');
    out.unmerged = await state();

    // ---- ATR onto the price pane on its own scale, then the price scale, then back to a pane of its own ----
    await headMenu(ids.atr);
    await pick('Move to price pane, own scale');
    out.atrOwn = await state();
    out.atrPriceOnly = await p.evaluate(async (id) => {   // "Scale price chart only" on: its own scale still fits its values
      S.cs.priceOnly = true; csChanged('priceOnly');
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      const s = S.inds.find((x) => x.c.id === id).plots[0].s, r = s.priceScale().getVisibleRange(), v = s.data().at(-1)?.value;
      const f = s.options().autoscaleInfoProvider, fits = !f || f(() => ({ priceRange: { minValue: 1, maxValue: 2 } })) !== null;   // (null: no range of its own)
      S.cs.priceOnly = false; csChanged('priceOnly');
      return { range: r, last: v, fits };
    }, ids.atr);
    await legendMenu(ids.atr);
    out.atrMenu = await menu();
    await pick('On the price scale');
    out.atrPrice = await state();
    await legendMenu(ids.atr);
    await pick('Move to new pane below');
    out.atrBack = await state();

    // ---- the EMA into a pane of its own, and back onto the price ----
    await legendMenu(ids.ema);
    await pick('Move to new pane below');
    out.emaPane = await state();
    await headMenu(ids.ema);
    await pick('Move to price pane, price scale');
    out.emaBack = await state();

    // ---- the data window and the saved picture: pane by pane, as on screen ----
    await headMenu(ids.stoch);
    await pick('Move to pane above');   // Stochastics with RSI again
    await p.evaluate(() => { S.cs.dataWin = true; csChanged('dataWin'); });
    await p.mouse.move(600, 300);
    await wait(300);
    out.dwin = await p.evaluate(() => [...document.querySelectorAll('#dwin > span')].map((s) => [s.querySelector('i')?.textContent || '', s.className]));
    out.picture = await p.evaluate(() => {
      const said = [], orig = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (t, x, y) { said.push([t, Math.round(y)]); return orig.call(this, t, x, y); };
      try { chartImage(); } finally { CanvasRenderingContext2D.prototype.fillText = orig; }
      return said;
    });
    out.pictureOrder = await state();
    await p.evaluate(() => { S.cs.dataWin = false; csChanged('dataWin'); });
    await shot('data_window');

    // ---- a separator dragged by the mouse: the heights kept, also over a reload ----
    const sep = await p.evaluate(() => { const r = chart.panes()[1].getHTMLElement().getBoundingClientRect(); return { x: r.left + 300, y: r.bottom }; });
    await p.mouse.move(sep.x, sep.y + 1);
    await p.mouse.down();
    await p.mouse.move(sep.x, sep.y + 60, { steps: 6 });
    await p.mouse.up();
    await wait(300);
    out.dragged = await state();
    await p.reload();
    await ready();
    await wait(800);
    out.reloaded = await state();
    await shot('reloaded');

    // ---- tabs: another tab with RSI and Stochastics as saved before (each its own pane); its moves are its own ----
    const tab2 = await p.evaluate(() => {
      const t = { id: newTabId(), sym: 'ES', spec: '5m', look: S.tabs[S.tab].look, own: { st: { ...S.st }, inds: [{ type: 'rsi', len: 14, smooth: 3, color: null },
        { type: 'macd', fast: 12, slow: 26, smooth: 9, color: null }], layers: [], hidden: {}, set: {} } };
      S.tabs.push(t);
      saveTabs();
      renderTabs();
      return S.tabs.length - 1;
    });
    await p.click(`#ctabs-list .ctab >> nth=${tab2}`);
    await ready();
    await wait(600);
    out.tab2 = await state();
    const t2 = await p.evaluate(() => Object.fromEntries(S.indCfg.map((c) => [c.type, c.id])));
    await p.evaluate(([a, b]) => indMoveTo(a, b), [t2.macd, t2.rsi]);
    out.tab2Merged = await state();
    await p.click('#ctabs-list .ctab >> nth=0');
    await ready();
    await wait(600);
    out.tab1Again = await state();
    await p.click(`#ctabs-list .ctab >> nth=${tab2}`);
    await wait(600);
    out.tab2Again = await state();
    await p.click('#ctabs-list .ctab >> nth=0');
    await wait(600);

    // ---- the workspace keeps them: the saved copy holds each tab's panes; opened again (its keys written back, as
    // opening a workspace does), the chart draws them ----
    await wait(2600);   // (the open workspace saves itself 2 seconds after a change)
    out.workspace = await p.evaluate(async () => {
      const w = await api('GET', '/api/workspaces/main'), tabs = JSON.parse(w.data.keys.chartTabs);
      return tabs.map((t) => (t.own?.inds || []).map((c) => [c.type, c.pane ?? null]));
    });
    await p.evaluate(async () => {
      const w = await api('GET', '/api/workspaces/main');
      localStorage.setItem('chartTabs', JSON.stringify(JSON.parse(w.data.keys.chartTabs).map((t) => ({ ...t, own: t.own && { ...t.own, inds: [] } }))));
    });
    out.wiped = await p.evaluate(() => JSON.parse(localStorage.getItem('chartTabs'))[0].own.inds.length);
    await p.evaluate(async () => { const w = await api('GET', '/api/workspaces/main'); for (const [k, v] of Object.entries(w.data.keys)) localStorage.setItem(k, v); });
    await p.reload();
    await ready();
    await wait(800);
    out.fromWorkspace = await state();

    // ---- a two-chart layout: the first chart is this one, the second its own copy; a move on one is that one's ----
    await p.evaluate(() => localStorage.setItem('layout', '2'));
    await p.reload();
    await p.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 30000 });
    const frames = () => [0, 1].map((i) => p.frames().find((f) => f.url().includes(`cell=${i}`)));
    for (let i = 0; i < 60 && frames().some((f) => !f); i++) await wait(250);
    const [fa, fb] = frames();
    await ready(fa);
    await ready(fb);
    await wait(800);
    out.cellA = await state(fa);
    out.cellB = await state(fb);
    await fb.evaluate(() => { const c = S.indCfg.find((x) => x.type === 'macd'); indPaneMax(c.id, true); });
    await wait(400);
    out.cellBMax = await state(fb);
    out.cellAAfter = await state(fa);
    await p.reload();
    await p.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 30000 });
    for (let i = 0; i < 60; i++) { await wait(250); if (frames().every(Boolean)) break; }
    const [ga, gb] = frames();
    await ready(ga);
    await ready(gb);
    await wait(800);
    out.cellAReload = await state(ga);
    out.cellBReload = await state(gb);
    await p.evaluate(() => localStorage.setItem('layout', '1'));
    await p.reload();
    await ready();
    await wait(600);

    // ---- removing from a shared pane: the others stay; the last one out, the pane goes ----
    const panes = (await state()).panes.length;
    await headMenu(ids.rsi);
    await pick('Remove from the chart');
    out.removedRsi = await state();
    await headMenu(ids.stoch);
    await pick('Remove from the chart');
    out.removedStoch = await state();
    out.panesBefore = panes;
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
