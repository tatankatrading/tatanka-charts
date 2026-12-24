// The standard indicators in Chrome through Playwright, for test_ind_page.py: the page of a sim server (port) with bars,
// at 1400 x 900. An indicator in a pane of its own has its header over the pane, with an eye, settings and more, by
// mouse and by keyboard. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there).
// With a shots folder, screenshots go there.
//     node ind_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

// The pane headers as shown: their text, place, buttons (their names and whether they show) and the pane under each.
function heads() {
  const wrap = $('#chart-wrap').getBoundingClientRect();
  return [...document.querySelectorAll('#pane-hds .pane-hd')].map((h) => {
    const r = h.getBoundingClientRect(), ind = S.inds.find((x) => x.c.id === h.dataset.id);
    const pane = ind?.plots[0].s.getPane().getHTMLElement().getBoundingClientRect();
    return { id: h.dataset.id, text: h.querySelector('.lg-t').textContent, off: h.classList.contains('off'), top: r.top - wrap.top, left: r.left - wrap.left,
      paneTop: pane ? pane.top - wrap.top : null, paneLeft: pane ? pane.left - wrap.left : null,
      buttons: [...h.querySelectorAll('.lg-bs button')].map((b) => ({ name: b.getAttribute('aria-label'),   // (not a maximized pane's Restore)
        shown: getComputedStyle(b).display !== 'none' && b.offsetWidth > 0 && getComputedStyle(b.parentElement).opacity === '1' })),
      visible: ind ? ind.plots.map((p) => p.s.options().visible) : null };
  });
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e)));
    await p.goto(BASE);
    await p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 100, null, { timeout: 60000 });
    await p.waitForTimeout(500);
    const shot = async (name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const wait = (ms) => p.waitForTimeout(ms);

    // ---- bug 5: a pane indicator's header: eye, settings and more, by mouse and keyboard ----
    await p.evaluate(() => { S.indCfg = []; indsChanged(); indAdd('rsi'); indAdd('macd'); });
    await wait(600);
    out.heads = await p.evaluate(heads);
    const [rsi, macd] = out.heads;
    const box = await p.evaluate((id) => { const r = document.querySelector(`.pane-hd[data-id="${id}"]`).getBoundingClientRect(); return { x: r.left + 20, y: r.top + 6 }; }, rsi.id);
    await p.mouse.move(box.x, box.y);
    await wait(200);
    out.hover = (await p.evaluate(heads))[0];
    await shot('pane_header_hover');
    await p.click(`.pane-hd[data-id="${rsi.id}"] .lg-eye`);
    await wait(400);
    out.hidden = (await p.evaluate(heads))[0];
    out.hiddenSaved = await p.evaluate((id) => !!indById(id).hidden, rsi.id);
    await p.mouse.move(700, 300);
    await wait(200);
    out.hiddenAway = (await p.evaluate(heads))[0];   // its eye stays, to show it again
    await shot('pane_header_hidden');
    // by keyboard: the eye takes focus, Enter shows it, Tab goes on to settings and more
    await p.focus(`.pane-hd[data-id="${rsi.id}"] .lg-eye`);
    await p.keyboard.press('Enter');
    await wait(400);
    out.shownByKey = (await p.evaluate(heads))[0];
    out.focusAfterEnter = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'));
    await p.focus(`.pane-hd[data-id="${rsi.id}"] .lg-eye`);
    await p.keyboard.press('Tab');
    out.tab1 = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'));
    out.focusShows = (await p.evaluate(heads))[0].buttons;
    await p.keyboard.press('Tab');
    out.tab2 = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'));
    await p.keyboard.press('Enter');   // ⋯: the menu
    await wait(300);
    out.menu = await p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
    await p.keyboard.press('Escape');
    await wait(200);
    // ⚙ opens its settings
    await p.focus(`.pane-hd[data-id="${rsi.id}"] .lg-eye`);
    await p.keyboard.press('Tab');
    await p.keyboard.press('Enter');
    await wait(400);
    out.settings = await p.evaluate(() => ({ dialog: !$('#ind-dlg').hidden, title: $('#ind-dlg .ind-title').textContent,
      studies: !$('#st-menu').hidden, open: document.querySelector('#st-list .st-row.open')?.dataset.id || null }));
    await p.evaluate(() => { indDlg.open(false); openSt(false); });
    // ⋯ > Remove from the chart takes MACD off; its header goes and RSI's stays
    await p.click(`.pane-hd[data-id="${macd.id}"]`, { button: 'right' });
    await wait(300);
    out.rightMenu = await p.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.textContent));
    await p.click('#ctx button:has-text("Remove from the chart")');
    await wait(500);
    out.afterRemove = { heads: await p.evaluate(heads), types: await p.evaluate(() => S.indCfg.map((c) => c.type)) };
    // the header follows its pane when the panes change height
    await p.evaluate(() => { chart.panes()[1].setHeight(120); });
    await wait(500);
    out.moved = (await p.evaluate(heads))[0];
    await shot('pane_header_moved');

    // ---- B: the Indicators dialog on an overlay (EMA), a pane oscillator (RSI), a multi-plot one (Ichimoku) ----
    await p.evaluate(() => { S.indCfg = []; indsChanged(); for (const t of ['ema', 'rsi', 'ichimoku', 'boll', 'macd']) indAdd(t); });
    await wait(600);
    const ids = await p.evaluate(() => Object.fromEntries(S.indCfg.map((c) => [c.type, c.id])));
    out.ids = ids;
    const dlg = (sel) => p.locator(`#ind-dlg ${sel}`);
    const ctl = (label) => p.locator('#ind-dlg').getByLabel(label, { exact: true });   // by its name, as a screen reader has it
    const color = async (label, v) => ctl(label).evaluate((e, x) => { e.value = x; e.dispatchEvent(new Event('change')); }, v);
    const fill = async (label, v) => { const l = ctl(label); await l.fill(String(v)); await l.dispatchEvent('change'); };
    const pick = async (label, v) => ctl(label).selectOption(v);
    const tick = async (label, on) => ctl(label).setChecked(on);
    const series = (id) => p.evaluate((x) => S.inds.find((i) => i.c.id === x).plots.map((q) => {
      const o = q.s.options();
      return { color: o.color, width: o.lineWidth, style: o.lineStyle, visible: o.visible, tag: o.lastValueVisible, lines: q.s.priceLines().map((l) => l.options()) };
    }), id);
    // the EMA, from its legend row's ⚙
    await p.hover(`#legend-st .lg-row[data-id="ind:${ids.ema}"]`);
    await p.click(`#legend-st .lg-row[data-id="ind:${ids.ema}"] .lg-b:not(.lg-eye)`);
    await wait(300);
    out.emaDlg = await p.evaluate(() => ({ open: !$('#ind-dlg').hidden, title: $('#ind-dlg .ind-title').textContent, reset: $('#ind-dlg .ind-reset').textContent,
      groups: [...document.querySelectorAll('#ind-dlg .ind-body summary')].map((x) => x.firstChild.textContent),
      list: [...document.querySelectorAll('#ind-dlg .ind-item .nm')].map((x) => x.textContent).slice(-5) }));
    await color('EMA color', '#ff0000');
    await fill('EMA width', 3);
    await pick('EMA line style', 'dashed');
    await tick('Labels on the price scale', false);
    out.emaChanged = await p.evaluate(() => $('#ind-dlg .ind-info').textContent);
    await dlg('.ind-apply').click();
    await wait(500);
    out.ema = await series(ids.ema);
    out.emaLegend = await p.evaluate((x) => getComputedStyle(document.querySelector(`#legend-st .lg-row[data-id="ind:${x}"] .lg-t`)).color, ids.ema);
    out.emaSaved = await p.evaluate((x) => indById(x), ids.ema);
    // RSI: its Avg hidden, level 70 to 75, 50 hidden, a level added, the fill red at 20%
    await p.click(`#ind-dlg .ind-item:has-text("RSI 14 3")`);
    await wait(200);
    out.rsiGroups = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .ind-body summary')].map((x) => x.firstChild.textContent));
    await tick('Avg: shown', false);
    await fill('Level 1 value', 75);
    await tick('Level 2: shown', false);
    await dlg('.lvl-add').click();
    await fill('Level 4 value', 10);
    await color('Background color', '#ff0000');
    await fill('Background opacity, percent', 20);
    await pick('Precision', '1');
    await shot('dialog_rsi');
    await dlg('.ind-ok').click();
    await wait(600);
    out.rsi = await series(ids.rsi);
    out.rsiSaved = await p.evaluate((x) => indById(x), ids.rsi);
    out.rsiHead = await p.evaluate((x) => document.querySelector(`.pane-hd[data-id="${x}"] .lg-t`).textContent, ids.rsi);
    // the fill drawn between 75 and 10 (the highest and lowest shown), at their prices: red over the pane there, not above
    out.rsiPixels = await p.evaluate(async (x) => {
      const ind = S.inds.find((i) => i.c.id === x), s = ind.plots[0].s, pane = s.getPane().getHTMLElement().getBoundingClientRect();
      const y = (v) => s.priceToCoordinate(v) + pane.top;
      return { y75: y(75), y10: y(10), y90: y(90), y5: y(5), left: pane.left, right: pane.right, top: pane.top, bottom: pane.bottom };
    }, ids.rsi);
    // the color most of a 60 px strip has (a line crossing it is a few pixels)
    const px = async (x, y) => {
      const png = await p.screenshot({ clip: { x, y: Math.round(y), width: 60, height: 1 } });
      return p.evaluate(async (b64) => {
        const im = new Image(); im.src = `data:image/png;base64,${b64}`; await im.decode();
        const c = document.createElement('canvas'); c.width = im.width; c.height = 1;
        const g = c.getContext('2d'); g.drawImage(im, 0, 0);
        const d = g.getImageData(0, 0, im.width, 1).data, n = {};
        for (let i = 0; i < d.length; i += 4) { const k = `${d[i]},${d[i + 1]},${d[i + 2]}`; n[k] = (n[k] || 0) + 1; }
        return Object.entries(n).sort((a, b) => b[1] - a[1])[0][0].split(',').map(Number);
      }, png.toString('base64'));
    };
    {
      const r = out.rsiPixels, x = r.left + 200;
      out.rsiFill = { inside: await px(x, (r.y75 + r.y10) / 2 + 9), above: await px(x, (r.y75 + r.y90) / 2 - 3), below: await px(x, (r.y10 + r.y5) / 2 + 1) };
    }
    await shot('rsi_levels_fill');
    // Ichimoku: Base in white, the lagging span hidden, the cloud's Span A above in blue
    await p.evaluate((x) => indOpenSettings(x), ids.ichimoku);
    await wait(300);
    await color('Base color', '#ffffff');
    await tick('Lagging span: shown', false);
    await color('Cloud, Span A above color', '#0000ff');
    await dlg('.ind-ok').click();
    await wait(500);
    out.ichi = await series(ids.ichimoku);
    out.ichiCloud = await p.evaluate((x) => { const i = S.inds.find((y) => y.c.id === x); return ichimokuState(i).up; }, ids.ichimoku);
    // the Bollinger fill between its bands, the MACD histogram in four colors
    out.boll = await p.evaluate((x) => { const i = S.inds.find((y) => y.c.id === x), st = indFillState(i); return { fills: st?.fills, prim: !!i.fill }; }, ids.boll);
    await p.evaluate((x) => indOpenSettings(x), ids.macd);
    await wait(300);
    await tick('Histogram in four colors', true);
    await dlg('.ind-ok').click();
    await wait(500);
    out.macd = await p.evaluate((x) => {
      const i = S.inds.find((y) => y.c.id === x), h = i.plots[2].s.data().slice(-40), v = i.vals.slice(-41);
      return h.map((pt, k) => [pt.color, v[k + 1][2], v[k][2]]);
    }, ids.macd);
    out.macdZero = (await series(ids.macd)).map((q) => q.lines.map((l) => [l.price, l.color]));
    // presets: RSI's saved under a name, loaded into another RSI
    await p.evaluate((x) => indOpenSettings(x), ids.rsi);
    await wait(300);
    await dlg('.ind-tpl').selectOption('s');
    await p.fill('#ask-in', 'ES levels');
    await p.click('#ask-ok');
    await wait(800);
    await dlg('.ind-cancel').click();
    const rsi2 = await p.evaluate(() => indAdd('rsi').id);
    await p.evaluate((x) => indOpenSettings(x), rsi2);
    await wait(300);
    out.presets = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .ind-tpl option')].map((o) => o.textContent));
    await dlg('.ind-tpl').selectOption('a:ES levels');
    await wait(200);
    await dlg('.ind-ok').click();
    await wait(500);
    out.rsi2 = await p.evaluate((x) => { const c = indById(x); return { len: c.len, levels: indLevels(c).map((l) => [l.value, l.show]), color: c.color }; }, rsi2);
    // reset: back to the defaults (TradingView's levels, its own color)
    await p.evaluate((x) => indOpenSettings(x), rsi2);
    await wait(300);
    await dlg('.ind-reset').click();
    await dlg('.ind-ok').click();
    await wait(500);
    out.rsi2Reset = await p.evaluate((x) => { const c = indById(x); return { c, levels: indLevels(c).map((l) => l.value) }; }, rsi2);
    // Apply to all charts: another tab with its own RSI (and EMA) takes the first RSI's settings; one with none is left
    const tab2 = await p.evaluate(() => {
      const t = { id: newTabId(), sym: 'ES', spec: '15m', look: S.tabs[S.tab].look, own: { st: { ...S.st }, inds: [{ type: 'ema', len: 50, color: null }, { type: 'rsi', len: 9, smooth: 1, color: null }], layers: [], hidden: {}, set: {} } };
      S.tabs.push(t);
      saveTabs();
      return t.id;
    });
    await p.evaluate((x) => indOpenSettings(x), ids.rsi);
    await wait(300);
    await dlg('.ind-all').click();
    await wait(300);
    out.allAsk = await p.evaluate(() => $('#ask-msg').textContent);
    await p.click('#ask-ok');
    await wait(800);
    out.otherTab = await p.evaluate((x) => S.tabs.find((t) => t.id === x).own.inds, tab2);
    out.here = await p.evaluate((x) => indById(x), ids.rsi);
    await shot('chart_after');
    // an alert from RSI's pane menu: its settings, and on a tick chart what it watches, said under it
    await p.evaluate(() => { indDlg.open(false); S.spec = '2000t'; });   // (as the chart's timeframe reads; no bars needed for the dialog)
    await p.click(`.pane-hd[data-id="${ids.rsi}"]`, { button: 'right' });
    await wait(200);
    await p.click('#ctx button:has-text("Add alert")');
    await wait(300);
    out.alert = await p.evaluate(() => ({ src: $('#al-src').value, len: $('#al-ip-len').value, spec: $('#al-ispec').value,
      note: $('#al-inote').hidden ? '' : $('#al-inote').textContent, under: $('#al-inote').previousElementSibling?.id }));
    await shot('alert_from_rsi');
    await p.evaluate(() => { closeAlertDialog(); S.spec = '5m'; });
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
