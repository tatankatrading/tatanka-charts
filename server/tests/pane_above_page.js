// Indicator panes above the price pane, collapsed panes and the Tatanka studies' pane controls in Chrome through
// Playwright, for test_pane_above_page.py: the page of a sim server (port) with bars, at 1400 x 900 in Central Time.
// Moves MACD's pane above the price pane (menu, Shift+↑), reads where the price pane's things are then (the legend, the
// + and its price, the right-click menu's price, a dragged price axis), puts an EMA in a new pane above it, reloads,
// collapses RSI's pane to its header (its values going on), opens the AMT Toolkit's ⋯ (the price pane up, down,
// maximized) and its Shift+↓. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't
// there). With a shots folder, screenshots go there (deviceScaleFactor 2).
//     node pane_above_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

// The panes from the top (height, stretch), where each copy's series are (the library's pane), the price pane's place
// and top, the legend's top, the headers (text, top, hidden, the Expand and Restore buttons), the records.
function look() {
  const wrap = $('#chart-wrap').getBoundingClientRect(), chartTop = $('#chart').getBoundingClientRect().top;
  return {
    panes: chart.panes().map((q, i) => ({ h: chart.paneSize(i).height, f: q.getStretchFactor(), top: Math.round(q.getHTMLElement().getBoundingClientRect().top - chartTop) })),
    candles: candles.getPane().paneIndex(), pp: pp(), ppTop: ppTop(),
    legendTop: Math.round($('#overlay').getBoundingClientRect().top - chartTop),
    inds: Object.fromEntries(S.inds.map((x) => [x.c.type, { id: x.c.id, lib: x.plots[0].s.getPane().paneIndex(), at: x.at.lib, visible: x.plots.some((q) => q.s.options().visible),
      levels: x.plots.flatMap((q) => q.s.priceLines().length) }])),
    heads: [...document.querySelectorAll('#pane-hds .pane-hd')].map((h) => ({ id: h.dataset.id, text: h.querySelector('.lg-t').textContent, hidden: h.hidden,
      top: Math.round(h.getBoundingClientRect().top - wrap.top), expand: !h.querySelector('.lg-expand').hidden, restore: !h.querySelector('.lg-restore').hidden })),
    recs: Object.fromEntries(S.indCfg.map((c) => [c.type, c.pane ?? null])),
    ppRestore: !!$('#pp-restore') && !$('#pp-restore').hidden,
  };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2, timezoneId: 'America/Chicago' });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e.stack || e)));
    const ready = () => p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && ppSize().height > 50, null, { timeout: 60000 });
    const settle = () => p.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const wait = (ms) => p.waitForTimeout(ms);
    const shot = async (name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const state = async () => { await settle(); await wait(200); return p.evaluate(look); };
    const menu = () => p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
    const pick = async (text) => { await p.click(`#ctx button:has-text("${text}")`); await wait(300); };
    const headMenu = async (id) => { await p.click(`.pane-hd[data-id="${id}"]`, { button: 'right' }); await wait(200); };
    const legendMore = async (id) => {   // a legend row's ⋯ (its buttons show on hover)
      await p.hover(`#legend-st .lg-row[data-id="${id}"]`);
      await p.click(`#legend-st .lg-row[data-id="${id}"] .lg-b[aria-haspopup="menu"]`);
      await wait(200);
    };
    await p.goto(BASE);
    await ready();
    await wait(500);
    await p.evaluate(() => { S.indCfg = []; indsChanged(); for (const t of ['rsi', 'macd', 'ema']) indAdd(t); });
    const ids = await p.evaluate(() => Object.fromEntries(S.indCfg.map((c) => [c.type, c.id])));
    out.ids = ids;
    out.start = await state();

    // ---- MACD's pane up past RSI's (its menu), then above the price pane (Shift+↑ on its header) ----
    await headMenu(ids.macd);
    out.macdMenu = await menu();
    await pick('Move pane up');
    out.macdUp = await state();
    await p.focus(`.pane-hd[data-id="${ids.macd}"] .lg-eye`);
    await p.keyboard.press('Shift+ArrowUp');
    out.above = await state();
    out.focus = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'));
    // the price pane's things, below MACD's pane: the + and its price where the pointer is, the right-click menu's
    // price, the hover price and a drag on its price axis
    const box = await p.evaluate(() => { const r = $('#chart').getBoundingClientRect(); return { left: r.left, top: r.top, w: r.width, h: ppSize().height, y0: ppTop(), axis: PS().width() }; });
    const y = box.top + box.y0 + Math.round(box.h * 0.4), x = box.left + 500;
    await p.mouse.move(x, y);
    await wait(300);
    out.hover = await p.evaluate(([cy]) => ({ row: candles.priceToCoordinate(S.hoverPrice), want: cy - $('#chart').getBoundingClientRect().top - ppTop(),
      plusTop: $('#ax-plus-px').getBoundingClientRect().top + $('#ax-plus-px').getBoundingClientRect().height / 2, plusHidden: $('#ax-plus').hidden }), [y]);
    out.hover.y = y;
    await shot('pane_above_price');
    await p.mouse.click(x, y, { button: 'right' });
    await wait(200);
    out.ctx = await menu();
    out.ctxWant = await p.evaluate(([cy]) => px(snap(candles.coordinateToPrice(cy - $('#chart').getBoundingClientRect().top - ppTop()))), [y]);
    await p.keyboard.press('Escape');
    // a drag on the price axis in the price pane takes the price pane's scale off auto (not MACD's)
    const ax = box.left + box.w - Math.round(box.axis / 2);
    await p.mouse.move(ax, y);
    await p.mouse.down();
    await p.mouse.move(ax, y + 60, { steps: 6 });
    await p.mouse.up();
    await wait(200);
    out.axisDrag = await p.evaluate(() => ({ price: candles.priceScale().options().autoScale, macd: S.inds.find((i) => i.c.type === 'macd').plots[0].s.priceScale().options().autoScale }));
    await p.evaluate(() => { PS().setAutoScale(true); psUi(); });

    // ---- the EMA from the price pane into a new pane right above it ----
    await legendMore(`ind:${ids.ema}`);
    out.emaMenu = await menu();
    await pick('Move to new pane above');
    out.emaAbove = await state();
    // a reload keeps them
    await wait(2600);   // (the tab is saved)
    await p.reload();
    await ready();
    await wait(800);
    out.reloaded = await state();

    // ---- RSI's pane collapsed to its header; its values go on ----
    await headMenu(ids.rsi);
    out.rsiMenu = await menu();
    await pick('Collapse pane');
    out.folded = await state();
    out.foldValues = [await p.evaluate((id) => document.querySelector(`.pane-hd[data-id="${id}"] .lg-t`).textContent, ids.rsi)];
    for (let i = 0; i < 20; i++) {   // the simulator's trades: the header's values move
      await wait(500);
      const t = await p.evaluate((id) => document.querySelector(`.pane-hd[data-id="${id}"] .lg-t`).textContent, ids.rsi);
      if (t !== out.foldValues.at(-1)) { out.foldValues.push(t); if (out.foldValues.length > 2) break; }
    }
    await shot('collapsed_pane');

    // ---- the AMT Toolkit's ⋯: the price pane's place and size ----
    out.amtRow = await p.evaluate(() => [...document.querySelectorAll('#legend-st .lg-row')].map((r) => r.dataset.id));
    await legendMore('amt');
    out.amtMenu = await menu();
    await shot('tatanka_study_pane_menu');
    await pick('Move pane up');   // the price pane past the EMA's pane above it
    out.amtUp = await state();
    await p.focus('#legend-st .lg-row[data-id="amt"]');   // (Tab reaches it)
    await p.keyboard.press('Shift+ArrowDown');   // and back down
    out.amtFocus = await p.evaluate(() => document.activeElement?.dataset.id);
    out.amtDown = await state();
    await legendMore('amt');
    await pick('Maximize pane');
    out.pmax = await state();
    await shot('price_pane_maximized');
    await p.click('#pp-restore');
    out.pRestored = await state();
    await p.click(`.pane-hd[data-id="${ids.rsi}"] .lg-expand`);
    out.expanded = await state();
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
